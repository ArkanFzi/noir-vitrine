// Port of time_solar.js phase selection, plus host-state reader.
use serde::{Deserialize, Serialize};
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
#[serde(rename_all = "camelCase")]
pub struct SolarData {
    #[serde(default)]
    pub sunrise_hr: Option<f64>,
    #[serde(default)]
    pub sunset_hr: Option<f64>,
    #[serde(default)]
    pub utc_offset_sec: Option<f64>,
}

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
#[serde(rename_all = "camelCase")]
pub struct WeatherData {
    #[serde(default)]
    pub cloud_cover: Option<f64>,
    #[serde(default)]
    pub rain_intensity: Option<f64>,
}

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
#[serde(rename_all = "camelCase")]
pub struct HostState {
    #[serde(default)]
    pub room: Option<String>,
    #[serde(default)]
    pub paused: bool,
    #[serde(default)]
    pub time_phase: Option<String>,
    #[serde(default)]
    pub solar: Option<SolarData>,
    #[serde(default)]
    pub weather: Option<WeatherData>,
}

#[derive(Clone, Debug)]
pub struct PhaseState {
    pub phase_a: String,
    pub phase_b: String,
    pub mix: f32,
}

fn smoothstep(a: f64, b: f64, x: f64) -> f64 {
    let t = ((x - a) / (b - a).max(1e-4)).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

pub fn solar_hour(now_unix: f64, utc_offset_sec: Option<f64>) -> f64 {
    let local = now_unix + utc_offset_sec.unwrap_or(0.0);
    let day = local.rem_euclid(86400.0);
    day / 3600.0
}

pub fn compute_phase(host: &HostState) -> PhaseState {
    let mode = host.time_phase.clone().unwrap_or_else(|| "auto".into()).to_lowercase();
    if matches!(mode.as_str(), "morning" | "afternoon" | "golden" | "night") {
        return PhaseState { phase_a: mode.clone(), phase_b: mode, mix: 0.0 };
    }
    let sr = host.solar.as_ref().and_then(|s| s.sunrise_hr).unwrap_or(6.0);
    let ss = host
        .solar
        .as_ref()
        .and_then(|s| s.sunset_hr)
        .filter(|v| *v > sr + 1.5)
        .unwrap_or((sr + 2.0).max(18.0));
    let dawn_start = sr - 0.50;
    let dawn_end = sr + 0.50;
    let gold_start = (dawn_end + 0.50).max(ss - 0.75);
    let gold_end = ss + 0.10;
    let dusk_end = ss + 1.50;
    let mid_span = (gold_start - dawn_end).max(0.50);
    let morn_end = (dawn_end + 3.25).min(dawn_end + mid_span * 0.42);
    let aft_start = (morn_end + 1.0).min(dawn_end + mid_span * 0.58);
    let aft_end = aft_start.max(gold_start - 1.0);

    let now_unix = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0);
    let h = solar_hour(now_unix, host.solar.as_ref().and_then(|s| s.utc_offset_sec));

    let (a, b, mix): (&str, &str, f64) = if h >= dawn_start && h < dawn_end {
        ("night", "morning", smoothstep(dawn_start, dawn_end, h))
    } else if h >= dawn_end && h < morn_end {
        ("morning", "morning", 0.0)
    } else if h >= morn_end && h < aft_start {
        ("morning", "afternoon", smoothstep(morn_end, aft_start, h))
    } else if h >= aft_start && h < aft_end {
        ("afternoon", "afternoon", 0.0)
    } else if h >= aft_end && h < gold_start {
        ("afternoon", "golden", smoothstep(aft_end, gold_start, h))
    } else if h >= gold_start && h < gold_end {
        ("golden", "golden", 0.0)
    } else if h >= gold_end && h < dusk_end {
        ("golden", "night", smoothstep(gold_end, dusk_end, h))
    } else {
        ("night", "night", 0.0)
    };
    PhaseState { phase_a: a.into(), phase_b: b.into(), mix: mix as f32 }
}

pub fn read_host_state(path: &std::path::Path) -> HostState {
    std::fs::read_to_string(path)
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default()
}

/// Read host-state file every 2 s and notify the event loop.
pub fn spawn_host_poller(
    path: std::path::PathBuf,
    shared: std::sync::Arc<std::sync::Mutex<HostState>>,
    proxy: winit::event_loop::EventLoopProxy<crate::UserEvent>,
) {
    std::thread::spawn(move || loop {
        let next = read_host_state(&path);
        if let Ok(mut slot) = shared.lock() {
            *slot = next;
        }
        let _ = proxy.send_event(crate::UserEvent::Wake);
        std::thread::sleep(std::time::Duration::from_millis(2000));
    });
}
