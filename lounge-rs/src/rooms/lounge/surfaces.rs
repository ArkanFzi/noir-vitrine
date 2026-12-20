// Phase 2 surfaces: credenza lyrics, coffee-table UI, TV fallback UI.
// Port of lounge-app/src/render/SurfaceOverlay.js and index.html TV CSS.
use crate::rooms::lounge::bridge::ArtImage;
use crate::rooms::lounge::lyrics::LyricsModel;
use crate::rooms::lounge::text::{draw_text, measure, truncate, Align, Baseline, FontKind, TextShadow, TextStyle};
use tiny_skia::{
    Color, FillRule, GradientStop, LinearGradient, LineCap, LineJoin, Paint, Path, PathBuilder,
    Pixmap, Point, RadialGradient, Rect, SpreadMode, Stroke, Transform,
};

pub const LYRICS_W: u32 = 1344;
pub const LYRICS_H: u32 = 300;
pub const TABLE_W: u32 = 1600;
pub const TABLE_H: u32 = 840;
pub const TV_W: u32 = 680;
pub const TV_H: u32 = 384;

pub const COVER_X: f32 = 58.0;
pub const COVER_Y: f32 = 170.0;
pub const COVER_S: f32 = 500.0;
pub const COVER_R: f32 = 42.0;
pub const MAIN_X: f32 = 620.0;
pub const MAIN_W: f32 = 916.0;
pub const WAVE_X: f32 = 620.0;
pub const WAVE_Y: f32 = 360.0;
pub const WAVE_W: f32 = 916.0;
pub const WAVE_H: f32 = 250.0;
pub const WAVE_BARS: usize = 48;
pub const WAVE_GAP: f32 = 5.0;
pub const PROGRESS_Y: f32 = 656.0;
pub const PROGRESS_BAR_H: f32 = 24.0;
pub const PROGRESS_BAR_X: f32 = 770.0;
pub const PROGRESS_BAR_W: f32 = 616.0;
pub const PREV: (f32, f32, f32) = (720.0, 758.0, 54.0);
pub const PLAY: (f32, f32, f32) = (860.0, 758.0, 74.0);
pub const NEXT: (f32, f32, f32) = (1000.0, 758.0, 54.0);
pub const VOL_ICON: (f32, f32) = (1116.0, 758.0);
pub const VOL_BAR_X: f32 = 1180.0;
pub const VOL_BAR_Y: f32 = 745.0;
pub const VOL_BAR_W: f32 = 356.0;
pub const VOL_BAR_H: f32 = 26.0;
pub const HIT_SLOP: f32 = 18.0;

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum TableHit {
    Prev,
    Play,
    Next,
    Seek(f32),
    Volume(f32),
}

fn clamp01(v: f32) -> f32 {
    v.clamp(0.0, 1.0)
}

pub fn hit_table_control(px: f32, py: f32) -> Option<TableHit> {
    let dist2 = |cx: f32, cy: f32| (px - cx) * (px - cx) + (py - cy) * (py - cy);
    if dist2(PREV.0, PREV.1) <= (PREV.2 + HIT_SLOP).powi(2) {
        return Some(TableHit::Prev);
    }
    if dist2(PLAY.0, PLAY.1) <= (PLAY.2 + HIT_SLOP).powi(2) {
        return Some(TableHit::Play);
    }
    if dist2(NEXT.0, NEXT.1) <= (NEXT.2 + HIT_SLOP).powi(2) {
        return Some(TableHit::Next);
    }
    // progress hit rect: x=750, y=606, w=656, h=100
    if px >= 750.0 && px <= 1406.0 && py >= 606.0 && py <= 706.0 {
        return Some(TableHit::Seek(clamp01((px - PROGRESS_BAR_X) / PROGRESS_BAR_W)));
    }
    // volume hit rect: x=1146, y=688, w=400, h=140
    if px >= 1146.0 && px <= 1546.0 && py >= 688.0 && py <= 828.0 {
        return Some(TableHit::Volume(clamp01((px - VOL_BAR_X) / VOL_BAR_W)));
    }
    None
}

pub fn hit_table_uv(u: f32, v: f32) -> Option<TableHit> {
    if !(0.0..=1.0).contains(&u) || !(0.0..=1.0).contains(&v) {
        return None;
    }
    hit_table_control(u * TABLE_W as f32, v * TABLE_H as f32)
}

#[derive(Clone, Debug, PartialEq)]
pub struct TableModel {
    pub title: String,
    pub artist: String,
    pub album: String,
    pub elapsed_ms: f64,
    pub total_ms: f64,
    pub progress_ratio: f32,
    pub volume: f32,
    pub playing: bool,
    pub fft: [f32; 48],
    pub art_key: String,
    pub t_sec: f32,
}

