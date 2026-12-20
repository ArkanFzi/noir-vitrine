import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from bridge.fft_service import (  # noqa: E402
    FftService, compute_bands, DEFAULT_N_BANDS,
)


def make_sine(freq_hz, amp=0.5, sr=48000, n=4096):
    t = np.arange(n) / float(sr)
    return amp * np.sin(2 * np.pi * freq_hz * t)


class ComputeBandsTests(unittest.TestCase):
    def test_silence_returns_zeros(self):
        bands = compute_bands(np.zeros(4096), 48000, DEFAULT_N_BANDS)
        self.assertEqual(len(bands), DEFAULT_N_BANDS)
        self.assertTrue(all(b == 0.0 for b in bands))

    def test_sine_peaks_in_correct_log_band(self):
        bands = compute_bands(make_sine(1000.0), 48000, DEFAULT_N_BANDS)
        self.assertEqual(len(bands), DEFAULT_N_BANDS)
        peak = int(np.argmax(bands))
        edges = np.geomspace(30.0, 16000.0, DEFAULT_N_BANDS + 1)
        self.assertTrue(edges[peak] <= 1000.0 <= edges[peak + 1],
                        f'peak band {peak} [{edges[peak]:.1f}, {edges[peak+1]:.1f}]')
        self.assertGreater(bands[peak], 0.05)
        self.assertLessEqual(max(bands), 1.0)
        self.assertGreaterEqual(min(bands), 0.0)
        # Energy far from the tone must be much lower.
        self.assertLess(bands[0], bands[peak] * 0.5)

    def test_low_tone_peaks_in_low_band(self):
        bands = compute_bands(make_sine(60.0), 48000, DEFAULT_N_BANDS)
        peak = int(np.argmax(bands))
        self.assertLessEqual(peak, 6)

    def test_stereo_pcm_and_invalid_input(self):
        stereo = np.stack([make_sine(440.0), make_sine(440.0)], axis=1)
        bands = compute_bands(stereo, 48000, DEFAULT_N_BANDS)
        self.assertGreater(max(bands), 0.05)
        self.assertEqual(compute_bands([], 48000, DEFAULT_N_BANDS), [0.0] * DEFAULT_N_BANDS)
        self.assertEqual(compute_bands([1, 2], 48000, 8), [0.0] * 8)


class FakeStdout:
    def __init__(self):
        self.reads = 0

    def read(self, n):
        self.reads += 1
        if self.reads > 1:
            return b''
        return b'\x00' * min(n, 8192)


class FakeProc:
    def __init__(self):
        self.stdout = FakeStdout()
        self.terminated = False
        self.killed = False

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed = True


class FftGatingTests(unittest.TestCase):
    def test_zero_cpu_in_room1_or_paused_and_starts_only_in_room2(self):
        spawned = []

        def spawn():
            proc = FakeProc()
            spawned.append(proc)
            return proc

        svc = FftService(spawn=spawn, min_interval_sec=0)
        self.assertFalse(svc.active)
        self.assertFalse(svc.set_context('room1', False))
        self.assertEqual(len(spawned), 0)
        self.assertFalse(svc.set_context('room2', True))
        self.assertEqual(len(spawned), 0)
        self.assertFalse(svc.set_context('to_room1', False))
        self.assertEqual(len(spawned), 0)

        self.assertTrue(svc.set_context('room2', False))
        self.assertEqual(len(spawned), 1)
        self.assertTrue(svc.active)
        self.assertTrue(svc.set_context('to_room2', False))
        self.assertEqual(len(spawned), 1)  # already active, no duplicate spawn

        # Pausing or leaving Room 2 stops the capture process.
        self.assertFalse(svc.set_context('room2', True))
        self.assertTrue(spawned[0].terminated)
        self.assertFalse(svc.active)

        self.assertTrue(svc.set_context('room2', False))
        self.assertEqual(len(spawned), 2)
        self.assertFalse(svc.set_context('room1', False))
        self.assertTrue(spawned[1].terminated)
        svc.close()
        self.assertFalse(svc.active)

    def test_emits_bands_callback_when_capturing(self):
        received = []
        svc = FftService(on_bands=lambda b: received.append(b),
                         spawn=lambda: FakeProc(), min_interval_sec=0)
        svc.set_context('room2', False)
        import time
        for _ in range(50):
            if received:
                break
            time.sleep(0.01)
        svc.close()
        self.assertTrue(received)
        self.assertEqual(len(received[0]), DEFAULT_N_BANDS)


if __name__ == '__main__':
    unittest.main()
