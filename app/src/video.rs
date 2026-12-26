//! Validacion de lo que se pide y nombre del archivo que se entrega.

const MAX_TITLE_BYTES: usize = 150;

pub const QUALITIES: [(&str, &str); 5] = [
    ("best", "bestvideo*+bestaudio/best"),
    ("1080", "bestvideo*[height<=1080]+bestaudio/best[height<=1080]"),
    ("720", "bestvideo*[height<=720]+bestaudio/best[height<=720]"),
    ("480", "bestvideo*[height<=480]+bestaudio/best[height<=480]"),
    ("audio", "bestaudio[ext=m4a]/bestaudio/best"),
];

pub fn find_quality(name: &str) -> Option<&'static str> {
    QUALITIES.iter().map(|(quality, _)| *quality).find(|quality| *quality == name)
}

pub fn quality_format(quality: &str) -> &'static str {
    QUALITIES.iter().find(|(name, _)| *name == quality).map_or(QUALITIES[0].1, |(_, format)| format)
}

/// Extrae el ID de la unica forma de URL que envia la extension. A yt-dlp le llega una URL
/// reconstruida a partir de el, nunca el texto recibido.
pub fn parse_video_id(url: &str) -> Option<&str> {
    let video_id = url.strip_prefix("https://www.youtube.com/watch?v=")?;
    let is_valid = video_id.len() == 11
        && video_id.bytes().all(|byte| byte.is_ascii_alphanumeric() || byte == b'-' || byte == b'_');
    is_valid.then_some(video_id)
}

/// Nombre valido en Windows a partir del titulo.
pub fn build_file_name(title: &str, video_id: &str, extension: &str) -> String {
    let mut clean_title = String::new();
    for character in title.chars() {
        let safe_character = match character {
            '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*' => '_',
            _ if character.is_control() => ' ',
            _ => character,
        };
        if clean_title.len() + safe_character.len_utf8() > MAX_TITLE_BYTES {
            break;
        }
        clean_title.push(safe_character);
    }
    format!("{} [{video_id}].{extension}", clean_title.trim()).trim_start().to_string()
}

/// Cabecera con un nombre ASCII de respaldo y el real codificado segun RFC 5987.
pub fn build_content_disposition(file_name: &str) -> String {
    let ascii_name: String =
        file_name.chars().map(|character| if character.is_ascii() { character } else { '_' }).collect();
    let mut encoded_name = String::new();
    for byte in file_name.bytes() {
        if byte.is_ascii_alphanumeric() || b"-._~".contains(&byte) {
            encoded_name.push(byte as char);
        } else {
            encoded_name.push_str(&format!("%{byte:02X}"));
        }
    }
    format!("attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded_name}")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_only_canonical_urls() {
        assert_eq!(parse_video_id("https://www.youtube.com/watch?v=jNQXAC9IVRw"), Some("jNQXAC9IVRw"));
        for url in [
            "https://www.youtube.com/watch?v=jNQXAC9IVRw&list=x",
            "https://www.youtube.com/watch?v=jNQXAC9IVR",
            "https://www.youtube.com/watch?v=jNQXAC9IV\nw",
            "https://www.youtube.com.evil.com/watch?v=jNQXAC9IVRw",
            "http://www.youtube.com/watch?v=jNQXAC9IVRw",
            "--exec=calc",
        ] {
            assert_eq!(parse_video_id(url), None, "{url}");
        }
    }

    #[test]
    fn file_names_are_valid_in_windows() {
        assert_eq!(build_file_name("¿Qué? A/B: \"C\"\r\n", "id", "mp4"), "¿Qué_ A_B_ _C_ [id].mp4");
        assert_eq!(build_file_name("", "id", "mp4"), "[id].mp4");
        // No parte un caracter de varios bytes por la mitad.
        assert_eq!(build_file_name(&"ñ".repeat(200), "id", "m4a"), format!("{} [id].m4a", "ñ".repeat(75)));
    }

    #[test]
    fn content_disposition_cannot_be_broken() {
        let header = build_content_disposition(&build_file_name("Año \"x\"\r\nX: 1", "id", "mp4"));
        assert!(!header.contains(['\r', '\n']));
        assert!(header.ends_with("filename*=UTF-8''A%C3%B1o%20_x_%20%20X_%201%20%5Bid%5D.mp4"), "{header}");
    }

    #[test]
    fn unknown_quality_is_rejected() {
        assert_eq!(find_quality("720"), Some("720"));
        assert_eq!(find_quality("4320"), None);
    }
}
