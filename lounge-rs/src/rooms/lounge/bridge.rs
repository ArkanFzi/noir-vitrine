// Bridge client: WebSocket state (playback / mv / lyrics / fft) + MV resolver.
// Python bridge remains the single source of truth; Rust only subscribes.
use crate::UserEvent;
use futures_util::{SinkExt, StreamExt};
use serde_json::{json, Value};
use std::sync::{Arc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};
use tokio_tungstenite::tungstenite::Message;

#[derive(Clone, Debug, Default)]
pub struct Playback {
    pub playing: bool,
    pub title: String,
    pub artist: String,
    pub album: String,
    pub art_url: String,
    pub length_ms: f64,
    pub pos_ms: f64,
    pub pos_at_unix: f64,
    pub player_pos_ms: f64,
    pub player_pos_at_unix: f64,
    pub rate: f64,
    pub volume: f64,
}

impl Playback {
    pub fn track_key(&self) -> String {
        format!("{}|{}|{}", self.artist, self.title, self.length_ms.round() as i64)
    }
    /// Dead-reckon current position (ms) at now_unix seconds.
    pub fn current_pos_ms(&self, now_unix: f64) -> f64 {
        if !self.playing {
            return self.pos_ms.max(0.0);
        }
        let rate = if self.rate > 0.0 { self.rate } else { 1.0 };
        let mut pos = self.pos_ms + (now_unix - self.pos_at_unix) * 1000.0 * rate;
        if self.length_ms > 0.0 {
            pos = pos.clamp(0.0, self.length_ms);
        }
        pos.max(0.0)
    }
}

#[derive(Clone, Debug, Default)]
pub struct Mv {
    pub available: bool,
    pub url: String,
    pub source: String,
    pub kind: String,
    pub intro_offset_sec: f64,
    pub track_key: String,
}

#[derive(Clone, Debug, Default)]
pub struct LyricLine {
    pub time_ms: f64,
    pub text: String,
}

#[derive(Clone, Debug, Default)]
pub struct ArtImage {
    pub width: usize,
    pub height: usize,
    /// Straight-alpha RGBA8.
    pub rgba: Vec<u8>,
}

#[derive(Clone, Debug)]
pub struct BridgeShared {
    pub playback: Playback,
    pub mv: Mv,
    pub lyrics: Vec<LyricLine>,
    pub lyrics_status: String,
    pub fft: [f32; 48],
    pub paused: bool,
    pub art: Option<ArtImage>,
    pub art_url: String,
    pub art_version: u64,
    pub pending_commands: Vec<Value>,
}

impl Default for BridgeShared {
    fn default() -> Self {
        Self {
            playback: Playback::default(),
            mv: Mv::default(),
            lyrics: Vec::new(),
            lyrics_status: String::new(),
            fft: [0.0; 48],
            paused: false,
            art: None,
            art_url: String::new(),
            art_version: 0,
            pending_commands: Vec::new(),
        }
    }
}

/// Queue a control command for the bridge WS (previous/play_pause/next/seek/set_volume).
pub fn queue_command(shared: &Arc<Mutex<BridgeShared>>, cmd: Value) {
    if let Ok(mut s) = shared.lock() {
        s.pending_commands.push(cmd);
    }
}

pub fn now_unix() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

pub fn apply_playback(shared: &mut BridgeShared, msg: &Value) {
    let now = now_unix();
    let pb = &mut shared.playback;
    pb.playing = msg.get("playing").and_then(|v| v.as_bool()).unwrap_or(false);
    pb.title = msg.get("title").and_then(|v| v.as_str()).unwrap_or("").to_string();
    pb.artist = msg.get("artist").and_then(|v| v.as_str()).unwrap_or("").to_string();
    pb.album = msg.get("album").and_then(|v| v.as_str()).unwrap_or("").to_string();
    pb.art_url = msg.get("artUrl").and_then(|v| v.as_str()).unwrap_or("").to_string();
    pb.length_ms = msg.get("lengthMs").and_then(|v| v.as_f64()).unwrap_or(0.0);
    let pos = msg.get("posMs").and_then(|v| v.as_f64()).unwrap_or(0.0);
    pb.pos_ms = pos;
    pb.pos_at_unix = now;
    pb.player_pos_ms = pos;
    pb.player_pos_at_unix = now;
    pb.rate = msg.get("rate").and_then(|v| v.as_f64()).unwrap_or(1.0);
    if let Some(vol) = msg.get("volume").and_then(|v| v.as_f64()) {
        pb.volume = vol;
    }
}