impl Default for TableModel {
    fn default() -> Self {
        Self {
            title: String::new(),
            artist: String::new(),
            album: String::new(),
            elapsed_ms: 0.0,
            total_ms: 0.0,
            progress_ratio: 0.0,
            volume: 0.0,
            playing: false,
            fft: [0.0; 48],
            art_key: String::new(),
            t_sec: 0.0,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub enum TvMode {
    #[default]
    Standby,
    KenBurns,
    Video,
}

#[derive(Clone, Debug, PartialEq, Default)]
pub struct TvUiModel {
    pub mode: TvMode,
    pub title: String,
    pub artist: String,
    pub album: String,
    pub art_key: String,
}

// ---------------------------------------------------------------------------
// Drawing helpers
// ---------------------------------------------------------------------------

fn c(r: u8, g: u8, b: u8, a: u8) -> Color {
    Color::from_rgba8(r, g, b, a)
}

fn solid(color: Color) -> Paint<'static> {
    let mut p = Paint::default();
    p.set_color(color);
    p.anti_alias = true;
    p
}

fn round_rect_path(x: f32, y: f32, w: f32, h: f32, r: f32) -> Option<Path> {
    if w <= 0.0 || h <= 0.0 {
        return None;
    }
    let r = r.max(0.0).min(w / 2.0).min(h / 2.0);
    let mut pb = PathBuilder::new();
    if r <= 0.01 {
        pb.push_rect(Rect::from_xywh(x, y, w, h)?);
        return pb.finish();
    }
    let k = 0.5522847498 * r;
    pb.move_to(x + r, y);
    pb.line_to(x + w - r, y);
    pb.cubic_to(x + w - r + k, y, x + w, y + r - k, x + w, y + r);
    pb.line_to(x + w, y + h - r);
    pb.cubic_to(x + w, y + h - r + k, x + w - r + k, y + h, x + w - r, y + h);
    pb.line_to(x + r, y + h);
    pb.cubic_to(x + r - k, y + h, x, y + h - r + k, x, y + h - r);
    pb.line_to(x, y + r);
    pb.cubic_to(x, y + r - k, x + r - k, y, x + r, y);
    pb.close();
    pb.finish()
}

fn fill_round_rect(pix: &mut Pixmap, x: f32, y: f32, w: f32, h: f32, r: f32, paint: &Paint) {
    if let Some(path) = round_rect_path(x, y, w, h, r) {
        pix.fill_path(&path, paint, FillRule::Winding, Transform::identity(), None);
    }
}

fn stroke_round_rect(
    pix: &mut Pixmap,
    x: f32,
    y: f32,
    w: f32,
    h: f32,
    r: f32,
    lw: f32,
    paint: &Paint,
) {
    if let Some(path) = round_rect_path(x, y, w, h, r) {
        let mut st = Stroke::default();
        st.width = lw;
        st.line_join = LineJoin::Round;
        pix.stroke_path(&path, paint, &st, Transform::identity(), None);
    }
}

fn fill_circle(pix: &mut Pixmap, cx: f32, cy: f32, r: f32, paint: &Paint) {
    if let Some(path) = PathBuilder::from_circle(cx, cy, r) {
        pix.fill_path(&path, paint, FillRule::Winding, Transform::identity(), None);
    }
}

fn stroke_circle(pix: &mut Pixmap, cx: f32, cy: f32, r: f32, lw: f32, paint: &Paint) {
    if let Some(path) = PathBuilder::from_circle(cx, cy, r) {
        let mut st = Stroke::default();
        st.width = lw;
        st.line_cap = LineCap::Round;
        pix.stroke_path(&path, paint, &st, Transform::identity(), None);
    }
}

fn arc_path(cx: f32, cy: f32, r: f32, a0: f32, a1: f32) -> Option<Path> {
    let mut pb = PathBuilder::new();
    let steps = ((a1 - a0).abs() / (std::f32::consts::FRAC_PI_2)).ceil().max(1.0) as usize;
    let da = (a1 - a0) / steps as f32;
    let x0 = cx + r * a0.cos();
    let y0 = cy + r * a0.sin();
    pb.move_to(x0, y0);
    for i in 0..steps {
        let s = a0 + da * i as f32;
        let e = s + da;
        let alpha = 4.0 / 3.0 * (da.abs() / 4.0).tan();
        let p0 = (cx + r * s.cos(), cy + r * s.sin());
        let p3 = (cx + r * e.cos(), cy + r * e.sin());
        let p1 = (
            p0.0 - alpha * r * s.sin(),
            p0.1 + alpha * r * s.cos(),
        );
        let p2 = (
            p3.0 + alpha * r * e.sin(),
            p3.1 - alpha * r * e.cos(),
        );
        pb.cubic_to(p1.0, p1.1, p2.0, p2.1, p3.0, p3.1);
    }
    pb.finish()
}

fn soft_glow_circle(pix: &mut Pixmap, cx: f32, cy: f32, r: f32, color: [u8; 4], blur: f32) {
    // Cheap layered glow (no blur filter available in tiny-skia).
    let layers = 8;
    for i in 0..layers {
        let t = i as f32 / layers as f32;
        let rr = r + blur * (1.0 - t);
        let a = ((color[3] as f32 / 255.0) * 0.16 * (0.35 + t * 0.65) * 255.0).round() as u8;
        let mut p = solid(c(color[0], color[1], color[2], a));
        p.blend_mode = tiny_skia::BlendMode::SourceOver;
        fill_circle(pix, cx, cy, rr, &p);
    }
}

fn soft_shadow_round_rect(
    pix: &mut Pixmap,
    x: f32,
    y: f32,
    w: f32,
    h: f32,
    r: f32,
    blur: f32,
    color: [u8; 4],
) {
    let layers = 10;
    for i in 0..layers {
        let t = i as f32 / layers as f32;
        let grow = blur * (1.0 - t);
        let a = ((color[3] as f32 / 255.0) * 0.12 * (0.4 + t * 0.6) * 255.0).round() as u8;
        let p = solid(c(color[0], color[1], color[2], a));
        fill_round_rect(pix, x - grow, y - grow, w + grow * 2.0, h + grow * 2.0, r + grow, &p);
    }
}

fn radial_paint(cx: f32, cy: f32, radius: f32, stops: &[(f32, Color)]) -> Option<Paint<'static>> {
    let gstops: Vec<GradientStop> = stops.iter().map(|(p, c)| GradientStop::new(*p, *c)).collect();
    let shader = RadialGradient::new(
        Point::from_xy(cx, cy),
        Point::from_xy(cx, cy),
        radius,
        gstops,
        SpreadMode::Pad,
        Transform::identity(),
    )?;
    let mut p = Paint::default();
    p.shader = shader;
    p.anti_alias = true;
    Some(p)
}

fn linear_paint(x0: f32, y0: f32, x1: f32, y1: f32, stops: &[(f32, Color)]) -> Option<Paint<'static>> {
    let gstops: Vec<GradientStop> = stops.iter().map(|(p, c)| GradientStop::new(*p, *c)).collect();
    let shader = LinearGradient::new(
        Point::from_xy(x0, y0),
        Point::from_xy(x1, y1),
        gstops,
        SpreadMode::Pad,
        Transform::identity(),
    )?;
    let mut p = Paint::default();
    p.shader = shader;
    p.anti_alias = true;
    Some(p)
}

