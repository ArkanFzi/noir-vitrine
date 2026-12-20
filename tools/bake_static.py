#!/usr/bin/env python3
"""Bake satu frame diam komposisi hero, khusus untuk jadi picture-uri.

Saat pindah workspace shell membuat Meta.BackgroundGroup sendiri
(ui/workspaceAnimation.js:34) dan mengisinya dari picture-uri. Hero GLSL kita
bukan anak grup itu — ia anak _backgroundGroup layoutManager — jadi garis
aliran dan lambang hilang selama animasi dan yang terbaca hanya render mentah.
Gambar hasil script ini menutup celah itu: layer yang sama persis, parallax
netral (uPar=0) dan satu fase waktu.

Konstanta dibaca dari src/vitrine.js supaya tidak bisa basi sendiri.

Pakai: python3 tools/bake_static.py [out.png]
"""
import os
import re
import sys

import numpy as np
from PIL import Image

ROOT = os.path.expanduser('~/.local/share/noir-vitrine')
JS = f'{ROOT}/src/vitrine.js'
FR = f'{ROOT}/frames'
OUT = sys.argv[1] if len(sys.argv) > 1 else f'{FR}/hero-static.png'
T = float(os.environ.get('VITRINE_T', '0'))


def konstanta():
    src = open(JS).read()

    def num(nama, dflt=0.0):
        m = re.search(rf'const {nama} = ([\d.]+)', src)
        return float(m.group(1)) if m else dflt

    def vec(nama, dflt):
        m = re.search(rf'const {nama} = \[([^\]]+)\]', src)
        return [float(x) for x in m.group(1).split(',')] if m else dflt

    return dict(
        overscan=num('HERO_OVERSCAN', 0.035),
        periods=num('HERO_PERIODS', 2.2),
        speed=num('HERO_SPEED', 0.38),
        line_a=num('HERO_LINE_A', 0.36),
        halo=num('HERO_HALO_PX', 2.5),
        line_amber=vec('HERO_LINE_AMBER', [1.0, 0.72, 0.42]),
        line_white=vec('HERO_LINE_WHITE', [1.0, 0.96, 0.92]),
    )


def muat(nama, rgba=False):
    im = Image.open(f'{FR}/{nama}').convert('RGBA' if rgba else 'RGB')
    return np.asarray(im).astype(np.float64) / 255.0


def telusur(img, u, v):
    """Bilinear dengan clamp-to-edge; v=0 baris paling atas (konvensi shader)."""
    h, w = img.shape[:2]
    x = np.clip(u * w - 0.5, 0, w - 1)
    y = np.clip(v * h - 0.5, 0, h - 1)
    x0 = np.floor(x).astype(int)
    y0 = np.floor(y).astype(int)
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx = (x - x0)[..., None] if img.ndim == 3 else x - x0
    fy = (y - y0)[..., None] if img.ndim == 3 else y - y0
    a = img[y0, x0] * (1 - fx) + img[y0, x1] * fx
    b = img[y1, x0] * (1 - fx) + img[y1, x1] * fx
    return a * (1 - fy) + b * fy


def main():
    k = konstanta()
    hero_name = os.environ.get('VITRINE_STATIC_PHASE', 'hero-golden.png')
    if not os.path.exists(f'{FR}/{hero_name}'):
        hero_name = 'hero.png'
    hero, depth = muat(hero_name), muat('hero-depth.png')
    lines = muat('hero-lines.png', rgba=True)
    H, W = depth.shape[:2]
    t = np.stack(np.meshgrid((np.arange(W) + 0.5) / W,
                             (np.arange(H) + 0.5) / H), axis=-1)
    o = (t - 0.5) * (1.0 - k['overscan']) + 0.5
    uv = o                                        # uPar = 0
    d = telusur(depth, uv[..., 0], uv[..., 1])[..., 0]
    c = telusur(hero, uv[..., 0], uv[..., 1])

    px = (k['halo'] / W, k['halo'] / H)
    L = telusur(lines, uv[..., 0], uv[..., 1])
    halo = np.zeros((H, W))
    for du, dv in ((px[0], 0), (-px[0], 0), (0, px[1]), (0, -px[1])):
        halo += telusur(lines, uv[..., 0] + du, uv[..., 1] + dv)[..., 3]
    halo /= 4.0
    glow = L[..., 3] + halo * 0.45
    ph = L[..., 0] * k['periods'] - T * k['speed'] + L[..., 1] * 0.37
    wave = 0.5 + 0.5 * np.sin(2 * np.pi * ph)
    flow = 0.35 + 0.65 * (wave ** 2)
    pulse = 0.90 + 0.10 * np.sin(T * 0.25 * 2 * np.pi)
    amber = np.array(k['line_amber'])
    white = np.array(k['line_white'])
    grad = amber[None, None, :] + (white - amber)[None, None, :] * wave[..., None]
    c += grad * (glow * L[..., 2] * flow * k['line_a'] * (0.45 + 0.55 * d) * pulse)[..., None]

    vg = (t - 0.5) * np.array([1.0, 1.25])
    c *= 1.0 - 0.16 * np.sum(vg * vg, axis=-1)[..., None] * 2.0

    out = np.clip(c, 0, 1)
    Image.fromarray((out * 255.0 + 0.5).astype(np.uint8)).save(OUT)
    print(f'{OUT} {W}x{H} luma rata2 {out.mean():.4f} '
          f'tersaturasi {(out.max(-1) - out.min(-1) > 0.12).mean():.3f}')


if __name__ == '__main__':
    main()
