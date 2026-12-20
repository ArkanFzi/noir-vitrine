// Room 3 console desk touchscreen: HEY AHMAD voice ring + quick deck.
// 1080p legibility pass: large type + large stacked quick-deck targets.
use super::canvas::*;
use super::state::*;
use crate::rooms::lounge::text::{Align, FontKind};
use tiny_skia::Pixmap;

pub const DESK_W: u32 = 1400;
pub const DESK_H: u32 = 820;

const BG0: [u8; 4] = [20, 19, 18, 255];
const BG1: [u8; 4] = [10, 10, 10, 255];
const PANEL: [u8; 4] = [28, 26, 22, 255];
const BORDER: [u8; 4] = [104, 88, 68, 255];
const AMBER: [u8; 4] = [240, 164, 90, 255];
const AMBER_HI: [u8; 4] = [255, 202, 134, 255];
const IVORY: [u8; 4] = [244, 235, 220, 255];
const MUTED: [u8; 4] = [176, 160, 142, 255];
const DIM: [u8; 4] = [132, 118, 101, 255];
const RED: [u8; 4] = [236, 126, 104, 255];

fn c4(c: [u8; 4]) -> tiny_skia::Color {
    col(c[0], c[1], c[2], c[3])
}

const VOICE_CX: f32 = 250.0;
const VOICE_CY: f32 = 390.0;
const VOICE_R: f32 = 180.0;

fn tab_rect(i: usize) -> (f32, f32, f32, f32) {
    (520.0 + i as f32 * 213.0, 108.0, 201.0, 84.0)
}

fn quick_rect(i: usize) -> (f32, f32, f32, f32) {
    (520.0, 214.0 + i as f32 * 112.0, 840.0, 98.0)
}

pub fn hit(u: f32, v: f32) -> LabHit {
    let x = u * DESK_W as f32;
    let y = v * DESK_H as f32;
    let dx = x - VOICE_CX;
    let dy = y - VOICE_CY;
    if dx * dx + dy * dy <= (VOICE_R + 30.0) * (VOICE_R + 30.0) {
        return LabHit::VoiceRing;
    }
    for (i, t) in Tab::ALL.iter().enumerate() {
        let (bx, by, bw, bh) = tab_rect(i);
        if x >= bx && x <= bx + bw && y >= by && y <= by + bh {
            return LabHit::DeskTab(*t);
        }
    }
    for (i, hit) in [
        LabHit::OpenTower,
        LabHit::OpenLangfuse,
        LabHit::OpenGraphify,
        LabHit::SyncMemory,
        LabHit::MicMute,
    ]
    .iter()
    .enumerate()
    {
        let (bx, by, bw, bh) = quick_rect(i);
        if x >= bx && x <= bx + bw && y >= by && y <= by + bh {
            return *hit;
        }
    }
    LabHit::None
}

