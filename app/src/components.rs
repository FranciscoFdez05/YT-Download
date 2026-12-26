//! Programas que hacen el trabajo: yt-dlp, ffmpeg y QuickJS. No van dentro de la app para que
//! ocupe poco y porque yt-dlp caduca cada pocas semanas. Se descargan con el curl de Windows, lo
//! que evita incluir una libreria de HTTPS.

use std::fs::{self, File};
use std::io;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};

use flate2::read::GzDecoder;
use sha2::{Digest, Sha256};

use crate::system::{self, ProcessGroup, hidden_command, system_tool};

const YT_DLP_RELEASE: &str = "https://github.com/yt-dlp/yt-dlp/releases/latest/download";

/// El de ARM es nativo. ffmpeg y QuickJS no se publican para ARM: alli se usan los de x64, que
/// Windows 11 ejecuta emulados.
#[cfg(target_arch = "x86_64")]
const YT_DLP_ASSET: &str = "yt-dlp.exe";
#[cfg(target_arch = "x86")]
const YT_DLP_ASSET: &str = "yt-dlp_x86.exe";
#[cfg(target_arch = "aarch64")]
const YT_DLP_ASSET: &str = "yt-dlp_arm64.exe";
const YT_DLP_FILE: &str = "yt-dlp.exe";

/// Versiones fijas, con el SHA-256 del archivo publicado. La 6.0 es la ultima con 32 bits.
#[cfg(not(target_arch = "x86"))]
const FFMPEG_DOWNLOAD: (&str, &str) = (
    "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-win32-x64.gz",
    "8883a3dffbd0a16cf4ef95206ea05283f78908dbfb118f73c83f4951dcc06d77",
);
#[cfg(target_arch = "x86")]
const FFMPEG_DOWNLOAD: (&str, &str) = (
    "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.0/ffmpeg-win32-ia32.gz",
    "af47ca5de7b9f859f48e4e96ea831bf551b100144b0b871762ab48fba1152f56",
);
/// Resuelve los desafios JavaScript de YouTube con 2 MB, frente a los mas de 100 de Deno.
#[cfg(not(target_arch = "x86"))]
const QUICKJS_DOWNLOAD: (&str, &str) = (
    "https://github.com/quickjs-ng/quickjs/releases/download/v0.19.0/qjs-windows-x86_64.exe",
    "b1315b129faab4fd7fa466946289f33446917476e86cbb5ad523124318e6628c",
);
#[cfg(target_arch = "x86")]
const QUICKJS_DOWNLOAD: (&str, &str) = (
    "https://github.com/quickjs-ng/quickjs/releases/download/v0.19.0/qjs-windows-x86.exe",
    "316e9105a7d31a203a008443d495477e8dea749ad646bf35ded6165887b198b8",
);

const FFMPEG: Component = Component { file_name: "ffmpeg.exe", url: FFMPEG_DOWNLOAD.0, version_argument: "-version" };
const QUICKJS: Component = Component { file_name: "qjs.exe", url: QUICKJS_DOWNLOAD.0, version_argument: "--version" };

struct Component<'url> {
    file_name: &'static str,
    url: &'url str,
    version_argument: &'static str,
}

#[derive(Clone)]
pub struct Tools {
    pub bin_dir: PathBuf,
}

impl Tools {
    pub fn path(&self, file_name: &str) -> PathBuf {
        self.bin_dir.join(file_name)
    }

    pub fn yt_dlp(&self) -> PathBuf {
        self.path(YT_DLP_FILE)
    }

    pub fn ffmpeg(&self) -> PathBuf {
        self.path(FFMPEG.file_name)
    }

    pub fn quickjs(&self) -> PathBuf {
        self.path(QUICKJS.file_name)
    }

    fn are_installed(&self) -> bool {
        [self.yt_dlp(), self.ffmpeg(), self.quickjs()].iter().all(|path| path.is_file())
    }

    pub fn yt_dlp_version(&self) -> Option<String> {
        self.are_installed().then(|| read_output(hidden_command(self.yt_dlp()).arg("--version")).ok()).flatten()
    }

    /// Instala lo que falte y pone yt-dlp al dia. Si algo falla, lo que habia sigue en uso.
    pub fn update(&self) -> Result<(), String> {
        fs::create_dir_all(&self.bin_dir).map_err(|error| format!("No se pudo crear la carpeta: {error}"))?;
        self.install(&QUICKJS, QUICKJS_DOWNLOAD.1)?;
        self.install(&FFMPEG, FFMPEG_DOWNLOAD.1)?;

        let sums_path = self.path("SHA2-256SUMS");
        fetch(&format!("{YT_DLP_RELEASE}/SHA2-256SUMS"), &sums_path)?;
        let sums = fs::read_to_string(&sums_path).map_err(|error| error.to_string())?;
        let _ = fs::remove_file(&sums_path);
        let expected_hash = find_hash(&sums, YT_DLP_ASSET).ok_or("La lista de versiones de yt-dlp no es válida.")?;
        let url = format!("{YT_DLP_RELEASE}/{YT_DLP_ASSET}");
        let yt_dlp = Component { file_name: YT_DLP_FILE, url: &url, version_argument: "--version" };
        self.install(&yt_dlp, expected_hash)
    }

