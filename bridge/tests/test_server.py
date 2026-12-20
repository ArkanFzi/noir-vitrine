import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from bridge.server import BridgeServer, create_app, lyrics_status_label  # noqa: E402


class FakeMpris:
    def __init__(self, state=None):
        self.state = state
        self.polls = 0
        self.commands = []

    def poll(self):
        self.polls += 1
        return self.state

    def send_command(self, action, position_ms=None, volume=None):
        self.commands.append((action, position_ms, volume))
        if action == 'boom':
            raise RuntimeError('player error')
        return True


class FakeLyrics:
    def __init__(self):
        self.calls = []

    def lookup(self, artist, title, album='', duration_ms=0):
        self.calls.append((artist, title, album, duration_ms))
        return {
            'status': 'ok', 'source': 'lrclib', 'synced': True,
            'lines': [{'timeMs': 0, 'text': 'Hello'}],
        }


class FakeMv:
    def __init__(self):
        self.calls = []

    def resolve(self, artist, title, duration_ms=0):
        self.calls.append((artist, title, duration_ms))
        return {
            'available': True, 'videoId': 'vid123',
            'url': '/mv/stream?id=vid123', 'introOffsetSec': 4.5, 'title': 'MV',
        }

    def resolve_stream_url(self, video_id, direct_url=None):
        self.last_stream = (video_id, direct_url)
        if not hasattr(self, 'stream_calls'):
            self.stream_calls = []
        self.stream_calls.append((video_id, direct_url))
        return None

    def invalidate_stream_url(self, video_id, direct_url=None):
        if not hasattr(self, 'invalidate_calls'):
            self.invalidate_calls = []
        self.invalidate_calls.append((video_id, direct_url))


