// test_mpris_spotify.js — TDD verification for MPRIS Spotify ingestion in GJS
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const loop = new GLib.MainLoop(null, false);

function parseMetadata(metaVariant) {
    if (!metaVariant) return null;
    const meta = metaVariant.deep_unpack ? metaVariant.deep_unpack() : metaVariant;
    const titleVal = meta['xesam:title'];
    const artistVal = meta['xesam:artist'];
    const artUrlVal = meta['mpris:artUrl'];

    const title = titleVal ? (titleVal.deep_unpack ? titleVal.deep_unpack() : titleVal) : 'Unknown Title';
    let artist = 'Unknown Artist';
    if (artistVal) {
        const rawArtist = artistVal.deep_unpack ? artistVal.deep_unpack() : artistVal;
        if (Array.isArray(rawArtist) && rawArtist.length > 0) {
            artist = rawArtist[0];
        } else if (typeof rawArtist === 'string') {
            artist = rawArtist;
        }
    }
    const artUrl = artUrlVal ? (artUrlVal.deep_unpack ? artUrlVal.deep_unpack() : artUrlVal) : '';

    return { title, artist, artUrl };
}

// Test 1: Unit test parsing logic with mock variant
function testMetadataParser() {
    print('[TEST] Testing parseMetadata with mock dictionary...');
    const mockDict = {
        'xesam:title': new GLib.Variant('s', 'Formula 1 Theme'),
        'xesam:artist': new GLib.Variant('as', ['Brian Tyler']),
        'mpris:artUrl': new GLib.Variant('s', 'file:///tmp/f1.jpg')
    };
    const parsed = parseMetadata(mockDict);
    if (parsed.title !== 'Formula 1 Theme') {
        throw new Error(`Expected title 'Formula 1 Theme', got '${parsed.title}'`);
    }
    if (parsed.artist !== 'Brian Tyler') {
        throw new Error(`Expected artist 'Brian Tyler', got '${parsed.artist}'`);
    }
    print('[TEST] parseMetadata unit test PASSED.');
}

// Test 2: Live or graceful DBus proxy probe
function testDBusProbe() {
    print('[TEST] Testing D-Bus probe for org.mpris.MediaPlayer2.spotify...');
    let proxy;
    try {
        proxy = new Gio.DBusProxy({
            g_connection: Gio.DBus.session,
            g_name: 'org.mpris.MediaPlayer2.spotify',
            g_object_path: '/org/mpris/MediaPlayer2',
            g_interface_name: 'org.mpris.MediaPlayer2.Player',
            g_flags: Gio.DBusProxyFlags.NONE,
        });
        proxy.init(null);
        const nameOwner = proxy.g_name_owner;
        print(`[TEST] Spotify D-Bus Name Owner: ${nameOwner ? nameOwner : 'None (Spotify not currently running)'}`);
        if (nameOwner) {
            print(`[TEST] PlaybackStatus: ${proxy.PlaybackStatus}`);
            if (proxy.Metadata) {
                const meta = parseMetadata(proxy.Metadata);
                print(`[TEST] Live Track: ${meta.artist} - ${meta.title}`);
            }
        }
        print('[TEST] D-Bus proxy initialization PASSED gracefully.');
    } catch (e) {
        throw new Error(`DBus proxy probe failed: ${e.message}`);
    }
}

try {
    testMetadataParser();
    testDBusProbe();
    print('ALL TESTS PASSED');
    loop.quit();
} catch (err) {
    printerr(`TEST FAILED: ${err.message}`);
    loop.quit();
    imports.system.exit(1);
}
