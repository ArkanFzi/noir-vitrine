// Room 3 OLED painter: HERMES CONTROL TOWER (Overview + Traces/Kanban/Containers).
// 1080p legibility pass: larger type, tighter padding, hero primary metrics.
use super::canvas::*;
use super::state::*;
use crate::rooms::lounge::text::{Align, FontKind};
use tiny_skia::Pixmap;

pub const OLED_W: u32 = 1280;
pub const OLED_H: u32 = 720;

const BG: [u8; 4] = [13, 12, 11, 255];
const PANEL: [u8; 4] = [22, 20, 18, 255];
const PANEL2: [u8; 4] = [28, 25, 22, 255];
const BORDER: [u8; 4] = [68, 58, 47, 255];
const AMBER: [u8; 4] = [240, 164, 90, 255];
const AMBER_HI: [u8; 4] = [255, 202, 134, 255];
const IVORY: [u8; 4] = [244, 235, 220, 255];
const MUTED: [u8; 4] = [170, 155, 137, 255];
const DIM: [u8; 4] = [122, 110, 96, 255];
const RED: [u8; 4] = [224, 112, 92, 255];
const BLUE: [u8; 4] = [164, 184, 206, 255];

fn c4(c: [u8; 4]) -> tiny_skia::Color {
    col(c[0], c[1], c[2], c[3])
}

fn card(pix: &mut Pixmap, x: f32, y: f32, w: f32, h: f32, title: &str) {
    fill_rr(pix, x, y, w, h, 10.0, c4(PANEL));
    stroke_rr(pix, x + 0.5, y + 0.5, w - 1.0, h - 1.0, 10.0, 1.2, c4(BORDER));
    text(pix, x + 16.0, y + 22.0, title, FontKind::MonoBold, 14.5, AMBER, 1.2, Align::Left);
    line(pix, x + 16.0, y + 37.0, x + w - 16.0, y + 37.0, 1.0, col(68, 58, 47, 170));
}

fn dot(pix: &mut Pixmap, x: f32, y: f32, ok: bool) {
    let c = if ok { AMBER_HI } else { RED };
    fill_circle(pix, x, y, 4.5, c4(c));
}

fn meter(pix: &mut Pixmap, x: f32, y: f32, w: f32, frac: f32, color: [u8; 4]) {
    fill_rr(pix, x, y, w, 7.0, 3.5, col(46, 40, 34, 255));
    let fw = (w * frac.clamp(0.0, 1.0)).max(3.0);
    fill_rr(pix, x, y, fw, 7.0, 3.5, c4(color));
}

fn kv(pix: &mut Pixmap, x: f32, y: f32, w: f32, k: &str, v: &str, vcolor: [u8; 4]) {
    text(pix, x, y, k, FontKind::Mono, 13.0, MUTED, 0.5, Align::Left);
    text_fit(pix, x + w, y, v, FontKind::MonoBold, 15.0, vcolor, 0.1, Align::Right, w * 0.64);
}

fn chip(pix: &mut Pixmap, x: f32, y: f32, label: &str, active: bool) -> f32 {
    let tw = measure_text(FontKind::Mono, 12.0, 0.4, label);
    let w = tw + 18.0;
    fill_rr(pix, x, y - 13.0, w, 26.0, 5.0, if active { col(62, 45, 28, 255) } else { col(36, 32, 28, 255) });
    stroke_rr(pix, x + 0.5, y - 12.5, w - 1.0, 25.0, 5.0, 1.0, if active { c4(AMBER) } else { c4(BORDER) });
    text(pix, x + 9.0, y, label, FontKind::MonoBold, 12.0, if active { AMBER_HI } else { MUTED }, 0.4, Align::Left);
    w
}

fn sparkline(pix: &mut Pixmap, x: f32, y: f32, w: f32, h: f32, vals: &[i64], color: [u8; 4]) {
    fill_rr(pix, x, y, w, h, 6.0, col(16, 15, 14, 255));
    stroke_rr(pix, x + 0.5, y + 0.5, w - 1.0, h - 1.0, 6.0, 1.0, col(54, 46, 38, 255));
    if vals.len() < 2 {
        text(pix, x + w / 2.0, y + h / 2.0, "NO DATA", FontKind::Mono, 11.0, DIM, 1.0, Align::Center);
        return;
    }
    let max = vals.iter().copied().max().unwrap_or(1).max(1) as f32;
    let min = vals.iter().copied().min().unwrap_or(0) as f32;
    let span = (max - min).max(1.0);
    let n = vals.len();
    let mut pts = Vec::with_capacity(n);
    for (i, v) in vals.iter().enumerate() {
        let px = x + 8.0 + (w - 16.0) * i as f32 / (n - 1) as f32;
        let py = y + h - 8.0 - (h - 16.0) * ((*v as f32 - min) / span);
        pts.push((px, py));
    }
    polyline(pix, &pts, 2.2, c4(color));
    if let Some(&(lx, ly)) = pts.last() {
        fill_circle(pix, lx, ly, 3.5, c4(color));
    }
}

