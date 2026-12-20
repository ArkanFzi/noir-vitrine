// Small text renderer: fontdue rasterization into tiny-skia Pixmap.
// Supports letter spacing, alignment, truncation, and blurred glow/shadow.
use fontdue::{Font, FontSettings};
use std::collections::HashMap;
use std::sync::{Arc, Mutex, OnceLock};
use tiny_skia::Pixmap;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum FontKind {
    Semi,
    Medium,
    Mono,
    MonoBold,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Align {
    Left,
    Center,
    Right,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Baseline {
    Alphabetic,
    Middle,
}

#[derive(Clone, Debug)]
pub struct TextStyle {
    pub kind: FontKind,
    pub size: f32,
    pub spacing: f32,
    pub color: [u8; 4],
}

#[derive(Clone, Copy, Debug)]
pub struct TextShadow {
    pub color: [u8; 4],
    pub blur: f32,
    pub dx: f32,
    pub dy: f32,
}

struct Fonts {
    semi: Font,
    medium: Font,
    mono: Font,
    mono_bold: Font,
}

fn load_font(candidates: &[String], fallback: &[String]) -> Font {
    for p in candidates.iter().chain(fallback.iter()) {
        if let Ok(data) = std::fs::read(p) {
            if let Ok(font) = Font::from_bytes(data, FontSettings::default()) {
                return font;
            }
        }
    }
    panic!("font tidak ditemukan: {:?}", candidates);
}

fn fonts() -> &'static Fonts {
    static FONTS: OnceLock<Fonts> = OnceLock::new();
    FONTS.get_or_init(|| {
        let home = std::env::var("HOME").unwrap_or_else(|_| ".".into());
        let inter_dir = format!("{home}/.local/share/fonts/Inter");
        let dejavu = "/usr/share/fonts/truetype/dejavu".to_string();
        let fallback_sans: Vec<String> = vec![
            format!("{dejavu}/DejaVuSans.ttf"),
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf".into(),
        ];
        let fallback_sans_bold: Vec<String> = vec![
            format!("{dejavu}/DejaVuSans-Bold.ttf"),
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf".into(),
        ];
        let fallback_mono: Vec<String> = vec![
            format!("{dejavu}/DejaVuSansMono.ttf"),
            "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf".into(),
        ];
        let fallback_mono_bold: Vec<String> = vec![
            format!("{dejavu}/DejaVuSansMono-Bold.ttf"),
            "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf".into(),
        ];
        let semi = load_font(
            &[
                format!("{inter_dir}/Inter-SemiBold.ttf"),
                "/usr/local/share/fonts/Inter/Inter-SemiBold.ttf".into(),
                format!("{inter_dir}/InterVariable.ttf"),
            ],
            &fallback_sans_bold,
        );
        let medium = load_font(
            &[
                format!("{inter_dir}/Inter-Medium.ttf"),
                "/usr/local/share/fonts/Inter/Inter-Medium.ttf".into(),
                format!("{inter_dir}/InterVariable.ttf"),
            ],
            &fallback_sans,
        );
        let mono = load_font(&[format!("{dejavu}/DejaVuSansMono.ttf")], &fallback_mono);
        let mono_bold = load_font(
            &[format!("{dejavu}/DejaVuSansMono-Bold.ttf")],
            &fallback_mono_bold,
        );
        Fonts { semi, medium, mono, mono_bold }
    })
}

fn font_for(kind: FontKind) -> &'static Font {
    let f = fonts();
    match kind {
        FontKind::Semi => &f.semi,
        FontKind::Medium => &f.medium,
        FontKind::Mono => &f.mono,
        FontKind::MonoBold => &f.mono_bold,
    }
}

struct Glyph {
    metrics: fontdue::Metrics,
    bitmap: Vec<u8>,
}

fn glyph(kind: FontKind, ch: char, size: f32) -> Arc<Glyph> {
    static CACHE: OnceLock<Mutex<HashMap<(FontKind, char, u32), Arc<Glyph>>>> = OnceLock::new();
    let cache = CACHE.get_or_init(|| Mutex::new(HashMap::new()));
    let key = (kind, ch, size.to_bits());
    if let Ok(mut map) = cache.lock() {
        if let Some(g) = map.get(&key) {
            return g.clone();
        }
        let (metrics, bitmap) = font_for(kind).rasterize(ch, size);
        let g = Arc::new(Glyph { metrics, bitmap });
        if map.len() > 4096 {
            map.clear();
        }
        map.insert(key, g.clone());
        return g;
    }
    let (metrics, bitmap) = font_for(kind).rasterize(ch, size);
    Arc::new(Glyph { metrics, bitmap })
}

