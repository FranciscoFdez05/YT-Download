"""Tareas en segundo plano: limpieza de temporales y actualizacion de yt-dlp.

Es un proceso aparte de la API, con la misma imagen. No conoce los trabajos, que estan en
la memoria de la API: decide que borrar por las reservas que esta deja en disco.
"""

import logging
import signal
import threading
import time
from pathlib import Path

from .cleanup import sweepExpired
from .config import configureLogging, loadSettings
from .ytdlpUpdater import UpdateError, YtDlpUpdater, overrideFolderName

sweepSeconds = 60
updateIntervalSeconds = 24 * 60 * 60
updateStartDelaySeconds = 60
heartbeatName = "worker.heartbeat"
lastCheckName = "ytdlpLastCheck"

logger = logging.getLogger("worker")


def isUpdateDue(dataDir: Path, now: float) -> bool:
    """Dice si ha pasado un dia desde la ultima comprobacion.

    La fecha se guarda en disco para que reiniciar el contenedor no repita la consulta.

    Args:
        dataDir: Carpeta de datos persistentes.
        now: Instante actual.

    Returns:
        True si toca comprobar.
    """
    try:
        elapsedSeconds = now - (dataDir / lastCheckName).stat().st_mtime
    except FileNotFoundError:
        return True
    # Sin reloj de hardware, una Raspberry puede haber arrancado con la fecha adelantada.
    return elapsedSeconds >= updateIntervalSeconds or elapsedSeconds < 0


def runUpdates(dataDir: Path, stopEvent: threading.Event) -> None:
    """Actualiza yt-dlp una vez al dia hasta que se detiene el worker.

    Args:
        dataDir: Carpeta de datos persistentes.
        stopEvent: Se activa al parar.
    """
    updater = YtDlpUpdater(dataDir)
    while not stopEvent.wait(updateStartDelaySeconds):
        try:
            if isUpdateDue(dataDir, time.time()):
                # Antes de intentarlo: un fallo tampoco debe repetirse cada minuto.
                (dataDir / lastCheckName).touch()
                updater.update()
        except UpdateError as error:
            logger.error("%s", error)
        except Exception:
            logger.exception("Error inesperado al actualizar yt-dlp")


def main() -> None:
    """Arranca el worker y no termina hasta recibir una señal."""
    settings = loadSettings(requireToken=False)
    configureLogging(settings.logsDir, "worker.log")
    stopEvent = threading.Event()
    for signalNumber in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signalNumber, lambda *_: stopEvent.set())

    if settings.autoUpdateYtDlp:
        # En un hilo: instalar puede tardar minutos y la limpieza no puede esperar.
        threading.Thread(target=runUpdates, args=(settings.dataDir, stopEvent), daemon=True).start()
    else:
        logger.info("Actualizacion automatica desactivada. Se respeta lo que haya en %s", overrideFolderName)

    logger.info("Worker en marcha")
    while True:
        try:
            sweepExpired(settings.downloadDir)
            # Solo tras una limpieza correcta: el healthcheck mira esta fecha.
            (settings.dataDir / heartbeatName).touch()
        except OSError:
            logger.exception("Error en la limpieza")
        if stopEvent.wait(sweepSeconds):
            return


if __name__ == "__main__":
    main()
