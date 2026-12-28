"""Cola de descargas y estado de los trabajos.

El estado vive en memoria, en un diccionario con lock, para no escribir en la tarjeta SD.
Por eso la API tiene que ser un unico proceso: con varios, cada uno tendria sus propios
trabajos y el cliente recibiria respuestas distintas segun cual le atendiese.
"""

import logging
import queue
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from . import cleanup
from .config import Settings
from .downloader import DownloadCancelled, DownloadError, DownloadObserver
from .urlValidator import VideoReference

maintenanceSeconds = 30
# Tiempo que se recuerda un trabajo fallido, para que el cliente pueda leer el error.
failedJobSeconds = 600
stopTimeoutSeconds = 15

logger = logging.getLogger("jobs")


class JobStatus(StrEnum):
    """Estados de un trabajo, tal como los devuelve la API."""

    queued = "queued"
    downloading = "downloading"
    merging = "merging"
    ready = "ready"
    error = "error"


runningStatuses = frozenset({JobStatus.downloading, JobStatus.merging})


class QueueFullError(Exception):
    """No caben mas trabajos en la cola."""


class StorageFullError(Exception):
    """No hay espacio para otra descarga, ni siquiera expulsando videos listos."""


class JobNotFoundError(Exception):
    """El trabajo no existe o ya se ha borrado."""


class JobNotReadyError(Exception):
    """El archivo aun no esta listo o ya se esta transfiriendo."""


@dataclass
class Job:
    """Trabajo de descarga."""

    jobId: str
    video: VideoReference
    quality: str
    folder: Path
    status: JobStatus = JobStatus.queued
    percent: float = 0.0
    title: str | None = None
    sizeBytes: int | None = None
    errorMessage: str | None = None
    filePath: Path | None = None
    readyAt: float = 0.0
    finishedAt: float = 0.0
    isTransferring: bool = False
    cancelEvent: threading.Event = field(default_factory=threading.Event)


class DownloaderProtocol(Protocol):
    """Lo que necesita la cola de un descargador."""

    def updateSettings(self, settings: Settings) -> None:
        """Cambia los limites en marcha."""

    def download(
        self, url: str, quality: str, jobFolder: Path, observer: DownloadObserver, cancelEvent: threading.Event
    ) -> Path:
        """Descarga un video y devuelve la ruta del archivo."""


class JobObserver:
    """Traslada el avance de una descarga a su trabajo."""

    def __init__(self, manager: "JobManager", job: Job) -> None:
        """Crea el observador.

        Args:
            manager: Cola a la que pertenece el trabajo.
            job: Trabajo en curso.
        """
        self.manager = manager
        self.job = job

    def onMetadata(self, title: str | None, expectedBytes: int | None) -> None:
        """Guarda el titulo y el tamaño, y comprueba que el video cabe.

        Args:
            title: Titulo del video.
            expectedBytes: Tamaño previsto.

        Raises:
            DownloadError: Si no hay espacio.
        """
        with self.manager.lock:
            self.job.title = title
            self.job.sizeBytes = expectedBytes
        # El doble: al fusionar conviven las pistas sueltas y el resultado.
        if not self.manager.makeSpace(2 * (expectedBytes or 0)):
            raise DownloadError("No hay espacio en el servidor para este video. Inténtalo más tarde.")

    def onProgress(self, percent: float) -> None:
        """Actualiza el porcentaje.

        Args:
            percent: Porcentaje total.
        """
        with self.manager.lock:
            self.job.percent = percent

    def onMerging(self) -> None:
        """Marca que ffmpeg esta procesando el video."""
        with self.manager.lock:
            self.job.status = JobStatus.merging

    def checkLimits(self) -> None:
        """Comprueba el espacio durante la descarga.

        Raises:
            DownloadError: Si se ha agotado.
        """
        if not self.manager.makeSpace(0):
            raise DownloadError("El servidor se ha quedado sin espacio durante la descarga.")


