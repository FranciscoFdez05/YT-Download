//! Cola de descargas. El estado vive en memoria: al cerrar la app se pierde lo pendiente.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use crate::components::Tools;
use crate::downloader::{self, Failure, Progress};
use crate::{system, video};

const MAX_QUEUED: usize = 20;
/// Lo que se conserva un video que nadie recoge, o el error de uno fallido.
const FINISHED_TTL: Duration = Duration::from_secs(30 * 60);
const TICKET_TTL: Duration = Duration::from_secs(120);
/// Un ticket al que le queda menos se sustituye: podria caducar por el camino.
const TICKET_MARGIN: Duration = Duration::from_secs(20);
const MAINTENANCE_INTERVAL: Duration = Duration::from_secs(30);
const UPDATE_INTERVAL: Duration = Duration::from_secs(24 * 60 * 60);
const UPDATE_RETRY: Duration = Duration::from_secs(10 * 60);
const MIN_FREE_BYTES: u64 = 1024 * 1024 * 1024;

#[derive(Clone, Copy, PartialEq, Debug)]
enum Status {
    Queued,
    Downloading,
    Merging,
    Ready,
    Error,
}

struct Job {
    id: String,
    video_id: String,
    quality: &'static str,
    status: Status,
    percent: f64,
    title: Option<String>,
    size_bytes: Option<u64>,
    error: Option<String>,
    file_path: Option<PathBuf>,
    finished_at: Option<Instant>,
    is_transferring: bool,
    is_cancelled: Arc<AtomicBool>,
    ticket: Option<(String, Instant)>,
}

#[derive(Clone, Default)]
pub struct ComponentsState {
    /// None mientras no esta todo instalado.
    pub yt_dlp_version: Option<String>,
    pub error: Option<String>,
}

pub struct JobManager {
    pub base_dir: PathBuf,
    temp_dir: PathBuf,
    tools: Tools,
    jobs: Mutex<Vec<Job>>,
    has_work: Condvar,
    components: Mutex<ComponentsState>,
}

impl JobManager {
    pub fn new(base_dir: PathBuf) -> Self {
        Self {
            temp_dir: base_dir.join("temp"),
            tools: Tools { bin_dir: base_dir.join("bin") },
            base_dir,
            jobs: Mutex::default(),
            has_work: Condvar::new(),
            components: Mutex::default(),
        }
    }

    pub fn components(&self) -> ComponentsState {
        self.components.lock().unwrap().clone()
    }

    /// Añade una descarga, o devuelve la que ya hay del mismo video. None si la cola esta llena.
    pub fn enqueue(&self, video_id: &str, quality: &'static str) -> Option<String> {
        let mut jobs = self.jobs.lock().unwrap();
        let reusable_job = jobs.iter().find(|job| {
            job.video_id == video_id && job.quality == quality && job.status != Status::Error && !job.is_transferring
        });
        if let Some(job) = reusable_job {
            return Some(job.id.clone());
        }
        if jobs.iter().filter(|job| job.status == Status::Queued).count() >= MAX_QUEUED {
            return None;
        }
        let id = system::random_hex(16);
        jobs.push(Job {
            id: id.clone(),
            video_id: video_id.to_string(),
            quality,
            status: Status::Queued,
            percent: 0.0,
            title: None,
            size_bytes: None,
            error: None,
            file_path: None,
            finished_at: None,
            is_transferring: false,
            is_cancelled: Arc::default(),
            ticket: None,
        });
        self.has_work.notify_one();
        Some(id)
    }

    /// Estado de un trabajo, con el enlace de descarga si esta listo.
    pub fn snapshot(&self, job_id: &str) -> Option<Value> {
        let is_preparing = self.components().yt_dlp_version.is_none();
        let mut jobs = self.jobs.lock().unwrap();
        let job = jobs.iter_mut().find(|job| job.id == job_id)?;
        let status = match job.status {
            Status::Queued => "queued",
            Status::Downloading => "downloading",
            Status::Merging => "merging",
            Status::Ready => "ready",
            Status::Error => "error",
        };
        let title = match &job.title {
            None if is_preparing && job.status == Status::Queued => {
                Some("La app se está preparando. Solo ocurre la primera vez.")
            }
            title => title.as_deref(),
        };
        let mut snapshot = json!({
            "jobId": job.id,
            "status": status,
            "percent": job.percent,
            "title": title,
            "sizeBytes": job.size_bytes,
            "error": job.error,
        });
        if job.status == Status::Ready {
            let now = Instant::now();
            let ticket = match job.ticket.take().filter(|(_, expires_at)| *expires_at > now + TICKET_MARGIN) {
                Some(ticket) => ticket,
                None => (system::random_hex(32), now + TICKET_TTL),
            };
            snapshot["fileUrl"] = format!("/api/downloads/{job_id}/file?ticket={}", ticket.0).into();
            job.ticket = Some(ticket);
        }
        Some(snapshot)
    }

