// Unit tests for lyric_sync.js — MPRIS sync math, LRCLIB duration filtering, and intro window
import {
  parseLRC,
  sanitizeTrackQuery,
  pickBestLrclibCandidate,
  computeLyricWindow,
  canSlideTransition,
  advanceDeadReckonMs,
} from '../lyric_sync.js';

let passed = 0;
function assert(cond, msg) {
  if (!cond)
    throw new Error(`FAIL: ${msg}`);
  passed++;
}

function assertEq(actual, expected, msg) {
  const a = JSON.stringify(actual);
  const e = JSON.stringify(expected);
  if (a !== e)
    throw new Error(`FAIL: ${msg} — got ${a}, expected ${e}`);
  passed++;
}

// 1. parseLRC: multi-timestamp lines, inline karaoke tags, comma decimals, chronological sort
{
  const raw = [
    '[ti:Cincin]',
    '[00:33,64]Kau langganan <00:34.10>menangis, lakimu muntah-muntah',
    '[00:27.57][01:15.20]Kau bermasalah jiwa, aku pun rada gila',
    '[00:30.49]Jodoh akal-akalan neraka kita bersama',
  ].join('\n');
  const parsed = parseLRC(raw);
  assertEq(parsed.length, 4, 'multi-timestamp expands to 4 sorted entries');
  assertEq(parsed[0], { timeMs: 27570, text: 'Kau bermasalah jiwa, aku pun rada gila' }, 'line 0 sorted');
  assertEq(parsed[1], { timeMs: 30490, text: 'Jodoh akal-akalan neraka kita bersama' }, 'line 1 sorted');
  assertEq(parsed[2], { timeMs: 33640, text: 'Kau langganan menangis, lakimu muntah-muntah' }, 'inline karaoke stripped');
  assertEq(parsed[3], { timeMs: 75200, text: 'Kau bermasalah jiwa, aku pun rada gila' }, 'second chorus timestamp preserved');
}

// 2. sanitizeTrackQuery: YouTube Music Topic artist + duplicated prefix in title
{
  const q1 = sanitizeTrackQuery('Hindia - Cincin (Official Lyric Video) | Live', 'Hindia - Topic');
  assertEq(q1, { cleanTitle: 'Cincin', cleanArtist: 'Hindia' }, 'strip Topic artist + duplicate prefix + brackets/pipe');
  const q2 = sanitizeTrackQuery('Cincin', 'Hindia, Somebody');
  assertEq(q2, { cleanTitle: 'Cincin', cleanArtist: 'Hindia' }, 'preserve normal title/artist');
  const q3 = sanitizeTrackQuery('Cincin', 'Unknown Artist');
  assertEq(q3, { cleanTitle: 'Cincin', cleanArtist: '' }, 'strip placeholder Unknown Artist');
}

// 3. pickBestLrclibCandidate: closest match for MV (288s vs 266s) AND reject 58s short clip mismatch
{
  const candidates = [
    { duration: 50, syncedLyrics: '[00:27.57] spam\n[04:22.00] end' },
    { duration: 266, syncedLyrics: '[00:27.57] audio cut\n[04:22.00] end' },
    { duration: 288, syncedLyrics: '[00:28.13] mv cut\n[04:47.00] end' },
  ];
  const mv = pickBestLrclibCandidate(candidates, 286);
  assertEq(mv.status, 'ok', '286s matches 288s MV candidate');
  assertEq(mv.candidate.duration, 288, 'picks closest 288s MV instead of 266s audio');

  const shortClip = pickBestLrclibCandidate(candidates, 58);
  assertEq(shortClip.status, 'duration_mismatch', '58s clip must reject 266s timestamps even with bogus dur=50 row');

  const noDur = pickBestLrclibCandidate(candidates, 0);
  assertEq(noDur.status, 'ok', 'duration 0 allows fallback candidate');
}

// 4. computeLyricWindow: intro (>4.5s), pre-roll (<=4.5s), active line 0 centered in slot 1, and slide transitions
{
  const lyrics = [
    { timeMs: 27570, text: 'L0' },
    { timeMs: 30490, text: 'L1' },
    { timeMs: 33640, text: 'L2' },
    { timeMs: 36800, text: 'L3' },
  ];
  const intro = computeLyricWindow(lyrics, 11000);
  assertEq(intro, { activeIdx: -1, slots: [-1, -1, -1], mode: 'intro' }, '00:11 before 27.57s hides frozen future lines');

  const preroll = computeLyricWindow(lyrics, 24000);
  assertEq(preroll, { activeIdx: -1, slots: [-1, -1, 0], mode: 'preroll' }, '00:24 previews line 0 in slot 2');

  const line0 = computeLyricWindow(lyrics, 27300);
  assertEq(line0, { activeIdx: 0, slots: [-1, 0, 1], mode: 'active' }, 'active line 0 centers in slot 1 (WALL_ACTIVE)');

  const line1 = computeLyricWindow(lyrics, 30200);
  assertEq(line1, { activeIdx: 1, slots: [0, 1, 2], mode: 'active' }, 'active line 1 shifts smoothly to [0, 1, 2]');

  assert(canSlideTransition(preroll.slots, line0.slots), 'slide works from preroll [-1,-1,0] to [-1,0,1]');
  assert(canSlideTransition(line0.slots, line1.slots), 'slide works from [-1,0,1] to [0,1,2]');
  assert(!canSlideTransition(intro.slots, preroll.slots), 'empty intro does not trigger slide animation');
}

// 5. advanceDeadReckonMs: Rate 0 freezes during buffer, 1.5x advances fast, clamped to lengthMs
{
  const t0 = 100_000_000;
  const paused = advanceDeadReckonMs(11000, 0, t0, 1.0, 58000);
  assertEq(paused, 11000, 'zero lastUpdateUs does not add paused duration');

  const stalled = advanceDeadReckonMs(11000, t0, t0 + 5_000_000, 0.0, 58000);
  assertEq(stalled, 11000, 'Rate 0.0 freezes position during buffering');

  const spedUp = advanceDeadReckonMs(10000, t0, t0 + 2_000_000, 1.5, 58000);
  assertEq(spedUp, 13000, 'Rate 1.5 advances 2s -> +3000ms');

  const clamped = advanceDeadReckonMs(57000, t0, t0 + 5_000_000, 1.0, 58000);
  assertEq(clamped, 58000, 'Clamped to track lengthMs');
}

print(`ALL ${passed} LYRIC_SYNC TESTS PASSED`);
