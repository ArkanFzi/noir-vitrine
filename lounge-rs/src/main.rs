// noir-lounge-rs — native compositor for Room 2 (Audio Lounge) and Room 3 (Command Lab).
mod core;
mod rooms;

pub use core::UserEvent;
use core::compositor::Renderer;
use core::host_sync::{self, HostState, PhaseState};
use core::input::{hit_quad, quad_to_uv, Quad};
use core::window::{Args, Meta};
use rooms::lounge::{bridge, lyrics, mv};
use rooms::lounge::bridge::{now_unix, ArtImage, BridgeShared};
use rooms::lounge::lyrics::{build_lyrics_model, LyricsModel};
use rooms::lounge::surfaces::{
    draw_exit_hover, draw_lyrics, draw_table, draw_table_cached, draw_tv_ui, hit_table_uv,
    TableCache, TableHit, TableModel, TvMode, TvUiModel,
};
use serde_json::json;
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

const RENDER_STEP_MS: u64 = 80;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum DragKind {
    Seek,
    Volume,
}

struct DragState {
    kind: DragKind,
    last_sent: Instant,
}

struct App {
    window: Arc<Window>,
    args: Args,
    meta: Meta,
    renderer: Renderer,
    exit_quad: Quad,
    table_quad: Quad,
    bridge: Arc<Mutex<BridgeShared>>,
    host: Arc<Mutex<HostState>>,
    mv: mv::MvPlayer,
    phase: PhaseState,
    mix: f32,
    parallax_tx: f32,
    parallax_ty: f32,
    parallax_x: f32,
    parallax_y: f32,
    last_frame: Instant,
    cursor: PhysicalPosition<f64>,
    alt_down: bool,
    exit_hover: bool,
    exit_hover_alpha: f32,
    last_hover_step: Instant,
    table_hover: Option<TableHit>,
    drag: Option<DragState>,
    active_url: String,
    active_preview: bool,
    last_seek_check: Instant,
    last_seek_at: Instant,
    started_exit: bool,
    models_dirty: bool,
    last_model_update: Instant,
    art_version: u64,
    art: Option<ArtImage>,
    last_lyrics: Option<LyricsModel>,
    last_table: Option<TableModel>,
    last_tv_ui: Option<TvUiModel>,
    mv_want: bool,
    mv_failed: bool,
    mv_first_sync_done: bool,
    host_paused: bool,
    table_cache: TableCache,
}

impl App {
    fn phase_file(&self, phase: &str) -> String {
        self.meta
            .images
            .get(phase)
            .cloned()
            .unwrap_or_else(|| format!("lounge-{phase}.png"))
    }

    fn update_phase(&mut self) {
        let host = self.host.lock().map(|h| h.clone()).unwrap_or_default();
        self.host_paused = host.paused;
        let phase = host_sync::compute_phase(&host);
        let a = self.phase_file(&phase.phase_a);
        let b = self.phase_file(&phase.phase_b);
        if self.phase.phase_a != phase.phase_a || self.phase.phase_b != phase.phase_b {
            self.phase = phase.clone();
            if let Err(e) = self.renderer.set_phase(&a, &b, phase.mix) {
                log::error!("set_phase: {e:#}");
            }
            log::info!("fase {} -> {} mix={:.3}", phase.phase_a, phase.phase_b, phase.mix);
            self.window.request_redraw();
        }
        self.mix = phase.mix;
    }

