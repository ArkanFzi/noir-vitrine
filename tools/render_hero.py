# Render hero-shot SF-26 #44 di dalam Maranello Brutalist Atrium untuk noir-vitrine.
#
# Menggantikan terowongan angin lama dengan galeri arsitektur Maranello:
#   - Dinding beton ekspos brutalist (PBR prosedural + panel seam + tie-rod)
#   - Sisi kanan kisi vertikal beton & kaca atrium (pantulan tipis + bayangan matahari)
#   - Lantai batu basal gelap terpoles (refleksi bersih tanpa kisi/teks)
#   - Relief perisai Scuderia Ferrari perunggu 3D (carved from hero-logo.png)
#   - Kurva streamline CFD ultra-tipis dan elegan
#   - 4 preset pencahayaan dinamis: morning, afternoon, golden, night
#
# Dipanggil headless:
#   VITRINE_PHASE=all blender --background --python tools/render_hero.py
#   VITRINE_PHASE=golden VITRINE_SAMPLES=32 blender --background --python tools/render_hero.py
import json
import math
import os
import random
import shutil
import subprocess
import sys

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

SRC = os.environ.get(
    'VITRINE_SRC',
    os.path.expanduser('~/.local/share/noir-vitrine/assets/sf26/scene.gltf'),
)
HELMET_ASSET_DIR = os.path.expanduser('~/.local/share/noir-vitrine/assets/helmet')
LOGO_SRC = os.environ.get(
    'VITRINE_LOGO',
    os.path.expanduser('~/.local/share/noir-vitrine/frames/hero-logo.png'),
)
FRAMES_DIR = os.environ.get(
    'VITRINE_FRAMES_DIR',
    os.path.expanduser('~/.local/share/noir-vitrine/frames'),
)
OUT = os.environ.get('VITRINE_OUT', os.path.join(FRAMES_DIR, 'hero.png'))
DEPTH = os.environ.get('VITRINE_DEPTH', os.path.join(FRAMES_DIR, 'hero-depth.png'))
LINES = os.environ.get('VITRINE_LINES', os.path.join(FRAMES_DIR, 'hero-lines.png'))
WALL_MICRO = os.environ.get('VITRINE_WALL_MICRO', os.path.join(FRAMES_DIR, 'wall-micro.png'))
OUTDOOR_MASK = os.environ.get('VITRINE_OUTDOOR_MASK', os.path.join(FRAMES_DIR, 'outdoor-mask.png'))
META_OUT = os.environ.get('VITRINE_META', os.path.join(FRAMES_DIR, 'atrium-meta.json'))

PHASE_REQ = os.environ.get('VITRINE_PHASE', 'all').lower()
W = int(os.environ.get('VITRINE_W', '1958'))
H = int(os.environ.get('VITRINE_H', '1102'))
SSAA = int(os.environ.get('VITRINE_SSAA', '2'))
W_RNDR = W * SSAA
H_RNDR = H * SSAA
SAMPLES = int(os.environ.get('VITRINE_SAMPLES', '56'))

# Kamera 3/4 depan-kiri memandang ke kanan-belakang: mobil di tengah-kanan,
# kisi kaca atrium di sisi kanan, dan dinding beton kiri lapang untuk lirik.
CAM_LOC = [float(v) for v in os.environ.get('VITRINE_CAM', '-3.35,-6.45,1.72').split(',')]
CAM_TGT = [float(v) for v in os.environ.get('VITRINE_LOOK', '-0.48,1.10,0.68').split(',')]
LENS = float(os.environ.get('VITRINE_LENS', '35'))

os.makedirs(FRAMES_DIR, exist_ok=True)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
os.makedirs(os.path.dirname(DEPTH), exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=SRC)
bpy.context.view_layer.update()

meshes = [o for o in bpy.data.objects if o.type == 'MESH']
if not meshes:
    sys.exit(f'{SRC} tidak menghasilkan object MESH apa pun')

# Haluskan normal & subdivisi ringan bodi/sirip belakang #44 serta interpolasi Cubic pada tekstur livery glTF
for o in meshes:
    o.data.polygons.foreach_set('use_smooth', [True] * len(o.data.polygons))
    if o.name in ('Object_26', 'Object_5', 'Object_27'):
        sub = o.modifiers.new('SubsurfAA', 'SUBSURF')
        sub.levels = 1
        sub.render_levels = 1
        sub.boundary_smooth = 'PRESERVE_CORNERS'
for mat in bpy.data.materials:
    if mat.use_nodes:
        for node in mat.node_tree.nodes:
            if node.type == 'TEX_IMAGE':
                node.interpolation = 'Cubic'
bpy.context.view_layer.update()

lo = [math.inf] * 3
hi = [-math.inf] * 3
for o in meshes:
    for corner in o.bound_box:
        p = o.matrix_world @ Vector(corner)
        for i in range(3):
            lo[i] = min(lo[i], p[i])
            hi[i] = max(hi[i], p[i])
tinggi = hi[2] - lo[2]
tanah = lo[2]
PANJANG = hi[1] - lo[1]
print(f'bbox {hi[0]-lo[0]:.2f} x {PANJANG:.2f} x {tinggi:.2f} m, tanah z={tanah:.3f}')


def link(o):
    bpy.context.scene.collection.objects.link(o)
    return o


def box(nama, size, lokasi, material, rot=(0, 0, 0)):
    d = bpy.data.meshes.new(nama)
    x, y, z = [s / 2 for s in size]
    v = [
        (-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z),
        (-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z),
    ]
    d.from_pydata(
        v,
        [],
        [
            (0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1),
            (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0),
        ],
    )
    d.update()
    o = link(bpy.data.objects.new(nama, d))
    o.location = lokasi
    o.rotation_euler = rot
    o.data.materials.append(material)
    return o


def make_basalt_floor_mat():
    """Lantai batu basal gelap terpoles: tile besar dengan nat tipis + roughness ~0.18-0.27."""
    m = bpy.data.materials.new('basalt_floor')
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()

    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Metallic'].default_value = 0.0
    if 'Coat Weight' in bsdf.inputs:
        bsdf.inputs['Coat Weight'].default_value = 0.30
        bsdf.inputs['Coat Roughness'].default_value = 0.14
    if 'Specular IOR Level' in bsdf.inputs:
        bsdf.inputs['Specular IOR Level'].default_value = 0.65

    texcoord = nt.nodes.new('ShaderNodeTexCoord')

    # Grid slab batu basal 1.35m x 1.35m
    brick = nt.nodes.new('ShaderNodeTexBrick')
    brick.offset = 0.0
    brick.inputs['Scale'].default_value = 1.45
    brick.inputs['Mortar Size'].default_value = 0.0045
    brick.inputs['Mortar Smooth'].default_value = 0.35
    brick.inputs['Color1'].default_value = (0.017, 0.018, 0.020, 1.0)
    brick.inputs['Color2'].default_value = (0.022, 0.023, 0.025, 1.0)
    brick.inputs['Mortar'].default_value = (0.008, 0.008, 0.010, 1.0)
    nt.links.new(texcoord.outputs['Object'], brick.inputs['Vector'])

    # Variasi mikro batu basal (albedo & roughness)
    noise_macro = nt.nodes.new('ShaderNodeTexNoise')
    noise_macro.inputs['Scale'].default_value = 3.2
    noise_macro.inputs['Detail'].default_value = 6.0
    noise_macro.inputs['Roughness'].default_value = 0.58
    nt.links.new(texcoord.outputs['Object'], noise_macro.inputs['Vector'])

    noise_micro = nt.nodes.new('ShaderNodeTexNoise')
    noise_micro.inputs['Scale'].default_value = 28.0
    noise_micro.inputs['Detail'].default_value = 8.0
    nt.links.new(texcoord.outputs['Object'], noise_micro.inputs['Vector'])

    mix_col = nt.nodes.new('ShaderNodeMix')
    mix_col.data_type = 'RGBA'
    mix_col.blend_type = 'MULTIPLY'
    mix_col.inputs['Factor'].default_value = 0.35
    nt.links.new(brick.outputs['Color'], mix_col.inputs[6])
    nt.links.new(noise_macro.outputs['Color'], mix_col.inputs[7])
    nt.links.new(mix_col.outputs[2], bsdf.inputs['Base Color'])

    # Roughness 0.18..0.25 untuk refleksi mobil dan jendela yang jelas di lantai batu basal gelap
    ramp_r = nt.nodes.new('ShaderNodeMapRange')
    ramp_r.inputs['From Min'].default_value = 0.30
    ramp_r.inputs['From Max'].default_value = 0.72
    ramp_r.inputs['To Min'].default_value = 0.18
    ramp_r.inputs['To Max'].default_value = 0.25
    nt.links.new(noise_macro.outputs['Fac'], ramp_r.inputs['Value'])
    nt.links.new(ramp_r.outputs['Result'], bsdf.inputs['Roughness'])

    # Bump halus nat slab + pori batu
    mix_b = nt.nodes.new('ShaderNodeMix')
    mix_b.data_type = 'FLOAT'
    mix_b.inputs['Factor'].default_value = 0.22
    nt.links.new(brick.outputs['Fac'], mix_b.inputs[2])
    nt.links.new(noise_micro.outputs['Fac'], mix_b.inputs[3])

    bump = nt.nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = 0.08
    bump.inputs['Distance'].default_value = 0.004
    nt.links.new(mix_b.outputs[0], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])

    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return m


def make_concrete_mat(
    name='exposed_concrete',
    tone=(0.118, 0.110, 0.102),
    rough_lo=0.66,
    rough_hi=0.86,
    add_ao=False,
    tie_rods=False,
    seam_shift_x=0.0,
    seam_scale=0.85,
    brick_w=1.6,
    row_h=0.95,
    mortar_mul=0.84,
    mortar_smooth=0.90,
    brick_bump_mix=0.72,
    bump_strength=0.34,
    ao_min=0.58,
    ao_fac=0.52,
):
    """Beton ekspos brutalist bertekstur halus: panel seam terkontrol + pori mikro + AO lipatan."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()

    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Metallic'].default_value = 0.0

    texcoord = nt.nodes.new('ShaderNodeTexCoord')

    # Geser UV panel beton agar sambungan vertikal tidak membelah teks kiri maupun tengah perisai
    map_brick = nt.nodes.new('ShaderNodeMapping')
    map_brick.inputs['Location'].default_value = (seam_shift_x, 0.0, 0.14)
    nt.links.new(texcoord.outputs['Object'], map_brick.inputs['Vector'])

    brick = nt.nodes.new('ShaderNodeTexBrick')
    brick.offset = 0.0
    brick.inputs['Scale'].default_value = seam_scale
    brick.inputs['Brick Width'].default_value = brick_w
    brick.inputs['Row Height'].default_value = row_h
    brick.inputs['Mortar Size'].default_value = 0.009
    brick.inputs['Mortar Smooth'].default_value = mortar_smooth
    brick.inputs['Color1'].default_value = (*tone, 1.0)
    brick.inputs['Color2'].default_value = (tone[0] * 0.94, tone[1] * 0.94, tone[2] * 0.95, 1.0)
    brick.inputs['Mortar'].default_value = (tone[0] * mortar_mul, tone[1] * (mortar_mul - 0.01), tone[2] * mortar_mul, 1.0)
    nt.links.new(map_brick.outputs['Vector'], brick.inputs['Vector'])

    noise_a = nt.nodes.new('ShaderNodeTexNoise')
    noise_a.inputs['Scale'].default_value = 2.6
    noise_a.inputs['Detail'].default_value = 8.0
    noise_a.inputs['Roughness'].default_value = 0.65
    nt.links.new(texcoord.outputs['Object'], noise_a.inputs['Vector'])

    noise_b = nt.nodes.new('ShaderNodeTexNoise')
    noise_b.inputs['Scale'].default_value = 28.0
    noise_b.inputs['Detail'].default_value = 12.0
    noise_b.inputs['Roughness'].default_value = 0.78
    nt.links.new(texcoord.outputs['Object'], noise_b.inputs['Vector'])

    ramp_a = nt.nodes.new('ShaderNodeMapRange')
    ramp_a.inputs['From Min'].default_value = 0.25
    ramp_a.inputs['From Max'].default_value = 0.75
    ramp_a.inputs['To Min'].default_value = 0.80
    ramp_a.inputs['To Max'].default_value = 1.18
    nt.links.new(noise_a.outputs['Fac'], ramp_a.inputs['Value'])

    mix_col = nt.nodes.new('ShaderNodeMix')
    mix_col.data_type = 'RGBA'
    mix_col.blend_type = 'MULTIPLY'
    mix_col.inputs['Factor'].default_value = 0.62
    nt.links.new(brick.outputs['Color'], mix_col.inputs[6])
    nt.links.new(ramp_a.outputs['Result'], mix_col.inputs[7])
    col_sock = mix_col.outputs[2]
    height_sock = noise_b.outputs['Fac']

    if tie_rods:
        # Pola titik tie-rod cor arsitektural di setiap panel beton
        map_tr = nt.nodes.new('ShaderNodeMapping')
        map_tr.inputs['Scale'].default_value = (1.06, 1.0, 1.78)
        nt.links.new(texcoord.outputs['Object'], map_tr.inputs['Vector'])
        vor = nt.nodes.new('ShaderNodeTexVoronoi')
        vor.feature = 'F1'
        vor.inputs['Scale'].default_value = 1.0
        vor.inputs['Randomness'].default_value = 0.0
        nt.links.new(map_tr.outputs['Vector'], vor.inputs['Vector'])

        tr_hole = nt.nodes.new('ShaderNodeMapRange')
        tr_hole.inputs['From Min'].default_value = 0.025
        tr_hole.inputs['From Max'].default_value = 0.052
        tr_hole.inputs['To Min'].default_value = 0.42
        tr_hole.inputs['To Max'].default_value = 1.0
        nt.links.new(vor.outputs['Distance'], tr_hole.inputs['Value'])

        mix_tr = nt.nodes.new('ShaderNodeMix')
        mix_tr.data_type = 'RGBA'
        mix_tr.blend_type = 'MULTIPLY'
        mix_tr.inputs['Factor'].default_value = 0.78
        nt.links.new(col_sock, mix_tr.inputs[6])
        nt.links.new(tr_hole.outputs['Result'], mix_tr.inputs[7])
        col_sock = mix_tr.outputs[2]

        mix_h_tr = nt.nodes.new('ShaderNodeMix')
        mix_h_tr.data_type = 'FLOAT'
        mix_h_tr.inputs['Factor'].default_value = 0.42
        nt.links.new(height_sock, mix_h_tr.inputs[2])
        nt.links.new(tr_hole.outputs['Result'], mix_h_tr.inputs[3])
        height_sock = mix_h_tr.outputs[0]

    if add_ao:
        # AO vertikal lantai-dinding + contact AO Cycles di balik perisai & lipatan panel
        sep_w = nt.nodes.new('ShaderNodeSeparateXYZ')
        nt.links.new(texcoord.outputs['Generated'], sep_w.inputs['Vector'])
        ao_ramp = nt.nodes.new('ShaderNodeValToRGB')
        ao_ramp.color_ramp.elements[0].position = 0.0
        ao_ramp.color_ramp.elements[0].color = (0.36, 0.36, 0.38, 1.0)
        e_mid = ao_ramp.color_ramp.elements.new(0.16)
        e_mid.color = (1.0, 1.0, 1.0, 1.0)
        e_top = ao_ramp.color_ramp.elements.new(0.84)
        e_top.color = (1.0, 1.0, 1.0, 1.0)
        ao_ramp.color_ramp.elements[-1].position = 1.0
        ao_ramp.color_ramp.elements[-1].color = (0.50, 0.50, 0.52, 1.0)
        nt.links.new(sep_w.outputs['Z'], ao_ramp.inputs['Fac'])

        mix_ao = nt.nodes.new('ShaderNodeMix')
        mix_ao.data_type = 'RGBA'
        mix_ao.blend_type = 'MULTIPLY'
        mix_ao.inputs['Factor'].default_value = 0.90
        nt.links.new(col_sock, mix_ao.inputs[6])
        nt.links.new(ao_ramp.outputs['Color'], mix_ao.inputs[7])

        # Cycles Ambient Occlusion node untuk contact shadow nyata di belakang perisai Ferrari
        cyc_ao = nt.nodes.new('ShaderNodeAmbientOcclusion')
        cyc_ao.samples = 8
        cyc_ao.inputs['Distance'].default_value = 0.34
        nt.links.new(mix_ao.outputs[2], cyc_ao.inputs['Color'])

        ao_dark = nt.nodes.new('ShaderNodeMapRange')
        ao_dark.inputs['From Min'].default_value = 0.15
        ao_dark.inputs['From Max'].default_value = 0.98
        ao_dark.inputs['To Min'].default_value = ao_min
        ao_dark.inputs['To Max'].default_value = 1.0
        nt.links.new(cyc_ao.outputs['AO'], ao_dark.inputs['Value'])

        mix_contact = nt.nodes.new('ShaderNodeMix')
        mix_contact.data_type = 'RGBA'
        mix_contact.blend_type = 'MULTIPLY'
        mix_contact.inputs['Factor'].default_value = ao_fac
        nt.links.new(mix_ao.outputs[2], mix_contact.inputs[6])
        nt.links.new(ao_dark.outputs['Result'], mix_contact.inputs[7])
        nt.links.new(mix_contact.outputs[2], bsdf.inputs['Base Color'])
    else:
        nt.links.new(col_sock, bsdf.inputs['Base Color'])

    ramp_r = nt.nodes.new('ShaderNodeMapRange')
    ramp_r.inputs['From Min'].default_value = 0.25
    ramp_r.inputs['From Max'].default_value = 0.75
    ramp_r.inputs['To Min'].default_value = rough_lo
    ramp_r.inputs['To Max'].default_value = rough_hi
    nt.links.new(noise_b.outputs['Fac'], ramp_r.inputs['Value'])
    nt.links.new(ramp_r.outputs['Result'], bsdf.inputs['Roughness'])

    mix_b = nt.nodes.new('ShaderNodeMix')
    mix_b.data_type = 'FLOAT'
    mix_b.inputs['Factor'].default_value = brick_bump_mix
    nt.links.new(brick.outputs['Fac'], mix_b.inputs[2])
    nt.links.new(height_sock, mix_b.inputs[3])

    bump = nt.nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = bump_strength
    bump.inputs['Distance'].default_value = 0.011
    nt.links.new(mix_b.outputs[0], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])

    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return m


def make_anodized_bronze_mat(name='anodized_bronze', tint=(0.145, 0.098, 0.056), metallic=0.86, rough=0.28):
    """Logam brushed bronze / titanium teranodisasi hangat untuk vitrine, reveal, dan cincin turntable."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Metallic'].default_value = metallic
    bsdf.inputs['Base Color'].default_value = (*tint, 1.0)
    tc = nt.nodes.new('ShaderNodeTexCoord')
    wave = nt.nodes.new('ShaderNodeTexWave')
    wave.wave_type = 'BANDS'
    wave.bands_direction = 'X'
    wave.inputs['Scale'].default_value = 95.0
    wave.inputs['Distortion'].default_value = 1.5
    nt.links.new(tc.outputs['Object'], wave.inputs['Vector'])
    mr = nt.nodes.new('ShaderNodeMapRange')
    mr.inputs['To Min'].default_value = max(0.08, rough - 0.06)
    mr.inputs['To Max'].default_value = min(0.75, rough + 0.08)
    nt.links.new(wave.outputs['Fac'], mr.inputs['Value'])
    nt.links.new(mr.outputs['Result'], bsdf.inputs['Roughness'])
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return m


