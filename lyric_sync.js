// Pure helper module for LRC parsing, LRCLIB duration matching, intro window layout,
// and MPRIS dead-reckoning position math (shared by vitrine.js and unit tests).

/**
 * Parse standard, multi-timestamp, and enhanced-karaoke LRC text into sorted
 * `{ timeMs, text }` entries.
 * @param {string} lrcText
 * @returns {Array<{timeMs: number, text: string}>}
 */
export function parseLRC(lrcText) {
  if (!lrcText || typeof lrcText !== 'string')
    return [];
  const result = [];
  const tagRe = /\[(\d{1,3}):(\d{2})(?:[.:,](\d{1,3}))?\]/g;
  const inlineTagRe = /<\d{1,3}:\d{2}(?:[.:,]\d{1,3})?>/g;
  for (const rawLine of lrcText.split(/\r?\n/)) {
    tagRe.lastIndex = 0;
    const timestamps = [];
    let lastEnd = 0;
    let m;
    while ((m = tagRe.exec(rawLine)) !== null) {
      const min = parseInt(m[1], 10);
      const sec = parseInt(m[2], 10);
      const frac = m[3] || '';
      let ms = 0;
      if (frac.length === 1)
        ms = parseInt(frac, 10) * 100;
      else if (frac.length === 2)
        ms = parseInt(frac, 10) * 10;
      else if (frac.length >= 3)
        ms = parseInt(frac.slice(0, 3), 10);
      timestamps.push((min * 60 + sec) * 1000 + ms);
      lastEnd = tagRe.lastIndex;
    }
    if (!timestamps.length)
      continue;
    const text = rawLine.slice(lastEnd)
      .replace(inlineTagRe, ' ')
      .replace(/\s+/g, ' ')
      .trim();
    if (!text)
      continue;
    for (const timeMs of timestamps)
      result.push({ timeMs, text });
  }
  return result.sort((a, b) => a.timeMs - b.timeMs);
}

/**
 * Normalize MPRIS title/artist for LRCLIB lookups (handles YouTube "- Topic" channels
 * and duplicated "Artist - Title (Official Video) | ..." prefixes).
 * @param {string} title
 * @param {string} artist
 * @returns {{ cleanTitle: string, cleanArtist: string }}
 */
export function sanitizeTrackQuery(title, artist) {
  let cleanArtist = String(artist || '')
    .split(/[,;&]/)[0]
    .replace(/\s*-\s*Topic$/i, '')
    .trim();
  if (/^unknown(?:\s+artist)?$/i.test(cleanArtist))
    cleanArtist = '';

  let cleanTitle = String(title || '')
    .replace(/\s*[\(\[].*?[\)\]]\s*/g, ' ')
    .replace(/\s*\|.*$/, '')
    .replace(/\s+(?:feat\.?|ft\.?)\s+.*$/i, '')
    .replace(/\s*-\s*(?:Official\s+(?:Music\s+|Lyric\s+|Audio\s+)?Video|Lyrics?|Audio|Live)\s*$/i, '')
    .replace(/\s+/g, ' ')
    .trim();

  if (cleanArtist) {
    const escaped = cleanArtist.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const stripped = cleanTitle.replace(new RegExp(`^${escaped}\\s*[-–—]\\s*`, 'i'), '').trim();
    if (stripped)
      cleanTitle = stripped;
  }
  return { cleanTitle, cleanArtist };
}

function maxLrcSec(lrcText) {
  if (!lrcText || typeof lrcText !== 'string')
    return 0;
  const re = /\[(\d{1,3}):(\d{2})(?:[.:,](\d{1,3}))?\]/g;
  let maxS = 0;
  let m;
  while ((m = re.exec(lrcText)) !== null) {
    const s = parseInt(m[1], 10) * 60 + parseInt(m[2], 10);
    if (s > maxS)
      maxS = s;
  }
  return maxS;
}

/**
 * Select the closest-duration candidate from an LRCLIB search/get list and reject
 * extreme duration mismatches (e.g., 58s clip vs 266s full song, even if an LRCLIB
 * upload carries a bogus short `duration` tag for 4-minute timestamps).
 * @param {Array<object>} candidates
 * @param {number} durSec
 * @returns {{ status: 'none'|'duration_mismatch'|'ok', kind?: 'synced'|'plain', candidate?: object, diffSec?: number }}
 */
