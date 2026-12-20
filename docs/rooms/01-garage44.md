# Room 1 — Garage 44

- **Milestone Tag**: `v0.1.0-room1`
- **Primary Files**: `vitrine.js`, `atlas/sf26.png`, `atlas/terzo.png`, `assets/plate.png`, `assets/plate-smoke.png`, `assets/tone.json`
- **Tools**: `tools/render_turntable.py`, `tools/pack_atlas.py`, `tools/make_plate.py`, `tools/verify_room1_parity.py`, `tools/verify_shield_color.py`

## Overview

Desktop 3D hero showcase featuring a pre-rendered 36-pose turntable atlas on a carbon garage plate with subtle smoke drift shader. Designed to run smoothly on Intel iGPU under GNOME Shell 46 via the thin loader `noir-vitrine@arkan`.

## Key Verification

- `tools/verify_shield_color.py` — strict lock check on Scuderia Ferrari shield color.
- `tools/verify_room1_parity.py` — luminance parity check across 4 lighting phases (`morning`, `afternoon`, `golden`, `night`).
