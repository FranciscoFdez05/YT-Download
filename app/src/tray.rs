//! Icono junto al reloj, con su menu. Al pulsarlo se abre la configuracion.

use std::ffi::c_void;
use std::mem;
use std::ptr::{null, null_mut};
use std::sync::atomic::{AtomicPtr, Ordering};
use std::sync::{Arc, OnceLock};
use std::{fs, process::Command};

use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, POINT, WPARAM};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::Shell::{
    NIF_ICON, NIF_MESSAGE, NIF_TIP, NIM_ADD, NIM_DELETE, NOTIFYICONDATAW, Shell_NotifyIconW,
};
use windows_sys::Win32::UI::WindowsAndMessaging::*;

use crate::jobs::JobManager;
use crate::system::{self, to_wide};
use crate::{VERSION, autostart, settings};

const CLASS_NAME: &str = "YtDownloadAppWindow";
const TRAY_MESSAGE: u32 = WM_APP + 1;
/// La envia otra copia de la app al abrirse, antes de cerrarse.
const OPEN_SETTINGS_MESSAGE: u32 = WM_APP + 2;
const AUTOSTART_ITEM: usize = 1;
const NOTICES_ITEM: usize = 2;
const QUIT_ITEM: usize = 3;
const SETTINGS_ITEM: usize = 4;
/// Dentro del ejecutable, porque el portable es un unico archivo.
const NOTICES: &str = include_str!("../THIRD-PARTY-NOTICES.txt");

struct TrayState {
    manager: Arc<JobManager>,
    /// Windows lo envia cuando el Explorador se reinicia y pierde los iconos.
    taskbar_created: u32,
}

static STATE: OnceLock<TrayState> = OnceLock::new();
static WINDOW: AtomicPtr<c_void> = AtomicPtr::new(null_mut());

pub fn manager() -> Option<&'static JobManager> {
    STATE.get().map(|state| &*state.manager)
}

/// Quita el icono y cierra la app.
pub fn quit() {
    unsafe { DestroyWindow(WINDOW.load(Ordering::Relaxed)) };
}

/// Si la app ya esta abierta, hace que muestre su configuracion y devuelve true.
pub fn notify_running(is_window_wanted: bool) -> bool {
    unsafe {
        let window = FindWindowW(to_wide(CLASS_NAME).as_ptr(), null());
        if window.is_null() || !is_window_wanted {
            return !window.is_null();
        }
        // Windows solo deja ponerse delante al programa que el usuario acaba de abrir, que es este.
        let mut process_id = 0;
        GetWindowThreadProcessId(window, &mut process_id);
        AllowSetForegroundWindow(process_id);
        PostMessageW(window, OPEN_SETTINGS_MESSAGE, 0, 0) != 0
    }
}

/// Muestra el icono y atiende al usuario hasta que elige salir.
pub fn run(manager: Arc<JobManager>, is_window_wanted: bool) -> Result<(), String> {
    unsafe {
        let taskbar_created = RegisterWindowMessageW(to_wide("TaskbarCreated").as_ptr());
        let _ = STATE.set(TrayState { manager, taskbar_created });
        let class_name = to_wide(CLASS_NAME);
        let mut window_class: WNDCLASSW = mem::zeroed();
        window_class.lpfnWndProc = Some(handle_message);
        window_class.hInstance = GetModuleHandleW(null());
        window_class.lpszClassName = class_name.as_ptr();
        RegisterClassW(&window_class);
        // Nunca se muestra, pero no puede ser solo de mensajes: esas no reciben TaskbarCreated.
        let window = CreateWindowExW(
            0,
            class_name.as_ptr(),
            to_wide("YT-Download").as_ptr(),
            0,
            0,
            0,
            0,
            0,
            null_mut(),
            null_mut(),
            window_class.hInstance,
            null(),
        );
        if window.is_null() {
            return Err("No se pudo crear el icono de YT-Download.".to_string());
        }
        add_icon(window);
        WINDOW.store(window, Ordering::Relaxed);
        if is_window_wanted {
            settings::open();
        }

        let mut message: MSG = mem::zeroed();
        while GetMessageW(&mut message, null_mut(), 0, 0) > 0 {
            if !settings::handle_keyboard(&message) {
                TranslateMessage(&message);
                DispatchMessageW(&message);
            }
        }
    }
    Ok(())
}

