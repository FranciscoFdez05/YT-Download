# shellcheck shell=sh
# Funciones que comparten docker-up.sh y docker-update.sh. No se ejecuta solo:
# quien lo incluye ya esta en la carpeta server/.

# Nombre del servicio de la API en docker-compose.yml.
webService="web"
# Nombre del temporizador de systemd del vigilante de actualizaciones.
# shellcheck disable=SC2034  # Lo usa tools/actualizador/instalar.sh.
updaterUnit="yt-download-updater"
# Cerrojo de las actualizaciones. Fuera de data/, que el contenedor puede cambiar.
updateLock=".update.lock"
# Mas de lo que puede durar una: a partir de aqui, su numero de proceso ya sera de otro.
updateLockMinutes=120
# Segundos que se le dan a la API para responder tras arrancar.
healthTimeout=120

showError() {
    echo "ERROR: $1" >&2
    shift
    for errorLine in "$@"; do
        echo "       $errorLine" >&2
    done
}

showStep() {
    printf '\n== %s\n' "$*"
}

# Ejecutarlo con sudo dejaria .env y las carpetas como root, y el contenedor escribiria como
# root en ellas. Docker no necesita sudo si el usuario pertenece al grupo docker.
requireNormalUser() {
    if [ "$(id -u)" -eq 0 ]; then
        showError "no lo ejecutes con sudo ni como root." \
            "Usa tu usuario normal. Si Docker te pide permisos, añadelo al grupo docker:" \
            "    sudo usermod -aG docker TU_USUARIO    (y vuelve a iniciar sesion)"
        exit 1
    fi
}

requireWritableFolder() {
    permissionCheck=".permiso-$$"
    if ! (umask 077 && : > "$permissionCheck") 2>/dev/null; then
        showError "no se puede escribir en $(pwd)." \
            "Si alguna vez usaste sudo aqui, recupera los permisos con:" \
            "    sudo chown -R \"$(id -un):$(id -gn)\" \"$(pwd)\""
        exit 1
    fi
    rm -f "$permissionCheck"
    if [ -e .env ] && { [ ! -r .env ] || [ ! -w .env ]; }; then
        showError "no tienes permiso para leer o cambiar .env." \
            "    sudo chown \"$(id -un):$(id -gn)\" .env"
        exit 1
    fi
}

requireDocker() {
    if ! command -v docker >/dev/null 2>&1; then
        showError "no se ha encontrado Docker." \
            "Instala Docker Engine con Compose v2: https://docs.docker.com/engine/install/"
        exit 1
    fi
    if ! docker info >/dev/null 2>&1; then
        showError "Docker no responde." \
            "Comprueba que esta en marcha y que tu usuario pertenece al grupo docker."
        exit 1
    fi
    if ! docker compose version >/dev/null 2>&1; then
        showError "falta Docker Compose v2 (el comando 'docker compose')."
        exit 1
    fi
}

# Valor de una clave en un fichero .env (vacio si no esta).
getEnvValue() {
    [ -f "${2:-.env}" ] || return 0
    sed -n "s/^$1=//p" "${2:-.env}" | head -n 1 | tr -d '\r'
}

# Sustituye una clave o la añade al final. Se escribe en un temporal y se renombra para no
# dejar el .env a medias si algo falla. El valor llega a awk por el entorno y no con -v, que
# interpretaria las barras invertidas.
setEnvValue() {
    (
        umask 077
        envKey="$1" envValue="$2" awk '
            BEGIN { key = ENVIRON["envKey"]; value = ENVIRON["envValue"] }
            index($0, key "=") == 1 { if (!found) print key "=" value; found = 1; next }
            { print }
            END { if (!found) print key "=" value }
        ' .env > .env.tmp
    )
    mv .env.tmp .env
}

# Devuelve la version del codigo, con la que se etiqueta la imagen.
getAppVersion() {
    sed -n 's/^appVersion = "\(.*\)"/\1/p' app/config.py | head -n 1
}

# El ID es fijo: lo determina la clave del manifest.json de la extension. Si el .env tiene
# otro, el navegador bloquearia las respuestas por CORS.
checkExtensionId() {
    expectedId=$(getEnvValue ALLOWED_EXTENSION_ID .env.example)
    configuredId=$(getEnvValue ALLOWED_EXTENSION_ID)
    if [ -z "$configuredId" ]; then
        setEnvValue ALLOWED_EXTENSION_ID "$expectedId"
    elif [ "$configuredId" != "$expectedId" ]; then
        echo "AVISO: ALLOWED_EXTENSION_ID no es el de la extension de este repositorio." >&2
        echo "       En .env:    $configuredId" >&2
        echo "       Esperado:   $expectedId" >&2
        echo "       Dejalo asi solo si has cambiado la clave del manifest.json." >&2
    fi
}