    pub fn cancel(&self, job_id: &str) {
        let mut jobs = self.jobs.lock().unwrap();
        let Some(index) = jobs.iter().position(|job| job.id == job_id) else { return };
        let job = jobs.remove(index);
        drop(jobs);
        job.is_cancelled.store(true, Ordering::Relaxed);
        // Si esta en marcha o enviandose, borra la carpeta quien la usa cuando termine.
        if job.status == Status::Ready && !job.is_transferring {
            self.remove_dir(&job.id);
        }
    }

    /// Gasta el ticket y reserva el archivo. Devuelve su ruta y el nombre con que se entrega.
    pub fn begin_transfer(&self, job_id: &str, ticket: &str) -> Option<(PathBuf, String)> {
        let mut jobs = self.jobs.lock().unwrap();
        let job = jobs.iter_mut().find(|job| job.id == job_id && job.status == Status::Ready)?;
        let is_valid = !job.is_transferring
            && job.ticket.as_ref().is_some_and(|(value, expires_at)| value == ticket && *expires_at > Instant::now());
        if !is_valid {
            return None;
        }
        let path = job.file_path.clone()?;
        job.ticket = None;
        job.is_transferring = true;
        let extension = path.extension().map_or("mp4".into(), |extension| extension.to_string_lossy());
        let file_name = video::build_file_name(job.title.as_deref().unwrap_or(""), &job.video_id, &extension);
        Some((path, file_name))
    }

    /// Borra el archivo si llego entero, o lo libera para otro intento.
    pub fn finish_transfer(&self, job_id: &str, is_complete: bool) {
        let mut jobs = self.jobs.lock().unwrap();
        if is_complete {
            jobs.retain(|job| job.id != job_id);
        } else if let Some(job) = jobs.iter_mut().find(|job| job.id == job_id) {
            job.is_transferring = false;
            return;
        }
        drop(jobs);
        // Tambien si se cancelo a mitad: mientras el archivo estaba abierto no se podia borrar.
        self.remove_dir(job_id);
    }

    /// Bucle del unico hilo de trabajo. Como tambien actualiza yt-dlp, nunca lo sustituye mientras
    /// se esta usando.
    pub fn run(&self) {
        // El estado esta en memoria: lo que quedase de la ejecucion anterior no tiene dueño.
        let _ = fs::remove_dir_all(&self.temp_dir);
        self.components.lock().unwrap().yt_dlp_version = self.tools.yt_dlp_version();
        let mut next_update = Instant::now();
        loop {
            if Instant::now() >= next_update {
                next_update = Instant::now() + if self.update_components() { UPDATE_INTERVAL } else { UPDATE_RETRY };
            }
            self.remove_expired();
            match self.take_queued() {
                Some((id, video_id, quality, is_cancelled)) => {
                    if self.components().yt_dlp_version.is_none() && !self.update_components() {
                        let error = self.components().error;
                        self.fail(&id, error.unwrap_or_else(|| "La app no está lista.".to_string()));
                        continue;
                    }
                    self.run_job(&id, &video_id, quality, &is_cancelled);
                }
                None => {
                    let jobs = self.jobs.lock().unwrap();
                    // Se vuelve a mirar con el lock: pudo llegar un trabajo entre medias.
                    if !jobs.iter().any(|job| job.status == Status::Queued) {
                        drop(self.has_work.wait_timeout(jobs, MAINTENANCE_INTERVAL));
                    }
                }
            }
        }
    }

    fn update_components(&self) -> bool {
        let result = self.tools.update();
        if let Err(message) = &result {
            system::log(message);
        }
        let yt_dlp_version = self.tools.yt_dlp_version();
        let is_updated = result.is_ok() && yt_dlp_version.is_some();
        *self.components.lock().unwrap() = ComponentsState { yt_dlp_version, error: result.err() };
        is_updated
    }

    fn take_queued(&self) -> Option<(String, String, &'static str, Arc<AtomicBool>)> {
        let jobs = self.jobs.lock().unwrap();
        let job = jobs.iter().find(|job| job.status == Status::Queued)?;
        Some((job.id.clone(), job.video_id.clone(), job.quality, Arc::clone(&job.is_cancelled)))
    }

    fn run_job(&self, id: &str, video_id: &str, quality: &str, is_cancelled: &AtomicBool) {
        self.change(id, |job| job.status = Status::Downloading);
        let job_dir = self.temp_dir.join(id);
        let result = downloader::download(&self.tools, video_id, quality, &job_dir, is_cancelled, |progress| {
            match progress {
                Progress::Metadata { title, expected_bytes } => {
                    self.change(id, |job| {
                        job.title = title;
                        job.size_bytes = expected_bytes;
                    });
                    return check_space(&job_dir, expected_bytes.unwrap_or(0));
                }
                Progress::Percent(percent) => self.change(id, |job| job.percent = percent),
                Progress::Merging => self.change(id, |job| job.status = Status::Merging),
            }
            Ok(())
        });
        match result {
            Ok(file_path) => {
                self.change(id, |job| {
                    job.status = Status::Ready;
                    job.percent = 100.0;
                    job.size_bytes = fs::metadata(&file_path).ok().map(|metadata| metadata.len());
                    job.file_path = Some(file_path);
                    job.finished_at = Some(Instant::now());
                });
                // Se pudo cancelar justo al terminar.
                if is_cancelled.load(Ordering::Relaxed) {
                    self.remove_dir(id);
                }
            }
            Err(Failure::Cancelled) => self.remove_dir(id),
            Err(Failure::Error(message)) => {
                self.remove_dir(id);
                self.fail(id, message);
            }
        }
    }

