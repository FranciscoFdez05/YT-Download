"""Tests de la peticion de actualizacion y de su estado."""

import json
import os
from pathlib import Path

import pytest

from app.updateManager import UpdateManager, UpdateRequestError
from conftest import FakeClock


@pytest.fixture
def manager(tmp_path: Path, clock: FakeClock) -> UpdateManager:
    """Gestor con el vigilante recien visto."""
    updateManager = UpdateManager(tmp_path, clock)
    updateManager.folder.mkdir()
    beat(updateManager)
    return updateManager


def beat(manager: UpdateManager) -> None:
    """Simula una pasada del vigilante."""
    heartbeat = manager.folder / "heartbeat"
    heartbeat.touch()
    os.utime(heartbeat, (manager.clock(), manager.clock()))


def writeState(manager: UpdateManager, status: str, **extra: object) -> None:
    """Simula lo que escribe el vigilante."""
    content = {"status": status, "updatedAt": manager.clock(), "output": "registro", **extra}
    (manager.folder / "state.json").write_text(json.dumps(content), encoding="utf-8")


def testRequestNeedsALiveWatcher(manager: UpdateManager, clock: FakeClock) -> None:
    clock.advance(151)
    with pytest.raises(UpdateRequestError):
        manager.request()
    assert not (manager.folder / "request.json").exists()


def testFullCycle(manager: UpdateManager) -> None:
    assert manager.describe()["status"] == "idle"
    manager.request()
    # El resultado de la vez anterior no oculta la peticion nueva.
    writeState(manager, "succeeded")
    assert manager.describe()["status"] == "pending"
    with pytest.raises(UpdateRequestError):
        manager.request()

    (manager.folder / "request.json").unlink()
    writeState(manager, "running")
    (manager.folder / "phase.json").write_text('{"phase": "building"}', encoding="utf-8")
    current = manager.describe()
    assert (current["status"], current["phase"], current["output"]) == ("running", "building", "")
    with pytest.raises(UpdateRequestError):
        manager.request()

    writeState(manager, "failed")
    current = manager.describe()
    assert (current["status"], current["phase"], current["output"]) == ("failed", None, "registro")
    manager.request()


def testAbandonedStatesReleaseTheButton(manager: UpdateManager, clock: FakeClock) -> None:
    manager.request()
    clock.advance(601)
    assert (manager.describe()["status"], manager.describe()["isActive"]) == ("expired", False)
    beat(manager)
    manager.request()
    (manager.folder / "request.json").unlink()
    writeState(manager, "running")
    clock.advance(3701)
    assert (manager.describe()["status"], manager.describe()["isActive"]) == ("interrupted", False)


@pytest.mark.parametrize("content", ["", "[]", '{"status": 3, "updatedAt": "x"}', '{"status": "<b>"}'])
def testDamagedStateIsIgnored(manager: UpdateManager, content: str) -> None:
    (manager.folder / "state.json").write_text(content, encoding="utf-8")
    assert manager.describe()["status"] == "idle"


def testUnknownPhaseIsHidden(manager: UpdateManager) -> None:
    writeState(manager, "running")
    (manager.folder / "phase.json").write_text('{"phase": "otra"}', encoding="utf-8")
    assert manager.describe()["phase"] is None
