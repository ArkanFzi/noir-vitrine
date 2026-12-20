// Room 3 app: Wayland window, event loop, hit-testing, power guard, actions.
use super::state::*;
use super::telemetry::{self, now_unix, Telemetry};
use super::{desk, oled, pillars, render::LabRenderer};
use crate::core::host_sync::{self, HostState, PhaseState};
use crate::core::input::{hit_quad, quad_to_uv, Quad};
use crate::core::window::{Args, Meta};
use crate::UserEvent;
use anyhow::{anyhow, Context, Result};
use std::io::Write;
use std::net::TcpStream;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use winit::dpi::PhysicalPosition;
use winit::event::{ElementState, Event, KeyEvent, MouseButton, WindowEvent};
use winit::event_loop::{ControlFlow, EventLoopBuilder};
use winit::keyboard::{KeyCode, PhysicalKey};
use winit::platform::wayland::WindowBuilderExtWayland;
use winit::window::{CursorIcon, Window, WindowBuilder};

const PULSE_MS: u64 = 500;

struct LabApp {
    window: Arc<Window>,
    args: Args,
    meta: Meta,
    renderer: LabRenderer,
    host: Arc<Mutex<HostState>>,
    telemetry: Telemetry,
    snapshot: Arc<Mutex<LabSnapshot>>,
    phase: PhaseState,
    mix: f32,
    parallax_tx: f32,
    parallax_ty: f32,
    parallax_x: f32,
    parallax_y: f32,
    last_frame: Instant,
    cursor: PhysicalPosition<f64>,
    alt_down: bool,
    tab: Tab,
    voice_active: bool,
    mic_muted: bool,
    last_mic_drawn: bool,
    sync_active: bool,
    last_sync_drawn: bool,
    sync_until: Instant,
    hover: LabHit,
    last_hover_drawn: LabHit,
    last_tab_drawn: Tab,
    last_voice_drawn: bool,
    last_snapshot: LabSnapshot,
    last_models: Instant,
    host_paused: bool,
    lab_active: bool,
    started_exit: bool,
    t_sec: f32,
    oled_quad: Quad,
    desk_quad: Quad,
    pillar_local_quad: Quad,
    pillar_oci_quad: Quad,
    exit_quad: Quad,
    audio_quad: Quad,
}

impl LabApp {
    fn phase_file(&self, phase: &str) -> String {
        self.meta
            .images
            .get(phase)
            .cloned()
            .unwrap_or_else(|| format!("lab-{phase}.png"))
    }

    fn update_phase(&mut self) {
        let host = self.host.lock().map(|h| h.clone()).unwrap_or_default();
        self.host_paused = host.paused;
        let room = host.room.as_deref().unwrap_or("room3").to_lowercase();
        self.lab_active = matches!(room.as_str(), "room3" | "lab" | "room-3" | "command" | "");
        let phase = host_sync::compute_phase(&host);
        let a = self.phase_file(&phase.phase_a);
        let b = self.phase_file(&phase.phase_b);
        if self.phase.phase_a != phase.phase_a || self.phase.phase_b != phase.phase_b {
            self.phase = phase.clone();
            if let Err(e) = self.renderer.set_phase(&a, &b, phase.mix) {
                log::error!("lab set_phase: {e:#}");
            }
            log::info!("lab fase {} -> {} mix={:.3}", phase.phase_a, phase.phase_b, phase.mix);
            self.window.request_redraw();
        }
        self.mix = phase.mix;
        let should_run = self.lab_active && !self.host_paused;
        if should_run && !self.telemetry.is_running() {
            self.telemetry.start();
            log::info!("lab telemetry mulai (aktif, tidak pause)");
        } else if !should_run && self.telemetry.is_running() {
            self.telemetry.stop();
            log::info!("lab telemetry dihentikan (paused={} active={})", self.host_paused, self.lab_active);
        }
    }

    fn should_run(&self) -> bool {
        self.lab_active && !self.host_paused
    }

    fn update_hover(&mut self) {
        let size = self.window.inner_size();
        let w = size.width.max(1) as f64;
        let h = size.height.max(1) as f64;
        let tx = (-self.parallax_x * 9.0) as f64;
        let ty = (-self.parallax_y * 6.0) as f64;
        let nx = (self.cursor.x - tx) / w;
        let ny = (self.cursor.y - ty) / h;
        let hit = self.hit_at(nx, ny);
        if hit != self.hover {
            self.hover = hit;
            let pointer = !matches!(hit, LabHit::None);
            self.window.set_cursor_icon(if pointer { CursorIcon::Pointer } else { CursorIcon::Default });
            self.window.request_redraw();
        }
    }

