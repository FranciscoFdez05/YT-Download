"""Tests de la configuracion y de su coherencia con la extension."""

import base64
import hashlib
import json
from pathlib import Path

import pytest

from app.config import ConfigError, appVersion, loadSettings
from conftest import testExtensionId, testToken

serverDir = Path(__file__).resolve().parent.parent
manifest = json.loads((serverDir.parent / "extension" / "manifest.json").read_text(encoding="utf-8"))
baseEnvironment = {"API_TOKEN": testToken, "ALLOWED_EXTENSION_ID": testExtensionId}


def readEnvExample() -> dict[str, str]:
    """Lee las variables de .env.example."""
    lines = (serverDir / ".env.example").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def testExampleIdIsTheOneOfTheExtension() -> None:
    # Chrome deriva el ID de los primeros 16 bytes del SHA-256 de la clave publica.
    digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
    extensionId = "".join(chr(ord("a") + int(digit, 16)) for digit in digest)
    assert readEnvExample()["ALLOWED_EXTENSION_ID"] == extensionId == testExtensionId


def testExtensionAndServerShareTheVersion() -> None:
    assert manifest["version"] == appVersion


def testExampleFileIsValid() -> None:
    settings = loadSettings({**readEnvExample(), "API_TOKEN": testToken})
    assert settings == loadSettings({**baseEnvironment, "DATA_DIR": "./data", "LOGS_DIR": "./logs",
                                     "DOWNLOAD_DIR": "./downloads"})


def testDefaults() -> None:
    settings = loadSettings(baseEnvironment)
    assert settings.maxTmpBytes == 5 * 1024**3
    assert settings.minFreeBytes == 2 * 1024**3
    assert (settings.fileTtlSeconds, settings.maxConcurrentJobs, settings.maxQueue) == (1800, 1, 10)
    assert settings.autoUpdateYtDlp


@pytest.mark.parametrize("changes", [
    {"API_TOKEN": ""},
    {"API_TOKEN": "corto"},
    {"ALLOWED_EXTENSION_ID": ""},
    {"ALLOWED_EXTENSION_ID": "*"},
    {"MAX_TMP_GB": "mucho"},
    {"MAX_TMP_GB": "nan"},
    {"MAX_CONCURRENT_JOBS": "0"},
    {"MAX_QUEUE": "-1"},
])
def testInvalidValuesAreRejected(changes: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        loadSettings({**baseEnvironment, **changes})


def testWorkerDoesNotNeedTheToken() -> None:
    assert loadSettings({"ALLOWED_EXTENSION_ID": testExtensionId}, requireToken=False).apiToken == ""


def testTokenIsNotInTheRepr() -> None:
    assert testToken not in repr(loadSettings(baseEnvironment))
