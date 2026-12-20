#!/usr/bin/env python3
"""Kemas frame turntable jadi satu atlas PNG untuk noir-vitrine.

Atlas dipakai shader sebagai satu tekstur: baris/kolom ditentukan jumlah frame,
setiap sel satu sudut yaw. Alpha dipertahankan supaya objek menempel di
wallpaper tanpa kotak hitam.
"""
import os
import sys
from PIL import Image

FRAMES = os.environ.get('VITRINE_OUT',
  os.path.expanduser('~/.local/share/noir-vitrine/frames'))
DEST = os.environ.get('VITRINE_ATLAS',
  os.path.expanduser('~/.local/share/noir-vitrine/atlas/sf26.png'))
COLS = int(os.environ.get('VITRINE_COLS', '6'))

files = sorted(f for f in os.listdir(FRAMES) if f.endswith('.png'))
if not files:
    sys.exit(f'tidak ada PNG di {FRAMES}')

imgs = [Image.open(os.path.join(FRAMES, f)).convert('RGBA') for f in files]
w, h = imgs[0].size
rows = -(-len(imgs) // COLS)
atlas = Image.new('RGBA', (w * COLS, h * rows), (0, 0, 0, 0))
for i, im in enumerate(imgs):
    atlas.paste(im, ((i % COLS) * w, (i // COLS) * h))

os.makedirs(os.path.dirname(DEST), exist_ok=True)
atlas.save(DEST, optimize=True)
print(f'{len(imgs)} frame {w}x{h} -> {COLS}x{rows} atlas '
      f'{atlas.width}x{atlas.height} ({os.path.getsize(DEST) / 1e6:.1f} MB) {DEST}')
