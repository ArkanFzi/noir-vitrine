// Unit tests for LoopGuard FPS policy (max 60 fps, idle throttle, pause).
import test from 'node:test';
import assert from 'node:assert/strict';
import { targetFpsFor, MAX_FPS, ROOM1_IDLE_FPS } from '../src/core/LoopGuard.js';
import { ROOMS } from '../src/state/Store.js';

test('paused renders 0 fps regardless of room', () => {
  assert.equal(targetFpsFor({ paused: true, room: ROOMS.ROOM2, playing: true }), 0);
});

test('Room 1 active caps at 60 fps and throttles when idle', () => {
  assert.equal(targetFpsFor({ room: ROOMS.ROOM1, idle: false }), MAX_FPS);
  assert.equal(targetFpsFor({ room: ROOMS.ROOM1, idle: true }), ROOM1_IDLE_FPS);
});

test('transitions and door hover always run at max 60 fps', () => {
  assert.equal(targetFpsFor({ room: ROOMS.TO_ROOM2 }), MAX_FPS);
  assert.equal(targetFpsFor({ room: ROOMS.TO_ROOM1 }), MAX_FPS);
  assert.equal(targetFpsFor({ room: ROOMS.ROOM1, doorHover: true, idle: true }), MAX_FPS);
  assert.equal(targetFpsFor({ room: ROOMS.ROOM2, exitDoorHover: true }), MAX_FPS);
});

test('Room 2 runs 60 fps while playing and 30 fps when stopped', () => {
  assert.equal(targetFpsFor({ room: ROOMS.ROOM2, playing: true }), MAX_FPS);
  assert.equal(targetFpsFor({ room: ROOMS.ROOM2, playing: false }), 30);
});

test('no policy value ever exceeds MAX_FPS', () => {
  for (const room of Object.values(ROOMS)) {
    for (const paused of [false, true]) {
      for (const playing of [false, true]) {
        for (const idle of [false, true]) {
          for (const doorHover of [false, true]) {
            const fps = targetFpsFor({ room, paused, playing, idle, doorHover });
            assert.ok(fps >= 0 && fps <= MAX_FPS, `fps ${fps} out of range`);
          }
        }
      }
    }
  }
});
