// Room 2 runtime — Hybrid Cycles 2.5D (Driver's Private Audiophile Lounge).
// The base image is the Cycles render lounge-preview.png (with overscan), the
// live surfaces are DOM overlays projected onto the 4-corner homographies in
// lounge-meta.json, and playback state comes from the local bridge (WS 44044).
import { LoungeStore } from './state/Store.js';
import { applyBridgeMessage, buildContextMessage } from './net/bridgeProtocol.js';
import { SurfaceOverlay } from './render/SurfaceOverlay.js';

const BRIDGE_HTTP = 'http://127.0.0.1:44044';
const BRIDGE_WS_URL = 'ws://127.0.0.1:44044/ws';
const META_URL = '/frames/lounge-meta.json';
const BASE_URL = '/frames/lounge-preview.png';

const store = new LoungeStore();
store.room = 'room2';

const $ = (id) => document.getElementById(id);
const state = {
  meta: null,
  room: 'room2',
  paused: false,
  ws: null,
  lastContext: '',
  artUrl: '',
  artRequested: '',
  mvSrc: '',
  mvFailed: false,
  mvReqKey: '',
  trackKey: '',
  layout: [],
  images: null,
  hostSig: '',
  surfaces: null,
  tableArt: null,
  tableArtSrc: '',
  phaseDirty: true,
};

// ---------------------------------------------------------------------------
// Homography: unit square (tl,tr,br,bl) -> arbitrary quad; returns CSS matrix3d
// mapping an element of width w, height h (top-left origin) onto the quad.
// ---------------------------------------------------------------------------
export function quadToMatrix3d(quad, w, h) {
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = quad;
  const dx1 = x1 - x2, dx2 = x3 - x2, dx3 = x0 - x1 + x2 - x3;
  const dy1 = y1 - y2, dy2 = y3 - y2, dy3 = y0 - y1 + y2 - y3;
  let a, b, c, d, e, f, g, hh;
  if (Math.abs(dx3) < 1e-9 && Math.abs(dy3) < 1e-9) {
    a = x1 - x0; b = x3 - x0; c = x0;
    d = y1 - y0; e = y3 - y0; f = y0;
    g = 0; hh = 0;
  } else {
    const den = dx1 * dy2 - dx2 * dy1;
    g = (dx3 * dy2 - dx2 * dy3) / den;
    hh = (dx1 * dy3 - dx3 * dy1) / den;
    a = x1 - x0 + g * x1;
    b = x3 - x0 + hh * x3;
    c = x0;
    d = y1 - y0 + g * y1;
    e = y3 - y0 + hh * y3;
    f = y0;
  }
  // element local (x,y,1) -> normalized (x/w, y/h, 1) -> quad
  const m00 = a / w, m01 = b / h, m02 = c;
  const m10 = d / w, m11 = e / h, m12 = f;
  const m20 = g / w, m21 = hh / h, m22 = 1;
  const vals = [
    m00, m10, 0, m20,
    m01, m11, 0, m21,
    0, 0, 1, 0,
    m02, m12, 0, m22,
  ];
  return `matrix3d(${vals.map((v) => (Math.abs(v) < 1e-12 ? 0 : Number(v.toFixed(6)))).join(',')})`;
}

function postRoom(next) {
  try {
    fetch('/room', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ room: next }),
      keepalive: true,
    });
  } catch (_) {}
}

function toast(text) {
  const el = $('toast');
  if (!el) return;
  el.textContent = text;
  el.classList.add('on');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove('on'), 1800);
}

// ---------------------------------------------------------------------------
// Layout: project overlays using lounge-meta.json homographies
// ---------------------------------------------------------------------------
// Lyrics + coffee table are rendered by SurfaceOverlay (WebGL2). Only the
// video TV and exit door remain DOM-projected via matrix3d.
const OVERLAY_MAP = [
  ['tv_screen', 'ov-tv', 680, 384],
  ['exit_door', 'ov-exit', 140, 240],
];

function applyLayout() {
  if (!state.meta || !state.meta.surfaces) return;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  for (const [key, elId, dw, dh] of OVERLAY_MAP) {
    const surface = state.meta.surfaces[key];
    const el = $(elId);
    if (!surface || !el) continue;
    const quad = surface.quad_norm.map(([nx, ny]) => [nx * vw, ny * vh]);
    const w = el.offsetWidth || dw;
    const h = el.offsetHeight || dh;
    el.style.width = `${dw}px`;
    el.style.height = `${dh}px`;
    el.style.transform = quadToMatrix3d(quad, dw, dh);
    void w; void h;
  }
  if (state.surfaces) state.surfaces.resize();
}

