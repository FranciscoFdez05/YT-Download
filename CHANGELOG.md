# Changelog

Los cambios relevantes de cada versión se documentan en este archivo.
El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y las versiones, [Semantic Versioning](https://semver.org/lang/es/).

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
