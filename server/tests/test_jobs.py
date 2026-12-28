"""Tests de la cola de trabajos, con un descargador simulado."""

import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from app import cleanup
from app.config import Settings
from app.downloader import DownloadCancelled, DownloadError, DownloadObserver
from app.jobs import JobManager, JobNotFoundError, JobNotReadyError, QueueFullError, StorageFullError
from app.urlValidator import VideoReference
from conftest import FakeClock


class FakeDownloader:
    """Descargador que escribe un archivo cuando el test se lo permite."""

    def __init__(self) -> None:
        """Crea el descargador sin retener las descargas."""
        self.release = threading.Event()
        self.release.set()
        self.fileBytes = 1000
        self.expectedBytes: int | None = None
        self.error: Exception | None = None

    def updateSettings(self, settings: Settings) -> None:
        """No aplica ningun limite."""

    def download(
        self, url: str, quality: str, jobFolder: Path, observer: DownloadObserver, cancelEvent: threading.Event
    ) -> Path:
        """Simula una descarga."""
        filePath = jobFolder / "video.mp4"
        (jobFolder / "video.mp4.part").touch()
        observer.onMetadata("Titulo", self.expectedBytes)
        observer.onProgress(42.04)
        while not self.release.wait(0.01):
            if cancelEvent.is_set():
                raise DownloadCancelled
        if self.error:
            raise self.error
        filePath.write_bytes(b"x" * self.fileBytes)
        return filePath


def createVideo(index: int) -> VideoReference:
    """Crea una referencia de video distinta por indice."""
    videoId = f"video{index:06d}"
    return VideoReference(videoId, f"https://www.youtube.com/watch?v={videoId}")


def waitUntil(condition: Callable[[], bool]) -> None:
    """Espera a que se cumpla una condicion, con un limite de tiempo."""
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline, "La condicion no se ha cumplido a tiempo"
        time.sleep(0.005)


@pytest.fixture
def downloader() -> FakeDownloader:
    """Descargador simulado."""
    return FakeDownloader()


@pytest.fixture
def manager(
    createSettings: Callable[..., Settings], downloader: FakeDownloader, clock: FakeClock
) -> Iterator[JobManager]:
    """Cola en marcha."""
    jobManager = JobManager(createSettings(), downloader, clock=clock)
    jobManager.start()
    yield jobManager
    jobManager.stop()


def waitForStatus(manager: JobManager, jobId: str, status: str) -> None:
    """Espera a que un trabajo llegue a un estado."""
    waitUntil(lambda: manager.getSnapshot(jobId)["status"] == status)


def runReadyJob(manager: JobManager, index: int) -> str:
    """Encola un video y espera a que este listo."""
    jobId = manager.enqueue(createVideo(index), "best")
    waitForStatus(manager, jobId, "ready")
    return jobId


def testJobReachesReady(manager: JobManager) -> None:
    jobId = runReadyJob(manager, 1)
    assert manager.getSnapshot(jobId) == {
        "jobId": jobId, "status": "ready", "percent": 100.0, "title": "Titulo", "sizeBytes": 1000, "error": None,
    }


def testCompleteTransferDeletesTheFile(manager: JobManager) -> None:
    jobId = runReadyJob(manager, 1)
    filePath = manager.beginTransfer(jobId)
    manager.finishTransfer(jobId, isComplete=True)
    assert not filePath.parent.exists()
    with pytest.raises(JobNotFoundError):
        manager.getSnapshot(jobId)


def testInterruptedTransferCanBeRetried(manager: JobManager) -> None:
    jobId = runReadyJob(manager, 1)
    manager.beginTransfer(jobId)
    with pytest.raises(JobNotReadyError):
        manager.beginTransfer(jobId)
    manager.finishTransfer(jobId, isComplete=False)
    assert manager.beginTransfer(jobId).exists()


def testLeaseOfReadyFileIsItsTtl(manager: JobManager, clock: FakeClock) -> None:
    jobId = runReadyJob(manager, 1)
    folder = manager.jobs[jobId].folder
    assert cleanup.getLeaseExpiration(folder) == clock.now + 1800
    # Mientras se envia, el worker no puede borrarlo aunque haya caducado.
    clock.advance(1799)
    manager.beginTransfer(jobId)
    clock.advance(500)
    manager.maintain()
    assert cleanup.sweepExpired(folder.parent, clock.now) == 0
    manager.finishTransfer(jobId, isComplete=False)
    assert cleanup.sweepExpired(folder.parent, clock.now) == 1


def testExpiredJobIsForgotten(manager: JobManager, clock: FakeClock) -> None:
    jobId = runReadyJob(manager, 1)
    folder = manager.jobs[jobId].folder
    clock.advance(1801)
    manager.maintain()
    assert not folder.exists()
    assert manager.jobs == {}


