import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from bridge.lyrics_service import (  # noqa: E402
    LyricsService, parse_lrc, LRCLIB_GET_URL, LRCLIB_SEARCH_URL,
)


class ParseLrcTests(unittest.TestCase):
    def test_parses_timestamps_and_multiple_stamps(self):
        lines = parse_lrc(
            '[ar:Artist]\n[00:01.00]Hello\n[00:05.50][00:10.250]Chorus\n\n'
            '[00:03]No frac\n[01:02.5]Short frac\n')
        self.assertEqual([ln['timeMs'] for ln in lines], [1000, 3000, 5500, 10250, 62500])
        self.assertEqual(lines[2]['text'], 'Chorus')
        self.assertEqual(lines[0]['text'], 'Hello')

    def test_empty_or_invalid_returns_empty(self):
        self.assertEqual(parse_lrc(''), [])
        self.assertEqual(parse_lrc(None), [])
        self.assertEqual(parse_lrc('[ar:only metadata]\nplain text'), [])


class LyricsServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.json', delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)
        self.cache_path = self.tmp.name
        self.calls = []

    def tearDown(self):
        if os.path.exists(self.cache_path):
            os.unlink(self.cache_path)

    def _service(self, handler):
        def fetch(url):
            self.calls.append(url)
            return handler(url)
        return LyricsService(cache_path=self.cache_path, fetch_json=fetch)

    def test_lookup_parses_synced_lyrics_and_caches(self):
        entry = {
            'trackName': 'Monza',
            'duration': 200.0,
            'syncedLyrics': '[00:01.00]Hello\n[00:05.50]World',
        }
        svc = self._service(lambda url: entry)
        res = svc.lookup('Artist', 'Monza', 'Album', 200_000)
        self.assertEqual(res['status'], 'ok')
        self.assertTrue(res['synced'])
        self.assertEqual(len(res['lines']), 2)
        self.assertEqual(res['source'], 'lrclib')
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.calls[0].startswith(LRCLIB_GET_URL))
        self.assertIn('artist_name=Artist', self.calls[0])

        res2 = svc.lookup('Artist', 'Monza', 'Album', 200_000)
        self.assertEqual(res2['source'], 'cache')
        self.assertEqual(len(self.calls), 1)

    def test_duration_mismatch_is_rejected(self):
        entry = {
            'trackName': 'Monza',
            'duration': 100.0,
            'syncedLyrics': '[00:01.00]Wrong version',
        }
        svc = self._service(lambda url: entry)
        res = svc.lookup('Artist', 'Monza', '', 200_000)
        self.assertEqual(res['status'], 'duration_mismatch')
        self.assertEqual(res['lines'], [])

    def test_search_fallback_picks_matching_duration(self):
        def handler(url):
            if url.startswith(LRCLIB_GET_URL):
                return None  # 404 from /api/get
            if url.startswith(LRCLIB_SEARCH_URL):
                return [
                    {'duration': 300.0, 'syncedLyrics': '[00:01.00]Too long'},
                    {'duration': 201.0, 'syncedLyrics': '[00:02.00]Right one'},
                ]
            return None

        svc = self._service(handler)
        res = svc.lookup('Artist', 'Monza', '', 200_000)
        self.assertEqual(res['status'], 'ok')
        self.assertEqual(res['lines'][0]['text'], 'Right one')
        self.assertEqual(len(self.calls), 2)

    def test_instrumental_and_not_found(self):
        svc = self._service(lambda url: {'duration': 180.0, 'instrumental': True})
        res = svc.lookup('Artist', 'Interlude', '', 180_000)
        self.assertEqual(res['status'], 'instrumental')
        self.assertEqual(res['lines'], [])

        self.calls.clear()
        os.unlink(self.cache_path) if os.path.exists(self.cache_path) else None
        svc2 = LyricsService(cache_path=self.cache_path, fetch_json=lambda url: None)
        res2 = svc2.lookup('Artist', 'Unknown', '', 0)
        self.assertEqual(res2['status'], 'not_found')

    def test_missing_artist_or_title_short_circuits(self):
        svc = self._service(lambda url: None)
        res = svc.lookup('', 'Title', '', 0)
        self.assertEqual(res['status'], 'not_found')
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
