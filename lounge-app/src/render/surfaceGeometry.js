// Pure geometry + layout constants for the WebGL2 surface overlay.
// Kept free of DOM/WebGL globals so it can be unit-tested in Node.

// Offscreen 2D canvas sizes. Aspect ratios follow the physical surfaces in
// lounge-meta.json (credenza panel ~1.30m x 0.29m, coffee table ~1.60m x 0.84m),
// so text and the square cover art stay proportional once projected.
export const LYRICS_SIZE = { w: 1344, h: 300 };
export const TABLE_SIZE = { w: 1600, h: 840 };

const clamp01 = (v) => Math.max(0, Math.min(1, v));

// Layout in table-texture pixels (1600x840). Shared by drawing and UV hit-test.
export const TABLE_LAYOUT = {
  cover: { x: 58, y: 170, s: 500, r: 42 },
  mainX: 620,
  mainW: 916,
  title: { baseY: 226, size: 96 },
  artist: { baseY: 304, size: 54 },
  wave: { x: 620, y: 360, w: 916, h: 250, bars: 48, gap: 5 },
  progress: {
    y: 656, barH: 24, barX: 770, barW: 616,
    elapsed: { x: 620, baseY: 674 },
    total: { x: 1536, baseY: 674 },
    hit: { x: 750, y: 606, w: 656, h: 100 },
  },
  controls: {
    prev: { cx: 720, cy: 758, r: 54 },
    play: { cx: 860, cy: 758, r: 74 },
    next: { cx: 1000, cy: 758, r: 54 },
    volIcon: { cx: 1116, cy: 758 },
    volBar: { x: 1180, y: 745, w: 356, h: 26 },
    volHit: { x: 1146, y: 688, w: 400, h: 140 },
  },
  hitSlop: 18,
};

// Homography coefficients mapping texture UV (X,Y in 0..1) to quad norm (tl,tr,br,bl).
export function quadCoefficients(quad) {
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = quad;
  const dx1 = x1 - x2, dx2 = x3 - x2, dx3 = x0 - x1 + x2 - x3;
  const dy1 = y1 - y2, dy2 = y3 - y2, dy3 = y0 - y1 + y2 - y3;
  let a, b, c, d, e, f, g, h;
  if (Math.abs(dx3) < 1e-9 && Math.abs(dy3) < 1e-9) {
    a = x1 - x0; b = x3 - x0; c = x0;
    d = y1 - y0; e = y3 - y0; f = y0;
    g = 0; h = 0;
  } else {
    const den = dx1 * dy2 - dx2 * dy1;
    g = (dx3 * dy2 - dx2 * dy3) / den;
    h = (dx1 * dy3 - dx3 * dy1) / den;
    a = x1 - x0 + g * x1;
    b = x3 - x0 + h * x3;
    c = x0;
    d = y1 - y0 + g * y1;
    e = y3 - y0 + h * y3;
    f = y0;
  }
  return { a, b, c, d, e, f, g, h };
}

// Forward projection: UV (0..1) -> normalized screen coordinate.
export function uvToQuad(quad, u, v) {
  const { a, b, c, d, e, f, g, h } = quadCoefficients(quad);
  const den = g * u + h * v + 1;
  if (Math.abs(den) < 1e-12) return null;
  return [(a * u + b * v + c) / den, (d * u + e * v + f) / den];
}

// Inverse projection / UV raycasting: screen point -> texture UV (0..1).
// Used to keep click hit-testing accurate on the coffee-table controls.
export function quadToUv(quad, x, y) {
  const { a, b, c, d, e, f, g, h } = quadCoefficients(quad);
  const m00 = a - x * g;
  const m01 = b - x * h;
  const m10 = d - y * g;
  const m11 = e - y * h;
  const det = m00 * m11 - m01 * m10;
  if (Math.abs(det) < 1e-12) return null;
  const r0 = x - c;
  const r1 = y - f;
  const u = (r0 * m11 - m01 * r1) / det;
  const v = (m00 * r1 - r0 * m10) / det;
  return { u, v };
}

// Hit-test a texture-space point (px,py) against the coffee-table UI.
export function hitTableControl(px, py) {
  const L = TABLE_LAYOUT;
  const c = L.controls;
  const dist2 = (p) => (px - p.cx) ** 2 + (py - p.cy) ** 2;
  if (dist2(c.prev) <= (c.prev.r + L.hitSlop) ** 2) return { control: 'prev' };
  if (dist2(c.play) <= (c.play.r + L.hitSlop) ** 2) return { control: 'play' };
  if (dist2(c.next) <= (c.next.r + L.hitSlop) ** 2) return { control: 'next' };

  const pr = L.progress;
  if (px >= pr.hit.x && px <= pr.hit.x + pr.hit.w &&
      py >= pr.hit.y && py <= pr.hit.y + pr.hit.h) {
    return { control: 'seek', ratio: clamp01((px - pr.barX) / pr.barW) };
  }
  const vh = c.volHit;
  const vb = c.volBar;
  if (px >= vh.x && px <= vh.x + vh.w && py >= vh.y && py <= vh.y + vh.h) {
    return { control: 'volume', ratio: clamp01((px - vb.x) / vb.w) };
  }
  return null;
}

// UV (0..1) on coffee root -> texture pixel -> control hit.
export function hitTableUv(u, v) {
  if (!(u >= 0 && u <= 1 && v >= 0 && v <= 1)) return null;
  return hitTableControl(u * TABLE_SIZE.w, v * TABLE_SIZE.h);
}
