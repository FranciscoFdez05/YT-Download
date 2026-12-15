"""Version activa de yt-dlp y su actualizacion sin reconstruir la imagen.

YouTube rompe yt-dlp cada pocas semanas. La version incluida en la imagen es el respaldo, y
encima se puede instalar otra mas reciente en data/ytdlpOverride:

    data/ytdlpOverride/active            nombre de la version en uso
    data/ytdlpOverride/2026.12.12/       paquetes instalados con pip --target

La version nueva se instala aparte, se comprueba que funciona y solo entonces se activa. Cada
descarga lanza yt-dlp en un proceso nuevo, asi que la toma sin reiniciar el servidor.

Uso manual, con los contenedores en marcha:
    docker compose exec worker python -m app.ytdlpUpdater
"""

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Any

pypiUrl = "https://pypi.org/pypi/yt-dlp/json"
overrideFolderName = "ytdlpOverride"
activeFileName = "active"
stagingPrefix = "staging-"
versionPattern = re.compile(r"\d+(\.\d+){2,3}")
ejsRequirementPattern = re.compile(r"yt-dlp-ejs\s*==\s*([0-9.]+)")

# Dependencias de yt-dlp[default] sin brotli ni pycryptodomex: no tienen paquete para armv7 y,
# al pedir el extra completo, pip acaba eligiendo un yt-dlp de 2021 que no lo declara.
companionPackages = ("requests", "urllib3", "certifi", "websockets", "mutagen")

pypiTimeoutSeconds = 30
pipTimeoutSeconds = 15 * 60
# La primera ejecucion compila todos los modulos, lento en una tarjeta SD.
versionTimeoutSeconds = 120

# Se importa tambien yt_dlp_ejs: sin el, yt-dlp carga pero YouTube no funciona.
versionCode = "import yt_dlp_ejs; from yt_dlp.version import __version__; print(__version__)"

# Unicas variables que hereda yt-dlp. El token de la API no es una de ellas.
inheritedVariables = ("PATH", "LANG", "TMPDIR", "DENO_DIR", "HOME", "SYSTEMROOT", "TEMP", "TMP")

logger = logging.getLogger("ytdlpUpdater")


class UpdateError(Exception):
    """No se pudo actualizar. La version anterior sigue en uso."""


def parseVersion(version: str) -> tuple[int, ...]:
    """Convierte una version de yt-dlp en una tupla comparable.

    Args:
        version: Version, como "2026.12.12". PyPI normaliza "2026.03.13" a "2026.3.13".

    Returns:
        Los numeros que la forman.

    Raises:
        ValueError: Si no tiene el formato esperado.
    """
    if not versionPattern.fullmatch(version):
        raise ValueError("Formato de versión de yt-dlp desconocido")
    return tuple(int(part) for part in version.split("."))


def getImageVersion() -> str:
    """Devuelve la version de yt-dlp instalada en la imagen.

    Returns:
        Version segun los metadatos del paquete.
    """
    return metadata.version("yt-dlp")


def getActiveOverride(dataDir: Path) -> Path | None:
    """Localiza la version de yt-dlp instalada sobre la de la imagen.

    Args:
        dataDir: Carpeta de datos persistentes.

    Returns:
        Carpeta que añadir a PYTHONPATH, o None si manda la de la imagen. Ocurre si no hay
        ninguna o si la imagen se ha reconstruido con una igual o mas reciente.
    """
    overrideDir = dataDir / overrideFolderName
    try:
        version = (overrideDir / activeFileName).read_text(encoding="utf-8").strip()
        isNewer = parseVersion(version) > parseVersion(getImageVersion())
    except (OSError, ValueError):
        return None
    versionDir = overrideDir / version
    return versionDir if isNewer and versionDir.is_dir() else None


def buildEnvironment(packageDir: Path | None) -> dict[str, str]:
    """Prepara el entorno minimo con el que se ejecuta yt-dlp.

    Args:
        packageDir: Carpeta con otra version de yt-dlp, o None para la de la imagen.

    Returns:
        Variables de entorno del proceso hijo.
    """
    environment = {name: os.environ[name] for name in inheritedVariables if name in os.environ}
    environment.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", PYTHONUNBUFFERED="1")
    if packageDir:
        environment["PYTHONPATH"] = str(packageDir)
    return environment


