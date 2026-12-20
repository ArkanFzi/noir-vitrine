// Lightweight WebGL2 overlay for the credenza lyrics panel and coffee-table UI.
// High-DPI offscreen 2D canvases are projected onto the 4-corner homographies
// in lounge-meta.json with LINEAR_MIPMAP_LINEAR + anisotropic filtering so text
// stays sharp at the steep render perspective (no CSS matrix3d resampling).
import {
  LYRICS_SIZE, TABLE_SIZE, TABLE_LAYOUT, quadToUv, hitTableUv,
} from './surfaceGeometry.js';

const FONT_SEMI = '"Inter SemiBold", "Inter", "DejaVu Sans", "Liberation Sans", sans-serif';
const FONT_MED = '"Inter Medium", "Inter", "DejaVu Sans", "Liberation Sans", sans-serif';
const FONT_MONO = '"DejaVu Sans Mono", "Liberation Mono", monospace';
const WARM_WHITE = '#FFF6E8';

const VERT_SRC = `#version 300 es
in vec2 a_pos;
in vec2 a_uv;
out vec2 v_uv;
void main() {
  v_uv = a_uv;
  gl_Position = vec4(a_pos.x * 2.0 - 1.0, 1.0 - a_pos.y * 2.0, 0.0, 1.0);
}`;

const FRAG_SRC = `#version 300 es
precision mediump float;
uniform sampler2D u_tex;
in vec2 v_uv;
out vec4 outColor;
void main() {
  outColor = texture(u_tex, v_uv);
}`;

function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

function roundRectPath(ctx, x, y, w, h, r) {
  const rr = Math.max(0, Math.min(r, w / 2, h / 2));
  ctx.beginPath();
  if (typeof ctx.roundRect === 'function') {
    ctx.roundRect(x, y, w, h, rr);
    return;
  }
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
}

function setSpacing(ctx, px) {
  try { ctx.letterSpacing = `${px}px`; } catch (_) {}
}

function setFont(ctx, weight, px, family) {
  ctx.font = `${weight} ${px}px ${family}`;
}

function truncateText(ctx, text, maxWidth) {
  const str = String(text || '');
  if (ctx.measureText(str).width <= maxWidth) return str;
  let lo = 0;
  let hi = str.length;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    const probe = `${str.slice(0, mid).trimEnd()}\u2026`;
    if (ctx.measureText(probe).width <= maxWidth) lo = mid;
    else hi = mid - 1;
  }
  return `${str.slice(0, lo).trimEnd()}\u2026`;
}

const fmtTime = (ms) => {
  const s = Math.max(0, Math.floor((Number(ms) || 0) / 1000));
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
};

function drawLyricsSurface(ctx, data) {
  const { w, h } = LYRICS_SIZE;
  ctx.clearRect(0, 0, w, h);
  ctx.save();
  // Subtle smoked-glass backdrop so warm-white lines stay readable.
  const bg = ctx.createRadialGradient(w * 0.5, h * 0.5, 30, w * 0.5, h * 0.5, w * 0.56);
  bg.addColorStop(0, 'rgba(7,5,4,0.42)');
  bg.addColorStop(0.68, 'rgba(7,5,4,0.30)');
  bg.addColorStop(1, 'rgba(7,5,4,0.08)');
  roundRectPath(ctx, 4, 4, w - 8, h - 8, 22);
  ctx.fillStyle = bg;
  ctx.fill();

  const texts = (data && data.texts) || ['', '', '', ''];
  const activeSlot = data && Number.isInteger(data.activeSlot) ? data.activeSlot : -1;
  const hasLine = texts.some((t) => t && String(t).trim());
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';

  if (!hasLine) {
    const status = data && data.status ? String(data.status) : '';
    if (status) {
      setFont(ctx, 500, 42, FONT_MED);
      setSpacing(ctx, 5);
      ctx.fillStyle = 'rgba(255,222,184,0.58)';
      ctx.fillText(truncateText(ctx, status, w - 140), w / 2, h / 2);
    }
    ctx.restore();
    return;
  }

  const padY = 14;
  const slotH = (h - padY * 2) / 4;
  const maxW = w - 96;
  for (let k = 0; k < 4; k++) {
    const text = texts[k];
    if (!text) continue;
    const cy = padY + slotH * (k + 0.5);
    const active = k === activeSlot;
    if (active) {
      setFont(ctx, 600, 56, FONT_SEMI);
      setSpacing(ctx, 0.8);
      ctx.fillStyle = WARM_WHITE;
      ctx.shadowColor = 'rgba(255,176,96,0.58)';
      ctx.shadowBlur = 20;
    } else {
      setFont(ctx, 500, 42, FONT_MED);
      setSpacing(ctx, 0.5);
      ctx.fillStyle = 'rgba(255,240,222,0.68)';
      ctx.shadowColor = 'rgba(0,0,0,0.55)';
      ctx.shadowBlur = 10;
    }
    ctx.fillText(truncateText(ctx, text, maxW), w / 2, cy + 1);
  }
  ctx.restore();
}