pub fn measure(kind: FontKind, size: f32, spacing: f32, text: &str) -> f32 {
    let mut w = 0.0f32;
    for ch in text.chars() {
        if ch == '\n' || ch == '\r' {
            continue;
        }
        let g = glyph(kind, ch, size);
        w += g.metrics.advance_width + spacing;
    }
    w
}

pub fn truncate(kind: FontKind, size: f32, spacing: f32, text: &str, max_width: f32) -> String {
    if measure(kind, size, spacing, text) <= max_width {
        return text.to_string();
    }
    let chars: Vec<char> = text.chars().collect();
    let mut lo = 0usize;
    let mut hi = chars.len();
    while lo < hi {
        let mid = (lo + hi + 1) / 2;
        let prefix: String = chars[..mid].iter().collect();
        let probe = format!("{}…", prefix.trim_end());
        if measure(kind, size, spacing, &probe) <= max_width {
            lo = mid;
        } else {
            hi = mid - 1;
        }
    }
    let prefix: String = chars[..lo.min(chars.len())].iter().collect();
    format!("{}…", prefix.trim_end())
}

pub fn line_baseline(kind: FontKind, size: f32, baseline: Baseline, y: f32) -> f32 {
    match baseline {
        Baseline::Alphabetic => y,
        Baseline::Middle => {
            if let Some(m) = font_for(kind).horizontal_line_metrics(size) {
                y + (m.ascent + m.descent) / 2.0
            } else {
                y
            }
        }
    }
}

#[inline]
pub fn blend_pixel(data: &mut [u8], idx: usize, sr: u8, sg: u8, sb: u8, sa: u8) {
    if sa == 0 || idx + 3 >= data.len() {
        return;
    }
    let alpha = sa as f32 / 255.0;
    let inv = 1.0 - alpha;
    data[idx] = (sr as f32 + data[idx] as f32 * inv).min(255.0) as u8;
    data[idx + 1] = (sg as f32 + data[idx + 1] as f32 * inv).min(255.0) as u8;
    data[idx + 2] = (sb as f32 + data[idx + 2] as f32 * inv).min(255.0) as u8;
    data[idx + 3] = (sa as f32 + data[idx + 3] as f32 * inv).min(255.0) as u8;
}

fn box_blur_alpha(src: &[u8], w: usize, h: usize, radius: i32) -> Vec<u8> {
    if radius <= 0 {
        return src.to_vec();
    }
    let mut cur = src.to_vec();
    let mut tmp = vec![0u8; src.len()];
    for _ in 0..3 {
        // Horizontal.
        for y in 0..h {
            let row = y * w;
            let mut sum: i32 = 0;
            let mut count: i32 = 0;
            for x in 0..=radius.min(w as i32 - 1) {
                sum += cur[row + x as usize] as i32;
                count += 1;
            }
            for x in 0..w {
                tmp[row + x] = (sum / count.max(1)) as u8;
                let add = x as i32 + radius + 1;
                let sub = x as i32 - radius;
                if add < w as i32 {
                    sum += cur[row + add as usize] as i32;
                    count += 1;
                }
                if sub >= 0 {
                    sum -= cur[row + sub as usize] as i32;
                    count -= 1;
                }
            }
        }
        // Vertical.
        for x in 0..w {
            let mut sum: i32 = 0;
            let mut count: i32 = 0;
            for y in 0..=radius.min(h as i32 - 1) {
                sum += tmp[y as usize * w + x] as i32;
                count += 1;
            }
            for y in 0..h {
                cur[y * w + x] = (sum / count.max(1)) as u8;
                let add = y as i32 + radius + 1;
                let sub = y as i32 - radius;
                if add < h as i32 {
                    sum += tmp[add as usize * w + x] as i32;
                    count += 1;
                }
                if sub >= 0 {
                    sum -= tmp[sub as usize * w + x] as i32;
                    count -= 1;
                }
            }
        }
    }
    cur
}

