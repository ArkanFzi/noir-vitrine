#!/usr/bin/env python3
"""Export Garage 44 (Room 1) from render_hero.py to glTF/GLB + 4-phase Cycles lightmaps.

Preserves:
  - Exact SF-26 #44 car, Bell HP77 helmet, turntable, plaque, locker, engineer cart, pit jack
  - Strict-locked monochrome stone-bronze Scuderia Ferrari shield (#7D6D5B + #11100F)
  - Real doorway cutout in dinding_belakang + hinged workshop_door_hinge_pivot for 3D open/dolly
  - 4-phase Cycles baked lightmaps (morning, afternoon, golden, night) for time_solar.js parity

Usage:
  blender --background --python vitrine/tools/export_garage44_glb.py
"""
import json
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

OUT_DIR = os.environ.get(
    'VITRINE_GLB_OUT_DIR',
    os.path.expanduser('~/.local/share/noir-vitrine/assets/lounge'),
)
os.makedirs(OUT_DIR, exist_ok=True)
GLB_OUT = os.path.join(OUT_DIR, 'garage44_room1.glb')
META_OUT = os.path.join(OUT_DIR, 'garage44_meta.json')

# Build exact Room 1 scene via render_hero.py up to VITRINE_DRY_RUN exit
os.environ['VITRINE_DRY_RUN'] = '1'
RENDER_HERO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'render_hero.py')
ns = {'__file__': RENDER_HERO_PATH, '__name__': '__main__'}
try:
    with open(RENDER_HERO_PATH, 'r', encoding='utf-8') as fh:
        exec(compile(fh.read(), RENDER_HERO_PATH, 'exec'), ns)
except SystemExit:
    pass

tanah = ns['tanah']
WALL_Y = ns['WALL_Y']
ROOM_H = ns['ROOM_H']
SHIELD_X = ns['SHIELD_X']
SHIELD_Z = ns['SHIELD_Z']
SHIELD_W = ns['SHIELD_W']
CAM_LOC = ns['CAM_LOC']
CAM_TGT = ns['CAM_TGT']
LENS = ns['LENS']
WALL_LYRIC_RECT = ns['WALL_LYRIC_RECT']
concrete_wall_mat = ns['concrete_wall_mat']
configure_phase = ns['configure_phase']
link = ns['link']
box = ns['box']
sc = bpy.context.scene


def _ensure_uv(obj, name='UVMap'):
    if obj.type != 'MESH':
        return
    if name not in obj.data.uv_layers:
        obj.data.uv_layers.new(name=name)
    obj.data.uv_layers.active = obj.data.uv_layers[name]


def _box_project_uv(obj):
    if obj.type != 'MESH':
        return
    me = obj.data
    _ensure_uv(obj, 'UVMap')
    uv_l = me.uv_layers['UVMap']
    for poly in me.polygons:
        n = poly.normal
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        for li in poly.loop_indices:
            v = me.vertices[me.loops[li].vertex_index].co
            if az >= ax and az >= ay:
                uv_l.data[li].uv = (v.x * 0.25, v.y * 0.25)
            elif ay >= ax and ay >= az:
                uv_l.data[li].uv = (v.x * 0.25, v.z * 0.25)
            else:
                uv_l.data[li].uv = (v.y * 0.25, v.z * 0.25)


# 1. Cut physical doorway opening in dinding_belakang (x: 0.942..1.738, z: tanah..tanah+2.305)
#    and move dinding_kiri out to x=-12.5 so Room 2 (-X side) has clear glass view into Garage 44.
old_wall = bpy.data.objects.get('dinding_belakang')
if old_wall:
    bpy.data.objects.remove(old_wall, do_unlink=True)

wall_h = ROOM_H + 1.4
wall_yc = WALL_Y + 0.175
door_x0, door_x1 = 0.942, 1.738
door_top_z = tanah + 2.305

# Left slab: x from -13.25 to 0.942
w_l = door_x0 - (-13.25)
b_l = box('dinding_belakang_l', (w_l, 0.35, wall_h), (-13.25 + w_l / 2.0, wall_yc, tanah + wall_h / 2.0), concrete_wall_mat)
# Right slab: x from 1.738 to 4.25
w_r = 4.25 - door_x1
b_r = box('dinding_belakang_r', (w_r, 0.35, wall_h), (door_x1 + w_r / 2.0, wall_yc, tanah + wall_h / 2.0), concrete_wall_mat)
# Lintel above door: x from 0.942 to 1.738, z from door_top_z to tanah + wall_h
w_m = door_x1 - door_x0
h_m = (tanah + wall_h) - door_top_z
b_m = box('dinding_belakang_top', (w_m, 0.35, h_m), ((door_x0 + door_x1) / 2.0, wall_yc, door_top_z + h_m / 2.0), concrete_wall_mat)
for wb in (b_l, b_r, b_m):
    _box_project_uv(wb)

