"""Tests del vigilante, con un docker-update.sh de mentira en una carpeta temporal."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

serverDir = Path(__file__).resolve().parent.parent
shellPath = shutil.which("sh")
pytestmark = pytest.mark.skipif(shellPath is None, reason="Hace falta sh")

successScript = """. ./docker-common.sh
setUpdatePhase building
cp data/update/state.json during.json
cp data/update/phase.json phase.json
[ ! -e data/update/request.json ] || echo "la peticion sigue ahi"
printf '\\033[31mcon "comillas" \\\\ y ñ\\033[0m\\nsegunda\\n'
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Carpeta server/ minima, con una actualizacion que funciona."""
    (tmp_path / "tools/actualizador").mkdir(parents=True)
    for name in ("docker-common.sh", "tools/actualizador/vigilante.sh"):
        shutil.copy(serverDir / name, tmp_path / name)
    writeUpdateScript(tmp_path, successScript)
    return tmp_path


def writeUpdateScript(project: Path, content: str) -> None:
    """Sustituye la actualizacion."""
    (project / "docker-update.sh").write_text(content, encoding="utf-8", newline="\n")


def runWatcher(project: Path) -> None:
    """Hace una pasada del vigilante."""
    subprocess.run(
        [str(shellPath), "tools/actualizador/vigilante.sh"], cwd=project, check=True, timeout=60, capture_output=True
    )


def requestUpdate(project: Path) -> Path:
    """Deja una peticion como la de la API."""
    requestPath = project / "data/update/request.json"
    requestPath.parent.mkdir(parents=True, exist_ok=True)
    requestPath.write_text('{"requestedAt": 1}', encoding="utf-8")
    return requestPath


def readState(project: Path) -> dict[str, object]:
    """Lee el estado que veria la API."""
    return json.loads((project / "data/update/state.json").read_text(encoding="utf-8"))


def testIdlePassOnlyBeats(project: Path) -> None:
    runWatcher(project)
    assert [path.name for path in (project / "data/update").iterdir()] == ["heartbeat"]


def testUpdateRunsOnceAndReportsTheResult(project: Path) -> None:
    requestPath = requestUpdate(project)
    runWatcher(project)
    state = readState(project)
    assert (state["status"], state["output"]) == ("succeeded", 'con "comillas" \\ y ñ\nsegunda\n')
    assert json.loads((project / "during.json").read_text())["status"] == "running"
    assert json.loads((project / "phase.json").read_text()) == {"phase": "building"}
    assert not requestPath.exists()
    assert not (project / ".update.lock").exists()
    (project / "during.json").unlink()
    runWatcher(project)
    assert not (project / "during.json").exists()


def testFailureIsReported(project: Path) -> None:
    writeUpdateScript(project, "echo roto >&2\nexit 1\n")
    requestUpdate(project)
    runWatcher(project)
    assert (readState(project)["status"], readState(project)["output"]) == ("failed", "roto\n")


def testOldRequestIsDiscarded(project: Path) -> None:
    requestPath = requestUpdate(project)
    oldMoment = time.time() - 700
    os.utime(requestPath, (oldMoment, oldMoment))
    runWatcher(project)
    assert not requestPath.exists()
    assert not (project / "during.json").exists()


def testRequestWaitsForAManualUpdate(project: Path) -> None:
    requestPath = requestUpdate(project)
    # Sin pid y recien creado: otro proceso lo acaba de tomar.
    lockDir = project / ".update.lock"
    lockDir.mkdir()
    runWatcher(project)
    assert requestPath.exists() and lockDir.exists()


def testLockOfADeadProcessIsReplaced(project: Path) -> None:
    requestUpdate(project)
    lockDir = project / ".update.lock"
    lockDir.mkdir()
    (lockDir / "pid").write_text("99999999\n")
    runWatcher(project)
    assert readState(project)["status"] == "succeeded"
    assert not lockDir.exists()


def testInterruptedUpdateIsMarkedAsFailed(project: Path) -> None:
    requestUpdate(project).unlink()
    (project / "data/update/state.json").write_text('{"status": "running", "updatedAt": 1, "output": ""}\n')
    runWatcher(project)
    assert readState(project)["status"] == "failed"
