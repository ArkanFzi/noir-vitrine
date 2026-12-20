"""Architecture shell for Room 2 (Opsi 5: wide splayed lounge, diagonal 3/4 view).

Plan view (world X right, Y toward Garage 44):
  - Garage 44 sits at y > -2.75 (imported live from render_hero.py).
  - Glass partition wall: y = -2.75, x in [-2.2, 2.35]  (floor-to-ceiling, clear).
    Two slim posts at x=-1.62 and x=1.72 split it into 3 panels; the wide
    centre panel frames SF-26 #44 without a mullion crossing the car.
  - Left splayed wall (dark matte plaster + ajar steel door + dim stair corridor):
      A=(-2.2,-2.75) -> B=(-4.9,-6.6).
  - Right splayed TV feature wall (fluted walnut + lit stone panel):
      C=(2.35,-2.75) -> D=(5.2,-7.0).
  - Dark stone floor, recessed tray ceiling with amber cove + recessed downlights.
"""
import math
import os

import bpy
from mathutils import Matrix, Vector


def build_arch(ctx):
    add_box = ctx['add_box']
    add_cyl = ctx['add_cyl']
    link = ctx['link']
    mats = ctx['mats']
    Z = ctx['Z']
    H = 3.15

    def empty(name, loc, rot_z=0.0):
        ob = link(bpy.data.objects.new(name, None))
        ob.location = loc
        ob.rotation_euler = (0.0, 0.0, rot_z)
        return ob

    def place(ob, root, loc, rot=(0.0, 0.0, 0.0)):
        ob.parent = root
        ob.matrix_parent_inverse = Matrix.Identity(4)
        ob.location = loc
        ob.rotation_euler = rot
        return ob

    def B(root, name, size, loc, mat, rot=(0.0, 0.0, 0.0), **kw):
        ob = add_box(name, size, (0.0, 0.0, 0.0), mat, rot=(0.0, 0.0, 0.0), **kw)
        return place(ob, root, loc, rot)

    def CYL(root, name, r, d, loc, mat, rot=(0.0, 0.0, 0.0), **kw):
        ob = add_cyl(name, r, d, (0.0, 0.0, 0.0), mat, rot=(0.0, 0.0, 0.0), **kw)
        return place(ob, root, loc, rot)

    plaster_d = mats['plaster_dark']
    ceil_dark = mats['ceil_dark']
    tray_pl = mats['tray_plaster']
    walnut = mats['walnut']
    bronze = mats['dark_bronze']
    steel = mats['steel']
    cove_emit = mats['cove_emit']
    down_emit = mats['downlight_emit']
    glass_clear = mats['glass_clear']
    stone_light = mats['stone_light']
    corridor = mats['corridor']
    corridor_step = mats['corridor_step']
    door_gunmetal = mats['door_gunmetal']
    sign_emit = mats['sign_emit']

    # ------------------------------------------------------------- floor slab
    add_box('lounge_floor', (11.3, 7.80, 0.03), (0.15, -6.655, Z(-0.013)), mats['stone'])
    # garage-side threshold strip
    add_box('lounge_threshold', (4.06, 0.05, 0.02), (-0.2, -2.77, Z(-0.008)), bronze)

    # --------------------------------------------------- glass partition wall
    gx0, gx1, gy = -2.2, 2.35, -2.75
    g_me = bpy.data.meshes.new('lounge_glass_partition')
    g_me.from_pydata(
        [(gx0, gy, Z(0.04)), (gx1, gy, Z(0.04)),
         (gx1, gy, Z(H - 0.04)), (gx0, gy, Z(H - 0.04))],
        [], [(0, 1, 2, 3)])
    g_me.update()
    g_ob = link(bpy.data.objects.new('lounge_glass_partition', g_me))
    g_ob.data.materials.append(glass_clear)
    g_ob.visible_shadow = False
    for nm, sx, sy, lx, lz in (
        ('sill', gx1 - gx0 + 0.08, 0.075, (gx0 + gx1) / 2.0, 0.022),
        ('head', gx1 - gx0 + 0.08, 0.075, (gx0 + gx1) / 2.0, H - 0.022),
    ):
        add_box(f'lounge_glass_{nm}', (sx, sy, 0.045), (lx, gy, Z(lz)), bronze, bevel=0.005)
    for i, px in enumerate((gx0, -1.62, 1.72, gx1)):
        add_box(f'lounge_glass_post_{i}', (0.042, 0.072, H), (px, gy, Z(H / 2.0)),
                bronze, bevel=0.005)

    # ------------------------------------------------------- left splayed wall
    A = Vector((-2.2, -2.75))
    Bw = Vector((-4.9, -6.6))
    u_l = (Bw - A).normalized()
    n_l = Vector((u_l.y * -1.0, u_l.x))  # into room
    if n_l.dot(Vector((0.0, -6.0)) - A) < 0:
        n_l = -n_l
    L_left = (Bw - A).length
    left_root = empty('left_wall_root', (A.x, A.y, Z(0.0)), math.atan2(u_l.y, u_l.x))
    S_DOOR, DW, DH = 0.72, 0.98, 2.32
    # wall segments (front face local y = 0, body behind at y -0.20..0)
    wall_top = H + 0.30
    B(left_root, 'lwall_seg_a', (S_DOOR - DW / 2.0, 0.20, wall_top),
      ((S_DOOR - DW / 2.0) / 2.0, -0.10, wall_top / 2.0), mats['pier_dark'])
    B(left_root, 'lwall_seg_b', (L_left - (S_DOOR + DW / 2.0), 0.20, wall_top),
      ((L_left + S_DOOR + DW / 2.0) / 2.0, -0.10, wall_top / 2.0), plaster_d)
    B(left_root, 'lwall_header', (DW, 0.20, wall_top - DH),
      (S_DOOR, -0.10, (wall_top + DH) / 2.0), plaster_d)
    # slim steel door frame
    B(left_root, 'ldoor_frame_top', (DW + 0.12, 0.075, 0.055),
      (S_DOOR, 0.015, DH + 0.0275), bronze, bevel=0.006)
    for s in (-1, 1):
        B(left_root, f'ldoor_frame_{"l" if s < 0 else "r"}', (0.055, 0.075, DH),
          (S_DOOR + s * (DW / 2.0 + 0.0275), 0.015, DH / 2.0), bronze, bevel=0.006)
    # wall switch plate beside door
    B(left_root, 'lwall_switch', (0.085, 0.014, 0.12), (S_DOOR + 0.85, 0.010, 1.14),
      bronze, bevel=0.004)

    # corridor + stairs behind the door opening (local -Y is behind wall)
    cw = 1.36
    for nm, sx, sy, sz, lx, ly, lz in (
        ('corr_wall_l', 0.08, 2.55, 2.60, S_DOOR - cw / 2.0 - 0.04, -1.475, 1.30),
        ('corr_wall_r', 0.08, 2.55, 2.60, S_DOOR + cw / 2.0 + 0.04, -1.475, 1.30),
        ('corr_back', cw + 0.16, 0.10, 2.60, S_DOOR, -2.68, 1.30),
        ('corr_ceiling', cw + 0.16, 2.55, 0.08, S_DOOR, -1.475, 2.56),
        ('corr_floor', cw + 0.16, 2.55, 0.06, S_DOOR, -1.475, -0.03),
    ):
        B(left_root, nm, (sx, sy, sz), (lx, ly, lz), corridor)
    for i in range(9):
        B(left_root, f'corr_step_{i}', (cw, 0.27, 0.17),
          (S_DOOR, -0.34 - 0.26 * i, 0.085 + 0.17 * i), corridor_step,
          bevel=0.010, bevel_seg=2)
    # slim handrail on the corridor left wall, catches the dim light
    B(left_root, 'corr_handrail', (0.030, 2.0, 0.030),
      (S_DOOR - cw / 2.0 + 0.04, -1.55, 1.28), bronze)
    # grey steel door leaf ajar into the corridor (hinged left, ~64 deg)
    # so the stair flight behind it stays visible from the lounge
    hinge = link(bpy.data.objects.new('ldoor_hinge', None))
    hinge.parent = left_root
    hinge.matrix_parent_inverse = Matrix.Identity(4)
    hinge.location = (S_DOOR - DW / 2.0 + 0.02, -0.055, 1.14)
    hinge.rotation_euler = (0.0, 0.0, math.radians(-64.0))
    B(hinge, 'ldoor_leaf', (0.88, 0.048, 2.26), (0.445, 0.0, 0.0), door_gunmetal, bevel=0.005)
    B(hinge, 'ldoor_kickplate', (0.86, 0.054, 0.17), (0.445, 0.0, -1.045), steel)
    B(hinge, 'ldoor_vision_trim', (0.13, 0.056, 1.36), (0.64, 0.0, 0.26), bronze, bevel=0.004)
    B(hinge, 'ldoor_vision_slit', (0.092, 0.060, 1.31), (0.64, 0.0, 0.26), mats['door_glass_dark'])
    B(hinge, 'ldoor_mid_rail', (0.88, 0.056, 0.035), (0.445, 0.0, -0.22), bronze, bevel=0.003)
    for s2 in (-1.0, 1.0):
        CYL(hinge, f'ldoor_handle_{"in" if s2 > 0 else "out"}', 0.013, 0.30,
            (0.80, s2 * 0.045, 0.02), steel, rot=(0.0, math.pi / 2.0, 0.0))
        CYL(hinge, f'ldoor_handle_post_{"in" if s2 > 0 else "out"}', 0.010, 0.07,
            (0.90, s2 * 0.022, 0.02), steel, rot=(math.pi / 2.0, 0.0, 0.0))
    # invisible-to-camera blocker over the doorway: keeps strong lounge light
    # from blowing out the stair corridor / ajar steel door
    sblk = add_box('corridor_light_blocker', (DW + 0.40, 0.012, DH + 0.34),
                   (0.0, 0.0, 0.0), mats['black_metal'])
    sblk.parent = left_root
    sblk.matrix_parent_inverse = Matrix.Identity(4)
    sblk.location = (S_DOOR, 0.085, DH / 2.0 + 0.02)
    sblk.visible_camera = False
    sblk.visible_shadow = True
    # dim corridor sconce fixture above the stairs (lit by LOUNGE_CORRIDOR_LIGHT)
    B(left_root, 'corr_sconce', (0.30, 0.035, 0.05), (S_DOOR, -1.05, 2.50), mats['corridor_step'])
    B(left_root, 'corr_sconce_emit', (0.24, 0.042, 0.016), (S_DOOR, -1.05, 2.468),
      mats['corridor_glow'])

    # signage "← GARAGE 44" on the dark plaster above the door (faces room)
    cu = bpy.data.curves.new('lounge_exit_sign_text', 'FONT')
    cu.body = '\u2190 GARAGE 44'
    cu.size = 0.155
    cu.align_x = 'CENTER'
    cu.align_y = 'CENTER'
    cu.extrude = 0.003
    fp = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
    if os.path.exists(fp):
        try:
            cu.font = bpy.data.fonts.load(fp)
        except Exception:
            pass
    sign_ob = link(bpy.data.objects.new('lounge_exit_sign_text', cu))
    sign_ob.data.materials.append(sign_emit)
    sign_ob.parent = left_root
    sign_ob.matrix_parent_inverse = Matrix.Identity(4)
    # text X -> -local X (reading left->right from the room), text Y -> +Z, text Z -> +Y(room)
    sign_ob.matrix_basis = Matrix((
        (-1.0, 0.0, 0.0, S_DOOR + 0.02),
        (0.0, 0.0, 1.0, 0.028),
        (0.0, 1.0, 0.0, 2.62),
        (0.0, 0.0, 0.0, 1.0),
    ))

    # ---------------------------------------------------- right splayed TV wall
    C = Vector((2.35, -2.75))
    Dw = Vector((5.2, -7.0))
    u_tv = (Dw - C).normalized()
    l_y = Vector((-u_tv.y, u_tv.x))  # local +Y points away from room
    L_tv = (Dw - C).length
    tv_root = empty('tv_wall_root', (C.x, C.y, Z(0.0)), math.atan2(u_tv.y, u_tv.x))
    B(tv_root, 'tvwall_backing', (L_tv, 0.20, wall_top),
      (L_tv / 2.0, 0.10, wall_top / 2.0), plaster_d)

    def fluted_local(name, a0, a1, z0, z1, root, rib_r=0.027, spacing=0.057,
                     base_thick=0.022):
        # base + vertical half-round slats protruding toward local -Y (room)
        B(root, f'{name}_base', (a1 - a0, base_thick, z1 - z0),
          ((a0 + a1) / 2.0, -base_thick / 2.0, (z0 + z1) / 2.0), walnut)
        n_ang = 8
        verts, faces = [], []
        u = a0 + rib_r
        while u <= a1 - rib_r + 1e-6:
            base_idx = len(verts)
            for k in range(n_ang + 1):
                a = -math.pi / 2.0 + math.pi * k / n_ang
                verts.append((u + rib_r * math.sin(a), -(base_thick + rib_r * math.cos(a)), z0))
                verts.append((u + rib_r * math.sin(a), -(base_thick + rib_r * math.cos(a)), z1))
            for k in range(n_ang):
                p0 = base_idx + k * 2
                p1 = base_idx + (k + 1) * 2
                faces.append((p0, p0 + 1, p1 + 1, p1))
            u += spacing
        me = bpy.data.meshes.new(name)
        me.from_pydata(verts, [], faces)
        me.update()
        ob = link(bpy.data.objects.new(name, me))
        ob.parent = root
        ob.matrix_parent_inverse = Matrix.Identity(4)
        ob.data.materials.append(walnut)
        ob.data.polygons.foreach_set('use_smooth', [True] * len(ob.data.polygons))
        return ob

    PANEL_X0, PANEL_X1 = 0.87, 3.73
    fluted_local('tvwall_fluted_left', 0.0, 0.85, 0.01, H - 0.01, tv_root)
    fluted_local('tvwall_fluted_right', 3.75, L_tv, 0.01, H - 0.01, tv_root)
    B(tv_root, 'tvwall_stone_panel', (PANEL_X1 - PANEL_X0, 0.06, H - 0.03),
      ((PANEL_X0 + PANEL_X1) / 2.0, -0.03, (H - 0.01) / 2.0), stone_light)
    for nm, sx in (('tvwall_trim_l', PANEL_X0 - 0.012), ('tvwall_trim_r', PANEL_X1 + 0.012)):
        B(tv_root, nm, (0.024, 0.085, H - 0.03), (sx, -0.042, (H - 0.01) / 2.0),
          bronze, bevel=0.004)

    # --------------------------------------- right continuation & front walls
    add_box('lounge_wall_right_fg', (0.20, 3.55, wall_top), (5.30, -8.72, Z(wall_top / 2.0)),
            plaster_d)
    add_box('lounge_wall_front', (11.3, 0.20, wall_top), (0.15, -10.55, Z(wall_top / 2.0)),
            plaster_d)
    add_box('lounge_wall_left_fg', (0.20, 3.95, wall_top), (-5.00, -8.52, Z(wall_top / 2.0)),
            plaster_d)
    ctx['fluted_strip']('lounge_fluted_right_fg', 'y', 5.20, -10.40, -7.02,
                        Z(0.01), Z(H - 0.01), -1.0, walnut)

    # --------------------------------------- recessed tray ceiling + cove LEDs
    OX0, OX1, OY0, OY1 = -2.2, 2.0, -7.6, -3.7
    soff_z = H + 0.05
    # dropped perimeter soffit
    for nm, sx, sy, lx, ly in (
        ('ceil_soffit_l', 3.0, 7.80, -3.70, -6.65),
        ('ceil_soffit_r', 3.5, 7.80, 3.75, -6.65),
        ('ceil_soffit_back', OX1 - OX0, 0.95, (OX0 + OX1) / 2.0, -3.225),
        ('ceil_soffit_front', OX1 - OX0, 2.95, (OX0 + OX1) / 2.0, -9.075),
    ):
        add_box(f'lounge_{nm}', (sx, sy, 0.10), (lx, ly, Z(soff_z)), ceil_dark)
    # tray vertical walls (recess rises to H+0.48)
    TRAY_TOP = H + 0.48
    tw_h = TRAY_TOP - (H + 0.10)
    tw_z = (H + 0.10) + tw_h / 2.0
    omx, omy = (OX0 + OX1) / 2.0, (OY0 + OY1) / 2.0
    for nm, sx, sy, lx, ly in (
        ('tray_wall_back', OX1 - OX0 + 0.12, 0.06, omx, OY1 + 0.03),
        ('tray_wall_front', OX1 - OX0 + 0.12, 0.06, omx, OY0 - 0.03),
        ('tray_wall_left', 0.06, OY1 - OY0 + 0.12, OX0 - 0.03, omy),
        ('tray_wall_right', 0.06, OY1 - OY0 + 0.12, OX1 + 0.03, omy),
    ):
        add_box(f'lounge_{nm}', (sx, sy, tw_h), (lx, ly, Z(tw_z)), tray_pl)
    add_box('lounge_tray_top', (OX1 - OX0 + 0.12, OY1 - OY0 + 0.12, 0.06),
            (omx, omy, Z(TRAY_TOP + 0.03)), tray_pl)
    # warm amber cove LED strips inside the tray perimeter
    cove_z = H + 0.175
    for nm, sx, sy, lx, ly in (
        ('cove_back', OX1 - OX0 - 0.06, 0.028, omx, OY1 - 0.04),
        ('cove_front', OX1 - OX0 - 0.06, 0.028, omx, OY0 + 0.04),
        ('cove_left', 0.028, OY1 - OY0 - 0.06, OX0 + 0.04, omy),
        ('cove_right', 0.028, OY1 - OY0 - 0.06, OX1 - 0.04, omy),
    ):
        add_box(f'lounge_{nm}', (sx, sy, 0.020), (lx, ly, Z(cove_z)), cove_emit)
    # recessed downlight trims + emissive discs in the soffit border
    downlights = [(-3.15, -4.45), (2.95, -4.60), (-3.55, -7.85), (3.05, -7.95),
                  (-1.05, -3.22), (1.00, -3.22), (-1.05, -8.90), (1.15, -8.85)]
    for i, (dx, dy) in enumerate(downlights):
        add_cyl(f'lounge_downlight_{i}', 0.052, 0.014, (dx, dy, Z(H - 0.004)),
                bronze, segs=28)
        add_cyl(f'lounge_downlight_glow_{i}', 0.040, 0.010, (dx, dy, Z(H - 0.010)),
                down_emit, segs=24)

    # --------------------------------- suspended box halo lamp in Garage 44
    gh_x, gh_y, gh_z = 0.05, 0.30, 3.30
    for nm, sx, sy, lx, ly in (
        ('gfix_back', 2.55, 0.055, gh_x, gh_y + 0.90),
        ('gfix_front', 2.55, 0.055, gh_x, gh_y - 0.90),
        ('gfix_left', 0.055, 1.80, gh_x - 1.25, gh_y),
        ('gfix_right', 0.055, 1.80, gh_x + 1.25, gh_y),
    ):
        add_box(f'garage_{nm}', (sx, sy, 0.06), (lx, ly, Z(gh_z)), mats['black_metal'])
        add_box(f'garage_{nm}_led', (max(sx - 0.012, 0.018), max(sy - 0.012, 0.018), 0.014),
                (lx, ly, Z(gh_z - 0.034)), mats['garage_light_emit'])
    for i, (dx, dy) in enumerate(((-1.2, -0.85), (1.2, -0.85), (-1.2, 0.85), (1.2, 0.85))):
        add_cyl(f'garage_gfix_rod_{i}', 0.006, 1.05, (gh_x + dx, gh_y + dy, Z(gh_z + 0.55)),
                mats['black_metal'], segs=10)
    # seats the canopy above garage ceiling edge
    add_box('garage_gfix_canopy', (3.0, 2.3, 0.05), (gh_x, gh_y, Z(gh_z + 1.10)),
            mats['black_metal'])

    # local -> world helpers for quads
    def left_world(s, off, z):
        p = A + u_l * s + n_l * off
        return [p.x, p.y, Z(z)]

    def tv_world(s, off, z):
        # off > 0 protrudes into the room (local -Y)
        p = C + u_tv * s - l_y * off
        return [p.x, p.y, Z(z)]

    exit_quad_w = [
        tuple(left_world(S_DOOR - DW / 2.0 + 0.03, 0.012, 0.02)),
        tuple(left_world(S_DOOR + DW / 2.0 - 0.03, 0.012, 0.02)),
        tuple(left_world(S_DOOR + DW / 2.0 - 0.03, 0.012, DH - 0.02)),
        tuple(left_world(S_DOOR - DW / 2.0 + 0.03, 0.012, DH - 0.02)),
    ]
    return {
        'left_root': left_root,
        'tv_root': tv_root,
        'origin_left': A, 'u_left': u_l, 'n_left': n_l, 'S_DOOR': S_DOOR, 'DW': DW, 'DH': DH,
        'origin_tv': C, 'u_tv': u_tv, 'local_y_tv': l_y, 'L_tv': L_tv,
        'left_world': left_world, 'tv_world': tv_world,
        'exit_quad_w': exit_quad_w,
        'downlights': downlights,
        'cove_bounds': (OX0, OX1, OY0, OY1),
        'tray_top': TRAY_TOP,
        'garage_fixture': (gh_x, gh_y, gh_z),
    }
