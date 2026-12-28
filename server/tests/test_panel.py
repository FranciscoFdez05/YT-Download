"""Tests de las rutas del panel web."""

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import createApp
from app.remoteVersion import RemoteVersionChecker
from conftest import testToken
from test_api import InstantDownloader, createReadyJob
from test_httpsManager import FakeProxy

authHeaders = {"Authorization": f"Bearer {testToken}"}
validLimits = {"maxTmpGb": 3, "minFreeGb": 0, "maxFilesizeGb": 8, "fileTtlMinutes": 45}


def fetchNothing(path: str) -> str:
    """Sustituye a GitHub sin conexion."""
    raise OSError("sin red")


@pytest.fixture
def openClient(createSettings: Callable[..., Settings]) -> Iterator[Callable[..., TestClient]]:
    """Abre clientes que comparten las carpetas, como tras un reinicio."""
    clients: list[TestClient] = []

    def openOne(**changes: object) -> TestClient:
        application = createApp(createSettings(**changes), InstantDownloader(), FakeProxy(), RemoteVersionChecker(fetchNothing))
        client = TestClient(application, base_url="http://192.168.1.50:5090")
        client.__enter__()
        clients.append(client)
        return client

    yield openOne
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(openClient: Callable[..., TestClient]) -> TestClient:
    """Cliente con la configuracion por defecto."""
    return openClient()