def testFileRemovedByTheWorkerIsReportedAsMissing(manager: JobManager) -> None:
    jobId = runReadyJob(manager, 1)
    cleanup.removeFolder(manager.jobs[jobId].folder)
    with pytest.raises(JobNotFoundError):
        manager.getSnapshot(jobId)


@pytest.mark.parametrize(("error", "expectedText"), [
    (DownloadError("El video es privado."), "privado"),
    (RuntimeError("detalle interno"), "inesperado"),
])
def testFailedJobIsCleanedAndQueueContinues(
    manager: JobManager, downloader: FakeDownloader, error: Exception, expectedText: str
) -> None:
    downloader.error = error
    jobId = manager.enqueue(createVideo(1), "best")
    waitForStatus(manager, jobId, "error")
    assert expectedText in manager.getSnapshot(jobId)["error"]
    assert "detalle interno" not in manager.getSnapshot(jobId)["error"]
    assert cleanup.listJobFolders(manager.settings.downloadDir) == []
    downloader.error = None
    runReadyJob(manager, 2)


def testCancelRunningJobRemovesEverything(manager: JobManager, downloader: FakeDownloader) -> None:
    downloader.release.clear()
    jobId = manager.enqueue(createVideo(1), "best")
    waitForStatus(manager, jobId, "downloading")
    folder = manager.jobs[jobId].folder
    waitUntil(folder.exists)
    manager.cancel(jobId)
    waitUntil(lambda: not folder.exists())
    with pytest.raises(JobNotFoundError):
        manager.getSnapshot(jobId)


def testCancelledQueuedJobNeverRuns(manager: JobManager, downloader: FakeDownloader) -> None:
    downloader.release.clear()
    runningId = manager.enqueue(createVideo(1), "best")
    waitForStatus(manager, runningId, "downloading")
    queuedId = manager.enqueue(createVideo(2), "best")
    queuedFolder = manager.jobs[queuedId].folder
    manager.cancel(queuedId)
    downloader.release.set()
    runReadyJob(manager, 3)
    assert not queuedFolder.exists()


def testQueueLimitAndDuplicates(manager: JobManager, downloader: FakeDownloader) -> None:
    downloader.release.clear()
    runningId = manager.enqueue(createVideo(1), "best")
    waitForStatus(manager, runningId, "downloading")
    assert manager.enqueue(createVideo(1), "best") == runningId
    manager.enqueue(createVideo(1), "audio")
    manager.enqueue(createVideo(2), "best")
    with pytest.raises(QueueFullError):
        manager.enqueue(createVideo(3), "best")
    assert manager.countJobs() == (1, 2)


def testReadyFileIsReusedUntilItIsSent(manager: JobManager) -> None:
    jobId = runReadyJob(manager, 1)
    assert manager.enqueue(createVideo(1), "best") == jobId
    manager.beginTransfer(jobId)
    assert manager.enqueue(createVideo(1), "best") != jobId


def testOldestReadyFileIsEvictedWhenSpaceIsMissing(manager: JobManager, downloader: FakeDownloader) -> None:
    downloader.fileBytes = 4000
    clock = manager.clock
    oldestId = runReadyJob(manager, 1)
    clock.advance(10)
    newestId = runReadyJob(manager, 2)
    clock.advance(10)
    # Hay 8000 de 10000 bytes ocupados y el video nuevo necesita el doble de 1500.
    downloader.expectedBytes = 1500
    downloader.fileBytes = 1500
    runReadyJob(manager, 3)
    assert oldestId not in manager.jobs
    assert newestId in manager.jobs


def testFileBeingSentIsNeverEvicted(manager: JobManager, downloader: FakeDownloader) -> None:
    downloader.fileBytes = 4000
    jobId = runReadyJob(manager, 1)
    filePath = manager.beginTransfer(jobId)
    downloader.expectedBytes = 4000
    failedId = manager.enqueue(createVideo(2), "best")
    waitForStatus(manager, failedId, "error")
    assert "espacio" in manager.getSnapshot(failedId)["error"]
    assert filePath.exists()


def testNewJobIsRejectedWithoutSpace(createSettings: Callable[..., Settings], downloader: FakeDownloader) -> None:
    manager = JobManager(createSettings(minFreeBytes=10**18), downloader)
    with pytest.raises(StorageFullError):
        manager.enqueue(createVideo(1), "best")


def testStartSweepsLeftovers(createSettings: Callable[..., Settings], downloader: FakeDownloader) -> None:
    settings = createSettings()
    leftover = settings.downloadDir / ("f" * 32)
    leftover.mkdir()
    (leftover / "video.part").touch()
    manager = JobManager(settings, downloader)
    manager.start()
    manager.stop()
    assert not leftover.exists()
