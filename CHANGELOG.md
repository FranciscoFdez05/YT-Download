# Changelog

Los cambios relevantes de cada versión se documentan en este archivo.
El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y las versiones, [Semantic Versioning](https://semver.org/lang/es/).

## [1.0.0] - 2026-12-16

Primera versión estable: descarga videos de YouTube desde el menú de cada video, con un servidor propio en Docker.

### Resumen

- **Extensión** para Vivaldi, Chrome, Edge, Brave y otros navegadores basados en Chromium: fila "Descargar video" en el menú de tres puntos, con progreso en la página y calidad a elegir, incluido solo audio.
- **Servidor** para Raspberry Pi y otros equipos con Linux (arm64, armv7 y amd64), que se instala con un solo comando. Los videos son temporales: se borran al entregarlos o al caducar.
- **Panel web** para gestionar los videos temporales y sus límites, activar el HTTPS, configurar la extensión y actualizar el servidor.
- **Seguridad**: acceso con token, enlaces de un solo uso, contenedores sin privilegios y HTTPS con certificado propio o de Tailscale. No está pensado para exponerse a internet.
- **Actualizaciones**: yt-dlp se renueva cada día y el servidor vuelve solo a la versión anterior si la nueva falla.

Para instalarlo, sigue el [README](https://github.com/FranciscoFdez05/YT-Download#readme). `YT-Download-extension.zip` es la extensión.

### Novedades del servidor desde la 0.10.0

- Pestaña Actualización en el panel: versión instalada y publicada, novedades, y un botón que actualiza el servidor y yt-dlp mostrando cada paso y el resultado.
- Vigilante de actualizaciones (`server/tools/actualizador`), un temporizador de systemd que ejecuta `docker-update.sh` cuando se pide desde el panel. Se instala una vez con `sudo sh ./tools/actualizador/instalar.sh`.
- `docker-update.sh` no se ejecuta si ya hay otra actualización en marcha.

## [0.10.0] - 2026-12-16

### Extensión

- La URL, el token y la calidad también se cambian desde el panel del servidor. Necesita el permiso `scripting`.
- El permiso del servidor incluye HTTP y HTTPS, para cambiar de uno a otro desde el panel.
- La opción de calidad "La mejor disponible" pasa a llamarse "La más alta disponible".

### Servidor

- Pestaña Extensión en el panel, para configurar la de ese navegador y probar su conexión.

## [0.9.0] - 2026-12-15

### Extensión

- Avisos de descarga rediseñados: título del video, barra de progreso e icono de resultado, sin quedar tapados por la URL que muestra el navegador.

### Servidor

- Panel web en la URL del servidor, con el mismo token que la extensión.
- Gestión del contenido temporal: espacio en uso, lista de videos, cancelar o borrar uno, y borrar todos los terminados.
- Caducidad, tamaño máximo y espacio libre mínimo, editables en el panel sin reiniciar.
- HTTPS con certificado propio, sin Tailscale: se emite, se instala y se activa desde el panel. Usa su propio puerto, `HTTPS_PORT`, y el HTTP sigue funcionando.
- La API de administración de Caddy está activa en la red interna de Docker, sin publicarse. Con el certificado de Tailscale sigue desactivada.

## [0.8.0] - 2026-12-15

Primera versión publicada.

### Extensión

- Fila "Descargar video" en el menú de tres puntos de YouTube: búsqueda, recomendados, Shorts y página del video, en tema claro y oscuro.
- Avisos en la página con el porcentaje real, el procesado y los errores en español.
- Página de opciones: servidor, token, calidad (mejor, 1080p, 720p, 480p o solo audio) y prueba de conexión.

### Servidor

- API en Docker para Raspberry Pi y otros equipos con Linux (arm64, armv7 y amd64), con worker y Caddy.
- Videos temporales: se borran al entregarlos, al caducar, al fallar y al arrancar, con límites de espacio, tamaño y duración.
- Acceso con token, enlaces de descarga de un solo uso y límite de peticiones.
- HTTPS con certificado de Tailscale.
- Actualización diaria de yt-dlp, que vuelve a la versión de la imagen si la nueva no funciona.

### Instalación

- Instalación del servidor con un solo comando, que ofrece instalar Docker si falta.
- `docker-setup` y `docker-up.sh` para configurar y arrancar, y `docker-update.sh` para actualizar, con vuelta atrás automática.
- ZIP de la extensión en cada release.

### Limitaciones conocidas

- No descarga directos en emisión, listas completas ni videos que exijan iniciar sesión.
- YouTube cambia a menudo: puede dejar de funcionar hasta que se actualice yt-dlp.
