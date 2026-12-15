"""Archivos JSON con lo que se decide desde el panel. Sobreviven a los reinicios."""

import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger("storage")


def readJson(filePath: Path) -> dict[str, Any]:
    """Lee un objeto JSON.

    Args:
        filePath: Archivo.

    Returns:
        Su contenido, o un diccionario vacio si no existe o esta dañado: un archivo ilegible
        no debe impedir que el servidor arranque.
    """
    try:
        content = json.loads(filePath.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        logger.error("No se puede leer %s, se ignora: %s", filePath.name, error)
        return {}
    return content if isinstance(content, dict) else {}


def writeJson(filePath: Path, content: dict[str, Any]) -> None:
    """Guarda un objeto JSON sin dejarlo a medias si se corta la corriente.

    Args:
        filePath: Archivo.
        content: Contenido.

    Raises:
        OSError: Si no se puede escribir.
    """
    temporaryPath = filePath.with_name(f"{filePath.name}.tmp")
    with temporaryPath.open("w", encoding="utf-8") as temporaryFile:
        json.dump(content, temporaryFile, ensure_ascii=False)
        temporaryFile.flush()
        os.fsync(temporaryFile.fileno())
    temporaryPath.replace(filePath)
