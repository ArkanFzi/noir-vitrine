# Room 2 — Driver's Private Audiophile Lounge

![Room 2 Audiophile Lounge Live Playback](../gambar/room2-live.jpg)

| Base Preview | Night Phase |
|---|---|
| ![Room 2 Base Preview](../gambar/room2-lounge.jpg) | ![Room 2 Night Phase](../gambar/room2-night.jpg) |

## Overview

Interactive audiophile lounge synced to real-time music playback and 4 solar phases. Backed by both a Three.js web frontend (`lounge-app/`) and the native Rust compositor (`lounge-rs/`). Features a live TV panel (MV streaming or Ken-Burns album art fallback), credenza synced lyrics, vinyl glint & tube glow ambient layers, and an interactive glass coffee-table controller.

## Subsystems

- **Local Bridge (`bridge/server.py`, `127.0.0.1:44044`)**:
  - `mpris_service.py` — MPRIS now-playing & seek state
  - `lyrics_service.py` — LRCLIB synced/plain lyrics with local cache
  - `mv_service.py` — multi-tier MV streaming with HTTP Range proxy
  - `fft_service.py` — PipeWire FFT spectrum (active only when visible & unpaused)
  - `art_service.py` — album art proxy
- **Host (`tools/lounge_host.py`, `127.0.0.1:45895`)**: serves room switching (`POST /room`) and state synchronization.

## Tests

```bash
cd lounge-app && node --test tests/*.test.js
python3 -m unittest discover -s bridge/tests -p 'test_*.py'
node tools/test_lyric_sync.js
node tools/test_time_solar.js
```
