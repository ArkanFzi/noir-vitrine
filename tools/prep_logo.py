#!/usr/bin/env python3
"""Ubah PNG logo berlatar kotak-kotak jadi tekstur RGBA dengan alpha asli.

Checkerboard tidak bisa dibuang lewat keying warna polos: garis putih pada
pita tricolore punya nilai (255,255,255) yang sama persis dengan kotak putih
latarnya. Yang membedakan hanya topologi — latar selalu terhubung ke tepi
gambar, sedangkan putih tricolore terkurung hijau/merah. Jadi kuncinya
berjalan lewat pelabelan komponen terhubung.

Pakai: VITRINE_LOGO_SRC=<png> VITRINE_LOGO_OUT=<png> python3 tools/prep_logo.py
"""
import os
import sys
from collections import deque

import numpy as np
from PIL import Image

SRC = os.environ.get('VITRINE_LOGO_SRC', '')
OUT = os.environ.get('VITRINE_LOGO_OUT', '')
# Kotak checker memakai (255,255,255) dan (239,239,239); ambang lebih longgar
# supaya sisa antialiasing ikut terhisap sebagai latar.
NEUTRAL = int(os.environ.get('VITRINE_LOGO_NEUTRAL', '14'))
LIGHT = int(os.environ.get('VITRINE_LOGO_LIGHT', '196'))
# Komponen latar terkurung (lubang huruf 'a', 'e', 'r' pada wordmark) tetap
# dibuang selama luasnya di bawah batas ini.
KECIL = int(os.environ.get('VITRINE_LOGO_KECIL', '900'))
EROSI = int(os.environ.get('VITRINE_LOGO_EROSI', '1'))
LUNAK = int(os.environ.get('VITRINE_LOGO_LUNAK', '1'))
# Bagian atas yang dipertahankan, dalam pecahan tinggi konten.
BAWAH = float(os.environ.get('VITRINE_LOGO_BAWAH', '1.0'))


def latar(a):
    mx = a.max(2)
    mn = a.min(2)
    return ((mx - mn) <= NEUTRAL) & (mn >= LIGHT)


def label(mask):
    """Beri nomor komponen 4-koneksitas tanpa scipy (gambar kecil)."""
    h, w = mask.shape
    idmap = np.zeros((h, w), dtype=np.int32)
    luas = [0]
    nxt = 1
    for y in range(h):
        for x in range(w):
            if not mask[y, x] or idmap[y, x]:
                continue
            q = deque([(y, x)])
            idmap[y, x] = nxt
            n = 0
            while q:
                cy, cx = q.popleft()
                n += 1
                for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    by, bx = cy + dy, cx + dx
                    if 0 <= by < h and 0 <= bx < w and mask[by, bx] and not idmap[by, bx]:
                        idmap[by, bx] = nxt
                        q.append((by, bx))
            luas.append(n)
            nxt += 1
    return idmap, luas


def buang_pinggir(a):
    """Lepas bingkai gelap hasil screenshot.

    Bingkainya sewarna dengan wordmark (hitam nyaris netral) jadi tidak bisa
    dibuang lewat keying; yang membedakan cuma bentuknya — baris/kolom yang
    nyaris seluruhnya gelap.
    """
    gelap = a.max(2) <= 90
    h, w = gelap.shape

    def penuh(v, n):
        return int(v.sum()) >= 0.9 * n

    y0 = 0
    while y0 < h and penuh(gelap[y0], w):
        y0 += 1
    y1 = h
    while y1 > y0 and penuh(gelap[y1 - 1], w):
        y1 -= 1
    x0 = 0
    while x0 < w and penuh(gelap[:, x0], h):
        x0 += 1
    x1 = w
    while x1 > x0 and penuh(gelap[:, x1 - 1], h):
        x1 -= 1
    return a[y0:y1, x0:x1]


