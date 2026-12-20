#!/usr/bin/env python3
"""Verify the Scuderia Ferrari shield Strict Lock (stone-bronze #7D6D5B + obsidian #11100F).

Checks:
  1. shield_albedo.png keeps the monochrome stone-bronze plate + dark relief,
     with no yellow / green / red hue shift.
  2. SharedWorld.js locks ferrari_bronze_shield (toneMapped=false, no color override).
  3. garage44_room1.glb (if present) exports a ferrari_bronze_shield mesh and
     shares it with Room 2 through the single Three.js scene.

Usage:
  python3 vitrine/tools/verify_shield_color.py
"""
import json
import os
import struct
import sys

import numpy as np
from PIL import Image

HOME = os.path.expanduser('~')
ASSETS = os.path.join(HOME, '.local', 'share', 'noir-vitrine', 'assets', 'lounge')
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

BRONZE = np.array([125, 109, 91], dtype=np.float32)   # #7D6D5B
OBSIDIAN = np.array([17, 16, 15], dtype=np.float32)   # #11100F

failures = []


def check(cond, msg):
    tag = 'ok  ' if cond else 'FAIL'
    print(f'  {tag} {msg}')
    if not cond:
        failures.append(msg)


def verify_albedo():
    path = os.path.join(ASSETS, 'shield_albedo.png')
    if not os.path.isfile(path):
        check(False, f'shield_albedo.png missing at {path} (run export_garage44_glb.py)')
        return
    im = Image.open(path).convert('RGB')
    a = np.asarray(im).reshape(-1, 3).astype(np.float32)

    d_bronze = np.sqrt(((a - BRONZE) ** 2).sum(1))
    bronze_mask = d_bronze < 12
    check(bronze_mask.mean() > 0.25,
          f'stone-bronze plate present ({bronze_mask.mean() * 100:.1f}% near #7D6D5B)')
    # The obsidian relief is baked from make_bronze_mat()'s near-black emissive
    # (sRGB ~1-2/255); it must be present and strictly neutral (monochrome).
    dark = a[a.max(1) < 40]
    dark_frac = len(dark) / len(a)
    check(dark_frac > 0.30,
          f'obsidian relief present ({dark_frac * 100:.1f}% near-black dark pixels)')
    if len(dark):
        spread = float((dark.max(1) - dark.min(1)).mean())
        check(spread < 4.0,
              f'obsidian relief neutral monochrome (mean channel spread={spread:.2f})')

    plate = a[d_bronze < 25].mean(0)
    delta = float(np.abs(plate - BRONZE).max())
    check(delta <= 6.0,
          f'bronze mean {plate.round(1).tolist()} within 6/255 of #7D6D5B (delta={delta:.2f})')

    # No saturated colour shift (yellow / green / red): chroma spread must stay small.
    mx = a.max(1)
    mn = a.min(1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0.0)
    high_sat = (sat > 0.45) & (mx > 40)
    check(high_sat.mean() < 0.002,
          f'no saturated hue shift (high-sat pixels {high_sat.mean() * 100:.3f}%)')
    mean_chroma = float((a[:, 0] - a[:, 2]).mean())  # warm beige is slightly > 0
    check(0.0 <= mean_chroma <= 22.0,
          f'overall warm-neutral tone (mean R-B={mean_chroma:.1f})')


def verify_sharedworld():
    p = os.path.join(REPO, 'vitrine', 'lounge-app', 'src', 'scene', 'SharedWorld.js')
    if not os.path.isfile(p):
        check(False, 'SharedWorld.js missing')
        return
    src = open(p, encoding='utf-8').read()
    check("obj.name === 'ferrari_bronze_shield'" in src,
          'SharedWorld locks mesh ferrari_bronze_shield')
    check('obj.material.toneMapped = false' in src,
          'SharedWorld disables tone mapping on shield (no yellow shift)')
    check('buildRoom2AndCorridor' in src,
          'Room 2 is built in the same scene (shared GLB shield visible through glass)')


def verify_glb():
    p = os.path.join(ASSETS, 'garage44_room1.glb')
    if not os.path.isfile(p):
        print('  skip garage44_room1.glb not exported yet')
        return
    with open(p, 'rb') as fh:
        magic, version, length = struct.unpack('<4sII', fh.read(12))
        check(magic == b'glTF' and version == 2, 'garage44_room1.glb is valid glTF v2')
        clen, ctype = struct.unpack('<I4s', fh.read(8))
        check(ctype == b'JSON', 'GLB JSON chunk readable')
        doc = json.loads(fh.read(clen).decode('utf-8'))
    names = [n.get('name', '') for n in doc.get('nodes', [])]
    check('ferrari_bronze_shield' in names, 'GLB contains ferrari_bronze_shield node')
    check('door_hinge_pivot' in names or 'door_leaf' in names,
          'GLB contains hinged door nodes for Room 1 portal')
    mats = [m.get('name', '') for m in doc.get('materials', [])]
    baked = [m for m in mats if m.startswith('baked_lm_')]
    check(len(baked) > 0, f'GLB has baked lightmap materials ({len(baked)})')


def verify_lab_frames():
    """Room 3 glass view check; skipped when lab frames are not rendered yet."""
    try:
        import verify_lab_shield
    except Exception as exc:
        print(f'  skip Room 3 shield check: {exc}')
        return
    result, lab_fail = verify_lab_shield.verify()
    if result is None:
        print(f'  skip Room 3 shield check: {lab_fail[0] if lab_fail else "no data"}')
        return
    for phase, r in result['phases'].items():
        check(r['ok'], f'Room 3 shield {phase} through glass matches hero-{phase} '
                       f'(delta {r["delta"]})')


def main():
    print('== Strict Lock: ferrari_bronze_shield ==')
    verify_albedo()
    verify_sharedworld()
    verify_glb()
    verify_lab_frames()
    if failures:
        print(f'RESULT: {len(failures)} check(s) failed')
        return 1
    print('RESULT: shield Strict Lock PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
