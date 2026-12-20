// Room 3 titanium pillar LED panels: LOCAL VICTUS and OCI E5.
// 1080p legibility pass: thick segmented bars, hero percentages, dot grid.
use super::canvas::*;
use super::state::*;
use crate::rooms::lounge::text::{Align, FontKind};
use std::time::{SystemTime, UNIX_EPOCH};
use tiny_skia::Pixmap;

pub const PILLAR_W: u32 = 220;
pub const PILLAR_H: u32 = 920;

const BG0: [u8; 4] = [18, 17, 16, 255];
const BG1: [u8; 4] = [9, 9, 9, 255];
const AMBER: [u8; 4] = [240, 164, 90, 255];
const AMBER_HI: [u8; 4] = [255, 202, 134, 255];
const EMERALD: [u8; 4] = [128, 214, 164, 255];
const IVORY: [u8; 4] = [244, 235, 220, 255];
const MUTED: [u8; 4] = [166, 151, 133, 255];
const DIM: [u8; 4] = [116, 104, 90, 255];
const RED: [u8; 4] = [224, 112, 92, 255];
const OFF: [u8; 4] = [38, 33, 28, 255];

fn c4(c: [u8; 4]) -> tiny_skia::Color {
    col(c[0], c[1], c[2], c[3])
}

fn warn_color(frac: f32) -> [u8; 4] {
    if frac >= 0.85 { AMBER } else { EMERALD }
}

fn metric_block(pix: &mut Pixmap, y: f32, label: &str, frac: f32, detail: &str) {
    let color = warn_color(frac);
    let pct = (frac.clamp(0.0, 1.0) * 100.0).round();
    text(pix, 16.0, y, label, FontKind::MonoBold, 12.5, MUTED, 0.8, Align::Left);
    text(pix, PILLAR_W as f32 - 16.0, y - 2.0, &format!("{pct:.0}%"), FontKind::MonoBold, 28.0, color, 0.0, Align::Right);
    segments(pix, 16.0, y + 18.0, PILLAR_W as f32 - 32.0, 16.0, 12, frac, c4(color), c4(OFF));
    text_fit(pix, 16.0, y + 48.0, detail, FontKind::Mono, 10.5, DIM, 0.2, Align::Left, PILLAR_W as f32 - 32.0);
}

fn status_row(pix: &mut Pixmap, y: f32, label: &str, ok: bool, detail: &str) {
    let c = if ok { AMBER_HI } else { RED };
    fill_circle(pix, 22.0, y, 5.0, c4(c));
    text_fit(pix, 36.0, y, label, FontKind::MonoBold, 12.0, IVORY, 0.4, Align::Left, 120.0);
    text(pix, PILLAR_W as f32 - 16.0, y, detail, FontKind::MonoBold, 11.0, if ok { AMBER } else { RED }, 0.1, Align::Right);
}

fn draw_metrics(pix: &mut Pixmap, cpus: u32, load1: f64, ram_used: u64, ram_total: u64,
                disk_used: u64, disk_total: u64, uptime_sec: f64) {
    let load_f = if cpus > 0 { (load1 / cpus as f64) as f32 } else { 0.0 };
    let ram_f = if ram_total > 0 { ram_used as f32 / ram_total as f32 } else { 0.0 };
    let disk_f = if disk_total > 0 { disk_used as f32 / disk_total as f32 } else { 0.0 };
    metric_block(pix, 104.0, "CPU LOAD", load_f,
        &format!("{} vCPU · load {:.2}", cpus, load1));
    metric_block(pix, 196.0, "RAM", ram_f,
        &format!("{} / {}", fmt_bytes(ram_used), fmt_bytes(ram_total)));
    metric_block(pix, 288.0, "DISK NVMe", disk_f,
        &format!("{} / {}", fmt_bytes(disk_used), fmt_bytes(disk_total)));
    text(pix, 16.0, 372.0, "UPTIME", FontKind::MonoBold, 12.0, MUTED, 0.7, Align::Left);
    text(pix, PILLAR_W as f32 - 16.0, 372.0, &uptime_short(uptime_sec), FontKind::MonoBold, 13.0, IVORY, 0.2, Align::Right);
}

fn panel_frame(pix: &mut Pixmap) {
    vgrad(pix, 0.0, 0.0, PILLAR_W as f32, PILLAR_H as f32, c4(BG0), c4(BG1));
    stroke_rr(pix, 1.0, 1.0, PILLAR_W as f32 - 2.0, PILLAR_H as f32 - 2.0, 8.0, 1.8, col(82, 72, 60, 255));
}

