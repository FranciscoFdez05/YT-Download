//! Rutas de la API. Las de descargas son las mismas que las del servidor de Docker.

use std::fs::File;
use std::net::{TcpListener, TcpStream};
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread;

use serde_json::{Value, json};

use crate::http::{self, Request};
use crate::jobs::JobManager;
use crate::{PORT, VERSION, autostart, system, video};

/// Es fijo: sale de la clave publica de manifest.json.
const EXTENSION_ORIGIN: &str = "chrome-extension://gpeidapjlomcejcdanfeghhkgcanmnhl";
const MAX_CONNECTIONS: usize = 32;

static OPEN_CONNECTIONS: AtomicUsize = AtomicUsize::new(0);

type Reply = Result<Value, (u16, &'static str)>;

pub fn serve(listener: TcpListener, manager: Arc<JobManager>, token: String) {
    let token: Arc<str> = token.into();
    for stream in listener.incoming().flatten() {
        if OPEN_CONNECTIONS.fetch_add(1, Ordering::Relaxed) >= MAX_CONNECTIONS {
            OPEN_CONNECTIONS.fetch_sub(1, Ordering::Relaxed);
            continue;
        }
        let (manager, token) = (Arc::clone(&manager), Arc::clone(&token));
        thread::spawn(move || {
            handle(stream, &manager, &token);
            OPEN_CONNECTIONS.fetch_sub(1, Ordering::Relaxed);
        });
    }
}

fn handle(mut stream: TcpStream, manager: &JobManager, token: &str) {
    if http::prepare(&stream).is_err() {
        return;
    }
    let Some(request) = Request::read(&stream) else {
        let _ = http::send_json(&mut stream, 400, r#"{"error":"Petición no válida."}"#);
        return;
    };
    let segments: Vec<&str> = request.path.trim_start_matches('/').split('/').collect();
    let reply = if !is_local_host(&request) {
        Err((403, "Dirección no permitida."))
    } else if let ("GET", ["api", "downloads", job_id, "file"]) = (request.method.as_str(), segments.as_slice()) {
        // Sin token: chrome.downloads no envia la cabecera. El permiso es el ticket.
        match send_download(&mut stream, manager, job_id, &request) {
            Ok(()) => return,
            Err(error) => Err(error),
        }
    } else {
        route(&request, &segments, manager, token)
    };
    let (status, body) = match reply {
        Ok(body) => (200, body),
        Err((status, message)) => (status, json!({ "error": message })),
    };
    let _ = http::send_json(&mut stream, status, &body.to_string());
}

/// Una web podria hacer que su dominio apunte a 127.0.0.1 para hablar con la app como si fuera
/// suya. El navegador delata el dominio en esta cabecera.
fn is_local_host(request: &Request) -> bool {
    request.header("host") == Some(&format!("127.0.0.1:{PORT}"))
}

/// Compara sin que el tiempo revele cuantos caracteres coinciden.
fn is_authorized(request: &Request, token: &str) -> bool {
    let Some(received) = request.header("authorization").and_then(|value| value.strip_prefix("Bearer ")) else {
        return false;
    };
    received.len() == token.len()
        && received.bytes().zip(token.bytes()).fold(0, |difference, (left, right)| difference | (left ^ right)) == 0
}

fn route(request: &Request, segments: &[&str], manager: &JobManager, token: &str) -> Reply {
    let method = request.method.as_str();
    match (method, segments) {
        ("GET", ["api", "health"]) => return Ok(json!({ "ok": true })),
        // Entrega el token solo a la extension: ninguna web puede falsificar Origin.
        ("POST", ["api", "pair"]) => {
            return if request.header("origin") == Some(EXTENSION_ORIGIN) {
                Ok(json!({ "token": token }))
            } else {
                Err((403, "Solo la extensión puede conectarse."))
            };
        }
        _ if !is_authorized(request, token) => return Err((401, "Token incorrecto o ausente.")),
        _ => {}
    }

    match (method, segments) {
        ("GET", ["api", "status"]) => Ok(describe_status(manager)),
        ("PUT", ["api", "autostart"]) => {
            let is_enabled =
                read_body(request).and_then(|body| body["isEnabled"].as_bool()).ok_or((422, "Petición no válida."))?;
            autostart::set_enabled(is_enabled).map_err(|error| {
                system::log(&format!("Inicio con Windows: {error}"));
                (500, "Windows no ha permitido cambiar el inicio automático.")
            })?;
            Ok(json!({ "isAutostartEnabled": autostart::is_enabled() }))
        }
        ("POST", ["api", "downloads"]) => {
            let body = read_body(request).ok_or((422, "Petición no válida."))?;
            let video_id = body["url"]
                .as_str()
                .and_then(video::parse_video_id)
                .ok_or((400, "URL no válida: solo se admiten videos de YouTube."))?;
            let quality =
                video::find_quality(body["quality"].as_str().unwrap_or("best")).ok_or((422, "Calidad no válida."))?;
            let job_id = manager
                .enqueue(video_id, quality)
                .ok_or((429, "La cola de descargas está llena. Espera a que termine alguna."))?;
            Ok(json!({ "jobId": job_id }))
        }
        ("GET", ["api", "downloads", job_id]) => {
            manager.snapshot(job_id).ok_or((404, "La descarga no existe o ha caducado."))
        }
        ("DELETE", ["api", "downloads", job_id]) => {
            manager.cancel(job_id);
            Ok(json!({ "ok": true }))
        }
        _ => Err((404, "Ruta no encontrada.")),
    }
}

fn read_body(request: &Request) -> Option<Value> {
    serde_json::from_slice(&request.body).ok()
}

fn describe_status(manager: &JobManager) -> Value {
    let components = manager.components();
    json!({
        "version": VERSION,
        "ytDlpVersion": components.yt_dlp_version,
        "componentsError": components.error,
        "freeBytes": system::free_bytes(&manager.base_dir).unwrap_or(0),
        "isAutostartEnabled": autostart::is_enabled(),
    })
}

/// Envia el archivo y lo borra si llega entero. Un error devuelto es previo al envio.
fn send_download(
    stream: &mut TcpStream,
    manager: &JobManager,
    job_id: &str,
    request: &Request,
) -> Result<(), (u16, &'static str)> {
    let ticket = request.query.strip_prefix("ticket=").unwrap_or("");
    let (path, file_name) = manager
        .begin_transfer(job_id, ticket)
        .ok_or((403, "El enlace de descarga no es válido, ya se usó o ha caducado."))?;
    let Ok(mut file) = File::open(path) else {
        manager.finish_transfer(job_id, false);
        return Err((404, "La descarga no existe o ha caducado."));
    };
    let result = http::send_file(stream, &mut file, &video::build_content_disposition(&file_name));
    // Windows no borra un archivo abierto.
    drop(file);
    if let Err(error) = &result {
        system::log(&format!("Entrega interrumpida: {error}"));
    }
    manager.finish_transfer(job_id, result.is_ok());
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const TOKEN: &str = "0123456789abcdef";

    fn call(raw: &str) -> Result<Value, u16> {
        let request = Request::read(raw.as_bytes()).unwrap();
        let segments: Vec<&str> = request.path.trim_start_matches('/').split('/').collect();
        let manager = JobManager::new(std::env::temp_dir().join("yt-download-test"));
        route(&request, &segments, &manager, TOKEN).map_err(|(status, _)| status)
    }

    #[test]
    fn requires_the_token() {
        for header in ["", "Authorization: Bearer no\r\n", "Authorization: Bearer 0123456789abcdeX\r\n"] {
            assert_eq!(call(&format!("GET /api/downloads/x HTTP/1.1\r\n{header}\r\n")), Err(401));
        }
        assert_eq!(call(&format!("GET /api/downloads/x HTTP/1.1\r\nAuthorization: Bearer {TOKEN}\r\n\r\n")), Err(404));
    }

    #[test]
    fn pairs_only_with_the_extension() {
        assert_eq!(call("POST /api/pair HTTP/1.1\r\n\r\n"), Err(403));
        assert_eq!(call("POST /api/pair HTTP/1.1\r\nOrigin: https://www.youtube.com\r\n\r\n"), Err(403));
        let reply = call(&format!("POST /api/pair HTTP/1.1\r\nOrigin: {EXTENSION_ORIGIN}\r\n\r\n")).unwrap();
        assert_eq!(reply["token"], TOKEN);
    }

    #[test]
    fn rejects_other_hosts() {
        let request = |host: &str| Request::read(format!("GET / HTTP/1.1\r\nHost: {host}\r\n\r\n").as_bytes()).unwrap();
        assert!(is_local_host(&request("127.0.0.1:5091")));
        assert!(!is_local_host(&request("evil.com:5091")));
    }

    #[test]
    fn validates_new_downloads() {
        let create = |body: &str| {
            call(&format!(
                "POST /api/downloads HTTP/1.1\r\nAuthorization: Bearer {TOKEN}\r\nContent-Length: {}\r\n\r\n{body}",
                body.len()
            ))
        };
        assert_eq!(create("no"), Err(422));
        assert_eq!(create(r#"{"url":"https://example.com/"}"#), Err(400));
        assert_eq!(create(r#"{"url":"https://www.youtube.com/watch?v=jNQXAC9IVRw","quality":"8k"}"#), Err(422));
        assert!(create(r#"{"url":"https://www.youtube.com/watch?v=jNQXAC9IVRw","quality":"720"}"#).is_ok());
    }
}