pub fn hit(u: f32, v: f32) -> LabHit {
    let x = u * OLED_W as f32;
    let y = v * OLED_H as f32;
    // Tabs row
    if (54.0..=104.0).contains(&y) {
        let mut tx = 36.0;
        for t in Tab::ALL {
            let w = 134.0;
            if x >= tx && x <= tx + w {
                return LabHit::OledTab(t);
            }
            tx += w + 8.0;
        }
        if x >= 984.0 && x <= 1104.0 {
            return LabHit::OpenTower;
        }
        if x >= 1114.0 && x <= 1234.0 {
            return LabHit::OpenLangfuse;
        }
    }
    LabHit::None
}

pub fn draw(snap: &LabSnapshot, tab: Tab, hover: Option<LabHit>, t_sec: f32) -> Pixmap {
    let mut pix = Pixmap::new(OLED_W, OLED_H).expect("oled pixmap");
    pix.fill(c4(BG));
    vgrad(&mut pix, 0.0, 0.0, OLED_W as f32, 140.0, col(30, 24, 18, 255), col(13, 12, 11, 255));

    let oci = snap.oci.as_ref();
    let online = oci.is_some() && snap.oci_error.is_none();

    // Header
    text(&mut pix, 36.0, 27.0, "NOIR VITRINE // COMMAND LAB", FontKind::MonoBold, 17.0, IVORY, 1.6, Align::Left);
    let host = oci.map(|o| o.host.as_str()).unwrap_or("oci-node");
    let status = if online { "LIVE" } else if oci.is_some() { "CACHE" } else { "OFFLINE" };
    let sc = if online { AMBER_HI } else if oci.is_some() { AMBER } else { RED };
    text(&mut pix, 1240.0, 27.0, &format!("OCI {host}  ● {status}"), FontKind::MonoBold, 13.0, sc, 0.8, Align::Right);
    let pulse = 0.55 + 0.45 * ((t_sec * 2.2).sin() * 0.5 + 0.5);
    if online {
        fill_circle(&mut pix, 1000.0, 27.0, 4.2, col(255, 202, 134, (pulse * 255.0) as u8));
    }

    // Tabs
    let mut tx = 36.0;
    for t in Tab::ALL {
        let w = 134.0;
        let active = t == tab;
        let hov = matches!(hover, Some(LabHit::OledTab(x)) if x == t);
        fill_rr(&mut pix, tx, 54.0, w, 44.0, 6.0,
            if active { col(50, 37, 24, 255) } else if hov { col(38, 32, 26, 255) } else { col(21, 19, 17, 255) });
        stroke_rr(&mut pix, tx + 0.5, 54.5, w - 1.0, 43.0, 6.0, 1.0,
            if active { c4(AMBER) } else { c4(BORDER) });
        if active {
            fill_rr(&mut pix, tx + 10.0, 92.0, w - 20.0, 3.0, 1.5, c4(AMBER));
        }
        text(&mut pix, tx + w / 2.0, 76.0, t.label(), FontKind::MonoBold, 14.0,
            if active { AMBER_HI } else if hov { IVORY } else { MUTED }, 1.0, Align::Center);
        tx += w + 8.0;
    }
    for (label, x0, hit) in [("OPEN TOWER", 984.0, LabHit::OpenTower), ("OPEN LANGFUSE", 1114.0, LabHit::OpenLangfuse)] {
        let hov = hover == Some(hit);
        fill_rr(&mut pix, x0, 54.0, 120.0, 44.0, 6.0, if hov { col(62, 45, 28, 255) } else { col(25, 22, 19, 255) });
        stroke_rr(&mut pix, x0 + 0.5, 54.5, 119.0, 43.0, 6.0, 1.0, if hov { c4(AMBER) } else { c4(BORDER) });
        text(&mut pix, x0 + 60.0, 76.0, label, FontKind::MonoBold, 12.5, if hov { AMBER_HI } else { AMBER }, 0.5, Align::Center);
    }

    match tab {
        Tab::Overview => draw_overview(&mut pix, snap, oci, online, t_sec),
        Tab::Traces => draw_traces(&mut pix, oci),
        Tab::Kanban => draw_kanban(&mut pix, oci),
        Tab::Containers => draw_containers(&mut pix, oci),
    }

    // Footer
    text(&mut pix, 36.0, 704.0, "READ-ONLY TELEMETRY  ·  LOCAL ⇄ OCI  ·  TAILSCALE MESH", FontKind::Mono, 11.0, DIM, 1.0, Align::Left);
    let upd = if snap.updated_at > 0 {
        format!("UPDATED {}", hhmm(&iso_from_unix(snap.updated_at)))
    } else {
        "WAITING FOR TELEMETRY".into()
    };
    text(&mut pix, 1240.0, 704.0, &upd, FontKind::Mono, 11.0, DIM, 0.8, Align::Right);
    pix
}

