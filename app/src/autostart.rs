//! Inicio con Windows, en el registro del usuario. No necesita permisos de administrador.

use std::path::Path;
use std::ptr::null_mut;
use std::{env, io};

use windows_sys::Win32::Foundation::{ERROR_FILE_NOT_FOUND, ERROR_SUCCESS};
use windows_sys::Win32::System::Registry::{
    HKEY_CURRENT_USER, REG_SZ, RRF_RT_REG_BINARY, RRF_RT_REG_SZ, RegDeleteKeyValueW, RegGetValueW, RegSetKeyValueW,
};

use crate::system::to_wide;

const RUN_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";
/// Aqui anota Windows lo que se desactiva desde el Administrador de tareas.
const APPROVED_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run";
const VALUE_NAME: &str = "YT-Download";

pub fn is_enabled() -> bool {
    let mut state = [0u8; 12];
    let mut state_bytes = state.len() as u32;
    unsafe {
        let has_entry = RegGetValueW(
            HKEY_CURRENT_USER,
            to_wide(RUN_KEY).as_ptr(),
            to_wide(VALUE_NAME).as_ptr(),
            RRF_RT_REG_SZ,
            null_mut(),
            null_mut(),
            null_mut(),
        ) == ERROR_SUCCESS;
        let has_state = RegGetValueW(
            HKEY_CURRENT_USER,
            to_wide(APPROVED_KEY).as_ptr(),
            to_wide(VALUE_NAME).as_ptr(),
            RRF_RT_REG_BINARY,
            null_mut(),
            state.as_mut_ptr().cast(),
            &mut state_bytes,
        ) == ERROR_SUCCESS;
        // El primer byte es impar cuando esta desactivado.
        has_entry && !(has_state && state[0] & 1 == 1)
    }
}

/// Si se ha movido el portable, el inicio apuntaria a un archivo que ya no esta. Uno que sigue en
/// su sitio no se toca: puede ser el de la version instalada.
pub fn repair() {
    if read_command().is_some_and(|command| !Path::new(command.trim_matches('"')).exists()) {
        let _ = write_command();
    }
}

fn read_command() -> Option<String> {
    let mut command = [0u16; 1024];
    let mut command_bytes = size_of_val(&command) as u32;
    let status = unsafe {
        RegGetValueW(
            HKEY_CURRENT_USER,
            to_wide(RUN_KEY).as_ptr(),
            to_wide(VALUE_NAME).as_ptr(),
            RRF_RT_REG_SZ,
            null_mut(),
            command.as_mut_ptr().cast(),
            &mut command_bytes,
        )
    };
    // El tamaño devuelto incluye el cero final.
    let length = (command_bytes as usize / 2).saturating_sub(1);
    (status == ERROR_SUCCESS).then(|| String::from_utf16_lossy(&command[..length]))
}

pub fn set_enabled(is_enabled: bool) -> io::Result<()> {
    // Lo que se elige aqui manda sobre lo que se eligiera en el Administrador de tareas.
    delete_value(APPROVED_KEY)?;
    if !is_enabled {
        return delete_value(RUN_KEY);
    }
    write_command()
}

fn write_command() -> io::Result<()> {
    let command = to_wide(format!("\"{}\"", env::current_exe()?.display()));
    let status = unsafe {
        RegSetKeyValueW(
            HKEY_CURRENT_USER,
            to_wide(RUN_KEY).as_ptr(),
            to_wide(VALUE_NAME).as_ptr(),
            REG_SZ,
            command.as_ptr().cast(),
            (command.len() * 2) as u32,
        )
    };
    check(status)
}

fn delete_value(key: &str) -> io::Result<()> {
    let status = unsafe { RegDeleteKeyValueW(HKEY_CURRENT_USER, to_wide(key).as_ptr(), to_wide(VALUE_NAME).as_ptr()) };
    if status == ERROR_FILE_NOT_FOUND { Ok(()) } else { check(status) }
}

fn check(status: u32) -> io::Result<()> {
    if status == ERROR_SUCCESS { Ok(()) } else { Err(io::Error::from_raw_os_error(status as i32)) }
}