    fn hit_at(&self, nx: f64, ny: f64) -> LabHit {
        if let Some((u, v)) = quad_to_uv(&self.oled_quad, nx, ny) {
            if (0.0..=1.0).contains(&u) && (0.0..=1.0).contains(&v) {
                let h = oled::hit(u as f32, v as f32);
                if h != LabHit::None {
                    return h;
                }
            }
        }
        if let Some((u, v)) = quad_to_uv(&self.desk_quad, nx, ny) {
            if (0.0..=1.0).contains(&u) && (0.0..=1.0).contains(&v) {
                let h = desk::hit(u as f32, v as f32);
                if h != LabHit::None {
                    return h;
                }
            }
        }
        if hit_quad(&self.exit_quad, nx, ny) {
            return LabHit::ExitDoor;
        }
        if hit_quad(&self.audio_quad, nx, ny) {
            return LabHit::AudioDoor;
        }
        if hit_quad(&self.pillar_local_quad, nx, ny) {
            return LabHit::PillarLocal;
        }
        if hit_quad(&self.pillar_oci_quad, nx, ny) {
            return LabHit::PillarOci;
        }
        LabHit::None
    }

    fn sync_live(&self) -> bool {
        self.telemetry.sync_active() || Instant::now() < self.sync_until
    }

    fn update_models(&mut self, force: bool) {
        let snap = self.snapshot.lock().map(|s| s.clone()).unwrap_or_default();
        let now = Instant::now();
        let muted = self.telemetry.mic_muted();
        if muted != self.mic_muted {
            self.mic_muted = muted;
            self.voice_active = !muted;
        }
        self.sync_active = self.sync_live();
        let pulse_due = now.duration_since(self.last_models)
            >= if self.sync_active { Duration::from_millis(120) } else { Duration::from_millis(1000) };
        let changed = force
            || snap != self.last_snapshot
            || self.tab != self.last_tab_drawn
            || self.hover != self.last_hover_drawn
            || self.voice_active != self.last_voice_drawn
            || self.mic_muted != self.last_mic_drawn
            || self.sync_active != self.last_sync_drawn;
        if !changed && !pulse_due {
            return;
        }
        let t = now_unix() as f32 + (now.duration_since(self.last_frame).as_secs_f32());
        self.t_sec = t;
        let oled_pix = oled::draw(&snap, self.tab, Some(self.hover), t);
        self.renderer.set_oled(&oled_pix);
        let desk_pix = desk::draw(&snap, self.tab, Some(self.hover), self.voice_active, self.sync_active, t);
        self.renderer.set_desk(&desk_pix);
        let tail_pix = pillars::draw_tail_overlay(t, self.sync_active);
        self.renderer.set_tail_overlay(&tail_pix);
        if force || snap != self.last_snapshot || pulse_due || changed {
            let pl = pillars::draw_local(&snap);
            self.renderer.set_pillar_local(&pl);
            let po = pillars::draw_oci(&snap);
            self.renderer.set_pillar_oci(&po);
        }
        self.last_snapshot = snap;
        self.last_tab_drawn = self.tab;
        self.last_hover_drawn = self.hover;
        self.last_voice_drawn = self.voice_active;
        self.last_mic_drawn = self.mic_muted;
        self.last_sync_drawn = self.sync_active;
        self.last_models = now;
        self.window.request_redraw();
    }

    fn toggle_mic(&mut self) {
        let ok = telemetry::toggle_mic_mute();
        let muted = telemetry::mic_is_muted();
        self.mic_muted = muted;
        self.voice_active = !muted;
        log::info!("lab mic toggle ok={} muted={}", ok, muted);
        self.update_models(true);
    }

