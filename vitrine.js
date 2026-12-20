// noir-vitrine — objek 3D di layer desktop.
//
// Dua mesin di belakang satu kunci `preset`:
//   sf26   -> atlas 36 pose Ferrari SF-26 (mesh asli, dirender offline dengan
//             Blender/Cycles), disampling per sel oleh efek GLSL di berkas ini.
//   lainnya-> Stage.js + preset raymarch noir-island, di-import lintas
//             extension. Terbukti di sesi ini: backend=glsl, actor masuk ke
//             Main.layoutManager._backgroundGroup index 2, sesudah
//             Meta_BackgroundActor (0) — di atas wallpaper, di bawah jendela.
//
// Kenapa jalur atlas tidak meminjam Stage island: island men-import Stage.js
// dari path aslinya, jadi URI modulnya ter-cache di proses shell; menambah
// hook tekstur di sana tidak akan terbaca tanpa membangun ulang island.
//
// Kenapa atlas dan bukan mesh 3D nyata di runtime: Clutter-14 tidak punya API
// mesh/glTF dan tidak ada zwlr-layer-shell di Wayland GNOME, jadi satu-satunya
// jalan fotorealistik adalah frame yang sudah dirender lalu dianimasikan
// per-sel — teknik sprite turntable, sama seperti yang dipakai wallpaper
// interaktif komersial.
//
// Berkas ini adalah build aktif yang dirotasi ~/.local/bin/noir-dev. Mengganti
// isinya tidak ada efeknya sampai build berikutnya dipakai; pakai sync.

import Cogl from 'gi://Cogl';
import Clutter from 'gi://Clutter';
import GdkPixbuf from 'gi://GdkPixbuf';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import GObject from 'gi://GObject';
import Meta from 'gi://Meta';
import Graphene from 'gi://Graphene';
import Pango from 'gi://Pango';
import PangoCairo from 'gi://PangoCairo';
import Shell from 'gi://Shell';
import Soup from 'gi://Soup';
import St from 'gi://St';
import cairo from 'cairo';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {
  parseLRC,
  sanitizeTrackQuery,
  pickBestLrclibCandidate,
  computeLyricWindow,
  canSlideTransition,
  advanceDeadReckonMs,
} from './lyric_sync.js';
import {
  computeDynamicTimeOfDayState,
  computeWeatherIntensity,
  parseIsoLocalHour,
  parseLocationCoords,
} from './time_solar.js';

const ISLAND_UUID = 'noir-island@arkan';
const TAG = 'noir-vitrine';

const ATLAS_PRESETS = {
  'sf26': GLib.build_filenamev([GLib.get_home_dir(), '.local', 'share',
    'noir-vitrine', 'atlas', 'sf26.png']),
  'terzo': GLib.build_filenamev([GLib.get_home_dir(), '.local', 'share',
    'noir-vitrine', 'atlas', 'terzo.png']),
};
const COLS = 6;
const ROWS = 6;
const CELLS = COLS * ROWS;
const CELL_W = 1280;
const CELL_H = 720;
const CELL_ASPECT = CELL_W / CELL_H;   // rasio satu sel atlas

// Komposisi konsep C. Angkanya diukur dari wallpaper asli (ferrari-livery-
// siang-race.png region lantai x1048-1673 y600-1080), bukan taksiran:
// lantai plate p95 3,8/255 dengan grain sigma 10,4 -> black point mobil harus
// dinaikkan ke 5/255 atau bodi hitamnya tenggelam, dan grain selebar sigma itu
// memang sudah ada di plate. Garis kontak TIDAK konstanta: ban menyentuh lantai
// di cv 0,717..0,903 tergantung yaw, jadi dikirim per pose lewat uniform uPose
// (kalau dipaksa satu angka tetap, pantulan dan pool lepas di pose samping).
const INSET_X = 0.5 / CELL_W;
const INSET_Y = 0.5 / CELL_H;

const FLOOR = 5 / 255;                       // black point plate
// Grade objek dikalibrasi ulang pada tangkapan HIDUP (build 48) melawan desain,
// diukur pada mask cat merah yang sama (r-b > 0,12, y > 560):
//   desain     : mean 0,251  p50 0,181  p90 0,506  kroma 0,242  mentok 0,0%
//   build 48   : mean 0,409  p50 0,390  p90 0,647  kroma 0,311  mentok 12,1%
// Jadi DIM_MUL 1,55 salah arah: bodi harusnya DITURUNKAN (menghapus clipping),
// lalu saturasinya NAIK karena cat desain lebih chromatic dari render mentah.
// Angka di bawah hasil pencarian /tmp/car50.py pada model yang sudah dibuktikan
// mereproduksi layar asli (selisih model vs hidup cuma 0,02 mean).
const DIM_MUL = 0.863;
const CURVE_LO = 0.307;                      // kurva naik dengan luminansi: gelap
const CURVE_SLOPE = 0.537;                   // ditekan keras, terang ditahan
const CURVE_MIN = 0.319;
// Bahu highlight. Knee 0,362 + soft 0,90 melipat puncak render (p90 mentah
// 0,831, 7,6% kanalnya sudah mentok 1,0) supaya tidak ada kanal yang jebol.
const HI_KNEE = 0.362;
const HI_SOFT = 0.901;
// Saturasi akhir bodi, sesudah kurva + bahu. DULU 1,459 hasil fit ke kroma
// desain (0,242); sekarang 1,0 = warna bawaan render. Keputusan user
// ("jangan dominan merah, pakai default/natural"), diukur pada sel hero
// (alpha>0,5): kroma mentah 0,149 -> 0,245 dengan SAT+GRADE, dan r-b bodi
// +0,199 -> +0,340. Jadi dua konstanta di bawah ini menyumbang +64% kroma
// dan +0,14 selisih merah-terhadap-biru di atas tekstur aslinya.
const CAR_SAT = 1.25;                        // vivid Ferrari red sesuai Image 1 (dinaikkan dari 1.0)
const GRADE = [1.0, 1.0, 1.0];
const GRAIN = 10.4 / 255;                    // sigma grain plate, per kanal

// Pool lantai: crimson sempit di bawah mobil (Image 1), bukan spotlight panggung oranye
const POOL_RGB = [190, 25, 15];              // pure crimson ground bounce
const POOL_A = 0.015;                        // redup dan sempit
const POOL_RX = 0.50;                        // dipersempit agar pas di bawah bodi
const POOL_RY = 0.38;
const POOL_DY = 0.046;                        // digeser turun dari garis tanah
const POOL_K = 4.5;
const POOL_G0 = 0.972;                        // dikali clamp(G0 + G1*lq, 0, 2)
// 0,361 dulu dinaikkan fit supaya lantai kanan mobil tidak tertinggal -0,019
// terang. Di layar hidup build 52 baliknya kebanjiran: pita paling bawah
// 0,184 padahal desain 0,121, dan cahaya yang membuncah di belakang mobil
// terbaca sorot lampu, bukan pantulan. Dipangkas; sisanya urusan bentuk wash
// (#17), bukan besaran pool.
const POOL_G1 = 0.15;

const SH_RGB = [5, 5, 7];                    // bayangan kontak: pool yang ditedahi
const SH_A = 0.60;                           // di wallpaper hitam ini hampir tak
const SH_RX = 0.70;                          // terlihat, tapi di dalam pool ia
const SH_RY = 0.17;                          // jadi satu-satunya occlusion
const SH_DY = 0.012;
const SH_K = 3.0;

const REFL_A0 = 0.06;                        // Fresnel: dekat ban lemah, jauh
const REFL_A1 = 0.22;                        // menguat, lalu pow(1-t) 1,4
const REFL_SPAN = 0.65;                      // cuma 65% tinggi badan
const REFL_BLUR = 0.010;                     // offset tap dalam uv u, naik dengan t

// Oklusi kontak per-ban + bounce merah. Keduanya gratis: alpha hasil cermin
// (r0.a) sudah mengukur "berapa banyak bodi di atas piksel lantai ini", jadi
// tidak perlu tap tekstur tambahan dan tidak perlu peta AO dari renderer.
// Bentuknya sama: prox^x (hanya dekat badan padat) dikali luruh kedalaman
// exp(-av/(d*mh)) — av, mh dan d semuanya satuan fraksi tinggi sel, jadi
// penyebutnya JANGAN dikali CELL_H. Build 50 dan 51 menulis exp(-av*CELL_H/
// (d*mh)): pada 1 px di bawah garis tanah faktor itu 8,7e-25, artinya oklusi
// kontak dan bounce merah keduanya mati total selama satu generasi penuh, dan
// itulah akar kritik "bayangan kontak terlalu tipis". Panjang luruh yang
// sebenarnya: 0,30*0,2579*720 = 56 px untuk bounce, 0,07*... = 13 px untuk
// kontak.
//
// Kontak dan bounce TIDAK datang dari fit: lantai di bawah siluet kita sendiri
// tidak terukur (/tmp/g52.py membuang region itu), jadi besarnya berasal dari
// pertimbangan fisik dan barunya dinilai di render. Yang ditala di fit hanya
// pool, bayangan lebar, dan kabut plat.
const BN_RGB = [210, 30, 20];                // crimson ground bounce
const BN_S = 0.75;
const BN_A = 0.04;                           // diredam agar tidak tumpah ke luar bodi
const BN_D = 0.30;                           // skala kedalaman, satuan mh
const BN_X = 1.0;                            // ketajaman proksimitas ke badan
const BN_G0 = 1.0;                           // gradiens sepanjang lantai
const BN_G1 = 0.35;                          // ...: depan mobil lebih kena
const CT_A = 0.75;                           // oklusi tepat di bawah kontak
const CT_D = 0.07;
const CT_X = 1.1;
// Penumbra kolong: inti kontak tidak cukup, dan melebarkan INTI menghasilkan
// cincin di sekeliling ban, bukan bayangan kolong. Suku kedua ini puncak geser
// CB_M di bawah garis tanah dengan bentuk gamma (naik cepat, luruh landai),
// sama seperti alasan light wrap pakai dua radius.
const CB_A = 0.35;
const CB_M = 0.11;                           // 0,11 * mh * 720 = 21 px
const CB_X = 0.9;

const SPEC_RGB = [250, 250, 250];            // garis catchlight di siluet atas
const SPEC_A = 0.42;                         // diperkuat dari 0.28 agar terbaca di layar
const SPEC_PX = 3 / CELL_H;                  // diperlebar dari 2px ke 3px
const SPEC_MIN_LUM = 0.16;

const FILL_RGB = [185, 195, 215];            // studio cold fill light (mitigasi shadow clipping)
const FILL_A = 0.045;

// Light wrap pakai dua radius, bukan satu: satu tap diagonal memberi cincin
// setebal radiusnya dengan tepi luar yang terpotong tegas (terlihat seperti
// stiker menempel), sementara blur gaussian di mock punya luruh 1/r. Dua
// radius dengan bobot turun meniru luruh itu tanpa perlu blur.
const WRAP_RGB = [220, 220, 230];            // neutral studio ambient, buang sisa hangat
const WRAP_A = 0.05;
const WRAP_F1 = 0.017;                       // radius dekat, satuan setengah lebar
const WRAP_F2 = 0.045;                       // radius jauh
const WRAP_W1 = 0.55;
const WRAP_W2 = 0.22;

// Kabut denoise renderer menebar alpha <=8/255 ke seluruh sel; dibiarkan saja
// plate gelap ikut menutupi lantai wallpaper di luar bodi mobil.
const ALPHA_KNEE = 0.035;
const HERO_CELL = 12;                        // yaw 120 derajat: moncong ke kiri,
                                             // sumbu -10,1 deg ~ garis merah wallpaper

const rgb = v => `vec3(${(v[0] / 255).toFixed(5)}, ${(v[1] / 255).toFixed(5)}, ${(v[2] / 255).toFixed(5)})`;
// Putar kroma warna cahaya tanpa menyentuh luminansinya, dievaluasi di JS jadi
// shader tetap memuat konstanta biasa. s=1 apa adanya, s=0 abu-abu seluma itu.
const tint = (v, s) => {
  const g = (v[0] * 0.2126 + v[1] * 0.7152 + v[2] * 0.0722);
  return v.map(x => g + (x - g) * s);
};
// Rotasi harus terjadi di ruang piksel, bukan ruang uv: uv sel 16:9 membuat
// sudut 9 derajat uv terbaca 16 derajat di layar. ASP mengalikan komponen u.
const ASP = CELL_ASPECT.toFixed(5);

// Diukur dari frame atlas (alpha>0,5 = badan padat), per sel: GARIS KONTAK di
// tengah sel, tengah, setengah lebar, setengah tinggi — semuanya uv sel. TABEL,
// bukan konstanta, karena badan mobil berputar di sekitar pivot: sisi terendah
// berpindah 0,703..0,896 dan tengahnya bergeser 0,45..0,57 ikut yaw.
//
// Kolom pertama dulu salah arti: itu tepi bawah bbox siluet, bukan tempat ban
// menyentuh lantai. Di pose hero bedanya 66 px (0,8175 vs 0,7253) karena titik
// terendah di frame adalah ban depan yang paling dekat kamera, sementara lantai
// di bawah tengah mobil ada 0,27 garis lebih tinggi. Semua yang disandarkan ke
// lantai (pool, oklusi kontak, bayangan, cermin) ikut turun 66 px: glow keluar
// di bawah moncong dan mobil terasa di atas karpet, bukan di atas lantai.
//
// Angka baru dari /tmp/mg50.py: semua puncak profil bawah dari 36 sel (140
// baris) di-fit ke satu kurva kosinus orde 4, karena siluet pada yaw dan -yaw
// adalah cerminan mendatar jadi MG(yaw) = MG(-yaw) itu wajib, dan kehilangan
// sayap/diffuser tertendang sendiri oleh loss Huber. Residu di pose hero 6 px.
const POSE = [
  [[0.8768, 0.5112, 0.2009, 0.2798], [0.8657, 0.5569, 0.2243, 0.2798], [0.8356, 0.5614, 0.2801, 0.2708], [0.7953, 0.5692, 0.3371, 0.2679], [0.7557, 0.5698, 0.3811, 0.2629], [0.7254, 0.5647, 0.4152, 0.253]],
  [[0.7084, 0.5552, 0.4369, 0.2411], [0.7032, 0.543, 0.4492, 0.2272], [0.705, 0.5368, 0.4565, 0.2133], [0.7086, 0.5324, 0.4587, 0.1984], [0.7116, 0.519, 0.4554, 0.2143], [0.7156, 0.5045, 0.442, 0.2351]],
  [[0.7253, 0.4916, 0.418, 0.2579], [0.7451, 0.4727, 0.3934, 0.2778], [0.7766, 0.4581, 0.3622, 0.2937], [0.8163, 0.4526, 0.3253, 0.3026], [0.856, 0.4537, 0.2796, 0.3075], [0.8855, 0.4615, 0.2249, 0.3115]],
  [[0.8963, 0.5061, 0.1925, 0.3115], [0.8855, 0.5497, 0.2204, 0.3115], [0.856, 0.5575, 0.2762, 0.3075], [0.8163, 0.5597, 0.3231, 0.3026], [0.7766, 0.5541, 0.3599, 0.2937], [0.7451, 0.5446, 0.3862, 0.2778]],
  [[0.7253, 0.5285, 0.4079, 0.2579], [0.7156, 0.5179, 0.4297, 0.2341], [0.7116, 0.5056, 0.4408, 0.2143], [0.7086, 0.4944, 0.4408, 0.1984], [0.705, 0.4922, 0.4375, 0.2133], [0.7032, 0.4827, 0.4336, 0.2272]],
  [[0.7084, 0.471, 0.4208, 0.2411], [0.7254, 0.4609, 0.3973, 0.253], [0.7557, 0.4542, 0.3638, 0.2629], [0.7953, 0.4542, 0.3192, 0.2679], [0.8356, 0.4542, 0.2701, 0.2738], [0.8657, 0.4615, 0.2204, 0.2798]],
].flat();

// Sudut GARIS TANAH tiap pose, radian: kemiringan tepi bawah siluet (titik ban
// menyentuh lantai). Bukan nol dan bukan konstanta — dari depan +1,1 deg sampai
// yaw 200 +17,3 deg. Pool, bayangan kontak, dan cermin pantulan wajib dirotasi
// searah garis ini; versi mendatar membuat glow keluar di bawah moncong dan ban
// belakang tampak mengambang (itu penyebab "objeknya menempel" di build 42).
const TILT = [
  [0.01912, 0.19069, 0.28740, 0.25027, 0.20321, 0.15714],
  [0.11578, 0.07605, 0.03253, -0.01282, -0.05675, -0.10306],
  [-0.15316, -0.19633, -0.23827, -0.27894, -0.30151, -0.20671],
  [-0.00481, 0.22132, 0.30221, 0.27562, 0.23635, 0.19286],
  [0.15796, 0.10753, 0.05991, 0.01353, -0.03817, -0.08074],
  [-0.12295, -0.16292, -0.20287, -0.25618, -0.28030, -0.15847],
].flat();

// Cadangan kalau uniform belum sampai ke pipeline.
const POSE_FALLBACK = POSE[HERO_CELL];

// Perubahan kunci ini butuh mesin baru: GType efeknya dibuat per build dan
// interval timer dikunci di konstruktor.
const REBUILD_KEYS = ['preset', 'fps'];
// Kunci ini cukup digeser/diubah ukurannya saja.
const PLACE_KEYS = ['anchor', 'width', 'height', 'margin-x', 'margin-y'];
// Plat saja: tidak menyentuh mesin mobil.
const PLATE_KEYS = ['plate', 'plate-fps'];
// Ganti laju saja: tidak perlu membangun ulang actor atau shader.
const RATE_KEYS = ['fps-idle'];
// Kunci penyebab jeda: cukup gerbang pause dihitung ulang.
const PAUSE_KEYS = ['pause-on-fullscreen', 'pause-on-maximized'];
// Kunci gerbang media: efeknya pindah laju, bukan jeda, jadi hitungannya
// terpisah dari PAUSE_KEYS.
const BUSY_KEYS = ['pause-on-busy'];
// Kunci seberapa dalam aliran melambat saat CPU sibuk: nilainya cuma mengubah
// pengali jam animasi, jadi tidak ada timer yang perlu dibangun ulang.
const LOAD_KEYS = ['flow-load-gain'];
// Kunci penjaga picture-uri: efeknya di luar schema kita, jadi dihitung sendiri.
const STATIC_KEYS = ['keep-static-background'];
// Kunci preset waktu (auto / morning / afternoon / golden / night) & batas DPR.
const TIME_KEYS = ['time-phase'];
const DPR_KEYS = ['dpr-cap'];
// Kunci host WebGL lounge: ganti mode/port = bangun ulang, sisanya cukup sinkron state.
const LOUNGE_KEYS = ['renderer-mode', 'show-room1-lyrics', 'pause-on-maximized', 'lounge-port'];

// Gerak: diam adalah default. Kursor menggeser actor (parallax murni, bukan
// ganti pose — selisih yaw ±3-8 derajat tetap di bawah resolusi atlas 10 derajat
// jadi tidak ada pose baru yang perlu dirender), dan pointer yang masuk area
// mobil memicu satu putaran penuh.
const AMP_X = 28;          // px pada simpangan maksimum (pointer di tepi layar)
const AMP_Y = 10;
const TAU = 250;           // konstanta redam ms; setara easing 200-400 ms
const POLL_IDLE = 100;     // ms: cuma menunggu pointer masuk
const POLL_ACTIVE = 16;    // ms: 60 Hz selama masih ada yang bergerak
// Diam harus murah. Pada preset layar-penuh hitRect() menutupi seluruh monitor
// sehingga 'inside' selalu benar dan polling dulu dipaksa cepat selamanya; yang
// tersisa sebagai sinyal berguna hanyalah "pointer baru saja bergerak".
const IDLE_MS = 3000;      // ms tanpa gerak pointer sebelum turun laju
const FPS_IDLE_DEFAULT = 8;
// Seberapa sering status pemutar media ditanya. 5 detik cukup: yang berubah di
// sini adalah laju wallpaper, bukan sesuatu yang harus terlihat seketika.
const BUSY_SEC = 5;
const DBUS_MS = 1500;
const MPRIS_PREFIX = 'org.mpris.MediaPlayer2.';
const MPRIS_PLAYER = 'org.mpris.MediaPlayer2.Player';
// Pemutar bawaan kalau belum ada yang terdeteksi. Spotify desktop memakai nama
// ini; web player muncul sebagai org.mpris.MediaPlayer2.chrome.instance*.
const MPRIS_SPOTIFY = 'org.mpris.MediaPlayer2.spotify';

// --- Warna album -------------------------------------------------------------
// Lampu tunnel diambil dari hue dominan sampul lagu. Sumbernya mpris:artUrl:
// Chromium menyimpan berkas sementara (file://), Spotify desktop memakai https.
// Spotify audio-features sudah ditutup untuk aplikasi baru, jadi sampul adalah
// satu-satunya sinyal warna yang stabil dan tanpa kunci API.
const ART_BINS = 24;
const ART_SAMPLE_PX = 64;      // grid sampel; 96x96 cukup, 500x500 cuma boros
const ART_MIX = 0.42;          // bobot warna album saat lagu berjalan
const ART_MIX_MAX = 0.60;      // plafon, supaya livery merah tidak hilang
const ART_RAMP_MS = 900;
const ART_CACHE_MAX = 24;

// Hue dominan, bukan rata-rata: rata-rata sampul hitam-putih selalu abu-abu,
// dan satu bidang oranye besar akan kalah oleh gradien biru yang lebih luas.
// Bobot tiap piksel = kecerahan x saturasi, jadi bayangan dan bingkai putih
// tidak ikut memilih. Warna yang dikembalikan sudah dinormalkan ke puncak 1.0:
// shader memakainya sebagai hue, bukan sebagai tingkat kecerahan.
const albumTint = (pb) => {
  try {
    const w = pb.get_width();
    const h = pb.get_height();
    if (!w || !h)
      return null;
    const px = pb.get_pixels();
    const rs = pb.get_rowstride();
    const nc = pb.get_n_channels();
    if (!px || nc < 3)
      return null;
    const step = Math.max(1, Math.ceil(Math.max(w, h) / ART_SAMPLE_PX));
    const bins = new Float32Array(ART_BINS);
    const hueOf = (r, g, b, mx, mn) => {
      const d = mx - mn;
      if (d <= 0)
        return -1;
      let hh;
      if (mx === r)
        hh = ((g - b) / d + 6) % 6;
      else if (mx === g)
        hh = (b - r) / d + 2;
      else
        hh = (r - g) / d + 4;
      return hh / 6;
    };
    const sample = (fn) => {
      for (let y = 0; y < h; y += step) {
        for (let x = 0; x < w; x += step) {
          const o = y * rs + x * nc;
          const r = px[o] / 255;
          const g = px[o + 1] / 255;
          const b = px[o + 2] / 255;
          const mx = Math.max(r, g, b);
          const mn = Math.min(r, g, b);
          if (mx < 0.12)
            continue;
          const sat = mx > 0 ? (mx - mn) / mx : 0;
          if (sat < 0.15)
            continue;
          const hue = hueOf(r, g, b, mx, mn);
          if (hue < 0)
            continue;
          fn(r, g, b, Math.min(ART_BINS - 1, Math.floor(hue * ART_BINS)),
            mx * sat);
        }
      }
    };
    sample((r, g, b, bin, wgt) => { bins[bin] += wgt; });
    let best = 0;
    for (let i = 1; i < ART_BINS; i++) {
      if (bins[i] > bins[best])
        best = i;
    }
    if (bins[best] <= 0)
      return null;
    let ar = 0, ag = 0, ab = 0, an = 0;
    sample((r, g, b, bin, wgt) => {
      if (bin !== best)
        return;
      ar += r * wgt;
      ag += g * wgt;
      ab += b * wgt;
      an += wgt;
    });
    if (!an)
      return null;
    let rgb = [ar / an, ag / an, ab / an];
    const peak = Math.max(...rgb) || 1;
    rgb = rgb.map(v => Math.min(1, v / peak));
    // 20% desaturasi: album neon tidak boleh membuat lampu jadi laser.
    const lum = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2];
    return rgb.map(v => v * 0.8 + lum * 0.2);
  } catch (e) {
    return null;
  }
};
const MOTION_SCHEMA = 'org.gnome.desktop.interface';
const MOTION_KEY = 'enable-animations';
// Grup background milik animasi workspace (ui/workspaceAnimation.js) dan milik
// overview bukan anak _backgroundGroup tempat hero menempel — keduanya dibuat
// dari Meta.Background, yang satu-satunya sumbernya adalah picture-uri. Jadi
// celah "wallpaper lama muncul saat pindah workspace" hanya bisa ditutup dari
// sisi kunci ini, bukan dari actor.
const BG_SCHEMA = 'org.gnome.desktop.background';
const BG_KEYS = ['picture-uri', 'picture-uri-dark'];

// ---- PLAT ----
// Wallpaper dirombak jadi plat carbon hidup: satu St.Widget seukuran monitor di
// _backgroundGroup, DI BELAKANG widget mobil. Teksturnya dihasilkan
// tools/make_plate.py (weave 7,9 px @ -46 derajat, vignette, wash lantai,
// perisai + wordmark Ferrari dire-material jadi logam brushed), lalu efek GLSL
// menggerakkan kabut, napasan wash, dan geseran uv ikut kursor. Platnya opaque
// so wallpaper lama tertutup penuh; kunci 'plate'=false mengembalikannya.
const PLATE_IMG = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'share',
  'noir-vitrine', 'assets', 'plate.png']);
const PLATE_SMOKE = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'share',
  'noir-vitrine', 'assets', 'plate-smoke.png']);

const PLATE_FPS_DEFAULT = 8;    // repaint per detik; 0 = plat diam, tanpa timer
const PLATE_FPS_MAX = 30;
// Parallax plat = fraksi kecil simpangan mobil: latar yang bergerak lebih
// sedikit dari objek terbaca lebih jauh. Gesernya lewat uv (uPar), bukan posisi
// actor — actor sudah seukuran monitor, digeser menyisakan tepi kosong.
const PLATE_PARALLAX = 0.18;
// Empat angka di bawah ini bukan selera: hasil grid search /tmp/cal47e.py yang
// menyamakan lima statistik plat dengan desain di region yang sama
// (bebas panel/dock/dial/siluet mobil). plat.png sendiri meleset: red% 5.9 vs
// 3.0 dan p95 0.126 vs 0.167, sedangkan corner-nya sudah cocok (0.055 vs 0.051)
// — jadi merah dibuang lewat saturasi, kekurangan terangnya ditutup lift yang
// hanya bekerja di ujung atas, keduanya tidak menyentuh dasar gelap.
const PLATE_SAT = 0.55;         // 1.0 = plat apa adanya, 0.0 = abu-abu
const PLATE_LIFT = 0.10;        // tambahan luma di puncak anyaman
const PLATE_LO = 0.06;          // lift mulai bekerja
const PLATE_HI = 0.22;          // lift penuh di atas luma ini
const WASH_HZ = 0.35;           // rad/detik -> satu napas ~18 detik
const SMOKE_TILES = 2.6;        // ubin kabut melintasi lebar monitor
const SMOKE_DRIFT1 = 0.006;     // uv/detik
const SMOKE_DRIFT2 = -0.004;
const SMOKE_GAIN = 0.35;        // puncak tambahan kabut, sebelum band
const SMOKE_KNEE = 0.35;        // ambang yang sama dipakai generator
const SMOKE_RGB = [1.0, 0.933, 0.889];  // rasio wash generator 0,135/0,126/0,120

// Dua medan cahaya plat. Ini bukan hiasan: plat build 49 datar (0.08-0.11 di
// seluruh layar) padahal desain naik sampai 0.168-0.177 di tengah-atas dan punya
// lantai merah yang makin hangat ke kanan (kroma 0.016 di kiri, 0.060 di dekat
// mobil). Angka di bawah keluaran /tmp/g53.py — coordinate descent 12 iterasi
// atas 13 knob, lawan 24 sel luma+kroma region plat murni (panel/dock/dial/
// logo/siluet dibuang), loss 0.646 -> 0.108.
//
// Kunci dikalikan (bukan ditambah) dan pusatnya dikurangi rata-rata kunci di
// seluruh layar (PLATE_KEY_MEAN, dipanggang dari grid yang sama) supaya medan
// ini memindahkan terang, tidak menambahkannya: rata-rata plat tetap 0.089.
// Kabut merah satu-satunya yang menambah — memang itu yang hilang.
const PLATE_KEY = [0.58630, -0.00568];       // uv layar, sedikit di atas tepi
const PLATE_KEY_R = [0.29000, 0.56515];      // sumbu elips x/y
const PLATE_KEY_M = [1.38324, 1.22434, 1.32158];
const PLATE_KEY_MEAN = 0.24545;
// Kabut merah plat. Run g52 dulu menalanya ke 5 bin coarse dan menghasilkan
// Gaussian simetris yang di layar terbaca seperti satu sorot lampu di kiri-tengah
// dengan lantai kanan gelap - itu persis kritik "gradasi merah terasa 2D".
// /tmp/g56.py menala ulang ke profil 21 kolom-x dengan target dihitung langsung
// dari ref, dan ternyata satu Gaussian tambah-warna tidak cukup: di kiri yang
// kurang HANYA kroma (luma sudah kelebihan) sedang di kanan yang kurang HANYA
// luma. Karena itu tiga medan, bukan satu: haze asimetris, angkatan luma netral
// di belakang mobil, dan penguat kroma yang mengunci luminansi.
const PLATE_HAZE = [0.43518, 1.08322];       // pusat: di bawah lantai, kiri
const PLATE_HAZE_R = [0.441, 0.133];         // sumbu-x KIRI / KANAN: desainnya
// tidak simetris - cahaya di kanan mobil datang dari badan, bukan dari lampu
// latar, jadi ekor haze harus dipangkas sementara sisanya dibiarkan melebar.
const PLATE_HAZE_RY = 0.194;
const PLATE_HAZE_G = 0.136;
const PLATE_HAZE_RGB = [92, 22, 10];         // 0,36/0,085/0,038 dalam 0..255
const PLATE_HAZE_S = 1.369;                  // kroma dinaikkan saat gain turun
// Angkatan luma hampir netral di belakang mobil: kroma lantai kanan sudah pas
// tapi gelapnya kurang 0,04-0,06, jadi yang dikirim harus terang tanpa warna.
const PLATE_GLOW = [0.899, 0.966];
const PLATE_GLOW_R = [0.250, 0.142];
const PLATE_GLOW_G = 0.071;
const PLATE_GLOW_RGB = [255, 199, 158];
const PLATE_GLOW_S = 0.0;                    // 0 = murni menaikkan terang
// Penguat kroma: c = L + (c-L)*(1+g*w). Luminansi hasil kali ini sama persis
// dengan sebelumnya (dot(L + (c-L)*k, LUM) = L), jadi dial ini tidak bisa
// menyuap loss lewat menggelapkan/menerangkan lantai.
const PLATE_CG = [0.300, 0.796];
const PLATE_CG_R = [0.112, 0.181];
const PLATE_CG_G = 1.060;

// Cogl.Pipeline tidak menjual get_context(), padahal unggah tekstur butuhnya.
// Handle diambil dari backend Clutter (selalu ada), fallback ke framebuffer
// milik paint context.
function coglContext(paintContext) {
  try {
    const ctx = Clutter.get_default_backend().get_cogl_context();
    if (ctx)
      return ctx;
  } catch (e) { /* jatuh ke framebuffer */ }
  try {
    const fb = paintContext?.get_framebuffer?.();
    if (fb)
      return fb.get_context();
  } catch (e) { /* tidak ada framebuffer */ }
  return null;
}

// GType tidak boleh didaftarkan dua kali dalam satu proses: tiap build
// noir-dev punya berkasnya sendiri (namanya dikunci ke nomor build) TAPI satu
// build bisa dibuat berkali-kali lewat enable/disable, jadi kelasnya di-cache.
const FX_CLASSES = new Map();

