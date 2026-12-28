"""Panel web: gestion de los archivos temporales, del HTTPS y de las actualizaciones.

La pagina es publica y no contiene datos. Todo lo que muestra lo pide con el token en la
cabecera, sin cookies, asi que otra web no puede dar ordenes en nombre de quien lo tiene
abierto.
"""

import logging
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .caddyProxy import ProxyError
from .cleanup import getFolderBytes
from .config import ConfigError, Settings, bytesPerGigabyte
from .httpsManager import HttpsManager, HttpsRequestError, normalizeName
from .jobs import JobManager
from .remoteVersion import RemoteVersionChecker
from .runtimeSettings import StorageLimitsStore
from .updateManager import UpdateManager, UpdateRequestError

staticDir = Path(__file__).resolve().parent / "static"
# Lista cerrada: la ruta pedida nunca se convierte en una ruta del disco.
staticFiles = {"panel.css": "text/css", "panel.js": "text/javascript"}

logger = logging.getLogger("panel")


class LimitsRequest(BaseModel):
    """Cuerpo de PUT /api/limits."""

    maxTmpGb: float
    minFreeGb: float
    maxFilesizeGb: float
    fileTtlMinutes: int


class CertificateRequest(BaseModel):
    """Cuerpo de POST /api/https/certificate."""

    names: list[str]


class HttpsRequest(BaseModel):
    """Cuerpo de PUT /api/https."""

    isActive: bool


def getCurrentHost(request: Request) -> str:
    """Devuelve la direccion escrita en el navegador, sin el puerto.

    Args:
        request: Peticion.

    Returns:
        Nombre o IP, o una cadena vacia si la cabecera no es valida.
    """
    try:
        return normalizeName(request.headers.get("host", ""))
    except HttpsRequestError:
        return ""


def callHttpsManager[Result](action: Callable[[], Result]) -> Result:
    """Ejecuta una operacion de HTTPS y traduce sus errores a HTTP.

    Args:
        action: Operacion.

    Returns:
        Su resultado.

    Raises:
        HTTPException: 409 si no se puede hacer, 502 si falla Caddy.
    """
    try:
        return action()
    except HttpsRequestError as error:
        raise HTTPException(409, str(error)) from error
    except ProxyError as error:
        logger.error("Error del proxy: %s", error)
        raise HTTPException(502, str(error)) from error