    fn apply_hit(&mut self, hit: LabHit) {
        match hit {
            LabHit::OledTab(t) | LabHit::DeskTab(t) => {
                if self.tab != t {
                    self.tab = t;
                    log::info!("lab tab -> {}", t.label());
                    self.update_models(true);
                }
            }
            LabHit::VoiceRing | LabHit::MicMute => self.toggle_mic(),
            LabHit::OpenTower => open_web(WebTarget::Tower),
            LabHit::OpenLangfuse => open_web(WebTarget::Langfuse),
            LabHit::OpenGraphify => open_web(WebTarget::Graphify),
            LabHit::SyncMemory => {
                telemetry::start_memory_sync();
                self.sync_until = Instant::now() + Duration::from_secs(3);
                log::info!("lab sync memory: start shared-memory-sync.service (non-blocking)");
                self.update_models(true);
            }
            _ => {}
        }
    }

    fn step_parallax(&mut self, now: Instant) -> bool {
        let dt = (now - self.last_frame).as_secs_f32().clamp(0.001, 0.1);
        self.last_frame = now;
        let k = 1.0 - (-dt * 6.5).exp();
        self.parallax_x += (self.parallax_tx - self.parallax_x) * k;
        self.parallax_y += (self.parallax_ty - self.parallax_y) * k;
        let work = (self.parallax_tx - self.parallax_x).abs() > 0.002
            || (self.parallax_ty - self.parallax_y).abs() > 0.002;
        if !work {
            self.parallax_x = self.parallax_tx;
            self.parallax_y = self.parallax_ty;
        }
        work
    }

    fn post_room(&self, room: &str) {
        let addr = format!("127.0.0.1:{}", self.args.port);
        if let Ok(mut stream) = TcpStream::connect_timeout(
            &addr.parse().unwrap_or_else(|_| "127.0.0.1:45895".parse().unwrap()),
            Duration::from_millis(300),
        ) {
            let body = format!("{{\"room\":\"{room}\"}}");
            let req = format!(
                "POST /room HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                body.len(),
                body
            );
            let _ = stream.write_all(req.as_bytes());
            let _ = stream.flush();
        }
    }

    fn request_exit(&mut self, reason: &str) {
        if self.started_exit {
            return;
        }
        self.started_exit = true;
        self.telemetry.stop();
        log::info!("lab minta keluar (alasan={reason})");
        self.post_room("room1");
        log::info!("keluar Room 3 -> Room 1 ({reason})");
    }

    fn request_switch(&mut self, room: &str, reason: &str) {
        if self.started_exit {
            return;
        }
        self.started_exit = true;
        self.telemetry.stop();
        log::info!("lab switch_room -> {room} ({reason})");
        self.post_room(room);
    }
}

fn open_web(target: WebTarget) {
    let (env_key, default_port, remote_port, label) = match target {
        WebTarget::Tower => ("VITRINE_TOWER_URL", 18080u16, 8080u16, "tower"),
        WebTarget::Langfuse => ("VITRINE_LANGFUSE_URL", 13300u16, 3300u16, "langfuse"),
        WebTarget::Graphify => {
            let url = std::env::var("VITRINE_GRAPHIFY_URL")
                .ok()
                .filter(|s| !s.trim().is_empty())
                .unwrap_or_else(|| "http://127.0.0.1:8765/graph.html".into());
            log::info!("lab open graphify: {url}");
            if let Err(e) = std::process::Command::new("xdg-open").arg(&url).spawn() {
                log::warn!("lab xdg-open gagal: {e}");
            }
            return;
        }
    };
    let mut url = std::env::var(env_key).ok().filter(|s| !s.trim().is_empty());
    if url.is_none() {
        let home = std::env::var("HOME").unwrap_or_else(|_| ".".into());
        let p = PathBuf::from(home).join(".config/vitrine-oci-exporter/web.json");
        if let Ok(raw) = std::fs::read_to_string(&p) {
            if let Ok(v) = serde_json::from_str::<serde_json::Value>(&raw) {
                url = v.get(label).and_then(|x| x.as_str()).map(|s| s.to_string());
            }
        }
    }
    let url = match url {
        Some(u) => u,
        None => {
            // On-demand SSH local port-forward (no background polling).
            let local = format!("127.0.0.1:{default_port}:127.0.0.1:{remote_port}");
            let status = std::process::Command::new("ssh")
                .args([
                    "-f", "-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
                    "-o", "ServerAliveInterval=30", "-L", &local, "oci-node",
                ])
                .status();
            let tunnel_ok = matches!(status, Ok(s) if s.success());
            let already = std::net::TcpStream::connect_timeout(
                &format!("127.0.0.1:{default_port}").parse().unwrap_or_else(|_| "127.0.0.1:18080".parse().unwrap()),
                Duration::from_millis(250),
            ).is_ok();
            if tunnel_ok || already {
                format!("http://127.0.0.1:{default_port}/")
            } else {
                log::warn!("lab open {label}: ssh tunnel gagal");
                return;
            }
        }
    };
    log::info!("lab open {label}: {url}");
    if let Err(e) = std::process::Command::new("xdg-open").arg(&url).spawn() {
        log::warn!("lab xdg-open gagal: {e}");
    }
}

