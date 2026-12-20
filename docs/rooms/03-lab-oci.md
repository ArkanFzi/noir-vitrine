# Room 3 — Lab (Native Rust Compositor & OCI Telemetry)

- **Milestone Tag**: `v0.3.0-room3`
- **Primary Files**: `lounge-rs/`, `oci-exporter/`, `tools/render_lab.py`, `tools/verify_lab_shield.py`

## Overview

Native Wayland compositor (`app_id = noir-lounge`, built with `wgpu` Vulkan + GStreamer VAAPI) rendering Room 2 and Room 3 with 4-phase lighting, foreground occlusion masks, parallax depth, and live telemetry overlays from `oci-exporter`.

## Subsystems

- **`lounge-rs/`**: Rust native renderer (Intel iGPU default, override `NOIR_LOUNGE_GPU=nvidia`). See [`lounge-rs/README.md`](../../lounge-rs/README.md) for sysroot, build profile, and diagnostics (`--probe`, `--export-surfaces`, `--render-test`, `--shot`).
- **`oci-exporter/`**: Go HTTP exporter with systemd service unit (`vitrine-oci-exporter.service`).

> **Configuration Note**: Placeholder addresses (`100.64.0.1`, `100.64.0.2`, `oci-node`) are used in-tree. Override locally via environment variables or flags for live telemetry.

## Tests

```bash
cd lounge-rs && PATH="$HOME/.cargo/bin:$PATH" cargo test --release --offline
```