fn create_icon_data(window: HWND) -> NOTIFYICONDATAW {
    let mut data: NOTIFYICONDATAW = unsafe { mem::zeroed() };
    data.cbSize = mem::size_of::<NOTIFYICONDATAW>() as u32;
    data.hWnd = window;
    data.uID = 1;
    data
}

/// Texto para un campo de tamaño fijo, siempre terminado en cero.
fn to_fixed<const LENGTH: usize>(text: &str) -> [u16; LENGTH] {
    let mut field = [0; LENGTH];
    for (slot, unit) in field[..LENGTH - 1].iter_mut().zip(text.encode_utf16()) {
        *slot = unit;
    }
    field
}

fn add_icon(window: HWND) {
    let mut data = create_icon_data(window);
    data.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
    data.uCallbackMessage = TRAY_MESSAGE;
    data.szTip = to_fixed("YT-Download");
    unsafe {
        // El icono es el recurso 1, que incrusta build.rs.
        data.hIcon = LoadIconW(GetModuleHandleW(null()), std::ptr::without_provenance(1));
        Shell_NotifyIconW(NIM_ADD, &data);
    }
}

pub fn show_notices() {
    let Some(manager) = manager() else { return };
    let notices_path = manager.base_dir.join("THIRD-PARTY-NOTICES.txt");
    let result =
        fs::write(&notices_path, NOTICES).and_then(|()| Command::new("notepad.exe").arg(&notices_path).spawn());
    if let Err(error) = result {
        system::show_error(&format!("No se pudieron mostrar los avisos de licencia: {error}"));
    }
}

pub fn toggle_autostart() {
    if let Err(error) = autostart::set_enabled(!autostart::is_enabled()) {
        system::show_error(&format!("No se pudo cambiar el inicio con Windows: {error}"));
    }
}

fn show_menu(window: HWND, manager: &JobManager) {
    let components = manager.components();
    let status = match (&components.yt_dlp_version, &components.error) {
        (Some(_), _) => "en marcha",
        (None, Some(_)) => "sin componentes, revisa tu conexión",
        (None, None) => "preparándose...",
    };
    let selected_item = unsafe {
        let menu = CreatePopupMenu();
        AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, to_wide(format!("YT-Download {VERSION}: {status}")).as_ptr());
        AppendMenuW(menu, MF_SEPARATOR, 0, null());
        AppendMenuW(menu, MF_STRING, SETTINGS_ITEM, to_wide("Configuración").as_ptr());
        // En negrita: es lo que hace pulsar el icono.
        SetMenuDefaultItem(menu, SETTINGS_ITEM as u32, 0);
        let check_flag = if autostart::is_enabled() { MF_CHECKED } else { MF_UNCHECKED };
        AppendMenuW(menu, MF_STRING | check_flag, AUTOSTART_ITEM, to_wide("Iniciar con Windows").as_ptr());
        AppendMenuW(menu, MF_STRING, NOTICES_ITEM, to_wide("Avisos de licencia").as_ptr());
        AppendMenuW(menu, MF_STRING, QUIT_ITEM, to_wide("Salir").as_ptr());
        let mut cursor: POINT = mem::zeroed();
        GetCursorPos(&mut cursor);
        // Sin esto, el menu no se cierra al pulsar fuera de el.
        SetForegroundWindow(window);
        let selected_item = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_NONOTIFY, cursor.x, cursor.y, 0, window, null());
        DestroyMenu(menu);
        selected_item as usize
    };
    match selected_item {
        SETTINGS_ITEM => settings::open(),
        AUTOSTART_ITEM => toggle_autostart(),
        NOTICES_ITEM => show_notices(),
        QUIT_ITEM => quit(),
        _ => {}
    }
}

unsafe extern "system" fn handle_message(window: HWND, message: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    let Some(state) = STATE.get() else {
        return unsafe { DefWindowProcW(window, message, wparam, lparam) };
    };
    match message {
        TRAY_MESSAGE if lparam as u32 == WM_LBUTTONUP => settings::open(),
        TRAY_MESSAGE if lparam as u32 == WM_RBUTTONUP => show_menu(window, &state.manager),
        OPEN_SETTINGS_MESSAGE => settings::open(),
        WM_DESTROY => unsafe {
            Shell_NotifyIconW(NIM_DELETE, &create_icon_data(window));
            PostQuitMessage(0);
        },
        _ if message == state.taskbar_created => add_icon(window),
        // WM_CLOSE tambien acaba aqui, y destruye la ventana.
        _ => return unsafe { DefWindowProcW(window, message, wparam, lparam) },
    }
    0
}
