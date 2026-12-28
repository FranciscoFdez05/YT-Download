[![Español](https://img.shields.io/badge/Idioma-Espa%C3%B1ol-d92d20)](README.md) [![English](https://img.shields.io/badge/Language-English-lightgrey)](README.en.md)

<p align="center">
  <img src="docs/images/logo.svg" alt="Logo de YT-Download" width="128">
</p>

<h1 align="center">YT-Download</h1>

<p align="center">
  <img src="https://img.shields.io/badge/Manifest-V3-4285F4" alt="Manifest V3">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB" alt="Python 3.12">
  <img src="https://img.shields.io/badge/FastAPI-009688" alt="FastAPI">
  <img src="https://img.shields.io/badge/Docker-arm64%20%7C%20armv7%20%7C%20amd64-2496ED" alt="Docker para arm64, armv7 y amd64">
  <a href="https://github.com/FranciscoFdez05/YT-Download/releases/latest"><img src="https://img.shields.io/github/v/release/FranciscoFdez05/YT-Download?label=versi%C3%B3n" alt="Versión"></a>
  <a href="https://github.com/FranciscoFdez05/YT-Download/actions/workflows/ci.yml"><img src="https://github.com/FranciscoFdez05/YT-Download/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/Licencia-MIT-blue" alt="Licencia MIT"></a>
</p>

---

Extensión para Vivaldi, Chrome y otros navegadores Chromium que añade **Descargar video** al menú de tres puntos de YouTube. Una [app para Windows](#app-para-windows) en tu propio PC, o una Raspberry Pi de tu red, descarga el video con [yt-dlp](https://github.com/yt-dlp/yt-dlp), lo entrega a tu navegador y borra su copia.

<p align="center">
  <img src="docs/images/menu.png" alt="Menú de YouTube con la fila Descargar video" width="400">
</p>

> [!WARNING]
> Descargar videos puede incumplir los [términos de servicio de YouTube](https://www.youtube.com/t/terms). Este proyecto es para uso personal: descarga solo contenido propio o para el que tengas permiso.

## ✨ Características ✨

- **Integrada en YouTube**: la fila copia el estilo del menú y funciona en búsqueda, recomendados, Shorts y la página del video, en tema claro y oscuro.
- **Con o sin servidor**: una app ligera para Windows, que funciona en segundo plano, o un servidor en Docker para toda tu red.
- **Progreso real**: un aviso muestra el porcentaje, el procesado y el motivo si algo falla.
- **Nada se acumula**: el servidor borra cada video en cuanto lo entrega y limpia los que nadie recoge.
- **Calidad a elegir**: la más alta disponible, 1080p, 720p, 480p o solo audio.
- **Panel web**: muestra y borra los videos temporales, cambia sus límites, activa el HTTPS, configura la extensión y actualiza el servidor.
- **yt-dlp al día**: se actualiza solo cada día y vuelve a la versión anterior si la nueva no funciona.
- **Actualizaciones seguras**: `docker-update.sh` comprueba la versión nueva y, si falla, recupera la anterior.

## 🖥 Requisitos

| Para | Necesitas |
|---|---|
| **La app** | Windows 10 u 11, de 32 o 64 bits, y unos 60 MB de disco. En ARM, Windows 11. Sustituye al servidor |
| **El servidor** | Raspberry Pi u otro equipo con Linux de 64 bits (arm64 o amd64), git y [Docker Engine](https://docs.docker.com/engine/install/) con Compose v2. El instalador ofrece ponerlos si faltan |
| **La extensión** | Vivaldi, Chrome, Edge, Brave u otro navegador basado en Chromium |
| **Acceso con HTTPS** | [Tailscale](https://tailscale.com/download) en el servidor y en el PC (recomendado), o instalar en el PC el certificado del [panel web](#panel-web) |
| **Desarrollar** | Python 3.12 o superior para el servidor. Rust, con las herramientas de C++ de Visual Studio, para la app |

También se puede construir en una Raspberry con sistema de 32 bits (armv7). Ahí usa QuickJS en lugar de Deno para resolver los desafíos de YouTube, que es más lento. Para saber cuál tienes, ejecuta `dpkg --print-architecture`.

## 📦 Guía de instalación ⚙

Elige quién descarga los videos:

- **Tu PC**, si usas Windows: es lo más sencillo. Instala la [extensión](#3-extensión) (pasos 1 a 3) y sigue con la [app](#app-para-windows).
- **Un servidor**, para varios equipos o si no usas Windows: sigue los pasos 1 a 3.

### App para Windows

1. Descárgala de la [última versión](https://github.com/FranciscoFdez05/YT-Download/releases/latest), según tu equipo. Si dudas, x64:

   | Tu Windows | Instalador | Portable |
   |---|---|---|
   | 64 bits (lo habitual) | `win-x64-setup` | `win-x64-portable` |
   | 32 bits | `win-x86-setup` | `win-x86-portable` |
   | ARM | `win-arm64-setup` | `win-arm64-portable` |

2. Ábrela. No está firmada, así que Windows puede avisar: pulsa **Más información** y **Ejecutar de todas formas**. Se abre su ventana de configuración, aparece un icono junto al reloj y, la primera vez, descarga yt-dlp, ffmpeg y QuickJS, unos 55 MB.
3. En las opciones de la extensión, elige **En este PC, con la app para Windows**, pulsa **Conectar con la app** y acepta el permiso.
4. Si quieres que se abra sola al encender el PC, marca **Iniciar la app con Windows**. También está en la configuración de la app y en el menú del icono. Por defecto está desactivado, y al arrancar así no se abre ninguna ventana.

   <p align="center">
     <img src="docs/images/vistaApp.png" alt="Opciones de la extensión conectadas con la app" width="500">
   </p>

Para abrir la configuración de la app, pulsa su icono o vuelve a abrirla desde el menú Inicio. Muestra su estado, las versiones y el espacio libre. Cerrar la ventana no cierra la app: para eso está **Salir de la app**.

yt-dlp se actualiza solo cada día. Para actualizar la app, abre el instalador nuevo; con el portable, elige **Salir** en el menú del icono y abre el nuevo.

Los dos guardan sus datos en `%LOCALAPPDATA%\YT-Download`. Al desinstalar se borran; con el portable, desmarca el inicio con Windows, elige **Salir** y borra esa carpeta.

### 1. Servidor

En la Raspberry, con tu usuario normal y sin `sudo`:

```bash
curl -fsSL https://raw.githubusercontent.com/FranciscoFdez05/YT-Download/main/install.sh | sh
```

Ofrece instalar git y Docker si faltan, descarga el proyecto en `~/YT-Download`, pregunta desde dónde vas a acceder y el puerto, y arranca el servidor. Al terminar muestra la **URL** y el **token** para la extensión. El token solo aparece esa vez.

<p align="center">
  <img src="docs/images/terminal.png" alt="Terminal al terminar la instalación, con la URL recuadrada y el token tachado" width="600">
</p>

Copia los dos datos, que se usan en el [paso 3](#3-extensión):

- **URL**: la recuadrada en rojo, completa, con `http://` y el puerto. La tuya tendrá otra dirección y, si no lo cambias, el puerto `5090`.
- **Token**: la línea tachada en la imagen. No lo compartas.

<details>
<summary>Instalación manual</summary>

Con git y Docker ya instalados, y tu usuario en el grupo `docker` (`sudo usermod -aG docker $USER` y volver a iniciar sesión):

```bash
git clone https://github.com/FranciscoFdez05/YT-Download.git
cd YT-Download/server
./docker-setup
```

</details>

### 2. Acceso por Tailscale con HTTPS

En la red local, sin HTTPS, el token y los videos viajan sin cifrar y el navegador puede avisar de una descarga no segura. Con Tailscale se evitan las dos cosas:

1. Instala Tailscale en la Raspberry y en el PC, con la misma cuenta.
2. Activa **MagicDNS** y **HTTPS Certificates** en la [consola de Tailscale](https://login.tailscale.com/admin/dns).
3. Permite a tu usuario pedir certificados: `sudo tailscale set --operator=$USER`.
4. Ejecuta `./docker-setup` y elige la opción 2. Si ya habías elegido otra, deja antes `BIND_ADDRESS` vacío en `server/.env`.

El certificado dura 90 días. `docker-up.sh` y `docker-update.sh` lo renuevan, así que basta con ejecutar uno de los dos de vez en cuando o programarlo con `crontab -e`:

```cron
0 5 * * 1 cd "$HOME/YT-Download/server" && ./docker-update.sh --sin-pull >> logs/update.log 2>&1
```

### 3. Extensión

1. En tu PC, descarga el ZIP de la extensión, que termina en `chromium.zip`, de la [última versión](https://github.com/FranciscoFdez05/YT-Download/releases/latest) y extráelo en una carpeta definitiva: el navegador lee la extensión de ahí.
2. Abre `chrome://extensions` (en Vivaldi, `vivaldi://extensions`) y activa el **modo de desarrollador**.
3. Pulsa **Cargar descomprimida** y elige la carpeta `YT-Download-extension`.
4. En las opciones, que se abren solas, elige **En mi propio servidor**, pega la URL y el token del [paso 1](#1-servidor), elige la calidad y pulsa **Guardar**. El navegador pedirá permiso para acceder a tu servidor: acéptalo y aparecerá **Opciones guardadas**.

   <p align="center">
     <img src="docs/images/vistaWeb.png" alt="Opciones de la extensión con la URL, el token y la calidad rellenos" width="500">
   </p>

5. Pulsa **Probar conexión**. Debe mostrar la versión de yt-dlp y el espacio libre.

### Configuración

Los ajustes están en `server/.env`. Después de cambiarlos, ejecuta `./docker-up.sh`.

| Variable | Descripción | Por defecto |
|---|---|---|
| `API_TOKEN` | Token de acceso. Lo genera `docker-setup` | |
| `ALLOWED_EXTENSION_ID` | ID de la extensión. Es fijo, no hace falta cambiarlo | `gpeidapjlomcejcdanfeghhkgcanmnhl` |
| `BIND_ADDRESS` | Dirección del servidor en la que escucha. Vacía, `docker-setup` la pregunta | |
| `PORT` | Puerto | `5090` |
| `HTTPS_PORT` | Puerto del HTTPS del [panel web](#panel-web). Si está ocupado, los scripts eligen el siguiente libre | `5443` |
| `CADDY_MODE` | `https` usa el certificado de Tailscale. Para el HTTPS del panel, déjalo en `http` | `http` |
| `TAILSCALE_HOST` | Nombre del servidor en Tailscale, para HTTPS | |
| `DOWNLOAD_DIR` | Carpeta de videos temporales | `./downloads` |
| `DATA_DIR`, `LOGS_DIR` | Carpetas de datos y de logs | `./data`, `./logs` |
| `MAX_TMP_GB` | Tamaño máximo de la carpeta temporal | `5` |
| `MIN_FREE_GB` | Espacio que debe quedar libre en su disco | `2` |
| `FILE_TTL_MINUTES` | Minutos que se conserva un video sin recoger | `30` |
| `MAX_VIDEO_MINUTES` | Duración máxima de un video | `120` |
| `MAX_FILESIZE_MB` | Tamaño máximo de un video | `2048` |
| `MAX_CONCURRENT_JOBS` | Descargas a la vez | `1` |
| `MAX_QUEUE` | Descargas en espera | `10` |
| `TICKET_TTL_SECONDS` | Validez del enlace de descarga | `120` |
| `RATE_LIMIT_PER_MINUTE` | Peticiones por minuto | `240` |
| `AUTO_UPDATE_YTDLP` | Actualizar yt-dlp cada día | `true` |

## 📋 Guía de uso 🕹

1. Pulsa los tres puntos de un video en YouTube.
2. Elige **Descargar video**.
3. Mantén abierta la pestaña hasta el aviso **Descarga completada**. El archivo aparece en la carpeta de descargas del navegador.

### Panel web

Abre la URL del servidor en el navegador, por ejemplo `http://192.168.1.50:5090`, y entra con el token.

**Contenido temporal** muestra el espacio en uso y los videos del servidor. Puedes cancelar o borrar cada uno, borrar todos los terminados y cambiar los límites `FILE_TTL_MINUTES`, `MAX_FILESIZE_MB`, `MAX_TMP_GB` y `MIN_FREE_GB` sin reiniciar. Un video ocupa el doble mientras se unen la imagen y el sonido, así que la carpeta temporal debe admitir al menos el doble del tamaño máximo de cada video. Lo elegido aquí prevalece sobre el `.env` hasta que pulses **Volver a los del .env**.

**HTTPS** cifra la conexión sin Tailscale, con un certificado del propio servidor:

1. **Emitir certificado**, con la IP y los nombres por los que entras. Solo vale para esas direcciones.
2. **Descargar certificado** e instalarlo en cada equipo como entidad de confianza. Reinicia el navegador y pulsa **Comprobar en este equipo**.
3. **Activar HTTPS** y cambiar la URL a `https://`, con el puerto `HTTPS_PORT`, en la pestaña **Extensión**.

El acceso por HTTP sigue abierto para que un problema con el certificado no te deje fuera. El token solo viaja cifrado si usas la URL `https://`.

> [!IMPORTANT]
> `server/caddy/` contiene la clave privada del certificado: quien la consiga podría suplantar cualquier web ante tus equipos. No la compartas. Si la borras, tendrás que instalar el certificado nuevo en todos. Si no te fías de la red, no lo descargues por HTTP: copia por SSH `server/caddy/caddy/pki/authorities/local/root.crt`.

**Extensión** cambia la URL, el token y la calidad de la extensión de ese navegador, y prueba la conexión. Antes hay que haberla conectado una vez desde sus [opciones](#3-extensión), y abrir el panel con la misma URL que usa. Si eliges otro servidor, se abre la página de la extensión para aceptar el permiso. El token del servidor no cambia: está en `server/.env`.

**Actualización** compara la versión instalada con la publicada en GitHub, muestra las novedades y actualiza el servidor y yt-dlp sin entrar por SSH. Al reiniciarse se pierden los videos que haya en el servidor. El contenedor no puede actualizarse a sí mismo, así que hay que instalar una vez el vigilante, desde `server/`:

```bash
sudo sh ./tools/actualizador/instalar.sh
```

Es un temporizador de systemd que cada 30 segundos mira si has pulsado el botón y ejecuta `docker-update.sh` con tu usuario. Si vienes de una versión anterior a la 1.0.0, ejecuta antes `./docker-update.sh`. Si mueves la carpeta del proyecto, vuelve a instalarlo.

### Mantenimiento del servidor

Todo se ejecuta desde `server/`:

| Comando | Para qué |
|---|---|
| `./docker-update.sh` | Actualizar el servidor y yt-dlp |
| `./docker-update.sh --sin-pull` | Reconstruir solo con el último yt-dlp |
| `docker compose exec worker python -m app.ytdlpUpdater` | Actualizar yt-dlp al momento, sin reconstruir |
| `journalctl -u yt-download-updater` | Ver el registro de las actualizaciones pedidas en el panel |
| `./docker-up.sh` | Arrancar, cambiar el puerto o aplicar cambios del `.env`. Es lo mismo que `./docker-setup` |
| `docker compose logs -f` | Ver los logs |
| `docker compose down` | Parar el servidor |

`docker-update.sh` descarga el código, reconstruye la imagen y comprueba que la API responde y que yt-dlp funciona. Si algo falla, vuelve solo a la imagen anterior. No pregunta nada, así que se puede programar.

Para actualizar la extensión, sustituye su carpeta por la del ZIP nuevo y pulsa **Recargar** en su tarjeta.

### Solución de problemas

| Problema | Solución |
|---|---|
| YouTube rechazó la descarga | yt-dlp está anticuado: actualízalo con uno de los comandos de arriba |
| No se puede conectar con el servidor | Comprueba la URL y que el PC está en la misma red o en Tailscale |
| El token no es correcto | Míralo en el servidor con `grep API_TOKEN .env` |
| La app no responde | Ábrela: su icono debe estar junto al reloj, quizá entre los ocultos. Sus errores quedan en `%LOCALAPPDATA%\YT-Download\app.log` |
| La fila no aparece | Recarga la página. Si YouTube ha cambiado, actualiza `youtubeSelectors`, al inicio de `extension/content.js` |
| Docker avisa de que no admite límites de memoria | En Raspberry Pi OS, añade `cgroup_enable=memory` al final de la línea de `/boot/firmware/cmdline.txt` y reinicia |

### Gestión de archivos temporales

- **Al entregarlo**, el video se borra del servidor. Si la transferencia se corta, se conserva para reintentarla.
- **Si nadie lo recoge**, se borra a los 30 minutos.
- **Si falla o se cancela**, se borra al momento.
- **Si falta espacio**, se expulsan primero los videos listos más antiguos. Si aun así no cabe, la descarga se rechaza.
- **Al arrancar**, se borra lo que quedase de la ejecución anterior.

Al unir video y audio hace falta temporalmente el doble del tamaño del video. El servidor lo tiene en cuenta antes de empezar.

Para no desgastar la tarjeta SD, cambia `DOWNLOAD_DIR` por una carpeta de:

- **Un disco USB**: `DOWNLOAD_DIR=/mnt/usb/yt-download`. Crea la carpeta y hazla tuya con `sudo chown $USER: /mnt/usb/yt-download`.
- **La memoria RAM** (tmpfs), si te sobra. Añade esta línea a `/etc/fstab`, con tu UID si no es el 1000, y monta con `sudo mkdir -p /mnt/yt-download && sudo mount /mnt/yt-download`:

  ```text
  tmpfs /mnt/yt-download tmpfs size=2G,uid=1000,gid=1000,mode=0700 0 0
  ```

  En `.env`, ajusta los límites a ese tamaño: `DOWNLOAD_DIR=/mnt/yt-download`, `MAX_TMP_GB=1.9`, `MIN_FREE_GB=0` y `MAX_FILESIZE_MB=900`.

### Seguridad

> [!CAUTION]
> No expongas este servidor a internet ni abras su puerto en el router. Está pensado para la red local, Tailscale o WireGuard.

- `BIND_ADDRESS` lo limita a una sola interfaz de red. Evita `0.0.0.0`, que escucha en todas.
- Toda la API exige el token, salvo `/api/health`, que no da información. La página del panel es pública, pero no contiene datos. Diez tokens incorrectos en un minuto bloquean la IP.
- Quien tenga el token puede actualizar y reiniciar el servidor desde el panel, pero no elegir qué se instala: siempre es la rama del repositorio. No se monta el socket de Docker.
- El archivo se pide con un enlace firmado, de un solo uso y que caduca en 2 minutos.
- Solo se aceptan videos de youtube.com y youtu.be. A yt-dlp le llega una URL reconstruida a partir del ID, nunca el texto recibido.
- Los contenedores corren con tu usuario, sin privilegios y en solo lectura, salvo las carpetas montadas.
- Los logs no guardan el token, los enlaces ni las URL.
- El `.env` contiene el token. Está excluido de git: no lo compartas. Para cambiarlo, deja `API_TOKEN` vacío y ejecuta `./docker-setup`.

La app para Windows solo escucha en `127.0.0.1`, el propio PC, en el puerto 5091. Entrega su token únicamente a esta extensión, que reconoce por su ID, y comprueba el SHA-256 de todo lo que descarga.

### Arquitectura

| Servicio | Contenedor | Función |
|---|---|---|
| `web` | `YT-Download` | API, cola de descargas y entrega de archivos |
| `worker` | `YT-Download-worker` | Limpieza cada minuto y actualización diaria de yt-dlp |
| `caddy` | `YT-Download-caddy` | Única puerta de entrada, con o sin HTTPS |

El panel cambia el HTTPS por la API de administración de Caddy, que solo es accesible en la red interna de Docker. Con el certificado de Tailscale está desactivada.

La API es un único proceso porque el estado de las descargas vive en memoria, para no escribir en la tarjeta SD.

El despliegue sigue el de [PorfolioManager](https://github.com/FranciscoFdez05/PorfolioManager), incluido el vigilante de actualizaciones (`tools/actualizador`). No tiene el de Telegram, porque la propia extensión avisa si el servidor no responde.

### Limitaciones conocidas

- **YouTube cambia a menudo**: puede dejar de funcionar hasta que se actualice yt-dlp.
- **El menú depende del diseño de YouTube**: si lo cambia, la fila puede desaparecer hasta actualizar los selectores.
- **Rendimiento**: una Raspberry tarda en unir con ffmpeg los videos largos o en 4K, sobre todo con tarjeta SD.
- **Formatos**: la mejor calidad suele usar AV1 y Opus, que algunos reproductores antiguos no abren.
- **No admite** listas completas, directos en emisión ni videos que exijan iniciar sesión.
- Si cierras la pestaña antes de que empiece a guardarse el archivo, la descarga no llega al PC. Vuelve a pedirla: si no ha caducado, estará lista.

## 🤝 Contribuciones 🤝

1. Haz un fork del repositorio.
2. Crea una rama: `git checkout -b feature/nueva-funcion`.
3. Ejecuta los tests desde `server/`:

   ```bash
   python -m venv .venv && . .venv/bin/activate
   pip install --require-hashes -r requirements-dev.txt
   python -m pytest tests
   ```

   Si cambias la app, desde `app/` y en Windows:

   ```powershell
   cargo clippy --all-targets -- -D warnings
   cargo test
   ./package.ps1
   ```

   `package.ps1` crea los instaladores y portables con [Inno Setup 6](https://jrsoftware.org/isinfo.php). Si cambias las dependencias, ejecuta también `python tools/generateNotices.py` desde la raíz.

4. Haz commit y abre un Pull Request.

## 📜 Licencia

Este proyecto usa la licencia MIT. Consulta el archivo [`LICENSE`](LICENSE).

---

<p align="center">
  Developed with ❤ by <a href="https://github.com/FranciscoFdez05">Francisco</a>
</p>
