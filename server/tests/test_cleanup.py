"""Tests de la limpieza de la carpeta temporal y de los limites de espacio."""

import os
from collections import namedtuple
from pathlib import Path

import pytest

from app import cleanup

now = 1_000_000.0


def createJob(downloadDir: Path, letter: str, sizeBytes: int = 10) -> Path:
    """Crea una carpeta de trabajo con un archivo a medio descargar."""
    jobFolder = downloadDir / (letter * 32)
    jobFolder.mkdir()
    (jobFolder / "video.mp4.part").write_bytes(b"x" * sizeBytes)
    return jobFolder


def testSweepExpiredRespectsTheTtl(tmp_path: Path) -> None:
    expired, current = createJob(tmp_path, "a"), createJob(tmp_path, "b")
    cleanup.setLease(expired, now - 1)
    cleanup.setLease(current, now + 1)
    assert cleanup.sweepExpired(tmp_path, now) == 1
    assert not expired.exists()
    assert current.exists()
    assert cleanup.sweepExpired(tmp_path, now + 2) == 1


def testFolderWithoutLeaseGetsAGracePeriod(tmp_path: Path) -> None:
    orphan = createJob(tmp_path, "a")
    os.utime(orphan, (now, now))
    assert cleanup.sweepExpired(tmp_path, now + cleanup.activeLeaseSeconds - 1) == 0
    assert cleanup.sweepExpired(tmp_path, now + cleanup.activeLeaseSeconds) == 1
    assert not orphan.exists()


def testSweepAllRemovesOrphansAndPartFiles(tmp_path: Path) -> None:
    cleanup.setLease(createJob(tmp_path, "a"), now + 9999)
    nestedFolder = createJob(tmp_path, "b") / "fragmentos"
    nestedFolder.mkdir()
    (nestedFolder / "trozo.part").touch()
    assert cleanup.sweepAll(tmp_path) == 2
    assert list(tmp_path.iterdir()) == []


def testForeignFilesAreNeverTouched(tmp_path: Path) -> None:
    (tmp_path / "fotos").mkdir()
    (tmp_path / "fotos" / "importante.jpg").touch()
    (tmp_path / "documento.txt").touch()
    (tmp_path / ("c" * 32)).touch()
    cleanup.sweepAll(tmp_path)
    cleanup.sweepExpired(tmp_path, now * 1e6)
    assert len(list(tmp_path.iterdir())) == 3
    assert (tmp_path / "fotos" / "importante.jpg").exists()


def testSymbolicLinksAreIgnored(tmp_path: Path) -> None:
    target = tmp_path / "real"
    target.mkdir()
    downloadDir = tmp_path / "downloads"
    downloadDir.mkdir()
    try:
        (downloadDir / ("a" * 32)).symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("El sistema no permite crear enlaces simbolicos")
    assert cleanup.sweepAll(downloadDir) == 0
    assert target.exists()


def testFolderBytesIncludesSubfolders(tmp_path: Path) -> None:
    createJob(tmp_path, "a", 100)
    createJob(tmp_path, "b", 50)
    assert cleanup.getFolderBytes(tmp_path) == 150


def testHasSpaceAppliesBothLimits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    createJob(tmp_path, "a", 100)
    diskUsage = namedtuple("diskUsage", "total used free")
    monkeypatch.setattr(cleanup.shutil, "disk_usage", lambda path: diskUsage(0, 0, 1000))
    assert cleanup.hasSpace(tmp_path, maxTmpBytes=100, minFreeBytes=1000)
    assert not cleanup.hasSpace(tmp_path, maxTmpBytes=99, minFreeBytes=0)
    assert not cleanup.hasSpace(tmp_path, maxTmpBytes=5000, minFreeBytes=1001)
    assert cleanup.hasSpace(tmp_path, maxTmpBytes=200, minFreeBytes=900, neededBytes=100)
    assert not cleanup.hasSpace(tmp_path, maxTmpBytes=200, minFreeBytes=0, neededBytes=101)
    assert not cleanup.hasSpace(tmp_path, maxTmpBytes=5000, minFreeBytes=900, neededBytes=101)


@pytest.mark.parametrize(("spaceAfter", "expectedEvicted", "expectedResult"), [
    (0, [], True),
    (1, ["viejo"], True),
    (2, ["viejo", "medio"], True),
    (9, ["viejo", "medio", "nuevo"], False),
])
def testMakeSpaceEvictsOldestFirst(spaceAfter: int, expectedEvicted: list[str], expectedResult: bool) -> None:
    evicted: list[str] = []
    candidates = [
        cleanup.EvictionCandidate("nuevo", 30),
        cleanup.EvictionCandidate("viejo", 10),
        cleanup.EvictionCandidate("medio", 20),
    ]
    assert cleanup.makeSpace(candidates, evicted.append, lambda: len(evicted) >= spaceAfter) is expectedResult
    assert evicted == expectedEvicted
