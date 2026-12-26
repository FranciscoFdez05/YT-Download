//! Ventana de configuracion. Cerrarla no cierra la app, que sigue junto al reloj.

use std::ffi::c_void;
use std::mem;
use std::ptr::{null, null_mut, without_provenance_mut};
use std::sync::atomic::{AtomicPtr, Ordering};

use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, RECT, WPARAM};
use windows_sys::Win32::Graphics::Gdi::{COLOR_BTNFACE, CreateFontIndirectW, DeleteObject};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::Controls::{
    BST_CHECKED, BST_UNCHECKED, ICC_STANDARD_CLASSES, INITCOMMONCONTROLSEX, InitCommonControlsEx,
};
use windows_sys::Win32::UI::HiDpi::{AdjustWindowRectExForDpi, GetDpiForWindow, SystemParametersInfoForDpi};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::SetFocus;
use windows_sys::Win32::UI::WindowsAndMessaging::*;

use crate::jobs::JobManager;
use crate::system::{self, to_wide};
use crate::{VERSION, autostart, tray};

const CLASS_NAME: &str = "YtDownloadSettingsWindow";
const STYLE: WINDOW_STYLE = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
/// Tamaño interior, como el resto de medidas, en pixeles a escala 100 %.
const CLIENT_SIZE: (i32, i32) = (440, 246);
const REFRESH_TIMER: usize = 1;
const REFRESH_MILLISECONDS: u32 = 1000;
const BYTES_PER_GIGABYTE: f64 = 1024.0 * 1024.0 * 1024.0;

const STATUS_TEXT: i32 = 100;
const VERSIONS_TEXT: i32 = 101;
const SPACE_TEXT: i32 = 102;
const AUTOSTART_CHECK: i32 = 103;
const HINT_TEXT: i32 = 104;
const NOTICES_BUTTON: i32 = 105;
const QUIT_BUTTON: i32 = 106;
/// El identificador que IsDialogMessageW envia al pulsar Escape.
const CLOSE_BUTTON: i32 = IDCANCEL;

const HINT: &str = "Para usar la app, pulsa Conectar con la app en las opciones de la extensión. \
    La calidad de los videos también se elige allí.\n\
    Al cerrar esta ventana, la app sigue en marcha junto al reloj.";

struct Control {
    id: i32,
    class: &'static str,
    text: &'static str,
    style: u32,
    /// Izquierda, arriba, ancho y alto.
    area: [i32; 4],
}

const fn text(id: i32, text: &'static str, area: [i32; 4]) -> Control {
    // SS_NOPREFIX (0x80): un & en un mensaje se muestra tal cual.
    Control { id, class: "STATIC", text, style: 0x80, area }
}

const fn button(id: i32, text: &'static str, kind: i32, area: [i32; 4]) -> Control {
    Control { id, class: "BUTTON", text, style: WS_TABSTOP | kind as u32, area }
}

const CONTROLS: [Control; 8] = [
    text(STATUS_TEXT, "", [16, 16, 408, 36]),
    text(VERSIONS_TEXT, "", [16, 54, 408, 18]),
    text(SPACE_TEXT, "", [16, 74, 408, 18]),
    button(AUTOSTART_CHECK, "Iniciar con Windows", BS_CHECKBOX, [16, 104, 408, 22]),
    text(HINT_TEXT, HINT, [16, 136, 408, 54]),
    button(NOTICES_BUTTON, "Avisos de licencia", BS_PUSHBUTTON, [16, 202, 136, 28]),
    button(QUIT_BUTTON, "Salir de la app", BS_PUSHBUTTON, [196, 202, 120, 28]),
    button(CLOSE_BUTTON, "Cerrar", BS_DEFPUSHBUTTON, [324, 202, 100, 28]),
];

/// Nula mientras la ventana no esta abierta.
static WINDOW: AtomicPtr<c_void> = AtomicPtr::new(null_mut());
static FONT: AtomicPtr<c_void> = AtomicPtr::new(null_mut());

