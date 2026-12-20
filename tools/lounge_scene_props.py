"""Furniture and feature-wall props for Room 2 (Opsi 5 reference layout, rev2)."""
import math

import bpy
from mathutils import Matrix, Vector


def build_props(ctx):
    add_box = ctx['add_box']
    add_cyl = ctx['add_cyl']
    add_tube = ctx['add_tube']
    link = ctx['link']
    mats = ctx['mats']
    Z = ctx['Z']
    arch = ctx['arch']
    tv_root = arch['tv_root']
    tv_world = arch['tv_world']
    u_tv = arch['u_tv']
    u_tv3 = Vector((u_tv.x, u_tv.y, 0.0))
    ly3 = Vector((-u_tv.y, u_tv.x, 0.0))

    def place(ob, root, loc, rot=(0.0, 0.0, 0.0), scale=None):
        ob.parent = root
        ob.matrix_parent_inverse = Matrix.Identity(4)
        ob.location = loc
        ob.rotation_euler = rot
        if scale is not None:
            ob.scale = scale
        return ob

    def B(root, name, size, loc, mat, rot=(0.0, 0.0, 0.0), scale=None, **kw):
        ob = add_box(name, size, (0.0, 0.0, 0.0), mat, rot=(0.0, 0.0, 0.0), **kw)
        return place(ob, root, loc, rot, scale)

    def CYL(root, name, r, d, loc, mat, rot=(0.0, 0.0, 0.0), scale=None, **kw):
        ob = add_cyl(name, r, d, (0.0, 0.0, 0.0), mat, rot=(0.0, 0.0, 0.0), **kw)
        return place(ob, root, loc, rot, scale)

    def empty(name, loc, rot_z=0.0):
        ob = link(bpy.data.objects.new(name, None))
        ob.location = loc
        ob.rotation_euler = (0.0, 0.0, rot_z)
        return ob

    def TUBE(root, name, pts, r, mat, segs=10):
        ob = add_tube(name, pts, r, mat, segs=segs)
        return place(ob, root, (0.0, 0.0, 0.0))

    def ring_tube(root, name, hx, hy, cr, z, rt, mat, seg=12, corner_seg=8):
        """Closed rounded-rectangle tube ring lying in a horizontal plane."""
        path = []
        corners = ((hx - cr, hy - cr, 0.0), (-(hx - cr), hy - cr, 90.0),
                   (-(hx - cr), -(hy - cr), 180.0), (hx - cr, -(hy - cr), 270.0))
        for (cx, cy, a0) in corners:
            for k in range(corner_seg + 1):
                a = math.radians(a0 + 90.0 * k / corner_seg)
                path.append((cx + cr * math.cos(a), cy + cr * math.sin(a)))
        n = len(path)
        verts, faces = [], []
        for i, (px, py) in enumerate(path):
            pxn, pyn = path[(i + 1) % n]
            pxp, pyp = path[(i - 1) % n]
            tx, ty = pxn - pxp, pyn - pyp
            ln = math.hypot(tx, ty) or 1.0
            tx, ty = tx / ln, ty / ln
            nx, ny = ty, -tx
            for k in range(seg):
                a = 2.0 * math.pi * k / seg
                verts.append((px + nx * rt * math.cos(a), py + ny * rt * math.cos(a),
                              z + rt * math.sin(a)))
        for i in range(n):
            j = (i + 1) % n
            for k in range(seg):
                kn = (k + 1) % seg
                faces.append((i * seg + k, j * seg + k, j * seg + kn, i * seg + kn))
        me = bpy.data.meshes.new(name)
        me.from_pydata(verts, [], faces)
        me.update()
        ob = link(bpy.data.objects.new(name, me))
        ob.parent = root
        ob.matrix_parent_inverse = Matrix.Identity(4)
        ob.data.materials.append(mat)
        ob.data.polygons.foreach_set('use_smooth', [True] * len(ob.data.polygons))
        return ob

    # ================================================== TV feature wall props
    S_TV, Z_TV, W_TV, H_TV = 2.30, 1.66, 2.30, 1.32
    # TV body floats 40 mm off the stone panel so the warm perimeter halo strips
    # sit in a real shadow gap behind the body and wash the wall evenly instead
    # of being buried in the panel or showing as bright hotspot squares.
    TV_Y = -0.040
    B(tv_root, 'tv_body', (W_TV - 0.06, 0.055, H_TV - 0.06), (S_TV, -0.078 + TV_Y, Z_TV),
      mats['black_metal'], bevel=0.010, bevel_seg=2)
    # super thin frameless black bezel (8 mm lip around the OLED face)
    B(tv_root, 'tv_bezel', (W_TV + 0.016, 0.020, H_TV + 0.016), (S_TV, -0.114 + TV_Y, Z_TV),
      mats['black_metal'], bevel=0.004, bevel_seg=2)
    B(tv_root, 'tv_screen', (W_TV, 0.006, H_TV), (S_TV, -0.126 + TV_Y, Z_TV), mats['oled'])
    # hidden warm halo strips tucked behind the TV body (facing the wall);
    # upper/center glow only, no bottom strip so it cannot wash the credenza top
    B(tv_root, 'tv_halo_top', (W_TV - 0.30, 0.012, 0.016),
      (S_TV, -0.042 + TV_Y, Z_TV + (H_TV / 2.0 - 0.07)), mats['tv_halo_emit'])
    for nm, sx in (('l', -1), ('r', 1)):
        B(tv_root, f'tv_halo_{nm}', (0.012, 0.016, H_TV - 0.50),
          (S_TV + sx * (W_TV / 2.0 - 0.09), -0.042 + TV_Y, Z_TV + 0.15),
          mats['tv_halo_emit'])

    # slim soundbar under the TV
    B(tv_root, 'soundbar', (1.62, 0.095, 0.058), (S_TV, -0.17, 0.74), mats['soundbar'],
      bevel=0.018, bevel_seg=3)
    B(tv_root, 'soundbar_grille', (1.46, 0.012, 0.034), (S_TV, -0.219, 0.74),
      mats['grille_cloth'], bevel=0.004)

    # floating matte-black media credenza
    CR_X, CR_W = 2.25, 3.30
    B(tv_root, 'credenza_body', (CR_W, 0.52, 0.40), (CR_X, -0.27, 0.39),
      mats['credenza_dark'], bevel=0.014, bevel_seg=2)
    B(tv_root, 'credenza_top', (CR_W + 0.04, 0.56, 0.032), (CR_X, -0.27, 0.606),
      mats['credenza_top'], bevel=0.008, bevel_seg=2)
    B(tv_root, 'credenza_plinth', (CR_W - 0.30, 0.42, 0.035), (CR_X, -0.25, 0.172),
      mats['black_metal'])
    B(tv_root, 'credenza_underglow', (CR_W - 0.36, 0.024, 0.012), (CR_X, -0.47, 0.158),
      mats['cove_emit'])
    for i, sx in enumerate((1.28, 2.78)):
        B(tv_root, f'credenza_seam_{i}', (0.006, 0.012, 0.36), (sx, -0.532, 0.39),
          mats['black_metal'])
    # wide dark-glass lyrics panel (centre front, ~47% of credenza width)
    LYR_X, LYR_HW = 2.05, 0.65
    B(tv_root, 'lyrics_frame', (LYR_HW * 2.0 + 0.08, 0.016, 0.35), (LYR_X, -0.538, 0.40),
      mats['dark_bronze'], bevel=0.005, bevel_seg=2)
    B(tv_root, 'lyrics_glass', (LYR_HW * 2.0, 0.012, 0.29), (LYR_X, -0.547, 0.40), mats['oled'])
    lyr_quad_w = [tv_world(LYR_X - LYR_HW, 0.553, 0.255), tv_world(LYR_X + LYR_HW, 0.553, 0.255),
                  tv_world(LYR_X + LYR_HW, 0.553, 0.545), tv_world(LYR_X - LYR_HW, 0.553, 0.545)]

    # ---- turntable (credenza left / small-s side)
    TT_X, TT_Y = 1.05, -0.29
    B(tv_root, 'tt_plinth', (0.42, 0.46, 0.068), (TT_X, TT_Y, 0.654), mats['walnut'],
      bevel=0.014, bevel_seg=3)
    B(tv_root, 'tt_top_plate', (0.39, 0.43, 0.010), (TT_X, TT_Y, 0.692), mats['black_metal'])
    CYL(tv_root, 'tt_platter', 0.165, 0.030, (TT_X, TT_Y, 0.708), mats['black_metal'], segs=48)
    VINYL_Z = 0.726
    CYL(tv_root, 'tt_vinyl', 0.152, 0.009, (TT_X, TT_Y, VINYL_Z - 0.0045),
        mats['vinyl_black'], segs=48)
    CYL(tv_root, 'tt_label', 0.052, 0.002, (TT_X, TT_Y, VINYL_Z + 0.0005),
        mats['vinyl_label'], segs=36)
    CYL(tv_root, 'tt_spindle', 0.006, 0.022, (TT_X, TT_Y, VINYL_Z + 0.010), mats['steel'],
        segs=12)
    CYL(tv_root, 'tt_pivot', 0.024, 0.038, (TT_X + 0.155, TT_Y + 0.155, 0.715),
        mats['black_metal'], segs=20)
    TUBE(tv_root, 'tt_tonearm',
         [Vector((TT_X + 0.155, TT_Y + 0.155, 0.745)),
          Vector((TT_X + 0.10, TT_Y + 0.10, 0.748)),
          Vector((TT_X + 0.02, TT_Y + 0.04, 0.739))], 0.005, mats['steel'], segs=8)
    B(tv_root, 'tt_cartridge', (0.030, 0.018, 0.012), (TT_X + 0.028, TT_Y + 0.040, 0.733),
      mats['bronze'], rot=(0.0, 0.0, math.radians(-42.0)))
    for i, (dx, dy) in enumerate(((-0.185, -0.205), (0.185, -0.205), (-0.185, 0.205))):
        CYL(tv_root, f'tt_foot_{i}', 0.018, 0.016, (TT_X + dx, TT_Y + dy, 0.612),
            mats['steel'], segs=14)
    vin_c = Vector(tv_world(TT_X, -TT_Y, VINYL_Z + 0.001))
    vin_quad_w = [tuple(vin_c - u_tv3 * 0.152 - ly3 * 0.152),
                  tuple(vin_c + u_tv3 * 0.152 - ly3 * 0.152),
                  tuple(vin_c + u_tv3 * 0.152 + ly3 * 0.152),
                  tuple(vin_c - u_tv3 * 0.152 + ly3 * 0.152)]

    # ---- tube amp (credenza right / large-s side)
    AMP_X, AMP_Y = 3.00, -0.29
    B(tv_root, 'amp_chassis', (0.34, 0.46, 0.10), (AMP_X, AMP_Y, 0.672),
      mats['credenza_dark'], bevel=0.012, bevel_seg=2)
    B(tv_root, 'amp_topplate', (0.32, 0.44, 0.012), (AMP_X, AMP_Y, 0.728), mats['steel'])
    B(tv_root, 'amp_face', (0.30, 0.012, 0.07), (AMP_X, AMP_Y - 0.232, 0.675),
      mats['amp_face'], bevel=0.004)
    for i, sx in enumerate((-0.09, 0.09)):
        B(tv_root, f'amp_transformer_{i}', (0.11, 0.11, 0.105),
          (AMP_X + sx, AMP_Y + 0.11, 0.787), mats['black_metal'], bevel=0.012,
          bevel_seg=2)
    for i, (sx, sy) in enumerate(((-0.055, -0.105), (0.055, -0.105),
                                  (-0.055, 0.095), (0.055, 0.095))):
        CYL(tv_root, f'amp_socket_{i}', 0.036, 0.014, (AMP_X + sx, AMP_Y + sy, 0.741),
            mats['black_metal'], segs=24)
        TUBE(tv_root, f'amp_tube_{i}',
             [Vector((AMP_X + sx, AMP_Y + sy, 0.748)),
              Vector((AMP_X + sx, AMP_Y + sy, 0.860))], 0.031, mats['tube_glass'], segs=14)
        CYL(tv_root, f'amp_filament_{i}', 0.010, 0.070,
            (AMP_X + sx, AMP_Y + sy, 0.800), mats['tube_filament'], segs=10)
        CYL(tv_root, f'amp_cap_{i}', 0.032, 0.012, (AMP_X + sx, AMP_Y + sy, 0.866),
            mats['black_metal'], segs=16)
    amp_quad_w = [tv_world(AMP_X - 0.19, 0.236, 0.63), tv_world(AMP_X + 0.19, 0.236, 0.63),
                  tv_world(AMP_X + 0.19, 0.236, 0.90), tv_world(AMP_X - 0.19, 0.236, 0.90)]
    torso = []
    for sx, sy in ((-0.055, -0.105), (0.055, -0.105), (-0.055, 0.095), (0.055, 0.095)):
        wp = tv_world(AMP_X + sx, -(AMP_Y + sy), 0.805)
        torso.append((wp[0], wp[1], wp[2], 0.034))

    # ---- floor-standing walnut tower speakers flanking the TV wall
    for nm, sp_x in (('l', 0.28), ('r', 4.05)):
        sp_root = empty(f'speaker_{nm}_root', (0.0, 0.0, 0.0))
        sp_root.parent = tv_root
        sp_root.matrix_parent_inverse = Matrix.Identity(4)
        sp_root.location = (sp_x, -0.30, 0.0)
        B(sp_root, f'speaker_{nm}_plinth', (0.36, 0.36, 0.045), (0.0, 0.0, 0.0225),
          mats['black_metal'], bevel=0.008, bevel_seg=2)
        B(sp_root, f'speaker_{nm}_cabinet', (0.34, 0.34, 1.46), (0.0, 0.0, 0.777),
          mats['walnut'], bevel=0.012, bevel_seg=2)
        B(sp_root, f'speaker_{nm}_baffle', (0.30, 0.016, 1.40), (0.0, -0.168, 0.777),
          mats['credenza_dark'])
        for k, (dz, rr) in enumerate(((0.46, 0.100), (0.82, 0.100),
                                      (1.10, 0.058), (1.33, 0.026))):
            CYL(sp_root, f'speaker_{nm}_driver_{k}', rr, 0.016,
                (0.0, -0.178, dz), mats['driver_cone'], rot=(math.pi / 2.0, 0.0, 0.0),
                segs=32 if rr > 0.05 else 18)

    tv_quad_w = [tv_world(S_TV - W_TV / 2.0, 0.170, Z_TV - H_TV / 2.0),
                 tv_world(S_TV + W_TV / 2.0, 0.170, Z_TV - H_TV / 2.0),
                 tv_world(S_TV + W_TV / 2.0, 0.170, Z_TV + H_TV / 2.0),
                 tv_world(S_TV - W_TV / 2.0, 0.170, Z_TV + H_TV / 2.0)]
    tv_center_w = tv_world(S_TV, 0.170, Z_TV)
    credenza_center_w = tv_world(LYR_X, 0.553, 0.40)
    amp_center_w = tv_world(AMP_X, 0.236, 0.76)
    speaker_centers = [tv_world(0.28, 0.30, 0.85), tv_world(4.05, 0.30, 0.85)]

    # ============================================================ lounge props
    leather = mats['leather']

    def build_sofa(name, cx, cy, yaw, width=2.4, n_seat=3, hs=1.0):
        """Plush espresso-leather sofa. hs < 1 lowers the back/arms profile."""
        root = empty(f'{name}_root', (cx, cy, Z(0.0)), yaw)

        def hz(z):
            return 0.19 + (z - 0.19) * hs

        B(root, f'{name}_base', (0.96, width - 0.08, 0.18), (0.0, 0.0, 0.19), leather,
          bevel=0.050, bevel_seg=4, subsurf=2)
        B(root, f'{name}_skirt', (0.90, width - 0.30, 0.07), (0.0, 0.0, 0.072), leather,
          bevel=0.030, bevel_seg=2)
        for i, (lx, ly) in enumerate(((0.35, width / 2.0 - 0.14), (0.35, -width / 2.0 + 0.14),
                                       (-0.35, width / 2.0 - 0.14), (-0.35, -width / 2.0 + 0.14))):
            CYL(root, f'{name}_leg_{i}', 0.026, 0.10, (lx, ly, 0.05), mats['dark_bronze'],
                segs=14)
        cw = (width - 0.56) / n_seat
        for i in range(n_seat):
            cyy = (i - (n_seat - 1) / 2.0) * cw
            # plump seat cushion with a rounded waterfall front
            B(root, f'{name}_seat_{i}', (0.74, cw - 0.02, 0.24), (0.075, cyy, 0.405),
              leather, bevel=0.085, bevel_seg=5, subsurf=2)
            B(root, f'{name}_seat_front_{i}', (0.14, cw - 0.05, 0.15),
              (0.43, cyy, 0.365), leather, bevel=0.065, bevel_seg=4, subsurf=2)
            # back cushion tilted back, scaled by hs
            bh = 0.46 * hs
            B(root, f'{name}_backcush_{i}', (0.26, cw - 0.03, bh),
              (-0.20, cyy, hz(0.75)), leather, rot=(0.0, -0.19, 0.0),
              bevel=0.080, bevel_seg=5, subsurf=2)
            B(root, f'{name}_lumbar_{i}', (0.13, cw - 0.10, 0.20 * hs),
              (-0.12, cyy, hz(0.55)), leather, rot=(0.0, -0.12, 0.0),
              bevel=0.060, bevel_seg=4, subsurf=2)
        B(root, f'{name}_back', (0.22, width - 0.04, 0.66 * hs), (-0.385, 0.0, hz(0.65)),
          leather, rot=(0.0, -0.10, 0.0), bevel=0.060, bevel_seg=4, subsurf=2)
        for s, tag in ((1, 'l'), (-1, 'r')):
            ay = s * (width / 2.0 - 0.125)
            B(root, f'{name}_arm_{tag}', (0.96, 0.25, 0.48 * hs), (0.0, ay, hz(0.43)),
              leather, bevel=0.090, bevel_seg=5, subsurf=2)
            # rolled arm top
            CYL(root, f'{name}_armroll_{tag}', 0.128, 0.90, (0.0, ay, hz(0.67)),
                leather, rot=(0.0, math.pi / 2.0, 0.0), scale=(0.56, 1.0, 1.0),
                bevel=0.020, bevel_seg=3)
        # loose accent cushions
        for s, tag in ((1, 'l'), (-1, 'r')):
            B(root, f'{name}_pillow_{tag}', (0.15, 0.42, 0.42 * hs),
              (-0.02, s * (width / 2.0 - 0.46), hz(0.60)), leather,
              rot=(s * 0.20, -0.20, s * 0.22), bevel=0.085, bevel_seg=5, subsurf=2)
        return root

    # two dark espresso leather sofas flanking the coffee table
    sofa_a = build_sofa('sofa_a', -1.20, -7.00, math.atan2(0.60, 0.80), width=2.40, n_seat=3)
    # right sofa pushed to the foreground (right-bottom) with a lower profile so
    # the credenza, lyrics glass and tube amp stay fully visible above it
    SOFA_B_X, SOFA_B_Y = 3.15, -7.80
    SOFA_B_YAW = math.atan2(0.45, -2.72)
    sofa_b = build_sofa('sofa_b', SOFA_B_X, SOFA_B_Y, SOFA_B_YAW, width=2.05, n_seat=2, hs=0.84)
    ctx['sofa_a'] = sofa_a
    ctx['sofa_b'] = sofa_b

    # rug under the seating group (dark textured)
    rug_cx, rug_cy, rug_yaw = 0.25, -7.05, math.radians(-34.0)
    root = empty('rug_root', (rug_cx, rug_cy, Z(0.0)), rug_yaw)
    B(root, 'rug_plain', (5.20, 4.00, 0.016), (0.0, 0.0, 0.010), mats['rug'],
      bevel=0.02, bevel_seg=2)

    # ---- rounded brushed-steel coffee table with open lower shelf
    CT_X, CT_Y, CT_YAW = 0.55, -6.85, math.atan2(-0.519, 0.855)
    ct_root = empty('coffee_table_root', (CT_X, CT_Y, Z(0.0)), CT_YAW)
    steel = mats['steel']
    # thick rounded rails (top frame + lower shelf frame) and round corner legs
    ring_tube(ct_root, 'ct_frame_top', 0.89, 0.48, 0.19, 0.345, 0.050, steel)
    ring_tube(ct_root, 'ct_frame_bottom', 0.86, 0.45, 0.17, 0.145, 0.030, steel)
    for i, (lx, ly) in enumerate(((0.70, 0.29), (0.70, -0.29),
                                   (-0.70, 0.29), (-0.70, -0.29))):
        CYL(ct_root, f'ct_leg_{i}', 0.038, 0.345, (lx, ly, 0.1725), steel, segs=24)
        CYL(ct_root, f'ct_foot_{i}', 0.048, 0.018, (lx, ly, 0.009), mats['dark_bronze'],
            segs=24)
    # dark lower shelf (open) + thin support cross rails
    B(ct_root, 'ct_shelf', (1.56, 0.78, 0.018), (0.0, 0.0, 0.148), mats['credenza_dark'],
      bevel=0.008, bevel_seg=2, scale=None)
    for s, tag in ((1, 'a'), (-1, 'b')):
        B(ct_root, f'ct_cross_{tag}', (0.05, 0.80, 0.035), (s * 0.45, 0.0, 0.125),
          steel, bevel=0.012, bevel_seg=2)
    # inset smoked glass top (flush inside the rounded frame)
    B(ct_root, 'ct_glass', (1.74, 0.92, 0.014), (0.0, 0.0, 0.384), mats['smoked_glass'],
      bevel=0.004, bevel_seg=2)
    CT_Z = 0.392
    ct_pts = []
    for lx, ly in ((-0.80, -0.42), (0.80, -0.42), (0.80, 0.42), (-0.80, 0.42)):
        rx = lx * math.cos(CT_YAW) - ly * math.sin(CT_YAW)
        ry = lx * math.sin(CT_YAW) + ly * math.cos(CT_YAW)
        ct_pts.append((CT_X + rx, CT_Y + ry, Z(CT_Z)))

    # ---- dark square wood side table + audiophile headphones on curved stand
    ST_X, ST_Y = -0.75, -4.85
    st_root = empty('side_table_root', (ST_X, ST_Y, Z(0.0)))
    ST_H = 0.52
    wood = mats['credenza_top']
    B(st_root, 'st_top', (0.46, 0.46, 0.045), (0.0, 0.0, ST_H - 0.0225), wood,
      bevel=0.008, bevel_seg=2)
    B(st_root, 'st_top_inlay', (0.40, 0.40, 0.006), (0.0, 0.0, ST_H + 0.002), mats['walnut_flat'] if 'walnut_flat' in mats else mats['walnut'],
      bevel=0.003)
    B(st_root, 'st_apron', (0.38, 0.38, 0.075), (0.0, 0.0, ST_H - 0.082), mats['walnut'],
      bevel=0.006)
    for i, (lx, ly) in enumerate(((0.19, 0.19), (0.19, -0.19),
                                   (-0.19, 0.19), (-0.19, -0.19))):
        B(st_root, f'st_leg_{i}', (0.035, 0.035, ST_H - 0.045),
          (lx, ly, (ST_H - 0.045) / 2.0), mats['walnut'],
          bevel=0.006, bevel_seg=2)
    # lower open shelf
    B(st_root, 'st_shelf', (0.40, 0.40, 0.022), (0.0, 0.0, 0.15), mats['walnut'],
      bevel=0.005)
    # curved wooden headphone stand
    zt = ST_H + 0.005
    B(st_root, 'hp_stand_base', (0.16, 0.11, 0.022), (0.0, 0.0, zt + 0.011), mats['walnut'],
      bevel=0.008, bevel_seg=2)
    B(st_root, 'hp_stand_post', (0.028, 0.036, 0.25), (0.0, 0.0, zt + 0.147), mats['walnut'],
      bevel=0.008, bevel_seg=2)
    stand_arc = []
    for k in range(13):
        a = math.radians(-12.0 + 204.0 * k / 12.0)
        stand_arc.append(Vector((0.076 * math.cos(a), 0.0,
                                 zt + 0.305 + 0.076 * math.sin(a))))
    TUBE(st_root, 'hp_stand_arc', stand_arc, 0.013, mats['walnut'], segs=12)
    # headphones: thin padded leather headband arc
    hp_z = zt + 0.310
    band_pts = []
    for k in range(17):
        a = math.radians(-14.0 + 208.0 * k / 16.0)
        band_pts.append(Vector((0.116 * math.cos(a), 0.0,
                                hp_z + 0.116 * math.sin(a))))
    TUBE(st_root, 'hp_band', band_pts, 0.0095, leather, segs=10)
    TUBE(st_root, 'hp_band_pad', [p * 0.985 + Vector((0.0, 0.0, 0.002)) for p in band_pts[4:13]],
         0.0085, mats['hp_foam'], segs=8)
    for s, tag in ((1, 'r'), (-1, 'l')):
        cx = s * 0.118
        cz = hp_z - 0.006
        # steel yoke + pivot
        TUBE(st_root, f'hp_yoke_{tag}',
             [Vector((s * 0.112, 0.0, cz)), Vector((s * 0.146, 0.0, cz + 0.050)),
              Vector((s * 0.146, 0.0, cz - 0.036)),
              Vector((s * 0.130, 0.0, cz - 0.056))], 0.0055, mats['steel'], segs=8)
        CYL(st_root, f'hp_pivot_{tag}', 0.011, 0.026, (s * 0.140, 0.0, cz + 0.018),
            mats['bronze'], rot=(0.0, math.pi / 2.0, 0.0), segs=16)
        # outer shell (oval, leather-wrapped), grille cap and bronze trim ring
        CYL(st_root, f'hp_shell_{tag}', 0.043, 0.034, (cx + s * 0.020, 0.0, cz - 0.040),
            leather, rot=(0.0, math.pi / 2.0, 0.0), scale=(1.34, 1.0, 1.0),
            bevel=0.006, bevel_seg=2, segs=32)
        CYL(st_root, f'hp_cap_{tag}', 0.034, 0.006, (cx + s * 0.038, 0.0, cz - 0.040),
            mats['black_metal'], rot=(0.0, math.pi / 2.0, 0.0), scale=(1.34, 1.0, 1.0),
            segs=32)
        CYL(st_root, f'hp_ring_{tag}', 0.0415, 0.009, (cx + s * 0.036, 0.0, cz - 0.040),
            mats['bronze'], rot=(0.0, math.pi / 2.0, 0.0), scale=(1.34, 1.0, 1.0),
            segs=32)
        # plush oval foam earpad (faces inward)
        CYL(st_root, f'hp_pad_{tag}', 0.038, 0.030, (cx - s * 0.002, 0.0, cz - 0.040),
            mats['hp_foam'], rot=(0.0, math.pi / 2.0, 0.0), scale=(1.34, 1.0, 1.0),
            bevel=0.008, bevel_seg=3, segs=32)
        CYL(st_root, f'hp_pad_rim_{tag}', 0.028, 0.010, (cx - s * 0.004, 0.0, cz - 0.040),
            mats['black_metal'], rot=(0.0, math.pi / 2.0, 0.0), scale=(1.34, 1.0, 1.0),
            segs=28)
    hp_w = [ST_X, ST_Y, Z(hp_z + 0.02)]

    return {
        'tv_quad_w': tv_quad_w, 'tv_center_w': tv_center_w,
        'lyr_quad_w': lyr_quad_w, 'credenza_center_w': credenza_center_w,
        'ct_quad_w': ct_pts, 'ct_center_w': [CT_X, CT_Y, Z(CT_Z)],
        'vin_quad_w': vin_quad_w, 'vin_center_w': [vin_c.x, vin_c.y, vin_c.z],
        'amp_quad_w': amp_quad_w, 'amp_center_w': amp_center_w,
        'tubes_world': torso,
        'speaker_centers': speaker_centers,
        'hp_world': hp_w,
        'st_world': [ST_X, ST_Y, Z(ST_H)],
        'sofa_a_world': [-1.20, -7.00, Z(0.45)],
        'sofa_b_world': [SOFA_B_X, SOFA_B_Y, Z(0.45)],
        'tv_screen_size': (W_TV, H_TV),
    }
