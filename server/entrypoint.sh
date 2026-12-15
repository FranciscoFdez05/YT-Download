#!/bin/sh
# Comprueba que se puede trabajar y arranca la API ("web") o las tareas de fondo ("worker").
set -e

dataDir="${DATA_DIR:-/app/data}"
logsDir="${LOGS_DIR:-/app/logs}"
downloadDir="${DOWNLOAD_DIR:-/app/downloads}"

# Se crea y se borra un fichero en vez de usar "test -w", que falla justo en los casos que hay
# que detectar: montajes de solo lectura, ACL y cuotas.
canWrite() {
    testFile="$1/.escritura-$$"
    (: > "$testFile" && rm -f "$testFile") 2>/dev/null
}

for folderPath in "$dataDir" "$downloadDir" "$logsDir"; do
    if ! canWrite "$folderPath"; then
        echo "ERROR: no se puede escribir en $folderPath." >&2
        echo "       El contenedor corre como uid=$(id -u) gid=$(id -g). En el servidor, desde" >&2
        echo "       la carpeta server/, haz tuyas las carpetas montadas:" >&2
        echo "           sudo chown -R $(id -u):$(id -g) data logs downloads" >&2
        echo "       Si DOWNLOAD_DIR apunta a otro sitio, cambia tambien el propietario de esa." >&2
        exit 1
    fi
done

case "${1:-web}" in
    worker)
        exec python -m app.worker
        ;;
    web)
        # UN SOLO PROCESO, y no es ajustable: los trabajos, los tickets y el limite de
        # peticiones viven en la memoria del proceso. Con mas de uno, el cliente crearia una
        # descarga en un proceso y preguntaria por ella a otro que no la conoce. Las
        # peticiones simultaneas las atienden los hilos, y las descargas son procesos aparte.
        #
        # --no-access-log: la URL de descarga lleva el ticket y no debe acabar en un log.
        # --forwarded-allow-ips: a este puerto solo llega Caddy, por la red interna, asi que
        # la IP que indica es la del cliente y sirve para el limite por IP.
        exec python -m uvicorn app.main:createApp --factory \
            --host 0.0.0.0 --port 8000 \
            --workers 1 \
            --no-access-log --no-server-header \
            --proxy-headers --forwarded-allow-ips '*' \
            --timeout-graceful-shutdown 10
        ;;
    *)
        echo "ERROR: servicio desconocido: $1. Usa web o worker." >&2
        exit 1
        ;;
esac