/// Abre la ventana, o trae al frente la que ya hay.
pub fn open() {
    unsafe {
        let mut window = WINDOW.load(Ordering::Relaxed);
        if window.is_null() {
            window = create();
            if window.is_null() {
                system::show_error("No se pudo abrir la configuración de YT-Download.");
                return;
            }
        }
        ShowWindow(window, if IsIconic(window) != 0 { SW_RESTORE } else { SW_SHOWNORMAL });
        SetForegroundWindow(window);
    }
}

/// Atiende el teclado de la ventana: tabulador, espacio y Escape.
pub fn handle_keyboard(message: &MSG) -> bool {
    let window = WINDOW.load(Ordering::Relaxed);
    !window.is_null() && unsafe { IsDialogMessageW(window, message) != 0 }
}

unsafe fn create() -> HWND {
    unsafe {
        // Sin cargar esta libreria, el manifiesto no basta para tener los controles actuales.
        InitCommonControlsEx(&INITCOMMONCONTROLSEX {
            dwSize: mem::size_of::<INITCOMMONCONTROLSEX>() as u32,
            dwICC: ICC_STANDARD_CLASSES,
        });
        let instance = GetModuleHandleW(null());
        let class_name = to_wide(CLASS_NAME);
        let mut window_class: WNDCLASSW = mem::zeroed();
        window_class.lpfnWndProc = Some(handle_message);
        window_class.hInstance = instance;
        window_class.lpszClassName = class_name.as_ptr();
        window_class.hIcon = LoadIconW(instance, std::ptr::without_provenance(1));
        window_class.hCursor = LoadCursorW(null_mut(), IDC_ARROW);
        window_class.hbrBackground = without_provenance_mut(COLOR_BTNFACE as usize + 1);
        // La segunda vez falla porque ya existe, y es lo esperado.
        RegisterClassW(&window_class);
        let window = CreateWindowExW(
            WS_EX_CONTROLPARENT,
            class_name.as_ptr(),
            to_wide("Configuración de YT-Download").as_ptr(),
            STYLE,
            CW_USEDEFAULT,
            CW_USEDEFAULT,
            CLIENT_SIZE.0,
            CLIENT_SIZE.1,
            null_mut(),
            null_mut(),
            instance,
            null(),
        );
        if window.is_null() {
            return window;
        }
        WINDOW.store(window, Ordering::Relaxed);
        for control in &CONTROLS {
            CreateWindowExW(
                0,
                to_wide(control.class).as_ptr(),
                to_wide(control.text).as_ptr(),
                WS_CHILD | WS_VISIBLE | control.style,
                0,
                0,
                0,
                0,
                window,
                without_provenance_mut(control.id as usize),
                instance,
                null(),
            );
        }
        // La escala depende del monitor en que Windows la ha colocado.
        let dpi = GetDpiForWindow(window);
        let mut frame = RECT { left: 0, top: 0, right: scale(CLIENT_SIZE.0, dpi), bottom: scale(CLIENT_SIZE.1, dpi) };
        AdjustWindowRectExForDpi(&mut frame, STYLE, 0, WS_EX_CONTROLPARENT, dpi);
        let (width, height) = (frame.right - frame.left, frame.bottom - frame.top);
        SetWindowPos(window, null_mut(), 0, 0, width, height, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE);
        arrange(window, dpi);
        refresh(window);
        SetTimer(window, REFRESH_TIMER, REFRESH_MILLISECONDS, None);
        window
    }
}

fn scale(length: i32, dpi: u32) -> i32 {
    length * dpi as i32 / 96
}