# Se crean aqui, con tu usuario: si lo hiciera Docker serian de root y el contenedor, que no
# lo es, no podria escribir en ellas.
createFolders() {
    for folderKey in DATA_DIR LOGS_DIR DOWNLOAD_DIR; do
        folderPath=$(getEnvValue "$folderKey")
        [ -n "$folderPath" ] || folderPath=$(getEnvValue "$folderKey" .env.example)
        if ! mkdir -p "$folderPath" 2>/dev/null || [ ! -w "$folderPath" ]; then
            showError "no se puede escribir en $folderPath ($folderKey)." \
                "Creala y hazla tuya con:" \
                "    sudo mkdir -p \"$folderPath\" && sudo chown \"$(id -u):$(id -g)\" \"$folderPath\""
            exit 1
        fi
    done
    mkdir -p certs caddy "$(getUpdateDir)"
    chmod 700 certs caddy
    # Aqui y no en cada script: al actualizar desde una version sin HTTPS_PORT, quien se ejecuta
    # es el docker-update.sh antiguo, que solo toma las funciones nuevas de este archivo.
    chooseHttpsPort
}

# Carpeta por la que se comunican el panel y el vigilante de actualizaciones.
getUpdateDir() {
    dataFolder=$(getEnvValue DATA_DIR)
    echo "${dataFolder:-./data}/update"
}

# Guarda la entrada estandar en un archivo de esa carpeta. Se renombra para que la API no lo
# lea a medias, y con -T y un nombre imprevisible para no seguir enlaces puestos ahi.
writeUpdateFile() {
    temporaryFile=$(mktemp "$1.XXXXXX") || return 1
    if ! { cat > "$temporaryFile" && mv -fT "$temporaryFile" "$1"; }; then
        rm -f "$temporaryFile"
        return 1
    fi
}

# Anuncia al panel el paso en curso. Solo si la actualizacion la ha lanzado el vigilante, y sin
# detenerla si falla.
setUpdatePhase() {
    [ -n "${updatePhaseFile:-}" ] || return 0
    printf '{"phase": "%s"}\n' "$1" | writeUpdateFile "$updatePhaseFile" 2>/dev/null || true
}

# Dice si quien dejo el cerrojo ya no existe, por ejemplo tras un corte de luz.
isUpdateLockStale() {
    if [ ! -f "$updateLock/pid" ]; then
        # Otro proceso puede estar a punto de escribirlo.
        [ -n "$(find "$updateLock" -maxdepth 0 -mmin +1 2>/dev/null)" ]
        return
    fi
    kill -0 "$(cat "$updateLock/pid")" 2>/dev/null || return 0
    [ -n "$(find "$updateLock/pid" -mmin "+$updateLockMinutes" 2>/dev/null)" ]
}

# Impide dos actualizaciones a la vez. mkdir es atomico: solo uno de los dos crea la carpeta.
takeUpdateLock() {
    if ! mkdir "$updateLock" 2>/dev/null; then
        isUpdateLockStale || return 1
        # Se aparta con mv, tambien atomico, para no borrar el que acabe de crear otro proceso.
        mv -T "$updateLock" "$updateLock.$$" 2>/dev/null || return 1
        rm -rf "$updateLock.$$"
        mkdir "$updateLock" 2>/dev/null || return 1
    fi
    echo "$$" > "$updateLock/pid"
}

releaseUpdateLock() {
    rm -rf "$updateLock"
}

# Pide o renueva el certificado de Tailscale, que caduca a los 90 dias. Tailscale solo lo
# renueva cuando hace falta, asi que se puede llamar en cada arranque.
renewCertificate() {
    [ "$(getEnvValue CADDY_MODE)" = "https" ] || return 0
    tailscaleHost=$(getEnvValue TAILSCALE_HOST)
    if [ -z "$tailscaleHost" ]; then
        showError "CADDY_MODE=https necesita TAILSCALE_HOST en .env."
        exit 1
    fi
    if command -v tailscale >/dev/null 2>&1 \
        && tailscale cert --cert-file certs/server.crt --key-file certs/server.key "$tailscaleHost" >/dev/null 2>&1; then
        chmod 600 certs/server.key
        return 0
    fi
    if [ -s certs/server.crt ] && [ -s certs/server.key ]; then
        echo "AVISO: no se pudo renovar el certificado de Tailscale. Se usa el que hay." >&2
        return 0
    fi
    showError "no se pudo obtener el certificado de Tailscale para $tailscaleHost." \
        "1. Activa MagicDNS y HTTPS Certificates en https://login.tailscale.com/admin/dns" \
        "2. Permite a tu usuario pedirlo: sudo tailscale set --operator=$(id -un)"
    exit 1
}