fn header(pix: &mut Pixmap, top: &str, bottom: &str) {
    text(pix, PILLAR_W as f32 / 2.0, 32.0, top, FontKind::MonoBold, 18.0, AMBER_HI, 2.0, Align::Center);
    text(pix, PILLAR_W as f32 / 2.0, 54.0, bottom, FontKind::MonoBold, 12.0, MUTED, 1.8, Align::Center);
    line(pix, 16.0, 72.0, PILLAR_W as f32 - 16.0, 72.0, 1.2, col(82, 72, 60, 190));
}

fn footer_slots(pix: &mut Pixmap, ip: &str) {
    for i in 0..4 {
        fill_rr(pix, 16.0, 818.0 + i as f32 * 13.0, PILLAR_W as f32 - 32.0, 7.0, 3.0, col(36, 31, 26, 255));
    }
    text(pix, PILLAR_W as f32 / 2.0, 892.0, ip, FontKind::Mono, 10.5, DIM, 0.5, Align::Center);
}

fn pulse_alpha() -> u8 {
    let ms = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.subsec_millis()).unwrap_or(0);
    let phase = (ms as f32 / 1000.0 * 2.4).sin() * 0.5 + 0.5;
    (120.0 + 135.0 * phase) as u8
}

/// Transparent overlay for the Tailscale mesh light line: warm packet pulses
/// travel pillar-to-pillar while shared-memory-sync.service is active.
pub const TAIL_W: u32 = 1024;
pub const TAIL_H: u32 = 32;

pub fn draw_tail_overlay(t_sec: f32, active: bool) -> Pixmap {
    let mut pix = Pixmap::new(TAIL_W, TAIL_H).expect("tail overlay");
    if !active {
        return pix;
    }
    let cy = TAIL_H as f32 / 2.0;
    // gentle breathing underline
    let breath = 0.5 + 0.5 * ((t_sec * 2.4).sin() * 0.5 + 0.5);
    let ba = (40.0 + 55.0 * breath) as u8;
    fill_rr(&mut pix, 10.0, cy - 1.6, TAIL_W as f32 - 20.0, 3.2, 1.6, col(255, 196, 120, ba));
    for k in 0..4 {
        let raw = (t_sec * 0.42 + k as f32 * 0.25) % 1.0;
        let x = 24.0 + raw * (TAIL_W as f32 - 48.0);
        // trailing glow
        for j in 0..14 {
            let tx = x - j as f32 * 5.0;
            if tx < 6.0 {
                break;
            }
            let f = 1.0 - j as f32 / 14.0;
            let a = (120.0 * f * f).clamp(0.0, 255.0) as u8;
            fill_circle(&mut pix, tx, cy, 2.2 + 3.6 * f, col(255, 178, 100, a));
        }
        // packet core
        fill_circle(&mut pix, x, cy, 7.5, col(255, 190, 112, 60));
        fill_circle(&mut pix, x, cy, 4.0, col(255, 232, 188, 235));
    }
    pix
}

pub fn draw_local(snap: &LabSnapshot) -> Pixmap {
    let mut pix = Pixmap::new(PILLAR_W, PILLAR_H).expect("pillar local");
    panel_frame(&mut pix);
    header(&mut pix, "LOCAL", "VICTUS");
    let s = &snap.local.system;
    draw_metrics(&mut pix, s.cpus, s.load1, s.ram_used, s.ram_total, s.disk_used, s.disk_total, s.uptime_sec);

    line(&mut pix, 16.0, 398.0, PILLAR_W as f32 - 16.0, 398.0, 1.2, col(82, 72, 60, 190));
    text(&mut pix, 16.0, 424.0, "SERVICES", FontKind::MonoBold, 12.5, MUTED, 1.2, Align::Left);
    let mut y = 458.0;
    for svc in &snap.local.services {
        let label = svc.name.to_uppercase();
        status_row(&mut pix, y, &label, svc.active, if svc.active { "UP" } else { "DOWN" });
        y += 32.0;
    }
    status_row(&mut pix, y, "TAILSCALE", !snap.local.tailscale_ip.is_empty(), &snap.local.tailscale_ip);
    y += 32.0;
    status_row(&mut pix, y, "OCI MESH", snap.oci.is_some() && snap.oci_error.is_none(),
        if snap.oci_error.is_none() { "LIVE" } else { "CACHE" });

    // heartbeat ring for local bridge
    let a = pulse_alpha();
    fill_circle(&mut pix, 24.0, 632.0, 8.0, col(255, 190, 110, a / 4));
    fill_circle(&mut pix, 24.0, 632.0, 4.5, col(255, 202, 134, a));
    text(&mut pix, 38.0, 632.0, "LOCAL BRIDGE", FontKind::MonoBold, 12.0, IVORY, 0.5, Align::Left);
    text(&mut pix, PILLAR_W as f32 - 16.0, 632.0, if snap.local.bridge_up { "UP" } else { "DOWN" },
        FontKind::MonoBold, 12.0, if snap.local.bridge_up { EMERALD } else { RED }, 0.2, Align::Right);

    footer_slots(&mut pix, "100.64.0.1");
    pix
}