class JobManager:
    """Encola descargas, lleva su estado y entrega los archivos."""

    def __init__(
        self,
        settings: Settings,
        downloader: DownloaderProtocol,
        onJobRemoved: Callable[[str], None] = lambda jobId: None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """Crea la cola sin arrancarla.

        Args:
            settings: Configuracion del servidor.
            downloader: Quien descarga los videos.
            onJobRemoved: Se llama con el ID de cada trabajo que desaparece.
            clock: Reloj, sustituible en los tests.
        """
        self.settings = settings
        self.downloader = downloader
        self.onJobRemoved = onJobRemoved
        self.clock = clock
        self.jobs: dict[str, Job] = {}
        # Reentrante: expulsar un video para hacer sitio vuelve a tomarlo.
        self.lock = threading.RLock()
        self.pendingJobs: queue.SimpleQueue[Job | None] = queue.SimpleQueue()
        self.stopEvent = threading.Event()
        self.threads: list[threading.Thread] = []

    def start(self) -> None:
        """Limpia los restos de la ejecucion anterior y arranca los hilos."""
        self.settings.downloadDir.mkdir(parents=True, exist_ok=True)
        cleanup.sweepAll(self.settings.downloadDir)
        targets = [self.runQueue] * self.settings.maxConcurrentJobs + [self.runMaintenance]
        self.threads = [threading.Thread(target=target, daemon=True) for target in targets]
        for thread in self.threads:
            thread.start()

    def stop(self) -> None:
        """Detiene las descargas en curso y espera a que terminen sus procesos."""
        self.stopEvent.set()
        with self.lock:
            for job in self.jobs.values():
                job.cancelEvent.set()
        for _ in range(self.settings.maxConcurrentJobs):
            self.pendingJobs.put(None)
        deadline = time.monotonic() + stopTimeoutSeconds
        for thread in self.threads:
            thread.join(max(0.0, deadline - time.monotonic()))

    def enqueue(self, video: VideoReference, quality: str) -> str:
        """Añade una descarga a la cola.

        Args:
            video: Video ya validado.
            quality: Calidad pedida.

        Returns:
            ID del trabajo. Si el mismo video ya esta en marcha o listo, el del trabajo existente.

        Raises:
            QueueFullError: Si la cola esta llena.
            StorageFullError: Si no hay espacio.
        """
        with self.lock:
            for job in self.jobs.values():
                if (job.video, job.quality) == (video, quality) and self.isReusable(job):
                    return job.jobId
            if self.countJobs()[1] >= self.settings.maxQueue:
                raise QueueFullError
        if not self.makeSpace(0):
            raise StorageFullError

        jobId = uuid.uuid4().hex
        job = Job(jobId, video, quality, self.settings.downloadDir / jobId)
        with self.lock:
            # Se repite bajo el lock: otra peticion pudo llenar la cola mientras se media el disco.
            if self.countJobs()[1] >= self.settings.maxQueue:
                raise QueueFullError
            self.jobs[jobId] = job
        self.pendingJobs.put(job)
        logger.info("Trabajo %s encolado (video %s, calidad %s)", jobId, video.videoId, quality)
        return jobId

    def isReusable(self, job: Job) -> bool:
        """Dice si otra peticion del mismo video puede aprovechar un trabajo.

        Args:
            job: Trabajo existente.

        Returns:
            True si esta pendiente, o listo y sin empezar a enviarse.
        """
        if job.status == JobStatus.ready:
            return not job.isTransferring and bool(job.filePath and job.filePath.is_file())
        return job.status != JobStatus.error and not job.cancelEvent.is_set()

    def countJobs(self) -> tuple[int, int]:
        """Cuenta los trabajos pendientes.

        Returns:
            Trabajos en marcha y trabajos en cola.
        """
        with self.lock:
            statuses = [job.status for job in self.jobs.values()]
        return sum(status in runningStatuses for status in statuses), statuses.count(JobStatus.queued)

    def getSnapshot(self, jobId: str) -> dict[str, Any]:
        """Devuelve el estado de un trabajo para la API.

        Args:
            jobId: Trabajo.

        Returns:
            Estado serializable a JSON.

        Raises:
            JobNotFoundError: Si no existe.
        """
        with self.lock:
            job = self.getJob(jobId)
            return {
                "jobId": job.jobId,
                "status": job.status.value,
                "percent": round(job.percent, 1),
                "title": job.title,
                "sizeBytes": job.sizeBytes,
                "error": job.errorMessage,
            }

    def getJob(self, jobId: str) -> Job:
        """Busca un trabajo. Requiere el lock.

        Args:
            jobId: Trabajo.

        Returns:
            El trabajo.

        Raises:
            JobNotFoundError: Si no existe o el worker ya borro su archivo por caducidad.
        """
        job = self.jobs.get(jobId)
        if job and job.status == JobStatus.ready and not (job.filePath and job.filePath.is_file()):
            self.removeJob(job)
            job = None
        if job is None:
            raise JobNotFoundError
        return job

    def listJobs(self) -> list[dict[str, Any]]:
        """Describe todos los trabajos para el panel, en el orden en que se pidieron.

        Returns:
            Estados serializables a JSON, con la calidad y lo que falta para que caduquen.
        """
        snapshots = []
        with self.lock:
            for job in list(self.jobs.values()):
                try:
                    snapshot = self.getSnapshot(job.jobId)
                except JobNotFoundError:
                    # El worker acaba de borrar su archivo por caducidad.
                    continue
                isExpiring = job.status == JobStatus.ready and not job.isTransferring
                remainingSeconds = max(0, int(job.readyAt + self.settings.fileTtlSeconds - self.clock()))
                snapshots.append({
                    **snapshot,
                    "quality": job.quality,
                    "isTransferring": job.isTransferring,
                    "expiresInSeconds": remainingSeconds if isExpiring else None,
                })
        return snapshots

    def discard(self, jobId: str) -> None:
        """Cancela o borra un trabajo, salvo que se este enviando a un navegador.

        Args:
            jobId: Trabajo.

        Raises:
            JobNotFoundError: Si no existe.
            JobNotReadyError: Si se esta enviando.
        """
        with self.lock:
            if self.getJob(jobId).isTransferring:
                raise JobNotReadyError
            self.cancel(jobId)

    def clearFinished(self) -> int:
        """Borra los videos listos y olvida los fallidos. Respeta las descargas en marcha.

        Returns:
            Numero de trabajos borrados.
        """
        with self.lock:
            finishedJobs = [
                job
                for job in self.jobs.values()
                if job.status in {JobStatus.ready, JobStatus.error} and not job.isTransferring
            ]
            for job in finishedJobs:
                self.removeJob(job)
        logger.info("Limpieza desde el panel: %d trabajos borrados", len(finishedJobs))
        return len(finishedJobs)

    def updateSettings(self, settings: Settings) -> None:
        """Cambia los limites en marcha.

        Args:
            settings: Configuracion nueva.
        """
        with self.lock:
            self.settings = settings
            self.downloader.updateSettings(settings)
            # La caducidad de los videos listos esta escrita en disco, para el worker.
            for job in self.jobs.values():
                if job.status == JobStatus.ready:
                    self.renewLease(job)

    def cancel(self, jobId: str) -> None:
        """Cancela un trabajo y borra todo su rastro.

        Args:
            jobId: Trabajo.

        Raises:
            JobNotFoundError: Si no existe.
        """
        with self.lock:
            job = self.getJob(jobId)
            isRunning = job.status in runningStatuses
            job.cancelEvent.set()
            # Si esta en marcha, la carpeta la borra su hilo cuando yt-dlp haya terminado:
            # hacerlo ahora permitiria que yt-dlp siguiera escribiendo en ella.
            self.removeJob(job, shouldDeleteFiles=not isRunning)
        logger.info("Trabajo %s cancelado", jobId)

    def beginTransfer(self, jobId: str) -> Path:
        """Reserva el archivo para enviarlo, de modo que nadie lo borre mientras tanto.

        Args:
            jobId: Trabajo.

        Returns:
            Ruta del archivo.

        Raises:
            JobNotFoundError: Si no existe.
            JobNotReadyError: Si no esta listo o ya se esta enviando.
        """
        with self.lock:
            job = self.getJob(jobId)
            if job.status != JobStatus.ready or job.isTransferring or job.filePath is None:
                raise JobNotReadyError
            job.isTransferring = True
            self.renewLease(job)
            return job.filePath

    def finishTransfer(self, jobId: str, isComplete: bool) -> None:
        """Borra el archivo si se envio entero, o lo libera para otro intento.

        Args:
            jobId: Trabajo.
            isComplete: True si se envio hasta el ultimo byte.
        """
        with self.lock:
            job = self.jobs.get(jobId)
            if job is None:
                return
            job.isTransferring = False
            if isComplete:
                self.removeJob(job)
            else:
                # Conserva la caducidad original: reintentar no alarga la vida del archivo.
                self.renewLease(job)
        logger.info("Trabajo %s: transferencia %s", jobId, "completada" if isComplete else "interrumpida")

    def makeSpace(self, neededBytes: int) -> bool:
        """Comprueba el espacio y, si falta, expulsa los videos listos mas antiguos.

        Args:
            neededBytes: Espacio que se va a ocupar ademas del actual.

        Returns:
            True si hay sitio.
        """
        with self.lock:
            candidates = [
                cleanup.EvictionCandidate(job.jobId, job.readyAt)
                for job in self.jobs.values()
                if job.status == JobStatus.ready and not job.isTransferring
            ]
        return cleanup.makeSpace(
            candidates,
            self.evict,
            lambda: cleanup.hasSpace(
                self.settings.downloadDir, self.settings.maxTmpBytes, self.settings.minFreeBytes, neededBytes
            ),
        )

    def evict(self, jobId: str) -> None:
        """Borra un video listo, salvo que haya empezado a enviarse.

        Args:
            jobId: Trabajo.
        """
        with self.lock:
            job = self.jobs.get(jobId)
            if job and not job.isTransferring:
                self.removeJob(job)

    def removeJob(self, job: Job, shouldDeleteFiles: bool = True) -> None:
        """Olvida un trabajo y borra sus archivos. Requiere el lock.

        Args:
            job: Trabajo.
            shouldDeleteFiles: False si su hilo todavia usa la carpeta.
        """
        self.jobs.pop(job.jobId, None)
        self.onJobRemoved(job.jobId)
        if shouldDeleteFiles:
            cleanup.removeFolder(job.folder)

    def renewLease(self, job: Job) -> None:
        """Actualiza hasta cuando debe respetar el worker la carpeta de un trabajo.

        Args:
            job: Trabajo con carpeta en disco.
        """
        isIdle = job.status == JobStatus.ready and not job.isTransferring
        expiresAt = (
            job.readyAt + self.settings.fileTtlSeconds if isIdle else self.clock() + cleanup.activeLeaseSeconds
        )
        try:
            cleanup.setLease(job.folder, expiresAt)
        except OSError as error:
            logger.warning("No se pudo renovar la reserva de %s: %s", job.jobId, error)

    def runQueue(self) -> None:
        """Procesa trabajos hasta que se detiene el servidor."""
        while True:
            job = self.pendingJobs.get()
            if job is None or self.stopEvent.is_set():
                return
            self.runJob(job)

    def runJob(self, job: Job) -> None:
        """Descarga un video y deja el trabajo listo o en error.

        Args:
            job: Trabajo sacado de la cola.
        """
        with self.lock:
            if job.cancelEvent.is_set():
                return
            job.status = JobStatus.downloading
        try:
            job.folder.mkdir()
            self.renewLease(job)
            filePath = self.downloader.download(
                job.video.url, job.quality, job.folder, JobObserver(self, job), job.cancelEvent
            )
            self.markReady(job, filePath)
        except DownloadCancelled:
            cleanup.removeFolder(job.folder)
        except DownloadError as error:
            self.markFailed(job, str(error))
        except Exception:
            # Un fallo imprevisto no debe dejar el hilo muerto ni la cola parada.
            logger.exception("Error inesperado en el trabajo %s", job.jobId)
            self.markFailed(job, "Error inesperado en el servidor. Revisa sus logs.")

    def markReady(self, job: Job, filePath: Path) -> None:
        """Marca un trabajo como listo y empieza a contar su caducidad.

        Args:
            job: Trabajo.
            filePath: Archivo descargado.

        Raises:
            DownloadCancelled: Si se cancelo justo al terminar.
        """
        with self.lock:
            if job.cancelEvent.is_set():
                raise DownloadCancelled
            job.sizeBytes = filePath.stat().st_size
            job.filePath = filePath
            job.percent = 100.0
            job.readyAt = self.clock()
            job.status = JobStatus.ready
            self.renewLease(job)
        logger.info("Trabajo %s listo (%d bytes)", job.jobId, job.sizeBytes)

    def markFailed(self, job: Job, errorMessage: str) -> None:
        """Marca un trabajo como fallido y borra sus archivos al instante.

        Args:
            job: Trabajo.
            errorMessage: Mensaje para el usuario.
        """
        cleanup.removeFolder(job.folder)
        with self.lock:
            job.errorMessage = errorMessage
            job.finishedAt = self.clock()
            job.status = JobStatus.error
        logger.warning("Trabajo %s fallido: %s", job.jobId, errorMessage)

    def runMaintenance(self) -> None:
        """Ejecuta el mantenimiento periodico hasta que se detiene el servidor."""
        while not self.stopEvent.wait(maintenanceSeconds):
            try:
                self.maintain()
            except Exception:
                logger.exception("Error en el mantenimiento")

    def maintain(self) -> None:
        """Renueva las reservas en uso y olvida los trabajos caducados."""
        with self.lock:
            for job in list(self.jobs.values()):
                isExpired = job.status == JobStatus.ready and (
                    self.clock() >= job.readyAt + self.settings.fileTtlSeconds
                )
                isOldFailure = job.status == JobStatus.error and (
                    self.clock() >= job.finishedAt + failedJobSeconds
                )
                if job.isTransferring or job.status in runningStatuses:
                    self.renewLease(job)
                elif isExpired or isOldFailure:
                    self.removeJob(job)