function makeFxClass(build) {
  if (FX_CLASSES.has(build))
    return FX_CLASSES.get(build);
  const cls = GObject.registerClass({GTypeName: `NoirVitrineAtlasFx_${build}`},
    class extends Shell.GLSLEffect {
      vfunc_build_pipeline() {
        this.add_glsl_snippet(Shell.SnippetHook.FRAGMENT,
          `uniform sampler2D uAtlas;
uniform float uCell;
uniform float uTop;
uniform vec4 uPose;
uniform float uTilt;
uniform float uRain;
vec2 noir_cell_uv(float cx, float cy, vec2 t) {
  return (vec2(cx, cy) + t) / vec2(${COLS}.0, ${ROWS}.0);
}
float noir_alpha(float cx, float cy, float u, float cv) {
  return texture2D(uAtlas, noir_cell_uv(cx, cy, vec2(
    clamp(u, ${INSET_X}, 1.0 - ${INSET_X}),
    clamp(cv, ${INSET_Y}, 1.0 - ${INSET_Y})))).a;
}
float noir_ring(float cx, float cy, float u, float cv, float du, float dv) {
  return max(max(noir_alpha(cx, cy, u + du, cv + dv),
                 noir_alpha(cx, cy, u - du, cv + dv)),
             max(noir_alpha(cx, cy, u + du, cv - dv),
                 noir_alpha(cx, cy, u - du, cv - dv)));
}
float noir_hash(vec2 p) {
  return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453);
}
// Bodi gelap tidak boleh di bawah black point plate, dan bagian yang kurang
// cahaya ditekan lagi supaya mobil tidak terlihat menempel di atas wallpaper.
vec3 noir_plate(vec3 c) {
  c *= vec3(${GRADE.join(', ')});
  float lum = dot(c, vec3(0.2126, 0.7152, 0.0722));
  float k = clamp(${CURVE_LO} + ${CURVE_SLOPE} * lum, ${CURVE_MIN}, 1.0);
  vec3 y = (c * ${DIM_MUL} + vec3(${FLOOR})) * k;
  float L = max(dot(y, vec3(0.2126, 0.7152, 0.0722)), 0.000001);
  float s = clamp((L - ${HI_KNEE}) / max(1.0 - ${HI_KNEE}, 0.000001), 0.0, 1.0);
  float Lt = L > ${HI_KNEE} ? ${HI_KNEE} + (L - ${HI_KNEE}) * (1.0 - ${HI_SOFT} * s) : L;
  y *= (Lt / L);
  // Saturasi terakhir, sesudah bahu: kalau ditaruh sebelum, lipatan bahu ikut
  // menarik kroma turun lagi dan target 0,242 tidak pernah kekejar.
  float Ly = dot(y, vec3(0.2126, 0.7152, 0.0722));
  return vec3(Ly) + (y - vec3(Ly)) * ${CAR_SAT};
}
`,
          `
  float u = cogl_tex_coord_in[0].x;
  float v = cogl_tex_coord_in[0].y;
  float cx = mod(uCell, ${COLS}.0);
  float cy = floor(uCell / ${COLS}.0);
  float cv = (v - uTop) / max(1.0 - uTop, 0.001);

  // uPose: garis kontak, tengah, setengah lebar, setengah tinggi badan padat
  // (koordinat uv sel, dikirim JS per frame karena ketiganya berubah ikut yaw).
  // Radius wajib max(): uniform yang belum sampai bernilai 0, dan 0 masuk ke
  // penyebut elips -> NaN -> SELURUH actor hilang tanpa pesan. Itu bukan teori:
  // build 40 kehilangan mobil persis karena jalur ini.
  float mg = uPose.x > 0.0 ? uPose.x : ${POSE_FALLBACK[0]};
  float mc = uPose.y > 0.0 ? uPose.y : ${POSE_FALLBACK[1]};
  float mw = max(uPose.z, 0.001);
  float mh = max(uPose.w, 0.001);

  // Frame garis tanah. au = jarak sepanjang lantai, av = tinggi di atas lantai.
  // Dengan uTilt 0 (ct 1, st 0) semua rumus di bawah kembali persis ke versi
  // mendatar build 42, jadi rotasi ini tidak mengubah apa pun di pose depan.
  float tl = clamp(uTilt, -0.35, 0.35);
  float ct = cos(tl);
  float st = sin(tl);
  float au = (u - mc) * ${ASP} * ct + (cv - mg) * st;
  float av = (cv - mg) * ct - (u - mc) * ${ASP} * st;

  // Pantulan diambil PALING AWAL dari rangkaian komposit. Selain untuk ra,
  // alpha-nya yang sudah dicerminkan mengukur hal lain: berapa banyak bodi di
  // atas piksel lantai ini. Itu yang dipakai oklusi kontak dan bounce merah di
  // bawah, jadi keduanya tidak butuh tap tekstur tambahan.
  float rt = clamp(av / (${REFL_SPAN} * 2.0 * mh), 0.0, 1.0);
  float bl = ${REFL_BLUR} * (0.3 + rt);
  vec2 ru = vec2(clamp(mc + (au * ct + av * st) / ${ASP},
                       ${INSET_X}, 1.0 - ${INSET_X}),
                 clamp(mg + (au * st - av * ct),
                       ${INSET_Y}, 1.0 - ${INSET_Y}));
  vec4 r0 = texture2D(uAtlas, noir_cell_uv(cx, cy, ru));
  vec4 r1 = texture2D(uAtlas, noir_cell_uv(cx, cy, vec2(ru.x - bl, ru.y)));
  vec4 r2 = texture2D(uAtlas, noir_cell_uv(cx, cy, vec2(ru.x + bl, ru.y)));
  float ra = (r0.a + r1.a + r2.a) / 3.0 * step(0.0, av) *
    (${REFL_A0} + ${REFL_A1} * rt) * pow(1.0 - rt, 1.4);
  ra *= (1.0 + clamp(uRain, 0.0, 1.0) * 0.75);
  float prox = clamp(r0.a, 0.0, 1.0) * step(0.0, av);
  float lq = au / (mw * ${ASP});

  // pool lantai: elips hangat, pengganti berkas persegi
  vec2 pq = vec2(au / (${POOL_RX} * mw * ${ASP}),
                 (av - ${POOL_DY} * mh) / (${POOL_RY} * mh));
  float outa = exp(-dot(pq, pq) * ${POOL_K}) * ${POOL_A} *
    clamp(${POOL_G0} + ${POOL_G1} * lq, 0.0, 2.0);
  vec3 outc = ${rgb(POOL_RGB)};

  // bounce merah: cahaya yang sudah menimpa bodi merah kembali ke lantai.
  // Adatif terhadap bentuk badan (prox), bukan elips buta — di pose samping
  // ia ikut mundur ke bawah sidepod, di pose depan ke bawah moncong.
  float bn = pow(prox, ${BN_X}) *
    exp(-max(av, 0.0) / (${BN_D} * mh)) * ${BN_A} *
    clamp(${BN_G0} - ${BN_G1} * lq, 0.0, 2.0);
  outc = mix(outc, ${rgb(tint(BN_RGB, BN_S))}, bn);
  outa = bn + outa * (1.0 - bn);

  // bayangan kontak: satu-satunya occlusion yang bisa dibuat efek ini, karena
  // tekstur wallpaper di belakang actor tidak terbaca dari shader
  vec2 sq = vec2(au / (${SH_RX} * mw * ${ASP}),
                 (av - ${SH_DY} * mh) / (${SH_RY} * mh));
  float sh = exp(-dot(sq, sq) * ${SH_K}) * ${SH_A};
  outc = mix(outc, ${rgb(SH_RGB)}, sh);
  outa = sh + outa * (1.0 - sh);

  outc = mix(outc, noir_plate((r0.rgb + r1.rgb + r2.rgb) / 3.0), ra);
  outa = ra + outa * (1.0 - ra);

  // Oklusi kontak: gelap sempit 13 px di bawah garis tanah, hanya di tempat
  // ada bodi. Elips bayangan lebar tidak bisa menggantikan ini — tanpa yang
  // terakhir bodi terbaca melayang, dan itu inti kritik "cut-out blending".
  float xn = max(av, 0.0) / (${CB_M} * mh);
  float kn = pow(prox, ${CT_X}) *
    exp(-max(av, 0.0) / (${CT_D} * mh)) * ${CT_A};
  float cb = pow(prox, ${CB_X}) * (xn * xn * exp(2.0 * (1.0 - xn))) * ${CB_A};
  kn = kn + cb * (1.0 - kn);
  outc = mix(outc, ${rgb(SH_RGB)}, kn);
  outa = kn + outa * (1.0 - kn);

  vec2 base_uv = vec2(clamp(u, ${INSET_X}, 1.0 - ${INSET_X}),
                      clamp(cv, ${INSET_Y}, 1.0 - ${INSET_Y}));
  vec4 car = texture2D(uAtlas, noir_cell_uv(cx, cy, base_uv));

  // Soft DoF di buritan: saat u > mc (sayap & buritan), beri 2-tap radial offset
  float dof = smoothstep(0.06, 0.42, u - mc);
  float dof_rad = dof * 0.0032;
  vec4 dof1 = texture2D(uAtlas, noir_cell_uv(cx, cy, base_uv + vec2(dof_rad, dof_rad * 0.5)));
  vec4 dof2 = texture2D(uAtlas, noir_cell_uv(cx, cy, base_uv - vec2(dof_rad, dof_rad * 0.5)));
  car = mix(car, (car + dof1 + dof2) / 3.0, dof * 0.65);

  // Haluskan siluet tepi dengan smoothstep
  float ca = smoothstep(${ALPHA_KNEE}, ${(ALPHA_KNEE + 0.045).toFixed(5)}, car.a) *
    step(-0.001, cv) * step(cv, 1.001);
  vec3 cc = noir_plate(car.rgb);

  // Cold studio fill light di sisi bayangan bodi kanan (u > mc, buritan/sidepod)
  float shadow_mask = (1.0 - smoothstep(0.04, 0.35, dot(cc, vec3(0.2126, 0.7152, 0.0722)))) *
    smoothstep(-0.05, 0.35, u - mc);
  cc = mix(cc, ${rgb(FILL_RGB)}, shadow_mask * ${FILL_A});

  // light wrap: spill diukur ke luar siluet tapi dipakai memudarkan warna bodi
  // DI DALAM tepinya. Versi pertama menaruh cahaya di luar objek dan hasilnya
  // terbaca seperti stiker menempel, bukan seperti objek kena cahaya ruangan.
  float du1 = ${WRAP_F1} * 2.0 * mw * 0.7071;
  float du2 = ${WRAP_F2} * 2.0 * mw * 0.7071;
  float asp = ${CELL_ASPECT.toFixed(5)};
  float spill = noir_ring(cx, cy, u, cv, du1, du1 * asp) * ${WRAP_W1} +
    noir_ring(cx, cy, u, cv, du2, du2 * asp) * ${WRAP_W2};
  cc = mix(cc, ${rgb(WRAP_RGB)}, (1.0 - clamp(spill, 0.0, 1.0)) * ${WRAP_A});

  // garis specular 2px di tepi atas siluet: merah menyumbang 21,3% luminansi,
  // tanpa garis terang bodi atasnya terbaca datar
  float above = noir_alpha(cx, cy, u, cv - ${SPEC_PX.toFixed(5)});
  float spec = ca * (1.0 - step(${ALPHA_KNEE}, above)) *
    step(${SPEC_MIN_LUM}, dot(car.rgb, vec3(0.2126, 0.7152, 0.0722))) * ${SPEC_A};
  cc = mix(cc, ${rgb(SPEC_RGB)}, spec);

  cc += vec3((noir_hash(gl_FragCoord.xy) - 0.5) * ${(2 * GRAIN).toFixed(5)});

  outc = mix(outc, cc, ca);
  outa = ca + outa * (1.0 - ca);
  // Premultiplied: blend default Clutter mengharapkan color sudah dikali alpha.
  // Warna lurus + set_blend custom terukur memberi koefisien DST NEGATIF di
  // alpha tengah (inversi warna di atas perisai kuning), bukan sekadar geser.
  cogl_color_out = vec4(clamp(outc, 0.0, 1.0) * outa, outa);`, true);
      }

      // get_pipeline() baru mengembalikan sesuatu setelah paint pertama, jadi
      // unggah + bind ditunda ke sini (satu kali).
      vfunc_paint_target(...args) {
        try {
          const pipe = this.get_pipeline();
          if (pipe && this._pending && !this._bound)
            this._bind(pipe, args[1]);
          // Paint pertama adalah momen pipeline benar-benar ada: kirim ulang
          // sel + pose yang tertunda supaya tidak ada frame NaN.
          this._upload();
        } catch (e) {
          log(`${TAG}: paint target — ${e.message}`);
        }
        super.vfunc_paint_target(...args);
      }

      setSource(pb) {
        this._pending = pb;
        this._bound = false;
      }

      setCell(i) {
        this._wantCell = i;
        this._upload();
      }

      setRain(r) {
        this._rain = r;
        this._upload();
      }

      // Lokasi uniform baru bisa diambil setelah pipeline ada, dan pipeline
      // baru ada setelah paint pertama. Versi sebelumnya menyimpan -1 secara
      // permanen begitu lookup pertama gagal, jadi uPose tidak pernah terkirim.
      _upload() {
        if (this._wantCell === undefined)
          return;
        if (this._cellLoc === undefined || this._cellLoc < 0) {
          try {
            this._cellLoc = this.get_uniform_location('uCell');
            this._poseLoc = this.get_uniform_location('uPose');
            this._tiltLoc = this.get_uniform_location('uTilt');
            this._rainLoc = this.get_uniform_location('uRain');
          } catch (e) {
            this._cellLoc = -1;
            this._poseLoc = -1;
            this._tiltLoc = -1;
            this._rainLoc = -1;
          }
        }
        if (this._cellLoc < 0) {
          if (!this._warned) {
            this._warned = true;
            log(`${TAG}: lokasi uniform tidak ketemu ` +
              `(uCell=${this._cellLoc} uPose=${this._poseLoc} ` +
              `uTilt=${this._tiltLoc})`);
          }
          return;
        }
        const i = this._wantCell % CELLS;
        try {
          this.set_uniform_float(this._cellLoc, 1, [i]);
          if (this._poseLoc >= 0)
            this.set_uniform_float(this._poseLoc, 4, POSE[i]);
          else if (!this._warned)
            log(`${TAG}: uPose tidak ada di pipeline`);
          if (this._tiltLoc >= 0)
            this.set_uniform_float(this._tiltLoc, 1, [TILT[i]]);
          else if (!this._warned)
            log(`${TAG}: uTilt tidak ada di pipeline`);
          if (this._rainLoc >= 0)
            this.set_uniform_float(this._rainLoc, 1, [this._rain || 0.0]);
          this._warned = true;
        } catch (e) {
          // uniform yang di-optimize keluar kompiler bukan error
        }
      }

      setTop(t) {
        if (this._topLoc === undefined) {
          try {
            this._topLoc = this.get_uniform_location('uTop');
          } catch (e) {
            this._topLoc = -1;
          }
        }
        if (this._topLoc < 0)
          return;
        try {
          this.set_uniform_float(this._topLoc, 1, [t]);
        } catch (e) {
          // uniform yang di-optimize keluar kompiler bukan error
        }
      }

      _bind(pipe, paintContext) {
        const pb = this._pending;
        try {
          const ctx = coglContext(paintContext);
          if (!ctx)
            throw new Error('Cogl.Context tidak ditemukan');
          const fmt = pb.n_channels === 4
            ? Cogl.PixelFormat.RGBA_8888 : Cogl.PixelFormat.RGB_888;
          this._tex = Cogl.Texture2D.new_from_data(ctx, pb.width, pb.height,
            fmt, pb.rowstride, pb.get_pixels());
          if (!this._tex)
            throw new Error('new_from_data mengembalikan null');
          pipe.set_layer_texture(1, this._tex);
          pipe.set_uniform_1i(pipe.get_uniform_location('uAtlas'), 1);
          this._bound = true;
          log(`${TAG}: atlas terikat ${pb.width}x${pb.height} grid ${COLS}x${ROWS}`);
        } catch (e) {
          this._pending = null;
          log(`${TAG}: unggah atlas gagal — ${e.message}`);
        }
      }
    });
  FX_CLASSES.set(build, cls);
  return cls;
}

function texFromPixbuf(ctx, pb) {
  const fmt = pb.n_channels === 4
    ? Cogl.PixelFormat.RGBA_8888 : Cogl.PixelFormat.RGB_888;
  const tex = Cogl.Texture2D.new_from_data(ctx, pb.width, pb.height, fmt,
    pb.rowstride, pb.get_pixels());
  if (!tex)
    throw new Error('new_from_data mengembalikan null');
  return tex;
}

const PLATE_FX_CLASSES = new Map();

function makePlateFxClass(build) {
  if (PLATE_FX_CLASSES.has(build))
    return PLATE_FX_CLASSES.get(build);
  const cls = GObject.registerClass({GTypeName: `NoirVitrinePlateFx_${build}`},
    class extends Shell.GLSLEffect {
      vfunc_build_pipeline() {
        this.add_glsl_snippet(Shell.SnippetHook.FRAGMENT,
          `uniform sampler2D uPlate;
uniform sampler2D uSmoke;
uniform float uTime;
uniform vec2 uPar;
uniform float uRain;
uniform float uTurbo;
uniform float uMusic;
uniform vec3 uAlbum;
uniform float uAlbumMix;
float noir_smoke(vec2 t) {
  return texture2D(uSmoke, fract(t)).r;
}
float noir_plate_hash(vec2 p) {
  return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123);
}
float noir_plate_ripples(vec2 uv, float t) {
  vec2 st = uv * vec2(24.0, 14.0);
  vec2 id = floor(st);
  vec2 gv = fract(st) - 0.5;
  float h = noir_plate_hash(id);
  float dropTime = fract(t * 1.8 + h);
  float dist = length(gv);
  float ring = sin(dist * 31.415 - dropTime * 18.0) * exp(-dist * 6.0) * (1.0 - dropTime);
  return clamp(ring * step(dropTime, 0.95), 0.0, 1.0);
}
`,
          `
  vec2 t = cogl_tex_coord_in[0].xy;
  vec3 c = texture2D(uPlate, clamp(t + uPar, vec2(0.0), vec2(1.0))).rgb;
  const vec3 LUM = vec3(0.2126, 0.7152, 0.0722);

  float br = 0.5 + 0.5 * sin(uTime * ${WASH_HZ.toFixed(5)});

  // Merahnya plat sudah kebabalan sejak generator, jadi dibuang lebih dulu;
  // kalau tidak, sisa napas di bawah ikut mendorong red% menjauh dari desain.
  float L0 = dot(c, LUM);
  c = vec3(L0) + (c - vec3(L0)) * ${PLATE_SAT.toFixed(5)};

  // Dua kabut berlawanan arah: satu arah saja terbaca seperti layarnya digeser,
  // dua arah saling menumpuk jadi drift yang tidak punya arah tegas.
  vec2 sc = vec2(${SMOKE_TILES.toFixed(3)}, ${(SMOKE_TILES * 0.5625).toFixed(3)});
  float s = noir_smoke(t * sc + vec2(uTime * ${SMOKE_DRIFT1.toFixed(5)}, 0.0)) * 0.6 +
    noir_smoke(t * sc + vec2(uTime * ${SMOKE_DRIFT2.toFixed(5)}, uTime * ${(SMOKE_DRIFT2 * 0.35).toFixed(5)})) * 0.4;
  s = max(s - ${SMOKE_KNEE.toFixed(3)}, 0.0);

  // Kabut cuma boleh ada di kotak yang sama dengan yang dipakai generator
  // (x 1500..1900, puncak y 550) — di luar itu platnya terlalu bersih.
  float band = smoothstep(0.60, 0.95, t.x) * exp(-pow((t.y - 0.5) / 0.24, 2.0));
  c += vec3(${(SMOKE_RGB[0] * SMOKE_GAIN).toFixed(5)}, ${(SMOKE_RGB[1] * SMOKE_GAIN).toFixed(5)}, ${(SMOKE_RGB[2] * SMOKE_GAIN).toFixed(5)}) * s * band * (0.85 + 0.30 * br);

  // Napas yang sebenarnya: anyaman paling terang naik 0.075..0.125, dasar plat
  // dan sudut layar tidak berubah. Rata-rata wkt (br=0.5) = PLATE_LIFT pas.
  float up = smoothstep(${PLATE_LO.toFixed(3)}, ${PLATE_HI.toFixed(3)}, dot(c, LUM));
  c += up * ${PLATE_LIFT.toFixed(5)} * (0.75 + 0.50 * br);

  // Medan cahaya paling akhir: fit-nya dijalankan di atas keluaran plat ini
  // (setelah saturasi, kabut dan lift), bukan di atas plate.png. Jarak elips
  // lewat dot(), bukan pow(), karena pow(basis negatif, ...) undefined di GLSL.
  vec2 ka = t - vec2(${PLATE_KEY[0].toFixed(5)}, ${PLATE_KEY[1].toFixed(5)});
  ka /= vec2(${PLATE_KEY_R[0].toFixed(5)}, ${PLATE_KEY_R[1].toFixed(5)});
  float key = exp(-dot(ka, ka)) - ${PLATE_KEY_MEAN.toFixed(5)};
  c *= vec3(1.0 + ${PLATE_KEY_M[0].toFixed(5)} * key,
            1.0 + ${PLATE_KEY_M[1].toFixed(5)} * key,
            1.0 + ${PLATE_KEY_M[2].toFixed(5)} * key);
  // Kolam cahaya di lantai ikut warna album. key bisa negatif di tepi elips,
  // jadi di-clamp dulu supaya pinggirnya tidak jadi gelap berwarna.
  c += uAlbum * (uAlbumMix * 0.14 * clamp(key, 0.0, 1.0));

  vec2 ha = t - vec2(${PLATE_HAZE[0].toFixed(5)}, ${PLATE_HAZE[1].toFixed(5)});
  ha.x /= ha.x < 0.0 ? ${PLATE_HAZE_R[0].toFixed(5)} : ${PLATE_HAZE_R[1].toFixed(5)};
  ha.y /= ${PLATE_HAZE_RY.toFixed(5)};
  c += mix(${rgb(tint(PLATE_HAZE_RGB, PLATE_HAZE_S))}, uAlbum, uAlbumMix * 0.40) *
    (${PLATE_HAZE_G.toFixed(5)} * exp(-dot(ha, ha)));

  vec2 ga = (t - vec2(${PLATE_GLOW[0].toFixed(5)}, ${PLATE_GLOW[1].toFixed(5)})) /
    vec2(${PLATE_GLOW_R[0].toFixed(5)}, ${PLATE_GLOW_R[1].toFixed(5)});
  c += mix(${rgb(tint(PLATE_GLOW_RGB, PLATE_GLOW_S))}, uAlbum, uAlbumMix * 0.45) *
    (${PLATE_GLOW_G.toFixed(5)} * exp(-dot(ga, ga)));

  vec2 qa = (t - vec2(${PLATE_CG[0].toFixed(5)}, ${PLATE_CG[1].toFixed(5)})) /
    vec2(${PLATE_CG_R[0].toFixed(5)}, ${PLATE_CG_R[1].toFixed(5)});
  float L1 = dot(c, LUM);
  c = L1 + (c - L1) * (1.0 + ${PLATE_CG_G.toFixed(5)} * exp(-dot(qa, qa)));

  // Efek cuaca basah & riak hujan
  if (uRain > 0.01) {
    float floorMask = smoothstep(0.40, 0.70, t.y);
    c *= (1.0 - uRain * 0.20 * floorMask);
    float rip = noir_plate_ripples(t, uTime) * uRain * floorMask;
    c += vec3(rip * 0.12);
  }

  if (uMusic > 0.01) {
    float pulse = clamp(sin(uTime * 7.5), 0.0, 1.0) * uMusic;
    c += vec3(0.06, 0.01, 0.01) * pulse;
  }

  // Alpha 1: premultiplied = warna lurus. Plat menutup wallpaper, dan 'plate'
  // =false melepas actor ini whole, bukan menipiskannya.
  cogl_color_out = vec4(clamp(c, 0.0, 1.0), 1.0);`, true);
      }

      vfunc_paint_target(...args) {
        try {
          const pipe = this.get_pipeline();
          if (pipe && this._pending && !this._bound)
            this._bind(pipe, args[1]);
          this._upload();
        } catch (e) {
          log(`${TAG}: plat paint target — ${e.message}`);
        }
        super.vfunc_paint_target(...args);
      }

      setSources(plate, smoke) {
        this._pending = {plate, smoke};
        this._bound = false;
      }

      setTime(t) {
        this._t = t;
        this._upload();
      }

      setPar(x, y) {
        this._px = x;
        this._py = y;
        this._upload();
      }

      setRain(r) {
        this._rain = r;
        this._upload();
      }

      setMusic(m) {
        this._music = m;
        this._upload();
      }

      setAlbum(rgb, mix) {
        this._album = rgb;
        this._albumMix = mix;
        this._upload();
      }

      // Sama seperti atlas: lokasi uniform baru ada setelah paint pertama, jadi
      // lookup gagal tidak boleh disimpan permanen sebagai -1.
      _upload() {
        if (this._t === undefined)
          return;
        if (this._tLoc === undefined || this._tLoc < 0 ||
            this._pLoc === undefined || this._pLoc < 0 ||
            this._rLoc === undefined || this._rLoc < 0 ||
            this._mLoc === undefined || this._mLoc < 0 ||
            this._aLoc === undefined || this._aLoc < 0 ||
            this._mixLoc === undefined || this._mixLoc < 0) {
          try {
            this._tLoc = this.get_uniform_location('uTime');
            this._pLoc = this.get_uniform_location('uPar');
            this._rLoc = this.get_uniform_location('uRain');
            this._mLoc = this.get_uniform_location('uMusic');
            this._aLoc = this.get_uniform_location('uAlbum');
            this._mixLoc = this.get_uniform_location('uAlbumMix');
          } catch (e) {
            this._tLoc = -1;
            this._pLoc = -1;
            this._rLoc = -1;
            this._mLoc = -1;
            this._aLoc = -1;
            this._mixLoc = -1;
          }
        }
        if (this._tLoc < 0 && this._pLoc < 0 && this._rLoc < 0 &&
            this._mixLoc < 0) {
          if (!this._warned) {
            this._warned = true;
            log(`${TAG}: plat: lokasi uniform tidak ketemu ` +
              `(uTime=${this._tLoc} uPar=${this._pLoc} uRain=${this._rLoc})`);
          }
          return;
        }
        this._warned = true;
        try {
          if (this._tLoc >= 0)
            this.set_uniform_float(this._tLoc, 1, [this._t]);
          if (this._pLoc >= 0)
            this.set_uniform_float(this._pLoc, 2,
              [this._px || 0, this._py || 0]);
          if (this._rLoc >= 0)
            this.set_uniform_float(this._rLoc, 1, [this._rain || 0.0]);
          if (this._mLoc >= 0)
            this.set_uniform_float(this._mLoc, 1, [this._music || 0.0]);
          if (this._aLoc >= 0 && this._album)
            this.set_uniform_float(this._aLoc, 3, this._album);
          if (this._mixLoc >= 0)
            this.set_uniform_float(this._mixLoc, 1, [this._albumMix || 0]);
        } catch (e) {
          // uniform yang di-optimize keluar kompiler bukan error
        }
      }

      _bind(pipe, paintContext) {
        const pb = this._pending;
        try {
          const ctx = coglContext(paintContext);
          if (!ctx)
            throw new Error('Cogl.Context tidak ditemukan');
          this._texPlate = texFromPixbuf(ctx, pb.plate);
          this._texSmoke = texFromPixbuf(ctx, pb.smoke);
          pipe.set_layer_texture(1, this._texPlate);
          pipe.set_layer_texture(2, this._texSmoke);
          pipe.set_uniform_1i(pipe.get_uniform_location('uPlate'), 1);
          pipe.set_uniform_1i(pipe.get_uniform_location('uSmoke'), 2);
          this._bound = true;
          log(`${TAG}: plat terikat ${pb.plate.width}x${pb.plate.height} ` +
            `+ kabut ${pb.smoke.width}x${pb.smoke.height}`);
        } catch (e) {
          this._pending = null;
          log(`${TAG}: unggah plat gagal — ${e.message}`);
        }
      }
    });
  PLATE_FX_CLASSES.set(build, cls);
  return cls;
}

// Dibungkus supaya _attach/_place/_unload tidak perlu tahu mesin mana yang
// dipakai: bentuknya sama dengan Stage island (widget, backend, ready,
// play/stop/destroy).
class AtlasStage {
  constructor({width, height, fps, build, atlasPath}) {
    const pb = GdkPixbuf.Pixbuf.new_from_file(atlasPath || ATLAS_PRESETS['sf26']);
    this.widget = new St.Widget({reactive: false});
    this._fx = new (makeFxClass(build))();
    this._fx.setSource(pb);
    this.widget.add_effect_with_name('noir-vitrine-atlas', this._fx);
    this.setSize(width, height);
    this._interval = Math.max(Math.round(1000 / Math.max(fps, 1)), 20);
    this._cell = HERO_CELL;
    this._spin = 0;
    this._timer = 0;
    this._destroyed = false;
    this.backend = 'atlas';
    this.ready = true;
    this._fx.setCell(this._cell);
  }

  // Sel atlas punya rasio sendiri; kalau widget lebih tinggi, sisinya dipakai
  // pool dan bayangan kontak dan sub-rect sel turun ke dasar (uTop = batas atas
  // sel).
  setSize(width, height) {
    this.widget.set_size(width, height);
    const carH = width / CELL_ASPECT;
    this._fx.setTop(Math.max(0, 1 - carH / height));
    this.widget.queue_redraw();
  }

  // Area pemicu hanya sub-rect sel: strip kosong di atas mobil (sisa tinggi
  // widget) jangan ikut menghidupkan animasi.
  hitRect() {
    const w = this.widget.width;
    const h = this.widget.height;
    const cellH = Math.min(h, Math.round(w / CELL_ASPECT));
    return {x: this.widget.x, y: this.widget.y + (h - cellH), w, h: cellH};
  }

  setRain(r) {
    this._rain = r;
    if (this._fx) {
      this._fx.setRain(r);
      this._fx.queue_repaint();
    }
  }

  showCell(i) {
    this._cell = i;
    try {
      this._fx.setCell(i);
      this._fx.queue_repaint();
    } catch (e) {
      log(`${TAG}: ganti pose gagal — ${e.message}`);
    }
  }

  // Satu putaran 360 derajat lalu berhenti di pose awal. Dipanggil saat pointer
  // masuk area mobil; tidak antre, jadi spamma tidak menumpuk kerja.
  spin() {
    if (this._destroyed || this._spin)
      return false;
    this._spin = GLib.timeout_add(GLib.PRIORITY_DEFAULT, this._interval, () => {
      const next = (this._cell + 1) % CELLS;
      this.showCell(next);
      if (next === HERO_CELL) {
        this._spin = 0;
        return GLib.SOURCE_REMOVE;
      }
      return GLib.SOURCE_CONTINUE;
    });
    return true;
  }

  // play()/stop() dipertahankan sebagai wajah yang sama dengan Stage island.
  // Diam sekarang default: tidak ada timer rotasi yang jalan terus.
  play() {
    if (this._destroyed)
      return;
    this.widget.show();
    this.showCell(this._cell || HERO_CELL);
  }

  stop() {
    if (this._spin)
      GLib.source_remove(this._spin);
    this._spin = 0;
    if (this._timer)
      GLib.source_remove(this._timer);
    this._timer = 0;
    this.widget?.hide();
  }

  destroy() {
    this.stop();
    this._destroyed = true;
    this._fx = null;
  }
}

// Actor plat: satu St.Widget selebar monitor, ditambahkan SEBELUM widget mobil
// supaya urutan di _backgroundGroup jadi wallpaper -> plat -> mobil -> jendela.
// Timer sendiri, terpisah dari fps mobil: plat boleh hidup di 8 fps sementara
// mobil tetap 24 fps saat disentuh.
class PlateStage {
  constructor({width, height, fps, build, t0}) {
    this._t0 = t0 || (GLib.get_monotonic_time() / 1e6);
    this._destroyed = false;
    this._timer = 0;
    this._px = 0;
    this._py = 0;
    this.backend = 'plate';
    this.ready = true;
    this.widget = new St.Widget({reactive: false});
    this._fx = new (makePlateFxClass(build))();
    this._fx.setSources(GdkPixbuf.Pixbuf.new_from_file(PLATE_IMG),
      GdkPixbuf.Pixbuf.new_from_file(PLATE_SMOKE));
    this.widget.add_effect_with_name('noir-vitrine-plate', this._fx);
    this.setSize(width, height);
    this.setFps(fps);
  }

  setSize(width, height) {
    this._w = Math.max(width, 1);
    this._h = Math.max(height, 1);
    this.widget.set_size(this._w, this._h);
  }

  setRain(r) {
    this._rain = r;
    if (this._fx) {
      this._fx.setRain(r);
      this.widget.queue_redraw();
    }
  }

  setTurbo(t) {
    this._turbo = t;
    if (this._fx) {
      this._fx.setTurbo(t);
      this.widget.queue_redraw();
    }
  }

  setMusic(m) {
    this._music = m ? 1.0 : 0.0;
    if (this._fx && this._fx.setMusic) {
      this._fx.setMusic(this._music);
      this.widget.queue_redraw();
    }
  }

  // Warna album hanya bias lampu. mix=0 berarti shader memakai warna asli,
  // jadi berhenti memutar lagu cukup menurunkan mix, tanpa mengganti tekstur.
  setAlbum(rgb, mix) {
    this._album = rgb;
    this._albumMix = mix;
    if (this._fx?.setAlbum) {
      this._fx.setAlbum(rgb, mix);
      this.widget.queue_redraw();
    }
  }

  setDoorHover(v) {
    const h = Math.max(0, Math.min(1, Number(v) || 0));
    if (this._doorHover === h)
      return;
    this._doorHover = h;
    this._fx?.setDoor?.(this._doorFocus || 0, h);
    if (!this._on)
      this.widget.queue_redraw();
  }

  setDoorFocus(v) {
    const f = Math.max(0, Math.min(1, Number(v) || 0));
    if (this._doorFocus === f)
      return;
    this._doorFocus = f;
    this._fx?.setDoor?.(f, this._doorHover || 0);
    if (!this._on)
      this.widget.queue_redraw();
  }

  // Posisi pintu baja di layar (normalized 0..1), sudah termasuk offset parallax.
  doorRectNorm() {
    const sx = -(this._px || 0) * DOOR_DEPTH_FACTOR * (HERO_TEX_W / 1920);
    const sy = -(this._py || 0) * DOOR_DEPTH_FACTOR * (HERO_TEX_H / 1080);
    return {
      x: DOOR_RECT_NORM.x + sx,
      y: DOOR_RECT_NORM.y + sy,
      w: DOOR_RECT_NORM.w,
      h: DOOR_RECT_NORM.h,
    };
  }

  _checkTurboOverride() {
    const overrideFile = GLib.build_filenamev([GLib.get_home_dir(),
      '.local', 'share', 'noir-vitrine', 'TURBO_OVERRIDE']);
    if (GLib.file_test(overrideFile, GLib.FileTest.EXISTS)) {
      try {
        const [, bytes] = GLib.file_get_contents(overrideFile);
        const val = parseFloat(new TextDecoder().decode(bytes).trim());
        if (!isNaN(val))
          return Math.max(0.0, Math.min(1.0, val));
      } catch (e) {}
    }
    return null;
  }

  setFps(fps) {
    this._interval = fps > 0
      ? Math.max(Math.round(1000 / Math.min(fps, PLATE_FPS_MAX)), 20) : 0;
    if (this._timer) {
      this._stopTimer();
      this._startTimer();
    }
  }