fn iso_from_unix(ts: i64) -> String {
    // Minimal UTC HH:MM:SS without chrono.
    let secs = ts.rem_euclid(86400);
    format!("{:02}:{:02}:{:02}", secs / 3600, (secs % 3600) / 60, secs % 60)
}

fn draw_overview(pix: &mut Pixmap, snap: &LabSnapshot, oci: Option<&OciSnapshot>, online: bool, t_sec: f32) {
    let local = &snap.local;
    let lsys = &local.system;

    // ---------------- column 1: OCI system + local node + mesh
    let x1 = 40.0;
    let w1 = 360.0;
    card(pix, x1, 112.0, w1, 224.0, "SYSTEM // OCI E5");
    if let Some(o) = oci {
        let s = &o.system;
        text_fit(pix, x1 + 16.0, 160.0, &format!("{} vCPU  {}", s.cpus, s.cpu_model), FontKind::Semi, 14.0, IVORY, 0.1, Align::Left, w1 - 32.0);
        kv(pix, x1 + 16.0, 186.0, w1 - 32.0, "LOAD 1/5/15", &format!("{:.2} / {:.2} / {:.2}", s.load1, s.load5, s.load15), IVORY);
        let ram_f = if s.ram_total > 0 { s.ram_used as f32 / s.ram_total as f32 } else { 0.0 };
        kv(pix, x1 + 16.0, 212.0, w1 - 32.0, "RAM", &format!("{} / {}", fmt_bytes(s.ram_used), fmt_bytes(s.ram_total)), IVORY);
        meter(pix, x1 + 16.0, 224.0, w1 - 32.0, ram_f, if ram_f > 0.88 { RED } else { AMBER });
        let disk_f = if s.disk_total > 0 { s.disk_used as f32 / s.disk_total as f32 } else { 0.0 };
        kv(pix, x1 + 16.0, 250.0, w1 - 32.0, "DISK /", &format!("{} / {}", fmt_bytes(s.disk_used), fmt_bytes(s.disk_total)), IVORY);
        meter(pix, x1 + 16.0, 262.0, w1 - 32.0, disk_f, if disk_f > 0.88 { RED } else { AMBER });
        kv(pix, x1 + 16.0, 288.0, w1 - 32.0, "UPTIME", &uptime_short(s.uptime_sec), MUTED);
        kv(pix, x1 + 16.0, 314.0, w1 - 32.0, "EXPORTER", if online { "LIVE :8790" } else { "CACHE / OFFLINE" }, if online { AMBER_HI } else { RED });
    } else {
        text(pix, x1 + 16.0, 174.0, "MENUNGGU SNAPSHOT OCI…", FontKind::Mono, 13.0, MUTED, 0.8, Align::Left);
        if let Some(e) = &snap.oci_error {
            text_fit(pix, x1 + 16.0, 200.0, e, FontKind::Mono, 11.0, RED, 0.1, Align::Left, w1 - 32.0);
        }
    }

    card(pix, x1, 344.0, w1, 190.0, "LOCAL VICTUS");
    text_fit(pix, x1 + 16.0, 400.0, &format!("{} vCPU  {}", lsys.cpus, lsys.cpu_model), FontKind::Semi, 14.0, IVORY, 0.1, Align::Left, w1 - 32.0);
    kv(pix, x1 + 16.0, 424.0, w1 - 32.0, "LOAD 1/5/15", &format!("{:.2} / {:.2} / {:.2}", lsys.load1, lsys.load5, lsys.load15), IVORY);
    let lram = if lsys.ram_total > 0 { lsys.ram_used as f32 / lsys.ram_total as f32 } else { 0.0 };
    kv(pix, x1 + 16.0, 448.0, w1 - 32.0, "RAM", &format!("{} / {}", fmt_bytes(lsys.ram_used), fmt_bytes(lsys.ram_total)), IVORY);
    meter(pix, x1 + 16.0, 460.0, w1 - 32.0, lram, if lram > 0.88 { RED } else { AMBER });
    let ldisk = if lsys.disk_total > 0 { lsys.disk_used as f32 / lsys.disk_total as f32 } else { 0.0 };
    kv(pix, x1 + 16.0, 484.0, w1 - 32.0, "DISK /", &format!("{} / {}", fmt_bytes(lsys.disk_used), fmt_bytes(lsys.disk_total)), IVORY);
    meter(pix, x1 + 16.0, 496.0, w1 - 32.0, ldisk, if ldisk > 0.88 { RED } else { AMBER });
    let mut sx = x1 + 16.0;
    for svc in &local.services {
        let label = svc.name.to_uppercase();
        let w = chip(pix, sx, 518.0, &label, svc.active);
        sx += w + 6.0;
        if sx > x1 + w1 - 80.0 {
            break;
        }
    }

    card(pix, x1, 542.0, w1, 146.0, "TAILSCALE MESH");
    let lip = if local.tailscale_ip.is_empty() { "100.64.0.1" } else { &local.tailscale_ip };
    let oip = "100.64.0.2";
    fill_rr(pix, x1 + 16.0, 590.0, 146.0, 50.0, 6.0, col(32, 28, 24, 255));
    text(pix, x1 + 26.0, 606.0, "LOCAL VICTUS", FontKind::MonoBold, 10.5, AMBER, 0.6, Align::Left);
    text(pix, x1 + 26.0, 625.0, lip, FontKind::Mono, 12.0, IVORY, 0.2, Align::Left);
    fill_rr(pix, x1 + 200.0, 590.0, 146.0, 50.0, 6.0, col(32, 28, 24, 255));
    text(pix, x1 + 210.0, 606.0, "OCI E5", FontKind::MonoBold, 10.5, AMBER, 0.6, Align::Left);
    text(pix, x1 + 210.0, 625.0, oip, FontKind::Mono, 12.0, IVORY, 0.2, Align::Left);
    line(pix, x1 + 164.0, 615.0, x1 + 198.0, 615.0, 1.8, col(140, 108, 72, 255));
    let ph = ((t_sec * 0.6) % 1.0) as f32;
    fill_circle(pix, x1 + 164.0 + 34.0 * ph, 615.0, 3.2, c4(AMBER_HI));
    let mesh_ok = online;
    dot(pix, x1 + 24.0, 662.0, mesh_ok);
    text(pix, x1 + 38.0, 662.0, if mesh_ok { "MESH ONLINE · DIRECT" } else { "MESH DEGRADED · CACHE" }, FontKind::MonoBold, 11.5, if mesh_ok { IVORY } else { RED }, 0.4, Align::Left);
    text(pix, x1 + 16.0, 681.0, "READ-ONLY · NO SSH POLLING", FontKind::Mono, 10.5, DIM, 0.5, Align::Left);

    // ---------------- column 2: gateway + containers + automation
    let x2 = 416.0;
    let w2 = 400.0;
    card(pix, x2, 112.0, w2, 204.0, "HERMES GATEWAY");
    if let Some(o) = oci {
        let g = &o.gateway;
        dot(pix, x2 + 24.0, 170.0, g.active);
        text(pix, x2 + 38.0, 170.0, &format!("{}  v{}", g.state.to_uppercase(), if g.version.is_empty() { "-" } else { &g.version }), FontKind::MonoBold, 14.5, if g.active { AMBER_HI } else { RED }, 0.5, Align::Left);
        text(pix, x2 + w2 - 16.0, 170.0, &format!("{} / {} PLATFORMS", g.platforms_ok, g.platforms_total), FontKind::Mono, 11.0, MUTED, 0.4, Align::Right);
        // hero metrics: MCP, active workers, profiles
        text(pix, x2 + 16.0, 208.0, if g.mcp_ok { "UP" } else { "DOWN" }, FontKind::MonoBold, 30.0, if g.mcp_ok { AMBER_HI } else { RED }, 0.2, Align::Left);
        text(pix, x2 + 16.0, 228.0, "MCP OCI", FontKind::Mono, 11.0, MUTED, 0.8, Align::Left);
        text(pix, x2 + 156.0, 208.0, &format!("{}", g.active_children), FontKind::MonoBold, 30.0, IVORY, 0.0, Align::Left);
        text(pix, x2 + 156.0, 228.0, "ACTIVE WORKERS", FontKind::Mono, 11.0, MUTED, 0.8, Align::Left);
        text(pix, x2 + 312.0, 208.0, &format!("{}", g.profiles.len()), FontKind::MonoBold, 30.0, AMBER_HI, 0.0, Align::Left);
        text(pix, x2 + 312.0, 228.0, "PROFILES", FontKind::Mono, 11.0, MUTED, 0.8, Align::Left);
        kv(pix, x2 + 16.0, 256.0, w2 - 32.0, "DEFAULT MODEL", &g.default_model, IVORY);
        kv(pix, x2 + 16.0, 280.0, w2 - 32.0, "WORKER MODEL", &g.worker_model, IVORY);
        let mut px = x2 + 16.0;
        for p in g.profiles.iter().take(5) {
            let w = chip(pix, px, 302.0, &p.to_uppercase(), true);
            px += w + 6.0;
            if px > x2 + w2 - 50.0 {
                break;
            }
        }
    } else {
        text(pix, x2 + 16.0, 174.0, "GATEWAY DATA UNAVAILABLE", FontKind::Mono, 13.0, MUTED, 0.8, Align::Left);
    }

    card(pix, x2, 326.0, w2, 180.0, "CONTAINERS // DOCKER");
    if let Some(o) = oci {
        for (i, d) in o.docker.iter().take(4).enumerate() {
            let y = 386.0 + i as f32 * 34.0;
            let ok = d.state == "running" && d.healthy;
            dot(pix, x2 + 24.0, y, ok);
            text_fit(pix, x2 + 38.0, y, &d.name, FontKind::Semi, 14.5, IVORY, 0.1, Align::Left, 185.0);
            let ports = if d.ports.is_empty() { "tunnel".into() } else { d.ports.iter().map(|p| format!(":{p}")).collect::<Vec<_>>().join(" ") };
            text(pix, x2 + w2 - 16.0, y, &format!("{}  {}/{}", ports, d.running, d.containers), FontKind::MonoBold, 11.5, if ok { AMBER } else { RED }, 0.2, Align::Right);
        }
    } else {
        text(pix, x2 + 16.0, 390.0, "NO DOCKER DATA", FontKind::Mono, 13.0, MUTED, 0.8, Align::Left);
    }

    card(pix, x2, 516.0, w2, 172.0, "AUTOMATION & VOICE");
    if let Some(o) = oci {
        let a = &o.automation;
        dot(pix, x2 + 24.0, 574.0, a.wyoming_active);
        text(pix, x2 + 38.0, 574.0, &format!("WYOMING COORDINATOR {}", if a.wyoming_active { "ACTIVE" } else { "DOWN" }), FontKind::MonoBold, 12.0, if a.wyoming_active { IVORY } else { RED }, 0.3, Align::Left);
        dot(pix, x2 + 24.0, 598.0, a.claim_active);
        text(pix, x2 + 38.0, 598.0, &format!("OCI A1 CLAIM · HB {}", hhmm(&a.claim_heartbeat)), FontKind::MonoBold, 12.0, if a.claim_active { IVORY } else { RED }, 0.3, Align::Left);
        for (i, t) in a.timers.iter().take(4).enumerate() {
            let y = 622.0 + i as f32 * 20.0;
            let name = t.name.trim_start_matches("polaharian-").to_uppercase();
            text(pix, x2 + 24.0, y, &name, FontKind::Mono, 11.0, MUTED, 0.4, Align::Left);
            text(pix, x2 + w2 - 16.0, y, &format!("next {}  ·  {}", hhmm(&t.next), t.active), FontKind::Mono, 11.0, if t.active == "active" { AMBER } else { DIM }, 0.2, Align::Right);
        }
    } else {
        text(pix, x2 + 16.0, 574.0, "NO AUTOMATION DATA", FontKind::Mono, 13.0, MUTED, 0.8, Align::Left);
    }

    // ---------------- column 3: workload + langfuse + kanban
    let x3 = 832.0;
    let w3 = 408.0;
    card(pix, x3, 112.0, w3, 126.0, "WORKLOAD DELEGATION");
    if let Some(o) = oci {
        let g = &o.gateway;
        text(pix, x3 + 16.0, 186.0, &format!("{}", g.active_children), FontKind::Semi, 32.0, AMBER_HI, 0.0, Align::Left);
        text(pix, x3 + 16.0, 208.0, "ACTIVE WORKERS", FontKind::Mono, 12.0, MUTED, 0.6, Align::Left);
        text(pix, x3 + 184.0, 186.0, &format!("{}", g.profiles.len()), FontKind::Semi, 32.0, IVORY, 0.0, Align::Left);
        text(pix, x3 + 184.0, 208.0, "PROFILES", FontKind::Mono, 12.0, MUTED, 0.6, Align::Left);
        text_fit(pix, x3 + 16.0, 226.0, &g.profiles.join(" · "), FontKind::Mono, 11.5, MUTED, 0.2, Align::Left, w3 - 32.0);
    } else {
        text(pix, x3 + 16.0, 172.0, "NO WORKLOAD DATA", FontKind::Mono, 13.0, MUTED, 0.8, Align::Left);
    }

    card(pix, x3, 248.0, w3, 252.0, "LANGFUSE TRACES");
    if let Some(o) = oci {
        let lat = o.traces.iter().filter(|t| t.kind == "GENERATION" || !t.model.is_empty())
            .map(|t| t.latency_ms).next()
            .or_else(|| o.sparkline.latency_ms.last().copied()).unwrap_or(0);
        let tok = o.sparkline.tokens.last().copied().unwrap_or(0);
        text(pix, x3 + 16.0, 326.0, &format!("{}", lat), FontKind::Semi, 30.0, AMBER_HI, 0.0, Align::Left);
        text(pix, x3 + 16.0, 345.0, "OTEL LATENCY MS", FontKind::Mono, 12.0, MUTED, 0.5, Align::Left);
        text_fit(pix, x3 + 196.0, 326.0, &format!("{}", tok), FontKind::Semi, 30.0, BLUE, 0.0, Align::Left, 190.0);
        text(pix, x3 + 196.0, 345.0, "TOKEN/JAM", FontKind::Mono, 12.0, MUTED, 0.5, Align::Left);
        sparkline(pix, x3 + 16.0, 356.0, w3 - 32.0, 48.0, &o.sparkline.latency_ms, AMBER);
        sparkline(pix, x3 + 16.0, 410.0, w3 - 32.0, 36.0, &o.sparkline.tokens, BLUE);
        for (i, tr) in o.traces.iter().filter(|t| t.kind == "GENERATION" || !t.model.is_empty()).take(2).enumerate() {
            let y = 466.0 + i as f32 * 20.0;
            dot(pix, x3 + 22.0, y, tr.status == "ok");
            text_fit(pix, x3 + 36.0, y, &format!("{} · {}", tr.name, tr.model), FontKind::MonoBold, 11.0, IVORY, 0.1, Align::Left, 250.0);
            text(pix, x3 + w3 - 16.0, y, &format!("{} ms", tr.latency_ms), FontKind::MonoBold, 11.0, AMBER, 0.1, Align::Right);
        }
    } else {
        text(pix, x3 + 16.0, 326.0, "NO TRACE DATA", FontKind::Mono, 13.0, MUTED, 0.8, Align::Left);
    }

    card(pix, x3, 510.0, w3, 178.0, "KANBAN // HERMES TOWER");
    if let Some(o) = oci {
        let k = &o.kanban;
        text(pix, x3 + 16.0, 590.0, &format!("{}", k.active), FontKind::Semi, 38.0, AMBER_HI, 0.0, Align::Left);
        text(pix, x3 + 78.0, 574.0, "ACTIVE TASKS", FontKind::MonoBold, 13.0, MUTED, 0.6, Align::Left);
        text(pix, x3 + 78.0, 594.0, &format!("{} todo · {} doing · {} done", k.todo, k.doing, k.done), FontKind::Mono, 11.5, DIM, 0.3, Align::Left);
        if k.tasks.is_empty() {
            text(pix, x3 + 16.0, 628.0, "NO ACTIVE TASKS", FontKind::MonoBold, 12.0, MUTED, 0.6, Align::Left);
            text(pix, x3 + 16.0, 650.0, "kanban.db read-only · kosong", FontKind::Mono, 11.0, DIM, 0.3, Align::Left);
        } else {
            for (i, t) in k.tasks.iter().take(4).enumerate() {
                let y = 620.0 + i as f32 * 19.0;
                text_fit(pix, x3 + 16.0, y, &format!("P{}  {}", t.priority, t.title), FontKind::Mono, 11.5, IVORY, 0.1, Align::Left, w3 - 32.0);
            }
        }
    } else {
        text(pix, x3 + 16.0, 574.0, "NO KANBAN DATA", FontKind::Mono, 13.0, MUTED, 0.8, Align::Left);
    }
}

