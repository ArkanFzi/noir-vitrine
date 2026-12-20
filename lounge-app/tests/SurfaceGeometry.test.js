import test from 'node:test';
import assert from 'node:assert/strict';
import {
  LYRICS_SIZE, TABLE_SIZE, TABLE_LAYOUT,
  uvToQuad, quadToUv, hitTableUv, hitTableControl,
} from '../src/render/surfaceGeometry.js';

const QUAD = [
  [0.497771, 0.727269],
  [0.733456, 0.760773],
  [0.761462, 0.867767],
  [0.464887, 0.814555],
];

test('surface canvases keep physical aspect ratios and square cover', () => {
  const lyricsAspect = LYRICS_SIZE.w / LYRICS_SIZE.h;
  assert.ok(lyricsAspect > 4.3 && lyricsAspect < 4.65, `lyrics aspect ${lyricsAspect}`);
  const tableAspect = TABLE_SIZE.w / TABLE_SIZE.h;
  assert.ok(tableAspect > 1.85 && tableAspect < 1.95, `table aspect ${tableAspect}`);
  assert.equal(TABLE_LAYOUT.cover.s, 500);
});

test('homography inverse round-trips UV through quad projection', () => {
  for (const [u, v] of [[0, 0], [1, 0], [1, 1], [0, 1], [0.25, 0.6], [0.8, 0.35]]) {
    const [x, y] = uvToQuad(QUAD, u, v);
    const back = quadToUv(QUAD, x, y);
    assert.ok(Math.abs(back.u - u) < 1e-9, `u ${u} -> ${back.u}`);
    assert.ok(Math.abs(back.v - v) < 1e-9, `v ${v} -> ${back.v}`);
  }
});

test('corners map to the documented tl/tr/br/bl UV order', () => {
  const corners = [[0, 0], [1, 0], [1, 1], [0, 1]];
  corners.forEach(([u, v], i) => {
    const [x, y] = QUAD[i];
    const uv = quadToUv(QUAD, x, y);
    assert.ok(Math.abs(uv.u - u) < 1e-9);
    assert.ok(Math.abs(uv.v - v) < 1e-9);
  });
});

test('table UV hit-testing resolves every control region', () => {
  const c = TABLE_LAYOUT.controls;
  const uvOf = (px, py) => [px / TABLE_SIZE.w, py / TABLE_SIZE.h];
  const hitAt = (px, py) => hitTableUv(...uvOf(px, py));
  assert.equal(hitAt(c.prev.cx, c.prev.cy).control, 'prev');
  assert.equal(hitAt(c.play.cx, c.play.cy).control, 'play');
  assert.equal(hitAt(c.next.cx, c.next.cy).control, 'next');
  const seek = hitAt(TABLE_LAYOUT.progress.barX + TABLE_LAYOUT.progress.barW * 0.5,
    TABLE_LAYOUT.progress.y);
  assert.equal(seek.control, 'seek');
  assert.ok(Math.abs(seek.ratio - 0.5) < 1e-6);
  const vol = hitAt(c.volBar.x + c.volBar.w * 0.25, c.volBar.y + c.volBar.h / 2);
  assert.equal(vol.control, 'volume');
  assert.ok(Math.abs(vol.ratio - 0.25) < 1e-6);
  assert.equal(hitTableControl(10, 10), null);
});