def make_carbon_weave_mat(name='matte_carbon'):
    """Serat karbon tenun twill matte untuk gantri pit-lane & setir/helm di dalam vitrine."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Metallic'].default_value = 0.08
    tc = nt.nodes.new('ShaderNodeTexCoord')
    wave = nt.nodes.new('ShaderNodeTexWave')
    wave.bands_direction = 'DIAGONAL'
    wave.inputs['Scale'].default_value = 42.0
    nt.links.new(tc.outputs['Object'], wave.inputs['Vector'])
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].color = (0.014, 0.015, 0.018, 1.0)
    ramp.color_ramp.elements[1].color = (0.032, 0.034, 0.038, 1.0)
    nt.links.new(wave.outputs['Fac'], ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], bsdf.inputs['Base Color'])
    mr = nt.nodes.new('ShaderNodeMapRange')
    mr.inputs['To Min'].default_value = 0.26
    mr.inputs['To Max'].default_value = 0.42
    nt.links.new(wave.outputs['Fac'], mr.inputs['Value'])
    nt.links.new(mr.outputs['Result'], bsdf.inputs['Roughness'])
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return m


def make_emissive_mat(name, color, strength):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (*color, 1.0)
    em.inputs['Strength'].default_value = strength
    nt.links.new(em.outputs['Emission'], out.inputs['Surface'])
    return m, em


def make_atrium_glass_mat():
    """Kaca atrium dengan kurva Fresnel (1 - |N·V|)^3 & architectural dark tint agar bebas efek objek ganda."""
    m = bpy.data.materials.new('atrium_glass')
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()

    out = nt.nodes.new('ShaderNodeOutputMaterial')
    transp = nt.nodes.new('ShaderNodeBsdfTransparent')
    transp.inputs['Color'].default_value = (0.88, 0.90, 0.93, 1.0)

    glossy = nt.nodes.new('ShaderNodeBsdfGlossy')
    glossy.inputs['Color'].default_value = (0.36, 0.38, 0.43, 1.0)
    glossy.inputs['Roughness'].default_value = 0.018

    geom = nt.nodes.new('ShaderNodeNewGeometry')
    dot_nv = nt.nodes.new('ShaderNodeVectorMath')
    dot_nv.operation = 'DOT_PRODUCT'
    nt.links.new(geom.outputs['Normal'], dot_nv.inputs[0])
    nt.links.new(geom.outputs['Incoming'], dot_nv.inputs[1])

    abs_nv = nt.nodes.new('ShaderNodeMath')
    abs_nv.operation = 'ABSOLUTE'
    nt.links.new(dot_nv.outputs['Value'], abs_nv.inputs[0])

    one_minus = nt.nodes.new('ShaderNodeMath')
    one_minus.operation = 'SUBTRACT'
    one_minus.inputs[0].default_value = 1.0
    nt.links.new(abs_nv.outputs['Value'], one_minus.inputs[1])

    pow_fr = nt.nodes.new('ShaderNodeMath')
    pow_fr.operation = 'POWER'
    pow_fr.use_clamp = True
    nt.links.new(one_minus.outputs['Value'], pow_fr.inputs[0])
    pow_fr.inputs[1].default_value = 3.0

    refl_rng = nt.nodes.new('ShaderNodeMapRange')
    refl_rng.clamp = True
    refl_rng.inputs['From Min'].default_value = 0.0
    refl_rng.inputs['From Max'].default_value = 1.0
    refl_rng.inputs['To Min'].default_value = 0.06
    refl_rng.inputs['To Max'].default_value = 0.16
    nt.links.new(pow_fr.outputs['Value'], refl_rng.inputs['Value'])

    lp = nt.nodes.new('ShaderNodeLightPath')
    mix_cam = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(refl_rng.outputs['Result'], mix_cam.inputs['Fac'])
    nt.links.new(transp.outputs['BSDF'], mix_cam.inputs[1])
    nt.links.new(glossy.outputs['BSDF'], mix_cam.inputs[2])

    mix_sh = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(lp.outputs['Is Shadow Ray'], mix_sh.inputs['Fac'])
    nt.links.new(mix_cam.outputs['Shader'], mix_sh.inputs[1])
    nt.links.new(transp.outputs['BSDF'], mix_sh.inputs[2])

    nt.links.new(mix_sh.outputs['Shader'], out.inputs['Surface'])
    return m, transp, glossy, refl_rng


def _bilinear_resize(arr, new_h, new_w):
    """Bilinear smooth resize murni NumPy tanpa PIL."""
    oh, ow = arr.shape[:2]
    y = np.linspace(0, oh - 1, new_h, dtype=np.float32)
    x = np.linspace(0, ow - 1, new_w, dtype=np.float32)
    y0 = np.floor(y).astype(np.int32)
    x0 = np.floor(x).astype(np.int32)
    y1 = np.minimum(y0 + 1, oh - 1)
    x1 = np.minimum(x0 + 1, ow - 1)
    wy = (y - y0)[:, None, None]
    wx = (x - x0)[None, :, None]
    return (
        arr[y0[:, None], x0[None, :]] * (1.0 - wy) * (1.0 - wx) +
        arr[y0[:, None], x1[None, :]] * (1.0 - wy) * wx +
        arr[y1[:, None], x0[None, :]] * wy * (1.0 - wx) +
        arr[y1[:, None], x1[None, :]] * wy * wx
    )


def _box_blur(img, radius):
    """Box blur cepat berbasis padded shift NumPy."""
    out = img.copy()
    for r in range(1, radius + 1):
        p = np.pad(out, r, mode='edge')
        out = (
            p[r:-r, r:-r] +
            p[:-2 * r, r:-r] + p[2 * r:, r:-r] +
            p[r:-r, :-2 * r] + p[r:-r, 2 * r:]
        ) / 5.0
    return out


def make_bronze_mat(shield_img):
    """Shader Perisai Scuderia Ferrari 2-Material Tegas:
       - Pelat dasar perisai: warm matte stone-bronze #7D6D5B (metallic 0.15, roughness 0.85, Specular IOR 0.28)
       - Relief ukiran (Cavallino, S F, bar atas & bingkai): deep obsidian matte-satin black #11100F (metallic 0.25, roughness 0.62, Specular IOR 0.225)"""
    m = bpy.data.materials.new('carved_bronze_2tone')
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()

    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')

    texcoord = nt.nodes.new('ShaderNodeTexCoord')
    tex_map = nt.nodes.new('ShaderNodeTexImage')
    tex_map.image = shield_img
    tex_map.extension = 'EXTEND'
    nt.links.new(texcoord.outputs['UV'], tex_map.inputs['Vector'])

    sep_rgb = nt.nodes.new('ShaderNodeSeparateColor')
    nt.links.new(tex_map.outputs['Color'], sep_rgb.inputs['Color'])
    # R = height, G = cavity AO, B = obsidian motif mask (0=pelat #7D6D5B, 1=obsidian #11100F)

    mapping = nt.nodes.new('ShaderNodeMapping')
    mapping.inputs['Scale'].default_value = (1.0, 22.0, 22.0)
    nt.links.new(texcoord.outputs['Object'], mapping.inputs['Vector'])

    stone_grain = nt.nodes.new('ShaderNodeTexNoise')
    stone_grain.inputs['Scale'].default_value = 28.0
    stone_grain.inputs['Detail'].default_value = 10.0
    stone_grain.inputs['Roughness'].default_value = 0.72
    nt.links.new(mapping.outputs['Vector'], stone_grain.inputs['Vector'])

    # Variasi pori batu halus (diredam pada bagian obsidian agar hitam tetap pekat)
    ramp_b = nt.nodes.new('ShaderNodeMapRange')
    ramp_b.inputs['From Min'].default_value = 0.25
    ramp_b.inputs['From Max'].default_value = 0.75
    ramp_b.inputs['To Min'].default_value = 0.88
    ramp_b.inputs['To Max'].default_value = 1.12
    nt.links.new(stone_grain.outputs['Fac'], ramp_b.inputs['Value'])

    rng_grf = nt.nodes.new('ShaderNodeMapRange')
    rng_grf.inputs['From Min'].default_value = 0.0
    rng_grf.inputs['From Max'].default_value = 1.0
    rng_grf.inputs['To Min'].default_value = 0.30
    rng_grf.inputs['To Max'].default_value = 0.08
    nt.links.new(sep_rgb.outputs['Blue'], rng_grf.inputs['Value'])

    # Pelat dasar: #7D6D5B sRGB -> (0.205, 0.149, 0.102) lin
    # Ukiran relief (kuda, S F, bar atas, bingkai): deep obsidian #0E0E0E-#11100F -> (0.0022, 0.0022, 0.0022) lin
    mix_base = nt.nodes.new('ShaderNodeMix')
    mix_base.data_type = 'RGBA'
    mix_base.inputs[6].default_value = (0.205, 0.149, 0.102, 1.0)
    mix_base.inputs[7].default_value = (0.0022, 0.0022, 0.0022, 1.0)
    nt.links.new(sep_rgb.outputs['Blue'], mix_base.inputs['Factor'])

    mix_grain = nt.nodes.new('ShaderNodeMix')
    mix_grain.data_type = 'RGBA'
    mix_grain.blend_type = 'MULTIPLY'
    nt.links.new(rng_grf.outputs['Result'], mix_grain.inputs['Factor'])
    nt.links.new(mix_base.outputs[2], mix_grain.inputs[6])
    nt.links.new(ramp_b.outputs['Result'], mix_grain.inputs[7])

    mix_cav = nt.nodes.new('ShaderNodeMix')
    mix_cav.data_type = 'RGBA'
    mix_cav.blend_type = 'MULTIPLY'
    mix_cav.inputs['Factor'].default_value = 0.55
    nt.links.new(mix_grain.outputs[2], mix_cav.inputs[6])
    nt.links.new(sep_rgb.outputs['Green'], mix_cav.inputs[7])

    cyc_ao = nt.nodes.new('ShaderNodeAmbientOcclusion')
    cyc_ao.samples = 8
    cyc_ao.inputs['Distance'].default_value = 0.045
    nt.links.new(mix_cav.outputs[2], cyc_ao.inputs['Color'])

    ao_rng = nt.nodes.new('ShaderNodeMapRange')
    ao_rng.inputs['From Min'].default_value = 0.15
    ao_rng.inputs['From Max'].default_value = 0.98
    ao_rng.inputs['To Min'].default_value = 0.66
    ao_rng.inputs['To Max'].default_value = 1.0
    nt.links.new(cyc_ao.outputs['AO'], ao_rng.inputs['Value'])

    mix_final_col = nt.nodes.new('ShaderNodeMix')
    mix_final_col.data_type = 'RGBA'
    mix_final_col.blend_type = 'MULTIPLY'
    mix_final_col.inputs['Factor'].default_value = 0.45
    nt.links.new(mix_cav.outputs[2], mix_final_col.inputs[6])
    nt.links.new(ao_rng.outputs['Result'], mix_final_col.inputs[7])
    nt.links.new(mix_final_col.outputs[2], bsdf.inputs['Base Color'])

    # Metallic: pelat dasar 0.15 -> relief obsidian 0.25
    rng_met = nt.nodes.new('ShaderNodeMapRange')
    rng_met.inputs['From Min'].default_value = 0.0
    rng_met.inputs['From Max'].default_value = 1.0
    rng_met.inputs['To Min'].default_value = 0.15
    rng_met.inputs['To Max'].default_value = 0.25
    nt.links.new(sep_rgb.outputs['Blue'], rng_met.inputs['Value'])
    nt.links.new(rng_met.outputs['Result'], bsdf.inputs['Metallic'])

    # Roughness: pelat dasar matte berpori 0.85 -> relief obsidian 0.72 (bebas kilap cokelat di sorot lampu)
    rng_rgh = nt.nodes.new('ShaderNodeMapRange')
    rng_rgh.inputs['From Min'].default_value = 0.0
    rng_rgh.inputs['From Max'].default_value = 1.0
    rng_rgh.inputs['To Min'].default_value = 0.85
    rng_rgh.inputs['To Max'].default_value = 0.72
    nt.links.new(sep_rgb.outputs['Blue'], rng_rgh.inputs['Value'])
    nt.links.new(rng_rgh.outputs['Result'], bsdf.inputs['Roughness'])

    # Specular IOR Level: pelat dasar 0.28 -> relief obsidian 0.12 (tekan pantulan hangat spotlight agar kuda tetap hitam pekat)
    rng_spec = nt.nodes.new('ShaderNodeMapRange')
    rng_spec.inputs['From Min'].default_value = 0.0
    rng_spec.inputs['From Max'].default_value = 1.0
    rng_spec.inputs['To Min'].default_value = 0.28
    rng_spec.inputs['To Max'].default_value = 0.12
    nt.links.new(sep_rgb.outputs['Blue'], rng_spec.inputs['Value'])
    if 'Specular IOR Level' in bsdf.inputs:
        nt.links.new(rng_spec.outputs['Result'], bsdf.inputs['Specular IOR Level'])

    # Normal bump tajam dari relief heightmap + pori batu
    mix_bump = nt.nodes.new('ShaderNodeMix')
    mix_bump.data_type = 'FLOAT'
    mix_bump.inputs['Factor'].default_value = 0.10
    nt.links.new(sep_rgb.outputs['Red'], mix_bump.inputs[2])
    nt.links.new(stone_grain.outputs['Fac'], mix_bump.inputs[3])

    bump = nt.nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = 0.72
    bump.inputs['Distance'].default_value = 0.018
    nt.links.new(mix_bump.outputs[0], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])

    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return m


def build_carved_bronze_shield(logo_path, wall_y, center_x, center_z, width_m=1.84):
    """Bangun relief perisai Ferrari 3D stone-bronze beresolusi tinggi dengan S F & Kuda Jingkrak tajam."""
    img = bpy.data.images.load(logo_path, check_existing=True)
    iw, ih = img.size[0], img.size[1]
    raw = np.array(img.pixels[:], dtype=np.float32).reshape((ih, iw, 4))[::-1, :, :]

    # Deteksi goresan Cavallino sebelum upscale, lalu ganti area S F kiri/kanan dengan huruf serif simetris
    nat_a = raw[..., 3] > 0.45
    nat_lum = 0.2126 * raw[..., 0] + 0.7152 * raw[..., 1] + 0.0722 * raw[..., 2]
    nat_motif = np.clip((0.58 - nat_lum) / 0.26, 0.0, 1.0) * nat_a
    sf_cut_y = int(ih * 0.63)
    nat_motif[sf_cut_y:, :int(iw * 0.46)] = 0.0
    nat_motif[sf_cut_y:, int(iw * 0.54):] = 0.0
    # Tutup bintik highlight putih kecil di dalam siluet tubuh kuda (3x3 morphological closing) agar obsidian menyatu solid
    _hb = nat_motif > 0.35
    _pad = np.pad(_hb, 1)
    _dil = np.logical_or.reduce([_pad[dy:dy + ih, dx:dx + iw] for dy in range(3) for dx in range(3)])
    _pad_d = np.pad(_dil, 1, constant_values=True)
    _ero = np.logical_and.reduce([_pad_d[dy:dy + ih, dx:dx + iw] for dy in range(3) for dx in range(3)])
    nat_motif = np.where(_ero, np.maximum(nat_motif, 0.92), nat_motif) * nat_a

    # Upscale 6x (~1590x1356) + gabung mask serif S F simetris tajam tanpa terjepit ke sudut lancip bawah
    scale = 6
    hi_w, hi_h = iw * scale, ih * scale
    hi_raw = _bilinear_resize(raw, hi_h, hi_w)
    hi_motif = _bilinear_resize(nat_motif[..., None], hi_h, hi_w)[..., 0]
    hi_motif = np.clip((hi_motif - 0.16) / 0.52, 0.0, 1.0)
    hi_a = hi_raw[..., 3]
    hi_lum = 0.2126 * hi_raw[..., 0] + 0.7152 * hi_raw[..., 1] + 0.0722 * hi_raw[..., 2]
    hi_inside = hi_a > 0.45

    sf_asset = 'assets/crest-sf.png'
    if os.path.exists(sf_asset):
        sf_img = bpy.data.images.load(sf_asset, check_existing=True)
        sw, sh_px = sf_img.size[0], sf_img.size[1]
        sf_arr = np.array(sf_img.pixels[:], dtype=np.float32).reshape((sh_px, sw, 4))[::-1, :, 0]
        if (sh_px, sw) != (hi_h, hi_w):
            sf_arr = _bilinear_resize(sf_arr[..., None], hi_h, hi_w)[..., 0]
        hi_motif = np.maximum(hi_motif, np.clip((sf_arr - 0.22) / 0.55, 0.0, 1.0) * hi_inside)

    # Bingkai bevel luar tipis & hangat (hindari kesan garis hitam pekat mengelilingi perisai)
    dist_blur = _box_blur(hi_inside.astype(np.float32), 6)
    rim_band = hi_inside & (dist_blur < 0.78)
    inner_groove = hi_inside & (dist_blur >= 0.72) & (dist_blur < 0.80)

    # Bar tricolore atas sebagai garis horizontal bronze tegas
    top_band = np.zeros_like(hi_lum)
    top_h = int(hi_h * 0.168)
    top_band[:top_h, :] = hi_inside[:top_h, :] * np.clip((0.72 - hi_lum[:top_h, :]) / 0.30, 0.35, 1.0) * 0.78

    raised_mask = np.clip(np.maximum.reduce([rim_band.astype(np.float32) * 0.56, top_band, hi_motif]), 0.0, 1.0)
    raised_mask = np.where(inner_groove & (hi_motif < 0.30), raised_mask * 0.35, raised_mask)

    height_hi = 0.22 + raised_mask * 0.78
    height_smooth = _box_blur(height_hi, 1)
    surr = _box_blur(height_hi, 6)
    cavity = np.clip(1.0 - np.maximum(0.0, surr - height_hi) * 1.15, 0.68, 1.0)
    cavity = np.where(inner_groove & (hi_motif < 0.30), np.minimum(cavity, 0.86), cavity)

    # Mask obsidian penuh 1.0 untuk Kuda Jingkrak, S F, bar atas & garis bingkai luar tanpa bocor ke pelat dasar
    motif_obs = np.clip((hi_motif - 0.14) / 0.22, 0.0, 1.0)
    rim_obs = (hi_inside & (dist_blur < 0.76)).astype(np.float32)
    top_obs = np.zeros_like(hi_lum)
    top_obs[:top_h, :] = hi_inside[:top_h, :] * np.clip((0.68 - hi_lum[:top_h, :]) / 0.22, 0.0, 1.0)
    obsidian_mask = np.clip(np.maximum.reduce([rim_obs, top_obs, motif_obs]), 0.0, 1.0)

    tex_name = 'shield_maps_hires'
    if tex_name in bpy.data.images:
        bpy.data.images.remove(bpy.data.images[tex_name])
    sh_img = bpy.data.images.new(tex_name, width=hi_w, height=hi_h, alpha=False)
    rgba = np.ones((hi_h, hi_w, 4), dtype=np.float32)
    rgba[..., 0] = height_smooth[::-1, :]
    rgba[..., 1] = cavity[::-1, :]
    rgba[..., 2] = obsidian_mask[::-1, :]
    sh_img.pixels.foreach_set(rgba.ravel())
    sh_img.pack()

    # Geometri 3D beresolusi tinggi (gw=260) dengan S F serif + Kuda diekstrusi nyata
    gw = 260
    gh = max(48, int(round(gw * ih / iw)))
    arr_g = _bilinear_resize(raw, gh, gw)
    inside = arr_g[..., 3] > 0.42
    motif_g = _bilinear_resize(hi_motif[..., None], gh, gw)[..., 0] * inside

    rim_g = inside & (_box_blur(inside.astype(np.float32), 2) < 0.84)
    relief_g = _box_blur(np.maximum(rim_g.astype(np.float32) * 0.56, motif_g), 1)

    height_m = width_m * (gh / gw)
    depth_base = 0.036
    depth_relief = 0.032

    verts, faces, uvs = [], [], []
    front_idx = np.full((gh, gw), -1, dtype=np.int32)
    back_idx = np.full((gh, gw), -1, dtype=np.int32)

    active_node = np.zeros((gh, gw), dtype=bool)
    for y in range(gh - 1):
        for x in range(gw - 1):
            if inside[y:y + 2, x:x + 2].mean() >= 0.5:
                active_node[y:y + 2, x:x + 2] = True

    for y in range(gh):
        for x in range(gw):
            if not active_node[y, x]:
                continue
            u = x / (gw - 1)
            v = 1.0 - y / (gh - 1)
            wx = center_x + (u - 0.5) * width_m
            wz = center_z + (v - 0.5) * height_m
            rh = float(relief_g[y, x]) if inside[y, x] else 0.08
            wy_front = wall_y - (depth_base + rh * depth_relief)
            wy_back = wall_y + 0.008

            front_idx[y, x] = len(verts)
            verts.append((wx, wy_front, wz))
            uvs.append((u, v))

            back_idx[y, x] = len(verts)
            verts.append((wx, wy_back, wz))
            uvs.append((u, v))

    cell_active = np.zeros((gh - 1, gw - 1), dtype=bool)
    for y in range(gh - 1):
        for x in range(gw - 1):
            if (
                front_idx[y, x] >= 0 and front_idx[y, x + 1] >= 0 and
                front_idx[y + 1, x] >= 0 and front_idx[y + 1, x + 1] >= 0
            ):
                cell_active[y, x] = True
                faces.append((int(front_idx[y, x]), int(front_idx[y + 1, x]), int(front_idx[y + 1, x + 1]), int(front_idx[y, x + 1])))
                faces.append((int(back_idx[y, x]), int(back_idx[y, x + 1]), int(back_idx[y + 1, x + 1]), int(back_idx[y + 1, x])))

    for y in range(gh - 1):
        for x in range(gw - 1):
            if not cell_active[y, x]:
                continue
            if y == 0 or not cell_active[y - 1, x]:
                faces.append((int(front_idx[y, x]), int(front_idx[y, x + 1]), int(back_idx[y, x + 1]), int(back_idx[y, x])))
            if y == gh - 2 or not cell_active[y + 1, x]:
                faces.append((int(front_idx[y + 1, x + 1]), int(front_idx[y + 1, x]), int(back_idx[y + 1, x]), int(back_idx[y + 1, x + 1])))
            if x == 0 or not cell_active[y, x - 1]:
                faces.append((int(front_idx[y + 1, x]), int(front_idx[y, x]), int(back_idx[y, x]), int(back_idx[y + 1, x])))
            if x == gw - 2 or not cell_active[y, x + 1]:
                faces.append((int(front_idx[y, x + 1]), int(front_idx[y + 1, x + 1]), int(back_idx[y + 1, x + 1]), int(back_idx[y, x + 1])))

    me = bpy.data.meshes.new('ferrari_bronze_shield')
    me.from_pydata(verts, [], faces)
    me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))

    uv_layer = me.uv_layers.new(name='UVMap')
    for poly in me.polygons:
        for li in poly.loop_indices:
            vi = me.loops[li].vertex_index
            uv_layer.data[li].uv = uvs[vi]
    me.update()

    ob = link(bpy.data.objects.new('ferrari_bronze_shield', me))
    ob.data.materials.append(make_bronze_mat(sh_img))
    return ob


# --- Konstruksi Maranello Brutalist Atrium -----------------------------------
basalt_mat = make_basalt_floor_mat()
concrete_wall_mat = make_concrete_mat(
    'concrete_wall',
    tone=(0.132, 0.122, 0.112),
    rough_lo=0.66,
    rough_hi=0.90,
    add_ao=True,
    tie_rods=True,
    seam_shift_x=-0.28,
    seam_scale=0.72,
    brick_w=2.12,
    row_h=1.08,
    mortar_mul=0.85,
    mortar_smooth=0.92,
    brick_bump_mix=0.76,
    bump_strength=0.34,
    ao_min=0.58,
    ao_fac=0.52,
)
# Pilar beton-perunggu hangat (#2A241E -> lin 0.0232, 0.0176, 0.0129), roughness ~0.65 menangkap warm golden rim light
concrete_slat_mat = make_concrete_mat(
    'concrete_slat',
    tone=(0.0232, 0.0176, 0.0129),
    rough_lo=0.60,
    rough_hi=0.68,
    add_ao=False,
    tie_rods=False,
    seam_scale=0.50,
    mortar_mul=0.92,
)
mullion_mat = make_concrete_mat(
    'mullion_bronze',
    tone=(0.021, 0.016, 0.012),
    rough_lo=0.45,
    rough_hi=0.58,
    add_ao=False,
    tie_rods=False,
    seam_scale=0.50,
    mortar_mul=0.92,
)
glass_mat, glass_transp_node, glass_glossy_node, glass_refl_rng = make_atrium_glass_mat()

# Sudut dinding kaca atrium kanan (miring 15 deg mendekat ke dinding belakang agar memantulkan #44 merah & nomor 44 di kaca kanan)
WALL_Y = 7.60
ROOM_H = 5.45
ATRIUM_TILT = math.radians(15.0)
ATRIUM_X0 = 3.95  # x di y = 0


def atrium_x(y):
    return ATRIUM_X0 - y * math.tan(ATRIUM_TILT)


# Lantai batu basal bersih — berakhir tepat mengikuti garis miring kaca atrium kanan
d_fl = bpy.data.meshes.new('basalt_lantai')
d_fl.from_pydata(
    [
        (-14, -14, 0),
        (atrium_x(-14) + 0.15, -14, 0),
        (atrium_x(12) + 0.15, 12, 0),
        (-14, 12, 0),
    ],
    [],
    [(0, 1, 2, 3)],
)
d_fl.update()
fl_obj = link(bpy.data.objects.new('basalt_lantai', d_fl))
fl_obj.location = (0, 0, tanah)
fl_obj.data.materials.append(basalt_mat)

# Dinding belakang beton ekspos
box('dinding_belakang', (17.5, 0.35, ROOM_H + 1.4), (-4.5, WALL_Y + 0.175, tanah + (ROOM_H + 1.4) / 2), concrete_wall_mat)

# Dinding penutup kiri
box('dinding_kiri', (0.35, 28.0, ROOM_H + 1.4), (-10.8, -4.0, tanah + (ROOM_H + 1.4) / 2), concrete_wall_mat)

# Plafon utama meruncing mengikuti garis dinding kaca 15 deg (tidak menjorok keluar memblokir sinar dinding kanan)
# + soffit kanopi kiri menaungi blok lirik dari cahaya langsung sementara perisai & dinding kanan tersapu diagonal
d_plaf = bpy.data.meshes.new('plafon_utama')
plaf_z0, plaf_z1 = tanah + 4.18, tanah + 4.52
plaf_pts = [
    (-11.5, -13.75, plaf_z0), (atrium_x(-13.75), -13.75, plaf_z0),
    (atrium_x(5.25), 5.25, plaf_z0), (-11.5, 5.25, plaf_z0),
    (-11.5, -13.75, plaf_z1), (atrium_x(-13.75), -13.75, plaf_z1),
    (atrium_x(5.25), 5.25, plaf_z1), (-11.5, 5.25, plaf_z1),
]
d_plaf.from_pydata(
    plaf_pts,
    [],
    [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)],
)
d_plaf.update()
plaf_obj = link(bpy.data.objects.new('plafon_utama', d_plaf))
plaf_obj.data.materials.append(concrete_wall_mat)

