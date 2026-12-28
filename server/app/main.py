"""API HTTP de YT-Download.

Se arranca desde entrypoint.sh con un unico proceso de uvicorn. No se puede subir ese
numero: los trabajos, los tickets y el limite de peticiones viven en la memoria del proceso.
"""

import hashlib
import logging
import shutil
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import anyio
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHttpException
from starlette.types import Receive, Scope, Send

from .auth import RateLimiter, TicketManager, isValidAuthorization
from .caddyProxy import CaddyProxy
from .cleanup import getFolderBytes
from .config import Settings, appVersion, configureLogging, loadSettings
from .downloader import Downloader
from .httpsManager import HttpsManager, ProxyProtocol
from .jobs import (
    DownloaderProtocol,
    JobManager,
    JobNotFoundError,
    JobNotReadyError,
    JobStatus,
    QueueFullError,
    StorageFullError,
)
from .panelRoutes import createPanelRouter
from .remoteVersion import RemoteVersionChecker
from .runtimeSettings import StorageLimitsStore
from .updateManager import UpdateManager
from .urlValidator import InvalidUrlError, parseVideoUrl
from .ytdlpUpdater import UpdateError, getActiveOverride, readVersion

fileChunkBytes = 64 * 1024
versionCacheSeconds = 60
maxNewJobsPerMinute = 20
maxFailedAuthPerMinute = 10

logger = logging.getLogger("api")


class DownloadRequest(BaseModel):
    """Cuerpo de POST /api/downloads."""

    url: str
    quality: Literal["best", "1080", "720", "480", "audio"] = "best"


class VersionReader:
    """Consulta la version de yt-dlp y la recuerda un rato, porque exige lanzar un proceso."""

    def __init__(self, dataDir: Path) -> None:
        """Crea el lector.

        Args:
            dataDir: Carpeta de datos persistentes.
        """
        self.dataDir = dataDir
        self.version: str | None = None
        self.readAt = 0.0

    def getVersion(self) -> str | None:
        """Devuelve la version en uso.

        Returns:
            La version, o None si yt-dlp no responde.
        """
        if self.version is None or time.monotonic() - self.readAt > versionCacheSeconds:
            try:
                self.version = readVersion(getActiveOverride(self.dataDir))
            except UpdateError as error:
                logger.error("%s", error)
                self.version = None
            self.readAt = time.monotonic()
        return self.version


class RequestGuard:
    """Comprueba el limite de peticiones y el token de cada llamada."""

    def __init__(self, settings: Settings) -> None:
        """Crea los limitadores.

        Args:
            settings: Configuracion del servidor.
        """
        self.apiToken = settings.apiToken
        self.requestLimiter = RateLimiter(settings.rateLimitPerMinute)
        self.newJobLimiter = RateLimiter(maxNewJobsPerMinute)
        self.failedAuthLimiter = RateLimiter(maxFailedAuthPerMinute)

    def checkAddress(self, request: Request) -> str:
        """Aplica el limite por IP.

        Args:
            request: Peticion.

        Returns:
            IP del cliente.

        Raises:
            HTTPException: 429 si se supera el limite.
        """
        clientAddress = request.client.host if request.client else "desconocida"
        if self.failedAuthLimiter.isBlocked(clientAddress) or not self.requestLimiter.allow(f"ip:{clientAddress}"):
            raise createTooManyRequestsError()
        return clientAddress

    def checkToken(self, request: Request) -> None:
        """Exige el token y aplica el limite por IP y por token.

        Args:
            request: Peticion.

        Raises:
            HTTPException: 401 si el token falta o no es correcto, 429 si se supera el limite.
        """
        clientAddress = self.checkAddress(request)
        if not isValidAuthorization(request.headers.get("Authorization"), self.apiToken):
            self.failedAuthLimiter.allow(clientAddress)
            logger.warning("Token ausente o incorrecto desde %s", clientAddress)
            raise HTTPException(401, "Token incorrecto o ausente.", {"WWW-Authenticate": "Bearer"})
        # Solo hay un token. Se guarda su resumen para no tenerlo repetido en memoria.
        tokenKey = hashlib.sha256(self.apiToken.encode("utf-8")).hexdigest()
        if not self.requestLimiter.allow(f"token:{tokenKey}"):
            raise createTooManyRequestsError()

    def checkNewJob(self) -> None:
        """Aplica el limite de descargas nuevas.

        Raises:
            HTTPException: 429 si se supera el limite.
        """
        if not self.newJobLimiter.allow("newJobs"):
            raise createTooManyRequestsError()


def createTooManyRequestsError() -> HTTPException:
    """Crea el error de limite superado.

    Returns:
        Error 429.
    """
    return HTTPException(429, "Demasiadas peticiones. Espera un minuto.", {"Retry-After": "60"})