pub fn apply_mv(shared: &mut BridgeShared, msg: &Value) {
    let key = match (
        msg.get("trackArtist").and_then(|v| v.as_str()),
        msg.get("trackTitle").and_then(|v| v.as_str()),
    ) {
        (Some(a), Some(t)) => format!(
            "{}|{}|{}",
            a,
            t,
            msg.get("durationMs").and_then(|v| v.as_f64()).unwrap_or(0.0).round() as i64
        ),
        _ => shared.playback.track_key(),
    };
    shared.mv = Mv {
        available: msg.get("available").and_then(|v| v.as_bool()).unwrap_or(false),
        url: msg.get("url").and_then(|v| v.as_str()).unwrap_or("").to_string(),
        source: msg.get("source").and_then(|v| v.as_str()).unwrap_or("none").to_string(),
        kind: msg.get("kind").and_then(|v| v.as_str()).unwrap_or("none").to_string(),
        intro_offset_sec: msg.get("introOffsetSec").and_then(|v| v.as_f64()).unwrap_or(0.0),
        track_key: key,
    };
}

pub fn apply_lyrics(shared: &mut BridgeShared, msg: &Value) {
    let lines = msg
        .get("lines")
        .and_then(|v| v.as_array())
        .map(|arr| {
            arr.iter()
                .map(|l| LyricLine {
                    time_ms: l.get("timeMs").and_then(|v| v.as_f64()).unwrap_or(-1.0),
                    text: l.get("text").and_then(|v| v.as_str()).unwrap_or("").to_string(),
                })
                .collect()
        })
        .unwrap_or_default();
    shared.lyrics = lines;
    shared.lyrics_status = msg
        .get("status")
        .and_then(|v| v.as_str())
        .unwrap_or("STANDBY")
        .to_string();
}

