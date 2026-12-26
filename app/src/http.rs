//! Servidor HTTP minimo: una peticion por conexion y nada que la extension no use.

use std::fs::File;
use std::io::{self, BufRead, BufReader, ErrorKind, Read, Write};
use std::net::{Shutdown, TcpStream};
use std::time::Duration;

const MAX_HEAD_BYTES: u64 = 16 * 1024;
const MAX_BODY_BYTES: usize = 8 * 1024;
const REQUEST_TIMEOUT: Duration = Duration::from_secs(10);
/// Amplio, porque el navegador deja de leer mientras la descarga esta en pausa.
const TRANSFER_TIMEOUT: Duration = Duration::from_secs(30 * 60);

pub struct Request {
    pub method: String,
    pub path: String,
    pub query: String,
    headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

impl Request {
    pub fn header(&self, name: &str) -> Option<&str> {
        self.headers.iter().find(|(key, _)| key == name).map(|(_, value)| value.as_str())
    }

    /// Lee una peticion, o None si no es HTTP valido o supera los limites.
    pub fn read(source: impl Read) -> Option<Self> {
        let mut reader = BufReader::new(source);
        let mut head = (&mut reader).take(MAX_HEAD_BYTES);
        let mut line = String::new();
        head.read_line(&mut line).ok()?;
        let mut parts = line.split_ascii_whitespace();
        let (method, target) = (parts.next()?.to_string(), parts.next()?);
        if !parts.next()?.starts_with("HTTP/1.") {
            return None;
        }
        let (path, query) = target.split_once('?').unwrap_or((target, ""));
        let (path, query) = (path.to_string(), query.to_string());

        let mut headers = Vec::new();
        loop {
            let mut line = String::new();
            head.read_line(&mut line).ok()?;
            // Sin salto de linea se ha cortado la conexion o se ha llegado al limite.
            let line = line.strip_suffix('\n')?.trim_end();
            if line.is_empty() {
                break;
            }
            let (name, value) = line.split_once(':')?;
            headers.push((name.to_ascii_lowercase(), value.trim().to_string()));
        }

        let mut request = Self { method, path, query, headers, body: Vec::new() };
        let body_bytes = request.header("content-length").map_or(Some(0), |value| value.parse::<usize>().ok())?;
        if body_bytes > MAX_BODY_BYTES || request.header("transfer-encoding").is_some() {
            return None;
        }
        request.body = vec![0; body_bytes];
        reader.read_exact(&mut request.body).ok()?;
        Some(request)
    }
}

pub fn prepare(stream: &TcpStream) -> io::Result<()> {
    stream.set_read_timeout(Some(REQUEST_TIMEOUT))?;
    stream.set_write_timeout(Some(REQUEST_TIMEOUT))
}

pub fn send_json(stream: &mut TcpStream, status: u16, body: &str) -> io::Result<()> {
    let reason = if status < 400 { "OK" } else { "Error" };
    write!(
        stream,
        "HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\
         Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n{body}",
        body.len()
    )
}

/// Envia un archivo. Solo termina bien si el navegador lo ha recibido entero.
pub fn send_file(stream: &mut TcpStream, file: &mut File, content_disposition: &str) -> io::Result<()> {
    let total_bytes = file.metadata()?.len();
    stream.set_write_timeout(Some(TRANSFER_TIMEOUT))?;
    write!(
        stream,
        "HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\nContent-Length: {total_bytes}\r\n\
         Content-Disposition: {content_disposition}\r\nCache-Control: no-store\r\n\
         X-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n"
    )?;
    let mut buffer = vec![0; 256 * 1024];
    let mut sent_bytes = 0;
    loop {
        let read_bytes = file.read(&mut buffer)?;
        if read_bytes == 0 {
            break;
        }
        stream.write_all(&buffer[..read_bytes])?;
        sent_bytes += read_bytes as u64;
    }
    if sent_bytes != total_bytes {
        return Err(ErrorKind::UnexpectedEof.into());
    }
    // Lo ultimo puede seguir en la memoria de Windows: se espera a que el navegador cierre. Si
    // cancelo, aqui llega un error en vez de un cierre limpio.
    stream.shutdown(Shutdown::Write)?;
    match stream.read(&mut buffer) {
        Ok(_) => Ok(()),
        Err(error) if matches!(error.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut) => Ok(()),
        Err(error) => Err(error),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_a_request() {
        let raw = b"POST /api/downloads?a=1 HTTP/1.1\r\nHost: 127.0.0.1:5091\r\nContent-Length: 2\r\n\r\n{}";
        let request = Request::read(&raw[..]).unwrap();
        assert_eq!((request.method.as_str(), request.path.as_str()), ("POST", "/api/downloads"));
        assert_eq!((request.query.as_str(), request.body.as_slice()), ("a=1", &b"{}"[..]));
        assert_eq!(request.header("host"), Some("127.0.0.1:5091"));
    }

    #[test]
    fn rejects_invalid_requests() {
        let long_header = format!("GET / HTTP/1.1\r\nX: {}\r\n\r\n", "a".repeat(20_000));
        for raw in [
            "",
            "hola\r\n\r\n",
            "GET / HTTP/1.1\r\nHost: a",
            "GET / HTTP/1.1\r\nContent-Length: 9000000\r\n\r\n",
            "GET / HTTP/1.1\r\nContent-Length: 5\r\n\r\nab",
            "GET / HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n",
            &long_header,
        ] {
            assert!(Request::read(raw.as_bytes()).is_none(), "{raw:.40}");
        }
    }
}
