# noir-lounge-rs (Phase 2)

Native Rust renderer for Room 2 (Driver's Private Audiophile Lounge).
Window: Wayland `app_id = noir-lounge`, desktop layer via `Meta.WaylandClient`.
Backend selection: GSettings `lounge-backend` = `'chrome'` (default) or `'rust'`.

## Status Phase 2

- Base 4 fase + cross-blend, foreground occlusion mask, parallax depth.
- Video MV H.264 dari `/mv/stream` di quad TV (shader NV12, contain, reflection).
- Sumber video: `RangeSrc` (pull HTTP Range) -> qtdemux -> VAAPI (`vah264dec`/`vapostproc`),
  fallback software `avdec_h264`. VAAPI memakai I420 capsfilter sebelum NV12.
- Seek awal & koreksi drift memakai pull mode qtdemux (fMP4 tidak bisa seek di push mode).
- Lirik 4 baris (mode synced + plain, preview intro, status NOT_FOUND) di surface credenza
  1344x300, digambar dengan tiny-skia + fontdue (Inter/DejaVu), glow amber di baris aktif.
- Coffee-table UI 1600x840 di surface `coffee_table_ui`: cover bulat (atau placeholder vinyl),
  judul/artis, waveform 48 band FFT, progress + knob, prev/play/next, ikon speaker + volume.
- Input table: inverse homography + koreksi parallax -> `hit_table_uv`; klik/drag
  play_pause/previous/next/seek/set_volume dikirim lewat WS `{type:"command",...}`.
- Ambient: tube glow + vinyl glint conic-gradient, screen blend, mengikuti level FFT 10 band
  dan `tSec` (0 saat host paused).
- TV fallback: Ken-Burns art blur 38s (shader, dari artwork `/art?url=`) + panel
  now-playing, atau STANDBY bila tidak ada track; video MV tetap prioritas saat playing.
- Artwork diambil via bridge HTTP `/art?url=` saat `playback.artUrl` berubah.
- Semua tekstur memakai mipmap + sampler anisotropi 16x.
- Keluar: klik pintu, Esc, Alt+G; POST `/room {"room":"room1"}` ke lounge host.
- Belum (di luar Phase 2): animasi pulse dot kicker TV, exit label hover, transisi fade
  antar mode TV (saat ini ganti langsung).

## Build

Toolchain Rust dipasang user-level lewat rustup: `~/.cargo/bin/{rustc,cargo}`.

Saat ini crate memakai sysroot dev lokal (ekstrak `.deb` tanpa sudo):

- `~/.local/share/noir-lounge/sysroot`
- `~/.local/share/noir-lounge/pkgconfig`
- `vitrine/lounge-rs/.cargo/config.toml` mengarah ke path lokal tersebut.

Paket sistem yang perlu diinstal permanen (butuh sudo):

```bash
sudo apt install build-essential pkg-config \
  libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev \
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
  libglib2.0-dev
```

Setelah paket sistem terpasang, hapus `lounge-rs/.cargo/config.toml` dan
sysroot lokal boleh dihapus.

Build:

```bash
cd ~/ferrari-ubuntu/vitrine/lounge-rs
PATH="$HOME/.cargo/bin:$PATH" cargo build --release
```

Runtime VAAPI/h264parse butuh plugin bad; bila belum terpasang di sistem:

```bash
GST_PLUGIN_PATH=~/.local/share/noir-lounge/sysroot/usr/lib/x86_64-linux-gnu/gstreamer-1.0 \
  ./target/release/noir-lounge-rs --frames ~/.local/share/noir-vitrine/frames \
  --state ~/.local/share/noir-vitrine/lounge-host-state.json --port 45895
```

Extension `vitrine.js` mengisi `GST_PLUGIN_PATH` otomatis untuk backend `rust`.
GPU default Intel iGPU (wgpu Vulkan, override `NOIR_LOUNGE_GPU=nvidia`).
Diagnostik tanpa jendela:

- `--probe <url-mv-stream> <start_ms> [detik]`: uji decode/seek MV via GStreamer.
- `--export-surfaces <dir>`: ekspor PNG permukaan 2D (lirik, table, TV UI) untuk QA visual.
- `--render-test <png> [art.png]`: komposit penuh 1920x1080 offscreen via wgpu (tanpa window).
- `--shot <png>`: jalankan window normal lalu simpan screenshot setelah ~4 detik.

## Optimasi storage & kecepatan

- Profil release: `opt-level = 3`, `lto = "thin"`, `codegen-units = 1`,
  `strip = true`, `panic = "abort"`. Binary turun dari 20 MB ke ~9.3 MB.
- `reqwest` tanpa fitur TLS (`rustls-tls` dihapus); Rust hanya memakai HTTP
  lokal `127.0.0.1` untuk bridge dan `/art`.
- Binary runtime dipasang di `~/.local/share/noir-lounge/bin/noir-lounge-rs`.
  Extension memakai path itu lebih dulu, lalu fallback ke `target/release`.
- `target/` bukan kebutuhan runtime. Setelah build + copy binary, isi
  `target/` (2–4 GB) aman dihapus untuk menghemat storage; build berikutnya
  sekitar 1 menit.
- Saat host `paused` (Room 2 tertutup jendela lain/mode terkunci), render dan
  upload frame dihentikan sampai state berubah.
- Layer statis coffee table (scrim, cover, judul, tombol) di-cache di
  `TableCache`; redraw 80 ms hanya menggambar waveform, progress, volume,
  dan ikon play/pause.
- Upload tekstur NV12 dan surface yang sudah sejajar 256 byte dilakukan
  tanpa salin/padding.

## Test

```bash
cd ~/ferrari-ubuntu/vitrine/lounge-rs
PATH="$HOME/.cargo/bin:$PATH" cargo test --release --offline
```

`scripts/validate.sh` di root repo juga menjalankan `cargo test --release --offline`.