pub fn draw_text(
    pixmap: &mut Pixmap,
    x: f32,
    y: f32,
    text: &str,
    style: &TextStyle,
    align: Align,
    baseline: Baseline,
    shadow: Option<TextShadow>,
) {
    if text.is_empty() {
        return;
    }
    let total_w = measure(style.kind, style.size, style.spacing, text);
    let start_x = match align {
        Align::Left => x,
        Align::Center => x - total_w / 2.0,
        Align::Right => x - total_w,
    };
    let base_y = line_baseline(style.kind, style.size, baseline, y);

    let shadow_pad = match shadow {
        Some(s) => (s.blur * 2.5).ceil().max(1.0) + s.dx.abs().max(s.dy.abs()).ceil(),
        None => 2.0,
    };
    let mask_w = (total_w.ceil() as i32 + shadow_pad as i32 * 2 + 8).max(1) as usize;
    let mask_h = ((style.size * 1.5).ceil() as i32 + shadow_pad as i32 * 2 + 8).max(1) as usize;
    let origin_x = start_x - shadow_pad - 4.0;
    let origin_y = base_y - style.size * 1.05 - shadow_pad - 4.0;

    let mut mask = vec![0u8; mask_w * mask_h];
    let mut pen_x = start_x;
    for ch in text.chars() {
        if ch == '\n' || ch == '\r' {
            continue;
        }
        let g = glyph(style.kind, ch, style.size);
        let left = pen_x + g.metrics.xmin as f32 - origin_x;
        let top = base_y - g.metrics.ymin as f32 - g.metrics.height as f32 - origin_y;
        let ix = left.round() as i32;
        let iy = top.round() as i32;
        for gy in 0..g.metrics.height {
            let py = iy + gy as i32;
            if py < 0 || py >= mask_h as i32 {
                continue;
            }
            for gx in 0..g.metrics.width {
                let px = ix + gx as i32;
                if px < 0 || px >= mask_w as i32 {
                    continue;
                }
                let cov = g.bitmap[gy * g.metrics.width + gx];
                if cov == 0 {
                    continue;
                }
                let mi = py as usize * mask_w + px as usize;
                if cov > mask[mi] {
                    mask[mi] = cov;
                }
            }
        }
        pen_x += g.metrics.advance_width + style.spacing;
    }

    let pw_u = pixmap.width() as usize;
    let pw = pw_u as i32;
    let ph = pixmap.height() as i32;
    let data = pixmap.data_mut();

    if let Some(sh) = shadow {
        let radius = (sh.blur * 0.45).round().max(1.0) as i32;
        let blurred = box_blur_alpha(&mask, mask_w, mask_h, radius);
        let dx = sh.dx.round() as i32;
        let dy = sh.dy.round() as i32;
        let ox = origin_x.round() as i32 + dx;
        let oy = origin_y.round() as i32 + dy;
        for my in 0..mask_h {
            let py = oy + my as i32;
            if py < 0 || py >= ph {
                continue;
            }
            for mx in 0..mask_w {
                let px = ox + mx as i32;
                if px < 0 || px >= pw {
                    continue;
                }
                let cov = blurred[my * mask_w + mx];
                if cov == 0 {
                    continue;
                }
                let a = ((cov as f32 / 255.0) * (sh.color[3] as f32 / 255.0) * 255.0).round() as u8;
                if a == 0 {
                    continue;
                }
                let fa = a as f32 / 255.0;
                let sr = (sh.color[0] as f32 * fa).round() as u8;
                let sg = (sh.color[1] as f32 * fa).round() as u8;
                let sb = (sh.color[2] as f32 * fa).round() as u8;
                let idx = (py as usize * pw_u + px as usize) * 4;
                blend_pixel(data, idx, sr, sg, sb, a);
            }
        }
    }

    let ox = origin_x.round() as i32;
    let oy = origin_y.round() as i32;
    for my in 0..mask_h {
        let py = oy + my as i32;
        if py < 0 || py >= ph {
            continue;
        }
        for mx in 0..mask_w {
            let px = ox + mx as i32;
            if px < 0 || px >= pw {
                continue;
            }
            let cov = mask[my * mask_w + mx];
            if cov == 0 {
                continue;
            }
            let a = ((cov as f32 / 255.0) * (style.color[3] as f32 / 255.0) * 255.0).round() as u8;
            if a == 0 {
                continue;
            }
            let fa = a as f32 / 255.0;
            let cr = (style.color[0] as f32 * fa).round() as u8;
            let cg = (style.color[1] as f32 * fa).round() as u8;
            let cb = (style.color[2] as f32 * fa).round() as u8;
            let idx = (py as usize * pw_u + px as usize) * 4;
            blend_pixel(data, idx, cr, cg, cb, a);
        }
    }
}
