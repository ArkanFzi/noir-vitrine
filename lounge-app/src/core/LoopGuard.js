// Frame-rate & power guard for hybrid laptop (Intel iGPU + battery).
// Pauses WebGL loop completely when maximized/fullscreen/locked, caps active
// rendering at 60 fps, and throttles Room 1 idle FPS.

import { ROOMS } from '../state/Store.js';

export const MAX_FPS = 60;
export const ROOM1_ACTIVE_FPS = 60;
export const ROOM1_IDLE_FPS = 6;
export const ROOM2_IDLE_FPS = 30;

// Pure policy so it can be unit-tested without a browser event loop.
export function targetFpsFor({
  paused = false,
  room = ROOMS.ROOM1,
  doorHover = false,
  exitDoorHover = false,
  playing = false,
  idle = false,
} = {}) {
  if (paused)
    return 0;
  if (room === ROOMS.TO_ROOM2 || room === ROOMS.TO_ROOM1 || doorHover || exitDoorHover)
    return MAX_FPS;
  if (room === ROOMS.ROOM2)
    return playing ? MAX_FPS : ROOM2_IDLE_FPS;
  // Room 1: smooth when pointer is active, low-power throttle when idle.
  return idle ? ROOM1_IDLE_FPS : ROOM1_ACTIVE_FPS;
}

export class LoopGuard {
  constructor(store, onFrame) {
    this._store = store;
    this._onFrame = onFrame;
    this._rafId = 0;
    this._lastRenderMs = 0;
    this._lastTickMs = 0;
    this._running = false;
  }

  start() {
    if (this._running)
      return;
    this._running = true;
    this._lastTickMs = performance.now();
    this._schedule();
  }

  stop() {
    this._running = false;
    if (this._rafId) {
      cancelAnimationFrame(this._rafId);
      this._rafId = 0;
    }
  }

  targetFps() {
    return Math.min(MAX_FPS, targetFpsFor({
      paused: this._store.paused,
      room: this._store.room,
      doorHover: this._store.doorHover,
      exitDoorHover: this._store.exitDoorHover,
      playing: this._store.playback.playing,
      idle: this._store.idle,
    }));
  }

  _schedule() {
    if (!this._running || this._store.paused) {
      this._rafId = 0;
      return;
    }
    this._rafId = requestAnimationFrame((nowMs) => {
      this._rafId = 0;
      if (!this._running || this._store.paused)
        return;

      const fps = this.targetFps();
      if (fps > 0) {
        const minStepMs = 1000 / fps;
        if (nowMs - this._lastRenderMs >= minStepMs * 0.85) {
          const dtSec = Math.min(0.1, Math.max(0.001, (nowMs - this._lastTickMs) / 1000));
          this._lastRenderMs = nowMs;
          this._lastTickMs = nowMs;
          this._onFrame(dtSec, nowMs);
        }
      }
      this._schedule();
    });
  }

  syncPowerState() {
    if (this._store.paused) {
      if (this._rafId) {
        cancelAnimationFrame(this._rafId);
        this._rafId = 0;
      }
    } else if (this._running && !this._rafId) {
      this._lastTickMs = performance.now();
      this._schedule();
    }
  }
}
