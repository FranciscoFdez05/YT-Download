[![Español](https://img.shields.io/badge/Idioma-Espa%C3%B1ol-lightgrey)](README.md) [![English](https://img.shields.io/badge/Language-English-d92d20)](README.en.md)

<p align="center">
  <img src="docs/images/logo.svg" alt="YT-Download logo" width="128">
</p>

<h1 align="center">YT-Download</h1>

<p align="center">
  <img src="https://img.shields.io/badge/Manifest-V3-4285F4" alt="Manifest V3">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB" alt="Python 3.12">
  <img src="https://img.shields.io/badge/FastAPI-009688" alt="FastAPI">
  <img src="https://img.shields.io/badge/Docker-arm64%20%7C%20armv7%20%7C%20amd64-2496ED" alt="Docker for arm64, armv7 and amd64">
  <a href="https://github.com/FranciscoFdez05/YT-Download/releases/latest"><img src="https://img.shields.io/github/v/release/FranciscoFdez05/YT-Download?label=version" alt="Version"></a>
  <a href="https://github.com/FranciscoFdez05/YT-Download/actions/workflows/ci.yml"><img src="https://github.com/FranciscoFdez05/YT-Download/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue" alt="MIT License"></a>
</p>

---

Extension for Vivaldi, Chrome and other Chromium browsers that adds **Descargar video** (download video) to YouTube's three-dot menu. A [Windows app](#windows-app) on your own PC, or a Raspberry Pi on your network, downloads the video with [yt-dlp](https://github.com/yt-dlp/yt-dlp), hands it to your browser and deletes its copy. The extension, the app and the scripts are in Spanish.

<p align="center">
  <img src="docs/images/menu.png" alt="YouTube menu with the Descargar video row" width="400">
</p>

> [!WARNING]
> Downloading videos may breach [YouTube's Terms of Service](https://www.youtube.com/t/terms). This project is for personal use: only download content you own or have permission to download.

## ✨ Features ✨

- **Blends into YouTube**: the row copies the menu's style and works in search, recommendations, Shorts and the video page, in light and dark themes.
- **With or without a server**: a lightweight Windows app that runs in the background, or a Docker server for your whole network.
- **Real progress**: a notice shows the percentage, the processing stage and the reason if something fails.
- **Nothing piles up**: the server deletes each video as soon as it is delivered and cleans up the ones nobody collects.
- **Choice of quality**: highest available, 1080p, 720p, 480p or audio only.
- **Web panel**: shows and deletes the temporary videos, changes their limits, turns on HTTPS, configures the extension and updates the server.
- **Up-to-date yt-dlp**: it updates itself every day and goes back to the previous version if the new one does not work.
- **Safe updates**: `docker-update.sh` checks the new version and restores the previous one if it fails.

## 🖥 Requirements

| For | You need |
|---|---|
| **The app** | Windows 10 or 11, 32-bit or 64-bit, and about 60 MB of disk space. On ARM, Windows 11. It replaces the server |
| **The server** | A Raspberry Pi or another 64-bit Linux machine (arm64 or amd64), git and [Docker Engine](https://docs.docker.com/engine/install/) with Compose v2. The installer offers to add them if missing |
| **The extension** | Vivaldi, Chrome, Edge, Brave or another Chromium-based browser |
| **HTTPS access** | [Tailscale](https://tailscale.com/download) on the server and the PC (recommended), or installing the [web panel](#web-panel) certificate on the PC |
| **Development** | Python 3.12 or later for the server. Rust, with the Visual Studio C++ tools, for the app |

It can also be built on a Raspberry Pi with a 32-bit system (armv7). There it uses QuickJS instead of Deno to solve YouTube's challenges, which is slower. To find out which one you have, run `dpkg --print-architecture`.

## 📦 Installation guide ⚙

Choose what downloads the videos:

- **Your PC**, if you use Windows: this is the simplest option. Install the [extension](#3-extension) (steps 1 to 3) and continue with the [app](#windows-app).
- **A server**, for several computers or if you do not use Windows: follow steps 1 to 3.

### Windows app

1. Download it from the [latest release](https://github.com/FranciscoFdez05/YT-Download/releases/latest), depending on your computer. If in doubt, x64:

   | Your Windows | Installer | Portable |
   |---|---|---|
   | 64-bit (most common) | `win-x64-setup` | `win-x64-portable` |
   | 32-bit | `win-x86-setup` | `win-x86-portable` |
   | ARM | `win-arm64-setup` | `win-arm64-portable` |

2. Open it. It is not signed, so Windows may warn you: click **More info** and **Run anyway**. Its settings window opens, an icon appears next to the clock and, the first time, it downloads yt-dlp, ffmpeg and QuickJS, about 55 MB.
3. In the extension's options, choose **En este PC, con la app para Windows** (on this PC, with the Windows app), click **Conectar con la app** (connect to the app) and accept the permission.
4. If you want it to open by itself when the PC starts, tick **Iniciar la app con Windows** (start the app with Windows). The app's settings and the icon's menu have it too. It is off by default, and no window opens when the app starts this way.

   <p align="center">
     <img src="docs/images/vistaApp.png" alt="Extension options connected to the app" width="500">
   </p>

To open the app's settings, click its icon or open the app again from the Start menu. They show its status, versions and free space. Closing the window does not close the app: use **Salir de la app** (quit the app) for that.

yt-dlp updates itself every day. To update the app, open the new installer; with the portable version, choose **Salir** (quit) in the icon's menu and open the new one.

Both keep their data in `%LOCALAPPDATA%\YT-Download`. Uninstalling deletes it; with the portable version, untick starting with Windows, choose **Salir** and delete that folder.

### 1. Server

On the Raspberry Pi, as your normal user and without `sudo`:

```bash
curl -fsSL https://raw.githubusercontent.com/FranciscoFdez05/YT-Download/main/install.sh | sh
```

It offers to install git and Docker if they are missing (answer `s` for yes), downloads the project to `~/YT-Download`, asks how you will connect and the port, and starts the server. At the end it shows the **URL** and the **token** for the extension. The token is only shown that one time.

<p align="center">
  <img src="docs/images/terminal.png" alt="Terminal at the end of the installation, with the URL boxed and the token redacted" width="600">
</p>

Copy both values, which are used in [step 3](#3-extension):

- **URL**: the one boxed in red, in full, with `http://` and the port. Yours will have a different address and, unless you change it, port `5090`.
- **Token**: the line redacted in the image. Do not share it.

<details>
<summary>Manual installation</summary>

With git and Docker already installed, and your user in the `docker` group (`sudo usermod -aG docker $USER` and log in again):

```bash
git clone https://github.com/FranciscoFdez05/YT-Download.git
cd YT-Download/server
./docker-setup
```

</details>

### 2. Access through Tailscale with HTTPS

On the local network, without HTTPS, the token and the videos travel unencrypted and the browser may warn about an insecure download. Tailscale avoids both:

1. Install Tailscale on the Raspberry Pi and the PC, with the same account.
2. Turn on **MagicDNS** and **HTTPS Certificates** in the [Tailscale console](https://login.tailscale.com/admin/dns).
3. Allow your user to request certificates: `sudo tailscale set --operator=$USER`.
4. Run `./docker-setup` and choose option 2. If you had already chosen another one, empty `BIND_ADDRESS` in `server/.env` first.

The certificate lasts 90 days. `docker-up.sh` and `docker-update.sh` renew it, so just run either of them now and then, or schedule it with `crontab -e`:

```cron
0 5 * * 1 cd "$HOME/YT-Download/server" && ./docker-update.sh --sin-pull >> logs/update.log 2>&1
```

### 3. Extension

1. On your PC, download the extension ZIP, whose name ends in `chromium.zip`, from the [latest release](https://github.com/FranciscoFdez05/YT-Download/releases/latest) and extract it to a permanent folder: the browser reads the extension from there.
2. Open `chrome://extensions` (in Vivaldi, `vivaldi://extensions`) and turn on **Developer mode**.
3. Click **Load unpacked** and choose the `YT-Download-extension` folder.
4. In the options page, which opens by itself, choose **En mi propio servidor** (on my own server), paste the URL and the token from [step 1](#1-server), choose the quality (**Calidad por defecto**) and click **Guardar** (save). The browser will ask for permission to access your server: accept it and **Opciones guardadas** (options saved) will appear.

   <p align="center">
     <img src="docs/images/vistaWeb.png" alt="Extension options with the URL, token and quality filled in" width="500">
   </p>

5. Click **Probar conexión** (test connection). It should show the yt-dlp version and the free space.

### Configuration

The settings are in `server/.env`. After changing them, run `./docker-up.sh`.

| Variable | Description | Default |
|---|---|---|
| `API_TOKEN` | Access token. Generated by `docker-setup` | |
| `ALLOWED_EXTENSION_ID` | Extension ID. It is fixed, there is no need to change it | `gpeidapjlomcejcdanfeghhkgcanmnhl` |
| `BIND_ADDRESS` | Server address it listens on. If empty, `docker-setup` asks for it | |
| `PORT` | Port | `5090` |
| `HTTPS_PORT` | Port for the [web panel](#web-panel) HTTPS. If it is taken, the scripts pick the next free one | `5443` |
| `CADDY_MODE` | `https` uses the Tailscale certificate. For the panel's HTTPS, leave it as `http` | `http` |
| `TAILSCALE_HOST` | Server name in Tailscale, for HTTPS | |
| `DOWNLOAD_DIR` | Folder for temporary videos | `./downloads` |
| `DATA_DIR`, `LOGS_DIR` | Data and log folders | `./data`, `./logs` |
| `MAX_TMP_GB` | Maximum size of the temporary folder | `5` |
| `MIN_FREE_GB` | Space that must stay free on its disk | `2` |
| `FILE_TTL_MINUTES` | Minutes an uncollected video is kept | `30` |
| `MAX_VIDEO_MINUTES` | Maximum length of a video | `120` |
| `MAX_FILESIZE_MB` | Maximum size of a video | `2048` |
| `MAX_CONCURRENT_JOBS` | Simultaneous downloads | `1` |
| `MAX_QUEUE` | Downloads waiting | `10` |
| `TICKET_TTL_SECONDS` | Lifetime of the download link | `120` |
| `RATE_LIMIT_PER_MINUTE` | Requests per minute | `240` |
| `AUTO_UPDATE_YTDLP` | Update yt-dlp every day | `true` |

## 📋 Usage guide 🕹

1. Click the three dots on a YouTube video.
2. Choose **Descargar video**.
3. Keep the tab open until the **Descarga completada** (download complete) notice. The file appears in the browser's download folder.

### Web panel

Open the server URL in the browser, for example `http://192.168.1.50:5090`, and sign in with the token. The panel is in Spanish.

**Contenido temporal** (temporary content) shows the space in use and the videos on the server. You can cancel or delete each one, delete all the finished ones and change the `FILE_TTL_MINUTES`, `MAX_FILESIZE_MB`, `MAX_TMP_GB` and `MIN_FREE_GB` limits without restarting. A video takes up twice its size while its picture and sound are merged, so the temporary folder must allow at least twice the maximum size of a video. What you choose here overrides `.env` until you click **Volver a los del .env** (back to the `.env` values).

**HTTPS** encrypts the connection without Tailscale, with the server's own certificate:

1. **Emitir certificado** (issue certificate), with the IP address and names you use to connect. It is only valid for those.
2. **Descargar certificado** (download certificate) and install it on each computer as a trusted root authority. Restart the browser and click **Comprobar en este equipo** (check on this computer).
3. **Activar HTTPS** (turn on HTTPS) and change the URL to `https://`, with the `HTTPS_PORT` port, in the **Extensión** tab.

HTTP access stays open so that a certificate problem does not lock you out. The token is only encrypted if you use the `https://` URL.

> [!IMPORTANT]
> `server/caddy/` contains the certificate's private key: anyone who gets it could impersonate any website to your computers. Do not share it. If you delete it, you will have to install the new certificate on all of them. If you do not trust the network, do not download it over HTTP: copy `server/caddy/caddy/pki/authorities/local/root.crt` over SSH.

**Extensión** (extension) changes the URL, token and quality of the extension in that browser, and tests the connection. The extension must have been connected once from its [options](#3-extension), and the panel opened with the same URL it uses. If you choose another server, the extension page opens so you can accept the permission. The server's own token does not change: it is in `server/.env`.

**Actualización** (update) compares the installed version with the one published on GitHub, shows what is new and updates the server and yt-dlp without SSH. The restart discards any videos on the server. The container cannot update itself, so the watcher has to be installed once, from `server/`:

```bash
sudo sh ./tools/actualizador/instalar.sh
```

It is a systemd timer that checks every 30 seconds whether you pressed the button and runs `docker-update.sh` as your user. If you come from a version older than 1.0.0, run `./docker-update.sh` first. If you move the project folder, install it again.

### Server maintenance

Everything is run from `server/`:

| Command | Purpose |
|---|---|
| `./docker-update.sh` | Update the server and yt-dlp |
| `./docker-update.sh --sin-pull` | Only rebuild with the latest yt-dlp |
| `docker compose exec worker python -m app.ytdlpUpdater` | Update yt-dlp right away, without rebuilding |
| `journalctl -u yt-download-updater` | View the log of the updates requested in the panel |
| `./docker-up.sh` | Start, change the port or apply changes to `.env`. Same as `./docker-setup` |
| `docker compose logs -f` | See the logs |
| `docker compose down` | Stop the server |

`docker-update.sh` downloads the code, rebuilds the image and checks that the API responds and yt-dlp works. If anything fails, it goes back to the previous image by itself. It asks nothing, so it can be scheduled.

To update the extension, replace its folder with the one in the new ZIP and click **Reload** on its card.

### Troubleshooting

| Problem | Solution |
|---|---|
| "YouTube rechazó la descarga" (YouTube rejected the download) | yt-dlp is out of date: update it with one of the commands above |
| "No se puede conectar con el servidor" (cannot connect) | Check the URL and that the PC is on the same network or on Tailscale |
| "El token no es correcto" (wrong token) | Look it up on the server with `grep API_TOKEN .env` |
| The app does not respond | Open it: its icon should be next to the clock, perhaps among the hidden ones. Its errors are in `%LOCALAPPDATA%\YT-Download\app.log` |
| The row does not appear | Reload the page. If YouTube has changed, update `youtubeSelectors` at the top of `extension/content.js` |
| Docker warns that memory limits are not supported | On Raspberry Pi OS, add `cgroup_enable=memory` to the end of the line in `/boot/firmware/cmdline.txt` and reboot |

### Temporary file handling

- **Once delivered**, the video is deleted from the server. If the transfer is cut off, it is kept so you can retry.
- **If nobody collects it**, it is deleted after 30 minutes.
- **If it fails or is cancelled**, it is deleted right away.
- **If space runs out**, the oldest finished videos are removed first. If it still does not fit, the download is rejected.
- **On startup**, anything left over from the previous run is deleted.

Merging video and audio temporarily needs twice the size of the video. The server takes this into account before starting.

To avoid wearing out the SD card, point `DOWNLOAD_DIR` to a folder on:

- **A USB drive**: `DOWNLOAD_DIR=/mnt/usb/yt-download`. Create the folder and make it yours with `sudo chown $USER: /mnt/usb/yt-download`.
- **RAM** (tmpfs), if you have some to spare. Add this line to `/etc/fstab`, with your UID if it is not 1000, and mount it with `sudo mkdir -p /mnt/yt-download && sudo mount /mnt/yt-download`:

  ```text
  tmpfs /mnt/yt-download tmpfs size=2G,uid=1000,gid=1000,mode=0700 0 0
  ```

  In `.env`, adjust the limits to that size: `DOWNLOAD_DIR=/mnt/yt-download`, `MAX_TMP_GB=1.9`, `MIN_FREE_GB=0` and `MAX_FILESIZE_MB=900`.

### Security

> [!CAUTION]
> Do not expose this server to the internet or open its port on your router. It is meant for the local network, Tailscale or WireGuard.

- `BIND_ADDRESS` restricts it to a single network interface. Avoid `0.0.0.0`, which listens on all of them.
- The whole API requires the token, except `/api/health`, which reveals nothing. The panel page is public, but contains no data. Ten wrong tokens in a minute block the IP address.
- Anyone with the token can update and restart the server from the panel, but cannot choose what gets installed: it is always the repository's branch. The Docker socket is not mounted.
- The file is requested with a signed, single-use link that expires after 2 minutes.
- Only youtube.com and youtu.be videos are accepted. yt-dlp receives a URL rebuilt from the video ID, never the text that was sent.
- The containers run as your user, unprivileged and read-only, except for the mounted folders.
- The logs do not record the token, the links or the URLs.
- `.env` contains the token. It is excluded from git: do not share it. To change it, leave `API_TOKEN` empty and run `./docker-setup`.

The Windows app only listens on `127.0.0.1`, the PC itself, on port 5091. It gives its token only to this extension, which it recognises by its ID, and checks the SHA-256 of everything it downloads.

### Architecture

| Service | Container | Role |
|---|---|---|
| `web` | `YT-Download` | API, download queue and file delivery |
| `worker` | `YT-Download-worker` | Cleanup every minute and daily yt-dlp update |
| `caddy` | `YT-Download-caddy` | Single entry point, with or without HTTPS |

The panel changes the HTTPS settings through Caddy's admin API, which is only reachable on Docker's internal network. With the Tailscale certificate it is turned off.

The API is a single process because the state of the downloads lives in memory, to avoid writing to the SD card.

The deployment follows [PorfolioManager](https://github.com/FranciscoFdez05/PorfolioManager), including the update watcher (`tools/actualizador`). It does not have the Telegram watchdog, because the extension itself tells you when the server does not respond.

### Known limitations

- **YouTube changes often**: it may stop working until yt-dlp is updated.
- **The menu depends on YouTube's layout**: if it changes, the row may disappear until the selectors are updated.
- **Performance**: a Raspberry Pi takes a while to merge long or 4K videos with ffmpeg, especially on an SD card.
- **Formats**: the best quality usually means AV1 and Opus, which some older players cannot open.
- **Not supported**: whole playlists, ongoing live streams and videos that require signing in.
- If you close the tab before the file starts saving, it does not reach the PC. Request it again: if it has not expired, it will be ready.

## 🤝 Contributing 🤝

1. Fork the repository.
2. Create a branch: `git checkout -b feature/new-feature`.
3. Run the tests from `server/`:

   ```bash
   python -m venv .venv && . .venv/bin/activate
   pip install --require-hashes -r requirements-dev.txt
   python -m pytest tests
   ```

   If you change the app, from `app/` and on Windows:

   ```powershell
   cargo clippy --all-targets -- -D warnings
   cargo test
   ./package.ps1
   ```

   `package.ps1` creates the installers and portable versions with [Inno Setup 6](https://jrsoftware.org/isinfo.php). If you change the dependencies, also run `python tools/generateNotices.py` from the root.

4. Commit and open a Pull Request.

## 📜 License

This project uses the MIT License. See the [`LICENSE`](LICENSE) file.

---

<p align="center">
  Developed with ❤ by <a href="https://github.com/FranciscoFdez05">Francisco</a>
</p>
