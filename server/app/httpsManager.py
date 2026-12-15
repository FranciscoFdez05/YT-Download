"""HTTPS con certificado propio, que se prepara y se activa desde el panel.

Son dos pasos a proposito, como en PorfolioManager. Primero se emite el certificado y se
instala la CA en cada equipo, mientras el puerto HTTPS solo muestra una pagina de prueba.
Despues se activa. En el orden inverso, el navegador rechazaria la conexion antes de poder
descargar lo que hace falta para aceptarla.
"""

import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from .caddyProxy import ProxyError, buildCaddyfile, isIpAddress
from .storage import readJson, writeJson

stateFileName = "https.json"
maxNames = 10
# Caddy emite en segundo plano tras aceptar la configuracion.
certificateAttempts = 10
certificateWaitSeconds = 1
convergeSeconds = 10

hostNamePattern = re.compile(r"(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*")

logger = logging.getLogger("https")


class HttpsRequestError(Exception):
    """Lo pedido no se puede hacer, con un mensaje para el usuario."""


class ProxyProtocol(Protocol):
    """Lo que se necesita del proxy."""

    def load(self, caddyfile: str) -> None:
        """Cambia la configuracion."""

    def getRootCertificate(self) -> str:
        """Devuelve la CA en PEM."""

    def isHttpsListening(self) -> bool:
        """Dice si el puerto HTTPS esta abierto."""

    def getCertificateExpiration(self, name: str) -> datetime:
        """Comprueba el certificado de un nombre."""


@dataclass(frozen=True)
class HttpsState:
    """Lo decidido en el panel."""

    names: tuple[str, ...] = ()
    isActive: bool = False


def normalizeName(rawName: str) -> str:
    """Limpia y valida un nombre o IP, aceptando una URL pegada entera.

    El resultado se escribe en la configuracion de Caddy: solo puede contener letras, cifras,
    guiones y puntos.

    Args:
        rawName: Texto recibido.

    Returns:
        Nombre en minusculas, sin esquema, puerto ni ruta.

    Raises:
        HttpsRequestError: Si no es un nombre de host ni una IPv4.
    """
    name = re.sub(r"^https?://", "", rawName.strip().lower()).split("/")[0].split(":")[0]
    # Sin la segunda condicion, una IP mal escrita pasaria por nombre de host.
    looksLikeAddress = name.rpartition(".")[2].isdigit()
    if not hostNamePattern.fullmatch(name) or (looksLikeAddress and not isIpAddress(name)):
        raise HttpsRequestError(f"'{rawName[:80]}' no es una dirección IPv4 ni un nombre válido.")
    return name


def normalizeNames(rawNames: list[str]) -> tuple[str, ...]:
    """Valida la lista de nombres del certificado.

    Args:
        rawNames: Textos recibidos.

    Returns:
        Nombres sin repetir, en el mismo orden.

    Raises:
        HttpsRequestError: Si la lista no sirve.
    """
    if len(rawNames) > maxNames:
        raise HttpsRequestError(f"Demasiados nombres: el máximo es {maxNames}.")
    names = tuple(dict.fromkeys(normalizeName(rawName) for rawName in rawNames))
    if not names:
        raise HttpsRequestError("Escribe al menos la dirección IP o el nombre del servidor.")
    # Al entrar por IP el navegador no dice a cual llama, asi que Caddy solo puede entregar
    # el certificado de una.
    if sum(isIpAddress(name) for name in names) > 1:
        raise HttpsRequestError("Solo puede haber una dirección IP. Para las demás, usa un nombre.")
    return names


