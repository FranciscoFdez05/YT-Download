"""Genera los iconos PNG de la extension con el mismo dibujo que docs/images/logo.svg.

Solo usa la libreria estandar. Uso, desde la raiz del proyecto:
    python tools/generateIcons.py
"""

import struct
import zlib
from pathlib import Path

iconSizes = (16, 48, 128)
iconsDir = Path(__file__).resolve().parent.parent / "extension" / "icons"
# Medidas del logo, cuyo lienzo es de 128 x 128.
canvasSize = 128
cornerRadius = 28
backgroundColor = (217, 45, 32)
symbolColor = (255, 255, 255)
arrowPolygon = (
    (58, 24), (70, 24), (70, 62.5), (84.8, 47.7), (93.2, 56.3), (64, 85.5), (34.8, 56.3), (43.2, 47.7), (58, 62.5),
)
baseRectangle = (30, 94, 98, 106)
# Muestras por pixel y eje, para suavizar los bordes.
samplesPerAxis = 8


def isInsideBackground(x: float, y: float) -> bool:
    """Dice si un punto cae en el cuadrado de esquinas redondeadas.

    Args:
        x: Coordenada horizontal en el lienzo.
        y: Coordenada vertical en el lienzo.

    Returns:
        True si esta dentro.
    """
    distanceX = max(cornerRadius - x, x - (canvasSize - cornerRadius), 0)
    distanceY = max(cornerRadius - y, y - (canvasSize - cornerRadius), 0)
    return distanceX**2 + distanceY**2 <= cornerRadius**2


def isInsideSymbol(x: float, y: float) -> bool:
    """Dice si un punto cae en la flecha o en la base.

    Args:
        x: Coordenada horizontal en el lienzo.
        y: Coordenada vertical en el lienzo.

    Returns:
        True si esta dentro.
    """
    left, top, right, bottom = baseRectangle
    if left <= x <= right and top <= y <= bottom:
        return True
    # Regla par-impar: se cuentan los lados que cruza una linea horizontal hacia la derecha.
    isInside = False
    for (startX, startY), (endX, endY) in zip(arrowPolygon, arrowPolygon[1:] + arrowPolygon[:1]):
        if (startY > y) != (endY > y) and x < (endX - startX) * (y - startY) / (endY - startY) + startX:
            isInside = not isInside
    return isInside


def renderPixel(column: int, row: int, iconSize: int) -> bytes:
    """Calcula el color de un pixel promediando varias muestras.

    Args:
        column: Columna del pixel.
        row: Fila del pixel.
        iconSize: Lado del icono.

    Returns:
        Cuatro bytes RGBA.
    """
    backgroundSamples = symbolSamples = 0
    for sampleIndex in range(samplesPerAxis**2):
        sampleRow, sampleColumn = divmod(sampleIndex, samplesPerAxis)
        x = (column + (sampleColumn + 0.5) / samplesPerAxis) * canvasSize / iconSize
        y = (row + (sampleRow + 0.5) / samplesPerAxis) * canvasSize / iconSize
        if isInsideBackground(x, y):
            backgroundSamples += 1
            symbolSamples += isInsideSymbol(x, y)
    if not backgroundSamples:
        return bytes(4)
    symbolRatio = symbolSamples / backgroundSamples
    channels = (
        round(background + (symbol - background) * symbolRatio)
        for background, symbol in zip(backgroundColor, symbolColor)
    )
    return bytes((*channels, round(255 * backgroundSamples / samplesPerAxis**2)))


def buildChunk(chunkType: bytes, content: bytes) -> bytes:
    """Construye un bloque del formato PNG.

    Args:
        chunkType: Tipo de bloque.
        content: Contenido.

    Returns:
        Bloque con su longitud y su suma de comprobacion.
    """
    checksum = zlib.crc32(chunkType + content)
    return struct.pack(">I", len(content)) + chunkType + content + struct.pack(">I", checksum)


def buildPng(iconSize: int) -> bytes:
    """Dibuja un icono.

    Args:
        iconSize: Lado en pixeles.

    Returns:
        Contenido del archivo PNG.
    """
    # Cada fila empieza por un byte que indica que no lleva filtro.
    rows = b"".join(
        b"\x00" + b"".join(renderPixel(column, row, iconSize) for column in range(iconSize)) for row in range(iconSize)
    )
    header = struct.pack(">IIBBBBB", iconSize, iconSize, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + buildChunk(b"IHDR", header)
        + buildChunk(b"IDAT", zlib.compress(rows, 9))
        + buildChunk(b"IEND", b"")
    )


def main() -> None:
    """Escribe todos los tamaños en extension/icons."""
    iconsDir.mkdir(parents=True, exist_ok=True)
    for iconSize in iconSizes:
        (iconsDir / f"icon{iconSize}.png").write_bytes(buildPng(iconSize))


if __name__ == "__main__":
    main()