fn load_quads(meta: &Meta) -> Result<(Quad, Quad, Quad, Quad, Quad, Quad)> {
    let get = |k: &str| meta.surface(k).ok_or_else(|| anyhow!("meta lab surface '{k}' hilang"));
    Ok((
        get("oled")?,
        get("desk_ui")?,
        get("pillar_local")?,
        get("pillar_oci")?,
        get("exit_door")?,
        get("audio_door")?,
    ))
}

fn demo_snapshot() -> LabSnapshot {
    let mut s = LabSnapshot::default();
    s.updated_at = now_unix();
    s.local = LocalNode {
        system: LocalSystem {
            hostname: "arkan-victus".into(),
            cpu_model: "13th Gen Intel(R) Core(TM) i5-13500H".into(),
            cpus: 16,
            load1: 0.84,
            load5: 0.62,
            load15: 0.55,
            ram_total: 16 * 1024 * 1024 * 1024,
            ram_used: (7.4 * 1073741824.0) as u64,
            disk_total: 512 * 1024 * 1024 * 1024,
            disk_used: (210.0 * 1073741824.0) as u64,
            uptime_sec: 3.0 * 3600.0 + 1200.0,
        },
        services: vec![
            LocalService { name: "antigravity-proxy".into(), active: true },
            LocalService { name: "bridge :44044".into(), active: true },
        ],
        tailscale_ip: "100.64.0.1".into(),
        bridge_up: true,
    };
    s.oci = Some(OciSnapshot {
        ts: now_unix() * 1000,
        host: "oci-node".into(),
        system: OciSystem {
            hostname: "oci-node".into(),
            cpu_model: "AMD EPYC 9J14".into(),
            cpus: 4,
            load1: 0.42,
            load5: 0.36,
            load15: 0.30,
            ram_total: (7.7 * 1073741824.0) as u64,
            ram_used: (2.7 * 1073741824.0) as u64,
            disk_total: 96 * 1024 * 1024 * 1024,
            disk_used: 36 * 1024 * 1024 * 1024,
            uptime_sec: 5.0 * 86400.0 + 7200.0,
        },
        docker: vec![
            DockerApp { name: "utbk-2027-tracker".into(), state: "running".into(), healthy: true, containers: 4, running: 4, ports: vec!["3050".into()], image: "ghcr.io/arkanfzi/utbk-2027-tracker-web".into(), status: "Up 3 hours".into() },
            DockerApp { name: "portfolio".into(), state: "running".into(), healthy: true, containers: 3, running: 3, ports: vec!["3060".into()], image: "ghcr.io/arkanfzi/website-porto2-web".into(), status: "Up 2 days".into() },
            DockerApp { name: "pickertime-pb".into(), state: "running".into(), healthy: true, containers: 1, running: 1, ports: vec!["8090".into()], image: "ghcr.io/muchobien/pocketbase".into(), status: "Up 5 days".into() },
            DockerApp { name: "cloudflared".into(), state: "running".into(), healthy: true, containers: 1, running: 1, ports: vec![], image: "cloudflare/cloudflared".into(), status: "Up 5 days".into() },
        ],
        gateway: Gateway {
            active: true,
            state: "running".into(),
            version: "1.0.6".into(),
            default_model: "gemini-4-hydrogen".into(),
            worker_model: "nemotron-3.5-lightning".into(),
            active_children: 0,
            profiles: vec!["default".into(), "friday".into(), "jarvis".into(), "rahela".into()],
            mcp_count: 11,
            mcp_ok: true,
            platforms_ok: 6,
            platforms_total: 6,
        },
        kanban: Kanban { active: 0, todo: 0, doing: 0, done: 0, tasks: vec![] },
        traces: vec![
            Trace { name: "LLM call 3".into(), trace_name: "Hermes turn".into(), model: "gemini-4-hydrogen-medium".into(), latency_ms: 4825, status: "ok".into(), tokens: 27405, start: "2026-12-17T07:04:16Z".into(), kind: "GENERATION".into() },
            Trace { name: "Tool: youtube_set_privacy".into(), trace_name: "Hermes turn".into(), model: "".into(), latency_ms: 1727, status: "ok".into(), tokens: 0, start: "2026-12-17T07:04:14Z".into(), kind: "TOOL".into() },
            Trace { name: "LLM call 2".into(), trace_name: "Hermes turn".into(), model: "gemini-4-hydrogen-medium".into(), latency_ms: 6554, status: "ok".into(), tokens: 26332, start: "2026-12-17T07:04:05Z".into(), kind: "GENERATION".into() },
        ],
        sparkline: Sparkline {
            latency_ms: vec![9200, 8100, 7400, 10145, 6554, 4825],
            tokens: vec![24000, 22000, 25112, 26332, 27405, 26000],
        },
        automation: Automation {
            wyoming_active: true,
            claim_active: true,
            claim_since: "2026-12-09 10:11:11 UTC".into(),
            claim_heartbeat: "2026-12-18T07:04:00Z".into(),
            timers: vec![
                Timer { name: "polaharian-harvester".into(), next: "2026-12-18 08:00:00 UTC".into(), last: "2026-12-18 06:00:00 UTC".into(), active: "active".into() },
                Timer { name: "polaharian-autopilot".into(), next: "2026-12-19 07:00:00 UTC".into(), last: "2026-12-18 07:00:00 UTC".into(), active: "active".into() },
                Timer { name: "polaharian-retro".into(), next: "2026-12-20 01:00:00 UTC".into(), last: "2026-12-13 01:00:01 UTC".into(), active: "active".into() },
                Timer { name: "polaharian-longform".into(), next: "2026-12-20 02:00:00 UTC".into(), last: "-".into(), active: "active".into() },
            ],
        },
    });
    s
}