fn fmt_time(ms: f64) -> String {
    let s = (ms.max(0.0) / 1000.0).floor() as i64;
    format!("{:02}:{:02}", s / 60, s % 60)
}

fn rounded_rect_coverage(px: f32, py: f32, x: f32, y: f32, w: f32, h: f32, r: f32) -> f32 {
    let r = r.max(0.0).min(w / 2.0).min(h / 2.0);
    let cx = x + w / 2.0;
    let cy = y + h / 2.0;
    let qx = (px - cx).abs() - (w / 2.0 - r);
    let qy = (py - cy).abs() - (h / 2.0 - r);
    let dist = (qx.max(0.0).powi(2) + qy.max(0.0).powi(2)).sqrt() + qx.max(qy).min(0.0) - r;
    (0.5 - dist).clamp(0.0, 1.0)
}

fn blend_over(data: &mut [u8], idx: usize, sr: f32, sg: f32, sb: f32, sa: f32) {
    let inv = 1.0 - sa;
    data[idx] = (sr + data[idx] as f32 * inv).min(255.0).round() as u8;
    data[idx + 1] = (sg + data[idx + 1] as f32 * inv).min(255.0).round() as u8;
    data[idx + 2] = (sb + data[idx + 2] as f32 * inv).min(255.0).round() as u8;
    data[idx + 3] = (sa * 255.0 + data[idx + 3] as f32 * inv).min(255.0).round() as u8;
}

#[allow(clippy::too_many_arguments)]
fn composite_cover(
    pix: &mut Pixmap,
    art: &ArtImage,
    x: f32,
    y: f32,
    w: f32,
    h: f32,
    r: f32,
    opacity: f32,
) {
    if art.width == 0 || art.height == 0 || w <= 0.0 || h <= 0.0 {
        return;
    }
    let iw = art.width as f32;
    let ih = art.height as f32;
    let side = iw.min(ih);
    let sx = (iw - side) / 2.0;
    let sy = (ih - side) / 2.0;
    let pw = pix.width() as i32;
    let ph = pix.height() as i32;
    let x0 = x.floor() as i32;
    let y0 = y.floor() as i32;
    let x1 = (x + w).ceil() as i32;
    let y1 = (y + h).ceil() as i32;
    let pw_u = pix.width() as usize;
    let data = pix.data_mut();
    for py in y0.max(0)..y1.min(ph) {
        for px in x0.max(0)..x1.min(pw) {
            let fx = px as f32 + 0.5;
            let fy = py as f32 + 0.5;
            let cov = rounded_rect_coverage(fx, fy, x, y, w, h, r);
            if cov <= 0.0 {
                continue;
            }
            let u = (fx - x) / w;
            let v = (fy - y) / h;
            let src_x = sx + u * side - 0.5;
            let src_y = sy + v * side - 0.5;
            let ix = src_x.floor() as i32;
            let iy = src_y.floor() as i32;
            let tx = src_x - ix as f32;
            let ty = src_y - iy as f32;
            let sample = |sx_i: i32, sy_i: i32| -> [f32; 4] {
                let cx = sx_i.clamp(0, art.width as i32 - 1) as usize;
                let cy = sy_i.clamp(0, art.height as i32 - 1) as usize;
                let o = (cy * art.width as usize + cx) * 4;
                [
                    art.rgba[o] as f32,
                    art.rgba[o + 1] as f32,
                    art.rgba[o + 2] as f32,
                    art.rgba[o + 3] as f32,
                ]
            };
            let p00 = sample(ix, iy);
            let p10 = sample(ix + 1, iy);
            let p01 = sample(ix, iy + 1);
            let p11 = sample(ix + 1, iy + 1);
            let mut px_out = [0.0f32; 4];
            for ch in 0..4 {
                let top = p00[ch] * (1.0 - tx) + p10[ch] * tx;
                let bot = p01[ch] * (1.0 - tx) + p11[ch] * tx;
                px_out[ch] = top * (1.0 - ty) + bot * ty;
            }
            let a = (px_out[3] / 255.0) * cov * opacity;
            if a <= 0.0 {
                continue;
            }
            let sr = px_out[0] * a;
            let sg = px_out[1] * a;
            let sb = px_out[2] * a;
            let idx = (py as usize * pw_u + px as usize) * 4;
            blend_over(data, idx, sr, sg, sb, a);
        }
    }
}

// ---------------------------------------------------------------------------
// Lyrics surface (1344x300)
// ---------------------------------------------------------------------------

