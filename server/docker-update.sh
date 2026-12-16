#!/usr/bin/env sh
# Actualiza la instalacion en marcha y la deja comprobada, con la misma logica que el
# docker-update.sh de PorfolioManager: git pull, construir, levantar, esperar a /api/health y,
# si la version nueva no responde, volver sola a la anterior.
#
# Dos diferencias, porque aqui lo que mas cambia es yt-dlp:
#   - Cada ejecucion reconstruye la imagen con el ultimo yt-dlp, aunque no haya codigo nuevo.
#   - Para darla por buena, yt-dlp tambien tiene que funcionar.
#
# Uso: ./docker-update.sh [--sin-pull]
set -e

# La copia desde la que se reejecuta vive en /tmp, asi que alli "dirname $0" ya no sirve.
projectDir="${projectDir:-$(cd "$(dirname "$0")" && pwd)}"
export projectDir
cd "$projectDir"

# Reejecutarse desde una copia: el pull puede reemplazar este fichero mientras sh lo lee, y
# las ordenes que quedasen por leer saldrian descolocadas. Si no se pudiera crear la copia se
# sigue igualmente: es una proteccion, no un requisito.
if [ -z "$updateCopy" ]; then
    updateCopy=$(mktemp "${TMPDIR:-/tmp}/docker-update.XXXXXX" 2>/dev/null) || updateCopy=""
    if [ -n "$updateCopy" ] && cp "$0" "$updateCopy" 2>/dev/null; then
        export updateCopy
        exitCode=0
        sh "$updateCopy" "$@" || exitCode=$?
        rm -f "$updateCopy"
        exit "$exitCode"
    fi
fi

. ./docker-common.sh

shouldPull=1
case "${1:-}" in
    "") ;;
    --sin-pull) shouldPull=0 ;;
    *) showError "opcion desconocida: $1" "Uso: ./docker-update.sh [--sin-pull]"; exit 1 ;;
esac

# --- 1. Comprobaciones previas ------------------------------------------------

showStep "Comprobando el estado local"
requireNormalUser
requireWritableFolder
# El vigilante ya lo tiene cuando lanza este script.
if [ -z "${updatePhaseFile:-}" ]; then
    if ! takeUpdateLock; then
        showError "ya hay otra actualizacion en marcha." "Espera a que termine y repitelo."
        exit 1
    fi
    trap releaseUpdateLock EXIT
    trap 'exit 130' INT TERM HUP
fi
setUpdatePhase checking
requireDocker
if [ -z "$(getEnvValue API_TOKEN)" ]; then
    showError "esto es una instalacion nueva." "Usa ./docker-setup"
    exit 1
fi
if [ "$shouldPull" -eq 1 ] && ! git diff --quiet HEAD -- . 2>/dev/null; then
    showError "hay cambios locales en archivos del proyecto y el pull chocaria con ellos." \
        "Para configurar esta instalacion usa .env, que no se versiona." \
        "Para ver que has cambiado:  git diff HEAD" \
        "Para actualizar sin pull:   ./docker-update.sh --sin-pull"
    exit 1
fi

previousVersion=$(getAppVersion)
[ -n "$previousVersion" ] || previousVersion="desconocida"
echo "Version instalada: $previousVersion"

# La imagen a la que volver se guarda por su ID. La version no basta: al renovar solo yt-dlp
# no cambia, y la imagen nueva se queda con la etiqueta de la anterior.
rollbackTag="yt-download:anterior"
previousImage=$(docker inspect --format '{{.Image}}' YT-Download 2>/dev/null) || previousImage=""
if [ -n "$previousImage" ]; then
    docker tag "$previousImage" "$rollbackTag"
else
    echo "AVISO: el servidor no esta en marcha, asi que no habra imagen a la que volver." >&2
fi

# --- 2. Traer los cambios -----------------------------------------------------