function drawSpeakerIcon(ctx, cx, cy) {
  ctx.save();
  ctx.fillStyle = '#FFE8C8';
  ctx.strokeStyle = '#FFE8C8';
  ctx.lineJoin = 'round';
  ctx.beginPath();
  ctx.moveTo(cx - 30, cy - 12);
  ctx.lineTo(cx - 12, cy - 12);
  ctx.lineTo(cx + 12, cy - 34);
  ctx.lineTo(cx + 12, cy + 34);
  ctx.lineTo(cx - 12, cy + 12);
  ctx.lineTo(cx - 30, cy + 12);
  ctx.closePath();
  ctx.fill();
  ctx.lineWidth = 5;
  ctx.lineCap = 'round';
  ctx.beginPath();
  ctx.arc(cx + 14, cy, 22, -0.65, 0.65);
  ctx.stroke();
  ctx.globalAlpha = 0.55;
  ctx.beginPath();
  ctx.arc(cx + 14, cy, 40, -0.65, 0.65);
  ctx.stroke();
  ctx.restore();
}

function drawControlButton(ctx, btn, kind, big) {
  const { cx, cy, r } = btn;
  ctx.save();
  ctx.beginPath();
  ctx.arc(cx, cy, r, 0, Math.PI * 2);
  ctx.fillStyle = big ? 'rgba(255,168,78,0.24)' : 'rgba(24,16,10,0.48)';
  ctx.shadowColor = big ? 'rgba(255,160,70,0.46)' : 'rgba(0,0,0,0.45)';
  ctx.shadowBlur = big ? 32 : 18;
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.lineWidth = big ? 6 : 5;
  ctx.strokeStyle = big ? 'rgba(255,220,174,0.88)' : 'rgba(255,200,140,0.64)';
  ctx.stroke();

  ctx.fillStyle = '#FFF4E4';
  const s = r * 0.46;
  if (kind === 'play') {
    ctx.beginPath();
    ctx.moveTo(cx - s * 0.55, cy - s);
    ctx.lineTo(cx + s * 0.92, cy);
    ctx.lineTo(cx - s * 0.55, cy + s);
    ctx.closePath();
    ctx.fill();
  } else if (kind === 'pause') {
    const bw = s * 0.44;
    const bh = s * 2.0;
    roundRectPath(ctx, cx - s * 0.82, cy - bh / 2, bw, bh, bw * 0.35);
    ctx.fill();
    roundRectPath(ctx, cx + s * 0.36, cy - bh / 2, bw, bh, bw * 0.35);
    ctx.fill();
  } else if (kind === 'prev' || kind === 'next') {
    const dir = kind === 'next' ? 1 : -1;
    ctx.save();
    ctx.translate(cx, cy);
    ctx.scale(dir, 1);
    ctx.beginPath();
    ctx.moveTo(-s * 0.9, -s);
    ctx.lineTo(s * 0.05, 0);
    ctx.lineTo(-s * 0.9, s);
    ctx.closePath();
    ctx.fill();
    roundRectPath(ctx, s * 0.22, -s, s * 0.34, s * 2, s * 0.16);
    ctx.fill();
    ctx.restore();
  }
  ctx.restore();
}

