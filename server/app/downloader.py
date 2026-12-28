"""Ejecucion de yt-dlp: argumentos, progreso, limites y errores en español."""

import json
import logging
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .cleanup import getFolderBytes
from .config import Settings
from .ytdlpUpdater import buildEnvironment, getActiveOverride

qualityFormats = {
    "best": "bestvideo*+bestaudio/best",
    "1080": "bestvideo*[height<=1080]+bestaudio/best[height<=1080]",
    "720": "bestvideo*[height<=720]+bestaudio/best[height<=720]",
    "480": "bestvideo*[height<=480]+bestaudio/best[height<=480]",
    "audio": "bestaudio[ext=m4a]/bestaudio/best",
}

socketTimeoutSeconds = 30
downloadTimeoutSeconds = 4 * 60 * 60
limitCheckSeconds = 2
killTimeoutSeconds = 10
maxErrorLines = 40

metadataTemplate = (
    'before_dl:{"type":"metadata","title":%(title)j,"bytes":%(filesize,filesize_approx)j}'
)
fileTemplate = 'after_move:{"type":"file","path":%(filepath)j}'
progressTemplate = (
    'download:{"type":"progress","downloaded":%(progress.downloaded_bytes)j,'
    '"total":%(progress.total_bytes,progress.total_bytes_estimate)j,"file":%(progress.filename)j}'
)
postprocessTemplate = 'postprocess:{"type":"postprocess","name":%(progress.postprocessor)j}'

# Fragmentos de error de yt-dlp, en minusculas, y su mensaje. Se usa el primero que coincida.
ytDlpErrorMessages = (
    (("not a bot",), "YouTube pide verificar que no eres un bot. Inténtalo más tarde."),
    (("confirm your age", "age-restricted"), "El video tiene restricción de edad."),
    (("private video",), "El video es privado."),
    (("members-only", "available to this channel's members"), "El video es solo para miembros del canal."),
    (("premieres in", "live event will begin"), "El video todavía no se ha estrenado."),
    (("your country",), "El video no está disponible en el país del servidor."),
    (("drm protected",), "El video está protegido con DRM y no se puede descargar."),
    (("http error 429", "too many requests"), "YouTube ha limitado las peticiones del servidor. Espera un rato."),
    (("http error 403", "requested format"),
     "YouTube rechazó la descarga. Puede que yt-dlp esté anticuado: actualízalo en el servidor."),
    (("video unavailable", "video is unavailable", "not available", "has been removed"), "El video no está disponible."),
    (("no space left",), "No queda espacio en el disco del servidor."),
    (("getaddrinfo", "failed to resolve", "timed out", "connection", "network is unreachable"),
     "Fallo de red del servidor al conectar con YouTube."),
    (("ffmpeg", "postprocessing"), "ffmpeg falló al procesar el video."),
)

logger = logging.getLogger("downloader")


class DownloadError(Exception):
    """Error previsto cuyo texto se muestra tal cual al usuario."""


class DownloadCancelled(Exception):
    """El usuario ha cancelado la descarga o el servidor se esta cerrando."""


class DownloadObserver(Protocol):
    """Quien sigue una descarga. Cualquier metodo puede lanzar DownloadError para detenerla."""

    def onMetadata(self, title: str | None, expectedBytes: int | None) -> None:
        """Se conocen el titulo y el tamaño previsto."""

    def onProgress(self, percent: float) -> None:
        """Avanza la descarga."""

    def onMerging(self) -> None:
        """Termina la descarga y empieza el procesado con ffmpeg."""

    def checkLimits(self) -> None:
        """Se llama cada pocos segundos para comprobar el espacio."""


@dataclass
class ProgressTracker:
    """Combina el avance de los archivos de video y audio en un unico porcentaje."""

    expectedBytes: int | None = None
    finishedBytes: int = 0
    currentFile: str | None = None
    currentBytes: int = 0
    percent: float = 0.0

    def update(self, fileName: str | None, downloadedBytes: int | None, totalBytes: int | None) -> float:
        """Incorpora un aviso de progreso.

        Args:
            fileName: Archivo que se esta descargando.
            downloadedBytes: Bytes descargados de ese archivo.
            totalBytes: Tamaño de ese archivo, si se conoce.

        Returns:
            Porcentaje total. Nunca retrocede y no llega a 100 hasta que el video esta listo.
        """
        if fileName != self.currentFile:
            self.finishedBytes += self.currentBytes
            self.currentFile, self.currentBytes = fileName, 0
        self.currentBytes = int(downloadedBytes or 0)
        overallBytes = self.expectedBytes or totalBytes
        if overallBytes:
            currentPercent = 100 * (self.finishedBytes + self.currentBytes) / overallBytes
            self.percent = min(99.0, max(self.percent, currentPercent))
        return self.percent