fn draw_traces(pix: &mut Pixmap, oci: Option<&OciSnapshot>) {
    let x = 40.0;
    let w = 1200.0;
    card(pix, x, 112.0, w, 360.0, "OTEL TRACES // LANGFUSE-LITE (READ-ONLY)");
    if let Some(o) = oci {
        let cols = [x + 16.0, x + 300.0, x + 560.0, x + 700.0, x + 850.0, x + 1000.0];
        for (i, h) in ["NAME", "MODEL", "LATENCY", "TOKENS", "STATUS", "START"].iter().enumerate() {
            text(pix, cols[i], 166.0, h, FontKind::MonoBold, 11.5, MUTED, 0.8, Align::Left);
        }
        line(pix, x + 16.0, 178.0, x + w - 16.0, 178.0, 1.0, c4(BORDER));
        for (i, tr) in o.traces.iter().take(8).enumerate() {
            let y = 204.0 + i as f32 * 32.0;
            if i % 2 == 0 {
                fill_rr(pix, x + 10.0, y - 14.0, w - 20.0, 28.0, 4.0, col(26, 23, 20, 255));
            }
            let ok = tr.status == "ok";
            dot(pix, x + 22.0, y, ok);
            text_fit(pix, cols[0] + 12.0, y, &tr.name, FontKind::Semi, 13.0, IVORY, 0.1, Align::Left, 250.0);
            text_fit(pix, cols[1], y, if tr.model.is_empty() { "-" } else { &tr.model }, FontKind::Mono, 12.0, AMBER, 0.1, Align::Left, 240.0);
            text(pix, cols[2], y, &format!("{} ms", tr.latency_ms), FontKind::MonoBold, 12.0, IVORY, 0.1, Align::Left);
            text(pix, cols[3], y, &format!("{}", tr.tokens), FontKind::Mono, 12.0, BLUE, 0.1, Align::Left);
            text(pix, cols[4], y, &tr.status.to_uppercase(), FontKind::MonoBold, 11.5, if ok { AMBER } else { RED }, 0.2, Align::Left);
            text(pix, cols[5], y, &hhmm(&tr.start), FontKind::Mono, 11.5, MUTED, 0.1, Align::Left);
        }
    } else {
        text(pix, x + 20.0, 170.0, "MENUNGGU SNAPSHOT OCI…", FontKind::Mono, 14.0, MUTED, 0.8, Align::Left);
    }
    card(pix, x, 486.0, 590.0, 202.0, "LATENCY SPARKLINE (MS)");
    if let Some(o) = oci {
        sparkline(pix, x + 16.0, 530.0, 558.0, 140.0, &o.sparkline.latency_ms, AMBER);
    }
    card(pix, x + 610.0, 486.0, 590.0, 202.0, "TOKEN SPARKLINE");
    if let Some(o) = oci {
        sparkline(pix, x + 626.0, 530.0, 558.0, 140.0, &o.sparkline.tokens, BLUE);
    }
}