  // Geseran dibaca dalam uv, jadi bobot parallax tidak berubah saat monitor
  // berganti ukuran.
  setParallax(dx, dy) {
    if (this._destroyed || !this._fx)
      return;
    const ux = dx * PLATE_PARALLAX / this._w;
    const uy = dy * PLATE_PARALLAX / this._h;
    // ~1 px: di bawah ini tidak ada gunanya memicu repaint full-monitor.
    if (Math.abs(ux - this._px) < 0.0006 && Math.abs(uy - this._py) < 0.0006)
      return;
    this._px = ux;
    this._py = uy;
    this._fx.setPar(ux, uy);
    if (!this._timer)
      this.widget.queue_redraw();
  }

  _startTimer() {
    if (this._timer || !this._interval || this._destroyed)
      return;
    this._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, this._interval, () => {
      if (this._destroyed || !this._fx)
        return GLib.SOURCE_REMOVE;
      this._fx.setTime(GLib.get_monotonic_time() / 1e6 - this._t0);
      this.widget.queue_redraw();
      return GLib.SOURCE_CONTINUE;
    });
  }

  _stopTimer() {
    if (this._timer)
      GLib.source_remove(this._timer);
    this._timer = 0;
  }

  // false = WCAG: wash/kabut berhenti, plat tetap tergambar (diam).
  animate(on) {
    if (on)
      this._startTimer();
    else
      this._stopTimer();
  }

  play() {
    if (this._destroyed)
      return;
    this.widget.show();
    this._startTimer();
  }

  stop() {
    this._stopTimer();
    this.widget?.hide();
  }

  destroy() {
    this._stopTimer();
    this._destroyed = true;
    this._fx = null;
  }
}

// ---- HERO / MARANELLO BRUTALIST ATRIUM ----
// preset 'tunnel' sekarang memakai scene Maranello Brutalist Atrium hasil
// tools/render_hero.py (4 fase pencahayaan Cycles: morning, afternoon, golden,
// night + depth + streamline + wall micro-texture). Shader runtime mencampur
// dua fase waktu berdekatan secara halus sesuai jam sistem, menambah volumetric
// light shafts + debu mikro, dan mengalirkan streamline tipis amber->putih.
const HERO_PRESET = 'tunnel';
const HERO_FRAMES_DIR = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'share',
  'noir-vitrine', 'frames']);
const HERO_IMG = GLib.build_filenamev([HERO_FRAMES_DIR, 'hero.png']);
const HERO_PHASES = {
  morning: GLib.build_filenamev([HERO_FRAMES_DIR, 'hero-morning.png']),
  afternoon: GLib.build_filenamev([HERO_FRAMES_DIR, 'hero-afternoon.png']),
  golden: GLib.build_filenamev([HERO_FRAMES_DIR, 'hero-golden.png']),
  night: GLib.build_filenamev([HERO_FRAMES_DIR, 'hero-night.png']),
};
const HERO_DEPTH = GLib.build_filenamev([HERO_FRAMES_DIR, 'hero-depth.png']);
const HERO_LINES_IMG = GLib.build_filenamev([HERO_FRAMES_DIR, 'hero-lines.png']);
const HERO_WALL_MICRO = GLib.build_filenamev([HERO_FRAMES_DIR, 'wall-micro.png']);
const HERO_OUTDOOR_MASK = GLib.build_filenamev([HERO_FRAMES_DIR, 'outdoor-mask.png']);
const HERO_META_PATH = GLib.build_filenamev([HERO_FRAMES_DIR, 'atrium-meta.json']);
const HERO_STATIC = GLib.build_filenamev([HERO_FRAMES_DIR, 'hero-static.png']);
// Wallpaper statis Room 2 untuk overview / transisi workspace / lock screen.
const LOUNGE_PHASES = {
  morning: GLib.build_filenamev([HERO_FRAMES_DIR, 'lounge-morning.png']),
  afternoon: GLib.build_filenamev([HERO_FRAMES_DIR, 'lounge-afternoon.png']),
  golden: GLib.build_filenamev([HERO_FRAMES_DIR, 'lounge-golden.png']),
  night: GLib.build_filenamev([HERO_FRAMES_DIR, 'lounge-night.png']),
};

// ---- WEBGL LOUNGE (Phase 2+) ----
// Renderer alternatif: Three.js (vitrine/lounge-app) di-host Chrome kiosk
// Wayland sebagai window desktop (di bawah semua jendela). 'hero-static'
// mempertahankan HeroStage lama sebagai cadangan.
const LOUNGE_RENDERER = 'webgl-lounge';
const LOUNGE_PORT_DEFAULT = 45895;
// Pakai repo standalone noir-vitrine lebih dulu; fallback ke checkout lama
// ferrari-ubuntu/vitrine bila masih ada.
function _resolveVitrineRepo() {
  const home = GLib.get_home_dir();
  const candidates = [
    GLib.build_filenamev([home, 'noir-vitrine']),
    GLib.build_filenamev([home, 'ferrari-ubuntu', 'vitrine']),
  ];
  for (const dir of candidates) {
    if (GLib.file_test(GLib.build_filenamev([dir, 'tools', 'lounge_host.py']),
      GLib.FileTest.EXISTS))
      return dir;
  }
  return candidates[0];
}
const LOUNGE_REPO_VITRINE = _resolveVitrineRepo();
const LOUNGE_APP_DIR = GLib.build_filenamev([LOUNGE_REPO_VITRINE, 'lounge-app']);
const LOUNGE_HOST_SCRIPT = GLib.build_filenamev([LOUNGE_REPO_VITRINE, 'tools', 'lounge_host.py']);
const LOUNGE_STATE_FILE = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'share',
  'noir-vitrine', 'lounge-host-state.json']);
const LOUNGE_CHROME_PROFILE = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'share',
  'noir-vitrine', 'chrome-lounge-profile']);
// renderD129 = Intel iGPU (0x8086); renderD128 = NVIDIA RTX 2050. Wallpaper
// harian tidak boleh membangunkan GPU diskrit.
// Cari node DRM iGPU (Intel 0x8086) secara dinamis. Node renderD* tidak dijamin
// urutannya; di laptop hybrid, renderD128 = Intel dan renderD129 = NVIDIA.
// Memaksa renderD129 membuat Chrome Wayland crash di GPU process dan WebGL gagal.
function _detectIgpuNode() {
  try {
    const dir = Gio.File.new_for_path('/sys/class/drm');
    const en = dir.enumerate_children('standard::name', Gio.FileQueryInfoFlags.NONE, null);
    const nodes = [];
    let info;
    while ((info = en.next_file(null))) {
      const name = info.get_name();
      if (!/^renderD\d+$/.test(name))
        continue;
      let vendor = '';
      try {
        const [, bytes] = GLib.file_get_contents(`/sys/class/drm/${name}/device/vendor`);
        vendor = new TextDecoder().decode(bytes).trim();
      } catch (e) {}
      nodes.push({ name, vendor });
    }
    nodes.sort((a, b) => Number(a.name.slice(7)) - Number(b.name.slice(7)));
    const pick = nodes.find(n => n.vendor === '0x8086') ||
      nodes.find(n => n.vendor !== '0x10de') || nodes[0];
    if (pick)
      return `/dev/dri/${pick.name}`;
  } catch (e) {}
  return '/dev/dri/renderD128';
}
const LOUNGE_IGPU_NODE = _detectIgpuNode();

// ---- Hybrid Cycles 2.5D: Door Portal Room 1 -> Room 3 ----
// Proyeksi pinhole kamera render_hero.py untuk pintu baja (workshop_door_root)
// ke layar 1920x1080. Depth dinding belakang = 0.337 (hero-depth.png).
// Area pintu baja yang terlihat di frame hero. Bagian bawah leaf tertutup
// sayap belakang mobil mulai y≈441 px, jadi kotak berhenti di sana.
const DOOR_RECT_NORM = {
  x: 827.3 / 1920,
  y: 219.7 / 1080,
  w: (936.6 - 827.3) / 1920,
  h: (441.0 - 219.7) / 1080,
};
const DOOR_CENTER_NORM = [881.9 / 1920, 330.3 / 1080];
const DOOR_DEPTH_FACTOR = 0.25 + 0.75 * 0.337;
const DOOR_ZOOM_MS = 800;
const ROOM1 = 'room1';
const ROOM2 = 'room2';
const ROOM3 = 'room3';
// Portal Room 1 -> Room 3: layar laptop di atas kabinet perkakas merah
// (proyeksi hero 1920x1080, overscan 19x11 px sudah dikompensasi).
const LAB_RECT_NORM = {
  x: (463.0 - 19.0) / 1920.0,
  y: (416.0 - 11.0) / 1080.0,
  w: (537.0 - 463.0) / 1920.0,
  h: (466.0 - 416.0) / 1080.0,
};
const BRIDGE_PORT = 44044;
const BRIDGE_SCRIPT = GLib.build_filenamev([LOUNGE_REPO_VITRINE, 'bridge', 'server.py']);
const LOUNGE_EVENT_FILE = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'share',
  'noir-vitrine', 'lounge-host-event.json']);

const WALL_QUAD_DEFAULT = [
  [54, 136],
  [495, 149],
  [502, 326],
  [60, 328],
];

function loadAtriumMeta() {
  try {
    if (GLib.file_test(HERO_META_PATH, GLib.FileTest.EXISTS)) {
      const [, bytes] = GLib.file_get_contents(HERO_META_PATH);
      const parsed = JSON.parse(new TextDecoder().decode(bytes));
      if (Array.isArray(parsed?.wall_quad_1920x1080) && parsed.wall_quad_1920x1080.length === 4)
        return parsed;
    }
  } catch (e) {
    log(`${TAG}: atrium-meta.json tidak terbaca — ${e.message}`);
  }
  return { wall_quad_1920x1080: WALL_QUAD_DEFAULT };
}

const HERO_FPS_DEFAULT = 14;
const HERO_FPS_MAX = 48;
const HERO_PARALLAX = 0.65;
const HERO_TEX_W = 1958;
const HERO_TEX_H = 1102;
const HERO_PERIODS = 2.2;
const HERO_LINE_AMBER = [1.0, 0.765, 0.471];
const HERO_LINE_WHITE = [1.0, 0.953, 0.871];
const HERO_NIGHT_LINE_GOLD = [1.000, 0.722, 0.424];
const HERO_NIGHT_LINE_ROSSO = [0.851, 0.137, 0.180];
const HERO_LINE_A = 0.62;
const HERO_NIGHT_LINE_A = 0.52;
const HERO_SPEED = 0.44;

const LOAD_SEC = 2;
const FLOW_GAIN_DEFAULT = 25;
const FLOW_GAIN_MAX = 80;
const FLOW_EMA = 0.25;

const HERO_FX_CLASSES = new Map();

function makeHeroFxClass(build) {
  if (HERO_FX_CLASSES.has(build))
    return HERO_FX_CLASSES.get(build);
  const cls = GObject.registerClass({GTypeName: `NoirVitrineHeroFx_${build}`},
    class extends Shell.GLSLEffect {
      vfunc_build_pipeline() {
        this.add_glsl_snippet(Shell.SnippetHook.FRAGMENT,
          `uniform sampler2D uPhaseA;
uniform sampler2D uPhaseB;
uniform sampler2D uDepth;
uniform sampler2D uLines;
uniform sampler2D uOutdoorMask;
uniform float uPhaseMix;
uniform float uNightMix;
uniform float uSunStr;
uniform vec3 uSunCol;
uniform float uTime;
uniform vec2 uPar;
uniform float uRain;
uniform float uTurbo;
uniform float uMusic;
uniform vec3 uAlbum;
uniform float uAlbumMix;
uniform float uDoorFocus;
uniform float uDoorHover;

float noir_rain_hash(vec2 p) {
  return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123);
}

float noir_ripples(vec2 uv, float t) {
  // Percikan air berperspektif di atas aspal outdoor (gepeng vertikal karena sudut kamera rendah)
  vec2 st = uv * vec2(34.0, 74.0);
  vec2 id = floor(st);
  vec2 gv = fract(st) - 0.5;
  float h = noir_rain_hash(id);
  if (h < 0.35)
    return 0.0;
  float dropTime = fract(t * 1.85 + h * 1.37);
  float dist = length(gv);
  float wave = sin(dist * 24.0 - dropTime * 15.0) * exp(-dist * 7.5);
  float env = smoothstep(0.45, 0.12, dist) * (1.0 - dropTime) * step(dropTime, 0.90);
  return clamp(wave * env, 0.0, 1.0);
}

float noir_rain_streaks(vec2 uv, float t) {
  vec2 slant = vec2(uv.x + uv.y * 0.14, uv.y);
  float acc = 0.0;
  for (int i = 0; i < 2; i++) {
    float fi = float(i);
    vec2 sc = slant * vec2(115.0 + fi * 48.0, 14.0 + fi * 7.0);
    sc.y -= t * (9.5 + fi * 4.2);
    vec2 id = floor(sc);
    vec2 gv = fract(sc) - 0.5;
    float h = noir_rain_hash(id + vec2(fi * 17.3, 5.1));
    float vis = step(0.84, h);
    float thin = smoothstep(0.14, 0.02, abs(gv.x + (h - 0.92) * 0.4));
    float seg = smoothstep(0.48, 0.05, abs(gv.y));
    acc += vis * thin * seg * (0.65 - fi * 0.25);
  }
  return clamp(acc, 0.0, 1.0);
}

float noir_dust_layer(vec2 uv, float t, float scale, vec2 vel) {
  vec2 p = uv * scale + vel * t;
  vec2 id = floor(p);
  vec2 gv = fract(p) - 0.5;
  float h1 = noir_rain_hash(id);
  float h2 = noir_rain_hash(id + vec2(37.2, 91.7));
  vec2 offset = vec2(sin(t * 0.45 + h1 * 6.283), cos(t * 0.35 + h2 * 6.283)) * 0.24;
  float dist = length(gv - offset);
  float speck = smoothstep(0.11, 0.015, dist) * step(0.84, h1);
  float twinkle = 0.5 + 0.5 * sin(t * 1.3 + h2 * 6.283);
  return speck * twinkle;
}
`,
          `
  vec2 t = cogl_tex_coord_in[0].xy;
  vec2 tBase = t;
  const vec3 LUM = vec3(0.2126, 0.7152, 0.0722);
  // Door Portal: push-in sinematik mengarah ke pintu baja (0..1 = 0.8 dtk)
  if (uDoorFocus > 0.0001) {
    vec2 doorC = vec2(${DOOR_CENTER_NORM[0].toFixed(6)}, ${DOOR_CENTER_NORM[1].toFixed(6)});
    t = doorC + (t - doorC) * (1.0 - 0.62 * uDoorFocus);
  }

  // Exact 1:1 native screen-to-sensor ratio (1958x1102 menyediakan ±19x11px margin parallax tanpa zoom/downscaling)
  vec2 o = (t - vec2(0.5)) * vec2(${(1920.0 / HERO_TEX_W).toFixed(6)}, ${(1080.0 / HERO_TEX_H).toFixed(6)}) + vec2(0.5);
  float d = texture2D(uDepth, o).r;
  vec2 uv = o + uPar * (0.25 + 0.75 * d);
  vec2 cuv = clamp(uv, vec2(0.0), vec2(1.0));

  // Interpolasi halus 2 fase pencahayaan atrium
  vec3 cA = texture2D(uPhaseA, cuv).rgb;
  vec3 cB = texture2D(uPhaseB, cuv).rgb;
  vec3 c = mix(cA, cB, clamp(uPhaseMix, 0.0, 1.0));

  // Sentuhan warna album sangat halus di highlight saat musik berjalan
  float albL = dot(c, LUM);
  c += uAlbum * (uAlbumMix * 0.06 * smoothstep(0.32, 0.88, albL) * (1.0 - smoothstep(0.45, 0.78, d)));

  // Subtle warm filmic exposure lift (menjaga zona bayangan kiri dinding tetap teduh)
  c *= 1.07;
  float rightWarm = smoothstep(0.24, 0.82, cuv.x);
  c += uSunCol * (0.014 * uSunStr * rightWarm);

  // Continuous 1-tap Signed Distance Field (SDF) streamlines — bebas phase bleed & nol multi-tap loop
  vec4 L = texture2D(uLines, cuv);
  float core = smoothstep(0.76, 0.90, L.a);
  float halo = smoothstep(0.18, 0.78, L.a) * 0.42;
  float glow = core + halo;
  float ph = L.r * ${HERO_PERIODS.toFixed(3)} - uTime * ${HERO_SPEED.toFixed(5)} + L.g * 0.37;
  float wave = 0.5 + 0.5 * sin(6.283185 * ph);
  float flow = 0.42 + 0.58 * pow(wave, 1.8);
  float pulse = 0.90 + 0.10 * sin(uTime * ${(0.25 * 6.283185).toFixed(5)});
  if (uMusic > 0.01) {
    pulse *= (1.0 + 0.12 * sin(uTime * 3.0) * uMusic);
  }
  vec3 amber = vec3(${HERO_LINE_AMBER.map(v => v.toFixed(3)).join(', ')});
  vec3 softW = vec3(${HERO_LINE_WHITE.map(v => v.toFixed(3)).join(', ')});
  vec3 lineCol = mix(amber, softW, wave * 0.72);
  vec3 nightGold = vec3(${HERO_NIGHT_LINE_GOLD.map(v => v.toFixed(3)).join(', ')});
  vec3 nightRosso = vec3(${HERO_NIGHT_LINE_ROSSO.map(v => v.toFixed(3)).join(', ')});
  float tailAccent = smoothstep(0.42, 0.92, L.r);
  vec3 nightCol = mix(nightGold, nightRosso, tailAccent * 0.65);
  nightCol = mix(nightCol, vec3(1.0, 0.86, 0.68), wave * 0.28 * (1.0 - tailAccent));
  lineCol = mix(lineCol, nightCol, clamp(uNightMix, 0.0, 1.0));
  lineCol = mix(lineCol, uAlbum, uAlbumMix * 0.18);
  float lineAlpha = mix(${HERO_LINE_A.toFixed(5)}, ${HERO_NIGHT_LINE_A.toFixed(5)}, clamp(uNightMix, 0.0, 1.0));
  float wallGuard = smoothstep(0.24, 0.40, cuv.x);
  float lampA = glow * L.b * flow * lineAlpha * (0.48 + 0.52 * d) * pulse * wallGuard;
  c += lineCol * lampA;

  // 3 berkas god rays diagonal ultra-halus (#FFC478, opasitas 0.05-0.09) menyapu udara dari kaca kanan ke mobil
  float diag = (1.0 - cuv.x) * 0.56 + cuv.y * 0.44;
  float shaftA = exp(-pow((diag - 0.30) / 0.085, 2.0));
  float shaftB = exp(-pow((diag - 0.50) / 0.095, 2.0)) * 0.88;
  float shaftC = exp(-pow((diag - 0.70) / 0.105, 2.0)) * 0.72;
  float slats = (shaftA + shaftB + shaftC) * (0.72 + 0.28 * cos(diag * 22.0 - 0.5));
  float beamZone = smoothstep(0.28, 0.88, cuv.x) * smoothstep(0.04, 0.42, cuv.y) * smoothstep(0.98, 0.46, cuv.y);
  float shaft = slats * beamZone * uSunStr * (0.42 + 0.58 * d);
  vec3 shaftCol = mix(uSunCol, vec3(1.0, 0.769, 0.471), 0.65);
  c += shaftCol * clamp(shaft * 0.068, 0.0, 0.09);

  // Debu mikro melayang pelan di dalam berkas cahaya matahari
  float dust1 = noir_dust_layer(cuv, uTime, 38.0, vec2(-0.012, -0.018));
  float dust2 = noir_dust_layer(cuv, uTime * 0.8, 62.0, vec2(-0.008, -0.014));
  float dust = (dust1 * 0.65 + dust2 * 0.45) * beamZone * uSunStr;
  c += uSunCol * (dust * 0.24);

  // Efek hujan ketat HANYA di luar ruangan di balik kaca kanan (aspal outdoor & rintik udara luar)
  if (uRain > 0.01) {
    vec3 om = texture2D(uOutdoorMask, cuv).rgb;
    float outAir = smoothstep(0.15, 0.75, om.r);
    float outGround = smoothstep(0.15, 0.75, om.g);
    c *= (1.0 - uRain * 0.22 * outGround);
    float rip = noir_ripples(uv, uTime) * uRain * outGround;
    c += vec3(0.75, 0.82, 0.92) * (rip * 0.09);
    float streak = noir_rain_streaks(cuv, uTime) * uRain * outAir;
    c += mix(vec3(0.55, 0.65, 0.82), vec3(0.95, 0.88, 0.76), 1.0 - uNightMix) * (streak * 0.11);
  }

  // Vignette arsitektural tipis
  vec2 vg = (t - vec2(0.5)) * vec2(1.0, 1.25);
  c *= 1.0 - 0.16 * dot(vg, vg) * 2.0;

  // Door Portal hover: celah cahaya amber hangat di tepi kiri/kanan pintu baja
  if (uDoorHover > 0.001) {
    float dx0 = ${DOOR_RECT_NORM.x.toFixed(6)};
    float dx1 = ${(DOOR_RECT_NORM.x + DOOR_RECT_NORM.w).toFixed(6)};
    float dy0 = ${DOOR_RECT_NORM.y.toFixed(6)};
    float dy1 = ${(DOOR_RECT_NORM.y + DOOR_RECT_NORM.h).toFixed(6)};
    float vmask = smoothstep(dy0 - 0.012, dy0 + 0.02, tBase.y) *
                  smoothstep(dy1 + 0.012, dy1 - 0.02, tBase.y);
    float slitL = exp(-pow((tBase.x - dx0) / 0.0035, 2.0));
    float slitR = exp(-pow((tBase.x - dx1) / 0.0035, 2.0));
    float halo = exp(-pow((tBase.x - dx0) / 0.014, 2.0)) * 0.34 +
                 exp(-pow((tBase.x - dx1) / 0.014, 2.0)) * 0.34;
    float slit = (slitL + slitR) * 0.85 + halo;
    c += vec3(1.0, 0.68, 0.34) * (slit * vmask * uDoorHover);
  }

  // Crossfade amber hangat selama transisi ke Room 2
  if (uDoorFocus > 0.0001) {
    float wf = smoothstep(0.0, 1.0, uDoorFocus);
    c = mix(c, vec3(1.0, 0.70, 0.38) * 0.92, wf * wf);
  }

  cogl_color_out = vec4(clamp(c, 0.0, 1.0), 1.0);`, true);
      }

      vfunc_paint_target(...args) {
        try {
          const pipe = this.get_pipeline();
          if (pipe && this._pending && !this._bound)
            this._bind(pipe, args[1]);
          if (pipe && this._bound && this._dirtyPhases)
            this._swapPhaseTextures(pipe, args[1]);
          this._upload();
        } catch (e) {
          log(`${TAG}: hero paint target — ${e.message}`);
        }
        super.vfunc_paint_target(...args);
      }

      setSources(phasesPb, depth, lines, outdoorMask) {
        this._pending = { phasesPb, depth, lines, outdoorMask };
        this._bound = false;
        this._texCache = new Map();
      }

      setPhaseState(phaseA, phaseB, mix, nightMix, sunStr, sunCol) {
        if (this._phaseA !== phaseA || this._phaseB !== phaseB) {
          this._phaseA = phaseA;
          this._phaseB = phaseB;
          this._dirtyPhases = true;
        }
        this._phaseMix = mix;
        this._nightMix = nightMix;
        this._sunStr = sunStr;
        this._sunCol = sunCol;
        this._upload();
      }

      setTime(t) {
        this._t = t;
        this._upload();
      }

      setPar(x, y) {
        this._px = x;
        this._py = y;
        this._upload();
      }

      setRain(r) {
        this._rain = r;
        this._upload();
      }

      setTurbo(t) {
        this._turbo = t;
        this._upload();
      }

      setMusic(m) {
        this._music = m;
        this._upload();
      }

      setAlbum(rgb, mix) {
        this._album = rgb;
        this._albumMix = mix;
        this._upload();
      }

      setDoor(focus, hover) {
        this._doorFocus = focus;
        this._doorHover = hover;
        this._upload();
      }

      _upload() {
        if (this._t === undefined)
          return;
        if (this._tLoc === undefined || this._tLoc < 0 ||
            this._pLoc === undefined || this._pLoc < 0 ||
            this._pmLoc === undefined || this._pmLoc < 0) {
          try {
            this._tLoc = this.get_uniform_location('uTime');
            this._pLoc = this.get_uniform_location('uPar');
            this._pmLoc = this.get_uniform_location('uPhaseMix');
            this._nmLoc = this.get_uniform_location('uNightMix');
            this._ssLoc = this.get_uniform_location('uSunStr');
            this._scLoc = this.get_uniform_location('uSunCol');
            this._rLoc = this.get_uniform_location('uRain');
            this._turboLoc = this.get_uniform_location('uTurbo');
            this._mLoc = this.get_uniform_location('uMusic');
            this._aLoc = this.get_uniform_location('uAlbum');
            this._mixLoc = this.get_uniform_location('uAlbumMix');
            this._doorFocusLoc = this.get_uniform_location('uDoorFocus');
            this._doorHoverLoc = this.get_uniform_location('uDoorHover');
          } catch (e) {
            this._tLoc = -1;
            this._pLoc = -1;
            this._pmLoc = -1;
          }
        }
        if (this._tLoc < 0 && this._pLoc < 0 && this._pmLoc < 0)
          return;
        try {
          if (this._tLoc >= 0)
            this.set_uniform_float(this._tLoc, 1, [this._t]);
          if (this._pLoc >= 0)
            this.set_uniform_float(this._pLoc, 2, [this._px || 0, this._py || 0]);
          if (this._pmLoc >= 0)
            this.set_uniform_float(this._pmLoc, 1, [this._phaseMix || 0.0]);
          if (this._nmLoc >= 0)
            this.set_uniform_float(this._nmLoc, 1, [this._nightMix || 0.0]);
          if (this._ssLoc >= 0)
            this.set_uniform_float(this._ssLoc, 1, [this._sunStr ?? 0.65]);
          if (this._scLoc >= 0 && this._sunCol)
            this.set_uniform_float(this._scLoc, 3, this._sunCol);
          if (this._rLoc >= 0)
            this.set_uniform_float(this._rLoc, 1, [this._rain || 0.0]);
          if (this._turboLoc >= 0)
            this.set_uniform_float(this._turboLoc, 1, [this._turbo || 0.0]);
          if (this._mLoc >= 0)
            this.set_uniform_float(this._mLoc, 1, [this._music || 0.0]);
          if (this._aLoc >= 0 && this._album)
            this.set_uniform_float(this._aLoc, 3, this._album);
          if (this._mixLoc >= 0)
            this.set_uniform_float(this._mixLoc, 1, [this._albumMix || 0]);
          if (this._doorFocusLoc >= 0)
            this.set_uniform_float(this._doorFocusLoc, 1, [this._doorFocus || 0.0]);
          if (this._doorHoverLoc >= 0)
            this.set_uniform_float(this._doorHoverLoc, 1, [this._doorHover || 0.0]);
        } catch (e) {}
      }

      _getPhaseTex(ctx, key) {
        if (this._texCache.has(key))
          return this._texCache.get(key);
        const pb = this._pending.phasesPb[key] || this._pending.phasesPb.golden ||
          Object.values(this._pending.phasesPb)[0];
        const tex = texFromPixbuf(ctx, pb);
        this._texCache.set(key, tex);
        return tex;
      }

      _swapPhaseTextures(pipe, paintContext) {
        try {
          const ctx = coglContext(paintContext);
          if (!ctx)
            return;
          const texA = this._getPhaseTex(ctx, this._phaseA || 'golden');
          const texB = this._getPhaseTex(ctx, this._phaseB || 'golden');
          pipe.set_layer_texture(1, texA);
          pipe.set_layer_filters(1, Cogl.PipelineFilter.LINEAR_MIPMAP_LINEAR, Cogl.PipelineFilter.LINEAR);
          pipe.set_layer_texture(2, texB);
          pipe.set_layer_filters(2, Cogl.PipelineFilter.LINEAR_MIPMAP_LINEAR, Cogl.PipelineFilter.LINEAR);
          this._dirtyPhases = false;
        } catch (e) {
          log(`${TAG}: tukar fase tekstur gagal — ${e.message}`);
        }
      }

      _bind(pipe, paintContext) {
        const pb = this._pending;
        try {
          const ctx = coglContext(paintContext);
          if (!ctx)
            throw new Error('Cogl.Context tidak ditemukan');
          const texA = this._getPhaseTex(ctx, this._phaseA || 'golden');
          const texB = this._getPhaseTex(ctx, this._phaseB || 'golden');
          this._texDepth = texFromPixbuf(ctx, pb.depth);
          this._texLines = texFromPixbuf(ctx, pb.lines);
          this._texOutdoorMask = texFromPixbuf(ctx, pb.outdoorMask);
          pipe.set_layer_texture(1, texA);
          pipe.set_layer_filters(1, Cogl.PipelineFilter.LINEAR_MIPMAP_LINEAR, Cogl.PipelineFilter.LINEAR);
          pipe.set_layer_texture(2, texB);
          pipe.set_layer_filters(2, Cogl.PipelineFilter.LINEAR_MIPMAP_LINEAR, Cogl.PipelineFilter.LINEAR);
          pipe.set_layer_texture(3, this._texDepth);
          pipe.set_layer_filters(3, Cogl.PipelineFilter.LINEAR_MIPMAP_LINEAR, Cogl.PipelineFilter.LINEAR);
          pipe.set_layer_texture(4, this._texLines);
          pipe.set_layer_filters(4, Cogl.PipelineFilter.LINEAR_MIPMAP_LINEAR, Cogl.PipelineFilter.LINEAR);
          pipe.set_layer_texture(5, this._texOutdoorMask);
          pipe.set_layer_filters(5, Cogl.PipelineFilter.LINEAR_MIPMAP_LINEAR, Cogl.PipelineFilter.LINEAR);
          pipe.set_uniform_1i(pipe.get_uniform_location('uPhaseA'), 1);
          pipe.set_uniform_1i(pipe.get_uniform_location('uPhaseB'), 2);
          pipe.set_uniform_1i(pipe.get_uniform_location('uDepth'), 3);
          pipe.set_uniform_1i(pipe.get_uniform_location('uLines'), 4);
          pipe.set_uniform_1i(pipe.get_uniform_location('uOutdoorMask'), 5);
          this._bound = true;
          this._dirtyPhases = false;
          log(`${TAG}: atrium hero terikat (fase=${Object.keys(pb.phasesPb).join(',')}, depth=${pb.depth.width}x${pb.depth.height})`);
        } catch (e) {
          this._pending = null;
          log(`${TAG}: unggah hero gagal — ${e.message}`);
        }
      }
    });
  HERO_FX_CLASSES.set(build, cls);
  return cls;
}

class HeroStage {
  constructor({width, height, fps, idleFps, build, loadGain, timePhase}) {
    this._destroyed = false;
    this._timer = 0;
    this._todTimer = 0;
    this._timePhaseMode = timePhase || 'auto';
    this._px = 0;
    this._py = 0;
    this._clockTried = 0;
    this._refresh = 0;
    this._k = 0;
    this._periodUs = 0;
    this._nextUs = 0;
    this._on = false;
    this._fps = 0;
    this._fpsActive = fps;
    this._fpsIdle = idleFps;
    this._idle = false;
    this._animT = 0;
    this._lastFrameUs = 0;
    this._loadFrac = 0;
    this._loadPrev = null;
    this._loadSrc = 0;
    this._loadLogged = -1;
    this._gain = 1;
    this._gainPct = FLOW_GAIN_DEFAULT;
    this.backend = 'hero';
    this.fullscreen = true;
    this.ready = true;
    this.widget = new St.Widget({reactive: false});
    this._fx = new (makeHeroFxClass(build))();

    const phasesPb = {};
    for (const [k, path] of Object.entries(HERO_PHASES)) {
      const p = GLib.file_test(path, GLib.FileTest.EXISTS) ? path : HERO_IMG;
      phasesPb[k] = GdkPixbuf.Pixbuf.new_from_file(p);
    }
    let outdoorMaskPb;
    if (GLib.file_test(HERO_OUTDOOR_MASK, GLib.FileTest.EXISTS)) {
      outdoorMaskPb = GdkPixbuf.Pixbuf.new_from_file(HERO_OUTDOOR_MASK);
    } else {
      outdoorMaskPb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, true, 8, 2, 2);
      outdoorMaskPb.fill(0x000000ff);
    }

