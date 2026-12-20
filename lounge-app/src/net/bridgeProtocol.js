// Pure message decoder for the local bridge WebSocket (127.0.0.1:44044).
// Kept free of browser globals so it can be unit-tested in Node.

export function applyBridgeMessage(store, msg, nowPerfMs = performance.now()) {
  if (!msg || typeof msg !== 'object')
    return false;
  switch (msg.type) {
    case 'playback':
      store.updatePlayback({
        playing: !!msg.playing,
        title: msg.title || '',
        artist: msg.artist || '',
        album: msg.album || '',
        artUrl: msg.artUrl || '',
        lengthMs: Number(msg.lengthMs) || 0,
        posMs: Number(msg.posMs) || 0,
        rate: Number(msg.rate) || 1.0,
        volume: typeof msg.volume === 'number' ? msg.volume : store.playback.volume,
      }, nowPerfMs);
      return true;
    case 'lyrics':
      store.setLyrics(Array.isArray(msg.lines) ? msg.lines : [], msg.status || 'STANDBY');
      return true;
    case 'mv': {
      const hasTrack = msg.trackArtist !== undefined || msg.trackTitle !== undefined;
      store.mv = {
        url: msg.url || null,
        introOffsetSec: Number(msg.introOffsetSec) || 0,
        available: !!msg.available,
        source: msg.source || 'none',
        kind: msg.kind || 'none',
        trackKey: hasTrack
          ? `${msg.trackArtist || ''}|${msg.trackTitle || ''}|${Number(msg.durationMs) || 0}`
          : '',
      };
      store.emit('mv', store.mv);
      return true;
    }
    case 'fft':
      if (Array.isArray(msg.bands) && msg.bands.length) {
        const n = Math.min(store.fftBands.length, msg.bands.length);
        for (let i = 0; i < n; i++)
          store.fftBands[i] = Math.max(0, Math.min(1, Number(msg.bands[i]) || 0));
        for (let i = n; i < store.fftBands.length; i++)
          store.fftBands[i] = 0;
        store.emit('fft', store.fftBands);
      }
      return true;
    case 'context-ack':
      return true;
    default:
      return false;
  }
}

export function buildContextMessage(store) {
  return {
    type: 'context',
    room: store.room,
    paused: !!store.paused,
    playing: !!store.playback.playing,
  };
}
