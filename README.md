[![Español](https://img.shields.io/badge/Idioma-Espa%C3%B1ol-d92d20)](README.md) [![English](https://img.shields.io/badge/Language-English-lightgrey)](README.en.md)

<p align="center">
  <img src="docs/images/logo.svg" alt="Logo de YT-Download" width="128">
</p>

<h1 align="center">YT-Download</h1>

<p align="center">
  <img src="https://img.shields.io/badge/Manifest-V3-4285F4" alt="Manifest V3">
  <img src="https://img.shields.io/badge/JavaScript-sin%20dependencias-F7DF1E" alt="JavaScript sin dependencias">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB" alt="Python 3.10 o superior">
  <img src="https://img.shields.io/badge/Windows%20%7C%20Linux-0078D4" alt="Windows y Linux">
  <a href="LICENSE"><img src="https://img.shields.io/badge/Licencia-MIT-blue" alt="Licencia MIT"></a>
</p>

---

Extensión para Vivaldi y otros navegadores Chromium que añade la opción **Descargar video** al menú de tres puntos de YouTube. Al pulsarla, [yt-dlp](https://github.com/yt-dlp/yt-dlp) descarga el video en tu PC.

<p align="center">
  <img src="docs/images/menu.png" alt="Menú de YouTube con la fila Descargar video" width="400">
</p>

> [!WARNING]
> Descargar videos puede incumplir los [términos de servicio de YouTube](https://www.youtube.com/t/terms). Este proyecto es para uso personal: descarga solo contenido propio o para el que tengas permiso.

## ✨ Características ✨

- **Integrada en YouTube**: la fila copia el estilo del menú, en tema claro y oscuro.
- **En casi todas partes**: inicio, búsqueda, recomendados, Shorts y la página del video.
- **Máxima calidad**: combina el mejor video y el mejor audio disponibles en un MP4.
- **Avisos en la página**: muestra si la descarga está en curso, ha terminado o ha fallado, y por qué.
- **Sin servidor local**: la extensión habla con el host de Python mediante Native Messaging, sin abrir puertos.
- **Solo YouTube**: el host valida cada URL y la reconstruye a partir del ID del video antes de ejecutar yt-dlp.

## 🖥 Requisitos

| Para | Necesitas |
|---|---|
| **Usarla** | Vivaldi en Windows o Linux. También Chrome, Edge, Brave, Opera (solo Windows) y Chromium (solo Linux) |
| **Descargar** | [Python](https://www.python.org/downloads/) 3.10 o superior, [yt-dlp](https://github.com/yt-dlp/yt-dlp/wiki/Installation) y [ffmpeg](https://ffmpeg.org/download.html), los tres en el `PATH` |
| **Recomendado** | [Deno](https://deno.com/), que yt-dlp usa para obtener todos los formatos de YouTube |
| **Desarrollar** | [pytest](https://pytest.org/) |

## 📦 Guía de instalación ⚙

### 1. Descarga el proyecto

Pulsa **Code > Download ZIP** en GitHub y extrae el ZIP, o clona el repositorio:

```bash
git clone https://github.com/FranciscoFdez05/YT-Download.git
```

### 2. Ejecuta el instalador

**Windows**: haz doble clic en `install.bat` y elige el navegador. El instalador:

- Ofrece instalar con winget lo que falte (Python, yt-dlp o ffmpeg) y pregunta antes de cada instalación.
- Avisa si yt-dlp tiene más de 60 días y ofrece actualizarlo.
- Copia la extensión y el host a una carpeta fija, así que después puedes borrar la descarga.
- Registra el host en tu usuario, sin permisos de administrador.

| Navegador | Carpeta de instalación |
|---|---|
| Vivaldi | `%LOCALAPPDATA%\Vivaldi\YT-Download` |
| Chrome, Edge, Brave y Opera | `%LOCALAPPDATA%\YT-Download` |

Para instalar sin preguntas, indica el navegador: `install.bat vivaldi` (o `chrome`, `edge`, `brave`, `opera`). En ese caso solo avisa de los programas que falten.

**Linux**: admite `vivaldi`, `chromium`, `chrome`, `brave` y `edge`. No copia los archivos, así que conserva la carpeta del proyecto. No funciona con navegadores instalados como Snap o Flatpak, que están aislados del sistema.

```bash
cd YT-Download/host
bash install.sh vivaldi
```

### 3. Carga la extensión

1. Cierra el navegador por completo y vuelve a abrirlo.
2. Abre `vivaldi://extensions` (en otros navegadores, `chrome://extensions`).
3. Activa el **Modo de desarrollador**.
4. Pulsa **Cargar descomprimida** y elige la carpeta `extension` que indica el instalador. En Windows, la ruta ya está copiada: pégala en la barra de direcciones del selector. En Linux, es la carpeta `extension` del proyecto.

### 4. Copia el ID y compruébalo

Copia el ID que aparece en la tarjeta de la extensión. Debe ser este:

```text
gpeidapjlomcejcdanfeghhkgcanmnhl
```

El campo `key` de `manifest.json` lo mantiene fijo en cualquier equipo. Si el tuyo es distinto, sustitúyelo en `allowed_origins`, dentro de `host/com.franciscofdez05.ytdlp.json`, conserva la barra final y vuelve a ejecutar el instalador.

### Actualizar

Descarga la nueva versión, ejecuta otra vez el instalador y pulsa **Recargar** en la tarjeta de la extensión.

### Desinstalar

En Windows, ejecuta `host\uninstall.bat`, que también está en la carpeta de instalación. Borra los archivos y el registro en todos los navegadores. En Linux, ejecuta `bash install.sh vivaldi --uninstall`. Después, quita la extensión del navegador.

## 📋 Guía de uso 🕹

1. Pulsa los tres puntos de un video en YouTube.
2. Elige **Descargar video**.
3. Espera al aviso **Descarga completada**. Puedes seguir navegando por YouTube mientras tanto.

Los videos se guardan en la subcarpeta `ytDlpMenu` de tu carpeta Descargas, con el nombre `Titulo [ID].mp4`.

### Solución de problemas

| Problema | Solución |
|---|---|
| Host nativo no instalado | Ejecuta `install.bat` y reinicia el navegador |
| El ID de la extensión no está autorizado | Revisa el paso 4 |
| No se encontró yt-dlp o ffmpeg | Vuelve a ejecutar `install.bat` para instalarlo y reinicia el navegador |
| YouTube rechazó la descarga | Actualiza yt-dlp: ejecuta otra vez `install.bat`, o `yt-dlp -U`. Si lo instalaste con pip, `python -m pip install -U "yt-dlp[default]"` |
| La fila no aparece | Recarga la página. Si YouTube ha cambiado su diseño, actualiza `youtubeSelectors`, al inicio de `extension/content.js` |
| Otro error | Consulta `host/host.log` en la carpeta de instalación |

Los directos en emisión, las listas completas y los videos que exigen iniciar sesión no se pueden descargar.

## 🤝 Contribuciones 🤝

1. Haz un fork del repositorio.
2. Crea una rama: `git checkout -b feature/nueva-funcion`.
3. Comprueba que pasan los tests desde la raíz del proyecto: `python -m pytest tests`.
4. Haz commit y abre un Pull Request.

## 📜 Licencia

Este proyecto usa la licencia MIT. Consulta el archivo [`LICENSE`](LICENSE).

---

<p align="center">
  Developed with ❤ by <a href="https://github.com/FranciscoFdez05">Francisco</a>
</p>
