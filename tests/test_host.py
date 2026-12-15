"""Tests del host nativo. No acceden a la red ni a la carpeta Descargas real."""

import io
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "host"))
import host

canonicalUrl = "https://www.youtube.com/watch?v=jNQXAC9IVRw"


def encodeMessage(content: bytes) -> bytes:
    """Antepone la longitud a un contenido, como hace el navegador."""
    return struct.pack("<I", len(content)) + content


@pytest.fixture
def fakeEnvironment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Simula los programas instalados y una carpeta de descargas temporal."""
    monkeypatch.setattr(host.shutil, "which", lambda programName: f"/bin/{programName}")
    monkeypatch.setattr(host, "getOutputFolder", lambda: tmp_path)


def fakeRun(monkeypatch: pytest.MonkeyPatch, returnCode: int, output: str, errorOutput: str) -> list[list[str]]:
    """Sustituye runProcess y devuelve la lista donde se registran los comandos."""
    commands: list[list[str]] = []

    def runCommand(command: list[str], timeoutSeconds: float) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, returnCode, output, errorOutput)

    monkeypatch.setattr(host, "runProcess", runCommand)
    return commands


@pytest.mark.parametrize("url", [
    canonicalUrl,
    "https://youtube.com/watch?v=jNQXAC9IVRw&list=PL123&t=5s",
    "https://m.youtube.com/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com/shorts/jNQXAC9IVRw",
    "https://youtu.be/jNQXAC9IVRw?si=abc",
])
def testAcceptsYoutubeUrls(url: str) -> None:
    assert host.buildCanonicalUrl(url) == canonicalUrl


@pytest.mark.parametrize("url", [
    None,
    5,
    "",
    "--exec=calc",
    "http://www.youtube.com/watch?v=jNQXAC9IVRw",
    "https://youtube.com.evil.com/watch?v=jNQXAC9IVRw",
    "https://evilyoutube.com/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com@evil.com/watch?v=jNQXAC9IVRw",
    "https://user@www.youtube.com/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com:8080/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com/watch?v=jNQXAC9IVRw%26calc",
    "https://www.youtube.com/watch?v=corto",
    "https://www.youtube.com/playlist?list=PL123",
    "https://[youtube.com/watch?v=jNQXAC9IVRw",
])
def testRejectsOtherUrls(url: object) -> None:
    with pytest.raises(host.DownloadError):
        host.buildCanonicalUrl(url)


def testMessageRoundTrip() -> None:
    stream = io.BytesIO()
    host.writeMessage(stream, {"message": "Descarga en español"})
    stream.seek(0)
    assert host.readMessage(stream) == {"message": "Descarga en español"}


def testReadMessageReturnsNoneWhenClosed() -> None:
    assert host.readMessage(io.BytesIO()) is None


@pytest.mark.parametrize("content", [
    b"\x01\x00",
    struct.pack("<I", 10) + b"{}",
    struct.pack("<I", host.maxMessageBytes + 1),
    encodeMessage(b"{no json"),
    encodeMessage(b"\xff\xfe"),
])
def testReadMessageRejectsCorruptInput(content: bytes) -> None:
    with pytest.raises(host.DownloadError):
        host.readMessage(io.BytesIO(content))


@pytest.mark.usefixtures("fakeEnvironment")
def testSuccessfulDownload(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    videoPath = tmp_path / "video.mp4"
    videoPath.touch()
    commands = fakeRun(monkeypatch, 0, f"{videoPath}\n", "")
    response = host.handleRequest({"url": "https://youtu.be/jNQXAC9IVRw"})
    assert response == {"ok": True, "message": "Descarga completada", "filePath": str(videoPath)}
    assert commands[0][-2:] == ["--", canonicalUrl]


@pytest.mark.usefixtures("fakeEnvironment")
@pytest.mark.parametrize(("errorOutput", "expectedText"), [
    ("ERROR: [youtube] x: Private video. Sign in", "privado"),
    ("ERROR: Failed to resolve 'www.youtube.com' (getaddrinfo failed)", "red"),
    ("WARNING: ffmpeg is old\nERROR: [youtube] x: Video unavailable", "no está disponible"),
    ("ERROR: [youtube] x: This video is unavailable", "no está disponible"),
    ("ERROR: [youtube] x: Requested format is not available", "Actualiza yt-dlp"),
    ("ERROR: unable to write data: [Errno 28] No space left on device", "espacio"),
    ("ERROR: Unable to download webpage: HTTP Error 429: Too Many Requests", "limitado"),
    ("ERROR: [youtube] x: Premieres in 3 hours", "estrenado"),
    ("ERROR: algo desconocido", "algo desconocido"),
    ("", "host.log"),
])
def testYtDlpErrors(monkeypatch: pytest.MonkeyPatch, errorOutput: str, expectedText: str) -> None:
    fakeRun(monkeypatch, 1, "", errorOutput)
    response = host.handleRequest({"url": canonicalUrl})
    assert response["ok"] is False
    assert expectedText in response["message"]


@pytest.mark.usefixtures("fakeEnvironment")
def testMissingOutputFileIsReported(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fakeRun(monkeypatch, 0, f"{tmp_path / 'borrado.mp4'}\n", "")
    response = host.handleRequest({"url": canonicalUrl})
    assert response["ok"] is False
    assert "no está en la carpeta" in response["message"]


@pytest.mark.usefixtures("fakeEnvironment")
def testDownloadTimeoutIsReported(monkeypatch: pytest.MonkeyPatch) -> None:
    def expire(command: list[str], timeoutSeconds: float) -> None:
        raise subprocess.TimeoutExpired(command, timeoutSeconds)

    monkeypatch.setattr(host, "runProcess", expire)
    assert "tiempo máximo" in host.handleRequest({"url": canonicalUrl})["message"]


def testTimeoutAlsoKillsChildren(tmp_path: Path) -> None:
    aliveFile = tmp_path / "vivo"
    childCode = f"import time; time.sleep(3); open({str(aliveFile)!r}, 'w').close()"
    parentCode = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {childCode!r}])"
    with pytest.raises(subprocess.TimeoutExpired):
        host.runProcess([sys.executable, "-c", parentCode], 1)
    time.sleep(3)
    assert not aliveFile.exists()


def testRunProcessDecodesOutput() -> None:
    code = "import sys; sys.stdout.buffer.write('ñ'.encode() + bytes([255])); sys.exit(3)"
    result = host.runProcess([sys.executable, "-c", code], 30)
    assert (result.returncode, result.stdout) == (3, "ñ\ufffd")


def testExtendPathKeepsCurrentPath(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "original")
    host.extendPath()
    pathFolders = os.environ["PATH"].split(os.pathsep)
    assert pathFolders[0] == "original"
    assert len(pathFolders) > 1


@pytest.mark.usefixtures("fakeEnvironment")
def testLiveVideoIsReported(monkeypatch: pytest.MonkeyPatch) -> None:
    fakeRun(monkeypatch, 0, "", "")
    assert "directos" in host.handleRequest({"url": canonicalUrl})["message"]


@pytest.mark.parametrize("missingProgram", ["yt-dlp", "ffmpeg"])
def testMissingProgram(monkeypatch: pytest.MonkeyPatch, missingProgram: str) -> None:
    monkeypatch.setattr(host.shutil, "which", lambda name: None if name == missingProgram else name)
    response = host.handleRequest({"url": canonicalUrl})
    assert response["ok"] is False
    assert f"No se encontró {missingProgram}" in response["message"]


def testUnexpectedErrorStillAnswers(monkeypatch: pytest.MonkeyPatch) -> None:
    def failDownload(videoUrl: str) -> str:
        raise RuntimeError("fallo")

    monkeypatch.setattr(host, "downloadVideo", failDownload)
    response = host.handleRequest({"url": canonicalUrl})
    assert response == {"ok": False, "message": "Error inesperado. Revisa host.log.", "filePath": None}
