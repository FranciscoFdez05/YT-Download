#!/usr/bin/env sh
# Levanta el servidor, con la misma logica que el docker-up.sh de PorfolioManager. Se encarga
# de lo que hay que hacer antes de "docker compose up":
#
#   1. Crear .env a partir de .env.example si no existe, y generar el token si falta.
#   2. Preguntar desde donde se accede, solo si aun no esta decidido.
#   3. Preguntar el puerto, con el actual como respuesta por defecto.
#   4. Crear las carpetas con tu usuario y guardar PUID y PGID.
#   5. Etiquetar la imagen con la version, para que docker-update.sh pueda volver atras.
#
# Sin terminal (cron, otro script) no pregunta nada y usa lo que haya en .env.
#
# Uso: ./docker-up.sh [argumentos extra para docker compose up]
set -e
cd "$(dirname "$0")"
. ./docker-common.sh

requireNormalUser
requireWritableFolder
requireDocker

hasTerminal=0
[ ! -t 0 ] || hasTerminal=1

# Pregunta con un valor por defecto. Deja la respuesta en $answer.
askValue() {
    printf '%s [%s]: ' "$1" "$2"
    # Con Ctrl+D se cierra: tratarlo como una respuesta vacia repetiria la pregunta sin fin.
    read -r answer || { printf '\nCerrado. No se ha arrancado nada.\n'; exit 130; }
    [ -n "$answer" ] || answer="$2"
}

# --- 1. .env y token ----------------------------------------------------------

if [ ! -f .env ]; then
    (umask 077 && cp .env.example .env)
    echo "Creado .env a partir de .env.example."
fi
chmod 600 .env

# Solo se genera cuando falta: cambiarlo obligaria a configurar otra vez la extension.
isNewToken=0
if [ -z "$(getEnvValue API_TOKEN)" ]; then
    apiToken=$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')
    if [ "${#apiToken}" -ne 64 ]; then
        showError "no se pudo generar el token."
        exit 1
    fi
    setEnvValue API_TOKEN "$apiToken"
    isNewToken=1
    echo "Token generado."
fi
checkExtensionId

# --- 2. Acceso ----------------------------------------------------------------

# Pregunta por que direccion se llega al servidor y la guarda. Se hace una sola vez: para
# repetirlo, se deja BIND_ADDRESS vacio en .env.
askAccess() {
    lanAddress=$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1)
    tailscaleAddress=""
    tailscaleName=""
    if command -v tailscale >/dev/null 2>&1; then
        tailscaleAddress=$(tailscale ip -4 2>/dev/null | head -n 1) || tailscaleAddress=""
        tailscaleName=$(tailscale status --json 2>/dev/null \
            | sed -n 's/^ *"DNSName": *"\([^"]*\)\.".*/\1/p' | head -n 1) || tailscaleName=""
    fi

    echo
    echo "Desde donde vas a usar el servidor? Nunca lo expongas a internet."
    echo "  1) Red local, sin cifrar           (${lanAddress:-no detectada})"
    echo "  2) Tailscale con HTTPS, recomendado (${tailscaleName:-no detectado})"
    echo "  3) Otra direccion de este servidor, por ejemplo la de WireGuard"
    while true; do
        askValue "Opcion" "$([ -n "$tailscaleName" ] && echo 2 || echo 1)"
        case "$answer" in
            1) bindAddress="$lanAddress"; caddyMode="http" ;;
            2) bindAddress="$tailscaleAddress"; caddyMode="https" ;;
            3) askValue "Direccion IP" "127.0.0.1"; bindAddress="$answer"; caddyMode="http" ;;
            *) echo "  Escribe 1, 2 o 3." >&2; continue ;;
        esac
        if [ "$caddyMode" = "https" ] && { [ -z "$tailscaleName" ] || [ -z "$tailscaleAddress" ]; }; then
            echo "  Tailscale no esta instalado o no ha iniciado sesion." >&2
            continue
        fi
        # Si la direccion no es de este equipo, Docker fallaria despues con un mensaje confuso.
        if [ -n "$bindAddress" ] && { [ "$bindAddress" = "127.0.0.1" ] \
            || ip -4 -o addr 2>/dev/null | grep -qF " $bindAddress/"; }; then
            break
        fi
        echo "  La direccion '${bindAddress}' no es de este servidor." >&2
    done
    setEnvValue CADDY_MODE "$caddyMode"
    [ "$caddyMode" = "http" ] || setEnvValue TAILSCALE_HOST "$tailscaleName"
    # La ultima, porque es la que indica que la pregunta ya esta respondida.
    setEnvValue BIND_ADDRESS "$bindAddress"
}

