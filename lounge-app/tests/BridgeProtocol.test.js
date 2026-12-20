// Unit tests for bridgeProtocol applyBridgeMessage.
import test from 'node:test';
import assert from 'node:assert/strict';
import { LoungeStore } from '../src/state/Store.js';
import { applyBridgeMessage, buildContextMessage } from '../src/net/bridgeProtocol.js';

test('playback message updates store and dead-reckons from receive time', () => {
  const s = new LoungeStore();
  const ok = applyBridgeMessage(s, {
    type: 'playback',
    playing: true,
    title: 'Test Song',
    artist: 'Artist',
    album: 'Album',
    lengthMs: 200000,
    posMs: 5000,
    rate: 1.0,
    volume: 0.6,
  }, 10000);
  assert.equal(ok, true);
  assert.equal(s.playback.playing, true);
  assert.equal(s.playback.title, 'Test Song');
  assert.equal(s.playback.volume, 0.6);
  assert.equal(s.getCurrentPosMs(12500), 7500);
});

test('lyrics message sets lines and status', () => {
  const s = new LoungeStore();
  assert.equal(applyBridgeMessage(s, {
    type: 'lyrics',
    status: 'OK',
    lines: [{ timeMs: 0, text: 'Hello' }],
  }), true);
  assert.equal(s.lyrics.length, 1);
  assert.equal(s.lyricsStatus, 'OK');
});

test('fft message clamps bands to [0, 1] and pads missing values', () => {
  const s = new LoungeStore();
  applyBridgeMessage(s, { type: 'fft', bands: [-1, 2, 0.5] });
  assert.equal(s.fftBands[0], 0);
  assert.equal(s.fftBands[1], 1);
  assert.equal(s.fftBands[2], 0.5);
  assert.equal(s.fftBands[10], 0);
});

test('mv message updates mv state and unknown types are ignored', () => {
  const s = new LoungeStore();
  assert.equal(applyBridgeMessage(s, {
    type: 'mv', url: 'http://127.0.0.1:44044/mv/stream?url=x', introOffsetSec: 12.5, available: true,
    trackArtist: 'Artist', trackTitle: 'Song', durationMs: 200000,
  }), true);
  assert.equal(s.mv.available, true);
  assert.equal(s.mv.introOffsetSec, 12.5);
  assert.equal(s.mv.trackKey, 'Artist|Song|200000');
  assert.equal(applyBridgeMessage(s, { type: 'nope' }), false);
  assert.equal(applyBridgeMessage(s, null), false);
});

test('context message carries room, paused and playing flags', () => {
  const s = new LoungeStore();
  s.setPaused(true);
  s.setRoomState('room2', 1);
  assert.deepEqual(buildContextMessage(s), {
    type: 'context', room: 'room2', paused: true, playing: false,
  });
});