# Kanopi atas bersih tanpa menjorok berat di frame kiri + penyekat diagonal ruang baca/lirik tetap teduh (cool shadow)
box('fascia_langit', (11.2, 0.38, 0.85), (-5.85, 5.30, tanah + 4.02), concrete_slat_mat)
box('canopy_lyric_shade', (9.2, 3.20, 0.40), (-5.80, 6.20, tanah + 4.48), concrete_wall_mat)
box('lintel_atrium', (0.45, 24.0, 0.90), (atrium_x(-2.0), -2.0, tanah + 4.92), concrete_slat_mat, rot=(0, 0, ATRIUM_TILT))

# Baffle shading arsitektural atas luar-frame (y < 5.6, z > 2.75) menggeser batas bayangan diagonal ke kanan perisai
# agar seluruh WALL_LYRIC_RECT kiri berada di cool shadow sementara sisi kanan & tepi kanan perisai tersapu matahari
baffle_roof = box('upper_sun_baffle', (0.36, 10.6, 2.75), (atrium_x(0.45) + 0.14, 0.45, tanah + 4.12), concrete_slat_mat, rot=(0, 0, ATRIUM_TILT))
baffle_roof.visible_camera = False

# Pier solid di kanan-depan luar frame (y < -0.35)
box('right_fore_pier', (0.45, 13.5, ROOM_H + 1.2), (atrium_x(-7.1), -7.10, tanah + (ROOM_H + 1.2) / 2), concrete_slat_mat, rot=(0, 0, ATRIUM_TILT))

# Kaca frameless minimalis: hanya 2 mullion baja tipis (tanpa palang horizontal) agar vista eksterior & pantulan #44 mulus
def build_frameless_glazing():
    """Minimalist structural floor-to-ceiling low-iron glass dengan 2 mullion ramping."""
    for idx_m, sy in enumerate((5.05, 1.55)):
        mul = box(
            f'atrium_mullion_{idx_m:02d}',
            (0.095, 0.052, ROOM_H),
            (atrium_x(sy) + 0.03, sy, tanah + ROOM_H / 2),
            mullion_mat,
            rot=(0, 0, ATRIUM_TILT),
        )
        bv = mul.modifiers.new('MullionBevel', 'BEVEL')
        bv.width = 0.008
        bv.segments = 2

    # Ambang bawah & atas tipis menjaga kaca menempel rapi ke basalt lantai & plafon
    for ch_name, ch_z in (('glazing_sill_channel', tanah + 0.015), ('glazing_head_channel', tanah + 3.12)):
        box(ch_name, (0.11, 9.20, 0.032), (atrium_x(3.60) + 0.03, 3.60, ch_z), mullion_mat, rot=(0, 0, ATRIUM_TILT))


build_frameless_glazing()

# Kaca curtain wall sepanjang sudut 15 deg (memantulkan merah #44, sayap & nomor 44 secara optik nyata!)
d_gl = bpy.data.meshes.new('atrium_glass_wall')
d_gl.from_pydata(
    [
        (atrium_x(-0.45) + 0.08, -0.45, tanah),
        (atrium_x(WALL_Y + 0.1) + 0.08, WALL_Y + 0.1, tanah),
        (atrium_x(WALL_Y + 0.1) + 0.08, WALL_Y + 0.1, tanah + ROOM_H),
        (atrium_x(-0.45) + 0.08, -0.45, tanah + ROOM_H),
    ],
    [],
    [(0, 1, 2, 3)],
)
d_gl.update()
gl_obj = link(bpy.data.objects.new('atrium_glass_wall', d_gl))
gl_obj.data.materials.append(glass_mat)

# Exterior sunlit vista prosedural lembut di luar jendela (tanpa tepi poligon tajam):
# langit keemasan -> horizon kabut hangat -> kontur perbukitan jauh ber-blur halus
ext_sky = bpy.data.materials.new('exterior_sky_backdrop')
ext_sky.use_nodes = True
es_nt = ext_sky.node_tree
es_nt.nodes.clear()
es_tc = es_nt.nodes.new('ShaderNodeTexCoord')
es_sep = es_nt.nodes.new('ShaderNodeSeparateXYZ')

es_noise = es_nt.nodes.new('ShaderNodeTexNoise')
es_noise.inputs['Scale'].default_value = 3.2
es_noise.inputs['Detail'].default_value = 3.0
es_noise.inputs['Roughness'].default_value = 0.45
es_nt.links.new(es_tc.outputs['Generated'], es_noise.inputs['Vector'])

es_n_mul = es_nt.nodes.new('ShaderNodeMath')
es_n_mul.operation = 'MULTIPLY'
es_n_mul.inputs[1].default_value = 0.085
es_nt.links.new(es_noise.outputs['Fac'], es_n_mul.inputs[0])

es_z_add = es_nt.nodes.new('ShaderNodeMath')
es_z_add.operation = 'ADD'
es_nt.links.new(es_sep.outputs['Z'], es_z_add.inputs[0])
es_nt.links.new(es_n_mul.outputs['Value'], es_z_add.inputs[1])

es_ramp = es_nt.nodes.new('ShaderNodeValToRGB')
es_ramp.color_ramp.interpolation = 'B_SPLINE'
es_ramp.color_ramp.elements[0].position = 0.14
es_ramp.color_ramp.elements[0].color = (0.20, 0.13, 0.08, 1.0)
e_haze = es_ramp.color_ramp.elements.new(0.20)
e_haze.color = (0.68, 0.44, 0.24, 1.0)
e_hor = es_ramp.color_ramp.elements.new(0.27)
e_hor.color = (1.0, 0.74, 0.40, 1.0)
es_ramp.color_ramp.elements[-1].position = 0.44
es_ramp.color_ramp.elements[-1].color = (1.0, 0.88, 0.66, 1.0)
es_nt.links.new(es_tc.outputs['Generated'], es_sep.inputs['Vector'])
es_nt.links.new(es_z_add.outputs['Value'], es_ramp.inputs['Fac'])

es_em = es_nt.nodes.new('ShaderNodeEmission')
es_em.inputs['Strength'].default_value = 2.6
es_out = es_nt.nodes.new('ShaderNodeOutputMaterial')
es_nt.links.new(es_ramp.outputs['Color'], es_em.inputs['Color'])
es_nt.links.new(es_em.outputs['Emission'], es_out.inputs['Surface'])

d_ext = bpy.data.meshes.new('exterior_sky_plane')
d_ext.from_pydata(
    [
        (atrium_x(-20.0) + 105.0, -20.0, tanah - 6.0),
        (atrium_x(220.0) + 105.0, 220.0, tanah - 6.0),
        (atrium_x(220.0) + 105.0, 220.0, tanah + 42.0),
        (atrium_x(-20.0) + 105.0, -20.0, tanah + 42.0),
    ],
    [],
    [(0, 1, 2, 3)],
)
d_ext.update()
ext_obj = link(bpy.data.objects.new('exterior_sky_plane', d_ext))
ext_obj.visible_shadow = False
ext_obj.data.materials.append(ext_sky)


def make_vista_silhouette_mat(name, haze_col, peak_col, em_str=1.0, facade_bands=False):
    """Material siluet skyline Dubai & pegunungan jauh: menyatu dengan kabut horizon & bisa diadaptasi per fase."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    tc = nt.nodes.new('ShaderNodeTexCoord')
    sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    nt.links.new(tc.outputs['Generated'], sep.inputs['Vector'])

    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position = 0.05
    ramp.color_ramp.elements[0].color = (*haze_col, 1.0)
    ramp.color_ramp.elements[1].position = 0.85
    ramp.color_ramp.elements[1].color = (*peak_col, 1.0)
    nt.links.new(sep.outputs['Z'], ramp.inputs['Fac'])
    col_out = ramp.outputs['Color']

    mix_w = None
    if facade_bands:
        wave = nt.nodes.new('ShaderNodeTexWave')
        wave.wave_type = 'BANDS'
        wave.bands_direction = 'Z'
        wave.inputs['Scale'].default_value = 9.0
        wave.inputs['Distortion'].default_value = 0.0
        nt.links.new(tc.outputs['Object'], wave.inputs['Vector'])
        mix_w = nt.nodes.new('ShaderNodeMix')
        mix_w.data_type = 'RGBA'
        mix_w.inputs['Factor'].default_value = 0.16
        nt.links.new(col_out, mix_w.inputs[6])
        mix_w.inputs[7].default_value = (min(1.0, peak_col[0] * 1.25), min(1.0, peak_col[1] * 1.18), min(1.0, peak_col[2] * 1.10), 1.0)
        nt.links.new(wave.outputs['Fac'], mix_w.inputs['Factor'])
        col_out = mix_w.outputs[2]

    # Peluruhan kabut jarak (View Z Depth) agar tepi gedung & pegunungan menyatu lembut dengan horizon
    cam_d = nt.nodes.new('ShaderNodeCameraData')
    depth_rng = nt.nodes.new('ShaderNodeMapRange')
    depth_rng.inputs['From Min'].default_value = 42.0
    depth_rng.inputs['From Max'].default_value = 86.0
    depth_rng.inputs['To Min'].default_value = 0.0
    depth_rng.inputs['To Max'].default_value = 0.62
    nt.links.new(cam_d.outputs['View Z Depth'], depth_rng.inputs['Value'])

    mix_mist = nt.nodes.new('ShaderNodeMix')
    mix_mist.data_type = 'RGBA'
    nt.links.new(depth_rng.outputs['Result'], mix_mist.inputs['Factor'])
    nt.links.new(col_out, mix_mist.inputs[6])
    mix_mist.inputs[7].default_value = (*haze_col, 1.0)

    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Metallic'].default_value = 0.35 if facade_bands else 0.10
    bsdf.inputs['Roughness'].default_value = 0.52 if facade_bands else 0.78
    bsdf.inputs['Emission Strength'].default_value = em_str
    nt.links.new(mix_mist.outputs[2], bsdf.inputs['Base Color'])
    nt.links.new(mix_mist.outputs[2], bsdf.inputs['Emission Color'])
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return m, ramp, bsdf, mix_w, mix_mist


# Shader siluet bukit Emilia-Romagna / Tuscan berlapis & berkabut kedalaman
def make_hill_mat(name, base_col, peak_col, haze_col, em_str=0.22, rough=0.88):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    tc = nt.nodes.new('ShaderNodeTexCoord')
    sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    nt.links.new(tc.outputs['Generated'], sep.inputs['Vector'])

    noise = nt.nodes.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = 9.0
    noise.inputs['Detail'].default_value = 6.0
    nt.links.new(tc.outputs['Object'], noise.inputs['Vector'])

    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position = 0.05
    ramp.color_ramp.elements[0].color = (*base_col, 1.0)
    ramp.color_ramp.elements[1].position = 0.85
    ramp.color_ramp.elements[1].color = (*peak_col, 1.0)
    nt.links.new(sep.outputs['Z'], ramp.inputs['Fac'])

    mix_var = nt.nodes.new('ShaderNodeMix')
    mix_var.data_type = 'RGBA'
    mix_var.blend_type = 'MULTIPLY'
    mix_var.inputs['Factor'].default_value = 0.25
    nt.links.new(ramp.outputs['Color'], mix_var.inputs[6])
    nt.links.new(noise.outputs['Color'], mix_var.inputs[7])

    cam_d = nt.nodes.new('ShaderNodeCameraData')
    depth_rng = nt.nodes.new('ShaderNodeMapRange')
    depth_rng.inputs['From Min'].default_value = 18.0
    depth_rng.inputs['From Max'].default_value = 76.0
    depth_rng.inputs['To Min'].default_value = 0.0
    depth_rng.inputs['To Max'].default_value = 0.90
    nt.links.new(cam_d.outputs['View Z Depth'], depth_rng.inputs['Value'])

    mix_mist = nt.nodes.new('ShaderNodeMix')
    mix_mist.data_type = 'RGBA'
    nt.links.new(depth_rng.outputs['Result'], mix_mist.inputs['Factor'])
    nt.links.new(mix_var.outputs[2], mix_mist.inputs[6])
    mix_mist.inputs[7].default_value = (*haze_col, 1.0)

    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Metallic'].default_value = 0.0
    bsdf.inputs['Roughness'].default_value = rough
    bsdf.inputs['Emission Strength'].default_value = em_str
    nt.links.new(mix_mist.outputs[2], bsdf.inputs['Base Color'])
    nt.links.new(mix_mist.outputs[2], bsdf.inputs['Emission Color'])
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return m, ramp, bsdf, mix_mist


hill_fore_mat, hf_ramp, hf_bsdf, hf_mist = make_hill_mat('ext_hill_fore_mat', (0.045, 0.085, 0.030), (0.095, 0.155, 0.055), (0.58, 0.64, 0.70), em_str=0.14)
hill_mid_mat, hm_ramp, hm_bsdf, hm_mist = make_hill_mat('ext_hill_mid_mat', (0.065, 0.105, 0.055), (0.14, 0.19, 0.11), (0.64, 0.70, 0.78), em_str=0.22)
hill_far_mat, hfar_ramp, hfar_bsdf, hfar_mist = make_hill_mat('ext_hill_far_mat', (0.14, 0.19, 0.26), (0.24, 0.30, 0.38), (0.72, 0.78, 0.86), em_str=0.45)

# Material dedaunan cemara Italia (Italian Cypress) kaya tekstur botol hijau zaitun alami & tepi organik
cypress_mat = bpy.data.materials.new('ext_cypress_mat')
cypress_mat.use_nodes = True
cy_nt = cypress_mat.node_tree
cy_nt.nodes.clear()
cy_out = cy_nt.nodes.new('ShaderNodeOutputMaterial')
cy_tc = cy_nt.nodes.new('ShaderNodeTexCoord')
cy_noise = cy_nt.nodes.new('ShaderNodeTexNoise')
cy_noise.inputs['Scale'].default_value = 34.0
cy_noise.inputs['Detail'].default_value = 14.0
cy_noise.inputs['Roughness'].default_value = 0.85
cy_nt.links.new(cy_tc.outputs['Object'], cy_noise.inputs['Vector'])
cy_ramp = cy_nt.nodes.new('ShaderNodeValToRGB')
cy_ramp.color_ramp.elements[0].position = 0.28
cy_ramp.color_ramp.elements[0].color = (0.015, 0.036, 0.010, 1.0)
cy_ramp.color_ramp.elements[1].position = 0.72
cy_ramp.color_ramp.elements[1].color = (0.088, 0.175, 0.038, 1.0)
cy_nt.links.new(cy_noise.outputs['Fac'], cy_ramp.inputs['Fac'])
cy_bsdf = cy_nt.nodes.new('ShaderNodeBsdfPrincipled')
cy_bsdf.inputs['Roughness'].default_value = 0.82
cy_bsdf.inputs['Subsurface Weight'].default_value = 0.16
cy_bsdf.inputs['Emission Strength'].default_value = 0.10
cy_nt.links.new(cy_ramp.outputs['Color'], cy_bsdf.inputs['Base Color'])
cy_nt.links.new(cy_ramp.outputs['Color'], cy_bsdf.inputs['Emission Color'])
cy_bump = cy_nt.nodes.new('ShaderNodeBump')
cy_bump.inputs['Strength'].default_value = 0.85
cy_bump.inputs['Distance'].default_value = 0.09
cy_nt.links.new(cy_noise.outputs['Fac'], cy_bump.inputs['Height'])
cy_nt.links.new(cy_bump.outputs['Normal'], cy_bsdf.inputs['Normal'])
cy_nt.links.new(cy_bsdf.outputs['BSDF'], cy_out.inputs['Surface'])

# Material aspal paddock / lintasan Maranello (agregat mineral bertekstur + satin binder malam hari)
def make_asphalt_mat(name='ext_paddock_asphalt_mat'):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Metallic'].default_value = 0.0
    bsdf.inputs['Specular IOR Level'].default_value = 0.44

    tc = nt.nodes.new('ShaderNodeTexCoord')

    # Agregat mineral halus (kerikil kecil padat) + variasi binder aspal makro
    grit = nt.nodes.new('ShaderNodeTexNoise')
    grit.inputs['Scale'].default_value = 190.0
    grit.inputs['Detail'].default_value = 12.0
    grit.inputs['Roughness'].default_value = 0.85
    nt.links.new(tc.outputs['Object'], grit.inputs['Vector'])

    binder = nt.nodes.new('ShaderNodeTexNoise')
    binder.inputs['Scale'].default_value = 22.0
    binder.inputs['Detail'].default_value = 6.0
    binder.inputs['Roughness'].default_value = 0.62
    nt.links.new(tc.outputs['Object'], binder.inputs['Vector'])

    col_ramp = nt.nodes.new('ShaderNodeValToRGB')
    col_ramp.color_ramp.elements[0].position = 0.25
    col_ramp.color_ramp.elements[0].color = (0.014, 0.015, 0.017, 1.0)
    col_ramp.color_ramp.elements[1].position = 0.78
    col_ramp.color_ramp.elements[1].color = (0.028, 0.030, 0.033, 1.0)
    nt.links.new(grit.outputs['Fac'], col_ramp.inputs['Fac'])

    var_mul = nt.nodes.new('ShaderNodeMapRange')
    var_mul.inputs['From Min'].default_value = 0.25
    var_mul.inputs['From Max'].default_value = 0.75
    var_mul.inputs['To Min'].default_value = 0.82
    var_mul.inputs['To Max'].default_value = 1.18
    nt.links.new(binder.outputs['Fac'], var_mul.inputs['Value'])

    mix_col = nt.nodes.new('ShaderNodeMix')
    mix_col.data_type = 'RGBA'
    mix_col.blend_type = 'MULTIPLY'
    mix_col.inputs['Factor'].default_value = 0.55
    nt.links.new(col_ramp.outputs['Color'], mix_col.inputs[6])
    nt.links.new(var_mul.outputs['Result'], mix_col.inputs[7])
    nt.links.new(mix_col.outputs[2], bsdf.inputs['Base Color'])

    rgh_rng = nt.nodes.new('ShaderNodeMapRange')
    rgh_rng.inputs['From Min'].default_value = 0.25
    rgh_rng.inputs['From Max'].default_value = 0.75
    rgh_rng.inputs['To Min'].default_value = 0.26
    rgh_rng.inputs['To Max'].default_value = 0.52
    nt.links.new(binder.outputs['Fac'], rgh_rng.inputs['Value'])
    nt.links.new(rgh_rng.outputs['Result'], bsdf.inputs['Roughness'])

    bump = nt.nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = 0.28
    bump.inputs['Distance'].default_value = 0.008
    nt.links.new(grit.outputs['Fac'], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return m


asphalt_mat = make_asphalt_mat()
conc_apron_mat = make_concrete_mat('ext_concrete_apron_mat', tone=(0.18, 0.17, 0.16), rough_lo=0.70, rough_hi=0.86, seam_scale=0.65, bump_strength=0.22)
paddock_stripe_mat = make_concrete_mat('ext_paddock_stripe_mat', tone=(0.36, 0.35, 0.33), rough_lo=0.72, rough_hi=0.84, seam_scale=0.2, bump_strength=0.14)
kerb_red_mat = make_concrete_mat('ext_kerb_red_mat', tone=(0.26, 0.015, 0.012), rough_lo=0.62, rough_hi=0.76, seam_scale=0.2, bump_strength=0.18)
kerb_white_mat = make_concrete_mat('ext_kerb_white_mat', tone=(0.42, 0.41, 0.39), rough_lo=0.64, rough_hi=0.78, seam_scale=0.2, bump_strength=0.18)


def make_travertine_wall_mat(name='ext_travertine_wall_mat'):
    """Batu travertine berstratifikasi horizontal & pori batu hangat untuk menangkap grazing uplight."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    tc = nt.nodes.new('ShaderNodeTexCoord')

    map_trv = nt.nodes.new('ShaderNodeMapping')
    map_trv.inputs['Scale'].default_value = (1.0, 0.35, 11.5)
    nt.links.new(tc.outputs['Object'], map_trv.inputs['Vector'])

    wave = nt.nodes.new('ShaderNodeTexWave')
    wave.wave_type = 'BANDS'
    wave.bands_direction = 'Z'
    wave.inputs['Scale'].default_value = 1.8
    wave.inputs['Distortion'].default_value = 3.2
    wave.inputs['Detail'].default_value = 7.0
    nt.links.new(map_trv.outputs['Vector'], wave.inputs['Vector'])

    pores = nt.nodes.new('ShaderNodeTexNoise')
    pores.inputs['Scale'].default_value = 64.0
    pores.inputs['Detail'].default_value = 12.0
    pores.inputs['Roughness'].default_value = 0.80
    nt.links.new(map_trv.outputs['Vector'], pores.inputs['Vector'])

    col_ramp = nt.nodes.new('ShaderNodeValToRGB')
    col_ramp.color_ramp.elements[0].position = 0.24
    col_ramp.color_ramp.elements[0].color = (0.26, 0.22, 0.17, 1.0)
    col_ramp.color_ramp.elements[1].position = 0.76
    col_ramp.color_ramp.elements[1].color = (0.46, 0.40, 0.33, 1.0)
    nt.links.new(wave.outputs['Fac'], col_ramp.inputs['Fac'])

    pore_mul = nt.nodes.new('ShaderNodeMapRange')
    pore_mul.inputs['From Min'].default_value = 0.20
    pore_mul.inputs['From Max'].default_value = 0.75
    pore_mul.inputs['To Min'].default_value = 0.80
    pore_mul.inputs['To Max'].default_value = 1.06
    nt.links.new(pores.outputs['Fac'], pore_mul.inputs['Value'])

    mix_col = nt.nodes.new('ShaderNodeMix')
    mix_col.data_type = 'RGBA'
    mix_col.blend_type = 'MULTIPLY'
    mix_col.inputs['Factor'].default_value = 0.55
    nt.links.new(col_ramp.outputs['Color'], mix_col.inputs[6])
    nt.links.new(pore_mul.outputs['Result'], mix_col.inputs[7])
    nt.links.new(mix_col.outputs[2], bsdf.inputs['Base Color'])

    rgh_rng = nt.nodes.new('ShaderNodeMapRange')
    rgh_rng.inputs['From Min'].default_value = 0.20
    rgh_rng.inputs['From Max'].default_value = 0.80
    rgh_rng.inputs['To Min'].default_value = 0.48
    rgh_rng.inputs['To Max'].default_value = 0.78
    nt.links.new(pores.outputs['Fac'], rgh_rng.inputs['Value'])
    nt.links.new(rgh_rng.outputs['Result'], bsdf.inputs['Roughness'])

    mix_h = nt.nodes.new('ShaderNodeMix')
    mix_h.data_type = 'FLOAT'
    mix_h.inputs['Factor'].default_value = 0.48
    nt.links.new(wave.outputs['Fac'], mix_h.inputs[2])
    nt.links.new(pores.outputs['Fac'], mix_h.inputs[3])

    bump = nt.nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = 0.52
    bump.inputs['Distance'].default_value = 0.014
    nt.links.new(mix_h.outputs[0], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return m


ext_wall_mat = make_travertine_wall_mat('ext_courtyard_wall_mat')


def build_cypress_tree(name, x, y, z_base, height=4.8, radius=0.25, seed=1):
    """Pohon cemara Italia (Cupressus sempervirens) ramping dengan siluet dedaunan konis halus tinggi."""
    rng = random.Random(seed)
    n_lobes = 24
    for i in range(n_lobes):
        frac = i / float(n_lobes - 1)
        taper = math.pow(math.sin(min(1.0, (1.0 - frac * 0.94)) * math.pi * 0.60), 0.72)
        lz = z_base + 0.25 + frac * (height * 0.88)
        lr = radius * (0.20 + 0.72 * taper) * rng.uniform(0.88, 1.12)
        lh = height * 0.115
        ox = x + rng.uniform(-0.035, 0.035)
        oy = y + rng.uniform(-0.035, 0.035)
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=lr, location=(ox, oy, lz))
        ob = bpy.context.active_object
        ob.name = f'{name}_lobe_{i}'
        ob.scale = (1.0, 1.0, lh / max(lr * 2.0, 0.05))
        for v in ob.data.vertices:
            ang = math.atan2(v.co.y, v.co.x)
            tuft = (
                1.0
                + 0.16 * math.sin(ang * 17.0 + v.co.z * 38.0 + seed)
                + 0.12 * math.cos(ang * 23.0 - v.co.z * 44.0 + i)
                + 0.08 * math.sin((v.co.x - v.co.y) * 42.0)
            )
            v.co.x *= tuft
            v.co.y *= tuft
        ob.data.polygons.foreach_set('use_smooth', [True] * len(ob.data.polygons))
        ob.data.materials.append(cypress_mat)


