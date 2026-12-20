#!/usr/bin/env python3
"""Render Room 2 — Driver's Private Audiophile Lounge (Hybrid Cycles 2.5D).

Room 2 is built in the same Cycles scene as Garage 44 (scene/material/camera
helpers are imported live from render_hero.py), placed in front of the open
Garage 44 atrium so the left-center floor-to-ceiling acoustic glass partition
looks straight at SF-26 #44 on the turntable, the Strict-Locked stone-bronze
Scuderia Ferrari shield (#7D6D5B / #11100F) and the yellow driver helmet.

Checkpoint preview (default) renders ONE phase (afternoon) at 1958x1102 and
writes:
  ~/.local/share/noir-vitrine/frames/lounge-preview.png
  ~/.local/share/noir-vitrine/frames/lounge-preview-debug.png
  ~/.local/share/noir-vitrine/frames/lounge-meta.json
  ~/.local/share/noir-vitrine/frames/lounge-depth.png
  ~/.local/share/noir-vitrine/frames/tv-glass-reflection.png
  ~/.local/share/noir-vitrine/frames/vinyl-disc.png
  ~/.local/share/noir-vitrine/frames/tube-glow-mask.png
  ~/.local/share/noir-vitrine/frames/lounge-fg-mask.png  (foreground occlusion mask)

Optional .glb prop overrides (drop a file, no script surgery):
  VITRINE_GLB_SOFA=/path/sofa.glb        (anchor: bottom-center, faces +X)
  VITRINE_GLB_HEADPHONES=/path/hp.glb    (anchor: stand base bottom-center)
  VITRINE_GLB_COFFEE_TABLE=/path/ct.glb  (anchor: floor bottom-center)
  VITRINE_GLB_SIDE_TABLE=/path/st.glb
  VITRINE_GLB_TURNTABLE=/path/tt.glb
  VITRINE_GLB_TUBE_AMP=/path/amp.glb
  VITRINE_GLB_SPEAKERS=/path/spk.glb     (single tower, mirrored left/right)
  VITRINE_GLB_CREDENZA=/path/cred.glb
  VITRINE_GLB_TV=/path/tv.glb
  VITRINE_GLB_RUG=/path/rug.glb

Usage:
  blender --background --python vitrine/tools/render_lounge.py
  VITRINE_LOUNGE_PHASE=afternoon VITRINE_LOUNGE_SAMPLES=64 \
      blender --background --python vitrine/tools/render_lounge.py
"""
import json
import math
import os
import shutil
import subprocess
import sys

try:
    import bpy
    from mathutils import Matrix, Vector
    from bpy_extras.object_utils import world_to_camera_view
    HAS_BPY = True
except ImportError:  # system python3: post-processing mode
    HAS_BPY = False

HERE = os.path.dirname(os.path.abspath(__file__))
FRAMES_DIR = os.environ.get(
    'VITRINE_FRAMES_DIR',
    os.path.expanduser('~/.local/share/noir-vitrine/frames'),
)
OUT_DIR = os.environ.get('VITRINE_LOUNGE_DIR', FRAMES_DIR)
PHASE_REQ = os.environ.get('VITRINE_LOUNGE_PHASE', 'afternoon').lower()
ALL_PHASES = ('morning', 'afternoon', 'golden', 'night')
PHASES = list(ALL_PHASES) if PHASE_REQ == 'all' else [PHASE_REQ]
PHASE = PHASE_REQ if PHASE_REQ != 'all' else 'afternoon'
PRIMARY_PHASE = 'afternoon' if 'afternoon' in PHASES else PHASES[0]
W = int(os.environ.get('VITRINE_W', '1958'))
H = int(os.environ.get('VITRINE_H', '1102'))
SSAA = int(os.environ.get('VITRINE_LOUNGE_SSAA', '1'))
SAMPLES = int(os.environ.get('VITRINE_LOUNGE_SAMPLES', '72'))

OUT = os.path.join(OUT_DIR, 'lounge-preview.png')
DEBUG_OUT = os.path.join(OUT_DIR, 'lounge-preview-debug.png')


def phase_out_path(phase):
    return os.path.join(OUT_DIR, f'lounge-{phase}.png')


def hero_ref_path(phase):
    return os.path.join(FRAMES_DIR, f'hero-{phase}.png')
META_OUT = os.path.join(OUT_DIR, 'lounge-meta.json')
DEPTH_OUT = os.path.join(OUT_DIR, 'lounge-depth.png')
MASK_TV = os.path.join(OUT_DIR, 'tv-glass-reflection.png')
MASK_VINYL = os.path.join(OUT_DIR, 'vinyl-disc.png')
MASK_TUBE = os.path.join(OUT_DIR, 'tube-glow-mask.png')
MASK_FG = os.path.join(OUT_DIR, 'lounge-fg-mask.png')
FG_RAW = '/tmp/noir_lounge_fg_raw.png'
SHIELD_CHECK_OUT = os.path.join(OUT_DIR, 'lounge-shield-color-check.json')
HERO_AFTERNOON = os.path.join(FRAMES_DIR, 'hero-afternoon.png')
POST_DATA = os.path.join('/tmp', 'noir_lounge_post_data.json')

GLB_OVERRIDES = {
    'sofa': os.environ.get('VITRINE_GLB_SOFA', ''),
    'headphones': os.environ.get('VITRINE_GLB_HEADPHONES', ''),
    'coffee_table': os.environ.get('VITRINE_GLB_COFFEE_TABLE', ''),
    'side_table': os.environ.get('VITRINE_GLB_SIDE_TABLE', ''),
    'turntable': os.environ.get('VITRINE_GLB_TURNTABLE', ''),
    'tube_amp': os.environ.get('VITRINE_GLB_TUBE_AMP', ''),
    'speakers': os.environ.get('VITRINE_GLB_SPEAKERS', ''),
    'credenza': os.environ.get('VITRINE_GLB_CREDENZA', ''),
    'tv': os.environ.get('VITRINE_GLB_TV', ''),
    'rug': os.environ.get('VITRINE_GLB_RUG', ''),
}

# Room 2 footprint (world meters; Garage 44 car front ends near y=-2.56,
# so the acoustic glass partition sits at y=-2.90, 0.34 m in front of it).
ROOM_H = 3.15  # Opsi 5: wide splayed lounge, geometry in lounge_scene_arch.py

# Diagonal 3/4 elevated camera, behind-left of the left sofa, 20.5 mm wide lens
# (wide enough for the whole GARAGE 44 door on the left and the right walnut
# tower speaker + right fluted panel on the right).
LOUNGE_CAM = [-1.15, -9.85, 1.80]
LOUNGE_TGT = [0.64, -4.45, 1.08]
LOUNGE_LENS = 20.5
CAR_YAW_DEG = 22.0  # slight turntable rotation of SF-26 #44 for a 3/4 view

OVERSCAN_X = (W - 1920) / 2.0
OVERSCAN_Y = (H - 1080) / 2.0


# =============================================================================
# POST-PROCESSING (runs under /usr/bin/python3, not inside Blender)
# =============================================================================
def _poly_mask(size, poly, draw_img=False, fill=255):
    from PIL import Image, ImageDraw
    m = Image.new('L', size, 0)
    ImageDraw.Draw(m).polygon([tuple(p) for p in poly], fill=fill)
    return m


def _hex_rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def _shield_region_stats(img, poly):
    import numpy as np
    from PIL import Image
    arr = np.asarray(img.convert('RGB'), dtype=np.float32)
    mask = np.asarray(_poly_mask(img.size, poly), dtype=bool)
    px = arr[mask]
    if not len(px):
        return None
    lum = 0.2126 * px[:, 0] + 0.7152 * px[:, 1] + 0.0722 * px[:, 2]
    plate = px[(lum > 28.0)]
    if len(plate) < 30:
        plate = px
    mean = plate.mean(0)
    r, g, b = [float(v) for v in mean]
    hue = math.degrees(math.atan2(math.sqrt(3.0) * (g - b), 2.0 * r - g - b))
    return {
        'pixels': int(len(plate)),
        'mean_rgb': [round(r, 2), round(g, 2), round(b, 2)],
        'r_over_g': round(r / max(g, 1e-6), 4),
        'b_over_g': round(b / max(g, 1e-6), 4),
        'hue_deg': round(hue, 2),
        'chroma_sat': round((max(r, g, b) - min(r, g, b)) / max(r, g, b, 1e-6), 4),
    }