    fn update_mv(&mut self) {
        let (pb, mv) = {
            let s = match self.bridge.lock() {
                Ok(s) => s,
                Err(_) => return,
            };
            (s.playback.clone(), s.mv.clone())
        };
        let now = now_unix();
        let full_url = if mv.available && !mv.url.is_empty() {
            format!("{}{}", self.args.bridge_http, mv.url)
        } else {
            String::new()
        };
        let want = !full_url.is_empty() && pb.playing;
        let is_preview = mv.source == "itunes_preview" || mv.kind == "preview";
        if want && full_url != self.active_url {
            self.active_url = full_url.clone();
            self.active_preview = is_preview;
            let target_ms = if is_preview {
                0.0
            } else {
                (pb.current_pos_ms(now) + mv.intro_offset_sec * 1000.0).max(0.0)
            };
            log::info!("MV mulai ({}): {full_url}", if is_preview { "preview-loop" } else { "film" });
            self.mv.start(&full_url, target_ms, is_preview);
            self.last_seek_at = Instant::now();
            self.mv_first_sync_done = false;
            self.last_seek_check = Instant::now() - Duration::from_secs(1);
        } else if want && self.active_url == full_url && !self.active_preview {
            let (active, pos) = self
                .mv
                .status
                .lock()
                .map(|s| (s.active, s.position_ms))
                .unwrap_or((false, 0.0));
            // Pemeriksaan sinkronisasi: segera setelah pipeline aktif (kompensasi
            // waktu preroll/start), lalu tiap ~350 ms dengan ambang ketat.
            let due = if !self.mv_first_sync_done {
                active
            } else {
                self.last_seek_check.elapsed() >= Duration::from_millis(350)
            };
            if due {
                self.last_seek_check = Instant::now();
                let target_ms = (pb.current_pos_ms(now) + mv.intro_offset_sec * 1000.0).max(0.0);
                let drift = pos - target_ms;
                let threshold = if self.mv_first_sync_done { 300.0 } else { 150.0 };
                let cooldown_ok = !self.mv_first_sync_done
                    || self.last_seek_at.elapsed() >= Duration::from_millis(1200);
                log::debug!("MV pos={:.0} target={:.0} active={} drift={:.0}", pos, target_ms, active, drift);
                if active && drift.abs() > threshold && cooldown_ok {
                    log::info!(
                        "seek koreksi MV{}: pos={:.0} target={:.0} drift={:.0}",
                        if self.mv_first_sync_done { "" } else { " awal" },
                        pos,
                        target_ms,
                        drift
                    );
                    self.mv.seek(target_ms);
                    self.last_seek_at = Instant::now();
                }
                if active {
                    self.mv_first_sync_done = true;
                }
            }
        } else if !want && !self.active_url.is_empty() {
            log::info!("MV stop");
            self.active_url.clear();
            self.mv.stop();
            self.renderer.clear_video();
        }
        self.mv_want = want;
        let failed = want && self.mv.status.lock().map(|s| s.failed).unwrap_or(false);
        self.mv_failed = failed;
        // Ambil frame terbaru dari appsink.
        let frame = self.mv.latest.lock().ok().and_then(|mut g| g.take());
        if let Some(f) = frame {
            self.renderer.set_video_frame(&f);
            self.window.request_redraw();
        }
        self.update_hover();
    }

