//! Ejecucion de yt-dlp: argumentos, progreso y errores en español.

use std::collections::VecDeque;
use std::io::{BufRead, BufReader, Read};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, RecvTimeoutError, Sender};
use std::time::Duration;
use std::{fs, thread};

use serde_json::Value;

use crate::components::Tools;
use crate::system::{self, ProcessGroup, hidden_command};
use crate::video::quality_format;

const CANCEL_CHECK: Duration = Duration::from_millis(500);
const MAX_ERROR_LINES: usize = 40;

const METADATA_TEMPLATE: &str =
    r#"before_dl:{"type":"metadata","title":%(title)j,"bytes":%(filesize,filesize_approx)j}"#;
const FILE_TEMPLATE: &str = r#"after_move:{"type":"file","path":%(filepath)j}"#;
const PROGRESS_TEMPLATE: &str = r#"download:{"type":"progress","downloaded":%(progress.downloaded_bytes)j,"total":%(progress.total_bytes,progress.total_bytes_estimate)j,"file":%(progress.filename)j}"#;
const POSTPROCESS_TEMPLATE: &str = r#"postprocess:{"type":"postprocess","name":%(progress.postprocessor)j}"#;

/// Fragmentos de error de yt-dlp, en minusculas, y su mensaje. Se usa el primero que coincida.
const ERROR_MESSAGES: [(&[&str], &str); 13] = [
    (&["not a bot"], "YouTube pide verificar que no eres un bot. Inténtalo más tarde."),
    (&["confirm your age", "age-restricted"], "El video tiene restricción de edad."),
    (&["private video"], "El video es privado."),
    (&["members-only", "available to this channel's members"], "El video es solo para miembros del canal."),
    (&["premieres in", "live event will begin"], "El video todavía no se ha estrenado."),
    (&["your country"], "El video no está disponible en tu país."),
    (&["drm protected"], "El video está protegido con DRM y no se puede descargar."),
    (&["http error 429", "too many requests"], "YouTube ha limitado tus peticiones. Espera un rato."),
    (
        &["http error 403", "requested format"],
        "YouTube rechazó la descarga. Puede que yt-dlp esté anticuado: la app lo actualiza cada día, prueba más tarde.",
    ),
    (
        &["video unavailable", "video is unavailable", "not available", "has been removed"],
        "El video no está disponible.",
    ),
    (&["no space left"], "No queda espacio en el disco."),
    (
        &["getaddrinfo", "failed to resolve", "timed out", "connection", "network is unreachable"],
        "Fallo de red al conectar con YouTube.",
    ),
    (&["ffmpeg", "postprocessing"], "ffmpeg falló al procesar el video."),
];

/// Lo que se va sabiendo de una descarga.
pub enum Progress {
    Metadata { title: Option<String>, expected_bytes: Option<u64> },
    Percent(f64),
    Merging,
}

pub enum Failure {
    Cancelled,
    /// El texto se muestra tal cual al usuario.
    Error(String),
}

/// Combina el avance de los archivos de video y audio en un unico porcentaje, que no retrocede ni
/// llega a 100 hasta que el video esta listo.
#[derive(Default)]
struct ProgressTracker {
    expected_bytes: Option<u64>,
    finished_bytes: u64,
    current_file: Option<String>,
    current_bytes: u64,
    percent: f64,
}

impl ProgressTracker {
    fn update(&mut self, file: Option<&str>, downloaded_bytes: u64, total_bytes: Option<u64>) -> f64 {
        if file != self.current_file.as_deref() {
            self.finished_bytes += self.current_bytes;
            self.current_file = file.map(str::to_string);
        }
        self.current_bytes = downloaded_bytes;
        if let Some(total_bytes) = self.expected_bytes.or(total_bytes).filter(|bytes| *bytes > 0) {
            let current_percent = 100.0 * (self.finished_bytes + self.current_bytes) as f64 / total_bytes as f64;
            self.percent = self.percent.max(current_percent).min(99.0);
        }
        self.percent
    }
}

