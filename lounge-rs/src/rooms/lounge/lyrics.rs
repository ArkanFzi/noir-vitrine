// Lyric windowing and model building — port 1:1 from lyric_sync.js and
// lounge-app/src/main.js buildLyricsModel().
pub use crate::rooms::lounge::bridge::LyricLine;

pub const WALL_LINES: usize = 4;
pub const ACTIVE_SLOT: usize = 1;
pub const LEAD_MS: f64 = 360.0;
pub const INTRO_PREVIEW_MS: f64 = 4500.0;

#[derive(Clone, Debug, PartialEq)]
pub struct LyricWindow {
    pub active_idx: i32,
    pub slots: Vec<i32>,
    pub mode: &'static str,
}

pub fn compute_lyric_window(
    lyrics: &[LyricLine],
    current_ms: f64,
    lead_ms: f64,
    wall_lines: usize,
    active_slot: usize,
    intro_preview_ms: f64,
) -> LyricWindow {
    if lyrics.is_empty() {
        return LyricWindow {
            active_idx: -1,
            slots: vec![-1; wall_lines],
            mode: "empty",
        };
    }
    let lyric_ms = current_ms + lead_ms;
    let mut active_idx: i32 = -1;
    for (i, line) in lyrics.iter().enumerate() {
        if line.time_ms <= lyric_ms {
            active_idx = i as i32;
        } else {
            break;
        }
    }
    if active_idx == -1 {
        let until_first_ms = lyrics[0].time_ms - current_ms;
        let mut slots = vec![-1; wall_lines];
        if until_first_ms <= intro_preview_ms && wall_lines > 0 {
            slots[wall_lines - 1] = 0;
            return LyricWindow { active_idx: -1, slots, mode: "preroll" };
        }
        return LyricWindow { active_idx: -1, slots, mode: "intro" };
    }
    let start_idx = active_idx - active_slot as i32;
    let mut slots = Vec::with_capacity(wall_lines);
    for k in 0..wall_lines {
        let i = start_idx + k as i32;
        slots.push(if i >= 0 && (i as usize) < lyrics.len() { i } else { -1 });
    }
    LyricWindow { active_idx, slots, mode: "active" }
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct LyricsModel {
    pub texts: [String; 4],
    pub active_slot: i32,
    pub status: String,
}

pub fn build_lyrics_model(
    lyrics: &[LyricLine],
    lyrics_status: &str,
    pos_ms: f64,
    total_ms: f64,
    playing: bool,
) -> LyricsModel {
    let plain = !lyrics.is_empty() && (lyrics[0].time_ms < 0.0 || lyrics_status == "PLAIN");
    let mut active_idx: i32 = -1;
    let mut slots: Vec<i32> = vec![-1; WALL_LINES];
    if !lyrics.is_empty() {
        if plain {
            if playing && total_ms > 0.0 {
                let idx = ((pos_ms.max(0.0) / total_ms) * lyrics.len() as f64).floor() as i32;
                active_idx = idx.clamp(0, lyrics.len() as i32 - 1);
            } else {
                active_idx = 0;
            }
            for (k, slot) in slots.iter_mut().enumerate() {
                let i = active_idx - 1 + k as i32;
                *slot = if i >= 0 && (i as usize) < lyrics.len() { i } else { -1 };
            }
        } else {
            let win = compute_lyric_window(
                lyrics,
                pos_ms,
                LEAD_MS,
                WALL_LINES,
                ACTIVE_SLOT,
                INTRO_PREVIEW_MS,
            );
            active_idx = win.active_idx;
            slots = win.slots;
        }
    }
    let mut texts: [String; 4] = Default::default();
    for (k, slot) in slots.iter().enumerate() {
        let i = *slot;
        if i >= 0 && (i as usize) < lyrics.len() {
            texts[k] = lyrics[i as usize].text.clone();
        }
    }
    let active_slot = slots
        .iter()
        .position(|s| *s >= 0 && *s == active_idx)
        .map(|p| p as i32)
        .unwrap_or(-1);
    let mut status = String::new();
    if !lyrics.is_empty() {
        if !lyrics_status.is_empty()
            && lyrics_status != "SYNCED"
            && lyrics_status != "PLAIN"
        {
            status = lyrics_status.to_string();
        }
    } else if !lyrics_status.is_empty()
        && !matches!(lyrics_status, "STANDBY" | "SYNCED" | "PLAIN")
    {
        status = lyrics_status.to_string();
    }
    LyricsModel { texts, active_slot, status }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn lines(times: &[f64]) -> Vec<LyricLine> {
        times
            .iter()
            .enumerate()
            .map(|(i, t)| LyricLine { time_ms: *t, text: format!("line {i}") })
            .collect()
    }

    #[test]
    fn window_empty() {
        let w = compute_lyric_window(&[], 1000.0, LEAD_MS, WALL_LINES, ACTIVE_SLOT, INTRO_PREVIEW_MS);
        assert_eq!(w.mode, "empty");
        assert_eq!(w.slots, vec![-1, -1, -1, -1]);
    }

    #[test]
    fn window_intro_and_preroll() {
        let l = lines(&[10000.0, 12000.0]);
        let intro = compute_lyric_window(&l, 1000.0, LEAD_MS, WALL_LINES, ACTIVE_SLOT, INTRO_PREVIEW_MS);
        assert_eq!(intro.mode, "intro");
        assert_eq!(intro.slots, vec![-1, -1, -1, -1]);
        let pre = compute_lyric_window(&l, 6000.0, LEAD_MS, WALL_LINES, ACTIVE_SLOT, INTRO_PREVIEW_MS);
        assert_eq!(pre.mode, "preroll");
        assert_eq!(pre.slots, vec![-1, -1, -1, 0]);
    }

    #[test]
    fn window_active_centers_slot_one() {
        let l = lines(&[1000.0, 2000.0, 3000.0, 4000.0, 5000.0]);
        let w = compute_lyric_window(&l, 3200.0 - 360.0, LEAD_MS, WALL_LINES, ACTIVE_SLOT, INTRO_PREVIEW_MS);
        assert_eq!(w.active_idx, 2);
        assert_eq!(w.slots, vec![1, 2, 3, 4]);
        let first = compute_lyric_window(&l, 1000.0, LEAD_MS, WALL_LINES, ACTIVE_SLOT, INTRO_PREVIEW_MS);
        assert_eq!(first.active_idx, 0);
        assert_eq!(first.slots, vec![-1, 0, 1, 2]);
    }

    #[test]
    fn plain_mode_maps_progress() {
        let l = vec![
            LyricLine { time_ms: -1.0, text: "a".into() },
            LyricLine { time_ms: -1.0, text: "b".into() },
            LyricLine { time_ms: -1.0, text: "c".into() },
            LyricLine { time_ms: -1.0, text: "d".into() },
            LyricLine { time_ms: -1.0, text: "e".into() },
        ];
        let m = build_lyrics_model(&l, "PLAIN", 3000.0, 10000.0, true);
        assert_eq!(m.active_slot, 1);
        assert_eq!(m.texts[0], "a");
        assert_eq!(m.texts[1], "b");
        assert_eq!(m.texts[2], "c");
        assert_eq!(m.texts[3], "d");
        assert_eq!(m.status, "");
    }

    #[test]
    fn status_only_when_not_synced() {
        let m = build_lyrics_model(&[], "NOT_FOUND", 0.0, 0.0, false);
        assert_eq!(m.status, "NOT_FOUND");
        let m2 = build_lyrics_model(&[], "STANDBY", 0.0, 0.0, false);
        assert_eq!(m2.status, "");
    }
}