pub fn spawn_bridge(
    shared: Arc<Mutex<BridgeShared>>,
    http_base: String,
    ws_url: String,
    proxy: winit::event_loop::EventLoopProxy<UserEvent>,
) {
    std::thread::spawn(move || {
        let rt = match tokio::runtime::Builder::new_multi_thread()
            .worker_threads(1)
            .enable_all()
            .build()
        {
            Ok(rt) => rt,
            Err(e) => {
                log::error!("bridge runtime gagal: {e}");
                return;
            }
        };
        rt.block_on(async move {
            let client = reqwest::Client::builder()
                .timeout(std::time::Duration::from_secs(8))
                .build()
                .unwrap_or_else(|_| reqwest::Client::new());
            loop {
                match tokio_tungstenite::connect_async(&ws_url).await {
                    Ok((stream, _)) => {
                        log::info!("bridge WS terhubung: {ws_url}");
                        let (mut write, mut read) = stream.split();
                        let paused = shared.lock().map(|s| s.paused).unwrap_or(false);
                        let playing = shared.lock().map(|s| s.playback.playing).unwrap_or(false);
                        let _ = write
                            .send(Message::Text(
                                json!({"type":"context","room":"room2","paused":paused,"playing":playing})
                                    .to_string(),
                            ))
                            .await;
                        let mut mv_key = String::new();
                        let mut last_paused = paused;
                        let mut last_art_url = shared.lock().map(|s| s.art_url.clone()).unwrap_or_default();
                        let mut ctx_tick = tokio::time::interval(std::time::Duration::from_millis(700));
                        let mut cmd_tick = tokio::time::interval(std::time::Duration::from_millis(40));
                        loop {
                            tokio::select! {
                                _ = ctx_tick.tick() => {
                                    let p = shared.lock().map(|s| s.paused).unwrap_or(false);
                                    if p != last_paused {
                                        last_paused = p;
                                        let playing = shared.lock().map(|s| s.playback.playing).unwrap_or(false);
                                        let _ = write.send(Message::Text(
                                            json!({"type":"context","room":"room2","paused":p,"playing":playing}).to_string()
                                        )).await;
                                    }
                                }
                                _ = cmd_tick.tick() => {
                                    let cmds: Vec<Value> = shared
                                        .lock()
                                        .map(|mut s| std::mem::take(&mut s.pending_commands))
                                        .unwrap_or_default();
                                    for c in cmds {
                                        if let Err(e) = write.send(Message::Text(c.to_string())).await {
                                            log::warn!("kirim command gagal: {e}");
                                            break;
                                        }
                                    }
                                }
                                msg = read.next() => {
                                    let Some(Ok(Message::Text(txt))) = msg else { break; };
                                    let Ok(msg) = serde_json::from_str::<Value>(&txt) else { continue; };
                                    let mtype = msg.get("type").and_then(|v| v.as_str()).unwrap_or("");
                                    match mtype {
                                        "playback" => {
                                            {
                                                if let Ok(mut s) = shared.lock() {
                                                    apply_playback(&mut s, &msg);
                                                }
                                            }
                                            let _ = proxy.send_event(UserEvent::Wake);
                                            // Resolve MV for new track or when missing.
                                            let (artist, title, dur, key, need, art_url) = {
                                                let s = match shared.lock() { Ok(s) => s, Err(_) => continue };
                                                let key = s.playback.track_key();
                                                let has_track = !s.playback.title.is_empty() || !s.playback.artist.is_empty();
                                                let same_mv = s.mv.track_key == key;
                                                let need = has_track && (key != mv_key || !same_mv);
                                                (
                                                    s.playback.artist.clone(),
                                                    s.playback.title.clone(),
                                                    s.playback.length_ms,
                                                    key,
                                                    need,
                                                    s.playback.art_url.clone(),
                                                )
                                            };
                                            // Artwork via /art proxy (file:/http:/https: only).
                                            if art_url != last_art_url {
                                                last_art_url = art_url.clone();
                                                let shared_art = shared.clone();
                                                let proxy_art = proxy.clone();
                                                let client_art = client.clone();
                                                let http_art = http_base.clone();
                                                tokio::spawn(async move {
                                                    let resolvable = art_url.starts_with("file:")
                                                        || art_url.starts_with("http:")
                                                        || art_url.starts_with("https:");
                                                    let mut loaded: Option<ArtImage> = None;
                                                    if resolvable {
                                                        let req = client_art
                                                            .get(format!("{http_art}/art"))
                                                            .query(&[("url", art_url.as_str())]);
                                                        let resp = match tokio::time::timeout(std::time::Duration::from_secs(10), req.send()).await {
                                                            Ok(Ok(r)) => Some(r),
                                                            _ => None,
                                                        };
                                                        if let Some(resp) = resp {
                                                            if resp.status().is_success() {
                                                                if let Ok(bytes) = resp.bytes().await {
                                                                    match image::load_from_memory(&bytes) {
                                                                        Ok(img) => {
                                                                            let rgba = img.to_rgba8();
                                                                            loaded = Some(ArtImage {
                                                                                width: rgba.width() as usize,
                                                                                height: rgba.height() as usize,
                                                                                rgba: rgba.into_raw(),
                                                                            });
                                                                        }
                                                                        Err(_) => log::warn!("art decode gagal ({} byte)", bytes.len()),
                                                                    }
                                                                }
                                                            }
                                                        }
                                                    }
                                                    if let Ok(mut s) = shared_art.lock() {
                                                        if s.playback.art_url == art_url {
                                                            s.art = loaded;
                                                            s.art_url = art_url.clone();
                                                            s.art_version = s.art_version.wrapping_add(1);
                                                        }
                                                    }
                                                    let _ = proxy_art.send_event(UserEvent::Wake);
                                                });
                                            }
                                            if need && key != mv_key {
                                                mv_key = key.clone();
                                                let res = tokio::time::timeout(
                                                    std::time::Duration::from_secs(12),
                                                    client
                                                        .get(format!("{http_base}/mv/resolve"))
                                                        .query(&[
                                                            ("artist", artist.as_str()),
                                                            ("title", title.as_str()),
                                                            ("durationMs", &dur.round().to_string()),
                                                        ])
                                                        .send(),
                                                )
                                                .await;
                                                if let Ok(Ok(resp)) = res {
                                                    if let Ok(data) = resp.json::<Value>().await {
                                                        let mut payload = data.clone();
                                                        if let Some(obj) = payload.as_object_mut() {
                                                            obj.insert("type".into(), Value::String("mv".into()));
                                                            obj.insert("trackArtist".into(), Value::String(artist));
                                                            obj.insert("trackTitle".into(), Value::String(title));
                                                            obj.insert("durationMs".into(), json!(dur));
                                                        }
                                                        if let Ok(mut s) = shared.lock() {
                                                            apply_mv(&mut s, &payload);
                                                        }
                                                        let _ = proxy.send_event(UserEvent::Wake);
                                                    }
                                                }
                                            }
                                        }
                                        "mv" => {
                                            {
                                                if let Ok(mut s) = shared.lock() {
                                                    apply_mv(&mut s, &msg);
                                                    mv_key = s.mv.track_key.clone();
                                                }
                                            }
                                            let _ = proxy.send_event(UserEvent::Wake);
                                        }
                                        "lyrics" => {
                                            if let Ok(mut s) = shared.lock() {
                                                apply_lyrics(&mut s, &msg);
                                            }
                                            let _ = proxy.send_event(UserEvent::Wake);
                                        }
                                        "fft" => {
                                            if let Some(arr) = msg.get("bands").and_then(|v| v.as_array()) {
                                                if let Ok(mut s) = shared.lock() {
                                                    for (i, v) in arr.iter().take(48).enumerate() {
                                                        s.fft[i] = v.as_f64().unwrap_or(0.0).clamp(0.0, 1.0) as f32;
                                                    }
                                                }
                                                let _ = proxy.send_event(UserEvent::Wake);
                                            }
                                        }
                                        _ => {}
                                    }
                                }
                            }
                        }
                        log::warn!("bridge WS terputus, sambung ulang");
                    }
                    Err(e) => {
                        log::warn!("bridge WS belum tersambung: {e}");
                    }
                }
                tokio::time::sleep(std::time::Duration::from_millis(1500)).await;
            }
        });
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn drift_playing_rate() {
        let pb = Playback {
            playing: true,
            pos_ms: 10000.0,
            pos_at_unix: 100.0,
            rate: 1.0,
            length_ms: 60000.0,
            ..Default::default()
        };
        assert!((pb.current_pos_ms(107.5) - 17500.0).abs() < 1e-6);
        // clamped to track length
        assert!((pb.current_pos_ms(200.0) - 60000.0).abs() < 1e-6);
    }

    #[test]
    fn drift_paused_and_rate() {
        let paused = Playback { playing: false, pos_ms: 4200.0, ..Default::default() };
        assert_eq!(paused.current_pos_ms(9999.0), 4200.0);
        let fast = Playback {
            playing: true,
            pos_ms: 0.0,
            pos_at_unix: 10.0,
            rate: 1.5,
            ..Default::default()
        };
        assert!((fast.current_pos_ms(12.0) - 3000.0).abs() < 1e-6);
    }
}
