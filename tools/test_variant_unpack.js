// test_variant_unpack.js
import GLib from 'gi://GLib';

function unpackPropertyDict(propDictVariant) {
    if (!propDictVariant) return {};
    const rawDict = propDictVariant.deep_unpack ? propDictVariant.deep_unpack() : propDictVariant;
    const targetDict = Array.isArray(rawDict) ? rawDict[0] : rawDict;
    const result = {};
    for (const [k, v] of Object.entries(targetDict || {})) {
        result[k] = v && v.deep_unpack ? v.deep_unpack() : v;
    }
    return result;
}

function parseMprisProps(unpackedProps) {
    const status = unpackedProps['PlaybackStatus'] || 'Stopped';
    const rawMeta = unpackedProps['Metadata'] || {};
    const meta = {};
    for (const [k, v] of Object.entries(rawMeta)) {
        meta[k] = v && v.deep_unpack ? v.deep_unpack() : v;
    }

    const title = meta['xesam:title'] || 'Unknown Track';
    let artist = 'Unknown Artist';
    if (meta['xesam:artist']) {
        const a = meta['xesam:artist'];
        artist = Array.isArray(a) ? a.join(', ') : a;
    }
    const artUrl = meta['mpris:artUrl'] || '';
    return { status, title, artist, artUrl };
}

// Test
const mockDict = {
    'PlaybackStatus': new GLib.Variant('s', 'Playing'),
    'Metadata': new GLib.Variant('a{sv}', {
        'xesam:title': new GLib.Variant('s', 'Starboy'),
        'xesam:artist': new GLib.Variant('as', ['The Weeknd', 'Daft Punk']),
        'mpris:artUrl': new GLib.Variant('s', 'https://example.com/art.jpg'),
    }),
};

const tuple = new GLib.Variant('(a{sv})', [mockDict]);
const unpacked = unpackPropertyDict(tuple);
const parsed = parseMprisProps(unpacked);

print('Parsed:', JSON.stringify(parsed));
if (parsed.status !== 'Playing') throw new Error('Status failed');
if (parsed.title !== 'Starboy') throw new Error('Title failed');
if (parsed.artist !== 'The Weeknd, Daft Punk') throw new Error('Artist failed');

print('ALL TESTS PASSED');