if [ "$shouldPull" -eq 1 ]; then
    showStep "Descargando la version nueva"
    setUpdatePhase downloading
    git pull --ff-only
    # Las funciones compartidas tambien pueden haber cambiado.
    . ./docker-common.sh
fi

newVersion=$(getAppVersion)
[ -n "$newVersion" ] || newVersion="desconocida"
if [ "$newVersion" = "$previousVersion" ]; then
    echo "Ya estabas en la $newVersion. Se reconstruye igualmente para renovar yt-dlp."
else
    echo "Actualizando: $previousVersion -> $newVersion"
    if [ -f ../CHANGELOG.md ]; then
        showStep "Novedades de la $newVersion"
        awk '/^## \[/{n++} n==1{print} n==2{exit}' ../CHANGELOG.md
    fi
fi
YTDOWNLOAD_VERSION="$newVersion"
export YTDOWNLOAD_VERSION

# --- 3. Carpetas, usuario y certificado ---------------------------------------

# Lo mismo que docker-up.sh, sin preguntar: el puerto y el acceso salen de .env.
checkExtensionId
setEnvValue PUID "$(id -u)"
setEnvValue PGID "$(id -g)"
createFolders
renewCertificate

# --- 4. Construir y levantar --------------------------------------------------

showStep "Construyendo la imagen $newVersion con el ultimo yt-dlp"
setUpdatePhase building
# Un valor distinto cada vez invalida la cache de la capa de yt-dlp en el Dockerfile.
YTDLP_REFRESH=$(date +%s)
export YTDLP_REFRESH
# Si falla, "set -e" termina aqui y el servidor sigue en marcha con la imagen de antes.
docker compose build

showStep "Levantando"
setUpdatePhase starting
# "up" da error si la API no esta sana a tiempo, porque el worker depende de ella. No puede
# cortar el script: quien decide es la espera de abajo, y si no responde hay que volver atras.
upFailed=0
docker compose up -d || upFailed=1

# --- 5. Comprobar que arranca de verdad ---------------------------------------

showStep "Esperando a que responda (hasta ${healthTimeout}s)"
setUpdatePhase waiting
ytDlpVersion=""
if waitForHealth && ytDlpVersion=$(getYtDlpVersion) && [ -n "$ytDlpVersion" ]; then
    if [ "$upFailed" -eq 1 ]; then
        docker compose up -d \
            || echo "AVISO: la API responde, pero algun servicio no ha arrancado: docker compose ps" >&2
    fi
    reloadCertificate
    # Las imagenes que han perdido su etiqueta ocupan sitio en la tarjeta SD.
    docker image prune -f --filter "label=io.github.franciscofdez05.project=yt-download" >/dev/null 2>&1 || true
    showStep "Actualizacion correcta"
    echo "Version $newVersion con yt-dlp $ytDlpVersion en marcha en $(getServerUrl)"
    exit 0
fi

# --- 6. Vuelta atras ----------------------------------------------------------

showError "la version $newVersion no funciona. Volviendo atras."
echo
echo "Ultimas lineas del log:"
docker compose logs --tail=40 2>&1 || true

if [ -z "$previousImage" ]; then
    showError "no hay imagen anterior; no se puede volver sola."
    exit 1
fi

showStep "Levantando de nuevo la imagen anterior ($previousVersion)"
setUpdatePhase rollingBack
# La etiqueta de la version pasa a la imagen anterior: asi un "docker compose up" a mano
# tampoco levanta la que ha fallado.
docker tag "$rollbackTag" "yt-download:$newVersion"
docker compose up -d --no-build --force-recreate || true
if waitForHealth; then
    docker compose up -d --no-build
    echo "Se ha vuelto a la imagen anterior y responde."
    if [ "$newVersion" != "$previousVersion" ]; then
        echo "El codigo del repositorio SI esta actualizado. Para dejarlo tambien como estaba:"
        echo "    git checkout v$previousVersion"
    fi
else
    showError "la imagen anterior tampoco ha arrancado del todo." "Mira: docker compose ps"
fi
exit 1