class FakeFft:
    def __init__(self):
        self.active = False
        self.context = {'room': 'room1', 'paused': False}
        self.calls = []
        self.closed = False

    def set_context(self, room, paused):
        self.calls.append((room, paused))
        self.context = {'room': room, 'paused': paused}
        self.active = room in ('room2', 'to_room2') and not paused
        return self.active

    def close(self):
        self.closed = True


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.mpris = FakeMpris()
        self.lyrics = FakeLyrics()
        self.mv = FakeMv()
        self.fft = FakeFft()
        self.bridge = BridgeServer(
            mpris=self.mpris, lyrics=self.lyrics, mv=self.mv, fft=self.fft,
            poll_interval=3600)
        self.app = create_app(self.bridge)
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_health_and_cors(self):
        resp = await self.client.get('/health')
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.headers['Access-Control-Allow-Origin'], '*')
        data = await resp.json()
        self.assertTrue(data['ok'])
        self.assertFalse(data['fftActive'])
        self.assertEqual(data['clients'], 0)

    async def test_lyrics_and_mv_routes(self):
        resp = await self.client.get('/lyrics', params={
            'artist': 'Artist', 'title': 'Song', 'album': 'Album', 'durationMs': '200000'})
        data = await resp.json()
        self.assertEqual(data['status'], 'ok')
        self.assertEqual(data['lines'][0]['text'], 'Hello')
        self.assertEqual(self.lyrics.calls[-1], ('Artist', 'Song', 'Album', 200000))

        resp = await self.client.get('/mv/resolve', params={
            'artist': 'Artist', 'title': 'Song', 'durationMs': '200000'})
        data = await resp.json()
        self.assertTrue(data['available'])
        self.assertEqual(data['introOffsetSec'], 4.5)

        # Invalid stream id fails closed (no upstream URL).
        resp = await self.client.get('/mv/stream', params={'id': 'vid123'})
        self.assertEqual(resp.status, 404)

        # iTunes preview streaming forwards the direct URL to the resolver.
        resp = await self.client.get('/mv/stream', params={
            'src': 'itunes', 'url': 'https://video-ssl.itunes.apple.com/v.m4v'})
        self.assertEqual(resp.status, 404)
        self.assertEqual(self.mv.last_stream,
                         ('', 'https://video-ssl.itunes.apple.com/v.m4v'))

    async def test_mv_stream_retries_after_stale_cached_url(self):
        import urllib.error
        import bridge.server as server_mod

        class FakeResp:
            status = 206
            headers = {'Content-Type': 'video/mp4'}

            def __init__(self):
                self.chunks = [b'ab', b'']

            def read(self, _n):
                return self.chunks.pop(0) if self.chunks else b''

            def close(self):
                pass

        urls = ['https://rr1---sn.googlevideo.com/old',
                'https://rr1---sn.googlevideo.com/new']
        counts = {'resolve': 0, 'urlopen': 0, 'invalidate': 0}

        def resolve(video_id, direct_url=None):
            counts['resolve'] += 1
            return urls[min(counts['resolve'] - 1, len(urls) - 1)]

        def invalidate(video_id, direct_url=None):
            counts['invalidate'] += 1

        def urlopen(req, timeout=20):
            counts['urlopen'] += 1
            if counts['urlopen'] == 1:
                raise urllib.error.HTTPError(req.full_url, 403, 'Forbidden', {}, None)
            return FakeResp()

        orig_urlopen = server_mod.urllib.request.urlopen
        orig_resolve = self.mv.resolve_stream_url
        orig_invalidate = self.mv.invalidate_stream_url
        self.mv.resolve_stream_url = resolve
        self.mv.invalidate_stream_url = invalidate
        server_mod.urllib.request.urlopen = urlopen
        try:
            resp = await self.client.get(
                '/mv/stream', params={'id': 'vid123'},
                headers={'Range': 'bytes=0-1'})
            self.assertEqual(resp.status, 206)
            self.assertEqual(await resp.read(), b'ab')
        finally:
            server_mod.urllib.request.urlopen = orig_urlopen
            self.mv.resolve_stream_url = orig_resolve
            self.mv.invalidate_stream_url = orig_invalidate
        self.assertEqual(counts, {'resolve': 2, 'urlopen': 2, 'invalidate': 1})

    async def test_poll_once_prefetches_mv_stream_url(self):
        self.mpris.state = {
            'player': 'org.mpris.MediaPlayer2.spotify', 'playing': True,
            'title': 'Song', 'artist': 'Artist', 'album': 'Album',
            'artUrl': 'file:///a.png', 'trackId': '/track/1',
            'lengthMs': 200000, 'posMs': 1234, 'rate': 1.0, 'volume': 0.5,
        }
        await self.bridge.poll_once()
        for _ in range(50):
            if any(call[0] == 'vid123' for call in getattr(self.mv, 'stream_calls', [])):
                break
            await asyncio.sleep(0.01)
        self.assertIn(('vid123', None), getattr(self.mv, 'stream_calls', []))

    async def test_websocket_context_controls_fft_and_broadcast(self):
        ws = await self.client.ws_connect('/ws')
        await ws.send_json({'type': 'context', 'room': 'room2', 'paused': False})
        ack = await ws.receive_json(timeout=2)
        self.assertEqual(ack['type'], 'context-ack')
        self.assertTrue(ack['fftActive'])
        self.assertEqual(self.fft.calls[-1], ('room2', False))

        await ws.send_json({'type': 'context', 'room': 'room2', 'paused': True})
        ack = await ws.receive_json(timeout=2)
        self.assertFalse(ack['fftActive'])

        await self.bridge.broadcast({'type': 'fft', 'bands': [0.25, 0.5]})
        msg = await ws.receive_json(timeout=2)
        self.assertEqual(msg, {'type': 'fft', 'bands': [0.25, 0.5]})
        await ws.close()

    async def test_websocket_command_rpc(self):
        ws = await self.client.ws_connect('/ws')
        await ws.send_json({'type': 'command', 'action': 'play_pause'})
        ack = await ws.receive_json(timeout=2)
        self.assertEqual(ack, {'type': 'command-ack', 'action': 'play_pause', 'ok': True})
        await ws.send_json({'type': 'command', 'action': 'seek', 'positionMs': 5000})
        ack = await ws.receive_json(timeout=2)
        self.assertTrue(ack['ok'])
        self.assertEqual(self.mpris.commands[-1], ('seek', 5000, None))
        await ws.send_json({'type': 'command', 'action': 'set_volume', 'volume': 0.4})
        ack = await ws.receive_json(timeout=2)
        self.assertTrue(ack['ok'])
        self.assertEqual(self.mpris.commands[-1], ('set_volume', None, 0.4))
        await ws.send_json({'type': 'command', 'action': 'boom'})
        ack = await ws.receive_json(timeout=2)
        self.assertFalse(ack['ok'])
        self.assertIn('player error', ack['error'])
        await ws.close()

    async def test_art_route_rejects_bad_url_and_serves_image(self):
        resp = await self.client.get('/art', params={'url': 'ftp://example.com/x.png'})
        self.assertEqual(resp.status, 400)
        self.assertEqual(resp.headers['Access-Control-Allow-Origin'], '*')

        import bridge.server as server_mod
        orig = server_mod.load_art_bytes
        server_mod.load_art_bytes = lambda url: (b'\x89PNG', 'image/png')
        try:
            resp = await self.client.get('/art', params={'url': 'file:///home/u/a.png'})
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers['Content-Type'], 'image/png')
            self.assertEqual(resp.headers['Access-Control-Allow-Origin'], '*')
            self.assertEqual(await resp.read(), b'\x89PNG')
        finally:
            server_mod.load_art_bytes = orig

    async def test_poll_once_broadcasts_playback_lyrics_and_mv(self):
        self.mpris.state = {
            'player': 'org.mpris.MediaPlayer2.spotify', 'playing': True,
            'title': 'Song', 'artist': 'Artist', 'album': 'Album',
            'artUrl': 'file:///a.png', 'trackId': '/track/1',
            'lengthMs': 200000, 'posMs': 1234, 'rate': 1.0, 'volume': 0.5,
        }
        ws = await self.client.ws_connect('/ws')
        await self.bridge.poll_once()
        msgs = []
        for _ in range(3):
            msgs.append(await ws.receive_json(timeout=3))
        types = {m['type'] for m in msgs}
        self.assertEqual(types, {'playback', 'lyrics', 'mv'})
        play = next(m for m in msgs if m['type'] == 'playback')
        self.assertEqual(play['title'], 'Song')
        self.assertTrue(play['playing'])
        lyr = next(m for m in msgs if m['type'] == 'lyrics')
        self.assertEqual(lyr['status'], 'SYNCED')
        self.assertEqual(len(lyr['lines']), 1)
        mv = next(m for m in msgs if m['type'] == 'mv')
        self.assertEqual(mv['introOffsetSec'], 4.5)
        await ws.close()

    async def test_ws_replays_cached_lyrics_and_mv_on_late_connect(self):
        self.mpris.state = {
            'player': 'org.mpris.MediaPlayer2.spotify', 'playing': True,
            'title': 'Song', 'artist': 'Artist', 'album': 'Album',
            'artUrl': 'file:///a.png', 'trackId': '/track/9',
            'lengthMs': 200000, 'posMs': 1000, 'rate': 1.0, 'volume': 0.5,
        }
        await self.bridge.poll_once()  # bridge refreshes track with no clients
        ws = await self.client.ws_connect('/ws')
        got = {}
        for _ in range(4):
            msg = await ws.receive_json(timeout=3)
            if msg.get('type') in ('lyrics', 'mv') and msg['type'] not in got:
                got[msg['type']] = msg
            if 'lyrics' in got and 'mv' in got:
                break
        self.assertIn('lyrics', got)
        self.assertIn('mv', got)
        self.assertEqual(got['lyrics']['status'], 'SYNCED')
        self.assertEqual(got['mv']['source'], 'none')
        await ws.close()

    async def test_poll_once_broadcasts_stopped_when_no_player(self):
        self.mpris.state = None
        ws = await self.client.ws_connect('/ws')
        await self.bridge.poll_once()
        msg = await ws.receive_json(timeout=2)
        self.assertEqual(msg['type'], 'playback')
        self.assertFalse(msg['playing'])
        await ws.close()


class StatusLabelTests(unittest.TestCase):
    def test_status_labels(self):
        self.assertEqual(lyrics_status_label('ok'), 'SYNCED')
        self.assertEqual(lyrics_status_label('instrumental'), 'INSTRUMENTAL')
        self.assertEqual(lyrics_status_label('duration_mismatch'), 'DURATION_MISMATCH')
        self.assertEqual(lyrics_status_label('weird'), 'NOT_FOUND')


if __name__ == '__main__':
    unittest.main()