def build_tuscan_hills():
    """3 lapisan perbukitan Emilia-Romagna bergelombang lembut terlihat jelas di depan sky dome."""
    configs = [
        ('ext_hill_fore', 26.0, -2.0, 34.0, tanah + 0.45, 1.25, hill_fore_mat, 0.2),
        ('ext_hill_mid', 46.0, -4.0, 62.0, tanah + 2.40, 1.85, hill_mid_mat, 1.7),
        ('ext_hill_far', 68.0, -8.0, 96.0, tanah + 4.40, 2.25, hill_far_mat, 3.1),
    ]
    for h_name, dist_d, y0, y1, z_mid, amp, mat, ph in configs:
        verts, faces = [], []
        n_seg = 72
        for si in range(n_seg + 1):
            vy = y0 + si * ((y1 - y0) / n_seg)
            vx = atrium_x(vy) + dist_d
            rz = z_mid + amp * math.sin(vy * 0.085 + ph) + 0.55 * amp * math.cos(vy * 0.19 - ph) + 0.22 * amp * math.sin(vy * 0.42)
            verts.append((vx, vy, tanah - 6.0))
            verts.append((vx, vy, rz))
        for si in range(n_seg):
            b0, t0 = si * 2, si * 2 + 1
            b1, t1 = (si + 1) * 2, (si + 1) * 2 + 1
            faces.append((b0, b1, t1, t0))
        me = bpy.data.meshes.new(h_name)
        me.from_pydata(verts, [], faces)
        me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
        me.update()
        ob = link(bpy.data.objects.new(h_name, me))
        ob.visible_shadow = False
        ob.data.materials.append(mat)


def build_maranello_estate_vista():
    """Villa/Workshop Maranello exterior: Sidewalk beton tepi + Aspal Paddock Fiorano + Kerb + Dinding Travertine + Cemara & Bukit Tuscan."""
    py0, py1 = -8.0, 36.0
    yc_ext = 0.5 * (py0 + py1)
    len_ext = py1 - py0

    # 1a. Trotoar beton arsitektural tepat di luar ambang kaca (d = 0.08..1.65m)
    apron = box('exterior_concrete_apron', (1.58, len_ext, 0.036), (atrium_x(yc_ext) + 0.87, yc_ext, tanah - 0.002), conc_apron_mat, rot=(0, 0, ATRIUM_TILT))
    apron.visible_shadow = False
    bv_ap = apron.modifiers.new('ApronCurbBevel', 'BEVEL')
    bv_ap.width = 0.012
    bv_ap.segments = 2

    # 1b. Perkerasan Aspal Paddock / Sirkuit Fiorano (d = 1.62..12.4m) dibatasi tepi kerb/rumput kontinu hingga horison kanan
    tz = tanah - 0.004
    d_tp = bpy.data.meshes.new('exterior_asphalt_tarmac')
    d_tp.from_pydata(
        [
            (atrium_x(py0) + 1.62, py0, tz),
            (atrium_x(py0) + 12.4, py0, tz),
            (atrium_x(py1) + 12.4, py1, tz),
            (atrium_x(py1) + 1.62, py1, tz),
        ],
        [],
        [(0, 1, 2, 3)],
    )
    d_tp.update()
    tp_obj = link(bpy.data.objects.new('exterior_asphalt_tarmac', d_tp))
    tp_obj.visible_shadow = False
    tp_obj.data.materials.append(asphalt_mat)

    # Pembatas tepi luar aspal kontinu (concrete roadside curb) + hamparan rumput hijau mulus di belakang aspal (d >= 12.4m)
    outer_curb = box('exterior_outer_road_curb', (0.34, len_ext, 0.045), (atrium_x(yc_ext) + 12.55, yc_ext, tanah + 0.004), conc_apron_mat, rot=(0, 0, ATRIUM_TILT))
    outer_curb.visible_shadow = False
    verge = box('exterior_grass_verge', (22.0, 52.0, 0.16), (atrium_x(14.0) + 23.6, 14.0, tanah - 0.082), hill_fore_mat, rot=(0, 0, ATRIUM_TILT))
    verge.visible_shadow = False

    # 1c. Garis marking pit-apron tipis sejajar kaca + kerb merah-putih Fiorano di depan dinding travertine
    stripe = box('exterior_paddock_stripe', (0.10, 40.0, 0.003), (atrium_x(yc_ext) + 5.20, yc_ext, tanah - 0.002), paddock_stripe_mat, rot=(0, 0, ATRIUM_TILT))
    stripe.visible_shadow = False

    n_kb = 16
    kb_y0, kb_step = 10.6, 1.06
    for ik in range(n_kb):
        ky = kb_y0 + ik * kb_step
        kmat = kerb_red_mat if (ik % 2 == 0) else kerb_white_mat
        kb = box(f'exterior_fiorano_kerb_{ik:02d}', (0.42, 1.04, 0.032), (atrium_x(ky) + 8.45, ky, tanah + 0.004), kmat, rot=(0, 0, ATRIUM_TILT))
        kb.visible_shadow = False
        bvk = kb.modifiers.new('KerbBevel', 'BEVEL')
        bvk.width = 0.008
        bvk.segments = 2

    terrace_lip = box('pool_terrace_coping', (1.15, 19.5, 0.08), (atrium_x(18.0) + 9.45, 18.0, tanah - 0.03), ext_wall_mat, rot=(0, 0, ATRIUM_TILT))
    terrace_lip.visible_shadow = False
    bv_tl = terrace_lip.modifiers.new('CopingBevel', 'BEVEL')
    bv_tl.width = 0.018
    bv_tl.segments = 2

    # 2. Exterior Courtyard Travertine Wall dengan bevel halus & coping topi menangkap gradasi cahaya
    cw_y0, cw_y1 = 10.4, 27.5
    cw_yc = 0.5 * (cw_y0 + cw_y1)
    cw_len = cw_y1 - cw_y0
    cw = box('exterior_courtyard_wall', (0.44, cw_len, 1.78), (atrium_x(cw_yc) + 9.4, cw_yc, tanah + 0.68), ext_wall_mat, rot=(0, 0, ATRIUM_TILT))
    bv_cw = cw.modifiers.new('WallBevel', 'BEVEL')
    bv_cw.width = 0.038
    bv_cw.segments = 3
    cw_cap = box('exterior_courtyard_cap', (0.50, cw_len + 0.08, 0.065), (atrium_x(cw_yc) + 9.4, cw_yc, tanah + 1.585), ext_wall_mat, rot=(0, 0, ATRIUM_TILT))
    bv_cap = cw_cap.modifiers.new('CapBevel', 'BEVEL')
    bv_cap.width = 0.014
    bv_cap.segments = 2

    # 3. Kluster Pohon Cemara Italia ramping elegan mundur berjarak di belakang dinding travertine
    cypress_left = [
        (16.8, 25.0, tanah + 0.08, 5.4, 0.25, 11),
        (15.2, 22.8, tanah + 0.08, 6.1, 0.27, 22),
        (17.6, 20.8, tanah + 0.08, 4.7, 0.22, 33),
        (15.8, 18.9, tanah + 0.08, 5.5, 0.25, 44),
        (17.0, 16.8, tanah + 0.08, 4.3, 0.21, 88),
    ]
    for idx_c, (cd, cy, cz, ch, cr, cseed) in enumerate(cypress_left):
        build_cypress_tree(f'ext_cypress_l_{idx_c:02d}', atrium_x(cy) + cd, cy, cz, height=ch, radius=cr, seed=cseed)

    cypress_right = [
        (20.6, 15.0, tanah + 0.85, 4.6, 0.23, 55),
        (19.2, 13.4, tanah + 0.85, 5.2, 0.25, 66),
        (21.4, 12.1, tanah + 0.85, 4.1, 0.21, 77),
        (20.2, 10.7, tanah + 0.85, 4.7, 0.23, 99),
    ]
    for idx_c, (cd, cy, cz, ch, cr, cseed) in enumerate(cypress_right):
        build_cypress_tree(f'ext_cypress_r_{idx_c:02d}', atrium_x(cy) + cd, cy, cz, height=ch, radius=cr, seed=cseed)

    # Lereng bukit zaitun alami menyambung kaki rumpun cemara kanan
    knoll = box('exterior_grass_knoll', (12.0, 14.0, 1.4), (atrium_x(13.0) + 19.5, 13.0, tanah + 0.05), hill_fore_mat, rot=(0, math.radians(-4.0), ATRIUM_TILT))
    knoll.visible_shadow = False

    # 4. Tiga lapis perbukitan rolling Emilia-Romagna / Tuscan
    build_tuscan_hills()


build_maranello_estate_vista()

# Kabut kedalaman atmosferik eksterior dimulai tepat di belakang dinding travertine (d >= 10.6m)
ext_haze = bpy.data.materials.new('exterior_haze')
ext_haze.use_nodes = True
eh_tree = ext_haze.node_tree
eh_tree.nodes.clear()
eh_vol = eh_tree.nodes.new('ShaderNodeVolumePrincipled')
eh_vol.inputs['Color'].default_value = (0.94, 0.92, 0.88, 1.0)
eh_vol.inputs['Density'].default_value = 0.0
eh_vol.inputs['Anisotropy'].default_value = 0.68
eh_vol.inputs['Emission Strength'].default_value = 0.0
eh_out = eh_tree.nodes.new('ShaderNodeOutputMaterial')
eh_tree.links.new(eh_vol.outputs['Volume'], eh_out.inputs['Volume'])
haze_obj = box('exterior_haze_box', (88.0, 220.0, 36.0), (atrium_x(45.0) + 54.6, 45.0, tanah + 10.0), ext_haze, rot=(0, 0, ATRIUM_TILT))
haze_obj.visible_shadow = False

# --- Elemen Arsitektural Minimalis Maranello Villa Pavilion -------------------
anodized_bronze_mat = make_anodized_bronze_mat('anodized_bronze_arch')
anodized_titanium_mat = make_anodized_bronze_mat('anodized_titanium_arch', tint=(0.14, 0.13, 0.12), metallic=0.84, rough=0.22)
matte_carbon_mat = make_carbon_weave_mat('matte_carbon_arch')
cove_led_mat, cove_led_em = make_emissive_mat('ceiling_cove_led_mat', (1.0, 0.80, 0.52), 2.8)
# Soft additive-feel procedural glow apron agar cahaya cove membasuh plafon beton secara halus
cove_spill_mat = bpy.data.materials.new('ceiling_cove_spill_mat')
cove_spill_mat.use_nodes = True
_cs_nt = cove_spill_mat.node_tree
_cs_nt.nodes.clear()
_cs_out = _cs_nt.nodes.new('ShaderNodeOutputMaterial')
_cs_tc = _cs_nt.nodes.new('ShaderNodeTexCoord')
_cs_sep = _cs_nt.nodes.new('ShaderNodeSeparateXYZ')
_cs_nt.links.new(_cs_tc.outputs['UV'], _cs_sep.inputs['Vector'])
_cs_ramp = _cs_nt.nodes.new('ShaderNodeValToRGB')
_cs_ramp.color_ramp.interpolation = 'B_SPLINE'
_cs_ramp.color_ramp.elements[0].position = 0.0
_cs_ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
_cs_mid = _cs_ramp.color_ramp.elements.new(0.50)
_cs_mid.color = (1.0, 1.0, 1.0, 1.0)
_cs_ramp.color_ramp.elements[-1].position = 1.0
_cs_ramp.color_ramp.elements[-1].color = (0.0, 0.0, 0.0, 1.0)
_cs_nt.links.new(_cs_sep.outputs['Y'], _cs_ramp.inputs['Fac'])
_cs_mul = _cs_nt.nodes.new('ShaderNodeMath')
_cs_mul.operation = 'MULTIPLY'
_cs_mul.inputs[1].default_value = 0.17
_cs_nt.links.new(_cs_ramp.outputs['Color'], _cs_mul.inputs[0])
_cs_tr = _cs_nt.nodes.new('ShaderNodeBsdfTransparent')
cove_spill_em = _cs_nt.nodes.new('ShaderNodeEmission')
cove_spill_em.inputs['Color'].default_value = (1.0, 0.584, 0.223, 1.0)
cove_spill_em.inputs['Strength'].default_value = 0.50
_cs_mix = _cs_nt.nodes.new('ShaderNodeMixShader')
_cs_nt.links.new(_cs_mul.outputs['Value'], _cs_mix.inputs['Fac'])
_cs_nt.links.new(_cs_tr.outputs['BSDF'], _cs_mix.inputs[1])
_cs_nt.links.new(cove_spill_em.outputs['Emission'], _cs_mix.inputs[2])
_cs_nt.links.new(_cs_mix.outputs['Shader'], _cs_out.inputs['Surface'])
ring_amber_mat, ring_amber_em = make_emissive_mat('turntable_amber_mat', (1.0, 0.68, 0.28), 0.75)

# Cakram satin turntable rata lantai agar pantulan dan tekstur batu melingkar tampak seperti podium kolektor
turntable_disc_mat = make_concrete_mat(
    'turntable_satin_disc',
    tone=(0.015, 0.015, 0.016),
    rough_lo=0.14,
    rough_hi=0.22,
    seam_scale=0.12,
    brick_w=4.0,
    row_h=4.0,
    mortar_mul=0.98,
    bump_strength=0.04,
)


def build_ceiling_cove():
    """Recessed 3D ceiling cove channel 4.5cm (inset 1.40m dinding belakang & 1.22m jendela kanan) + LED diffuser terbenam."""
    cz = tanah + 3.06
    ch_h = 0.16
    y_rear = 6.20
    d_glass = 1.22
    x_left = -3.85
    y_front_l = 1.60
    y_front_r = 0.20

    def extrude_quad_z(nama, pts_xy, z0, z1, mat):
        me = bpy.data.meshes.new(nama)
        verts = [(x, y, z0) for x, y in pts_xy] + [(x, y, z1) for x, y in pts_xy]
        n = len(pts_xy)
        faces = [tuple(range(n)), tuple(range(2 * n - 1, n - 1, -1))]
        for i in range(n):
            j = (i + 1) % n
            faces.append((i, j, n + j, n + i))
        me.from_pydata(verts, [], faces)
        me.update()
        ob = link(bpy.data.objects.new(nama, me))
        ob.visible_shadow = False
        ob.data.materials.append(mat)
        return ob

    # Margin slot 4.5 cm (+/-0.0225m):
    hs = 0.0225
    # 1. Inner dropped ceiling tray (meninggalkan ceruk perimeter 4.5cm dari dinding belakang y=6.20 & kaca x=atrium_x-1.22)
    rx_rear_in = atrium_x(y_rear - hs) - d_glass - hs * 1.04
    rx_front_in = atrium_x(y_front_r) - d_glass - hs * 1.04
    extrude_quad_z(
        'ceiling_inner_tray',
        [(x_left + hs, y_front_l), (x_left + hs, y_rear - hs), (rx_rear_in, y_rear - hs), (rx_front_in, y_front_r)],
        cz, cz + ch_h, concrete_wall_mat,
    )

    # 2. Outer perimeter concrete ceiling apron (menjembatani slot cove ke dinding belakang, dinding kiri, dan lintel kaca kanan)
    rx_rear_out = atrium_x(y_rear + hs) - d_glass + hs * 1.04
    rx_front_out = atrium_x(y_front_r) - d_glass + hs * 1.04
    extrude_quad_z(
        'ceiling_outer_apron',
        [(-11.2, y_rear + hs), (atrium_x(y_rear + hs) + 0.10, y_rear + hs), (atrium_x(WALL_Y + 0.1) + 0.10, WALL_Y + 0.1), (-11.2, WALL_Y + 0.1)],
        cz, cz + ch_h, concrete_wall_mat,
    )
    extrude_quad_z(
        'ceiling_outer_apron_right',
        [(rx_front_out, y_front_r), (rx_rear_out, y_rear + hs), (atrium_x(y_rear + hs) + 0.10, y_rear + hs), (atrium_x(y_front_r) + 0.10, y_front_r)],
        cz, cz + ch_h, concrete_wall_mat,
    )
    extrude_quad_z(
        'ceiling_outer_apron_left',
        [(-11.2, y_front_l), (-11.2, y_rear + hs), (x_left - hs, y_rear + hs), (x_left - hs, y_front_l)],
        cz, cz + ch_h, concrete_wall_mat,
    )

    # 3. Ceruk backing gelap di atas celah (kedalaman 4.5cm) sehingga kanal 3D terbaca nyata
    def build_u_strip(nama, half_w, z0, z1, mat, shadow=False, glossy=True):
        pts_c = [
            (x_left, y_front_l),
            (x_left, y_rear),
            (atrium_x(y_rear) - d_glass, y_rear),
            (atrium_x(y_front_r) - d_glass, y_front_r),
        ]
        n = len(pts_c)
        left_p, right_p = [], []
        for idx in range(n):
            p = Vector((pts_c[idx][0], pts_c[idx][1], 0.0))
            if idx == 0:
                t = (Vector((pts_c[1][0], pts_c[1][1], 0.0)) - p).normalized()
                nm = Vector((-t.y, t.x, 0.0))
                off = nm * half_w
            elif idx == n - 1:
                t = (p - Vector((pts_c[n - 2][0], pts_c[n - 2][1], 0.0))).normalized()
                nm = Vector((-t.y, t.x, 0.0))
                off = nm * half_w
            else:
                t1 = (p - Vector((pts_c[idx - 1][0], pts_c[idx - 1][1], 0.0))).normalized()
                t2 = (Vector((pts_c[idx + 1][0], pts_c[idx + 1][1], 0.0)) - p).normalized()
                nm = Vector((-t1.y, t1.x, 0.0)) + Vector((-t2.y, t2.x, 0.0))
                if nm.length < 1e-5:
                    nm = Vector((0.0, 1.0, 0.0))
                nm.normalize()
                miter = half_w / max(abs(nm.dot(Vector((-t1.y, t1.x, 0.0)))), 0.5)
                off = nm * miter
            left_p.append((p.x + off.x, p.y + off.y))
            right_p.append((p.x - off.x, p.y - off.y))
        verts, faces = [], []
        for k_s in range(n):
            verts.extend([(left_p[k_s][0], left_p[k_s][1], z0), (right_p[k_s][0], right_p[k_s][1], z0), (right_p[k_s][0], right_p[k_s][1], z1), (left_p[k_s][0], left_p[k_s][1], z1)])
        for i in range(n - 1):
            a, b = i * 4, (i + 1) * 4
            faces.extend([(a, a + 1, b + 1, b), (a + 3, b + 3, b + 2, a + 2), (a, b, b + 3, a + 3), (a + 1, a + 2, b + 2, b + 1)])
        me = bpy.data.meshes.new(nama)
        me.from_pydata(verts, [], faces)
        me.update()
        ob = link(bpy.data.objects.new(nama, me))
        ob.visible_shadow = shadow
        ob.visible_glossy = glossy
        ob.data.materials.append(mat)
        return ob

    build_u_strip('ceiling_cove_slot_dark', 0.030, cz + 0.022, cz + 0.068, anodized_titanium_mat, shadow=False, glossy=False)

    def build_uniform_cove_tube(nama, half_ws, half_zs, z_center, mat):
        """Profil diffuser 3D ramping (beveled diamond) dengan tapering perspektif agar ketebalan ~2px & terang seragam di seluruh jalur."""
        pts_c = [
            (x_left, y_front_l),
            (x_left, y_rear),
            (atrium_x(y_rear) - d_glass, y_rear),
            (atrium_x(y_front_r) - d_glass, y_front_r),
        ]
        n = len(pts_c)
        verts, faces = [], []
        for idx in range(n):
            hw_i = half_ws[idx]
            hz_i = half_zs[idx]
            p = Vector((pts_c[idx][0], pts_c[idx][1], 0.0))
            if idx == 0:
                t = (Vector((pts_c[1][0], pts_c[1][1], 0.0)) - p).normalized()
                off = Vector((-t.y, t.x, 0.0)) * hw_i
            elif idx == n - 1:
                t = (p - Vector((pts_c[n - 2][0], pts_c[n - 2][1], 0.0))).normalized()
                off = Vector((-t.y, t.x, 0.0)) * hw_i
            else:
                t1 = (p - Vector((pts_c[idx - 1][0], pts_c[idx - 1][1], 0.0))).normalized()
                t2 = (Vector((pts_c[idx + 1][0], pts_c[idx + 1][1], 0.0)) - p).normalized()
                nm = Vector((-t1.y, t1.x, 0.0)) + Vector((-t2.y, t2.x, 0.0))
                if nm.length < 1e-5:
                    nm = Vector((0.0, 1.0, 0.0))
                nm.normalize()
                miter = hw_i / max(abs(nm.dot(Vector((-t1.y, t1.x, 0.0)))), 0.5)
                off = nm * miter
            verts.extend([
                (p.x + off.x, p.y + off.y, z_center),
                (p.x, p.y, z_center - hz_i),
                (p.x - off.x, p.y - off.y, z_center),
                (p.x, p.y, z_center + hz_i),
            ])
        for i in range(n - 1):
            a, b = i * 4, (i + 1) * 4
            for k_f in range(4):
                kn = (k_f + 1) % 4
                faces.append((a + k_f, a + kn, b + kn, b + k_f))
        me = bpy.data.meshes.new(nama)
        me.from_pydata(verts, [], faces)
        me.update()
        ob = link(bpy.data.objects.new(nama, me))
        ob.visible_shadow = False
        ob.visible_glossy = False
        ob.data.materials.append(mat)
        return ob

    # Proyeksi terkalibrasi ~1.92-2.43 px seragam pada leg kiri, sudut, belakang, dan kanan
    build_uniform_cove_tube(
        'ceiling_cove_led',
        [0.0028, 0.0040, 0.0055, 0.0045],
        [0.0025, 0.0055, 0.0070, 0.0045],
        cz - 0.001,
        cove_led_mat,
    )

    # 4. Soft feathered ceiling spill collar terkompensasi perspektif (sempit di kiri-depan, melebar di segmen belakang jauh)
    pts_c = [
        (x_left, y_front_l),
        (x_left, y_rear),
        (atrium_x(y_rear) - d_glass, y_rear),
        (atrium_x(y_front_r) - d_glass, y_front_r),
    ]
    n_c = len(pts_c)
    sp_hw_list = [0.032, 0.055, 0.16, 0.10]
    l_pts, r_pts = [], []
    for idx in range(n_c):
        sp_hw = sp_hw_list[idx]
        p = Vector((pts_c[idx][0], pts_c[idx][1], 0.0))
        if idx == 0:
            t = (Vector((pts_c[1][0], pts_c[1][1], 0.0)) - p).normalized()
            off = Vector((-t.y, t.x, 0.0)) * sp_hw
        elif idx == n_c - 1:
            t = (p - Vector((pts_c[n_c - 2][0], pts_c[n_c - 2][1], 0.0))).normalized()
            off = Vector((-t.y, t.x, 0.0)) * sp_hw
        else:
            t1 = (p - Vector((pts_c[idx - 1][0], pts_c[idx - 1][1], 0.0))).normalized()
            t2 = (Vector((pts_c[idx + 1][0], pts_c[idx + 1][1], 0.0)) - p).normalized()
            nm = Vector((-t1.y, t1.x, 0.0)) + Vector((-t2.y, t2.x, 0.0))
            nm.normalize()
            miter = sp_hw / max(abs(nm.dot(Vector((-t1.y, t1.x, 0.0)))), 0.5)
            off = nm * miter
        l_pts.append((p.x + off.x, p.y + off.y))
        r_pts.append((p.x - off.x, p.y - off.y))
    sp_v, sp_f, sp_uv = [], [], []
    for k_s in range(n_c):
        sp_v.extend([(l_pts[k_s][0], l_pts[k_s][1], cz - 0.0012), (r_pts[k_s][0], r_pts[k_s][1], cz - 0.0012)])
        sp_uv.extend([(k_s / max(n_c - 1, 1), 0.0), (k_s / max(n_c - 1, 1), 1.0)])
    for i in range(n_c - 1):
        a, b = i * 2, (i + 1) * 2
        sp_f.append((a, a + 1, b + 1, b))
    me_sp = bpy.data.meshes.new('ceiling_cove_spill_glow')
    me_sp.from_pydata(sp_v, [], sp_f)
    uv_sp = me_sp.uv_layers.new(name='UVMap')
    for poly in me_sp.polygons:
        for li in poly.loop_indices:
            uv_sp.data[li].uv = sp_uv[me_sp.loops[li].vertex_index]
    me_sp.update()
    ob_sp = link(bpy.data.objects.new('ceiling_cove_spill_glow', me_sp))
    ob_sp.visible_shadow = False
    ob_sp.visible_glossy = False
    ob_sp.data.materials.append(cove_spill_mat)


