"""Music video resolution (ytmusicapi -> yt-dlp -> iTunes preview), SponsorBlock
intro offset, and Range proxy helpers for the local bridge."""
import glob
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse

SPONSORBLOCK_URL = 'https://sponsor.ajay.app/api/skipSegments'
ITUNES_SEARCH_URL = 'https://itunes.apple.com/search'
ALLOWED_STREAM_HOSTS = (
    'googlevideo.com', 'youtube.com', 'youtu.be', 'ytimg.com', 'googleusercontent.com',
    'video-ssl.itunes.apple.com', 'mzstatic.com')
DEFAULT_UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/126.0 Safari/537.36')
# TV di render hanya ~680 px lebar; 720p cukup dan menghemat decode/CPU
# dibanding 1080p (terutama saat GPU memakai jalur non-VAAPI).
H264_FORMAT = ('bestvideo[vcodec^=avc1][height<=720]/'
               'bestvideo[vcodec^=avc1][height<=1080]/'
               'bestvideo[ext=mp4][height<=720]/'
               'best[height<=720][ext=mp4]/best')
COOKIE_PATH = os.path.expanduser('~/.local/share/noir-vitrine/youtube-cookies.txt')
# Titles that are never the official music video (lyrics/audio/karaoke/etc).
# These are excluded whenever any official MV candidate exists.
HARD_NEGATIVE_WORDS = (
    'lyric', 'lirik', 'karaoke', 'audio', 'sped up', 'speed up', 'slowed',
    'reverb', 'nightcore', '8d', 'instrumental', 'cover', 'parody', 'mashup',
)
# Other non-MV uploads that should lose to an official MV but remain usable
# when nothing official is available.
SOFT_NEGATIVE_WORDS = (
    'remix', 'live', 'choreography', 'dance', 'piano', 'guitar', 'acoustic',
    'orchestra', 'hardstyle', 'lofi', 'lo-fi', 'extended', 'teaser',
    'behind the scenes', 'tutorial', 'chord', 'reaction', 'tiktok', 'shorts',
    'rehearsal', 'session',
)
NEGATIVE_TITLE_WORDS = HARD_NEGATIVE_WORDS + SOFT_NEGATIVE_WORDS
STOP_TITLE_WORDS = {'the', 'and', 'in', 'of', 'a', 'an', 'to', 'for', 'on', 'at', 'by', 'with'}


def is_allowed_stream_url(url):
    """Only proxy known YouTube/Google and iTunes video CDN hosts (prevents SSRF)."""
    if not isinstance(url, str):
        return False
    try:
        p = urllib.parse.urlparse(url)
    except ValueError:
        return False
    if p.scheme not in ('http', 'https') or not p.hostname:
        return False
    host = p.hostname.lower()
    return any(host == h or host.endswith('.' + h) for h in ALLOWED_STREAM_HOSTS)


def compute_intro_offset_sec(segments, max_gap_sec=0.75):
    """Sum contiguous music_offtopic segments at the start of the video.

    A segment that starts after a gap (e.g. non-music mid-track) does not
    contribute to the intro offset.
    """
    spans = []
    for seg in segments or []:
        try:
            start = float(seg.get('startTime'))
            end = float(seg.get('endTime'))
        except (AttributeError, TypeError, ValueError):
            continue
        if end > start >= 0:
            spans.append((start, end))
    spans.sort()
    offset = 0.0
    for start, end in spans:
        if start <= offset + max_gap_sec:
            offset = max(offset, end)
        else:
            break
    return round(offset, 3)


def parse_duration_sec(value):
    """Parse numeric seconds or 'm:ss' / 'h:mm:ss' strings to float seconds."""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else 0.0
    text = str(value).strip()
    if not text:
        return 0.0
    try:
        return float(text)
    except ValueError:
        pass
    parts = text.split(':')
    try:
        total = 0.0
        for part in parts:
            total = total * 60.0 + float(part)
        return total if total > 0 else 0.0
    except ValueError:
        return 0.0


def _candidate_video_id(cand):
    vid = cand.get('id') or cand.get('videoId')
    return str(vid) if vid else ''


def _title_tokens(text):
    return {w for w in re.findall(r"[a-z0-9']+", str(text or '').lower())
            if len(w) >= 2 and w not in STOP_TITLE_WORDS}


def _has_phrase(text, phrase):
    pat = r'(?<![a-z0-9])' + re.escape(phrase) + r'(?![a-z0-9])'
    return re.search(pat, text) is not None


def _candidate_channel(cand):
    channel = cand.get('channel') or cand.get('uploader') or cand.get('author') or ''
    if not channel:
        artists = cand.get('artists')
        if isinstance(artists, list) and artists:
            first = artists[0]
            channel = first.get('name', '') if isinstance(first, dict) else str(first)
        elif isinstance(artists, str):
            channel = artists
    return str(channel or '')