pub fn export_surfaces(dir: &str) -> Result<()> {
    std::fs::create_dir_all(dir)?;
    let dir = PathBuf::from(dir);
    let snap = demo_snapshot();
    for tab in Tab::ALL {
        let pix = oled::draw(&snap, tab, None, 1.0);
        pix.save_png(dir.join(format!("oled_{}.png", tab.label().to_lowercase())))
            .map_err(|e| anyhow!("simpan oled: {e}"))?;
    }
    desk::draw(&snap, Tab::Overview, None, true, false, 1.0)
        .save_png(dir.join("desk.png"))
        .map_err(|e| anyhow!("simpan desk: {e}"))?;
    pillars::draw_local(&snap)
        .save_png(dir.join("pillar_local.png"))
        .map_err(|e| anyhow!("simpan pillar local: {e}"))?;
    pillars::draw_oci(&snap)
        .save_png(dir.join("pillar_oci.png"))
        .map_err(|e| anyhow!("simpan pillar oci: {e}"))?;
    pillars::draw_tail_overlay(1.2, true)
        .save_png(dir.join("tail_overlay.png"))
        .map_err(|e| anyhow!("simpan tail overlay: {e}"))?;
    log::info!("export lab surfaces ke {}", dir.display());
    Ok(())
}

pub fn render_test(args: &Args, meta: &Meta, out_path: &str) -> Result<()> {
    let mut renderer = LabRenderer::new(None, &args.frames_dir, meta, &args.gpu)?;
    let snap = demo_snapshot();
    let phase = host_sync::compute_phase(&HostState::default());
    let pa = meta.images.get(&phase.phase_a).cloned().unwrap_or_else(|| format!("lab-{}.png", phase.phase_a));
    let pb = meta.images.get(&phase.phase_b).cloned().unwrap_or_else(|| format!("lab-{}.png", phase.phase_b));
    renderer.set_phase(&pa, &pb, 0.0)?;
    renderer.set_oled(&oled::draw(&snap, Tab::Overview, None, 1.0));
    renderer.set_desk(&desk::draw(&snap, Tab::Overview, None, true, false, 1.0));
    renderer.set_tail_overlay(&pillars::draw_tail_overlay(1.0, false));
    renderer.set_pillar_local(&pillars::draw_local(&snap));
    renderer.set_pillar_oci(&pillars::draw_oci(&snap));
    renderer.save_png(std::path::Path::new(out_path), 1920, 1080, 0.0)?;
    log::info!("lab render test tersimpan: {out_path}");
    Ok(())
}

