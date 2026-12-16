"""Tests de la consulta de la version publicada."""

import urllib.error
from email.message import Message

import pytest

from app.remoteVersion import RemoteVersionChecker, changelogPath, extractNotes, versionPath
from conftest import FakeClock

changelog = "# Changelog\n\n## [0.12.0] - 2027-01-02\n\n- Doce\n\n## [0.11.0] - 2027-01-01\n\n- Once\n\n## [0.10.0] - x\n\n- Diez\n"


class FakeRepository:
    """Repositorio en memoria que cuenta las consultas."""

    def __init__(self, version: str) -> None:
        """Crea el repositorio con una version publicada."""
        self.files = {versionPath: f'appVersion = "{version}"\n', changelogPath: changelog}
        self.error: Exception | None = None
        self.versionRequests = 0

    def fetch(self, path: str) -> str:
        """Devuelve un archivo o falla."""
        self.versionRequests += path == versionPath
        if self.error:
            raise self.error
        return self.files[path]


@pytest.mark.parametrize(("installed", "published", "expected"), [
    ("0.9.0", "0.10.0", True), ("0.10.0", "0.10.0", False), ("0.10.0", "0.9.0", False),
])
def testVersionsAreComparedAsNumbers(installed: str, published: str, expected: bool) -> None:
    result = RemoteVersionChecker(FakeRepository(published).fetch, installed).check()
    assert (result["hasUpdate"], result["publishedVersion"], result["error"]) == (expected, published, None)
    assert bool(result["notes"]) is expected


def testOnlyNewerNotesAreShown() -> None:
    notes = extractNotes(changelog, "0.10.0")
    assert notes.startswith("## [0.12.0]") and notes.endswith("- Once")
    assert extractNotes(changelog, "0.12.0") == ""
    assert extractNotes("sin versiones", "0.1.0") == ""


def testAnswersAreCached(clock: FakeClock) -> None:
    repository = FakeRepository("0.12.0")
    checker = RemoteVersionChecker(repository.fetch, "0.11.0", clock)
    checker.check()
    checker.check(isForced=True)
    assert repository.versionRequests == 1
    clock.advance(30)
    checker.check()
    assert repository.versionRequests == 1
    checker.check(isForced=True)
    assert repository.versionRequests == 2


def testFailuresAreRetriedSooner(clock: FakeClock) -> None:
    repository = FakeRepository("0.12.0")
    repository.error = urllib.error.HTTPError("", 403, "", Message(), None)
    checker = RemoteVersionChecker(repository.fetch, "0.11.0", clock)
    assert "limita" in checker.check()["error"]
    repository.error = None
    clock.advance(601)
    assert checker.check()["hasUpdate"] is True


def testUnexpectedContentIsAnError() -> None:
    repository = FakeRepository("0.12.0")
    repository.files[versionPath] = "<html>"
    result = RemoteVersionChecker(repository.fetch, "0.11.0").check()
    assert result["hasUpdate"] is None and result["error"]
