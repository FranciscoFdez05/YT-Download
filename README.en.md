[![Español](https://img.shields.io/badge/Idioma-Espa%C3%B1ol-lightgrey)](README.md) [![English](https://img.shields.io/badge/Language-English-d92d20)](README.en.md)

<p align="center">
  <img src="docs/images/logo.svg" alt="YT-Download logo" width="128">
</p>

<h1 align="center">YT-Download</h1>

<p align="center">
  <img src="https://img.shields.io/badge/Manifest-V3-4285F4" alt="Manifest V3">
  <img src="https://img.shields.io/badge/JavaScript-no%20dependencies-F7DF1E" alt="JavaScript, no dependencies">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB" alt="Python 3.10 or later">
  <img src="https://img.shields.io/badge/Windows%20%7C%20Linux-0078D4" alt="Windows and Linux">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue" alt="MIT License"></a>
</p>

---

Extension for Vivaldi and other Chromium browsers that adds a **Descargar video** (download video) option to YouTube's three-dot menu. Click it and [yt-dlp](https://github.com/yt-dlp/yt-dlp) downloads the video to your PC. The extension's own text is in Spanish.

<p align="center">
  <img src="docs/images/menu.png" alt="YouTube menu with the Descargar video row" width="400">
</p>

> [!WARNING]
> Downloading videos may breach [YouTube's Terms of Service](https://www.youtube.com/t/terms). This project is for personal use: only download content you own or have permission to download.

## ✨ Features ✨

- **Blends into YouTube**: the row copies the menu's own style, in light and dark themes.
- **Almost everywhere**: home, search, recommendations, Shorts and the video page.
- **Best quality**: merges the best available video and audio into an MP4.
- **On-page notices**: shows whether a download is running, finished or failed, and why.
- **No local server**: the extension talks to the Python host through Native Messaging, with no open ports.
- **YouTube only**: the host validates every URL and rebuilds it from the video ID before running yt-dlp.

## 🖥 Requirements

| To | You need |
|---|---|
| **Use it** | Vivaldi on Windows or Linux. Also Chrome, Edge, Brave, Opera (Windows only) and Chromium (Linux only) |
| **Download** | [Python](https://www.python.org/downloads/) 3.10 or later, [yt-dlp](https://github.com/yt-dlp/yt-dlp/wiki/Installation) and [ffmpeg](https://ffmpeg.org/download.html), all three on the `PATH` |
| **Recommended** | [Deno](https://deno.com/), which yt-dlp uses to get every YouTube format |
| **Develop** | [pytest](https://pytest.org/) |

## 📦 Installation guide ⚙

### 1. Get the project

Click **Code > Download ZIP** on GitHub and extract the ZIP, or clone the repository:

```bash
git clone https://github.com/FranciscoFdez05/YT-Download.git
```

### 2. Run the installer

**Windows**: double-click `install.bat` and choose your browser. The installer, whose text is in Spanish:

- Offers to install whatever is missing (Python, yt-dlp or ffmpeg) with winget, and asks before each installation. Answer `s` for yes.
- Warns you if yt-dlp is more than 60 days old and offers to update it.
- Copies the extension and the host to a permanent folder, so you can delete the download afterwards.
- Registers the host for your user, with no administrator rights.

| Browser | Installation folder |
|---|---|
| Vivaldi | `%LOCALAPPDATA%\Vivaldi\YT-Download` |
| Chrome, Edge, Brave and Opera | `%LOCALAPPDATA%\YT-Download` |

To install without questions, name the browser: `install.bat vivaldi` (or `chrome`, `edge`, `brave`, `opera`). It then only warns about missing programs.

**Linux**: accepts `vivaldi`, `chromium`, `chrome`, `brave` and `edge`. It does not copy the files, so keep the project folder. It does not work with browsers installed as Snap or Flatpak, which are isolated from the system.

```bash
cd YT-Download/host
bash install.sh vivaldi
```

### 3. Load the extension

1. Close the browser completely and open it again.
2. Open `vivaldi://extensions` (in other browsers, `chrome://extensions`).
3. Turn on **Developer mode**.
4. Click **Load unpacked** and choose the `extension` folder shown by the installer. On Windows, the path is already copied: paste it into the folder picker's address bar. On Linux, it is the project's `extension` folder.

### 4. Copy the ID and check it

Copy the ID shown on the extension's card. It should be:

```text
gpeidapjlomcejcdanfeghhkgcanmnhl
```

The `key` field in `manifest.json` keeps it the same on every computer. If yours is different, replace it in `allowed_origins`, inside `host/com.franciscofdez05.ytdlp.json`, keep the trailing slash and run the installer again.

### Update

Download the new version, run the installer again and click **Reload** on the extension's card.

### Uninstall

On Windows, run `host\uninstall.bat`, which is also in the installation folder. It deletes the files and unregisters the host from every browser. On Linux, run `bash install.sh vivaldi --uninstall`. Then remove the extension from the browser.

## 📋 Usage guide 🕹

1. Click the three dots on a YouTube video.
2. Choose **Descargar video**.
3. Wait for the **Descarga completada** (download complete) notice. You can keep browsing YouTube in the meantime.

Videos are saved to the `ytDlpMenu` subfolder of your Downloads folder, named `Title [ID].mp4`.

### Troubleshooting

| Problem | Solution |
|---|---|
| "Host nativo no instalado" (native host not installed) | Run `install.bat` and restart the browser |
| "El ID de la extensión no está autorizado" (extension ID not allowed) | Check step 4 |
| "No se encontró yt-dlp" or "ffmpeg" (not found) | Run `install.bat` again to install it, then restart the browser |
| "YouTube rechazó la descarga" (YouTube rejected the download) | Update yt-dlp: run `install.bat` again, or `yt-dlp -U`. If you installed it with pip, `python -m pip install -U "yt-dlp[default]"` |
| The row does not appear | Reload the page. If YouTube has changed its layout, update `youtubeSelectors` at the top of `extension/content.js` |
| Any other error | Check `host/host.log` in the installation folder |

Ongoing live streams, whole playlists and videos that require signing in cannot be downloaded.

## 🤝 Contributing 🤝

1. Fork the repository.
2. Create a branch: `git checkout -b feature/new-feature`.
3. Make sure the tests pass from the project root: `python -m pytest tests`.
4. Commit and open a Pull Request.

## 📜 License

This project uses the MIT License. See the [`LICENSE`](LICENSE) file.

---

<p align="center">
  Developed with ❤ by <a href="https://github.com/FranciscoFdez05">Francisco</a>
</p>
