#!/usr/bin/env sh
# Instala el vigilante de actualizaciones como temporizador de systemd, para que funcione el
# boton Actualizar del panel. Se puede repetir, y hay que hacerlo si se mueve el proyecto.
#
# Uso: sudo sh ./tools/actualizador/instalar.sh
set -e
projectDir=$(cd "$(dirname "$0")/../.." && pwd)
cd "$projectDir"
. ./docker-common.sh

unitDir=/etc/systemd/system

if [ "$(id -u)" -ne 0 ]; then
    showError "hace falta sudo para crear el servicio de systemd." \
        "    sudo sh ./tools/actualizador/instalar.sh"
    exit 1
fi
if ! command -v systemctl >/dev/null 2>&1; then
    showError "este equipo no usa systemd." \
        "Programa tu mismo cada minuto, con tu usuario:" \
        "    sh $projectDir/tools/actualizador/vigilante.sh"
    exit 1
fi
# Estos caracteres tienen un significado propio en los archivos de systemd.
case "$projectDir" in
    *[%\"\\\$]*) showError "la ruta $projectDir tiene caracteres que systemd no admite."; exit 1 ;;
esac

# El vigilante corre como el dueño del proyecto, nunca como root: git y docker-update.sh se
# negarian a trabajar con otro usuario.
projectUser=$(stat -c '%U' "$projectDir")
if [ "$projectUser" = "root" ] || [ "$projectUser" = "UNKNOWN" ]; then
    showError "el proyecto tiene que pertenecer a tu usuario, no a $projectUser." \
        "    sudo chown -R TU_USUARIO: \"$(dirname "$projectDir")\""
    exit 1
fi
if ! runuser -u "$projectUser" -- docker info >/dev/null 2>&1; then
    showError "$projectUser no puede usar Docker." \
        "    sudo usermod -aG docker $projectUser"
    exit 1
fi

cat > "$unitDir/$updaterUnit.service" <<END
# Generado por tools/actualizador/instalar.sh, que lo sobrescribe.
[Unit]
Description=Vigilante de actualizaciones de YT-Download
Documentation=https://github.com/FranciscoFdez05/YT-Download
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=$projectUser
WorkingDirectory=$projectDir
ExecStart=/bin/sh "$projectDir/tools/actualizador/vigilante.sh"
# Construir la imagen puede tardar mucho en una Raspberry.
TimeoutStartSec=3600
END

cat > "$unitDir/$updaterUnit.timer" <<END
# Generado por tools/actualizador/instalar.sh, que lo sobrescribe.
[Unit]
Description=Busca cada 30 segundos actualizaciones de YT-Download pedidas en el panel

[Timer]
OnActiveSec=1s
OnUnitInactiveSec=30s
AccuracySec=5s

[Install]
WantedBy=timers.target
END

systemctl daemon-reload
systemctl enable --quiet "$updaterUnit.timer"
systemctl restart "$updaterUnit.timer"

echo "Vigilante instalado para $projectUser en $projectDir."
echo "  Estado     : systemctl status $updaterUnit.timer"
echo "  Registro   : journalctl -u $updaterUnit"
echo "  Desactivar : sudo systemctl disable --now $updaterUnit.timer"