pub fn draw_lyrics(model: &LyricsModel) -> Pixmap {
    let mut pix = Pixmap::new(LYRICS_W, LYRICS_H).expect("pixmap lyrics");
    let w = LYRICS_W as f32;
    let h = LYRICS_H as f32;

    // Smoked-glass backdrop.
    if let Some(p) = radial_paint(
        w * 0.5,
        h * 0.5,
        w * 0.56,
        &[
            (0.0, c(7, 5, 4, 107)),
            (0.68, c(7, 5, 4, 77)),
            (1.0, c(7, 5, 4, 20)),
        ],
    ) {
        fill_round_rect(&mut pix, 4.0, 4.0, w - 8.0, h - 8.0, 22.0, &p);
    }

    let has_line = model.texts.iter().any(|t| !t.trim().is_empty());
    if !has_line {
        if !model.status.is_empty() {
            let style = TextStyle {
                kind: FontKind::Medium,
                size: 42.0,
                spacing: 5.0,
                color: [255, 222, 184, 148],
            };
            let text = truncate(style.kind, style.size, style.spacing, &model.status, w - 140.0);
            draw_text(&mut pix, w / 2.0, h / 2.0, &text, &style, Align::Center, Baseline::Middle, None);
        }
        return pix;
    }

    let pad_y = 14.0;
    let slot_h = (h - pad_y * 2.0) / 4.0;
    let max_w = w - 96.0;
    for k in 0..4 {
        let text = &model.texts[k];
        if text.trim().is_empty() {
            continue;
        }
        let cy = pad_y + slot_h * (k as f32 + 0.5);
        let active = k as i32 == model.active_slot;
        let style = if active {
            TextStyle {
                kind: FontKind::Semi,
                size: 56.0,
                spacing: 0.8,
                color: [255, 246, 232, 255],
            }
        } else {
            TextStyle {
                kind: FontKind::Medium,
                size: 42.0,
                spacing: 0.5,
                color: [255, 240, 222, 173],
            }
        };
        let shadow = if active {
            Some(TextShadow { color: [255, 176, 96, 148], blur: 20.0, dx: 0.0, dy: 0.0 })
        } else {
            Some(TextShadow { color: [0, 0, 0, 140], blur: 10.0, dx: 0.0, dy: 0.0 })
        };
        let t = truncate(style.kind, style.size, style.spacing, text, max_w);
        draw_text(&mut pix, w / 2.0, cy + 1.0, &t, &style, Align::Center, Baseline::Middle, shadow);
    }
    pix
}

// ---------------------------------------------------------------------------
// Coffee-table surface (1600x840)
// ---------------------------------------------------------------------------

fn draw_speaker_icon(pix: &mut Pixmap, cx: f32, cy: f32) {
    let p = solid(c(255, 232, 200, 255));
    let mut pb = PathBuilder::new();
    pb.move_to(cx - 30.0, cy - 12.0);
    pb.line_to(cx - 12.0, cy - 12.0);
    pb.line_to(cx + 12.0, cy - 34.0);
    pb.line_to(cx + 12.0, cy + 34.0);
    pb.line_to(cx - 12.0, cy + 12.0);
    pb.line_to(cx - 30.0, cy + 12.0);
    pb.close();
    if let Some(path) = pb.finish() {
        pix.fill_path(&path, &p, FillRule::Winding, Transform::identity(), None);
    }
    let mut st = Stroke::default();
    st.width = 5.0;
    st.line_cap = LineCap::Round;
    if let Some(a) = arc_path(cx + 14.0, cy, 22.0, -0.65, 0.65) {
        pix.stroke_path(&a, &p, &st, Transform::identity(), None);
    }
    if let Some(a) = arc_path(cx + 14.0, cy, 40.0, -0.65, 0.65) {
        let mut p2 = solid(c(255, 232, 200, 140));
        p2.set_color(c(255, 232, 200, 140));
        pix.stroke_path(&a, &p2, &st, Transform::identity(), None);
    }
}

fn draw_control_bg(pix: &mut Pixmap, btn: (f32, f32, f32), big: bool) {
    let (cx, cy, r) = btn;
    if big {
        soft_glow_circle(pix, cx, cy, r, [255, 160, 70, 130], 32.0);
    } else {
        soft_glow_circle(pix, cx, cy, r, [0, 0, 0, 120], 18.0);
    }
    let bg = if big { c(255, 168, 78, 61) } else { c(24, 16, 10, 122) };
    fill_circle(pix, cx, cy, r, &solid(bg));
    let border = if big { c(255, 220, 174, 224) } else { c(255, 200, 140, 163) };
    let lw = if big { 6.0 } else { 5.0 };
    stroke_circle(pix, cx, cy, r, lw, &solid(border));
}

fn draw_control_icon(pix: &mut Pixmap, btn: (f32, f32, f32), kind: &str, big: bool) {
    let (cx, cy, r) = btn;
    let _ = big;
    let fg = solid(c(255, 244, 228, 255));
    let s = r * 0.46;
    match kind {
        "play" => {
            let mut pb = PathBuilder::new();
            pb.move_to(cx - s * 0.55, cy - s);
            pb.line_to(cx + s * 0.92, cy);
            pb.line_to(cx - s * 0.55, cy + s);
            pb.close();
            if let Some(p) = pb.finish() {
                pix.fill_path(&p, &fg, FillRule::Winding, Transform::identity(), None);
            }
        }
        "pause" => {
            let bw = s * 0.44;
            let bh = s * 2.0;
            fill_round_rect(pix, cx - s * 0.82, cy - bh / 2.0, bw, bh, bw * 0.35, &fg);
            fill_round_rect(pix, cx + s * 0.36, cy - bh / 2.0, bw, bh, bw * 0.35, &fg);
        }
        "prev" | "next" => {
            let dir = if kind == "next" { 1.0 } else { -1.0 };
            let mut pb = PathBuilder::new();
            pb.move_to(cx - dir * s * 0.9, cy - s);
            pb.line_to(cx + dir * s * 0.05, cy);
            pb.line_to(cx - dir * s * 0.9, cy + s);
            pb.close();
            if let Some(p) = pb.finish() {
                pix.fill_path(&p, &fg, FillRule::Winding, Transform::identity(), None);
            }
            let bx = if dir > 0.0 { cx + s * 0.22 } else { cx - s * 0.56 };
            fill_round_rect(pix, bx, cy - s, s * 0.34, s * 2.0, s * 0.16, &fg);
        }
        _ => {}
    }
}

