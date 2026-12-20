// test_lrclib.js
import Soup from 'gi://Soup';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';

const session = new Soup.Session();
const loop = new GLib.MainLoop(null, false);

function parseLRC(lrcText) {
    if (!lrcText) return [];
    const lines = lrcText.split('\n');
    const result = [];
    const regex = /\[(\d{2}):(\d{2})\.(\d{2,3})\](.*)/;
    for (const line of lines) {
        const match = line.match(regex);
        if (match) {
            const min = parseInt(match[1], 10);
            const sec = parseInt(match[2], 10);
            const ms = match[3].length === 2 ? parseInt(match[3], 10) * 10 : parseInt(match[3], 10);
            const totalMs = (min * 60 + sec) * 1000 + ms;
            const text = match[4].trim();
            if (text) {
                result.push({ timeMs: totalMs, text });
            }
        }
    }
    return result;
}

print('[TEST] Fetching lyrics for Perunggu - Gemilang...');
const query = `https://lrclib.net/api/get?track_name=${encodeURIComponent('Gemilang')}&artist_name=${encodeURIComponent('Perunggu')}`;
const message = Soup.Message.new('GET', query);

session.send_and_read_async(message, GLib.PRIORITY_DEFAULT, null, (s, res) => {
    try {
        const bytes = s.send_and_read_finish(res);
        const data = new TextDecoder().decode(bytes.get_data());
        const json = JSON.parse(data);
        print('[TEST] Got response. Name:', json.name, 'Artist:', json.artistName);
        if (json.syncedLyrics) {
            const parsed = parseLRC(json.syncedLyrics);
            print(`[TEST] Parsed ${parsed.length} synced lyric lines.`);
            print('Line 0:', JSON.stringify(parsed[0]));
            print('Line 1:', JSON.stringify(parsed[1]));
            print('Line 2:', JSON.stringify(parsed[2]));
            print('[TEST] LRC PARSE PASSED');
        } else {
            printerr('[TEST] No syncedLyrics in response');
        }
    } catch (e) {
        printerr('[TEST ERROR]:', e.message);
    }
    loop.quit();
});

GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 5, () => {
    printerr('[TEST TIMEOUT]');
    loop.quit();
    return GLib.SOURCE_REMOVE;
});

loop.run();
