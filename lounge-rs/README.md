# noir-lounge-rs (Room 2 & Room 3 Native Renderer)

Native Rust Wayland compositor (`app_id = noir-lounge`) powering **Room 2 (Driver's Private Audiophile Lounge)** and **Room 3 (Lab / Hermes Control Tower & OCI Telemetry)**.
Backend selection: GSettings `lounge-backend` = `'chrome'` (default for Room 2 WebGL) or `'rust'` (native `wgpu` Vulkan).

| Room 2 (Audiophile Lounge) | Room 3 (Lab) |
|---|---|
| ![Room 2](../docs/gambar/room2-live.jpg) | ![Room 3](../docs/gambar/room3-lab.jpg) |

## Features

- **Shared Compositor Core (`src/core/`)**: 4-phase base + cross-blend, foreground occlusion masks, parallax depth, mipmap + 16x anisotropic sampling, zero-render pause when hidden.
- **Room 2 (`src/rooms/lounge/`)**:
  - H.264 MV streaming from `/mv/stream` on TV quad (NV12 shader, `RangeSrc` pull HTTP Range → `qtdemux` → VAAPI with `avdec_h264` fallback).
  - Synced/plain 4-line lyrics on credenza (`tiny-skia` + `fontdue`, amber glow on active line).
  - Interactive coffee-table UI (1600×840) with cached static layers, 48-band FFT waveform, and inverse homography hit-testing.
  - Ambient tube glow + vinyl glint synced to 10-band FFT; Ken-Burns art blur fallback on TV when paused.
- **Room 3 (`src/rooms/lab/`)**:
  - Control Tower desk, dual pillar cards, and OLED telemetry overlays fed by `oci-exporter` (`/snapshot`).
  - Uses placeholder host/IP defaults (`100.64.0.1`, `100.64.0.2`, `oci-node`) overridable via environment variables.
- **Navigation**: click doors, `Esc`, or `Alt+G` to send `POST /room` to `lounge_host.py`.

## Build

Requires Rust toolchain (`~/.cargo/bin/{rustc,cargo}`) and GStreamer dev libraries:

```bash
sudo apt install build-essential pkg-config \
  libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev \
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
  libglib2.0-dev
```

```bash
cd ~/noir-vitrine/lounge-rs
PATH="$HOME/.cargo/bin:$PATH" cargo build --release
```

*(If building against a local non-sudo sysroot under `~/.local/share/noir-lounge/{sysroot,pkgconfig}`, `.cargo/config.toml` provides the override; remove it once system packages are installed.)*

## Diagnostics (Headless)

- `--probe <url-mv-stream> <start_ms> [seconds]` — test MV decode/seek via GStreamer.
- `--export-surfaces <dir>` — export 2D surface PNGs (lyrics, table, TV UI).
- `--render-test <png> [art.png]` — full 1920×1080 offscreen `wgpu` composite.
- `--shot <png>` — capture live window after ~4s.

## Release Profile & Performance

- `opt-level = 3`, `lto = "thin"`, `codegen-units = 1`, `strip = true`, `panic = "abort"` (~9.7 MB binary).
- Copy the compiled binary to `~/.local/share/noir-lounge/bin/noir-lounge-rs`; `target/` can be safely deleted afterwards to save disk space.
- GPU defaults to Intel iGPU (`wgpu` Vulkan); override with `NOIR_LOUNGE_GPU=nvidia`.

## Tests

```bash
cd ~/noir-vitrine/lounge-rs
PATH="$HOME/.cargo/bin:$PATH" cargo test --release --offline
```
