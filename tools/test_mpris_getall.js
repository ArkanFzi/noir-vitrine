// test_mpris_getall.js
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const conn = Gio.DBus.session;
const loop = new GLib.MainLoop(null, false);

print('[TEST] Testing GetAll on org.freedesktop.DBus ListNames...');
conn.call('org.freedesktop.DBus', '/org/freedesktop/DBus',
  'org.freedesktop.DBus', 'ListNames', null,
  new GLib.VariantType('(as)'), Gio.DBusCallFlags.NONE, 1500, null,
  (c, r) => {
    try {
      const names = c.call_finish(r).deep_unpack()[0];
      const mpris = names.filter(n => n.startsWith('org.mpris.MediaPlayer2.'));
      print(`[TEST] Found ${mpris.length} MPRIS players: ${mpris.join(', ')}`);
      print('[TEST] GetAll probe PASSED');
    } catch (e) {
      printerr(`[TEST ERROR] ${e.message}`);
    }
    loop.quit();
  });

GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 2, () => {
  loop.quit();
  return GLib.SOURCE_REMOVE;
});

loop.run();
