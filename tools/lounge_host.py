#!/usr/bin/env python3
"""Local static host + shell-state endpoint for the Three.js Lounge app (Phase 2).

Serves:
  /                    -> vitrine/lounge-app/ (index.html, dist/bundle.js, assets/models)
  /frames/...          -> ~/.local/share/noir-vitrine/frames/ (lounge-preview.png,
                          lounge-meta.json, lounge-depth.png, masks, hero-*.png)
  /assets/lounge/...   -> ~/.local/share/noir-vitrine/assets/lounge/ (GLB, lightmaps, meta)
  /host-state          -> JSON written by noir-vitrine@arkan (paused, room, timePhase...)
  POST /room           -> {"room": "room1"|"room2"} event for the shell extension

Phase 3 replaces the state file with the WebSocket bridge on 127.0.0.1:44044.

Usage:
  python3 lounge_host.py [--port 45895] [--lounge-dir ...] [--assets-dir ...] [--state-file ...]
"""
import argparse
import http.server
import json
import os
import sys
import urllib.parse

REPO_VITRINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.expanduser('~')
DEFAULT_LOUNGE_DIR = os.path.join(REPO_VITRINE, 'lounge-app')
DEFAULT_ASSETS_DIR = os.environ.get(
    'VITRINE_LOUNGE_ASSETS',
    os.path.join(HOME, '.local', 'share', 'noir-vitrine', 'assets', 'lounge'),
)
DEFAULT_STATE_FILE = os.path.join(
    HOME, '.local', 'share', 'noir-vitrine', 'lounge-host-state.json')
DEFAULT_FRAMES_DIR = os.environ.get(
    'VITRINE_FRAMES_DIR',
    os.path.join(HOME, '.local', 'share', 'noir-vitrine', 'frames'),
)


def event_file_for(state_file):
    return os.path.join(os.path.dirname(state_file), 'lounge-host-event.json')

EXTRA_TYPES = {
    '.glb': 'model/gltf-binary',
    '.gltf': 'model/gltf+json',
    '.mjs': 'text/javascript',
    '.js': 'text/javascript',
    '.json': 'application/json',
    '.webp': 'image/webp',
}


class LoungeHandler(http.server.SimpleHTTPRequestHandler):
    lounge_dir = DEFAULT_LOUNGE_DIR
    assets_dir = DEFAULT_ASSETS_DIR
    frames_dir = DEFAULT_FRAMES_DIR
    state_file = DEFAULT_STATE_FILE
    event_file = event_file_for(DEFAULT_STATE_FILE)

    def guess_type(self, path):
        ext = os.path.splitext(path)[1].lower()
        if ext in EXTRA_TYPES:
            return EXTRA_TYPES[ext]
        return super().guess_type(path)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def log_message(self, fmt, *args):
        # /host-state dipoll tiap 2 dtk; jangan banjiri journal dengan 200 OK.
        if any('/host-state' in str(a) for a in args):
            return
        sys.stderr.write('[lounge-host] ' + (fmt % args) + '\n')

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != '/room':
            self.send_error(404)
            return
        try:
            length = min(int(self.headers.get('Content-Length') or 0), 4096)
            body = self.rfile.read(length) if length else b'{}'
            data = json.loads(body.decode('utf-8') or '{}')
        except Exception:
            data = {}
        room = str(data.get('room') or '')
        if room not in ('room1', 'room2'):
            payload = {'ok': False, 'error': 'room harus room1 atau room2'}
            raw = json.dumps(payload).encode('utf-8')
            self.send_response(400)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        seq = 0
        try:
            with open(self.event_file, 'r', encoding='utf-8') as fh:
                seq = int(json.load(fh).get('seq') or 0)
        except Exception:
            pass
        seq += 1
        event = {'seq': seq, 'room': room}
        tmp = self.event_file + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(event, fh)
        os.replace(tmp, self.event_file)
        raw = json.dumps({'ok': True, **event}).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)

        if path == '/host-state':
            return self._send_state()

        if path.startswith('/assets/lounge/'):
            rel = path[len('/assets/lounge/'):]
            return self._send_static(self.assets_dir, rel)

        if path.startswith('/frames/'):
            rel = path[len('/frames/'):]
            return self._send_static(self.frames_dir, rel)

        if path in ('/', '/index.html'):
            return self._send_static(self.lounge_dir, 'index.html')

        rel = path.lstrip('/')
        return self._send_static(self.lounge_dir, rel)

    def _send_state(self):
        payload = {'ok': True}
        try:
            with open(self.state_file, 'r', encoding='utf-8') as fh:
                payload.update(json.load(fh))
        except FileNotFoundError:
            pass
        except Exception as exc:
            payload['error'] = str(exc)
        data = json.dumps(payload).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_static(self, base_dir, rel):
        base = os.path.realpath(base_dir)
        target = os.path.realpath(os.path.join(base, rel))
        if not (target == base or target.startswith(base + os.sep)):
            self.send_error(403)
            return
        if os.path.isdir(target):
            target = os.path.join(target, 'index.html')
        if not os.path.isfile(target):
            self.send_error(404)
            return
        try:
            with open(target, 'rb') as fh:
                body = fh.read()
        except OSError:
            self.send_error(404)
            return
        ctype = self.guess_type(target)
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=45895)
    ap.add_argument('--lounge-dir', default=DEFAULT_LOUNGE_DIR)
    ap.add_argument('--assets-dir', default=DEFAULT_ASSETS_DIR)
    ap.add_argument('--frames-dir', default=DEFAULT_FRAMES_DIR)
    ap.add_argument('--state-file', default=DEFAULT_STATE_FILE)
    ap.add_argument('--event-file', default=None)
    args = ap.parse_args()

    LoungeHandler.lounge_dir = args.lounge_dir
    LoungeHandler.assets_dir = args.assets_dir
    LoungeHandler.frames_dir = args.frames_dir
    LoungeHandler.state_file = args.state_file
    LoungeHandler.event_file = args.event_file or event_file_for(args.state_file)

    http.server.ThreadingHTTPServer.allow_reuse_address = True
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', args.port), LoungeHandler)
    print(f'[lounge-host] ready http://127.0.0.1:{args.port}/', flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == '__main__':
    main()
