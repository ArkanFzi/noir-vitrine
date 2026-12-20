#!/usr/bin/env python3
"""Phase 2.5 automated parity check for Room 1 WebGL vs Cycles hero-{phase}.png.

Renders Room 1 headlessly (Chrome + SwiftShader + CDP) for each lighting phase
and compares global + region luminance histograms (wall, floor, car) against the
reference hero renders. Exit code 1 when any phase is outside tolerance.

Usage:
  python3 vitrine/tools/verify_room1_parity.py
  python3 vitrine/tools/verify_room1_parity.py --no-render   # reuse PNGs
  python3 vitrine/tools/verify_room1_parity.py --out-dir /tmp/lounge-parity
"""
import argparse
import asyncio
import base64
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_VITRINE = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import lounge_host as lh  # noqa: E402

FRAMES_DIR = os.environ.get(
    'VITRINE_FRAMES_DIR', os.path.expanduser('~/.local/share/noir-vitrine/frames'))
PHASES = ('morning', 'afternoon', 'golden', 'night')

# Normalized regions (x0, y0, x1, y1) matching the hero framing.
REGIONS = {
    'wall': (0.05, 0.08, 0.34, 0.42),
    'floor': (0.06, 0.76, 0.42, 0.97),
    'car': (0.42, 0.42, 0.88, 0.85),
}

# Absolute luminance tolerance per region/phase (tuned after calibration).
ABS_TOL = 0.075
REL_TOL = 0.28
GLOBAL_MAX_DELTA = 0.065


def load_rgb(path):
    return np.asarray(Image.open(path).convert('RGB')).astype(np.float64) / 255.0


def crop_region(img, rect):
    h, w = img.shape[:2]
    x0, y0, x1, y1 = rect
    return img[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]


def metrics(img, rect=None):
    arr = crop_region(img, rect) if rect else img
    lum = arr.mean(-1)
    p10, p50, p90 = np.percentile(lum, [10, 50, 90])
    sat = float((arr.max(-1) - arr.min(-1) > 0.12).mean())
    warm = float((arr[..., 0].mean() + 1e-6) / (arr[..., 2].mean() + 1e-6))
    return {
        'mean': float(lum.mean()), 'p10': float(p10), 'p50': float(p50),
        'p90': float(p90), 'sat': sat, 'warm': warm,
    }


def compare_phase(shot_path, hero_path, phase):
    shot = load_rgb(shot_path)
    hero = load_rgb(hero_path)
    sm = metrics(shot)
    hm = metrics(hero)
    failures = []
    delta = sm['mean'] - hm['mean']
    if abs(delta) > GLOBAL_MAX_DELTA:
        failures.append(f"global mean {sm['mean']:.3f} vs {hm['mean']:.3f} (delta {delta:+.3f})")
    rows = {}
    for name, rect in REGIONS.items():
        r_sm = metrics(shot, rect)
        r_hm = metrics(hero, rect)
        tol = max(ABS_TOL, REL_TOL * r_hm['mean'])
        rows[name] = (r_sm, r_hm)
        if abs(r_sm['mean'] - r_hm['mean']) > tol:
            failures.append(
                f"{name} mean {r_sm['mean']:.3f} vs {r_hm['mean']:.3f} (tol {tol:.3f})")
    return sm, hm, rows, failures