def buildContentDisposition(fileName: str) -> str:
    """Construye la cabecera con el nombre del archivo.

    Args:
        fileName: Nombre, que puede tener acentos y otros caracteres.

    Returns:
        Cabecera con un nombre ASCII de respaldo y el real codificado segun RFC 5987.
    """
    asciiName = fileName.encode("ascii", "replace").decode("ascii")
    safeName = "".join("_" if character in '"\\?' or not character.isprintable() else character for character in asciiName)
    return f"attachment; filename=\"{safeName}\"; filename*=UTF-8''{quote(fileName, safe='')}"


class FileTransferResponse(StreamingResponse):
    """Envia un archivo y avisa al terminar de si llego entero.

    El aviso se da aqui y no en el generador: si el cliente corta antes del primer byte, el
    generador no llega a empezar y el trabajo quedaria reservado para siempre.
    """

    def __init__(self, request: Request, filePath: Path, onFinish: Callable[[bool], None]) -> None:
        """Prepara la respuesta.

        Args:
            request: Peticion que se responde.
            filePath: Archivo.
            onFinish: Recibe True solo si se enviaron todos los bytes a un cliente conectado.
        """
        self.request = request
        self.filePath = filePath
        self.onFinish = onFinish
        self.fileBytes = filePath.stat().st_size
        self.isComplete = False
        super().__init__(
            self.readChunks(),
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": buildContentDisposition(filePath.name),
                "Content-Length": str(self.fileBytes),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    async def readChunks(self) -> AsyncIterator[bytes]:
        """Lee el archivo por partes.

        Yields:
            Fragmentos del archivo.
        """
        sentBytes = 0
        async with await anyio.open_file(self.filePath, "rb") as sourceFile:
            while chunk := await sourceFile.read(fileChunkBytes):
                # uvicorn descarta en silencio lo que se envia a un cliente que ya no esta.
                if await self.request.is_disconnected():
                    return
                sentBytes += len(chunk)
                # Se decide antes de entregar el ultimo fragmento y no despues: el cliente
                # cierra la conexion en cuanto lo recibe, y eso cancela este generador. Mirarlo
                # mas tarde confundiria una entrega correcta con un corte.
                self.isComplete = sentBytes == self.fileBytes
                yield chunk

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Envia la respuesta.

        Args:
            scope: Datos de la conexion.
            receive: Canal de entrada.
            send: Canal de salida.
        """
        try:
            await super().__call__(scope, receive, send)
        finally:
            # Protegido: al cortar el cliente se cancela la tarea, y hay que liberar el archivo.
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(self.onFinish, self.isComplete)


def createApp(
    settings: Settings | None = None,
    downloader: DownloaderProtocol | None = None,
    proxy: ProxyProtocol | None = None,
    versionChecker: RemoteVersionChecker | None = None,
) -> FastAPI:
    """Crea la aplicacion.

    Args:
        settings: Configuracion. Por defecto, la de las variables de entorno.
        downloader: Quien descarga los videos. Sustituible en los tests.
        proxy: Proxy que termina el HTTPS. Por defecto, el Caddy de la configuracion.
        versionChecker: Consulta la version publicada. Por defecto, en GitHub.

    Returns:
        Aplicacion lista para uvicorn.

    Raises:
        ConfigError: Si la configuracion no es valida.
    """
    appSettings = settings or loadSettings()
    if settings is None:
        configureLogging(appSettings.logsDir, "api.log")

    tickets = TicketManager(appSettings.ticketTtlSeconds)
    limitsStore = StorageLimitsStore(appSettings)
    currentSettings = limitsStore.load()
    manager = JobManager(currentSettings, downloader or Downloader(currentSettings), tickets.revoke)
    guard = RequestGuard(appSettings)
    versionReader = VersionReader(appSettings.dataDir)
    if proxy is None and appSettings.caddyAdminUrl:
        proxy = CaddyProxy(appSettings.caddyAdminUrl)
    httpsManager = HttpsManager(appSettings.dataDir, proxy, appSettings.caddyMode == "https")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Arranca la cola con el servidor y la detiene con el."""
        await anyio.to_thread.run_sync(manager.start)
        httpsManager.start()
        logger.info("YT-Download %s en marcha", appVersion)
        yield
        httpsManager.stop()
        await anyio.to_thread.run_sync(manager.stop)

    # Sin documentacion publica: describiria la API a cualquiera de la red.
    app = FastAPI(title="YT-Download", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.manager = manager
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[f"chrome-extension://{appSettings.allowedExtensionId}"],
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    registerErrorHandlers(app)
    app.include_router(createPanelRouter(
        appSettings, guard.checkToken, manager, limitsStore, httpsManager,
        UpdateManager(appSettings.dataDir), versionChecker or RemoteVersionChecker(),
    ))

    @app.get("/api/health")
    def getHealth() -> dict[str, bool]:
        """Comprueba que el proceso atiende peticiones."""
        return {"ok": True}

    @app.get("/api/status", dependencies=[Depends(guard.checkToken)])
    def getStatus() -> dict[str, Any]:
        """Devuelve la version de yt-dlp, los trabajos y el espacio."""
        activeJobs, queuedJobs = manager.countJobs()
        return {
            "version": appVersion,
            "ytDlpVersion": versionReader.getVersion(),
            "activeJobs": activeJobs,
            "queuedJobs": queuedJobs,
            "tmpUsedBytes": getFolderBytes(appSettings.downloadDir),
            "tmpMaxBytes": manager.settings.maxTmpBytes,
            "freeBytes": shutil.disk_usage(appSettings.downloadDir).free,
        }

    @app.post("/api/downloads", status_code=202, dependencies=[Depends(guard.checkToken)])
    def createDownload(downloadRequest: DownloadRequest) -> dict[str, str]:
        """Valida un video y lo pone en la cola."""
        guard.checkNewJob()
        try:
            return {"jobId": manager.enqueue(parseVideoUrl(downloadRequest.url), downloadRequest.quality)}
        except InvalidUrlError as error:
            raise HTTPException(400, str(error)) from error
        except QueueFullError as error:
            raise HTTPException(429, "La cola de descargas está llena. Espera a que termine alguna.") from error
        except StorageFullError as error:
            raise HTTPException(507, "No hay espacio en el servidor para más videos.") from error

    @app.get("/api/downloads/{jobId}", dependencies=[Depends(guard.checkToken)])
    def getDownload(jobId: str) -> dict[str, Any]:
        """Devuelve el estado de un trabajo y, si esta listo, la URL del archivo."""
        snapshot = manager.getSnapshot(jobId)
        if snapshot["status"] == JobStatus.ready:
            snapshot["fileUrl"] = f"/api/downloads/{jobId}/file?ticket={tickets.issue(jobId)}"
        return snapshot

    # Sin token: chrome.downloads no envia la cabecera. El permiso es el ticket.
    @app.get("/api/downloads/{jobId}/file")
    async def getDownloadFile(jobId: str, request: Request, ticket: str = "") -> Response:
        """Envia el archivo y lo borra si llega entero."""
        clientAddress = guard.checkAddress(request)
        if not tickets.consume(jobId, ticket):
            guard.failedAuthLimiter.allow(clientAddress)
            raise HTTPException(403, "El enlace de descarga no es válido, ya se usó o ha caducado.")
        filePath = manager.beginTransfer(jobId)
        return FileTransferResponse(request, filePath, lambda isComplete: manager.finishTransfer(jobId, isComplete))

    @app.delete("/api/downloads/{jobId}", status_code=204, dependencies=[Depends(guard.checkToken)])
    def deleteDownload(jobId: str) -> None:
        """Cancela un trabajo y borra sus archivos."""
        manager.cancel(jobId)

    return app


def registerErrorHandlers(app: FastAPI) -> None:
    """Unifica los errores en la forma {"error": "mensaje en español"}.

    Args:
        app: Aplicacion.
    """

    @app.exception_handler(StarletteHttpException)
    async def handleHttpError(request: Request, error: StarletteHttpException) -> JSONResponse:
        """Convierte los errores HTTP."""
        hasDefaultMessage = error.status_code in {404, 405}
        message = "Ruta no encontrada." if hasDefaultMessage else str(error.detail)
        return JSONResponse({"error": message}, error.status_code, error.headers)

    @app.exception_handler(RequestValidationError)
    async def handleValidationError(request: Request, error: RequestValidationError) -> JSONResponse:
        """Responde sin repetir lo recibido, que podria acabar en un log."""
        return JSONResponse({"error": "Petición no válida: revisa la URL y la calidad."}, 422)

    @app.exception_handler(JobNotFoundError)
    async def handleJobNotFound(request: Request, error: JobNotFoundError) -> JSONResponse:
        """El trabajo no existe, se entrego o caduco."""
        return JSONResponse({"error": "La descarga no existe o ha caducado."}, 404)

    @app.exception_handler(JobNotReadyError)
    async def handleJobNotReady(request: Request, error: JobNotReadyError) -> JSONResponse:
        """El archivo no se puede entregar todavia."""
        return JSONResponse({"error": "El archivo aún no está listo o ya se está descargando."}, 409)
