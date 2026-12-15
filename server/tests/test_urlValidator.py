"""Tests de la validacion de URL."""

import pytest

from app.urlValidator import InvalidUrlError, parseVideoUrl

canonicalUrl = "https://www.youtube.com/watch?v=jNQXAC9IVRw"


@pytest.mark.parametrize("url", [
    canonicalUrl,
    "https://youtube.com/watch?v=jNQXAC9IVRw",
    "https://m.youtube.com/watch?v=jNQXAC9IVRw",
    "https://music.youtube.com/watch?v=jNQXAC9IVRw",
    "https://WWW.YouTube.com/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com/watch?t=5s&v=jNQXAC9IVRw",
    "https://www.youtube.com/shorts/jNQXAC9IVRw",
    "https://youtu.be/jNQXAC9IVRw?si=abc",
    # Un video dentro de una lista es valido, pero la lista se descarta.
    "https://www.youtube.com/watch?v=jNQXAC9IVRw&list=PL123&index=2",
])
def testAcceptsVideoUrls(url: str) -> None:
    video = parseVideoUrl(url)
    assert (video.videoId, video.url) == ("jNQXAC9IVRw", canonicalUrl)


@pytest.mark.parametrize("url", [
    None,
    5,
    ["https://youtu.be/jNQXAC9IVRw"],
    "",
    "jNQXAC9IVRw",
    "http://www.youtube.com/watch?v=jNQXAC9IVRw",
    "file:///watch?v=jNQXAC9IVRw",
    "https://vimeo.com/watch?v=jNQXAC9IVRw",
    "https://youtube.com.evil.com/watch?v=jNQXAC9IVRw",
    "https://evilyoutube.com/watch?v=jNQXAC9IVRw",
    "https://evil.com/https://www.youtube.com/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com@evil.com/watch?v=jNQXAC9IVRw",
    "https://user:pass@www.youtube.com/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com:8080/watch?v=jNQXAC9IVRw",
    "https://[youtube.com/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com/playlist?list=PL123",
    "https://www.youtube.com/@canal/videos",
    "https://www.youtube.com/watch?v=corto",
    "https://www.youtube.com/watch?v=jNQXAC9IVRwX",
    "https://www.youtube.com/redirect?q=https://evil.com&v=jNQXAC9IVRw",
    "https://youtu.be/jNQXAC9IVRw/extra",
    canonicalUrl + "&x=" + "a" * 3000,
])
def testRejectsOtherUrls(url: object) -> None:
    with pytest.raises(InvalidUrlError):
        parseVideoUrl(url)


@pytest.mark.parametrize("url", [
    "--exec=calc",
    "-o/etc/passwd",
    canonicalUrl + "\n--exec=calc",
    canonicalUrl + " --exec calc",
    "https://www.youtube.com/watch?v=jNQXAC9IVRw\x00",
    "https://www.youtube.com/watch?v=jNQX\tAC9IVRw",
    "https://www.youtube.com/watch?v=jNQXAC9IVR;",
    "https://www.youtube.com/watch?v=$(reboot)xx",
    "https://www.youtube.com/watch?v=..%2F..%2F..%2Fet",
    "https://www.youtube.com/watch?v=jNQXAC9IVRw%0A",
    # Letras y digitos de otros alfabetos que se parecen a los validos.
    "https://www.youtube.com/watch?v=jNQXАC9IVRw",
    "https://www.youtube.com/watch?v=jNQXAC٩IVRw",
])
def testRejectsInjectionAttempts(url: str) -> None:
    with pytest.raises(InvalidUrlError):
        parseVideoUrl(url)


def testExtraParametersNeverReachTheResult() -> None:
    assert parseVideoUrl(canonicalUrl + "&a=`reboot`&b=;ls").url == canonicalUrl
