# noir-vitrine

![Visibility](https://img.shields.io/badge/Visibility-Public-success?style=flat-square)
![Platform](https://img.shields.io/badge/GNOME%20Shell-46-blue?style=flat-square)
![Stack](https://img.shields.io/badge/Stack-GJS%20%7C%20Three.js%20%7C%20Python%20%7C%20Rust%20%7C%20Go-informational?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)

Three-room interactive 3D desktop showcase for **Ubuntu 24.04 / GNOME Shell 46**, extracted as a standalone repository from [`ferrari-ubuntu`](https://github.com/ArkanFzi/ferrari-ubuntu). Dynamically loaded by the thin extension stub `noir-vitrine@arkan` via `~/.local/share/noir-vitrine/CURRENT`.

## Gallery

### Room 1 — Garage 44
![Room 1 Garage 44 hero showcase](docs/gambar/room1-garage44.jpg)

### Room 2 — Driver's Private Audiophile Lounge
![Room 2 Audiophile Lounge live playback with coffee-table UI and TV panel](docs/gambar/room2-live.jpg)

### Room 3 — Lab (Hermes Control Tower & OCI Telemetry)
![Room 3 Lab native Rust compositor with garage sightline](docs/gambar/room3-lab.jpg)

| Room 1 (Night) | Room 2 (Night) | Room 3 (Golden Hour) |
|---|---|---|
| ![Room 1 night lighting](docs/gambar/room1-night.jpg) | ![Room 2 night lighting](docs/gambar/room2-night.jpg) | ![Room 3 golden hour lighting](docs/gambar/room3-golden.jpg) |

## Architecture

```mermaid
flowchart LR
    EXT["noir-vitrine@arkan\n(GNOME 46 Loader)"] -->|"reads CURRENT"| VJS["vitrine.js\n(6,697 lines)"]
    VJS --> R1["Room 1: Garage 44\n(36-pose Atlas + Carbon Plate)"]
    VJS --> LH["tools/lounge_host.py\n(127.0.0.1:45895)"]
    LH --> R2W["Room 2: lounge-app\n(Three.js WebGL Backend)"]
    LH --> R23["Room 2 & 3: lounge-rs\n(Rust wgpu + GStreamer VAAPI)"]
    BR["bridge/server.py\n(127.0.0.1:44044)\nMPRIS · LRCLIB · MV · FFT"] <--> R2W
    BR <--> R23
    OCI["oci-exporter\n(Go + systemd)"] -->|"HTTP /snapshot"| R23
```

## Rooms & Documentation

| Room | Name | Documentation |
|---|---|---|
| 1 | Garage 44 (SF-26 / Terzo 36-pose Atlas) | [docs/rooms/01-garage44.md](docs/rooms/01-garage44.md) |
| 2 | Driver's Private Audiophile Lounge | [docs/rooms/02-audiophile-lounge.md](docs/rooms/02-audiophile-lounge.md) |
| 3 | Lab (Native Rust Compositor & OCI Telemetry) | [docs/rooms/03-lab-oci.md](docs/rooms/03-lab-oci.md) |
| — | Native Rust Renderer Internals | [lounge-rs/README.md](lounge-rs/README.md) |

## Repository Structure

| Path | Role |
|---|---|
| `vitrine.js` | Active GNOME Shell implementation (6,697 lines, loaded via `CURRENT`) |
| `lyric_sync.js`, `time_solar.js` | Synced lyrics parser & 4-phase solar lighting helper |
| `atlas/` | Pre-rendered 36-pose atlases (`sf26.png`, `terzo.png`) |
| `assets/` | Carbon plate, smoke tile, crest, floor plaque, tone verifier target |
| `bridge/` | Local Python bridge (`127.0.0.1:44044`): MPRIS, LRCLIB, yt-dlp/SponsorBlock MV, PipeWire FFT |
| `lounge-app/` | Room 2 Three.js web frontend + Node tests |
| `lounge-rs/` | Native Rust compositor (`wgpu` Vulkan + GStreamer VAAPI) for Room 2 & Room 3 |
| `oci-exporter/` | Go telemetry exporter + systemd unit for Room 3 |
| `tools/` | Offline Blender exporters, render scripts, and parity/color verifiers |
| `docs/gambar/` | Optimized Room 1–3 gallery screenshots |
| `NOTICE` | Third-party attribution (SF-26 CC-BY-4.0) |

## Quickstart & Testing

```bash
# Sync build via noir-dev (companion script from ferrari-ubuntu)
noir-dev noir-vitrine@arkan sync
noir-dev noir-vitrine@arkan status

# Run local media/lyrics/FFT bridge
python3 bridge/server.py

# Room 2 web app tests & build
cd lounge-app && npm test && npm run build

# Bridge unit tests (62 tests)
python3 -m unittest discover -s bridge/tests -p 'test_*.py'

# Room 3 Go OCI exporter build check
cd oci-exporter && go build .

# Native Rust compositor tests
cd lounge-rs && PATH="$HOME/.cargo/bin:$PATH" cargo test --release --offline
```

> **Configuration Note**: Room 3 (`lounge-rs/src/rooms/lab/`) and `oci-exporter/` ship with generic placeholder addresses (`100.64.0.1`, `100.64.0.2`, `oci-node`) and support environment overrides (`VITRINE_EXPORTER_ADDR`, etc.) for connecting to your own tailnet/host telemetry endpoint.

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