pub fn draw_oci(snap: &LabSnapshot) -> Pixmap {
    let mut pix = Pixmap::new(PILLAR_W, PILLAR_H).expect("pillar oci");
    panel_frame(&mut pix);
    header(&mut pix, "OCI", "E5");

    if let Some(o) = snap.oci.as_ref() {
        let s = &o.system;
        draw_metrics(&mut pix, s.cpus, s.load1, s.ram_used, s.ram_total, s.disk_used, s.disk_total, s.uptime_sec);

        line(&mut pix, 16.0, 398.0, PILLAR_W as f32 - 16.0, 398.0, 1.2, col(82, 72, 60, 190));
        text(&mut pix, 16.0, 422.0, "SERVICES", FontKind::MonoBold, 12.5, MUTED, 1.2, Align::Left);
        let g = &o.gateway;
        let mut y = 448.0;
        status_row(&mut pix, y, "GATEWAY", g.active, &format!("v{}", if g.version.is_empty() { "-" } else { &g.version }));
        y += 26.0;
        let running = o.docker.iter().filter(|d| d.state == "running").count();
        status_row(&mut pix, y, "DOCKER", running == o.docker.len() && !o.docker.is_empty(), &format!("{running}/{}", o.docker.len()));
        y += 26.0;
        status_row(&mut pix, y, "MCP", g.mcp_ok, &format!("{}", g.mcp_count));
        y += 26.0;
        status_row(&mut pix, y, "WYOMING", o.automation.wyoming_active, if o.automation.wyoming_active { "UP" } else { "DOWN" });
        y += 26.0;
        status_row(&mut pix, y, "LANGFUSE", !o.traces.is_empty(), &format!("{} TR", o.traces.len()));
        y += 26.0;
        status_row(&mut pix, y, "KANBAN", true, &format!("{} ACT", o.kanban.active));

        // Docker dot grid, 2 columns
        text(&mut pix, 16.0, 626.0, "DOCKER", FontKind::MonoBold, 12.0, MUTED, 1.0, Align::Left);
        for (i, d) in o.docker.iter().take(6).enumerate() {
            let col_i = i % 2;
            let row_i = i / 2;
            let gx = 16.0 + col_i as f32 * 98.0;
            let gy = 654.0 + row_i as f32 * 23.0;
            let ok = d.state == "running" && d.healthy;
            fill_circle(&mut pix, gx + 4.0, gy, 4.0, c4(if ok { EMERALD } else { RED }));
            text_fit(&mut pix, gx + 14.0, gy, &d.name, FontKind::MonoBold, 10.5, IVORY, 0.1, Align::Left, 76.0);
        }

        // oci-a1-claim heartbeat LED
        fill_rr(&mut pix, 14.0, 728.0, PILLAR_W as f32 - 28.0, 62.0, 8.0, col(24, 21, 18, 255));
        stroke_rr(&mut pix, 14.5, 728.5, PILLAR_W as f32 - 29.0, 61.0, 8.0, 1.0, col(74, 64, 52, 255));
        let a = if o.automation.claim_active { pulse_alpha() } else { 110 };
        let led = if o.automation.claim_active { [255, 198, 128] } else { [224, 112, 92] };
        fill_circle(&mut pix, 32.0, 758.0, 12.0, col(led[0], led[1], led[2], a / 5));
        fill_circle(&mut pix, 32.0, 758.0, 5.5, col(led[0], led[1], led[2], a));
        text(&mut pix, 50.0, 748.0, "oci-a1-claim", FontKind::MonoBold, 12.0, IVORY, 0.3, Align::Left);
        text(&mut pix, 50.0, 768.0, if o.automation.claim_active { "HEARTBEAT LIVE" } else { "CLAIM DOWN" },
            FontKind::MonoBold, 10.5, if o.automation.claim_active { EMERALD } else { RED }, 0.3, Align::Left);
    } else {
        text(&mut pix, PILLAR_W as f32 / 2.0, 220.0, "NO", FontKind::MonoBold, 22.0, RED, 2.0, Align::Center);
        text(&mut pix, PILLAR_W as f32 / 2.0, 250.0, "SIGNAL", FontKind::MonoBold, 22.0, RED, 2.0, Align::Center);
        if let Some(e) = &snap.oci_error {
            text_fit(&mut pix, PILLAR_W as f32 / 2.0, 290.0, e, FontKind::Mono, 10.5, MUTED, 0.2, Align::Center, PILLAR_W as f32 - 24.0);
        }
    }

    footer_slots(&mut pix, "100.64.0.2");
    pix
}