def testPageIsPublicAndProtected(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert testToken not in response.text
    policy = response.headers["Content-Security-Policy"]
    assert "script-src 'self';" in policy
    assert "connect-src 'self' https://192.168.1.50:5443;" in policy
    for path, mediaType in (("/panel/panel.js", "text/javascript"), ("/panel/panel.css", "text/css")):
        assert client.get(path).headers["content-type"].startswith(mediaType)


def testHostCannotInjectIntoThePolicy(client: TestClient) -> None:
    policy = client.get("/", headers={"Host": "x; script-src *"}).headers["Content-Security-Policy"]
    assert "connect-src 'self';" in policy
    assert "script-src *" not in policy


@pytest.mark.parametrize("path", ["/panel/index.html", "/panel/..%2fmain.py", "/panel/%2e%2e/main.py"])
def testOnlyKnownFilesAreServed(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 404


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/jobs"), ("DELETE", "/api/jobs"), ("DELETE", "/api/jobs/x"), ("PUT", "/api/limits"),
    ("DELETE", "/api/limits"), ("GET", "/api/https"), ("PUT", "/api/https"), ("POST", "/api/https/certificate"),
    ("GET", "/api/https/ca.crt"), ("GET", "/api/update"), ("POST", "/api/update"), ("GET", "/api/update/version"),
])
def testDataNeedsTheToken(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401


def testJobsAreListedAndDeleted(client: TestClient, createSettings: Callable[..., Settings]) -> None:
    jobId, _ = createReadyJob(client)
    body = client.get("/api/jobs", headers=authHeaders).json()
    assert [(job["jobId"], job["status"], job["quality"]) for job in body["jobs"]] == [(jobId, "ready", "720")]
    assert 0 < body["jobs"][0]["expiresInSeconds"] <= 1800
    assert body["usedBytes"] > 0
    assert client.delete(f"/api/jobs/{jobId}", headers=authHeaders).status_code == 204
    assert client.delete(f"/api/jobs/{jobId}", headers=authHeaders).status_code == 404
    assert list(createSettings().downloadDir.iterdir()) == []


def testVideoBeingSentIsKept(client: TestClient) -> None:
    jobId, _ = createReadyJob(client)
    filePath = client.app.state.manager.beginTransfer(jobId)
    assert client.get("/api/jobs", headers=authHeaders).json()["jobs"][0]["expiresInSeconds"] is None
    assert client.delete(f"/api/jobs/{jobId}", headers=authHeaders).status_code == 409
    assert client.delete("/api/jobs", headers=authHeaders).json() == {"removedCount": 0}
    assert filePath.is_file()
    client.app.state.manager.finishTransfer(jobId, False)
    assert client.delete("/api/jobs", headers=authHeaders).json() == {"removedCount": 1}
    assert not filePath.exists()


def testLimitsApplyPersistAndReset(openClient: Callable[..., TestClient]) -> None:
    client = openClient()
    jobId, _ = createReadyJob(client)
    assert client.put("/api/limits", json=validLimits, headers=authHeaders).status_code == 204
    expectedLimits = {**validLimits, "isCustomized": True}
    body = client.get("/api/jobs", headers=authHeaders).json()
    assert body["limits"] == expectedLimits
    # Tambien para los videos que ya estaban listos, incluida la fecha que lee el worker.
    assert body["jobs"][0]["expiresInSeconds"] > 1800
    job = client.app.state.manager.jobs[jobId]
    assert (job.folder / ".lease").stat().st_mtime == pytest.approx(job.readyAt + 45 * 60, abs=1)

    restarted = openClient()
    assert restarted.get("/api/jobs", headers=authHeaders).json()["limits"] == expectedLimits
    assert restarted.delete("/api/limits", headers=authHeaders).status_code == 204
    limits = restarted.get("/api/jobs", headers=authHeaders).json()["limits"]
    assert (limits["fileTtlMinutes"], limits["isCustomized"]) == (30, False)


def testVideoSizeReachesTheDownloader(createSettings: Callable[..., Settings]) -> None:
    settings = createSettings()

    def openApp() -> TestClient:
        return TestClient(createApp(settings, versionChecker=RemoteVersionChecker(fetchNothing)))

    with openApp() as client:
        downloader = client.app.state.manager.downloader
        assert downloader.settings.maxFilesizeBytes == 5_000
        assert client.put("/api/limits", json=validLimits, headers=authHeaders).status_code == 204
        assert downloader.settings.maxFilesizeBytes == 8 * 1024**3
    with openApp() as client:
        downloader = client.app.state.manager.downloader
        assert downloader.settings.maxFilesizeBytes == 8 * 1024**3
        assert client.delete("/api/limits", headers=authHeaders).status_code == 204
        assert downloader.settings.maxFilesizeBytes == 5_000


def testLimitsSavedByOlderVersionsKeepTheVideoSize(
    openClient: Callable[..., TestClient], createSettings: Callable[..., Settings]
) -> None:
    (createSettings().dataDir / "limits.json").write_text('{"MAX_TMP_GB": 30}', encoding="utf-8")
    limits = openClient(maxFilesizeBytes=4 * 1024**3).get("/api/jobs", headers=authHeaders).json()["limits"]
    assert (limits["maxTmpGb"], limits["maxFilesizeGb"]) == (30, 4)


@pytest.mark.parametrize(("changes", "expectedStatus"), [
    ({"maxTmpGb": 0}, 400), ({"minFreeGb": -1}, 400), ({"fileTtlMinutes": 0}, 400), ({"maxTmpGb": "nan"}, 400),
    ({"maxFilesizeGb": 0}, 400),
    ({"fileTtlMinutes": "x"}, 422),
])
def testInvalidLimitsAreRejected(client: TestClient, changes: dict[str, object], expectedStatus: int) -> None:
    before = client.get("/api/jobs", headers=authHeaders).json()["limits"]
    response = client.put("/api/limits", json={**validLimits, **changes}, headers=authHeaders)
    assert response.status_code == expectedStatus
    assert client.get("/api/jobs", headers=authHeaders).json()["limits"] == before


def testHttpsFlow(client: TestClient) -> None:
    state = client.get("/api/https", headers=authHeaders).json()
    assert (state["isAvailable"], state["isActive"], state["certificates"]) == (True, False, [])
    assert state["suggestedNames"] == ["192.168.1.50"]
    assert client.get("/api/https/ca.crt", headers=authHeaders).status_code == 409
    assert client.put("/api/https", json={"isActive": True}, headers=authHeaders).status_code == 409

    names = {"names": ["192.168.1.50"]}
    state = client.post("/api/https/certificate", json=names, headers=authHeaders).json()
    assert [certificate["name"] for certificate in state["certificates"]] == names["names"]
    assert client.get("/api/https/ca.crt", headers=authHeaders).text == "PEM"
    assert client.put("/api/https", json={"isActive": True}, headers=authHeaders).json()["isActive"]


def testInvalidCertificateNamesAreExplained(client: TestClient) -> None:
    response = client.post("/api/https/certificate", json={"names": ["a b"]}, headers=authHeaders)
    assert response.status_code == 409
    assert "a b" in response.json()["error"]


def testUpdateNeedsTheWatcherAndIsAskedOnce(client: TestClient, createSettings: Callable[..., Settings]) -> None:
    assert client.get("/api/update", headers=authHeaders).json()["status"] == "idle"
    assert client.post("/api/update", headers=authHeaders).status_code == 409
    updateDir = createSettings().dataDir / "update"
    updateDir.mkdir()
    (updateDir / "heartbeat").touch()
    response = client.post("/api/update", headers=authHeaders)
    assert (response.status_code, response.json()["status"]) == (202, "pending")
    assert client.post("/api/update", headers=authHeaders).status_code == 409


def testVersionFailureIsExplained(client: TestClient) -> None:
    response = client.get("/api/update/version?isForced=true", headers=authHeaders)
    assert response.status_code == 200
    assert response.json()["hasUpdate"] is None
    assert "GitHub" in response.json()["error"]