def readVersion(packageDir: Path | None) -> str:
    """Ejecuta yt-dlp para comprobar que carga y que version es.

    Args:
        packageDir: Carpeta con otra version de yt-dlp, o None para la de la imagen.

    Returns:
        Version que declara.

    Raises:
        UpdateError: Si no carga o no responde.
    """
    try:
        result = subprocess.run(
            # -P evita que la carpeta actual se cuele entre los modulos.
            [sys.executable, "-P", "-c", versionCode],
            env=buildEnvironment(packageDir),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=versionTimeoutSeconds,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise UpdateError("yt-dlp no responde") from error
    version = result.stdout.strip()
    if result.returncode != 0 or not versionPattern.fullmatch(version):
        raise UpdateError(f"yt-dlp no carga: {result.stderr.strip()[-300:]}")
    return version


def fetchLatestRelease() -> dict[str, Any]:
    """Consulta en PyPI la ultima version publicada de yt-dlp.

    Returns:
        Metadatos del paquete.

    Raises:
        UpdateError: Si PyPI no responde o la respuesta no es valida.
    """
    try:
        with urllib.request.urlopen(pypiUrl, timeout=pypiTimeoutSeconds) as response:
            return json.load(response)["info"]
    except (OSError, ValueError, KeyError) as error:
        raise UpdateError("no se pudo consultar PyPI") from error


def buildRequirements(releaseInfo: dict[str, Any]) -> list[str]:
    """Calcula que paquetes instalar para una version de yt-dlp.

    Args:
        releaseInfo: Metadatos de PyPI.

    Returns:
        Requisitos para pip, con la version de yt-dlp-ejs que exige ese yt-dlp.

    Raises:
        UpdateError: Si los metadatos no declaran una version reconocible.
    """
    version = str(releaseInfo.get("version", ""))
    if not versionPattern.fullmatch(version):
        raise UpdateError("PyPI devolvió una versión desconocida")
    for requirement in releaseInfo.get("requires_dist") or []:
        ejsMatch = ejsRequirementPattern.match(requirement)
        if ejsMatch:
            return [f"yt-dlp=={version}", f"yt-dlp-ejs=={ejsMatch[1]}", *companionPackages]
    raise UpdateError("PyPI no indica qué yt-dlp-ejs necesita esta versión")


def installPackages(requirements: list[str], targetDir: Path | None) -> None:
    """Instala paquetes con pip, sin compilar nada.

    Args:
        requirements: Requisitos para pip.
        targetDir: Carpeta de destino, o None para instalar en la imagen.

    Raises:
        UpdateError: Si pip falla.
    """
    command = [
        sys.executable, "-m", "pip", "install",
        "--no-cache-dir", "--disable-pip-version-check", "--no-input",
        # Compilar exigiria un compilador en la imagen y minutos de CPU en la Raspberry.
        "--only-binary", ":all:",
        "--upgrade",
    ]
    if targetDir:
        command += ["--target", str(targetDir)]
    try:
        result = subprocess.run(
            [*command, *requirements],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=pipTimeoutSeconds,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise UpdateError("pip no responde") from error
    if result.returncode != 0:
        raise UpdateError(f"pip falló: {result.stderr.strip()[-300:]}")


class YtDlpUpdater:
    """Mantiene la version de yt-dlp de data/ytdlpOverride."""

    def __init__(
        self,
        dataDir: Path,
        fetchRelease: Callable[[], dict[str, Any]] = fetchLatestRelease,
        install: Callable[[list[str], Path | None], None] = installPackages,
        readInstalledVersion: Callable[[Path | None], str] = readVersion,
    ) -> None:
        """Crea el actualizador.

        Args:
            dataDir: Carpeta de datos persistentes.
            fetchRelease: Consulta la ultima version. Sustituible en los tests.
            install: Instala paquetes en una carpeta.
            readInstalledVersion: Comprueba una instalacion y devuelve su version.
        """
        self.overrideDir = dataDir / overrideFolderName
        self.dataDir = dataDir
        self.fetchRelease = fetchRelease
        self.install = install
        self.readInstalledVersion = readInstalledVersion

    def update(self) -> str:
        """Instala la ultima version si es mas reciente que la que hay en uso.

        Si la instalacion o la comprobacion fallan, borra el override y vuelve a la version
        incluida en la imagen.

        Returns:
            Version en uso al terminar.

        Raises:
            UpdateError: Si no se pudo actualizar.
        """
        currentVersion = self.getCurrentVersion()
        # Sin red no hay nada que deshacer: el override actual sigue siendo valido.
        releaseInfo = self.fetchRelease()
        requirements = buildRequirements(releaseInfo)
        latestVersion = str(releaseInfo["version"])
        if parseVersion(latestVersion) <= parseVersion(currentVersion):
            logger.info("yt-dlp %s ya es la ultima version", currentVersion)
            return currentVersion

        logger.info("Actualizando yt-dlp de %s a %s", currentVersion, latestVersion)
        try:
            self.installOverride(latestVersion, requirements)
        except (UpdateError, OSError) as error:
            logger.error("Actualizacion de yt-dlp fallida, se vuelve a la de la imagen: %s", error)
            shutil.rmtree(self.overrideDir, ignore_errors=True)
            raise UpdateError(f"No se pudo instalar yt-dlp {latestVersion}: {error}") from error
        logger.info("yt-dlp %s activado", latestVersion)
        return latestVersion

    def getCurrentVersion(self) -> str:
        """Devuelve la version en uso, descartando un override que no funcione.

        Returns:
            Version en uso.
        """
        activeOverride = getActiveOverride(self.dataDir)
        if activeOverride is None:
            return self.readInstalledVersion(None)
        try:
            return self.readInstalledVersion(activeOverride)
        except UpdateError as error:
            logger.error("El yt-dlp actualizado no funciona, se vuelve al de la imagen: %s", error)
            shutil.rmtree(self.overrideDir, ignore_errors=True)
            return self.readInstalledVersion(None)

    def installOverride(self, version: str, requirements: list[str]) -> None:
        """Instala una version aparte, la comprueba y la activa.

        Args:
            version: Version que se instala.
            requirements: Requisitos para pip.

        Raises:
            UpdateError: Si falla la instalacion o la comprobacion.
            OSError: Si no se puede escribir en data.
        """
        self.overrideDir.mkdir(parents=True, exist_ok=True)
        previousOverride = getActiveOverride(self.dataDir)
        stagingDir = Path(tempfile.mkdtemp(prefix=stagingPrefix, dir=self.overrideDir))
        self.install(requirements, stagingDir)
        installedVersion = self.readInstalledVersion(stagingDir)
        if parseVersion(installedVersion) != parseVersion(version):
            raise UpdateError(f"se esperaba la {version} y se instaló la {installedVersion}")

        versionDir = self.overrideDir / version
        shutil.rmtree(versionDir, ignore_errors=True)
        stagingDir.rename(versionDir)
        # El cambio de nombre es atomico: una descarga nunca ve el archivo a medio escribir.
        temporaryActive = self.overrideDir / f"{activeFileName}.tmp"
        temporaryActive.write_text(version, encoding="utf-8")
        temporaryActive.replace(self.overrideDir / activeFileName)

        # La anterior se conserva hasta la siguiente vez, por si una descarga la esta usando.
        for entry in self.overrideDir.iterdir():
            if entry.is_dir() and entry not in (versionDir, previousOverride):
                shutil.rmtree(entry, ignore_errors=True)


def main() -> int:
    """Comprueba o actualiza yt-dlp desde la linea de comandos.

    Returns:
        Codigo de salida: 0 si todo ha ido bien.
    """
    parser = argparse.ArgumentParser(description="Comprueba o actualiza yt-dlp.")
    actionGroup = parser.add_mutually_exclusive_group()
    actionGroup.add_argument("--check", action="store_true", help="muestra la versión en uso y termina")
    actionGroup.add_argument("--image", action="store_true", help="actualiza la copia de la imagen (solo al construir)")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    dataDir = Path(os.environ.get("DATA_DIR") or "/app/data")
    try:
        if arguments.check:
            print(readVersion(getActiveOverride(dataDir)))
        elif arguments.image:
            installPackages(buildRequirements(fetchLatestRelease()), None)
            print(f"yt-dlp {readVersion(None)} incluido en la imagen.")
        else:
            print(f"yt-dlp en uso: {YtDlpUpdater(dataDir).update()}")
    except UpdateError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
