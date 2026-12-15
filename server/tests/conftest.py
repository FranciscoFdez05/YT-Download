"""Piezas comunes de los tests. Ninguno accede a la red ni ejecuta yt-dlp."""

import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings

testToken = "a" * 64
testExtensionId = "gpeidapjlomcejcdanfeghhkgcanmnhl"


class FakeClock:
    """Reloj que solo avanza cuando se le pide."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        """Crea el reloj parado en un instante."""
        self.now = now

    def __call__(self) -> float:
        """Devuelve el instante actual."""
        return self.now

    def advance(self, seconds: float) -> None:
        """Adelanta el reloj."""
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    """Reloj controlado por el test."""
    return FakeClock()


@pytest.fixture
def createSettings(tmp_path: Path) -> Callable[..., Settings]:
    """Crea configuraciones con carpetas temporales y sin minimo de disco libre."""
    folders = {name: tmp_path / name for name in ("downloads", "data", "logs")}
    for folder in folders.values():
        folder.mkdir()
    baseSettings = Settings(
        apiToken=testToken,
        allowedExtensionId=testExtensionId,
        downloadDir=folders["downloads"],
        dataDir=folders["data"],
        logsDir=folders["logs"],
        maxTmpBytes=10_000,
        minFreeBytes=0,
        maxVideoMinutes=120,
        maxFilesizeBytes=5_000,
        maxConcurrentJobs=1,
        maxQueue=2,
        fileTtlSeconds=1800,
        ticketTtlSeconds=120,
        rateLimitPerMinute=1000,
        autoUpdateYtDlp=False,
        caddyMode="http",
        bindAddress="192.168.1.50",
        httpPort=5090,
        httpsPort=5443,
        caddyAdminUrl="",
    )
    return lambda **changes: replace(baseSettings, **changes)
