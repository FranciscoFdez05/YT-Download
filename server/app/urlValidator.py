"""Validacion estricta de URL de YouTube."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

youtubeHosts = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"})
shortUrlHost = "youtu.be"
videoIdPattern = re.compile(r"[A-Za-z0-9_-]{11}")
maxUrlLength = 2048


class InvalidUrlError(ValueError):
    """La URL no corresponde a un unico video de YouTube."""


@dataclass(frozen=True)
class VideoReference:
    """Video identificado por su ID, con la URL reconstruida a partir de el."""

    videoId: str
    url: str


def parseVideoUrl(url: object) -> VideoReference:
    """Valida una URL y la reconstruye a partir del ID del video.

    A yt-dlp solo llega la URL reconstruida, nunca el texto recibido. Asi ningun
    parametro ni caracter de la peticion alcanza el proceso.

    Args:
        url: Valor recibido del cliente.

    Returns:
        Referencia con el ID y la URL canonica.

    Raises:
        InvalidUrlError: Si no es una URL https de un video de youtube.com o youtu.be.

    Example:
        >>> parseVideoUrl("https://youtu.be/jNQXAC9IVRw?si=abc").url
        'https://www.youtube.com/watch?v=jNQXAC9IVRw'
    """
    invalidUrlError = InvalidUrlError("URL no válida: solo se admiten videos de YouTube.")
    if not isinstance(url, str) or len(url) > maxUrlLength:
        raise invalidUrlError
    # urlsplit elimina en silencio saltos de linea y tabuladores en vez de rechazarlos.
    if any(character.isspace() or not character.isprintable() for character in url):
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
    return VideoReference(videoId, f"https://www.youtube.com/watch?v={videoId}")