/// Static layer of the coffee-table UI: scrim, cover, metadata, track backgrounds,
/// button rings and static icons. Cached across redraws while the track/art stay same.
fn draw_table_base(model: &TableModel, art: Option<&ArtImage>) -> Pixmap {
    let mut pix = Pixmap::new(TABLE_W, TABLE_H).expect("pixmap table");
    let w = TABLE_W as f32;
    let h = TABLE_H as f32;

    // Scrim.
    if let Some(p) = radial_paint(
        w * 0.5,
        h * 0.5,
        w * 0.64,
        &[
            (0.0, c(7, 5, 4, 173)),
            (0.55, c(7, 5, 4, 140)),
            (0.84, c(7, 5, 4, 71)),
            (1.0, c(7, 5, 4, 0)),
        ],
    ) {
        fill_round_rect(&mut pix, 10.0, 10.0, w - 20.0, h - 20.0, 72.0, &p);
    }

    // Cover shadow / background.
    soft_shadow_round_rect(&mut pix, COVER_X, COVER_Y + 12.0, COVER_S, COVER_S, COVER_R, 36.0, [0, 0, 0, 160]);
    fill_round_rect(
        &mut pix,
        COVER_X,
        COVER_Y,
        COVER_S,
        COVER_S,
        COVER_R,
        &solid(c(255, 200, 150, 20)),
    );

    if let Some(art) = art {
        composite_cover(&mut pix, art, COVER_X, COVER_Y, COVER_S, COVER_S, COVER_R, 1.0);
    } else {
        // Placeholder gradient + vinyl disc.
        if let Some(g) = linear_paint(
            COVER_X,
            COVER_Y,
            COVER_X + COVER_S,
            COVER_Y + COVER_S,
            &[(0.0, c(36, 24, 18, 255)), (1.0, c(13, 9, 7, 255))],
        ) {
            fill_round_rect(&mut pix, COVER_X, COVER_Y, COVER_S, COVER_S, COVER_R, &g);
        }
        fill_circle(
            &mut pix,
            COVER_X + COVER_S / 2.0,
            COVER_Y + COVER_S / 2.0,
            COVER_S * 0.31,
            &solid(c(255, 190, 120, 26)),
        );
        fill_circle(
            &mut pix,
            COVER_X + COVER_S / 2.0,
            COVER_Y + COVER_S / 2.0,
            COVER_S * 0.09,
            &solid(c(255, 214, 166, 61)),
        );
    }
    stroke_round_rect(
        &mut pix,
        COVER_X,
        COVER_Y,
        COVER_S,
        COVER_S,
        COVER_R,
        4.0,
        &solid(c(255, 200, 140, 87)),
    );

    // Title + artist.
    let title_text = model.title.as_str();
    let artist_text = model.artist.as_str();
    let mut title_size = 96.0f32;
    while title_size > 64.0 && measure(FontKind::Semi, title_size, 1.0, title_text) > MAIN_W {
        title_size -= 4.0;
    }
    let title_style = TextStyle {
        kind: FontKind::Semi,
        size: title_size,
        spacing: 1.0,
        color: [255, 246, 232, 255],
    };
    let title_trunc = truncate(title_style.kind, title_style.size, title_style.spacing, title_text, MAIN_W);
    draw_text(
        &mut pix,
        MAIN_X,
        226.0,
        &title_trunc,
        &title_style,
        Align::Left,
        Baseline::Alphabetic,
        Some(TextShadow { color: [0, 0, 0, 166], blur: 14.0, dx: 0.0, dy: 0.0 }),
    );
    let artist_style = TextStyle {
        kind: FontKind::Medium,
        size: 54.0,
        spacing: 1.4,
        color: [255, 216, 168, 224],
    };
    let artist_trunc = truncate(artist_style.kind, artist_style.size, artist_style.spacing, artist_text, MAIN_W);
    draw_text(
        &mut pix,
        MAIN_X,
        304.0,
        &artist_trunc,
        &artist_style,
        Align::Left,
        Baseline::Alphabetic,
        None,
    );

    // Static tracks and button rings/icons.
    fill_round_rect(
        &mut pix,
        PROGRESS_BAR_X,
        PROGRESS_Y - PROGRESS_BAR_H / 2.0,
        PROGRESS_BAR_W,
        PROGRESS_BAR_H,
        PROGRESS_BAR_H / 2.0,
        &solid(c(255, 204, 150, 56)),
    );
    draw_control_bg(&mut pix, PREV, false);
    draw_control_bg(&mut pix, PLAY, true);
    draw_control_bg(&mut pix, NEXT, false);
    draw_control_icon(&mut pix, PREV, "prev", false);
    draw_control_icon(&mut pix, NEXT, "next", false);
    draw_speaker_icon(&mut pix, VOL_ICON.0, VOL_ICON.1);
    fill_round_rect(
        &mut pix,
        VOL_BAR_X,
        VOL_BAR_Y,
        VOL_BAR_W,
        VOL_BAR_H,
        VOL_BAR_H / 2.0,
        &solid(c(255, 204, 150, 56)),
    );
    pix
}

