#!/usr/bin/env python3
"""Profil lantai per kolom-x: DESAIN vs HIDUP (atau vs pratinjau model).

Kenapa per-kolom dan bukan beberapa bin besar: yang salah pada plat selama ini
BENTAK luruh cahayanya, dan bin besar mencampur kolom yang salahnya berlawanan
arah - pernah bikin satu generasi talaan mengejar angka yang salah.

Yang dibuang dari pengukuran, dan kenapa:
  - siluet mobil DESAIN sendiri, didilatasi ~120 px. Lantai di dalam area ini
    tidak pernah terukur: di bawah bodi, piksel yang terlihat adalah bodi,
    bukan lantai. Membacanya = mengukur objek pakai target objek.
  - kotak wordmark "Ferrari" (y 230..830, x 690..1310).
  - x < 56 (tepi layar, vignette) dan x >= 1590 (di luar lantai yang dimaksud).

Pakai:  tools/floor_probe.py [screenshot.png ...]
Tanpa argumen hanya mencetak target desain. Dengan satu screenshot (hasil
tools/shot.py) ia mencetak selisih hidup - desain per kolom.

Akurasi reproduksi (diverifikasi 31 Okt terhadap angka yang tercatat sebelum
perkakas ini ditulis): nilai desain tiap kolom cocok <= 0,0031, terjauh di
kroma x400 (0,0367 vs 0,0398) dan x80 (0,0036 vs 0,0021). Yang TIDAK cocok
jumlah pikselnya di x640: 8672 vs 5960 tercatat. Sebabnya siluet lama dibangun
dari render yang sumbernya tidak lagi ada, sedangkan kini dari sel hero atlas
yang memang ada. Selama yang dibandingkan adalah populasi yang sama (alat yang
sama, ambang sama) angkanya tetap sah dipakai membandingkan dua build; yang
tidak sah adalah mencampur angka lama dan baru.
"""
import os
import subprocess
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REF = os.environ.get('VITRINE_REF', '/tmp/ref.jpg')
W, H = 1920, 1080
LUM = np.array([0.2126, 0.7152, 0.0722])
Y0 = 700                       # baris pertama yang dianggap lantai
BANDS = ((900, 1075), (820, 900))
COLW = 80
X_LO, X_HI = 56, 1590
LOGO_BOX = (230, 830, 690, 1310)
DIL = 60
KNEE_A = float(os.environ.get('VITRINE_KNEE', '0.35'))
                               # ambang alpha sel -> siluet. Yang menentukan
                               # benarnya angka ini bukan selera: jumlah piksel
                               # terukur per kolom harus sama dengan yang tercatat
                               # saat targetnya diukur (x640=5960, x1360=2864,
                               # x1440=4272, x1520=4610). Beda ambang = beda
                               # populasi = angkanya tidak bisa dibandingkan.
SCHEMA_DIR = os.path.join(os.path.expanduser('~'), '.local/share/gnome-shell/'
                          'extensions/noir-vitrine@arkan/schemas')


def rect():
    """Rektang actor dari gsettings nyata, bukan dari salinan konstanta."""
    def g(k):
        return int(subprocess.run(['gsettings', '--schemadir', SCHEMA_DIR, 'get',
                                   'org.gnome.shell.extensions.noir-vitrine', k],
                                  capture_output=True, text=True).stdout.strip())
    try:
        return g('margin-x'), g('margin-y'), g('width'), g('height')
    except Exception:
        return 650, 463, 1280, 720


def luma(path):
    a = np.asarray(Image.open(path).convert('RGB')).astype(float) / 255
    if a.shape[:2] != (H, W):
        a = np.asarray(Image.fromarray((a * 255).astype('uint8')).resize(
            (W, H), Image.LANCZOS)).astype(float) / 255
    return a


def hero_alpha(cell, grid=6):
    """Alpha satu sel atlas pada resolusi sel (CELL_W x CELL_H)."""
    ap = os.path.join(ROOT, 'atlas', 'sf26.png')
    im = Image.open(ap)
    cw, ch = im.width // grid, im.height // grid
    r, c = divmod(cell, grid)          # row-major, sama seperti pack_atlas.py
    return np.asarray(im.convert('RGBA').crop((c * cw, r * ch, (c + 1) * cw, (r + 1) * ch))
                      .getchannel('A')).astype(float) / 255


def dil(m, r):
    """Max-pool blok: cepat, dan persis algoritma yang menghasilkan jumlah
    piksel terukur yang jadi acuan - jangan ditukar scipy (tidak terpasang)."""
    h, w = m.shape
    s = 8
    d = m[:h // s * s, :w // s * s].reshape(h // s, s, w // s, s).max((1, 3))
    k = 2 * max(1, r // s) + 1
    p = np.pad(d, k // 2 + 1)
    o = np.zeros_like(d)
    for i in range(k):
        for j in range(k):
            o = np.maximum(o, p[i:i + d.shape[0], j:j + d.shape[1]])
    return np.kron(o, np.ones((s, s), bool))[:h, :w]


def masks(cell=12):
    WX, WY, CW, CH = rect()
    A = hero_alpha(cell)
    car = np.zeros((H, W), bool)
    fh, fw = min(H - WY, CH), min(W - WX, CW)
    car[WY:WY + fh, WX:WX + fw] = (A > KNEE_A)[:fh, :fw]
    big = dil(car, DIL)
    box = np.zeros((H, W), bool)
    y0, y1, x0, x1 = LOGO_BOX
    box[y0:y1, x0:x1] = True
    ys, xs = np.mgrid[Y0:H, 0:W]
    floor = (xs >= X_LO) & (xs < X_HI) & ~big[Y0:H] & ~box[Y0:H]
    return floor, ys, xs, (WX, WY, CW, CH)


def main():
    shots = sys.argv[1:]
    floor, ys, xs, WXWYCWCH = masks()
    print('rektang actor %d,%d %dx%d   piksel lantai terukur %d' %
          (*WXWYCWCH, floor.sum()))
    ref = luma(REF)[Y0:]
    Ld, Cd = ref @ LUM, ref.max(-1) - ref.min(-1)
    live = [luma(p)[Y0:] for p in shots]
    head = '%-12s %-7s  %-16s' % ('kolom', 'n', 'desain L/C')
    for p in shots:
        head += '  %-22s' % os.path.basename(p)[:22]
    print(head)
    acc = [[] for _ in shots]
    for x0 in range(0, W, COLW):
        for (y0, y1) in BANDS:
            m = floor & (ys >= y0) & (ys < y1) & (xs >= x0) & (xs < x0 + COLW)
            if m.sum() < 1200:
                continue
            row = '%-12s %-7d  %.4f/%.4f  ' % ('y%d_x%d' % (y0, x0), m.sum(),
                                               Ld[m].mean(), Cd[m].mean())
            for i, im in enumerate(live):
                dl = (im @ LUM)[m].mean() - Ld[m].mean()
                dc = (im.max(-1) - im.min(-1))[m].mean() - Cd[m].mean()
                acc[i].append((dl, dc))
                row += '  %+.4f/%+.4f' % (dl, dc)
            print(row)
    for p, a in zip(shots, acc):
        a = np.array(a)
        print('\n%s: %d kolom  |dL| rata %.4f maks %.4f   |dC| rata %.4f maks %.4f'
              % (os.path.basename(p), len(a), abs(a[:, 0]).mean(), abs(a[:, 0]).max(),
                 abs(a[:, 1]).mean(), abs(a[:, 1]).max()))


if __name__ == '__main__':
    main()
