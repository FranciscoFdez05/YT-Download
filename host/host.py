#!/usr/bin/env python3
"""Host de Native Messaging que descarga videos de YouTube con yt-dlp.

El navegador lanza un proceso por descarga, le envia {"url": "..."} por stdin y
espera {"ok": bool, "message": str, "filePath": str | None} por stdout.
"""

import json
import logging
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import parse_qs, urlsplit

logPath = Path(__file__).resolve().parent / "host.log"
maxLogBytes = 1_000_000
# Una peticion solo contiene una URL: un tamaño mayor indica una entrada corrupta.
maxMessageBytes = 64 * 1024
downloadFolderName = "ytDlpMenu"
downloadTimeoutSeconds = 4 * 60 * 60
killTimeoutSeconds = 10
socketTimeoutSeconds = 30

youtubeHosts = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
shortUrlHost = "youtu.be"
videoIdPattern = re.compile(r"[A-Za-z0-9_-]{11}")

# GUID de la carpeta Descargas en el registro, valido aunque el usuario la haya movido.
windowsDownloadsGuid = "{374DE290-123F-4565-9164-39C4925E467B}"
windowsShellFoldersKey = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
windowsMachinePathKey = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
windowsUserPathKey = "Environment"

# Fragmentos de error de yt-dlp, en minusculas, y su mensaje. Se usa el primero que coincida.
ytDlpErrorMessages = (
    (("not a bot",), "YouTube pide verificar que no eres un bot. Inténtalo más tarde."),
    (("confirm your age", "age-restricted"), "El video tiene restricción de edad."),
    (("private video",), "El video es privado."),
    (("members-only", "available to this channel's members"), "El video es solo para miembros del canal."),
    (("premieres in", "live event will begin"), "El video todavía no se ha estrenado."),
    (("your country",), "El video no está disponible en tu país."),
    (("drm protected",), "El video está protegido con DRM y no se puede descargar."),
    (("http error 429", "too many requests"), "YouTube ha limitado tus peticiones. Espera un rato."),
    (("http error 403", "requested format"),
     "YouTube rechazó la descarga. Actualiza yt-dlp e inténtalo de nuevo."),
    (("video unavailable", "video is unavailable", "not available", "has been removed"), "El video no está disponible."),
    (("getaddrinfo", "failed to resolve", "timed out", "connection", "network is unreachable"),
     "Fallo de red. Comprueba tu conexión a Internet."),
    (("no space left", "not enough space"), "No queda espacio en el disco."),
    (("permission denied", "winerror 32", "unable to rename"),
     "No se pudo escribir el archivo. Puede estar abierto en otro programa."),
    (("ffmpeg", "postprocessing"), "ffmpeg falló al procesar el video. Revisa host.log."),
)

logger = logging.getLogger("ytDlpHost")


class DownloadError(Exception):
    """Error previsto cuyo texto se muestra tal cual al usuario."""


def configureLogging() -> None:
    """Envia los logs a host.log, porque stdout esta reservado al protocolo."""
    logger.setLevel(logging.INFO)
    try:
        logHandler: logging.Handler = RotatingFileHandler(
            logPath, maxBytes=maxLogBytes, backupCount=1, encoding="utf-8"
        )
    except OSError:
        # Sin permisos de escritura se puede seguir descargando, solo se pierde el log.
        logHandler = logging.NullHandler()
    logHandler.setFormatter(logging.Formatter("%(asctime)s %(process)d %(levelname)s %(message)s"))
    logger.addHandler(logHandler)


def readWindowsPath() -> str:
    """Lee el PATH actual del registro, el de la maquina seguido del de usuario.

    Returns:
        Las carpetas separadas por punto y coma, o una cadena vacia si no se puede leer.
    """
    # winreg solo existe en Windows.
    import winreg

    pathValues = []
    for rootKey, keyName in (
        (winreg.HKEY_LOCAL_MACHINE, windowsMachinePathKey),
        (winreg.HKEY_CURRENT_USER, windowsUserPathKey),
    ):
        try:
            with winreg.OpenKey(rootKey, keyName) as registryKey:
                pathValues.append(os.path.expandvars(winreg.QueryValueEx(registryKey, "Path")[0]))
        except OSError:
            logger.warning("No se pudo leer el PATH de %s", keyName)
    return ";".join(pathValues)