def _candidate_meta(cand):
    vid = _candidate_video_id(cand)
    title = str(cand.get('title') or '')
    title_l = title.lower()
    channel = _candidate_channel(cand)
    channel_l = channel.lower()
    vtype = str(cand.get('videoType') or cand.get('video_type') or '').lower()
    dur = 0.0
    for key in ('duration', 'duration_seconds'):
        if cand.get(key) is not None:
            dur = parse_duration_sec(cand.get(key))
            if dur:
                break
    hard_neg = any(_has_phrase(title_l, w) for w in HARD_NEGATIVE_WORDS)
    soft_neg = any(_has_phrase(title_l, w) for w in SOFT_NEGATIVE_WORDS)
    is_omv = ('omv' in vtype) or ('official_music_video' in vtype)
    official_title = bool(re.search(
        r'\bofficial\s+(music\s+)?video\b|\bofficial\s+mv\b', title_l))
    official_channel = ('vevo' in channel_l) or _has_phrase(channel_l, 'official')
    official = (not hard_neg) and (is_omv or official_title or official_channel)
    return {
        'raw': cand, 'videoId': vid, 'title': title, 'title_l': title_l,
        'channel': channel, 'durationSec': dur, 'is_omv': is_omv,
        'hard_negative': hard_neg, 'soft_negative': soft_neg,
        'official_title': official_title, 'official_channel': official_channel,
        'official_mv': official,
    }


def select_best_candidate(candidates, target_duration_sec=0, artist='', title_query=''):
    """Pick the best search result (official MV strongly preferred).

    Accepts both ytmusicapi entries (videoId/duration_seconds/videoType) and
    yt-dlp flat-playlist entries (id/duration). Official music videos
    (OMV, "Official Music Video"/"Official MV" titles, VEVO/Official
    channels) get a large bonus and a discounted duration difference because
    they often carry longer intros/outros. Lyric/karaoke/audio/sped-up/slowed
    titles are excluded whenever an official MV exists, and receive a heavy
    penalty otherwise.
    """
    metas = []
    for cand in candidates or []:
        if not isinstance(cand, dict):
            continue
        meta = _candidate_meta(cand)
        if meta['videoId']:
            metas.append(meta)
    if not metas:
        return None
    official_pool = [m for m in metas if m['official_mv']]
    pool = official_pool if official_pool else metas

    target_tokens = _title_tokens(title_query)
    artist_tokens = _title_tokens(artist)
    best = None
    best_score = None
    for m in pool:
        title_l = m['title_l']
        channel_l = m['channel'].lower()
        diff = 0.0
        if target_duration_sec and m['durationSec']:
            diff = abs(m['durationSec'] - target_duration_sec)
        if m['official_mv']:
            diff *= 0.35
        bonus = 0.0
        if m['is_omv']:
            bonus -= 45.0
        if m['official_title']:
            bonus -= 30.0
        if m['official_channel']:
            bonus -= 40.0
        if m['hard_negative']:
            bonus += 120.0
        if m['soft_negative']:
            bonus += 30.0
        if target_tokens:
            cand_tokens = _title_tokens(title_l)
            if cand_tokens & target_tokens:
                bonus -= 8.0
            else:
                bonus += 12.0
        if artist_tokens and (artist_tokens & _title_tokens(title_l)
                              or artist_tokens & _title_tokens(channel_l)):
            bonus -= 10.0
        score = diff + bonus
        if best_score is None or score < best_score:
            best_score = score
            best = m
    if best is None:
        return None
    out = {
        'videoId': best['videoId'],
        'title': best['title'],
        'durationSec': float(best['durationSec']) or 0.0,
        'channel': best['channel'],
    }
    if best['raw'].get('videoType'):
        out['videoType'] = str(best['raw'].get('videoType'))
    return out


