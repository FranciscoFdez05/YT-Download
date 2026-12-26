//! Servidor de YT-Download para el propio PC. Ofrece a la extension la misma API que el servidor
//! de Docker, solo en 127.0.0.1, y vive como un icono junto al reloj, desde el que se abre su configuracion.

#![windows_subsystem = "windows"]

mod api;
mod autostart;
mod components;
mod downloader;
mod http;
mod jobs;
mod settings;
mod system;
mod tray;
mod video;

use std::net::TcpListener;
use std::path::PathBuf;
use std::sync::Arc;
use std::{env, fs, thread};

use jobs::JobManager;

/// Fijo, porque la extension no tiene otra forma de saberlo. Distinto del 5090 de Docker.
pub const PORT: u16 = 5091;
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
/// Arranca sin mostrar la ventana. Lo usan el inicio con Windows y el instalador al actualizar.
pub const BACKGROUND_ARGUMENT: &str = "--background";
const MAX_LOG_BYTES: u64 = 1024 * 1024;

fn main() {
    if let Err(message) = run() {
        system::show_error(&message);
    }
}

fn run() -> Result<(), String> {
    let local_data = env::var_os("LOCALAPPDATA").ok_or("Windows no indica la carpeta de datos del usuario.")?;
    let base_dir = PathBuf::from(local_data).join("YT-Download");
    fs::create_dir_all(&base_dir).map_err(|error| format!("No se pudo crear {}: {error}", base_dir.display()))?;

    let is_window_wanted = !env::args_os().any(|argument| argument == BACKGROUND_ARGUMENT);
    if tray::notify_running(is_window_wanted) {
        return Ok(());
    }

    // Antes que nada mas: si el puerto esta ocupado, la app no sirve.
    let listener = TcpListener::bind(("127.0.0.1", PORT))
        .map_err(|error| format!("Otro programa usa el puerto {PORT}, que YT-Download necesita ({error})."))?;
    let log_path = base_dir.join("app.log");
    if fs::metadata(&log_path).is_ok_and(|metadata| metadata.len() > MAX_LOG_BYTES) {
        let _ = fs::remove_file(&log_path);
    }
    system::start_log(&log_path);

    autostart::repair();
    let token = load_token(&base_dir)?;
    let manager = Arc::new(JobManager::new(base_dir));
    let worker = Arc::clone(&manager);
    thread::spawn(move || worker.run());
    let server = Arc::clone(&manager);
    thread::spawn(move || api::serve(listener, server, token));

    system::log(&format!("YT-Download {VERSION} en marcha"));
    tray::run(manager, is_window_wanted)
}

/// Lee el token, o lo crea la primera vez.
fn load_token(base_dir: &std::path::Path) -> Result<String, String> {
    let token_path = base_dir.join("token");
    if let Ok(token) = fs::read_to_string(&token_path)
        && token.len() == 64
        && token.bytes().all(|byte| byte.is_ascii_hexdigit())
    {
        return Ok(token);
    }
    let token = system::random_hex(32);
    fs::write(&token_path, &token).map_err(|error| format!("No se pudo guardar el token: {error}"))?;
    Ok(token)
}
