"""Genera app/THIRD-PARTY-NOTICES.txt con las licencias de lo que va dentro de la app.

Hay que repetirlo al cambiar las dependencias de app/Cargo.toml. Uso, desde la raiz del proyecto:
    python tools/generateNotices.py
"""

import json
import subprocess
from pathlib import Path

appDir = Path(__file__).resolve().parent.parent / "app"
appPackage = "yt-download-app"
target = "x86_64-pc-windows-msvc"
# De las licencias que ofrece cada paquete se usa la mas corta de cumplir, casi siempre MIT.
licensePatterns = ("LICENSE-MIT*", "LICENSE.MIT*", "LICENSE-0BSD*", "LICENSE*", "COPYING*")
separator = "=" * 80

introduction = """YT-Download incluye el codigo de los proyectos de esta lista, con sus licencias.

Ademas, al abrirse descarga estos programas, que no van dentro y conservan su propia licencia:

- yt-dlp (Unlicense): https://github.com/yt-dlp/yt-dlp
- FFmpeg (GPL 3.0 o posterior): https://ffmpeg.org. Ejecutable: https://github.com/eugeneware/ffmpeg-static
- QuickJS-ng (MIT): https://github.com/quickjs-ng/quickjs
"""


def runCargo(*arguments: str) -> str:
    """Ejecuta cargo en la carpeta de la app.

    Args:
        arguments: Argumentos.

    Returns:
        Su salida.
    """
    return subprocess.run(["cargo", *arguments], cwd=appDir, check=True, capture_output=True, encoding="utf-8").stdout


def findLicense(packageDir: Path) -> str:
    """Lee la licencia de un paquete.

    Args:
        packageDir: Carpeta con su codigo.

    Returns:
        Texto de la licencia.

    Raises:
        FileNotFoundError: Si el paquete no la incluye.
    """
    for pattern in licensePatterns:
        for licensePath in sorted(packageDir.glob(pattern)):
            return licensePath.read_text(encoding="utf-8").strip()
    raise FileNotFoundError(f"{packageDir.name} no incluye su licencia")


def main() -> None:
    """Escribe el archivo de avisos."""
    treeLines = runCargo("tree", "--locked", "-e", "normal", "--target", target, "--prefix", "none", "--format", "{p}")
    usedPackages = {tuple(line.split()[:2]) for line in treeLines.splitlines()}
    metadata = json.loads(runCargo("metadata", "--locked", "--format-version", "1"))
    sections = [introduction.strip()]
    for package in sorted(metadata["packages"], key=lambda item: item["name"]):
        if package["name"] == appPackage or (package["name"], f"v{package['version']}") not in usedPackages:
            continue
        title = f"{package['name']} {package['version']} ({package['license']})\n{package['repository'] or ''}".strip()
        sections.append(f"{title}\n\n{findLicense(Path(package['manifest_path']).parent)}")
    sysroot = Path(runCargo("rustc", "--quiet", "--", "--print", "sysroot").strip())
    # La biblioteca y cargo comparten licencia, y cada instalacion de Rust trae la de cargo.
    rustLicense = sysroot / "share" / "doc" / "cargo" / "LICENSE-MIT"
    sections.append(
        "Biblioteca estandar de Rust (MIT OR Apache-2.0)\nhttps://github.com/rust-lang/rust\n\n"
        "Copyright (c) The Rust Project Contributors\n\n"
        + rustLicense.read_text(encoding="utf-8").strip()
    )
    noticesPath = appDir / "THIRD-PARTY-NOTICES.txt"
    noticesPath.write_text(f"\n\n{separator}\n".join(sections) + "\n", encoding="utf-8", newline="\r\n")
    print(f"{len(sections) - 1} avisos en {noticesPath.name}")


if __name__ == "__main__":
    main()