fn draw_kanban(pix: &mut Pixmap, oci: Option<&OciSnapshot>) {
    let x = 40.0;
    let w = 1200.0;
    card(pix, x, 112.0, w, 120.0, "KANBAN SUMMARY // ~/.hermes-tower/kanban.db");
    if let Some(o) = oci {
        let k = &o.kanban;
        for (i, (label, val, colr)) in [
            ("ACTIVE", k.active, AMBER_HI),
            ("TODO", k.todo, IVORY),
            ("IN PROGRESS", k.doing, AMBER),
            ("DONE", k.done, MUTED),
        ]
        .iter()
        .enumerate()
        {
            let cx = x + 40.0 + i as f32 * 290.0;
            text(pix, cx, 160.0, &format!("{val}"), FontKind::Semi, 44.0, *colr, 0.0, Align::Left);
            text(pix, cx, 198.0, label, FontKind::MonoBold, 12.0, MUTED, 0.8, Align::Left);
        }
    }
    card(pix, x, 246.0, w, 442.0, "ACTIVE TASKS (IN PROGRESS / TODO)");
    if let Some(o) = oci {
        let k = &o.kanban;
        if k.tasks.is_empty() {
            text(pix, x + 24.0, 320.0, "NO ACTIVE TASKS", FontKind::MonoBold, 17.0, MUTED, 1.0, Align::Left);
            text(pix, x + 24.0, 352.0, "Database kanban.db dibaca read-only dan saat ini kosong.", FontKind::Mono, 13.0, DIM, 0.3, Align::Left);
            text(pix, x + 24.0, 376.0, "Room 3 tidak menulis atau mengubah task apa pun.", FontKind::Mono, 13.0, DIM, 0.3, Align::Left);
        } else {
            for (i, t) in k.tasks.iter().take(5).enumerate() {
                let y = 300.0 + i as f32 * 72.0;
                fill_rr(pix, x + 16.0, y - 28.0, w - 32.0, 62.0, 8.0, c4(PANEL2));
                stroke_rr(pix, x + 16.5, y - 27.5, w - 33.0, 61.0, 8.0, 1.0, c4(BORDER));
                text(pix, x + 32.0, y - 5.0, &format!("P{}", t.priority), FontKind::MonoBold, 13.0, AMBER, 0.5, Align::Left);
                text_fit(pix, x + 78.0, y - 5.0, &t.title, FontKind::Semi, 16.0, IVORY, 0.1, Align::Left, w - 310.0);
                text(pix, x + w - 32.0, y - 5.0, &t.status.to_uppercase(), FontKind::MonoBold, 12.0, AMBER_HI, 0.4, Align::Right);
                text(pix, x + 78.0, y + 19.0, &format!("{}  ·  {}", t.id, if t.assignee.is_empty() { "unassigned" } else { &t.assignee }), FontKind::Mono, 11.5, MUTED, 0.3, Align::Left);
            }
        }
    } else {
        text(pix, x + 24.0, 300.0, "MENUNGGU SNAPSHOT OCI…", FontKind::Mono, 14.0, MUTED, 0.8, Align::Left);
    }
}