def build_turntable_ring():
    """Piringan turntable satin gelap rata lantai + cincin perunggu chamfered & halo amber mikro mengelilingi #44."""
    cx, cy = 0.06, 0.30
    n_seg = 96

    # Cakram dalam halus
    me_d = bpy.data.meshes.new('turntable_disc')
    verts_d = [(cx, cy, tanah + 0.0012)]
    faces_d = []
    for i in range(n_seg):
        a = 2.0 * math.pi * i / n_seg
        verts_d.append((cx + 2.86 * math.cos(a), cy + 2.86 * math.sin(a), tanah + 0.0012))
    for i in range(n_seg):
        j = (i + 1) % n_seg
        faces_d.append((0, i + 1, j + 1))
    me_d.from_pydata(verts_d, [], faces_d)
    me_d.polygons.foreach_set('use_smooth', [True] * len(me_d.polygons))
    me_d.update()
    ob_d = link(bpy.data.objects.new('turntable_disc', me_d))
    ob_d.visible_shadow = False
    ob_d.data.materials.append(turntable_disc_mat)

    def make_flat_ring(obj_name, r_in, r_out, z_val, mat):
        me = bpy.data.meshes.new(obj_name)
        verts, faces = [], []
        for i in range(n_seg):
            a = 2.0 * math.pi * i / n_seg
            ca, sa = math.cos(a), math.sin(a)
            verts.append((cx + r_in * ca, cy + r_in * sa, z_val))
            verts.append((cx + r_out * ca, cy + r_out * sa, z_val))
        for i in range(n_seg):
            j = (i + 1) % n_seg
            faces.append((i * 2, i * 2 + 1, j * 2 + 1, j * 2))
        me.from_pydata(verts, [], faces)
        me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
        me.update()
        ob = link(bpy.data.objects.new(obj_name, me))
        ob.visible_shadow = False
        ob.data.materials.append(mat)
        return ob

    make_flat_ring('turntable_ring', 2.86, 2.915, tanah + 0.0020, anodized_bronze_mat)
    make_flat_ring('turntable_amber_slot', 2.852, 2.858, tanah + 0.0017, ring_amber_mat)


plaque_bsdf = None


def build_floor_plaque():
    """Prasasti logam perunggu rata lantai kiri-depan: SCUDERIA FERRARI // #44 MARANELLO."""
    plaque_tex_path = 'assets/floor-plaque.png'
    if not os.path.exists(plaque_tex_path):
        return

    m = bpy.data.materials.new('floor_plaque_mat')
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    tc = nt.nodes.new('ShaderNodeTexCoord')
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = bpy.data.images.load(plaque_tex_path)
    tex.image.colorspace_settings.name = 'Non-Color'
    tex.interpolation = 'Cubic'
    nt.links.new(tc.outputs['UV'], tex.inputs['Vector'])

    transp = nt.nodes.new('ShaderNodeBsdfTransparent')
    transp.inputs['Color'].default_value = (1.0, 1.0, 1.0, 1.0)

    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Metallic'].default_value = 0.85
    bsdf.inputs['Roughness'].default_value = 0.32
    bsdf.inputs['Specular IOR Level'].default_value = 0.68
    bsdf.inputs['Coat Weight'].default_value = 0.20
    bsdf.inputs['Coat Roughness'].default_value = 0.18
    bsdf.inputs['Base Color'].default_value = (0.480, 0.298, 0.125, 1.0)
    bsdf.inputs['Emission Color'].default_value = (0.94, 0.70, 0.38, 1.0)
    bsdf.inputs['Emission Strength'].default_value = 0.16
    global plaque_bsdf
    plaque_bsdf = bsdf

    bump = nt.nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = 0.32
    bump.inputs['Distance'].default_value = 0.004
    bump.invert = True
    nt.links.new(tex.outputs['Color'], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])

    mix_sh = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(tex.outputs['Color'], mix_sh.inputs['Fac'])
    nt.links.new(transp.outputs['BSDF'], mix_sh.inputs[1])
    nt.links.new(bsdf.outputs['BSDF'], mix_sh.inputs[2])
    nt.links.new(mix_sh.outputs['Shader'], out.inputs['Surface'])

    # Posisi & rotasi tangen pada kuadran kiri-depan cincin turntable (deg=-152, gap=0.23m, yaw=-62 deg: miring \ sejajar #44)
    pw, ph = 2.32, 0.29
    hw, hh = pw / 2.0, ph / 2.0
    me = bpy.data.meshes.new('floor_maranello_plaque')
    me.from_pydata([(-hw, -hh, 0.0), (hw, -hh, 0.0), (hw, hh, 0.0), (-hw, hh, 0.0)], [], [(0, 1, 2, 3)])
    uv_l = me.uv_layers.new(name='UVMap')
    uv_coords = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    for li in me.polygons[0].loop_indices:
        vi = me.loops[li].vertex_index
        uv_l.data[li].uv = uv_coords[vi]
    me.update()
    ob = link(bpy.data.objects.new('floor_maranello_plaque', me))
    ob.location = (-2.717, -1.176, tanah + 0.003)
    ob.rotation_euler = (0.0, 0.0, math.radians(-62.0))
    ob.visible_shadow = False
    ob.data.materials.append(m)


build_ceiling_cove()
build_turntable_ring()
build_floor_plaque()

# Material & shader bersama untuk 4 elemen workshop Scuderia Ferrari interior
door_slit_mat, door_slit_em = make_emissive_mat('door_slit_mat', (1.0, 0.62, 0.26), 0.10)
locker_shelf_mat, locker_shelf_em = make_emissive_mat('locker_shelf_mat', (1.0, 0.74, 0.42), 0.60)
telemetry_screen_mat = bpy.data.materials.new('telemetry_screen_mat')
telemetry_screen_mat.use_nodes = True
_ts_nt = telemetry_screen_mat.node_tree
_ts_nt.nodes.clear()
_ts_out = _ts_nt.nodes.new('ShaderNodeOutputMaterial')
_ts_tc = _ts_nt.nodes.new('ShaderNodeTexCoord')
_ts_wav = _ts_nt.nodes.new('ShaderNodeTexWave')
_ts_wav.wave_type = 'BANDS'
_ts_wav.bands_direction = 'Y'
_ts_wav.inputs['Scale'].default_value = 9.0
_ts_wav.inputs['Distortion'].default_value = 2.6
_ts_nt.links.new(_ts_tc.outputs['Generated'], _ts_wav.inputs['Vector'])
_ts_rmp = _ts_nt.nodes.new('ShaderNodeValToRGB')
_ts_rmp.color_ramp.elements[0].position = 0.40
_ts_rmp.color_ramp.elements[0].color = (0.015, 0.022, 0.032, 1.0)
_ts_mid = _ts_rmp.color_ramp.elements.new(0.78)
_ts_mid.color = (0.10, 0.48, 0.76, 1.0)
_ts_rmp.color_ramp.elements[-1].position = 0.92
_ts_rmp.color_ramp.elements[-1].color = (0.95, 0.24, 0.14, 1.0)
_ts_nt.links.new(_ts_wav.outputs['Fac'], _ts_rmp.inputs['Fac'])
telemetry_screen_em = _ts_nt.nodes.new('ShaderNodeEmission')
telemetry_screen_em.inputs['Strength'].default_value = 0.55
_ts_nt.links.new(_ts_rmp.outputs['Color'], telemetry_screen_em.inputs['Color'])
_ts_nt.links.new(telemetry_screen_em.outputs['Emission'], _ts_out.inputs['Surface'])

workshop_anthracite_mat = make_concrete_mat('workshop_anthracite_mat', tone=(0.022, 0.024, 0.028), rough_lo=0.40, rough_hi=0.54, seam_scale=0.15, bump_strength=0.06)
door_gunmetal_mat = make_anodized_bronze_mat('door_gunmetal_mat', tint=(0.038, 0.036, 0.035), metallic=0.56, rough=0.38)
workshop_rosso_mat = bpy.data.materials.new('workshop_rosso_mat')
workshop_rosso_mat.use_nodes = True
_wr_b = workshop_rosso_mat.node_tree.nodes['Principled BSDF']
_wr_b.inputs['Base Color'].default_value = (0.42, 0.016, 0.012, 1.0)
_wr_b.inputs['Metallic'].default_value = 0.18
_wr_b.inputs['Roughness'].default_value = 0.26
if 'Coat Weight' in _wr_b.inputs:
    _wr_b.inputs['Coat Weight'].default_value = 0.45

workshop_white_mat = bpy.data.materials.new('workshop_white_mat')
workshop_white_mat.use_nodes = True
_ww_b = workshop_white_mat.node_tree.nodes['Principled BSDF']
_ww_b.inputs['Base Color'].default_value = (0.78, 0.77, 0.75, 1.0)
_ww_b.inputs['Roughness'].default_value = 0.30

workshop_visor_mat = bpy.data.materials.new('workshop_visor_mat')
workshop_visor_mat.use_nodes = True
_wv_b = workshop_visor_mat.node_tree.nodes['Principled BSDF']
_wv_b.inputs['Base Color'].default_value = (0.025, 0.045, 0.095, 1.0)
_wv_b.inputs['Metallic'].default_value = 0.88
_wv_b.inputs['Roughness'].default_value = 0.08

workshop_vitrine_glass_mat = bpy.data.materials.new('workshop_vitrine_glass')
workshop_vitrine_glass_mat.use_nodes = True
_wg_nt = workshop_vitrine_glass_mat.node_tree
_wg_nt.nodes.clear()
_wg_out = _wg_nt.nodes.new('ShaderNodeOutputMaterial')
_wg_tr = _wg_nt.nodes.new('ShaderNodeBsdfTransparent')
_wg_tr.inputs['Color'].default_value = (0.94, 0.95, 0.96, 1.0)
_wg_gl = _wg_nt.nodes.new('ShaderNodeBsdfGlossy')
_wg_gl.inputs['Color'].default_value = (0.65, 0.68, 0.72, 1.0)
_wg_gl.inputs['Roughness'].default_value = 0.02
_wg_mix = _wg_nt.nodes.new('ShaderNodeMixShader')
_wg_mix.inputs['Fac'].default_value = 0.08
_wg_nt.links.new(_wg_tr.outputs['BSDF'], _wg_mix.inputs[1])
_wg_nt.links.new(_wg_gl.outputs['BSDF'], _wg_mix.inputs[2])
_wg_lp = _wg_nt.nodes.new('ShaderNodeLightPath')
_wg_sh = _wg_nt.nodes.new('ShaderNodeMixShader')
_wg_nt.links.new(_wg_lp.outputs['Is Shadow Ray'], _wg_sh.inputs['Fac'])
_wg_nt.links.new(_wg_mix.outputs['Shader'], _wg_sh.inputs[1])
_wg_nt.links.new(_wg_tr.outputs['BSDF'], _wg_sh.inputs[2])
_wg_nt.links.new(_wg_sh.outputs['Shader'], _wg_out.inputs['Surface'])


def _make_root(name, loc, rot_deg=(0.0, 0.0, 0.0)):
    rt = link(bpy.data.objects.new(name, None))
    rt.location = loc
    rt.rotation_euler = tuple(math.radians(a) for a in rot_deg)
    return rt


def _child_box(parent, nama, size, local_loc, mat, rot=(0, 0, 0), bevel_w=0.0):
    ob = box(nama, size, local_loc, mat, rot=rot)
    ob.parent = parent
    if bevel_w > 0.0:
        bv = ob.modifiers.new('Bevel', 'BEVEL')
        bv.width = bevel_w
        bv.segments = 2
    return ob


def _child_cyl(parent, nama, radius, depth, local_loc, mat, rot=(0, 0, 0), segs=24):
    bpy.ops.mesh.primitive_cylinder_add(vertices=segs, radius=radius, depth=depth, location=local_loc, rotation=rot)
    ob = bpy.context.active_object
    ob.name = nama
    ob.parent = parent
    ob.data.polygons.foreach_set('use_smooth', [True] * len(ob.data.polygons))
    ob.data.materials.append(mat)
    return ob


def build_interior_door():
    """Pintu Akses Workshop/Atelier di dinding belakang sebelah kanan Perisai Ferrari (x=+1.34, y=WALL_Y)."""
    rt = _make_root('workshop_door_root', (1.34, WALL_Y - 0.008, tanah))
    # Kusen baja hitam anodized + header
    _child_box(rt, 'door_frame_left', (0.052, 0.056, 2.36), (-0.425, 0.0, 1.18), anodized_titanium_mat, bevel_w=0.006)
    _child_box(rt, 'door_frame_right', (0.052, 0.056, 2.36), (0.425, 0.0, 1.18), anodized_titanium_mat, bevel_w=0.006)
    _child_box(rt, 'door_frame', (0.902, 0.056, 0.054), (0.0, 0.0, 2.333), anodized_titanium_mat, bevel_w=0.006)
    # Daun pintu komposit gunmetal gelap brushed + kickplate titanium
    _child_box(rt, 'door_leaf', (0.796, 0.036, 2.305), (0.0, 0.004, 1.152), door_gunmetal_mat, bevel_w=0.004)
    _child_box(rt, 'door_kickplate', (0.794, 0.040, 0.16), (0.0, 0.002, 0.08), anodized_titanium_mat)
    # Celah kaca arsitektural vertikal frosted + bingkai tipis
    _child_box(rt, 'door_vision_trim', (0.145, 0.044, 1.48), (0.24, 0.001, 1.42), anodized_titanium_mat)
    _child_box(rt, 'door_vision_slit', (0.105, 0.048, 1.44), (0.24, 0.0, 1.42), door_slit_mat)
    # Gagang tarik vertikal brushed titanium + badge aksen Scuderia merah
    _child_cyl(rt, 'door_handle', 0.011, 0.62, (-0.28, -0.048, 1.12), anodized_titanium_mat)
    _child_cyl(rt, 'door_handle_top', 0.008, 0.042, (-0.28, -0.025, 1.38), anodized_titanium_mat, rot=(math.pi / 2, 0, 0))
    _child_cyl(rt, 'door_handle_bot', 0.008, 0.042, (-0.28, -0.025, 0.86), anodized_titanium_mat, rot=(math.pi / 2, 0, 0))
    _child_box(rt, 'door_badge', (0.09, 0.012, 0.032), (-0.12, -0.020, 1.56), workshop_rosso_mat)


def find_helmet_asset():
    """Cari berkas model 3D helm eksternal (GLB/glTF/Blend/FBX/OBJ) di aset lokal atau env override."""
    override = os.environ.get('VITRINE_HELMET_ASSET')
    if override is not None:
        return override if override and os.path.isfile(override) else None
    if not os.path.isdir(HELMET_ASSET_DIR):
        return None
    exts = ('.glb', '.gltf', '.blend', '.fbx', '.obj')
    matches = []
    for root_dir, _, files in os.walk(HELMET_ASSET_DIR):
        for fname in sorted(files):
            low = fname.lower()
            if low.endswith(exts):
                prio = exts.index(next(e for e in exts if low.endswith(e)))
                matches.append((prio, os.path.join(root_dir, fname)))
    if not matches:
        return None
    matches.sort(key=lambda item: item[0])
    return matches[0][1]


def find_helmet_livery_texture():
    """Cari tekstur livery opsional (PNG/DDS/JPG/TGA/WEBP) untuk shell Bell HP77."""
    override = os.environ.get('VITRINE_HELMET_TEX')
    if override is not None:
        return override if override and os.path.isfile(override) else None
    if not os.path.isdir(HELMET_ASSET_DIR):
        return None
    tex_exts = ('.png', '.dds', '.jpg', '.jpeg', '.tga', '.webp')
    skip_words = ('normal', '_nrm', '_nm', 'rough', 'metal', '_ao', 'ambient', 'bump', 'height', 'opacity')
    pref_words = ('2026', 'hamilton', 'ferrari', 'livery', 'albedo', 'diffuse', 'basecolor', 'shell', 'helmet')
    candidates = []
    for root_dir, _, files in os.walk(HELMET_ASSET_DIR):
        for fname in sorted(files):
            low = fname.lower()
            if not low.endswith(tex_exts) or any(sw in low for sw in skip_words):
                continue
            score = sum(1 for pw in pref_words if pw in low)
            candidates.append((-score, os.path.join(root_dir, fname)))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def _set_bsdf_input(bsdf, name, val):
    if name in bsdf.inputs:
        bsdf.inputs[name].default_value = val


def _tint_material_tex_or_color(nt, bsdf, tint_rgba, mix_factor=1.0):
    """Kalikan tekstur Base Color yang ada dengan tint RGB agar detail AO/badge tetap utuh."""
    src_link = next((lk for lk in nt.links if lk.to_node == bsdf and lk.to_socket.name == 'Base Color'), None)
    if src_link is None:
        _set_bsdf_input(bsdf, 'Base Color', tint_rgba)
        return
    src_sock = src_link.from_socket
    nt.links.remove(src_link)
    mix_n = nt.nodes.new('ShaderNodeMix')
    mix_n.data_type = 'RGBA'
    mix_n.blend_type = 'MULTIPLY'
    mix_n.inputs['Factor'].default_value = mix_factor
    mix_n.inputs[7].default_value = tint_rgba
    mix_n.location = (bsdf.location.x - 180, bsdf.location.y + 80)
    nt.links.new(src_sock, mix_n.inputs[6])
    nt.links.new(mix_n.outputs[2], bsdf.inputs['Base Color'])


def _style_imported_helmet_materials(helmet_meshes, livery_tex_path):
    """Pulihkan PBR roughness/metalness dari ekspor GLB, jaga AO, dan beri finish Bell HP77 #44."""
    livery_img = None
    if livery_tex_path:
        livery_img = bpy.data.images.load(livery_tex_path, check_existing=True)
        try:
            livery_img.colorspace_settings.name = 'sRGB'
        except Exception:
            pass

    mat_users = {}
    for mo in helmet_meshes:
        for slot in mo.material_slots:
            if slot.material:
                mat_users.setdefault(slot.material, []).append(mo.name.lower())

    wired_livery = False
    hamilton_yellow_tinted = False
    shell_roughness = None
    visor_roughness = None
    recolor_mode = os.environ.get('VITRINE_HELMET_RECOLOR', 'hamilton_yellow').strip().lower()

    mats_ordered = sorted(mat_users.keys(), key=lambda m: m.name)
    for mat in mats_ordered:
        mat.use_nodes = True
        nt = mat.node_tree
        bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if not bsdf:
            continue
        has_tex = False
        for node in nt.nodes:
            if node.type == 'TEX_IMAGE':
                node.interpolation = 'Cubic'
                has_tex = True

        mlow = mat.name.lower()
        users = ' '.join(mat_users[mat])

        if 'tearoff' in mlow:
            _set_bsdf_input(bsdf, 'Base Color', (0.95, 0.96, 0.98, 1.0))
            _set_bsdf_input(bsdf, 'Roughness', 0.03)
            _set_bsdf_input(bsdf, 'Transmission Weight', 0.94)
            _set_bsdf_input(bsdf, 'Alpha', 0.16)
            _set_bsdf_input(bsdf, 'Coat Weight', 1.0)
            _set_bsdf_input(bsdf, 'Coat Roughness', 0.02)
            continue

        if 'visor_strip' in mlow or 'visor_decal' in mlow:
            _tint_material_tex_or_color(nt, bsdf, (0.04, 0.04, 0.045, 1.0), 0.95)
            _set_bsdf_input(bsdf, 'Metallic', 0.15)
            _set_bsdf_input(bsdf, 'Roughness', 0.18)
            _set_bsdf_input(bsdf, 'Coat Weight', 1.0)
            _set_bsdf_input(bsdf, 'Coat Roughness', 0.03)
            continue

        if 'visor' in mlow or 'shield' in mlow or 'polycarbonate' in mlow or 'lens' in mlow:
            # Gold-Iridium F1 Visor: lepas node abu-abu 0.958 jika ada & pasang pantulan iridium tajam
            for lk in list(nt.links):
                if lk.to_node == bsdf and lk.to_socket.name in ('Base Color', 'Roughness', 'Metallic'):
                    nt.links.remove(lk)
            _set_bsdf_input(bsdf, 'Base Color', (0.58, 0.34, 0.045, 1.0))
            _set_bsdf_input(bsdf, 'Metallic', 0.92)
            _set_bsdf_input(bsdf, 'Roughness', 0.045)
            _set_bsdf_input(bsdf, 'Coat Weight', 1.0)
            _set_bsdf_input(bsdf, 'Coat Roughness', 0.015)
            visor_roughness = 0.045
            continue

        if 'clear' in mlow or 'glass' in mlow:
            for lk in list(nt.links):
                if lk.to_node == bsdf and lk.to_socket.name in ('Base Color', 'Roughness'):
                    nt.links.remove(lk)
            _set_bsdf_input(bsdf, 'Base Color', (0.92, 0.94, 0.96, 1.0))
            _set_bsdf_input(bsdf, 'Metallic', 0.0)
            _set_bsdf_input(bsdf, 'Roughness', 0.05)
            _set_bsdf_input(bsdf, 'Transmission Weight', 0.86)
            _set_bsdf_input(bsdf, 'IOR', 1.52)
            _set_bsdf_input(bsdf, 'Coat Weight', 1.0)
            _set_bsdf_input(bsdf, 'Coat Roughness', 0.02)
            continue

        if 'metal' in mlow or 'chrome' in mlow:
            _set_bsdf_input(bsdf, 'Metallic', 0.90)
            _set_bsdf_input(bsdf, 'Roughness', 0.24)
            continue

        if 'rubber' in mlow:
            _tint_material_tex_or_color(nt, bsdf, (0.045, 0.045, 0.048, 1.0), 0.92)
            _set_bsdf_input(bsdf, 'Metallic', 0.0)
            _set_bsdf_input(bsdf, 'Roughness', 0.58)
            continue

        if 'black' in mlow or 'grille' in mlow or 'plastic' in mlow:
            _tint_material_tex_or_color(nt, bsdf, (0.055, 0.058, 0.062, 1.0), 0.90)
            _set_bsdf_input(bsdf, 'Metallic', 0.12)
            _set_bsdf_input(bsdf, 'Roughness', 0.36)
            continue

        if 'fabric' in mlow or 'strap' in mlow or 'logo' in mlow:
            _set_bsdf_input(bsdf, 'Metallic', 0.0)
            _set_bsdf_input(bsdf, 'Roughness', 0.78)
            continue

        is_wing_slot = ('wing' in users or mlow in ('helmet_base_0', 'helmet_base_1')) and mlow != 'helmet_base'
        is_shell_paint = (
            mlow.startswith('helmet_base')
            or any(k in (mlow + ' ' + users) for k in ('shell', 'paint', 'body', 'livery', 'skin'))
            or not has_tex
        )
        if not is_shell_paint:
            _set_bsdf_input(bsdf, 'Roughness', 0.22)
            _set_bsdf_input(bsdf, 'Coat Weight', 0.85)
            _set_bsdf_input(bsdf, 'Coat Roughness', 0.04)
            continue

        if livery_img is not None:
            tex_node = nt.nodes.new('ShaderNodeTexImage')
            tex_node.image = livery_img
            tex_node.interpolation = 'Cubic'
            tex_node.location = (bsdf.location.x - 320, bsdf.location.y + 120)
            for lk in list(nt.links):
                if lk.to_node == bsdf and lk.to_socket.name == 'Base Color':
                    nt.links.remove(lk)
            nt.links.new(tex_node.outputs['Color'], bsdf.inputs['Base Color'])
            _set_bsdf_input(bsdf, 'Metallic', 0.20)
            _set_bsdf_input(bsdf, 'Roughness', 0.18)
            _set_bsdf_input(bsdf, 'Coat Weight', 1.0)
            _set_bsdf_input(bsdf, 'Coat Roughness', 0.03)
            wired_livery = True
            shell_roughness = 0.18
        elif recolor_mode in ('hamilton_yellow', 'hamilton_ferrari_2026'):
            # Kalikan AO Image_7 dengan Giallo Modena (#F5C400) untuk shell utama & Rosso Corsa (#C80815) untuk rear aero wing
            if is_wing_slot:
                tint = (0.72, 0.008, 0.015, 1.0)
            else:
                tint = (0.94, 0.62, 0.008, 1.0)
            _tint_material_tex_or_color(nt, bsdf, tint, 0.96)
            _set_bsdf_input(bsdf, 'Metallic', 0.24)
            _set_bsdf_input(bsdf, 'Roughness', 0.18)
            _set_bsdf_input(bsdf, 'Coat Weight', 1.0)
            _set_bsdf_input(bsdf, 'Coat Roughness', 0.03)
            hamilton_yellow_tinted = True
            shell_roughness = 0.18
        else:
            _set_bsdf_input(bsdf, 'Metallic', 0.15)
            _set_bsdf_input(bsdf, 'Roughness', 0.18)
            _set_bsdf_input(bsdf, 'Coat Weight', 0.90)
            _set_bsdf_input(bsdf, 'Coat Roughness', 0.035)
            shell_roughness = 0.18

    return {
        'wired_livery_tex': wired_livery,
        'hamilton_yellow_tinted': hamilton_yellow_tinted,
        'shell_roughness': shell_roughness,
        'visor_roughness': visor_roughness,
    }


