# noir-vitrine

![Visibility](https://img.shields.io/badge/Visibility-Public-success?style=flat-square)
![Platform](https://img.shields.io/badge/GNOME%20Shell-46-blue?style=flat-square)
![Stack](https://img.shields.io/badge/Stack-GJS%20%7C%20Three.js%20%7C%20Python%20%7C%20Rust%20%7C%20Go-informational?style=flat-square)

Standalone desktop 3D showcase suite (Room 1–3) extracted from [`ferrari-ubuntu`](https://github.com/ArkanFzi/ferrari-ubuntu). Loaded dynamically by the thin GNOME Shell 46 extension loader `noir-vitrine@arkan` via `~/.local/share/noir-vitrine/CURRENT`.

> **Configuration Note**: Room 3 (`lounge-rs/src/rooms/lab/`) and `oci-exporter/` use generic placeholder addresses (`100.64.0.1` / `100.64.0.2`, `oci-node`) and support environment overrides (`VITRINE_EXPORTER_ADDR`, etc.). Configure your own tailnet/host addresses locally.

## Architecture

```mermaid
flowchart LR
    EXT["noir-vitrine@arkan\n(GNOME 46 Loader)"] -->|"reads CURRENT"| VJS["vitrine.js\n(Runtime Shell Controller)"]
    VJS --> R1["Room 1: Garage 44\n(Atlas 3D + Carbon Plate)"]
    VJS --> LH["tools/lounge_host.py\n(127.0.0.1:45895)"]
    LH --> R2W["Room 2: lounge-app\n(Three.js WebGL Backend)"]
    LH --> R23["Room 2 & 3: lounge-rs\n(Rust wgpu + GStreamer VAAPI)"]
    BR["bridge/server.py\n(127.0.0.1:44044)\nMPRIS · LRCLIB · MV · FFT"] <--> R2W
    BR <--> R23
    OCI["oci-exporter\n(Go + systemd)"] -->|"HTTP /snapshot"| R23
```

## Rooms & Documentation

| Room | Name | Tag | Docs |
|---|---|---|---|
| 1 | Garage 44 (Hero 3D SF-26 / Terzo Atlas) | `v0.1.0-room1` | [docs/rooms/01-garage44.md](docs/rooms/01-garage44.md) |
| 2 | Driver's Private Audiophile Lounge | `v0.2.0-room2` | [docs/rooms/02-audiophile-lounge.md](docs/rooms/02-audiophile-lounge.md) |
| 3 | Lab (Native Rust Compositor & OCI Telemetry) | `v0.3.0-room3` | [docs/rooms/03-lab-oci.md](docs/rooms/03-lab-oci.md) |

## Repository Structure

| Path | Role |
|---|---|
| `vitrine.js` | Active GNOME Shell implementation (loaded via `CURRENT`) |
| `lyric_sync.js`, `time_solar.js` | Synced lyrics parser & 4-phase solar lighting helper |
| `atlas/` | Pre-rendered 36-pose atlases (`sf26.png`, `terzo.png`) |
| `assets/` | Carbon plate, smoke tile, crest, tone verifier target |
| `bridge/` | Local Python bridge (`127.0.0.1:44044`): MPRIS, LRCLIB, yt-dlp/SponsorBlock MV, PipeWire FFT |
| `lounge-app/` | Room 2 Three.js web frontend + Node tests |
| `lounge-rs/` | Native Rust compositor (`wgpu` Vulkan + GStreamer VAAPI) for Room 2 & Room 3 |
| `oci-exporter/` | Go telemetry exporter + systemd unit for Room 3 |
| `tools/` | Offline Blender exporters, render scripts, and parity/color verifiers |
| `NOTICE` | Third-party attribution (SF-26 CC-BY-4.0) |

## Quickstart & Development

```bash
# Sync build via noir-dev (companion script from ferrari-ubuntu)
noir-dev noir-vitrine@arkan sync
noir-dev noir-vitrine@arkan status

# Run local media/lyrics/FFT bridge
python3 bridge/server.py

# Build & test Room 2 web app
cd lounge-app && npm test && npm run build

# Run bridge unit tests
python3 -m unittest discover -s bridge/tests -p 'test_*.py'

# Build & test Room 3 native Rust compositor
cd lounge-rs && PATH="$HOME/.cargo/bin:$PATH" cargo test --release --offline
```

## Offline Asset Rebuild

Requires Blender + Pillow + numpy. Source model (`scene.gltf`, 201 MB) is intentionally excluded from git. Override defaults using `VITRINE_SRC`, `VITRINE_OUT`, `VITRINE_ATLAS`, and `VITRINE_PLATE_DIR`.

```bash
blender --background --python tools/render_turntable.py
python3 tools/pack_atlas.py
python3 tools/make_plate.py
```

## Companion Repositories

- [`ArkanFzi/ferrari-ubuntu`](https://github.com/ArkanFzi/ferrari-ubuntu) — Ubuntu 24.04 / GNOME 46 base theme, extensions, GDM/Plymouth, and installer.
- [`ArkanFzi/noir-island`](https://github.com/ArkanFzi/noir-island) — Standalone Dynamic Island extension.
