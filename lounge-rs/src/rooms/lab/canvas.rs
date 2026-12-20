// Shared tiny-skia drawing helpers for Room 3 surfaces.
use crate::rooms::lounge::text::{draw_text, measure, truncate, Align, Baseline, FontKind, TextShadow, TextStyle};
use tiny_skia::{
    Color, FillRule, LineCap, LineJoin, LinearGradient, Paint, PathBuilder, Pixmap, Point, Rect,
    SpreadMode, Stroke, Transform,
};

pub fn col(r: u8, g: u8, b: u8, a: u8) -> Color {
    Color::from_rgba8(r, g, b, a)
}

pub fn solid(c: Color) -> Paint<'static> {
    let mut p = Paint::default();
    p.shader = tiny_skia::Shader::SolidColor(c);
    p.anti_alias = true;
    p
}

pub fn round_rect(x: f32, y: f32, w: f32, h: f32, r: f32) -> Option<tiny_skia::Path> {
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

pub fn fill_rr(pix: &mut Pixmap, x: f32, y: f32, w: f32, h: f32, r: f32, c: Color) {
    if let Some(p) = round_rect(x, y, w, h, r) {
        pix.fill_path(&p, &solid(c), FillRule::Winding, Transform::identity(), None);
    }
}

pub fn stroke_rr(pix: &mut Pixmap, x: f32, y: f32, w: f32, h: f32, r: f32, lw: f32, c: Color) {
    if let Some(p) = round_rect(x, y, w, h, r) {
        let mut st = Stroke::default();
        st.width = lw;
        st.line_join = LineJoin::Round;
        pix.stroke_path(&p, &solid(c), &st, Transform::identity(), None);
    }
}

pub fn fill_circle(pix: &mut Pixmap, cx: f32, cy: f32, r: f32, c: Color) {
    if let Some(p) = PathBuilder::from_circle(cx, cy, r) {
        pix.fill_path(&p, &solid(c), FillRule::Winding, Transform::identity(), None);
    }
}

pub fn stroke_circle(pix: &mut Pixmap, cx: f32, cy: f32, r: f32, lw: f32, c: Color) {
    if let Some(p) = PathBuilder::from_circle(cx, cy, r) {
        let mut st = Stroke::default();
        st.width = lw;
        st.line_cap = LineCap::Round;
        pix.stroke_path(&p, &solid(c), &st, Transform::identity(), None);
    }
}

pub fn line(pix: &mut Pixmap, x0: f32, y0: f32, x1: f32, y1: f32, lw: f32, c: Color) {
    let mut pb = PathBuilder::new();
    pb.move_to(x0, y0);
    pb.line_to(x1, y1);
    if let Some(p) = pb.finish() {
        let mut st = Stroke::default();
        st.width = lw;
        st.line_cap = LineCap::Round;
        pix.stroke_path(&p, &solid(c), &st, Transform::identity(), None);
    }
}

pub fn polyline(pix: &mut Pixmap, pts: &[(f32, f32)], lw: f32, c: Color) {
    if pts.len() < 2 {
        return;
    }
    let mut pb = PathBuilder::new();
    pb.move_to(pts[0].0, pts[0].1);
    for p in &pts[1..] {
        pb.line_to(p.0, p.1);
    }
    if let Some(p) = pb.finish() {
        let mut st = Stroke::default();
        st.width = lw;
        st.line_join = LineJoin::Round;
        st.line_cap = LineCap::Round;
        pix.stroke_path(&p, &solid(c), &st, Transform::identity(), None);
    }
}

pub fn vgrad(pix: &mut Pixmap, x: f32, y: f32, w: f32, h: f32, top: Color, bot: Color) {
    if let Some(sh) = LinearGradient::new(
        Point::from_xy(x, y),
        Point::from_xy(x, y + h.max(1.0)),
        vec![tiny_skia::GradientStop::new(0.0, top), tiny_skia::GradientStop::new(1.0, bot)],
        SpreadMode::Pad,
        Transform::identity(),
    ) {
        let mut p = Paint::default();
        p.shader = sh;
        p.anti_alias = true;
        if let Some(r) = Rect::from_xywh(x, y, w, h) {
            pix.fill_rect(r, &p, Transform::identity(), None);
        }
    }
}

pub fn hgrad_bar(pix: &mut Pixmap, x: f32, y: f32, w: f32, h: f32, c0: Color, c1: Color) {
    if let Some(sh) = LinearGradient::new(
        Point::from_xy(x, y),
        Point::from_xy(x + w.max(1.0), y),
        vec![tiny_skia::GradientStop::new(0.0, c0), tiny_skia::GradientStop::new(1.0, c1)],
        SpreadMode::Pad,
        Transform::identity(),
    ) {
        let mut p = Paint::default();
        p.shader = sh;
        p.anti_alias = true;
        if let Some(r) = Rect::from_xywh(x, y, w, h) {
            pix.fill_rect(r, &p, Transform::identity(), None);
        }
    }
}

#[allow(clippy::too_many_arguments)]
pub fn text(
    pix: &mut Pixmap,
    x: f32,
    y: f32,
    s: &str,
    kind: FontKind,
    size: f32,
    color: [u8; 4],
    spacing: f32,
    align: Align,
) {
    let style = TextStyle { kind, size, spacing, color };
    draw_text(pix, x, y, s, &style, align, Baseline::Middle, None);
}

pub fn text_shadow(
    pix: &mut Pixmap,
    x: f32,
    y: f32,
    s: &str,
    kind: FontKind,
    size: f32,
    color: [u8; 4],
    spacing: f32,
    align: Align,
) {
    let style = TextStyle { kind, size, spacing, color };
    draw_text(
        pix,
        x,
        y,
        s,
        &style,
        align,
        Baseline::Middle,
        Some(TextShadow { color: [0, 0, 0, 160], blur: 4.0, dx: 0.0, dy: 1.5 }),
    );
}

pub fn text_fit(
    pix: &mut Pixmap,
    x: f32,
    y: f32,
    s: &str,
    kind: FontKind,
    size: f32,
    color: [u8; 4],
    spacing: f32,
    align: Align,
    max_width: f32,
) {
    let cut = truncate(kind, size, spacing, s, max_width);
    let style = TextStyle { kind, size, spacing, color };
    draw_text(pix, x, y, &cut, &style, align, Baseline::Middle, None);
}

pub fn measure_text(kind: FontKind, size: f32, spacing: f32, s: &str) -> f32 {
    measure(kind, size, spacing, s)
}

/// Segmented hardware-style meter: fraction 0..1.
pub fn segments(
    pix: &mut Pixmap,
    x: f32,
    y: f32,
    w: f32,
    h: f32,
    n: usize,
    frac: f32,
    on: Color,
    off: Color,
) {
    let n = n.max(1);
    let gap = (h * 0.45).clamp(1.5, 4.0);
    let seg_w = (w - gap * (n as f32 - 1.0)) / n as f32;
    let lit = (frac.clamp(0.0, 1.0) * n as f32).ceil() as usize;
    for i in 0..n {
        let sx = x + i as f32 * (seg_w + gap);
        fill_rr(pix, sx, y, seg_w.max(1.0), h, 1.2, if i < lit { on } else { off });
    }
}