def createPanelRouter(
    settings: Settings,
    checkToken: Callable[[Request], None],
    manager: JobManager,
    limitsStore: StorageLimitsStore,
    httpsManager: HttpsManager,
    updateManager: UpdateManager,
    versionChecker: RemoteVersionChecker,
) -> APIRouter:
    """Crea las rutas del panel.

    Args:
        settings: Configuracion de las variables de entorno.
        checkToken: Rechaza las peticiones sin el token.
        manager: Cola de descargas.
        limitsStore: Limites que se cambian desde el panel.
        httpsManager: Gestor del HTTPS.
        updateManager: Pide las actualizaciones al vigilante del servidor.
        versionChecker: Consulta la version publicada.

    Returns:
        Rutas listas para añadir a la aplicacion.
    """
    router = APIRouter()
    needsToken = [Depends(checkToken)]

    def describeHttps(request: Request) -> dict[str, Any]:
        """Añade al estado del HTTPS lo que depende de por donde se ha entrado."""
        # BIND_ADDRESS es la IP del servidor en la red, que desde el contenedor no se ve.
        hasBindAddress = settings.bindAddress not in {"", "0.0.0.0"}
        suggestedName = getCurrentHost(request) or (settings.bindAddress if hasBindAddress else "")
        return {
            **httpsManager.describe(),
            "httpPort": settings.httpPort,
            "httpsPort": settings.httpsPort,
            "suggestedNames": [suggestedName] if suggestedName else [],
        }

    @router.get("/")
    def getPanel(request: Request) -> FileResponse:
        """Entrega la pagina del panel."""
        currentHost = getCurrentHost(request)
        # El unico destino ajeno es el puerto HTTPS de este servidor, para probar el certificado.
        certificateOrigin = f" https://{currentHost}:{settings.httpsPort}" if currentHost else ""
        return FileResponse(staticDir / "index.html", media_type="text/html", headers={
            "Cache-Control": "no-cache",
            "Content-Security-Policy": (
                "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                f"connect-src 'self'{certificateOrigin}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            ),
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        })

    @router.get("/panel/{fileName}")
    def getStaticFile(fileName: str) -> FileResponse:
        """Entrega el codigo y los estilos del panel."""
        if fileName not in staticFiles:
            raise HTTPException(404)
        return FileResponse(
            staticDir / fileName,
            media_type=staticFiles[fileName],
            headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"},
        )

    @router.get("/api/jobs", dependencies=needsToken)
    def getJobs() -> dict[str, Any]:
        """Devuelve los trabajos, el espacio y los limites en vigor."""
        currentSettings = manager.settings
        return {
            "jobs": manager.listJobs(),
            "usedBytes": getFolderBytes(currentSettings.downloadDir),
            "freeBytes": shutil.disk_usage(currentSettings.downloadDir).free,
            "limits": {
                "maxTmpGb": round(currentSettings.maxTmpBytes / bytesPerGigabyte, 2),
                "minFreeGb": round(currentSettings.minFreeBytes / bytesPerGigabyte, 2),
                "maxFilesizeGb": round(currentSettings.maxFilesizeBytes / bytesPerGigabyte, 3),
                "fileTtlMinutes": currentSettings.fileTtlSeconds // 60,
                "isCustomized": limitsStore.isCustomized(),
            },
        }

    @router.delete("/api/jobs", dependencies=needsToken)
    def deleteFinishedJobs() -> dict[str, int]:
        """Borra todos los videos listos y los avisos de los fallidos."""
        return {"removedCount": manager.clearFinished()}

    @router.delete("/api/jobs/{jobId}", status_code=204, dependencies=needsToken)
    def deleteJob(jobId: str) -> None:
        """Cancela o borra un trabajo, si no se esta enviando."""
        manager.discard(jobId)

    @router.put("/api/limits", status_code=204, dependencies=needsToken)
    def putLimits(limitsRequest: LimitsRequest) -> None:
        """Cambia los limites de los videos y de los archivos temporales."""
        limits = {
            "MAX_TMP_GB": limitsRequest.maxTmpGb,
            "MIN_FREE_GB": limitsRequest.minFreeGb,
            "MAX_FILESIZE_MB": limitsRequest.maxFilesizeGb * 1024,
            "FILE_TTL_MINUTES": limitsRequest.fileTtlMinutes,
        }
        try:
            limitsStore.save(limits, manager.updateSettings)
        except ConfigError as error:
            raise HTTPException(400, str(error)) from error

    @router.delete("/api/limits", status_code=204, dependencies=needsToken)
    def deleteLimits() -> None:
        """Vuelve a los limites del .env."""
        limitsStore.reset(manager.updateSettings)

    @router.get("/api/https", dependencies=needsToken)
    def getHttps(request: Request) -> dict[str, Any]:
        """Devuelve el estado del HTTPS."""
        return describeHttps(request)

    @router.post("/api/https/certificate", dependencies=needsToken)
    def createCertificate(certificateRequest: CertificateRequest, request: Request) -> dict[str, Any]:
        """Emite el certificado sin activar el HTTPS."""
        callHttpsManager(lambda: httpsManager.prepare(certificateRequest.names))
        return describeHttps(request)

    @router.put("/api/https", dependencies=needsToken)
    def putHttps(httpsRequest: HttpsRequest, request: Request) -> dict[str, Any]:
        """Activa o desactiva el HTTPS."""
        callHttpsManager(lambda: httpsManager.setActive(httpsRequest.isActive, getCurrentHost(request)))
        return describeHttps(request)

    @router.get("/api/https/ca.crt", dependencies=needsToken)
    def getRootCertificate() -> Response:
        """Entrega el certificado que se instala en cada equipo."""
        return Response(
            callHttpsManager(httpsManager.getRootCertificate),
            media_type="application/x-x509-ca-cert",
            headers={"Content-Disposition": 'attachment; filename="YT-Download-CA.crt"', "Cache-Control": "no-store"},
        )

    @router.get("/api/update", dependencies=needsToken)
    def getUpdate() -> dict[str, Any]:
        """Devuelve como va la actualizacion. No consulta a GitHub."""
        return updateManager.describe()

    @router.get("/api/update/version", dependencies=needsToken)
    def getPublishedVersion(isForced: bool = False) -> dict[str, Any]:
        """Compara la version instalada con la publicada."""
        return versionChecker.check(isForced)

    @router.post("/api/update", status_code=202, dependencies=needsToken)
    def postUpdate() -> dict[str, Any]:
        """Pide la actualizacion. Siempre es la de la rama del servidor: no admite parametros."""
        try:
            updateManager.request()
        except UpdateRequestError as error:
            raise HTTPException(409, str(error)) from error
        return updateManager.describe()

    return router