def rembes_warna(rgb, alpha):
    """Isi warna pada piksel tembus dengan warna tetangga yang tertutup.

    Alpha di sini straight (belum premultiplied), jadi bilinear filter di GPU
    mencampur RGB juga. Kalau piksel transparan masih menyimpan putih checker,
    tepi lambang dapat garis terang selebar satu piksel.
    """
    out = rgb.astype(np.float32)
    tahu = alpha > 250
    for _ in range(8):
        if tahu.all():
            break
        p = np.pad(out, ((1, 1), (1, 1), (0, 0)), constant_values=0)
        pk = np.pad(tahu, ((1, 1), (1, 1)), constant_values=False)
        ak = np.zeros(out.shape[:2], np.float32)
        av = np.zeros_like(out)
        for dy in (0, 1, 2):
            for dx in (0, 1, 2):
                if dy == 1 and dx == 1:
                    continue
                k = pk[dy:dy + out.shape[0], dx:dx + out.shape[1]]
                av += np.where(k[..., None],
                               p[dy:dy + out.shape[0], dx:dx + out.shape[1]], 0)
                ak += k
        isi = (~tahu) & (ak > 0)
        out[isi] = av[isi] / ak[isi][..., None]
        tahu |= isi
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def main():
    if not SRC or not os.path.exists(SRC):
        sys.exit('VITRINE_LOGO_SRC belum diisi / tidak ada')
    im = Image.open(SRC).convert('RGB')
    a = np.asarray(im).astype(np.int16)
    a = buang_pinggir(a)
    bg = latar(a)
    idmap, luas = label(bg)
    tepi = set(idmap[0, :]) | set(idmap[-1, :]) | set(idmap[:, 0]) | set(idmap[:, -1])
    buang = np.zeros_like(bg)
    for i in np.unique(idmap):
        if i == 0:
            continue
        if i in tepi or luas[i] <= KECIL:
            buang |= (idmap == i)
    dep = ~buang

    def geser(m, dy, dx):
        return np.roll(np.roll(m, dy, 0), dx, 1)

    # Erosi: buang 1-2 piksel tepi yang masih tercampur warna checker sebelum
    # alpha dilunakkan, kalau tidak hasilnya garis terang di sekeliling logo.
    keras = dep.copy()
    for _ in range(max(0, EROSI)):
        keras = dep & geser(dep, 1, 0) & geser(dep, -1, 0) & geser(dep, 0, 1) & geser(dep, 0, -1)
    alpha = keras.astype(np.float32)
    for _ in range(max(0, LUNAK)):
        blur = np.zeros_like(alpha)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                blur += geser(alpha, dy, dx)
        alpha = np.clip((blur / 9.0 + alpha) / 2.0, 0.0, 1.0)

    ys, xs = np.where(keras)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    if BAWAH < 1.0:
        # Wordmark "Ferrari" di bawah perisai sengaja dibuang: warnanya hitam
        # nyaris netral jadi tenggelam di dinding terowongan, dan saat jatuh di
        # atas sayap belakang hasilnya dibaca kotoran, bukan tulisan.
        y1 = y0 + int(round((y1 - y0) * BAWAH))
    rgb = a[..., :3].astype(np.uint8)
    a255 = np.round(alpha * 255).astype(np.uint8)
    # Warna dirambatkan setelah dipotong: kalau tidak, piksel kosong di bawah
    # ujung perisai ikut menarik warna wordmark yang sudah dibuang.
    rgb = rembes_warna(rgb[y0:y1, x0:x1], a255[y0:y1, x0:x1])
    out = np.zeros((*rgb.shape[:2], 4), dtype=np.uint8)
    out[..., :3] = rgb
    out[..., 3] = a255[y0:y1, x0:x1]
    crop = Image.fromarray(out, 'RGBA')
    if OUT:
        crop.save(OUT)
    print(f'{SRC} -> {OUT or "(tanpa simpan)"} {crop.width}x{crop.height} '
          f'crop=({x0},{y0})..({x1},{y1}) cakupan {alpha[keras].mean():.3f} '
          f'isi {(alpha > 0.5).mean():.3f}')


main()
