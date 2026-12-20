# Diagnostik scene.gltf SF-26 untuk noir-vitrine: laporan objek/material/tekstur
# plus satu render murah. Dipanggil headless:
#   blender --background --python tools/probe_scene.py
# Tujuannya memutuskan apakah material glTF bisa dipakai apa adanya atau harus
# dibangun ulang di Blender sebelum hero shot punya arti.
import math
import os
import sys

import bpy
from mathutils import Vector

SRC = os.environ.get('VITRINE_SRC',
  os.path.expanduser('~/.local/share/noir-vitrine/assets/sf26/scene.gltf'))
OUT = os.environ.get('VITRINE_OUT',
  os.path.expanduser('~/.local/share/noir-vitrine/frames-check/probe.png'))
W = int(os.environ.get('VITRINE_W', '960'))
H = int(os.environ.get('VITRINE_H', '540'))

os.makedirs(os.path.dirname(OUT), exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=SRC)
bpy.context.view_layer.update()

meshes = [o for o in bpy.data.objects if o.type == 'MESH']
verts = sum(len(o.data.vertices) for o in meshes)
print(f'OBJEK {len(meshes)} mesh, {verts} verteks, {len(bpy.data.materials)} material')

# glTF dari marketplace biasanya menaruh livery di satu-dua atlas dan sisanya
# warna solid. Yang perlu diketahui: berapa material yang benar-benar punya
# tekstur cukup besar untuk dibaca pada 1920x1080.
KECIL = 0
for m in sorted(bpy.data.materials, key=lambda x: x.name):
    imgs = []
    for n in m.node_tree.nodes if m.node_tree else []:
        if n.type == 'TEX_IMAGE' and n.image:
            px = n.image.size[0] * n.image.size[1]
            imgs.append(f'{n.image.name} {n.image.size[0]}x{n.image.size[1]}')
            if px < 262144:
                KECIL += 1
    print(f'  MAT {m.name:38s} {" | ".join(imgs) if imgs else "(tanpa tekstur)"}')
print(f'TEKSTUR KECIL (<512x512): {KECIL}')

lo = [math.inf] * 3
hi = [-math.inf] * 3
for o in meshes:
    for corner in o.bound_box:
        p = o.matrix_world @ Vector(corner)
        for i in range(3):
            lo[i] = min(lo[i], p[i])
            hi[i] = max(hi[i], p[i])
size = [hi[i] - lo[i] for i in range(3)]
tengah = [(lo[i] + hi[i]) / 2 for i in range(3)]
print(f'BBOX {size[0]:.2f} x {size[1]:.2f} x {size[2]:.2f} m, '
      f'pusat ({tengah[0]:.2f}, {tengah[1]:.2f}, {tengah[2]:.2f}), '
      f'tanah z={lo[2]:.3f}')

sc = bpy.context.scene
sc.render.engine = 'CYCLES'
sc.cycles.samples = 24
sc.cycles.use_denoising = True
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
            print(f'GPU {dtype}: {", ".join(d.name for d in gpu)}')
            break
    else:
        print('GPU tidak tersedia, fallback CPU')
except Exception as e:
    print(f'setup GPU gagal: {e}')

sc.render.resolution_x = W
sc.render.resolution_y = H
sc.render.film_transparent = False

w = bpy.data.worlds.get('World') or bpy.data.worlds.new('World')
sc.world = w
w.use_nodes = True
w.node_tree.nodes['Background'].inputs[0].default_value = (0.015, 0.015, 0.018, 1)
w.node_tree.nodes['Background'].inputs[1].default_value = 1.0

# Tanah abu-abu supaya kontak bayangan terlihat; tanpa ini probe cuma mobil
# mengambang di hitam.
bpy.ops.mesh.primitive_plane_add(size=60, location=(tengah[0], tengah[1], lo[2]))

for nama, lokasi, daya, ukuran in (
    ('KEY', (tengah[0] + 3.5, tengah[1] - 3.5, 4.5), 900, 4.0),
    ('RIM', (tengah[0] - 4.0, tengah[1] + 3.0, 2.5), 600, 2.0),
    ('FILL', (tengah[0] + 1.0, tengah[1] + 5.0, 1.2), 150, 6.0),
):
    d = bpy.data.lights.new(nama, 'AREA')
    d.energy = daya
    d.size = ukuran
    o = bpy.data.objects.new(nama, d)
    sc.collection.objects.link(o)
    o.location = lokasi
    o.rotation_euler = (math.atan2(lokasi[2] - lo[2],
                                   math.hypot(lokasi[0] - tengah[0],
                                              lokasi[1] - tengah[1])) + math.pi / 2,
                        0, math.atan2(tengah[1] - lokasi[1], tengah[0] - lokasi[0]))

jarak = max(size) * 1.35
cam_d = bpy.data.cameras.new('Cam')
cam_d.lens = 40
cam = bpy.data.objects.new('Cam', cam_d)
sc.collection.objects.link(cam)
cam.location = (tengah[0] + jarak * 0.72, tengah[1] - jarak * 0.72, lo[2] + 0.55)
tgt = bpy.data.objects.new('Tgt', None)
sc.collection.objects.link(tgt)
tgt.location = (tengah[0], tengah[1], lo[2] + size[2] * 0.42)
con = cam.constraints.new('TRACK_TO')
con.target = tgt
sc.camera = cam

sc.render.filepath = OUT
bpy.ops.render.render(write_still=True)
print(f'TULIS {OUT}')
