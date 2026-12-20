// Unit tests for LoungeStore state transitions, playback dead-reckoning, and lyric window math.
import test from 'node:test';
import assert from 'node:assert/strict';
import { LoungeStore, ROOMS } from '../src/state/Store.js';

test('initial state is Room 1 with standby defaults', () => {
  const s = new LoungeStore();
  assert.equal(s.room, ROOMS.ROOM1);
  assert.equal(s.transitionProgress, 0);
  assert.equal(s.paused, false);
  assert.equal(s.idle, false);
  assert.equal(s.showRoom1Lyrics, true);
  assert.equal(s.playback.playing, false);
  assert.equal(s.fftBands.length, 48);
});

test('room transition emits room event and clamps progress', () => {
  const s = new LoungeStore();
  const events = [];
  s.subscribe((ev, payload) => events.push([ev, payload]));
  s.setRoomState(ROOMS.TO_ROOM2, 0.4);
  s.setRoomState(ROOMS.ROOM2, 1.7);
  assert.equal(s.room, ROOMS.ROOM2);
  assert.equal(s.transitionProgress, 1);
  assert.equal(events.length, 2);
  assert.equal(events[1][1].room, ROOMS.ROOM2);
});

test('pause / idle / room1-lyrics flags emit only on change', () => {
  const s = new LoungeStore();
  const events = [];
  s.subscribe((ev) => events.push(ev));
  s.setPaused(true);
  s.setPaused(true);
  s.setIdle(true);
  s.setIdle(false);
  s.setShowRoom1Lyrics(false);
  s.setShowRoom1Lyrics(false);
  assert.deepEqual(events, ['power', 'power', 'power', 'config']);
  assert.equal(s.paused, true);
  assert.equal(s.idle, false);
  assert.equal(s.showRoom1Lyrics, false);
});

test('forced time phase overrides auto solar state', () => {
  const s = new LoungeStore();
  s.setSolarContext('night');
  const st = s.getSolarState(new Date('2026-06-01T12:00:00Z'));
  assert.equal(st.phaseA, 'night');
  assert.equal(st.phaseB, 'night');
  assert.equal(st.nightMix, 1);
});

test('playback dead-reckoning advances with rate and clamps to length', () => {
  const s = new LoungeStore();
  s.updatePlayback({
    playing: true,
    title: 'Test',
    artist: 'Artist',
    lengthMs: 10000,
    posMs: 1000,
    rate: 1.0,
  }, 0); // posAtPerfMs = 0
  // Fixed positive timestamps (ms) for determinism.
  const now = 500000;
  s.playback.posAtPerfMs = now - 1500;
  const pos = s.getCurrentPosMs(now);
  assert.ok(pos >= 2400 && pos <= 2600, `expected ~2500, got ${pos}`);

  s.playback.posAtPerfMs = now - 100000; // way past end
  assert.equal(s.getCurrentPosMs(now), 10000);
});

test('lyric window returns 4 slots with active index around current time', () => {
  const s = new LoungeStore();
  s.setLyrics([
    { timeMs: 1000, text: 'line one' },
    { timeMs: 3000, text: 'line two' },
    { timeMs: 5000, text: 'line three' },
    { timeMs: 7000, text: 'line four' },
    { timeMs: 9000, text: 'line five' },
  ]);
  s.updatePlayback({ playing: true, lengthMs: 20000, posMs: 3000, rate: 1.0 }, 0);
  s.playback.posAtPerfMs = 50000;
  const w = s.getLyricWindow(50000, 4, 1);
  assert.equal(w.slots.length, 4);
  assert.ok(w.activeIdx >= 0 && w.activeIdx < 5);
  assert.ok(w.slots.includes(w.activeIdx), 'active line visible in slots');
});
