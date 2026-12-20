// debug_variant.js
import GLib from 'gi://GLib';

const mockDict = {
    'PlaybackStatus': new GLib.Variant('s', 'Playing'),
    'Metadata': new GLib.Variant('a{sv}', {
        'xesam:title': new GLib.Variant('s', 'Starboy'),
        'xesam:artist': new GLib.Variant('as', ['The Weeknd']),
    }),
};

const tuple = new GLib.Variant('(a{sv})', [mockDict]);
const unpacked = tuple.deep_unpack()[0];
print('Keys in unpacked:', Object.keys(unpacked).join(', '));
for (const [k, v] of Object.entries(unpacked)) {
    print(`Key: ${k}, Type: ${typeof v}, Constructor: ${v.constructor?.name}`);
    if (v.deep_unpack) {
        const val2 = v.deep_unpack();
        print(`  Unpacked: ${val2}, Type: ${typeof val2}`);
        if (typeof val2 === 'object' && val2 !== null) {
            for (const [k2, v2] of Object.entries(val2)) {
                print(`    Inner key: ${k2}, val: ${v2.deep_unpack ? v2.deep_unpack() : v2}`);
            }
        }
    }
}
