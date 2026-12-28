"""Limites de los videos y de los archivos temporales que se cambian desde el panel sin reiniciar."""

import logging
import threading
from collections.abc import Callable

from .config import ConfigError, Settings, applyStorageLimits
from .storage import readJson, writeJson

limitsFileName = "limits.json"

logger = logging.getLogger("settings")


class StorageLimitsStore:
    """Guarda los limites elegidos en el panel, que prevalecen sobre los del .env."""

    def __init__(self, baseSettings: Settings) -> None:
        """Crea el almacen.

        Args:
            baseSettings: Configuracion de las variables de entorno.
        """
        self.baseSettings = baseSettings
        self.filePath = baseSettings.dataDir / limitsFileName
        # El archivo y la configuracion en uso tienen que cambiar a la vez.
        self.lock = threading.Lock()

    def isCustomized(self) -> bool:
        """Dice si hay limites elegidos en el panel."""
        return self.filePath.is_file()

    def load(self) -> Settings:
        """Combina el .env con los limites guardados.

        Returns:
            Configuracion en vigor. Si lo guardado no es valido, la del .env.
        """
        savedLimits = readJson(self.filePath)
        if not savedLimits:
            return self.baseSettings
        try:
            return applyStorageLimits(self.baseSettings, {name: str(value) for name, value in savedLimits.items()})
        except ConfigError as error:
            logger.error("Se ignoran los limites guardados en el panel: %s", error)
            return self.baseSettings

    def save(self, limits: dict[str, float], onChange: Callable[[Settings], None]) -> None:
        """Valida, guarda y aplica unos limites.

        Args:
            limits: Valores con los nombres de las variables de entorno.
            onChange: Recibe la configuracion nueva.

        Raises:
            ConfigError: Si algun valor esta fuera de rango. No se guarda nada.
            OSError: Si no se puede escribir.
        """
        newSettings = applyStorageLimits(self.baseSettings, {name: str(value) for name, value in limits.items()})
        with self.lock:
            writeJson(self.filePath, limits)
            onChange(newSettings)

    def reset(self, onChange: Callable[[Settings], None]) -> None:
        """Olvida los limites del panel y vuelve a los del .env.

        Args:
            onChange: Recibe la configuracion del .env.
        """
        with self.lock:
            self.filePath.unlink(missing_ok=True)
            onChange(self.baseSettings)