def buildCommand(settings: Settings, url: str, quality: str, jobFolder: Path) -> list[str]:
    """Construye los argumentos de yt-dlp.

    Args:
        settings: Configuracion del servidor.
        url: URL canonica ya validada.
        quality: Clave de qualityFormats.
        jobFolder: Carpeta del trabajo.

    Returns:
        Lista de argumentos para subprocess, que nunca pasa por un shell.
    """
    command = [
        sys.executable, "-P", "-m", "yt_dlp",
        "--ignore-config",
        "--no-playlist",
        # El componente yt-dlp-ejs viene en la imagen: nada de codigo descargado en caliente.
        "--no-remote-components",
        # yt-dlp usa el primero disponible: Deno en arm64 y amd64, QuickJS en armv7.
        "--js-runtimes", "deno",
        "--js-runtimes", "quickjs",
        "--format", qualityFormats[quality],
        # Un directo se grabaria hasta que terminase.
        "--match-filters", f"!is_live & duration<=?{settings.maxVideoMinutes * 60}",
        "--max-filesize", str(settings.maxFilesizeBytes),
        "--socket-timeout", str(socketTimeoutSeconds),
        "--cache-dir", os.path.join(os.environ.get("TMPDIR") or "/tmp", "ytDlpCache"),
        "--paths", str(jobFolder),
        # En bytes, porque el limite de un nombre de archivo en Linux son 255 bytes.
        "--output", "%(title).150B [%(id)s].%(ext)s",
        # El archivo acabara en el PC de quien lo pide, que puede ser Windows.
        "--windows-filenames",
        "--no-mtime",
        "--encoding", "utf-8",
        "--quiet", "--no-warnings", "--no-simulate", "--progress", "--newline",
        "--print", metadataTemplate,
        "--print", fileTemplate,
        "--progress-template", progressTemplate,
        "--progress-template", postprocessTemplate,
    ]
    if quality == "audio":
        command += ["--extract-audio", "--audio-format", "m4a"]
    else:
        command += ["--merge-output-format", "mp4"]
    return [*command, "--", url]


def translateYtDlpError(outputLines: list[str]) -> str:
    """Convierte la salida de error de yt-dlp en un mensaje en español.

    Args:
        outputLines: Lineas de salida que no son avisos de progreso.

    Returns:
        Mensaje conocido, o uno generico si no se reconoce el error.
    """
    # Solo lineas ERROR: otras pueden mencionar ffmpeg o la red sin ser la causa.
    errorText = "\n".join(line for line in outputLines if line.startswith("ERROR:")).lower()
    for errorFragments, message in ytDlpErrorMessages:
        if any(fragment in errorText for fragment in errorFragments):
            return message
    return "yt-dlp no pudo descargar el video. Revisa los logs del servidor."


def killProcessTree(process: subprocess.Popen[str]) -> None:
    """Termina yt-dlp y los procesos que haya lanzado, como ffmpeg o Deno.

    Args:
        process: Proceso creado con su propio grupo.
    """
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        process.kill()
    try:
        process.wait(timeout=killTimeoutSeconds)
    except subprocess.TimeoutExpired:
        logger.error("Un proceso de yt-dlp no termina")


