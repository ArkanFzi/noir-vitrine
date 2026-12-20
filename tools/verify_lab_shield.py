#!/usr/bin/env python3
"""Strict Lock color check for the Ferrari shield seen through Room 3 glass.

Compares lab-{phase}.png against hero-{phase}.png in all rendered phases using
the projected shield polygons written by render_lab.py. Thresholds match
render_lounge.py post-processing (hue <= 14 deg, r/g and b/g <= 0.14).
"""
import json
import math
import os
import sys

FRAMES = os.environ.get(
    'VITRINE_FRAMES_DIR',
    os.path.expanduser('~/.local/share/noir-vitrine/frames'),
)
CHECK_JSON = os.path.join(FRAMES, 'lab-shield-color-check.json')


def shield_stats(img, poly):
    from PIL import Image, ImageDraw
    import numpy as np
    arr = np.asarray(img.convert('RGB'), dtype=np.float32)
    mask = Image.new('L', img.size, 0)
    ImageDraw.Draw(mask).polygon([tuple(p) for p in poly], fill=255)
    px = arr[np.asarray(mask, dtype=bool)]
    if not len(px):
        return None
    lum = 0.2126 * px[:, 0] + 0.7152 * px[:, 1] + 0.0722 * px[:, 2]
    plate = px[lum > 28.0]
    if len(plate) < 30:
        plate = px
    r, g, b = [float(v) for v in plate.mean(0)]
    hue = math.degrees(math.atan2(math.sqrt(3.0) * (g - b), 2.0 * r - g - b))
    return {
        'pixels': int(len(plate)),
        'mean_rgb': [round(r, 2), round(g, 2), round(b, 2)],
        'r_over_g': round(r / max(g, 1e-6), 4),
        'b_over_g': round(b / max(g, 1e-6), 4),
        'hue_deg': round(hue, 2),
    }


def verify(check_path=CHECK_JSON):
    from PIL import Image
    if not os.path.isfile(check_path):
        return None, ['lab-shield-color-check.json missing (render_lab.py not run)']
    with open(check_path, encoding='utf-8') as fh:
        data = json.load(fh)
    failures = []
    phases = {}
    entries = data.get('phases') or []
    if not entries:
        return None, ['no phases in lab-shield-color-check.json']
    for entry in entries:
        phase = entry.get('phase', '?')
        img_path = entry.get('image')
        hero_path = entry.get('hero_ref')
        if not img_path or not os.path.isfile(img_path):
            failures.append(f'{phase}: lab image missing')
            continue
        if not hero_path or not os.path.isfile(hero_path):
            failures.append(f'{phase}: hero reference missing')
            continue
        sh = shield_stats(Image.open(hero_path), data['shield_hero_poly_px'])
        sl = shield_stats(Image.open(img_path), data['shield_lab_poly_px'])
        if not sh or not sl:
            failures.append(f'{phase}: shield region too small')
            continue
        dh = abs(sl['hue_deg'] - sh['hue_deg'])
        drg = abs(sl['r_over_g'] - sh['r_over_g'])
        dbg = abs(sl['b_over_g'] - sh['b_over_g'])
        ok = dh <= 14.0 and drg <= 0.14 and dbg <= 0.14
        phases[phase] = {
            'ok': ok,
            'hero': sh,
            'lab_through_glass': sl,
            'delta': {'hue_deg': round(dh, 2), 'r_over_g': round(drg, 4),
                      'b_over_g': round(dbg, 4)},
        }
        if not ok:
            failures.append(
                f'{phase}: shield color drift hue={dh:.1f} r/g={drg:.3f} b/g={dbg:.3f}')
    result = {'ok': not failures, 'phases': phases}
    return result, failures


def main():
    result, failures = verify()
    print('== Strict Lock Room 3: shield through acoustic glass ==')
    if result:
        for phase, r in result['phases'].items():
            print(f'  {phase}: {"PASS" if r["ok"] else "FAIL"} delta={r["delta"]}'
                  f' lab_px={r["lab_through_glass"]["pixels"]}')
    for f in failures:
        print(f'  FAIL: {f}')
    if failures:
        print(f'RESULT: {len(failures)} check(s) failed')
        return 1
    print('RESULT: Room 3 shield Strict Lock PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
