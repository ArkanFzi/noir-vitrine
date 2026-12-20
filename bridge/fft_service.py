"""PipeWire monitor capture + FFT spectrum bands.

0% CPU in Room 1 or while paused: no subprocess and no reader thread exist
unless the context is Room 2 and not paused.
"""
import shutil
import subprocess
import threading
import time

import numpy as np

DEFAULT_N_BANDS = 48
DEFAULT_SAMPLE_RATE = 48000
FMIN = 30.0
FMAX = 16000.0


def compute_bands(samples, sample_rate=DEFAULT_SAMPLE_RATE,
                  n_bands=DEFAULT_N_BANDS, fmin=FMIN, fmax=FMAX):
    """Convert mono/stereo PCM samples to log-spaced [0, 1] spectrum bands."""
    n_bands = max(1, int(n_bands))
    try:
        x = np.asarray(samples, dtype=np.float64)
    except Exception:
        return [0.0] * n_bands
    if x.size < 4:
        return [0.0] * n_bands
    if x.ndim == 2:
        x = x.mean(axis=1)
    if np.max(np.abs(x)) > 2.0:
        x = x / 32768.0
    x = x - np.mean(x)
    if np.max(np.abs(x)) < 1e-5:
        return [0.0] * n_bands
    win = np.hanning(x.size)
    wsum = np.sum(win)
    if wsum <= 0:
        return [0.0] * n_bands
    spec = np.fft.rfft(x * win)
    mag = np.abs(spec) / (wsum / 2.0)
    freqs = np.fft.rfftfreq(x.size, 1.0 / float(sample_rate))
    edges = np.geomspace(fmin, min(fmax, sample_rate / 2.0), n_bands + 1)
    bands = []
    for i in range(n_bands):
        lo, hi = edges[i], edges[i + 1]
        mask = (freqs >= lo) & (freqs < hi)
        if not np.any(mask):
            bands.append(0.0)
            continue
        val = float(np.sqrt(np.mean(mag[mask] ** 2)))
        bands.append(max(0.0, min(1.0, val * 2.5)))
    return [round(b, 4) for b in bands]


class FftService:
    def __init__(self, on_bands=None, spawn=None, source=None,
                 sample_rate=DEFAULT_SAMPLE_RATE, n_bands=DEFAULT_N_BANDS,
                 chunk_frames=2048, min_interval_sec=1.0 / 30.0,
                 pw_cat_bin=None):
        self._on_bands = on_bands
        self._spawn = spawn or self._default_spawn
        self._source = source or None
        self._sample_rate = int(sample_rate)
        self._n_bands = int(n_bands)
        self._chunk_frames = int(chunk_frames)
        self._min_interval = float(min_interval_sec)
        self._pw_cat = pw_cat_bin or shutil.which('pw-cat') or 'pw-cat'
        self._lock = threading.Lock()
        self._proc = None
        self._thread = None
        self._stop = threading.Event()
        self._active = False
        self._room = 'room1'
        self._paused = False
        self.spawn_count = 0

    @property
    def active(self):
        return self._active and self._proc is not None

    @property
    def context(self):
        return {'room': self._room, 'paused': self._paused}

    def should_capture(self, room, paused):
        return (not bool(paused)) and room in ('room2', 'to_room2')

    def _default_spawn(self):
        cmd = [
            self._pw_cat, '--record', '--raw',
            f'--format=s16', f'--rate={self._sample_rate}', '--channels=2',
            '--latency=20ms',
        ]
        if self._source:
            cmd += ['--target', self._source]
        return subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)

    def set_context(self, room='room1', paused=False):
        """Start/stop capture based on room + pause state. Returns active bool."""
        active = self.should_capture(room, paused)
        with self._lock:
            self._room = room or 'room1'
            self._paused = bool(paused)
            if active and not self._active:
                self._active = True
                self._start_locked()
            elif not active and self._active:
                self._active = False
                self._stop_locked()
        return active

    def _start_locked(self):
        self._stop.clear()
        try:
            self._proc = self._spawn()
        except Exception:
            self._proc = None
            self._active = False
            return
        self.spawn_count += 1
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def _stop_locked(self):
        self._stop.set()
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
            try:
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        th = self._thread
        self._thread = None
        if th is not None and th is not threading.current_thread():
            th.join(timeout=1.0)

    def _read_loop(self):
        proc = self._proc
        if proc is None or getattr(proc, 'stdout', None) is None:
            return
        bytes_per_frame = 2 * 2  # s16le stereo
        chunk_bytes = self._chunk_frames * bytes_per_frame
        last_emit = 0.0
        last_publish = 0.0
        try:
            while not self._stop.is_set():
                raw = proc.stdout.read(chunk_bytes)
                if not raw:
                    break
                if len(raw) < 8:
                    continue
                samples = np.frombuffer(raw, dtype='<i2').astype(np.float64) / 32768.0
                bands = compute_bands(
                    samples, self._sample_rate, self._n_bands)
                now = time.monotonic()
                if now - last_emit >= self._min_interval:
                    last_emit = now
                    if self._on_bands is not None:
                        try:
                            self._on_bands(bands)
                        except Exception:
                            pass
        except Exception:
            pass

    def close(self):
        with self._lock:
            self._active = False
            self._stop_locked()