    this._fx.setSources(
      phasesPb,
      GdkPixbuf.Pixbuf.new_from_file(HERO_DEPTH),
      GdkPixbuf.Pixbuf.new_from_file(HERO_LINES_IMG),
      outdoorMaskPb,
    );
    this.widget.add_effect_with_name('noir-vitrine-hero', this._fx);
    this.setSize(width, height);
    this._solarData = null;
    this._weatherData = null;
    this.setLoadGain(loadGain);
    this.updateTimeOfDay();
    this._todTimer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 60, () => {
      if (this._destroyed)
        return GLib.SOURCE_REMOVE;
      this.updateTimeOfDay();
      return GLib.SOURCE_CONTINUE;
    });
    this.setFps(fps);
    this._watchLoad();
  }

  setSolarWeatherContext(solarData, weatherData) {
    this._solarData = solarData || null;
    this._weatherData = weatherData || null;
    this.updateTimeOfDay();
  }

  setTimePhase(mode) {
    this._timePhaseMode = mode || 'auto';
    this.updateTimeOfDay();
  }

  updateTimeOfDay() {
    if (this._destroyed || !this._fx)
      return;
    const st = computeDynamicTimeOfDayState(
      this._timePhaseMode, new Date(), this._solarData, this._weatherData);
    this._fx.setPhaseState(st.phaseA, st.phaseB, st.mix, st.nightMix, st.sunStr, st.sunCol);
    this.widget?.queue_redraw();
  }

  setSize(width, height) {
    this._w = Math.max(width, 1);
    this._h = Math.max(height, 1);
    this.widget.set_size(this._w, this._h);
  }

  hitRect() {
    const mon = Main.layoutManager.primaryMonitor;
    return mon ? {x: mon.x, y: mon.y, w: mon.width, h: mon.height}
               : {x: 0, y: 0, w: this._w, h: this._h};
  }

  setRain(r) {
    this._rain = r;
    if (this._fx) {
      this._fx.setRain(r);
      this.widget.queue_redraw();
    }
  }

  setTurbo(t) {
    this._turbo = t;
    if (this._fx) {
      this._fx.setTurbo(t);
      this.widget.queue_redraw();
    }
  }

  setMusic(m) {
    this._music = m ? 1.0 : 0.0;
    if (this._fx && this._fx.setMusic) {
      this._fx.setMusic(this._music);
      this.widget.queue_redraw();
    }
  }

  setAlbum(rgb, mix) {
    this._album = rgb;
    this._albumMix = mix;
    if (this._fx?.setAlbum) {
      this._fx.setAlbum(rgb, mix);
      this.widget.queue_redraw();
    }
  }

  _checkTurboOverride() {
    const overrideFile = GLib.build_filenamev([GLib.get_home_dir(),
      '.local', 'share', 'noir-vitrine', 'TURBO_OVERRIDE']);
    if (GLib.file_test(overrideFile, GLib.FileTest.EXISTS)) {
      try {
        const [, bytes] = GLib.file_get_contents(overrideFile);
        const val = parseFloat(new TextDecoder().decode(bytes).trim());
        if (!isNaN(val))
          return Math.max(0.0, Math.min(1.0, val));
      } catch (e) {}
    }
    return null;
  }

  setFps(fps) {
    this._fps = fps > 0 ? Math.min(fps, HERO_FPS_MAX) : 0;
    if (this._on) {
      this._stopTimer();
      this._startTimer();
    }
  }

  // Laju saat ini dipilih dari status diam/aktif. setFps hanya merestart timer
  // yang SEDANG hidup, jadi setelah fps-idle 0 timer-nya benar-benar mati dan
  // harus dibangunkan lagi di sini — kecuali gerak memang dimatikan sistem.
  _applyRate() {
    const fps = this._idle ? this._fpsIdle : this._fpsActive;
    this.setFps(fps);
    if (this._animate !== false)
      this._startTimer();
    return fps;
  }

  setIdle(on) {
    on = !!on;
    if (this._destroyed || this._idle === on)
      return false;
    this._idle = on;
    const fps = this._applyRate();
    log(`${TAG}: hero ${fps ? `${fps} fps` : 'diam total'} (${on ? 'diam' : 'aktif'})`);
    return true;
  }

  setIdleFps(fps) {
    if (this._destroyed || this._fpsIdle === fps)
      return;
    this._fpsIdle = fps;
    if (this._idle)
      this._applyRate();
  }

  animate(on) {
    this._animate = on;
    if (on)
      this._startTimer();
    else
      this._stopTimer();
  }

  setParallax(dx, dy) {
    if (this._destroyed || !this._fx)
      return;
    const ux = dx * HERO_PARALLAX / this._w;
    const uy = dy * HERO_PARALLAX / this._h;
    if (Math.abs(ux - this._px) < 0.0004 && Math.abs(uy - this._py) < 0.0004)
      return;
    this._px = ux;
    this._py = uy;
    this._fx.setPar(ux, uy);
    if (!this._on)
      this.widget.queue_redraw();
  }

  setDoorHover(v) {
    const h = Math.max(0, Math.min(1, Number(v) || 0));
    if (this._doorHover === h)
      return;
    this._doorHover = h;
    this._fx?.setDoor?.(this._doorFocus || 0, h);
    if (!this._on)
      this.widget.queue_redraw();
  }

  setDoorFocus(v) {
    const f = Math.max(0, Math.min(1, Number(v) || 0));
    if (this._doorFocus === f)
      return;
    this._doorFocus = f;
    this._fx?.setDoor?.(f, this._doorHover || 0);
    if (!this._on)
      this.widget.queue_redraw();
  }

  // Posisi pintu baja di layar (normalized 0..1), sudah termasuk parallax.
  doorRectNorm() {
    const sx = -(this._px || 0) * DOOR_DEPTH_FACTOR * (HERO_TEX_W / 1920);
    const sy = -(this._py || 0) * DOOR_DEPTH_FACTOR * (HERO_TEX_H / 1080);
    return {
      x: DOOR_RECT_NORM.x + sx,
      y: DOOR_RECT_NORM.y + sy,
      w: DOOR_RECT_NORM.w,
      h: DOOR_RECT_NORM.h,
    };
  }

  _startTimer() {
    if (this._on || this._destroyed || !this._fps)
      return;
    this._probeRefresh();
    // Satu langkah fase = K vsync, dan panjang langkahnya dihitung dari refresh
    // rate asli — bukan dari 1000/fps yang dipaksa bulat ke milidetik.
    this._k = this._refresh > 0
      ? Math.max(1, Math.round(this._refresh / this._fps)) : 0;
    this._periodUs = this._k ? this._k * 1e6 / this._refresh : 1e6 / this._fps;
    log(`${TAG}: ${this._fps} fps = ${this._k || '-'} vsync @ ${this._refresh.toFixed(2)} Hz, langkah ${(this._periodUs / 1000).toFixed(2)} ms`);
    this._on = true;
    this._nextUs = GLib.get_monotonic_time();
    // Bingkai pertama sesudah henti/ganti laju dianggap satu langkah saja:
    // nol akan membuat garis tersendat tiap kali laju berpindah, selisih asli
    // akan membuat garis melompat.
    this._lastFrameUs = GLib.get_monotonic_time() - this._periodUs;
    this._arm();
  }

  // Timer GLib selalu men-anchor tick berikutnya dari "sekarang", jadi tiap
  // langkah ikut menabung waktu eksekusi callback: fase pelan-pelan berjalan
  // melewati batas vsync dan langkah yang harusnya 6 bingkai jadi 5 atau 7
  // bergantian — itulah getaran pelan pada garis aliran. Dengan target absolut
  // selisih itu dibayar balik pada tick berikutnya, tidak pernah menumpuk.
  _arm() {
    if (!this._on || this._destroyed)
      return;
    const now = GLib.get_monotonic_time();
    this._nextUs += this._periodUs;
    // Henti lama (jeda, layar terkunci, beban) tidak boleh dibayar dengan
    // mengejar ketinggalan; mulai grid baru dari sekarang.
    if (this._nextUs < now - 2 * this._periodUs)
      this._nextUs = now;
    const wait = Math.max(1, Math.round((this._nextUs - now) / 1000));
    this._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, wait, () => {
      this._timer = 0;
      if (this._destroyed || !this._fx)
        return GLib.SOURCE_REMOVE;
      const now = GLib.get_monotonic_time();
      const rawDt = (now - this._lastFrameUs) / 1e6;
      const dt = Math.min(Math.max(rawDt, 0.0), (this._periodUs * 2) / 1e6);
      this._animT += dt * this._gain;
      this._lastFrameUs = now;
      this._fx.setTime(this._animT);
      this.widget.queue_redraw();
      this._arm();
      return GLib.SOURCE_REMOVE;
    });
  }

  // Frame clock hanya dipakai sebagai alat ukur; timeline-nya tidak pernah
  // dijalankan. Timeline yang berputar membuat frame clock terbangun pada tiap
  // vsync tanpa jeda, jadi kompositor tidak pernah sempat idle — padahal yang
  // kita butuhkan di sini cuma satu angka.
  _probeRefresh() {
    if (this._refresh > 0 || this._clockTried >= 3)
      return;
    this._clockTried++;
    try {
      const tl = Clutter.Timeline.new_for_actor(this.widget, 1000);
      const fc = tl.frameClock ||
        (typeof tl.get_frame_clock === 'function' ? tl.get_frame_clock() : null);
      const r = fc ? (typeof fc.get_refresh_rate === 'function'
        ? fc.get_refresh_rate() : (fc.refreshRate || 0)) : 0;
      if (r > 0)
        this._refresh = r;
    } catch (e) {
      this._clockTried = 3;
      log(`${TAG}: refresh rate tidak terbaca (${e}), pakai 1000/fps`);
    }
  }

  _stopTimer() {
    if (this._timer)
      GLib.source_remove(this._timer);
    this._timer = 0;
    this._on = false;
  }

  // Beban CPU dibaca dari /proc/stat: satu-satunya sumber yang tidak butuh izin
  // (perf_event_paranoid=4 menutup intel_gpu_top) dan tidak menyentuh app lain.
  // Yang diambil rata-rata seluruh core, karena kompositor berebut dengan beban
  // apa pun di mesin ini, bukan hanya dengan satu core.
  _watchLoad() {
    if (this._loadSrc || this._destroyed)
      return;
    this._loadSrc = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, LOAD_SEC, () => {
      this._sampleLoad();
      return GLib.SOURCE_CONTINUE;
    });
    this._sampleLoad();
  }

  _unwatchLoad() {
    if (this._loadSrc)
      GLib.source_remove(this._loadSrc);
    this._loadSrc = 0;
  }

  _sampleLoad() {
    if (this._destroyed)
      return;
    const override = this._checkTurboOverride();
    if (override !== null) {
      if (this._turbo !== override) {
        log(`${TAG}: turbo override aktif — uTurbo=${override}`);
        this.setTurbo(override);
      }
    }
    let busy = 0;
    let total = 0;
    try {
      const [, bytes] = GLib.file_get_contents('/proc/stat');
      // Baris "cpu " saja: agregat semua core, tidak perlu memecah 12 baris.
      const f = new TextDecoder().decode(bytes).split('\n')[0]
        .trim().split(/\s+/).slice(1).map(Number);
      total = f.reduce((a, b) => a + b, 0);
      busy = total - ((f[3] || 0) + (f[4] || 0));
    } catch (e) {
      this._unwatchLoad();
      log(`${TAG}: beban tidak terbaca (${e.message}), aliran kembali 1x`);
      this.setLoadGain(0);
      return;
    }
    const prev = this._loadPrev;
    this._loadPrev = {busy, total};
    // Sampel pertama hanya memasang tonggak; tanpa selisih tidak ada beban yang
    // bisa dihitung.
    if (!prev)
      return;
    const dt = total - prev.total;
    if (dt <= 0)
      return;
    const busyFrac = Math.max(0, Math.min(1, (busy - prev.busy) / dt));
    const x = 1 - busyFrac;
    this._loadFrac += (x - this._loadFrac) * FLOW_EMA;
    if (this._gainPct)
      this._applyGain();

    const turboVal = override !== null
      ? override
      : Math.max(0.0, Math.min(1.0, (busyFrac - 0.60) / 0.35));
    if (this._turbo !== turboVal) {
      if (Math.abs((this._turbo || 0) - turboVal) > 0.05 || turboVal === 0 || turboVal === 1) {
        log(`${TAG}: turbo update: load=${Math.round(busyFrac * 100)}% -> uTurbo=${turboVal.toFixed(2)}${override !== null ? ' (override)' : ''}`);
      }
      this.setTurbo(turboVal);
    }
  }

  _applyGain() {
    this._gain = this._gainPct ? 1 - this._gainPct / 100 * this._loadFrac : 1.0;
    // Hanya dilaporkan kalau perpindahannya kelihatan; satu baris tiap sampel
    // akan menutupi log yang sebenarnya penting.
    if (Math.abs(this._gain - this._loadLogged) < 0.05)
      return;
    this._loadLogged = this._gain;
    log(`${TAG}: beban ${Math.round(this._loadFrac * 100)}% — aliran ${this._gain.toFixed(2)}x`);
  }

  setLoadGain(pct) {
    const v = Number.isFinite(pct)
      ? Math.max(0, Math.min(FLOW_GAIN_MAX, Math.round(pct))) : FLOW_GAIN_DEFAULT;
    if (this._gainPct === v)
      return;
    this._gainPct = v;
    this._loadLogged = -1;
    this._watchLoad();
    this._applyGain();
  }

  play() {
    this.widget.show();
    if (this._animate !== false)
      this._startTimer();
    else
      this.widget.queue_redraw();
  }

  stop() {
    this._stopTimer();
    this.widget?.hide();
  }

  destroy() {
    this.stop();
    this._unwatchLoad();
    if (this._todTimer)
      GLib.source_remove(this._todTimer);
    this._todTimer = 0;
    this._destroyed = true;
    this._fx = null;
  }
}

class DigitalClock {
  constructor() {
    this.widget = new St.BoxLayout({
      vertical: true,
      reactive: false,
      style: 'text-align: center;',
    });
    this._time = new St.Label({
      style: 'font-size: 54px; font-weight: 200; color: rgba(240, 243, 248, 0.92); text-align: center; font-family: "Inter", "Ubuntu", sans-serif;',
    });
    this._date = new St.Label({
      style: 'font-size: 15px; font-weight: 300; color: rgba(180, 190, 205, 0.72); text-align: center; margin-top: -8px; font-family: "Inter", "Ubuntu", sans-serif;',
    });
    this.widget.add_child(this._time);
    this.widget.add_child(this._date);
    this._update();
    this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 1, () => {
      this._update();
      return GLib.SOURCE_CONTINUE;
    });
  }

  _update() {
    const now = GLib.DateTime.new_now_local();
    this._time.text = now.format('%H:%M');
    this._date.text = now.format('%A, %b %d, %Y');
  }

  place(mon) {
    if (!mon || !this.widget)
      return;
    const w = 360;
    const x = Math.round(mon.x + (mon.width - w) / 2);
    const y = mon.y + 118;
    this.widget.set_size(w, -1);
    this.widget.set_position(x, y);
  }

  destroy() {
    if (this._timer)
      GLib.source_remove(this._timer);
    this._timer = 0;
    try {
      this.widget.get_parent()?.remove_child(this.widget);
    } catch (e) {}
    this.widget.destroy();
  }
}

/** Architectural Wall Light Projection (Dinding Beton Kiri):
 *  Menggantikan papan lantai lama. Blok teks dirender ke kanvas offscreen
 *  Cairo beresolusi tinggi (2048x1024) dan dipetakan melalui homografi
 *  Graphene.Matrix ke area bayangan teduh (cool shadow) di sisi kiri dinding
 *  beton belakang, sejajar horizontal dengan perisai perunggu Ferrari.
 *  Efek GLSL `WallLyricFx` mengalikan cahaya proyeksi dengan mikro-tekstur
 *  beton dinding (`wall-micro.png`) agar huruf menyatu secara fisik ke beton. */
const WALL_W = 808;
const WALL_H = 394;
const WALL_LINES = 3;
const WALL_ACTIVE = 1;
const WALL_FONT_FAMILY = 'Inter';
const WALL_ACTIVE_FAMILY = 'Archivo';
const WALL_FONT_PX = 50;
const WALL_FONT_MIN = 30;
const WALL_META_PX = 29;
const WALL_TRACKING_LYRIC = 800;
const WALL_TRACKING_LYRIC_ACTIVE = 520;
const WALL_TRACKING_META = 880;
const WALL_PAD_X = 28;
const WALL_TEXT_W = WALL_W - WALL_PAD_X * 2;
const WALL_ROW_H = 58;
const WALL_LINE_GAP = 15;
const WALL_TOP_Y = 36;
const WALL_RULE_Y = 274;
const WALL_RULE_W = 656;
const WALL_RULE_H = 6;
const WALL_META_Y = 294;

// Hierarki warna & opasitas bergaya editorial galeri (baris aktif #FFF8EE paling terang di atas metadata redup):
const WALL_PREV_RGB = [208, 200, 190];     // warm grey
const WALL_PREV_ALPHA = 0.32;
const WALL_ACTIVE_RGB = [255, 248, 238];   // #FFF8EE warm-white paling terang
const WALL_ACTIVE_ALPHA = 0.95;
const WALL_NEXT_RGB = [238, 228, 214];     // muted warm white
const WALL_NEXT_ALPHA = 0.45;
const ROSSO = '#D9232E';
const ROSSO_RGB = [217 / 255, 35 / 255, 46 / 255];

const WALL_LINE_ANIM_MS = 300;
const WALL_BLOOM_SCALE = 3;
const WALL_BLOOM_ALPHA = 0.42;
const WALL_BLOOM_ALPHA_HOVER = 0.50;
const WALL_BLOOM_PASSIVE = 0.03;
const LYRIC_LEAD_MS = 380;
const STANDBY_DELAY_MS = 10000;

const CAL_NAME = 'org.gnome.Shell.CalendarServer';
const CAL_PATH = '/org/gnome/Shell/CalendarServer';
const CAL_IFACE = 'org.gnome.Shell.CalendarServer';
const CAL_BEHIND_S = 3600;
const CAL_AHEAD_S = 35 * 86400;

const quadMatrix = (quad, w, h) => {
  const [x0, y0] = quad[0];
  const [x1, y1] = quad[1];
  const [x2, y2] = quad[2];
  const [x3, y3] = quad[3];
  const dx1 = x1 - x2, dx2 = x3 - x2, dx3 = x0 - x1 + x2 - x3;
  const dy1 = y1 - y2, dy2 = y3 - y2, dy3 = y0 - y1 + y2 - y3;
  let a, b, c, d, e, f, g, i;
  if (Math.abs(dx3) < 1e-9 && Math.abs(dy3) < 1e-9) {
    a = x1 - x0; b = x3 - x0; c = x0;
    d = y1 - y0; e = y3 - y0; f = y0;
    g = 0; i = 1;
  } else {
    const den = dx1 * dy2 - dx2 * dy1;
    g = (dx3 * dy2 - dx2 * dy3) / den;
    i = (dx1 * dy3 - dx3 * dy1) / den;
    a = x1 - x0 + g * x1; b = x3 - x0 + i * x3; c = x0;
    d = y1 - y0 + g * y1; e = y3 - y0 + i * y3; f = y0;
  }
  const m = new Graphene.Matrix();
  m.init_from_float([
    a / w, d / w, 0, g / w,
    b / h, e / h, 0, i / h,
    0, 0, 1, 0,
    c, f, 0, 1,
  ]);
  return m;
};

const WALL_FX_CLASSES = new Map();

function makeWallLyricFxClass(build) {
  if (WALL_FX_CLASSES.has(build))
    return WALL_FX_CLASSES.get(build);
  const cls = GObject.registerClass({GTypeName: `NoirVitrineWallLyricFx_${build}`},
    class extends Shell.GLSLEffect {
      vfunc_build_pipeline() {
        this.add_glsl_snippet(Shell.SnippetHook.FRAGMENT,
          `uniform sampler2D uWallMicro;
uniform vec2 uQ0;
uniform vec2 uQ1;
uniform vec2 uQ2;
uniform vec2 uQ3;
`,
          `
  vec2 t = cogl_tex_coord_in[0].xy;
  // 2x2 Rotated Grid Supersampling (RGSS) atas cogl_sampler0 meredam alias perspektif tanpa repaint CPU
  vec2 ts = vec2(1.0 / ${WALL_W.toFixed(1)}, 1.0 / ${WALL_H.toFixed(1)});
  vec4 s0 = texture2D(cogl_sampler0, clamp(t + vec2( 0.125, -0.375) * ts, 0.0, 1.0));
  vec4 s1 = texture2D(cogl_sampler0, clamp(t + vec2(-0.125,  0.375) * ts, 0.0, 1.0));
  vec4 s2 = texture2D(cogl_sampler0, clamp(t + vec2( 0.375,  0.125) * ts, 0.0, 1.0));
  vec4 s3 = texture2D(cogl_sampler0, clamp(t + vec2(-0.375, -0.125) * ts, 0.0, 1.0));
  vec4 txt = (cogl_color_out + s0 + s1 + s2 + s3) * 0.20;
  if (txt.a > 0.001) {
    vec2 screenUV = mix(mix(uQ0, uQ1, t.x), mix(uQ3, uQ2, t.x), t.y);
    float wallLum = dot(texture2D(uWallMicro, clamp(screenUV, 0.0, 1.0)).rgb, vec3(0.299, 0.587, 0.114));
    // Kalikan proyeksi cahaya secara halus agar tekstur beton terasa tanpa mematahkan teks tipis
    float concreteMod = clamp(0.91 + (wallLum - 0.24) * 0.55, 0.91, 1.07);
    // Vignette proyektor lembut agar tepi blok luruh alami ke dinding
    vec2 edge = smoothstep(vec2(0.0), vec2(0.045), t) * smoothstep(vec2(1.0), vec2(0.93), t);
    float beam = 0.88 + 0.12 * (edge.x * edge.y);
    cogl_color_out = vec4(txt.rgb * concreteMod * beam, txt.a * beam);
  }`, false);
      }

      vfunc_paint_target(...args) {
        try {
          const pipe = this.get_pipeline();
          if (pipe && this._pending && !this._bound)
            this._bind(pipe, args[1]);
          this._upload();
        } catch (e) {
          log(`${TAG}: wall lyric paint target — ${e.message}`);
        }
        super.vfunc_paint_target(...args);
      }

      setWallMicro(pb) {
        this._pending = pb;
        this._bound = false;
      }

      setQuadNorm(q0, q1, q2, q3) {
        this._q = [q0, q1, q2, q3];
        this._upload();
      }

      _upload() {
        if (!this._q)
          return;
        if (this._q0Loc === undefined || this._q0Loc < 0) {
          try {
            this._q0Loc = this.get_uniform_location('uQ0');
            this._q1Loc = this.get_uniform_location('uQ1');
            this._q2Loc = this.get_uniform_location('uQ2');
            this._q3Loc = this.get_uniform_location('uQ3');
          } catch (e) {
            this._q0Loc = -1;
          }
        }
        if (this._q0Loc < 0)
          return;
        try {
          this.set_uniform_float(this._q0Loc, 2, this._q[0]);
          if (this._q1Loc >= 0) this.set_uniform_float(this._q1Loc, 2, this._q[1]);
          if (this._q2Loc >= 0) this.set_uniform_float(this._q2Loc, 2, this._q[2]);
          if (this._q3Loc >= 0) this.set_uniform_float(this._q3Loc, 2, this._q[3]);
        } catch (e) {}
      }

      _bind(pipe, paintContext) {
        try {
          const ctx = coglContext(paintContext);
          if (!ctx)
            throw new Error('Cogl.Context tidak ditemukan');
          this._texWall = texFromPixbuf(ctx, this._pending);
          pipe.set_layer_filters(0, Cogl.PipelineFilter.LINEAR_MIPMAP_LINEAR, Cogl.PipelineFilter.LINEAR);
          pipe.set_layer_texture(1, this._texWall);
          pipe.set_layer_filters(1, Cogl.PipelineFilter.LINEAR_MIPMAP_LINEAR, Cogl.PipelineFilter.LINEAR);
          pipe.set_layer_combine(1, 'RGBA = REPLACE (PREVIOUS)');
          pipe.set_uniform_1i(pipe.get_uniform_location('uWallMicro'), 1);
          this._bound = true;
          log(`${TAG}: WallLyricFx terikat ${this._pending.width}x${this._pending.height} q=${JSON.stringify(this._q)}`);
        } catch (e) {
          this._pending = null;
          log(`${TAG}: unggah wall-micro lirik gagal — ${e.message}`);
        }
      }
    });
  WALL_FX_CLASSES.set(build, cls);
  return cls;
}

class SpotifyPitBoard {
  constructor(build = '0') {
    this._soup = new Soup.Session();
    this._busName = MPRIS_SPOTIFY;
    this._lyrics = [];
    this._currentTrackKey = '';
    this._lastPosMs = 0;
    this._lastPosUpdate = 0;
    this._lengthMs = 0;
    this._syncTimer = 0;
    this._posQueryTimer = 0;
    this._standbyTimer = 0;
    this._standbyClockTimer = 0;
    this._playing = false;
    this._standby = true;
    this._activeLine = -1;
    this._progressRatio = 0;
    this._progressPx = -1;
    this._timeText = '00:00 / 00:00';
    this._metaText = '';
    this._pctText = '00%';
    this._isPodcast = false;
    this._mon = null;
    this._isFullscreen = true;
    this._parX = 0;
    this._parY = 0;

    // Model lirik & glyph cache (tidak render ulang setiap frame)
    this._items = new Map();
    this._slots = [-1, -1, -1];
    this._anim = null;
    this._animSource = 0;
    this._statusText = '';
    this._rate = 1.0;
    this._posSeq = 0;
    this._fetchSeq = 0;
    this._trackId = '';

    // Agenda standby dari org.gnome.Shell.CalendarServer
    this._agenda = new Map();
    this._agendaLabel = '';
    this._agendaProxy = null;
    this._agendaAsked = false;
    this._standbyKey = '';
    this._standbyText = '';
    this._standbyMeta = '';
    this._standbyEvent = '';

    this._atriumMeta = loadAtriumMeta();

    this.widget = new St.Widget({
      reactive: true,
      can_focus: true,
      track_hover: true,
      style: 'background: transparent; border: none; padding: 0px;',
    });
    this.widget.set_layout_manager(new Clutter.BinLayout());
    this.widget.set_pivot_point(0.0, 0.0);
    this.widget.set_size(WALL_W, WALL_H);

    // Kanvas Cairo tunggal 2048x1024 untuk lirik, progress bar, metadata & standby
    this._lyricArea = new St.DrawingArea();
    this._lyricArea.set_size(WALL_W, WALL_H);
    this._lyricArea.connect('repaint', () => {
      try {
        this._paintAll();
      } catch (e) {
        log(`${TAG}: paint proyeksi dinding gagal — ${e.message}`);
      }
    });
    this.widget.add_child(this._lyricArea);

    // Custom fragment shader yang mengalikan proyeksi teks ke mikro-tekstur beton
    try {
      const wallPath = GLib.file_test(HERO_WALL_MICRO, GLib.FileTest.EXISTS)
        ? HERO_WALL_MICRO : HERO_IMG;
      this._wallFx = new (makeWallLyricFxClass(build))();
      this._wallFx.setWallMicro(GdkPixbuf.Pixbuf.new_from_file(wallPath));
      this.widget.add_effect_with_name('noir-vitrine-wall-lyric', this._wallFx);
    } catch (e) {
      this._wallFx = null;
      log(`${TAG}: WallLyricFx dilewati (${e.message})`);
    }

    this.widget.connect('notify::hover', () => {
      this._repaintLyrics();
    });

    this.widget.connect('button-press-event', () => {
      try {
        const bus = Gio.bus_get_sync(Gio.BusType.SESSION, null);
        bus.call(this._busName, '/org/mpris/MediaPlayer2',
          MPRIS_PLAYER, 'PlayPause', null, null,
          Gio.DBusCallFlags.NONE, -1, null, null);
      } catch (e) {}
    });

    this._initAgenda();
    this._enterStandby(true);
  }

  _initAgenda() {
    try {
      const bus = Gio.bus_get_sync(Gio.BusType.SESSION, null);
      this._agendaProxy = new Gio.DBusProxy({
        g_connection: bus,
        g_name: CAL_NAME,
        g_object_path: CAL_PATH,
        g_interface_name: CAL_IFACE,
        g_flags: Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES,
      });
      this._agendaProxy.init_async(GLib.PRIORITY_DEFAULT, null, (p, res) => {
        try {
          p.init_finish(res);
          this._agendaProxy.connect('g-signal', (_p, _sender, member, params) => {
            try {
              const isi = params.deep_unpack();
              if (member === 'EventsAddedOrUpdated') {
                for (const [id, ringkas, mulai, akhir] of isi[0])
                  this._agenda.set(id, {ringkas, mulai, akhir});
              } else if (member === 'EventsRemoved') {
                for (const id of isi[0])
                  this._agenda.delete(id);
              } else if (member === 'ClientDisappeared') {
                const pref = `${isi[0]}\n`;
                for (const id of [...this._agenda.keys()]) {
                  if (id.startsWith(pref))
                    this._agenda.delete(id);
                }
              }
              this._syncAgendaLabel();
            } catch (e) {}
          });
          this._askAgendaRange();
        } catch (e) {}
      });
    } catch (e) {}
  }

  _askAgendaRange() {
    if (!this._agendaProxy || this._agendaAsked)
      return;
    this._agendaAsked = true;
    const now = Math.floor(GLib.DateTime.new_now_local().to_unix());
    this._agendaProxy.call(
      'SetTimeRange',
      new GLib.Variant('(xxb)', [now - CAL_BEHIND_S, now + CAL_AHEAD_S, false]),
      Gio.DBusCallFlags.NONE,
      2000,
      null,
      (proxy, res) => {
        try {
          proxy.call_finish(res);
        } catch (e) {
          this._agendaAsked = false;
        }
      },
    );
  }

  _syncAgendaLabel() {
    const now = Math.floor(GLib.DateTime.new_now_local().to_unix());
    let pilih = null;
    for (const e of this._agenda.values()) {
      if (e.akhir <= now)
        continue;
      if (!pilih || e.mulai < pilih.mulai)
        pilih = e;
    }
    let baru = '';
    if (pilih) {
      const mulai = GLib.DateTime.new_from_unix_local(pilih.mulai);
      const zona = mulai.get_utc_offset();
      const hari = Math.floor((pilih.mulai + zona) / 86400) - Math.floor((now + zona) / 86400);
      const seharian = pilih.akhir - pilih.mulai >= 86400 &&
        mulai.get_hour() === 0 && mulai.get_minute() === 0;
      const prefix = hari > 1 ? `H-${hari} | ` : (hari === 1 ? 'BSK | ' : '');
      const jam = seharian ? '' : `${mulai.format('%H:%M')} `;
      baru = `${prefix}${jam}${pilih.ringkas}`.trim();
    }
    if (baru === this._agendaLabel)
      return;
    this._agendaLabel = baru;
    if (this._standby)
      this._refreshStandby(false);
  }

  _enterStandby(immediate = false) {
    if (this._standbyTimer) {
      GLib.source_remove(this._standbyTimer);
      this._standbyTimer = 0;
    }
    this._standby = true;
    this._startStandbyClock();
    this._refreshStandby(true);
    this.widget.show();
    if (immediate) {
      this.widget.opacity = 215;
    } else {
      this.widget.remove_all_transitions();
      this.widget.opacity = 0;
      this.widget.ease({
        opacity: 215,
        duration: 420,
        mode: Clutter.AnimationMode.EASE_OUT_QUAD,
      });
    }
  }

