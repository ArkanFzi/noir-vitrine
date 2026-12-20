#!/usr/bin/env python3
"""Render Room 3 — Engineering & Agentic Command Lab (Hybrid Cycles 2.5D).

Room 3 sits in the West Wing (x < -10.8) facing East (+X). It is built in the
same Cycles scene as Garage 44 (render_hero.py imported live, dry run) so the
floor-to-ceiling acoustic glass in the east wall looks straight into Garage 44:
SF-26 #44 in side profile, the unmodified Strict-Locked stone-bronze Ferrari
shield on the north wall, and the east circuit/mountain window behind the car.

Outputs (default ~/.local/share/noir-vitrine/frames):
  lab-{morning,afternoon,golden,night}.png   (1958x1102, overscan like Room 2)
  lab-preview.png
  lab-meta.json                              (surfaces + camera + phases)
  lab-shield-color-check.json                (Strict Lock stats per phase)

Usage:
  blender --background --python vitrine/tools/render_lab.py
  VITRINE_LAB_PHASE=afternoon VITRINE_LAB_SAMPLES=32 \
      blender --background --python vitrine/tools/render_lab.py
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
except ImportError:
    HAS_BPY = False

HERE = os.path.dirname(os.path.abspath(__file__))
FRAMES_DIR = os.environ.get(
    'VITRINE_FRAMES_DIR',
    os.path.expanduser('~/.local/share/noir-vitrine/frames'),
)
OUT_DIR = os.environ.get('VITRINE_LAB_DIR', FRAMES_DIR)
PHASE_REQ = os.environ.get('VITRINE_LAB_PHASE', 'afternoon').lower()
ALL_PHASES = ('morning', 'afternoon', 'golden', 'night')
PHASES = list(ALL_PHASES) if PHASE_REQ == 'all' else [PHASE_REQ]
PRIMARY_PHASE = 'afternoon' if 'afternoon' in PHASES else PHASES[0]
W = int(os.environ.get('VITRINE_W', '1958'))
H = int(os.environ.get('VITRINE_H', '1102'))
SSAA = int(os.environ.get('VITRINE_LAB_SSAA', '1'))
SAMPLES = int(os.environ.get('VITRINE_LAB_SAMPLES', '64'))

OUT = os.path.join(OUT_DIR, 'lab-preview.png')
META_OUT = os.path.join(OUT_DIR, 'lab-meta.json')
SHIELD_CHECK_OUT = os.path.join(OUT_DIR, 'lab-shield-color-check.json')
DEPTH_OUT = os.path.join(OUT_DIR, 'lab-depth.png')
OVERSCAN_X = (W - 1920) / 2.0
OVERSCAN_Y = (H - 1080) / 2.0

# Lab camera (west wing): moved forward and lower for a hero foreground desk,
# diagonal toward the glass/command junction, ceiling kept ~12-15% of frame.
LAB_CAM = [-18.45, 2.75, 1.50]
LAB_TGT = [-11.35, 1.96, 0.36]
LAB_LENS = 18.5

# Room footprint
XW = -10.80            # Garage west wall centreline
XWALL = 0.35           # wall thickness
X_LABFACE = XW - XWALL / 2.0   # -10.975, garage wall face toward lab
X_WEST = -20.6
Y_NORTH = 7.35
Y_SOUTH = -6.10
H_ROOM = 3.12

# Glass opening in garage west wall (view left-center)
G_Y0, G_Y1 = 2.35, 6.30
G_Z0, G_Z1 = 0.06, 2.86

# Command wall spans (view right of center)
CW_Y0, CW_Y1 = -5.75, 1.02
DOOR_Y0, DOOR_Y1 = 1.32, 2.22
DOOR_H = 2.34

# Exit door on an angled chamfer wall at the NE corner (faces the camera so the
# opening and the "<- GARAGE 44" sign read straight and natural in the frame).
EX_A = (-12.30, 7.24)       # on north wall inner face
EX_B = (-10.975, 6.30)      # on garage-wall face at glass north edge
EX_H = 2.26
EX_DOOR_W = 0.86
EX_DOOR_S = 0.98            # distance along chamfer face from EX_A to door centre
ex_t = (EX_B[0] - EX_A[0], EX_B[1] - EX_A[1])
ex_tlen = math.hypot(*ex_t)
EX_THAT = (ex_t[0] / ex_tlen, ex_t[1] / ex_tlen)
EX_NIN = (EX_THAT[1], -EX_THAT[0])   # normal pointing into the lab
EX_NANG = math.atan2(EX_THAT[1], EX_THAT[0])
EX_C = (EX_A[0] + EX_THAT[0] * EX_DOOR_S, EX_A[1] + EX_THAT[1] * EX_DOOR_S)


def phase_out_path(phase):
    return os.path.join(OUT_DIR, f'lab-{phase}.png')


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    os.environ.setdefault('VITRINE_FRAMES_DIR', FRAMES_DIR)

    # 1. Build Garage 44 exactly as Room 1 (dry run = no render).
    os.environ['VITRINE_DRY_RUN'] = '1'
    hero_path = os.path.join(HERE, 'render_hero.py')
    ns = {'__file__': hero_path, '__name__': '__main__'}
    try:
        with open(hero_path, 'r', encoding='utf-8') as fh:
            exec(compile(fh.read(), hero_path, 'exec'), ns)
    except SystemExit:
        pass

    tanah = ns['tanah']
    # Shift the SF-26 north so it is visible in side profile through the glass
    # opening (the Lab camera looks through the north half of the garage).
    car_shift = float(os.environ.get('VITRINE_LAB_CAR_SHIFT_Y', '4.0'))
    if abs(car_shift) > 1e-6:
        for nm in ('Sketchfab_model', 'f1_2026_sf26_0', 'root'):
            o = bpy.data.objects.get(nm)
            if o is not None and o.parent is None:
                o.location.y += car_shift
                print(f'[lab] shift car root {nm} y+={car_shift}')
                break
    # Move the red engineer cart north inside Garage 44 only for the Room 3
    # view so it no longer covers the SF-26 sidepod (Room 1 script untouched).
    cart_shift = float(os.environ.get('VITRINE_LAB_CART_SHIFT_Y', '1.8'))
    cart_root = bpy.data.objects.get('engineer_station_root')
    if cart_root is not None and abs(cart_shift) > 1e-6:
        cart_root.location.y += cart_shift
        print(f'[lab] shift engineer cart y+={cart_shift}')
    sc = bpy.context.scene
    link = ns['link']
    configure_phase = ns['configure_phase']
    WALL_Y = ns['WALL_Y']
    SHIELD_X = ns['SHIELD_X']
    SHIELD_Z = ns['SHIELD_Z']
    SHIELD_W = ns['SHIELD_W']
    hero_cam = ns['cam']
    concrete_wall_mat = ns['concrete_wall_mat']
    basalt_mat = ns['make_basalt_floor_mat']()

    def Z(z):
        return tanah + z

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

    def add_box(name, size, loc, mat, rot=(0.0, 0.0, 0.0), bevel=0.0,
                parent=None, segments=2):
        me = bpy.data.meshes.new(name)
        sx, sy, sz = size
        verts = [(-sx / 2, -sy / 2, -sz / 2), (sx / 2, -sy / 2, -sz / 2),
                 (sx / 2, sy / 2, -sz / 2), (-sx / 2, sy / 2, -sz / 2),
                 (-sx / 2, -sy / 2, sz / 2), (sx / 2, -sy / 2, sz / 2),
                 (sx / 2, sy / 2, sz / 2), (-sx / 2, sy / 2, sz / 2)]
        faces = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1),
                 (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
        me.from_pydata(verts, [], faces)
        me.update()
        ob = link(bpy.data.objects.new(name, me))
        ob.location = loc
        ob.rotation_euler = rot
        if mat is not None:
            ob.data.materials.append(mat)
        if bevel > 0.0:
            mod = ob.modifiers.new('bevel', 'BEVEL')
            mod.width = bevel
            mod.segments = segments
        if parent is not None:
            ob.parent = parent
            ob.matrix_parent_inverse = Matrix.Identity(4)
        return ob

    def add_cyl(name, radius, depth, loc, mat, rot=(0.0, 0.0, 0.0), segs=24):
        bpy.ops.mesh.primitive_cylinder_add(vertices=segs, radius=radius, depth=depth,
                                            location=loc, rotation=rot)
        ob = bpy.context.active_object
        ob.name = name
        if mat is not None:
            ob.data.materials.append(mat)
        return ob

    def make_text(name, body, size, tx, ty, tz, mat, facing='-x', extrude=0.002,
                  font_path='/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'):
        cu = bpy.data.curves.new(name, 'FONT')
        cu.body = body
        cu.size = size
        cu.align_x = 'CENTER'
        cu.align_y = 'CENTER'
        cu.extrude = extrude
        if os.path.exists(font_path):
            try:
                cu.font = bpy.data.fonts.load(font_path)
            except Exception:
                pass
        ob = link(bpy.data.objects.new(name, cu))
        ob.data.materials.append(mat)
        if facing == '-x':
            ob.matrix_basis = Matrix((
                (0.0, 0.0, -1.0, tx),
                (-1.0, 0.0, 0.0, ty),
                (0.0, 1.0, 0.0, tz),
                (0.0, 0.0, 0.0, 1.0),
            ))
        elif facing == '-y':
            ob.matrix_basis = Matrix((
                (1.0, 0.0, 0.0, tx),
                (0.0, 0.0, -1.0, ty),
                (0.0, 1.0, 0.0, tz),
                (0.0, 0.0, 0.0, 1.0),
            ))
        return ob

    # ---------------------------------------------------------------- materials
    plaster = principled('lab_plaster_dark', (0.050, 0.043, 0.038), rough=0.82)
    plaster_warm = principled('lab_plaster_warm', (0.090, 0.075, 0.060), rough=0.80)
    stone = principled('lab_stone_warm', (0.040, 0.034, 0.028), rough=0.66)
    stone_light = principled('lab_stone_light', (0.050, 0.042, 0.034), rough=0.62)
    # subtle organic noise on the stone feature panel
    nt = stone_light.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tc = nt.nodes.new('ShaderNodeTexCoord')
    noise = nt.nodes.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = 3.2
    noise.inputs['Detail'].default_value = 8.0
    noise.inputs['Roughness'].default_value = 0.62
    nt.links.new(tc.outputs['Object'], noise.inputs['Vector'])
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position = 0.30
    ramp.color_ramp.elements[0].color = (0.014, 0.012, 0.010, 1.0)
    ramp.color_ramp.elements[1].position = 0.78
    ramp.color_ramp.elements[1].color = (0.046, 0.038, 0.030, 1.0)
    nt.links.new(noise.outputs['Fac'], ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], bsdf.inputs['Base Color'])
    bump = nt.nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = 0.12
    bump.inputs['Distance'].default_value = 0.004
    nt.links.new(noise.outputs['Fac'], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])

    walnut = principled('lab_walnut', (0.055, 0.028, 0.013), rough=0.40, coat=0.06)
    titanium = principled('lab_titanium', (0.42, 0.42, 0.43), rough=0.34,
                          metallic=1.0, anisotropic=0.55)
    titanium_dark = principled('lab_titanium_dark', (0.10, 0.105, 0.11),
                               rough=0.38, metallic=0.9)
    gunmetal = principled('lab_gunmetal', (0.065, 0.067, 0.072), rough=0.45,
                          metallic=0.75)
    leather = principled('lab_leather', (0.018, 0.013, 0.010), rough=0.48,
                         sheen=0.10, specular=0.32)
    smoked_glass = principled('lab_smoked_glass', (0.007, 0.008, 0.010),
                              rough=0.17, transmission=0.06, ior=1.45, coat=0.16,
                              coat_rough=0.07, specular=0.36)
    desk_titanium = principled('lab_desk_titanium', (0.16, 0.155, 0.148),
                               rough=0.30, metallic=0.95, anisotropic=0.65)
    key_anodized = principled('lab_key_anodized', (0.022, 0.022, 0.024),
                              rough=0.42, metallic=0.55)
    glass_clear = principled('lab_glass_partition', (0.92, 0.94, 0.96),
                             rough=0.025, transmission=0.94, ior=1.45, coat=0.1,
                             coat_rough=0.02)
    oled_dark = principled('lab_oled_screen', (0.004, 0.005, 0.008), rough=0.16,
                           emission=(0.010, 0.014, 0.020), emission_strength=0.35)
    amber_emit = principled('lab_amber_emit', (1.0, 0.58, 0.24), rough=0.5,
                            emission=(1.0, 0.56, 0.22), emission_strength=2.8)
    amber_soft = principled('lab_amber_soft', (1.0, 0.66, 0.36), rough=0.5,
                            emission=(1.0, 0.66, 0.36), emission_strength=2.2)
    white_emit = principled('lab_white_emit', (1.0, 0.94, 0.84), rough=0.5,
                            emission=(1.0, 0.93, 0.82), emission_strength=3.4)
    title_emit = principled('lab_title_emit', (1.0, 0.90, 0.76), rough=0.5,
                            emission=(1.0, 0.88, 0.72), emission_strength=2.4)
    cove_emit = principled('lab_cove_emit', (1.0, 0.62, 0.34), rough=0.5,
                           emission=(1.0, 0.62, 0.34), emission_strength=2.4)
    ceiling_dark = principled('lab_ceiling_dark', (0.026, 0.022, 0.019), rough=0.9)
    tail_emit = principled('lab_tailscale_emit', (1.0, 0.50, 0.16), rough=0.5,
                           emission=(1.0, 0.48, 0.14), emission_strength=1.8)
    warm_2800 = principled('lab_warm_2800', (1.0, 0.62, 0.34), rough=0.5,
                           emission=(1.0, 0.62, 0.34), emission_strength=3.2)
    backglow_2800 = principled('lab_backglow_2800', (1.0, 0.62, 0.34), rough=0.5,
                               emission=(1.0, 0.62, 0.34), emission_strength=1.5)
    lounge_glow = principled('lab_lounge_glimpse', (0.30, 0.16, 0.07), rough=0.8,
                             emission=(0.34, 0.17, 0.07), emission_strength=0.85)
    lounge_walnut = principled('lab_lounge_walnut', (0.085, 0.040, 0.018),
                               rough=0.42, coat=0.08)
    corridor_glow = principled('lab_corridor_glow', (0.46, 0.25, 0.12), rough=0.85,
                               emission=(0.55, 0.29, 0.12), emission_strength=2.2)
    corridor_wall = principled('lab_corridor_wall', (0.30, 0.21, 0.125), rough=0.82)

    # -------------------------------------------------- rebuild garage west wall
    old = bpy.data.objects.get('dinding_kiri')
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)
    # Wall segments around the glass opening (world x spans XW-0.175..XW+0.175)
    wc_x = XW
    # south stretch (covers command wall side) — cut around the AUDIO LOUNGE doorway
    add_box('lab_garage_wall_s', (XWALL, DOOR_Y0 - (-13.0), H_ROOM + 2.0),
            (wc_x, (DOOR_Y0 + (-13.0)) / 2.0, Z((H_ROOM + 2.0) / 2.0 - 0.3)),
            concrete_wall_mat)
    add_box('lab_garage_wall_door_n', (XWALL, 2.35 - DOOR_Y1, H_ROOM + 2.0),
            (wc_x, (2.35 + DOOR_Y1) / 2.0, Z((H_ROOM + 2.0) / 2.0 - 0.3)),
            concrete_wall_mat)
    door_hdr_h = (H_ROOM + 1.7) - DOOR_H
    add_box('lab_garage_wall_door_hdr', (XWALL, DOOR_Y1 - DOOR_Y0, door_hdr_h),
            (wc_x, (DOOR_Y0 + DOOR_Y1) / 2.0, Z(DOOR_H + door_hdr_h / 2.0)),
            concrete_wall_mat)
    # north stretch — cut around the chamfer corridor recess (y 6.80..8.10)
    add_box('lab_garage_wall_n_s', (XWALL, 6.80 - 6.30, H_ROOM + 2.0),
            (wc_x, (6.80 + 6.30) / 2.0, Z((H_ROOM + 2.0) / 2.0 - 0.3)),
            concrete_wall_mat)
    add_box('lab_garage_wall_n', (XWALL, 9.0 - 8.10, H_ROOM + 2.0),
            (wc_x, (9.0 + 8.10) / 2.0, Z((H_ROOM + 2.0) / 2.0 - 0.3)),
            concrete_wall_mat)
    # lintel above glass
    add_box('lab_garage_wall_hdr', (XWALL, G_Y1 - G_Y0, 2.2),
            (wc_x, (G_Y0 + G_Y1) / 2.0, Z(G_Z1 + 1.1)), concrete_wall_mat)

    # glass partition panes + slim titanium frame
    gx = XW - 0.12
    add_box('lab_glass', (0.012, G_Y1 - G_Y0 - 0.06, G_Z1 - G_Z0 - 0.04),
            (gx, (G_Y0 + G_Y1) / 2.0, Z((G_Z0 + G_Z1) / 2.0)), glass_clear)
    # thin mullions in a one-third panel rhythm (no thick post on the car)
    span_g = G_Y1 - G_Y0
    for i, gy in enumerate((G_Y0, G_Y0 + 2.65, G_Y1)):
        add_box(f'lab_glass_mullion_{i}', (0.030, 0.022, G_Z1 - G_Z0 + 0.04),
                (gx - 0.006, gy, Z((G_Z0 + G_Z1) / 2.0)), titanium_dark,
                bevel=0.003)
    add_box('lab_glass_rail_top', (0.032, G_Y1 - G_Y0 + 0.02, 0.026),
            (gx - 0.006, (G_Y0 + G_Y1) / 2.0, Z(G_Z1 + 0.01)), titanium_dark)
    add_box('lab_glass_rail_bot', (0.032, G_Y1 - G_Y0 + 0.02, 0.022),
            (gx - 0.006, (G_Y0 + G_Y1) / 2.0, Z(G_Z0 + 0.01)), titanium_dark)
    # sign above glass on lab wall header
    make_text('lab_glass_sign', 'GARAGE 44', 0.085, X_LABFACE - 0.012,
              (G_Y0 + G_Y1) / 2.0, Z(G_Z1 + 0.26), white_emit, facing='-x')

    # ----------------------------------------------------- lab shell (floor etc)
    # Raised +5mm above the Garage 44 ground plane to avoid coplanar z-fighting
    # (which caused a hard dark/light band across the lab floor).
    add_box('lab_floor', (abs(X_WEST + 10.62), Y_NORTH - Y_SOUTH, 0.06),
            ((X_WEST - 10.62) / 2.0, (Y_NORTH + Y_SOUTH) / 2.0, Z(-0.025)),
            basalt_mat)
    # south wall
    add_box('lab_wall_south', (abs(X_WEST - (-10.8)) + 0.2, 0.22, H_ROOM + 0.3),
            ((X_WEST - 10.8) / 2.0, Y_SOUTH, Z(H_ROOM / 2.0)), plaster)
    # west wall (behind camera)
    add_box('lab_wall_west', (0.22, Y_NORTH - Y_SOUTH, H_ROOM + 0.3),
            (X_WEST, (Y_NORTH + Y_SOUTH) / 2.0, Z(H_ROOM / 2.0)), plaster)
    # north wall (cut at the NE corner behind the chamfer corridor recess)
    wall_face_y = Y_NORTH - 0.11
    NW_X1 = -11.72
    add_box('lab_wall_north', (abs(X_WEST - NW_X1) + 0.1, 0.22, H_ROOM + 0.3),
            ((X_WEST + NW_X1) / 2.0, Y_NORTH, Z((H_ROOM + 0.3) / 2.0)), plaster)

    # -------------------------------------------- chamfer exit wall + corridor
    def chamfer_pt(s, d, z):
        """Point on chamfer wall coordinate frame: s along face, d behind face."""
        return (EX_C[0] + s * EX_THAT[0] - d * EX_NIN[0],
                EX_C[1] + s * EX_THAT[1] - d * EX_NIN[1], Z(z))

    def chamfer_box(name, s0, s1, z0, z1, offset, depth, mat, bevel=0.0, segments=2):
        """Box aligned to the chamfer face; offset = +dist into room from face."""
        sm = (s0 + s1) / 2.0
        x, y, _ = chamfer_pt(sm, depth / 2.0 - offset, 0.0)
        return add_box(name, (s1 - s0, depth, z1 - z0),
                       (x, y, Z((z0 + z1) / 2.0)), mat,
                       rot=(0.0, 0.0, EX_NANG), bevel=bevel, segments=segments)

    # wall piers + header around the door opening (s=0 at door centre)
    s_face0, s_face1 = -EX_DOOR_S, ex_tlen - EX_DOOR_S
    dhw = EX_DOOR_W / 2.0
    chamfer_box('lab_exit_pier_l', s_face0, -dhw, 0.0, H_ROOM + 0.3, 0.0, 0.20, plaster)
    chamfer_box('lab_exit_pier_r', dhw, s_face1, 0.0, H_ROOM + 0.3, 0.0, 0.20, plaster)
    chamfer_box('lab_exit_header', -dhw, dhw, EX_H, H_ROOM + 0.3, 0.0, 0.20, plaster)
    # slim dark frame, slightly proud into the room
    chamfer_box('lab_exit_frame_l', -dhw - 0.06, -dhw, 0.0, EX_H + 0.05, 0.025, 0.12,
                titanium_dark, bevel=0.006)
    chamfer_box('lab_exit_frame_r', dhw, dhw + 0.06, 0.0, EX_H + 0.05, 0.025, 0.12,
                titanium_dark, bevel=0.006)
    chamfer_box('lab_exit_frame_t', -dhw - 0.06, dhw + 0.06, EX_H, EX_H + 0.06, 0.025,
                0.12, titanium_dark, bevel=0.006)
    # doorway left open to the stair corridor (no leaf blocking the view)
    # slim dark threshold bar at the floor line
    chamfer_box('lab_exit_sill', -dhw, dhw, 0.0, 0.025, 0.02, 0.12,
                titanium_dark, bevel=0.004)
    # straight "<- GARAGE 44" sign on the chamfer plane above the door
    sign_ob = make_text('lab_exit_sign', '\u2190 GARAGE 44', 0.098,
                        0.0, 0.0, 0.0, white_emit, facing='-x')
    sx, sy, sz = chamfer_pt(0.0, -0.014, EX_H + 0.27)
    sign_ob.matrix_basis = Matrix((
        (EX_THAT[0], 0.0, EX_NIN[0], sx),
        (EX_THAT[1], 0.0, EX_NIN[1], sy),
        (0.0, 1.0, 0.0, sz),
        (0.0, 0.0, 0.0, 1.0),
    ))

    # corridor recess behind the chamfer door: basalt floor, warm back + steps
    corr_depth = 1.45
    add_box('lab_corr_floor', (0.92, corr_depth, 0.04),
            chamfer_pt(0.0, corr_depth / 2.0, -0.015)[:2] + (Z(-0.015),),
            basalt_mat, rot=(0.0, 0.0, EX_NANG))
    add_box('lab_corr_back', (0.96, 0.08, EX_H),
            chamfer_pt(0.0, corr_depth + 0.04, EX_H / 2.0)[:2] + (Z(EX_H / 2.0),),
            corridor_glow, rot=(0.0, 0.0, EX_NANG))
    for sgn, ss in (('l', -0.47), ('r', 0.47)):
        add_box(f'lab_corr_side_{sgn}', (0.06, corr_depth, EX_H),
                chamfer_pt(ss, corr_depth / 2.0, EX_H / 2.0)[:2] + (Z(EX_H / 2.0),),
                corridor_wall, rot=(0.0, 0.0, EX_NANG))
    add_box('lab_corr_ceiling', (0.98, corr_depth, 0.06),
            chamfer_pt(0.0, corr_depth / 2.0, EX_H - 0.03)[:2] + (Z(EX_H - 0.03),),
            corridor_wall, rot=(0.0, 0.0, EX_NANG))
    for i in range(3):
        sh = 0.11 * (i + 1)
        add_box(f'lab_corr_step_{i}', (0.84, 0.30, sh),
                chamfer_pt(0.0, 0.28 + 0.30 * i, sh / 2.0)[:2] + (Z(sh / 2.0),),
                corridor_glow if i == 2 else corridor_wall, bevel=0.008,
                rot=(0.0, 0.0, EX_NANG))
    add_box('lab_corr_strip', (0.58, 0.025, 0.025),
            chamfer_pt(0.0, corr_depth - 0.12, EX_H - 0.09)[:2] + (Z(EX_H - 0.09),),
            warm_2800, rot=(0.0, 0.0, EX_NANG))

    # --------------------------------------------------------- ceiling + cove
    ceil_z = H_ROOM
    tx0, tx1 = X_WEST + 0.80, -11.85
    ty0, ty1 = Y_SOUTH + 0.70, Y_NORTH - 0.70
    # border ceiling slab around a real recessed tray opening
    room_x0, room_x1 = X_WEST - 0.1, -10.8
    room_y0, room_y1 = Y_SOUTH - 0.1, Y_NORTH + 0.1
    slab_z = ceil_z + 0.05
    for nm, x0, x1, y0, y1 in (
        ('lab_ceil_s', room_x0, room_x1, room_y0, ty0),
        ('lab_ceil_n', room_x0, room_x1, ty1, room_y1),
        ('lab_ceil_w', room_x0, tx0, ty0, ty1),
        ('lab_ceil_e', tx1, room_x1, ty0, ty1),
    ):
        add_box(nm, (x1 - x0, y1 - y0, 0.10),
                ((x0 + x1) / 2.0, (y0 + y1) / 2.0, Z(slab_z)), plaster_warm)
    # vertical cove lips from slab up to the raised tray
    tray_z = ceil_z + 0.34
    lip_h = tray_z - ceil_z + 0.08
    for nm, sx, sy, lx, ly in (
        ('lab_lip_s', tx1 - tx0, 0.06, (tx0 + tx1) / 2.0, ty0),
        ('lab_lip_n', tx1 - tx0, 0.06, (tx0 + tx1) / 2.0, ty1),
        ('lab_lip_w', 0.06, ty1 - ty0 - 0.06, tx0, (ty0 + ty1) / 2.0),
        ('lab_lip_e', 0.06, ty1 - ty0 - 0.06, tx1, (ty0 + ty1) / 2.0),
    ):
        add_box(nm, (sx, sy, lip_h),
                (lx, ly, Z(ceil_z + lip_h / 2.0)), plaster_warm)
    add_box('lab_tray', (tx1 - tx0 + 0.12, ty1 - ty0 + 0.12, 0.06),
            ((tx0 + tx1) / 2.0, (ty0 + ty1) / 2.0, Z(tray_z + 0.02)), ceiling_dark)
    cove_z = tray_z - 0.055
    for nm, sx, sy, lx, ly in (
        ('lab_cove_s', tx1 - tx0 - 0.10, 0.05, (tx0 + tx1) / 2.0, ty0 + 0.07),
        ('lab_cove_n', tx1 - tx0 - 0.10, 0.05, (tx0 + tx1) / 2.0, ty1 - 0.07),
        ('lab_cove_w', 0.05, ty1 - ty0 - 0.10, tx0 + 0.07, (ty0 + ty1) / 2.0),
        ('lab_cove_e', 0.05, ty1 - ty0 - 0.10, tx1 - 0.07, (ty0 + ty1) / 2.0),
    ):
        cove_ob = add_box(nm, (sx, sy, 0.030), (lx, ly, Z(cove_z)), cove_emit)
        # camera-visible glow line only; the room wash comes from the area
        # lights so the tray underside stays even (no bright wedge artifact)
        cove_ob.visible_diffuse = False
        cove_ob.visible_glossy = False
        cove_ob.visible_transmission = False
    # recessed downlights
    for i, (dx, dy) in enumerate(((-18.2, 5.6), (-18.0, -4.4), (-13.0, 5.8),
                                  (-12.6, -5.0), (-15.5, 5.8), (-15.5, -5.0),
                                  (-12.0, 2.4), (-17.8, 1.0))):
        add_cyl(f'lab_downlight_trim_{i}', 0.055, 0.016,
                (dx, dy, Z(ceil_z - 0.008)), titanium_dark, segs=24)
        add_cyl(f'lab_downlight_glow_{i}', 0.042, 0.012,
                (dx, dy, Z(ceil_z - 0.014)), amber_soft, segs=24)

    # ------------------------------------------------------- command wall (right)
    X_CMD = X_LABFACE - 0.02
    # backing wall panel spanning command zone
    add_box('lab_cmd_backing', (0.12, CW_Y1 - CW_Y0 + 0.15, H_ROOM),
            (X_CMD - 0.06, (CW_Y0 + CW_Y1) / 2.0, Z(H_ROOM / 2.0)), plaster)
    X_CMD_FACE = X_CMD - 0.12
    # fluted walnut left (higher y) and right (lower y) of stone panel
    def fluted_band(name, y0, y1, z0=0.04, z1=H_ROOM - 0.02):
        add_box(f'{name}_base', (0.03, y1 - y0, z1 - z0),
                (X_CMD_FACE - 0.015, (y0 + y1) / 2.0, Z((z0 + z1) / 2.0)), walnut)
        rib_r = 0.024
        spacing = 0.050
        yy = y0 + rib_r
        idx = 0
        while yy <= y1 - rib_r + 1e-6:
            add_cyl(f'{name}_rib_{idx}', rib_r, z1 - z0,
                    (X_CMD_FACE - 0.036, yy, Z((z0 + z1) / 2.0)), walnut, segs=10)
            yy += spacing
            idx += 1

    STONE_Y0, STONE_Y1 = -3.66, 0.44
    STONE_Z0, STONE_Z1 = 0.10, 2.92
    add_box('lab_cmd_stone', (0.06, STONE_Y1 - STONE_Y0, STONE_Z1 - STONE_Z0),
            (X_CMD_FACE - 0.03, (STONE_Y0 + STONE_Y1) / 2.0,
             Z((STONE_Z0 + STONE_Z1) / 2.0)), stone_light)
    X_STONE = X_CMD_FACE - 0.06
    for nm, sy in (('l', STONE_Y1 + 0.015), ('r', STONE_Y0 - 0.015)):
        add_box(f'lab_cmd_trim_{nm}', (0.07, 0.028, STONE_Z1 - STONE_Z0),
                (X_CMD_FACE - 0.036, sy, Z((STONE_Z0 + STONE_Z1) / 2.0)),
                titanium, bevel=0.004)
    fluted_band('lab_fluted_n', STONE_Y1 + 0.06, CW_Y1 - 0.02)
    fluted_band('lab_fluted_s', CW_Y0 + 0.02, STONE_Y0 - 0.06)

    # OLED frameless panel (~30% larger), pure dark bezel without beige halo
    OLED_YC, OLED_ZC = -1.62, 1.50
    OLED_W, OLED_H = 3.30, 1.86
    add_box('lab_oled_body', (0.028, OLED_W + 0.012, OLED_H + 0.012),
            (X_STONE - 0.014, OLED_YC, Z(OLED_ZC)), gunmetal, bevel=0.003)
    add_box('lab_oled_screen', (0.008, OLED_W, OLED_H),
            (X_STONE - 0.032, OLED_YC, Z(OLED_ZC)), oled_dark)
    X_OLED = X_STONE - 0.036
    # soft 2800K indirect backlight hidden behind the outer stone panel edge
    for nm, sy, sz, ly, lz in (
        ('t', STONE_Y1 - STONE_Y0 + 0.30, 0.025, (STONE_Y0 + STONE_Y1) / 2.0, STONE_Z1 + 0.03),
        ('b', STONE_Y1 - STONE_Y0 + 0.30, 0.025, (STONE_Y0 + STONE_Y1) / 2.0, STONE_Z0 - 0.03),
        ('l', 0.025, STONE_Z1 - STONE_Z0, STONE_Y1 + 0.035, (STONE_Z0 + STONE_Z1) / 2.0),
        ('r', 0.025, STONE_Z1 - STONE_Z0, STONE_Y0 - 0.035, (STONE_Z0 + STONE_Z1) / 2.0),
    ):
        glow = add_box(f'lab_stone_backglow_{nm}', (0.012, sy, sz),
                       (X_CMD_FACE + 0.004, ly, Z(lz)), backglow_2800)
        glow.visible_camera = False
        glow.visible_glossy = False

    # title above OLED (warm-white thin on dark charcoal travertine)
    make_text('lab_title', 'HERMES CONTROL TOWER', 0.155,
              X_STONE - 0.018, OLED_YC, Z(OLED_ZC + OLED_H / 2 + 0.26),
              title_emit, facing='-x')

    # AUDIO LOUNGE open dark-framed doorway with warm Room 2 depth
    dy_mid = (DOOR_Y0 + DOOR_Y1) / 2.0
    dw = DOOR_Y1 - DOOR_Y0
    # dark slim frame
    for nm, yy in (('l', DOOR_Y1), ('r', DOOR_Y0)):
        add_box(f'lab_audio_frame_{nm}', (0.16, 0.055, DOOR_H + 0.04),
                (X_LABFACE - 0.055, yy, Z((DOOR_H + 0.04) / 2.0)), titanium_dark,
                bevel=0.006)
    add_box('lab_audio_frame_t', (0.16, dw + 0.08, 0.055),
            (X_LABFACE - 0.055, dy_mid, Z(DOOR_H + 0.02)), titanium_dark, bevel=0.006)
    add_box('lab_audio_frame_b', (0.16, dw + 0.08, 0.020),
            (X_LABFACE - 0.055, dy_mid, Z(0.010)), titanium_dark)
    # interior shell: floor, ceiling, side walls and fluted-walnut back wall
    depth_in = 2.15
    x_in0, x_in1 = X_LABFACE - 0.02, X_LABFACE + depth_in
    add_box('lab_audio_floor', (depth_in, dw - 0.02, 0.04),
            ((x_in0 + x_in1) / 2.0, dy_mid, Z(-0.015)), basalt_mat)
    add_box('lab_audio_ceil', (depth_in, dw - 0.02, 0.04),
            ((x_in0 + x_in1) / 2.0, dy_mid, Z(DOOR_H - 0.02)), plaster_warm)
    for nm, yy in (('n', DOOR_Y1 - 0.015), ('s', DOOR_Y0 + 0.015)):
        add_box(f'lab_audio_side_{nm}', (depth_in, 0.03, DOOR_H),
                ((x_in0 + x_in1) / 2.0, yy, Z(DOOR_H / 2.0)), lounge_walnut)
    add_box('lab_audio_back', (0.04, dw, DOOR_H),
            (x_in1, dy_mid, Z(DOOR_H / 2.0)), lounge_walnut)
    # back-wall fluted walnut ribs (vertical cylinders along Z)
    ry0 = DOOR_Y0 + 0.07
    ridx = 0
    while ry0 <= DOOR_Y1 - 0.06:
        add_cyl(f'lab_audio_rib_{ridx}', 0.028, DOOR_H - 0.06,
                (x_in1 - 0.035, ry0, Z(DOOR_H / 2.0)), walnut, segs=10)
        ry0 += 0.068
        ridx += 1
    # warm lounge lighting + low sofa silhouette + side lamp
    add_box('lab_audio_warm_strip', (0.02, dw - 0.16, 0.035),
            (x_in1 - 0.06, dy_mid, Z(DOOR_H - 0.08)), warm_2800)
    add_box('lab_audio_sofa_base', (0.62, 0.42, 0.36),
            (x_in0 + 0.62, DOOR_Y0 + 0.30, Z(0.20)), leather, bevel=0.045, segments=3)
    add_box('lab_audio_sofa_back', (0.16, 0.42, 0.46),
            (x_in0 + 0.34, DOOR_Y0 + 0.30, Z(0.45)), leather, bevel=0.05, segments=3)
    add_cyl('lab_audio_lamp', 0.075, 0.025, (x_in1 - 0.35, DOOR_Y1 - 0.22, Z(0.72)),
            amber_soft, segs=20)
    add_box('lab_audio_lamp_stand', (0.035, 0.035, 0.62),
            (x_in1 - 0.35, DOOR_Y1 - 0.22, Z(0.34)), titanium_dark)
    # (spill is handled by the LAB_AUDIO_SPILL area light; no emissive box so
    # the basalt floor runs cleanly into the lounge threshold with no mat.)
    make_text('lab_audio_sign', 'AUDIO LOUNGE \u2192', 0.084,
              X_LABFACE - 0.14, dy_mid, Z(DOOR_H + 0.30),
              white_emit, facing='-x')

    # ------------------------------------------------------- titanium pillars
    # Symmetric around the stone panel centre (-1.61), equal gap to both edges.
    stone_mid_y = (STONE_Y0 + STONE_Y1) / 2.0
    # Visually balanced flanking: pillars sit near the wall plane and just
    # outside both stone edges (LOCAL clears the lounge door, OCI clears stone).
    pillar_y_local = 0.98
    pillar_y_oci = -3.96
    pillars = {}
    for key, label, py in (('local', 'LOCAL VICTUS', pillar_y_local),
                           ('oci', 'OCI E5', pillar_y_oci)):
        px, py_c = -11.47, py
        p_w, p_d, p_h = 0.38, 0.54, 1.98
        add_box(f'lab_pillar_{key}_body', (p_w, p_d, p_h),
                (px, py_c, Z(p_h / 2.0)), titanium, bevel=0.022)
        add_box(f'lab_pillar_{key}_plinth', (p_w + 0.06, p_d + 0.06, 0.09),
                (px, py_c, Z(0.045)), titanium_dark, bevel=0.01)
        # head bezel with mounted nameplate label
        add_box(f'lab_pillar_{key}_head', (p_w + 0.03, p_d + 0.03, 0.17),
                (px, py_c, Z(p_h + 0.085)), titanium_dark, bevel=0.012)
        x_head_face = px - (p_w + 0.03) / 2.0 - 0.004
        add_box(f'lab_pillar_{key}_nameplate', (0.010, 0.43, 0.095),
                (x_head_face + 0.004, py_c, Z(p_h + 0.085)), gunmetal, bevel=0.004)
        make_text(f'lab_pillar_{key}_label', label, 0.068,
                  x_head_face - 0.006, py_c, Z(p_h + 0.085),
                  title_emit, facing='-x')
        # dark recessed front vent panel (dynamic LED strip overlays here)
        # bottom raised to 0.56 m so LOCAL VICTUS clears the console screen
        X_PANEL = px - p_w / 2.0 - 0.004
        add_box(f'lab_pillar_{key}_panel', (0.012, 0.29, 1.30),
                (X_PANEL + 0.002, py_c, Z(1.21)), gunmetal, bevel=0.004)
        # horizontal vent slots below the LED zone
        for si in range(8):
            add_box(f'lab_pillar_{key}_slot_{si}', (0.014, 0.20, 0.015),
                    (X_PANEL - 0.002, py_c, Z(0.22 + si * 0.042)),
                    titanium_dark)
        pillars[key] = {
            'panel_x': X_PANEL - 0.004,
            'y': py_c,
            'z0': 0.56,
            'z1': 1.86,
            'w': 0.29,
            'label_y': py_c,
        }

    # Tailscale mesh light line: physically continuous pillar-to-pillar.
    y_t0, y_t1 = pillar_y_oci - 0.02, pillar_y_local + 0.02
    line_x = X_STONE - 0.012
    add_box('lab_tail_line', (0.018, y_t1 - y_t0, 0.022),
            (line_x, (y_t0 + y_t1) / 2.0, Z(0.245)), tail_emit)
    for key, py_t in (('local', pillar_y_local), ('oci', pillar_y_oci)):
        x_arm0 = px - p_w / 2.0 + 0.001
        add_box(f'lab_tail_arm_{key}', (line_x - x_arm0 + 0.012, 0.022, 0.022),
                ((line_x + x_arm0) / 2.0, py_t, Z(0.245)), tail_emit)
    make_text('lab_tail_label', 'TAILSCALE MESH', 0.042,
              line_x - 0.010, stone_mid_y, Z(0.185), amber_soft, facing='-x')

    # ------------------------------------------------------------- console desk
    # Curved monolithic brushed-titanium waterfall desk (legs blend into the
    # top), dark smoked-glass inlay, sloped recessed touchscreen bezel, angled
    # 28 deg toward the command wall. Two low ergonomic leather chairs.
    desk_cx, desk_cy = -15.40, 1.82
    DESK_YAW = math.radians(-30.0)   # 30 deg off-axis, facing the command wall
    desk_root = link(bpy.data.objects.new('lab_desk_root', None))
    desk_root.location = (desk_cx, desk_cy, Z(0.0))
    desk_root.rotation_euler = (0.0, 0.0, DESK_YAW)

    def desk_pt(lx, ly, lz):
        c, s = math.cos(DESK_YAW), math.sin(DESK_YAW)
        return (desk_cx + lx * c - ly * s, desk_cy + lx * s + ly * c, Z(lz))

    def smooth_obj(ob):
        for pl in ob.data.polygons:
            pl.use_smooth = True

    def mesh_obj(name, verts, faces, mat, parent=None, smooth=True, bevel=0.0,
                 bevel_seg=2, subsurf=0):
        me = bpy.data.meshes.new(name)
        me.from_pydata(verts, [], faces)
        me.update()
        if smooth:
            me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
        ob = link(bpy.data.objects.new(name, me))
        if mat is not None:
            ob.data.materials.append(mat)
        if bevel > 0.0:
            mod = ob.modifiers.new('bevel', 'BEVEL')
            mod.width = bevel
            mod.segments = bevel_seg
        if subsurf > 0:
            mod = ob.modifiers.new('subsurf', 'SUBSURF')
            mod.levels = subsurf
            mod.render_levels = subsurf
        if parent is not None:
            ob.parent = parent
            ob.matrix_parent_inverse = Matrix.Identity(4)
        return ob

    def cyl_parent(name, radius, depth, loc, mat, rot=(0.0, 0.0, 0.0), segs=24,
                   parent=None):
        ob = add_cyl(name, radius, depth, loc, mat, rot=rot, segs=segs)
        if parent is not None:
            ob.parent = parent
            ob.matrix_parent_inverse = Matrix.Identity(4)
        return ob

    def add_tube(name, pts, radius, mat, parent):
        cu = bpy.data.curves.new(name, 'CURVE')
        cu.dimensions = '3D'
        cu.bevel_depth = radius
        cu.bevel_resolution = 4
        cu.resolution_u = 14
        cu.use_fill_caps = True
        sp = cu.splines.new('NURBS')
        sp.points.add(len(pts) - 1)
        for i, p in enumerate(pts):
            sp.points[i].co = (p[0], p[1], p[2], 1.0)
        sp.use_endpoint_u = True
        sp.order_u = min(4, len(pts))
        ob = link(bpy.data.objects.new(name, cu))
        ob.data.materials.append(mat)
        ob.parent = parent
        ob.matrix_parent_inverse = Matrix.Identity(4)
        return ob

    TOP_Z = 0.730
    DK_HX, DK_HY = 0.70, 1.35      # depth 1.40 x length 2.70
    DK_T = 0.054                   # titanium ribbon thickness
    DK_R = 0.28                    # waterfall corner radius
    zc = TOP_Z - DK_T / 2.0
    zb = 0.015
    prof = [(-DK_HY, zb), (-DK_HY, zc - DK_R)]
    for i in range(1, 13):
        a = math.radians(180.0 - 90.0 * i / 12.0)
        prof.append((-DK_HY + DK_R + DK_R * math.cos(a), zc - DK_R + DK_R * math.sin(a)))
    for i in range(1, 13):
        a = math.radians(90.0 - 90.0 * i / 12.0)
        prof.append((DK_HY - DK_R + DK_R * math.cos(a), zc - DK_R + DK_R * math.sin(a)))
    prof.append((DK_HY, zb))
    inset, outset = [], []
    for i, p in enumerate(prof):
        p0 = prof[max(i - 1, 0)]
        p1 = prof[min(i + 1, len(prof) - 1)]
        ty, tz = p1[0] - p0[0], p1[1] - p0[1]
        tl = math.hypot(ty, tz) or 1.0
        ny, nz = -tz / tl, ty / tl
        inset.append((p[0] - ny * DK_T / 2.0, p[1] - nz * DK_T / 2.0))
        outset.append((p[0] + ny * DK_T / 2.0, p[1] + nz * DK_T / 2.0))
    ring = inset + list(reversed(outset))
    m = len(ring)
    dverts = [(x, y, z) for x in (-DK_HX, DK_HX) for (y, z) in ring]
    dfaces = [tuple(reversed(range(m))), tuple(range(m, 2 * m))]
    for a in range(m):
        b = (a + 1) % m
        dfaces.append((a, b, m + b, m + a))
    mesh_obj('lab_desk_body', dverts, dfaces, desk_titanium, parent=desk_root,
             smooth=True, bevel=0.016, bevel_seg=3)

    # dark smoked-glass inlay on the titanium top
    add_box('lab_desk_glass', (1.02, 2.38, 0.016),
            (0.0, 0.0, TOP_Z + 0.004), smoked_glass, bevel=0.008, segments=3,
            parent=desk_root)
    glass_top = TOP_Z + 0.012

    # sloped recessed touchscreen: wedge bezel rising from near edge, screen
    # inlaid 8 mm above the bezel plane, framed by a slim dark rim
    DS_TILT = math.radians(14.0)
    DS_CX, DS_CY = 0.14, 0.02
    BAY_HX, BAY_HY = 0.42, 0.85
    DS_HALF_X, DS_HALF_Y = 0.38, 0.80
    bay_x0, bay_x1 = DS_CX - BAY_HX, DS_CX + BAY_HX
    bay_y0, bay_y1 = DS_CY - BAY_HY, DS_CY + BAY_HY
    z_near = TOP_Z + 0.014
    tan_t = math.tan(DS_TILT)
    z_far = z_near + (bay_x1 - bay_x0) * tan_t
    zbay = TOP_Z - 0.030
    bverts = [
        (bay_x0, bay_y0, zbay), (bay_x1, bay_y0, zbay),
        (bay_x1, bay_y1, zbay), (bay_x0, bay_y1, zbay),
        (bay_x0, bay_y0, z_near), (bay_x1, bay_y0, z_far),
        (bay_x1, bay_y1, z_far), (bay_x0, bay_y1, z_near),
    ]
    bfaces = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1),
              (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    mesh_obj('lab_desk_bezel', bverts, bfaces, titanium_dark, parent=desk_root,
             smooth=False, bevel=0.012, bevel_seg=2)
    screen_zc = z_near + (DS_CX - bay_x0) * tan_t + 0.007
    add_box('lab_desk_screen', (DS_HALF_X * 2.0, DS_HALF_Y * 2.0, 0.014),
            (DS_CX, DS_CY, screen_zc), oled_dark, rot=(0.0, -DS_TILT, 0.0),
            bevel=0.006, segments=2, parent=desk_root)

    def desk_screen_pt(u, v):
        lx = DS_CX + u * math.cos(DS_TILT)
        lz = screen_zc + u * math.sin(DS_TILT)
        return desk_pt(lx, DS_CY + v, lz + 0.008)

    # low-profile dark-anodized mechanical keyboard in front of the bay
    KB_X, KB_Y = -0.51, 0.03
    add_box('lab_desk_kb_base', (0.17, 0.46, 0.016),
            (KB_X, KB_Y, glass_top + 0.008), key_anodized, bevel=0.006,
            parent=desk_root)
    for row_i, kx in enumerate((-0.048, 0.0, 0.048)):
        for col_i in range(11):
            ky = -0.195 + col_i * 0.039
            is_accent = row_i == 0 and col_i in (0, 10)
            add_box(f'lab_desk_kb_key_{row_i}_{col_i}', (0.034, 0.031, 0.007),
                    (KB_X + kx, KB_Y + ky, glass_top + 0.020),
                    amber_soft if is_accent else key_anodized,
                    bevel=0.002, segments=1, parent=desk_root)
    # ergonomic low mouse
    add_box('lab_desk_mouse_base', (0.105, 0.064, 0.020),
            (-0.50, 0.50, glass_top + 0.010), gunmetal, bevel=0.018,
            segments=3, parent=desk_root)
    add_box('lab_desk_mouse_top', (0.072, 0.050, 0.012),
            (-0.48, 0.50, glass_top + 0.022), key_anodized, bevel=0.014,
            segments=3, parent=desk_root)
    # minimal macro dial / pad
    add_box('lab_desk_macro_pad', (0.17, 0.18, 0.014),
            (-0.49, -0.42, glass_top + 0.007), key_anodized, bevel=0.010,
            parent=desk_root)
    for bi, (bx, by) in enumerate(((-0.545, -0.375), (-0.545, -0.445), (-0.465, -0.375))):
        add_box(f'lab_desk_macro_btn_{bi}', (0.036, 0.036, 0.010),
                (bx, by, glass_top + 0.018), gunmetal, bevel=0.004,
                parent=desk_root)
    dial_w = desk_pt(-0.455, -0.445, glass_top + 0.022)
    add_cyl('lab_desk_macro_dial', 0.040, 0.026, dial_w, desk_titanium, segs=28)
    add_cyl('lab_desk_macro_dial_cap', 0.028, 0.010,
            desk_pt(-0.455, -0.445, glass_top + 0.040), amber_soft, segs=28)

    # contoured backrest: curved/reclined pad wrapping around the sitter
    def curved_pad(name, parent, cx, cz, hy, hz, thick, curve, recline,
                   mat, nu=13, nv=7, taper=0.90):
        outer, inner = [], []
        for j in range(nv):
            v = j / (nv - 1)
            z = cz - hz / 2.0 + hz * v
            wy = hy * (1.0 - (1.0 - taper) * v)
            xr = cx - recline * (v - 0.5) * hz
            for i in range(nu):
                u = i / (nu - 1) * 2.0 - 1.0
                y = u * wy
                xf = xr - curve * (1.0 - u * u)
                outer.append((xf, y, z))
                inner.append((xf - thick, y, z))
        verts = outer + inner
        faces = []
        def ix(layer, i, j):
            return layer * (nu * nv) + j * nu + i
        for j in range(nv - 1):
            for i in range(nu - 1):
                faces.append((ix(0, i, j), ix(0, i + 1, j), ix(0, i + 1, j + 1), ix(0, i, j + 1)))
                faces.append((ix(1, i, j), ix(1, i, j + 1), ix(1, i + 1, j + 1), ix(1, i + 1, j)))
        for j in range(nv - 1):
            faces.append((ix(0, 0, j), ix(0, 0, j + 1), ix(1, 0, j + 1), ix(1, 0, j)))
            faces.append((ix(0, nu - 1, j), ix(1, nu - 1, j), ix(1, nu - 1, j + 1), ix(0, nu - 1, j + 1)))
        for i in range(nu - 1):
            faces.append((ix(0, i, 0), ix(1, i, 0), ix(1, i + 1, 0), ix(0, i + 1, 0)))
            faces.append((ix(0, i, nv - 1), ix(0, i + 1, nv - 1), ix(1, i + 1, nv - 1), ix(1, i, nv - 1)))
        return mesh_obj(name, verts, faces, mat, parent=parent, smooth=True,
                        bevel=0.012, bevel_seg=2, subsurf=1)

    # 2 low ergonomic leather work chairs tucked on the seating side
    CHX = -0.46
    for ci, chy in enumerate((0.68, -0.68)):
        root = link(bpy.data.objects.new(f'lab_chair_{ci}', None))
        root.parent = desk_root
        root.matrix_parent_inverse = Matrix.Identity(4)
        root.location = (CHX, chy, 0.0)
        # 5-star base + casters
        cyl_parent(f'lab_chair_{ci}_hub', 0.055, 0.060, (0.0, 0.0, 0.075),
                   gunmetal, segs=20, parent=root)
        for k in range(5):
            a = math.radians(90.0 + k * 72.0)
            ca, sa = math.cos(a), math.sin(a)
            leg = add_box(f'lab_chair_{ci}_leg_{k}', (0.31, 0.048, 0.034),
                          (0.155 * ca, 0.155 * sa, 0.078), gunmetal,
                          rot=(0.0, 0.0, a), bevel=0.014, segments=2, parent=root)
            smooth_obj(leg)
            cyl_parent(f'lab_chair_{ci}_castor_{k}', 0.028, 0.032,
                       (0.315 * ca, 0.315 * sa, 0.030), key_anodized,
                       rot=(math.radians(90.0), 0.0, a), segs=16, parent=root)
        cyl_parent(f'lab_chair_{ci}_lift', 0.036, 0.28, (0.0, 0.0, 0.27),
                   gunmetal, segs=20, parent=root)
        cyl_parent(f'lab_chair_{ci}_lift_cover', 0.052, 0.05, (0.0, 0.0, 0.40),
                   gunmetal, segs=20, parent=root)
        # seat shell + padded leather cushion
        shell = add_box(f'lab_chair_{ci}_seat_shell', (0.44, 0.46, 0.045),
                        (0.0, 0.0, 0.425), gunmetal, bevel=0.02, segments=2, parent=root)
        smooth_obj(shell)
        seat = add_box(f'lab_chair_{ci}_seat', (0.52, 0.52, 0.10),
                       (0.015, 0.0, 0.485), leather, bevel=0.045, segments=5, parent=root)
        smooth_obj(seat)
        # contoured leaning backrest + support spine
        curved_pad(f'lab_chair_{ci}_back', root, -0.265, 0.665, 0.235, 0.32,
                   0.070, 0.052, 0.28, leather, taper=0.86)
        spine = add_box(f'lab_chair_{ci}_back_spine', (0.04, 0.08, 0.28),
                        (-0.295, 0.0, 0.52), gunmetal, bevel=0.012, segments=2, parent=root)
        # curved armrests (leather pads + gunmetal supports)
        for s in (-1.0, 1.0):
            sy = s * 0.315
            add_tube(f'lab_chair_{ci}_arm_{s}',
                     [(-0.20, sy, 0.595), (-0.10, sy * 1.02, 0.630),
                      (0.04, sy * 1.02, 0.638), (0.15, sy, 0.618),
                      (0.19, sy * 0.96, 0.580)], 0.028, leather, root)
            add_tube(f'lab_chair_{ci}_arm_post_{s}',
                     [(0.03, sy, 0.625), (0.03, sy * 0.92, 0.51),
                      (0.005, sy * 0.84, 0.445)], 0.018, gunmetal, root)

    # ------------------------------------------------------------- camera/render
    sc.use_nodes = False
    cam_d = bpy.data.cameras.new('LabCam')
    cam_d.lens = LAB_LENS
    cam_d.sensor_width = 36.0 * (W / 1920.0)
    cam_d.dof.use_dof = False
    lab_cam = link(bpy.data.objects.new('LabCam', cam_d))
    lab_cam.location = LAB_CAM
    tgt = link(bpy.data.objects.new('LabTgt', None))
    tgt.location = LAB_TGT
    con = lab_cam.constraints.new('TRACK_TO')
    con.target = tgt
    sc.camera = lab_cam

    # render settings
    R_X, R_Y = W * SSAA, H * SSAA
    sc.render.engine = 'CYCLES'
    sc.cycles.samples = SAMPLES
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.adaptive_threshold = 0.015
    sc.cycles.use_denoising = True
    sc.cycles.denoiser = 'OPENIMAGEDENOISE'
    sc.cycles.sample_clamp_indirect = 3.0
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
                print(f'[lab] GPU {dtype}: {gpu[0].name}')
                break
    except Exception as exc:
        print(f'[lab] setup GPU gagal, fallback CPU: {exc}')
    # OpenImageDenoise (explicitly required; works on CPU with GPU render)
    sc.cycles.denoiser = 'OPENIMAGEDENOISE'
    try:
        sc.cycles.denoising_use_gpu = False
    except Exception:
        pass

    bpy.context.view_layer.update()

    # ------------------------------------------------------------ projection
    def project_px(pt):
        co = world_to_camera_view(sc, lab_cam, Vector(pt))
        return [co.x * R_X / SSAA, (1.0 - co.y) * R_Y / SSAA]

    def project_norm(pt):
        px, py = project_px(pt)
        return [(px - OVERSCAN_X) / 1920.0, (py - OVERSCAN_Y) / 1080.0]

    def sort_quad(world_pts):
        proj = [(p, project_px(p)) for p in world_pts]
        cx = sum(q[1][0] for q in proj) / 4.0
        cy = sum(q[1][1] for q in proj) / 4.0
        ordered = sorted(proj, key=lambda q: math.atan2(q[1][1] - cy, q[1][0] - cx))
        # TL anchor: topmost (y weighted 2x) so steep/wide quads such as the
        # console screen keep the texture upright (y+x let BL win narrowly).
        idx = min(range(4), key=lambda i: ordered[i][1][1] + 0.5 * ordered[i][1][0])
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

    oled_world = [
        (X_OLED, OLED_YC - OLED_W / 2.0, Z(OLED_ZC - OLED_H / 2.0)),
        (X_OLED, OLED_YC - OLED_W / 2.0, Z(OLED_ZC + OLED_H / 2.0)),
        (X_OLED, OLED_YC + OLED_W / 2.0, Z(OLED_ZC + OLED_H / 2.0)),
        (X_OLED, OLED_YC + OLED_W / 2.0, Z(OLED_ZC - OLED_H / 2.0)),
    ]
    desk_world = [
        desk_screen_pt(-DS_HALF_X, -DS_HALF_Y),
        desk_screen_pt(-DS_HALF_X, DS_HALF_Y),
        desk_screen_pt(DS_HALF_X, DS_HALF_Y),
        desk_screen_pt(DS_HALF_X, -DS_HALF_Y),
    ]
    def ex_face(s, z):
        return (EX_C[0] + s * EX_THAT[0] + EX_NIN[0] * 0.01,
                EX_C[1] + s * EX_THAT[1] + EX_NIN[1] * 0.01, Z(z))

    exit_world = [
        ex_face(-EX_DOOR_W / 2.0 + 0.04, 0.02),
        ex_face(EX_DOOR_W / 2.0 - 0.04, 0.02),
        ex_face(EX_DOOR_W / 2.0 - 0.04, EX_H - 0.04),
        ex_face(-EX_DOOR_W / 2.0 + 0.04, EX_H - 0.04),
    ]
    audio_world = [
        (X_LABFACE - 0.02, DOOR_Y0 + 0.04, Z(0.02)),
        (X_LABFACE - 0.02, DOOR_Y1 - 0.04, Z(0.02)),
        (X_LABFACE - 0.02, DOOR_Y1 - 0.04, Z(DOOR_H - 0.02)),
        (X_LABFACE - 0.02, DOOR_Y0 + 0.04, Z(DOOR_H - 0.02)),
    ]
    glass_world = [
        (gx, G_Y0 + 0.03, Z(G_Z0 + 0.02)),
        (gx, G_Y1 - 0.03, Z(G_Z0 + 0.02)),
        (gx, G_Y1 - 0.03, Z(G_Z1 - 0.02)),
        (gx, G_Y0 + 0.03, Z(G_Z1 - 0.02)),
    ]
    pillar_world = {}
    for key in ('local', 'oci'):
        p = pillars[key]
        pillar_world[key] = [
            (p['panel_x'], p['y'] - p['w'] / 2.0, Z(p['z0'])),
            (p['panel_x'], p['y'] - p['w'] / 2.0, Z(p['z1'])),
            (p['panel_x'], p['y'] + p['w'] / 2.0, Z(p['z1'])),
            (p['panel_x'], p['y'] + p['w'] / 2.0, Z(p['z0'])),
        ]
    # overlay quad hugging the Tailscale mesh light line (for Sync Memory pulses)
    tail_line_x = line_x - 0.012
    tail_world = [
        (tail_line_x, y_t0, Z(0.245 - 0.045)),
        (tail_line_x, y_t0, Z(0.245 + 0.045)),
        (tail_line_x, y_t1, Z(0.245 + 0.045)),
        (tail_line_x, y_t1, Z(0.245 - 0.045)),
    ]

    surfaces = {
        'oled': dict(label='HERMES CONTROL TOWER frameless OLED', plane='command wall',
                     **sort_quad(oled_world)),
        'desk_ui': dict(label='Console desk inlaid touchscreen', plane='z=const (table top)',
                        **sort_quad(desk_world)),
        'pillar_local': dict(label='LOCAL VICTUS titanium pillar LED panel',
                             plane='pillar front face', **sort_quad(pillar_world['local'])),
        'pillar_oci': dict(label='OCI E5 titanium pillar LED panel',
                           plane='pillar front face', **sort_quad(pillar_world['oci'])),
        'exit_door': dict(label='Exit to stair corridor -> Garage 44',
                          plane='NE chamfer wall', **sort_quad(exit_world)),
        'audio_door': dict(label='Door to Room 2 Audio Lounge',
                           plane='east wall centre', **sort_quad(audio_world)),
        'glass_partition': dict(label='Acoustic glass looking into Garage 44',
                                plane='garage west wall', **sort_quad(glass_world)),
        'tailscale_line': dict(label='Tailscale mesh light line (sync pulse overlay)',
                               plane='command wall base', **sort_quad(tail_world)),
    }

    meta = {
        'version': 1,
        'room': 'lab',
        'design': 'room3-command-lab',
        'phase': PRIMARY_PHASE,
        'phases': list(PHASES),
        'images': {p: os.path.basename(phase_out_path(p)) for p in ALL_PHASES},
        'image': os.path.basename(OUT),
        'resolution': [W, H],
        'reference': [1920, 1080],
        'overscan_px': {'x': OVERSCAN_X, 'y': OVERSCAN_Y},
        'camera': {'loc': LAB_CAM, 'target': LAB_TGT, 'lens_mm': LAB_LENS},
        'surfaces': surfaces,
        'masks': {
            'fg_occlusion': f'lab-fg-mask-{PRIMARY_PHASE}.png',
            'fg_front_occlusion': f'lab-fg-front-mask-{PRIMARY_PHASE}.png',
            'depth': os.path.basename(DEPTH_OUT),
        },
        'notes': {
            'shield_strict_lock': 'ferrari_bronze_shield unmodified from render_hero.py; glass untinted',
            'room3_origin': 'west wing x<-10.8 facing east',
            'desk_yaw_deg': -30.0,
            'desk_face_command_wall_deg': 30.0,
            'desk_height_m': TOP_Z,
            'desk_ui_tilt_deg': round(math.degrees(DS_TILT), 1),
            'pillar_local_led_z': [0.56, 1.86],
            'preview_phase_sync': os.environ.get('VITRINE_LAB_PREVIEW_SYNC', '0') == '1',
            'desk_style': 'curved monolithic brushed-titanium waterfall desk, smoked glass inlay',
            'exit_plane': 'NE chamfer wall facing camera',
            'denoiser': 'OPENIMAGEDENOISE',
        },
    }
    with open(META_OUT, 'w', encoding='utf-8') as fh:
        json.dump(meta, fh, indent=2)
    print(f'[lab] TULIS {META_OUT}')

    # shield check polygons (camera vs hero camera)
    SH_H = SHIELD_W * (874.0 / 1024.0)
    shield_corners = [
        (SHIELD_X - SHIELD_W / 2.0, WALL_Y - 0.03, SHIELD_Z - SH_H / 2.0),
        (SHIELD_X + SHIELD_W / 2.0, WALL_Y - 0.03, SHIELD_Z - SH_H / 2.0),
        (SHIELD_X + SHIELD_W / 2.0, WALL_Y - 0.03, SHIELD_Z + SH_H / 2.0),
        (SHIELD_X - SHIELD_W / 2.0, WALL_Y - 0.03, SHIELD_Z + SH_H / 2.0),
    ]
    sp = [project_px(p) for p in shield_corners]
    scx = sum(p[0] for p in sp) / 4.0
    scy = sum(p[1] for p in sp) / 4.0
    shield_lab_poly = [[scx + (p[0] - scx) * 0.55, scy + (p[1] - scy) * 0.55] for p in sp]

    def hero_px(pt):
        co = world_to_camera_view(sc, hero_cam, Vector(pt))
        return [co.x * W, (1.0 - co.y) * H]
    shp = [hero_px(p) for p in shield_corners]
    hcx = sum(p[0] for p in shp) / 4.0
    hcy = sum(p[1] for p in shp) / 4.0
    shield_hero_poly = [[hcx + (p[0] - hcx) * 0.72, hcy + (p[1] - hcy) * 0.72] for p in shp]

    phase_cfg = {
        'morning':   {'exposure': 1.10, 'warm': (1.0, 0.80, 0.60), 'soft': (1.0, 0.88, 0.74), 'scale': 0.92},
        'afternoon': {'exposure': 1.14, 'warm': (1.0, 0.76, 0.52), 'soft': (1.0, 0.84, 0.68), 'scale': 1.00},
        'golden':    {'exposure': 1.08, 'warm': (1.0, 0.66, 0.38), 'soft': (1.0, 0.78, 0.56), 'scale': 0.94},
        'night':     {'exposure': 1.04, 'warm': (1.0, 0.62, 0.34), 'soft': (1.0, 0.74, 0.50), 'scale': 0.88},
    }
    lab_lights = []

    def build_lab_lights(phase):
        for o in list(lab_lights):
            d = o.data
            bpy.data.objects.remove(o, do_unlink=True)
            if d.users == 0:
                bpy.data.lights.remove(d)
        lab_lights.clear()
        cfg = phase_cfg.get(phase, phase_cfg['afternoon'])
        configure_phase(phase)
        sc.view_settings.exposure = cfg['exposure']

        def area(name, loc, tgt_pt, energy, size, color, size_y=None,
                 glossy=False, diffuse=True, shadow=True):
            d = bpy.data.lights.new(name, 'AREA')
            d.energy = energy
            d.size = size
            if size_y:
                d.shape = 'RECTANGLE'
                d.size_y = size_y
            d.color = color
            d.use_shadow = shadow
            o = link(bpy.data.objects.new(name, d))
            o.location = loc
            arah = Vector(tgt_pt) - Vector(loc)
            o.rotation_euler = arah.to_track_quat('-Z', 'Y').to_euler()
            o.visible_diffuse = diffuse
            o.visible_glossy = glossy
            o.visible_transmission = False
            lab_lights.append(o)
            return o

        s = cfg['scale']
        warm = cfg['warm']
        soft = cfg['soft']
        # ceiling cove spill / general room fill
        area('LAB_COVE_FILL', (-16.2, 0.8, Z(ceil_z + 0.05)),
             (-16.2, 0.8, Z(0.0)), 260 * s, 5.0, (1.0, 0.72, 0.46), size_y=5.0,
             glossy=False)
        area('LAB_CEIL_WASH', (-16.0, 0.8, Z(2.55)),
             (-16.6, 0.8, Z(3.10)), 34 * s, 5.5, warm, size_y=4.5,
             glossy=False)
        # wall wash above command wall (grazes stone panel + walnut)
        area('LAB_WALL_WASH', (X_LABFACE - 0.55, OLED_YC, Z(2.80)),
             (X_STONE, OLED_YC, Z(1.55)), 45 * s, 2.2, (1.0, 0.74, 0.50),
             size_y=0.55, glossy=False)
        # interior warm light inside the open audio lounge doorway
        area('LAB_AUDIO_INNER', (x_in0 + 0.40, dy_mid, Z(2.12)),
             (x_in1 - 0.10, dy_mid, Z(0.85)), 22 * s, 0.50,
             (1.0, 0.64, 0.36), size_y=0.55, glossy=False)
        # title / trim accent (kept low; stone albedo is already dark)
        area('LAB_TITLE_ACCENT', (X_LABFACE - 0.40, OLED_YC, Z(2.86)),
             (X_STONE, OLED_YC, Z(2.64)), 14 * s, 1.5, (1.0, 0.84, 0.64),
             size_y=0.30, glossy=False)
        # desk key light
        area('LAB_DESK_KEY', (desk_cx - 0.35, desk_cy + 0.30, Z(2.60)),
             (desk_cx, desk_cy, Z(TOP_Z + 0.05)), 190 * s, 1.8, (1.0, 0.80, 0.60),
             size_y=1.4, glossy=False)
        # warm spill out of the open AUDIO LOUNGE doorway
        area('LAB_AUDIO_SPILL', (X_LABFACE - 0.22, dy_mid, Z(1.55)),
             (X_LABFACE - 1.35, dy_mid, Z(0.15)), 26 * s, 0.65,
             (1.0, 0.64, 0.36), size_y=0.75, glossy=False)
        # side fill for pillars / right edge
        area('LAB_RIGHT_FILL', (-12.8, -5.2, Z(2.65)),
             (-12.1, -4.6, Z(1.2)), 110 * s, 1.6, warm, size_y=1.6, glossy=False)
        # corridor warm spill inside the chamfer exit door
        cl0 = chamfer_pt(0.0, 0.55, 2.28)
        cl1 = chamfer_pt(0.0, 1.15, 0.45)
        area('LAB_CORRIDOR_LIGHT', cl0, cl1, 110 * s, 0.50,
             (1.0, 0.66, 0.36), glossy=False)
        # warm key on the SF-26 shifted north behind the glass
        area('LAB_GARAGE_CAR_KEY', (-0.55, 3.4, Z(3.9)),
             (0.0, 4.0, Z(0.65)), 320 * s, 2.6, soft, size_y=1.8,
             glossy=True)
        area('LAB_NORTH_FILL', (-15.2, 3.0, Z(2.7)),
             (-14.6, Y_NORTH - 0.1, Z(1.2)), 130 * s, 2.8, warm, size_y=2.2,
             glossy=False)
        # glass-side subtle fill (keeps lab interior from going black next to garage)
        area('LAB_GLASS_SILL', (-12.2, 4.3, Z(2.55)),
             (-14.5, 3.0, Z(0.9)), 60 * s, 2.4, (1.0, 0.82, 0.64),
             size_y=0.25, glossy=False)
        log_str = f'[lab] lights {phase} exposure={cfg["exposure"]} scale={s}'
        print(log_str)

    # shield check helper (post-render via Pillow in a subprocess is overkill;
    # write polygon data and let tools/verify_lab_shield.py validate).
    check = {
        'phases': [{'phase': p, 'image': phase_out_path(p),
                    'hero_ref': os.path.join(FRAMES_DIR, f'hero-{p}.png')} for p in PHASES],
        'shield_lab_poly_px': shield_lab_poly,
        'shield_hero_poly_px': shield_hero_poly,
        'out': SHIELD_CHECK_OUT,
    }

    # depth pass (view Z, inverted: white=near) written with the first phase
    # using the same camera as the beauty frames, so lab-depth.png always
    # matches the current framing.
    vl = bpy.context.view_layer
    vl.use_pass_z = True
    tmp_depth_dir = '/tmp/noir_lab_depth'
    os.makedirs(tmp_depth_dir, exist_ok=True)
    for fn in os.listdir(tmp_depth_dir):
        fpath = os.path.join(tmp_depth_dir, fn)
        if os.path.isfile(fpath):
            os.remove(fpath)

    # foreground occlusion masks (film transparent -> alpha = silhouette):
    # full fg = desk + chairs (hides back-wall overlays behind the console),
    # front = chairs only (occludes the desk screen if a chair crosses it).
    fg_prefixes = ('lab_desk_', 'lab_chair_')
    front_prefixes = ('lab_chair_',)
    saved_hide = {ob.name: ob.hide_render for ob in bpy.data.objects}

    def render_mask_set(prefixes, raw):
        for ob in bpy.data.objects:
            if ob.type in ('MESH', 'CURVE', 'FONT', 'SURFACE', 'META'):
                ob.hide_render = not ob.name.startswith(prefixes)
        sc.render.film_transparent = True
        sc.render.image_settings.color_mode = 'RGBA'
        saved_samples = sc.cycles.samples
        saved_adaptive = sc.cycles.use_adaptive_sampling
        saved_denoise = sc.cycles.use_denoising
        saved_fp = sc.render.filepath
        saved_nodes = sc.use_nodes
        sc.use_nodes = False
        sc.cycles.samples = 16
        sc.cycles.use_adaptive_sampling = False
        sc.cycles.use_denoising = False
        sc.render.filepath = raw
        print(f'[lab] render mask {os.path.basename(raw)} ...')
        try:
            bpy.ops.render.render(write_still=True)
            print(f'[lab] TULIS {raw}')
        except Exception as exc:
            print(f'[lab] WARNING: mask render gagal: {exc}')
        sc.use_nodes = saved_nodes
        sc.render.film_transparent = False
        sc.render.image_settings.color_mode = 'RGB'
        sc.cycles.samples = saved_samples
        sc.cycles.use_adaptive_sampling = saved_adaptive
        sc.cycles.use_denoising = saved_denoise
        sc.render.filepath = saved_fp
        for ob in bpy.data.objects:
            ob.hide_render = saved_hide.get(ob.name, ob.hide_render)

    def render_fg_mask(phase):
        render_mask_set(fg_prefixes, f'/tmp/noir_lab_fg_raw_{phase}.png')
        render_mask_set(front_prefixes, f'/tmp/noir_lab_front_raw_{phase}.png')

    rendered_paths = []
    for idx_p, phase in enumerate(PHASES):
        build_lab_lights(phase)
        out = phase_out_path(phase)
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
        sc.render.filepath = out
        print(f'[lab] render {phase} {R_X}x{R_Y} samples={SAMPLES} ...')
        bpy.ops.render.render(write_still=True)
        if idx_p == 0:
            new_depth = [os.path.join(tmp_depth_dir, f)
                         for f in sorted(os.listdir(tmp_depth_dir))
                         if f.lower().endswith('.png')]
            if new_depth:
                os.replace(new_depth[0], DEPTH_OUT)
                print(f'[lab] TULIS {DEPTH_OUT} ({W}x{H})')
            else:
                print('[lab] WARNING: depth pass not written')
        sc.use_nodes = False
        print(f'[lab] TULIS {out} ({W}x{H})')
        rendered_paths.append(out)
        if os.environ.get('VITRINE_LAB_FG_MASK', '1') != '0':
            render_fg_mask(phase)

    primary_src = phase_out_path(PRIMARY_PHASE)
    if os.path.exists(primary_src) and os.path.abspath(primary_src) != os.path.abspath(OUT):
        shutil.copyfile(primary_src, OUT)
        print(f'[lab] TULIS {OUT} (salinan {PRIMARY_PHASE})')

    preview_sync = os.environ.get('VITRINE_LAB_PREVIEW_SYNC', '0') == '1'
    if preview_sync and os.path.exists(primary_src):
        for p in ALL_PHASES:
            if p == PRIMARY_PHASE:
                continue
            dst = phase_out_path(p)
            shutil.copyfile(primary_src, dst)
            print(f'[lab] TULIS {dst} (salinan preview {PRIMARY_PHASE})')

    # convert raw alpha masks to grayscale masks (plus preview phase slot sync)
    mask_pairs = []
    for phase in PHASES:
        for raw, out_fmt in ((f'/tmp/noir_lab_fg_raw_{phase}.png', 'lab-fg-mask-{}.png'),
                             (f'/tmp/noir_lab_front_raw_{phase}.png', 'lab-fg-front-mask-{}.png')):
            if os.path.exists(raw):
                mask_pairs.append((raw, os.path.join(OUT_DIR, out_fmt.format(phase)),
                                   'lab-fg-mask.png' if 'front' not in out_fmt else 'lab-fg-front-mask.png'))
    if mask_pairs:
        try:
            py = '/usr/bin/python3' if os.path.exists('/usr/bin/python3') else sys.executable
            script = (
                "from PIL import Image\n"
                "import os, shutil\n"
                f"pairs = {mask_pairs!r}\n"
                f"W, H, primary, out_dir = {W}, {H}, {PRIMARY_PHASE!r}, {OUT_DIR!r}\n"
                f"all_phases, sync = {list(ALL_PHASES)!r}, {preview_sync!r}\n"
                "for raw, mask_out, generic in pairs:\n"
                "    im = Image.open(raw).convert('RGBA')\n"
                "    if im.size != (W, H):\n"
                "        im = im.resize((W, H), Image.Resampling.LANCZOS)\n"
                "    alpha = im.getchannel('A')\n"
                "    alpha.save(mask_out)\n"
                "    print('[lab] TULIS ' + mask_out)\n"
                "    for ph in all_phases:\n"
                "        slot = os.path.join(out_dir, os.path.basename(mask_out).replace(primary, ph))\n"
                "        if sync or slot == mask_out:\n"
                "            alpha.save(slot)\n"
                "            print('[lab] TULIS ' + slot)\n"
                "    if mask_out.endswith('-' + primary + '.png'):\n"
                "        prev = os.path.join(out_dir, generic)\n"
                "        alpha.save(prev)\n"
                "        print('[lab] TULIS ' + prev)\n"
                "    os.remove(raw)\n"
            )
            subprocess.run([py, '-c', script], check=True)
        except Exception as exc:
            print(f'[lab] WARNING: konversi fg mask gagal: {exc}')

    with open(SHIELD_CHECK_OUT, 'w', encoding='utf-8') as fh:
        json.dump(check, fh, indent=2)
    print(f'[lab] TULIS {SHIELD_CHECK_OUT}')


if __name__ == '__main__':
    main()
