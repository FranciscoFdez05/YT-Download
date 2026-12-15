"""Tests del HTTPS con certificado propio, con un proxy simulado."""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.caddyProxy import CaddyProxy, ProxyError, buildCaddyfile
from app.httpsManager import HttpsManager, HttpsRequestError, HttpsState, normalizeNames

serverDir = Path(__file__).resolve().parent.parent
serverAddress = "192.168.1.50"


class FakeProxy:
    """Proxy que recuerda lo que se le carga."""

    def __init__(self) -> None:
        """Crea un proxy que funciona."""
        self.loadedFiles: list[str] = []
        self.rejectedText: str | None = None
        self.hasValidCertificate = True
        self.isListening = True

    def load(self, caddyfile: str) -> None:
        """Guarda la configuracion o la rechaza."""
        if self.rejectedText is not None and self.rejectedText in caddyfile:
            raise ProxyError("rechazada")
        self.loadedFiles.append(caddyfile)

    def getRootCertificate(self) -> str:
        """Devuelve una CA cualquiera."""
        return "PEM"

    def isHttpsListening(self) -> bool:
        """Dice si el puerto esta abierto."""
        return self.isListening

    def getCertificateExpiration(self, name: str) -> datetime:
        """Acepta o rechaza el certificado."""
        if not self.hasValidCertificate:
            raise ProxyError("certificado no válido")
        return datetime(2027, 1, 1, tzinfo=UTC)


@pytest.fixture
def proxy() -> FakeProxy:
    """Proxy simulado."""
    return FakeProxy()


@pytest.fixture
def createManager(tmp_path: Path, proxy: FakeProxy) -> Callable[..., HttpsManager]:
    """Crea gestores que comparten carpeta de datos, como tras un reinicio."""
    return lambda isManaged=False: HttpsManager(tmp_path, proxy, isManaged, sleep=lambda seconds: None)


def testNamesAreCleaned() -> None:
    rawNames = [" https://192.168.1.50:9080/ruta ", "Raspberry.Local", "192.168.1.50"]
    assert normalizeNames(rawNames) == (serverAddress, "raspberry.local")


@pytest.mark.parametrize("rawNames", [
    [], [""], ["a b"], ["a{b}"], ["host\nrespond"], ["192.168.1.999"], ["1.2.3"],
    ["::1"], ["*.casa.lan"], ["-a"], ["a" * 64], ["192.168.1.50", "10.0.0.1"], [f"host{index}" for index in range(11)],
])
def testInvalidNamesAreRejected(rawNames: list[str]) -> None:
    with pytest.raises(HttpsRequestError):
        normalizeNames(rawNames)


def testInitialConfigurationMatchesTheFile() -> None:
    def simplify(text: str) -> list[str]:
        lines = [line.strip() for line in text.splitlines()]
        return [line for line in lines if line and not line.startswith("#")]

    initialFile = (serverDir / "Caddyfile.http").read_text(encoding="utf-8")
    assert simplify(buildCaddyfile([], False)) == simplify(initialFile)


def testHttpIsAlwaysServed() -> None:
    for isActive in (False, True):
        caddyfile = buildCaddyfile(["raspberry.local", serverAddress], isActive)
        assert "http://:8080 {" in caddyfile
        assert "https://raspberry.local:8443, https://192.168.1.50:8443 {" in caddyfile
        assert f"default_sni {serverAddress}" in caddyfile
        # Antes de activarlo, el puerto HTTPS no lleva al servidor.
        assert len(re.findall("reverse_proxy", caddyfile)) == (2 if isActive else 1)


def testPrepareThenActivateSurvivesARestart(createManager: Callable[..., HttpsManager], proxy: FakeProxy) -> None:
    manager = createManager()
    manager.prepare([serverAddress])
    assert createManager().state == HttpsState((serverAddress,), False)
    manager.setActive(True, serverAddress)

    restarted = createManager()
    assert restarted.state == HttpsState((serverAddress,), True)
    proxy.loadedFiles.clear()
    restarted.converge()
    assert proxy.loadedFiles == [buildCaddyfile([serverAddress], True)]
    restarted.setActive(False, serverAddress)
    assert createManager().state == HttpsState((serverAddress,), False)


def testActivationNeedsACertificateForTheCurrentAddress(createManager: Callable[..., HttpsManager]) -> None:
    manager = createManager()
    with pytest.raises(HttpsRequestError, match="Emite primero"):
        manager.setActive(True, serverAddress)
    manager.prepare([serverAddress])
    with pytest.raises(HttpsRequestError, match="raspberry"):
        manager.setActive(True, "raspberry")
    assert not manager.state.isActive


def testNamesCannotChangeWhileActive(createManager: Callable[..., HttpsManager]) -> None:
    manager = createManager()
    manager.prepare([serverAddress])
    manager.setActive(True, serverAddress)
    with pytest.raises(HttpsRequestError, match="Desactiva"):
        manager.prepare(["otro"])


@pytest.mark.parametrize("failure", ["load", "certificate"])
def testFailuresRestoreThePreviousConfiguration(
    createManager: Callable[..., HttpsManager], proxy: FakeProxy, failure: str
) -> None:
    manager = createManager()
    manager.prepare([serverAddress])
    if failure == "load":
        proxy.rejectedText = "nuevo"
    else:
        proxy.hasValidCertificate = False
    with pytest.raises(ProxyError):
        manager.prepare(["nuevo"])
    assert proxy.loadedFiles[-1] == buildCaddyfile([serverAddress], False)
    assert manager.state == createManager().state == HttpsState((serverAddress,), False)


def testConvergenceOnlyActsWhenCaddyHasRestarted(createManager: Callable[..., HttpsManager], proxy: FakeProxy) -> None:
    manager = createManager()
    manager.prepare([serverAddress])
    proxy.loadedFiles.clear()
    manager.converge()
    assert proxy.loadedFiles == []
    proxy.isListening = False
    manager.converge()
    assert len(proxy.loadedFiles) == 1


def testTailscaleModeIsNotTouched(createManager: Callable[..., HttpsManager], proxy: FakeProxy) -> None:
    manager = createManager(True)
    for action in (lambda: manager.prepare([serverAddress]), lambda: manager.setActive(True, serverAddress),
                   manager.getRootCertificate):
        with pytest.raises(HttpsRequestError, match="Tailscale"):
            action()
    assert proxy.loadedFiles == []
    assert manager.describe()["isManagedByEnvironment"]


@pytest.mark.parametrize("content", ["{", "[]", '{"names": "x"}', '{"names": ["a b"], "isActive": true}'])
def testDamagedStateMeansOnlyHttp(createManager: Callable[..., HttpsManager], tmp_path: Path, content: str) -> None:
    (tmp_path / "https.json").write_text(content, encoding="utf-8")
    assert createManager().state == HttpsState()


def testUnreachableCaddyIsExplained() -> None:
    proxy = CaddyProxy("http://127.0.0.1:1", httpsPort=1)
    with pytest.raises(ProxyError, match="no responde"):
        proxy.load("")
    assert not proxy.isHttpsListening()
