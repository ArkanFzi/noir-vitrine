#!/usr/bin/env python3
"""Local bridge service on 127.0.0.1:44044.

Routes:
  GET  /health                       service + FFT status
  GET  /lyrics?artist=&title=&album=&durationMs=
  GET  /mv/resolve?artist=&title=&durationMs=
  GET  /mv/stream?id=<videoId>       Range-aware proxy with CORS
  GET  /art?url=<artUrl>             CORS-safe album art proxy
  WS   /ws                           JSON state push; accepts {"type":"context",...}
                                     and {"type":"command","action":...}

Usage:
  python3 vitrine/bridge/server.py [--port 44044] [--source <pipewire-source>]
"""
import argparse
import asyncio
import json
import urllib.error
import urllib.request
from contextlib import suppress

from aiohttp import WSMsgType, web

try:
    from .mpris_service import MprisService
    from .lyrics_service import LyricsService
    from .mv_service import (
        MvService, is_allowed_stream_url, build_upstream_headers, build_response_headers)
    from .fft_service import FftService
    from .art_service import load_art_bytes
except ImportError:  # script mode: python3 vitrine/bridge/server.py
    from mpris_service import MprisService
    from lyrics_service import LyricsService
    from mv_service import (
        MvService, is_allowed_stream_url, build_upstream_headers, build_response_headers)
    from fft_service import FftService
    from art_service import load_art_bytes

DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 44044
CORS_HEADERS = {'Access-Control-Allow-Origin': '*'}


def playback_wire(state):
    return {
        'type': 'playback',
        'playing': bool(state.get('playing', False)),
        'title': state.get('title', ''),
        'artist': state.get('artist', ''),
        'album': state.get('album', ''),
        'artUrl': state.get('artUrl', ''),
        'lengthMs': int(state.get('lengthMs', 0) or 0),
        'posMs': int(state.get('posMs', 0) or 0),
        'rate': float(state.get('rate', 1.0) or 1.0),
        'volume': float(state.get('volume', 1.0) if state.get('volume') is not None else 1.0),
    }


def lyrics_status_label(status):
    return {
        'ok': 'SYNCED',
        'instrumental': 'INSTRUMENTAL',
        'plain': 'PLAIN',
        'duration_mismatch': 'DURATION_MISMATCH',
        'not_found': 'NOT_FOUND',
    }.get(str(status or ''), 'NOT_FOUND')