  _startStandbyClock() {
    if (this._standbyClockTimer)
      return;
    this._standbyClockTimer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 15, () => {
      if (!this._standby) {
        this._standbyClockTimer = 0;
        return GLib.SOURCE_REMOVE;
      }
      this._refreshStandby(false);
      return GLib.SOURCE_CONTINUE;
    });
  }

  _stopStandbyClock() {
    if (this._standbyClockTimer)
      GLib.source_remove(this._standbyClockTimer);
    this._standbyClockTimer = 0;
  }

  _refreshStandby(force = false) {
    const now = GLib.DateTime.new_now_local();
    const tStr = now.format('%H:%M');
    const dStr = now.format('%a %d %b').toUpperCase();
    const raw = (this._agendaLabel || '').trim();
    const sep = raw.indexOf(' | ');
    const meta = sep >= 0
      ? `${dStr}  ·  ${raw.slice(0, sep).trim().toUpperCase()}`
      : dStr;
    const evt = (sep >= 0 ? raw.slice(sep + 3) : (raw || 'MARANELLO ATRIUM')).trim().toUpperCase();
    const key = `${tStr}|${meta}|${evt}`;
    if (!force && key === this._standbyKey)
      return;
    this._standbyKey = key;
    this._standbyText = tStr;
    this._standbyMeta = meta;
    this._standbyEvent = evt;
    this._repaintLyrics();
  }

  _layout(cr, px, text, family = WALL_FONT_FAMILY, weight = Pango.Weight.NORMAL, tracking = WALL_TRACKING_LYRIC) {
    const l = PangoCairo.create_layout(cr);
    const d = new Pango.FontDescription();
    d.set_family(family);
    d.set_weight(weight);
    d.set_absolute_size(px * Pango.SCALE);
    l.set_font_description(d);
    const attrs = new Pango.AttrList();
    attrs.insert(Pango.attr_letter_spacing_new(Math.round(tracking)));
    l.set_attributes(attrs);
    l.set_text(text, -1);
    return l;
  }

  _measure(px, text, family, weight, tracking) {
    const s = new cairo.ImageSurface(cairo.Format.A8, 1, 1);
    const cr = new cairo.Context(s);
    return this._layout(cr, px, text, family, weight, tracking).get_pixel_size()[0];
  }

  _fitPx(text, isActive) {
    if (!text)
      return WALL_FONT_PX;
    const fam = isActive ? WALL_ACTIVE_FAMILY : WALL_FONT_FAMILY;
    const wgt = isActive ? Pango.Weight.BOLD : Pango.Weight.LIGHT;
    const trk = isActive ? WALL_TRACKING_LYRIC_ACTIVE : WALL_TRACKING_LYRIC;
    if (this._measure(WALL_FONT_PX, text, fam, wgt, trk) <= WALL_TEXT_W)
      return WALL_FONT_PX;
    let lo = WALL_FONT_MIN;
    let hi = WALL_FONT_PX;
    while (hi - lo > 2) {
      const mid = Math.floor((lo + hi) / 2);
      if (this._measure(mid, text, fam, wgt, trk) <= WALL_TEXT_W)
        lo = mid;
      else
        hi = mid;
    }
    return lo;
  }

  _makeMask(text, px, isActive) {
    const fam = isActive ? WALL_ACTIVE_FAMILY : WALL_FONT_FAMILY;
    const wgt = isActive ? Pango.Weight.BOLD : Pango.Weight.LIGHT;
    const trk = isActive ? WALL_TRACKING_LYRIC_ACTIVE : WALL_TRACKING_LYRIC;
    const dummy = new cairo.ImageSurface(cairo.Format.A8, 1, 1);
    const dcr = new cairo.Context(dummy);
    const l0 = this._layout(dcr, px, text, fam, wgt, trk);
    const [w, h] = l0.get_pixel_size();
    const surf = new cairo.ImageSurface(cairo.Format.ARGB32,
      Math.max(1, w + 8), Math.max(1, h + 8));
    const cr = new cairo.Context(surf);
    cr.setAntialias(cairo.Antialias.GRAY);
    cr.setSourceRGBA(0, 0, 0, 0);
    cr.paint();
    cr.setSourceRGBA(1, 1, 1, 1);
    const l = this._layout(cr, px, text, fam, wgt, trk);
    cr.moveTo(0, 0);
    PangoCairo.layout_path(cr, l);
    cr.fill();
    surf.flush();

    let inkY = 0;
    let inkH = h;
    try {
      const ink = l.get_pixel_extents()[0];
      if (ink && ink.height > 0) {
        inkY = ink.y;
        inkH = ink.height;
      }
    } catch (e) {}
    return { surf, w, h, inkY, inkH };
  }

  _makeBloom(maskSurf) {
    const mw = maskSurf.getWidth();
    const mh = maskSurf.getHeight();
    const s = WALL_BLOOM_SCALE;
    const sw = Math.max(1, Math.ceil(mw / s));
    const sh = Math.max(1, Math.ceil(mh / s));
    const surf = new cairo.ImageSurface(cairo.Format.ARGB32, sw, sh);
    const cr = new cairo.Context(surf);
    cr.scale(1 / s, 1 / s);
    cr.setSourceSurface(maskSurf, 0, 0);
    cr.getSource().setFilter(cairo.Filter.GOOD);
    cr.paint();
    surf.flush();
    return surf;
  }

  _slotY(k) {
    return WALL_TOP_Y + k * (WALL_ROW_H + WALL_LINE_GAP);
  }

  _lerp(a, b, t) {
    return a + (b - a) * t;
  }

  _ease(t) {
    const x = Math.min(1, Math.max(0, t));
    return 1 - Math.pow(1 - x, 3);
  }

  _ensureItem(idx, text, isActive) {
    const upper = (text || '').toUpperCase();
    let it = this._items.get(idx);
    if (it && it.text === upper && it.isActive === isActive)
      return it;
    if (!it) {
      it = { text: '', isActive: false, px: 0, mask: null, bloom: null, w: 0, h: 0, inkY: 0, inkH: 0 };
      this._items.set(idx, it);
    }
    this._dropItemMask(it);
    it.text = upper;
    it.isActive = isActive;
    if (!upper) {
      it.w = 0;
      it.h = 0;
      it.inkY = 0;
      it.inkH = 0;
      return it;
    }
    it.px = this._fitPx(upper, isActive);
    const m = this._makeMask(upper, it.px, isActive);
    it.mask = m.surf;
    it.w = m.w;
    it.h = m.h;
    it.inkY = m.inkY;
    it.inkH = m.inkH;
    it.bloom = this._makeBloom(m.surf);
    return it;
  }

  _dropItemMask(it) {
    try { it.mask?.finish(); } catch (e) {}
    try { it.bloom?.finish(); } catch (e) {}
    it.mask = null;
    it.bloom = null;
  }

  _evictItems() {
    for (const [idx, it] of this._items) {
      if (this._slots.includes(idx))
        continue;
      this._dropItemMask(it);
      this._items.delete(idx);
    }
  }

  _lineText(idx) {
    return (idx >= 0 && idx < this._lyrics.length) ? this._lyrics[idx].text : '';
  }

  _layoutItems() {
    const out = [];
    const step = WALL_ROW_H + WALL_LINE_GAP;

    if (this._statusText) {
      out.push({ idx: -2, text: this._statusText, slot: WALL_ACTIVE,
        y: this._slotY(WALL_ACTIVE), act: 1 });
      return out;
    }

    const a = this._anim;
    if (!a) {
      for (let k = 0; k < WALL_LINES; k++) {
        const idx = this._slots[k];
        if (idx < 0)
          continue;
        out.push({ idx, text: this._lineText(idx), slot: k, y: this._slotY(k),
          act: idx === this._activeLine ? 1 : 0 });
      }
      return out;
    }

    const e = this._ease(a.t);
    const seen = new Set();
    for (let k = 0; k < WALL_LINES; k++) {
      const idx = a.from[k];
      if (idx < 0 || seen.has(idx))
        continue;
      seen.add(idx);
      const jt = a.to.indexOf(idx);
      const y0 = this._slotY(k);
      const y1 = jt >= 0 ? this._slotY(jt) : this._slotY(0) - step;
      const act0 = idx === a.activeFrom ? 1 : 0;
      const act1 = idx === a.activeTo ? 1 : 0;
      let act = this._lerp(act0, act1, Math.min(1, e * 1.45));
      if (jt < 0)
        act *= 1 - Math.max(0, (e - 0.20) / 0.45);
      out.push({ idx, text: this._lineText(idx), slot: jt >= 0 ? jt : k,
        y: this._lerp(y0, y1, e), act });
    }
    for (let k = 0; k < WALL_LINES; k++) {
      const idx = a.to[k];
      if (idx < 0 || seen.has(idx))
        continue;
      seen.add(idx);
      const y1 = this._slotY(k);
      const act1 = idx === a.activeTo ? 1 : 0;
      out.push({ idx, text: this._lineText(idx), slot: k, y: y1 + (1 - e) * step,
        act: act1 * e });
    }
    return out;
  }

  _drawItem(cr, d) {
    const isAct = d.act > 0.55;
    const it = this._ensureItem(d.idx, d.text, isAct);
    if (!it || !it.mask)
      return;
    const act = Math.min(1, Math.max(0, d.act));
    const y = d.y + (WALL_ROW_H - it.inkH) / 2 - it.inkY;

    // Baris sebelum aktif (slot 0) = warm grey 0.30, sesudah aktif (slot 2) = muted warm white 0.50
    const baseRgb = d.slot === 0 ? WALL_PREV_RGB : WALL_NEXT_RGB;
    const baseAlpha = d.slot === 0 ? WALL_PREV_ALPHA : WALL_NEXT_ALPHA;

    // Optical glow halus di belakang baris aktif
    if (it.bloom) {
      const ba = this._lerp(WALL_BLOOM_PASSIVE,
        this.widget.hover ? WALL_BLOOM_ALPHA_HOVER : WALL_BLOOM_ALPHA, act);
      if (ba > 0.004) {
        cr.save();
        cr.translate(WALL_PAD_X, y);
        cr.scale(WALL_BLOOM_SCALE, WALL_BLOOM_SCALE);
        cr.setSourceRGBA(1.0, 0.96, 0.88, ba);
        cr.maskSurface(it.bloom, 0, 0);
        cr.restore();
      }
    }

    cr.save();
    cr.setSourceRGBA(
      this._lerp(baseRgb[0], WALL_ACTIVE_RGB[0], act) / 255,
      this._lerp(baseRgb[1], WALL_ACTIVE_RGB[1], act) / 255,
      this._lerp(baseRgb[2], WALL_ACTIVE_RGB[2], act) / 255,
      this._lerp(baseAlpha, WALL_ACTIVE_ALPHA, act),
    );
    cr.maskSurface(it.mask, WALL_PAD_X, y);
    cr.restore();
  }

  _paintStandby(cr) {
    // Kanvas 2:1 SSAA + PangoCairo.layout_path grayscale (bebas RGB fringing & bebas grid hinting)
    cr.save();
    const clkLayout = this._layout(cr, 96, this._standbyText || '00:00',
      WALL_FONT_FAMILY, Pango.Weight.LIGHT, 2800);
    cr.setSourceRGBA(255 / 255, 246 / 255, 232 / 255, 0.88);
    cr.moveTo(WALL_PAD_X, 74);
    PangoCairo.layout_path(cr, clkLayout);
    cr.fill();

    // Garis aksen tipis Rosso Corsa (#D9232E) di bawah jam
    cr.setSourceRGBA(ROSSO_RGB[0], ROSSO_RGB[1], ROSSO_RGB[2], 0.94);
    cr.rectangle(WALL_PAD_X, 196, 126, 5);
    cr.fill();

    // Baris 1: tanggal & penanda hari lembut
    const metaLayout = this._layout(cr, 23, this._standbyMeta || 'MARANELLO',
      WALL_FONT_FAMILY, Pango.Weight.MEDIUM, 1000);
    metaLayout.set_width(WALL_TEXT_W * Pango.SCALE);
    cr.setSourceRGBA(236 / 255, 228 / 255, 214 / 255, 0.68);
    cr.moveTo(WALL_PAD_X, 214);
    PangoCairo.layout_path(cr, metaLayout);
    cr.fill();

    // Baris 2: judul event utuh dengan outline vektor grayscale + bobot SEMIBOLD
    const evtText = this._standbyEvent || 'MARANELLO ATRIUM';
    let evtPx = 36;
    let evtLayout = this._layout(cr, evtPx, evtText, WALL_ACTIVE_FAMILY, Pango.Weight.SEMIBOLD, 700);
    while (evtPx > 26 && evtLayout.get_pixel_size()[0] > WALL_TEXT_W) {
      evtPx -= 2;
      evtLayout = this._layout(cr, evtPx, evtText, WALL_ACTIVE_FAMILY, Pango.Weight.SEMIBOLD, 700);
    }
    evtLayout.set_width(WALL_TEXT_W * Pango.SCALE);
    evtLayout.set_wrap(Pango.WrapMode.WORD_CHAR);
    cr.setSourceRGBA(255 / 255, 246 / 255, 232 / 255, 0.94);
    cr.moveTo(WALL_PAD_X, 245);
    PangoCairo.layout_path(cr, evtLayout);
    cr.fill();
    cr.restore();
  }

  _paintAll() {
    const area = this._lyricArea;
    if (!area)
      return;
    const cr = area.get_context();
    cr.save();
    cr.setAntialias(cairo.Antialias.GRAY);
    cr.setOperator(cairo.Operator.CLEAR);
    cr.paint();
    cr.setOperator(cairo.Operator.OVER);

    if (this._standby) {
      this._paintStandby(cr);
      cr.restore();
      return;
    }

    // 1. Tiga baris lirik (Previous / Active / Next)
    for (const d of this._layoutItems())
      this._drawItem(cr, d);

    // 2. Garis progress ultra-tipis (Rosso Corsa #D9232E di atas track gelap transparan)
    const trackX = WALL_PAD_X;
    const trackY = WALL_RULE_Y;
    cr.setSourceRGBA(16 / 255, 14 / 255, 13 / 255, 0.45);
    cr.rectangle(trackX, trackY, WALL_RULE_W, WALL_RULE_H);
    cr.fill();

    const fillW = Math.round(WALL_RULE_W * Math.min(1, Math.max(0, this._progressRatio)));
    if (fillW > 0) {
      cr.setSourceRGBA(ROSSO_RGB[0], ROSSO_RGB[1], ROSSO_RGB[2], 0.94);
      cr.rectangle(trackX, trackY, fillW, WALL_RULE_H);
      cr.fill();
    }

    // 3. Metadata Lagu di bawah progress bar: redup (0.58-0.60) agar hierarki mata terkunci pada lirik aktif
    let curX = WALL_PAD_X;
    const timeLayout = this._layout(cr, WALL_META_PX, this._timeText || '00:00 / 00:00',
      WALL_ACTIVE_FAMILY, Pango.Weight.MEDIUM, WALL_TRACKING_META);
    cr.setSourceRGBA(232 / 255, 224 / 255, 212 / 255, 0.58);
    cr.moveTo(curX, WALL_META_Y);
    PangoCairo.layout_path(cr, timeLayout);
    cr.fill();
    curX += timeLayout.get_pixel_size()[0] + 22;

    const metaMaxW = Math.max(100, WALL_W - WALL_PAD_X - curX);
    const metaLayout = this._layout(cr, WALL_META_PX, this._metaText || '',
      WALL_ACTIVE_FAMILY, Pango.Weight.MEDIUM, WALL_TRACKING_META);
    metaLayout.set_width(metaMaxW * Pango.SCALE);
    metaLayout.set_ellipsize(Pango.EllipsizeMode.END);
    cr.setSourceRGBA(232 / 255, 224 / 255, 212 / 255, 0.60);
    cr.moveTo(curX, WALL_META_Y);
    PangoCairo.layout_path(cr, metaLayout);
    cr.fill();

    cr.restore();
  }

  _startAnimTicker() {
    if (this._animSource)
      return;
    this._animSource = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 20, () => {
      if (!this._anim || !this._lyricArea) {
        this._animSource = 0;
        return GLib.SOURCE_REMOVE;
      }
      const t = (GLib.get_monotonic_time() - this._anim.t0) / 1000 / WALL_LINE_ANIM_MS;
      if (t >= 1) {
        this._endAnim();
        this._animSource = 0;
        return GLib.SOURCE_REMOVE;
      }
      this._anim.t = t;
      this._repaintLyrics();
      return GLib.SOURCE_CONTINUE;
    });
  }

  _endAnim() {
    if (!this._anim)
      return;
    this._slots = this._anim.to.slice();
    this._anim = null;
    this._evictItems();
    this._repaintLyrics();
  }

  _syncWindow(wanted, activeLine) {
    if (this._anim) {
      if (this._anim.to.every((v, k) => v === wanted[k]))
        return;
      this._endAnim();
    }

    const prevActive = this._activeLine;
    const jendelaSama = wanted.every((v, k) => v === this._slots[k]);
    this._activeLine = activeLine;

    if (jendelaSama) {
      if (prevActive !== activeLine)
        this._repaintLyrics();
      return;
    }

    const prev = this._slots.slice();
    const geserSatu = canSlideTransition(prev, wanted);
    if (geserSatu) {
      this._anim = {
        from: prev, to: wanted, activeFrom: prevActive, activeTo: activeLine,
        t: 0, t0: GLib.get_monotonic_time(),
      };
      this._startAnimTicker();
      return;
    }

    this._slots = wanted;
    this._evictItems();
    this._repaintLyrics();
  }

  _repaintLyrics() {
    if (this._lyricArea)
      this._lyricArea.queue_repaint();
  }

  _formatTime(ms) {
    const totalSec = Math.floor(Math.max(0, ms) / 1000);
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    const s = totalSec % 60;
    if (h > 0)
      return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }

  _updateProgress(currentMs) {
    const ratio = this._lengthMs > 0 ? Math.min(1, Math.max(0, currentMs / this._lengthMs)) : 0;
    const px = Math.round(WALL_RULE_W * ratio);
    const lenStr = this._lengthMs ? this._formatTime(this._lengthMs) : '--:--';
    const txt = `${this._formatTime(currentMs)} / ${lenStr}`;
    const pct = Math.round(ratio * 100);
    const pctTxt = `${String(pct).padStart(2, '0')}%`;

    // Re-render CanvasTexture HANYA jika baris berubah atau progress bar / waktu bergeser
    let dirty = false;
    if (Math.abs(px - this._progressPx) >= 2) {
      this._progressPx = px;
      this._progressRatio = ratio;
      dirty = true;
    }
    if (txt !== this._timeText) {
      this._timeText = txt;
      dirty = true;
    }
    if (pctTxt !== this._pctText) {
      this._pctText = pctTxt;
      dirty = true;
    }
    if (dirty && !this._animSource)
      this._repaintLyrics();
  }

  syncTelemetry(meta) {
    if (!this._playing || !meta)
      return;
    if (typeof meta.rate === 'number' && Number.isFinite(meta.rate) && meta.rate >= 0)
      this._rate = meta.rate;
    if (typeof meta.posMs === 'number' && Number.isFinite(meta.posMs) && meta.posMs >= 0) {
      this._lastPosMs = meta.posMs;
      this._lastPosUpdate = meta.posAtUs || GLib.get_monotonic_time();
      this._posSeq++;
      this._updateLineFromPos();
    }
  }

  onSeekSignal(posMs) {
    if (!this._playing || typeof posMs !== 'number' || !Number.isFinite(posMs) || posMs < 0)
      return;
    this._lastPosMs = posMs;
    this._lastPosUpdate = GLib.get_monotonic_time();
    this._posSeq++;
    this._updateLineFromPos();
    this._queryPosition();
  }

  update(playing, meta) {
    const wasPlaying = this._playing;
    this._playing = !!playing;
    if (this._playing && meta) {
      if (this._standbyTimer) {
        GLib.source_remove(this._standbyTimer);
        this._standbyTimer = 0;
      }
      const wasStandby = this._standby;
      this._standby = false;
      this._stopStandbyClock();

      const title = meta.title || 'Unknown Track';
      const artist = meta.artist || 'Unknown Artist';
      this._lengthMs = meta.lengthMs || 0;
      if (typeof meta.rate === 'number' && Number.isFinite(meta.rate) && meta.rate >= 0)
        this._rate = meta.rate;

      const bus = meta.bus || MPRIS_SPOTIFY;
      const busChanged = bus !== this._busName;
      if (busChanged)
        this._busName = bus;

      const lenBucket = this._lengthMs > 0 ? Math.round(this._lengthMs / 2000) * 2 : 0;
      const key = `${title}:::${artist}:::${lenBucket}`;
      const keyChanged = this._currentTrackKey !== key;
      const trackIdChanged = !!(meta.trackId && this._trackId && meta.trackId !== this._trackId);
      if (meta.trackId)
        this._trackId = meta.trackId;

      if (busChanged || keyChanged || trackIdChanged || !wasPlaying) {
        this._posSeq++;
        if (typeof meta.posMs === 'number' && Number.isFinite(meta.posMs) && meta.posMs >= 0) {
          this._lastPosMs = meta.posMs;
          this._lastPosUpdate = meta.posAtUs || GLib.get_monotonic_time();
        } else {
          if (busChanged || keyChanged || trackIdChanged)
            this._lastPosMs = 0;
          this._lastPosUpdate = 0;
          this._queryPosition();
        }
      } else if (typeof meta.posMs === 'number' && Number.isFinite(meta.posMs) && meta.posMs >= 0) {
        this._lastPosMs = meta.posMs;
        this._lastPosUpdate = meta.posAtUs || GLib.get_monotonic_time();
        this._posSeq++;
      }

      if (keyChanged) {
        this._currentTrackKey = key;
        this._lyrics = [];
        this._progressPx = -1;
        this._progressRatio = 0;
        this._metaText = `${artist} — ${title}`.toUpperCase();

        const isLongMedia = this._lengthMs > 25 * 60 * 1000;
        this._isPodcast = isLongMedia;

        this._slots = [-1, -1, -1];
        this._evictItems();
        this._activeLine = -1;
        this._fetchSeq++;
        if (isLongMedia) {
          this._setStatus('PODCAST BROADCAST · AUDIO FEED');
        } else {
          this._setStatus('MEMUAT LIRIK');
          this._fetchLyrics(title, artist);
        }
      }

      this._startSync();
      this._updateLineFromPos();
      this.widget.show();
      if (wasStandby || this.widget.opacity < 250) {
        this.widget.remove_all_transitions();
        this.widget.ease({
          opacity: 255,
          duration: 300,
          mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
      }
      this._repaintLyrics();
    } else {
      this._stopSync();
      if (!this._standby && !this._standbyTimer) {
        // Redupkan lembut saat jeda singkat; setelah >10 detik fade-out ke standby
        this.widget.remove_all_transitions();
        this.widget.ease({
          opacity: 115,
          duration: 300,
          mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
        this._standbyTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, STANDBY_DELAY_MS, () => {
          this._standbyTimer = 0;
          if (this._playing)
            return GLib.SOURCE_REMOVE;
          this.widget.remove_all_transitions();
          this.widget.ease({
            opacity: 0,
            duration: 380,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => {
              if (!this._playing)
                this._enterStandby(false);
            },
          });
          return GLib.SOURCE_REMOVE;
        });
      }
    }
  }

  _fetchLyrics(title, artist) {
    const seq = ++this._fetchSeq;
    const { cleanTitle, cleanArtist } = sanitizeTrackQuery(title, artist);
    const durSec = Math.round((this._lengthMs || 0) / 1000);
    const trackLenStr = this._lengthMs > 0 ? this._formatTime(this._lengthMs) : '';

    const applyResolution = (res) => {
      if (seq !== this._fetchSeq)
        return true;
      if (res.status === 'duration_mismatch') {
        this._lyrics = [];
        this._slots = [-1, -1, -1];
        this._evictItems();
        this._activeLine = -1;
        this._setStatus(trackLenStr ? `KLIP ${trackLenStr} · LIRIK TIDAK SINKRON` : 'LIRIK TIDAK SINKRON');
        return true;
      }
      if (res.status !== 'ok' || !res.candidate)
        return false;
      if (res.kind === 'synced') {
        this._lyrics = this._parseLRC(res.candidate.syncedLyrics);
        if (this._lyrics.length) {
          this._statusText = '';
          this._updateLineFromPos();
          return true;
        }
      }
      if (res.candidate.plainLyrics) {
        const plain = res.candidate.plainLyrics.split('\n').filter(l => l.trim().length > 0);
        if (plain.length) {
          const spanMs = this._lengthMs > 0 ? Math.max(4000, this._lengthMs / plain.length) : 4000;
          this._lyrics = plain.map((l, idx) => ({ timeMs: Math.round(idx * spanMs), text: l.trim() }));
          this._statusText = '';
          this._updateLineFromPos();
          return true;
        }
      }
      return false;
    };

    const getJson = (url, cb) => {
      const msg = Soup.Message.new('GET', url);
      this._soup.send_and_read_async(msg, GLib.PRIORITY_DEFAULT, null, (s, res) => {
        if (seq !== this._fetchSeq)
          return;
        try {
          const bytes = s.send_and_read_finish(res);
          const data = new TextDecoder().decode(bytes.get_data());
          cb(null, JSON.parse(data));
        } catch (e) {
          cb(e, null);
        }
      });
    };

    const runSearchFallback = (stage) => {
      const url = (stage === 'fields' && cleanArtist)
        ? `https://lrclib.net/api/search?track_name=${encodeURIComponent(cleanTitle)}&artist_name=${encodeURIComponent(cleanArtist)}`
        : `https://lrclib.net/api/search?q=${encodeURIComponent(`${cleanArtist} ${cleanTitle}`.trim())}`;
      getJson(url, (_err, list) => {
        if (seq !== this._fetchSeq)
          return;
        const picked = pickBestLrclibCandidate(Array.isArray(list) ? list : [], durSec);
        if (applyResolution(picked))
          return;
        if (stage === 'fields' && cleanArtist) {
          runSearchFallback('query');
          return;
        }
        this._setStatus('LIRIK INSTRUMENTAL / TIDAK TERSEDIA');
      });
    };

    if (!cleanTitle || /^instagram$/i.test(cleanTitle)) {
      this._setStatus('LIRIK INSTRUMENTAL / TIDAK TERSEDIA');
      return;
    }

    if (!cleanArtist) {
      runSearchFallback('query');
      return;
    }

    const exactUrl = `https://lrclib.net/api/get?track_name=${encodeURIComponent(cleanTitle)}&artist_name=${encodeURIComponent(cleanArtist)}${durSec > 0 ? `&duration=${durSec}` : ''}`;
    getJson(exactUrl, (err, json) => {
      if (seq !== this._fetchSeq)
        return;
      if (!err && json && !json.statusCode) {
        const picked = pickBestLrclibCandidate([json], durSec);
        if (applyResolution(picked))
          return;
      }
      runSearchFallback('fields');
    });
  }

  _parseLRC(lrcText) {
    return parseLRC(lrcText);
  }

  _startSync() {
    this._queryPosition();
    if (!this._syncTimer) {
      this._syncTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 180, () => {
        if (!this._playing)
          return GLib.SOURCE_REMOVE;
        this._updateLineFromPos();
        return GLib.SOURCE_CONTINUE;
      });
    }
    if (!this._posQueryTimer) {
      this._posQueryTimer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 2, () => {
        if (!this._playing)
          return GLib.SOURCE_REMOVE;
        this._queryPosition();
        return GLib.SOURCE_CONTINUE;
      });
    }
  }

  _stopSync() {
    this._lastPosUpdate = 0;
    if (this._syncTimer)
      GLib.source_remove(this._syncTimer);
    this._syncTimer = 0;
    if (this._posQueryTimer)
      GLib.source_remove(this._posQueryTimer);
    this._posQueryTimer = 0;
    if (this._animSource)
      GLib.source_remove(this._animSource);
    this._animSource = 0;
    if (this._anim) {
      this._slots = this._anim.to.slice();
      this._anim = null;
    }
  }

  _queryPosition() {
    const seq = ++this._posSeq;
    const reqTrack = this._currentTrackKey;
    const reqBus = this._busName;
    try {
      const bus = Gio.bus_get_sync(Gio.BusType.SESSION, null);
      bus.call(reqBus, '/org/mpris/MediaPlayer2',
        'org.freedesktop.DBus.Properties', 'Get',
        new GLib.Variant('(ss)', [MPRIS_PLAYER, 'Position']),
        new GLib.VariantType('(v)'), Gio.DBusCallFlags.NONE, 300, null,
        (c, r) => {
          try {
            if (!this._playing || seq !== this._posSeq ||
                reqTrack !== this._currentTrackKey || reqBus !== this._busName)
              return;
            const v = c.call_finish(r).deep_unpack()[0];
            const posUs = v?.deep_unpack ? v.deep_unpack() : v;
            if (typeof posUs === 'number' && Number.isFinite(posUs) && posUs >= 0) {
              this._lastPosMs = Math.round(posUs / 1000);
              this._lastPosUpdate = GLib.get_monotonic_time();
              this._updateLineFromPos();
            }
          } catch (e) {}
        });
    } catch (e) {}
  }

  _setStatus(txt) {
    if (this._statusText === txt)
      return;
    this._statusText = txt;
    this._anim = null;
    this._repaintLyrics();
  }

  _updateLineFromPos() {
    const now = GLib.get_monotonic_time();
    const currentMs = advanceDeadReckonMs(
      this._lastPosMs, this._lastPosUpdate, now, this._rate, this._lengthMs);

    this._updateProgress(currentMs);

    if (this._isPodcast || !this._lyrics || !this._lyrics.length)
      return;

    const win = computeLyricWindow(this._lyrics, currentMs, {
      leadMs: LYRIC_LEAD_MS,
      wallLines: WALL_LINES,
      activeSlot: WALL_ACTIVE,
      introPreviewMs: 4500,
    });

    if (win.mode === 'intro') {
      this._slots = win.slots;
      this._evictItems();
      this._activeLine = -1;
      this._setStatus('INTRO INSTRUMENTAL');
      return;
    }

    this._statusText = '';
    this._syncWindow(win.slots, win.activeIdx);
  }

  setParallax(dx, dy) {
    if (!this.widget || !this._mon || !this._isFullscreen)
      return;
    // Dinding belakang ada di depth ~0.25..0.32 -> ikut parallax shader dinding
    const px = -dx * HERO_PARALLAX * 0.28;
    const py = -dy * HERO_PARALLAX * 0.28;
    if (Math.abs(px - this._parX) < 0.35 && Math.abs(py - this._parY) < 0.35)
      return;
    this._parX = px;
    this._parY = py;
    this._applyWallTransform();
  }

  _applyWallTransform() {
    if (!this._mon || !this.widget)
      return;
    const mon = this._mon;
    const rawQuad = this._atriumMeta?.wall_quad_1920x1080 || WALL_QUAD_DEFAULT;
    const sx = mon.width / 1920;
    const sy = mon.height / 1080;
    const quad = rawQuad.map(([qx, qy]) => [qx * sx + this._parX, qy * sy + this._parY]);
    this.widget.set_position(mon.x, mon.y);
    this.widget.set_size(WALL_W, WALL_H);
    this.widget.set_transform(quadMatrix(quad, WALL_W, WALL_H));

    if (this._wallFx) {
      this._wallFx.setQuadNorm(
        [rawQuad[0][0] / 1920, rawQuad[0][1] / 1080],
        [rawQuad[1][0] / 1920, rawQuad[1][1] / 1080],
        [rawQuad[2][0] / 1920, rawQuad[2][1] / 1080],
        [rawQuad[3][0] / 1920, rawQuad[3][1] / 1080],
      );
    }
  }

  place(mon, isFullscreen) {
    if (!mon || !this.widget)
      return;
    this._mon = mon;
    this._isFullscreen = !!isFullscreen;
    if (isFullscreen) {
      this._applyWallTransform();
      return;
    }
    const scale = 0.42;
    const m = new Graphene.Matrix();
    m.init_from_float([scale, 0, 0, 0, 0, scale, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
    this.widget.set_transform(m);
    const lebar = WALL_W * scale;
    const x = Math.round(mon.x + (mon.width - lebar) / 2);
    const y = mon.y + 218;
    this.widget.set_position(x, y);
  }

  destroy() {
    this._stopSync();
    this._stopStandbyClock();
    if (this._standbyTimer) {
      GLib.source_remove(this._standbyTimer);
      this._standbyTimer = 0;
    }
    if (this._agendaProxy) {
      try { this._agendaProxy.run_dispose(); } catch (e) {}
      this._agendaProxy = null;
    }
    this._agenda.clear();
    for (const it of this._items.values())
      this._dropItemMask(it);
    this._items.clear();
    try {
      this.widget.get_parent()?.remove_child(this.widget);
    } catch (e) {}
    this.widget.destroy();
  }
}

// ---- Door Portal overlay (Room 1): hanya area pintu baja yang reactive ----
class DoorPortalOverlay {
  constructor(onActivate, labelText) {
    this._destroyed = false;
    this._hover = false;
    this._glow = 0;
    this._ticker = 0;
    this._onActivate = onActivate;
    this._onHover = null;
    // Actor di _backgroundGroup tidak menerima event pointer di GNOME 46
    // (tertutup lapisan window/uiGroup), jadi overlay ini hanya menggambar.
    // Hover & klik dideteksi lewat global.get_pointer() + captured-event.
    this._area = new St.DrawingArea({reactive: false});
    this._repaintId = this._area.connect('repaint', area => this._draw(area));
    this._label = new St.Label({
      text: labelText || 'ENTER AUDIO LOUNGE',
      visible: false,
    });
    this._label.set_style(
      'font-family: "DejaVu Sans Mono", monospace; font-size: 11px; ' +
      'letter-spacing: 2px; color: #ffe2b8; ' +
      'background-color: rgba(18, 12, 8, 0.72); ' +
      'border: 1px solid rgba(255, 194, 120, 0.35); ' +
      'padding: 5px 10px; border-radius: 2px;');
    this._label.set_opacity(0);
    this._rect = null;
  }

  get widgets() {
    return [this._area, this._label];
  }

  hideAll() {
    if (this._destroyed)
      return;
    try { this._area?.hide(); this._label?.hide(); } catch (e) {}
  }

  _setHover(on) {
    if (this._destroyed || this._hover === on)
      return;
    this._hover = on;
    if (on) {
      this._label.show();
      if (this._rect)
        this.place(this._rect);
      this._onHover?.(1);
    } else {
      this._onHover?.(0);
    }
    this._ticker = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 33, () => {
      if (this._destroyed) {
        this._ticker = 0;
        return GLib.SOURCE_REMOVE;
      }
      const target = this._hover ? 1 : 0;
      const d = target - this._glow;
      if (Math.abs(d) < 0.02) {
        this._glow = target;
      } else {
        this._glow += d * 0.22;
      }
      this._label.set_opacity(this._glow);
      if (!this._hover && this._glow < 0.03)
        this._label.hide();
      this._area.queue_repaint();
      if (this._glow === target) {
        this._ticker = 0;
        return GLib.SOURCE_REMOVE;
      }
      return GLib.SOURCE_CONTINUE;
    });
  }

  _draw(area) {
    const cr = area.get_context();
    const [w, h] = area.get_surface_size();
    try {
      if (this._glow > 0.01) {
        const g = this._glow;
        // Celah cahaya amber di tepi kiri & kanan pintu
        for (const x of [0.5, w - 0.5]) {
          const grad = cairo.LinearGradient(x - w * 0.35, 0, x + w * 0.35, 0);
          grad.addColorStop(0, `rgba(255, 176, 92, 0)`);
          grad.addColorStop(0.5, `rgba(255, 190, 110, ${(0.55 * g).toFixed(3)})`);
          grad.addColorStop(1, `rgba(255, 176, 92, 0)`);
          cr.rectangle(x - w * 0.35, 0, w * 0.7, h);
          cr.setSource(grad);
          cr.fill();
        }
        cr.setSourceRGBA(1.0, 0.78, 0.48, 0.85 * g);
        cr.setLineWidth(1.2);
        cr.rectangle(0.75, 0.75, w - 1.5, h - 1.5);
        cr.stroke();
      }
    } finally {
      cr.$dispose();
    }
  }

  place(rect) {
    if (this._destroyed || !rect)
      return;
    this._rect = rect;
    const x = Math.round(rect.x);
    const y = Math.round(rect.y);
    const w = Math.max(8, Math.round(rect.w));
    const h = Math.max(8, Math.round(rect.h));
    this._area.set_position(x, y);
    this._area.set_size(w, h);
    if (this._label.visible || this._glow > 0.01) {
      let lw = 160;
      try {
        const [, nat] = this._label.get_preferred_width(-1);
        lw = nat || lw;
      } catch (e) {}
      this._label.set_position(Math.round(x + w / 2 - lw / 2), y + h + 12);
    }
  }

  destroy() {
    this._destroyed = true;
    if (this._ticker) {
      GLib.source_remove(this._ticker);
      this._ticker = 0;
    }
    if (this._repaintId) {
      try { this._area.disconnect(this._repaintId); } catch (e) {}
    }
    this._area?.destroy();
    this._label?.destroy();
    this._area = null;
    this._label = null;
    this._onActivate = null;
    this._onHover = null;
  }
}

export class Vitrine {
  enable(ext, dir) {
    this._dir = dir;
    this._buildTag = dir.split(/[\\/]/).pop().replace(/[^0-9A-Za-z]/g, '_');
    this._settings = ext.getSettings();
    this._signals = [];
    this._stage = null;
    this._plate = null;
    this._clock = null;
    this._pitBoard = null;
    this._mediaMeta = null;
    // Warna album: url terakhir, rgb hasil ekstraksi, dan bobot campuran yang
    // di-ramp. Cache dibatasi supaya berpindah-pindah lagu tidak menahan
    // puluhan Pixbuf/rgb selamanya.
    this._artUrl = '';
    this._artRgb = null;
    this._artMix = 0;
    this._artTarget = 0;
    this._artTimer = 0;
    this._artSession = null;
    this._artCache = new Map();
    this._seq = 0;
    this._destroyed = false;
    this._islandPath = null;
    this._installTabListGuard();
    this._installWorkspaceActivateGuard();
    this._dx = 0;
    this._dy = 0;
    this._poll = 0;
    this._fast = false;
    this._wasInside = false;
    this._lastPx = -1;
    this._lastPy = -1;
    this._lastMove = 0;
    this._paused = false;
    this._busy = false;
    this._busySrc = 0;
    this._mprisSub = 0;
    this._busyQuery = false;
    this._busConn = null;
    this._bgSettings = null;
    this._bgBeforeLounge = null;
    this._bgPhaseTimer = 0;
    this._staticWarned = false;
    this._lastT = 0;
    this._t0 = GLib.get_monotonic_time() / 1e6;
    this._lounge = null;
    this._loungeTarget = ROOM2;
    this._labOverlay = null;
    this._loungePoll = 0;
    this._loungeFallback = false;
    this._loungeExitReq = 0;
    this._loungeKeybound = false;
    this._wc = null;
    this._loungePending = [];
    this._loungeFlushId = 0;
    this._room = ROOM1;
    this._entering = false;
    this._doors = 0;
    this._doorOverlay = null;
    this._doorTimer = 0;
    this._doorFocus = 0;
    this._eventMon = null;
    this._eventMonId = 0;
    this._loungeEventSeq = 0;
    this._bridge = null;

    // Monitor bisa berubah tanpa sesi restart (dock HDMI, resolver skala).
    // Placement dihitung ulang, bukan dibangun ulang, supaya shader tidak
    // ikut di-compile lagi.
    this._signals.push(Main.layoutManager.connect('monitors-changed',
      () => this._place()));

    // Shell membuat Meta_BackgroundActor baru setiap wallpaper di-rebuild
    // (ganti picture-uri, monitor berubah, tema dimuat ulang) dan memasangnya
    // dengan add_child — jadi actor itu mendarat DI ATAS hero kita dan alas lama
    // menutupi terowongan. Ditumpuk ulang tiap kali, bukan hanya saat pasang.
    this._bgGroup = Main.layoutManager._backgroundGroup;
    if (this._bgGroup)
      this._signals.push(this._bgGroup.connect('child-added',
        () => this._restack()));

    // Semua sebab jeda (lock, animasi sistem mati, jendela fullscreen) lewat
    // satu gerbang. Dulu lock dan enable-animations masing-masing memanggil
    // play()/animate()-nya sendiri, jadi yang satu menyalakan lagi apa yang
    // baru dimatikan yang lain — dan fullscreen akan menumpuk di atas itu.
    if (Main.screenShield) {
      this._signals.push(Main.screenShield.connect('locked-changed',
        () => this._applyPause()));
    }
    this._watchFullscreen();
    this._watchBusy();

    for (const key of ['enabled', ...REBUILD_KEYS, ...PLACE_KEYS, ...PLATE_KEYS,
      ...RATE_KEYS, ...PAUSE_KEYS, ...BUSY_KEYS, ...LOAD_KEYS, ...STATIC_KEYS,
      ...TIME_KEYS, ...DPR_KEYS, ...LOUNGE_KEYS])
      this._signals.push(this._settings.connect(`changed::${key}`,
        () => this._applyKey(key)));

    // Gerak harus bisa dimatikan dari sistem (WCAG 2.2 SC 2.3.3). Kunci
    // enable-animations dipakai apa adanya, bukan kunci sendiri di gschema
    // noir-vitrine: sumber GSettings extension sudah dibuka shell saat start,
    // jadi menambah kunci baru berpotensi butuh logout satu kali.
    this._motion = new Gio.Settings({schema_id: MOTION_SCHEMA});
    this._signals.push(this._motion.connect(`changed::${MOTION_KEY}`,
      () => this._applyPause()));

    try {
      Main.wm.addKeybinding('exit-lounge-binding', this._settings,
        Meta.KeyBindingFlags.NONE, Shell.ActionMode.NORMAL, () => {
          if (this._room === ROOM2 || this._entering) {
            this._exitRoom2();
            return;
          }
          if (!this._lounge)
            return;
          this._loungeExitReq = (this._loungeExitReq || 0) + 1;
          this._syncLoungeState(true);
        });
      this._loungeKeybound = true;
    } catch (e) {
      log(`${TAG}: keybinding exit-lounge dilewati — ${e.message}`);
    }

    // Klik pintu baja ditangkap di stage (tembus di atas _backgroundGroup)
    // dan hanya dikonsumsi bila posisi klik benar-benar di area pintu yang
    // bebas jendela/dock/top bar.
    try {
      this._capturedId = global.stage.connect('captured-event',
        (_a, ev) => this._onCapturedEvent(ev));
    } catch (e) {
      this._capturedId = 0;
    }
    log(`${TAG}: aktif dari ${dir}`);
    this._initWeather();
    if (this._settings.get_boolean('enabled')) {
      this._load();
      this._startBridge();
    }
    this._watchStaticBg();
  }

  // GNOME Shell 46 Alt+Tab crash ("window is null") bila get_tab_list masih
  // memuat MetaWindow yang sudah unmanaging (compositor actor = null), mis.
  // sisa Chrome Room 2 yang ditutup paksa. Buang jendela seperti itu dari
  // daftar switcher tanpa mengubah jendela normal.
  _installTabListGuard() {
    try {
      const disp = global.display;
      if (!disp || disp._noirTabListGuard)
        return;
      const orig = disp.get_tab_list.bind(disp);
      disp.get_tab_list = function(type, ws) {
        let list;
        try {
          list = orig(type, ws);
        } catch (e) {
          return [];
        }
        return (list || []).filter((w) => {
          try {
            return !!(w && typeof w.get_compositor_private === 'function' &&
              w.get_compositor_private());
          } catch (e) {
            return false;
          }
        });
      };
      disp._noirTabListGuard = true;
      log(`${TAG}: penjaga daftar Alt+Tab terpasang`);
    } catch (e) {
      log(`${TAG}: gagal pasang penjaga Alt+Tab — ${e.message}`);
    }
  }

  // GNOME Shell 46 crash di workspaceAnimation.js (newWs.activate(endTime))
  // bila Meta.Workspace.activate dipanggil saat masih ada MetaWindow yang
  // unmanaging (compositor actor sudah null). Mutter menelusuri window itu di
  // jalur fokus sampai assertion '!window->unmanaging' lalu SIGSEGV. Tunda
  // aktivasi workspace sebentar sampai window unmanaging selesai dibuang.
  _installWorkspaceActivateGuard() {
    try {
      const proto = Meta.Workspace?.prototype;
      if (!proto || proto._noirActivateGuard)
        return;
      const orig = proto.activate;
      if (typeof orig !== 'function')
        return;
      const hasUnmanaging = (ws) => {
        let wins = [];
        try { wins = ws.list_windows() || []; } catch (e) { return false; }
        for (const w of wins) {
          try {
            if (w && typeof w.get_compositor_private === 'function' &&
                !w.get_compositor_private())
              return true;
          } catch (e) {
            return true;
          }
        }
        return false;
      };
      proto.activate = function(timestamp) {
        let bad = false;
        try { bad = hasUnmanaging(this); } catch (e) { bad = false; }
        if (!bad)
          return orig.call(this, timestamp);
        log(`${TAG}: aktivasi workspace ditunda — ada window unmanaging`);
        let tries = 0;
        const retry = () => {
          let gone = false;
          try { gone = this.index() === -1; } catch (e) { gone = true; }
          if (gone)
            return GLib.SOURCE_REMOVE;
          let stillBad = false;
          try { stillBad = hasUnmanaging(this); } catch (e) { stillBad = false; }
          if (!stillBad || ++tries >= 60) {
            if (stillBad)
              log(`${TAG}: window unmanaging bertahan lama — aktivasi workspace diteruskan`);
            try { orig.call(this, timestamp); } catch (e) {}
            return GLib.SOURCE_REMOVE;
          }
          return GLib.SOURCE_CONTINUE;
        };
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, 50, retry);
      };
      proto._noirActivateGuard = true;
      log(`${TAG}: penjaga aktivasi workspace terpasang`);
    } catch (e) {
      log(`${TAG}: gagal pasang penjaga aktivasi workspace — ${e.message}`);
    }
  }

  // picture-uri dijaga, bukan diset sekali: kunci itu milik schema sistem dan
  // bisa ditulis siapa saja (Settings, gnome-control-center, skrip), jadi satu
  // satunya cara tahu ada yang ganti adalah sinyal changed-nya sendiri.
  _watchStaticBg() {
    if (!this._bgSettings) {
      try {
        this._bgSettings = new Gio.Settings({schema_id: BG_SCHEMA});
      } catch (e) {
        log(`${TAG}: schema background tidak ketemu (${e.message}), still tidak dijaga`);
        return;
      }
      for (const k of BG_KEYS)
        this._signals.push(this._bgSettings.connect(`changed::${k}`,
          () => this._applyStaticBg()));
      this._bgPhaseTimer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 60, () => {
        if (!this._destroyed && this._room === ROOM2)
          this._applyStaticBg();
        return GLib.SOURCE_CONTINUE;
      });
    }
    this._applyStaticBg();
  }

  _loungeWallpaperPath() {
    const weather = {
      cloudCover: this._weatherCloud ?? 0,
      rainIntensity: this._weatherRain ?? 0.0,
    };
    const st = computeDynamicTimeOfDayState(
      this._str('time-phase', 'auto'), new Date(), this._solarData, weather);
    const phase = (st.phaseA !== st.phaseB && Number(st.mix) >= 0.5)
      ? st.phaseB : st.phaseA;
    return LOUNGE_PHASES[phase] || LOUNGE_PHASES.afternoon;
  }

  _restoreLoungeWallpaper() {
    if (!this._bgSettings || !this._bgBeforeLounge)
      return;
    const saved = this._bgBeforeLounge;
    this._bgBeforeLounge = null;
    for (const k of BG_KEYS) {
      if (!(k in saved) || this._bgSettings.get_string(k) === saved[k])
        continue;
      try {
        this._bgSettings.set_string(k, saved[k]);
      } catch (e) {}
    }
  }

  _applyStaticBg(forceRoom1 = false) {
    if (!this._bgSettings)
      return;
    if (this._destroyed && !forceRoom1)
      return;
    const inLounge = !forceRoom1 && this._room === ROOM2;
    const keep = this._flag('keep-static-background', true);

    if (inLounge) {
      const path = this._loungeWallpaperPath();
      if (GLib.file_test(path, GLib.FileTest.EXISTS)) {
        if (!this._bgBeforeLounge) {
          const saved = {};
          for (const k of BG_KEYS)
            saved[k] = this._bgSettings.get_string(k);
          this._bgBeforeLounge = saved;
        }
        const want = GLib.filename_to_uri(path, null);
        for (const k of BG_KEYS) {
          // Bandingkan dulu: menulis nilai yang sama memicu changed:: lagi.
          if (this._bgSettings.get_string(k) === want)
            continue;
          this._bgSettings.set_string(k, want);
          log(`${TAG}: ${k} dipindah ke wallpaper Room 2`);
        }
        return;
      }
      if (!this._staticWarned) {
        this._staticWarned = true;
        log(`${TAG}: ${path} tidak ada — wallpaper Room 2 dilewati`);
      }
    }

    if (!keep) {
      if (this._bgBeforeLounge)
        this._restoreLoungeWallpaper();
      return;
    }
    if (!GLib.file_test(HERO_STATIC, GLib.FileTest.EXISTS)) {
      if (!this._staticWarned) {
        this._staticWarned = true;
        log(`${TAG}: ${HERO_STATIC} tidak ada — jalankan tools/bake_static.py, ` +
          'celah animasi workspace akan tetap memakai wallpaper lama');
      }
      return;
    }
    this._bgBeforeLounge = null;
    const want = GLib.filename_to_uri(HERO_STATIC, null);
    for (const k of BG_KEYS) {
      // Bandingkan dulu: menulis nilai yang sama memicu changed:: lagi.
      if (this._bgSettings.get_string(k) === want)
        continue;
      this._bgSettings.set_string(k, want);
      log(`${TAG}: ${k} dipindah ke still hero`);
    }
  }

  // #3: dua sinyal yang benar-benar dipakai shell 46 sendiri untuk gesture
  // unfullscreen (ui/main.js:949-950), jadi tidak ada API privat yang disentuh.
  _watchFullscreen() {
    const disp = global.display;
    for (const sig of ['in-fullscreen-changed', 'notify::focus-window', 'window-created', 'window-demands-attention'])
      this._signals.push(disp.connect(sig, () => this._applyPause()));
    const wm = global.workspace_manager;
    if (wm)
      this._signals.push(wm.connect('active-workspace-changed', () => {
        // Room 2 menempel sebagai wallpaper desktop di semua workspace:
        // jangan pernah keluar otomatis saat workspace berpindah.
        if (this._room === ROOM2 && this._lounge?.win)
          this._showChrome();
        this._applyPause();
      }));
  }

  // "Sibuk" = ada pemutar media yang benar-benar memutar. Inhibitor sesi
  // sengaja BUKAN sinyal: di mesin ini InhibitedActions sudah = 8 waktu tidak
  // ada media jalan, jadi ikut memakainya membuat wallpaper turun laju
  // selamanya. Efeknya juga bukan jeda — hero pindah ke fps-idle, masih
  // bernapas tapi tidak mengganggu.
  _watchBusy() {
    if (!this._flag('pause-on-busy', true)) {
      this._unwatchBusy();
      this._setBusy(false, null);
      return;
    }
    if (!this._busySrc) {
      this._busySrc = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, BUSY_SEC,
        () => {
          this._queryBusy();
          return GLib.SOURCE_CONTINUE;
        });
    }
    const conn = this._bus();
    if (conn && !this._mprisSub) {
      try {
        this._mprisSub = conn.signal_subscribe(
          null,
          'org.freedesktop.DBus.Properties',
          'PropertiesChanged',
          null,
          null,
          Gio.DBusSignalFlags.NONE,
          (c, sender, path) => {
            if (path && path.indexOf('/org/mpris/MediaPlayer2') === 0)
              this._queryBusy();
          });
      } catch (e) {}
    }
    if (conn && !this._mprisSeekSub) {
      try {
        this._mprisSeekSub = conn.signal_subscribe(
          null,
          MPRIS_PLAYER,
          'Seeked',
          '/org/mpris/MediaPlayer2',
          null,
          Gio.DBusSignalFlags.NONE,
          (_c, _sender, _path, _iface, _signal, params) => {
            try {
              const v = params?.get_child_value(0);
              const posUs = v?.deep_unpack ? v.deep_unpack() : v;
              if (typeof posUs === 'number' && Number.isFinite(posUs) && posUs >= 0)
                this._pitBoard?.onSeekSignal?.(Math.round(posUs / 1000));
            } catch (e) {}
          });
      } catch (e) {}
    }
    this._queryBusy();
  }

  _unwatchBusy() {
    if (this._busySrc)
      GLib.source_remove(this._busySrc);
    this._busySrc = 0;
    if (this._busConn && this._mprisSub) {
      try {
        this._busConn.signal_unsubscribe(this._mprisSub);
      } catch (e) {}
      this._mprisSub = 0;
    }
    if (this._busConn && this._mprisSeekSub) {
      try {
        this._busConn.signal_unsubscribe(this._mprisSeekSub);
      } catch (e) {}
      this._mprisSeekSub = 0;
    }
  }

  _bus() {
    if (!this._busConn) {
      try {
        this._busConn = Gio.bus_get_sync(Gio.BusType.SESSION, null);
      } catch (e) {
        log(`${TAG}: session bus tidak terbuka (${e})`);
        return null;
      }
    }
    return this._busConn;
  }

  // Semua panggilan async: tidak ada satu pun jalur yang boleh menahan main
  // loop shell, meski cuma sesaat. _busyQuery menjagain supaya satu pertanyaan
  // yang lambat tidak memicu pertanyaan kedua sebelum yang pertama pulang.
  _queryBusy() {
    if (this._destroyed || this._busyQuery || this._paused || !this._stage)
      return;
    const conn = this._bus();
    if (!conn)
      return;
    this._busyQuery = true;
    conn.call('org.freedesktop.DBus', '/org/freedesktop/DBus',
      'org.freedesktop.DBus', 'ListNames', null,
      new GLib.VariantType('(as)'), Gio.DBusCallFlags.NONE, DBUS_MS, null,
      (c, r) => {
        let players;
        try {
          players = c.call_finish(r).deep_unpack()[0]
            .filter(n => n.indexOf(MPRIS_PREFIX) === 0);
        } catch (e) {
          this._busyQuery = false;
          return;
        }
        if (!players.length) {
          this._busyQuery = false;
          this._setBusy(false, null);
          return;
        }
        let sisa = players.length, main = 0;
        // Beberapa pemutar bisa aktif bersamaan (mis. Spotify desktop + tab web
        // player). Yang dipakai untuk lirik dipilih berurutan: Spotify desktop,
        // lalu browser, lalu pemutar lain. Nama bus-nya ikut dikirim supaya
        // Position dan PlayPause menuju pemutar yang benar — bukan selalu
        // org.mpris.MediaPlayer2.spotify.
        const kandidat = [];
        const prioritas = (n) => {
          if (n === 'org.mpris.MediaPlayer2.spotify')
            return 0;
          if (/(chrome|chromium|brave|edge|vivaldi|opera|firefox)/i.test(n))
            return 1;
          return 2;
        };
        const selesai = () => {
          if (--sisa)
            return;
          kandidat.sort((a, b) => prioritas(a.bus) - prioritas(b.bus));
          this._busyQuery = false;
          this._setBusy(main > 0, kandidat[0] || null);
        };
        for (const name of players) {
          conn.call(name, '/org/mpris/MediaPlayer2',
            'org.freedesktop.DBus.Properties', 'GetAll',
            new GLib.Variant('(s)', [MPRIS_PLAYER]),
            new GLib.VariantType('(a{sv})'), Gio.DBusCallFlags.NONE, DBUS_MS, null,
            (c2, r2) => {
              try {
                const unpacked = c2.call_finish(r2).deep_unpack()[0];
                const statusVar = unpacked['PlaybackStatus'];
                const s = statusVar?.deep_unpack ? statusVar.deep_unpack() : statusVar;
                if (s === 'Playing') {
                  main++;
                  const metaVar = unpacked['Metadata'];
                  const rawMeta = metaVar?.deep_unpack ? metaVar.deep_unpack() : {};
                  const titleVar = rawMeta['xesam:title'];
                  const artistVar = rawMeta['xesam:artist'];
                  const title = titleVar?.deep_unpack ? titleVar.deep_unpack() : (titleVar || 'Unknown Track');
                  let artist = 'Unknown Artist';
                  if (artistVar) {
                    const rawA = artistVar.deep_unpack ? artistVar.deep_unpack() : artistVar;
                    artist = Array.isArray(rawA) ? rawA.join(', ') : (rawA || 'Unknown Artist');
                  }
                  const lenVar = rawMeta['mpris:length'];
                  let lengthMs = 0;
                  if (lenVar) {
                    const rawL = lenVar.deep_unpack ? lenVar.deep_unpack() : lenVar;
                    if (typeof rawL === 'number')
                      lengthMs = Math.round(rawL / 1000);
                  }
                  const artVar = rawMeta['mpris:artUrl'];
                  const artUrl = artVar?.deep_unpack ? artVar.deep_unpack() : (artVar || '');
                  const trackVar = rawMeta['mpris:trackid'];
                  const rawTrack = trackVar?.deep_unpack ? trackVar.deep_unpack() : trackVar;
                  const trackId = rawTrack ? String(rawTrack) : '';
                  const posVar = unpacked['Position'];
                  const rawPos = posVar?.deep_unpack ? posVar.deep_unpack() : posVar;
                  const posMs = (typeof rawPos === 'number' && Number.isFinite(rawPos) && rawPos >= 0)
                    ? Math.round(rawPos / 1000) : undefined;
                  const rateVar = unpacked['Rate'];
                  const rawRate = rateVar?.deep_unpack ? rateVar.deep_unpack() : rateVar;
                  const rate = (typeof rawRate === 'number' && Number.isFinite(rawRate) && rawRate >= 0)
                    ? rawRate : 1.0;
                  kandidat.push({ bus: name, title, artist, status: s, lengthMs,
                    trackId, posMs, posAtUs: GLib.get_monotonic_time(), rate,
                    artUrl: typeof artUrl === 'string' ? artUrl : '' });
                }
              } catch (e) {
                // Player mati di tengah tanya: bukan siapa-siapa lagi.
              }
              selesai();
            });
        }
      });
  }

  _setBusy(on, meta) {
    on = !!on;
    const metaChanged = on && meta && (!this._mediaMeta ||
      meta.title !== this._mediaMeta.title || meta.artist !== this._mediaMeta.artist ||
      meta.bus !== this._mediaMeta.bus || meta.artUrl !== this._mediaMeta.artUrl ||
      meta.lengthMs !== this._mediaMeta.lengthMs || meta.trackId !== this._mediaMeta.trackId);
    if (this._busy === on && !metaChanged) {
      if (on && meta)
        this._pitBoard?.syncTelemetry?.(meta);
      return;
    }
    this._busy = on;
    this._mediaMeta = on ? meta : null;
    log(`${TAG}: media ${on ? `berjalan [${meta?.artist || '?'} - ${meta?.title || '?'}]` : 'berhenti'} — hero ${on ? 'ke fps-idle' : 'ikut gerak pointer'}`);
    // Media berhenti jangan dihukum tiga detik tanpa gerak: buka jendela aktif
    // dulu, lalu aturan IDLE_MS yang memutuskan.
    if (!on && this._stage)
      this._lastMove = GLib.get_monotonic_time() / 1000;
    this._pitBoard?.update(on, meta);
    this._plate?.setMusic?.(on);
    this._stage?.setMusic?.(on);
    // Sampul hanya bermakna saat ada lagu; berhenti memutar mengembalikan lampu
    // ke netral. Saat resume, url yang sama tidak diunduh ulang — cukup
    // ramp-nya dinaikkan lagi.
    if (on && meta?.artUrl)
      this._loadAlbumColor(meta.artUrl);
    else if (!on)
      this._rampAlbum(0);
    if (on && this._stage?.setIdle && this._room !== ROOM2 && !this._entering)
      this._stage.setIdle(false);
  }

  // Fullscreen di monitor tempat hero tinggal. Maximized sengaja tidak ikut:
  // jendela biasa masih menyisakan wallpaper di tepinya.
  _hasActiveWindows() {
    const ws = global.workspace_manager?.get_active_workspace?.();
    const idx = Main.layoutManager.primaryIndex;
    for (const wa of global.get_window_actors()) {
      const win = wa.meta_window;
      if (!win || (this._lounge?.win && win === this._lounge.win))
        continue;
      if (win.minimized || !win.showing_on_its_workspace())
        continue;
      if (win.located_on_workspace && ws && !win.located_on_workspace(ws))
        continue;
      if (win.is_skip_taskbar())
        continue;
      if (win.get_monitor() === idx)
        return true;
    }
    return false;
  }

  _isOccluded() {
    const ws = global.workspace_manager?.get_active_workspace?.();
    const idx = Main.layoutManager.primaryIndex;
    const mon = Main.layoutManager.primaryMonitor;
    const screenArea = mon ? (mon.width * mon.height) : (1920 * 1080);
    for (const wa of global.get_window_actors()) {
      const win = wa.meta_window;
      if (!win || (this._lounge?.win && win === this._lounge.win))
        continue;
      if (win.minimized || !win.showing_on_its_workspace())
        continue;
      if (win.located_on_workspace && ws && !win.located_on_workspace(ws))
        continue;
      if (win.is_skip_taskbar())
        continue;
      if (win.get_monitor() === idx) {
        if (win.maximized_horizontally && win.maximized_vertically)
          return true;
        const rect = win.get_frame_rect?.();
        if (rect && (rect.width * rect.height) >= 0.70 * screenArea)
          return true;
      }
    }
    return false;
  }

  _fullscreenNow() {
    const ws = global.workspace_manager?.get_active_workspace?.();
    const idx = Main.layoutManager.primaryIndex;
    for (const wa of global.get_window_actors()) {
      const win = wa.meta_window;
      if (!win || (this._lounge?.win && win === this._lounge.win))
        continue;
      if (!win?.is_fullscreen() || win.minimized ||
          !win.showing_on_its_workspace())
        continue;
      if (win.located_on_workspace && ws && !win.located_on_workspace(ws))
        continue;
      if (win.get_monitor() === idx)
        return true;
    }
    return false;
  }

  _pauseReasons() {
    const r = [];
    if (Main.screenShield?.locked)
      r.push('lock');
    if (!this._animate())
      r.push('animasi mati');
    if (this._flag('pause-on-fullscreen', true) && this._fullscreenNow())
      r.push('fullscreen');
    return r;
  }

  // Satu-satunya tempat yang boleh menghentikan atau menyalakan mesin hero.
  // 'lock' menyembunyikan actornya (layar memang sudah tertutup); sebab lain
  // hanya membekukan, karena WCAG menuntut gerak berhenti — bukan wallpaper
  // hilang.
  _applyPause() {
    if (this._destroyed)
      return;
    // Di Room 2 wallpaper hero/plat tertutup Chrome. Sinyal fokus/jendela
    // tidak boleh menyalakan lagi timer hero di belakang Chrome.
    if (this._room === ROOM2 || this._entering) {
      this._syncLoungeState();
      this._stopPoll();
      this._stage?.animate?.(false);
      this._plate?.animate?.(false);
      if (!this._entering)
        this._doorOverlay?._setHover?.(false);
      return;
    }
    if (!this._stage) {
      this._syncLoungeState();
      return;
    }
    const sebab = this._pauseReasons();
    const jeda = sebab.length > 0;
    if (jeda !== this._paused) {
      this._paused = jeda;
      log(`${TAG}: ${jeda ? 'jeda' : 'lanjut'} — ${sebab.join(' + ') || 'sebab habis'}`);
      if (!jeda) {
        this._stage.play();
        this._settle();
      } else {
        this._stopPoll();
        this._doorOverlay?._setHover?.(false);
        this._plate?.animate(false);
        if (sebab.includes('lock'))
          this._stage.stop();
        else
          this._stage.animate(false);
        return;
      }
    }
    // Mode adaptif: jika tidak dalam jeda sistem, atur idle rate saat ada jendela aktif
    if (!jeda && this._stage?.setIdle) {
      const occluded = !this._busy && this._isOccluded();
      const hasWin = this._hasActiveWindows();
      const targetIdleFps = this._num('fps-idle', FPS_IDLE_DEFAULT);
      if (occluded) {
        this._stage.setIdleFps?.(2);
        this._stage.setIdle(true);
      } else if (hasWin) {
        this._stage.setIdleFps?.(targetIdleFps);
        this._stage.setIdle(true);
      } else {
        this._stage.setIdleFps?.(targetIdleFps);
        this._stage.setIdle(false);
      }
    }
  }

  _animate() {
    return this._motion?.get_boolean(MOTION_KEY) ?? true;
  }

  // Reset ke titik awal lalu hentikan polling kalau gerak memang dimatikan.
  _settle() {
    this._dx = 0;
    this._dy = 0;
    if (this._stage?.widget)
      this._applyOffset();
    // Plat ikut aturan WCAG yang sama: wash dan kabut berhenti, tapi platnya
    // tetap tergambar — yang dimatikan geraknya, bukan wallpaper barunya.
    this._plate?.setParallax(0, 0);
    this._plate?.animate(this._animate());
    this._stage?.setParallax?.(0, 0);
    this._stage?.animate?.(this._animate());
    if (!this._animate()) {
      this._stopPoll();
      return;
    }
    this._startPoll();
  }

  _startPoll() {
    if (this._poll || this._destroyed || !this._animate())
      return;
    this._fast = false;
    this._lastT = GLib.get_monotonic_time() / 1000;
    // Mulai dalam jendela aktif: tanpa ini setiap reload langsung jatuh ke
    // fps-idle dan wallpaper terlihat "mati" selama tiga detik pertama.
    this._lastMove = this._lastT;
    this._lastPx = -1;
    this._lastPy = -1;
    this._poll = GLib.timeout_add(GLib.PRIORITY_DEFAULT, POLL_IDLE,
      () => this._tick());
  }

  _stopPoll() {
    if (this._poll)
      GLib.source_remove(this._poll);
    this._poll = 0;
    this._fast = false;
  }

  // Actor di _backgroundGroup tidak reactive dan shell 46 tidak punya signal
  // gerak pointer yang bisa dipakai tanpa merebut klik dari ikon desktop, jadi
  // posisi dibaca lewat polling: 100 ms saat diam, 16 ms hanya selama ada yang
  // masih bergerak.
  _tick() {
    const stage = this._stage;
    if (!stage || this._destroyed || stage._destroyed) {
      this._stopPoll();
      return GLib.SOURCE_REMOVE;
    }
    const now = GLib.get_monotonic_time() / 1000;
    const dt = Math.min(Math.max(now - this._lastT, 1), 100);
    this._lastT = now;

    let [px, py] = global.get_pointer();
    const r = stage.hitRect();
    const inside = px >= r.x && px <= r.x + r.w && py >= r.y && py <= r.y + r.h;

    const occluded = !this._busy && this._isOccluded();

    // Jika layar tertutup jendela maximized/besar, hentikan scrub pointer & turunkan laju ke 2 fps
    if (occluded) {
      if (this._fast) {
        this._fast = false;
        GLib.source_remove(this._poll);
        this._poll = GLib.timeout_add(GLib.PRIORITY_LOW, POLL_IDLE, () => this._tick());
      }
      this._doorOverlay?._setHover?.(false);
      this._stage?.setIdleFps?.(2);
      this._stage?.setIdle?.(true);
      this._wasOccluded = true;
      return GLib.SOURCE_CONTINUE;
    }

    if (this._wasOccluded) {
      this._wasOccluded = false;
      this._stage?.setIdleFps?.(this._num('fps-idle', FPS_IDLE_DEFAULT));
    }

    // #8: Interaksi kursor scrub turntable (gantikan auto-spin 360)
    if (inside && stage.showCell) {
      const relX = (px - r.x) / Math.max(r.w, 1);
      // Rentang yaw +/- 6 frame di sekitar hero cell (12)
      const offset = Math.round((relX - 0.5) * 12);
      const targetCell = (HERO_CELL + offset + CELLS) % CELLS;
      if (targetCell !== stage._cell && !stage._spin)
        stage.showCell(targetCell);
    } else if (this._wasInside && stage.showCell) {
      if (stage._cell !== HERO_CELL && !stage._spin)
        stage.showCell(HERO_CELL);
    }
    this._wasInside = inside;

    const mon = Main.layoutManager.primaryMonitor;
    let tx = 0;
    let ty = 0;
    if (mon) {
      // Di luar area pemicu target kembali ke nol; di dalam, mobil mengikuti
      // pointer dengan simpangan maksimum AMP_x/AMP_y di tepi monitor.
      const nx = (px - (mon.x + mon.width / 2)) / (mon.width / 2);
      const ny = (py - (mon.y + mon.height / 2)) / (mon.height / 2);
      if (inside) {
        tx = Math.max(-1, Math.min(1, nx)) * AMP_X;
        ty = Math.max(-1, Math.min(1, ny)) * AMP_Y;
      }
    }

    const k = 1 - Math.exp(-dt / TAU);
    this._dx += (tx - this._dx) * k;
    this._dy += (ty - this._dy) * k;
    const moving = Math.abs(tx - this._dx) > 0.4 || Math.abs(ty - this._dy) > 0.4;
    // Satu-satunya alasan polling cepat: ada yang benar-benar berubah. 'inside'
    // tidak dipakai lagi karena pada preset layar-penuh ia selalu benar.
    const moved = Math.abs(px - this._lastPx) > 0.5 ||
      Math.abs(py - this._lastPy) > 0.5;
    if (moved) {
      this._lastPx = px;
      this._lastPy = py;
      this._lastMove = now;
    }
    const idle = !this._busy &&
      (!moved && !moving && now - this._lastMove > IDLE_MS);
    this._applyOffset();
    this._plate?.setParallax(this._dx, this._dy);
    this._stage?.setParallax?.(this._dx, this._dy);
    this._pitBoard?.setParallax?.(this._dx, this._dy);
    this._updateDoorOverlay();
    this._updateDoorHover(px, py);
    stage.setIdle?.(idle);

    const wantFast = moved || moving || !!stage._spin;
    if (wantFast !== this._fast) {
      this._fast = wantFast;
      GLib.source_remove(this._poll);
      this._poll = GLib.timeout_add(GLib.PRIORITY_LOW,
        wantFast ? POLL_ACTIVE : POLL_IDLE, () => this._tick());
    }
    return GLib.SOURCE_CONTINUE;
  }

  // ---- Door Portal & Room transition (Hybrid Cycles 2.5D) ----
  _ensureDoorOverlay() {
    if (this._doorOverlay || !this._bgGroup)
      return;
    const ov = new DoorPortalOverlay(() => this._enterRoom3(), 'ENTER COMMAND LAB');
    ov._onHover = (on) => {
      this._stage?.setDoorHover?.(on);
    };
    this._doorOverlay = ov;
    for (const w of ov.widgets)
      this._bgGroup.add_child(w);
    if (!this._labOverlay) {
      this._labOverlay = new DoorPortalOverlay(() => this._enterRoom3(), 'ENTER COMMAND LAB');
      for (const w of this._labOverlay.widgets)
        this._bgGroup.add_child(w);
    }
    this._restack();
    this._updateDoorOverlay();
  }

  _destroyDoorOverlay() {
    if (this._doorTimer) {
      try { GLib.source_remove(this._doorTimer); } catch (e) {}
      this._doorTimer = 0;
    }
    this._doorFocus = 0;
    if (this._doorOverlay) {
      try { this._doorOverlay.destroy(); } catch (e) {}
      this._doorOverlay = null;
    }
    if (this._labOverlay) {
      try { this._labOverlay.destroy(); } catch (e) {}
      this._labOverlay = null;
    }
  }

  _doorScreenRect() {
    const stage = this._stage;
    const mon = Main.layoutManager.primaryMonitor;
    if (!stage || !mon || stage.backend !== 'hero')
      return null;
    const r = stage.doorRectNorm();
    return {
      x: mon.x + r.x * mon.width,
      y: mon.y + r.y * mon.height,
      w: r.w * mon.width,
      h: r.h * mon.height,
    };
  }

  // True hanya bila titik layar adalah desktop kosong: bukan top bar, bukan
  // dock/dash/panel, dan tidak tertutup jendela aplikasi (kecuali jendela
  // lounge kita sendiri saat Room 2).
  _freeDesktopAt(x, y) {
    const mon = Main.layoutManager.primaryMonitor;
    if (!mon)
      return false;
    // Top bar / panel utama.
    try {
      const panel = Main.panel;
      const ph = panel?.height ?? 32;
      if (y < mon.y + ph && x >= mon.x && x <= mon.x + mon.width)
        return false;
    } catch (e) {}
    // Jendela aplikasi yang menutupi titik.
    try {
      for (const wa of global.get_window_actors()) {
        if (!wa.visible)
          continue;
        const win = wa.meta_window;
        if (!win || (this._lounge?.win && win === this._lounge.win))
          continue;
        if (win.minimized)
          continue;
        if (win.is_skip_taskbar?.() || win.is_desktop?.() || win.is_dock?.())
          continue;
        if (win.showing_on_its_workspace && !win.showing_on_its_workspace())
          continue;
        if (win.located_on_workspace) {
          const ws = global.workspace_manager?.get_active_workspace?.();
          if (ws && !win.located_on_workspace(ws))
            continue;
        }
        const r = win.get_frame_rect?.();
        if (r && x >= r.x && x <= r.x + r.width &&
            y >= r.y && y <= r.y + r.height)
          return false;
      }
    } catch (e) {}
    // Actor shell reactive di titik (dock/ditolak, background/hero diizinkan).
    try {
      const actor = global.stage.get_actor_at_pos(Clutter.PickMode.REACTIVE, x, y);
      if (actor && actor !== global.stage && actor !== Main.uiGroup &&
          actor !== this._bgGroup) {
        const cls = actor.constructor?.name || '';
        if (!cls.includes('Background')) {
          let a = actor;
          let inBg = false;
          while (a) {
            if (a === this._bgGroup) {
              inBg = true;
              break;
            }
            a = a.get_parent?.();
          }
          if (!inBg)
            return false;
        }
      }
    } catch (e) {}
    return true;
  }

  _labScreenRect() {
    const stage = this._stage;
    const mon = Main.layoutManager.primaryMonitor;
    if (!stage || !mon || stage.backend !== 'hero')
      return null;
    return {
      x: mon.x + LAB_RECT_NORM.x * mon.width,
      y: mon.y + LAB_RECT_NORM.y * mon.height,
      w: LAB_RECT_NORM.w * mon.width,
      h: LAB_RECT_NORM.h * mon.height,
    };
  }

  _doorHit(px, py) {
    const r = this._doorScreenRect();
    if (!r)
      return false;
    if (px < r.x || px > r.x + r.w || py < r.y || py > r.y + r.h)
      return false;
    return this._freeDesktopAt(px, py);
  }

  _labHit(px, py) {
    const r = this._labScreenRect();
    if (!r)
      return false;
    if (px < r.x || px > r.x + r.w || py < r.y || py > r.y + r.h)
      return false;
    return this._freeDesktopAt(px, py);
  }

  _updateDoorHover(px, py) {
    const ov = this._doorOverlay;
    if (!ov)
      return;
    const active = this._room === ROOM1 && !this._paused &&
      !this._entering && !this._doorTimer &&
      this._stage?.backend === 'hero' &&
      !GLib.file_test('/tmp/noir_no_door', GLib.FileTest.EXISTS);
    const on = active && this._doorHit(px, py);
    if (on !== ov._hover) {
      log(`${TAG}: hover pintu Command Lab ${on ? 'masuk' : 'keluar'} di ${Math.round(px)},${Math.round(py)}`);
    }
    ov._setHover(on);
    const labOv = this._labOverlay;
    if (labOv) {
      const onLab = active && !on && this._labHit(px, py);
      if (onLab !== !!labOv._hover)
        log(`${TAG}: hover laptop Command Lab ${onLab ? 'masuk' : 'keluar'} di ${Math.round(px)},${Math.round(py)}`);
      labOv._setHover(onLab);
    }
  }

  _onCapturedEvent(ev) {
    if (this._destroyed || this._room !== ROOM1 || this._entering ||
        this._doorTimer || this._paused)
      return Clutter.EVENT_PROPAGATE;
    if (!this._stage || this._stage.backend !== 'hero')
      return Clutter.EVENT_PROPAGATE;
    let type = 0;
    try { type = ev.type(); } catch (e) { return Clutter.EVENT_PROPAGATE; }
    if (type !== Clutter.EventType.BUTTON_PRESS)
      return Clutter.EVENT_PROPAGATE;
    let button = 0;
    try { button = ev.get_button(); } catch (e) {}
    if (button !== 1)
      return Clutter.EVENT_PROPAGATE;
    const [px, py] = global.get_pointer();
    if (this._doorHit(px, py)) {
      log(`${TAG}: klik pintu Command Lab terdeteksi di ${Math.round(px)},${Math.round(py)}`);
      this._enterRoom3();
      return Clutter.EVENT_STOP;
    }
    if (this._labHit(px, py)) {
      log(`${TAG}: klik laptop Command Lab terdeteksi di ${Math.round(px)},${Math.round(py)}`);
      this._enterRoom3();
      return Clutter.EVENT_STOP;
    }
    return Clutter.EVENT_PROPAGATE;
  }

  _updateDoorOverlay() {
    const ov = this._doorOverlay;
    const stage = this._stage;
    if (!ov || !stage)
      return;
    const mon = Main.layoutManager.primaryMonitor;
    const active = this._room === ROOM1 && !this._paused &&
      !this._entering && !this._doorTimer &&
      stage.backend === 'hero' && !!mon &&
      !GLib.file_test('/tmp/noir_no_door', GLib.FileTest.EXISTS);
    if (!active) {
      try {
        ov._setHover(false);
        ov.hideAll();
        this._labOverlay?._setHover(false);
        this._labOverlay?.hideAll();
      } catch (e) {}
      return;
    }
    try {
      ov._area.show();
      const r = stage.doorRectNorm();
      ov.place({
        x: mon.x + r.x * mon.width,
        y: mon.y + r.y * mon.height,
        w: r.w * mon.width,
        h: r.h * mon.height,
      });
      if (this._labOverlay) {
        this._labOverlay._area.show();
        this._labOverlay.place({
          x: mon.x + LAB_RECT_NORM.x * mon.width,
          y: mon.y + LAB_RECT_NORM.y * mon.height,
          w: LAB_RECT_NORM.w * mon.width,
          h: LAB_RECT_NORM.h * mon.height,
        });
      }
    } catch (e) {}
  }

  // Crossfade balik dari amber (doorFocus) ke scene Room 1.
  _resetDoorFocus(ms = 550) {
    if (!this._stage)
      return;
    if (this._doorTimer) {
      try { GLib.source_remove(this._doorTimer); } catch (e) {}
      this._doorTimer = 0;
    }
    const from = this._doorFocus || 0;
    if (from <= 0.001 || ms <= 0) {
      this._doorFocus = 0;
      this._stage.setDoorFocus(0);
      this._updateDoorOverlay();
      return;
    }
    const t0 = GLib.get_monotonic_time();
    this._doorTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 33, () => {
      if (this._destroyed || !this._stage) {
        this._doorTimer = 0;
        return GLib.SOURCE_REMOVE;
      }
      const k = Math.min(1,
        (GLib.get_monotonic_time() - t0) / 1000 / Math.max(1, ms));
      const e = k * k * (3 - 2 * k);
      const f = from * (1 - e);
      this._doorFocus = f;
      this._stage.setDoorFocus(f);
      if (k < 1)
        return GLib.SOURCE_CONTINUE;
      this._doorTimer = 0;
      this._doorFocus = 0;
      this._stage.setDoorFocus(0);
      this._updateDoorOverlay();
      return GLib.SOURCE_REMOVE;
    });
  }

  _enterRoom3() {
    if (this._destroyed || this._room === ROOM3 || this._entering ||
        this._doorTimer)
      return;
    if (!this._stage || this._stage.backend !== 'hero') {
      log(`${TAG}: Room 3 tidak tersedia (HeroStage tidak aktif)`);
      return;
    }
    this._entering = true;
    this._loungeTarget = ROOM3;
    this._labOverlay?._setHover(false);
    this._labOverlay?.hideAll?.();
    this._doorOverlay?.hideAll?.();
    log(`${TAG}: mulai masuk Room 3 Command Lab (pintu Room 1, Rust on-demand)`);
    if (!this._startLounge(this._seq)) {
      this._entering = false;
      this._loungeTarget = ROOM2;
      return;
    }
  }

  _enterRoom2() {
    if (this._destroyed || this._room === ROOM2 || this._entering ||
        this._doorTimer)
      return;
    if (!this._stage || this._stage.backend !== 'hero') {
      log(`${TAG}: Room 2 tidak tersedia (HeroStage tidak aktif)`);
      return;
    }
    this._entering = true;
    this._loungeTarget = ROOM2;
    this._doorOverlay?._setHover(false);
    this._doorOverlay?.hideAll?.();
    this._stage.setDoorHover(0);
    this._stage.setDoorFocus(0);
    log(`${TAG}: mulai masuk Room 2 (spawn Chrome on-demand)`);
    if (!this._startLounge(this._seq)) {
      this._entering = false;
      this._resetDoorFocus(0);
      return;
    }
    const t0 = GLib.get_monotonic_time();
    this._doorTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 33, () => {
      if (this._destroyed || !this._stage || !this._entering) {
        this._doorTimer = 0;
        return GLib.SOURCE_REMOVE;
      }
      const k = Math.min(1, (GLib.get_monotonic_time() - t0) / 1000 / DOOR_ZOOM_MS);
      const e = k * k * (3 - 2 * k);
      this._doorFocus = e;
      this._stage.setDoorFocus(e);
      if (k < 1)
        return GLib.SOURCE_CONTINUE;
      this._doorTimer = 0;
      // Chrome mungkin sudah map selama animasi; bila belum, map handler
      // akan memanggil _finishEnterRoom2().
      if (this._lounge?.win && this._lounge.mapped)
        this._finishEnterRoom2();
      return GLib.SOURCE_REMOVE;
    });
  }

  _finishEnterRoom2() {
    const l = this._lounge;
    if (this._destroyed || !this._entering || !l?.win || !l.mapped)
      return;
    this._entering = false;
    this._room = l.room || ROOM2;
    this._applyStaticBg();
    this._syncLoungeState(true);
    this._stopPoll();
    this._stage?.animate?.(false);
    this._plate?.animate?.(false);
    this._stage?.setDoorFocus?.(1);
    this._doorFocus = 1;
    this._doorOverlay?.hideAll?.();
    this._labOverlay?.hideAll?.();
    this._showChrome();
    log(`${TAG}: masuk ${this._room === ROOM3 ? 'Room 3 Command Lab' : 'Room 2'}`);
  }

  _switchLoungeRoom(target) {
    if (this._destroyed)
      return;
    log(`${TAG}: switch lounge target=${target}`);
    if (this._doorTimer) {
      try { GLib.source_remove(this._doorTimer); } catch (e) {}
      this._doorTimer = 0;
    }
    this._hideChromeWindow();
    this._stopLounge();
    this._entering = false;
    this._room = ROOM1;
    this._loungeTarget = target;
    if (target === ROOM3)
      this._enterRoom3();
    else
      this._enterRoom2();
  }

  _exitRoom2() {
    if (this._destroyed ||
        (this._room !== ROOM2 && this._room !== ROOM3 && !this._entering))
      return;
    if (this._doorTimer) {
      try { GLib.source_remove(this._doorTimer); } catch (e) {}
      this._doorTimer = 0;
    }
    this._entering = false;
    this._room = ROOM1;
    this._applyStaticBg();
    this._syncLoungeState(true);
    // Sembunyikan actor dulu supaya crossfade HeroStage terlihat, lalu tutup
    // proses Chrome + host supaya tidak ada jendela tersisa di workspace mana pun.
    this._hideChromeWindow();
    this._stopLounge();
    this._loungeTarget = ROOM2;
    log(`${TAG}: kembali ke Room 1 (lounge ditutup)`);
    this._paused = false;
    this._plate?.animate?.(this._animate());
    this._stage?.animate?.(this._animate());
    this._stage?.setIdle?.(false);
    this._applyPause();
    if (!this._paused) {
      this._stage?.play?.();
      this._startPoll();
    }
    this._updateDoorOverlay();
    this._resetDoorFocus(550);
  }

  // ---- Bridge lifecycle (nyala/mati mengikuti fitur vitrine) ----
  _startBridge() {
    if (this._bridge || this._destroyed)
      return;
    if (!GLib.file_test(BRIDGE_SCRIPT, GLib.FileTest.EXISTS)) {
      log(`${TAG}: ${BRIDGE_SCRIPT} tidak ada — bridge dilewati`);
      return;
    }
    try {
      const launcher = new Gio.SubprocessLauncher({flags: Gio.SubprocessFlags.NONE});
      this._bridge = launcher.spawnv([
        'python3', BRIDGE_SCRIPT, '--port', String(BRIDGE_PORT)]);
      log(`${TAG}: bridge mulai di port ${BRIDGE_PORT}`);
    } catch (e) {
      log(`${TAG}: bridge gagal mulai — ${e.message}`);
      this._bridge = null;
    }
  }

  _stopBridge() {
    if (!this._bridge)
      return;
    try {
      this._bridge.force_exit();
    } catch (e) {}
    this._bridge = null;
  }

  // ---- WebGL Lounge host (Chrome kiosk Wayland di layer desktop) ----
  _loungeActive() {
    return this._str('renderer-mode', 'hero-static') === LOUNGE_RENDERER;
  }

  _startLounge(seq) {
    this._stopLounge();
    if (!GLib.file_test(LOUNGE_HOST_SCRIPT, GLib.FileTest.EXISTS)) {
      log(`${TAG}: ${LOUNGE_HOST_SCRIPT} tidak ada`);
      return false;
    }
    if (!GLib.file_test(GLib.build_filenamev([LOUNGE_APP_DIR, 'dist', 'bundle.js']),
      GLib.FileTest.EXISTS)) {
      log(`${TAG}: lounge-app belum di-build (dist/bundle.js tidak ada)`);
      return false;
    }
    const port = Math.max(1024, this._num('lounge-port', LOUNGE_PORT_DEFAULT));
    const l = {port, seq, room: this._loungeTarget || ROOM2};
    this._lounge = l;
    this._loungeExitReq = 0;

    try {
      const launcher = new Gio.SubprocessLauncher({flags: Gio.SubprocessFlags.NONE});
      l.server = launcher.spawnv([
        'python3', LOUNGE_HOST_SCRIPT,
        '--port', String(port),
        '--lounge-dir', LOUNGE_APP_DIR,
        '--state-file', LOUNGE_STATE_FILE,
      ]);
    } catch (e) {
      log(`${TAG}: gagal mulai lounge host — ${e.message}`);
      this._stopLounge();
      return false;
    }

    this._setupLoungeEvents();
    this._syncLoungeState(true);
    this._waitLoungePort(port, 0);
    // Jaring pengaman: bila Chrome gagal map (mis. GPU/EGL error), batal
    // masuk Room 2 dan bersihkan semua proses.
    l.enterTimeout = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 12, () => {
      l.enterTimeout = 0;
      if (this._lounge === l && this._entering) {
        log(`${TAG}: Chrome Room 2 gagal map dalam 12 dtk — batal`);
        this._entering = false;
        this._hideChromeWindow();
        this._stopLounge();
        this._resetDoorFocus(400);
      }
      return GLib.SOURCE_REMOVE;
    });
    log(`${TAG}: lounge host + Chrome mulai on-demand di http://127.0.0.1:${port}/`);
    return true;
  }

  // Halaman Room 2 menulis event room lewat POST /room di lounge_host;
  // monitor direktori memberi reaksi instan untuk kembali ke Room 1.
  _setupLoungeEvents() {
    this._teardownLoungeEvents();
    try {
      const dir = GLib.path_get_dirname(LOUNGE_EVENT_FILE);
      GLib.mkdir_with_parents(dir, 0o755);
      const mon = Gio.File.new_for_path(dir)
        .monitor_directory(Gio.FileMonitorFlags.NONE, null);
      this._eventMon = mon;
      this._eventMonId = mon.connect('changed', (_m, file) => {
        try {
          if (file && file.get_basename() === GLib.path_get_basename(LOUNGE_EVENT_FILE))
            this._readLoungeEvent();
        } catch (e) {}
      });
      // Abaikan event room lama dari sesi sebelumnya; hanya event baru
      // setelah monitor terpasang yang boleh memicu keluar Room 2.
      try {
        if (GLib.file_test(LOUNGE_EVENT_FILE, GLib.FileTest.EXISTS)) {
          const [, bytes] = GLib.file_get_contents(LOUNGE_EVENT_FILE);
          const ev = JSON.parse(new TextDecoder().decode(bytes));
          const seq = Number(ev?.seq) || 0;
          if (seq > (this._loungeEventSeq || 0))
            this._loungeEventSeq = seq;
        }
      } catch (e) {}
    } catch (e) {
      log(`${TAG}: monitor event lounge gagal — ${e.message}`);
    }
  }

  _teardownLoungeEvents() {
    if (this._eventMon && this._eventMonId) {
      try { this._eventMon.disconnect(this._eventMonId); } catch (e) {}
    }
    this._eventMon = null;
    this._eventMonId = 0;
  }

  _readLoungeEvent() {
    try {
      if (!GLib.file_test(LOUNGE_EVENT_FILE, GLib.FileTest.EXISTS))
        return;
      const [, bytes] = GLib.file_get_contents(LOUNGE_EVENT_FILE);
      const ev = JSON.parse(new TextDecoder().decode(bytes));
      const seq = Number(ev?.seq) || 0;
      if (seq <= (this._loungeEventSeq || 0))
        return;
      this._loungeEventSeq = seq;
      if (ev.room === ROOM1 && (this._room === ROOM2 || this._room === ROOM3 || this._entering))
        this._exitRoom2();
      else if (ev.room === ROOM2 && this._room === ROOM3)
        this._switchLoungeRoom(ROOM2);
      else if (ev.room === ROOM3 && this._room === ROOM2)
        this._switchLoungeRoom(ROOM3);
    } catch (e) {}
  }

  _waitLoungePort(port, tries) {
    if (!this._lounge || this._destroyed)
      return;
    let open = false;
    try {
      const client = new Gio.SocketClient();
      const conn = client.connect_to_host(`127.0.0.1:${port}`, 0, null);
      conn.close(null);
      open = true;
    } catch (e) {
      open = false;
    }
    if (open) {
      this._spawnLoungeBrowser(port);
      return;
    }
    if (tries >= 40) {
      log(`${TAG}: lounge host tidak menjawab di port ${port}`);
      this._stopLounge();
      return;
    }
    GLib.timeout_add(GLib.PRIORITY_DEFAULT, 150, () => {
      this._waitLoungePort(port, tries + 1);
      return GLib.SOURCE_REMOVE;
    });
  }

  _spawnLoungeBrowser(port) {
    const l = this._lounge;
    if (!l || this._destroyed)
      return;
    let backend = 'chrome';
    try { backend = this._settings.get_string('lounge-backend') || 'chrome'; } catch (e) {}
    const wantLab = l.room === ROOM3;
    if (wantLab)
      backend = 'rust';
    const launcher = new Gio.SubprocessLauncher({flags: Gio.SubprocessFlags.NONE});
    let argv = null;
    if (backend === 'rust') {
      const home = GLib.get_home_dir();
      const installed = GLib.build_filenamev([home, '.local', 'share', 'noir-lounge', 'bin', 'noir-lounge-rs']);
      const repoBin = GLib.build_filenamev([LOUNGE_REPO_VITRINE, 'lounge-rs', 'target', 'release', 'noir-lounge-rs']);
      const bin = GLib.file_test(installed, GLib.FileTest.IS_EXECUTABLE) ? installed : repoBin;
      if (GLib.file_test(bin, GLib.FileTest.IS_EXECUTABLE)) {
        const framesDir = GLib.build_filenamev([home, '.local', 'share', 'noir-vitrine', 'frames']);
        const stateFile = GLib.build_filenamev([home, '.local', 'share', 'noir-vitrine', 'lounge-host-state.json']);
        const pluginDir = GLib.build_filenamev([home, '.local', 'share', 'noir-lounge', 'sysroot', 'usr', 'lib', 'x86_64-linux-gnu', 'gstreamer-1.0']);
        if (GLib.file_test(pluginDir, GLib.FileTest.IS_DIR))
          launcher.setenv('GST_PLUGIN_PATH', pluginDir, true);
        argv = [bin, '--frames', framesDir, '--state', stateFile, '--port', String(port),
          '--room', wantLab ? 'lab' : 'lounge'];
      } else {
        log(`${TAG}: biner Rust tidak ada (${bin})${wantLab ? ' — Room 3 dibatalkan' : ' — pakai Chrome'}`);
        if (wantLab) {
          this._entering = false;
          this._loungeTarget = ROOM2;
          this._stopLounge();
          return;
        }
      }
    }
    if (!argv) {
      launcher.setenv('__EGL_VENDOR_LIBRARY_FILENAMES',
        '/usr/share/glvnd/egl_vendor.d/50_mesa.json', true);
      GLib.mkdir_with_parents(LOUNGE_CHROME_PROFILE, 0o755);
      argv = [
        '/opt/google/chrome/chrome',
        '--kiosk',
        `--app=http://127.0.0.1:${port}/`,
        '--ozone-platform=wayland',
        `--render-node-override=${LOUNGE_IGPU_NODE}`,
        '--enable-features=VaapiVideoDecodeLinuxGL',
        '--autoplay-policy=no-user-gesture-required',
        `--user-data-dir=${LOUNGE_CHROME_PROFILE}`,
        '--no-first-run',
        '--no-default-browser-check',
      ];
    }
    try {
      try {
        this._wc = Meta.WaylandClient.new(global.context, launcher);
      } catch (e) {
        this._wc = Meta.WaylandClient.new(launcher);
      }
    } catch (e) {
      log(`${TAG}: Meta.WaylandClient gagal — ${e.message}`);
      this._stopLounge();
      return;
    }
    try {
      l.wc = this._wc;
      l.chrome = this._wc.spawnv(global.display, argv);
      log(`${TAG}: spawn Room 2 backend=${argv[0].includes('noir-lounge-rs') ? 'rust' : 'chrome'}`);
    } catch (e) {
      log(`${TAG}: gagal spawn lounge (${backend}) — ${e.message}`);
      this._stopLounge();
      return;
    }
    l.mapId = global.window_manager.connect_after('map', (_wm, actor) => {
      if (this._lounge !== l || this._destroyed || !this._wc)
        return;
      const win = actor.get_meta_window();
      if (!win || !this._wc.owns_window(win))
        return;
      if (l.win && l.win !== win)
        return;
      if (l.mapId) {
        try { global.window_manager.disconnect(l.mapId); } catch (e) {}
        l.mapId = 0;
      }
      if (!l.win) {
        l.win = win;
        try {
          l.actor = win.get_compositor_private();
        } catch (e) {
          l.actor = actor;
        }
        try {
          this._wc.make_desktop(win);
          this._wc.hide_from_window_list(win);
          // Jendela lounge boleh saja sudah fullscreen saat map (Chrome --kiosk
          // atau permintaan klien); make_desktop hanya mengganti tipe, status
          // fullscreen tetap membuat monitor dianggap in-fullscreen sehingga top
          // bar dan Ubuntu Dock disembunyikan. Paksa lepas, lalu ulangi lagi
          // setiap kali status fullscreen muncul belakangan.
          this._settleLoungeWindow(win);
        } catch (e) {
          log(`${TAG}: pasang Chrome desktop gagal — ${e.message}`);
        }
        try {
          l.raisedId = win.connect('raised', () => {
            try {
              if (this._winCompositorActor(win))
                win.lower();
            } catch (e) {}
          });
          l.fullscreenId = win.connect('notify::fullscreen', () => {
            if (this._lounge !== l || this._destroyed || !l.win)
              return;
            if (!this._winCompositorActor(l.win))
              return;
            if (!l.win.is_fullscreen())
              return;
            log(`${TAG}: jendela lounge fullscreen — lepas ke desktop lagi`);
            this._settleLoungeWindow(l.win);
          });
        } catch (e) {}
      }
      l.mapped = true;
      if (this._entering) {
        // Tetap tersembunyi selama push-in 0.8 dtk; tampil saat crossfade selesai.
        this._hideChromeWindow();
        if (!this._doorTimer)
          this._finishEnterRoom2();
      } else if (this._room === ROOM2 && this._entering === false) {
        this._showChrome();
      } else {
        // Map tak terduga di Room 1 (mis. setelah batal): tutup bersih.
        this._hideChromeWindow();
        this._stopLounge();
        return;
      }
      this._syncLoungeState(true);
      log(`${TAG}: lounge window terpasang on-demand (desktop layer, room=${this._room})`);
    });
  }

  _descendantPids(rootPid) {
    const children = new Map();
    try {
      const dir = Gio.File.new_for_path('/proc');
      const en = dir.enumerate_children('standard::name,standard::type',
        Gio.FileQueryInfoFlags.NONE, null);
      let info;
      while ((info = en.next_file(null))) {
        if (info.get_file_type() !== Gio.FileType.DIRECTORY)
          continue;
        const pid = parseInt(info.get_name(), 10);
        if (!pid)
          continue;
        try {
          const [, bytes] = GLib.file_get_contents(`/proc/${pid}/stat`);
          const txt = new TextDecoder().decode(bytes);
          const close = txt.lastIndexOf(')');
          if (close < 0)
            continue;
          const fields = txt.slice(close + 2).split(' ');
          const ppid = parseInt(fields[1], 10);
          if (!children.has(ppid))
            children.set(ppid, []);
          children.get(ppid).push(pid);
        } catch (e) {}
      }
      en.close(null);
    } catch (e) {}
    const out = [];
    const walk = (pid) => {
      const kids = children.get(pid) || [];
      for (const k of kids)
        walk(k);
      out.push(pid);
    };
    walk(rootPid);
    return out;
  }

  // Actor kompositor hanya hidup selama MetaWindow belum unmanaging. Jangan
  // pernah memakai actor yang di-cache setelah window mulai ditutup: objek
  // MetaWindowActorWayland yang sudah disposed membuat akses properti error.
  _winCompositorActor(win) {
    if (!win)
      return null;
    try {
      if (typeof win.get_compositor_private !== 'function')
        return null;
      return win.get_compositor_private() || null;
    } catch (e) {
      return null;
    }
  }

  _chromeActor() {
    const l = this._lounge;
    if (!l?.win)
      return null;
    const actor = this._winCompositorActor(l.win);
    l.actor = actor;
    return actor;
  }

  _workspaceSwitchBusy() {
    try {
      if (Main.wm?._workspaceAnimation?._switchData)
        return true;
      if (Main.wm?._switchInProgress)
        return true;
    } catch (e) {}
    return false;
  }

  _hideChromeWindow() {
    const l = this._lounge;
    if (!l?.win)
      return;
    if (this._workspaceSwitchBusy())
      return;
    const actor = this._chromeActor();
    if (!actor)
      return;
    try {
      actor.hide();
      actor.set_opacity(0);
    } catch (e) {}
  }

  // Jaga jendela lounge tetap di layer desktop, tidak pernah fullscreen.
  // Fullscreen pada jendela ini membuat monitor dianggap in-fullscreen dan
  // Ubuntu Dock (serta rail) sembunyi walau Room 2 sedang tampil.
  _settleLoungeWindow(win) {
    if (!win || !this._winCompositorActor(win))
      return;
    try {
      if (win.is_fullscreen())
        win.unmake_fullscreen();
      const mon = Main.layoutManager.primaryMonitor;
      if (mon)
        win.move_resize_frame(false, mon.x, mon.y, mon.width, mon.height);
      win.stick();
      win.lower();
    } catch (e) {}
  }

  _showChrome() {
    const l = this._lounge;
    if (!l?.win)
      return;
    // Jangan sentuh jendela yang sudah unmanaging (actor sudah dibuang).
    const actor = this._chromeActor();
    if (!actor)
      return;
    try {
      this._settleLoungeWindow(l.win);
      actor.set_opacity(255);
      actor.show();
    } catch (e) {}
  }

  _fallbackFromLounge() {
    if (this._destroyed)
      return;
    this._loungeFallback = true;
    this._room = ROOM1;
    this._entering = false;
    this._stopLounge();
    this._applyStaticBg();
    this._seq++;
    this._load();
  }

  // Tutup pohon proses Chrome: TERM dulu (bersih), lalu KILL setelah 400 ms
  // bila masih ada sisa. Tidak ada proses/jendela yang ditinggalkan.
  _killChromeTree(l) {
    if (!l)
      return;
    const sub = l.chrome;
    l.chrome = null;
    let pid = 0;
    try {
      pid = parseInt(sub?.get_identifier?.() || sub?.identifier || '0', 10);
    } catch (e) {}
    const pids = pid ? this._descendantPids(pid) : [];
    for (const p of pids) {
      try {
        GLib.spawn_command_line_sync(`/bin/kill -TERM ${p}`);
      } catch (e) {}
    }
    if (sub && !pid) {
      try { sub.force_exit(); } catch (e) {}
      return;
    }
    if (!pid)
      return;
    GLib.timeout_add(GLib.PRIORITY_DEFAULT, 400, () => {
      for (const p of pids) {
        try {
          if (GLib.file_test(`/proc/${p}`, GLib.FileTest.EXISTS))
            GLib.spawn_command_line_sync(`/bin/kill -KILL ${p}`);
        } catch (e) {}
      }
      try { sub?.force_exit(); } catch (e) {}
      return GLib.SOURCE_REMOVE;
    });
  }

  _scheduleLoungeFlush() {
    if (this._loungeFlushId)
      return;
    this._loungeFlushId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 100, () => {
      this._loungeFlushId = 0;
      this._flushLoungeCleanup();
      return GLib.SOURCE_REMOVE;
    });
  }

  // Teardown berat (sembunyikan actor, unstick, matikan pohon proses Chrome)
  // ditunda selama animasi pindah workspace masih berjalan supaya Meta tidak
  // melihat window lounge unmanaging di tengah transisi.
  _flushLoungeCleanup() {
    if (!this._loungePending.length)
      return;
    if (this._workspaceSwitchBusy()) {
      this._scheduleLoungeFlush();
      return;
    }
    const pending = this._loungePending;
    this._loungePending = [];
    for (const l of pending) {
      if (!l)
        continue;
      const actor = this._winCompositorActor(l.win);
      if (actor) {
        try {
          actor.hide();
          actor.set_opacity(0);
        } catch (e) {}
      }
      // Jangan panggil method window yang sudah unmanaging.
      if (l.win && this._winCompositorActor(l.win)) {
        try { l.win.unstick(); } catch (e) {}
      }
      l.win = null;
      l.actor = null;
      l.wc = null;
      this._killChromeTree(l);
    }
  }

  _queueLoungeCleanup(l) {
    if (!l)
      return;
    this._loungePending.push(l);
    if (this._workspaceSwitchBusy()) {
      log(`${TAG}: teardown lounge ditunda — transisi workspace berjalan`);
      this._scheduleLoungeFlush();
      return;
    }
    this._flushLoungeCleanup();
  }

  _stopLounge() {
    const l = this._lounge;
    this._lounge = null;
    this._teardownLoungeEvents();
    if (!l)
      return;
    if (l.enterTimeout) {
      try { GLib.source_remove(l.enterTimeout); } catch (e) {}
      l.enterTimeout = 0;
    }
    if (l.mapId) {
      try {
        global.window_manager.disconnect(l.mapId);
      } catch (e) {}
      l.mapId = 0;
    }
    if (l.win && l.raisedId) {
      try {
        l.win.disconnect(l.raisedId);
      } catch (e) {}
      l.raisedId = 0;
    }
    if (l.win && l.fullscreenId) {
      try {
        l.win.disconnect(l.fullscreenId);
      } catch (e) {}
      l.fullscreenId = 0;
    }
    this._queueLoungeCleanup(l);
    try {
      l.server?.force_exit();
    } catch (e) {}
    this._wc = null;
  }

  _loungePayload() {
    const locked = !!Main.screenShield?.locked;
    const anim = this._animate();
    const pauseMax = this._flag('pause-on-maximized', true);
    const occluded = this._isOccluded() || this._fullscreenNow();
    const paused = locked || !anim || (pauseMax && occluded);
    return {
      room: (this._entering || this._room === ROOM2 || this._room === ROOM3)
        ? ((this._lounge?.room || this._loungeTarget) === ROOM3 ? ROOM3 : ROOM2)
        : ROOM1,
      paused,
      showRoom1Lyrics: this._flag('show-room1-lyrics', true),
      timePhase: this._str('time-phase', 'auto'),
      solar: this._solarData || null,
      weather: {
        cloudCover: this._weatherCloud ?? 0,
        rainIntensity: this._weatherRain ?? 0.0,
      },
      exitRequest: this._loungeExitReq || 0,
    };
  }

  _syncLoungeState(force = false) {
    if (!this._lounge)
      return;
    const payload = this._loungePayload();
    const json = JSON.stringify(payload);
    if (!force && json === this._lounge.lastStateJson)
      return;
    this._lounge.lastStateJson = json;
    try {
      GLib.file_set_contents(LOUNGE_STATE_FILE, json);
    } catch (e) {
      log(`${TAG}: tulis state lounge gagal — ${e.message}`);
    }
  }

  _applyKey(key) {
    if (key === 'enabled') {
      if (this._settings.get_boolean('enabled')) {
        if (!this._stage)
          this._load();
        this._startBridge();
      } else {
        this._seq++;
        this._unload();
        this._stopBridge();
      }
      return;
    }
    if (!this._settings.get_boolean('enabled'))
      return;
    if (key === 'renderer-mode' || key === 'lounge-port') {
      this._loungeFallback = false;
      this._seq++;
      this._unload();
      this._load();
    } else if (key === 'show-room1-lyrics') {
      this._syncLoungeState(true);
    } else if (REBUILD_KEYS.includes(key)) {
      this._seq++;
      this._unload();
      this._load();
    } else if (PLACE_KEYS.includes(key))
      this._place();
    else if (PLATE_KEYS.includes(key))
      this._applyPlate();
    else if (RATE_KEYS.includes(key))
      this._stage?.setIdleFps?.(this._num('fps-idle', FPS_IDLE_DEFAULT));
    else if (PAUSE_KEYS.includes(key))
      this._applyPause();
    else if (BUSY_KEYS.includes(key))
      this._watchBusy();                     // flag off -> berhenti tanya + lepas busy
    else if (LOAD_KEYS.includes(key))
      this._stage?.setLoadGain?.(this._num(key, FLOW_GAIN_DEFAULT));
    else if (STATIC_KEYS.includes(key))
      this._applyStaticBg();                   // mati -> cukup berhenti menulis ulang
    else if (TIME_KEYS.includes(key)) {
      this._stage?.setTimePhase?.(this._str('time-phase', 'auto'));
      this._applyStaticBg();
    }
    else if (DPR_KEYS.includes(key))
      this._place();
  }

  _str(key, dflt) {
    try {
      return this._settings.list_keys().includes(key)
        ? this._settings.get_string(key) : dflt;
    } catch (e) {
      return dflt;
    }
  }

  _dbl(key, dflt) {
    try {
      return this._settings.list_keys().includes(key)
        ? this._settings.get_double(key) : dflt;
    } catch (e) {
      return dflt;
    }
  }

  // Kunci baru belum tentu terdaftar di schema yang sedang dipegang proses
  // shell: gschema extension dibaca ulang hanya saat objek Extension dibuat,
  // jadi semua pembacaan dicek lewat list_keys dan jatuh ke default.
  _flag(key, dflt) {
    try {
      return this._settings.list_keys().includes(key)
        ? this._settings.get_boolean(key) : dflt;
    } catch (e) {
      return dflt;
    }
  }

  _num(key, dflt) {
    try {
      return this._settings.list_keys().includes(key)
        ? this._settings.get_int(key) : dflt;
    } catch (e) {
      return dflt;
    }
  }

  _ensurePlate() {
    // Hero menutupi layar penuh di tempat yang sama, jadi plat di bawahnya
    // hanya membakar satu buffer offscreen ekstra yang tidak pernah kelihatan.
    if (this._settings.get_string('preset') === HERO_PRESET)
      return;
    if (this._plate || !this._flag('plate', true))
      return;
    const mon = Main.layoutManager.primaryMonitor;
    if (!mon)
      return;
    try {
      this._plate = new PlateStage({
        width: mon.width,
        height: mon.height,
        fps: this._num('plate-fps', PLATE_FPS_DEFAULT),
        build: this._buildTag,
        t0: this._t0,
      });
      log(`${TAG}: plat ${mon.width}x${mon.height} fps=${this._num('plate-fps', PLATE_FPS_DEFAULT)}`);
    } catch (e) {
      this._plate = null;
      log(`${TAG}: gagal pasang plat — ${e.message}`);
    }
  }

  _dropPlate() {
    const p = this._plate;
    this._plate = null;
    if (!p)
      return;
    try {
      p.widget.get_parent()?.remove_child(p.widget);
    } catch (e) {
      // actor sudah ikut dibuang shell
    }
    p.destroy();
    log(`${TAG}: plat dilepas`);
  }

  _applyPlate() {
    if (!this._flag('plate', true)) {
      this._dropPlate();
      return;
    }
    if (this._plate) {
      this._plate.setFps(this._num('plate-fps', PLATE_FPS_DEFAULT));
      return;
    }
    this._ensurePlate();
    if (!this._plate)
      return;
    const group = Main.layoutManager._backgroundGroup;
    if (!group)
      return;
    try {
      this._insertPlate(group);
      this._place();
    } catch (e) {
      log(`${TAG}: pasang plat gagal — ${e.message}`);
      this._dropPlate();
    }
  }

  // Modul extension shell berbeda letaknya antar versi (46: ui/
  // extensionSystem.js, 47+: ui/extension/system.js), dan keduanya hanya bisa
  // dipastikan dari dalam proses. Kegagalan apa pun jatuh ke path standar.
  async _islandDir() {
    if (this._islandPath)
      return this._islandPath;
    for (const res of ['ui/extensionSystem.js', 'ui/extension/system.js']) {
      try {
        const sys = await import(`resource:///org/gnome/shell/${res}`);
        const ext = sys.lookupExtension?.(ISLAND_UUID) ??
          sys.ExtensionSystem?.lookupExtension?.(ISLAND_UUID);
        if (ext?.path) {
          this._islandPath = ext.path;
          return this._islandPath;
        }
      } catch (e) {
        log(`${TAG}: ${res} tidak ada (${e.message})`);
      }
    }
    this._islandPath = GLib.build_filenamev([GLib.get_home_dir(), '.local',
      'share', 'gnome-shell', 'extensions', ISLAND_UUID]);
    return this._islandPath;
  }

  _fxUri(dir, ...parts) {
    return GLib.filename_to_uri(
      GLib.build_filenamev([dir, 'src', 'fx', ...parts]), null);
  }

  _importSafe(uri) {
    try {
      return import(uri);
    } catch (e) {
      return Promise.resolve({error: `import ${uri} -> ${e.message}`});
    }
  }

  _load() {
    const name = this._settings.get_string('preset');
    const seq = ++this._seq;
    // Plat dibuat sebelum mesin mobil supaya _attach bisa menyusun z-order
    // wallpaper -> plat -> mobil tanpa perlu memindah actor setelahnya.
    this._ensurePlate();

    if (name === HERO_PRESET) {
      // Hybrid Cycles 2.5D: Room 1 selalu HeroStage. Chrome Room 2 TIDAK
      // dijalankan di Room 1; ia di-spawn on-demand saat pintu baja diklik.
      this._room = ROOM1;
      this._entering = false;
      try {
        const mon = Main.layoutManager.primaryMonitor;
        const stage = new HeroStage({
          width: mon?.width ?? global.screen_width,
          height: mon?.height ?? global.screen_height,
          fps: this._settings.get_int('fps'),
          idleFps: this._num('fps-idle', FPS_IDLE_DEFAULT),
          build: this._buildTag,
          loadGain: this._num('flow-load-gain', FLOW_GAIN_DEFAULT),
          timePhase: this._str('time-phase', 'auto'),
        });
        this._stage = stage;
        this._applyWeather();
        this._attach(name, stage);
      } catch (e) {
        if (seq !== this._seq || this._destroyed)
          return;
        log(`${TAG}: gagal pasang hero — ${e.message}`);
        this._unload();
      }
      return;
    }

    if (name in ATLAS_PRESETS) {
      try {
        const stage = new AtlasStage({
          width: this._settings.get_int('width'),
          height: this._settings.get_int('height'),
          fps: this._settings.get_int('fps'),
          build: this._buildTag,
          atlasPath: ATLAS_PRESETS[name],
        });
        this._stage = stage;
        this._applyWeather();
        this._attach(name, stage);
      } catch (e) {
        if (seq !== this._seq || this._destroyed)
          return;
        log(`${TAG}: gagal pasang atlas (${name}) — ${e.message}`);
        this._unload();
      }
      return;
    }

    this._islandDir()
      .then(dir => Promise.all([this._importSafe(this._fxUri(dir, 'Stage.js')),
        this._importSafe(this._fxUri(dir, 'presets', `${name}.js`))]))
      .then(([stageMod, presetMod]) => {
        if (seq !== this._seq || this._destroyed)
          return;
        if (stageMod.error || presetMod.error)
          throw new Error(presetMod.error ?? stageMod.error);
        if (typeof stageMod.Stage !== 'function')
          throw new Error('Stage.js tidak menjual Stage');

        const preset = presetMod[name];
        if (!preset)
          throw new Error(`${name}.js tidak mengekspor "${name}"`);
        if (!preset.declarations || !preset.body)
          throw new Error(`preset ${name} tanpa declarations/body`);

        const stage = new stageMod.Stage({
          id: `vitrine-${name}`,
          width: this._settings.get_int('width'),
          height: this._settings.get_int('height'),
          preset,
          fps: this._settings.get_int('fps'),
        });
        if (!stage.ready)
          throw new Error(`Stage.ready=false (backend=${stage.backend})`);
        this._stage = stage;
        this._applyWeather();
        this._attach(name, stage);
      })
      .catch(e => {
        if (seq !== this._seq || this._destroyed)
          return;
        log(`${TAG}: gagal pasang mesin — ${e.message}`);
        this._unload();
      });
  }

  _attach(name, stage) {
    const group = Main.layoutManager._backgroundGroup;
    if (!group) {
      log(`${TAG}: tidak ada _backgroundGroup, objek dibatalkan`);
      this._unload();
      return;
    }
    try {
      if (this._plate?.widget && !this._plate.widget.get_parent())
        this._insertPlate(group);
      // Jam desktop hanya untuk preset objek-di-atas-plat. Preset tunnel sudah
      // menutupi layar penuh dan angkanya jatuh tepat di atas komposisi,
      // sementara panel sudah menampilkan jam yang sama.
      if (!stage.fullscreen) {
        if (!this._clock)
          this._clock = new DigitalClock();
        if (!this._clock.widget.get_parent())
          group.insert_child_at_index(this._clock.widget, 2);
      }
      if (!this._pitBoard)
        this._pitBoard = new SpotifyPitBoard(this._buildTag);
      if (!this._pitBoard.widget.get_parent())
        group.add_child(this._pitBoard.widget);

      // Stage layar-penuh adalah alasnya sendiri, bukan objek di atas alas:
      // ia mengambil index 1, tepat di atas Meta_BackgroundActor.
      if (stage.fullscreen)
        group.insert_child_at_index(stage.widget, 1);
      else
        group.add_child(stage.widget);
      if (name === HERO_PRESET)
        this._ensureDoorOverlay();
      else
        this._destroyDoorOverlay();
      this._restack();
      this._place();
      if (this._busy && this._mediaMeta) {
        this._pitBoard.update(true, this._mediaMeta);
        this._stage?.setMusic?.(true);
      }
      stage.play();
      this._applyWeather();
      this._applyAlbum();
      this._settle();
      // Reload saat ada jendela fullscreen sedang jalan: stage baru harus
      // ikut status jeda, bukan mulai menggambar lagi.
      this._applyPause();
      if (GLib.file_test('/tmp/noir_shot', GLib.FileTest.EXISTS)) {
      GLib.timeout_add(GLib.PRIORITY_DEFAULT, 5000, () => {
        let wins = [];
        try {
          wins = global.get_window_actors().filter(w => w.visible);
          for (const w of wins) w.hide();
        } catch (e) {}
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, 700, () => {
          try {
            const file = Gio.File.new_for_path('/tmp/proof_a.png');
            const stream = file.replace(null, false, Gio.FileCreateFlags.NONE, null);
            new Shell.Screenshot().screenshot(false, stream, () => {
              try { stream.close(null); } catch (e) {}
            });
          } catch (e) {}
          GLib.timeout_add(GLib.PRIORITY_DEFAULT, 900, () => {
            for (const w of wins) {
              try { w.show(); } catch (e) {}
            }
            return GLib.SOURCE_REMOVE;
          });
          return GLib.SOURCE_REMOVE;
        });
        return GLib.SOURCE_REMOVE;
      });
      GLib.timeout_add(GLib.PRIORITY_DEFAULT, 10000, () => {
        let wins = [];
        try {
          wins = global.get_window_actors().filter(w => w.visible);
          for (const w of wins) w.hide();
        } catch (e) {}
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, 700, () => {
          try {
            const file = Gio.File.new_for_path('/tmp/proof_b.png');
            const stream = file.replace(null, false, Gio.FileCreateFlags.NONE, null);
            new Shell.Screenshot().screenshot(false, stream, () => {
              try { stream.close(null); } catch (e) {}
            });
          } catch (e) {}
          GLib.timeout_add(GLib.PRIORITY_DEFAULT, 900, () => {
            for (const w of wins) {
              try { w.show(); } catch (e) {}
            }
            return GLib.SOURCE_REMOVE;
          });
          return GLib.SOURCE_REMOVE;
        });
        return GLib.SOURCE_REMOVE;
      });
      }
    } catch (e) {
      log(`${TAG}: pasang actor gagal — ${e.message}`);
      this._unload();
      return;
    }
    const kids = group.get_children();
    log(`${TAG}: terpasang preset=${name} backend=${stage.backend} ` +
      `idx=${kids.indexOf(stage.widget)}/${kids.length - 1} ` +
      `plat=${this._plate ? kids.indexOf(this._plate.widget) : 'off'} ` +
      `pos=${stage.widget.x},${stage.widget.y} ` +
      `alloc=${stage.widget.width}x${stage.widget.height} ` +
      `anak=${kids.map(k => k.constructor?.name ?? '?').join(',')}`);
  }

  // Index 1 = persis di atas Meta_BackgroundActor (0). Bukan di atas semua:
  // jam, ikon desktop, dan komponen lain sengaja tetap di atas plat supaya yang
  // berganti hanya alasnya, bukan tumpukannya.
  _insertPlate(group) {
    group.insert_child_at_index(this._plate.widget, 1);
    this._plate.play();
    this._plate.animate(this._animate());
  }

  // Urutan yang dijaga: semua actor wallpaper shell, lalu plat, hero, jam.
  // Dipanggil ulang setiap actor masuk grup, jadi rebuild wallpaper tidak bisa
  // lagi menutupi komposisi kita.
  _restack() {
    const group = this._bgGroup;
    if (!group)
      return;
    const mine = [this._plate?.widget, this._stage?.widget,
      ...(this._doorOverlay?.widgets || []),
      this._clock?.widget, this._pitBoard?.widget]
      .filter(w => w && w.get_parent() === group);
    if (!mine.length)
      return;
    const kids = group.get_children();
    const sebelum = kids.map(k => k.constructor?.name ?? '?').join(',');
    let ref = null;
    for (const k of kids)
      if (k.constructor?.name === 'Meta_BackgroundActor')
        ref = k;
    for (const w of mine) {
      group.set_child_above_sibling(w, ref);
      ref = w;
    }
    const sesudah = group.get_children().map(k => k.constructor?.name ?? '?').join(',');
    if (sesudah !== sebelum)
      log(`${TAG}: tumpukan diulang — ${sesudah}`);
  }

  // Pojok dihitung dari monitor utama; 'c' menempatkan objek di tengah dan
  // margin-x/margin-y jadi geseran dari titik tengah layar.
  _place() {
    const stage = this._stage;
    const mon = Main.layoutManager.primaryMonitor;
    if (!stage?.widget || !mon)
      return;
    // Plat selalu selebar monitor penuh; ukurannya tidak ikut kunci 'width'.
    if (this._plate && (this._plate._w !== mon.width ||
        this._plate._h !== mon.height))
      this._plate.setSize(mon.width, mon.height);
    this._clock?.place(mon);
    this._pitBoard?.place(mon, stage.fullscreen);
    if (stage.fullscreen) {
      const dprCap = Math.max(1.0, Math.min(2.0, this._dbl('dpr-cap', 1.5)));
      const sf = St.ThemeContext.get_for_stage(global.stage)?.scale_factor || 1.0;
      const ratio = sf > dprCap ? (dprCap / sf) : 1.0;
      const rw = Math.max(1, Math.round(mon.width * ratio));
      const rh = Math.max(1, Math.round(mon.height * ratio));
      stage.setSize(rw, rh);
      stage.widget.x = mon.x;
      stage.widget.y = mon.y;
      const m = new Graphene.Matrix();
      m.init_from_float([1 / ratio, 0, 0, 0, 0, 1 / ratio, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
      stage.widget.set_transform(m);
      this._updateDoorOverlay();
      return;
    }
    const s = this._settings;
    const anchor = s.get_string('anchor');
    const w = s.get_int('width');
    const h = s.get_int('height');
    const mx = s.get_int('margin-x');
    const my = s.get_int('margin-y');
    stage.setSize?.(w, h);
    let x = mon.x + mx;
    let y = mon.y + my;
    if (anchor === 'c') {
      x = mon.x + Math.round((mon.width - w) / 2) + mx;
      y = mon.y + Math.round((mon.height - h) / 2) + my;
    } else {
      if (anchor.endsWith('r'))
        x = mon.x + mon.width - w - mx;
      if (anchor.startsWith('b'))
        y = mon.y + mon.height - h - my;
    }
    // set_size wajib: ukuran di konstruktor kalah oleh alokasi kosong dan
    // objeknya menyempit jadi garis.
    stage.widget.set_size(w, h);
    this._baseX = x;
    this._baseY = y;
    this._applyOffset();
    log(`${TAG}: letak anchor=${anchor} pos=${x},${y} ukuran=${w}x${h} ` +
      `monitor=${mon.width}x${mon.height}@${mon.x},${mon.y}`);
    this._updateDoorOverlay();
  }

  // Parallax hanya menggeser actor (transform), tidak menyentuh tekstur: teksur
  // sel tetap satu pose, jadi biaya geser cuma repaint geometry, bukan shader
  // baru.
  _applyOffset() {
    const stage = this._stage;
    // Stage layar-penuh tidak pernah digeser dengan posisi: yang bergerak
    // hanya uv di dalam shader (setParallax), kalau actornya ikut bergeser
    // yang kelihatan adalah tepi kosong monitor.
    if (!stage?.widget || stage.fullscreen)
      return;
    stage.widget.set_position(Math.round(this._baseX + this._dx),
      Math.round(this._baseY + this._dy));
  }

  _unload() {
    const stage = this._stage;
    this._stage = null;
    this._stopPoll();
    this._destroyDoorOverlay();
    this._room = ROOM1;
    this._entering = false;
    this._stopLounge();
    this._applyStaticBg();
    this._dx = 0;
    this._dy = 0;
    this._wasInside = false;
    // Stage lama sudah dibuang, jadi status jedanya tidak berlaku lagi:
    // _attach() akan menurunkannya ulang dari sebab yang masih ada.
    this._paused = false;
    // Penanya media dibiarkan hidup (ia sendiri diam saat tidak ada stage),
    // supaya rebuild tidak perlu memasang ulang source-nya.
    this._busy = false;
    this._busyQuery = false;
    this._dropPlate();
    if (this._clock) {
      this._clock.destroy();
      this._clock = null;
    }
    if (this._pitBoard) {
      this._pitBoard.destroy();
      this._pitBoard = null;
    }
    if (!stage)
      return;
    try {
      stage.widget.get_parent()?.remove_child(stage.widget);
    } catch (e) {
      // actor sudah ikut dibuang shell
    }
    stage.destroy();
    log(`${TAG}: objek dilepas`);
  }

  _solarCachePath() {
    return GLib.build_filenamev([GLib.get_home_dir(),
      '.local', 'share', 'noir-vitrine', 'solar-cache.json']);
  }

  _loadSolarCache() {
    const p = this._solarCachePath();
    if (!GLib.file_test(p, GLib.FileTest.EXISTS))
      return;
    try {
      const [, bytes] = GLib.file_get_contents(p);
      const cached = JSON.parse(new TextDecoder().decode(bytes));
      if (Number.isFinite(cached?.lat) && Number.isFinite(cached?.lon)) {
        this._geoLocation = {lat: cached.lat, lon: cached.lon, city: cached.city || 'cached'};
        this._geoUpdatedAt = Number(cached.geoUpdatedAt) || 0;
      }
      if (Number.isFinite(cached?.sunriseHr) && Number.isFinite(cached?.sunsetHr)) {
        this._solarData = {
          sunriseHr: cached.sunriseHr,
          sunsetHr: cached.sunsetHr,
          utcOffsetSec: Number.isFinite(cached.utcOffsetSec) ? cached.utcOffsetSec : null,
        };
      }
      if (Number.isFinite(cached?.cloudCover))
        this._weatherCloud = cached.cloudCover;
      if (Number.isFinite(cached?.rainIntensity))
        this._weatherRain = cached.rainIntensity;
    } catch (e) {
      log(`${TAG}: baca solar-cache gagal — ${e.message}`);
    }
  }

  _saveSolarCache() {
    try {
      const payload = {
        lat: this._geoLocation?.lat ?? null,
        lon: this._geoLocation?.lon ?? null,
        city: this._geoLocation?.city ?? null,
        geoUpdatedAt: this._geoUpdatedAt || 0,
        sunriseHr: this._solarData?.sunriseHr ?? null,
        sunsetHr: this._solarData?.sunsetHr ?? null,
        utcOffsetSec: this._solarData?.utcOffsetSec ?? null,
        cloudCover: this._weatherCloud ?? 0,
        rainIntensity: this._weatherRain ?? 0.0,
        updatedAt: Date.now(),
      };
      const path = this._solarCachePath();
      const dir = GLib.path_get_dirname(path);
      GLib.mkdir_with_parents(dir, 0o755);
      GLib.file_set_contents(path, JSON.stringify(payload, null, 2));
    } catch (e) {
      log(`${TAG}: tulis solar-cache gagal — ${e.message}`);
    }
  }

  _initWeather() {
    this._weatherRain = 0.0;
    this._weatherCloud = 0;
    this._solarData = null;
    this._geoLocation = null;
    this._geoUpdatedAt = 0;
    this._weatherTimer = 0;
    this._weatherCancel = new Gio.Cancellable();
    this._soupSession = new Soup.Session({timeout: 15});
    this._loadSolarCache();
    this._applyWeather();
    this._pollWeather();
    this._weatherTimer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 1800, () => {
      if (this._destroyed)
        return GLib.SOURCE_REMOVE;
      this._pollWeather();
      return GLib.SOURCE_CONTINUE;
    });
  }

  _checkRainOverride() {
    const overrideFile = GLib.build_filenamev([GLib.get_home_dir(),
      '.local', 'share', 'noir-vitrine', 'RAIN_OVERRIDE']);
    if (GLib.file_test(overrideFile, GLib.FileTest.EXISTS)) {
      try {
        const [, bytes] = GLib.file_get_contents(overrideFile);
        const val = parseFloat(new TextDecoder().decode(bytes).trim());
        if (!isNaN(val))
          return Math.max(0.0, Math.min(1.0, val));
      } catch (e) {}
    }
    return null;
  }

  _checkLocationOverride() {
    const locFile = GLib.build_filenamev([GLib.get_home_dir(),
      '.local', 'share', 'noir-vitrine', 'LOCATION_OVERRIDE']);
    if (GLib.file_test(locFile, GLib.FileTest.EXISTS)) {
      try {
        const [, bytes] = GLib.file_get_contents(locFile);
        const coords = parseLocationCoords(new TextDecoder().decode(bytes));
        if (coords)
          return {...coords, city: 'override'};
      } catch (e) {}
    }
    return null;
  }

  _pollWeather() {
    if (this._destroyed || !this._soupSession)
      return;
    const overrideRain = this._checkRainOverride();
    if (overrideRain !== null) {
      this._weatherRain = overrideRain;
      this._applyWeather();
      log(`${TAG}: cuaca override aktif — uRain=${this._weatherRain}`);
    }

    const locOverride = this._checkLocationOverride();
    if (locOverride) {
      this._geoLocation = locOverride;
      this._fetchOpenMeteo(locOverride.lat, locOverride.lon, locOverride.city);
      return;
    }

    const geoStale = !this._geoLocation || (Date.now() - this._geoUpdatedAt) >= 12 * 3600 * 1000;
    if (geoStale) {
      this._fetchGeoThenWeather();
    } else {
      this._fetchOpenMeteo(this._geoLocation.lat, this._geoLocation.lon, this._geoLocation.city);
    }
  }

  _fetchGeoThenWeather() {
    const geoUrl = 'https://ipwho.is/?fields=success,city,latitude,longitude,timezone';
    const msg = Soup.Message.new('GET', geoUrl);
    this._soupSession.send_and_read_async(msg, GLib.PRIORITY_DEFAULT, this._weatherCancel, (s, res) => {
      if (this._destroyed)
        return;
      try {
        const bytes = s.send_and_read_finish(res);
        const data = JSON.parse(new TextDecoder().decode(bytes.get_data()));
        if (data?.success && Number.isFinite(data.latitude) && Number.isFinite(data.longitude)) {
          this._geoLocation = {
            lat: data.latitude,
            lon: data.longitude,
            city: data.city || data.timezone?.id || 'ipwho.is',
          };
          this._geoUpdatedAt = Date.now();
          log(`${TAG}: geolokasi IP -> ${this._geoLocation.city} (${this._geoLocation.lat.toFixed(3)}, ${this._geoLocation.lon.toFixed(3)})`);
        }
      } catch (e) {
        if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
          log(`${TAG}: geolokasi ipwho.is gagal — ${e.message}`);
      }
      if (!this._destroyed && this._geoLocation)
        this._fetchOpenMeteo(this._geoLocation.lat, this._geoLocation.lon, this._geoLocation.city);
    });
  }

  _fetchOpenMeteo(lat, lon, cityLabel = '') {
    if (this._destroyed || !this._soupSession)
      return;
    const url = `https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}` +
      '&current=precipitation,rain,weather_code,cloud_cover,is_day&daily=sunrise,sunset&timezone=auto&forecast_days=1';
    try {
      const msg = Soup.Message.new('GET', url);
      this._soupSession.send_and_read_async(msg, GLib.PRIORITY_DEFAULT, this._weatherCancel, (s, res) => {
        if (this._destroyed)
          return;
        try {
          const bytes = s.send_and_read_finish(res);
          const data = JSON.parse(new TextDecoder().decode(bytes.get_data()));
          const cur = data?.current;
          const sr = parseIsoLocalHour(data?.daily?.sunrise?.[0]);
          const ss = parseIsoLocalHour(data?.daily?.sunset?.[0]);
          const tzOff = Number.isFinite(data?.utc_offset_seconds) ? data.utc_offset_seconds : null;
          if (sr !== null && ss !== null) {
            this._solarData = {sunriseHr: sr, sunsetHr: ss, utcOffsetSec: tzOff};
          }
          if (cur) {
            const overrideNow = this._checkRainOverride();
            const intensity = overrideNow !== null ? overrideNow : computeWeatherIntensity(cur);
            this._weatherRain = intensity;
            this._weatherCloud = Number.isFinite(cur.cloud_cover) ? cur.cloud_cover : 0;
            this._applyWeather();
            this._saveSolarCache();
            log(`${TAG}: solar/cuaca [${cityLabel || `${lat},${lon}`}] sunrise=${sr?.toFixed(2)}h sunset=${ss?.toFixed(2)}h cloud=${this._weatherCloud}% code=${cur.weather_code ?? 0} -> uRain=${intensity}`);
          }
        } catch (e) {
          if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
            log(`${TAG}: cuaca gagal baca response — ${e.message}`);
        }
      });
    } catch (e) {
      log(`${TAG}: cuaca gagal kirim request — ${e.message}`);
    }
  }

  _applyWeather() {
    this._syncLoungeState();
    this._applyStaticBg();
    if (this._stage?.setSolarWeatherContext) {
      this._stage.setSolarWeatherContext(
        this._solarData,
        {cloudCover: this._weatherCloud ?? 0, rainIntensity: this._weatherRain ?? 0.0}
      );
    }
    if (this._stage?.setRain)
      this._stage.setRain(this._weatherRain);
    if (this._plate?.setRain)
      this._plate.setRain(this._weatherRain);
  }

  _destroyWeather() {
    if (this._weatherTimer)
      GLib.source_remove(this._weatherTimer);
    this._weatherTimer = 0;
    this._weatherCancel?.cancel();
    this._weatherCancel = null;
    this._soupSession?.abort();
    this._soupSession = null;
  }

  /** Sampul lagu -> hue dominan. Chromium memberi file:// (berkas sementara),
   *  Spotify desktop memberi https. Gagal baca bukan error yang perlu dilaporkan
   *  ke layar: lampu kembali ke warna aslinya. */
  _loadAlbumColor(url) {
    if (!url)
      return;
    if (url === this._artUrl) {
      if (this._artRgb)
        this._rampAlbum(ART_MIX);
      return;
    }
    this._artUrl = url;

    const pakai = (rgb) => {
      if (this._destroyed || url !== this._artUrl)
        return;
      this._artRgb = rgb;
      if (!rgb) {
        this._rampAlbum(0);
        return;
      }
      this._applyAlbum();
      this._rampAlbum(ART_MIX);
      log(`${TAG}: warna album ${rgb.map(v => Math.round(v * 255)).join(',')} — lampu tunnel ikut`);
    };

    if (this._artCache.has(url)) {
      pakai(this._artCache.get(url));
      return;
    }

    const simpan = (rgb) => {
      if (this._artCache.size >= ART_CACHE_MAX)
        this._artCache.delete(this._artCache.keys().next().value);
      this._artCache.set(url, rgb);
    };

    const dariPixbuf = (pb) => {
      const rgb = albumTint(pb);
      simpan(rgb);
      pakai(rgb);
    };

    if (url.startsWith('file://')) {
      // new_from_file membaca disk; jalankan di idle supaya callback D-Bus
      // (yang juga melayani Position) tidak ikut tertahan.
      GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
        try {
          dariPixbuf(GdkPixbuf.Pixbuf.new_from_file(
            Gio.File.new_for_uri(url).get_path()));
        } catch (e) {
          log(`${TAG}: warna album gagal baca berkas — ${e.message}`);
          simpan(null);
          pakai(null);
        }
        return GLib.SOURCE_REMOVE;
      });
      return;
    }

    if (!/^https?:/i.test(url)) {
      pakai(null);
      return;
    }

    try {
      if (!this._artSession) {
        this._artSession = new Soup.Session();
        this._artSession.timeout = 12;
        this._artSession.user_agent = 'noir-vitrine/1.0';
      }
      const msg = Soup.Message.new('GET', url);
      this._artSession.send_and_read_async(msg, GLib.PRIORITY_DEFAULT, null,
        (sesi, res) => {
          try {
            const bytes = sesi.send_and_read_finish(res);
            const stream = Gio.MemoryInputStream.new_from_bytes(bytes);
            dariPixbuf(GdkPixbuf.Pixbuf.new_from_stream(stream, null));
          } catch (e) {
            log(`${TAG}: warna album gagal unduh — ${e.message}`);
            simpan(null);
            pakai(null);
          }
        });
    } catch (e) {
      log(`${TAG}: warna album gagal kirim — ${e.message}`);
      pakai(null);
    }
  }

  _applyAlbum() {
    const rgb = this._artRgb;
    if (!rgb)
      return;
    this._stage?.setAlbum?.(rgb, this._artMix);
    this._plate?.setAlbum?.(rgb, this._artMix);
  }

  /** Ramp dipakai saat lagu mulai/berhenti dan saat warna baru datang. Tanpa
   *  ramp, lampu berkedip ke hue lain tepat di pergantian lagu. */
  _rampAlbum(target) {
    target = Math.max(0, Math.min(ART_MIX_MAX, target || 0));
    this._artTarget = target;
    if (this._artTimer)
      return;
    const from = this._artMix;
    const t0 = GLib.get_monotonic_time();
    this._artTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 40, () => {
      if (this._destroyed) {
        this._artTimer = 0;
        return GLib.SOURCE_REMOVE;
      }
      const k = Math.min(1,
        (GLib.get_monotonic_time() - t0) / 1000 / ART_RAMP_MS);
      const e = k * k * (3 - 2 * k);
      this._artMix = from + (this._artTarget - from) * e;
      this._applyAlbum();
      if (k >= 1) {
        this._artTimer = 0;
        return GLib.SOURCE_REMOVE;
      }
      return GLib.SOURCE_CONTINUE;
    });
  }

  _destroyAlbum() {
    if (this._artTimer)
      GLib.source_remove(this._artTimer);
    this._artTimer = 0;
    try {
      this._artSession?.abort();
    } catch (e) {}
    this._artSession = null;
    this._artCache?.clear();
  }

  disable() {
    if (this._bgSettings)
      this._applyStaticBg(true);
    if (this._bgPhaseTimer) {
      try { GLib.source_remove(this._bgPhaseTimer); } catch (e) {}
      this._bgPhaseTimer = 0;
    }
    this._destroyed = true;
    if (this._capturedId) {
      try { global.stage.disconnect(this._capturedId); } catch (e) {}
      this._capturedId = 0;
    }
    if (this._overviewId) {
      try { Main.overview.disconnect(this._overviewId); } catch (e) {}
      this._overviewId = 0;
    }
    this._stopBridge();
    this._stopLounge();
    this._destroyDoorOverlay();
    if (this._loungeKeybound) {
      try {
        Main.wm.removeKeybinding('exit-lounge-binding');
      } catch (e) {}
      this._loungeKeybound = false;
    }
    this._destroyWeather();
    this._destroyAlbum();
    this._seq++;
    this._unwatchBusy();
    this._busy = false;
    for (const id of this._signals) {
      try {
        this._settings?.disconnect(id);
      } catch (e) {
        // settings sudah dibuang shell lebih dulu
      }
      try {
        Main.layoutManager.disconnect(id);
      } catch (e) {
        // idem
      }
      try {
        this._motion?.disconnect(id);
      } catch (e) {
        // idem
      }
      try {
        this._bgSettings?.disconnect(id);
      } catch (e) {
        // idem
      }
      try {
        Main.screenShield?.disconnect(id);
      } catch (e) {
        // idem
      }
      try {
        this._bgGroup?.disconnect(id);
      } catch (e) {
        // idem
      }
      try {
        global.display?.disconnect(id);
      } catch (e) {
        // idem
      }
    }
    this._signals = [];
    this._bgGroup = null;
    this._unload();
    this._motion = null;
    // picture-uri sengaja tidak dikembalikan saat disable: still ini tetap
    // wallpaper yang benar untuk komposisi hero, dan XML lama masih di
    // ~/.local/share/backgrounds untuk dipindah manual.
    this._bgSettings = null;
    this._settings = null;
    log(`${TAG}: disable`);
  }
}