const PHASE_NAMES = ['morning', 'afternoon', 'golden', 'night'];

function phaseUrl(name) {
  if (state.images && state.images[name]) return state.images[name];
  return `/frames/lounge-${name}.png`;
}

async function loadMetaAndBase() {
  try {
    const res = await fetch(META_URL, { cache: 'no-store' });
    if (!res.ok) throw new Error(`meta HTTP ${res.status}`);
    state.meta = await res.json();
    if (state.surfaces) state.surfaces.setMeta(state.meta);
    applyLayout();
  } catch (err) {
    const boot = $('boot');
    if (boot) boot.textContent = `ROOM 2 BASE BELUM TERSEDIA · ${err.message}`;
    return;
  }
  state.images = {};
  for (const p of PHASE_NAMES) {
    state.images[p] = (state.meta && state.meta.images && state.meta.images[p])
      ? `/frames/${state.meta.images[p]}`
      : `/frames/lounge-${p}.png`;
  }
  // Muat hanya fase yang dipakai (A/B saat ini); jangan preload keempat PNG
  // 1920x1080 (~130 MB pixbuf terdekode) yang tidak pernah tampil bersamaan.
  syncPhase(true);
  const boot = $('boot');
  if (boot) boot.classList.add('hidden');
  wake();
}

// ---------------------------------------------------------------------------
// Real-time time-of-day sync (4 rendered phases, cross-blended like HeroStage)
// ---------------------------------------------------------------------------
let phaseCache = { a: '', b: '', mix: null, done: false };

function syncPhase(force = false) {
  const sol = store.getSolarState();
  let a = sol.phaseA;
  let b = sol.phaseB;
  const mix = (a === b) ? 0 : Math.max(0, Math.min(1, Number(sol.mix) || 0));
  if (!state.images) {
    if (!a) a = 'afternoon';
    if (!b) b = 'afternoon';
    const baseA = $('base-a');
    const baseB = $('base-b');
    if (baseA && !baseA.getAttribute('src')) baseA.src = '/frames/lounge-preview.png';
    if (baseB && !baseB.getAttribute('src')) baseB.src = '/frames/lounge-preview.png';
    if (baseA) baseA.style.opacity = '1';
    if (baseB) baseB.style.opacity = '0';
    return;
  }
  const urlA = phaseUrl(a);
  const urlB = phaseUrl(b);
  const baseA = $('base-a');
  const baseB = $('base-b');
  const fgA = $('fg-a');
  const fgB = $('fg-b');
  if (force || phaseCache.a !== urlA || phaseCache.b !== urlB) {
    phaseCache.a = urlA;
    phaseCache.b = urlB;
    if (baseA) baseA.src = urlA;
    if (baseB) baseB.src = urlB;
    if (fgA) fgA.style.backgroundImage = `url("${urlA}")`;
    if (fgB) fgB.style.backgroundImage = `url("${urlB}")`;
  }
  const opA = (a === b) ? 1 : (1 - mix);
  const opB = (a === b) ? 0 : mix;
  const key = `${opA.toFixed(3)}|${opB.toFixed(3)}`;
  if (force || phaseCache.mix !== key) {
    phaseCache.mix = key;
    if (baseA) baseA.style.opacity = opA.toFixed(3);
    if (baseB) baseB.style.opacity = opB.toFixed(3);
    if (fgA) fgA.style.opacity = opA.toFixed(3);
    if (fgB) fgB.style.opacity = opB.toFixed(3);
  }
  phaseCache.done = true;
}

// ---------------------------------------------------------------------------
// Bridge WS (MPRIS playback / lyrics / FFT) + host-state
// ---------------------------------------------------------------------------
function sendContext() {
  if (!state.ws || state.ws.readyState !== 1) return;
  store.room = state.room;
  store.paused = state.paused;
  const msg = buildContextMessage(store);
  const sig = `${msg.room}:${msg.paused}:${msg.playing}`;
  if (sig === state.lastContext) return;
  state.lastContext = sig;
  state.ws.send(JSON.stringify(msg));
}