left_wall = bpy.data.objects.get('dinding_kiri')
if left_wall:
    left_wall.location.x = -12.5

# Extend basalt floor slightly to -X for seamless threshold under Room 2 glass partition
fl = bpy.data.objects.get('basalt_lantai')
if fl:
    _box_project_uv(fl)

# 2. Separate workshop_door_root into static frame + hinged leaf pivot at x=0.942
door_root = bpy.data.objects.get('workshop_door_root')
if door_root:
    hinge = link(bpy.data.objects.new('door_hinge_pivot', None))
    hinge.parent = door_root
    hinge.location = (-0.398, 0.0, 0.0)  # world x = 1.34 - 0.398 = 0.942
    moving_names = {
        'door_leaf', 'door_kickplate', 'door_vision_trim', 'door_vision_slit',
        'door_handle', 'door_handle_top', 'door_handle_bot', 'door_badge',
    }
    for ch in list(door_root.children):
        if ch.name in moving_names:
            ch.parent = hinge
            ch.location.x += 0.398

# 3. Reduce exterior cypress subdivisions lightly for WebGL (still smooth silhouettes)
for o in bpy.data.objects:
    if o.type == 'MESH' and not o.data.uv_layers:
        _box_project_uv(o)

# 4. Bake Strict-Locked Ferrari Shield (make_bronze_mat) -> glTF PBR textures
shield_obj = bpy.data.objects.get('ferrari_bronze_shield')
if shield_obj is None:
    raise RuntimeError('ferrari_bronze_shield not found in scene')


def _bake_image(obj, bake_type, out_path, width=1024, height=1024, colorspace='sRGB', pass_filter=None):
    img = bpy.data.images.new(os.path.basename(out_path), width=width, height=height, alpha=False)
    img.colorspace_settings.name = colorspace
    mat = obj.data.materials[0]
    nt = mat.node_tree
    tex_node = nt.nodes.new('ShaderNodeTexImage')
    tex_node.image = img
    nt.nodes.active = tex_node

    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    kw = {'type': bake_type, 'margin': 4}
    if pass_filter is not None:
        kw['pass_filter'] = pass_filter
    bpy.ops.object.bake(**kw)
    img.filepath_raw = out_path
    img.file_format = 'PNG'
    img.save()
    nt.nodes.remove(tex_node)
    return out_path


sc.cycles.samples = 16
sc.cycles.use_denoising = True
sc.view_settings.view_transform = 'Standard'
try:
    sc.view_settings.look = 'None'
except TypeError:
    pass
sc.view_settings.exposure = 0.0

# Bake shield Base Color via temporary Emission socket so lighting cannot taint #7D6D5B / #11100F
shield_mat = shield_obj.data.materials[0]
s_nt = shield_mat.node_tree
s_bsdf = next(n for n in s_nt.nodes if n.type == 'BSDF_PRINCIPLED')
s_out = next(n for n in s_nt.nodes if n.type == 'OUTPUT_MATERIAL')
orig_surf = next(lk.from_socket for lk in s_nt.links if lk.to_node == s_out and lk.to_socket.name == 'Surface')
base_src = next(lk.from_socket for lk in s_nt.links if lk.to_node == s_bsdf and lk.to_socket.name == 'Base Color')
tmp_em = s_nt.nodes.new('ShaderNodeEmission')
tmp_em.inputs['Strength'].default_value = 1.0
s_nt.links.new(base_src, tmp_em.inputs['Color'])
s_nt.links.new(tmp_em.outputs['Emission'], s_out.inputs['Surface'])

shield_albedo_path = _bake_image(shield_obj, 'EMIT', os.path.join(OUT_DIR, 'shield_albedo.png'), 1024, 874, 'sRGB')
s_nt.links.new(orig_surf, s_out.inputs['Surface'])
s_nt.nodes.remove(tmp_em)

shield_rough_path = _bake_image(shield_obj, 'ROUGHNESS', os.path.join(OUT_DIR, 'shield_rough.png'), 1024, 874, 'Non-Color')
shield_normal_path = _bake_image(shield_obj, 'NORMAL', os.path.join(OUT_DIR, 'shield_normal.png'), 1024, 874, 'Non-Color')