def _helmet_world_bounds(helmet_meshes):
    """Hitung bounding box world presisi langsung dari koordinat vertex objek."""
    lo = np.array([math.inf, math.inf, math.inf], dtype=np.float64)
    hi = np.array([-math.inf, -math.inf, -math.inf], dtype=np.float64)
    for mo in helmet_meshes:
        n_v = len(mo.data.vertices)
        if n_v == 0:
            continue
        arr = np.empty(n_v * 3, dtype=np.float64)
        mo.data.vertices.foreach_get('co', arr)
        pts = arr.reshape((n_v, 3))
        mw = np.array(mo.matrix_world, dtype=np.float64)
        wpts = pts @ mw[:3, :3].T + mw[:3, 3]
        lo = np.minimum(lo, wpts.min(axis=0))
        hi = np.maximum(hi, wpts.max(axis=0))
    return lo.tolist(), hi.tolist()


def import_driver_helmet_asset(rt, stand_top_z=0.895):
    """Impor aset helm eksternal (Bell HP77 / GLB / Blend) dan normalkan skalanya di atas stand loker."""
    asset_path = find_helmet_asset()
    if not asset_path:
        return None

    before_names = {o.name for o in bpy.data.objects}
    low = asset_path.lower()
    if low.endswith(('.glb', '.gltf')):
        bpy.ops.import_scene.gltf(filepath=asset_path)
    elif low.endswith('.obj'):
        bpy.ops.wm.obj_import(filepath=asset_path)
    elif low.endswith('.fbx'):
        bpy.ops.import_scene.fbx(filepath=asset_path)
    elif low.endswith('.blend'):
        with bpy.data.libraries.load(asset_path, link=False) as (data_from, data_to):
            data_to.objects = [name for name in data_from.objects]
        for ob in data_to.objects:
            if ob is not None:
                bpy.context.scene.collection.objects.link(ob)
    else:
        return None

    bpy.context.view_layer.update()
    new_objs = [o for o in bpy.data.objects if o.name not in before_names]
    for o in list(new_objs):
        if o.type in ('CAMERA', 'LIGHT'):
            bpy.data.objects.remove(o, do_unlink=True)
            new_objs.remove(o)

    all_meshes = [o for o in new_objs if o.type == 'MESH']
    backdrop_words = ('floor', 'ground', 'plane', 'backdrop', 'studio', 'stage', 'grid')
    driver_body_words = ('driver:', 'f1:comms', 'hansstrap', 'collare_hans', 'balaclava', 'geo_driver_', 'suit', 'gloves')

    # Jika aset berisi model driver utuh (seperti rhp_bell_hp77_driver_f1.glb), ambil hanya komponen helm & visor
    explicit_helmet = [o for o in all_meshes if o.name.lower().startswith(('helmet_', 'visor_'))]
    if explicit_helmet:
        helmet_meshes = explicit_helmet
    else:
        helmet_meshes = [
            o for o in all_meshes
            if not any(bw in o.name.lower() for bw in backdrop_words)
            and not any(dw in o.name.lower() for dw in driver_body_words)
        ]
    if not helmet_meshes:
        helmet_meshes = all_meshes
    if not helmet_meshes:
        for o in new_objs:
            bpy.data.objects.remove(o, do_unlink=True)
        return None

    stripped_count = len(all_meshes) - len(helmet_meshes)
    for o in list(all_meshes):
        if o not in helmet_meshes:
            bpy.data.objects.remove(o, do_unlink=True)
            if o in new_objs:
                new_objs.remove(o)

    for mo in helmet_meshes:
        mo.data.polygons.foreach_set('use_smooth', [True] * len(mo.data.polygons))

    b_lo, b_hi = _helmet_world_bounds(helmet_meshes)
    dx = max(b_hi[0] - b_lo[0], 1e-4)
    dy = max(b_hi[1] - b_lo[1], 1e-4)
    dz = max(b_hi[2] - b_lo[2], 1e-4)
    cx = 0.5 * (b_lo[0] + b_hi[0])
    cy = 0.5 * (b_lo[1] + b_hi[1])
    scale_f = min(0.33 / max(dx, dy), 0.265 / dz)

    h_root = link(bpy.data.objects.new('driver_helmet_root', None))
    h_norm = link(bpy.data.objects.new('driver_helmet_norm', None))

    top_new = [o for o in new_objs if o.parent is None or o.parent.name in before_names]
    for o in top_new:
        mw = o.matrix_world.copy()
        o.parent = h_norm
        o.matrix_world = mw

    h_norm.parent = h_root
    h_norm.matrix_parent_inverse = Matrix.Identity(4)
    h_norm.location = (-cx, -cy, -b_lo[2])

    h_root.parent = rt
    h_root.matrix_parent_inverse = Matrix.Identity(4)
    h_root.scale = (scale_f, scale_f, scale_f)
    h_root.rotation_euler = (math.radians(-6), 0.0, math.radians(42))
    h_root.location = (0.62, -0.02, stand_top_z)
    bpy.context.view_layer.update()

    # Kalibrasi presisi agar sisi terbawah helm setelah tilt -6° tepat menempel di atas stand
    p_lo, _ = _helmet_world_bounds(helmet_meshes)
    h_root.location.z += (tanah + stand_top_z) - p_lo[2]
    bpy.context.view_layer.update()

    f_lo, f_hi = _helmet_world_bounds(helmet_meshes)

    mat_stats = _style_imported_helmet_materials(helmet_meshes, find_helmet_livery_texture())
    return {
        'mode': 'external',
        'asset_path': asset_path,
        'mesh_count': len(helmet_meshes),
        'stripped_non_helmet': stripped_count,
        'has_fallback_shell': False,
        'extent_xy_max': round(max(f_hi[0] - f_lo[0], f_hi[1] - f_lo[1]), 4),
        'min_z_rel': round(f_lo[2] - tanah, 4),
        'max_z_rel': round(f_hi[2] - tanah, 4),
        **mat_stats,
    }


def build_driver_locker():
    """Lemari Driver rendah eksklusif di dinding kiri tepat di bawah zona jam/lirik (h=0.86m, helm <=1.15m)."""
    rt = _make_root('driver_locker_root', (-3.32, 7.24, tanah))
    # Plinth dasar + rangka modular: sisi kiri kabinet penuh, sisi kanan berongga untuk etalase kaca menyala
    _child_box(rt, 'driver_locker_plinth', (1.66, 0.43, 0.05), (0.0, 0.0, 0.025), anodized_titanium_mat)
    _child_box(rt, 'driver_locker_body', (0.86, 0.46, 0.80), (-0.42, 0.0, 0.45), workshop_anthracite_mat, bevel_w=0.006)
    _child_box(rt, 'driver_locker_bay_bot', (0.85, 0.46, 0.06), (0.425, 0.0, 0.08), workshop_anthracite_mat)
    _child_box(rt, 'driver_locker_bay_top', (0.85, 0.46, 0.06), (0.425, 0.0, 0.82), workshop_anthracite_mat)
    _child_box(rt, 'driver_locker_bay_r', (0.05, 0.46, 0.74), (0.825, 0.0, 0.45), workshop_anthracite_mat)
    _child_box(rt, 'driver_locker_top', (1.72, 0.48, 0.024), (0.0, 0.0, 0.862), anodized_bronze_mat, bevel_w=0.004)

    # Bilik Kiri: Pintu loker ventilasi karbon ber-kisi & gagang titanium vertikal
    for side_x, tag_s in ((-0.60, 'l'), (-0.21, 'r')):
        _child_box(rt, f'driver_locker_door_{tag_s}', (0.37, 0.024, 0.76), (side_x, -0.232, 0.45), matte_carbon_mat, bevel_w=0.003)
        for islat in range(7):
            _child_box(rt, f'driver_locker_louver_{tag_s}_{islat}', (0.28, 0.012, 0.014), (side_x, -0.244, 0.24 + islat * 0.072), anodized_titanium_mat, rot=(math.radians(22), 0, 0))
    _child_cyl(rt, 'driver_locker_pull_l', 0.007, 0.24, (-0.435, -0.256, 0.50), anodized_titanium_mat)
    _child_cyl(rt, 'driver_locker_pull_r', 0.007, 0.24, (-0.375, -0.256, 0.50), anodized_titanium_mat)
    _child_box(rt, 'driver_locker_badge', (0.08, 0.008, 0.024), (-0.70, -0.248, 0.76), workshop_rosso_mat)

    # Bilik Kanan: Etalase kaca vitrine BERONGGA dengan panel belakang tipis, shelf perunggu, strip LED & perlengkapan balap
    _child_box(rt, 'driver_locker_recess', (0.78, 0.024, 0.72), (0.41, 0.20, 0.45), matte_carbon_mat)
    _child_box(rt, 'driver_locker_shelf', (0.77, 0.36, 0.016), (0.41, -0.01, 0.36), anodized_bronze_mat)
    _child_box(rt, 'driver_locker_led', (0.72, 0.022, 0.010), (0.41, -0.14, 0.782), locker_shelf_mat)
    _child_box(rt, 'driver_locker_glass', (0.78, 0.008, 0.72), (0.41, -0.226, 0.45), workshop_vitrine_glass_mat)
    # Sepasang sarung tangan balap & sepatu balap Rosso Corsa di dalam etalase
    _child_box(rt, 'driver_gloves_l', (0.11, 0.16, 0.028), (0.20, -0.02, 0.386), workshop_rosso_mat, rot=(0, 0, math.radians(12)), bevel_w=0.008)
    _child_box(rt, 'driver_gloves_r', (0.11, 0.16, 0.028), (0.33, -0.04, 0.386), workshop_rosso_mat, rot=(0, 0, math.radians(-8)), bevel_w=0.008)
    _child_box(rt, 'driver_boot_l', (0.095, 0.24, 0.11), (0.52, -0.02, 0.425), workshop_rosso_mat, rot=(0, 0, math.radians(8)), bevel_w=0.012)
    _child_box(rt, 'driver_boot_r', (0.095, 0.24, 0.11), (0.64, -0.04, 0.425), workshop_rosso_mat, rot=(0, 0, math.radians(-6)), bevel_w=0.012)

    # Atas Konsol Kanan: Helm Pembalap F1 #44 (aset Bell HP77 eksternal jika tersedia, atau fallback prosedural)
    _child_box(rt, 'driver_helmet_stand', (0.18, 0.18, 0.022), (0.62, -0.02, 0.884), anodized_bronze_mat, bevel_w=0.003)
    ext_probe = import_driver_helmet_asset(rt, stand_top_z=0.895)
    if ext_probe is not None:
        return ext_probe

    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=20, radius=0.105, location=(0.62, -0.02, 0.975))
    h_ob = bpy.context.active_object
    h_ob.name = 'driver_helmet_shell'
    h_ob.parent = rt
    h_ob.scale = (0.94, 1.14, 0.92)
    h_ob.rotation_euler = (math.radians(-6), 0, math.radians(28))
    h_ob.data.polygons.foreach_set('use_smooth', [True] * len(h_ob.data.polygons))
    h_ob.data.materials.append(workshop_rosso_mat)
    _child_box(rt, 'driver_helmet_stripe', (0.036, 0.21, 0.175), (0.62, -0.02, 0.992), workshop_white_mat, rot=(math.radians(-6), 0, math.radians(28)), bevel_w=0.010)
    _child_box(rt, 'driver_helmet_visor', (0.175, 0.12, 0.068), (0.66, -0.095, 0.985), workshop_visor_mat, rot=(math.radians(-6), 0, math.radians(28)), bevel_w=0.016)
    _child_box(rt, 'driver_helmet_chin', (0.165, 0.08, 0.038), (0.665, -0.105, 0.935), matte_carbon_mat, rot=(math.radians(-6), 0, math.radians(28)), bevel_w=0.008)
    return {
        'mode': 'procedural_fallback',
        'asset_path': None,
        'mesh_count': 4,
        'has_fallback_shell': True,
        'extent_xy_max': 0.24,
        'min_z_rel': 0.878,
        'max_z_rel': 1.072,
        'wired_livery_tex': False,
    }


def build_engineer_station():
    """Kereta Alat Engineer (Roll-Cab + Laptop Telemetri F1 + Pneumatic Wheel Gun) di sisi kiri-belakang turntable."""
    rt = _make_root('engineer_station_root', (-1.88, 4.95, tanah), rot_deg=(0.0, 0.0, -26.0))
    # 4 roda kastor + bodi roll-cab steel charcoal
    for cx_w in (-0.36, 0.36):
        for cy_w in (-0.18, 0.18):
            _child_cyl(rt, f'eng_caster_{cx_w:+.2f}_{cy_w:+.2f}', 0.042, 0.036, (cx_w, cy_w, 0.042), matte_carbon_mat, rot=(0, math.pi / 2, 0))
    _child_box(rt, 'eng_cart_body', (0.88, 0.50, 0.75), (0.0, 0.0, 0.46), workshop_anthracite_mat, bevel_w=0.008)
    _child_box(rt, 'eng_cart_topmat', (0.86, 0.48, 0.018), (0.0, 0.0, 0.844), matte_carbon_mat)
    # 5 laci modular + strip merah Rosso Corsa + pull handle aluminium penuh + pegangan dorong samping
    drawer_z = [(0.74, 0.09, workshop_anthracite_mat), (0.63, 0.09, workshop_rosso_mat), (0.52, 0.09, workshop_anthracite_mat), (0.37, 0.15, workshop_anthracite_mat), (0.20, 0.15, workshop_rosso_mat)]
    for idx_d, (dz, dh, dmat) in enumerate(drawer_z):
        _child_box(rt, f'eng_drawer_{idx_d}', (0.78, 0.022, dh), (0.0, -0.252, dz), dmat, bevel_w=0.003)
        _child_box(rt, f'eng_drawer_pull_{idx_d}', (0.74, 0.014, 0.014), (0.0, -0.264, dz + dh * 0.32), anodized_titanium_mat)
    _child_cyl(rt, 'eng_push_handle', 0.012, 0.44, (0.49, 0.0, 0.80), anodized_titanium_mat, rot=(math.pi / 2, 0, 0))
    _child_cyl(rt, 'eng_push_arm_f', 0.010, 0.06, (0.46, -0.20, 0.80), anodized_titanium_mat, rot=(0, math.pi / 2, 0))
    _child_cyl(rt, 'eng_push_arm_b', 0.010, 0.06, (0.46, 0.20, 0.80), anodized_titanium_mat, rot=(0, math.pi / 2, 0))

    # Benchtop Laptop Telemetri Pit-Wall (layar miring menuju kamera + UI trace menyala jelas di depan lid)
    _child_box(rt, 'eng_laptop_base', (0.34, 0.23, 0.016), (-0.18, 0.02, 0.861), matte_carbon_mat, rot=(0, 0, math.radians(-14)), bevel_w=0.003)
    _child_box(rt, 'eng_laptop_lid', (0.34, 0.012, 0.22), (-0.21, 0.125, 0.968), matte_carbon_mat, rot=(math.radians(-18), 0, math.radians(-14)), bevel_w=0.003)
    _child_box(rt, 'eng_laptop_screen', (0.31, 0.004, 0.195), (-0.208, 0.116, 0.965), telemetry_screen_mat, rot=(math.radians(-18), 0, math.radians(-14)))

    # Pneumatic F1 Wheel-Nut Impact Gun & Kunci Torsi di sisi kanan atas trolley
    _child_cyl(rt, 'eng_wheel_gun', 0.036, 0.22, (0.20, -0.04, 0.892), anodized_titanium_mat, rot=(math.pi / 2, 0, math.radians(18)))
    _child_cyl(rt, 'eng_wheel_gun_nose', 0.020, 0.09, (0.16, -0.17, 0.892), workshop_rosso_mat, rot=(math.pi / 2, 0, math.radians(18)))
    _child_box(rt, 'eng_wheel_gun_grip', (0.028, 0.036, 0.11), (0.22, 0.01, 0.875), workshop_rosso_mat, rot=(math.radians(15), 0, math.radians(18)))
    _child_box(rt, 'eng_torque_wrench', (0.36, 0.026, 0.014), (0.18, 0.14, 0.862), anodized_titanium_mat, rot=(0, 0, math.radians(8)))


def build_f1_pit_jack():
    """Dongkrak F1 Carbon Quick-Lift di lantai depan-kiri di luar cincin perunggu mengarah ke hidung #44."""
    rt = _make_root('f1_pit_jack_root', (-3.05, 1.25, tanah), rot_deg=(0.0, 0.0, 34.0))
    # Cradle angkat karbon rendah + lidah garpu depan + pad perunggu
    _child_box(rt, 'f1_jack_cradle', (0.36, 0.14, 0.026), (0.0, 0.06, 0.036), matte_carbon_mat, bevel_w=0.005)
    _child_box(rt, 'f1_jack_fork_l', (0.065, 0.34, 0.018), (-0.14, 0.24, 0.024), matte_carbon_mat, bevel_w=0.004)
    _child_box(rt, 'f1_jack_fork_r', (0.065, 0.34, 0.018), (0.14, 0.24, 0.024), matte_carbon_mat, bevel_w=0.004)
    _child_box(rt, 'f1_jack_pad', (0.22, 0.055, 0.012), (0.0, 0.35, 0.028), anodized_bronze_mat)
    # Poros aluminium tengah + 4 roda pit kompak
    _child_cyl(rt, 'f1_jack_axle', 0.022, 0.42, (0.0, -0.02, 0.042), anodized_titanium_mat, rot=(0, math.pi / 2, 0))
    for wx_j in (-0.21, -0.17, 0.17, 0.21):
        _child_cyl(rt, f'f1_jack_wheel_{wx_j:+.2f}', 0.038, 0.026, (wx_j, -0.02, 0.038), workshop_anthracite_mat, rot=(0, math.pi / 2, 0))
    # Dua tiang tuas karbon tersapu naik ke belakang (~36 deg, tinggi ujung <= 0.58m agar tak menutup area atas)
    _child_cyl(rt, 'f1_jack_handle', 0.014, 0.88, (-0.13, -0.37, 0.31), matte_carbon_mat, rot=(math.radians(54), 0, math.radians(6)))
    _child_cyl(rt, 'f1_jack_handle_r', 0.014, 0.88, (0.13, -0.37, 0.31), matte_carbon_mat, rot=(math.radians(54), 0, math.radians(-6)))
    _child_cyl(rt, 'f1_jack_crossbar', 0.014, 0.38, (0.0, -0.71, 0.56), anodized_titanium_mat, rot=(0, math.pi / 2, 0))
    _child_box(rt, 'f1_jack_trigger', (0.06, 0.035, 0.024), (0.0, -0.70, 0.578), workshop_rosso_mat, bevel_w=0.004)


build_interior_door()
HELMET_PROBE_INFO = build_driver_locker()
build_engineer_station()
build_f1_pit_jack()

# Overhaul perisai Scuderia Ferrari 3D berbahan perunggu 2-nada (~1.5x lebih besar, lebih rendah, dekat rear wing #44)
SHIELD_X = -0.18
SHIELD_Z = tanah + 1.84
SHIELD_W = 1.84
shield_obj = build_carved_bronze_shield(LOGO_SRC, WALL_Y, SHIELD_X, SHIELD_Z, width_m=SHIELD_W)

# --- Kamera --------------------------------------------------------------------
cam_d = bpy.data.cameras.new('Cam')
cam_d.lens = LENS
# Perlebar sensor agar pusat 1920x1080 tetap 1:1 FOV sambil menyertakan margin parallax ±19x11 px
cam_d.sensor_width = 36.0 * (max(W, 1920) / 1920.0)
cam_d.dof.use_dof = True
pusat = (0.0, 0.0, tanah + tinggi * 0.45)
cam_d.dof.focus_distance = (Vector(CAM_LOC) - Vector(pusat)).length
cam_d.dof.aperture_fstop = float(os.environ.get('VITRINE_FSTOP', '5.6'))
cam = link(bpy.data.objects.new('Cam', cam_d))
cam.location = CAM_LOC
tgt = link(bpy.data.objects.new('Tgt', None))
tgt.location = CAM_TGT
con = cam.constraints.new('TRACK_TO')
con.target = tgt
bpy.context.scene.camera = cam

