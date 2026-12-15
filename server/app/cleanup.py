"""Gestion de la carpeta temporal: caducidad, huerfanos y limites de espacio.

La API y el worker son procesos distintos y el estado de los trabajos vive en la memoria
de la API. Se coordinan con un archivo de reserva (lease) en cada carpeta, cuya fecha de
modificacion es el instante hasta el que hay que conservarla:

- Mientras descarga o transfiere, la API la renueva cada poco.
- Cuando el video esta listo, la fija en el momento en que caduca.
- Si la API muere, deja de renovarla y el worker borra la carpeta al vencer.
"""

import logging
import os
import re
import shutil
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

leaseName = ".lease"
# Lo que sobrevive una carpeta sin renovar. Amplio frente a la renovacion, que es cada 30 s.
activeLeaseSeconds = 600
# Solo se borran carpetas con nombre de trabajo: si DOWNLOAD_DIR apunta por error a una
# carpeta con otros archivos, no se tocan.
jobFolderPattern = re.compile(r"[0-9a-f]{32}")

logger = logging.getLogger("cleanup")


@dataclass(frozen=True)
class EvictionCandidate:
    """Video listo que se puede sacrificar para hacer sitio."""

    jobId: str
    readyAt: float


def setLease(jobFolder: Path, expiresAt: float) -> None:
    """Fija hasta cuando hay que conservar una carpeta.

    Args:
        jobFolder: Carpeta del trabajo.
        expiresAt: Instante de caducidad, en segundos desde la epoca.
    """
    leasePath = jobFolder / leaseName
    leasePath.touch()
    os.utime(leasePath, (expiresAt, expiresAt))


def getLeaseExpiration(jobFolder: Path) -> float:
    """Devuelve hasta cuando hay que conservar una carpeta.

    Args:
        jobFolder: Carpeta del trabajo.

    Returns:
        Instante de caducidad. Sin reserva se concede un margen desde que se creo, porque
        la API puede estar a punto de escribirla.
    """
    try:
        return (jobFolder / leaseName).stat().st_mtime
    except FileNotFoundError:
        return jobFolder.stat().st_mtime + activeLeaseSeconds


def listJobFolders(downloadDir: Path) -> list[Path]:
    """Lista las carpetas de trabajos.

    Args:
        downloadDir: Carpeta temporal.

    Returns:
        Carpetas con nombre de trabajo. Los enlaces simbolicos se ignoran.
    """
    return [
        entry
        for entry in downloadDir.iterdir()
        if jobFolderPattern.fullmatch(entry.name) and entry.is_dir() and not entry.is_symlink()
    ]


def removeFolder(jobFolder: Path) -> bool:
    """Borra una carpeta de trabajo con todo su contenido, incluidos los .part.

    Args:
        jobFolder: Carpeta del trabajo.

    Returns:
        True si ya no existe.
    """
    try:
        shutil.rmtree(jobFolder)
    except FileNotFoundError:
        # La API y el worker pueden coincidir borrando la misma carpeta.
        return not jobFolder.exists()
    except OSError as error:
        logger.error("No se pudo borrar %s: %s", jobFolder.name, error)
        return False
    return True


def sweepAll(downloadDir: Path) -> int:
    """Borra todas las carpetas de trabajos. Se usa al arrancar la API.

    El estado esta en memoria, asi que tras un reinicio ninguna tiene dueño.

    Args:
        downloadDir: Carpeta temporal.

    Returns:
        Numero de carpetas borradas.
    """
    removedCount = sum(removeFolder(jobFolder) for jobFolder in listJobFolders(downloadDir))
    if removedCount:
        logger.info("Limpieza de arranque: %d carpetas huerfanas borradas", removedCount)
    return removedCount


def sweepExpired(downloadDir: Path, now: float | None = None) -> int:
    """Borra las carpetas cuya reserva ha vencido: videos sin recoger y huerfanos.

    Args:
        downloadDir: Carpeta temporal.
        now: Instante actual, sustituible en los tests.

    Returns:
        Numero de carpetas borradas.
    """
    currentTime = time.time() if now is None else now
    removedCount = 0
    for jobFolder in listJobFolders(downloadDir):
        try:
            isExpired = getLeaseExpiration(jobFolder) <= currentTime
        except FileNotFoundError:
            continue
        if isExpired and removeFolder(jobFolder):
            removedCount += 1
    if removedCount:
        logger.info("Limpieza periodica: %d carpetas caducadas borradas", removedCount)
    return removedCount


def getFolderBytes(folder: Path) -> int:
    """Suma el tamaño de los archivos de una carpeta y sus subcarpetas.

    Args:
        folder: Carpeta que medir.

    Returns:
        Tamaño en bytes.
    """
    totalBytes = 0
    for parentPath, _, fileNames in os.walk(folder):
        for fileName in fileNames:
            try:
                totalBytes += os.lstat(os.path.join(parentPath, fileName)).st_size
            except FileNotFoundError:
                # yt-dlp renombra y borra archivos mientras se mide.
                continue
    return totalBytes


def hasSpace(downloadDir: Path, maxTmpBytes: int, minFreeBytes: int, neededBytes: int = 0) -> bool:
    """Comprueba el limite de la carpeta temporal y el espacio libre del disco.

    Args:
        downloadDir: Carpeta temporal.
        maxTmpBytes: Tamaño maximo de la carpeta.
        minFreeBytes: Espacio que debe quedar libre en el disco.
        neededBytes: Espacio que se va a ocupar ademas del actual.

    Returns:
        True si cabe.
    """
    freeBytes = shutil.disk_usage(downloadDir).free
    return (
        getFolderBytes(downloadDir) + neededBytes <= maxTmpBytes
        and freeBytes - neededBytes >= minFreeBytes
    )


def makeSpace(
    candidates: Iterable[EvictionCandidate], evict: Callable[[str], None], checkSpace: Callable[[], bool]
) -> bool:
    """Expulsa videos listos, del mas antiguo al mas reciente, hasta que haya sitio.

    Args:
        candidates: Videos que se pueden borrar.
        evict: Borra el video con el ID indicado.
        checkSpace: Dice si ya hay sitio. Se consulta tras cada borrado para no expulsar de mas.

    Returns:
        True si al final hay sitio.
    """
    if checkSpace():
        return True
    for candidate in sorted(candidates, key=lambda item: item.readyAt):
        logger.warning("Falta espacio: se expulsa el video listo mas antiguo (%s)", candidate.jobId)
        evict(candidate.jobId)
        if checkSpace():
            return True
    return False
