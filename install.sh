#!/usr/bin/env sh
# Instala el servidor de YT-Download en una Raspberry Pi u otro Linux con un solo comando:
#
#   curl -fsSL https://raw.githubusercontent.com/FranciscoFdez05/YT-Download/main/install.sh | sh
#
# Comprueba git y Docker, ofrece instalarlos si faltan, descarga el proyecto en ~/YT-Download y
# ejecuta server/docker-setup. Se puede repetir: si ya esta descargado, no lo vuelve a clonar.
set -e

repoUrl="https://github.com/FranciscoFdez05/YT-Download.git"

showError() {
    echo "ERROR: $1" >&2
    shift
    for errorLine in "$@"; do
        echo "       $errorLine" >&2
    done
    exit 1
}

# Con "curl | sh" la entrada es el propio script: las respuestas se leen de la terminal.
confirm() {
    printf '%s [s/N]: ' "$1" > /dev/tty
    read -r answer < /dev/tty || answer=""
    case "$answer" in
        s|S|si|SI|Si) return 0 ;;
        *) return 1 ;;
    esac
}

installGit() {
    command -v git >/dev/null 2>&1 && return 0
    command -v apt-get >/dev/null 2>&1 || showError "falta git." "Instalalo y repite el comando."
    confirm "Falta git. Instalarlo con apt?" || showError "hace falta git para continuar."
    sudo apt-get update
    sudo apt-get install -y git
}

installDocker() {
    if ! command -v docker >/dev/null 2>&1; then
        confirm "Falta Docker. Instalarlo con el script oficial de get.docker.com?" \
            || showError "hace falta Docker." "Instrucciones: https://docs.docker.com/engine/install/"
        dockerScript=$(mktemp)
        curl -fsSL https://get.docker.com -o "$dockerScript"
        sudo sh "$dockerScript"
        rm -f "$dockerScript"
    fi
    docker info >/dev/null 2>&1 && return 0
    if ! id -nG "$(id -un)" | tr ' ' '\n' | grep -qx docker; then
        echo "Tu usuario no puede usar Docker. Pertenecer al grupo docker equivale a ser"
        echo "administrador de este equipo."
        confirm "Añadir $(id -un) al grupo docker?" \
            || showError "sin ese permiso no se puede continuar."
        sudo usermod -aG docker "$(id -un)"
    fi
}

downloadProject() {
    if [ -d "$projectDir/.git" ]; then
        echo "El proyecto ya esta en $projectDir. Para actualizarlo: server/docker-update.sh"
        return 0
    fi
    [ ! -e "$projectDir" ] || showError "$projectDir ya existe y no es este proyecto." \
        "Cambiale el nombre o elige otra carpeta con la variable projectDir."
    git clone "$repoUrl" "$projectDir"
}

# Todo en una funcion que se llama al final: si la descarga se corta a medias, no se ejecuta
# un script incompleto.
main() {
    projectDir="${projectDir:-$HOME/YT-Download}"
    [ "$(id -u)" -ne 0 ] || showError "no lo ejecutes con sudo ni como root." \
        "Usa tu usuario normal: pedira la contraseña solo si hace falta."
    [ "$(uname -s)" = "Linux" ] || showError "el servidor solo funciona en Linux."
    (: < /dev/tty) 2>/dev/null || showError "hace falta una terminal para responder a las preguntas."

    installGit
    installDocker
    downloadProject

    cd "$projectDir/server"
    if docker info >/dev/null 2>&1; then
        sh ./docker-setup < /dev/tty
    else
        # El grupo docker recien asignado no vale hasta iniciar otra sesion. sudo abre una con
        # el mismo usuario, y asi no hay que salir y volver a entrar.
        # shellcheck disable=SC2024  # /dev/tty la abre este usuario, que es lo que se quiere.
        sudo -H -u "$(id -un)" sh ./docker-setup < /dev/tty
    fi
}

main "$@"