def run_post(data_path):
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    with open(data_path, encoding='utf-8') as fh:
        data = json.load(fh)

    size = tuple(data['resolution'])
    preview = Image.open(data['preview']).convert('RGB')

    # --- Debug overlay: colored wireframe quads + labels --------------------
    colors = {
        'tv_screen': (0, 220, 255),
        'credenza_lyrics': (255, 220, 0),
        'coffee_table_ui': (80, 255, 120),
        'vinyl_platter': (255, 90, 200),
        'tube_amp': (255, 140, 40),
        'exit_door': (255, 60, 60),
    }
    dbg = preview.copy()
    dr = ImageDraw.Draw(dbg)
    try:
        font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 20)
    except Exception:
        font = ImageFont.load_default()
    for name, quad in data['debug_quads'].items():
        col = colors.get(name, (255, 255, 255))
        pts = [tuple(p) for p in quad]
        dr.line(pts + [pts[0]], fill=col, width=3)
        for p in pts:
            dr.ellipse([p[0] - 4, p[1] - 4, p[0] + 4, p[1] + 4], fill=col)
        cx = sum(p[0] for p in pts) / 4.0
        cy = sum(p[1] for p in pts) / 4.0
        label = name
        bbox = dr.textbbox((0, 0), label, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx, ty = cx - tw / 2.0, cy - th / 2.0
        dr.rectangle([tx - 6, ty - 4, tx + tw + 6, ty + th + 6], fill=(0, 0, 0))
        dr.text((tx, ty), label, fill=col, font=font)
    for name, poly in data['debug_masks'].items():
        col = colors.get(name, (200, 200, 200))
        pts = [tuple(p) for p in poly]
        dr.line(pts + [pts[0]], fill=col, width=2)
    dbg.save(data['debug_out'])
    print(f'[post] TULIS {data["debug_out"]}')

    # --- Masks (masked areas white, 2x supersampled, soft edge) -------------
    SS = 2
    big_size = (size[0] * SS, size[1] * SS)

    def scaled(poly):
        return [(p[0] * SS, p[1] * SS) for p in poly]

    tv = _poly_mask(big_size, scaled(data['masks']['tv_glass_reflection']))
    tv = tv.filter(ImageFilter.GaussianBlur(2.0 * SS))
    tv.resize(size, Image.Resampling.LANCZOS).save(data['mask_tv'])
    print(f'[post] TULIS {data["mask_tv"]}')

    vin = _poly_mask(big_size, scaled(data['masks']['vinyl_disc']))
    vin = vin.filter(ImageFilter.GaussianBlur(1.2 * SS))
    vin.resize(size, Image.Resampling.LANCZOS).save(data['mask_vinyl'])
    print(f'[post] TULIS {data["mask_vinyl"]}')

    tube = Image.new('L', big_size, 0)
    td = ImageDraw.Draw(tube)
    for g in data['masks']['tube_glow']:
        cx, cy, rr = g['cx'] * SS, g['cy'] * SS, g['r'] * SS
        td.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=255)
    tube = tube.filter(ImageFilter.GaussianBlur(10.0 * SS))
    tube.resize(size, Image.Resampling.LANCZOS).save(data['mask_tube'])
    print(f'[post] TULIS {data["mask_tube"]}')

    # --- Strict Lock shield color check through the glass partition ---------
    result = {'ok': False, 'phases': {}, 'notes': []}
    phase_entries = data.get('phases') or [{
        'phase': data.get('phase', 'afternoon'), 'preview': data.get('preview'),
        'hero_ref': data.get('hero_afternoon'),
    }]
    os.makedirs(os.path.dirname(data['shield_check_out']), exist_ok=True)
    all_ok = True
    for entry in phase_entries:
        phase = entry.get('phase', 'afternoon')
        prev_path = entry.get('preview')
        hero_path = entry.get('hero_ref')
        phase_res = {'ok': False, 'notes': []}
        try:
            if not prev_path or not os.path.exists(prev_path):
                raise FileNotFoundError(f'preview missing: {prev_path}')
            if not hero_path or not os.path.exists(hero_path):
                raise FileNotFoundError(f'hero reference missing: {hero_path}')
            lounge_img = Image.open(prev_path).convert('RGB')
            hero_img = Image.open(hero_path).convert('RGB')
            s_hero = _shield_region_stats(hero_img, data['shield_hero_poly_px'])
            s_lounge = _shield_region_stats(lounge_img, data['shield_lounge_poly_px'])
            if s_hero and s_lounge:
                dh = abs(s_lounge['hue_deg'] - s_hero['hue_deg'])
                d_rg = abs(s_lounge['r_over_g'] - s_hero['r_over_g'])
                d_bg = abs(s_lounge['b_over_g'] - s_hero['b_over_g'])
                phase_res = {
                    'ok': bool(dh <= 14.0 and d_rg <= 0.14 and d_bg <= 0.14),
                    'hero_ref': os.path.basename(hero_path),
                    'hero_region': s_hero,
                    'lounge_through_glass': s_lounge,
                    'delta': {'hue_deg': round(dh, 2),
                              'r_over_g': round(d_rg, 4),
                              'b_over_g': round(d_bg, 4)},
                    'tolerance': {'hue_deg': 14.0, 'r_over_g': 0.14, 'b_over_g': 0.14},
                }
            else:
                phase_res['notes'].append('shield region too small / not visible')
        except Exception as exc:
            phase_res['notes'].append(f'shield check error: {exc}')
        result['phases'][phase] = phase_res
        if not phase_res.get('ok'):
            all_ok = False
    result['ok'] = bool(all_ok and result['phases'])
    result['notes'] = [
        'Shield material is the unmodified ferrari_bronze_shield from render_hero.py.',
        'Glass partition is untinted low-iron acoustic glass (transmission=1.0, IOR 1.45).',
        'Each phase is compared against its own hero-{phase}.png reference.',
    ]
    # Legacy top-level fields mirror the afternoon/primary reference for tooling.
    legacy = result['phases'].get('afternoon') or next(iter(result['phases'].values()), {})
    if legacy.get('hero_region'):
        result['hero_afternoon'] = legacy.get('hero_region')
        result['lounge_through_glass'] = legacy.get('lounge_through_glass')
        result['delta'] = legacy.get('delta')
        result['tolerance'] = legacy.get('tolerance')
    with open(data['shield_check_out'], 'w', encoding='utf-8') as fh:
        json.dump(result, fh, indent=2)
    print('[post] SHIELD CHECK:', json.dumps(result))
    print(f'[post] TULIS {data["shield_check_out"]}')

    # --- Foreground occlusion mask: alpha pass -> grayscale (white = foreground)
    try:
        fg_raw = Image.open(data['fg_raw']).convert('RGBA')
        if fg_raw.size != size:
            fg_raw = fg_raw.resize(size, Image.Resampling.LANCZOS)
        alpha = fg_raw.getchannel('A')
        alpha.save(data['mask_fg'])
        print(f'[post] TULIS {data["mask_fg"]}')
        # debug: thin red contour of the foreground mask on lounge-preview-debug
        edge = alpha.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 36 else 0)
        dbg_fg = Image.open(data['debug_out']).convert('RGB')
        red = Image.new('RGB', size, (255, 40, 40))
        dbg_fg.paste(red, (0, 0), edge.point(lambda v: 150 if v else 0))
        dbg_fg.save(data['debug_out'])
    except Exception as exc:
        print(f'[post] WARNING: fg mask gagal: {exc}')
    return 0 if result.get('ok') else 1


if not HAS_BPY:
    if len(sys.argv) >= 3 and sys.argv[1] == '--post':
        sys.exit(run_post(sys.argv[2]))
    sys.exit('Jalankan lewat: blender --background --python render_lounge.py')