class BridgeServer:
    def __init__(self, mpris=None, lyrics=None, mv=None, fft=None,
                 host=DEFAULT_HOST, port=DEFAULT_PORT, poll_interval=1.0):
        self.host = host
        self.port = port
        self.poll_interval = float(poll_interval)
        self.mpris = mpris if mpris is not None else MprisService()
        self.lyrics = lyrics if lyrics is not None else LyricsService()
        self.mv = mv if mv is not None else MvService()
        self.fft = fft if fft is not None else FftService(
            on_bands=self._schedule_fft_broadcast)
        self._clients = set()
        self._loop = None
        self._poll_task = None
        self._track_tasks = set()
        self._last_track_key = None
        self._last_playing = None
        self._last_lyrics_msg = None
        self._last_mv_msg = None

    # -- WebSocket broadcast -------------------------------------------------
    async def broadcast(self, msg):
        if not self._clients:
            return
        text = json.dumps(msg)
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send_str(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)

    def _schedule_fft_broadcast(self, bands):
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(
                self.broadcast({'type': 'fft', 'bands': list(bands)}), loop)
        except Exception:
            pass

    def handle_client_message(self, _ws, data):
        if not isinstance(data, dict):
            return None
        mtype = data.get('type')
        if mtype == 'context':
            room = data.get('room', 'room1')
            paused = bool(data.get('paused', False))
            active = self.fft.set_context(room, paused)
            return {'type': 'context-ack', 'room': room, 'paused': paused,
                    'fftActive': bool(active)}
        if mtype == 'ping':
            return {'type': 'pong'}
        return None

    async def handle_command(self, data):
        action = str(data.get('action') or '')
        position_ms = data.get('positionMs')
        volume = data.get('volume')
        try:
            if self.mpris is None or not hasattr(self.mpris, 'send_command'):
                raise RuntimeError('MPRIS tidak tersedia')
            await asyncio.to_thread(
                self.mpris.send_command, action,
                position_ms=position_ms, volume=volume)
            return {'type': 'command-ack', 'action': action, 'ok': True}
        except Exception as exc:
            return {'type': 'command-ack', 'action': action, 'ok': False,
                    'error': str(exc)}

    async def ws_handler(self, request):
        ws = web.WebSocketResponse(heartbeat=25, max_msg_size=65536)
        await ws.prepare(request)
        self._clients.add(ws)
        try:
            # Replay the current track's lyrics/MV so a client that joins
            # mid-track (Room 2 opened late) does not wait for the next track.
            for cached in (self._last_lyrics_msg, self._last_mv_msg):
                if cached:
                    with suppress(Exception):
                        await ws.send_json(cached)
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                    except ValueError:
                        continue
                    if data.get('type') == 'command':
                        reply = await self.handle_command(data)
                    else:
                        reply = self.handle_client_message(ws, data)
                    if reply:
                        with suppress(Exception):
                            await ws.send_json(reply)
                elif msg.type == WSMsgType.ERROR:
                    break
        finally:
            self._clients.discard(ws)
        return ws

    # -- MPRIS polling + track refresh --------------------------------------
    def _refresh_track_task(self, state):
        task = asyncio.create_task(self._refresh_track(state))
        self._track_tasks.add(task)
        task.add_done_callback(self._track_tasks.discard)

    async def _prefetch_stream_url(self, video_id):
        try:
            await asyncio.to_thread(self.mv.resolve_stream_url, video_id)
        except Exception:
            pass

    async def _refresh_track(self, state):
        title = state.get('title', '')
        artist = state.get('artist', '')
        album = state.get('album', '')
        duration_ms = state.get('lengthMs', 0)
        if not (title or artist):
            return
        try:
            lyrics_res = await asyncio.to_thread(
                self.lyrics.lookup, artist, title, album, duration_ms)
        except Exception:
            lyrics_res = {'status': 'not_found', 'lines': [], 'synced': False, 'source': 'none'}
        lyrics_msg = {
            'type': 'lyrics',
            'status': lyrics_status_label(lyrics_res.get('status')),
            'lines': lyrics_res.get('lines', []),
            'synced': bool(lyrics_res.get('synced', False)),
            'source': lyrics_res.get('source', 'none'),
        }
        self._last_lyrics_msg = lyrics_msg
        await self.broadcast(lyrics_msg)
        try:
            mv_res = await asyncio.to_thread(
                self.mv.resolve, artist, title, duration_ms)
        except Exception:
            mv_res = {'available': False, 'url': None, 'introOffsetSec': 0.0,
                      'title': '', 'source': 'none', 'kind': 'none'}
        mv_msg = {
            'type': 'mv',
            'available': bool(mv_res.get('available', False)),
            'url': mv_res.get('url'),
            'introOffsetSec': float(mv_res.get('introOffsetSec') or 0.0),
            'title': mv_res.get('title', ''),
            'source': mv_res.get('source', 'none'),
            'kind': mv_res.get('kind', 'none'),
            'trackArtist': artist,
            'trackTitle': title,
            'durationMs': int(duration_ms or 0),
        }
        self._last_mv_msg = mv_msg
        await self.broadcast(mv_msg)
        video_id = mv_res.get('videoId')
        if mv_res.get('available') and video_id:
            task = asyncio.create_task(self._prefetch_stream_url(video_id))
            self._track_tasks.add(task)
            task.add_done_callback(self._track_tasks.discard)

    async def poll_once(self):
        try:
            state = await asyncio.to_thread(self.mpris.poll) if self.mpris is not None else None
        except Exception:
            state = None
        if state:
            self._last_playing = bool(state.get('playing', False))
            await self.broadcast(playback_wire(state))
            key = (state.get('player'), state.get('trackId'),
                   state.get('title'), state.get('lengthMs'))
            if key != self._last_track_key and (state.get('title') or state.get('artist')):
                self._last_track_key = key
                self._refresh_track_task(state)
        elif self._last_playing is not False:
            self._last_playing = False
            self._last_track_key = None
            await self.broadcast({
                'type': 'playback', 'playing': False, 'title': '', 'artist': '',
                'album': '', 'artUrl': '', 'lengthMs': 0, 'posMs': 0,
                'rate': 1.0, 'volume': 0,
            })

    async def _poll_loop(self):
        await asyncio.sleep(0.05)
        while True:
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(self.poll_interval)

    # -- HTTP handlers -------------------------------------------------------
    async def health(self, request):
        return web.json_response({
            'ok': True,
            'clients': len(self._clients),
            'fftActive': bool(self.fft.active),
            'context': self.fft.context,
        }, headers=CORS_HEADERS)

    async def lyrics_handler(self, request):
        q = request.query
        try:
            duration_ms = int(float(q.get('durationMs') or 0))
        except ValueError:
            duration_ms = 0
        res = await asyncio.to_thread(
            self.lyrics.lookup, q.get('artist', ''), q.get('title', ''),
            q.get('album', ''), duration_ms)
        return web.json_response(res, headers=CORS_HEADERS)

    async def mv_resolve_handler(self, request):
        q = request.query
        try:
            duration_ms = int(float(q.get('durationMs') or 0))
        except ValueError:
            duration_ms = 0
        res = await asyncio.to_thread(
            self.mv.resolve, q.get('artist', ''), q.get('title', ''), duration_ms)
        return web.json_response(res, headers=CORS_HEADERS)

    async def mv_stream_handler(self, request):
        video_id = request.query.get('id', '')
        direct_url = None
        if request.query.get('src') == 'itunes':
            direct_url = request.query.get('url', '')
        resp = None
        for attempt in range(2):
            try:
                url = await asyncio.to_thread(
                    self.mv.resolve_stream_url, video_id, direct_url)
            except Exception:
                url = None
            if not url or not is_allowed_stream_url(url):
                raise web.HTTPNotFound(text='stream unavailable', headers=CORS_HEADERS)
            req = urllib.request.Request(
                url, headers=build_upstream_headers(request.headers.get('Range')))
            try:
                resp = await asyncio.to_thread(urllib.request.urlopen, req, timeout=20)
                break
            except urllib.error.HTTPError as exc:
                if attempt == 0 and exc.code in (403, 410):
                    invalidate = getattr(self.mv, 'invalidate_stream_url', None)
                    if callable(invalidate):
                        invalidate(video_id, direct_url)
                    continue
                status = 416 if exc.code == 416 else 502
                return web.Response(status=status, headers=CORS_HEADERS, text='')
            except Exception:
                raise web.HTTPBadGateway(text='upstream error', headers=CORS_HEADERS)
        if resp is None:
            raise web.HTTPBadGateway(text='upstream error', headers=CORS_HEADERS)
        status = getattr(resp, 'status', None) or resp.getcode() or 200
        out_headers = build_response_headers(dict(resp.headers.items()))
        stream = web.StreamResponse(status=status, headers=out_headers)
        await stream.prepare(request)
        try:
            while True:
                chunk = await asyncio.to_thread(resp.read, 65536)
                if not chunk:
                    break
                await stream.write(chunk)
            await stream.write_eof()
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            with suppress(Exception):
                resp.close()
        return stream

    async def art_handler(self, request):
        url = request.query.get('url', '')
        try:
            data, ctype = await asyncio.to_thread(load_art_bytes, url)
        except ValueError as exc:
            return web.json_response(
                {'ok': False, 'error': str(exc)}, status=400, headers=CORS_HEADERS)
        except Exception:
            return web.Response(status=404, text='art unavailable', headers=CORS_HEADERS)
        headers = dict(CORS_HEADERS)
        headers['Cache-Control'] = 'private, max-age=3600'
        return web.Response(body=data, content_type=ctype, headers=headers)

    async def options_handler(self, request):
        return web.Response(status=204, headers={
            'Access-Control-Allow-Origin': '*',
            'Access-Control-Allow-Methods': 'GET, OPTIONS',
            'Access-Control-Allow-Headers': 'Range, Content-Type',
        })