function connectBridge() {
  try {
    const ws = new WebSocket(BRIDGE_WS_URL);
    state.ws = ws;
    ws.addEventListener('open', () => {
      state.lastContext = '';
      sendContext();
    });
    ws.addEventListener('message', (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        applyBridgeMessage(store, msg);
        if (msg.type === 'playback') {
          sendContext();
          const src = resolveArtUrl(store.playback.artUrl);
          if (src !== state.artRequested) {
            state.artRequested = src;
            setArt(src);
          }
          const pb = store.playback;
          const key = `${pb.artist}|${pb.title}|${pb.lengthMs || 0}`;
          if (key !== state.trackKey) {
            state.trackKey = key;
            if (store.mv && store.mv.trackKey === key) {
              state.mvReqKey = key;
            } else if (state.mvReqKey !== key) {
              state.mvReqKey = '';
              requestMv();
            }
          }
        }
        if (msg.type === 'mv') {
          state.mvFailed = false;
          syncMv();
          wake();
        }
      } catch (_) {}
    });
    ws.addEventListener('close', () => {
      if (state.ws === ws) state.ws = null;
      state.lastContext = '';
      setTimeout(connectBridge, 1500);
    });
    ws.addEventListener('error', () => {
      try { ws.close(); } catch (_) {}
    });
  } catch (_) {
    setTimeout(connectBridge, 1500);
  }
}

function resolveArtUrl(url) {
  if (!url) return '';
  if (/^(file|https?):/i.test(url)) return `${BRIDGE_HTTP}/art?url=${encodeURIComponent(url)}`;
  return '';
}

function setArt(src) {
  for (const id of ['tv-art', 'tv-bg-art']) {
    const art = $(id);
    if (!art) continue;
    if (!src) {
      art.classList.remove('on');
      art.removeAttribute('src');
      continue;
    }
    art.onload = () => art.classList.add('on');
    art.onerror = () => art.classList.remove('on');
    art.src = src;
  }
  // Coffee-table cover is drawn into the WebGL texture, so it needs a
  // CORS-enabled image element (the /art proxy sends ACAO: *).
  state.tableArtSrc = src || '';
  state.tableArt = null;
  if (!src) return;
  const im = new Image();
  im.crossOrigin = 'anonymous';
  im.onload = () => {
    if (state.tableArtSrc === src) {
      state.tableArt = im;
      wake();
    }
  };
  im.onerror = () => {
    if (state.tableArtSrc === src) state.tableArt = null;
  };
  im.src = src;
}

function sendCommand(payload) {
  if (!state.ws || state.ws.readyState !== 1) return;
  try {
    state.ws.send(JSON.stringify({ type: 'command', ...payload }));
  } catch (_) {}
}

async function requestMv() {
  // The bridge only broadcasts 'mv' on track changes; when Room 2 opens
  // mid-track, resolve the current MV once through the HTTP endpoint.
  const pb = store.playback;
  if (!pb.title && !pb.artist) return;
  const key = `${pb.artist}|${pb.title}|${pb.lengthMs || 0}`;
  if (state.mvReqKey === key) return;
  state.mvReqKey = key;
  try {
    const q = new URLSearchParams({
      artist: pb.artist || '',
      title: pb.title || '',
      durationMs: String(pb.lengthMs || 0),
    });
    const res = await fetch(`${BRIDGE_HTTP}/mv/resolve?${q}`);
    if (!res.ok) return;
    const data = await res.json();
    if (state.mvReqKey !== key) return;
    state.mvFailed = false;
    applyBridgeMessage(store, {
      type: 'mv',
      available: !!data.available,
      url: data.url || null,
      introOffsetSec: Number(data.introOffsetSec) || 0,
      title: data.title || '',
      source: data.source || 'none',
      kind: data.kind || 'none',
      trackArtist: pb.artist || '',
      trackTitle: pb.title || '',
      durationMs: Number(pb.lengthMs) || 0,
    });
    syncMv();
    wake();
  } catch (_) {}
}

