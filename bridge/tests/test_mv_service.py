import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from bridge.mv_service import (  # noqa: E402
    MvService, compute_intro_offset_sec, parse_duration_sec, select_best_candidate,
    is_allowed_stream_url, build_upstream_headers, build_response_headers,
)


class IntroOffsetTests(unittest.TestCase):
    def test_contiguous_intro_segments_sum(self):
        segs = [
            {'startTime': 0.0, 'endTime': 15.0},
            {'startTime': 15.2, 'endTime': 25.0},
            {'startTime': 100.0, 'endTime': 120.0},
        ]
        self.assertEqual(compute_intro_offset_sec(segs), 25.0)

    def test_later_segment_does_not_count_as_intro(self):
        segs = [{'startTime': 45.0, 'endTime': 60.0}]
        self.assertEqual(compute_intro_offset_sec(segs), 0.0)

    def test_empty_and_invalid_segments(self):
        self.assertEqual(compute_intro_offset_sec([]), 0.0)
        self.assertEqual(compute_intro_offset_sec(None), 0.0)
        self.assertEqual(compute_intro_offset_sec([
            {'startTime': 'bad', 'endTime': 3},
            {'startTime': 5, 'endTime': 5},
        ]), 0.0)


class CandidateTests(unittest.TestCase):
    def test_prefers_official_video_with_matching_duration(self):
        cands = [
            {'id': 'lyric', 'title': 'Song (Lyric Video)', 'duration': 209},
            {'id': 'official', 'title': 'Song (Official Music Video)', 'duration': 213},
            {'id': 'other', 'title': 'Unrelated', 'duration': 60},
        ]
        best = select_best_candidate(cands, 210)
        self.assertEqual(best['videoId'], 'official')
        self.assertEqual(best['durationSec'], 213.0)

    def test_returns_none_for_empty_candidates(self):
        self.assertIsNone(select_best_candidate([], 210))

    def test_excludes_lyric_video_even_when_duration_closer(self):
        cands = [
            {'videoId': 'lyric', 'title': 'Song (Lyric Video)', 'duration_seconds': 210,
             'videoType': 'MUSIC_VIDEO_TYPE_UGC'},
            {'videoId': 'omv', 'title': 'Song', 'duration_seconds': 238,
             'videoType': 'MUSIC_VIDEO_TYPE_OMV'},
        ]
        best = select_best_candidate(cands, 210, artist='Artist', title_query='Song')
        self.assertEqual(best['videoId'], 'omv')

    def test_penalizes_karaoke_audio_sped_up_slowed_and_prefers_official_channel(self):
        for bad in ('Song (Karaoke)', 'Song (Official Audio)', 'Song (Sped Up)',
                    'Song (Slowed + Reverb)', 'Song (Lirik)'):
            cands = [
                {'videoId': 'bad', 'title': bad, 'duration_seconds': 210,
                 'videoType': 'MUSIC_VIDEO_TYPE_UGC'},
                {'videoId': 'good', 'title': 'Song', 'channel': 'ArtistVEVO',
                 'duration_seconds': 214, 'videoType': 'MUSIC_VIDEO_TYPE_UGC'},
            ]
            best = select_best_candidate(cands, 210, artist='Artist', title_query='Song')
            self.assertEqual(best['videoId'], 'good', bad)

    def test_official_channel_beats_plain_official_title(self):
        cands = [
            {'videoId': 'rand', 'title': 'Song Official Music Video', 'channel': 'Fan Uploads',
             'duration_seconds': 210, 'videoType': 'MUSIC_VIDEO_TYPE_UGC'},
            {'videoId': 'vevo', 'title': 'Song', 'channel': 'ArtistVEVO',
             'duration_seconds': 210, 'videoType': 'MUSIC_VIDEO_TYPE_UGC'},
        ]
        best = select_best_candidate(cands, 210, artist='Artist', title_query='Song')
        self.assertEqual(best['videoId'], 'vevo')

    def test_lyric_video_still_used_when_no_official_candidate_exists(self):
        cands = [
            {'videoId': 'lyric', 'title': 'Song (Lyric Video)', 'duration_seconds': 210,
             'videoType': 'MUSIC_VIDEO_TYPE_UGC'},
        ]
        best = select_best_candidate(cands, 210, artist='Artist', title_query='Song')
        self.assertIsNotNone(best)
        self.assertEqual(best['videoId'], 'lyric')

    def test_prefers_omv_even_with_longer_mv_duration(self):
        cands = [
            {'videoId': 'piano', 'title': 'Song (Peaceful Piano)', 'duration_seconds': 211,
             'videoType': 'MUSIC_VIDEO_TYPE_UGC'},
            {'videoId': 'choreo', 'title': 'Song Original Choreography', 'duration_seconds': 212,
             'videoType': 'MUSIC_VIDEO_TYPE_UGC'},
            {'videoId': 'omv', 'title': 'Song', 'duration_seconds': 328,
             'videoType': 'MUSIC_VIDEO_TYPE_OMV', 'artists': [{'name': 'Artist'}]},
        ]
        best = select_best_candidate(cands, 210, artist='Artist', title_query='Song')
        self.assertEqual(best['videoId'], 'omv')


