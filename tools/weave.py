"""Profil skala tekstur plat: DESAIN vs PLATE, diukur di popuLasi lantai yang sama.

Pemakaian:
    python3 tools/weave.py [plate.png ...]
Tanpa argumen: ukur assets/plate.png yang sekarang terpasang.

`tex` = fraksi daya 13-64 px terhadap total daya tekstur 2-64 px (daya <64 px
dibuang dari denominator karena di desain ia hampir seluruhnya isi gradient
cahaya, bukan kain). Pertanyaan task #15 ("anyaman terlalu rapat/kecil, pakai
3K/12K + gloss") dijawab lewat angka ini: plat build 54 punya tex 0,00 di
semua ubin -- murni satu nada 7,9 px, terbaca seperti kisi, bukan kain.

Populasi: ubin 96 px dengan >=90% pikselnya lolos mask lantai tools/floor_probe.py
(18 ubin, x 96..672, y 700..988). Kotak longgar yang dipakai sebelumnya terbukti
salah populasi: kanan-* dan tengah-atas berada di atas y=700 (bukan lantai),
tengah-tengah di atas wordmark, dan x>=1590 sudah dibuang floor_probe -- angka
"desain tex 0,5-0,9" yang dari sana semuanya adalah bodi mobil dan logo, bukan
kain. Konsekuensinya juga: LANTAI SEBELAH KANAN mobil tidak terukur sama sekali
(dilatasi siluet 60 px memakannya), jadi gate apa pun di x>650 adalah pilihan
desain, bukan hasil ukur.

Yang terukur di 18 ubin: tex rata-rata 0,04, dan ia tumbuh ke bawah
(baris y700 0,017 / y796 0,018 / y892 0,080) sementara luma per baris praktis
datar (0,037-0,068 di ketiga baris). Arahnya perspektif - kain yang sama
terlihat lebih kasar makin dekat kamera - bukan arah cahaya.

Sejak build 56 gate "selisih tex +/-0,03" DIKETAHI dilanggar, bukan bug cari:
user memilih helai 14 px (WEAVE_T) alih-alih 4-8 px referensi, dan perioda 14 px
memang jatuh di pita 13-20 yang dihitung sebagai tex -> bake 0,58 vs desain
0,037. Sweep WEAVE_C 0,25..0,60 tidak menyelamatkan ini (0,474..0,586): tidak ada
anyaman 14 px yang bisa lolos gate ini. Yang tetap harus lolos adalah kontras
halus 2-9 px (rms; desain 0,0092) dan rata luma (invarian shader).
"""
import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import floor_probe as FP                                    # noqa: E402

LUM = np.array([.2126, .7152, .0722])
PLATE = os.path.join(os.path.dirname(HERE), 'assets', 'plate.png')
BANDS = [(2, 4), (4, 6), (6, 9), (9, 13), (13, 20), (20, 32), (32, 64)]
TILE, COV = 96, 0.90


def luma(path):
    return FP.luma(path) @ LUM


def tiles():
    fl = FP.masks()[0]
    out = []
    for gy in range(0, fl.shape[0] - TILE + 1, TILE):
        for gx in range(0, FP.W - TILE + 1, TILE):
            if fl[gy:gy + TILE, gx:gx + TILE].mean() >= COV:
                out.append((FP.Y0 + gy, gx))
    return out


def profile(p):
    win = np.hanning(p.shape[0])[:, None] * np.hanning(p.shape[1])[None, :]
    F = np.abs(np.fft.fftshift(np.fft.fft2((p - p.mean()) * win))) ** 2
    h, w = F.shape
    cy, cx = h // 2, w // 2
    fy = (np.mgrid[0:h, 0:w][0] - cy) / h
    fx = (np.mgrid[0:h, 0:w][1] - cx) / w
    r = np.hypot(fy, fx)
    lam = 1 / np.where(r > 0, r, np.inf)
    tot = F[(r > 0) & (lam < 64)].sum()
    f = np.array([F[(r > 0) & (lam >= lo) & (lam < hi)].sum() for lo, hi in BANDS])
    return f / max(tot, 1e-12)


def measure(L, tag, per_tile=False):
    rows = {}
    acc = []
    for y0, x0 in tiles():
        p = L[y0:y0 + TILE, x0:x0 + TILE]
        f = profile(p)
        acc.append(f)
        rows.setdefault(y0, []).append(f)
        if per_tile:
            print('    y%4d x%4d  tex=%.3f  %s' % (
                y0, x0, f[4:].sum(), ' '.join('%.2f' % v for v in f)))
    a = np.mean(acc, 0)
    print('  %-22s tex=%.3f 9-13:%.2f | %s' % (
        tag, a[4:].sum(), a[3], ' '.join('%d-%d:%.2f' % (b[0], b[1], v)
                                         for b, v in zip(BANDS, a))))
    for y0 in sorted(rows):
        print('       baris y%4d tex=%.3f' % (y0, np.mean([f[4:].sum() for f in rows[y0]])))
    return a


def main():
    T = tiles()
    print('%d ubin lantai (>= %.0f%% tertutup, %d px)' % (len(T), COV * 100, TILE))
    want = measure(luma(FP.REF), 'DESAIN')
    for path in (sys.argv[1:] or [PLATE]):
        a = measure(luma(path), os.path.basename(path))
        d = a[4:].sum() - want[4:].sum()
        print('     selisih tex vs desain %+.3f  %s' % (
            d, 'ok' if abs(d) < 0.03 else 'MENYIMPANG'))


if __name__ == '__main__':
    main()
