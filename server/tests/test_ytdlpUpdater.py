"""Tests de la actualizacion de yt-dlp, sin red ni pip."""

from pathlib import Path
from typing import Any

import pytest

from app import ytdlpUpdater, worker
from app.ytdlpUpdater import UpdateError, YtDlpUpdater, buildEnvironment, buildRequirements, getActiveOverride

imageVersion = "2026.1.1"


def createRelease(version: str) -> dict[str, Any]:
    """Crea unos metadatos de PyPI."""
    return {"version": version, "requires_dist": ["brotli; extra == 'default'", 'yt-dlp-ejs==0.9.0; extra == "default"']}


class FakeInstallation:
    """Simula pip y la comprobacion de la version instalada."""

    def __init__(self, dataDir: Path) -> None:
        """Crea la simulacion sobre una carpeta de datos."""
        self.release = createRelease("2026.2.2")
        self.installError: UpdateError | None = None
        self.brokenVersions: set[str] = set()
        self.installCount = 0
        self.updater = YtDlpUpdater(dataDir, lambda: self.release, self.install, self.readVersion)

    def install(self, requirements: list[str], targetDir: Path | None) -> None:
        """Deja en la carpeta un archivo con la version."""
        self.installCount += 1
        if self.installError:
            raise self.installError
        assert targetDir
        (targetDir / "version").write_text(requirements[0].removeprefix("yt-dlp=="))

    def readVersion(self, packageDir: Path | None) -> str:
        """Lee la version simulada."""
        version = (packageDir / "version").read_text() if packageDir else imageVersion
        if version in self.brokenVersions:
            raise UpdateError("no carga")
        return version


@pytest.fixture
def installation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeInstallation:
    """Instalacion simulada con la version de la imagen."""
    monkeypatch.setattr(ytdlpUpdater, "getImageVersion", lambda: imageVersion)
    return FakeInstallation(tmp_path)


def testNewVersionIsActivated(installation: FakeInstallation, tmp_path: Path) -> None:
    assert installation.updater.update() == "2026.2.2"
    assert getActiveOverride(tmp_path) == tmp_path / "ytdlpOverride" / "2026.2.2"


def testNothingIsInstalledWhenUpToDate(installation: FakeInstallation) -> None:
    installation.release = createRelease("2026.01.01")
    assert installation.updater.update() == imageVersion
    assert installation.installCount == 0


def testFailedInstallReturnsToTheImage(installation: FakeInstallation, tmp_path: Path) -> None:
    installation.updater.update()
    installation.release = createRelease("2026.3.3")
    installation.installError = UpdateError("sin red")
    with pytest.raises(UpdateError):
        installation.updater.update()
    assert getActiveOverride(tmp_path) is None
    assert not (tmp_path / "ytdlpOverride").exists()


def testBrokenVersionIsNeverActivated(installation: FakeInstallation, tmp_path: Path) -> None:
    installation.brokenVersions.add("2026.2.2")
    with pytest.raises(UpdateError):
        installation.updater.update()
    assert getActiveOverride(tmp_path) is None


def testOverrideThatStopsWorkingIsDiscarded(installation: FakeInstallation, tmp_path: Path) -> None:
    installation.updater.update()
    installation.brokenVersions.add("2026.2.2")
    assert installation.updater.getCurrentVersion() == imageVersion
    assert not (tmp_path / "ytdlpOverride").exists()


def testPreviousVersionIsKeptOnlyUntilTheNextUpdate(installation: FakeInstallation, tmp_path: Path) -> None:
    for version in ("2026.2.2", "2026.3.3", "2026.4.4"):
        installation.release = createRelease(version)
        installation.updater.update()
    folders = {entry.name for entry in (tmp_path / "ytdlpOverride").iterdir() if entry.is_dir()}
    assert folders == {"2026.3.3", "2026.4.4"}


def testNewerImageWinsOverTheOverride(
    installation: FakeInstallation, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installation.updater.update()
    monkeypatch.setattr(ytdlpUpdater, "getImageVersion", lambda: "2026.2.2")
    assert getActiveOverride(tmp_path) is None


@pytest.mark.parametrize("content", ["", "../../etc", "2026.9.9", "x"])
def testCorruptActiveFileIsIgnored(installation: FakeInstallation, tmp_path: Path, content: str) -> None:
    (tmp_path / "ytdlpOverride").mkdir()
    (tmp_path / "ytdlpOverride" / "active").write_text(content)
    assert getActiveOverride(tmp_path) is None


def testRequirementsPinTheMatchingEjs() -> None:
    assert buildRequirements(createRelease("2026.2.2"))[:2] == ["yt-dlp==2026.2.2", "yt-dlp-ejs==0.9.0"]


@pytest.mark.parametrize("release", [
    {}, {"version": "2026.2.2"}, {"version": "2026.2.2 --index-url=http://evil", "requires_dist": ["yt-dlp-ejs==0.9.0"]},
])
def testStrangeMetadataIsRejected(release: dict[str, Any]) -> None:
    with pytest.raises(UpdateError):
        buildRequirements(release)


def testTokenIsNotPassedToYtDlp(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("API_TOKEN", "secreto")
    environment = buildEnvironment(tmp_path)
    assert "secreto" not in environment.values()
    assert environment["PYTHONPATH"] == str(tmp_path)


def testUpdateIsDueOncePerDay(tmp_path: Path) -> None:
    assert worker.isUpdateDue(tmp_path, 0)
    checkFile = tmp_path / worker.lastCheckName
    checkFile.touch()
    checkedAt = checkFile.stat().st_mtime
    assert not worker.isUpdateDue(tmp_path, checkedAt + 3600)
    assert worker.isUpdateDue(tmp_path, checkedAt + 24 * 3600)
    assert worker.isUpdateDue(tmp_path, checkedAt - 3600)
