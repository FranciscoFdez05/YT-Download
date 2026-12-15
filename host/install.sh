#!/usr/bin/env bash
# Uso: ./install.sh [vivaldi|chromium|chrome|brave|edge] [--uninstall]
set -euo pipefail

hostName="com.franciscofdez05.ytdlp"
hostFolder="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
browserName="${1:-vivaldi}"
configFolder="${XDG_CONFIG_HOME:-$HOME/.config}"

case "$browserName" in
  vivaldi) browserFolder="$configFolder/vivaldi" ;;
  chromium) browserFolder="$configFolder/chromium" ;;
  chrome) browserFolder="$configFolder/google-chrome" ;;
  brave) browserFolder="$configFolder/BraveSoftware/Brave-Browser" ;;
  edge) browserFolder="$configFolder/microsoft-edge" ;;
  *) echo "Navegador no válido. Usa vivaldi, chromium, chrome, brave o edge." >&2; exit 1 ;;
esac

manifestPath="$browserFolder/NativeMessagingHosts/$hostName.json"

if [[ "${2:-}" == "--uninstall" ]]; then
  rm -f -- "$manifestPath"
  echo "Host eliminado de $browserName."
  exit 0
fi

if ! python3 -c "import sys; sys.exit(sys.version_info < (3, 10))" 2>/dev/null; then
  echo "ERROR: hace falta Python 3.10 o superior como python3." >&2
  exit 1
fi

for programName in yt-dlp ffmpeg; do
  command -v "$programName" >/dev/null || echo "AVISO: falta $programName o no está en el PATH." >&2
done

mkdir -p -- "$(dirname "$manifestPath")"
chmod +x -- "$hostFolder/host.py"

# En Linux "path" debe ser absoluta, por eso se genera el manifiesto en vez de copiarlo.
python3 - "$hostFolder" "$hostName" "$manifestPath" <<'PYTHON'
import json
import sys
from pathlib import Path

hostFolder, hostName, manifestPath = sys.argv[1:]
manifest = json.loads((Path(hostFolder) / f"{hostName}.json").read_text(encoding="utf-8"))
manifest["path"] = str(Path(hostFolder) / "host.py")
Path(manifestPath).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
PYTHON

# Sin mensaje de entrada, el host arranca y termina sin hacer nada.
if ! "$hostFolder/host.py" </dev/null; then
  echo "ERROR: el host no arranca." >&2
  exit 1
fi

echo "Host registrado para $browserName. Reinicia el navegador."