/// Coloca los controles y les pone la fuente del sistema, a la escala del monitor.
unsafe fn arrange(window: HWND, dpi: u32) {
    unsafe {
        let mut metrics: NONCLIENTMETRICSW = mem::zeroed();
        metrics.cbSize = mem::size_of::<NONCLIENTMETRICSW>() as u32;
        SystemParametersInfoForDpi(SPI_GETNONCLIENTMETRICS, metrics.cbSize, (&raw mut metrics).cast(), 0, dpi);
        let font = CreateFontIndirectW(&metrics.lfMessageFont);
        for Control { id, area, .. } in &CONTROLS {
            let control = GetDlgItem(window, *id);
            let [left, top, width, height] = area.map(|length| scale(length, dpi));
            SendMessageW(control, WM_SETFONT, font as usize, 0);
            MoveWindow(control, left, top, width, height, 1);
        }
        let previous_font = FONT.swap(font, Ordering::Relaxed);
        if !previous_font.is_null() {
            DeleteObject(previous_font);
        }
    }
}

fn describe(manager: &JobManager) -> [(i32, String); 3] {
    let components = manager.components();
    let status = match (&components.yt_dlp_version, &components.error) {
        (Some(_), None) => "En marcha.".to_string(),
        (Some(_), Some(error)) => format!("En marcha, pero sin poder actualizarse. {error}"),
        (None, Some(error)) => error.clone(),
        (None, None) => "Preparándose. La primera vez descarga unos 55 MB...".to_string(),
    };
    let yt_dlp_version = components.yt_dlp_version.as_deref().unwrap_or("sin instalar");
    let free_space = system::free_bytes(&manager.base_dir).map_or("desconocido".to_string(), |bytes| {
        format!("{:.1} GB", bytes as f64 / BYTES_PER_GIGABYTE).replace('.', ",")
    });
    [
        (STATUS_TEXT, status),
        (VERSIONS_TEXT, format!("Versión {VERSION}, yt-dlp {yt_dlp_version}")),
        (SPACE_TEXT, format!("Espacio libre en el disco: {free_space}")),
    ]
}

/// Pone al dia lo que puede cambiar con la ventana abierta, tambien desde la extension o el menu.
unsafe fn refresh(window: HWND) {
    let Some(manager) = tray::manager() else { return };
    unsafe {
        for (id, text) in describe(manager) {
            let control = GetDlgItem(window, id);
            let text = to_wide(text);
            let mut current = [0u16; 512];
            let length = GetWindowTextW(control, current.as_mut_ptr(), current.len() as i32) as usize;
            // Reescribir el mismo texto haria que parpadease.
            if current[..length] != text[..text.len() - 1] {
                SetWindowTextW(control, text.as_ptr());
            }
        }
        let check = if autostart::is_enabled() { BST_CHECKED } else { BST_UNCHECKED };
        SendMessageW(GetDlgItem(window, AUTOSTART_CHECK), BM_SETCHECK, check as usize, 0);
    }
}

unsafe extern "system" fn handle_message(window: HWND, message: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    unsafe {
        match message {
            WM_COMMAND => match (wparam & 0xFFFF) as i32 {
                AUTOSTART_CHECK => {
                    tray::toggle_autostart();
                    refresh(window);
                }
                NOTICES_BUTTON => tray::show_notices(),
                QUIT_BUTTON => tray::quit(),
                CLOSE_BUTTON => {
                    DestroyWindow(window);
                }
                _ => {}
            },
            WM_TIMER => refresh(window),
            // Al volver a la ventana, Windows da el foco a ella y no a sus controles.
            WM_SETFOCUS => {
                SetFocus(GetDlgItem(window, AUTOSTART_CHECK));
            }
            WM_DPICHANGED => {
                let area = &*(lparam as *const RECT);
                let (width, height) = (area.right - area.left, area.bottom - area.top);
                SetWindowPos(window, null_mut(), area.left, area.top, width, height, SWP_NOZORDER | SWP_NOACTIVATE);
                arrange(window, (wparam & 0xFFFF) as u32);
            }
            WM_DESTROY => {
                WINDOW.store(null_mut(), Ordering::Relaxed);
            }
            // Ya sin controles que la usen.
            WM_NCDESTROY => {
                DeleteObject(FONT.swap(null_mut(), Ordering::Relaxed));
                return DefWindowProcW(window, message, wparam, lparam);
            }
            _ => return DefWindowProcW(window, message, wparam, lparam),
        }
    }
    0
}
