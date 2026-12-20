// Pure state store for Interactive Multi-Room 3D Wallpaper (Garage 44 <-> Lounge).
// Separated from Three.js scene/view modules so state transitions & sync math are testable in Node.

import { computeDynamicTimeOfDayState } from '../../../time_solar.js';
import { advanceDeadReckonMs, computeLyricWindow } from '../../../lyric_sync.js';

export const ROOMS = Object.freeze({
  ROOM1: 'room1',
  TO_ROOM2: 'to_room2',
  ROOM2: 'room2',
  TO_ROOM1: 'to_room1',
});

export class LoungeStore {
  constructor() {
    this.room = ROOMS.ROOM1;
    this.transitionProgress = 0; // 0 = Room 1, 1 = Room 2
    this.doorHover = false;
    this.exitDoorHover = false;

    this.paused = false;       // Window maximized/fullscreen/locked -> pause WebGL loop & MV
    this.idle = false;         // Room 1 cursor idle -> throttle WebGL FPS
    this.showRoom1Lyrics = true;
    this.timePhaseMode = 'auto';
    this.solarData = null;
    this.weatherData = null;

    this.playback = {
      playing: false,
      title: '',
      artist: '',
      album: '',
      artUrl: '',
      lengthMs: 0,
      posMs: 0,
      posAtPerfMs: 0,
      rate: 1.0,
      volume: 0.75,
    };

    this.lyrics = [];
    this.lyricsStatus = 'STANDBY';
    this.mv = {
      url: null,
      introOffsetSec: 0,
      available: false,
      source: 'none',
      kind: 'none',
    };
    this.fftBands = new Float32Array(48);

    this._listeners = new Set();
  }

  subscribe(fn) {
    this._listeners.add(fn);
    return () => this._listeners.delete(fn);
  }

  emit(event, payload = null) {
    for (const fn of this._listeners)
      fn(event, payload, this);
  }

  setRoomState(room, progress = this.transitionProgress) {
    this.room = room;
    this.transitionProgress = Math.max(0, Math.min(1, progress));
    this.emit('room', { room: this.room, progress: this.transitionProgress });
  }

  setPaused(paused) {
    const next = !!paused;
    if (this.paused === next)
      return;
    this.paused = next;
    this.emit('power', { paused: this.paused, idle: this.idle });
  }

  setIdle(idle) {
    const next = !!idle;
    if (this.idle === next)
      return;
    this.idle = next;
    this.emit('power', { paused: this.paused, idle: this.idle });
  }

  setShowRoom1Lyrics(on) {
    const next = !!on;
    if (this.showRoom1Lyrics === next)
      return;
    this.showRoom1Lyrics = next;
    this.emit('config', { showRoom1Lyrics: next });
  }

  setSolarContext(timePhaseMode, solarData = null, weatherData = null) {
    this.timePhaseMode = timePhaseMode || 'auto';
    this.solarData = solarData;
    this.weatherData = weatherData;
    this.emit('solar', this.getSolarState());
  }

  getSolarState(nowDate = new Date()) {
    return computeDynamicTimeOfDayState(
      this.timePhaseMode,
      nowDate,
      this.solarData,
      this.weatherData,
    );
  }

  updatePlayback(meta, nowPerfMs = performance.now()) {
    Object.assign(this.playback, meta);
    if (typeof meta.posMs === 'number')
      this.playback.posAtPerfMs = nowPerfMs;
    this.emit('playback', this.playback);
  }

  setLyrics(lines, status = '') {
    this.lyrics = Array.isArray(lines) ? lines : [];
    this.lyricsStatus = status;
    this.emit('lyrics', { lyrics: this.lyrics, status: this.lyricsStatus });
  }

  getCurrentPosMs(nowPerfMs = performance.now()) {
    if (!this.playback.playing)
      return Math.max(0, this.playback.posMs || 0);
    return advanceDeadReckonMs(
      this.playback.posMs,
      this.playback.posAtPerfMs * 1000,
      nowPerfMs * 1000,
      this.playback.rate,
      this.playback.lengthMs,
    );
  }

  getLyricWindow(nowPerfMs = performance.now(), wallLines = 4, activeSlot = 1) {
    const currentMs = this.getCurrentPosMs(nowPerfMs);
    return {
      currentMs,
      ...computeLyricWindow(this.lyrics, currentMs, {
        leadMs: 360,
        wallLines,
        activeSlot,
        introPreviewMs: 4500,
      }),
    };
  }
}