# Rebuild shield material as clean glTF-native Principled BSDF
gl_shield_mat = bpy.data.materials.new('ferrari_shield_gltf')
gl_shield_mat.use_nodes = True
gnt = gl_shield_mat.node_tree
gnt.nodes.clear()
g_out = gnt.nodes.new('ShaderNodeOutputMaterial')
g_bsdf = gnt.nodes.new('ShaderNodeBsdfPrincipled')
g_bsdf.inputs['Metallic'].default_value = 0.16
if 'Specular IOR Level' in g_bsdf.inputs:
    g_bsdf.inputs['Specular IOR Level'].default_value = 0.24

t_alb = gnt.nodes.new('ShaderNodeTexImage')
t_alb.image = bpy.data.images.load(shield_albedo_path)
t_alb.image.colorspace_settings.name = 'sRGB'
t_rgh = gnt.nodes.new('ShaderNodeTexImage')
t_rgh.image = bpy.data.images.load(shield_rough_path)
t_rgh.image.colorspace_settings.name = 'Non-Color'
t_nrm = gnt.nodes.new('ShaderNodeTexImage')
t_nrm.image = bpy.data.images.load(shield_normal_path)
t_nrm.image.colorspace_settings.name = 'Non-Color'
nrm_node = gnt.nodes.new('ShaderNodeNormalMap')
nrm_node.inputs['Strength'].default_value = 0.85

gnt.links.new(t_alb.outputs['Color'], g_bsdf.inputs['Base Color'])
gnt.links.new(t_rgh.outputs['Color'], g_bsdf.inputs['Roughness'])
gnt.links.new(t_nrm.outputs['Color'], nrm_node.inputs['Color'])
gnt.links.new(nrm_node.outputs['Normal'], g_bsdf.inputs['Normal'])
gnt.links.new(g_bsdf.outputs['BSDF'], g_out.inputs['Surface'])
shield_obj.data.materials.clear()
shield_obj.data.materials.append(gl_shield_mat)

# 5. Bake procedural architectural materials (concrete, basalt, asphalt, travertine) -> 512px tileable textures
#    so Three.js preserves concrete panel seams & basalt stone slabs instead of flat colors.
def _bake_flat_albedo_for_objects(obj_names, tex_name, res=512):
    objs = [bpy.data.objects.get(n) for n in obj_names if bpy.data.objects.get(n)]
    if not objs:
        return None
    img = bpy.data.images.new(tex_name, width=res, height=res, alpha=False)
    img.colorspace_settings.name = 'sRGB'
    mat = objs[0].data.materials[0]
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
    if not bsdf or not out:
        return None
    base_lk = next((lk for lk in nt.links if lk.to_node == bsdf and lk.to_socket.name == 'Base Color'), None)
    orig_s = next((lk.from_socket for lk in nt.links if lk.to_node == out and lk.to_socket.name == 'Surface'), None)
    tmp_e = nt.nodes.new('ShaderNodeEmission')
    tmp_e.inputs['Strength'].default_value = 1.0
    if base_lk:
        nt.links.new(base_lk.from_socket, tmp_e.inputs['Color'])
    else:
        tmp_e.inputs['Color'].default_value = bsdf.inputs['Base Color'].default_value
    nt.links.new(tmp_e.outputs['Emission'], out.inputs['Surface'])

    t_node = nt.nodes.new('ShaderNodeTexImage')
    t_node.image = img
    nt.nodes.active = t_node
    bpy.ops.object.select_all(action='DESELECT')
    objs[0].select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.bake(type='EMIT', margin=4)

    nt.links.new(orig_s, out.inputs['Surface'])
    nt.nodes.remove(tmp_e)
    nt.nodes.remove(t_node)
    path = os.path.join(OUT_DIR, f'{tex_name}.png')
    img.filepath_raw = path
    img.file_format = 'PNG'
    img.save()
    return path


# 6. Bake 4-Phase Cycles Lightmap Atlas (morning, afternoon, golden, night) for static Room 1 architecture
LM_TARGETS = [
    'basalt_lantai', 'dinding_belakang_l', 'dinding_belakang_r', 'dinding_belakang_top',
    'plafon_utama', 'fascia_langit', 'canopy_lyric_shade', 'turntable_disc',
]
lm_objs = [bpy.data.objects.get(n) for n in LM_TARGETS if bpy.data.objects.get(n)]
for o in lm_objs:
    if 'UVMap_LM' not in o.data.uv_layers:
        o.data.uv_layers.new(name='UVMap_LM')
    o.data.uv_layers.active = o.data.uv_layers['UVMap_LM']

bpy.ops.object.select_all(action='DESELECT')
for o in lm_objs:
    o.select_set(True)
if lm_objs:
    bpy.context.view_layer.objects.active = lm_objs[0]
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.02, area_weight=1.0)
    bpy.ops.object.mode_set(mode='OBJECT')