# --- Setup Render Cycles & GPU -------------------------------------------------
sc = bpy.context.scene
sc.render.engine = 'CYCLES'
sc.cycles.samples = SAMPLES
sc.cycles.use_adaptive_sampling = True
sc.cycles.adaptive_threshold = 0.018
sc.cycles.use_denoising = True
sc.cycles.pixel_filter_type = 'BLACKMAN_HARRIS'
sc.cycles.filter_width = 1.15
sc.cycles.max_bounces = 6
sc.cycles.diffuse_bounces = 3
sc.cycles.glossy_bounces = 4
sc.cycles.transmission_bounces = 6
sc.cycles.transparent_max_bounces = 6
sc.view_settings.view_transform = 'AgX'
sc.view_settings.look = 'AgX - Punchy'
sc.view_settings.exposure = float(os.environ.get('VITRINE_EXPOSURE', '0.15'))
sc.render.resolution_x = W_RNDR
sc.render.resolution_y = H_RNDR
sc.render.image_settings.file_format = 'PNG'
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
            print(f'GPU {dtype}: {gpu[0].name}')
            break
except Exception as e:
    print(f'setup GPU gagal, fallback CPU: {e}')

# --- Proyeksi Quad Lirik di Dinding Beton Kiri ---------------------------------
# Posisi masuk ke dalam frame kiri (~115px margin aman), sejajar perisai perunggu,
# dan rasio proyeksi 1920x1080 dikunci mendekati 2.00:1 agar kanvas 2048x1024 1:1.
WALL_LYRIC_RECT = [
    Vector((-4.08, WALL_Y - 0.015, SHIELD_Z + 0.66)),  # kiri-atas
    Vector((-1.42, WALL_Y - 0.015, SHIELD_Z + 0.66)),  # kanan-atas
    Vector((-1.42, WALL_Y - 0.015, SHIELD_Z - 0.67)),  # kanan-bawah
    Vector((-4.08, WALL_Y - 0.015, SHIELD_Z - 0.67)),  # kiri-bawah
]
bpy.context.view_layer.update()
wall_quad_px = []
for pt in WALL_LYRIC_RECT:
    co = world_to_camera_view(sc, cam, pt)
    sx = (co.x - 0.5) * (W / 1920.0) + 0.5
    sy = ((1.0 - co.y) - 0.5) * (H / 1080.0) + 0.5
    wall_quad_px.append([round(sx * 1920.0, 2), round(sy * 1080.0, 2)])
print('WALL_QUAD_PX:', wall_quad_px)

# --- Setup Dunia & Lampu Dinamis per Fase --------------------------------------
w = bpy.data.worlds.get('World') or bpy.data.worlds.new('World')
sc.world = w
w.use_nodes = True
wt = w.node_tree
wt.nodes.clear()
w_out = wt.nodes.new('ShaderNodeOutputWorld')
bg = wt.nodes.new('ShaderNodeBackground')
w_tc = wt.nodes.new('ShaderNodeTexCoord')
w_sep = wt.nodes.new('ShaderNodeSeparateXYZ')
w_ramp = wt.nodes.new('ShaderNodeValToRGB')
w_ramp.color_ramp.elements[0].position = 0.0
w_ramp.color_ramp.elements[1].position = 0.35
wt.links.new(w_tc.outputs['Generated'], w_sep.inputs['Vector'])
wt.links.new(w_sep.outputs['Z'], w_ramp.inputs['Fac'])
wt.links.new(w_ramp.outputs['Color'], bg.inputs['Color'])
wt.links.new(bg.outputs['Background'], w_out.inputs['Surface'])


def set_world_gradient(horizon_rgb, zenith_rgb, strength):
    w_ramp.color_ramp.elements[0].color = (*horizon_rgb, 1.0)
    w_ramp.color_ramp.elements[1].color = (*zenith_rgb, 1.0)
    bg.inputs['Strength'].default_value = strength

light_objs = []


def clear_lights():
    for o in list(light_objs):
        d = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.lights.remove(d)
    light_objs.clear()


def add_sun(nama, azimuth_deg, elev_deg, energy, color, angle_deg=1.8):
    d = bpy.data.lights.new(nama, 'SUN')
    d.energy = energy
    d.color = color
    d.angle = math.radians(angle_deg)
    o = link(bpy.data.objects.new(nama, d))
    az = math.radians(azimuth_deg)
    el = math.radians(elev_deg)
    # Arah datang sinar menuju pusat
    dir_to_sun = Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)))
    o.location = dir_to_sun * 10.0
    o.rotation_euler = (-dir_to_sun).to_track_quat('-Z', 'Y').to_euler()
    light_objs.append(o)
    return o


def add_area(nama, lokasi, tgt_pt, energy, size, color=(1, 1, 1), size_y=None, glossy=False, diffuse=True, shadow=True):
    d = bpy.data.lights.new(nama, 'AREA')
    d.energy = energy
    d.size = size
    if size_y:
        d.shape = 'RECTANGLE'
        d.size_y = size_y
    d.color = color
    d.use_shadow = shadow
    o = link(bpy.data.objects.new(nama, d))
    o.location = lokasi
    arah = Vector(tgt_pt) - Vector(lokasi)
    o.rotation_euler = arah.to_track_quat('-Z', 'Y').to_euler()
    # Matikan glossy reflection agar area light interior tidak membentuk kotak softbox putih di lantai basal
    o.visible_diffuse = diffuse
    o.visible_glossy = glossy
    o.visible_transmission = False
    light_objs.append(o)
    return o


def add_spot(nama, lokasi, tgt_pt, energy, spot_deg, blend, color=(1, 1, 1), radius=0.18, glossy=False, shadow=True):
    d = bpy.data.lights.new(nama, 'SPOT')
    d.energy = energy
    d.spot_size = math.radians(spot_deg)
    d.spot_blend = blend
    d.shadow_soft_size = radius
    d.color = color
    d.use_shadow = shadow
    o = link(bpy.data.objects.new(nama, d))
    o.location = lokasi
    arah = Vector(tgt_pt) - Vector(lokasi)
    o.rotation_euler = arah.to_track_quat('-Z', 'Y').to_euler()
    o.visible_glossy = glossy
    o.visible_transmission = False
    light_objs.append(o)
    return o


def set_exterior_backdrop(ground_rgb, mid_rgb, horizon_rgb, zenith_rgb, strength):
    es_ramp.color_ramp.elements[0].color = (*ground_rgb, 1.0)
    es_ramp.color_ramp.elements[1].color = (*mid_rgb, 1.0)
    es_ramp.color_ramp.elements[2].color = (*horizon_rgb, 1.0)
    es_ramp.color_ramp.elements[3].color = (*zenith_rgb, 1.0)
    es_em.inputs['Strength'].default_value = strength


def set_glass_reflection(r_min, r_max, glossy_rgb, transp_rgb):
    glass_refl_rng.inputs['To Min'].default_value = r_min
    glass_refl_rng.inputs['To Max'].default_value = r_max
    glass_glossy_node.inputs['Color'].default_value = (*glossy_rgb, 1.0)
    glass_transp_node.inputs['Color'].default_value = (*transp_rgb, 1.0)


def set_vista_palette(fore_low, fore_high, mid_low, mid_high, far_low, far_high, haze_col, em_vals, haze_dens=0.0, cove_em=2.4, cove_rgb=(1.0, 0.80, 0.52), ring_em=0.55, haze_em=0.0, plaque_em=0.16, door_em=0.04, locker_em=0.18, screen_em=0.28):
    hf_ramp.color_ramp.elements[0].color = (*fore_low, 1.0)
    hf_ramp.color_ramp.elements[1].color = (*fore_high, 1.0)
    hf_mist.inputs[7].default_value = (*haze_col, 1.0)
    hf_bsdf.inputs['Emission Strength'].default_value = em_vals[0]

    hm_ramp.color_ramp.elements[0].color = (*mid_low, 1.0)
    hm_ramp.color_ramp.elements[1].color = (*mid_high, 1.0)
    hm_mist.inputs[7].default_value = (*haze_col, 1.0)
    hm_bsdf.inputs['Emission Strength'].default_value = em_vals[1]

    hfar_ramp.color_ramp.elements[0].color = (*far_low, 1.0)
    hfar_ramp.color_ramp.elements[1].color = (*far_high, 1.0)
    hfar_mist.inputs[7].default_value = (*haze_col, 1.0)
    hfar_bsdf.inputs['Emission Strength'].default_value = em_vals[2]

    eh_vol.inputs['Color'].default_value = (*haze_col, 1.0)
    eh_vol.inputs['Density'].default_value = haze_dens
    eh_vol.inputs['Emission Color'].default_value = (*haze_col, 1.0)
    eh_vol.inputs['Emission Strength'].default_value = haze_em
    cove_led_em.inputs['Color'].default_value = (*cove_rgb, 1.0)
    cove_led_em.inputs['Strength'].default_value = cove_em
    cove_spill_em.inputs['Color'].default_value = (*cove_rgb, 1.0)
    cove_spill_em.inputs['Strength'].default_value = cove_em * 0.42
    ring_amber_em.inputs['Strength'].default_value = ring_em
    if plaque_bsdf is not None:
        plaque_bsdf.inputs['Emission Strength'].default_value = plaque_em
    door_slit_em.inputs['Strength'].default_value = door_em
    locker_shelf_em.inputs['Strength'].default_value = locker_em
    telemetry_screen_em.inputs['Strength'].default_value = screen_em


def add_cove_spill_lights(cove_rgb, spill_power, ceiling_wash=False):
    # Pendar lembut merata di sepanjang 3 sisi celah plafon beton (belakang, kanan, dan kiri)
    add_area('COVE_SPILL_REAR', (-1.40, 6.22, tanah + 3.05), (-1.40, 6.45, tanah + 2.45), spill_power, 4.8, cove_rgb, size_y=0.38, glossy=False, shadow=False)
    add_area('COVE_SPILL_RIGHT', (1.88, 3.20, tanah + 3.05), (2.25, 3.20, tanah + 2.45), spill_power * 0.85, 0.35, cove_rgb, size_y=4.4, glossy=False, shadow=False)
    add_area('COVE_SPILL_LEFT', (-3.85, 3.90, tanah + 3.05), (-4.10, 3.90, tanah + 2.45), spill_power * 0.45, 0.32, cove_rgb, size_y=4.2, glossy=False, shadow=False)
    if ceiling_wash:
        # Pantulan #FFC982 dari z=tanah+2.30 menghadap atas ke beton plafon (lebar terorientasi searah segmen agar tak muncul kotak tajam)
        add_area('COVE_CEIL_WASH_REAR', (-1.40, 6.20, tanah + 2.30), (-1.40, 6.22, tanah + 3.06), spill_power * 0.85, 4.9, cove_rgb, size_y=0.75, glossy=False, shadow=False)
        ob_wr = add_area('COVE_CEIL_WASH_RIGHT', (1.88, 3.20, tanah + 2.30), (1.92, 3.20, tanah + 3.06), spill_power * 0.72, 0.70, cove_rgb, size_y=4.8, glossy=False, shadow=False)
        ob_wr.rotation_euler[2] += ATRIUM_TILT
        add_area('COVE_CEIL_WASH_LEFT', (-3.85, 3.90, tanah + 2.30), (-3.85, 3.90, tanah + 3.06), spill_power * 0.32, 0.65, cove_rgb, size_y=4.2, glossy=False, shadow=False)


def configure_phase(phase):
    clear_lights()
    if phase == 'morning':
        # 07:45 Morning: langit fajar cerah berkilau & lembah berkabut ringan, cove redup hangat (#FFF1DE / 0.45)
        set_glass_reflection(0.08, 0.18, (0.64, 0.63, 0.62), (0.94, 0.92, 0.90))
        set_world_gradient((0.92, 0.86, 0.74), (0.36, 0.60, 0.90), 1.25)
        set_exterior_backdrop((0.74, 0.72, 0.68), (0.94, 0.84, 0.66), (1.0, 0.76, 0.48), (0.38, 0.64, 0.94), 1.55)
        set_vista_palette(
            (0.05, 0.10, 0.03), (0.12, 0.19, 0.06),
            (0.12, 0.17, 0.10), (0.24, 0.29, 0.21),
            (0.38, 0.44, 0.54), (0.56, 0.62, 0.72),
            (0.84, 0.85, 0.88), (0.14, 0.34, 0.65),
            haze_dens=0.0075, cove_em=0.45, cove_rgb=(1.0, 0.883, 0.723), ring_em=0.45, plaque_em=0.14,
        )
        sc.view_settings.exposure = 0.48
        add_sun('SUN_MAIN', -44.0, 20.5, 10.6, (1.0, 0.90, 0.78), angle_deg=3.6)
        add_area('WALL_RIGHT_BOUNCE', (1.58, 5.75, tanah + 1.55), (0.85, WALL_Y, tanah + 2.05), 95, 3.0, (0.94, 0.88, 0.82), size_y=2.2)
        add_area('EXT_DAY_BOUNCE', (atrium_x(16.0) + 4.5, 16.0, tanah + 2.2), (atrium_x(16.0) + 9.2, 16.0, tanah + 0.9), 180, 8.0, (0.96, 0.92, 0.86), size_y=2.5)
        add_area('SKYLIGHT_COOL', (-2.9, 6.2, tanah + 3.15), (-2.9, 7.5, tanah + 1.5), 34, 2.4, (0.74, 0.84, 0.96), size_y=1.0)
        add_area('WARM_BOUNCE', (2.0, 0.4, 0.45), (-0.2, 2.2, 0.85), 145, 3.2, (0.96, 0.91, 0.86))
        add_area('CAR_FRONT_FILL', (-2.6, -2.8, 1.35), (0.25, -0.4, 0.35), 118, 2.8, (0.92, 0.93, 0.96))
        add_area('CAR_GLASS_FILL', (2.2, -0.8, 1.15), (0.1, 0.6, 0.45), 210, 2.4, (0.96, 0.94, 0.90))
        add_cove_spill_lights((1.0, 0.883, 0.723), 4.0)

    elif phase == 'afternoon':
        # 13:15 Afternoon: langit biru cerah, perbukitan meluruh halus di kabut jarak, cove nyaris mati (#FFF6EB / 0.20)
        set_glass_reflection(0.08, 0.18, (0.64, 0.63, 0.62), (0.94, 0.92, 0.90))
        set_world_gradient((0.88, 0.94, 1.0), (0.28, 0.56, 0.94), 1.35)
        set_exterior_backdrop((0.72, 0.82, 0.92), (0.76, 0.88, 0.98), (0.56, 0.78, 0.98), (0.22, 0.52, 0.92), 1.65)
        set_vista_palette(
            (0.06, 0.13, 0.04), (0.16, 0.26, 0.08),
            (0.14, 0.22, 0.12), (0.28, 0.36, 0.24),
            (0.36, 0.48, 0.62), (0.52, 0.64, 0.76),
            (0.84, 0.90, 0.96), (0.14, 0.32, 0.68),
            haze_dens=0.0045, cove_em=0.20, cove_rgb=(1.0, 0.922, 0.831), ring_em=0.40, plaque_em=0.14,
        )
        sc.view_settings.exposure = 0.52
        add_sun('SUN_MAIN', -40.0, 29.0, 12.2, (1.0, 0.97, 0.92), angle_deg=2.4)
        add_area('WALL_RIGHT_BOUNCE', (1.58, 5.75, tanah + 1.55), (0.85, WALL_Y, tanah + 2.05), 105, 3.0, (0.96, 0.95, 0.94), size_y=2.2)
        add_area('EXT_DAY_BOUNCE', (atrium_x(16.0) + 4.5, 16.0, tanah + 2.2), (atrium_x(16.0) + 9.2, 16.0, tanah + 0.9), 260, 8.0, (0.98, 0.98, 1.0), size_y=2.5)
        add_area('SKYLIGHT_FILL', (-2.8, 6.2, tanah + 3.15), (-2.8, 7.5, tanah + 1.5), 38, 2.4, (0.78, 0.86, 0.98), size_y=1.0)
        add_area('WARM_BOUNCE', (2.0, 0.4, 0.50), (-0.2, 2.2, 0.85), 175, 3.2, (0.98, 0.97, 0.96))
        add_area('CAR_FRONT_FILL', (-2.6, -2.8, 1.35), (0.25, -0.4, 0.38), 125, 2.8, (0.94, 0.96, 0.98))
        add_area('CAR_GLASS_FILL', (2.2, -0.8, 1.15), (0.1, 0.6, 0.45), 225, 2.4, (0.98, 0.98, 1.0))
        add_cove_spill_lights((1.0, 0.922, 0.831), 2.0)

    elif phase == 'golden':
        # 17:15 Golden Hour: langit senja amber jenuh, cove hangat lembut (#FFD194 / 0.85)
        set_glass_reflection(0.08, 0.18, (0.64, 0.63, 0.62), (0.94, 0.92, 0.90))
        set_world_gradient((1.0, 0.56, 0.16), (0.28, 0.40, 0.60), 1.22)
        set_exterior_backdrop((0.52, 0.28, 0.10), (0.96, 0.48, 0.14), (1.0, 0.62, 0.18), (0.48, 0.46, 0.58), 1.85)
        set_vista_palette(
            (0.06, 0.09, 0.02), (0.18, 0.18, 0.05),
            (0.22, 0.17, 0.10), (0.40, 0.30, 0.18),
            (0.54, 0.38, 0.26), (0.82, 0.56, 0.32),
            (0.96, 0.68, 0.36), (0.22, 0.40, 0.75),
            haze_dens=0.0065, cove_em=0.85, cove_rgb=(1.0, 0.638, 0.296), ring_em=0.72, plaque_em=0.16,
        )
        sc.view_settings.exposure = 0.52
        add_sun('SUN_MAIN', -36.0, 17.5, 13.8, (1.0, 0.64, 0.26), angle_deg=3.2)
        add_area('WALL_RIGHT_BOUNCE', (1.58, 5.75, tanah + 1.55), (0.85, WALL_Y, tanah + 2.05), 165, 3.0, (1.0, 0.50, 0.16), size_y=2.2)
        add_area('EXT_DAY_BOUNCE', (atrium_x(16.0) + 4.5, 16.0, tanah + 2.2), (atrium_x(16.0) + 9.2, 16.0, tanah + 0.9), 210, 8.0, (1.0, 0.76, 0.46), size_y=2.5)
        add_area('CLERESTORY_COOL', (-3.1, 6.3, tanah + 3.15), (-3.0, 7.5, tanah + 1.6), 24, 2.2, (0.56, 0.68, 0.94), size_y=1.0)
        add_area('WARM_BOUNCE', (2.0, 0.4, 0.45), (-0.2, 2.2, 0.85), 205, 3.2, (1.0, 0.70, 0.36))
        add_area('CAR_FRONT_FILL', (-2.6, -2.8, 1.35), (0.25, -0.4, 0.38), 115, 2.8, (0.92, 0.88, 0.84))
        add_area('CAR_RIM_LEFT', (-2.4, 1.4, 1.25), (0.0, 0.2, 0.42), 85, 2.2, (1.0, 0.76, 0.46))
        add_area('CAR_GLASS_FILL', (2.2, -0.8, 1.15), (0.1, 0.6, 0.45), 255, 2.4, (1.0, 0.82, 0.58))
        add_spot('SHIELD_GRAZE', (1.2, 4.4, tanah + 2.85), (SHIELD_X, WALL_Y, SHIELD_Z), 210, 38, 0.70, (1.0, 0.74, 0.44), radius=0.26)
        add_cove_spill_lights((1.0, 0.638, 0.296), 9.0)

    elif phase == 'night':
        # 21:30 Night: Fine-tuned Museum Wall-Washer, balanced uplights, concrete detail recovery & #FFC982 uniform cove wash
        set_glass_reflection(0.06, 0.16, (0.36, 0.38, 0.43), (0.88, 0.90, 0.93))
        set_world_gradient((0.028, 0.056, 0.145), (0.010, 0.022, 0.068), 0.78)
        set_exterior_backdrop((0.022, 0.044, 0.115), (0.042, 0.088, 0.22), (0.068, 0.128, 0.30), (0.025, 0.058, 0.16), 1.10)
        set_vista_palette(
            (0.012, 0.024, 0.018), (0.024, 0.044, 0.030),
            (0.016, 0.032, 0.068), (0.028, 0.056, 0.118),
            (0.022, 0.048, 0.115), (0.042, 0.082, 0.175),
            (0.008, 0.018, 0.048), (0.05, 0.22, 0.42),
            haze_dens=0.011, cove_em=1.45, cove_rgb=(1.0, 0.584, 0.223), ring_em=1.15, haze_em=0.024, plaque_em=0.22,
            door_em=0.10, locker_em=0.85, screen_em=0.68,
        )
        sc.view_settings.exposure = 0.40

        # Layer 1 — Overhead Car Softbox & Recovery Bounce Dinding Beton Belakang (angkat area crushed black 10-15%)
        add_spot('GALLERY_CAR_SOFTBOX', (-0.08, 0.10, tanah + 2.98), (0.05, 0.25, tanah + 0.08), 1360, 62, 0.95, (1.0, 0.812, 0.604), radius=0.62, glossy=True)
        add_area('GALLERY_CAR_POOL', (0.04, 0.15, tanah + 2.96), (0.04, 0.15, tanah), 260, 1.5, (1.0, 0.812, 0.604), size_y=3.0, glossy=False)
        add_area('CAR_FRONT_FILL', (-2.4, -2.5, 1.30), (0.15, -0.35, 0.38), 32, 2.6, (0.58, 0.72, 0.96), shadow=False)
        add_area('GALLERY_WALL_AMBIENT_BOUNCE', (-2.2, 2.2, tanah + 1.10), (-2.2, WALL_Y, tanah + 1.80), 38, 7.5, (0.72, 0.56, 0.44), size_y=3.2, glossy=False, shadow=False)

        # Layer 2 — Museum Wall-Washer Perisai Ferrari (#FFD296, 35.0 deg / 0.611 rad, penumbra 0.94, terpusat ke atas agar membasuh 100% perisai)
        add_spot('GALLERY_SHIELD_PIN', (-0.08, 4.70, tanah + 3.01), (SHIELD_X, WALL_Y, SHIELD_Z + 0.16), 1380, 35.0, 0.94, (1.0, 0.644, 0.305), radius=0.16, glossy=True)

        # Layer 3 — Tightened Rear Wing/T-cam/Tire Rim (#FFE0B8) & Cool Midnight Window Fill (#3B5B8A, ~7500K vs 3000K kontras)
        add_spot('REAR_MUSEUM_RIM', (-1.85, 4.10, tanah + 2.55), (-0.35, 1.45, tanah + 0.78), 420, 44.0, 0.88, (1.0, 0.745, 0.481), radius=0.28, glossy=True, shadow=False)
        add_area('NIGHT_WINDOW_COOL', (atrium_x(1.60) - 0.16, 1.60, tanah + 1.55), (0.15, -0.30, tanah + 0.38), 175, 4.0, (0.044, 0.105, 0.254), size_y=1.8, glossy=True, shadow=False)

        # Layer 4 — Recessed Ceiling Cove Amber (#FFC982) + Upward Ceiling Bounce & Specular Plakat Lantai + Aksen Properti Workshop
        add_area('PLAQUE_SPEC_RIM', (-1.8, -1.2, tanah + 2.75), (-2.717, -1.176, tanah + 0.003), 30, 2.6, (1.0, 0.78, 0.46), glossy=True, diffuse=False, shadow=False)
        add_area('LOCKER_SHELF_LIGHT', (-2.91, 7.12, tanah + 0.76), (-2.91, 7.24, tanah + 0.40), 14.0, 0.65, (1.0, 0.74, 0.42), size_y=0.20, glossy=True, shadow=False)
        add_spot('HELMET_NIGHT_PIN', (-2.55, 6.20, tanah + 2.35), (-2.70, 7.22, tanah + 1.00), 26, 16.0, 0.85, (1.0, 0.84, 0.64), radius=0.08, glossy=True, shadow=False)
        add_spot('DOOR_ACCENT_WASH', (1.34, 7.12, tanah + 2.94), (1.34, 7.58, tanah + 1.55), 58, 28.0, 0.92, (1.0, 0.76, 0.48), radius=0.14, glossy=True, shadow=False)
        add_area('PROPS_SPEC_CATCH', (-1.0, 1.0, tanah + 2.45), (-2.65, 3.0, tanah + 0.45), 76, 3.6, (0.95, 0.85, 0.74), size_y=1.8, glossy=True, diffuse=False, shadow=False)
        add_cove_spill_lights((1.0, 0.584, 0.223), 7.5, ceiling_wash=True)

        # 3 Soft Varied Ground Uplights (diturunkan ~18% agar fokus visual utama terkunci di galeri dalam)
        night_uplights = [
            (11.3, 94, 94, 0.94, 0.25, 1.24, (1.0, 0.65, 0.27)),
            (13.6, 115, 102, 0.96, 0.28, 1.50, (1.0, 0.69, 0.31)),
            (15.9, 80, 90, 0.93, 0.24, 1.16, (1.0, 0.63, 0.25)),
        ]
        for idx_u, (uy, upwr, udeg, ublend, urad, uaimz, ucol) in enumerate(night_uplights):
            ux = atrium_x(uy) + 8.98
            add_spot(
                f'WALL_UPLIGHT_{idx_u}',
                (ux, uy, tanah + 0.06),
                (atrium_x(uy) + 9.45, uy, tanah + uaimz),
                upwr, udeg, ublend, ucol, radius=urad, glossy=True,
            )
    else:
        raise ValueError(f'Fase tidak dikenal: {phase}')