/// Descarga un video en una carpeta ya creada y devuelve la ruta del archivo. on_progress puede
/// devolver un mensaje de error para detenerla.
pub fn download(
    tools: &Tools,
    video_id: &str,
    quality: &str,
    job_dir: &Path,
    is_cancelled: &AtomicBool,
    mut on_progress: impl FnMut(Progress) -> Result<(), String>,
) -> Result<PathBuf, Failure> {
    let unexpected = |error: std::io::Error| {
        system::log(&format!("No se pudo ejecutar yt-dlp: {error}"));
        Failure::Error("No se pudo ejecutar yt-dlp.".to_string())
    };
    // yt-dlp.exe se descomprime en la carpeta temporal y, si se le termina, no la vacia. Aqui
    // desaparece con el trabajo.
    let temp_dir = job_dir.join("temp");
    fs::create_dir_all(&temp_dir).map_err(unexpected)?;

    let mut command = hidden_command(tools.yt_dlp());
    command
        .args(["--ignore-config", "--no-plugin-dirs", "--no-playlist", "--no-remote-components"])
        .args(["--no-js-runtimes", "--js-runtimes"])
        .arg(format!("quickjs:{}", tools.quickjs().display()))
        .arg("--ffmpeg-location")
        .arg(tools.ffmpeg())
        .args(["--format", quality_format(quality)])
        // Un directo se grabaria hasta que terminase.
        .args(["--match-filters", "!is_live", "--socket-timeout", "30"])
        .arg("--cache-dir")
        .arg(tools.bin_dir.with_file_name("cache"))
        .arg("--paths")
        .arg(job_dir)
        // Nombre corto, para no superar la longitud de ruta de Windows. El titulo se pone al entregarlo.
        .args(["--output", "%(id)s.%(ext)s", "--no-mtime", "--encoding", "utf-8"])
        .args(["--quiet", "--no-warnings", "--no-simulate", "--progress", "--newline"])
        .args(["--print", METADATA_TEMPLATE, "--print", FILE_TEMPLATE])
        .args(["--progress-template", PROGRESS_TEMPLATE, "--progress-template", POSTPROCESS_TEMPLATE]);
    if quality == "audio" {
        command.args(["--extract-audio", "--audio-format", "m4a"]);
    } else {
        command.args(["--merge-output-format", "mp4"]);
    }
    command
        .args(["--", &format!("https://www.youtube.com/watch?v={video_id}")])
        .env("TEMP", &temp_dir)
        .env("TMP", &temp_dir)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let mut child = command.spawn().map_err(unexpected)?;
    let group = ProcessGroup::new(&child).map_err(|error| {
        let _ = child.kill();
        unexpected(error)
    })?;
    let (sender, lines) = mpsc::channel();
    // yt-dlp reparte los avisos entre las dos salidas.
    read_lines(child.stdout.take(), sender.clone());
    read_lines(child.stderr.take(), sender);

    let mut tracker = ProgressTracker::default();
    let mut other_lines = VecDeque::new();
    let mut final_path = None;
    let result = loop {
        if is_cancelled.load(Ordering::Relaxed) {
            break Err(Failure::Cancelled);
        }
        let line = match lines.recv_timeout(CANCEL_CHECK) {
            Ok(line) => line,
            Err(RecvTimeoutError::Timeout) => continue,
            Err(RecvTimeoutError::Disconnected) => break Ok(()),
        };
        let Some(event) = parse_event(&line) else {
            if other_lines.len() == MAX_ERROR_LINES {
                other_lines.pop_front();
            }
            other_lines.push_back(line);
            continue;
        };
        let progress = match event["type"].as_str() {
            Some("metadata") => {
                tracker.expected_bytes = to_integer(&event["bytes"]);
                let title = event["title"].as_str().map(str::to_string);
                Progress::Metadata { title, expected_bytes: tracker.expected_bytes }
            }
            Some("progress") => Progress::Percent(tracker.update(
                event["file"].as_str(),
                to_integer(&event["downloaded"]).unwrap_or(0),
                to_integer(&event["total"]),
            )),
            Some("postprocess") => Progress::Merging,
            Some("file") => {
                final_path = event["path"].as_str().map(PathBuf::from);
                continue;
            }
            _ => continue,
        };
        if let Err(message) = on_progress(progress) {
            break Err(Failure::Error(message));
        }
    };
    // Si se ha interrumpido, termina yt-dlp y todo lo que haya lanzado.
    if result.is_err() {
        drop(group);
    }
    let status = child.wait().map_err(unexpected)?;
    result?;

    if !other_lines.is_empty() {
        system::log(&format!("yt-dlp: {}", Vec::from(other_lines.clone()).join(" | ")));
    }
    if !status.success() {
        return Err(Failure::Error(translate_error(other_lines.iter().map(String::as_str)).to_string()));
    }
    // yt-dlp termina sin error cuando un filtro descarta el video.
    let Some(final_path) = final_path else {
        return Err(Failure::Error("Los directos no se pueden descargar hasta que terminan.".to_string()));
    };
    if final_path.is_file() && final_path.parent() == Some(job_dir) {
        let _ = fs::remove_dir_all(&temp_dir);
        Ok(final_path)
    } else {
        Err(Failure::Error("yt-dlp terminó, pero no dejó ningún archivo.".to_string()))
    }
}