pub fn run(args: Args) -> Result<()> {
    let meta_path = args.frames_dir.join("lab-meta.json");
    let meta = Meta::load(&meta_path).with_context(|| format!("baca meta lab {}", meta_path.display()))?;

    if let Some(pos) = std::env::args().position(|a| a == "--export-lab") {
        let dir = std::env::args().nth(pos + 1).unwrap_or_else(|| "/tmp/lab-surfaces".into());
        return export_surfaces(&dir);
    }
    if let Some(pos) = std::env::args().position(|a| a == "--lab-test-png") {
        let out = std::env::args().nth(pos + 1).unwrap_or_else(|| "/tmp/lab-test.png".into());
        return render_test(&args, &meta, &out);
    }

    let (oled_quad, desk_quad, pillar_local_quad, pillar_oci_quad, exit_quad, audio_quad) = load_quads(&meta)?;
    let event_loop = EventLoopBuilder::<UserEvent>::with_user_event().build()?;
    let proxy = event_loop.create_proxy();
    let monitor = event_loop.primary_monitor().or_else(|| event_loop.available_monitors().next());
    let size = monitor
        .as_ref()
        .map(|m| m.size())
        .unwrap_or(winit::dpi::PhysicalSize::new(1920, 1080));
    let window = Arc::new(
        WindowBuilder::new()
            .with_title("NOIR COMMAND LAB — ROOM 3")
            .with_name("noir-lounge", "noir-lounge")
            .with_decorations(false)
            .with_inner_size(size)
            .build(&event_loop)?,
    );
    let mut renderer = LabRenderer::new(Some(window.clone()), &args.frames_dir, &meta, &args.gpu)?;
    let host_shared = Arc::new(Mutex::new(host_sync::read_host_state(&args.state_file)));
    host_sync::spawn_host_poller(args.state_file.clone(), host_shared.clone(), proxy.clone());
    let telemetry = Telemetry::new(proxy.clone());
    let snapshot = telemetry.snapshot();
    let mic_muted = telemetry.mic_muted();
    let initial_phase = host_sync::compute_phase(&host_shared.lock().map(|h| h.clone()).unwrap_or_default());
    let mut app = LabApp {
        window,
        args,
        meta,
        renderer,
        host: host_shared,
        telemetry,
        snapshot,
        phase: PhaseState { phase_a: String::new(), phase_b: String::new(), mix: 0.0 },
        mix: initial_phase.mix,
        parallax_tx: 0.0,
        parallax_ty: 0.0,
        parallax_x: 0.0,
        parallax_y: 0.0,
        last_frame: Instant::now(),
        cursor: PhysicalPosition::new(0.0, 0.0),
        alt_down: false,
        tab: Tab::Overview,
        voice_active: !mic_muted,
        mic_muted,
        last_mic_drawn: mic_muted,
        sync_active: false,
        last_sync_drawn: false,
        sync_until: Instant::now() - Duration::from_secs(1),
        hover: LabHit::None,
        last_hover_drawn: LabHit::None,
        last_tab_drawn: Tab::Overview,
        last_voice_drawn: !mic_muted,
        last_snapshot: LabSnapshot::default(),
        last_models: Instant::now() - Duration::from_secs(2),
        host_paused: false,
        lab_active: true,
        started_exit: false,
        t_sec: 0.0,
        oled_quad,
        desk_quad,
        pillar_local_quad,
        pillar_oci_quad,
        exit_quad,
        audio_quad,
    };
    app.update_phase();
    app.update_models(true);
    app.window.request_redraw();
    let shot_deadline = app.args.shot_path.as_ref().map(|_| Instant::now() + Duration::from_secs(4));

    event_loop.run(move |event, elwt| {
        elwt.set_control_flow(ControlFlow::Wait);
        match event {
            Event::WindowEvent { event, .. } => match event {
                WindowEvent::CloseRequested => {
                    app.request_exit("close-requested");
                    elwt.exit();
                }
                WindowEvent::Resized(size) => {
                    log::info!("lab resize {}x{}", size.width, size.height);
                    app.renderer.resize(size.width, size.height);
                    app.window.request_redraw();
                }
                WindowEvent::CursorMoved { position, .. } => {
                    let size = app.window.inner_size();
                    let w = size.width.max(1) as f64;
                    let h = size.height.max(1) as f64;
                    app.cursor = position;
                    app.parallax_tx = ((position.x / w) * 2.0 - 1.0) as f32;
                    app.parallax_ty = ((position.y / h) * 2.0 - 1.0) as f32;
                    app.update_hover();
                    app.window.request_redraw();
                }
                WindowEvent::CursorLeft { .. } => {
                    app.parallax_tx = 0.0;
                    app.parallax_ty = 0.0;
                    if app.hover != LabHit::None {
                        app.hover = LabHit::None;
                        app.window.set_cursor_icon(CursorIcon::Default);
                    }
                    app.window.request_redraw();
                }
                WindowEvent::MouseInput { state: ElementState::Pressed, button: MouseButton::Left, .. } => {
                    let hit = app.hover;
                    match hit {
                        LabHit::ExitDoor => {
                            app.request_exit("klik-pintu");
                            elwt.exit();
                        }
                        LabHit::AudioDoor => {
                            app.request_switch("room2", "klik-audio-lounge");
                            elwt.exit();
                        }
                        LabHit::None | LabHit::PillarLocal | LabHit::PillarOci => {}
                        other => app.apply_hit(other),
                    }
                }
                WindowEvent::ModifiersChanged(mods) => {
                    app.alt_down = mods.state().alt_key();
                }
                WindowEvent::KeyboardInput { event: KeyEvent { physical_key, state: ElementState::Pressed, .. }, .. } => {
                    match physical_key {
                        PhysicalKey::Code(KeyCode::Escape) => {
                            app.request_exit("esc");
                            elwt.exit();
                        }
                        PhysicalKey::Code(KeyCode::KeyG) if app.alt_down => {
                            app.request_exit("alt+g");
                            elwt.exit();
                        }
                        PhysicalKey::Code(KeyCode::Tab) => {
                            let idx = Tab::ALL.iter().position(|t| *t == app.tab).unwrap_or(0);
                            app.tab = Tab::ALL[(idx + 1) % Tab::ALL.len()];
                            app.update_models(true);
                        }
                        _ => {}
                    }
                }
                WindowEvent::RedrawRequested => {
                    app.update_phase();
                    if !app.should_run() && app.args.shot_path.is_none() {
                        return;
                    }
                    app.update_models(false);
                    let now = Instant::now();
                    let moving = app.step_parallax(now);
                    if moving {
                        app.update_hover();
                    }
                    let (px, py) = (-app.parallax_x * 9.0, -app.parallax_y * 6.0);
                    app.renderer.set_parallax(px, py);
                    let size = app.window.inner_size();
                    if let Err(e) = app.renderer.render(size.width, size.height, app.mix) {
                        log::error!("lab render: {e:#}");
                    }
                }
                _ => {}
            },
            Event::UserEvent(UserEvent::Wake) => {
                app.update_phase();
                if app.should_run() || app.args.shot_path.is_some() {
                    app.update_models(false);
                    app.window.request_redraw();
                }
            }
            Event::UserEvent(UserEvent::Frame) => {
                if app.should_run() {
                    app.window.request_redraw();
                }
            }
            Event::AboutToWait => {
                let now = Instant::now();
                if let (Some(path), Some(deadline)) = (app.args.shot_path.clone(), shot_deadline) {
                    if now >= deadline {
                        app.update_phase();
                        app.update_models(true);
                        let (px, py) = (-app.parallax_x * 9.0, -app.parallax_y * 6.0);
                        app.renderer.set_parallax(px, py);
                        match app.renderer.save_png(&path, 1920, 1080, app.mix) {
                            Ok(()) => log::info!("lab screenshot tersimpan: {}", path.display()),
                            Err(e) => log::error!("lab screenshot gagal: {e:#}"),
                        }
                        app.telemetry.stop();
                        elwt.exit();
                        return;
                    } else if deadline < now + Duration::from_millis(50) {
                        elwt.set_control_flow(ControlFlow::WaitUntil(deadline));
                    }
                }
                if app.should_run() {
                    let pulse_ms = if app.sync_live() { 120 } else { PULSE_MS };
                    elwt.set_control_flow(ControlFlow::WaitUntil(now + Duration::from_millis(pulse_ms)));
                }
            }
            _ => {}
        }
    })?;
    Ok(())
}
