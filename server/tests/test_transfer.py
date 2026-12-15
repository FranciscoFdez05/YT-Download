"""Tests de la entrega del archivo con un uvicorn real y conexiones TCP.

El cliente de pruebas de FastAPI no reproduce como se comporta un navegador al cerrar la
conexion, que es justo lo que decide si el archivo se borra.
"""

import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import uvicorn

from app.config import Settings
from app.downloader import DownloadObserver
from app.jobs import JobManager
from app.main import createApp
from app.urlValidator import parseVideoUrl
from conftest import testToken

# Mayor que lo que pueden retener los buffers de red, para que un corte se note a tiempo.
fileBytes = 40 * 1024 * 1024


class LargeFileDownloader:
    """Descargador que crea un archivo grande."""

    def download(
        self, url: str, quality: str, jobFolder: Path, observer: DownloadObserver, cancelEvent: threading.Event
    ) -> Path:
        """Crea el archivo."""
        filePath = jobFolder / "video.mp4"
        with filePath.open("wb") as videoFile:
            videoFile.truncate(fileBytes)
        return filePath


def waitUntil(condition: Callable[[], bool]) -> None:
    """Espera a que se cumpla una condicion, con un limite de tiempo."""
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline, "La condicion no se ha cumplido a tiempo"
        time.sleep(0.01)


@pytest.fixture
def liveServer(createSettings: Callable[..., Settings]) -> Iterator[tuple[int, JobManager]]:
    """Servidor en marcha en un puerto libre."""
    app = createApp(createSettings(maxTmpBytes=10**9), LargeFileDownloader())
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=server.run)
    thread.start()
    waitUntil(lambda: server.started)
    yield server.servers[0].sockets[0].getsockname()[1], app.state.manager
    server.should_exit = True
    thread.join(15)


def openTransfer(port: int, manager: JobManager) -> tuple[str, socket.socket]:
    """Prepara un video, pide el archivo y devuelve el trabajo y la conexion."""
    jobId = manager.enqueue(parseVideoUrl("https://youtu.be/jNQXAC9IVRw"), "best")
    waitUntil(lambda: manager.getSnapshot(jobId)["status"] == "ready")
    with socket.create_connection(("127.0.0.1", port)) as statusConnection:
        statusConnection.sendall(
            f"GET /api/downloads/{jobId} HTTP/1.0\r\nAuthorization: Bearer {testToken}\r\n\r\n".encode()
        )
        statusResponse = b"".join(iter(lambda: statusConnection.recv(65536), b"")).decode()
    fileUrl = statusResponse.split('"fileUrl":"')[1].split('"')[0]
    connection = socket.create_connection(("127.0.0.1", port))
    connection.sendall(f"GET {fileUrl} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
    return jobId, connection


def testFileIsDeletedWhenTheClientClosesAfterTheLastByte(liveServer: tuple[int, JobManager]) -> None:
    port, manager = liveServer
    for _ in range(5):
        jobId, connection = openTransfer(port, manager)
        folder = manager.jobs[jobId].folder
        receivedBytes = bytearray(connection.recv(65536))
        while b"\r\n\r\n" not in receivedBytes:
            receivedBytes += connection.recv(65536)
        pendingBytes = fileBytes - len(receivedBytes.split(b"\r\n\r\n", 1)[1])
        while pendingBytes:
            pendingBytes -= len(connection.recv(min(pendingBytes, 1 << 20)))
        connection.close()
        waitUntil(lambda: not folder.exists())
        assert jobId not in manager.jobs


def testFileIsKeptWhenTheClientDisconnectsHalfway(liveServer: tuple[int, JobManager]) -> None:
    port, manager = liveServer
    jobId, connection = openTransfer(port, manager)
    connection.recv(65536)
    assert manager.jobs[jobId].isTransferring
    connection.close()
    waitUntil(lambda: not manager.jobs[jobId].isTransferring)
    assert manager.beginTransfer(jobId).stat().st_size == fileBytes