export function pickBestLrclibCandidate(candidates, durSec = 0) {
  if (!Array.isArray(candidates) || !candidates.length)
    return { status: 'none' };

  const synced = candidates.filter(c => c && typeof c.syncedLyrics === 'string' && c.syncedLyrics.trim());
  const pool = synced.length
    ? synced
    : candidates.filter(c => c && typeof c.plainLyrics === 'string' && c.plainLyrics.trim());
  if (!pool.length)
    return { status: 'none' };

  // Prefer self-consistent LRC records where timestamps do not overshoot declared duration.
  const consistent = synced.length
    ? pool.filter(c => {
        const d = Number(c.duration) || 0;
        const m = maxLrcSec(c.syncedLyrics);
        return !d || !m || m <= d + 15;
      })
    : pool;
  const cleanPool = consistent.length ? consistent : pool;

  const effectiveDur = (c) => Math.max(Number(c.duration) || 0, maxLrcSec(c.syncedLyrics));

  let best = cleanPool[0];
  if (durSec > 0) {
    const ranked = cleanPool.slice().sort((a, b) => {
      const ad = effectiveDur(a) > 0 ? Math.abs(effectiveDur(a) - durSec) : 1e6;
      const bd = effectiveDur(b) > 0 ? Math.abs(effectiveDur(b) - durSec) : 1e6;
      return ad - bd;
    });
    best = ranked[0];
    const effDur = effectiveDur(best);
    if (effDur > 0) {
      const diffSec = Math.round(Math.abs(effDur - durSec));
      const tolSec = Math.max(20, Math.round(durSec * 0.25));
      if (diffSec > tolSec)
        return { status: 'duration_mismatch', candidate: best, diffSec };
    }
  }

  return {
    status: 'ok',
    kind: (typeof best.syncedLyrics === 'string' && best.syncedLyrics.trim()) ? 'synced' : 'plain',
    candidate: best,
  };
}

/**
 * Compute visible 3-line lyric window slots (`[-1..N]`), preventing premature dim
 * display during long instrumental intros and centering active line 0 in `activeSlot`.
 * @param {Array<{timeMs: number, text: string}>} lyrics
 * @param {number} currentMs
 * @param {{ leadMs?: number, wallLines?: number, activeSlot?: number, introPreviewMs?: number }} [opts]
 * @returns {{ activeIdx: number, slots: number[], mode: 'empty'|'intro'|'preroll'|'active' }}
 */
export function computeLyricWindow(lyrics, currentMs, opts = {}) {
  const leadMs = opts.leadMs ?? 380;
  const wallLines = opts.wallLines ?? 3;
  const activeSlot = opts.activeSlot ?? 1;
  const introPreviewMs = opts.introPreviewMs ?? 4500;

  if (!lyrics || !lyrics.length)
    return { activeIdx: -1, slots: new Array(wallLines).fill(-1), mode: 'empty' };

  const lyricMs = currentMs + leadMs;
  let activeIdx = -1;
  for (let i = 0; i < lyrics.length; i++) {
    if (lyrics[i].timeMs <= lyricMs)
      activeIdx = i;
    else
      break;
  }

  if (activeIdx === -1) {
    const untilFirstMs = lyrics[0].timeMs - currentMs;
    const slots = new Array(wallLines).fill(-1);
    if (untilFirstMs <= introPreviewMs) {
      slots[wallLines - 1] = 0;
      return { activeIdx: -1, slots, mode: 'preroll' };
    }
    return { activeIdx: -1, slots, mode: 'intro' };
  }

  const startIdx = activeIdx - activeSlot;
  const slots = [];
  for (let k = 0; k < wallLines; k++) {
    const i = startIdx + k;
    slots.push(i >= 0 && i < lyrics.length ? i : -1);
  }
  return { activeIdx, slots, mode: 'active' };
}

/**
 * Check whether transitioning `prevSlots -> nextSlots` represents a clean upward
 * single-line scroll (including `[-1, -1, 0] -> [-1, 0, 1] -> [0, 1, 2]`).
 * @param {number[]} prevSlots
 * @param {number[]} nextSlots
 * @returns {boolean}
 */
export function canSlideTransition(prevSlots, nextSlots) {
  if (!Array.isArray(prevSlots) || !Array.isArray(nextSlots) || prevSlots.length < 3 || nextSlots.length < 2)
    return false;
  return prevSlots.some(v => v >= 0) &&
    nextSlots[0] === prevSlots[1] &&
    nextSlots[1] === prevSlots[2];
}

/**
 * Compute playback position from anchor `(lastPosMs, lastUpdateUs)` scaled by MPRIS `Rate`
 * and clamped to `[0, lengthMs]`.
 * @param {number} lastPosMs
 * @param {number} lastUpdateUs
 * @param {number} nowUs
 * @param {number} [rate=1.0]
 * @param {number} [lengthMs=0]
 * @returns {number}
 */
export function advanceDeadReckonMs(lastPosMs, lastUpdateUs, nowUs, rate = 1.0, lengthMs = 0) {
  const safeRate = (typeof rate === 'number' && Number.isFinite(rate) && rate >= 0) ? rate : 1.0;
  const elapsedMs = lastUpdateUs > 0 ? Math.max(0, (nowUs - lastUpdateUs) / 1000) : 0;
  let ms = (lastPosMs || 0) + elapsedMs * safeRate;
  if (lengthMs > 0)
    ms = Math.min(lengthMs, ms);
  return Math.max(0, ms);
}