    /// Compute overlay table models, draw surfaces and upload them when changed.
    /// Returns true if anything redrew.
    fn update_models(&mut self, force: bool) -> bool {
        let now = now_unix();
        let (
            pb,
            lyrics,
            lyrics_status,
            fft,
            art_ver,
            art_opt,
            host_paused,
        ) = {
            let b = match self.bridge.lock() {
                Ok(b) => b,
                Err(_) => return false,
            };
            let hp = self.host.lock().map(|h| h.paused).unwrap_or(false);
            let art_changed = b.art_version != self.art_version;
            (
                b.playback.clone(),
                b.lyrics.clone(),
                b.lyrics_status.clone(),
                b.fft,
                b.art_version,
                if art_changed { b.art.clone() } else { None },
                hp,
            )
        };
        let mut changed = force;
        if art_ver != self.art_version {
            self.art_version = art_ver;
            self.art = art_opt;
            self.renderer.set_kb_art(self.art.as_ref());
            changed = true;
        }

        let anim_playing = pb.playing && !host_paused;
        let t_sec = if anim_playing { now as f32 } else { 0.0 };
        let pos_ms = pb.current_pos_ms(now);
        let has_track = !pb.title.is_empty() || !pb.artist.is_empty();
        let table = TableModel {
            title: if has_track {
                if pb.title.is_empty() { "UNKNOWN TITLE".into() } else { pb.title.clone() }
            } else {
                "AWAITING SIGNAL".into()
            },
            artist: if has_track {
                if pb.artist.is_empty() { "UNKNOWN ARTIST".into() } else { pb.artist.clone() }
            } else {
                "SPOTIFY · MPRIS BRIDGE".into()
            },
            album: String::new(),
            elapsed_ms: pos_ms,
            total_ms: pb.length_ms,
            progress_ratio: if pb.length_ms > 0.0 {
                (pos_ms / pb.length_ms).clamp(0.0, 1.0) as f32
            } else {
                0.0
            },
            volume: pb.volume.clamp(0.0, 1.0) as f32,
            playing: pb.playing,
            fft,
            art_key: art_ver.to_string(),
            t_sec,
        };
        let lyrics_model = build_lyrics_model(
            &lyrics,
            &lyrics_status,
            pos_ms,
            pb.length_ms,
            pb.playing,
        );
        let video_wanted = self.mv_want && !self.mv_failed;
        let mode = if !has_track {
            TvMode::Standby
        } else if video_wanted {
            TvMode::Video
        } else {
            TvMode::KenBurns
        };
        let tv_title = if has_track {
            if pb.title.is_empty() { "UNKNOWN TITLE".into() } else { pb.title.clone() }
        } else {
            "AWAITING SIGNAL".into()
        };
        let tv_artist = if has_track {
            if pb.artist.is_empty() { "UNKNOWN ARTIST".into() } else { pb.artist.clone() }
        } else {
            "SPOTIFY · MPRIS BRIDGE".into()
        };
        let tv_ui = TvUiModel {
            mode,
            title: tv_title,
            artist: tv_artist,
            album: pb.album.clone(),
            art_key: art_ver.to_string(),
        };

        self.renderer.set_tv_mode(mode);
        self.renderer.tv_active = video_wanted;

        let lyrics_changed = force || self.last_lyrics.as_ref() != Some(&lyrics_model);
        if lyrics_changed {
            let pix = draw_lyrics(&lyrics_model);
            self.renderer.set_lyrics_pixmap(&pix);
            self.last_lyrics = Some(lyrics_model);
            changed = true;
        }
        let table_changed = force || self.last_table.as_ref() != Some(&table);
        if table_changed {
            let pix = draw_table_cached(&mut self.table_cache, &table, self.art.as_ref());
            self.renderer.set_table_pixmap(&pix);
            self.last_table = Some(table);
            changed = true;
        }
        let tv_changed = force || self.last_tv_ui.as_ref() != Some(&tv_ui);
        if tv_changed {
            let pix = draw_tv_ui(&tv_ui, self.art.as_ref());
            self.renderer.set_tv_ui_pixmap(&pix);
            self.last_tv_ui = Some(tv_ui);
            changed = true;
        }

        // Ambient glow (tube + vinyl glint), matching updateAmbientFx(tSec).
        let mut low = 0.0f32;
        if pb.playing {
            let n = 10.min(fft.len());
            let mut sum = 0.0f32;
            for v in fft.iter().take(n) {
                sum += *v;
            }
            low = sum / n.max(1) as f32;
        }
        let tube = 0.24 + low * 0.42 + 0.05 * (t_sec * 1.7).sin();
        let vinyl = 0.24 + low * 0.36 + 0.10 * (t_sec * 0.9).sin().abs();
        self.renderer.set_ambient(tube, vinyl);

        if changed {
            self.window.request_redraw();
        }
        changed
    }

    fn compute_table_hit(&self) -> Option<TableHit> {
        let size = self.window.inner_size();
        let w = size.width.max(1) as f64;
        let h = size.height.max(1) as f64;
        let tx = (-self.parallax_x * 9.0) as f64;
        let ty = (-self.parallax_y * 6.0) as f64;
        let nx = (self.cursor.x - tx) / w;
        let ny = (self.cursor.y - ty) / h;
        let (u, v) = quad_to_uv(&self.table_quad, nx, ny)?;
        hit_table_uv(u as f32, v as f32)
    }