# =============================================================================
# BLENDER SCENE
# =============================================================================
def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    os.environ.setdefault('VITRINE_FRAMES_DIR', FRAMES_DIR)

    # 1. Build Garage 44 exactly as Room 1 (render_hero.py, dry run = no render)
    os.environ['VITRINE_DRY_RUN'] = '1'
    hero_path = os.path.join(HERE, 'render_hero.py')
    ns = {'__file__': hero_path, '__name__': '__main__'}
    try:
        with open(hero_path, 'r', encoding='utf-8') as fh:
            exec(compile(fh.read(), hero_path, 'exec'), ns)
    except SystemExit:
        pass

    tanah = ns['tanah']
    sc = bpy.context.scene
    link = ns['link']
    configure_phase = ns['configure_phase']
    add_area = ns['add_area']
    add_spot = ns['add_spot']
    SHIELD_X = ns['SHIELD_X']
    SHIELD_Z = ns['SHIELD_Z']
    SHIELD_W = ns['SHIELD_W']
    WALL_Y = ns['WALL_Y']
    hero_cam = ns['cam']

    def Z(z):
        return tanah + z

    # Clear the hero camera from active scene (keep object for shield check).
    link(bpy.data.objects.new('lounge_root', None))

    # Slight turntable rotation of SF-26 #44 -> diagonal 3/4 view (nose to the
    # right-front). Shield, walldecor and Room 1 stay untouched.
    try:
        car_lo, car_hi = ns['lo'], ns['hi']
        ccx = (car_lo[0] + car_hi[0]) / 2.0
        ccy = (car_lo[1] + car_hi[1]) / 2.0
        rotm = (Matrix.Translation((ccx, ccy, 0.0))
                @ Matrix.Rotation(math.radians(CAR_YAW_DEG), 4, 'Z')
                @ Matrix.Translation((-ccx, -ccy, 0.0)))
        seen_roots = set()
        for o in ns['meshes']:
            r = o
            while r.parent is not None:
                r = r.parent
            if r.name in seen_roots:
                continue
            seen_roots.add(r.name)
            r.matrix_world = rotm @ r.matrix_world
        bpy.context.view_layer.update()
        print(f'[lounge] rotasi turntable mobil {CAR_YAW_DEG} deg, roots={sorted(seen_roots)}')
    except Exception as exc:
        print(f'[lounge] rotasi mobil gagal: {exc}')

    def import_override(key, loc, rot_z=0.0, scale=1.0):
        path = GLB_OVERRIDES.get(key) or ''
        if not path or not os.path.exists(path):
            return False
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=path)
        new = [o for o in bpy.data.objects if o not in before]
        if not new:
            return True
        root = bpy.data.objects.new(f'override_{key}_root', None)
        link(root)
        root.location = (loc[0], loc[1], loc[2])
        root.rotation_euler = (0.0, 0.0, rot_z)
        root.scale = (scale, scale, scale)
        for o in new:
            if o.parent is None:
                o.parent = root
        print(f'[lounge] GLB override aktif: {key} <- {path}')
        return True

    # ------------------------------------------------------------------ mats
    def principled(name, color, rough=0.5, metallic=0.0, transmission=0.0,
                   ior=1.45, emission=None, emission_strength=0.0, coat=0.0,
                   coat_rough=0.03, sheen=0.0, specular=0.5, anisotropic=0.0):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        bsdf = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        bsdf.inputs['Base Color'].default_value = (*color, 1.0)
        bsdf.inputs['Roughness'].default_value = rough
        bsdf.inputs['Metallic'].default_value = metallic
        bsdf.inputs['IOR'].default_value = ior
        if 'Transmission Weight' in bsdf.inputs:
            bsdf.inputs['Transmission Weight'].default_value = transmission
        if 'Coat Weight' in bsdf.inputs:
            bsdf.inputs['Coat Weight'].default_value = coat
            bsdf.inputs['Coat Roughness'].default_value = coat_rough
        if 'Sheen Weight' in bsdf.inputs:
            bsdf.inputs['Sheen Weight'].default_value = sheen
        if 'Anisotropic' in bsdf.inputs:
            bsdf.inputs['Anisotropic'].default_value = anisotropic
        if 'Specular IOR Level' in bsdf.inputs:
            bsdf.inputs['Specular IOR Level'].default_value = specular
        if emission is not None:
            bsdf.inputs['Emission Color'].default_value = (*emission, 1.0)
            bsdf.inputs['Emission Strength'].default_value = emission_strength
        return m

    def make_walnut_mat(name='lounge_walnut'):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        nt = m.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        tc = nt.nodes.new('ShaderNodeTexCoord')
        mp = nt.nodes.new('ShaderNodeMapping')
        mp.inputs['Scale'].default_value = (7.0, 7.0, 0.55)
        nt.links.new(tc.outputs['Object'], mp.inputs['Vector'])
        n1 = nt.nodes.new('ShaderNodeTexNoise')
        n1.inputs['Scale'].default_value = 2.4
        n1.inputs['Detail'].default_value = 9.0
        n1.inputs['Roughness'].default_value = 0.62
        n1.inputs['Distortion'].default_value = 1.4
        nt.links.new(mp.outputs['Vector'], n1.inputs['Vector'])
        ramp = nt.nodes.new('ShaderNodeValToRGB')
        ramp.color_ramp.elements[0].position = 0.30
        ramp.color_ramp.elements[0].color = (0.018, 0.009, 0.0045, 1.0)
        ramp.color_ramp.elements[1].position = 0.74
        ramp.color_ramp.elements[1].color = (0.092, 0.048, 0.023, 1.0)
        nt.links.new(n1.outputs['Fac'], ramp.inputs['Fac'])
        nt.links.new(ramp.outputs['Color'], bsdf.inputs['Base Color'])
        bsdf.inputs['Roughness'].default_value = 0.42
        if 'Coat Weight' in bsdf.inputs:
            bsdf.inputs['Coat Weight'].default_value = 0.05
            bsdf.inputs['Coat Roughness'].default_value = 0.22
        mp2 = nt.nodes.new('ShaderNodeMapping')
        mp2.inputs['Scale'].default_value = (55.0, 55.0, 2.2)
        nt.links.new(tc.outputs['Object'], mp2.inputs['Vector'])
        n2 = nt.nodes.new('ShaderNodeTexNoise')
        n2.inputs['Scale'].default_value = 3.0
        n2.inputs['Detail'].default_value = 6.0
        nt.links.new(mp2.outputs['Vector'], n2.inputs['Vector'])
        bump = nt.nodes.new('ShaderNodeBump')
        bump.inputs['Strength'].default_value = 0.22
        bump.inputs['Distance'].default_value = 0.004
        nt.links.new(n2.outputs['Fac'], bump.inputs['Height'])
        nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
        return m

    def make_stone_floor_mat():
        m = bpy.data.materials.new('lounge_stone_floor')
        m.use_nodes = True
        nt = m.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        tc = nt.nodes.new('ShaderNodeTexCoord')
        brick = nt.nodes.new('ShaderNodeTexBrick')
        brick.offset = 0.5
        brick.inputs['Scale'].default_value = 1.0
        brick.inputs['Brick Width'].default_value = 1.15
        brick.inputs['Row Height'].default_value = 0.85
        brick.inputs['Mortar Size'].default_value = 0.006
        brick.inputs['Mortar Smooth'].default_value = 0.25
        brick.inputs['Color1'].default_value = (0.008, 0.0085, 0.0095, 1.0)
        brick.inputs['Color2'].default_value = (0.016, 0.016, 0.017, 1.0)
        brick.inputs['Mortar'].default_value = (0.003, 0.003, 0.003, 1.0)
        nt.links.new(tc.outputs['Object'], brick.inputs['Vector'])
        noise = nt.nodes.new('ShaderNodeTexNoise')
        noise.inputs['Scale'].default_value = 5.0
        noise.inputs['Detail'].default_value = 10.0
        noise.inputs['Roughness'].default_value = 0.65
        nt.links.new(tc.outputs['Object'], noise.inputs['Vector'])
        mix = nt.nodes.new('ShaderNodeMix')
        mix.data_type = 'RGBA'
        mix.blend_type = 'OVERLAY'
        mix.inputs['Factor'].default_value = 0.35
        nt.links.new(brick.outputs['Color'], mix.inputs[6])
        nt.links.new(noise.outputs['Color'], mix.inputs[7])
        nt.links.new(mix.outputs[2], bsdf.inputs['Base Color'])
        rr = nt.nodes.new('ShaderNodeMapRange')
        rr.inputs['From Min'].default_value = 0.25
        rr.inputs['From Max'].default_value = 0.75
        rr.inputs['To Min'].default_value = 0.09
        rr.inputs['To Max'].default_value = 0.20
        nt.links.new(noise.outputs['Fac'], rr.inputs['Value'])
        nt.links.new(rr.outputs['Result'], bsdf.inputs['Roughness'])
        if 'Coat Weight' in bsdf.inputs:
            bsdf.inputs['Coat Weight'].default_value = 0.35
            bsdf.inputs['Coat Roughness'].default_value = 0.045
        bsdf.inputs['Specular IOR Level'].default_value = 0.62
        bump = nt.nodes.new('ShaderNodeBump')
        bump.inputs['Strength'].default_value = 0.05
        bump.inputs['Distance'].default_value = 0.002
        nt.links.new(brick.outputs['Fac'], bump.inputs['Height'])
        nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
        return m

    def make_leather_mat():
        """Matte espresso leather with fine grain + soft natural creases."""
        m = principled('lounge_leather', (0.0105, 0.0076, 0.0062), rough=0.46,
                       sheen=0.12, specular=0.44)
        nt = m.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        tc = nt.nodes.new('ShaderNodeTexCoord')
        # fine grain
        n_fine = nt.nodes.new('ShaderNodeTexNoise')
        n_fine.inputs['Scale'].default_value = 190.0
        n_fine.inputs['Detail'].default_value = 6.0
        n_fine.inputs['Roughness'].default_value = 0.68
        nt.links.new(tc.outputs['Object'], n_fine.inputs['Vector'])
        # soft large creases / wrinkles
        n_crease = nt.nodes.new('ShaderNodeTexNoise')
        n_crease.inputs['Scale'].default_value = 7.5
        n_crease.inputs['Detail'].default_value = 7.0
        n_crease.inputs['Roughness'].default_value = 0.60
        n_crease.inputs['Distortion'].default_value = 0.9
        nt.links.new(tc.outputs['Object'], n_crease.inputs['Vector'])
        ramp_c = nt.nodes.new('ShaderNodeValToRGB')
        ramp_c.color_ramp.elements[0].position = 0.38
        ramp_c.color_ramp.elements[1].position = 0.70
        nt.links.new(n_crease.outputs['Fac'], ramp_c.inputs['Fac'])
        bump = nt.nodes.new('ShaderNodeBump')
        bump.inputs['Strength'].default_value = 0.36
        bump.inputs['Distance'].default_value = 0.0032
        nt.links.new(n_fine.outputs['Fac'], bump.inputs['Height'])
        bump2 = nt.nodes.new('ShaderNodeBump')
        bump2.inputs['Strength'].default_value = 0.30
        bump2.inputs['Distance'].default_value = 0.006
        nt.links.new(ramp_c.outputs['Color'], bump2.inputs['Height'])
        nt.links.new(bump.outputs['Normal'], bump2.inputs['Normal'])
        nt.links.new(bump2.outputs['Normal'], bsdf.inputs['Normal'])
        # subtle roughness variation (matte where creased)
        rr = nt.nodes.new('ShaderNodeMapRange')
        rr.inputs['From Min'].default_value = 0.38
        rr.inputs['From Max'].default_value = 0.70
        rr.inputs['To Min'].default_value = 0.40
        rr.inputs['To Max'].default_value = 0.56
        nt.links.new(n_crease.outputs['Fac'], rr.inputs['Value'])
        nt.links.new(rr.outputs['Result'], bsdf.inputs['Roughness'])
        return m

    def make_rug_mat():
        m = bpy.data.materials.new('lounge_rug')
        m.use_nodes = True
        nt = m.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        tc = nt.nodes.new('ShaderNodeTexCoord')
        wave = nt.nodes.new('ShaderNodeTexWave')
        wave.wave_type = 'BANDS'
        wave.bands_direction = 'X'
        wave.inputs['Scale'].default_value = 65.0
        wave.inputs['Distortion'].default_value = 1.2
        nt.links.new(tc.outputs['Object'], wave.inputs['Vector'])
        noise = nt.nodes.new('ShaderNodeTexNoise')
        noise.inputs['Scale'].default_value = 22.0
        noise.inputs['Detail'].default_value = 8.0
        nt.links.new(tc.outputs['Object'], noise.inputs['Vector'])
        mix = nt.nodes.new('ShaderNodeMix')
        mix.data_type = 'RGBA'
        mix.blend_type = 'MULTIPLY'
        mix.inputs['Factor'].default_value = 0.7
        mix.inputs[6].default_value = (0.040, 0.034, 0.030, 1.0)
        nt.links.new(noise.outputs['Color'], mix.inputs[7])
        nt.links.new(mix.outputs[2], bsdf.inputs['Base Color'])
        bsdf.inputs['Roughness'].default_value = 0.93
        bump = nt.nodes.new('ShaderNodeBump')
        bump.inputs['Strength'].default_value = 0.55
        bump.inputs['Distance'].default_value = 0.004
        nt.links.new(wave.outputs['Fac'], bump.inputs['Height'])
        nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
        return m

    walnut = make_walnut_mat()
    stone = make_stone_floor_mat()
    leather = make_leather_mat()
    rug_mat = make_rug_mat()
    plaster = principled('lounge_plaster', (0.027, 0.023, 0.020), rough=0.87)
    ceil_mat = principled('lounge_ceiling', (0.040, 0.035, 0.031), rough=0.82)
    bronze = principled('lounge_bronze', (0.34, 0.25, 0.145), rough=0.28, metallic=0.92)
    dark_bronze = principled('lounge_dark_bronze', (0.045, 0.038, 0.030), rough=0.36, metallic=0.85)
    steel = principled('lounge_brushed_steel', (0.50, 0.51, 0.52), rough=0.30, metallic=1.0, anisotropic=0.6)
    black_metal = principled('lounge_black_metal', (0.022, 0.022, 0.024), rough=0.34, metallic=0.85)
    glass_clear = principled('lounge_acoustic_glass', (0.985, 0.992, 0.995), rough=0.003,
                             transmission=1.0, ior=1.12)
    oled = principled('lounge_oled_screen', (0.0045, 0.0055, 0.0070), rough=0.055,
                      coat=0.80, coat_rough=0.03, specular=0.60)
    smoked_glass = principled('lounge_smoked_glass', (0.036, 0.034, 0.033), rough=0.18,
                              transmission=0.46, ior=1.50, coat=0.05, coat_rough=0.18,
                              specular=0.36)
    credenza_dark = principled('lounge_credenza', (0.030, 0.024, 0.020), rough=0.42,
                               coat=0.15, coat_rough=0.18)
    grille_cloth = principled('lounge_speaker_cloth', (0.020, 0.018, 0.017), rough=0.92)
    driver_cone = principled('lounge_driver_cone', (0.028, 0.028, 0.030), rough=0.36, metallic=0.35)
    vinyl_black = principled('lounge_vinyl', (0.005, 0.005, 0.006), rough=0.16,
                             coat=0.5, coat_rough=0.08, anisotropic=0.5)
    vinyl_label = principled('lounge_vinyl_label', (0.42, 0.085, 0.045), rough=0.55)
    tube_glass = principled('lounge_tube_glass', (0.92, 0.95, 1.0), rough=0.02,
                            transmission=0.96, ior=1.45, coat=0.3, coat_rough=0.01)
    tube_filament = principled('lounge_tube_filament', (1.0, 0.296, 0.044), rough=0.5,
                               emission=(1.0, 0.296, 0.044), emission_strength=5.0)
    cove_emit = principled('lounge_cove_led', (1.0, 0.62, 0.28), rough=0.6,
                           emission=(1.0, 0.56, 0.24), emission_strength=30.0)
    tv_backlight_emit = principled('lounge_tv_backlight', (1.0, 0.58, 0.26), rough=0.6,
                                   emission=(1.0, 0.52, 0.22), emission_strength=5.0)
    sign_emit = principled('lounge_exit_sign_dark_amber', (0.12, 0.075, 0.040), rough=0.5,
                           emission=(1.0, 0.52, 0.22), emission_strength=0.18)
    door_gunmetal = principled('lounge_door_gunmetal', (0.145, 0.150, 0.165), rough=0.52,
                               metallic=0.08)
    door_glass_dark = principled('lounge_door_vision', (0.020, 0.022, 0.024), rough=0.16,
                                 metallic=0.2, coat=0.5, coat_rough=0.05)

    # ---- Opsi 5 additions -------------------------------------------------
    def make_stone_light_mat():
        """Warm textured stone / travertine feature panel behind the TV."""
        m = principled('lounge_stone_light', (0.34, 0.275, 0.205), rough=0.72)
        nt = m.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        tc = nt.nodes.new('ShaderNodeTexCoord')
        mp = nt.nodes.new('ShaderNodeMapping')
        mp.inputs['Scale'].default_value = (2.4, 2.4, 2.0)
        nt.links.new(tc.outputs['Object'], mp.inputs['Vector'])
        n1 = nt.nodes.new('ShaderNodeTexNoise')
        n1.inputs['Scale'].default_value = 1.6
        n1.inputs['Detail'].default_value = 10.0
        n1.inputs['Roughness'].default_value = 0.62
        n1.inputs['Distortion'].default_value = 0.7
        nt.links.new(mp.outputs['Vector'], n1.inputs['Vector'])
        ramp = nt.nodes.new('ShaderNodeValToRGB')
        ramp.color_ramp.elements[0].position = 0.32
        ramp.color_ramp.elements[0].color = (0.235, 0.188, 0.140, 1.0)
        ramp.color_ramp.elements[1].position = 0.72
        ramp.color_ramp.elements[1].color = (0.42, 0.345, 0.265, 1.0)
        nt.links.new(n1.outputs['Fac'], ramp.inputs['Fac'])
        nt.links.new(ramp.outputs['Color'], bsdf.inputs['Base Color'])
        mp2 = nt.nodes.new('ShaderNodeMapping')
        mp2.inputs['Scale'].default_value = (3.0, 3.0, 38.0)
        nt.links.new(tc.outputs['Object'], mp2.inputs['Vector'])
        wave = nt.nodes.new('ShaderNodeTexWave')
        wave.wave_type = 'BANDS'
        wave.bands_direction = 'Z'
        wave.inputs['Scale'].default_value = 0.55
        wave.inputs['Distortion'].default_value = 2.6
        wave.inputs['Detail'].default_value = 3.0
        nt.links.new(mp2.outputs['Vector'], wave.inputs['Vector'])
        bump = nt.nodes.new('ShaderNodeBump')
        bump.inputs['Strength'].default_value = 0.24
        bump.inputs['Distance'].default_value = 0.005
        nt.links.new(wave.outputs['Fac'], bump.inputs['Height'])
        nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
        return m

    stone_light = make_stone_light_mat()
    tray_plaster = principled('lounge_tray_plaster', (0.21, 0.142, 0.082), rough=0.82)
    pier_dark = principled('lounge_pier_dark', (0.011, 0.010, 0.0095), rough=0.90)
    corridor = principled('lounge_corridor', (0.095, 0.080, 0.064), rough=0.85)
    corridor_step = principled('lounge_corridor_step', (0.17, 0.145, 0.115), rough=0.68)
    hp_foam = principled('lounge_hp_foam', (0.016, 0.014, 0.013), rough=0.90)
    corridor_glow = principled('lounge_corridor_glow', (0.84, 0.70, 0.50), rough=0.5,
                               emission=(1.0, 0.70, 0.40), emission_strength=5.8)
    tv_halo_emit = principled('lounge_tv_halo', (1.0, 0.55, 0.24), rough=0.6,
                              emission=(1.0, 0.55, 0.24), emission_strength=1.4)
    downlight_emit = principled('lounge_downlight_led', (1.0, 0.86, 0.68), rough=0.5,
                                emission=(1.0, 0.84, 0.64), emission_strength=22.0)
    garage_light_emit = principled('lounge_garage_fixture_led', (1.0, 0.93, 0.84), rough=0.5,
                                   emission=(1.0, 0.93, 0.84), emission_strength=14.0)
    credenza_top_mat = principled('lounge_credenza_top', (0.045, 0.028, 0.016), rough=0.30,
                                  coat=0.35, coat_rough=0.08)
    soundbar_mat = principled('lounge_soundbar', (0.018, 0.018, 0.019), rough=0.46)
    amp_face = principled('lounge_amp_glow', (0.18, 0.07, 0.02), rough=0.4,
                          emission=(1.0, 0.296, 0.044), emission_strength=0.55)
    cove_emit.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 22.0
    mats = {
        'walnut': walnut, 'stone': stone, 'leather': leather, 'rug': rug_mat,
        'plaster_dark': plaster, 'ceil_dark': ceil_mat, 'tray_plaster': tray_plaster,
        'bronze': bronze, 'dark_bronze': dark_bronze, 'steel': steel,
        'black_metal': black_metal, 'glass_clear': glass_clear, 'oled': oled,
        'smoked_glass': smoked_glass, 'credenza_dark': credenza_dark,
        'credenza_top': credenza_top_mat, 'grille_cloth': grille_cloth,
        'driver_cone': driver_cone, 'vinyl_black': vinyl_black,
        'vinyl_label': vinyl_label, 'tube_glass': tube_glass,
        'tube_filament': tube_filament, 'cove_emit': cove_emit,
        'tv_halo_emit': tv_halo_emit, 'sign_emit': sign_emit,
        'door_gunmetal': door_gunmetal, 'door_glass_dark': door_glass_dark,
        'stone_light': stone_light, 'corridor': corridor,
        'corridor_step': corridor_step, 'downlight_emit': downlight_emit,
        'garage_light_emit': garage_light_emit, 'soundbar': soundbar_mat,
        'amp_face': amp_face, 'pier_dark': pier_dark, 'hp_foam': hp_foam,
        'corridor_glow': corridor_glow,
    }

    # ------------------------------------------------------------ mesh helpers
    def add_box(name, size, loc, mat, rot=(0.0, 0.0, 0.0), bevel=0.0,
                bevel_seg=2, subsurf=0, smooth=None):
        sx, sy, sz = size[0] / 2.0, size[1] / 2.0, size[2] / 2.0
        verts = [
            (-sx, -sy, -sz), (sx, -sy, -sz), (sx, sy, -sz), (-sx, sy, -sz),
            (-sx, -sy, sz), (sx, -sy, sz), (sx, sy, sz), (-sx, sy, sz),
        ]
        faces = [
            (0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1),
            (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0),
        ]
        me = bpy.data.meshes.new(name)
        me.from_pydata(verts, [], faces)
        me.update()
        ob = link(bpy.data.objects.new(name, me))
        ob.location = loc
        ob.rotation_euler = rot
        ob.data.materials.append(mat)
        if smooth or bevel > 0 or subsurf > 0:
            ob.data.polygons.foreach_set('use_smooth', [True] * len(ob.data.polygons))
        if bevel > 0:
            mod = ob.modifiers.new('Bevel', 'BEVEL')
            mod.width = bevel
            mod.segments = bevel_seg
            mod.limit_method = 'ANGLE'
            mod.angle_limit = math.radians(40.0)
        if subsurf > 0:
            mod2 = ob.modifiers.new('Subsurf', 'SUBSURF')
            mod2.levels = subsurf
            mod2.render_levels = subsurf
        return ob

    def add_cyl(name, radius, depth, loc, mat, rot=(0.0, 0.0, 0.0), segs=32,
                bevel=0.0, bevel_seg=2):
        bpy.ops.mesh.primitive_cylinder_add(
            vertices=segs, radius=radius, depth=depth, location=loc, rotation=rot)
        ob = bpy.context.active_object
        ob.name = name
        ob.data.materials.append(mat)
        ob.data.polygons.foreach_set('use_smooth', [True] * len(ob.data.polygons))
        if bevel > 0:
            mod = ob.modifiers.new('Bevel', 'BEVEL')
            mod.width = bevel
            mod.segments = bevel_seg
            mod.limit_method = 'ANGLE'
            mod.angle_limit = math.radians(40.0)
        return ob

    def add_tube(name, pts_list, r_tube, mat, segs=10):
        """Tube mesh along a list of Vector centers (closed rings)."""
        verts, faces = [], []
        n = len(pts_list)
        for i, p in enumerate(pts_list):
            if i == 0:
                t = (pts_list[1] - p).normalized()
            elif i == n - 1:
                t = (p - pts_list[n - 2]).normalized()
            else:
                t = (pts_list[i + 1] - pts_list[i - 1]).normalized()
            up = Vector((0.0, 0.0, 1.0))
            if abs(t.dot(up)) > 0.92:
                up = Vector((0.0, 1.0, 0.0))
            b1 = t.cross(up).normalized()
            b2 = t.cross(b1).normalized()
            for k in range(segs):
                a = 2.0 * math.pi * k / segs
                q = p + b1 * (r_tube * math.cos(a)) + b2 * (r_tube * math.sin(a))
                verts.append((q.x, q.y, q.z))
        for i in range(n - 1):
            a0, b0 = i * segs, (i + 1) * segs
            for k in range(segs):
                kn = (k + 1) % segs
                faces.append((a0 + k, a0 + kn, b0 + kn, b0 + k))
        me = bpy.data.meshes.new(name)
        me.from_pydata(verts, [], faces)
        me.update()
        ob = link(bpy.data.objects.new(name, me))
        ob.data.materials.append(mat)
        ob.data.polygons.foreach_set('use_smooth', [True] * len(ob.data.polygons))
        return ob

    def fluted_strip(name, axis, plane, a0, a1, z0, z1, nsign, mat,
                     rib_r=0.028, spacing=0.058, base_thick=0.024):
        """Vertical half-round walnut slats on an axis-aligned wall plane."""
        if axis == 'x':  # wall plane y = plane, ribs run along x
            add_box(f'{name}_base', (a1 - a0, base_thick, z1 - z0),
                    ((a0 + a1) / 2.0, plane + nsign * base_thick / 2.0, (z0 + z1) / 2.0), mat)
        else:  # wall plane x = plane, ribs run along y
            add_box(f'{name}_base', (base_thick, a1 - a0, z1 - z0),
                    (plane + nsign * base_thick / 2.0, (a0 + a1) / 2.0, (z0 + z1) / 2.0), mat)
        n_ang = 8
        verts, faces = [], []
        u = a0 + rib_r
        count = 0
        while u <= a1 - rib_r + 1e-6:
            base_idx = len(verts)
            for k in range(n_ang + 1):
                a = -math.pi / 2.0 + math.pi * k / n_ang
                du = rib_r * math.sin(a)
                dn = base_thick + rib_r * math.cos(a)
                for zz in (z0, z1):
                    if axis == 'x':
                        verts.append((u + du, plane + nsign * dn, zz))
                    else:
                        verts.append((plane + nsign * dn, u + du, zz))
            for k in range(n_ang):
                p0 = base_idx + k * 2
                p1 = base_idx + (k + 1) * 2
                faces.append((p0, p1, p1 + 1, p0 + 1))
            u += spacing
            count += 1
        me = bpy.data.meshes.new(name)
        me.from_pydata(verts, [], faces)
        me.update()
        ob = link(bpy.data.objects.new(name, me))
        ob.data.materials.append(mat)
        ob.data.polygons.foreach_set('use_smooth', [True] * len(ob.data.polygons))
        return ob

    # ---------------------------------------- Opsi 5 room shell (arch module)
    import importlib
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import lounge_scene_arch as _arch_mod
    import lounge_scene_props as _props_mod
    importlib.reload(_arch_mod)
    importlib.reload(_props_mod)
    ctx = {
        'bpy': bpy, 'link': link, 'Vector': Vector, 'Matrix': Matrix, 'math': math,
        'Z': Z, 'add_box': add_box, 'add_cyl': add_cyl, 'add_tube': add_tube,
        'fluted_strip': fluted_strip, 'mats': mats,
    }
    arch = _arch_mod.build_arch(ctx)
    tv_world = arch['tv_world']
    ctx['arch'] = arch
    props = _props_mod.build_props(ctx)
    ctx['props'] = props

    # ---- Visual polish overrides after props are built --------------------
    # 1) tv_halo strips stay hidden wall-wash emitters (no camera/glossy hotspots)
    for ob in bpy.data.objects:
        if ob.name.startswith('tv_halo_'):
            try:
                ob.visible_camera = False
                ob.visible_glossy = False
            except Exception:
                pass
    # 2) credenza underglow: deep warm-amber #FFB36B LED, dimmed per phase
    under_mat = principled('lounge_credenza_under_led', (1.0, 0.451, 0.147), rough=0.6,
                           emission=(1.0, 0.451, 0.147), emission_strength=0.48)
    _cred_ob = bpy.data.objects.get('credenza_underglow')
    if _cred_ob is not None and hasattr(_cred_ob.data, 'materials'):
        _cred_ob.data.materials.clear()
        _cred_ob.data.materials.append(under_mat)

    # ------------------------------------------------------ camera & render
    sc.use_nodes = False
    cam_d = bpy.data.cameras.new('LoungeCam')
    cam_d.lens = LOUNGE_LENS
    cam_d.sensor_width = 36.0 * (W / 1920.0)  # same overscan convention as hero
    cam_d.dof.use_dof = False
    lounge_cam = link(bpy.data.objects.new('LoungeCam', cam_d))
    lounge_cam.location = LOUNGE_CAM
    tgt = link(bpy.data.objects.new('LoungeTgt', None))
    tgt.location = LOUNGE_TGT
    con = lounge_cam.constraints.new('TRACK_TO')
    con.target = tgt
    sc.camera = lounge_cam

    _HERO_ADD_AREA = add_area
    _HERO_ADD_SPOT = add_spot

    LOUNGE_PHASE_CFG = {
        'morning':   {'exposure': 0.68, 'warm': (1.0, 0.78, 0.56), 'soft': (1.0, 0.86, 0.70), 'scale': 0.92,
                      'corridor': 0.80, 'corridor_rgb': (0.96, 0.84, 0.68), 'under': 0.50, 'under_light': 0.95},
        'afternoon': {'exposure': 0.72, 'warm': (1.0, 0.72, 0.46), 'soft': (1.0, 0.82, 0.64), 'scale': 1.00,
                      'corridor': 0.78, 'corridor_rgb': (0.98, 0.82, 0.62), 'under': 0.48, 'under_light': 0.95},
        'golden':    {'exposure': 0.68, 'warm': (1.0, 0.64, 0.36), 'soft': (1.0, 0.76, 0.54), 'scale': 0.96,
                      'corridor': 0.76, 'corridor_rgb': (1.0, 0.75, 0.50), 'under': 0.34, 'under_light': 0.70},
        'night':     {'exposure': 0.64, 'warm': (1.0, 0.60, 0.32), 'soft': (1.0, 0.72, 0.48), 'scale': 0.90,
                      'corridor': 0.75, 'corridor_rgb': (1.0, 0.72, 0.46), 'under': 0.28, 'under_light': 0.60},
    }

    def setup_lounge_phase(phase):
        cfg = LOUNGE_PHASE_CFG.get(phase, LOUNGE_PHASE_CFG['afternoon'])
        # Garage 44 lighting for the chosen phase (Strict Lock shield material stays untouched)
        configure_phase(phase)
        # Room 2 extends a stair corridor behind the left wall; the inherited
        # Garage 44 front fill used to sit inside that corridor, so move it back
        # into the garage in front of SF-26 #44.
        try:
            _cff = bpy.data.objects.get('CAR_FRONT_FILL')
            if _cff is not None:
                _cff.location = (-2.6, -1.10, 1.62)
                _tgt = Vector((0.25, -0.40, 0.55))
                _cff.rotation_euler = (_tgt - _cff.location).to_track_quat('-Z', 'Y').to_euler()
        except Exception as exc:
            print('[lounge] gagal memindah CAR_FRONT_FILL:', exc)
        sc.view_settings.view_transform = 'AgX'
        sc.view_settings.look = 'AgX - Punchy'
        sc.view_settings.exposure = float(os.environ.get(
            'VITRINE_LOUNGE_EXPOSURE', str(cfg['exposure'])))
        warm = cfg['warm']
        warm_soft = cfg['soft']
        pscale = cfg['scale']
        corr_col = cfg['corridor_rgb']
        corr_scale = cfg['corridor']
        corr_soft = tuple(min(1.0, c + d) for c, d in zip(corr_col, (0.0, 0.06, 0.10)))
        under_mat.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = float(cfg['under'])
        def add_area(name, loc, tgt, power, size, *a, **kw):
            return _HERO_ADD_AREA(name, loc, tgt, power * pscale, size, *a, **kw)

        def add_spot(name, loc, tgt, power, size, *a, **kw):
            return _HERO_ADD_SPOT(name, loc, tgt, power * pscale, size, *a, **kw)

        # ------------------------------ Opsi 5 warm architectural lounge lighting
        OX0, OX1, OY0, OY1 = arch['cove_bounds']
        omx, omy = (OX0 + OX1) / 2.0, (OY0 + OY1) / 2.0
        TRAY_TOP = arch['tray_top']
        # amber cove wash onto the recessed tray ceiling (lights aimed upward)
        add_area('LOUNGE_COVE_BACK', (omx, OY1 - 0.07, Z(ROOM_H + 0.24)),
                 (omx, OY1 - 0.55, Z(TRAY_TOP + 0.02)), 60, 3.9, warm, size_y=0.26,
                 glossy=False, shadow=False)
        add_area('LOUNGE_COVE_FRONT', (omx, OY0 + 0.07, Z(ROOM_H + 0.24)),
                 (omx, OY0 + 0.55, Z(TRAY_TOP + 0.02)), 48, 3.9, warm, size_y=0.26,
                 glossy=False, shadow=False)
        add_area('LOUNGE_COVE_LEFT', (OX0 + 0.07, omy, Z(ROOM_H + 0.24)),
                 (OX0 + 0.55, omy, Z(TRAY_TOP + 0.02)), 70, 0.26, warm, size_y=3.6,
                 glossy=False, shadow=False)
        add_area('LOUNGE_COVE_RIGHT', (OX1 - 0.07, omy, Z(ROOM_H + 0.24)),
                 (OX1 - 0.55, omy, Z(TRAY_TOP + 0.02)), 62, 0.26, warm, size_y=3.6,
                 glossy=False, shadow=False)
        # soft shadowless warm bounce keeps furniture readable (low contrast, cozy)
        add_area('LOUNGE_AMBIENT', (omx - 0.1, -6.1, Z(ROOM_H + 0.30)),
                 (omx - 0.1, -6.1, Z(0.0)), 100, 4.0, (1.0, 0.84, 0.70), size_y=4.4,
                 glossy=False, diffuse=True, shadow=False)
        # recessed downlights (matched to the soffit LED discs)
        dl_specs = [
            ((-3.15, -4.45), (-1.55, -5.30, 0.45), 150),
            ((2.95, -4.60), (2.25, -5.40, 0.55), 190),
            ((-3.55, -7.85), (-1.60, -7.10, 0.40), 230),
            ((3.05, -7.95), (1.60, -7.05, 0.40), 200),
            ((-1.05, -3.22), (-1.05, -4.00, 0.70), 85),
            ((1.00, -3.22), (1.00, -4.00, 0.70), 85),
            ((-1.05, -8.90), (-0.55, -7.60, 0.40), 220),
            ((1.15, -8.85), (0.85, -7.45, 0.40), 210),
        ]
        for i, ((wx, wy), (tx, ty, tz), en) in enumerate(dl_specs):
            add_spot(f'LOUNGE_DOWN_{i}', (wx, wy, Z(ROOM_H - 0.03)), (tx, ty, Z(tz)),
                     en, 58.0, 0.72, warm_soft, radius=0.18, glossy=True)
        # warm cove wash only across the upper stone panel above the TV; no
        # bottom wash and no under-TV spill onto soundbar / credenza top
        add_area('LOUNGE_TV_WASH_TOP', tuple(tv_world(2.30, 0.10, 2.86)),
                 tuple(tv_world(2.30, 0.04, 2.55)), 15, 2.2, (1.0, 0.68, 0.36),
                 size_y=0.16, glossy=False, shadow=False)
        # soft, wide partial side washes moved off the wall: even warm
        # backlight around the stone panel, never small white hotspot squares
        add_area('LOUNGE_TV_WASH_L', tuple(tv_world(0.86, 0.42, 1.62)),
                 tuple(tv_world(0.956, 0.055, 1.62)), 3.2, 1.05, (1.0, 0.64, 0.34),
                 size_y=0.55, glossy=False, shadow=False)
        add_area('LOUNGE_TV_WASH_R', tuple(tv_world(3.74, 0.42, 1.62)),
                 tuple(tv_world(3.644, 0.055, 1.62)), 3.2, 1.05, (1.0, 0.64, 0.34),
                 size_y=0.55, glossy=False, shadow=False)
        add_area('LOUNGE_CREDENZA_UNDERGLOW', tuple(tv_world(2.25, 0.50, 0.13)),
                 tuple(tv_world(2.25, 0.72, 0.0)), 1.2 * cfg['under_light'], 2.8,
                 (1.0, 0.451, 0.147), size_y=0.10, glossy=True, shadow=False)
        # practical tube-amp glow in deep warm amber #FF943B
        add_area('LOUNGE_TUBE_GLOW', tuple(props['amp_center_w']),
                 (props['amp_center_w'][0] - 0.10, props['amp_center_w'][1] - 0.12,
                  Z(0.62)), 4.0, 0.22, (1.0, 0.296, 0.044),
                 size_y=0.22, glossy=True, diffuse=True, shadow=False)
        # warm, dimmer corridor spill behind the exit door (phase-scaled)
        SD = arch['S_DOOR']
        add_area('LOUNGE_CORRIDOR_LIGHT', tuple(arch['left_world'](SD + 0.12, -1.55, 2.42)),
                 tuple(arch['left_world'](SD + 0.02, -1.95, 0.85)), 95.0 * corr_scale, 0.34, corr_col,
                 size_y=0.34, glossy=False, diffuse=True, shadow=True)
        add_area('LOUNGE_CORRIDOR_LIGHT2', tuple(arch['left_world'](SD - 0.34, -2.05, 2.25)),
                 tuple(arch['left_world'](SD + 0.16, -2.30, 0.35)), 45.0 * corr_scale, 0.28, corr_soft,
                 size_y=0.28, glossy=False, diffuse=True, shadow=True)
        # faint warm spill at the threshold so the ajar steel leaf reads amber-grey
        add_area('LOUNGE_CORRIDOR_THRESH', tuple(arch['left_world'](SD - 0.05, 0.46, 1.45)),
                 tuple(arch['left_world'](SD - 0.12, -0.35, 1.15)), 22.0 * corr_scale, 0.30, corr_soft,
                 size_y=0.30, glossy=False, diffuse=True, shadow=False)
        # subtle foreground fill from the camera side
        add_area('LOUNGE_FILL_FRONT', (-0.20, -9.90, Z(2.35)), (0.50, -6.40, Z(0.55)),
                 24, 2.0, (1.0, 0.84, 0.68), size_y=1.2, glossy=False, shadow=False)
        # Garage 44 suspended box lamp spill
        add_area('GARAGE_HALO_LIGHT', (0.05, 0.30, Z(3.20)), (0.05, 0.30, Z(0.60)),
                 26, 2.0, (1.0, 0.92, 0.82), size_y=1.4, glossy=False, diffuse=True,
                 shadow=False)
        # soft garage ceiling fill so the roof trusses and lamp canopy read (less black void)
        add_area('GARAGE_TRUSS_FILL', (0.05, 1.60, Z(2.45)), (0.05, 1.90, Z(5.20)),
                 110, 4.4, (0.84, 0.87, 0.94), size_y=3.6, glossy=False, diffuse=True,
                 shadow=False)
        add_area('GARAGE_TRUSS_FILL2', (1.6, 0.60, Z(2.40)), (1.9, 0.80, Z(4.90)),
                 45, 2.0, (0.88, 0.89, 0.94), size_y=2.4, glossy=False, diffuse=True,
                 shadow=False)

        # subtle warm rim light for the headphones on the side table, light-linked
        # only to side-table/headphone meshes so it cannot show up as a glossy
        # reflection hotspot on the TV screen or acoustic glass partition
        hp = props['hp_world']
        rim_receivers = bpy.data.collections.get('lounge_hp_rim_receivers')
        if rim_receivers is None:
            rim_receivers = bpy.data.collections.new('lounge_hp_rim_receivers')
        for ob in bpy.data.objects:
            if ob.name.startswith(('hp_', 'st_')) and rim_receivers not in ob.users_collection:
                rim_receivers.objects.link(ob)
        hp_rim = add_area('LOUNGE_HP_RIM', (hp[0] + 0.42, hp[1] + 0.34, hp[2] + 0.38),
                          (hp[0], hp[1], hp[2] - 0.04), 8.0, 0.16, (1.0, 0.60, 0.30),
                          size_y=0.20, glossy=True, diffuse=True, shadow=False)
        try:
            hp_rim.light_linking.receiver_collection = rim_receivers
        except Exception as exc:
            print(f'[lounge] light linking HP_RIM gagal: {exc}')

    # render settings
    R_X, R_Y = W * SSAA, H * SSAA
    sc.render.engine = 'CYCLES'
    sc.cycles.samples = SAMPLES
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.adaptive_threshold = 0.02
    sc.cycles.use_denoising = True
    sc.cycles.max_bounces = 10
    sc.cycles.diffuse_bounces = 4
    sc.cycles.glossy_bounces = 6
    sc.cycles.transmission_bounces = 8
    sc.cycles.transparent_max_bounces = 8
    sc.render.resolution_x = R_X
    sc.render.resolution_y = R_Y
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGB'
    sc.render.film_transparent = False
    try:
        prefs = bpy.context.preferences.addons['cycles'].preferences
        for dtype in ('OPTIX', 'CUDA'):
            try:
                prefs.compute_device_type = dtype
            except TypeError:
                continue
            prefs.get_devices()
            gpu = [d for d in prefs.devices if d.type != 'CPU']
            if gpu:
                for d in prefs.devices:
                    d.use = d.type != 'CPU'
                sc.cycles.device = 'GPU'
                if dtype == 'OPTIX':
                    try:
                        sc.cycles.denoiser = 'OPTIX'
                    except Exception:
                        pass
                print(f'[lounge] GPU {dtype}: {gpu[0].name}')
                break
    except Exception as exc:
        print(f'[lounge] setup GPU gagal, fallback CPU: {exc}')

    # evaluate camera/track-to constraint transforms before projecting
    bpy.context.view_layer.update()

    if os.environ.get('VITRINE_LOUNGE_PROBE') == '1':
        dg = bpy.context.evaluated_depsgraph_get()
        hw = cam_d.sensor_width / 2.0
        hh = hw * (H / float(W))
        probe_px = ((196, 380), (214, 374), (232, 368), (180, 390))
        if os.environ.get('VITRINE_PROBE_PX'):
            probe_px = [tuple(int(v) for v in q.split(',')) for q in os.environ['VITRINE_PROBE_PX'].split(';')]
        for (px, py) in probe_px:
            nx = (px / float(W)) * 2.0 - 1.0
            ny = 1.0 - (py / float(H)) * 2.0
            dl = Vector((nx * hw, ny * hh, -cam_d.lens)).normalized()
            dw = lounge_cam.matrix_world.to_quaternion() @ dl
            origin = lounge_cam.matrix_world.translation.copy()
            hit, loc, nrm, idx, obj, mat = sc.ray_cast(dg, origin, dw)
            matname = (obj.data.materials[0].name if obj and hasattr(obj.data, 'materials') and len(obj.data.materials) else None)
            print('PROBE', px, py, hit, obj.name if obj else None, 'mat', matname,
                  [round(v, 3) for v in loc], 'dist', round((loc - origin).length, 2))
        return

    # projection helper (image pixel + 1920x1080 overscan-cropped normalized)
    def project_px(pt):
        co = world_to_camera_view(sc, lounge_cam, Vector(pt))
        px = co.x * R_X
        py = (1.0 - co.y) * R_Y
        return [px / SSAA, py / SSAA]

    def project_norm(pt):
        px, py = project_px(pt)
        return [(px - OVERSCAN_X) / 1920.0, (py - OVERSCAN_Y) / 1080.0]

    def sort_quad(world_pts):
        proj = [(p, project_px(p)) for p in world_pts]
        cx = sum(q[1][0] for q in proj) / 4.0
        cy = sum(q[1][1] for q in proj) / 4.0
        ordered = sorted(proj, key=lambda q: math.atan2(q[1][1] - cy, q[1][0] - cx))
        idx = min(range(4), key=lambda i: ordered[i][1][0] + ordered[i][1][1])
        ordered = ordered[idx:] + ordered[:idx]
        area = sum(ordered[i][1][0] * ordered[(i + 1) % 4][1][1]
                   - ordered[(i + 1) % 4][1][0] * ordered[i][1][1] for i in range(4))
        if area < 0:
            ordered = [ordered[0]] + list(reversed(ordered[1:]))
        return {
            'quad_px': [[round(q[1][0], 2), round(q[1][1], 2)] for q in ordered],
            'quad_norm': [[round(project_norm(q[0])[0], 6), round(project_norm(q[0])[1], 6)]
                          for q in ordered],
            'world_quad': [[round(float(v), 4) for v in q[0]] for q in ordered],
        }

    def rect_quad_x(x, y0, y1, z0, z1):
        return [(x, y0, z0), (x, y1, z0), (x, y1, z1), (x, y0, z1)]

    def rect_quad_y(y, x0, x1, z0, z1):
        return [(x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)]

    def rect_quad_z(z, x0, x1, y0, y1):
        return [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]

    # feature world quads (returned by the Opsi 5 geometry builders)
    tube_positions = props['tubes_world']
    tv_quad_w = props['tv_quad_w']
    lyr_quad_w = props['lyr_quad_w']
    ct_quad_w = props['ct_quad_w']
    vin_quad_w = props['vin_quad_w']
    amp_quad_w = props['amp_quad_w']
    exit_quad_w = arch['exit_quad_w']

    surfaces = {
        'tv_screen': dict(
            label='OLED Cinema TV screen (clean dark; live overlay)',
            plane='TV feature wall (splayed right wall)',
            **sort_quad(tv_quad_w)),
        'credenza_lyrics': dict(
            label='Credenza wide dark glass synced-lyrics panel',
            plane='TV feature wall credenza front',
            **sort_quad(lyr_quad_w)),
        'coffee_table_ui': dict(
            label='Smoked-glass coffee table touch area',
            plane='z=const (top surface)',
            **sort_quad(ct_quad_w)),
        'vinyl_platter': dict(
            label='Vinyl record platter top surface',
            plane='z=const (horizontal disc)',
            center_world=[round(float(v), 4) for v in props['vin_center_w']],
            radius_m=0.152,
            **sort_quad(vin_quad_w)),
        'tube_amp': dict(
            label='Vacuum-tube amplifier (4 tubes)',
            plane='TV feature wall credenza top (amp front)',
            tubes_world=[[round(t[0], 4), round(t[1], 4), round(t[2], 4), t[3]]
                         for t in tube_positions],
            **sort_quad(amp_quad_w)),
        'exit_door': dict(
            label='Exit steel door to stair corridor -> Garage 44 (sign above frame)',
            plane='left splayed plaster wall',
            hit_test_rect_px=None,
            **sort_quad(exit_quad_w)),
    }
    # add px bbox convenience for exit door hit zone
    eq_px = surfaces['exit_door']['quad_px']
    surfaces['exit_door']['hit_test_rect_px'] = [
        round(min(p[0] for p in eq_px), 2), round(min(p[1] for p in eq_px), 2),
        round(max(p[0] for p in eq_px), 2), round(max(p[1] for p in eq_px), 2)]

    meta = {
        'version': 2,
        'design': 'opsi5-rev2-wide-diagonal',
        'phase': PRIMARY_PHASE,
        'phases': list(PHASES),
        'images': {p: f'lounge-{p}.png' for p in PHASES},
        'image': os.path.basename(OUT),
        'resolution': [W, H],
        'reference': [1920, 1080],
        'coordinate_space': {
            'quad_px': f'pixel coordinates in {W}x{H} image',
            'quad_norm': 'normalized 0..1 on the 1920x1080 overscan-cropped frame (x=(px-19)/1920, y=(py-11)/1080)',
            'corner_order': ['tl', 'tr', 'br', 'bl'],
        },
        'overscan_px': {'x': OVERSCAN_X, 'y': OVERSCAN_Y},
        'camera': {'loc': LOUNGE_CAM, 'target': LOUNGE_TGT, 'lens_mm': LOUNGE_LENS},
        'surfaces': surfaces,
        'masks': {
            'depth': os.path.basename(DEPTH_OUT),
            'tv_glass_reflection': os.path.basename(MASK_TV),
            'vinyl_disc': os.path.basename(MASK_VINYL),
            'tube_glow_mask': os.path.basename(MASK_TUBE),
            'fg_occlusion': os.path.basename(MASK_FG),
        },
        'fixes': {
            'garage44_glass_partition_y': -2.75,
            'shield_strict_lock': 'ferrari_bronze_shield unmodified from render_hero.py; glass untinted',
        },
    }
    with open(META_OUT, 'w', encoding='utf-8') as fh:
        json.dump(meta, fh, indent=2)
    print(f'[lounge] TULIS {META_OUT}')

    # masks projection data
    vinyl_circle_px = []
    vcx, vcy, vcz = props['vin_center_w']
    for k in range(64):
        a = 2.0 * math.pi * k / 64.0
        wp = (vcx + 0.155 * math.cos(a), vcy + 0.155 * math.sin(a), vcz)
        vinyl_circle_px.append(project_px(wp))
    tube_glow = []
    for (tx, ty, tz, tr) in tube_positions:
        c = Vector((tx, ty, tz))
        cp = project_px(c)
        # apparent radius from left/right edge points on tube
        e0 = project_px((tx, ty, tz + tr))
        e1 = project_px((tx, ty, tz - tr))
        rr = max(abs(e0[1] - e1[1]), abs(e0[0] - e1[0])) * 1.15 + 6.0
        tube_glow.append({'cx': round(cp[0], 2), 'cy': round(cp[1], 2), 'r': round(rr, 2)})

    # shield debug check polygons (lounge camera vs hero camera)
    SH_H = SHIELD_W * (874.0 / 1024.0)
    shield_corners = [
        (SHIELD_X - SHIELD_W / 2.0, WALL_Y - 0.03, SHIELD_Z - SH_H / 2.0),
        (SHIELD_X + SHIELD_W / 2.0, WALL_Y - 0.03, SHIELD_Z - SH_H / 2.0),
        (SHIELD_X + SHIELD_W / 2.0, WALL_Y - 0.03, SHIELD_Z + SH_H / 2.0),
        (SHIELD_X - SHIELD_W / 2.0, WALL_Y - 0.03, SHIELD_Z + SH_H / 2.0),
    ]
    shield_lounge_px = [project_px(p) for p in shield_corners]
    # shrink polygon toward centroid by 18% (inset away from edges/glare)
    scx = sum(p[0] for p in shield_lounge_px) / 4.0
    scy = sum(p[1] for p in shield_lounge_px) / 4.0
    shield_lounge_inset = [[scx + (p[0] - scx) * 0.72, scy + (p[1] - scy) * 0.72]
                           for p in shield_lounge_px]

    def hero_px(pt):
        co = world_to_camera_view(sc, hero_cam, Vector(pt))
        return [co.x * W, (1.0 - co.y) * H]

    shield_hero_px = [hero_px(p) for p in shield_corners]
    hcx = sum(p[0] for p in shield_hero_px) / 4.0
    hcy = sum(p[1] for p in shield_hero_px) / 4.0
    shield_hero_inset = [[hcx + (p[0] - hcx) * 0.80, hcy + (p[1] - hcy) * 0.80]
                         for p in shield_hero_px]

    post = {
        'resolution': [W, H],
        'preview': OUT,
        'debug_out': DEBUG_OUT,
        'mask_tv': MASK_TV,
        'mask_vinyl': MASK_VINYL,
        'mask_tube': MASK_TUBE,
        'mask_fg': MASK_FG,
        'fg_raw': FG_RAW,
        'shield_check_out': SHIELD_CHECK_OUT,
        'phases': [{'phase': p, 'preview': phase_out_path(p),
                    'hero_ref': hero_ref_path(p)} for p in PHASES],
        'hero_afternoon': HERO_AFTERNOON,
        'debug_quads': {k: v['quad_px'] for k, v in surfaces.items()},
        'debug_masks': {
            'vinyl_disc': vinyl_circle_px,
            'tv_glass_reflection': surfaces['tv_screen']['quad_px'],
        },
        'masks': {
            'tv_glass_reflection': surfaces['tv_screen']['quad_px'],
            'vinyl_disc': vinyl_circle_px,
            'tube_glow': tube_glow,
        },
        'shield_lounge_poly_px': shield_lounge_inset,
        'shield_hero_poly_px': shield_hero_inset,
    }
    with open(POST_DATA, 'w', encoding='utf-8') as fh:
        json.dump(post, fh, indent=2)

    # render beauty + depth together (compositor file output for Z)
    vl = bpy.context.view_layer
    vl.use_pass_z = True
    tmp_depth_dir = '/tmp/noir_lounge_depth'
    os.makedirs(tmp_depth_dir, exist_ok=True)
    for fn in os.listdir(tmp_depth_dir):
        with_suffix = os.path.join(tmp_depth_dir, fn)
        if os.path.isfile(with_suffix):
            os.remove(with_suffix)

    rendered_paths = []
    for idx_p, phase in enumerate(PHASES):
        setup_lounge_phase(phase)
        phase_out = phase_out_path(phase)
        if idx_p == 0:
            sc.use_nodes = True
            ct = sc.node_tree
            ct.nodes.clear()
            rl = ct.nodes.new('CompositorNodeRLayers')
            comp = ct.nodes.new('CompositorNodeComposite')
            mr = ct.nodes.new('CompositorNodeMapRange')
            mr.inputs['From Min'].default_value = 1.0
            mr.inputs['From Max'].default_value = 12.0
            mr.inputs['To Min'].default_value = 1.0
            mr.inputs['To Max'].default_value = 0.0
            fo = ct.nodes.new('CompositorNodeOutputFile')
            fo.format.file_format = 'PNG'
            fo.base_path = tmp_depth_dir
            ct.links.new(rl.outputs['Image'], comp.inputs['Image'])
            ct.links.new(rl.outputs['Depth'], mr.inputs['Value'])
            ct.links.new(mr.outputs['Value'], fo.inputs['Image'])
        else:
            sc.use_nodes = False
        sc.render.filepath = phase_out
        print(f'[lounge] render {phase} {R_X}x{R_Y} samples={SAMPLES} ...')
        bpy.ops.render.render(write_still=True)
        new_depth = [os.path.join(tmp_depth_dir, f)
                     for f in sorted(os.listdir(tmp_depth_dir))
                     if f.lower().endswith('.png')]
        if idx_p == 0 and new_depth:
            os.replace(new_depth[0], DEPTH_OUT)
        elif new_depth:
            os.remove(new_depth[-1])
        if SSAA > 1:
            targets = [phase_out] + ([DEPTH_OUT] if idx_p == 0 and os.path.exists(DEPTH_OUT) else [])
            subprocess.run(['/usr/bin/python3', '-c', (
                f"from PIL import Image; "
                f"for p in {targets!r}:\n"
                f"    im = Image.open(p); im.resize(({W}, {H}), Image.Resampling.LANCZOS).save(p)\n"
            )], check=True)
        elif idx_p == 0 and not os.path.exists(DEPTH_OUT):
            print('[lounge] WARNING: depth pass not written')
        print(f'[lounge] TULIS {phase_out} ({W}x{H})')
        rendered_paths.append(phase_out)

    primary_src = phase_out_path(PRIMARY_PHASE)
    if os.path.exists(primary_src) and os.path.abspath(primary_src) != os.path.abspath(OUT):
        shutil.copyfile(primary_src, OUT)
        print(f'[lounge] TULIS {OUT} (salinan {PRIMARY_PHASE})')
    if os.path.exists(DEPTH_OUT):
        print(f'[lounge] TULIS {DEPTH_OUT}')

    # ---------------- foreground occlusion mask pass -----------------------
    # Only sofa A, sofa B, side table + headphones stay visible; film is
    # transparent, so the alpha channel is the exact foreground silhouette.
    fg_prefixes = ('sofa_a_', 'sofa_b_', 'st_', 'hp_')
    saved_hide = {ob.name: ob.hide_render for ob in bpy.data.objects}
    for ob in bpy.data.objects:
        if ob.type in ('MESH', 'CURVE', 'FONT', 'SURFACE', 'META'):
            ob.hide_render = not ob.name.startswith(fg_prefixes)
    saved_film = sc.render.film_transparent
    saved_nodes2 = sc.use_nodes
    saved_samples2 = sc.cycles.samples
    saved_cmode = sc.render.image_settings.color_mode
    saved_fp = sc.render.filepath
    saved_denoise2 = sc.cycles.use_denoising
    saved_adaptive = sc.cycles.use_adaptive_sampling
    sc.use_nodes = False
    sc.render.film_transparent = True
    sc.render.image_settings.color_mode = 'RGBA'
    sc.cycles.samples = 32
    sc.cycles.use_adaptive_sampling = False
    sc.cycles.use_denoising = False
    sc.render.filepath = FG_RAW
    print('[lounge] render foreground occlusion mask ...')
    try:
        bpy.ops.render.render(write_still=True)
        print(f'[lounge] TULIS {FG_RAW}')
    except Exception as exc:
        print(f'[lounge] WARNING: fg mask render gagal: {exc}')
    sc.render.film_transparent = saved_film
    sc.use_nodes = saved_nodes2
    sc.cycles.samples = saved_samples2
    sc.cycles.use_denoising = saved_denoise2
    sc.cycles.use_adaptive_sampling = saved_adaptive
    sc.render.image_settings.color_mode = saved_cmode
    sc.render.filepath = saved_fp
    for ob in bpy.data.objects:
        ob.hide_render = saved_hide.get(ob.name, ob.hide_render)

    # post-process (debug overlay, masks, fg mask, shield color check) with system python+PIL
    res = subprocess.run(['/usr/bin/python3', os.path.abspath(__file__), '--post', POST_DATA])
    print(f'[lounge] post-process exit={res.returncode}')


if HAS_BPY:
    main()
