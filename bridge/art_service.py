"""CORS-safe album art proxy helper.

MPRIS artUrl is usually a local `file://` path (Spotify cache) or a remote
`https://` image. The browser cannot read either from the local app page, so
the bridge fetches it and serves the bytes with CORS enabled.

Security: `file://` URLs are limited to the user's home directory and all
responses must be image/* and under MAX_BYTES.
"""
import mimetypes
import os
import urllib.parse
import urllib.request

DEFAULT_UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/126.0 Safari/537.36')
MAX_BYTES = 6 * 1024 * 1024
ALLOWED_SCHEMES = ('file', 'http', 'https')


def is_allowed_art_url(url, home=None):
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme not in ALLOWED_SCHEMES:
        return False
    if parsed.scheme == 'file':
        if parsed.netloc not in ('', 'localhost'):
            return False
        home = os.path.realpath(home or os.path.expanduser('~'))
        path = os.path.realpath(urllib.request.url2pathname(parsed.path))
        return path == home or path.startswith(home + os.sep)
    return bool(parsed.hostname)


def _is_image_type(ctype):
    ctype = str(ctype or '').split(';')[0].strip().lower()
    return ctype.startswith('image/')


def load_art_bytes(url, opener=None, max_bytes=MAX_BYTES, timeout=8.0, home=None):
    """Return (bytes, content_type) for an allowed art URL.

    Raises ValueError when the URL is not allowed or not an image.
    """
    if not is_allowed_art_url(url, home=home):
        raise ValueError('art url not allowed')
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme == 'file':
        path = urllib.request.url2pathname(parsed.path)
        with open(path, 'rb') as fh:
            data = fh.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError('art too large')
        guessed = mimetypes.guess_type(path)[0] or 'image/jpeg'
        if not _is_image_type(guessed):
            raise ValueError('not an image')
        return data, guessed

    req = urllib.request.Request(url.strip(), headers={
        'User-Agent': DEFAULT_UA, 'Accept': 'image/*,*/*;q=0.5'})
    fetch = opener or urllib.request.urlopen
    try:
        resp = fetch(req, timeout=timeout)
    except TypeError:
        resp = fetch(req)
    try:
        ctype = 'image/jpeg'
        headers = getattr(resp, 'headers', None)
        if headers is not None and hasattr(headers, 'get'):
            ctype = headers.get('Content-Type') or ctype
        if not _is_image_type(ctype):
            raise ValueError('not an image')
        data = resp.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError('art too large')
        return data, str(ctype).split(';')[0].strip()
    finally:
        close = getattr(resp, 'close', None)
        if callable(close):
            close()