    fn change(&self, job_id: &str, apply: impl FnOnce(&mut Job)) {
        if let Some(job) = self.jobs.lock().unwrap().iter_mut().find(|job| job.id == job_id) {
            apply(job);
        }
    }

    fn fail(&self, job_id: &str, message: String) {
        self.change(job_id, |job| {
            job.status = Status::Error;
            job.error = Some(message);
            job.finished_at = Some(Instant::now());
        });
    }

    fn remove_expired(&self) {
        let mut expired_ids = Vec::new();
        self.jobs.lock().unwrap().retain(|job| {
            let is_expired =
                !job.is_transferring && job.finished_at.is_some_and(|finished_at| finished_at.elapsed() > FINISHED_TTL);
            if is_expired {
                expired_ids.push(job.id.clone());
            }
            !is_expired
        });
        for job_id in expired_ids {
            self.remove_dir(&job_id);
        }
    }

    fn remove_dir(&self, job_id: &str) {
        let job_dir = self.temp_dir.join(job_id);
        // Un antivirus puede retener un archivo recien creado: se insiste un poco.
        for _ in 0..10 {
            if fs::remove_dir_all(&job_dir).is_ok() || !job_dir.exists() {
                return;
            }
            std::thread::sleep(Duration::from_millis(200));
        }
        system::log("No se pudo borrar una carpeta temporal. Se borrará al abrir la app.");
    }
}

/// El doble del tamaño: al unirlos conviven las pistas sueltas y el resultado.
fn check_space(folder: &Path, expected_bytes: u64) -> Result<(), String> {
    match system::free_bytes(folder) {
        Some(free_bytes) if free_bytes < 2 * expected_bytes + MIN_FREE_BYTES => {
            Err("No hay espacio en el disco para este video.".to_string())
        }
        _ => Ok(()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn create_ready_job(name: &str) -> (JobManager, String) {
        let base_dir = std::env::temp_dir().join(format!("yt-download-{name}-{}", std::process::id()));
        let manager = JobManager::new(base_dir);
        let id = manager.enqueue("jNQXAC9IVRw", "best").unwrap();
        let job_dir = manager.temp_dir.join(&id);
        fs::create_dir_all(&job_dir).unwrap();
        fs::write(job_dir.join("video.mp4"), "datos").unwrap();
        manager.change(&id, |job| {
            job.status = Status::Ready;
            job.title = Some("Título".to_string());
            job.file_path = Some(job_dir.join("video.mp4"));
            job.finished_at = Some(Instant::now());
        });
        (manager, id)
    }

    fn get_ticket(manager: &JobManager, id: &str) -> String {
        let snapshot = manager.snapshot(id).unwrap();
        snapshot["fileUrl"].as_str().unwrap().split_once("ticket=").unwrap().1.to_string()
    }

    #[test]
    fn ticket_works_once_and_the_file_is_deleted() {
        let (manager, id) = create_ready_job("ticket");
        let ticket = get_ticket(&manager, &id);
        assert_eq!(get_ticket(&manager, &id), ticket);
        assert!(manager.begin_transfer(&id, "").is_none());
        let (path, file_name) = manager.begin_transfer(&id, &ticket).unwrap();
        assert_eq!(file_name, "Título [jNQXAC9IVRw].mp4");
        assert!(manager.begin_transfer(&id, &ticket).is_none());
        manager.finish_transfer(&id, true);
        assert!(!path.exists());
        assert!(manager.snapshot(&id).is_none());
        fs::remove_dir_all(&manager.base_dir).unwrap();
    }

    #[test]
    fn interrupted_transfer_can_be_retried() {
        let (manager, id) = create_ready_job("retry");
        let (path, _) = manager.begin_transfer(&id, &get_ticket(&manager, &id)).unwrap();
        manager.finish_transfer(&id, false);
        assert!(path.exists());
        assert!(manager.begin_transfer(&id, &get_ticket(&manager, &id)).is_some());
        // Cancelada a mitad de un envio, se borra cuando este suelta el archivo.
        manager.cancel(&id);
        assert!(path.exists());
        manager.finish_transfer(&id, false);
        assert!(!path.exists());
        fs::remove_dir_all(&manager.base_dir).unwrap();
    }

    #[test]
    fn same_video_reuses_the_job_and_the_queue_is_limited() {
        let manager = JobManager::new(PathBuf::from("no-existe"));
        let first_id = manager.enqueue("jNQXAC9IVRw", "best");
        assert_eq!(manager.enqueue("jNQXAC9IVRw", "best"), first_id);
        assert_ne!(manager.enqueue("jNQXAC9IVRw", "audio"), first_id);
        for index in 2..MAX_QUEUED {
            assert!(manager.enqueue(&format!("{index:011}"), "best").is_some());
        }
        assert!(manager.enqueue("zzzzzzzzzzz", "best").is_none());
    }
}