/// Dynamic layer: waveform, elapsed/total time, progress fill/knob, play/pause
/// icon and volume fill/knob.
fn draw_table_dynamic(pix: &mut Pixmap, model: &TableModel) {
    // 48-band waveform.
    let bar_w = (WAVE_W - WAVE_GAP * (WAVE_BARS as f32 - 1.0)) / WAVE_BARS as f32;
    let cy = WAVE_Y + WAVE_H / 2.0;
    let max_h = WAVE_H * 0.92;
    let min_h: f32 = 16.0;
    if let Some(wave_paint) = linear_paint(
        0.0,
        WAVE_Y,
        0.0,
        WAVE_Y + WAVE_H,
        &[
            (0.0, c(255, 231, 194, 255)),
            (0.55, c(255, 180, 102, 255)),
            (1.0, c(255, 150, 70, 219)),
        ],
    ) {
        for i in 0..WAVE_BARS {
            let band = clamp01(model.fft.get(i).copied().unwrap_or(0.0));
            let idle = 0.06 + 0.05 * (model.t_sec * 1.7 + i as f32 * 0.35).sin();
            let level = if model.playing {
                let shaped = band.powf(0.5) * 1.25;
                clamp01(shaped + idle * 0.22).max(0.05)
            } else {
                0.045 + 0.035 * (0.5 + 0.5 * (model.t_sec * 1.2 + i as f32 * 0.25).sin())
            };
            let bh = min_h.max(min_h + (max_h - min_h) * level);
            let x = WAVE_X + i as f32 * (bar_w + WAVE_GAP);
            fill_round_rect(pix, x, cy - bh / 2.0, bar_w, bh, bar_w * 0.45, &wave_paint);
        }
    }

    // Progress row.
    let elapsed = fmt_time(model.elapsed_ms);
    let total = if model.total_ms > 0.0 { fmt_time(model.total_ms) } else { "--:--".into() };
    let time_style = TextStyle {
        kind: FontKind::MonoBold,
        size: 46.0,
        spacing: 0.5,
        color: [255, 228, 196, 235],
    };
    draw_text(
        pix,
        MAIN_X,
        674.0,
        &elapsed,
        &time_style,
        Align::Left,
        Baseline::Alphabetic,
        None,
    );
    draw_text(
        pix,
        1536.0,
        674.0,
        &total,
        &time_style,
        Align::Right,
        Baseline::Alphabetic,
        None,
    );

    let ratio = clamp01(model.progress_ratio);
    let fill_w = PROGRESS_BAR_W * ratio;
    if fill_w > 2.0 {
        if let Some(fg) = linear_paint(
            PROGRESS_BAR_X,
            0.0,
            PROGRESS_BAR_X + PROGRESS_BAR_W,
            0.0,
            &[(0.0, c(255, 154, 68, 255)), (1.0, c(255, 226, 184, 255))],
        ) {
            fill_round_rect(
                pix,
                PROGRESS_BAR_X,
                PROGRESS_Y - PROGRESS_BAR_H / 2.0,
                fill_w.max(PROGRESS_BAR_H),
                PROGRESS_BAR_H,
                PROGRESS_BAR_H / 2.0,
                &fg,
            );
        }
    }
    let knob_x = PROGRESS_BAR_X + fill_w;
    soft_glow_circle(pix, knob_x, PROGRESS_Y, 20.0, [255, 170, 90, 191], 24.0);
    fill_circle(pix, knob_x, PROGRESS_Y, 20.0, &solid(c(255, 232, 200, 255)));

    // Play/pause glyph.
    draw_control_icon(pix, PLAY, if model.playing { "pause" } else { "play" }, true);

    let vol = clamp01(model.volume);
    let v_fill = VOL_BAR_W * vol;
    if v_fill > 2.0 {
        fill_round_rect(
            pix,
            VOL_BAR_X,
            VOL_BAR_Y,
            v_fill.max(VOL_BAR_H),
            VOL_BAR_H,
            VOL_BAR_H / 2.0,
            &solid(c(255, 198, 132, 235)),
        );
    }
    let vk_x = VOL_BAR_X + v_fill;
    let vk_y = VOL_BAR_Y + VOL_BAR_H / 2.0;
    soft_glow_circle(pix, vk_x, vk_y, 18.0, [255, 170, 90, 179], 20.0);
    fill_circle(pix, vk_x, vk_y, 18.0, &solid(c(255, 232, 200, 255)));
}

pub fn draw_table(model: &TableModel, art: Option<&ArtImage>) -> Pixmap {
    let mut pix = draw_table_base(model, art);
    draw_table_dynamic(&mut pix, model);
    pix
}

/// Cache for the static table layer (rebuilt only when track title/artist/art change).
pub struct TableCache {
    key: String,
    base: Pixmap,
}

impl TableCache {
    pub fn new() -> Self {
        Self {
            key: String::new(),
            base: Pixmap::new(TABLE_W, TABLE_H).expect("pixmap table cache"),
        }
    }
}

impl Default for TableCache {
    fn default() -> Self {
        Self::new()
    }
}

pub fn draw_table_cached(cache: &mut TableCache, model: &TableModel, art: Option<&ArtImage>) -> Pixmap {
    let key = format!("{}|{}|{}", model.title, model.artist, model.art_key);
    if cache.key != key {
        cache.base = draw_table_base(model, art);
        cache.key = key;
    }
    let mut pix = cache.base.clone();
    draw_table_dynamic(&mut pix, model);
    pix
}

// ---------------------------------------------------------------------------
// TV fallback UI (680x384): standby text or now-playing panel.
// ---------------------------------------------------------------------------

fn wrap_tv_title(text: &str, max_width: f32) -> Vec<String> {
    let size = 29.0;
    let spacing = 0.6;
    let mut lines: Vec<String> = Vec::new();
    let mut current = String::new();
    for word in text.split_whitespace() {
        let candidate = if current.is_empty() {
            word.to_string()
        } else {
            format!("{current} {word}")
        };
        if measure(FontKind::MonoBold, size, spacing, &candidate) <= max_width {
            current = candidate;
        } else {
            if !current.is_empty() {
                lines.push(current);
            }
            current = word.to_string();
        }
    }
    if !current.is_empty() {
        lines.push(current);
    }
    if lines.is_empty() {
        lines.push(String::new());
    }
    if lines.len() > 2 {
        lines.truncate(2);
        let last = lines.pop().unwrap_or_default();
        let joined = format!("{last} …");
        lines.push(truncate(FontKind::MonoBold, size, spacing, &format!("{last}…"), max_width));
        let _ = joined;
    } else {
        // Truncate any single word longer than the width.
        for line in lines.iter_mut() {
            if measure(FontKind::MonoBold, size, spacing, line) > max_width {
                *line = truncate(FontKind::MonoBold, size, spacing, line, max_width);
            }
        }
    }
    lines
}

