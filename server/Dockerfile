# Imagen multi-arquitectura (arm64, armv7, amd64), la misma base que PorfolioManager.
FROM python:3.12.15-slim@sha256:a0f57064cbdcd6285fa45f51237ab0b35ea8ebaed06a1f5973e89e19dfb86704

# TMPDIR, HOME y DENO_DIR apuntan a /tmp, que es lo unico que se puede escribir ademas de
# las carpetas montadas: el resto del contenedor es de solo lectura.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LANG=C.UTF-8 \
    HOME=/tmp \
    TMPDIR=/tmp \
    DENO_DIR=/tmp/deno

# docker-update.sh la usa para borrar solo las imagenes viejas de este proyecto.
LABEL io.github.franciscofdez05.project=yt-download
# Vincula la imagen publicada en ghcr.io con el repositorio.
LABEL org.opencontainers.image.source=https://github.com/FranciscoFdez05/YT-Download \
      org.opencontainers.image.description="Servidor de YT-Download" \
      org.opencontainers.image.licenses=MIT

WORKDIR /app

# yt-dlp necesita un motor JavaScript para YouTube. Deno no existe para armv7 (armhf en
# Debian), donde se instala QuickJS. Se mira la arquitectura de Debian y no la del kernel
# porque una Raspberry puede llevar un kernel de 64 bits con un sistema de 32.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
    $([ "$(dpkg --print-architecture)" = "armhf" ] && echo quickjs) \
 && rm -rf /var/lib/apt/lists/*

# Versiones exactas con hash: un paquete que no coincida byte a byte no se instala.
COPY requirements.txt requirements-deno.txt /app/
RUN pip install --no-cache-dir --only-binary :all: --require-hashes -r requirements.txt
RUN if [ "$(dpkg --print-architecture)" != "armhf" ]; then \
        pip install --no-cache-dir --only-binary :all: --require-hashes -r requirements-deno.txt; \
    fi

COPY app /app/app
COPY entrypoint.sh /app/entrypoint.sh
RUN chmod 755 /app/entrypoint.sh && chmod -R a+rX /app

# docker-update.sh cambia este valor en cada ejecucion para invalidar la cache de esta capa e
# instalar el ultimo yt-dlp, con el yt-dlp-ejs que le corresponde. Con 0 se queda el fijado.
ARG ytDlpRefresh=0
RUN if [ "$ytDlpRefresh" != "0" ]; then python -m app.ytdlpUpdater --image; fi \
 && python -m app.ytdlpUpdater --check

# El usuario real lo fija docker-compose.yml con PUID y PGID. Este es el de respaldo.
USER 1000:1000

EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["web"]