def extendPath() -> None:
    """Completa el PATH del proceso, que hereda el que tenia el navegador al abrirse.

    En Windows puede ser anterior a la instalacion de yt-dlp, y en Linux los navegadores
    abiertos desde el escritorio no siempre incluyen ~/.local/bin, donde instala pip.
    """
    extraPath = readWindowsPath() if sys.platform == "win32" else str(Path.home() / ".local" / "bin")
    os.environ["PATH"] = os.pathsep.join(filter(None, (os.environ.get("PATH"), extraPath)))


def readMessage(inputStream: BinaryIO) -> Any:
    """Lee un mensaje: 4 bytes de longitud little-endian y JSON en UTF-8.

    Args:
        inputStream: Flujo binario de entrada.

    Returns:
        El JSON decodificado, o None si el navegador cerro el canal sin enviar nada.

    Raises:
        DownloadError: Si el mensaje esta incompleto, es demasiado grande o no es JSON.
    """
    lengthBytes = inputStream.read(4)
    if not lengthBytes:
        return None
    if len(lengthBytes) < 4:
        raise DownloadError("Mensaje incompleto del navegador.")

    messageLength = struct.unpack("<I", lengthBytes)[0]
    if messageLength > maxMessageBytes:
        raise DownloadError("Mensaje demasiado grande.")

    messageBytes = inputStream.read(messageLength)
    if len(messageBytes) < messageLength:
        raise DownloadError("Mensaje incompleto del navegador.")
    try:
        return json.loads(messageBytes.decode("utf-8"))
    except ValueError as error:
        raise DownloadError("El mensaje recibido no es JSON válido.") from error


def writeMessage(outputStream: BinaryIO, message: dict[str, Any]) -> None:
    """Escribe un mensaje con el formato de Native Messaging.

    Args:
        outputStream: Flujo binario de salida.
        message: Contenido serializable a JSON.
    """
    messageBytes = json.dumps(message, ensure_ascii=False).encode("utf-8")
    outputStream.write(struct.pack("<I", len(messageBytes)) + messageBytes)
    outputStream.flush()


def buildCanonicalUrl(url: Any) -> str:
    """Valida una URL de YouTube y la reconstruye a partir de su ID.

    A yt-dlp solo llega la URL reconstruida, nunca el texto recibido.

    Args:
        url: Valor recibido del navegador.

    Returns:
        URL con la forma https://www.youtube.com/watch?v=ID.

    Raises:
        DownloadError: Si no es una URL https de un video de youtube.com o youtu.be.
    """
    invalidUrlError = DownloadError("URL no válida: solo se admiten videos de YouTube.")
    if not isinstance(url, str):
        raise invalidUrlError
    try:
        urlParts = urlsplit(url)
    except ValueError as error:
        raise invalidUrlError from error

    # Se compara netloc completo para rechazar tambien credenciales y puertos.
    hostName = urlParts.netloc.lower()
    pathSegments = urlParts.path.strip("/").split("/")
    videoId = ""
    if urlParts.scheme == "https" and hostName == shortUrlHost and len(pathSegments) == 1:
        videoId = pathSegments[0]
    elif urlParts.scheme == "https" and hostName in youtubeHosts:
        if pathSegments == ["watch"]:
            videoId = parse_qs(urlParts.query).get("v", [""])[0]
        elif len(pathSegments) == 2 and pathSegments[0] == "shorts":
            videoId = pathSegments[1]

    if not videoIdPattern.fullmatch(videoId):
        raise invalidUrlError
    return f"https://www.youtube.com/watch?v={videoId}"


def readWindowsDownloadsFolder() -> Path | None:
    """Consulta en el registro la carpeta Descargas del usuario.

    Returns:
        La ruta configurada, o None si no esta definida.
    """
    # winreg solo existe en Windows.
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, windowsShellFoldersKey) as registryKey:
            folderValue = winreg.QueryValueEx(registryKey, windowsDownloadsGuid)[0]
    except OSError:
        return None
    return Path(os.path.expandvars(folderValue))