fn draw_containers(pix: &mut Pixmap, oci: Option<&OciSnapshot>) {
    let x = 40.0;
    let w = 1200.0;
    card(pix, x, 112.0, w, 576.0, "DOCKER // OCI E5 (READ-ONLY)");
    if let Some(o) = oci {
        for (i, d) in o.docker.iter().enumerate() {
            let y = 168.0 + i as f32 * 126.0;
            fill_rr(pix, x + 16.0, y, w - 32.0, 108.0, 10.0, c4(PANEL2));
            stroke_rr(pix, x + 16.5, y + 0.5, w - 33.0, 107.0, 10.0, 1.2, c4(BORDER));
            let ok = d.state == "running" && d.healthy;
            dot(pix, x + 40.0, y + 30.0, ok);
            text(pix, x + 56.0, y + 30.0, &d.name, FontKind::Semi, 20.0, IVORY, 0.1, Align::Left);
            text(pix, x + w - 32.0, y + 30.0, &format!("{}  ·  {}/{} RUNNING", d.state.to_uppercase(), d.running, d.containers), FontKind::MonoBold, 12.5, if ok { AMBER_HI } else { RED }, 0.5, Align::Right);
            let ports = if d.ports.is_empty() { "no public port (tunnel)".into() } else { d.ports.iter().map(|p| format!(":{p}")).collect::<Vec<_>>().join("  ") };
            text(pix, x + 56.0, y + 58.0, &format!("PORTS  {ports}"), FontKind::MonoBold, 12.5, AMBER, 0.3, Align::Left);
            text_fit(pix, x + 56.0, y + 82.0, &format!("IMAGE  {}", d.image), FontKind::Mono, 11.5, MUTED, 0.1, Align::Left, w - 100.0);
            text_fit(pix, x + w - 32.0, y + 82.0, &d.status, FontKind::Mono, 11.0, DIM, 0.1, Align::Right, 300.0);
        }
    } else {
        text(pix, x + 24.0, 170.0, "MENUNGGU SNAPSHOT OCI…", FontKind::Mono, 14.0, MUTED, 0.8, Align::Left);
    }
}