function syncMv() {
  const tv = $('ov-tv');
  const vid = $('tv-mv');
  if (!tv || !vid) return;
  const mv = store.mv || {};
  const pb = store.playback;
  const hasTrack = !!(pb.title || pb.artist);
  const isPreview = mv.source === 'itunes_preview' || mv.kind === 'preview';
  // Main TV mode: play the MV via /mv/stream while the track plays. If no MV
  // is resolved (or the stream fails), fall back to blurred Ken-Burns art.
  const want = !!(mv.available && mv.url && pb.playing);
  const full = want ? `${BRIDGE_HTTP}${mv.url}` : '';
  if (full !== state.mvSrc) {
    state.mvSrc = full;
    state.mvFailed = false;
    if (full) {
      vid.loop = isPreview;
      vid.src = full;
    } else {
      vid.pause();
      vid.removeAttribute('src');
      vid.loop = false;
      try { vid.load(); } catch (_) {}
    }
  } else if (full && vid.loop !== isPreview) {
    vid.loop = isPreview;
  }
  const active = want && !state.mvFailed;
  const kbOn = hasTrack && !active;
  tv.classList.toggle('mv-on', active);
  tv.classList.toggle('kb-on', kbOn);
  tv.classList.toggle('standby', !hasTrack);
  if (active) {
    if (!isPreview) {
      const posMs = store.getCurrentPosMs(performance.now());
      const target = posMs / 1000 + (Number(mv.introOffsetSec) || 0);
      if (vid.readyState >= 2 && Number.isFinite(target) &&
          Math.abs(vid.currentTime - target) > 1.25) {
        try { vid.currentTime = Math.max(0, target); } catch (_) {}
      }
    }
    if (vid.paused) {
      const pr = vid.play();
      if (pr && pr.catch) pr.catch(() => {});
    }
  } else if (!vid.paused) {
    vid.pause();
  }
}

async function pollHostState() {
  try {
    const res = await fetch('/host-state', { cache: 'no-store' });
    if (res.ok) {
      const st = await res.json();
      const prevPaused = state.paused;
      if (st.room === 'room1' || st.room === 'room2') state.room = st.room;
      if (typeof st.paused === 'boolean') state.paused = st.paused;
      if (state.paused !== prevPaused) wake();
      const sig = JSON.stringify([st.timePhase || 'auto', st.solar || null, st.weather || null]);
      if (sig !== state.hostSig) {
        state.hostSig = sig;
        store.setSolarContext(st.timePhase || 'auto', st.solar || null, st.weather || null);
        state.phaseDirty = true;
        wake();
      }
      sendContext();
    }
  } catch (_) {}
  // host-state jarang berubah (fase waktu tiap 60 dtk); 2 dtk cukup dan
  // mengurangi request + tulis log host dari 3,3/dtk menjadi 0,5/dtk.
  setTimeout(pollHostState, 2000);
}

// ---------------------------------------------------------------------------
// Live overlays
// ---------------------------------------------------------------------------
const clamp01 = (v) => Math.max(0, Math.min(1, Number(v) || 0));

function buildTableModel(nowMs, tSec) {
  const pb = store.playback;
  const hasTrack = !!(pb.title || pb.artist);
  const posMs = store.getCurrentPosMs(nowMs);
  const totalMs = pb.lengthMs || 0;
  return {
    title: hasTrack ? (pb.title || 'UNKNOWN TITLE') : 'AWAITING SIGNAL',
    artist: hasTrack ? (pb.artist || 'UNKNOWN ARTIST') : 'SPOTIFY \u00b7 MPRIS BRIDGE',
    elapsedMs: posMs,
    totalMs,
    progressRatio: totalMs > 0 ? clamp01(posMs / totalMs) : 0,
    volume: typeof pb.volume === 'number' ? clamp01(pb.volume) : 0,
    playing: !!pb.playing,
    fftBands: store.fftBands,
    artImage: state.tableArt,
    tSec,
  };
}

function buildLyricsModel(nowMs) {
  const raw = store.lyrics || [];
  const plain = raw.length > 0 && (raw[0].timeMs < 0 || store.lyricsStatus === 'PLAIN');
  let activeIdx = -1;
  let slots = [-1, -1, -1, -1];
  if (raw.length) {
    if (plain) {
      const posMs = store.getCurrentPosMs(nowMs);
      const totalMs = store.playback.lengthMs || 0;
      if (store.playback.playing && totalMs > 0) {
        activeIdx = Math.max(0, Math.min(raw.length - 1,
          Math.floor(Math.max(0, posMs) / totalMs * raw.length)));
      } else {
        activeIdx = 0;
      }
      slots = [-1, -1, -1, -1];
      for (let k = 0; k < 4; k++) {
        const i = activeIdx - 1 + k;
        slots[k] = (i >= 0 && i < raw.length) ? i : -1;
      }
    } else {
      const win = store.getLyricWindow(nowMs, 4, 1);
      activeIdx = win.activeIdx;
      slots = win.slots || slots;
    }
  }
  const texts = slots.map((idx) => (idx >= 0 && raw[idx] ? (raw[idx].text || '') : ''));
  const activeSlot = slots.findIndex((idx) => idx >= 0 && idx === activeIdx);
  let status = '';
  if (raw.length) {
    if (store.lyricsStatus && store.lyricsStatus !== 'SYNCED' &&
        store.lyricsStatus !== 'PLAIN') {
      status = store.lyricsStatus;
    }
  } else if (store.lyricsStatus && !['STANDBY', 'SYNCED', 'PLAIN'].includes(store.lyricsStatus)) {
    status = store.lyricsStatus;
  }
  return { texts, activeSlot, status };
}