    fn update_hover(&mut self) {
        let size = self.window.inner_size();
        let w = size.width.max(1) as f64;
        let h = size.height.max(1) as f64;
        let tx = (-self.parallax_x * 9.0) as f64;
        let ty = (-self.parallax_y * 6.0) as f64;
        let nx = (self.cursor.x - tx) / w;
        let ny = (self.cursor.y - ty) / h;
        let over_exit = hit_quad(&self.exit_quad, nx, ny);
        let over_table = self.compute_table_hit();
        let pointer = over_exit || over_table.is_some();
        if over_exit != self.exit_hover || over_table != self.table_hover {
            self.exit_hover = over_exit;
            self.table_hover = over_table;
            self.last_hover_step = Instant::now();
            self.window.set_cursor_icon(if pointer { CursorIcon::Pointer } else { CursorIcon::Default });
            self.window.request_redraw();
        }
    }

    fn apply_table_hit(&mut self, hit: TableHit) {
        let total_ms = self
            .bridge
            .lock()
            .map(|s| s.playback.length_ms)
            .unwrap_or(0.0);
        let cmd = match hit {
            TableHit::Prev => json!({"type": "command", "action": "previous"}),
            TableHit::Play => json!({"type": "command", "action": "play_pause"}),
            TableHit::Next => json!({"type": "command", "action": "next"}),
            TableHit::Seek(r) => {
                if total_ms > 0.0 {
                    json!({"type": "command", "action": "seek", "positionMs": (r as f64 * total_ms).round() as i64})
                } else {
                    return;
                }
            }
            TableHit::Volume(r) => {
                if let Ok(mut s) = self.bridge.lock() {
                    s.playback.volume = r as f64;
                }
                self.models_dirty = true;
                json!({"type": "command", "action": "set_volume", "volume": r})
            }
        };
        if let Ok(mut s) = self.bridge.lock() {
            s.pending_commands.push(cmd);
        }
        self.models_dirty = true;
        self.window.request_redraw();
    }

