# Changelog

Los cambios relevantes de cada versión se documentan en este archivo.
El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y las versiones, [Semantic Versioning](https://semver.org/lang/es/).

## [0.8.0] - 2026-12-15

Primera versión.

### Añadido

- Fila "Descargar video" en el menú de tres puntos de YouTube: búsqueda, recomendados, Shorts y página del video, en tema claro y oscuro.
- Descarga con yt-dlp en la mejor calidad disponible, en MP4, en la subcarpeta `ytDlpMenu` de Descargas.
- Avisos en la página con el estado de la descarga y mensajes de error en español.
- Host nativo en Python, sin dependencias externas ni servidor local, que solo acepta URL de videos de YouTube.
- Instalador para Windows con doble clic: Vivaldi, Chrome, Edge, Brave y Opera. Ofrece instalar con winget los programas que falten y actualizar yt-dlp si está anticuado, y copia los archivos a una carpeta fija.
- Desinstalador para Windows que borra los archivos instalados y el registro.
- Instalador para Linux: Vivaldi, Chromium, Chrome, Brave y Edge.
- README en español y en inglés.
- Tests del host con pytest.

### Limitaciones conocidas

- No descarga directos en emisión, listas completas ni videos que exijan iniciar sesión.
- El instalador de Linux no se ha probado en un sistema real.
