// Room 3 telemetry: local laptop collector + read-only OCI exporter client.
// Runs only while Room 3 is active and not paused (strict power guard).
use super::state::*;
use crate::UserEvent;
use std::io::Read;
use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub fn now_unix() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0)
}

fn home_dir() -> PathBuf {
    PathBuf::from(std::env::var("HOME").unwrap_or_else(|_| ".".into()))
}

fn run_cmd(cmd: &str, args: &[&str]) -> String {
    Command::new(cmd)
        .args(args)
        .output()
        .ok()
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_default()
}

// ---- Quick-deck real actions ----------------------------------------------

/// Non-blocking start of the memory sync unit (spawn and return immediately).
pub fn start_memory_sync() {
    let _ = Command::new("systemctl")
        .args(["--user", "start", "shared-memory-sync.service"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn();
}

/// True while the unit is active or still activating.
pub fn memory_sync_active() -> bool {
    matches!(
        run_cmd("systemctl", &["--user", "is-active", "shared-memory-sync.service"]).as_str(),
        "active" | "activating"
    )
}

/// Toggle the default PipeWire audio source mute state.
pub fn toggle_mic_mute() -> bool {
    Command::new("wpctl")
        .args(["set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

/// Read the real PipeWire mute state of the default source.
pub fn mic_is_muted() -> bool {
    run_cmd("wpctl", &["get-volume", "@DEFAULT_AUDIO_SOURCE@"])
        .to_uppercase()
        .contains("[MUTED]")
}

fn read_trim(path: &str) -> String {
    std::fs::read_to_string(path)
        .map(|s| s.trim().to_string())
        .unwrap_or_default()
}

pub fn collect_local() -> LocalNode {
    let mut node = LocalNode::default();
    let sys = &mut node.system;
    sys.hostname = read_trim("/etc/hostname");
    if sys.hostname.is_empty() {
        sys.hostname = std::env::var("HOSTNAME").unwrap_or_else(|_| "local-victus".into());
    }
    if let Ok(raw) = std::fs::read_to_string("/proc/cpuinfo") {
        let mut cpus = 0u32;
        for line in raw.lines() {
            if line.starts_with("processor") {
                cpus += 1;
            } else if line.starts_with("model name") && sys.cpu_model.is_empty() {
                if let Some((_, v)) = line.split_once(':') {
                    sys.cpu_model = v.trim().to_string();
                }
            }
        }
        sys.cpus = cpus.max(1);
    }
    if let Ok(raw) = std::fs::read_to_string("/proc/loadavg") {
        let f: Vec<&str> = raw.split_whitespace().collect();
        if f.len() >= 3 {
            sys.load1 = f[0].parse().unwrap_or(0.0);
            sys.load5 = f[1].parse().unwrap_or(0.0);
            sys.load15 = f[2].parse().unwrap_or(0.0);
        }
    }
    if let Ok(raw) = std::fs::read_to_string("/proc/meminfo") {
        let mut total = 0u64;
        let mut avail = 0u64;
        for line in raw.lines() {
            let f: Vec<&str> = line.split_whitespace().collect();
            if f.len() < 2 {
                continue;
            }
            let v: u64 = f[1].parse().unwrap_or(0);
            match f[0] {
                "MemTotal:" => total = v * 1024,
                "MemAvailable:" => avail = v * 1024,
                _ => {}
            }
        }
        sys.ram_total = total;
        sys.ram_used = total.saturating_sub(avail);
    }
    if let Ok(raw) = std::fs::read_to_string("/proc/uptime") {
        sys.uptime_sec = raw
            .split_whitespace()
            .next()
            .and_then(|s| s.parse().ok())
            .unwrap_or(0.0);
    }
    // Disk usage via df (no extra crate dependency).
    let df = run_cmd("df", &["-B1", "--output=size,used", "/"]);
    if let Some(line) = df.lines().nth(1) {
        let f: Vec<&str> = line.split_whitespace().collect();
        if f.len() >= 2 {
            sys.disk_total = f[0].parse().unwrap_or(0);
            sys.disk_used = f[1].parse().unwrap_or(0);
        }
    }
    node.tailscale_ip = run_cmd("tailscale", &["ip", "-4"])
        .lines()
        .next()
        .unwrap_or("")
        .trim()
        .to_string();
    if node.tailscale_ip.is_empty() {
        node.tailscale_ip = "100.64.0.1".into();
    }
    let antigravity = run_cmd("systemctl", &["--user", "is-active", "antigravity-proxy.service"]);
    node.services.push(LocalService {
        name: "antigravity-proxy".into(),
        active: antigravity == "active",
    });
    let bridge = TcpStream::connect_timeout(
        &"127.0.0.1:44044".parse().unwrap(),
        Duration::from_millis(120),
    )
    .is_ok();
    node.bridge_up = bridge;
    node.services.push(LocalService { name: "bridge :44044".into(), active: bridge });
    node
}

fn read_token(path: &PathBuf) -> Option<String> {
    let meta = std::fs::metadata(path).ok()?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if meta.permissions().mode() & 0o077 != 0 {
            return None;
        }
    }
    let _ = meta;
    let s = std::fs::read_to_string(path).ok()?;
    let t = s.trim().to_string();
    if t.is_empty() { None } else { Some(t) }
}

fn fetch_oci(url: &str, token: &str) -> Result<OciSnapshot, String> {
    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_millis(1200))
        .build()
        .map_err(|e| e.to_string())?;
    let resp = client
        .get(url)
        .header("Authorization", format!("Bearer {token}"))
        .send()
        .map_err(|e| format!("OCI tidak terjangkau: {e}"))?;
    if !resp.status().is_success() {
        return Err(format!("OCI HTTP {}", resp.status().as_u16()));
    }
    let mut body = String::new();
    resp.take(2_000_000)
        .read_to_string(&mut body)
        .map_err(|e| e.to_string())?;
    serde_json::from_str::<OciSnapshot>(&body).map_err(|e| format!("parse OCI: {e}"))
}

pub struct Telemetry {
    snapshot: Arc<Mutex<LabSnapshot>>,
    rt: tokio::runtime::Runtime,
    task: Option<tokio::task::JoinHandle<()>>,
    stop: Arc<AtomicBool>,
    sync_active: Arc<AtomicBool>,
    mic_muted: Arc<AtomicBool>,
    proxy: winit::event_loop::EventLoopProxy<UserEvent>,
    url: String,
    token_path: PathBuf,
    cache_path: PathBuf,
}

impl Telemetry {
    pub fn new(proxy: winit::event_loop::EventLoopProxy<UserEvent>) -> Self {
        let home = home_dir();
        let cache_path = home.join(".local/share/noir-vitrine/lab-cache.json");
        let snapshot = Arc::new(Mutex::new(
            std::fs::read_to_string(&cache_path)
                .ok()
                .and_then(|s| serde_json::from_str::<LabSnapshot>(&s).ok())
                .unwrap_or_default(),
        ));
        let rt = tokio::runtime::Builder::new_multi_thread()
            .worker_threads(1)
            .enable_all()
            .build()
            .expect("lab telemetry runtime");
        let url = std::env::var("VITRINE_OCI_URL")
            .unwrap_or_else(|_| "http://100.64.0.2:8790/snapshot".into());
        let token_path = home.join(".config/vitrine-oci-exporter/token");
        Self {
            snapshot,
            rt,
            task: None,
            stop: Arc::new(AtomicBool::new(false)),
            sync_active: Arc::new(AtomicBool::new(memory_sync_active())),
            mic_muted: Arc::new(AtomicBool::new(mic_is_muted())),
            proxy,
            url,
            token_path,
            cache_path,
        }
    }

    pub fn snapshot(&self) -> Arc<Mutex<LabSnapshot>> {
        self.snapshot.clone()
    }

    pub fn sync_active(&self) -> bool {
        self.sync_active.load(Ordering::SeqCst)
    }

    pub fn mic_muted(&self) -> bool {
        self.mic_muted.load(Ordering::SeqCst)
    }

    pub fn is_running(&self) -> bool {
        self.task.is_some()
    }

    /// Start polling. Call only when activeRoom == lab and paused == false.
    pub fn start(&mut self) {
        if self.task.is_some() {
            return;
        }
        self.stop.store(false, Ordering::SeqCst);
        let stop = self.stop.clone();
        let snapshot = self.snapshot.clone();
        let sync_shared = self.sync_active.clone();
        let mic_shared = self.mic_muted.clone();
        let proxy = self.proxy.clone();
        let url = self.url.clone();
        let token_path = self.token_path.clone();
        let cache_path = self.cache_path.clone();
        let task = self.rt.spawn(async move {
            let mut last_oci = Instant::now() - Duration::from_secs(10);
            let mut last_save = Instant::now() - Duration::from_secs(10);
            loop {
                if stop.load(Ordering::SeqCst) {
                    break;
                }
                let local = tokio::task::spawn_blocking(collect_local)
                    .await
                    .unwrap_or_default();
                if stop.load(Ordering::SeqCst) {
                    break;
                }
                if let Ok(mut s) = snapshot.lock() {
                    s.local = local;
                    s.updated_at = now_unix();
                }
                // real action status (memory sync unit + PipeWire source mute)
                let (sync_ok, muted) = tokio::task::spawn_blocking(|| {
                    (memory_sync_active(), mic_is_muted())
                })
                .await
                .unwrap_or((false, false));
                sync_shared.store(sync_ok, Ordering::SeqCst);
                mic_shared.store(muted, Ordering::SeqCst);
                if last_oci.elapsed() >= Duration::from_millis(2000) {
                    last_oci = Instant::now();
                    let url2 = url.clone();
                    let token = read_token(&token_path);
                    let res = tokio::task::spawn_blocking(move || match token {
                        Some(t) => fetch_oci(&url2, &t),
                        None => Err("token OCI tidak ada / bukan 0600".into()),
                    })
                    .await
                    .unwrap_or_else(|e| Err(format!("task OCI: {e}")));
                    if stop.load(Ordering::SeqCst) {
                        break;
                    }
                    let mut save = false;
                    if let Ok(mut s) = snapshot.lock() {
                        match res {
                            Ok(oci) => {
                                s.oci = Some(oci);
                                s.oci_error = None;
                                s.updated_at = now_unix();
                                save = last_save.elapsed() >= Duration::from_secs(5);
                            }
                            Err(e) => {
                                s.oci_error = Some(e);
                            }
                        }
                        if save {
                            if let Some(dir) = cache_path.parent() {
                                let _ = std::fs::create_dir_all(dir);
                            }
                            if let Ok(raw) = serde_json::to_string(&*s) {
                                let tmp = cache_path.with_extension("json.tmp");
                                if std::fs::write(&tmp, raw).is_ok() {
                                    let _ = std::fs::rename(&tmp, &cache_path);
                                }
                            }
                        }
                    }
                    if save {
                        last_save = Instant::now();
                    }
                }
                let _ = proxy.send_event(UserEvent::Wake);
                tokio::select! {
                    _ = tokio::time::sleep(Duration::from_millis(1500)) => {}
                    _ = wait_stop(stop.clone()) => break,
                }
            }
        });
        self.task = Some(task);
    }

    /// Abort the tokio task immediately (pause / leave Room 3 / lock screen).
    pub fn stop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(h) = self.task.take() {
            h.abort();
        }
    }
}

async fn wait_stop(stop: Arc<AtomicBool>) {
    loop {
        if stop.load(Ordering::SeqCst) {
            return;
        }
        tokio::time::sleep(Duration::from_millis(120)).await;
    }
}

impl Drop for Telemetry {
    fn drop(&mut self) {
        self.stop();
    }
}