class HttpsManager:
    """Decide que configuracion debe tener Caddy y se la aplica."""

    def __init__(
        self,
        dataDir: Path,
        proxy: ProxyProtocol | None,
        isManagedByEnvironment: bool,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Crea el gestor sin arrancarlo.

        Args:
            dataDir: Carpeta de datos persistentes.
            proxy: Proxy que configurar, o None si no hay.
            isManagedByEnvironment: True con el certificado de Tailscale, que se configura en
                el .env. Entonces el panel no toca el proxy.
            sleep: Espera entre intentos, sustituible en los tests.
        """
        self.filePath = dataDir / stateFileName
        self.proxy = None if isManagedByEnvironment else proxy
        self.isManagedByEnvironment = isManagedByEnvironment
        self.sleep = sleep
        self.state = self.readState()
        # Dos cambios a la vez dejarian el archivo y el proxy en estados distintos.
        self.lock = threading.Lock()
        self.stopEvent = threading.Event()
        self.hasConverged = False

    def readState(self) -> HttpsState:
        """Lee lo guardado y descarta lo que no sea valido.

        Returns:
            Estado guardado, o el inicial: solo HTTP.
        """
        savedState = readJson(self.filePath)
        rawNames = savedState.get("names")
        if not isinstance(rawNames, list) or not rawNames:
            return HttpsState()
        try:
            return HttpsState(normalizeNames([str(name) for name in rawNames]), savedState.get("isActive") is True)
        except HttpsRequestError as error:
            logger.error("Se ignora el HTTPS guardado: %s", error)
            return HttpsState()

    def start(self) -> None:
        """Arranca el hilo que mantiene el proxy como se decidio en el panel."""
        if self.proxy:
            threading.Thread(target=self.runConvergence, daemon=True).start()

    def stop(self) -> None:
        """Detiene el hilo."""
        self.stopEvent.set()

    def runConvergence(self) -> None:
        """Comprueba el proxy cada poco, hasta que se detiene el servidor."""
        isFailing = False
        while not self.stopEvent.is_set():
            try:
                self.converge()
                isFailing = False
            except ProxyError as error:
                # Solo el primer fallo seguido, para no llenar el log.
                if not isFailing:
                    logger.warning("No se ha podido configurar el proxy, se reintentara: %s", error)
                isFailing = True
            except Exception:
                logger.exception("Error al comprobar el proxy")
            self.stopEvent.wait(convergeSeconds)

    def converge(self) -> None:
        """Vuelve a aplicar el estado si Caddy se ha reiniciado.

        Caddy arranca siempre solo con HTTP. Se mira si el puerto HTTPS esta abierto en vez de
        preguntar a su API, que apunta cada consulta en el log.

        Raises:
            ProxyError: Si Caddy no responde.
        """
        with self.lock:
            if self.hasConverged and (not self.state.names or self.requireProxy().isHttpsListening()):
                return
            self.applyState(self.state)
            self.hasConverged = True

    def applyState(self, state: HttpsState) -> None:
        """Carga en Caddy la configuracion de un estado. Requiere el lock.

        Args:
            state: Estado que aplicar.

        Raises:
            ProxyError: Si Caddy no la acepta.
        """
        self.requireProxy().load(buildCaddyfile(list(state.names), state.isActive))

    def requireProxy(self) -> ProxyProtocol:
        """Devuelve el proxy, si se puede gestionar desde aqui.

        Returns:
            El proxy.

        Raises:
            HttpsRequestError: Si no se puede.
        """
        if self.isManagedByEnvironment:
            raise HttpsRequestError("El HTTPS usa el certificado de Tailscale y se configura en el .env del servidor.")
        if self.proxy is None:
            raise HttpsRequestError("Este servidor no tiene un proxy Caddy que configurar.")
        return self.proxy

    def prepare(self, rawNames: list[str]) -> None:
        """Emite el certificado sin activar el HTTPS.

        Args:
            rawNames: Direcciones por las que se entra al servidor.

        Raises:
            HttpsRequestError: Si los nombres no sirven o el HTTPS ya esta activo.
            ProxyError: Si Caddy no lo emite. Se vuelve a la configuracion anterior.
        """
        names = normalizeNames(rawNames)
        with self.lock:
            self.requireProxy()
            if self.state.isActive:
                raise HttpsRequestError("Desactiva el HTTPS antes de cambiar las direcciones del certificado.")
            self.changeState(HttpsState(names))
        logger.info("Certificado emitido para %s", ", ".join(names))

    def setActive(self, isActive: bool, currentHost: str) -> None:
        """Activa o desactiva el HTTPS.

        Args:
            isActive: Estado deseado.
            currentHost: Direccion por la que ha entrado quien lo pide.

        Raises:
            HttpsRequestError: Si falta el certificado o no cubre esa direccion: su navegador
                rechazaria la conexion.
            ProxyError: Si Caddy falla. Se vuelve a la configuracion anterior.
        """
        with self.lock:
            self.requireProxy()
            names = self.state.names
            if isActive and not names:
                raise HttpsRequestError("Emite primero el certificado.")
            if isActive and currentHost.lower() not in names:
                raise HttpsRequestError(
                    f"Has entrado por '{currentHost}' y el certificado no incluye esa dirección. "
                    "Añádela y vuelve a emitirlo."
                )
            self.changeState(HttpsState(names, isActive))
        logger.info("HTTPS %s desde el panel", "activado" if isActive else "desactivado")

    def changeState(self, newState: HttpsState) -> None:
        """Aplica un estado, comprueba el certificado y lo guarda. Requiere el lock.

        Args:
            newState: Estado nuevo.

        Raises:
            ProxyError: Si algo falla. El proxy vuelve al estado anterior.
        """
        try:
            self.applyState(newState)
            self.waitForCertificates(newState.names)
            writeJson(self.filePath, {"names": list(newState.names), "isActive": newState.isActive})
        except (ProxyError, OSError) as error:
            # Que el hilo de mantenimiento lo reintente si aqui tampoco se puede deshacer.
            self.hasConverged = False
            try:
                self.applyState(self.state)
                self.hasConverged = True
            except ProxyError as rollbackError:
                logger.error("No se ha podido restaurar el proxy: %s", rollbackError)
            if isinstance(error, ProxyError):
                raise
            raise ProxyError("No se ha podido guardar el cambio en la carpeta de datos.") from error
        self.state = newState
        self.hasConverged = True

    def waitForCertificates(self, names: tuple[str, ...]) -> None:
        """Espera a que Caddy sirva un certificado valido para cada nombre.

        Args:
            names: Nombres del certificado.

        Raises:
            ProxyError: Si no lo consigue a tiempo.
        """
        for attempt in range(1, certificateAttempts + 1):
            try:
                for name in names:
                    self.requireProxy().getCertificateExpiration(name)
                return
            except ProxyError:
                if attempt == certificateAttempts:
                    raise
                self.sleep(certificateWaitSeconds)

    def getRootCertificate(self) -> str:
        """Devuelve la CA que hay que instalar en cada equipo.

        Returns:
            Certificado en PEM.

        Raises:
            HttpsRequestError: Si aun no se ha emitido ningun certificado.
            ProxyError: Si Caddy no responde.
        """
        proxy = self.requireProxy()
        if not self.state.names:
            raise HttpsRequestError("Emite primero el certificado.")
        return proxy.getRootCertificate()

    def describe(self) -> dict[str, Any]:
        """Describe el estado para el panel.

        Returns:
            Estado serializable a JSON, con el resultado de comprobar cada certificado.
        """
        state = self.state
        return {
            "isManagedByEnvironment": self.isManagedByEnvironment,
            "isAvailable": self.proxy is not None,
            "isActive": state.isActive,
            "certificates": [self.describeCertificate(name) for name in state.names] if self.proxy else [],
        }

    def describeCertificate(self, name: str) -> dict[str, str | None]:
        """Comprueba el certificado de un nombre.

        Args:
            name: Nombre o IP.

        Returns:
            Nombre, caducidad y error, si lo hay.
        """
        try:
            expiresAt = self.requireProxy().getCertificateExpiration(name)
            return {"name": name, "expiresAt": expiresAt.isoformat(), "error": None}
        except ProxyError as error:
            return {"name": name, "expiresAt": None, "error": str(error)}
