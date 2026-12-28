"""Configuracion del servidor, leida una sola vez de las variables de entorno."""

import logging
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from logging.handlers import RotatingFileHandler
from pathlib import Path

# docker-up.sh y docker-update.sh leen esta linea para etiquetar la imagen.
appVersion = "1.2.0"

# De donde salen las versiones nuevas. Es la rama que descarga docker-update.sh.
updateRepository = "FranciscoFdez05/YT-Download"
updateBranch = "main"

minTokenLength = 32
bytesPerMegabyte = 1024 * 1024
bytesPerGigabyte = 1024 * bytesPerMegabyte
maxLogBytes = 2 * bytesPerMegabyte
logBackupCount = 2

# Chrome codifica los ID de extension con las letras de la "a" a la "p".
extensionIdPattern = re.compile(r"[a-p]{32}")


class ConfigError(Exception):
    """Configuracion ausente o no valida, con un mensaje para quien despliega."""


@dataclass(frozen=True)
class Settings:
    """Ajustes del servidor, con los tamaños en bytes y los tiempos en segundos."""

    # Fuera del repr para que nunca acabe en un log.
    apiToken: str = field(repr=False)
    allowedExtensionId: str
    downloadDir: Path
    dataDir: Path
    logsDir: Path
    maxTmpBytes: int
    minFreeBytes: int
    maxVideoMinutes: int
    maxFilesizeBytes: int
    maxConcurrentJobs: int
    maxQueue: int
    fileTtlSeconds: int
    ticketTtlSeconds: int
    rateLimitPerMinute: int
    autoUpdateYtDlp: bool
    # Como se llega al servidor desde fuera. Los puertos son los publicados por Docker.
    caddyMode: str
    bindAddress: str
    httpPort: int
    httpsPort: int
    # Vacia si no hay un Caddy que gestionar, como al ejecutar la API sin Docker.
    caddyAdminUrl: str


def readNumber(
    environment: Mapping[str, str], variableName: str, defaultValue: float, minimum: float, maximum: float
) -> float:
    """Lee un numero del entorno y comprueba su rango.

    Args:
        environment: Variables de entorno.
        variableName: Nombre de la variable.
        defaultValue: Valor si falta o esta vacia.
        minimum: Minimo admitido.
        maximum: Maximo admitido.

    Returns:
        El valor leido.

    Raises:
        ConfigError: Si no es un numero o esta fuera de rango.
    """
    rawValue = environment.get(variableName, "").strip()
    if not rawValue:
        return defaultValue
    try:
        value = float(rawValue)
    except ValueError as error:
        raise ConfigError(f"{variableName} debe ser un número, no '{rawValue}'.") from error
    # La comparacion encadenada tambien descarta "nan".
    if not minimum <= value <= maximum:
        raise ConfigError(f"{variableName} debe estar entre {minimum:g} y {maximum:g}.")
    return value


def applyStorageLimits(settings: Settings, source: Mapping[str, str]) -> Settings:
    """Cambia los limites que tambien se editan desde el panel.

    Args:
        settings: Configuracion de partida.
        source: Valores con los nombres de las variables de entorno. Si falta alguno se usa
            el de fabrica, salvo MAX_FILESIZE_MB, que conserva el de partida: los limites
            guardados por versiones anteriores del panel no lo incluyen.

    Returns:
        Configuracion con los limites nuevos.

    Raises:
        ConfigError: Si algun valor no es valido.
    """
    return replace(
        settings,
        maxTmpBytes=int(readNumber(source, "MAX_TMP_GB", 5, 0.1, 10000) * bytesPerGigabyte),
        minFreeBytes=int(readNumber(source, "MIN_FREE_GB", 2, 0, 10000) * bytesPerGigabyte),
        fileTtlSeconds=int(readNumber(source, "FILE_TTL_MINUTES", 30, 1, 1440) * 60),
        maxFilesizeBytes=int(
            readNumber(source, "MAX_FILESIZE_MB", settings.maxFilesizeBytes / bytesPerMegabyte, 1, 1000000)
            * bytesPerMegabyte
        ),
    )


def loadSettings(environment: Mapping[str, str] | None = None, requireToken: bool = True) -> Settings:
    """Construye la configuracion a partir del entorno.

    Args:
        environment: Variables de entorno. Por defecto, las del proceso.
        requireToken: El worker no atiende peticiones y no recibe el token.

    Returns:
        Configuracion validada.

    Raises:
        ConfigError: Si algun valor falta o no es valido.
    """
    source = os.environ if environment is None else environment

    apiToken = source.get("API_TOKEN", "").strip()
    if requireToken and len(apiToken) < minTokenLength:
        raise ConfigError("Falta API_TOKEN o es demasiado corto. Ejecuta ./docker-setup para generarlo.")

    allowedExtensionId = source.get("ALLOWED_EXTENSION_ID", "").strip()
    if not extensionIdPattern.fullmatch(allowedExtensionId):
        raise ConfigError("ALLOWED_EXTENSION_ID no es un ID de extensión válido (32 letras de la a a la p).")

    settings = Settings(
        apiToken=apiToken,
        allowedExtensionId=allowedExtensionId,
        downloadDir=Path(source.get("DOWNLOAD_DIR") or "/app/downloads"),
        dataDir=Path(source.get("DATA_DIR") or "/app/data"),
        logsDir=Path(source.get("LOGS_DIR") or "/app/logs"),
        maxTmpBytes=0,
        minFreeBytes=0,
        maxVideoMinutes=int(readNumber(source, "MAX_VIDEO_MINUTES", 120, 1, 1440)),
        maxFilesizeBytes=2048 * bytesPerMegabyte,
        maxConcurrentJobs=int(readNumber(source, "MAX_CONCURRENT_JOBS", 1, 1, 8)),
        maxQueue=int(readNumber(source, "MAX_QUEUE", 10, 1, 100)),
        fileTtlSeconds=0,
        ticketTtlSeconds=int(readNumber(source, "TICKET_TTL_SECONDS", 120, 10, 600)),
        rateLimitPerMinute=int(readNumber(source, "RATE_LIMIT_PER_MINUTE", 240, 10, 10000)),
        autoUpdateYtDlp=source.get("AUTO_UPDATE_YTDLP", "true").strip().lower() in {"1", "true", "yes", "si"},
        caddyMode=source.get("CADDY_MODE", "").strip() or "http",
        bindAddress=source.get("BIND_ADDRESS", "").strip(),
        httpPort=int(readNumber(source, "PORT", 5090, 1, 65535)),
        httpsPort=int(readNumber(source, "HTTPS_PORT", 5443, 1, 65535)),
        caddyAdminUrl=source.get("CADDY_ADMIN_URL", "").strip().rstrip("/"),
    )
    return applyStorageLimits(settings, source)


def configureLogging(logsDir: Path, fileName: str) -> None:
    """Envia los logs a la consola y a un archivo con tamaño limitado.

    Args:
        logsDir: Carpeta de logs.
        fileName: Nombre del archivo. La API y el worker usan uno cada uno, porque la
            rotacion no es segura entre procesos.
    """
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    try:
        handlers.append(
            RotatingFileHandler(
                logsDir / fileName, maxBytes=maxLogBytes, backupCount=logBackupCount, encoding="utf-8"
            )
        )
    except OSError:
        # Docker conserva la salida de consola: se puede trabajar sin el archivo.
        print("AVISO: no se puede escribir en la carpeta de logs.", file=sys.stderr)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        handlers=handlers,
        force=True,
    )