function drawTableSurface(ctx, data) {
  const { w, h } = TABLE_SIZE;
  const L = TABLE_LAYOUT;
  const d = data || {};
  const playing = !!d.playing;
  const tSec = Number(d.tSec) || 0;
  ctx.clearRect(0, 0, w, h);
  ctx.save();

  // Dark translucent scrim (radial, soft edges) for readability on smoked glass.
  const scrim = ctx.createRadialGradient(w * 0.46, h * 0.5, 60, w * 0.5, h * 0.5, w * 0.64);
  scrim.addColorStop(0, 'rgba(7,5,4,0.68)');
  scrim.addColorStop(0.55, 'rgba(7,5,4,0.55)');
  scrim.addColorStop(0.84, 'rgba(7,5,4,0.28)');
  scrim.addColorStop(1, 'rgba(7,5,4,0.0)');
  roundRectPath(ctx, 10, 10, w - 20, h - 20, 72);
  ctx.fillStyle = scrim;
  ctx.fill();

  // Square album art (drawn 1:1 in the rectified texture -> proportional on table).
  const cov = L.cover;
  ctx.save();
  ctx.shadowColor = 'rgba(0,0,0,0.55)';
  ctx.shadowBlur = 36;
  ctx.shadowOffsetY = 12;
  roundRectPath(ctx, cov.x, cov.y, cov.s, cov.s, cov.r);
  ctx.fillStyle = 'rgba(255,200,150,0.08)';
  ctx.fill();
  ctx.restore();

  ctx.save();
  roundRectPath(ctx, cov.x, cov.y, cov.s, cov.s, cov.r);
  ctx.clip();
  const art = d.artImage;
  if (art && (art.naturalWidth || art.width)) {
    const iw = art.naturalWidth || art.width;
    const ih = art.naturalHeight || art.height;
    const side = Math.min(iw, ih);
    const sx = (iw - side) / 2;
    const sy = (ih - side) / 2;
    ctx.drawImage(art, sx, sy, side, side, cov.x, cov.y, cov.s, cov.s);
  } else {
    const ph = ctx.createLinearGradient(cov.x, cov.y, cov.x + cov.s, cov.y + cov.s);
    ph.addColorStop(0, '#241812');
    ph.addColorStop(1, '#0d0907');
    ctx.fillStyle = ph;
    ctx.fillRect(cov.x, cov.y, cov.s, cov.s);
    // subtle vinyl disc placeholder
    ctx.beginPath();
    ctx.arc(cov.x + cov.s / 2, cov.y + cov.s / 2, cov.s * 0.31, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(255,190,120,0.10)';
    ctx.fill();
    ctx.beginPath();
    ctx.arc(cov.x + cov.s / 2, cov.y + cov.s / 2, cov.s * 0.09, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(255,214,166,0.24)';
    ctx.fill();
  }
  ctx.restore();
  ctx.save();
  roundRectPath(ctx, cov.x, cov.y, cov.s, cov.s, cov.r);
  ctx.lineWidth = 4;
  ctx.strokeStyle = 'rgba(255,200,140,0.34)';
  ctx.stroke();
  ctx.restore();

  // Title + artist
  const title = d.title || 'AWAITING SIGNAL';
  const artist = d.artist || 'SPOTIFY \u00b7 MPRIS BRIDGE';
  ctx.textAlign = 'left';
  ctx.textBaseline = 'alphabetic';
  ctx.save();
  let titleSize = L.title.size;
  setFont(ctx, 600, titleSize, FONT_SEMI);
  setSpacing(ctx, 1);
  while (titleSize > 64 && ctx.measureText(String(title)).width > L.mainW) {
    titleSize -= 4;
    setFont(ctx, 600, titleSize, FONT_SEMI);
  }
  ctx.fillStyle = WARM_WHITE;
  ctx.shadowColor = 'rgba(0,0,0,0.65)';
  ctx.shadowBlur = 14;
  ctx.fillText(truncateText(ctx, title, L.mainW), L.mainX, L.title.baseY);
  ctx.restore();

  ctx.save();
  setFont(ctx, 500, L.artist.size, FONT_MED);
  setSpacing(ctx, 1.4);
  ctx.fillStyle = 'rgba(255,216,168,0.88)';
  ctx.fillText(truncateText(ctx, artist, L.mainW), L.mainX, L.artist.baseY);
  ctx.restore();

  // 48-band waveform, thick rounded bars (never 1px hairlines).
  const wave = L.wave;
  const bands = d.fftBands;
  const n = wave.bars;
  const barW = (wave.w - wave.gap * (n - 1)) / n;
  const cy = wave.y + wave.h / 2;
  const maxH = wave.h * 0.92;
  const minH = 16;
  const wg = ctx.createLinearGradient(0, wave.y, 0, wave.y + wave.h);
  wg.addColorStop(0, '#FFE7C2');
  wg.addColorStop(0.55, '#FFB466');
  wg.addColorStop(1, 'rgba(255,150,70,0.86)');
  ctx.fillStyle = wg;
  for (let i = 0; i < n; i++) {
    const band = clamp(Number(bands && bands[i]) || 0, 0, 1);
    const idle = 0.06 + 0.05 * Math.sin(tSec * 1.7 + i * 0.35);
    let level;
    if (playing) {
      const shaped = Math.pow(band, 0.5) * 1.25;
      level = clamp(shaped + idle * 0.22, 0.05, 1);
    } else {
      level = 0.045 + 0.035 * (0.5 + 0.5 * Math.sin(tSec * 1.2 + i * 0.25));
    }
    const bh = Math.max(minH, minH + (maxH - minH) * level);
    const x = wave.x + i * (barW + wave.gap);
    roundRectPath(ctx, x, cy - bh / 2, barW, bh, barW * 0.45);
    ctx.fill();
  }

  // Progress row: elapsed / seek bar / total.
  const pr = L.progress;
  const elapsed = fmtTime(d.elapsedMs);
  const totalMs = Number(d.totalMs) || 0;
  const total = totalMs > 0 ? fmtTime(totalMs) : '--:--';
  const ratio = clamp(Number(d.progressRatio) || 0, 0, 1);
  ctx.save();
  setFont(ctx, 600, 46, FONT_MONO);
  setSpacing(ctx, 0.5);
  ctx.fillStyle = 'rgba(255,228,196,0.92)';
  ctx.textAlign = 'left';
  ctx.fillText(elapsed, pr.elapsed.x, pr.elapsed.baseY);
  ctx.textAlign = 'right';
  ctx.fillText(total, pr.total.x, pr.total.baseY);
  ctx.restore();

  roundRectPath(ctx, pr.barX, pr.y - pr.barH / 2, pr.barW, pr.barH, pr.barH / 2);
  ctx.fillStyle = 'rgba(255,204,150,0.22)';
  ctx.fill();
  const fillW = pr.barW * ratio;
  if (fillW > 2) {
    const fg = ctx.createLinearGradient(pr.barX, 0, pr.barX + pr.barW, 0);
    fg.addColorStop(0, '#FF9A44');
    fg.addColorStop(1, '#FFE2B8');
    roundRectPath(ctx, pr.barX, pr.y - pr.barH / 2, Math.max(pr.barH, fillW), pr.barH, pr.barH / 2);
    ctx.fillStyle = fg;
    ctx.fill();
  }
  ctx.save();
  ctx.beginPath();
  ctx.arc(pr.barX + fillW, pr.y, 20, 0, Math.PI * 2);
  ctx.fillStyle = '#FFE8C8';
  ctx.shadowColor = 'rgba(255,170,90,0.75)';
  ctx.shadowBlur = 24;
  ctx.fill();
  ctx.restore();

  // Controls: prev / play-pause / next / volume.
  const c = L.controls;
  drawControlButton(ctx, c.prev, 'prev', false);
  drawControlButton(ctx, c.play, playing ? 'pause' : 'play', true);
  drawControlButton(ctx, c.next, 'next', false);
  drawSpeakerIcon(ctx, c.volIcon.cx, c.volIcon.cy);

  const vb = c.volBar;
  roundRectPath(ctx, vb.x, vb.y, vb.w, vb.h, vb.h / 2);
  ctx.fillStyle = 'rgba(255,204,150,0.22)';
  ctx.fill();
  const vol = clamp(Number(d.volume) || 0, 0, 1);
  const vFill = vb.w * vol;
  if (vFill > 2) {
    roundRectPath(ctx, vb.x, vb.y, Math.max(vb.h, vFill), vb.h, vb.h / 2);
    ctx.fillStyle = 'rgba(255,198,132,0.92)';
    ctx.fill();
  }
  ctx.save();
  ctx.beginPath();
  ctx.arc(vb.x + vFill, vb.y + vb.h / 2, 18, 0, Math.PI * 2);
  ctx.fillStyle = '#FFE8C8';
  ctx.shadowColor = 'rgba(255,170,90,0.7)';
  ctx.shadowBlur = 20;
  ctx.fill();
  ctx.restore();

  ctx.restore();
}

export class SurfaceOverlay {
  constructor(canvas) {
    this.canvas = canvas;
    this.gl = null;
    this.meta = null;
    this.quadsReady = false;
    this.lyricsDirty = true;
    this.tableDirty = true;
    this.frameDirty = true;
    this.lyricsData = { texts: ['', '', '', ''], activeSlot: -1, status: '' };
    this.tableData = {};
    this.anisotropy = 0;

    this.lyricsCanvas = document.createElement('canvas');
    this.lyricsCanvas.width = LYRICS_SIZE.w;
    this.lyricsCanvas.height = LYRICS_SIZE.h;
    this.lyricsCtx = this.lyricsCanvas.getContext('2d');

    this.tableCanvas = document.createElement('canvas');
    this.tableCanvas.width = TABLE_SIZE.w;
    this.tableCanvas.height = TABLE_SIZE.h;
    this.tableCtx = this.tableCanvas.getContext('2d');

    this._initGl();
    this.resize();
  }

  _initGl() {
    if (!this.canvas) return;
    const gl = this.canvas.getContext('webgl2', {
      alpha: true, antialias: false, depth: false, stencil: false,
      premultipliedAlpha: true, powerPreference: 'low-power',
      preserveDrawingBuffer: false,
    });
    if (!gl) {
      console.warn('[surfaces] WebGL2 tidak tersedia');
      // Canvas yang gagal membuat konteks WebGL bisa dilukis putih penuh oleh
      // compositor dan menutupi seluruh room (base image + fg-occlusion).
      this.canvas.style.display = 'none';
      return;
    }
    this.gl = gl;
    const compile = (type, src) => {
      const sh = gl.createShader(type);
      gl.shaderSource(sh, src);
      gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
        console.warn('[surfaces] shader gagal:', gl.getShaderInfoLog(sh));
        gl.deleteShader(sh);
        return null;
      }
      return sh;
    };
    const vs = compile(gl.VERTEX_SHADER, VERT_SRC);
    const fs = compile(gl.FRAGMENT_SHADER, FRAG_SRC);
    if (!vs || !fs) { this.gl = null; return; }
    const prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      console.warn('[surfaces] link gagal:', gl.getProgramInfoLog(prog));
      this.gl = null;
      return;
    }
    this.program = prog;
    this.aPos = gl.getAttribLocation(prog, 'a_pos');
    this.aUv = gl.getAttribLocation(prog, 'a_uv');
    this.uTex = gl.getUniformLocation(prog, 'u_tex');
    this.buffer = gl.createBuffer();

    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
    gl.disable(gl.DEPTH_TEST);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.clearColor(0, 0, 0, 0);

    const ext = gl.getExtension('EXT_texture_filter_anisotropic') ||
      gl.getExtension('WEBKIT_EXT_texture_filter_anisotropic') ||
      gl.getExtension('MOZ_EXT_texture_filter_anisotropic');
    this.anisoExt = ext;
    if (ext) {
      const max = gl.getParameter(ext.MAX_TEXTURE_MAX_ANISOTROPY_EXT) || 1;
      this.anisotropy = Math.min(16, max);
    } else {
      this.anisotropy = 1;
    }
    this.lyricsTex = this._createTexture();
    this.tableTex = this._createTexture();
  }

  _createTexture() {
    const gl = this.gl;
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    if (this.anisoExt && this.anisotropy > 1) {
      gl.texParameterf(gl.TEXTURE_2D, this.anisoExt.TEXTURE_MAX_ANISOTROPY_EXT, this.anisotropy);
    }
    return tex;
  }

  _uploadTexture(tex, sourceCanvas) {
    const gl = this.gl;
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, sourceCanvas);
    gl.generateMipmap(gl.TEXTURE_2D);
  }

  setMeta(meta) {
    this.meta = meta || null;
    if (!this.gl || !this.meta || !this.meta.surfaces) return;
    const keys = ['credenza_lyrics', 'coffee_table_ui'];
    const data = new Float32Array(12 * 4);
    const uvs = [[0, 1], [1, 1], [1, 0], [0, 1], [1, 0], [0, 0]];
    let o = 0;
    for (const key of keys) {
      const quad = this.meta.surfaces[key] && this.meta.surfaces[key].quad_norm;
      if (!Array.isArray(quad) || quad.length !== 4) {
        for (let i = 0; i < 6; i++) {
          data[o++] = 0; data[o++] = 0; data[o++] = 0; data[o++] = 0;
        }
        continue;
      }
      const [tl, tr, br, bl] = quad;
      const pts = [tl, tr, br, tl, br, bl];
      for (let i = 0; i < 6; i++) {
        data[o++] = pts[i][0];
        data[o++] = pts[i][1];
        data[o++] = uvs[i][0];
        data[o++] = uvs[i][1];
      }
    }
    const gl = this.gl;
    gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
    this.quadsReady = true;
    this.lyricsDirty = true;
    this.tableDirty = true;
    this.frameDirty = true;
  }

  resize() {
    if (!this.canvas) return;
    const w = Math.max(1, window.innerWidth || 1920);
    const h = Math.max(1, window.innerHeight || 1080);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const bw = Math.round(w * dpr);
    const bh = Math.round(h * dpr);
    if (this.canvas.width !== bw || this.canvas.height !== bh) {
      this.canvas.width = bw;
      this.canvas.height = bh;
      this.frameDirty = true;
    }
  }

  updateLyrics(data) {
    const next = {
      texts: (data && data.texts) || ['', '', '', ''],
      activeSlot: (data && Number.isInteger(data.activeSlot)) ? data.activeSlot : -1,
      status: (data && data.status) || '',
    };
    const prev = this.lyricsData;
    const changed = next.status !== prev.status ||
      next.activeSlot !== prev.activeSlot ||
      next.texts.some((t, i) => t !== prev.texts[i]);
    if (changed) {
      this.lyricsData = next;
      this.lyricsDirty = true;
    }
  }

  updateTable(data) {
    const next = data || {};
    const prev = this.tableData || {};
    // While playing, waveform + progress animate, so redraw on each scheduled
    // tick (caller throttles to ~12 fps). When stopped/paused, redraw only
    // when visible fields actually change: avoids uploading a 1600x840
    // texture and repainting the GL canvas for an unchanged table.
    const changed = !!next.playing ||
      prev.playing !== next.playing ||
      prev.title !== next.title ||
      prev.artist !== next.artist ||
      prev.totalMs !== next.totalMs ||
      prev.artImage !== next.artImage ||
      Math.floor((Number(prev.elapsedMs) || 0) / 1000) !==
        Math.floor((Number(next.elapsedMs) || 0) / 1000) ||
      Math.abs((Number(prev.progressRatio) || 0) - (Number(next.progressRatio) || 0)) > 0.0005 ||
      Math.abs((Number(prev.volume) || 0) - (Number(next.volume) || 0)) > 0.002;
    if (!changed) return;
    this.tableData = next;
    this.tableDirty = true;
  }

  render() {
    if (!this.gl) return;
    const gl = this.gl;
    const uploaded = this.lyricsDirty || this.tableDirty;
    if (uploaded) {
      if (this.lyricsDirty) {
        drawLyricsSurface(this.lyricsCtx, this.lyricsData);
        this._uploadTexture(this.lyricsTex, this.lyricsCanvas);
        this.lyricsDirty = false;
      }
      if (this.tableDirty) {
        drawTableSurface(this.tableCtx, this.tableData);
        this._uploadTexture(this.tableTex, this.tableCanvas);
        this.tableDirty = false;
      }
      this.frameDirty = true;
    }
    if (!this.frameDirty && !uploaded) return;
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.clear(gl.COLOR_BUFFER_BIT);
    this.frameDirty = false;
    if (!this.quadsReady) return;
    gl.useProgram(this.program);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer);
    gl.enableVertexAttribArray(this.aPos);
    gl.vertexAttribPointer(this.aPos, 2, gl.FLOAT, false, 16, 0);
    gl.enableVertexAttribArray(this.aUv);
    gl.vertexAttribPointer(this.aUv, 2, gl.FLOAT, false, 16, 8);
    gl.activeTexture(gl.TEXTURE0);
    gl.uniform1i(this.uTex, 0);
    gl.bindTexture(gl.TEXTURE_2D, this.lyricsTex);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
    gl.bindTexture(gl.TEXTURE_2D, this.tableTex);
    gl.drawArrays(gl.TRIANGLES, 6, 6);
  }

  // Accurate pointer -> coffee-table UV raycasting (inverse homography).
  hitTest(clientX, clientY) {
    if (!this.meta || !this.meta.surfaces || !this.canvas) return null;
    const quad = this.meta.surfaces.coffee_table_ui &&
      this.meta.surfaces.coffee_table_ui.quad_norm;
    if (!quad) return null;
    const rect = this.canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    const nx = (clientX - rect.left) / rect.width;
    const ny = (clientY - rect.top) / rect.height;
    const uv = quadToUv(quad, nx, ny);
    if (!uv) return null;
    const hit = hitTableUv(uv.u, uv.v);
    if (!hit) return null;
    return { ...hit, u: uv.u, v: uv.v };
  }
}