async def capture_phases(out_dir, phases, width, height, port, chrome_bin):
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', port), lh.LoungeHandler)
    srv.allow_reuse_address = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    dbg_port = 9341
    prof = tempfile.mkdtemp(prefix='lounge-parity-')
    chrome = subprocess.Popen([
        chrome_bin, '--headless=new', '--no-sandbox',
        '--enable-unsafe-swiftshader', '--use-angle=swiftshader',
        f'--window-size={width},{height}', '--force-device-scale-factor=1',
        '--hide-scrollbars', f'--remote-debugging-port={dbg_port}',
        '--user-data-dir=' + prof, '--autoplay-policy=no-user-gesture-required',
        '--disable-background-timer-throttling', 'about:blank',
    ], stdout=subprocess.DEVNULL, stderr=open(os.path.join(out_dir, 'chrome.err'), 'w'))

    logs = []
    try:
        tabs = None
        for _ in range(80):
            try:
                tabs = json.load(urllib.request.urlopen(f'http://127.0.0.1:{dbg_port}/json'))
                if tabs:
                    break
            except Exception:
                time.sleep(0.25)
        page = [t for t in tabs if t['type'] == 'page'][0]

        import websockets
        async with websockets.connect(page['webSocketDebuggerUrl'], max_size=64 * 1024 * 1024) as ws:
            mid = 0
            pending = {}

            def handle(msg):
                m = msg.get('method', '')
                if m == 'Runtime.consoleAPICalled':
                    args = msg['params'].get('args', [])
                    txt = ' '.join(str(a.get('value', a.get('description', ''))) for a in args)
                    logs.append(f"[{msg['params']['type']}] {txt}")
                elif m == 'Runtime.exceptionThrown':
                    d = msg['params']['exceptionDetails']
                    logs.append("[EXC] " + str(d.get('text')) + ' ' +
                                str(d.get('exception', {}).get('description', ''))[:400])

            async def call(method, params=None):
                nonlocal mid
                mid += 1
                myid = mid
                await ws.send(json.dumps({'id': myid, 'method': method, 'params': params or {}}))
                while True:
                    msg = json.loads(await ws.recv())
                    if msg.get('id') == myid:
                        return msg
                    handle(msg)

            async def evaluate(expr):
                res = await call('Runtime.evaluate', {
                    'expression': expr, 'returnByValue': True, 'awaitPromise': True,
                })
                return res.get('result', {}).get('result', {}).get('value')

            await call('Runtime.enable')
            await call('Page.enable')
            await call('Emulation.setDeviceMetricsOverride', {
                'width': width, 'height': height, 'deviceScaleFactor': 1, 'mobile': False,
            })
            await call('Page.navigate', {'url': f'http://127.0.0.1:{port}/'})

            ready = False
            for _ in range(240):
                await asyncio.sleep(0.5)
                val = await evaluate(
                    "!!(window.__NOIR_LOUNGE__ && window.__NOIR_LOUNGE__.world && "
                    "window.__NOIR_LOUNGE__.world.shieldMesh && "
                    "window.__NOIR_LOUNGE__.world._phaseTextures.golden)")
                if val:
                    ready = True
                    break
            if not ready:
                raise RuntimeError('Room 1 scene did not finish loading in headless Chrome')
            await evaluate("window.__NOIR_LOUNGE__.setPaused(true)")

            for phase in phases:
                await evaluate(
                    f"window.__NOIR_LOUNGE__.setTimePhase('{phase}'); "
                    "window.__NOIR_LOUNGE__.renderNow(); true")
                await asyncio.sleep(0.15)
                await evaluate("window.__NOIR_LOUNGE__.renderNow(); true")
                res = await call('Page.captureScreenshot', {'format': 'png'})
                path = os.path.join(out_dir, f'room1_{phase}.png')
                with open(path, 'wb') as fh:
                    fh.write(base64.b64decode(res['result']['data']))
                print(f'  captured {path}', flush=True)
            for line in logs[:20]:
                print('  ' + line)
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=5)
        except Exception:
            chrome.kill()
        srv.shutdown()
        shutil.rmtree(prof, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out-dir', default='/tmp/lounge-parity')
    ap.add_argument('--port', type=int, default=45897)
    ap.add_argument('--width', type=int, default=1920)
    ap.add_argument('--height', type=int, default=1080)
    ap.add_argument('--phases', default=','.join(PHASES))
    ap.add_argument('--no-render', action='store_true',
                    help='reuse existing room1_<phase>.png in --out-dir')
    ap.add_argument('--chrome', default=os.environ.get('CHROME_BIN', '/opt/google/chrome/chrome'))
    args = ap.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    phases = [p.strip() for p in args.phases.split(',') if p.strip()]

    if not args.no_render:
        print('Rendering Room 1 headless (SwiftShader) ...', flush=True)
        asyncio.run(capture_phases(
            args.out_dir, phases, args.width, args.height, args.port, args.chrome))

    fail = 0
    print(f"\n{'phase':10s} {'metric':14s} {'webgl':>8s} {'hero':>8s} {'delta':>8s}")
    for phase in phases:
        shot_p = os.path.join(args.out_dir, f'room1_{phase}.png')
        hero_p = os.path.join(FRAMES_DIR, f'hero-{phase}.png')
        if not os.path.isfile(shot_p):
            print(f'{phase:10s} MISSING {shot_p}')
            fail = 1
            continue
        sm, hm, rows, failures = compare_phase(shot_p, hero_p, phase)
        print(f"{phase:10s} {'global.mean':14s} {sm['mean']:8.3f} {hm['mean']:8.3f} "
              f"{sm['mean'] - hm['mean']:+8.3f}   "
              f"p50 {sm['p50']:.3f}/{hm['p50']:.3f} p90 {sm['p90']:.3f}/{hm['p90']:.3f} "
              f"warm {sm['warm']:.2f}/{hm['warm']:.2f} sat {sm['sat']:.2f}/{hm['sat']:.2f}")
        for name, (rsm, rhm) in rows.items():
            print(f"{'':10s} {name + '.mean':14s} {rsm['mean']:8.3f} {rhm['mean']:8.3f} "
                  f"{rsm['mean'] - rhm['mean']:+8.3f}   "
                  f"warm {rsm['warm']:.2f}/{rhm['warm']:.2f}")
        for f in failures:
            print(f'  FAIL {phase}: {f}')
            fail = 1

    # Strict Lock sanity: shield texture/reference must still pass.
    print('\n== verify_shield_color.py ==')
    rc = subprocess.call([sys.executable, os.path.join(HERE, 'verify_shield_color.py')])
    if rc != 0:
        fail = 1

    print('\nPARITY: ' + ('FAIL' if fail else 'PASS'))
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
