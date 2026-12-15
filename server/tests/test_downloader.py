"""Tests de la ejecucion de yt-dlp, sustituido por programas pequeños de Python."""

import json
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from app import downloader as downloaderModule
from app.config import Settings
from app.downloader import (
    DownloadCancelled,
    Downloader,
    DownloadError,
    ProgressTracker,
    buildCommand,
    translateYtDlpError,
)

videoUrl = "https://www.youtube.com/watch?v=jNQXAC9IVRw"


class RecordingObserver:
    """Observador que anota lo que recibe."""

    def __init__(self) -> None:
        """Crea el observador vacio."""
        self.events: list[object] = []

    def onMetadata(self, title: str | None, expectedBytes: int | None) -> None:
        """Anota el titulo y el tamaño."""
        self.events.append((title, expectedBytes))

    def onProgress(self, percent: float) -> None:
        """Anota el porcentaje."""
        self.events.append(percent)

    def onMerging(self) -> None:
        """Anota la fusion."""
        self.events.append("merging")

    def checkLimits(self) -> None:
        """No limita nada."""


@pytest.fixture
def runFake(
    createSettings: Callable[..., Settings], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., tuple[Path, RecordingObserver]]:
    """Ejecuta un programa en lugar de yt-dlp y devuelve el resultado."""

    def run(code: str, cancelEvent: threading.Event | None = None) -> tuple[Path, RecordingObserver]:
        jobFolder = tmp_path / "job"
        jobFolder.mkdir(exist_ok=True)
        prelude = f"import json, sys, time; folder = {str(jobFolder)!r}\n"
        monkeypatch.setattr(downloaderModule, "buildCommand", lambda *_: [sys.executable, "-c", prelude + code])
        observer = RecordingObserver()
        downloader = Downloader(createSettings())
        return downloader.download(videoUrl, "best", jobFolder, observer, cancelEvent or threading.Event()), observer

    return run


@pytest.mark.parametrize("quality", ["best", "1080", "720", "480", "audio"])
def testCommandIsSafeAndLimited(createSettings: Callable[..., Settings], tmp_path: Path, quality: str) -> None:
    command = buildCommand(createSettings(), videoUrl, quality, tmp_path)
    assert command[-2:] == ["--", videoUrl]
    for option in ("--ignore-config", "--no-playlist", "--no-remote-components"):
        assert option in command
    assert command[command.index("--max-filesize") + 1] == "5000"
    assert command[command.index("--match-filters") + 1] == "!is_live & duration<=?7200"


def testEventsAreReported(runFake: Callable[..., tuple[Path, RecordingObserver]]) -> None:
    filePath, observer = runFake("""
def show(**event): print(json.dumps(event, ensure_ascii=False), flush=True)
sys.stdout.reconfigure(encoding="utf-8")
show(type="metadata", title="Canción", bytes=200.5)
show(type="progress", downloaded=50, total=100, file="v")
show(type="progress", downloaded=100, total=100, file="v")
show(type="progress", downloaded=50, total=100, file="a")
print(json.dumps({"type": "postprocess", "name": "Merger"}), file=sys.stderr, flush=True)
path = folder + "/video.mp4"
open(path, "w").close()
show(type="file", path=path)
""")
    assert filePath.name == "video.mp4"
    assert observer.events == [("Canción", 200), 25.0, 50.0, 75.0, "merging"]


def testErrorIsTranslated(runFake: Callable[..., tuple[Path, RecordingObserver]]) -> None:
    with pytest.raises(DownloadError, match="privado"):
        runFake("print('ERROR: [youtube] x: Private video', file=sys.stderr); sys.exit(1)")


def testSkippedVideoIsAnError(runFake: Callable[..., tuple[Path, RecordingObserver]]) -> None:
    with pytest.raises(DownloadError, match="120 minutos"):
        runFake("pass")


def testOversizedVideoIsRejectedBeforeDownloading(runFake: Callable[..., tuple[Path, RecordingObserver]]) -> None:
    startedAt = time.monotonic()
    with pytest.raises(DownloadError, match="tamaño máximo"):
        runFake("print(json.dumps({'type': 'metadata', 'title': 't', 'bytes': 6000}), flush=True); time.sleep(30)")
    assert time.monotonic() - startedAt < 10


def testOversizedDownloadIsStopped(
    runFake: Callable[..., tuple[Path, RecordingObserver]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(downloaderModule, "limitCheckSeconds", 0.1)
    with pytest.raises(DownloadError, match="tamaño máximo"):
        runFake("f = open(folder + '/v.part', 'wb'); f.write(b'x' * 6000); f.flush(); time.sleep(30)")


def testFileOutsideTheJobFolderIsRejected(
    runFake: Callable[..., tuple[Path, RecordingObserver]], tmp_path: Path
) -> None:
    outsidePath = tmp_path / "fuera.mp4"
    outsidePath.touch()
    event = json.dumps({"type": "file", "path": str(outsidePath)})
    with pytest.raises(DownloadError, match="ningún archivo"):
        runFake(f"print({event!r})")


def testCancelStopsASilentProcess(runFake: Callable[..., tuple[Path, RecordingObserver]]) -> None:
    cancelEvent = threading.Event()
    threading.Timer(0.5, cancelEvent.set).start()
    startedAt = time.monotonic()
    with pytest.raises(DownloadCancelled):
        runFake("time.sleep(30)", cancelEvent)
    assert time.monotonic() - startedAt < 10


def testProgressNeverGoesBackOrReachesTheEnd() -> None:
    tracker = ProgressTracker()
    percents = [tracker.update("v", 90, 100), tracker.update("a", 1, 100), tracker.update("a", None, None),
                tracker.update("a", 100, 100)]
    assert percents == sorted(percents)
    assert percents[-1] == 99.0


@pytest.mark.parametrize(("line", "expectedText"), [
    ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "anticuado"),
    ("ERROR: [youtube] x: Requested format is not available", "anticuado"),
    ("ERROR: [youtube] x: This video is unavailable", "no está disponible"),
    ("ERROR: Failed to resolve 'www.youtube.com'", "red"),
    ("ERROR: [Errno 28] No space left on device", "espacio"),
    ("WARNING: private video", "logs"),
    ("ERROR: algo con /ruta/interna", "logs"),
])
def testErrorMessages(line: str, expectedText: str) -> None:
    message = translateYtDlpError([line])
    assert expectedText in message
    assert "/ruta" not in message