if [ -z "$(getEnvValue BIND_ADDRESS)" ]; then
    if [ "$hasTerminal" -eq 1 ]; then
        askAccess
    else
        echo "AVISO: BIND_ADDRESS esta vacio en .env y no hay terminal para preguntar. Solo se" >&2
        echo "       podra acceder desde este mismo equipo." >&2
    fi
fi

# --- 3. Puerto ----------------------------------------------------------------

# Se pregunta en cada arranque con terminal: un puerto ocupado es el tropiezo mas comun de
# una instalacion nueva, y si no, se descubre tarde y mal. Enter lo deja como esta.
serverPort=$(getEnvValue PORT)
[ -n "$serverPort" ] || serverPort=5090
if [ "$hasTerminal" -eq 1 ]; then
    while true; do
        askValue "Sobre que puerto funciona el servidor" "$serverPort"
        case "$answer" in
            *[!0-9]*|0*|??????*) ;;
            *)
                if [ "$answer" -ge 1024 ] && [ "$answer" -le 65535 ]; then
                    if ! isForeignPort "$answer"; then
                        serverPort="$answer"
                        break
                    fi
                    echo "  El puerto $answer lo usa otro servicio de este equipo." >&2
                    continue
                fi
                ;;
        esac
        echo "  Tiene que ser un numero entre 1024 y 65535." >&2
    done
elif isForeignPort "$serverPort"; then
    showError "el puerto $serverPort lo usa otro servicio de este equipo." "Cambia PORT en .env."
    exit 1
fi
setEnvValue PORT "$serverPort"

# --- 4. Carpetas, usuario y certificado ---------------------------------------

setEnvValue PUID "$(id -u)"
setEnvValue PGID "$(id -g)"
createFolders
renewCertificate

# --- 5. Arranque --------------------------------------------------------------

YTDOWNLOAD_VERSION=$(getAppVersion)
export YTDOWNLOAD_VERSION

showStep "Construyendo la imagen $YTDOWNLOAD_VERSION (la primera vez tarda varios minutos)"
docker compose build

showStep "Levantando"
# Separados: una construccion rota si debe parar aqui. "up", en cambio, da error si la API no
# esta sana a tiempo, porque el worker depende de ella, y cortar se saltaria el diagnostico.
upFailed=0
docker compose up -d "$@" || upFailed=1

if ! waitForHealth; then
    showError "el servidor no ha superado la comprobacion de salud."
    docker compose ps >&2 || true
    docker compose logs --tail=100 >&2 || true
    exit 1
fi
# La API acabo sana, pero tardo mas de lo que "up" esperaba: falta lo que dependia de ella.
if [ "$upFailed" -eq 1 ]; then
    docker compose up -d "$@"
fi
reloadCertificate

echo
echo "YT-Download $YTDOWNLOAD_VERSION levantado:"
echo "  URL          : $(getServerUrl)"
echo "  Panel web    : la misma URL, con el token"
echo "  yt-dlp       : $(getYtDlpVersion || echo 'NO RESPONDE, mira docker compose logs')"
echo "  Escribe como : uid $(id -u), gid $(id -g)"
if [ "$(getEnvValue CADDY_MODE)" != "https" ]; then
    echo
    echo "Por HTTP, el token y los videos viajan sin cifrar por la red. Puedes activar el HTTPS en"
    echo "el panel web (puerto $(getEnvValue HTTPS_PORT)), o usar Tailscale con HTTPS: deja BIND_ADDRESS"
    echo "vacio en .env y vuelve a ejecutar ./docker-setup."
fi
if [ "$isNewToken" -eq 1 ]; then
    echo
    if [ "$hasTerminal" -eq 1 ]; then
        echo "Pega la URL y este token en las opciones de la extension. No se vuelve a mostrar:"
        echo "  $(getEnvValue API_TOKEN)"
    else
        # La salida puede estar yendo a un log.
        echo "Token nuevo. Para verlo: grep API_TOKEN .env"
    fi
fi
echo
echo "Para actualizar mas adelante: ./docker-update.sh"
if command -v systemctl >/dev/null 2>&1 && ! systemctl is-enabled --quiet "$updaterUnit.timer" 2>/dev/null; then
    echo "Para hacerlo desde el panel web, instala una vez el vigilante:"
    echo "    sudo sh ./tools/actualizador/instalar.sh"
fi