def readLinuxDownloadsFolder() -> Path | None:
    """Consulta la carpeta Descargas con xdg-user-dir, cuyo nombre depende del idioma.

    Returns:
        La ruta configurada, o None si xdg-user-dir no esta disponible.
    """
    xdgPath = shutil.which("xdg-user-dir")
    if not xdgPath:
        return None
    try:
        xdgResult = subprocess.run(
            [xdgPath, "DOWNLOAD"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    folderText = xdgResult.stdout.strip()
    return Path(folderText) if folderText else None


def getOutputFolder() -> Path:
    """Devuelve la carpeta de destino, creandola si no existe.

    Returns:
        Ruta de la subcarpeta ytDlpMenu dentro de Descargas.

    Raises:
        DownloadError: Si no se puede crear la carpeta.
    """
    readFolder = readWindowsDownloadsFolder if sys.platform == "win32" else readLinuxDownloadsFolder
    outputFolder = (readFolder() or Path.home() / "Downloads") / downloadFolderName
    try:
        outputFolder.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise DownloadError(f"No se pudo crear la carpeta {outputFolder}.") from error
    return outputFolder


def findProgram(programName: str) -> str:
    """Localiza un ejecutable en el PATH.

    Args:
        programName: Nombre del programa, sin extension.

    Returns:
        Ruta del ejecutable.

    Raises:
        DownloadError: Si no esta instalado o no esta en el PATH.
    """
    programPath = shutil.which(programName)
    if not programPath:
        raise DownloadError(f"No se encontró {programName}. Instálalo, añádelo al PATH y reinicia el navegador.")
    return programPath


def buildCommand(ytDlpPath: str, ffmpegPath: str, outputFolder: Path, videoUrl: str) -> list[str]:
    """Construye los argumentos de yt-dlp.

    Args:
        ytDlpPath: Ruta de yt-dlp.
        ffmpegPath: Ruta de ffmpeg.
        outputFolder: Carpeta de destino.
        videoUrl: URL canonica ya validada.

    Returns:
        Lista de argumentos para subprocess.run, sin pasar por un shell.
    """
    return [
        ytDlpPath,
        # La configuracion personal de yt-dlp podria cambiar el formato, la ruta o la salida.
        "--ignore-config",
        "--no-playlist",
        "--restrict-filenames",
        "--format", "bestvideo*+bestaudio/best",
        "--merge-output-format", "mp4",
        # Un directo se grabaria hasta que terminase.
        "--match-filters", "!is_live",
        "--socket-timeout", str(socketTimeoutSeconds),
        "--ffmpeg-location", ffmpegPath,
        "--paths", str(outputFolder),
        "--output", "%(title)s [%(id)s].%(ext)s",
        "--encoding", "utf-8",
        # Unica linea en stdout: la ruta definitiva, despues de fusionar.
        "--print", "after_move:filepath",
        "--",
        videoUrl,
    ]


def translateYtDlpError(errorOutput: str) -> str:
    """Convierte la salida de error de yt-dlp en un mensaje en español.

    Args:
        errorOutput: Contenido de stderr.

    Returns:
        Mensaje conocido o, si no hay ninguno, la ultima linea de error original.
    """
    # Solo lineas ERROR: los avisos pueden mencionar ffmpeg o la red sin ser la causa.
    errorLines = [line for line in errorOutput.splitlines() if line.startswith("ERROR:")]
    errorText = "\n".join(errorLines).lower()
    for errorFragments, message in ytDlpErrorMessages:
        if any(fragment in errorText for fragment in errorFragments):
            return message
    if errorLines:
        return f"yt-dlp falló: {errorLines[-1].removeprefix('ERROR:').strip()[:200]}"
    return "yt-dlp falló sin dar detalles. Revisa host.log."


def killProcessTree(process: subprocess.Popen[str]) -> None:
    """Termina un proceso y sus hijos.

    yt-dlp lanza otros procesos, como ffmpeg. Si sobreviven mantienen abierta la salida
    y el host se quedaria esperandolos para siempre.

    Args:
        process: Proceso creado por runProcess.
    """
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=killTimeoutSeconds,
            )
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        logger.exception("No se pudo terminar el arbol de procesos")
    process.kill()


def runProcess(command: list[str], timeoutSeconds: float) -> subprocess.CompletedProcess[str]:
    """Ejecuta un programa sin shell y captura su salida.

    Args:
        command: Programa y argumentos.
        timeoutSeconds: Tiempo maximo de ejecucion.

    Returns:
        Codigo de salida, stdout y stderr.

    Raises:
        OSError: Si no se puede ejecutar el programa.
        subprocess.TimeoutExpired: Si se agota el tiempo. El proceso ya se ha terminado.
    """
    process = subprocess.Popen(
        command,
        # Sin esto yt-dlp heredaria el canal del navegador.
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        # En Linux crea un grupo propio para poder terminar tambien a los hijos.
        start_new_session=sys.platform != "win32",
    )
    try:
        output, errorOutput = process.communicate(timeout=timeoutSeconds)
    except subprocess.TimeoutExpired:
        killProcessTree(process)
        raise
    return subprocess.CompletedProcess(command, process.returncode, output, errorOutput)


def downloadVideo(videoUrl: str) -> str:
    """Descarga un video y espera a que termine.

    Args:
        videoUrl: URL canonica ya validada.

    Returns:
        Ruta del archivo descargado.

    Raises:
        DownloadError: Si falta un programa, yt-dlp falla o se agota el tiempo.
    """
    command = buildCommand(findProgram("yt-dlp"), findProgram("ffmpeg"), getOutputFolder(), videoUrl)
    logger.info("Iniciando descarga: %s", videoUrl)
    try:
        ytDlpResult = runProcess(command, downloadTimeoutSeconds)
    except subprocess.TimeoutExpired as error:
        raise DownloadError("La descarga superó el tiempo máximo.") from error
    except OSError as error:
        raise DownloadError("No se pudo ejecutar yt-dlp.") from error

    if ytDlpResult.stderr.strip():
        logger.info("Salida de yt-dlp: %s", ytDlpResult.stderr.strip())
    if ytDlpResult.returncode != 0:
        raise DownloadError(translateYtDlpError(ytDlpResult.stderr))

    outputLines = ytDlpResult.stdout.strip().splitlines()
    if not outputLines:
        # yt-dlp termina sin error cuando un filtro descarta el video.
        raise DownloadError("No se descargó nada: los directos en emisión no se admiten.")
    filePath = outputLines[-1]
    if not Path(filePath).is_file():
        # Un antivirus puede retirar el archivo justo despues de crearse.
        logger.error("yt-dlp indico un archivo que no existe: %s", filePath)
        raise DownloadError("La descarga terminó, pero el archivo no está en la carpeta.")
    logger.info("Descarga completada: %s", filePath)
    return filePath


def handleRequest(request: Any) -> dict[str, Any]:
    """Atiende una peticion y convierte cualquier error en una respuesta.

    Args:
        request: Mensaje recibido, con la forma {"url": "..."}.

    Returns:
        Respuesta con las claves ok, message y filePath.
    """
    try:
        requestUrl = request.get("url") if isinstance(request, dict) else None
        filePath = downloadVideo(buildCanonicalUrl(requestUrl))
        return {"ok": True, "message": "Descarga completada", "filePath": filePath}
    except DownloadError as error:
        logger.error("%s", error)
        return {"ok": False, "message": str(error), "filePath": None}
    except Exception:
        # Sin respuesta, el navegador solo mostraria un error generico.
        logger.exception("Error inesperado")
        return {"ok": False, "message": "Error inesperado. Revisa host.log.", "filePath": None}


def main() -> None:
    """Atiende el unico mensaje que envia chrome.runtime.sendNativeMessage."""
    configureLogging()
    extendPath()
    try:
        request = readMessage(sys.stdin.buffer)
        if request is None:
            return
        response = handleRequest(request)
    except DownloadError as error:
        logger.error("%s", error)
        response = {"ok": False, "message": str(error), "filePath": None}

    try:
        writeMessage(sys.stdout.buffer, response)
    except OSError:
        # El navegador se cerro durante la descarga: el resultado queda solo en el log.
        logger.warning("El navegador se cerro antes de recibir la respuesta: %s", response["message"])
        # Evita que Python intente vaciar otra vez la salida rota al terminar.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


if __name__ == "__main__":
    main()