pub fn draw_tv_ui(model: &TvUiModel, art: Option<&ArtImage>) -> Pixmap {
    let mut pix = Pixmap::new(TV_W, TV_H).expect("pixmap tv ui");
    let w = TV_W as f32;
    let h = TV_H as f32;

    if model.mode == TvMode::Standby {
        let style = TextStyle {
            kind: FontKind::Mono,
            size: 10.0,
            spacing: 3.0,
            color: [255, 208, 150, 66],
        };
        let x = w - w * 0.07;
        let y = h - w * 0.065 - 1.5;
        draw_text(&mut pix, x, y, "STANDBY", &style, Align::Right, Baseline::Alphabetic, None);
        return pix;
    }
    if model.mode != TvMode::KenBurns {
        return pix;
    }

    // CSS padding percentages on .tv-wrap resolve against the element width (680).
    let pad_x = w * 0.07;
    let pad_y = w * 0.065;
    let inner_w = w - pad_x * 2.0;
    let inner_h = h - pad_y * 2.0;
    let art_w = inner_w * 0.43;
    let art_h = inner_h * 0.82;
    let art_x = pad_x;
    let art_y = pad_y + (inner_h - art_h) / 2.0;

    // Frame shadow / background.
    soft_shadow_round_rect(&mut pix, art_x, art_y, art_w, art_h, 3.0, 42.0, [0, 0, 0, 140]);
    fill_round_rect(&mut pix, art_x, art_y, art_w, art_h, 3.0, &solid(c(255, 210, 160, 14)));
    // Inset shadow (approx): darken inner border.
    for i in 0..6 {
        let t = i as f32 / 6.0;
        let inset = 6.0 - i as f32;
        let a = (90.0 * (1.0 - t) * 0.25) as u8;
        stroke_round_rect(&mut pix, art_x + inset, art_y + inset, art_w - inset * 2.0, art_h - inset * 2.0, 2.0, 1.2, &solid(c(0, 0, 0, a)));
    }
    if let Some(art) = art {
        composite_cover(&mut pix, art, art_x + 1.0, art_y + 1.0, art_w - 2.0, art_h - 2.0, 2.0, 0.94);
    }
    stroke_round_rect(&mut pix, art_x, art_y, art_w, art_h, 3.0, 1.0, &solid(c(255, 200, 140, 41)));

    // Meta block.
    let gap = inner_w * 0.055;
    let mx = art_x + art_w + gap;
    let mw = (w - pad_x - mx).max(10.0);

    let kicker_style = TextStyle {
        kind: FontKind::Mono,
        size: 12.0,
        spacing: 3.5,
        color: [255, 198, 132, 158],
    };
    let title_kind = FontKind::MonoBold;
    let title_size = 29.0;
    let title_spacing = 0.6;
    let title_lines = wrap_tv_title(&model.title, mw);
    let line_h = title_size * 1.22;
    let artist_style = TextStyle {
        kind: FontKind::Mono,
        size: 17.0,
        spacing: 1.4,
        color: [255, 214, 166, 184],
    };
    let album_style = TextStyle {
        kind: FontKind::Mono,
        size: 13.0,
        spacing: 1.1,
        color: [255, 205, 150, 107],
    };
    let kicker_h = 14.0;
    let gap_kicker = 16.0;
    let title_h = line_h * title_lines.len() as f32;
    let gap_artist = 13.0;
    let artist_h = 20.0;
    let gap_album = 7.0;
    let album_h = if model.album.is_empty() { 0.0 } else { 15.0 };
    let block_h = kicker_h + gap_kicker + title_h + gap_artist + artist_h + if album_h > 0.0 { gap_album + album_h } else { 0.0 };
    let mut y = pad_y + (inner_h - block_h) / 2.0;

    // Kicker: dot + text, baseline aligned.
    let kicker_y = y + kicker_h - 2.0;
    fill_circle(&mut pix, mx + 3.0, kicker_y - 4.0, 3.0, &solid(c(255, 180, 90, 90)));
    draw_text(
        &mut pix,
        mx + 15.0,
        kicker_y,
        "NOW PLAYING · NOIR LOUNGE",
        &kicker_style,
        Align::Left,
        Baseline::Alphabetic,
        None,
    );
    y += kicker_h + gap_kicker;

    // Title lines.
    let title_style = TextStyle {
        kind: title_kind,
        size: title_size,
        spacing: title_spacing,
        color: [248, 230, 204, 255],
    };
    let title_shadow = Some(TextShadow { color: [255, 170, 90, 61], blur: 22.0, dx: 0.0, dy: 0.0 });
    for line in &title_lines {
        draw_text(
            &mut pix,
            mx,
            y + title_size * 0.92,
            line,
            &title_style,
            Align::Left,
            Baseline::Alphabetic,
            title_shadow,
        );
        y += line_h;
    }
    y += gap_artist;

    // Artist.
    let artist = truncate(artist_style.kind, artist_style.size, artist_style.spacing, &model.artist, mw);
    draw_text(
        &mut pix,
        mx,
        y + artist_style.size * 0.86,
        &artist,
        &artist_style,
        Align::Left,
        Baseline::Alphabetic,
        None,
    );
    if !model.album.is_empty() {
        y += artist_h + gap_album;
        let album = truncate(album_style.kind, album_style.size, album_style.spacing, &model.album, mw);
        draw_text(
            &mut pix,
            mx,
            y + album_style.size * 0.86,
            &album,
            &album_style,
            Align::Left,
            Baseline::Alphabetic,
            None,
        );
    }
    pix
}

pub const EXIT_W: u32 = 280;
pub const EXIT_H: u32 = 480;