    fn install(&self, component: &Component, expected_hash: &str) -> Result<(), String> {
        let final_path = self.path(component.file_name);
        // Recuerda de que descarga salio el programa, para saber si ha cambiado.
        let marker_path = self.path(&format!("{}.sha256", component.file_name));
        let installed_hash = fs::read_to_string(&marker_path).unwrap_or_default();
        if final_path.is_file() && installed_hash == expected_hash {
            return Ok(());
        }

        let download_path = self.path("download.tmp");
        let new_path = self.path(&format!("new-{}", component.file_name));
        fetch(component.url, &download_path)?;
        let result = (|| {
            if hash_file(&download_path)? != expected_hash {
                return Err(io::Error::other("el archivo descargado no es el esperado"));
            }
            if component.url.ends_with(".gz") {
                let mut decoder = GzDecoder::new(File::open(&download_path)?);
                io::copy(&mut decoder, &mut File::create(&new_path)?)?;
                // Compresion de Windows: pasa de 80 a 29 MB. Sin ella funciona igual.
                let _ = run(system_tool("compact.exe").args(["/c", "/q", "/exe:lzx"]).arg(&new_path));
            } else {
                fs::rename(&download_path, &new_path)?;
            }
            // No se activa nada que no arranque.
            read_output(hidden_command(&new_path).arg(component.version_argument))?;
            fs::rename(&new_path, &final_path)?;
            fs::write(&marker_path, expected_hash)
        })();
        let _ = fs::remove_file(&download_path);
        let _ = fs::remove_file(&new_path);
        result.map_err(|error| format!("No se pudo instalar {}: {error}", component.file_name))?;
        system::log(&format!("{} instalado", component.file_name));
        Ok(())
    }
}

fn fetch(url: &str, destination: &Path) -> Result<(), String> {
    let mut command = system_tool("curl.exe");
    command.args(["-sSfL", "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "20"]);
    // Abandona una descarga atascada, no una lenta.
    command.args(["--speed-limit", "1024", "--speed-time", "60", "-o"]).arg(destination).arg(url);
    read_output(&mut command).map(drop).map_err(|error| {
        let _ = fs::remove_file(destination);
        system::log(&format!("curl: {error}"));
        "No se pudieron descargar los componentes. Comprueba la conexión a internet.".to_string()
    })
}

/// Ejecuta un programa que termina con la app si esta se cierra antes. Uno huerfano bloquearia sus
/// archivos y el desinstalador no podria borrarlos.
fn run(command: &mut Command) -> io::Result<Output> {
    let mut child = command.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn()?;
    let _group = ProcessGroup::new(&child).inspect_err(|_| {
        let _ = child.kill();
    })?;
    child.wait_with_output()
}

fn read_output(command: &mut Command) -> io::Result<String> {
    let output = run(command)?;
    if output.status.success() {
        Ok(String::from_utf8_lossy(&output.stdout).trim().to_string())
    } else {
        Err(io::Error::other(String::from_utf8_lossy(&output.stderr).trim().to_string()))
    }
}

fn hash_file(path: &Path) -> io::Result<String> {
    let mut file = File::open(path)?;
    let mut hasher = Sha256::new();
    let mut buffer = vec![0; 64 * 1024];
    loop {
        let read_bytes = io::Read::read(&mut file, &mut buffer)?;
        if read_bytes == 0 {
            return Ok(system::to_hex(&hasher.finalize()));
        }
        hasher.update(&buffer[..read_bytes]);
    }
}

fn find_hash<'sums>(sums: &'sums str, asset: &str) -> Option<&'sums str> {
    sums.lines()
        .filter_map(|line| line.split_once("  "))
        .find(|(hash, name)| *name == asset && hash.len() == 64)
        .map(|(hash, _)| hash)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn finds_the_hash_of_the_exact_asset() {
        let hash = "a".repeat(64);
        let sums = format!("{}  yt-dlp.exe.zip\n{hash}  yt-dlp.exe\n", "b".repeat(64));
        assert_eq!(find_hash(&sums, "yt-dlp.exe"), Some(hash.as_str()));
        assert_eq!(find_hash("corto  yt-dlp.exe", "yt-dlp.exe"), None);
    }
}