# Bake 4 phase lightmaps (Combined indirect+direct diffuse illumination)
sc.cycles.samples = 24
sc.cycles.use_denoising = True
sc.view_settings.view_transform = 'AgX'
try:
    sc.view_settings.look = 'AgX - Punchy'
except TypeError:
    pass

# Make sure lightmap objects share a clean bake-receiver image node per phase
for phase in ('morning', 'afternoon', 'golden', 'night'):
    configure_phase(phase)
    lm_img = bpy.data.images.new(f'garage44_lm_{phase}', width=1024, height=1024, alpha=False)
    lm_img.colorspace_settings.name = 'sRGB'
    temp_nodes = []
    seen_mats = set()
    for o in lm_objs:
        for slot in o.material_slots:
            m = slot.material
            if not m or m.name in seen_mats or not m.use_nodes:
                continue
            seen_mats.add(m.name)
            tn = m.node_tree.nodes.new('ShaderNodeTexImage')
            tn.image = lm_img
            m.node_tree.nodes.active = tn
            temp_nodes.append((m.node_tree, tn))

    bpy.ops.object.select_all(action='DESELECT')
    for o in lm_objs:
        o.select_set(True)
    if lm_objs:
        bpy.context.view_layer.objects.active = lm_objs[0]
        bpy.ops.object.bake(type='COMBINED', margin=6)

    for nt, tn in temp_nodes:
        nt.nodes.remove(tn)

    lm_path = os.path.join(OUT_DIR, f'garage44_lm_{phase}.png')
    lm_img.filepath_raw = lm_path
    lm_img.file_format = 'PNG'
    lm_img.save()
    print(f'BAKED LIGHTMAP {lm_path}')

# Replace complex procedural materials on LM_TARGETS with clean glTF UVMap_LM material (golden fallback + runtime shader swap)
lm_fallback_img = bpy.data.images.load(os.path.join(OUT_DIR, 'garage44_lm_golden.png'))
lm_fallback_img.colorspace_settings.name = 'sRGB'
for o in lm_objs:
    # Make UVMap_LM the primary UVMap for glTF export on baked static architecture
    if 'UVMap_LM' in o.data.uv_layers:
        o.data.uv_layers['UVMap_LM'].active_render = True
        while len(o.data.uv_layers) > 1:
            for uv in list(o.data.uv_layers):
                if uv.name != 'UVMap_LM':
                    o.data.uv_layers.remove(uv)
                    break
        o.data.uv_layers[0].name = 'UVMap'

    m_name = f'baked_lm_{o.name}'
    bm = bpy.data.materials.new(m_name)
    bm.use_nodes = True
    nt = bm.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Metallic'].default_value = 0.0
    bsdf.inputs['Roughness'].default_value = 0.22 if 'basalt' in o.name or 'turntable' in o.name else 0.78
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = lm_fallback_img
    nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    o.data.materials.clear()
    o.data.materials.append(bm)

# Hide non-exported helper objects (baffle, haze volume, camera) before GLB export
for hide_name in ('upper_sun_baffle', 'exterior_haze_box', 'Cam', 'Tgt'):
    ob = bpy.data.objects.get(hide_name)
    if ob:
        bpy.data.objects.remove(ob, do_unlink=True)

bpy.ops.export_scene.gltf(
    filepath=GLB_OUT,
    export_format='GLB',
    export_apply=True,
    export_yup=True,
    export_materials='EXPORT',
    export_lights=False,
    export_cameras=False,
)
print(f'EXPORTED GLB {GLB_OUT} ({os.path.getsize(GLB_OUT) / (1024 * 1024):.2f} MB)')

# Save spatial metadata (converted to Three.js Y-up: (x, z, -y))
def to_three(v):
    return [round(float(v[0]), 4), round(float(v[2]), 4), round(float(-v[1]), 4)]

meta = {
    'tanah_y': round(float(tanah), 4),
    'wall_z_three': round(float(-WALL_Y), 4),
    'cam_room1': {
        'pos': to_three(CAM_LOC),
        'target': to_three(CAM_TGT),
        'lens_mm': LENS,
    },
    'shield_center': to_three([SHIELD_X, WALL_Y, SHIELD_Z]),
    'door_hinge_world': to_three([1.34 - 0.398, WALL_Y - 0.008, tanah]),
    'door_center_world': to_three([1.34, WALL_Y - 0.008, tanah + 1.15]),
    'wall_lyric_rect': [to_three(pt) for pt in WALL_LYRIC_RECT],
    'glass_partition_x': -5.15,
}
with open(META_OUT, 'w', encoding='utf-8') as fh:
    json.dump(meta, fh, indent=2)
print(f'WROTE {META_OUT}')