def _http_json(url, timeout=6.0):
    import urllib.request
    req = urllib.request.Request(
        url, headers={'User-Agent': 'noir-vitrine-bridge/1.0', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8'))


def build_upstream_headers(range_header=None):
    headers = {'User-Agent': DEFAULT_UA, 'Accept': '*/*'}
    if range_header:
        headers['Range'] = range_header
    return headers


def build_response_headers(upstream_headers):
    """Filter upstream headers and add CORS/streaming headers for the proxy."""
    out = {'Access-Control-Allow-Origin': '*', 'Cache-Control': 'no-store'}
    allowed = ('content-type', 'content-length', 'content-range', 'accept-ranges',
               'etag', 'last-modified')
    for k, v in (upstream_headers or {}).items():
        lk = str(k).lower()
        if lk in allowed:
            out[lk.title()] = str(v)
    out.setdefault('Accept-Ranges', 'bytes')
    return out


def _default_yt_dlp_bin():
    env = os.environ.get('VITRINE_YTDLP_BIN')
    if env and os.path.exists(env):
        return env
    local = os.path.expanduser('~/.local/bin/yt-dlp')
    if os.path.exists(local):
        return local
    return shutil.which('yt-dlp') or 'yt-dlp'


def _default_node_bin():
    env = os.environ.get('VITRINE_NODE_BIN')
    if env and os.path.exists(env):
        return env
    found = shutil.which('node')
    if found:
        return found
    candidates = sorted(glob.glob(os.path.expanduser('~/.nvm/versions/node/*/bin/node')))
    return candidates[-1] if candidates else ''


def _empty_result():
    return {'available': False, 'source': 'none', 'kind': 'none', 'videoId': None,
            'introOffsetSec': 0.0, 'url': None, 'title': '', 'durationSec': 0.0}


class MvService:
    def __init__(self, runner=None, fetch_json=None, ytmusic_search=None,
                 yt_dlp_bin=None, cache_ttl_sec=3600, clock=time.time,
                 node_bin=None, cookie_path=None, stream_cache_ttl_sec=1800):
        self._runner = runner or self._default_runner
        self._fetch = fetch_json or _http_json
        self._yt_dlp = yt_dlp_bin or _default_yt_dlp_bin()
        self._node = node_bin if node_bin is not None else _default_node_bin()
        self._cookie_path = cookie_path if cookie_path is not None else COOKIE_PATH
        self._ytmusic_search = ytmusic_search
        self._ytmusic = None
        self._ytmusic_failed = False
        self._ttl = cache_ttl_sec
        self._stream_ttl = stream_cache_ttl_sec
        self._clock = clock
        self._cache = {}
        self._resolve_inflight = {}
        self._stream_cache = {}
        self._stream_inflight = {}
        self._cache_lock = threading.Lock()

    def _single_flight(self, cache, inflight, key, ttl, loader):
        now = self._clock()
        with self._cache_lock:
            hit = cache.get(key)
            if hit and now - hit['at'] <= ttl:
                value = hit['value']
                return dict(value) if isinstance(value, dict) else value
            event = inflight.get(key)
            owner = event is None
            if owner:
                event = threading.Event()
                inflight[key] = event
        if not owner:
            event.wait()
            with self._cache_lock:
                hit = cache.get(key)
                if hit and self._clock() - hit['at'] <= ttl:
                    value = hit['value']
                    return dict(value) if isinstance(value, dict) else value
            return None
        try:
            value = loader()
            if value is not None:
                with self._cache_lock:
                    cache[key] = {'at': self._clock(), 'value': value}
            return dict(value) if isinstance(value, dict) else value
        finally:
            with self._cache_lock:
                inflight.pop(key, None)
                event.set()

    def _default_runner(self, args, timeout=20):
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, check=False)
        return proc.returncode, proc.stdout, proc.stderr

    def _js_runtime_args(self):
        if self._node:
            return ['--js-runtimes', f'node:{self._node}' if os.path.exists(self._node) else self._node]
        return []

    def _default_ytmusic(self):
        if self._ytmusic is not None or self._ytmusic_failed:
            return self._ytmusic
        try:
            from ytmusicapi import YTMusic
            self._ytmusic = YTMusic()
        except Exception:
            self._ytmusic_failed = True
            self._ytmusic = None
        return self._ytmusic

    def _search_ytmusic(self, query, limit=8):
        if self._ytmusic_search is not None:
            try:
                return list(self._ytmusic_search(query, limit) or [])
            except Exception:
                return []
        yt = self._default_ytmusic()
        if yt is None:
            return []
        try:
            return list(yt.search(query, filter='videos', limit=int(limit)) or [])
        except Exception:
            return []

    def search(self, query, max_results=5):
        args = [
            self._yt_dlp, '--dump-single-json', '--no-playlist', '--flat-playlist',
            '--skip-download', *self._js_runtime_args(),
            f'ytsearch{int(max_results)}:{query}',
        ]
        try:
            rc, out, _err = self._runner(args)
        except Exception:
            return []
        if rc != 0 or not out:
            return []
        try:
            data = json.loads(out)
        except ValueError:
            return []
        entries = data.get('entries') if isinstance(data, dict) else None
        if entries is None and isinstance(data, dict) and data.get('id'):
            entries = [data]
        return [e for e in (entries or []) if isinstance(e, dict)]

    def sponsorblock_for(self, video_id):
        if not video_id:
            return []
        url = (f'{SPONSORBLOCK_URL}?videoID={urllib.parse.quote(video_id)}'
               '&category=music_offtopic')
        try:
            data = self._fetch(url)
        except Exception:
            return []
        if isinstance(data, dict):
            return data.get('segments') or []
        if isinstance(data, list):
            return data
        return []

    def itunes_preview(self, artist, title):
        """Query public iTunes Search API for an official MV preview clip."""
        term = f'{artist} {title}'.strip()
        if not term:
            return None
        params = urllib.parse.urlencode({
            'term': term, 'entity': 'musicVideo', 'limit': '3', 'country': 'US'})
        try:
            data = self._fetch(f'{ITUNES_SEARCH_URL}?{params}')
        except Exception:
            return None
        results = data.get('results') if isinstance(data, dict) else None
        if not isinstance(results, list):
            return None
        for entry in results:
            if not isinstance(entry, dict):
                continue
            preview = entry.get('previewUrl') or ''
            if not preview or not is_allowed_stream_url(preview):
                continue
            name = str(entry.get('trackName') or title)
            return {
                'available': True,
                'source': 'itunes_preview',
                'kind': 'preview',
                'videoId': None,
                'introOffsetSec': 0.0,
                'title': name,
                'durationSec': 30.0,
                'previewUrl': preview,
                'url': '/mv/stream?src=itunes&url=' + urllib.parse.quote(preview, safe=''),
            }
        return None

    def resolve(self, artist, title, duration_ms=0):
        artist = (artist or '').strip()
        title = (title or '').strip()
        if not title:
            return _empty_result()
        key = f'{artist.lower()}|{title.lower()}|{int(duration_ms or 0)}'

        def load():
            target_sec = (duration_ms or 0) / 1000.0
            query = f'{artist} {title}'.strip()
            cands = self._search_ytmusic(query, 8)
            best = select_best_candidate(cands, target_sec, artist=artist, title_query=title)
            need_fallback_search = best is None
            if best and target_sec and best.get('durationSec'):
                if abs(best['durationSec'] - target_sec) > 45.0:
                    need_fallback_search = True
            if need_fallback_search:
                yt_query = f'{artist} - {title} official music video'.strip(' -')
                yt_cands = self.search(yt_query)
                combined = list(cands) + list(yt_cands)
                best = select_best_candidate(
                    combined, target_sec, artist=artist, title_query=title) or best
            if best:
                segs = self.sponsorblock_for(best['videoId'])
                intro = compute_intro_offset_sec(segs)
                vid = best['videoId']
                res = {
                    'available': True,
                    'source': 'youtube',
                    'kind': 'mv',
                    'videoId': vid,
                    'title': best['title'],
                    'durationSec': best['durationSec'],
                    'introOffsetSec': intro,
                    'url': f'/mv/stream?id={urllib.parse.quote(vid)}',
                }
            else:
                res = self.itunes_preview(artist, title)
                if not res:
                    res = _empty_result()
            return res
        return self._single_flight(self._cache, self._resolve_inflight,
                                   key, self._ttl, load)

    def _stream_url_attempts(self, video_id):
        url = f'https://www.youtube.com/watch?v={video_id}'
        base = [self._yt_dlp, '-g', '--no-playlist', '--skip-download',
                *self._js_runtime_args(), '-f', H264_FORMAT]
        attempts = [base + [url]]
        ext_fallback = base + [
            '--extractor-args', 'youtube:player_client=android_vr,web', url]
        cookie_args = []
        if self._cookie_path and os.path.exists(self._cookie_path):
            cookie_args = ['--cookies', self._cookie_path]
        if cookie_args:
            ext_fallback = ext_fallback[:-1] + cookie_args + [url]
        attempts.append(ext_fallback)
        return attempts

    @staticmethod
    def _stream_key(video_id, direct_url=None):
        if direct_url:
            if not is_allowed_stream_url(direct_url):
                return None
            return 'direct:' + direct_url
        if not isinstance(video_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{6,20}', video_id):
            return None
        return 'id:' + video_id

    def _resolve_stream_url_uncached(self, video_id):
        for args in self._stream_url_attempts(video_id):
            try:
                rc, out, _err = self._runner(args, 25)
            except Exception:
                continue
            if rc != 0 or not out:
                continue
            for line in out.splitlines():
                line = line.strip()
                if line.startswith('http') and is_allowed_stream_url(line):
                    return line
        return None

    def resolve_stream_url(self, video_id, direct_url=None):
        key = self._stream_key(video_id, direct_url)
        if not key:
            return None
        if direct_url:
            def load():
                return direct_url
        else:
            def load():
                return self._resolve_stream_url_uncached(video_id)
        return self._single_flight(self._stream_cache, self._stream_inflight,
                                   key, self._stream_ttl, load)

    def invalidate_stream_url(self, video_id, direct_url=None):
        key = self._stream_key(video_id, direct_url)
        if not key:
            return
        with self._cache_lock:
            self._stream_cache.pop(key, None)