class StreamUrlTests(unittest.TestCase):
    def test_allowlist_blocks_unrelated_hosts(self):
        self.assertTrue(is_allowed_stream_url('https://rr1---sn.googlevideo.com/videoplayback?id=1'))
        self.assertTrue(is_allowed_stream_url('https://www.youtube.com/watch?v=x'))
        self.assertFalse(is_allowed_stream_url('http://127.0.0.1:44044/health'))
        self.assertFalse(is_allowed_stream_url('https://evil.example.com/video'))
        self.assertFalse(is_allowed_stream_url('file:///etc/passwd'))
        self.assertFalse(is_allowed_stream_url(None))

    def test_upstream_and_response_headers(self):
        up = build_upstream_headers('bytes=0-1023')
        self.assertEqual(up['Range'], 'bytes=0-1023')
        self.assertIn('User-Agent', up)
        out = build_response_headers({
            'Content-Type': 'video/mp4',
            'Content-Range': 'bytes 0-1023/4096',
            'Content-Length': '1024',
            'Set-Cookie': 'secret=1',
        })
        self.assertEqual(out['Access-Control-Allow-Origin'], '*')
        self.assertEqual(out['Content-Range'], 'bytes 0-1023/4096')
        self.assertEqual(out['Accept-Ranges'], 'bytes')
        self.assertNotIn('Set-Cookie', out)


