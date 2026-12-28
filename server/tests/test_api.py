"""Tests de la API completa, con un descargador simulado."""

import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from app import main as mainModule
from app.config import Settings
from app.downloader import DownloadObserver
from app.main import buildContentDisposition, createApp
from conftest import testExtensionId, testToken

videoUrl = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
authHeaders = {"Authorization": f"Bearer {testToken}"}
fileContent = b"contenido" * 100


class InstantDownloader:
    """Descargador que termina al momento."""

    def updateSettings(self, settings: Settings) -> None:
        """No aplica ningun limite."""

    def download(
        self, url: str, quality: str, jobFolder: Path, observer: DownloadObserver, cancelEvent: threading.Event
    ) -> Path:
        """Crea un archivo con acentos en el nombre."""
        filePath = jobFolder / "Canción [jNQXAC9IVRw].mp4"
        filePath.write_bytes(fileContent)
        return filePath


@pytest.fixture
def createClient(createSettings: Callable[..., Settings]) -> Iterator[Callable[..., TestClient]]:
    """Crea clientes de una aplicacion en marcha y los cierra al terminar."""
    clients: list[TestClient] = []

    def create(**changes: object) -> TestClient:
        client = TestClient(createApp(createSettings(**changes), InstantDownloader()))
        client.__enter__()
        clients.append(client)
        return client

    yield create
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(createClient: Callable[..., TestClient]) -> TestClient:
    """Cliente con la configuracion por defecto."""
    return createClient()


def createReadyJob(client: TestClient) -> tuple[str, str]:
    """Pide una descarga, espera a que este lista y devuelve su ID y la URL del archivo."""
    response = client.post("/api/downloads", json={"url": videoUrl, "quality": "720"}, headers=authHeaders)
    assert response.status_code == 202
    jobId = response.json()["jobId"]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        status = client.get(f"/api/downloads/{jobId}", headers=authHeaders).json()
        if status["status"] == "ready":
            return jobId, status["fileUrl"]
        time.sleep(0.01)
    raise AssertionError("La descarga no ha terminado")


def testHealthIsPublicAndMinimal(client: TestClient) -> None:
    response = client.get("/api/health")
    assert (response.status_code, response.json()) == (200, {"ok": True})


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/status"), ("POST", "/api/downloads"), ("GET", "/api/downloads/x"), ("DELETE", "/api/downloads/x"),
])
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer mal"}])
def testEverythingElseNeedsTheToken(client: TestClient, method: str, path: str, headers: dict[str, str]) -> None:
    response = client.request(method, path, headers=headers)
    assert response.status_code == 401
    assert "Token" in response.json()["error"]


def testStatus(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mainModule, "readVersion", lambda packageDir: "2026.12.12")
    body = client.get("/api/status", headers=authHeaders).json()
    assert body["ytDlpVersion"] == "2026.12.12"
    assert (body["activeJobs"], body["queuedJobs"], body["tmpUsedBytes"]) == (0, 0, 0)
    assert body["freeBytes"] > 0


def testFileIsDeliveredOnceAndDeleted(client: TestClient, createSettings: Callable[..., Settings]) -> None:
    jobId, fileUrl = createReadyJob(client)
    response = client.get(fileUrl)
    assert response.content == fileContent
    assert "Canción [jNQXAC9IVRw].mp4" in unquote(response.headers["Content-Disposition"])
    assert list(createSettings().downloadDir.iterdir()) == []
    assert client.get(fileUrl).status_code == 403
    assert client.get(f"/api/downloads/{jobId}", headers=authHeaders).status_code == 404


@pytest.mark.parametrize("ticket", ["", "x", "1.a.b", "ñ.ñ.ñ"])
def testFileNeedsAValidTicket(client: TestClient, ticket: str) -> None:
    jobId, _ = createReadyJob(client)
    # El token de la API tampoco sirve para el archivo.
    response = client.get(f"/api/downloads/{jobId}/file", params={"ticket": ticket}, headers=authHeaders)
    assert response.status_code == 403


def testDeleteRemovesTheJob(client: TestClient, createSettings: Callable[..., Settings]) -> None:
    jobId, fileUrl = createReadyJob(client)
    assert client.delete(f"/api/downloads/{jobId}", headers=authHeaders).status_code == 204
    assert list(createSettings().downloadDir.iterdir()) == []
    assert client.get(fileUrl).status_code == 403
    assert client.delete(f"/api/downloads/{jobId}", headers=authHeaders).status_code == 404


@pytest.mark.parametrize(("body", "expectedStatus"), [
    ({"url": "https://evil.com/watch?v=jNQXAC9IVRw"}, 400),
    ({"url": "https://www.youtube.com/playlist?list=PL1"}, 400),
    ({"url": videoUrl, "quality": "4320"}, 422),
    ({"url": videoUrl, "quality": "best; reboot"}, 422),
    ({}, 422),
    ([], 422),
])
def testInvalidRequestsAreRejected(client: TestClient, body: object, expectedStatus: int) -> None:
    response = client.post("/api/downloads", json=body, headers=authHeaders)
    assert response.status_code == expectedStatus
    assert set(response.json()) == {"error"}


def testLackOfSpaceReturns507(createClient: Callable[..., TestClient]) -> None:
    client = createClient(minFreeBytes=10**18)
    response = client.post("/api/downloads", json={"url": videoUrl}, headers=authHeaders)
    assert response.status_code == 507
    assert "espacio" in response.json()["error"]


def testRateLimitReturns429(createClient: Callable[..., TestClient]) -> None:
    client = createClient(rateLimitPerMinute=10)
    statuses = [client.get("/api/downloads/x", headers=authHeaders).status_code for _ in range(12)]
    assert statuses == [404] * 10 + [429] * 2


def testRepeatedWrongTokensBlockTheAddress(client: TestClient) -> None:
    statuses = [client.get("/api/status", headers={"Authorization": "Bearer mal"}).status_code for _ in range(11)]
    assert statuses == [401] * 10 + [429]
    assert client.get("/api/downloads/x", headers=authHeaders).status_code == 429
    # El healthcheck no puede verse afectado.
    assert client.get("/api/health").status_code == 200


def testCorsOnlyAllowsTheExtension(client: TestClient) -> None:
    allowedOrigin = f"chrome-extension://{testExtensionId}"
    allowed = client.get("/api/health", headers={"Origin": allowedOrigin})
    assert allowed.headers["access-control-allow-origin"] == allowedOrigin
    for origin in ("https://www.youtube.com", f"chrome-extension://{'a' * 32}", "null"):
        assert "access-control-allow-origin" not in client.get("/api/health", headers={"Origin": origin}).headers


def testDocumentationIsNotExposed(client: TestClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def testContentDispositionCannotBeBroken() -> None:
    header = buildContentDisposition('a"b\\c\r\nX-Evil: 1ñ.mp4')
    assert "\r" not in header and "\n" not in header
    assert header.count('"') == 2
