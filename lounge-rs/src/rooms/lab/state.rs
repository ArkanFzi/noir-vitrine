// Room 3 snapshot model (local laptop + OCI exporter) and UI hit types.
use serde::{Deserialize, Serialize};

// ---- Local node (laptop) --------------------------------------------------

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct LocalSystem {
    pub hostname: String,
    pub cpu_model: String,
    pub cpus: u32,
    pub load1: f64,
    pub load5: f64,
    pub load15: f64,
    pub ram_total: u64,
    pub ram_used: u64,
    pub disk_total: u64,
    pub disk_used: u64,
    pub uptime_sec: f64,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct LocalService {
    pub name: String,
    pub active: bool,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct LocalNode {
    pub system: LocalSystem,
    #[serde(default)]
    pub services: Vec<LocalService>,
    #[serde(default)]
    pub tailscale_ip: String,
    #[serde(default)]
    pub bridge_up: bool,
}

// ---- OCI exporter snapshot (matches vitrine/oci-exporter/collect.go) -------

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct OciSystem {
    #[serde(default)]
    pub hostname: String,
    #[serde(default)]
    pub cpu_model: String,
    #[serde(default)]
    pub cpus: u32,
    #[serde(default)]
    pub load1: f64,
    #[serde(default)]
    pub load5: f64,
    #[serde(default)]
    pub load15: f64,
    #[serde(default)]
    pub ram_total: u64,
    #[serde(default)]
    pub ram_used: u64,
    #[serde(default)]
    pub disk_total: u64,
    #[serde(default)]
    pub disk_used: u64,
    #[serde(default)]
    pub uptime_sec: f64,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct DockerApp {
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub state: String,
    #[serde(default)]
    pub healthy: bool,
    #[serde(default)]
    pub containers: u32,
    #[serde(default)]
    pub running: u32,
    #[serde(default)]
    pub ports: Vec<String>,
    #[serde(default)]
    pub image: String,
    #[serde(default)]
    pub status: String,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Gateway {
    #[serde(default)]
    pub active: bool,
    #[serde(default)]
    pub state: String,
    #[serde(default)]
    pub version: String,
    #[serde(default)]
    pub default_model: String,
    #[serde(default)]
    pub worker_model: String,
    #[serde(default)]
    pub active_children: u32,
    #[serde(default)]
    pub profiles: Vec<String>,
    #[serde(default)]
    pub mcp_count: u32,
    #[serde(default)]
    pub mcp_ok: bool,
    #[serde(default)]
    pub platforms_ok: u32,
    #[serde(default)]
    pub platforms_total: u32,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct KanbanTask {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub status: String,
    #[serde(default)]
    pub priority: i32,
    #[serde(default)]
    pub assignee: String,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Kanban {
    #[serde(default)]
    pub active: u32,
    #[serde(default)]
    pub todo: u32,
    #[serde(default)]
    pub doing: u32,
    #[serde(default)]
    pub done: u32,
    #[serde(default)]
    pub tasks: Vec<KanbanTask>,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Trace {
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub trace_name: String,
    #[serde(default)]
    pub model: String,
    #[serde(default)]
    pub latency_ms: i64,
    #[serde(default)]
    pub status: String,
    #[serde(default)]
    pub tokens: i64,
    #[serde(default)]
    pub start: String,
    #[serde(default, rename = "type")]
    pub kind: String,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Sparkline {
    #[serde(default)]
    pub latency_ms: Vec<i64>,
    #[serde(default)]
    pub tokens: Vec<i64>,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Timer {
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub next: String,
    #[serde(default)]
    pub last: String,
    #[serde(default)]
    pub active: String,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Automation {
    #[serde(default)]
    pub wyoming_active: bool,
    #[serde(default)]
    pub claim_active: bool,
    #[serde(default)]
    pub claim_since: String,
    #[serde(default)]
    pub claim_heartbeat: String,
    #[serde(default)]
    pub timers: Vec<Timer>,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct OciSnapshot {
    #[serde(default)]
    pub ts: i64,
    #[serde(default)]
    pub host: String,
    #[serde(default)]
    pub system: OciSystem,
    #[serde(default)]
    pub docker: Vec<DockerApp>,
    #[serde(default)]
    pub gateway: Gateway,
    #[serde(default)]
    pub kanban: Kanban,
    #[serde(default)]
    pub traces: Vec<Trace>,
    #[serde(default)]
    pub sparkline: Sparkline,
    #[serde(default)]
    pub automation: Automation,
}

// ---- Combined state -------------------------------------------------------

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct LabSnapshot {
    #[serde(default)]
    pub local: LocalNode,
    #[serde(default)]
    pub oci: Option<OciSnapshot>,
    #[serde(default)]
    pub oci_error: Option<String>,
    #[serde(default)]
    pub updated_at: i64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Tab {
    Overview,
    Traces,
    Kanban,
    Containers,
}

impl Tab {
    pub const ALL: [Tab; 4] = [Tab::Overview, Tab::Traces, Tab::Kanban, Tab::Containers];
    pub fn label(self) -> &'static str {
        match self {
            Tab::Overview => "OVERVIEW",
            Tab::Traces => "TRACES",
            Tab::Kanban => "KANBAN",
            Tab::Containers => "CONTAINERS",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum WebTarget {
    Tower,
    Langfuse,
    Graphify,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LabHit {
    None,
    ExitDoor,
    AudioDoor,
    OledTab(Tab),
    DeskTab(Tab),
    VoiceRing,
    OpenTower,
    OpenLangfuse,
    OpenGraphify,
    SyncMemory,
    MicMute,
    PillarLocal,
    PillarOci,
}

pub fn fmt_bytes(v: u64) -> String {
    let gb = v as f64 / 1_073_741_824.0;
    if gb >= 1.0 {
        format!("{gb:.1}G")
    } else {
        format!("{:.0}M", v as f64 / 1_048_576.0)
    }
}

pub fn uptime_short(sec: f64) -> String {
    let s = sec.max(0.0) as u64;
    let d = s / 86400;
    let h = (s % 86400) / 3600;
    let m = (s % 3600) / 60;
    if d > 0 {
        format!("{d}d {h}h")
    } else if h > 0 {
        format!("{h}h {m}m")
    } else {
        format!("{m}m")
    }
}

/// Extract HH:MM from ISO-8601 / systemd timestamps for compact display.
pub fn hhmm(raw: &str) -> String {
    let t = raw.trim();
    if t.is_empty() || t == "-" {
        return "--:--".into();
    }
    if let Some(pos) = t.find('T') {
        let rest = &t[pos + 1..];
        if rest.len() >= 5 {
            return rest[..5].to_string();
        }
    }
    // "Fri 2026-12-18 08:00:00 UTC" -> "08:00"
    let parts: Vec<&str> = t.split_whitespace().collect();
    for p in parts {
        if p.len() == 8 && p.as_bytes()[2] == b':' {
            return p[..5].to_string();
        }
    }
    t.chars().take(8).collect()
}