class MvServiceTests(unittest.TestCase):
    def test_resolve_uses_ytdlp_and_sponsorblock_offset(self):
        yt_payload = {
            'entries': [
                {'id': 'lyric', 'title': 'Song Lyric Video', 'duration': 209},
                {'id': 'official', 'title': 'Song Official Music Video', 'duration': 213},
            ]
        }
        calls = []

        def runner(args, timeout=20):
            calls.append(args)
            return 0, json.dumps(yt_payload), ''

        segs = [{'category': 'music_offtopic', 'startTime': 0, 'endTime': 12.5}]
        fetched = []

        def fetch(url):
            fetched.append(url)
            return {'segments': segs}

        svc = MvService(runner=runner, fetch_json=fetch, clock=lambda: 100.0,
                        ytmusic_search=lambda q, l: [])
        res = svc.resolve('Artist', 'Song', 210_000)
        self.assertTrue(res['available'])
        self.assertEqual(res['source'], 'youtube')
        self.assertEqual(res['kind'], 'mv')
        self.assertEqual(res['videoId'], 'official')
        self.assertEqual(res['introOffsetSec'], 12.5)
        self.assertIn('/mv/stream?id=official', res['url'])
        self.assertEqual(len(calls), 1)
        self.assertIn('ytsearch5:', calls[0][-1])
        self.assertIn('videoID=official', fetched[0])

        res2 = svc.resolve('Artist', 'Song', 210_000)
        self.assertEqual(res2, res)
        self.assertEqual(len(calls), 1)  # cached

    def test_resolve_prefers_ytmusic_omv_without_ytdlp_search(self):
        calls = []

        def runner(args, timeout=20):
            calls.append(args)
            return 1, '', 'should not be called'

        def ytmusic(query, limit):
            return [
                {'videoId': 'lyr1', 'title': 'Song (Lyric Video)', 'duration_seconds': 210,
                 'videoType': 'MUSIC_VIDEO_TYPE_UGC'},
                {'videoId': 'omv1', 'title': 'Song (Official Music Video)',
                 'duration_seconds': 212, 'videoType': 'MUSIC_VIDEO_TYPE_OMV'},
            ]

        svc = MvService(runner=runner, fetch_json=lambda url: {'segments': []},
                        ytmusic_search=ytmusic, clock=lambda: 5.0)
        res = svc.resolve('Artist', 'Song', 210_000)
        self.assertTrue(res['available'])
        self.assertEqual(res['source'], 'youtube')
        self.assertEqual(res['videoId'], 'omv1')
        self.assertEqual(calls, [])

    def test_itunes_preview_fallback_when_youtube_unavailable(self):
        calls = []

        def fetch(url):
            calls.append(url)
            if 'itunes.apple.com' in url:
                return {'resultCount': 1, 'results': [{
                    'trackName': 'Song', 'artistName': 'Artist',
                    'previewUrl': 'https://video-ssl.itunes.apple.com/itunes-assets/Video/v.m4v',
                }]}
            return None

        svc = MvService(runner=lambda args, timeout=20: (1, '', 'boom'),
                        fetch_json=fetch, ytmusic_search=lambda q, l: [],
                        clock=lambda: 7.0)
        res = svc.resolve('Artist', 'Song', 200_000)
        self.assertTrue(res['available'])
        self.assertEqual(res['source'], 'itunes_preview')
        self.assertEqual(res['kind'], 'preview')
        self.assertIsNone(res['videoId'])
        self.assertIn('/mv/stream?src=itunes&url=', res['url'])
        self.assertTrue(any('entity=musicVideo' in u for u in calls))

    def test_resolve_unavailable_when_all_tiers_fail(self):
        svc = MvService(runner=lambda args, timeout=20: (1, '', 'boom'),
                        fetch_json=lambda url: None,
                        ytmusic_search=lambda q, l: [])
        res = svc.resolve('Artist', 'Song', 200_000)
        self.assertFalse(res['available'])
        self.assertEqual(res['source'], 'none')
        self.assertEqual(res['kind'], 'none')
        self.assertEqual(res['introOffsetSec'], 0.0)

    def test_resolve_stream_url_skips_disallowed_hosts(self):
        out = 'https://evil.com/x\nhttps://rr2---sn.googlevideo.com/videoplayback?x=1\n'
        seen = []

        def runner(args, timeout=20):
            seen.append(args)
            return 0, out, ''

        svc = MvService(runner=runner)
        self.assertEqual(
            svc.resolve_stream_url('abcdefghijk'),
            'https://rr2---sn.googlevideo.com/videoplayback?x=1')
        self.assertIsNone(svc.resolve_stream_url('../../etc/passwd'))
        self.assertIn('vcodec^=avc1', ' '.join(seen[0]))
        self.assertIn('--js-runtimes', seen[0])

    def test_resolve_stream_url_caches_expires_and_invalidates(self):
        calls = []
        clock = [100.0]

        def runner(args, timeout=20):
            calls.append(args)
            return 0, f'https://rr1---sn.googlevideo.com/videoplayback?n={len(calls)}\n', ''

        svc = MvService(runner=runner, clock=lambda: clock[0], stream_cache_ttl_sec=60)
        first = svc.resolve_stream_url('abcdefghijk')
        second = svc.resolve_stream_url('abcdefghijk')
        self.assertEqual(first, second)
        self.assertEqual(len(calls), 1)
        clock[0] += 61
        third = svc.resolve_stream_url('abcdefghijk')
        self.assertNotEqual(first, third)
        self.assertEqual(len(calls), 2)
        svc.invalidate_stream_url('abcdefghijk')
        fourth = svc.resolve_stream_url('abcdefghijk')
        self.assertNotEqual(third, fourth)
        self.assertEqual(len(calls), 3)

    def test_resolve_stream_url_single_flight_concurrent_requests(self):
        import threading
        started = threading.Event()
        release = threading.Event()
        calls = []

        def runner(args, timeout=20):
            calls.append(args)
            started.set()
            release.wait(2)
            return 0, 'https://rr1---sn.googlevideo.com/videoplayback?x=1\n', ''

        svc = MvService(runner=runner)
        results = []

        def worker():
            results.append(svc.resolve_stream_url('abcdefghijk'))

        threads = [threading.Thread(target=worker) for _ in range(3)]
        threads[0].start()
        self.assertTrue(started.wait(2))
        for thread in threads[1:]:
            thread.start()
        release.set()
        for thread in threads:
            thread.join(2)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(results), 3)
        self.assertTrue(all(r == results[0] for r in results))

    def test_resolve_stream_url_direct_itunes_and_allowlist(self):
        svc = MvService(runner=lambda args, timeout=20: (1, '', 'no'))
        good = 'https://video-ssl.itunes.apple.com/itunes-assets/Video/v.m4v'
        self.assertEqual(svc.resolve_stream_url('', good), good)
        self.assertIsNone(svc.resolve_stream_url('', 'https://evil.example/x.m4v'))
        self.assertTrue(is_allowed_stream_url('https://a1.mzstatic.com/x.m4v'))


class DurationAndHostTests(unittest.TestCase):
    def test_parse_duration_sec(self):
        self.assertEqual(parse_duration_sec('4:12'), 252.0)
        self.assertEqual(parse_duration_sec(210), 210.0)
        self.assertEqual(parse_duration_sec('1:02:03'), 3723.0)
        self.assertEqual(parse_duration_sec(None), 0.0)

    def test_itunes_hosts_allowed(self):
        self.assertTrue(is_allowed_stream_url(
            'https://video-ssl.itunes.apple.com/itunes-assets/Video116/v.m4v'))
        self.assertTrue(is_allowed_stream_url('https://p.mzstatic.com/x.m4v'))


if __name__ == '__main__':
    unittest.main()