def create_app(server):
    app = web.Application(client_max_size=1024 * 1024)

    async def on_startup(app):
        server._loop = asyncio.get_running_loop()
        server._poll_task = asyncio.create_task(server._poll_loop())

    async def on_cleanup(app):
        if server._poll_task is not None:
            server._poll_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await server._poll_task
            server._poll_task = None
        for task in list(server._track_tasks):
            task.cancel()
        with suppress(Exception):
            server.fft.close()
        for ws in list(server._clients):
            with suppress(Exception):
                await ws.close()

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    app.router.add_get('/health', server.health)
    app.router.add_get('/lyrics', server.lyrics_handler)
    app.router.add_get('/mv/resolve', server.mv_resolve_handler)
    app.router.add_get('/mv/stream', server.mv_stream_handler)
    app.router.add_get('/art', server.art_handler)
    app.router.add_get('/ws', server.ws_handler)
    app.router.add_route('OPTIONS', '/{tail:.*}', server.options_handler)
    return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default=DEFAULT_HOST)
    ap.add_argument('--port', type=int, default=DEFAULT_PORT)
    ap.add_argument('--poll', type=float, default=1.0)
    ap.add_argument('--source', default=None,
                    help='PipeWire monitor source (e.g. alsa_output...monitor)')
    args = ap.parse_args()
    srv = BridgeServer(host=args.host, port=args.port, poll_interval=args.poll)
    if args.source:
        srv.fft._source = args.source
    app = create_app(srv)
    print(f'[bridge] ready http://{args.host}:{args.port}/ ws://{args.host}:{args.port}/ws',
          flush=True)
    web.run_app(app, host=args.host, port=args.port, print=None)


if __name__ == '__main__':
    main()