/// Hover exit door, matching `#ov-exit:hover` in lounge-app/index.html.
pub fn draw_exit_hover() -> Pixmap {
    let mut pix = Pixmap::new(EXIT_W, EXIT_H).expect("pixmap exit hover");
    let w = EXIT_W as f32;
    let h = EXIT_H as f32;
    let r = 6.0;
    let inset = 1.0;

    // Radial amber fill: 0% rgba(255,168,76,.26) -> 60% .06 -> transparent.
    if let Some(p) = radial_paint(
        w * 0.5,
        h * 0.55,
        258.0,
        &[
            (0.0, c(255, 168, 76, 66)),
            (0.6, c(255, 150, 60, 15)),
            (1.0, c(255, 150, 60, 0)),
        ],
    ) {
        fill_round_rect(&mut pix, inset, inset, w - inset * 2.0, h - inset * 2.0, r, &p);
    }
    // Inset glow (box-shadow inset 0 0 26px rgba(255,170,80,.20)).
    for i in 0..10 {
        let t = i as f32 / 10.0;
        let d = inset + t * 24.0;
        let a = (52.0 * (1.0 - t).powf(1.6)) as u8;
        stroke_round_rect(
            &mut pix,
            d,
            d,
            w - d * 2.0,
            h - d * 2.0,
            r,
            4.0,
            &solid(c(255, 170, 80, a)),
        );
    }
    // Border rgba(255,190,110,.55), 1px CSS at 2x.
    stroke_round_rect(
        &mut pix,
        inset,
        inset,
        w - inset * 2.0,
        h - inset * 2.0,
        r,
        2.0,
        &solid(c(255, 190, 110, 140)),
    );

    // Label: "← GARAGE 44", DejaVu Sans Mono 15px, spacing 2.4px, bottom 16%.
    let text = "← GARAGE 44";
    let style = TextStyle {
        kind: FontKind::Mono,
        size: 30.0,
        spacing: 4.8,
        color: [255, 230, 194, 255],
    };
    let tw = measure(style.kind, style.size, style.spacing, text);
    let pad_x = 26.0;
    let pad_y = 14.0;
    let box_w = tw + pad_x * 2.0;
    let box_h = style.size * 1.25 + pad_y * 2.0;
    let bx = (w - box_w) * 0.5;
    let by = h * 0.84 - box_h;
    fill_round_rect(&mut pix, bx, by, box_w, box_h, 0.0, &solid(c(14, 10, 7, 214)));
    stroke_round_rect(
        &mut pix,
        bx,
        by,
        box_w,
        box_h,
        0.0,
        2.0,
        &solid(c(255, 190, 110, 115)),
    );
    draw_text(
        &mut pix,
        w * 0.5,
        by + box_h * 0.5 + 1.0,
        text,
        &style,
        Align::Center,
        Baseline::Middle,
        None,
    );
    pix
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exit_hover_draws_visible_label_and_border() {
        let pix = draw_exit_hover();
        assert_eq!((pix.width(), pix.height()), (EXIT_W, EXIT_H));
        let data = pix.data();
        let alpha_at = |x: u32, y: u32| data[((y * EXIT_W + x) * 4 + 3) as usize];
        assert!(alpha_at(EXIT_W / 2, EXIT_H / 2) > 0, "isi hover harus terlihat");
        assert!(alpha_at(2, EXIT_H / 2) > 0, "border harus terlihat");
        // Area label di bagian bawah harus punya piksel teks terang.
        let mut bright = 0;
        for y in (EXIT_H * 68 / 100)..(EXIT_H * 84 / 100) {
            for x in (EXIT_W * 25 / 100)..(EXIT_W * 75 / 100) {
                let i = ((y * EXIT_W + x) * 4) as usize;
                if data[i] > 180 && data[i + 1] > 160 && data[i + 2] > 120 {
                    bright += 1;
                }
            }
        }
        assert!(bright > 100, "teks label hover harus terlihat ({bright} px)");
    }
    use super::*;

    #[test]
    fn table_controls_hit_test() {
        assert_eq!(hit_table_control(PREV.0, PREV.1), Some(TableHit::Prev));
        assert_eq!(hit_table_control(PLAY.0, PLAY.1), Some(TableHit::Play));
        assert_eq!(hit_table_control(NEXT.0, NEXT.1), Some(TableHit::Next));
        match hit_table_control(PROGRESS_BAR_X + PROGRESS_BAR_W * 0.25, PROGRESS_Y) {
            Some(TableHit::Seek(r)) => assert!((r - 0.25).abs() < 0.01),
            other => panic!("seek: {other:?}"),
        }
        match hit_table_control(VOL_BAR_X + VOL_BAR_W * 0.5, VOL_BAR_Y) {
            Some(TableHit::Volume(r)) => assert!((r - 0.5).abs() < 0.01),
            other => panic!("volume: {other:?}"),
        }
        assert_eq!(hit_table_control(10.0, 10.0), None);
    }

    #[test]
    fn cached_table_matches_full_draw() {
        let mut m = TableModel {
            title: "Midnight Reverie".into(),
            artist: "The Velvet Static".into(),
            progress_ratio: 0.4,
            volume: 0.6,
            playing: true,
            t_sec: 1.5,
            fft: [0.5; 48],
            ..Default::default()
        };
        let mut cache = TableCache::new();
        let full = draw_table(&m, None);
        let cached = draw_table_cached(&mut cache, &m, None);
        assert_eq!(full.data(), cached.data(), "cache awal harus identik");
        // Dynamic-only change: should reuse base and stay identical.
        m.progress_ratio = 0.7;
        m.playing = false;
        m.fft = [0.2; 48];
        let full2 = draw_table(&m, None);
        let cached2 = draw_table_cached(&mut cache, &m, None);
        assert_eq!(full2.data(), cached2.data(), "perubahan dinamis harus identik");
        // Static change (judul): cache harus rebuild dan tetap identik.
        m.title = "Track Baru".into();
        let full3 = draw_table(&m, None);
        let cached3 = draw_table_cached(&mut cache, &m, None);
        assert_eq!(full3.data(), cached3.data(), "rebuild cache harus identik");
    }

    #[test]
    fn uv_hit_clamps_outside() {
        assert!(hit_table_uv(-0.1, 0.5).is_none());
        assert!(hit_table_uv(1.1, 0.5).is_none());
        // center of play button in UV space
        let u = PLAY.0 / TABLE_W as f32;
        let v = PLAY.1 / TABLE_H as f32;
        assert_eq!(hit_table_uv(u, v), Some(TableHit::Play));
    }
}
