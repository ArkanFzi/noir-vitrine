# Room 2 — Driver's Private Audiophile Lounge

- **Milestone Tag**: `v0.2.0-room2`
- **Primary Files**: `lounge-app/`, `bridge/`, `lyric_sync.js`, `time_solar.js`, `tools/lounge_host.py`, `tools/render_lounge.py`, `tools/export_garage44_glb.py`

## Overview

Interactive audiophile lounge synced to real-time music playback and 4 solar phases. Backed by both a Three.js web frontend (`lounge-app/`) and the native Rust compositor (`lounge-rs/`).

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
cd lounge-app && npm test
python3 -m unittest discover -s bridge/tests -p 'test_*.py'
node tools/test_lyric_sync.js
node tools/test_time_solar.js
```