class Downloader:
    """Descarga un video en la carpeta de su trabajo."""

    def __init__(self, settings: Settings) -> None:
        """Crea el descargador.

        Args:
            settings: Configuracion del servidor.
        """
        self.settings = settings

    def updateSettings(self, settings: Settings) -> None:
        """Cambia los limites en marcha.

        Args:
            settings: Configuracion nueva.
        """
        self.settings = settings

    def download(
        self, url: str, quality: str, jobFolder: Path, observer: DownloadObserver, cancelEvent: threading.Event
    ) -> Path:
        """Descarga un video y espera a que termine.

        Args:
            url: URL canonica ya validada.
            quality: Clave de qualityFormats.
            jobFolder: Carpeta del trabajo, ya creada.
            observer: Recibe el avance y puede detener la descarga.
            cancelEvent: Al activarse, detiene la descarga.

        Returns:
            Ruta del archivo final.

        Raises:
            DownloadError: Si yt-dlp falla o se supera un limite.
            DownloadCancelled: Si se activa cancelEvent.
        """
        process = subprocess.Popen(
            buildCommand(self.settings, url, quality, jobFolder),
            env=buildEnvironment(getActiveOverride(self.settings.dataDir)),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            # Con --quiet, yt-dlp anuncia la fusion por stderr.
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            # Grupo propio, para poder terminar tambien a sus hijos.
            start_new_session=True,
        )
        try:
            return self.followProcess(process, jobFolder, observer, cancelEvent)
        finally:
            # Incondicional: si yt-dlp muere, ffmpeg podria seguir escribiendo.
            killProcessTree(process)

    def followProcess(
        self,
        process: subprocess.Popen[str],
        jobFolder: Path,
        observer: DownloadObserver,
        cancelEvent: threading.Event,
    ) -> Path:
        """Lee la salida de yt-dlp hasta que termina, vigilando limites y cancelacion.

        Args:
            process: Proceso de yt-dlp.
            jobFolder: Carpeta del trabajo.
            observer: Recibe el avance.
            cancelEvent: Al activarse, detiene la descarga.

        Returns:
            Ruta del archivo final.

        Raises:
            DownloadError: Si yt-dlp falla o se supera un limite.
            DownloadCancelled: Si se activa cancelEvent.
        """
        # Un hilo lee la salida para que una descarga muda no impida cancelar.
        lineQueue: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=readLines, args=(process, lineQueue), daemon=True).start()

        tracker = ProgressTracker()
        otherLines: deque[str] = deque(maxlen=maxErrorLines)
        finalPath: Path | None = None
        isMerging = False
        startedAt = lastCheckAt = time.monotonic()

        while True:
            if cancelEvent.is_set():
                raise DownloadCancelled
            now = time.monotonic()
            if now - startedAt > downloadTimeoutSeconds:
                raise DownloadError("La descarga superó el tiempo máximo.")
            if now - lastCheckAt >= limitCheckSeconds:
                lastCheckAt = now
                observer.checkLimits()
                # Al fusionar conviven las pistas y el resultado: ocupa el doble sin pasarse.
                if not isMerging and getFolderBytes(jobFolder) > self.settings.maxFilesizeBytes:
                    raise self.createSizeError()
            try:
                line = lineQueue.get(timeout=0.5)
            except queue.Empty:
                continue
            if line is None:
                break

            event = parseEvent(line)
            if event is None:
                otherLines.append(line)
            elif event["type"] == "metadata":
                tracker.expectedBytes = toInteger(event.get("bytes"))
                if (tracker.expectedBytes or 0) > self.settings.maxFilesizeBytes:
                    raise self.createSizeError()
                observer.onMetadata(event.get("title"), tracker.expectedBytes)
            elif event["type"] == "progress":
                observer.onProgress(
                    tracker.update(event.get("file"), toInteger(event.get("downloaded")), toInteger(event.get("total")))
                )
            elif event["type"] == "postprocess":
                isMerging = True
                observer.onMerging()
            elif event["type"] == "file":
                finalPath = Path(str(event.get("path")))

        returnCode = process.wait(timeout=killTimeoutSeconds)
        if otherLines:
            logger.warning("Salida de yt-dlp: %s", " | ".join(otherLines)[-1000:])
        if returnCode != 0:
            raise DownloadError(translateYtDlpError(list(otherLines)))
        return self.checkFinalFile(finalPath, jobFolder)

    def checkFinalFile(self, finalPath: Path | None, jobFolder: Path) -> Path:
        """Comprueba el archivo que ha dejado yt-dlp.

        Args:
            finalPath: Ruta indicada por yt-dlp, si indico alguna.
            jobFolder: Carpeta del trabajo.

        Returns:
            Ruta del archivo.

        Raises:
            DownloadError: Si no hay archivo o es demasiado grande.
        """
        if finalPath is None:
            # yt-dlp termina sin error cuando un filtro descarta el video.
            raise DownloadError(
                f"El video es un directo, dura más de {self.settings.maxVideoMinutes} minutos "
                f"o supera los {self.settings.maxFilesizeBytes // 1024**2} MB permitidos."
            )
        if not finalPath.is_file() or finalPath.resolve().parent != jobFolder.resolve():
            raise DownloadError("yt-dlp terminó, pero no dejó ningún archivo.")
        if finalPath.stat().st_size > self.settings.maxFilesizeBytes:
            raise self.createSizeError()
        return finalPath

    def createSizeError(self) -> DownloadError:
        """Crea el error de video demasiado grande.

        Returns:
            Error con el limite configurado.
        """
        return DownloadError(f"El video supera el tamaño máximo de {self.settings.maxFilesizeBytes // 1024**2} MB.")


def readLines(process: subprocess.Popen[str], lineQueue: "queue.Queue[str | None]") -> None:
    """Pasa la salida de un proceso a una cola y la cierra con None.

    Args:
        process: Proceso con stdout redirigido.
        lineQueue: Cola de destino.
    """
    try:
        for line in process.stdout or ():
            if line.strip():
                lineQueue.put(line.strip())
    except ValueError:
        # El proceso se termino y la tuberia se cerro a mitad de lectura.
        pass
    finally:
        lineQueue.put(None)


def parseEvent(line: str) -> dict[str, Any] | None:
    """Interpreta una linea de salida como aviso en JSON.

    Args:
        line: Linea de yt-dlp.

    Returns:
        El aviso, o None si es texto normal.
    """
    if not line.startswith('{"type":'):
        return None
    try:
        return json.loads(line)
    except ValueError:
        return None


def toInteger(value: object) -> int | None:
    """Convierte un tamaño de yt-dlp, que puede ser decimal o faltar.

    Args:
        value: Valor del aviso.

    Returns:
        El entero, o None si no es un numero.
    """
    return int(value) if isinstance(value, (int, float)) else None
