"""Consulta en GitHub si hay una version mas nueva que la instalada. No actualiza nada."""

import http.client
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from .config import appVersion, updateBranch, updateRepository

versionPath = "server/app/config.py"
changelogPath = "CHANGELOG.md"
githubTimeoutSeconds = 10
# Por si la URL acaba sirviendo otra cosa: no se carga en memoria lo que mande.
maxResponseBytes = 256 * 1024
maxNotesCharacters = 8000

# GitHub admite 60 consultas por hora y direccion IP sin identificarse.
successCacheSeconds = 6 * 3600
failureCacheSeconds = 600
forcedCacheSeconds = 20

versionPattern = re.compile(r'^appVersion = "(\d+\.\d+\.\d+)"', re.MULTILINE)
sectionPattern = re.compile(r"^## \[(\d+\.\d+\.\d+)\].*$", re.MULTILINE)

logger = logging.getLogger("update")


def fetchRepositoryFile(path: str) -> str:
    """Descarga un archivo de la rama que instala docker-update.sh.

    Se usa la API y no raw.githubusercontent.com, que guarda cada archivo cinco minutos y
    justo despues de publicar devolveria la version anterior.

    Args:
        path: Ruta dentro del repositorio.

    Returns:
        Contenido del archivo.

    Raises:
        OSError: Si GitHub no responde o devuelve un error.
    """
    request = urllib.request.Request(
        f"https://api.github.com/repos/{updateRepository}/contents/{path}?ref={updateBranch}",
        headers={"Accept": "application/vnd.github.raw", "User-Agent": "YT-Download"},
    )
    with urllib.request.urlopen(request, timeout=githubTimeoutSeconds) as response:
        return response.read(maxResponseBytes).decode("utf-8", errors="replace")


def parseVersion(version: str) -> tuple[int, ...]:
    """Convierte "1.10.0" en (1, 10, 0), que se ordena como numero y no como texto."""
    return tuple(int(part) for part in version.split("."))


def extractNotes(changelog: str, installedVersion: str) -> str:
    """Extrae las novedades posteriores a una version.

    Args:
        changelog: Contenido de CHANGELOG.md, con lo mas reciente arriba.
        installedVersion: Version instalada.

    Returns:
        Las secciones nuevas, o una cadena vacia si no hay ninguna.
    """
    text = changelog.replace("\r\n", "\n")
    sections = list(sectionPattern.finditer(text))
    if not sections:
        return ""
    installed = parseVersion(installedVersion)
    endPosition = next(
        (section.start() for section in sections if parseVersion(section[1]) <= installed), len(text)
    )
    return text[sections[0].start():endPosition].strip()[:maxNotesCharacters]


def describeError(error: Exception) -> str:
    """Explica en español por que ha fallado la consulta."""
    if isinstance(error, urllib.error.HTTPError):
        if error.code in {403, 429}:
            return "GitHub limita las consultas ahora mismo. Prueba más tarde."
        return f"GitHub respondió con un error ({error.code})."
    return "No se pudo conectar con GitHub."


class RemoteVersionChecker:
    """Recuerda la version publicada, para no preguntar a GitHub en cada visita al panel."""

    def __init__(
        self,
        fetchFile: Callable[[str], str] = fetchRepositoryFile,
        installedVersion: str = appVersion,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Crea el comprobador.

        Args:
            fetchFile: Descarga un archivo del repositorio. Sustituible en los tests.
            installedVersion: Version en marcha.
            clock: Reloj en segundos.
        """
        self.fetchFile = fetchFile
        self.installedVersion = installedVersion
        self.clock = clock
        # Dos pestañas abiertas a la vez hacen una sola consulta.
        self.lock = threading.Lock()
        self.result: dict[str, Any] | None = None
        self.checkedAt = 0.0

    def check(self, isForced: bool = False) -> dict[str, Any]:
        """Compara la version instalada con la publicada.

        Args:
            isForced: True para preguntar aunque la respuesta guardada siga siendo reciente.

        Returns:
            Versiones, novedades y, si ha fallado, el error. "hasUpdate" es None cuando no se
            sabe, que no es lo mismo que estar al dia.
        """
        with self.lock:
            if self.result is None or self.clock() - self.checkedAt >= self.getCacheSeconds(isForced):
                self.result = self.query()
                self.checkedAt = self.clock()
            return self.result

    def getCacheSeconds(self, isForced: bool) -> int:
        """Devuelve cuanto vale la respuesta guardada. Un fallo se recuerda menos."""
        if isForced:
            return forcedCacheSeconds
        return failureCacheSeconds if self.result and self.result["error"] else successCacheSeconds

    def query(self) -> dict[str, Any]:
        """Pregunta a GitHub. Los fallos se devuelven en "error"."""
        result: dict[str, Any] = {
            "installedVersion": self.installedVersion,
            "publishedVersion": None,
            "hasUpdate": None,
            "notes": "",
            "error": None,
        }
        try:
            match = versionPattern.search(self.fetchFile(versionPath))
        except (OSError, http.client.HTTPException) as error:
            logger.warning("No se pudo consultar la version publicada: %s", error)
            return {**result, "error": describeError(error)}
        if not match:
            return {**result, "error": "La respuesta de GitHub no contiene ninguna versión."}
        hasUpdate = parseVersion(match[1]) > parseVersion(self.installedVersion)
        return {
            **result,
            "publishedVersion": match[1],
            "hasUpdate": hasUpdate,
            "notes": self.readNotes() if hasUpdate else "",
        }

    def readNotes(self) -> str:
        """Lee las novedades. Si falla se puede actualizar igual, asi que no es un error."""
        try:
            return extractNotes(self.fetchFile(changelogPath), self.installedVersion)
        except (OSError, http.client.HTTPException) as error:
            logger.warning("No se pudieron leer las novedades: %s", error)
            return ""
