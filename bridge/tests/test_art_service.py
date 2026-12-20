import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from bridge.art_service import (  # noqa: E402
    is_allowed_art_url, load_art_bytes, MAX_BYTES,
)


class FakeHttpResp:
    def __init__(self, data, ctype='image/jpeg', status=200):
        self.data = data
        self.headers = {'Content-Type': ctype}
        self.status = status
        self.closed = False

    def read(self, n=-1):
        return self.data

    def close(self):
        self.closed = True


class ArtUrlTests(unittest.TestCase):
    def test_allows_home_file_and_http(self):
        home = os.path.realpath(os.path.expanduser('~'))
        self.assertTrue(is_allowed_art_url('file://' + home + '/cover.png'))
        self.assertTrue(is_allowed_art_url('https://i.scdn.co/image/abc'))
        self.assertTrue(is_allowed_art_url('http://example.com/a.jpg'))

    def test_rejects_other_schemes_and_file_outside_home(self):
        self.assertFalse(is_allowed_art_url('ftp://example.com/a.png'))
        self.assertFalse(is_allowed_art_url(''))
        self.assertFalse(is_allowed_art_url('file:///etc/passwd'))
        self.assertFalse(is_allowed_art_url(None))

    def test_file_load_returns_image_bytes(self):
        home = tempfile.mkdtemp(dir=os.path.expanduser('~'))
        path = os.path.join(home, 'cover.png')
        with open(path, 'wb') as fh:
            fh.write(b'\x89PNG\r\n')
        try:
            data, ctype = load_art_bytes('file://' + path)
            self.assertEqual(data, b'\x89PNG\r\n')
            self.assertEqual(ctype, 'image/png')
        finally:
            os.remove(path)
            os.rmdir(home)

    def test_non_image_and_oversize_are_rejected(self):
        home = tempfile.mkdtemp(dir=os.path.expanduser('~'))
        txt = os.path.join(home, 'not-image.txt')
        with open(txt, 'wb') as fh:
            fh.write(b'hello')
        big = os.path.join(home, 'big.png')
        with open(big, 'wb') as fh:
            fh.write(b'x' * (MAX_BYTES + 1))
        try:
            with self.assertRaises(ValueError):
                load_art_bytes('file://' + txt)
            with self.assertRaises(ValueError):
                load_art_bytes('file://' + big)
        finally:
            os.remove(txt)
            os.remove(big)
            os.rmdir(home)

    def test_http_load_checks_content_type(self):
        resp = FakeHttpResp(b'img', 'image/jpeg')
        data, ctype = load_art_bytes('https://example.com/a.jpg',
                                     opener=lambda req, timeout=8: resp)
        self.assertEqual((data, ctype), (b'img', 'image/jpeg'))
        self.assertTrue(resp.closed)
        bad = FakeHttpResp(b'<html>', 'text/html')
        with self.assertRaises(ValueError):
            load_art_bytes('https://example.com/a.jpg',
                           opener=lambda req, timeout=8: bad)


if __name__ == '__main__':
    unittest.main()
