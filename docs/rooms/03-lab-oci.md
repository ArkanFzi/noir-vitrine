# Room 3 — Lab (Native Rust Compositor & OCI Telemetry)

![Room 3 Lab Overview](../gambar/room3-lab.jpg)

| Golden Hour | Night Phase |
|---|---|
| ![Room 3 Golden Hour](../gambar/room3-golden.jpg) | ![Room 3 Night Phase](../gambar/room3-night.jpg) |

## Overview

Native Wayland compositor (`app_id = noir-lounge`, built with `wgpu` Vulkan + GStreamer VAAPI) rendering Room 2 and Room 3 with 4-phase lighting, foreground occlusion masks, parallax depth, and live telemetry overlays from `oci-exporter`. Sightline glass wall connects directly back to Garage 44 and Audio Lounge.

## Subsystems

- **`lounge-rs/`**: Rust native renderer (Intel iGPU default, override `NOIR_LOUNGE_GPU=nvidia`). See [`lounge-rs/README.md`](../../lounge-rs/README.md) for sysroot, build profile, and diagnostics (`--probe`, `--export-surfaces`, `--render-test`, `--shot`).
- **`oci-exporter/`**: Go HTTP exporter with systemd service unit (`vitrine-oci-exporter.service`).
- **Tools**: `tools/render_lab.py`, `tools/verify_lab_shield.py`.

> **Configuration Note**: Placeholder addresses (`100.64.0.1`, `100.64.0.2`, `oci-node`) are used in-tree. Override locally via environment variables or flags (`VITRINE_EXPORTER_ADDR`, etc.) for live telemetry.

## Build & Tests

```bash
cd oci-exporter && go build .
cd lounge-rs && PATH="$HOME/.cargo/bin:$PATH" cargo test --release --offline
```