fn read_lines(source: Option<impl Read + Send + 'static>, sender: Sender<String>) {
    let Some(source) = source else { return };
    thread::spawn(move || {
        for line in BufReader::new(source).split(b'\n') {
            let Ok(line) = line else { return };
            let line = String::from_utf8_lossy(&line).trim().to_string();
            if !line.is_empty() && sender.send(line).is_err() {
                return;
            }
        }
    });
}

fn parse_event(line: &str) -> Option<Value> {
    line.starts_with(r#"{"type":"#).then(|| serde_json::from_str(line).ok()).flatten()
}

/// Los tamaños de yt-dlp pueden ser decimales o faltar.
fn to_integer(value: &Value) -> Option<u64> {
    value.as_f64().map(|number| number as u64)
}

fn translate_error<'line>(lines: impl Iterator<Item = &'line str>) -> &'static str {
    // Solo lineas ERROR: otras pueden mencionar ffmpeg o la red sin ser la causa.
    let error_text = lines.filter(|line| line.starts_with("ERROR:")).collect::<Vec<_>>().join("\n").to_lowercase();
    ERROR_MESSAGES
        .iter()
        .find(|(fragments, _)| fragments.iter().any(|fragment| error_text.contains(fragment)))
        .map_or("yt-dlp no pudo descargar el video.", |(_, message)| message)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn progress_combines_files_and_never_goes_back() {
        let mut tracker = ProgressTracker { expected_bytes: Some(200), ..Default::default() };
        assert_eq!(tracker.update(Some("video"), 50, Some(100)), 25.0);
        assert_eq!(tracker.update(Some("video"), 100, Some(100)), 50.0);
        assert_eq!(tracker.update(Some("audio"), 0, Some(100)), 50.0);
        assert_eq!(tracker.update(Some("audio"), 100, Some(100)), 99.0);
    }

    #[test]
    fn progress_without_known_size() {
        assert_eq!(ProgressTracker::default().update(None, 10, None), 0.0);
    }

    #[test]
    fn translates_only_error_lines() {
        let lines = ["ffmpeg version 6", "ERROR: [youtube] x: Private video. Sign in"];
        assert_eq!(translate_error(lines.into_iter()), "El video es privado.");
        assert_eq!(translate_error(["algo de ffmpeg"].into_iter()), "yt-dlp no pudo descargar el video.");
    }

    #[test]
    fn ignores_lines_that_are_not_events() {
        assert!(parse_event("hola").is_none());
        assert!(parse_event(r#"{"type":"progress","downloaded":NA}"#).is_none());
        assert_eq!(
            to_integer(&parse_event(r#"{"type":"progress","downloaded":10.5}"#).unwrap()["downloaded"]),
            Some(10)
        );
    }
}
