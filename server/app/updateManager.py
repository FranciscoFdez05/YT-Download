"""Actualizacion del servidor pedida desde el panel.

El contenedor no puede actualizarse: no tiene Docker ni el repositorio, y docker-update.sh lo
recrea, asi que moriria antes de comprobar la version nueva. Aqui solo se deja una peticion en
data/update/. La recoge tools/actualizador/vigilante.sh, que corre en el servidor.

Archivos de esa carpeta:
    request.json  lo escribe la API al pulsar Actualizar.
    heartbeat     lo renueva el vigilante en cada pasada.
    state.json    lo escribe el vigilante: running, succeeded o failed.
    phase.json    lo escribe docker-update.sh en cada paso.
"""

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .storage import readJson, writeJson

updateFolderName = "update"

# El vigilante pasa cada 30 segundos.
heartbeatMaxSeconds = 150
# El vigilante descarta las peticiones a partir de esta edad: si vuelve tras dias parado, no
# debe reiniciar el servidor por sorpresa. Tiene que coincidir con requestMaxMinutes.
requestMaxSeconds = 600
# Algo mas que el TimeoutStartSec del servicio de systemd.
runMaxSeconds = 3700

knownPhases = frozenset({"checking", "downloading", "building", "starting", "waiting", "rollingBack"})

logger = logging.getLogger("update")


class UpdateRequestError(Exception):
    """La actualizacion no se puede pedir ahora, con un mensaje para el usuario."""


def readNumber(content: dict[str, Any], key: str) -> float:
    """Lee un numero de un archivo que escribe otro programa. Devuelve 0 si no lo es."""
    value = content.get(key)
    return value if isinstance(value, int | float) else 0


class UpdateManager:
    """Pide actualizaciones al vigilante y cuenta como van."""

    def __init__(self, dataDir: Path, clock: Callable[[], float] = time.time) -> None:
        """Crea el gestor.

        Args:
            dataDir: Carpeta de datos persistentes.
            clock: Reloj en segundos desde 1970, el mismo que usa el vigilante.
        """
        self.folder = dataDir / updateFolderName
        self.clock = clock
        self.lock = threading.Lock()

    def describe(self) -> dict[str, Any]:
        """Devuelve el estado de la actualizacion.

        Returns:
            Estado, paso en curso, resultado de la ultima y si el vigilante esta vivo.
        """
        state = readJson(self.folder / "state.json")
        updatedAt = readNumber(state, "updatedAt")
        status = self.getStatus(state.get("status"), updatedAt)
        hasFinished = status in {"succeeded", "failed"}
        phase = readJson(self.folder / "phase.json").get("phase") if status == "running" else None
        return {
            "status": status,
            "isActive": status in {"pending", "running"},
            "phase": phase if phase in knownPhases else None,
            "isWatcherAlive": self.isWatcherAlive(),
            "finishedAt": updatedAt if hasFinished else None,
            "output": str(state.get("output", "")) if hasFinished else "",
        }

    def getStatus(self, savedStatus: object, updatedAt: float) -> str:
        """Combina la peticion y lo que ha escrito el vigilante.

        Args:
            savedStatus: Estado guardado por el vigilante, si hay.
            updatedAt: Cuando lo guardo.

        Returns:
            idle, pending, running, succeeded, failed, expired (nadie recogio la peticion) o
            interrupted (empezo y no termino).
        """
        request = readJson(self.folder / "request.json")
        if request and self.isRecent(readNumber(request, "requestedAt"), requestMaxSeconds):
            return "pending"
        if savedStatus == "running":
            return "running" if self.isRecent(updatedAt, runMaxSeconds) else "interrupted"
        if request:
            return "expired"
        return str(savedStatus) if savedStatus in {"succeeded", "failed"} else "idle"

    def isRecent(self, moment: float, maxSeconds: float) -> bool:
        """Dice si un instante esta cerca del actual.

        Con valor absoluto: si el reloj se corrige hacia atras, como en una Raspberry al
        encontrar la red, una fecha futura no debe bloquear el boton.
        """
        return abs(self.clock() - moment) < maxSeconds

    def isWatcherAlive(self) -> bool:
        """Dice si el vigilante ha pasado hace poco."""
        try:
            return self.isRecent((self.folder / "heartbeat").stat().st_mtime, heartbeatMaxSeconds)
        except OSError:
            return False

    def request(self) -> None:
        """Deja la peticion para el vigilante.

        Raises:
            UpdateRequestError: Si ya hay una en marcha o no hay vigilante que la recoja.
            OSError: Si no se puede escribir.
        """
        with self.lock:
            current = self.describe()
            if current["isActive"]:
                raise UpdateRequestError("Ya hay una actualización en marcha.")
            if not current["isWatcherAlive"]:
                raise UpdateRequestError("El vigilante del servidor no responde: instálalo o revisa su servicio.")
            self.folder.mkdir(exist_ok=True)
            writeJson(self.folder / "request.json", {"requestedAt": int(self.clock())})
        logger.info("Actualizacion pedida desde el panel")