function updateAmbientFx(tSec) {
  const pb = store.playback;
  let low = 0;
  if (pb.playing) {
    const bands = store.fftBands;
    const n = Math.min(10, bands.length);
    for (let i = 0; i < n; i++) low += bands[i] || 0;
    low /= Math.max(1, n);
  }
  const tube = $('tube-glow');
  if (tube) {
    tube.style.opacity = (0.24 + low * 0.42 + 0.05 * Math.sin(tSec * 1.7)).toFixed(3);
  }
  const glint = $('vinyl-glint');
  if (glint) {
    glint.style.opacity = (0.24 + low * 0.36 + 0.10 * Math.abs(Math.sin(tSec * 0.9))).toFixed(3);
  }
}

// ---------------------------------------------------------------------------
// Subtle parallax (pointer), all layers share #scene so overlays stay aligned
// ---------------------------------------------------------------------------
const parallax = { tx: 0, ty: 0, x: 0, y: 0 };
window.addEventListener('pointermove', (e) => {
  parallax.tx = (e.clientX / Math.max(1, window.innerWidth)) * 2 - 1;
  parallax.ty = (e.clientY / Math.max(1, window.innerHeight)) * 2 - 1;
  wake();
});
window.addEventListener('pointerleave', () => { parallax.tx = 0; parallax.ty = 0; wake(); });

// Event-driven render scheduler. Sebelumnya rAF berjalan 60 fps terus-menerus
// dan melukis ulang kanvas 1600x840 + upload tekstur + transform DOM tiap 32 ms
// walau tidak ada yang berubah. Sekarang:
//  - saat lagu berputar: tick berat ~12,5 fps (cukup untuk lirik/waveform);
//  - saat diam: hanya menggambar ketika state berubah atau pointer bergerak;
//  - parallax pointer: rAF hanya selama gerak belum meredam, lalu berhenti.
const RENDER_STEP_MS = 80;
const PARALLAX_EPS = 0.002;
const sched = { raf: 0, timer: 0, dirty: true, lastDraw: -1e9, lastParallaxMs: 0 };
let lastSceneTx = '';
let lastSceneTy = '';

function isPlayingAnim() {
  return !!store.playback.playing && !state.paused;
}

function hasParallaxWork() {
  return Math.abs(parallax.tx - parallax.x) > PARALLAX_EPS ||
    Math.abs(parallax.ty - parallax.y) > PARALLAX_EPS;
}

function applySceneTransform() {
  const scene = $('scene');
  if (!scene) return;
  const tx = (-parallax.x * 9).toFixed(2);
  const ty = (-parallax.y * 6).toFixed(2);
  if (tx === lastSceneTx && ty === lastSceneTy) return;
  lastSceneTx = tx;
  lastSceneTy = ty;
  // No scale(): keep the WebGL overlay 1:1 with device pixels (crisp text).
  scene.style.transform = `translate3d(${tx}px, ${ty}px, 0)`;
}

function stepParallax(nowMs) {
  if (sched.lastParallaxMs) {
    const dt = Math.min(0.1, Math.max(0.001, (nowMs - sched.lastParallaxMs) / 1000));
    const k = 1 - Math.exp(-dt * 6.5);
    parallax.x += (parallax.tx - parallax.x) * k;
    parallax.y += (parallax.ty - parallax.y) * k;
    if (!hasParallaxWork()) { parallax.x = parallax.tx; parallax.y = parallax.ty; }
  }
  sched.lastParallaxMs = nowMs;
  applySceneTransform();
}

function drawFrame(nowMs) {
  sched.lastDraw = nowMs;
  sched.dirty = false;
  const anim = isPlayingAnim();
  const tSec = anim ? nowMs / 1000 : 0;
  if (state.phaseDirty) {
    state.phaseDirty = false;
    syncPhase();
  }
  if (state.surfaces) {
    state.surfaces.updateLyrics(buildLyricsModel(nowMs));
    state.surfaces.updateTable(buildTableModel(nowMs, tSec));
    state.surfaces.render();
  }
  updateAmbientFx(tSec);
  syncMv();
}