def _lanczos_downscale(path, dst_w, dst_h):
    if SSAA <= 1 or not os.path.exists(path):
        return
    subprocess.run(
        [
            '/usr/bin/python3', '-c',
            f"from PIL import Image; im = Image.open({path!r}); "
            f"im.resize(({dst_w}, {dst_h}), Image.Resampling.LANCZOS).save({path!r})",
        ],
        check=True,
    )


def render_outdoor_mask():
    """Render masker 1:1 3D-occluded untuk hujan (R=eksterior di balik kaca, G=aspal/trotoar outdoor)."""
    def _mk_emit(mname, rgb):
        m = bpy.data.materials.new(mname)
        m.use_nodes = True
        nt = m.node_tree
        nt.nodes.clear()
        em = nt.nodes.new('ShaderNodeEmission')
        em.inputs['Color'].default_value = (*rgb, 1.0)
        em.inputs['Strength'].default_value = 1.0
        out_n = nt.nodes.new('ShaderNodeOutputMaterial')
        nt.links.new(em.outputs['Emission'], out_n.inputs['Surface'])
        return m

    m_in = _mk_emit('_mask_indoor', (0.0, 0.0, 0.0))
    m_air = _mk_emit('_mask_outdoor_air', (1.0, 0.0, 0.0))
    m_gnd = _mk_emit('_mask_outdoor_ground', (1.0, 1.0, 0.0))

    ground_prefixes = (
        'exterior_concrete_apron', 'exterior_asphalt_tarmac',
        'exterior_paddock_stripe', 'exterior_fiorano_kerb_', 'exterior_outer_road_curb',
    )
    air_prefixes = (
        'exterior_sky', 'ext_hill_', 'ext_cypress_', 'exterior_courtyard_',
        'exterior_grass_', 'pool_terrace_coping',
    )
    skip_names = {'atrium_glass_wall', 'exterior_haze_box', 'upper_sun_baffle'}

    saved = {
        'use_nodes': sc.use_nodes,
        'res_x': sc.render.resolution_x,
        'res_y': sc.render.resolution_y,
        'samples': sc.cycles.samples,
        'max_bounces': sc.cycles.max_bounces,
        'denoise': sc.cycles.use_denoising,
        'vt': sc.view_settings.view_transform,
        'look': sc.view_settings.look,
        'exp': sc.view_settings.exposure,
        'hide': {},
        'mats': {},
    }
    try:
        sc.use_nodes = False
        clear_lights()
        set_world_gradient((1.0, 0.0, 0.0), (1.0, 0.0, 0.0), 1.0)
        for o in bpy.data.objects:
            saved['hide'][o.name] = o.hide_render
            if o.name in skip_names:
                o.hide_render = True
                continue
            if o.type == 'MESH':
                saved['mats'][o.name] = list(o.data.materials)
                nlow = o.name.lower()
                if any(nlow.startswith(p) for p in ground_prefixes):
                    target_m = m_gnd
                elif any(nlow.startswith(p) for p in air_prefixes):
                    target_m = m_air
                else:
                    target_m = m_in
                o.data.materials.clear()
                o.data.materials.append(target_m)

        sc.render.resolution_x = W
        sc.render.resolution_y = H
        sc.cycles.samples = 4
        sc.cycles.max_bounces = 0
        sc.cycles.use_denoising = False
        sc.view_settings.view_transform = 'Standard'
        try:
            sc.view_settings.look = 'None'
        except TypeError:
            pass
        sc.view_settings.exposure = 0.0
        sc.render.filepath = OUTDOOR_MASK
        bpy.ops.render.render(write_still=True)
        print(f'TULIS {OUTDOOR_MASK} ({W}x{H})')
    finally:
        for o in bpy.data.objects:
            if o.name in saved['hide']:
                o.hide_render = saved['hide'][o.name]
            if o.name in saved['mats']:
                o.data.materials.clear()
                for om in saved['mats'][o.name]:
                    o.data.materials.append(om)
        sc.use_nodes = saved['use_nodes']
        sc.render.resolution_x = saved['res_x']
        sc.render.resolution_y = saved['res_y']
        sc.cycles.samples = saved['samples']
        sc.cycles.max_bounces = saved['max_bounces']
        sc.cycles.use_denoising = saved['denoise']
        sc.view_settings.view_transform = saved['vt']
        try:
            sc.view_settings.look = saved['look']
        except TypeError:
            pass
        sc.view_settings.exposure = saved['exp']
        for dm in (m_in, m_air, m_gnd):
            bpy.data.materials.remove(dm)


# --- Render Beauty Phases + Depth ----------------------------------------------
if os.environ.get('VITRINE_DRY_RUN') == '1':
    print('HELMET_PROBE_JSON:' + json.dumps(HELMET_PROBE_INFO))
    sys.exit(0)

if os.environ.get('VITRINE_MASK_ONLY') == '1':
    render_outdoor_mask()
    sys.exit(0)

phases = ['morning', 'afternoon', 'golden', 'night'] if PHASE_REQ == 'all' else [PHASE_REQ]

vl = bpy.context.view_layer
vl.use_pass_z = True
vl.cycles.denoising_store_passes = True
sc.cycles.denoising_input_passes = 'RGB_ALBEDO_NORMAL'

for idx_p, phase in enumerate(phases):
    configure_phase(phase)
    phase_out = os.path.join(FRAMES_DIR, f'hero-{phase}.png')

    if idx_p == 0:
        # Render beauty + Z depth sekaligus pada fase pertama
        sc.use_nodes = True
        ct = sc.node_tree
        ct.nodes.clear()
        rl = ct.nodes.new('CompositorNodeRLayers')
        comp = ct.nodes.new('CompositorNodeComposite')
        mr = ct.nodes.new('CompositorNodeMapRange')
        mr.inputs['From Min'].default_value = 1.0
        mr.inputs['From Max'].default_value = 22.0
        mr.inputs['To Min'].default_value = 1.0
        mr.inputs['To Max'].default_value = 0.0
        fo = ct.nodes.new('CompositorNodeOutputFile')
        fo.format.file_format = 'PNG'
        fo.base_path = os.path.dirname(DEPTH)
        ct.links.new(rl.outputs['Image'], comp.inputs['Image'])
        ct.links.new(rl.outputs['Depth'], mr.inputs['Value'])
        ct.links.new(mr.outputs['Value'], fo.inputs['Image'])
        sebelum = set(os.listdir(os.path.dirname(DEPTH)))
    else:
        sc.use_nodes = False

    sc.render.filepath = phase_out
    bpy.ops.render.render(write_still=True)
    _lanczos_downscale(phase_out, W, H)
    print(f'TULIS {phase_out} ({W}x{H} Lanczos SSAA)')

    if idx_p == 0:
        baru = [
            f for f in sorted(set(os.listdir(os.path.dirname(DEPTH))) - sebelum)
            if f.lower().endswith('.png')
        ]
        if baru:
            os.replace(os.path.join(os.path.dirname(DEPTH), baru[0]), DEPTH)
            _lanczos_downscale(DEPTH, W, H)
            print(f'TULIS {DEPTH}')
        else:
            print('WARNING: pass depth tidak tertulis oleh compositor')

# Pastikan hero.png default menunjuk/menyalin golden (atau fase tunggal yang dirender)
default_phase = 'golden' if 'golden' in phases else phases[0]
default_src = os.path.join(FRAMES_DIR, f'hero-{default_phase}.png')
if os.path.exists(default_src) and OUT != default_src:
    shutil.copyfile(default_src, OUT)
    print(f'TULIS {OUT} (salinan {default_phase})')

# --- Render Wall Micro-Texture / AO untuk Shader Proyeksi Lirik ----------------
# Hanya dinding belakang yang dirender dengan pencahayaan netral datar agar
# shader proyeksi lirik di runtime bisa mengalikan cahaya teks dengan tekstur mikro beton.
sc.use_nodes = False
clear_lights()
set_world_gradient((0.35, 0.35, 0.35), (0.35, 0.35, 0.35), 1.0)
add_area('WALL_FLAT', (-3.5, 2.0, tanah + 2.2), (-3.5, WALL_Y, SHIELD_Z), 220, 6.0, (1.0, 1.0, 1.0))

saved_hide = {}
for o in bpy.data.objects:
    saved_hide[o.name] = o.hide_render
    if o.type != 'CAMERA' and o.type != 'LIGHT' and o.name != 'dinding_belakang':
        o.hide_render = True

sc.cycles.samples = 24
sc.render.resolution_x = W
sc.render.resolution_y = H
sc.view_settings.view_transform = 'Standard'
try:
    sc.view_settings.look = 'None'
except TypeError:
    pass
sc.view_settings.exposure = 0.0
sc.render.filepath = WALL_MICRO
bpy.ops.render.render(write_still=True)
print(f'TULIS {WALL_MICRO}')

for o in bpy.data.objects:
    o.hide_render = saved_hide.get(o.name, False)

render_outdoor_mask()

# --- Streamline 2D Vector SDF Kontinu (bebas phase bleed & nol putus-putus) ----
N_JALUR = int(os.environ.get('VITRINE_STREAMS', '16'))
DS = float(os.environ.get('VITRINE_STREAM_DS', '0.020'))
INFLU = float(os.environ.get('VITRINE_STREAM_INFLU', '1.15'))
PUSH = float(os.environ.get('VITRINE_STREAM_PUSH', '2.0'))
RESTORE = float(os.environ.get('VITRINE_STREAM_RESTORE', '0.16'))
SMOOTH = int(os.environ.get('VITRINE_STREAM_SMOOTH', '24'))
WAKE = float(os.environ.get('VITRINE_STREAM_WAKE', '0.55'))
RADIUS = float(os.environ.get('VITRINE_STREAM_R', '0.0072'))
LEBAR = float(os.environ.get('VITRINE_STREAM_W', '0.88'))
TINGGI_SEED = float(os.environ.get('VITRINE_STREAM_Z', '0.82'))
Y_AWAL = lo[1] - 0.65
Y_AKHIR = hi[1] + 2.8


def car_ray(objs, origin, arah, jarak):
    terpendek = None
    for o in objs:
        inv = o.matrix_world.inverted()
        ol = inv @ Vector(origin)
        dl = (inv.to_3x3() @ Vector(arah)).normalized()
        hit, loc, nrm, _idx = o.ray_cast(ol, dl)
        if not hit:
            continue
        d = (loc - ol).length
        if d > jarak:
            continue
        if terpendek is None or d < terpendek[0]:
            n = (o.matrix_world.to_3x3().inverted().transposed() @ Vector(nrm)).normalized()
            terpendek = (d, n)
    return terpendek


def haluskan(pts, iterasi=None):
    if len(pts) < 5:
        return pts
    for _ in range(SMOOTH if iterasi is None else iterasi):
        baru = [pts[0]]
        for i in range(1, len(pts) - 1):
            baru.append((pts[i - 1] + pts[i] * 2.0 + pts[i + 1]) / 4.0)
        baru.append(pts[-1])
        pts = baru
    return pts


def dorong_keluar(pts, jarak=0.07):
    n = len(pts)
    for i, p in enumerate(pts):
        arah = pts[min(i + 1, n - 1)] - pts[max(i - 1, 0)]
        if arah.length < 1e-7:
            continue
        r = car_ray(meshes, p, arah.normalized(), jarak)
        if r:
            d, nm = r
            p += nm * (jarak - d)
    return pts


KOLOM, BARIS = 4, 4


def jalur(lane):
    rng = random.Random(1000 + lane)
    col, row = lane % KOLOM, lane // KOLOM
    x = -LEBAR + (col + 0.5) * (2 * LEBAR / KOLOM) + rng.uniform(-0.06, 0.06)
    u = (row + 0.5) / BARIS
    z = tanah + 0.05 + TINGGI_SEED * (u ** 1.55) + rng.uniform(-0.03, 0.03)
    p = Vector((x, Y_AWAL, z))
    v = Vector((0.0, 1.0, 0.0))
    basis = Vector((0.0, 1.0, 0.0))
    pts = []
    dekat = 0.0
    for _ in range(int((Y_AKHIR - Y_AWAL) / DS)):
        pts.append(p.copy())
        r = car_ray(meshes, p, v, INFLU)
        if r:
            d, n = r
            w = (1.0 - d / INFLU) ** 1.3
            dekat = max(dekat, w)
            v = v + n * (w * PUSH)
        if p.z < tanah + 0.09:
            v.z += (tanah + 0.09 - p.z) * 0.9
        v = (v + basis * RESTORE).normalized()
        p = p + v * DS
        if abs(p.x) > 3.1 or p.z > tanah + 2.6:
            break
    pts = dorong_keluar(haluskan(pts))
    y_wake = hi[1] + 0.1
    sisi = 1.0 if x >= 0 else -1.0
    for q in pts:
        if q.y <= y_wake or dekat <= 0.08:
            continue
        g = min((q.y - y_wake) / 3.8, 1.0) * min(dekat, 1.0) * WAKE
        q.x += g * (0.18 * math.sin(1.8 * q.y + lane * 2.1) + 0.22 * sisi)
        q.z += g * (0.13 * math.sin(1.4 * q.y + lane * 1.3) + 0.09)
    return haluskan(pts, 4)


def stream_material():
    m = bpy.data.materials.new('streamline')
    m.use_nodes = True
    t = m.node_tree
    t.nodes.clear()
    cc = t.nodes.new('ShaderNodeCombineColor')
    em = t.nodes.new('ShaderNodeEmission')
    em.inputs['Strength'].default_value = 1.0
    out = t.nodes.new('ShaderNodeOutputMaterial')
    for nm, sock in (('flowS', 'Red'), ('flowLane', 'Green'), ('flowW', 'Blue')):
        a = t.nodes.new('ShaderNodeAttribute')
        a.attribute_name = nm
        t.links.new(a.outputs['Fac'], cc.inputs[sock])
    t.links.new(cc.outputs[0], em.inputs['Color'])
    t.links.new(em.outputs[0], out.inputs['Surface'])
    return m


def tube(pts, lane, material, ring=8):
    n = len(pts)
    if n < 4:
        return None
    verts, faces, s_at, lane_at, w_at = [], [], [], [], []
    for i, p in enumerate(pts):
        t = i / (n - 1)
        tang = pts[min(i + 1, n - 1)] - pts[max(i - 1, 0)]
        if tang.length < 1e-7:
            tang = Vector((0, 1, 0))
        tang.normalize()
        up = Vector((0, 0, 1)) if abs(tang.z) < 0.95 else Vector((0, 1, 0))
        a = tang.cross(up).normalized()
        b = tang.cross(a).normalized()
        # Pudar halus di kedua ujung tanpa menyusut di bawah ketebalan 1.5px subpixel
        pudar = (min(1.0, (1.0 - t) / 0.35) ** 0.85) * (min(1.0, t / 0.08) ** 0.65)
        r = RADIUS * (0.36 + 0.64 * pudar)
        for k in range(ring):
            ang = math.tau * k / ring
            verts.append(p + (a * math.cos(ang) + b * math.sin(ang)) * r)
            s_at.append(t)
            lane_at.append(lane / max(N_JALUR - 1, 1))
            w_at.append(0.45 + 0.55 * pudar)
    for i in range(n - 1):
        for k in range(ring):
            o = i * ring
            faces.append((
                o + k, o + (k + 1) % ring,
                o + ring + (k + 1) % ring, o + ring + k,
            ))
    me = bpy.data.meshes.new(f'stream_{lane:02d}')
    me.from_pydata([tuple(v) for v in verts], [], faces)
    me.validate()
    me.update()
    for nm, vals in (('flowS', s_at), ('flowLane', lane_at), ('flowW', w_at)):
        at = me.attributes.new(nm, 'FLOAT', 'POINT')
        for i, val in enumerate(vals):
            at.data[i].value = val
    ob = link(bpy.data.objects.new(f'stream_{lane:02d}', me))
    ob.data.materials.append(material)
    ob.visible_shadow = False
    return ob


def bake_lines_sdf(curves_3d, out_path, w_px, h_px, max_spread=8.5):
    """Bake 2D Signed Distance Field kurva aliran dengan R=flowS, G=flowLane, B=flowW konstan di seluruh envelope."""
    best_d = np.full((h_px, w_px), 1e6, dtype=np.float32)
    out_r = np.zeros((h_px, w_px), dtype=np.float32)
    out_g = np.zeros((h_px, w_px), dtype=np.float32)
    out_b = np.zeros((h_px, w_px), dtype=np.float32)
    cam_v = Vector(CAM_LOC)
    r_pad = int(math.ceil(max_spread)) + 2

    for lane_idx, pts in curves_3d:
        n = len(pts)
        if n < 4:
            continue
        lane_val = lane_idx / max(N_JALUR - 1, 1)
        proj = []
        for i, p in enumerate(pts):
            co = world_to_camera_view(sc, cam, p)
            sx = co.x * w_px
            sy = (1.0 - co.y) * h_px
            dv = p - cam_v
            dl = dv.length
            vis = (co.z > 0.1) and (car_ray(meshes, cam_v, dv / max(dl, 1e-6), max(0.0, dl - 0.04)) is None)
            t = i / (n - 1)
            pudar = (min(1.0, (1.0 - t) / 0.35) ** 0.85) * (min(1.0, t / 0.08) ** 0.65)
            w_val = 0.45 + 0.55 * pudar
            proj.append((sx, sy, t, w_val, vis))

        # Buang pulau terlihat sangat pendek (< 12 titik / ~35px) agar tidak muncul potongan kecil di sela floor/ban
        n_pts = len(proj)
        vis_arr = [p[4] for p in proj]
        idx_run = 0
        while idx_run < n_pts:
            if not vis_arr[idx_run]:
                idx_run += 1
                continue
            end_run = idx_run
            while end_run < n_pts and vis_arr[end_run]:
                end_run += 1
            if end_run - idx_run < 12:
                for k_off in range(idx_run, end_run):
                    sx, sy, t_v, w_v, _ = proj[k_off]
                    proj[k_off] = (sx, sy, t_v, w_v, False)
            idx_run = end_run

        for i in range(n - 1):
            x0, y0, t0, w0, v0 = proj[i]
            x1, y1, t1, w1, v1 = proj[i + 1]
            if not (v0 and v1):
                continue
            bx0 = max(0, int(math.floor(min(x0, x1) - r_pad)))
            bx1 = min(w_px, int(math.ceil(max(x0, x1) + r_pad)) + 1)
            by0 = max(0, int(math.floor(min(y0, y1) - r_pad)))
            by1 = min(h_px, int(math.ceil(max(y0, y1) + r_pad)) + 1)
            if bx1 <= bx0 or by1 <= by0:
                continue
            gx, gy = np.meshgrid(
                np.arange(bx0, bx1, dtype=np.float32) + 0.5,
                np.arange(by0, by1, dtype=np.float32) + 0.5,
            )
            dx, dy = x1 - x0, y1 - y0
            seg_l2 = dx * dx + dy * dy + 1e-8
            h = np.clip(((gx - x0) * dx + (gy - y0) * dy) / seg_l2, 0.0, 1.0)
            dist = np.hypot(gx - (x0 + h * dx), gy - (y0 + h * dy))
            # Redup halus tepi oklusi ketika salah satu ujung segmen masuk ke belakang bodi
            edge_vis = 1.0 if (v0 and v1) else (1.0 - h if v0 else h)
            w_seg = (w0 + (w1 - w0) * h) * (0.25 + 0.75 * edge_vis)

            sub_d = best_d[by0:by1, bx0:bx1]
            mask = dist < sub_d
            if np.any(mask):
                sub_d[mask] = dist[mask]
                out_r[by0:by1, bx0:bx1][mask] = (t0 + (t1 - t0) * h)[mask]
                out_g[by0:by1, bx0:bx1][mask] = lane_val
                out_b[by0:by1, bx0:bx1][mask] = w_seg[mask]

    alpha = np.clip(1.0 - best_d / max_spread, 0.0, 1.0)
    rgba = np.stack([out_r, out_g, out_b, alpha], axis=-1)
    rgba = np.clip(rgba * 255.0 + 0.5, 0, 255).astype(np.uint8)
    raw_bin = out_path + '.raw.npy'
    np.save(raw_bin, rgba)
    subprocess.run(
        [
            '/usr/bin/python3', '-c',
            f"import numpy as np, os; from PIL import Image; "
            f"arr = np.load({raw_bin!r}); Image.fromarray(arr, 'RGBA').save({out_path!r}); os.remove({raw_bin!r})",
        ],
        check=True,
    )


curves_3d = [(lane, jalur(lane)) for lane in range(N_JALUR)]
print(f'streamline SDF: {len(curves_3d)} jalur ({W}x{H})')
bake_lines_sdf(curves_3d, LINES, W, H)
print(f'TULIS {LINES} (HERO_LINES_SDF)')

# Simpan metadata proyeksi dinding untuk vitrine.js
meta = {
    'wall_quad_1920x1080': wall_quad_px,
    'wall_y': WALL_Y,
    'shield_center': [SHIELD_X, WALL_Y, SHIELD_Z],
    'phases': phases,
}
with open(META_OUT, 'w', encoding='utf-8') as fh:
    json.dump(meta, fh, indent=2)
print(f'TULIS {META_OUT}')
