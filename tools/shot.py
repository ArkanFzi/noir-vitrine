#!/usr/bin/env python3
"""Screenshot bersih lewat xdg-desktop-portal.

Kenapa portal dan bukan yang lain (semuanya dicoba di mesin ini):
  - gnome-screenshot / grim / import TIDAK terpasang;
  - org.gnome.Shell.Screenshot.Screenshot -> AccessDenied ("Screenshot is not
    allowed"): Wayland melarang klien biasa memotret layar;
  - org.gnome.Shell.Eval mati di Shell 46 (unsafe mode dihapus), jadi tidak ada
    jalur "suruh shell melukis sendiri".
Portal satu-satunya yang jalan. Ia menulis ke direktori privatnya lalu memberi
URI, jadi berkasnya kita salin keluar.

Pemakaian: tools/shot.py <keluaran.png> [timeout_ms]

Verifikasi: hasil harus 1920x1080 dan kalau dijalankan dua kali dengan plat yang
sama, selisih rata-ratanya < 0,001 (kalau tidak, yang sedang berubah adalah
animasi/objek, bukan plat -- lihat catatan "pose-contaminated" di atas
tools/floor_probe.py).
"""
import shutil
import sys

import gi

gi.require_version('Gtk', '3.0')
from gi.repository import Gio, GLib                                    # noqa: E402

DEST = 'org.freedesktop.portal.Desktop'
OBJ = '/org/freedesktop/portal/desktop'
IFACE = 'org.freedesktop.portal.Screenshot'


def capture(timeout_ms):
    got = {}
    loop = GLib.MainLoop()
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    def on_response(conn, sender, path, iface, sig, params, udata):
        code, opts = params.unpack()
        got['code'] = code
        if code == 0:
            got['uri'] = opts.get('uri')
        loop.quit()

    bus.signal_subscribe(DEST, 'org.freedesktop.portal.Request', 'Response', None, None,
                         Gio.DBusSignalFlags.NONE, on_response, None)
    req = bus.call_sync(DEST, OBJ, IFACE, 'Screenshot',
                        GLib.Variant('(sa{sv})',
                                     ('', {'interactive': GLib.Variant('b', False)})),
                        None, Gio.DBusCallFlags.NONE, -1, None).unpack()[0]
    GLib.timeout_add(timeout_ms, lambda: (loop.quit(), False)[1])
    loop.run()
    return got, req


def main():
    out = sys.argv[1]
    timeout = int(sys.argv[2]) if len(sys.argv) > 2 else 20000
    got, req = capture(timeout)
    if 'uri' not in got:
        print('gagal: portal tidak menjawab (code=%s request=%s)' % (got.get('code'), req))
        return 1
    src = GLib.filename_from_uri(got['uri'])[0]
    shutil.copyfile(src, out)
    print('->', out, src)
    return 0


if __name__ == '__main__':
    sys.exit(main())
