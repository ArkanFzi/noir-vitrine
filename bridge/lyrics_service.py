"""LRCLIB synced-lyrics lookup with disk cache and duration validation."""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

LRCLIB_GET_URL = 'https://lrclib.net/api/get'
LRCLIB_SEARCH_URL = 'https://lrclib.net/api/search'
DEFAULT_CACHE_PATH = os.path.expanduser(
    '~/.local/share/noir-vitrine/bridge/lyrics-cache.json')
DEFAULT_MAX_DURATION_DIFF_SEC = 3.0
DEFAULT_CACHE_TTL_SEC = 7 * 24 * 3600

_LRC_TS_RE = re.compile(r'\[(\d{1,2}):(\d{1,2})(?:[.:](\d{1,3}))?\]')


def parse_lrc(text):
    """Parse LRC text into sorted [{timeMs, text}]. Ignores metadata tags/blanks."""
    if not isinstance(text, str) or not text.strip():
        return []
    out = []
    for raw in text.splitlines():
        stamps = []
        rest = raw
        while True:
            m = _LRC_TS_RE.match(rest)
            if not m:
                break
            mm = int(m.group(1))
            ss = int(m.group(2))
            frac = m.group(3) or ''
            if len(frac) == 3:
                ms = int(frac)
            elif len(frac) == 2:
                ms = int(frac) * 10
            elif len(frac) == 1:
                ms = int(frac) * 100
            else:
                ms = 0
            stamps.append(mm * 60000 + ss * 1000 + ms)
            rest = rest[m.end():]
        if not stamps:
            continue
        line = rest.strip()
        if not line:
            continue
        for t in stamps:
            out.append({'timeMs': t, 'text': line})
    out.sort(key=lambda x: x['timeMs'])
    return out


def _http_json(url, timeout=6.0):
    req = urllib.request.Request(
        url, headers={'User-Agent': 'noir-vitrine-bridge/1.0', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


class LyricsService:
    def __init__(self, cache_path=DEFAULT_CACHE_PATH, fetch_json=None,
                 ttl_sec=DEFAULT_CACHE_TTL_SEC,
                 max_duration_diff_sec=DEFAULT_MAX_DURATION_DIFF_SEC,
                 clock=time.time):
        self._cache_path = cache_path
        self._fetch = fetch_json or _http_json
        self._ttl = ttl_sec
        self._max_diff = max_duration_diff_sec
        self._clock = clock
        self._mem = None

    # -- cache ---------------------------------------------------------------
    def _load_cache(self):
        if self._mem is not None:
            return self._mem
        try:
            with open(self._cache_path, 'r', encoding='utf-8') as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                self._mem = data
                return self._mem
        except (FileNotFoundError, OSError, ValueError):
            pass
        self._mem = {}
        return self._mem

    def _save_cache(self):
        try:
            os.makedirs(os.path.dirname(self._cache_path), exist_ok=True)
            with open(self._cache_path, 'w', encoding='utf-8') as fh:
                json.dump(self._mem or {}, fh, ensure_ascii=False)
        except OSError:
            pass

    def _cache_key(self, artist, title, duration_ms):
        dur = int(round((duration_ms or 0) / 1000.0))
        return f'{artist.strip().lower()}|{title.strip().lower()}|{dur}'

    # -- lookup --------------------------------------------------------------
    def _duration_ok(self, candidate_sec, target_sec):
        if not target_sec or not candidate_sec:
            return True
        return abs(float(candidate_sec) - float(target_sec)) <= self._max_diff

    def _result_from_entry(self, entry, source):
        synced = entry.get('syncedLyrics') or ''
        plain = entry.get('plainLyrics') or ''
        if not synced and entry.get('instrumental'):
            return {'status': 'instrumental', 'lines': [], 'synced': False,
                    'source': source, 'track': entry.get('trackName', '')}
        lines = parse_lrc(synced)
        if lines:
            return {'status': 'ok', 'lines': lines, 'synced': True,
                    'source': source, 'track': entry.get('trackName', '')}
        if plain.strip():
            plain_lines = [
                {'timeMs': -1, 'text': ln.strip()}
                for ln in plain.splitlines() if ln.strip()
            ]
            return {'status': 'plain', 'lines': plain_lines, 'synced': False,
                    'source': source, 'track': entry.get('trackName', '')}
        return {'status': 'not_found', 'lines': [], 'synced': False, 'source': source}

    def lookup(self, artist, title, album='', duration_ms=0):
        artist = (artist or '').strip()
        title = (title or '').strip()
        album = (album or '').strip()
        if not artist or not title:
            return {'status': 'not_found', 'lines': [], 'synced': False, 'source': 'none'}
        duration_sec = round((duration_ms or 0) / 1000.0) if duration_ms else 0
        key = self._cache_key(artist, title, duration_ms)
        now = self._clock()
        cache = self._load_cache()
        hit = cache.get(key)
        if isinstance(hit, dict) and isinstance(hit.get('value'), dict):
            if now - float(hit.get('at', 0)) <= self._ttl:
                res = dict(hit['value'])
                res['source'] = 'cache'
                return res

        params = {'artist_name': artist, 'track_name': title}
        if album:
            params['album_name'] = album
        if duration_sec:
            params['duration'] = str(int(duration_sec))
        url = LRCLIB_GET_URL + '?' + urllib.parse.urlencode(params)
        entry = None
        mismatch = False
        try:
            entry = self._fetch(url)
        except Exception:
            entry = None

        if isinstance(entry, dict):
            cand_dur = entry.get('duration')
            if not self._duration_ok(cand_dur, duration_sec):
                mismatch = True
                entry = None
        else:
            entry = None

        if entry is None and not mismatch:
            q = urllib.parse.urlencode({'track_name': title, 'artist_name': artist})
            try:
                results = self._fetch(LRCLIB_SEARCH_URL + '?' + q)
            except Exception:
                results = None
            if isinstance(results, list):
                best = None
                for cand in results:
                    if not isinstance(cand, dict):
                        continue
                    cand_dur = cand.get('duration')
                    if not self._duration_ok(cand_dur, duration_sec):
                        continue
                    if cand.get('syncedLyrics') or cand.get('instrumental'):
                        best = cand
                        break
                    if best is None and (cand.get('plainLyrics') or '').strip():
                        best = cand
                entry = best

        if entry is None:
            res = ({'status': 'duration_mismatch', 'lines': [], 'synced': False,
                    'source': 'none'} if mismatch else
                   {'status': 'not_found', 'lines': [], 'synced': False, 'source': 'none'})
            if not mismatch:
                cache[key] = {'at': now, 'value': res}
                self._save_cache()
            return res

        res = self._result_from_entry(entry, 'lrclib')
        cache[key] = {'at': now, 'value': res}
        self._save_cache()
        return res