function scheduleNext() {
  if (sched.raf || sched.timer) return;
  if (hasParallaxWork()) {
    sched.raf = requestAnimationFrame(onRaf);
    return;
  }
  if (isPlayingAnim()) {
    const wait = Math.max(1, RENDER_STEP_MS - (performance.now() - sched.lastDraw));
    sched.timer = setTimeout(() => {
      sched.timer = 0;
      stepParallax(performance.now());
      drawFrame(performance.now());
      scheduleNext();
    }, wait);
  }
}

function onRaf(nowMs) {
  sched.raf = 0;
  stepParallax(nowMs);
  const anim = isPlayingAnim();
  if (sched.dirty || (anim && nowMs - sched.lastDraw >= RENDER_STEP_MS)) {
    drawFrame(nowMs);
  }
  scheduleNext();
}

function wake() {
  sched.dirty = true;
  if (sched.raf || sched.timer) return;
  if (hasParallaxWork()) {
    sched.raf = requestAnimationFrame(onRaf);
  } else {
    sched.timer = setTimeout(() => {
      sched.timer = 0;
      stepParallax(performance.now());
      drawFrame(performance.now());
      scheduleNext();
    }, 0);
  }
}

// Perubahan dari bridge (playback/lirik/FFT) minta gambar ulang; FFT yang
// datang cepat tetap terkoalesensi oleh RENDER_STEP_MS di atas.
store.subscribe(() => { wake(); });

// ---------------------------------------------------------------------------
// Input: exit to Room 1
// ---------------------------------------------------------------------------
window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' || (e.altKey && (e.key === 'g' || e.key === 'G'))) {
    postRoom('room1');
  }
});
const exitDoor = $('ov-exit');
if (exitDoor) exitDoor.addEventListener('click', () => postRoom('room1'));

// Coffee-table touch controls -> UV raycasting (inverse homography) -> bridge RPC.
// Keeps clicks accurate despite the perspective projection of the table.
function applyTableHit(hit) {
  if (!hit) return false;
  if (hit.control === 'prev') sendCommand({ action: 'previous' });
  else if (hit.control === 'play') sendCommand({ action: 'play_pause' });
  else if (hit.control === 'next') sendCommand({ action: 'next' });
  else if (hit.control === 'seek') {
    const totalMs = store.playback.lengthMs || 0;
    if (totalMs > 0) sendCommand({ action: 'seek', positionMs: Math.round(hit.ratio * totalMs) });
  } else if (hit.control === 'volume') {
    store.playback.volume = hit.ratio;
    sendCommand({ action: 'set_volume', volume: hit.ratio });
  }
  return true;
}

let dragControl = null;
window.addEventListener('pointerdown', (e) => {
  const hit = state.surfaces && state.surfaces.hitTest(e.clientX, e.clientY);
  if (!hit) return;
  e.preventDefault();
  e.stopPropagation();
  if (hit.control === 'seek' || hit.control === 'volume') {
    dragControl = { control: hit.control, lastSent: 0 };
  }
  applyTableHit(hit);
}, true);
window.addEventListener('pointermove', (e) => {
  const hit = state.surfaces && state.surfaces.hitTest(e.clientX, e.clientY);
  if (dragControl) {
    if (hit && hit.control === dragControl.control) {
      const now = performance.now();
      if (dragControl.control === 'volume' || now - dragControl.lastSent > 90) {
        dragControl.lastSent = now;
        applyTableHit(hit);
      }
    }
    return;
  }
  document.body.style.cursor = (hit && hit.control) ? 'pointer' : '';
});
window.addEventListener('pointerup', () => { dragControl = null; });
window.addEventListener('pointercancel', () => { dragControl = null; });

const mvEl = $('tv-mv');
if (mvEl) {
  mvEl.addEventListener('error', () => {
    state.mvFailed = true;
    const tv = $('ov-tv');
    if (tv) tv.classList.remove('mv-on');
  });
  mvEl.addEventListener('playing', () => {
    const tv = $('ov-tv');
    if (tv) tv.classList.add('mv-on');
  });
}

// init
(function init() {
  const glCanvas = $('gl-surfaces');
  if (glCanvas) state.surfaces = new SurfaceOverlay(glCanvas);
  loadMetaAndBase();
  window.addEventListener('resize', () => { applyLayout(); wake(); });
  connectBridge();
  pollHostState();
  wake();
  void toast;
})();
