#!/usr/bin/env sh
# Vigilante de actualizaciones, como el de PorfolioManager: recoge la peticion que deja el boton
# Actualizar del panel y ejecuta docker-update.sh desde el servidor, porque el contenedor no
# puede reconstruirse a si mismo. Lo lanza un temporizador de systemd cada 30 segundos, que se
# instala con instalar.sh.
#
# De la peticion solo importa que exista: su contenido no se lee, asi que nada de lo que
# escriba el contenedor puede elegir que se ejecuta.
#
# Uso: sh tools/actualizador/vigilante.sh
set -e
cd "$(dirname "$0")/../.."
. ./docker-common.sh

# Tiene que coincidir con requestMaxSeconds, en app/updateManager.py.
requestMaxMinutes=10

# Convierte la salida estandar en el contenido de un texto JSON. Quita los colores y los
# caracteres de control, que el formato no admite.
escapeJson() {
    escapeCharacter=$(printf '\033')
    sed "s/${escapeCharacter}\[[0-9;]*[A-Za-z]//g" | tr -d '\000-\011\013-\037\177' \
        | sed 's/\\/\\\\/g; s/"/\\"/g' | awk '{ printf "%s\\n", $0 }'
}

# Guarda el estado que muestra el panel. El detalle llega por la entrada estandar.
writeState() {
    stateOutput=$(escapeJson)
    printf '{"status": "%s", "updatedAt": %s, "output": "%s"}\n' "$1" "$(date +%s)" "$stateOutput" \
        | writeUpdateFile "$updateDir/state.json"
}

runUpdate() {
    outputFile=$(mktemp)
    trap 'rm -f "$outputFile"; releaseUpdateLock' EXIT
    # Si systemd corta por tiempo, quien muere es docker-update.sh. Este script sigue lo justo
    # para dejar escrito el fallo.
    trap ':' TERM

    rm -f "$updateDir/phase.json"
    # Antes de borrar la peticion: si no, el panel veria un instante el resultado anterior.
    writeState running < /dev/null
    # Se borra antes de actualizar: un corte de luz a medias no debe repetirla al arrancar.
    rm -f "$updateDir/request.json"

    updateResult=succeeded
    updatePhaseFile="$updateDir/phase.json" sh ./docker-update.sh > "$outputFile" 2>&1 < /dev/null \
        || updateResult=failed
    # Entera, para el registro de systemd.
    cat "$outputFile"
    tail -n 40 "$outputFile" | writeState "$updateResult"
    writeUpdateFile "$updateDir/heartbeat" < /dev/null
}

# En una funcion que se llama al final: la actualizacion reemplaza este archivo mientras se
# ejecuta, y asi ya esta leido entero.
main() {
    updateDir=$(getUpdateDir)
    # La carpeta la comparte el contenedor: un enlace llevaria las escrituras a otro sitio.
    if [ -L "$updateDir" ]; then
        showError "$updateDir es un enlace simbolico y tiene que ser una carpeta."
        exit 1
    fi
    mkdir -p "$updateDir"
    writeUpdateFile "$updateDir/heartbeat" < /dev/null

    hasRequest=0
    [ ! -f "$updateDir/request.json" ] || hasRequest=1
    wasRunning=0
    ! grep -q '^{"status": "running"' "$updateDir/state.json" 2>/dev/null || wasRunning=1
    [ "$hasRequest" -eq 1 ] || [ "$wasRunning" -eq 1 ] || exit 0

    # Si alguien actualiza a mano, la peticion espera a la siguiente pasada.
    takeUpdateLock || exit 0
    trap releaseUpdateLock EXIT

    # Con el cerrojo libre nadie esta actualizando: la anterior se quedo a medias.
    if [ "$wasRunning" -eq 1 ]; then
        echo "La actualización se interrumpió, quizá por un reinicio del servidor." | writeState failed
    fi
    if [ -n "$(find "$updateDir/request.json" -mmin "+$((requestMaxMinutes - 1))" 2>/dev/null)" ]; then
        echo "Se descarta una peticion de actualizacion antigua."
        rm -f "$updateDir/request.json"
    fi
    [ ! -f "$updateDir/request.json" ] || runUpdate
    exit 0
}

main