    fn current_parallax_px(&self) -> (f32, f32) {
        (-self.parallax_x * 9.0, -self.parallax_y * 6.0)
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

    fn is_anim_playing(&self) -> bool {
        let playing = self.bridge.lock().map(|s| s.playback.playing).unwrap_or(false);
        let paused = self.host.lock().map(|h| h.paused).unwrap_or(false);
        playing && !paused
    }

    fn request_exit(&mut self, reason: &str) {
        if self.started_exit {
            return;
        }
        self.started_exit = true;
        log::info!("minta keluar (alasan={reason})");
        self.mv.stop_blocking();
        self.renderer.clear_video();
        let addr = format!("127.0.0.1:{}", self.args.port);
        if let Ok(mut stream) = TcpStream::connect_timeout(
            &addr.parse().unwrap_or_else(|_| "127.0.0.1:45895".parse().unwrap()),
            Duration::from_millis(300),
        ) {
            let body = "{\"room\":\"room1\"}";
            let req = format!(
                "POST /room HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                body.len(),
                body
            );
            let _ = stream.write_all(req.as_bytes());
            let _ = stream.flush();
        }
        log::info!("keluar Room 2 -> Room 1 ({reason})");
    }
}

/// Offscreen surface export for QA (does not open a window).
fn export_surfaces(dir: &str) -> anyhow::Result<()> {
    use lyrics::LyricLine;
    std::fs::create_dir_all(dir)?;
    let dir = PathBuf::from(dir);
    let lines: Vec<LyricLine> = vec![
        ("Neon di kaca, hujan di belakang", 1000.0),
        ("Lampu kuning menari pelan", 5000.0),
        ("Kita duduk di kursi tua ini", 9000.0),
        ("Menyimak nada yang tak pernah habis", 13000.0),
        ("Dan malam terus bernyanyi", 17000.0),
    ]
    .into_iter()
    .map(|(t, ms)| LyricLine { time_ms: ms, text: t.into() })
    .collect();
    let lm = build_lyrics_model(&lines, "SYNCED", 9000.0, 200000.0, true);
    draw_lyrics(&lm).save_png(dir.join("lyrics.png"))?;
    let lm2 = build_lyrics_model(&[], "NOT_FOUND", 0.0, 0.0, false);
    draw_lyrics(&lm2).save_png(dir.join("lyrics_notfound.png"))?;
    let table = TableModel {
        title: "Midnight Reverie (Extended Mix)".into(),
        artist: "The Velvet Static".into(),
        album: "After Hours".into(),
        elapsed_ms: 92000.0,
        total_ms: 245000.0,
        progress_ratio: 92000.0 / 245000.0,
        volume: 0.68,
        playing: true,
        fft: std::array::from_fn(|i| {
            ((i as f32 * 0.37).sin() * 0.35 + 0.45).clamp(0.0, 1.0)
        }),
        art_key: "demo".into(),
        t_sec: 12.5,
    };
    draw_table(&table, None).save_png(dir.join("table.png"))?;
    let mut t_idle = table.clone();
    t_idle.title = "AWAITING SIGNAL".into();
    t_idle.artist = "SPOTIFY · MPRIS BRIDGE".into();
    t_idle.playing = false;
    t_idle.progress_ratio = 0.0;
    t_idle.elapsed_ms = 0.0;
    t_idle.total_ms = 0.0;
    t_idle.volume = 0.0;
    draw_table(&t_idle, None).save_png(dir.join("table_idle.png"))?;
    let tv = TvUiModel {
        mode: TvMode::KenBurns,
        title: "Midnight Reverie (Extended Mix)".into(),
        artist: "The Velvet Static".into(),
        album: "After Hours · 2026".into(),
        art_key: "demo".into(),
    };
    draw_tv_ui(&tv, None).save_png(dir.join("tv_kenburns.png"))?;
    let tv_standby = TvUiModel { mode: TvMode::Standby, ..Default::default() };
    draw_tv_ui(&tv_standby, None).save_png(dir.join("tv_standby.png"))?;
    log::info!("export surfaces ke {}", dir.display());
    Ok(())
}

fn main() -> anyhow::Result<()> {
    env_logger::Builder::from_env(env_logger::Env::default().default_filter_or("info"))
        .format_timestamp_millis()
        .init();
    let args = Args::parse();
    if args.room == "lab" {
        return rooms::lab::app::run(args);
    }
    if let Some(pos) = std::env::args().position(|a| a == "--export-surfaces") {
        let dir = std::env::args().nth(pos + 1).unwrap_or_else(|| "/tmp/lounge-surfaces".into());
        return export_surfaces(&dir);
    }
    let meta_path = args.frames_dir.join("lounge-meta.json");
    let meta = Meta::load(&meta_path)?;
    let exit_quad: Quad = meta.surface("exit_door").unwrap_or([
        [0.108391, 0.278541],
        [0.189887, 0.292032],
        [0.203902, 0.662915],
        [0.128922, 0.70951],
    ]);
    let table_quad: Quad = meta.surface("coffee_table_ui").ok_or_else(|| {
        anyhow::anyhow!("meta coffee_table_ui hilang")
    })?;

    // Headless full-composite render test (wgpu offscreen, tanpa window).
    if let Some(pos) = std::env::args().position(|a| a == "--render-test") {
        let out_path = std::env::args()
            .nth(pos + 1)
            .unwrap_or_else(|| "/tmp/lounge-render-test.png".into());
        let art_arg = std::env::args().nth(pos + 2);
        let mut renderer = Renderer::new(None, &args.frames_dir, &meta, &args.gpu)?;
        let phase = host_sync::compute_phase(&HostState::default());
        let pa = meta
            .images
            .get(&phase.phase_a)
            .cloned()
            .unwrap_or_else(|| format!("lounge-{}.png", phase.phase_a));
        let pb_img = meta
            .images
            .get(&phase.phase_b)
            .cloned()
            .unwrap_or_else(|| format!("lounge-{}.png", phase.phase_b));
        renderer.set_phase(&pa, &pb_img, 0.0)?;
        let art = art_arg.as_ref().and_then(|p| {
            let img = image::open(p).ok()?.to_rgba8();
            Some(ArtImage {
                width: img.width() as usize,
                height: img.height() as usize,
                rgba: img.into_raw(),
            })
        });
        if let Some(a) = &art {
            renderer.set_kb_art(Some(a));
        }
        use lyrics::LyricLine;
        let lines: Vec<LyricLine> = vec![
            ("Neon di kaca, hujan di belakang", 1000.0),
            ("Lampu kuning menari pelan", 5000.0),
            ("Kita duduk di kursi tua ini", 9000.0),
            ("Menyimak nada yang tak pernah habis", 13000.0),
            ("Dan malam terus bernyanyi", 17000.0),
        ]
        .into_iter()
        .map(|(t, ms)| LyricLine { time_ms: ms, text: t.into() })
        .collect();
        let lm = build_lyrics_model(&lines, "SYNCED", 9000.0, 200000.0, true);
        let table = TableModel {
            title: "Midnight Reverie (Extended Mix)".into(),
            artist: "The Velvet Static".into(),
            album: "After Hours · 2026".into(),
            elapsed_ms: 92000.0,
            total_ms: 245000.0,
            progress_ratio: 92000.0 / 245000.0,
            volume: 0.68,
            playing: true,
            fft: std::array::from_fn(|i| ((i as f32 * 0.37).sin() * 0.35 + 0.45).clamp(0.0, 1.0)),
            art_key: "demo".into(),
            t_sec: 12.5,
        };
        let tv = TvUiModel {
            mode: TvMode::KenBurns,
            title: "Midnight Reverie (Extended Mix)".into(),
            artist: "The Velvet Static".into(),
            album: "After Hours · 2026".into(),
            art_key: "demo".into(),
        };
        renderer.set_lyrics_pixmap(&draw_lyrics(&lm));
        renderer.set_table_pixmap(&draw_table(&table, art.as_ref()));
        renderer.set_tv_mode(TvMode::KenBurns);
        renderer.tv_active = false;
        renderer.set_tv_ui_pixmap(&draw_tv_ui(&tv, art.as_ref()));
        renderer.set_ambient(0.32, 0.48);
        if std::env::var("RENDER_EXIT_HOVER").ok().as_deref() == Some("1") {
            renderer.set_exit_hover_pixmap(&draw_exit_hover());
            renderer.set_exit_hover_opacity(1.0);
        }
        renderer.save_png(std::path::Path::new(&out_path), 1920, 1080, 0.0)?;
        log::info!("render test tersimpan: {out_path}");
        return Ok(());
    }

    let event_loop = EventLoopBuilder::<UserEvent>::with_user_event().build()?;
    let proxy = event_loop.create_proxy();
    if let Some(pos) = std::env::args().position(|a| a == "--probe") {
        let url = std::env::args().nth(pos + 1).unwrap_or_default();
        let start_ms: f64 = std::env::args()
            .nth(pos + 2)
            .and_then(|s| s.parse().ok())
            .unwrap_or(0.0);
        let secs: u64 = std::env::args()
            .nth(pos + 3)
            .and_then(|s| s.parse().ok())
            .unwrap_or(5);
        let seek_ms: Option<f64> = std::env::var("PROBE_SEEK_MS")
            .ok()
            .and_then(|s| s.parse().ok());
        let player = mv::MvPlayer::new(&args.gpu, proxy);
        player.start(&url, start_ms, false);
        for i in 1..=secs {
            std::thread::sleep(Duration::from_secs(1));
            if i == 4 {
                if let Some(ms) = seek_ms {
                    log::info!("PROBE minta seek {ms:.0}");
                    player.seek(ms);
                }
            }
            let st = player.status.lock().map(|s| s.clone()).unwrap_or_default();
            let frame = player.latest.lock().ok().and_then(|f| {
                f.as_ref().map(|v| (v.width, v.height))
            });
            log::info!(
                "PROBE pos={:.0} target_start={:.0} active={} failed={} frame={:?}",
                st.position_ms,
                start_ms,
                st.active,
                st.failed,
                frame
            );
        }
        player.stop_blocking();
        return Ok(());
    }
    let monitor = event_loop
        .primary_monitor()
        .or_else(|| event_loop.available_monitors().next());
    let size = monitor
        .as_ref()
        .map(|m| m.size())
        .unwrap_or(winit::dpi::PhysicalSize::new(1920, 1080));
    let window = Arc::new(
        WindowBuilder::new()
            .with_title("NOIR LOUNGE — ROOM 2")
            .with_name("noir-lounge", "noir-lounge")
            .with_decorations(false)
            .with_inner_size(size)
            .build(&event_loop)?,
    );
    let mut renderer = Renderer::new(Some(window.clone()), &args.frames_dir, &meta, &args.gpu)?;
    renderer.set_exit_hover_pixmap(&draw_exit_hover());

    let host_shared = Arc::new(Mutex::new(host_sync::read_host_state(&args.state_file)));
    let bridge_shared = Arc::new(Mutex::new(BridgeShared::default()));
    host_sync::spawn_host_poller(
        args.state_file.clone(),
        host_shared.clone(),
        proxy.clone(),
    );
    bridge::spawn_bridge(
        bridge_shared.clone(),
        args.bridge_http.clone(),
        args.bridge_ws.clone(),
        proxy.clone(),
    );
    let mv_player = mv::MvPlayer::new(&args.gpu, proxy.clone());

    let initial_phase = host_sync::compute_phase(&host_shared.lock().map(|h| h.clone()).unwrap_or_default());
    let mut app = App {
        window,
        args,
        meta,
        renderer,
        exit_quad,
        table_quad,
        bridge: bridge_shared,
        host: host_shared,
        mv: mv_player,
        phase: PhaseState { phase_a: String::new(), phase_b: String::new(), mix: 0.0 },
        mix: initial_phase.mix,
        parallax_tx: 0.0,
        parallax_ty: 0.0,
        parallax_x: 0.0,
        parallax_y: 0.0,
        last_frame: Instant::now(),
        cursor: PhysicalPosition::new(0.0, 0.0),
        alt_down: false,
        exit_hover: false,
        exit_hover_alpha: 0.0,
        last_hover_step: Instant::now(),
        table_hover: None,
        drag: None,
        active_url: String::new(),
        active_preview: false,
        last_seek_check: Instant::now(),
        last_seek_at: Instant::now(),
        started_exit: false,
        models_dirty: true,
        last_model_update: Instant::now() - Duration::from_secs(1),
        art_version: 0,
        art: None,
        last_lyrics: None,
        last_table: None,
        last_tv_ui: None,
        mv_want: false,
        mv_failed: false,
        mv_first_sync_done: false,
        host_paused: false,
        table_cache: TableCache::new(),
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
                    log::info!("resize {}x{}", size.width, size.height);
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
                    if let Some(drag) = &app.drag {
                        let hit = app.compute_table_hit();
                        let kind = drag.kind;
                        let due = match kind {
                            DragKind::Volume => true,
                            DragKind::Seek => drag.last_sent.elapsed() >= Duration::from_millis(90),
                        };
                        if due {
                            if let Some(h) = hit {
                                match (kind, h) {
                                    (DragKind::Seek, TableHit::Seek(_))
                                    | (DragKind::Volume, TableHit::Volume(_)) => {
                                        app.apply_table_hit(h);
                                        if let Some(d) = &mut app.drag {
                                            d.last_sent = Instant::now();
                                        }
                                    }
                                    _ => {}
                                }
                            }
                        }
                    }
                    app.window.request_redraw();
                }
                WindowEvent::CursorLeft { .. } => {
                    app.parallax_tx = 0.0;
                    app.parallax_ty = 0.0;
                    if app.exit_hover || app.table_hover.is_some() {
                        app.exit_hover = false;
                        app.table_hover = None;
                        app.last_hover_step = Instant::now();
                        app.window.set_cursor_icon(CursorIcon::Default);
                    }
                    app.window.request_redraw();
                }
                WindowEvent::MouseInput { state: ElementState::Pressed, button: MouseButton::Left, .. } => {
                    if let Some(hit) = app.table_hover {
                        if matches!(hit, TableHit::Seek(_) | TableHit::Volume(_)) {
                            let kind = match hit {
                                TableHit::Volume(_) => DragKind::Volume,
                                _ => DragKind::Seek,
                            };
                            app.drag = Some(DragState { kind, last_sent: Instant::now() });
                        }
                        app.apply_table_hit(hit);
                    } else if app.exit_hover {
                        app.request_exit("klik-pintu");
                        elwt.exit();
                    }
                }
                WindowEvent::MouseInput { state: ElementState::Released, button: MouseButton::Left, .. } => {
                    app.drag = None;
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
                        _ => {}
                    }
                }
                WindowEvent::RedrawRequested => {
                    app.update_phase();
                    // Saat host paused (Room 2 tertutup jendela lain/layar terkunci),
                    // jangan render atau upload frame; hemat CPU sampai state berubah.
                    if app.host_paused && app.args.shot_path.is_none() {
                        return;
                    }
                    app.update_mv();
                    let now = Instant::now();
                    let anim = app.is_anim_playing();
                    let elapsed = now.duration_since(app.last_model_update);
                    let due = if anim {
                        elapsed >= Duration::from_millis(RENDER_STEP_MS)
                    } else {
                        app.models_dirty
                    };
                    if due {
                        app.update_models(false);
                        app.models_dirty = false;
                        app.last_model_update = Instant::now();
                    }
                    let moving = app.step_parallax(now);
                    if moving {
                        app.update_hover();
                    }
                    let (px, py) = app.current_parallax_px();
                    app.renderer.set_parallax(px, py);
                    // Animasi hover pintu (~0.25 dtk, sama dengan transisi CSS).
                    let hover_target = if app.exit_hover { 1.0 } else { 0.0 };
                    if (app.exit_hover_alpha - hover_target).abs() > 0.001 {
                        let dt = now
                            .duration_since(app.last_hover_step)
                            .as_secs_f32()
                            .clamp(0.001, 0.1);
                        app.last_hover_step = now;
                        let step = dt / 0.25;
                        if app.exit_hover_alpha < hover_target {
                            app.exit_hover_alpha = (app.exit_hover_alpha + step).min(hover_target);
                        } else {
                            app.exit_hover_alpha = (app.exit_hover_alpha - step).max(hover_target);
                        }
                    }
                    app.renderer.set_exit_hover_opacity(app.exit_hover_alpha);
                    let hover_anim = (app.exit_hover_alpha - hover_target).abs() > 0.001;
                    let size = app.window.inner_size();
                    if let Err(e) = app.renderer.render(size.width, size.height, app.mix) {
                        log::error!("render: {e:#}");
                    }
                    if hover_anim {
                        app.window.request_redraw();
                    }
                }
                _ => {}
            },
            Event::UserEvent(ue) => {
                if let UserEvent::Wake = ue {
                    app.update_phase();
                    if app.host_paused && app.args.shot_path.is_none() {
                        return;
                    }
                    app.update_mv();
                    app.models_dirty = true;
                    if !app.is_anim_playing() {
                        // draw immediately when idle
                        app.update_models(false);
                        app.models_dirty = false;
                        app.last_model_update = Instant::now();
                    }
                    app.window.request_redraw();
                } else if !app.host_paused || app.args.shot_path.is_some() {
                    // UserEvent::Frame: minta redraw hanya saat Room 2 terlihat.
                    app.window.request_redraw();
                }
            }
            Event::AboutToWait => {
                let now = Instant::now();
                if let (Some(path), Some(deadline)) = (app.args.shot_path.clone(), shot_deadline) {
                    if now >= deadline {
                        app.update_phase();
                        app.update_mv();
                        app.update_models(false);
                        let (px, py) = app.current_parallax_px();
                        app.renderer.set_parallax(px, py);
                        match app.renderer.save_png(&path, 1920, 1080, app.mix) {
                            Ok(()) => log::info!("screenshot tersimpan: {}", path.display()),
                            Err(e) => log::error!("screenshot gagal: {e:#}"),
                        }
                        app.mv.stop_blocking();
                        elwt.exit();
                        return;
                    } else if deadline < now + Duration::from_millis(50) {
                        elwt.set_control_flow(ControlFlow::WaitUntil(deadline));
                    }
                }
                if app.is_anim_playing() {
                    let next = app.last_model_update + Duration::from_millis(RENDER_STEP_MS);
                    let wake = if next <= now { now + Duration::from_millis(1) } else { next };
                    elwt.set_control_flow(ControlFlow::WaitUntil(wake));
                }
            }
            _ => {}
        }
    })?;
    Ok(())
}