pub fn draw(snap: &LabSnapshot, tab: Tab, hover: Option<LabHit>, voice_active: bool,
            sync_active: bool, t_sec: f32) -> Pixmap {
    let mic_muted = !voice_active;
    let mut pix = Pixmap::new(DESK_W, DESK_H).expect("desk pixmap");
    vgrad(&mut pix, 0.0, 0.0, DESK_W as f32, DESK_H as f32, c4(BG0), c4(BG1));
    stroke_rr(&mut pix, 3.0, 3.0, DESK_W as f32 - 6.0, DESK_H as f32 - 6.0, 20.0, 3.0,
        col(104, 88, 68, 255));

    // ---------------- voice ring (left)
    let pulse = if !mic_muted { 0.5 + 0.5 * ((t_sec * 3.2).sin() * 0.5 + 0.5) } else { 0.25 };
    for i in 0..6 {
        let t = i as f32 / 6.0;
        let rr = VOICE_R + 48.0 * (1.0 - t);
        let a = ((0.10 + 0.16 * pulse) * (0.4 + 0.6 * t) * 255.0) as u8;
        fill_circle(&mut pix, VOICE_CX, VOICE_CY, rr,
            if mic_muted { col(210, 130, 100, a) } else { col(255, 170, 96, a) });
    }
    fill_circle(&mut pix, VOICE_CX, VOICE_CY, VOICE_R, col(18, 15, 12, 255));
    let ring_col = if mic_muted { col(206, 128, 102, 225) } else { col(240, 164, 90, 240) };
    stroke_circle(&mut pix, VOICE_CX, VOICE_CY, VOICE_R, 5.0, ring_col);
    stroke_circle(&mut pix, VOICE_CX, VOICE_CY, VOICE_R - 22.0, 2.2,
        if mic_muted { col(206, 128, 102, 105) } else { col(240, 164, 90, 135) });
    for k in 0..3 {
        let a0 = t_sec * 0.9 + k as f32 * 2.094;
        let a1 = a0 + 0.9;
        let mut pb = tiny_skia::PathBuilder::new();
        let steps = 18;
        for s in 0..=steps {
            let a = a0 + (a1 - a0) * s as f32 / steps as f32;
            let x = VOICE_CX + (VOICE_R + 16.0) * a.cos();
            let y = VOICE_CY + (VOICE_R + 16.0) * a.sin();
            if s == 0 {
                pb.move_to(x, y);
            } else {
                pb.line_to(x, y);
            }
        }
        if let Some(p) = pb.finish() {
            let mut st = tiny_skia::Stroke::default();
            st.width = 4.0;
            st.line_cap = tiny_skia::LineCap::Round;
            if mic_muted {
                pix.stroke_path(&p, &solid(col(206, 128, 102, 140)), &st, tiny_skia::Transform::identity(), None);
            } else {
                pix.stroke_path(&p, &solid(col(255, 202, 134, 210)), &st, tiny_skia::Transform::identity(), None);
            }
        }
    }
    text(&mut pix, VOICE_CX, VOICE_CY - 30.0, "HEY AHMAD", FontKind::Semi, 58.0, IVORY, 1.0, Align::Center);
    text(&mut pix, VOICE_CX, VOICE_CY + 36.0, if mic_muted { "MIC MUTED" } else { "LISTENING…" },
        FontKind::MonoBold, 30.0, if mic_muted { RED } else { AMBER_HI }, 2.0, Align::Center);
    text(&mut pix, VOICE_CX, VOICE_CY + 82.0, "PIPEWIRE SOURCE · TAP TO TOGGLE",
        FontKind::MonoBold, 18.0, DIM, 1.0, Align::Center);
    text(&mut pix, VOICE_CX, 668.0, "LOCAL VICTUS", FontKind::MonoBold, 26.0, AMBER, 1.6, Align::Center);
    text(&mut pix, VOICE_CX, 706.0, "100.64.0.1", FontKind::Mono, 24.0, MUTED, 0.8, Align::Center);
    text(&mut pix, VOICE_CX, 746.0, "⇄  TAILSCALE MESH  ⇄", FontKind::MonoBold, 20.0, DIM, 1.0, Align::Center);
    text(&mut pix, VOICE_CX, 782.0, "OCI E5 · 100.64.0.2", FontKind::Mono, 22.0, MUTED, 0.6, Align::Center);

    // ---------------- quick deck (right)
    text(&mut pix, 520.0, 58.0, "QUICK DECK", FontKind::MonoBold, 42.0, AMBER, 2.2, Align::Left);
    let online = snap.oci.is_some() && snap.oci_error.is_none();
    let st = if online { "LIVE" } else if snap.oci.is_some() { "CACHE" } else { "OFFLINE" };
    text(&mut pix, 1360.0, 58.0, &format!("LOCAL ⇄ OCI  ● {st}"), FontKind::MonoBold, 24.0,
        if online { AMBER_HI } else if snap.oci.is_some() { AMBER } else { RED }, 0.8, Align::Right);
    line(&mut pix, 520.0, 88.0, 1360.0, 88.0, 2.0, col(104, 88, 68, 200));

    for (i, t) in Tab::ALL.iter().enumerate() {
        let (bx, by, bw, bh) = tab_rect(i);
        let active = *t == tab;
        let hov = hover == Some(LabHit::DeskTab(*t));
        fill_rr(&mut pix, bx, by, bw, bh, 12.0,
            if active { col(62, 45, 28, 255) } else if hov { col(44, 37, 30, 255) } else { c4(PANEL) });
        stroke_rr(&mut pix, bx + 1.0, by + 1.0, bw - 2.0, bh - 2.0, 12.0, if active { 3.0 } else { 2.0 },
            if active { c4(AMBER) } else if hov { c4(AMBER_HI) } else { c4(BORDER) });
        text(&mut pix, bx + bw / 2.0, by + bh / 2.0, t.label(), FontKind::MonoBold, 27.0,
            if active { AMBER_HI } else { IVORY }, 1.0, Align::Center);
        if active {
            fill_rr(&mut pix, bx + 18.0, by + bh - 12.0, bw - 36.0, 5.0, 2.5, c4(AMBER));
        }
    }

    let actions = [
        ("OPEN TOWER", "hermes-tower-server :8080".to_string(), LabHit::OpenTower),
        ("OPEN LANGFUSE", "langfuse-lite :3300".to_string(), LabHit::OpenLangfuse),
        ("OPEN GRAPHIFY", "knowledge graph".to_string(), LabHit::OpenGraphify),
        ("SYNC MEMORY",
         if sync_active { "syncing · shared-memory-sync.service" } else { "start shared-memory-sync.service" }.to_string(),
         LabHit::SyncMemory),
        ("MIC MUTE",
         if mic_muted { "pipewire source · MUTED" } else { "pipewire source · LIVE" }.to_string(),
         LabHit::MicMute),
    ];
    for (i, (label, sub, hit)) in actions.iter().enumerate() {
        let (bx, by, bw, bh) = quick_rect(i);
        let hov = hover == Some(*hit);
        let muted_active = *hit == LabHit::MicMute && mic_muted;
        let sync_live = *hit == LabHit::SyncMemory && sync_active;
        fill_rr(&mut pix, bx, by, bw, bh, 14.0,
            if hov { col(64, 46, 28, 255) }
            else if muted_active || sync_live { col(52, 36, 27, 255) }
            else { col(32, 29, 24, 255) });
        stroke_rr(&mut pix, bx + 1.0, by + 1.0, bw - 2.0, bh - 2.0, 14.0,
            if hov || sync_live { 3.2 } else { 2.2 },
            if hov { c4(AMBER_HI) } else if muted_active || sync_live { c4(AMBER) } else { c4(BORDER) });
        text(&mut pix, bx + 30.0, by + 36.0, label, FontKind::MonoBold, 44.0,
            if hov { AMBER_HI } else { IVORY }, 1.4, Align::Left);
        text_fit(&mut pix, bx + 30.0, by + 72.0, sub, FontKind::Mono, 23.0,
            if sync_live { AMBER } else { MUTED }, 0.2, Align::Left, bw - 150.0);
        let glyph = if *hit == LabHit::SyncMemory && sync_active { "●" }
            else if *hit == LabHit::MicMute && mic_muted { "●" }
            else { "↗" };
        text(&mut pix, bx + bw - 34.0, by + bh / 2.0, glyph, FontKind::Semi, 46.0,
            if hov || sync_live || muted_active { AMBER_HI } else { AMBER }, 0.0, Align::Right);
    }

    text(&mut pix, 1360.0, 800.0, "READ-ONLY · NO DESTRUCTIVE ACTIONS", FontKind::Mono, 18.0, DIM, 0.8, Align::Right);
    pix
}
