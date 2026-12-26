//! Lo que se pide directamente a Windows: azar, espacio libre, procesos y avisos.

use std::fs::OpenOptions;
use std::io::Write;
use std::os::windows::ffi::OsStrExt;
use std::os::windows::io::AsRawHandle;
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::ptr::{null, null_mut};
use std::sync::OnceLock;
use std::time::{SystemTime, UNIX_EPOCH};
use std::{env, mem};

use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
use windows_sys::Win32::Security::Cryptography::{BCRYPT_USE_SYSTEM_PREFERRED_RNG, BCryptGenRandom};
use windows_sys::Win32::Storage::FileSystem::GetDiskFreeSpaceExW;
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JobObjectExtendedLimitInformation, SetInformationJobObject,
};
use windows_sys::Win32::System::Threading::CREATE_NO_WINDOW;
use windows_sys::Win32::UI::WindowsAndMessaging::{MB_ICONERROR, MB_OK, MessageBoxW};

static LOG_PATH: OnceLock<PathBuf> = OnceLock::new();

/// Texto en el formato de la API de Windows: UTF-16 terminado en cero.
pub fn to_wide(text: impl AsRef<std::ffi::OsStr>) -> Vec<u16> {
    text.as_ref().encode_wide().chain([0]).collect()
}

pub fn start_log(path: &Path) {
    let _ = LOG_PATH.set(path.to_path_buf());
}

/// Añade una linea al registro. Nunca se le pasan el token ni los enlaces.
pub fn log(message: &str) {
    let seconds = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |elapsed| elapsed.as_secs());
    if let Some(mut file) = LOG_PATH.get().and_then(|path| OpenOptions::new().create(true).append(true).open(path).ok())
    {
        let _ = writeln!(file, "{seconds} {message}");
    }
}

pub fn show_error(message: &str) {
    unsafe {
        MessageBoxW(null_mut(), to_wide(message).as_ptr(), to_wide("YT-Download").as_ptr(), MB_OK | MB_ICONERROR);
    }
}

pub fn random_hex(byte_count: usize) -> String {
    let mut bytes = vec![0u8; byte_count];
    let status =
        unsafe { BCryptGenRandom(null_mut(), bytes.as_mut_ptr(), byte_count as u32, BCRYPT_USE_SYSTEM_PREFERRED_RNG) };
    // Sin azar no hay token seguro: es preferible no arrancar.
    assert!(status == 0, "Windows no genera numeros aleatorios");
    to_hex(&bytes)
}

pub fn to_hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

/// Espacio disponible en el disco de una carpeta, o None si no se puede saber.
pub fn free_bytes(folder: &Path) -> Option<u64> {
    let mut available = 0u64;
    let succeeded = unsafe { GetDiskFreeSpaceExW(to_wide(folder).as_ptr(), &mut available, null_mut(), null_mut()) };
    (succeeded != 0).then_some(available)
}

/// Prepara un programa para ejecutarlo sin que aparezca una consola.
pub fn hidden_command(program: impl AsRef<std::ffi::OsStr>) -> Command {
    let mut command = Command::new(program);
    command.creation_flags(CREATE_NO_WINDOW);
    command
}

/// Herramienta incluida en Windows, por su ruta completa para no ejecutar otra del PATH.
pub fn system_tool(name: &str) -> Command {
    let windows_dir = env::var_os("SystemRoot").unwrap_or_else(|| "C:\\Windows".into());
    hidden_command(PathBuf::from(windows_dir).join("System32").join(name))
}

/// Grupo de procesos que termina entero al soltarlo, tambien si la app se cierra de golpe.
/// Hace falta porque yt-dlp.exe lanza otro proceso, y ese a su vez ffmpeg y QuickJS.
pub struct ProcessGroup(HANDLE);

impl ProcessGroup {
    pub fn new(child: &Child) -> std::io::Result<Self> {
        unsafe {
            let group = Self(CreateJobObjectW(null(), null()));
            let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = mem::zeroed();
            limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            let is_ready = !group.0.is_null()
                && SetInformationJobObject(
                    group.0,
                    JobObjectExtendedLimitInformation,
                    (&raw const limits).cast(),
                    mem::size_of_val(&limits) as u32,
                ) != 0
                && AssignProcessToJobObject(group.0, child.as_raw_handle() as HANDLE) != 0;
            if is_ready { Ok(group) } else { Err(std::io::Error::last_os_error()) }
        }
    }
}

impl Drop for ProcessGroup {
    fn drop(&mut self) {
        if !self.0.is_null() {
            unsafe { CloseHandle(self.0) };
        }
    }
}