# URL que hay que poner en la extension.
getServerUrl() {
    serverPort=$(getEnvValue PORT)
    if [ "$(getEnvValue CADDY_MODE)" = "https" ]; then
        echo "https://$(getEnvValue TAILSCALE_HOST):$serverPort"
    else
        bindAddress=$(getEnvValue BIND_ADDRESS)
        echo "http://${bindAddress:-127.0.0.1}:$serverPort"
    fi
}

# Dice si en ese puerto escucha otro servicio. El que ya publica nuestro Caddy no cuenta: al
# repetir el arranque esta en uso por nosotros. Sin "ss" no se puede saber y se da por libre.
# El segundo argumento es el puerto de dentro del contenedor: 8080 (HTTP) o 8443 (HTTPS).
isForeignPort() {
    command -v ss >/dev/null 2>&1 || return 1
    ss -ltnH "( sport = :$1 )" 2>/dev/null | grep -q . || return 1
    docker compose port caddy "${2:-8080}" 2>/dev/null | grep -q ":$1\$" && return 1
    return 0
}

# Deja en .env un puerto libre para el HTTPS del panel. No pregunta ni se detiene: es facil que
# PorfolioManager ya use el 5443 en este equipo, y Docker no arrancaria el proxy.
chooseHttpsPort() {
    configuredPort=$(getEnvValue HTTPS_PORT)
    [ -n "$configuredPort" ] || configuredPort=5443
    httpsPort="$configuredPort"
    while [ "$httpsPort" = "$(getEnvValue PORT)" ] || isForeignPort "$httpsPort" 8443; do
        httpsPort=$((httpsPort + 1))
        if [ "$httpsPort" -gt 65535 ]; then
            showError "no hay un puerto libre para el HTTPS." "Cambia HTTPS_PORT en .env."
            exit 1
        fi
    done
    if [ "$httpsPort" != "$configuredPort" ]; then
        echo "AVISO: el puerto $configuredPort esta ocupado. El HTTPS del panel usara el $httpsPort." >&2
    fi
    setEnvValue HTTPS_PORT "$httpsPort"
}

# Pide /api/health por donde entra la extension: la direccion publicada y a traves de Caddy.
# La -k no baja la seguridad: se entra por IP y el certificado es para el nombre de Tailscale.
checkHealthUrl() {
    healthAddress=$(getEnvValue BIND_ADDRESS)
    healthScheme=$(getEnvValue CADDY_MODE)
    curl -fsSk --max-time 5 \
        "${healthScheme:-http}://${healthAddress:-127.0.0.1}:$(getEnvValue PORT)/api/health" >/dev/null 2>&1
}

getContainerState() {
    docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' \
        "$1" 2>/dev/null || echo ausente
}

# "up" termina cuando crea los contenedores, no cuando atienden peticiones. Esperar evita dar
# por buena una version que se reinicia en bucle.
waitForHealth() {
    elapsedSeconds=0
    while [ "$elapsedSeconds" -lt "$healthTimeout" ]; do
        if command -v curl >/dev/null 2>&1; then
            if checkHealthUrl; then printf '\n'; return 0; fi
        elif [ "$(getContainerState YT-Download)" = "healthy" ] \
            && [ "$(getContainerState YT-Download-caddy)" = "healthy" ]; then
            printf '\n'
            return 0
        fi
        printf '.'
        sleep 2
        elapsedSeconds=$((elapsedSeconds + 2))
    done
    printf '\n'
    echo "Estado: API $(getContainerState YT-Download), proxy $(getContainerState YT-Download-caddy)" >&2
    return 1
}

# Caddy solo lee el certificado al arrancar.
reloadCertificate() {
    [ "$(getEnvValue CADDY_MODE)" != "https" ] || docker compose restart caddy >/dev/null
}

# Ademas de responder, el servidor tiene que poder descargar: se ejecuta el yt-dlp en uso.
getYtDlpVersion() {
    docker compose exec -T "$webService" python -m app.ytdlpUpdater --check
}
