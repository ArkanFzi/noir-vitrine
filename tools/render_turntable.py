# Render turntable SF-26 jadi frame PNG ber-alpha untuk noir-vitrine.
# Dipanggil headless: blender --background --python render_turntable.py
# Hasil: <out>/frame_NN.png, N = VITRINE_YAW, kamera mengorbit sumbu vertikal
# mobil. Latar transparan + shadow catcher, jadi objek bisa ditimpa langsung ke
# wallpaper tanpa kotak hitam di sekelilingnya.
import math
import os
import sys

import bpy

SRC = os.environ.get('VITRINE_SRC',
  os.path.expanduser('~/.local/share/noir-vitrine/assets/sf26/scene.gltf'))
OUT = os.environ.get('VITRINE_OUT',
  os.path.expanduser('~/.local/share/noir-vitrine/frames'))
YAW = int(os.environ.get('VITRINE_YAW', '36'))
W = int(os.environ.get('VITRINE_W', '640'))
H = int(os.environ.get('VITRINE_H', '360'))
ELEV = math.radians(float(os.environ.get('VITRINE_ELEV', '12')))

os.makedirs(OUT, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=SRC)

meshes = [o for o in bpy.data.objects if o.type == 'MESH']
if not meshes:
    sys.exit(f'{SRC} tidak menghasilkan object MESH apa pun')

# glTF memakai Y-up; importer menaruh rotasi -90° pada root Empty. Tanpa
# update() semua matrix_world di bawah masih identity, jadi bbox dan parent
# dihitung di ruang lokal dan mobilnya berakhir berdiri di hidungnya.
bpy.context.view_layer.update()

# Bbox dunia semua mesh: pivot taruh di tengah xy, tanah di z terendah.
from mathutils import Vector

lo = [math.inf] * 3
hi = [-math.inf] * 3
for o in meshes:
    for corner in o.bound_box:
        p = o.matrix_world @ Vector(corner)
        for i in range(3):
            lo[i] = min(lo[i], p[i])
            hi[i] = max(hi[i], p[i])

center = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2])
size = (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2])
print(f'bbox {size[0]:.2f} x {size[1]:.2f} x {size[2]:.2f} m')

# Yang di-parent ke poros putar adalah root, bukan tiap mesh: mem-parent ulang
# mesh memutus rantai ke root Empty glTF dan kehilangan rotasi -90°-nya.
pivot = bpy.data.objects.new('turntable', None)
bpy.context.collection.objects.link(pivot)
pivot.location = center
bpy.context.view_layer.update()
roots = [o for o in bpy.data.objects if o.parent is None and o is not pivot]
for o in roots:
    o.parent = pivot
    o.matrix_parent_inverse = pivot.matrix_world.inverted()
bpy.context.view_layer.update()

bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, center[2]))
ground = bpy.context.view_layer.objects.active
ground.is_shadow_catcher = True

scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.samples = int(os.environ.get('VITRINE_SAMPLES', '64'))
scene.cycles.use_denoising = True
scene.render.film_transparent = True
scene.view_settings.view_transform = os.environ.get('VITRINE_VIEW', 'AgX')
scene.view_settings.look = 'AgX - Medium High Contrast'
scene.view_settings.exposure = float(os.environ.get('VITRINE_EXPOSURE', '0.5'))

gpu = os.environ.get('VITRINE_GPU', 'auto')
try:
    prefs = bpy.context.preferences.addons['cycles'].preferences
    wanted = 'OPTIX' if gpu == 'auto' else gpu
    found = False
    for kind in ([wanted, 'CUDA'] if gpu == 'auto' else [wanted]):
        try:
            prefs.compute_device_type = kind
            prefs.get_devices_for_type(kind)
            if any(d.type == kind for d in prefs.devices):
                found = True
                break
        except Exception:
            continue
    if found:
        for d in prefs.devices:
            d.use = (d.type == kind)
        scene.cycles.device = 'GPU'
        print(f'device GPU: {kind}')
    else:
        raise RuntimeError('tidak ada device GPU yang bisa dipakai')
except Exception as e:
    print(f'fallback CPU: {e}')
    scene.cycles.device = 'CPU'

# Kamera: orbit pada jarak yang memuat diagonal mobil + ruang napas 15%.
cam_data = bpy.data.cameras.new('cam')
cam_data.lens = 55
scene.camera = bpy.data.objects.new('cam', cam_data)
bpy.context.collection.objects.link(scene.camera)
target = bpy.data.objects.new('target', None)
bpy.context.collection.objects.link(target)
target.location = (center[0], center[1], center[2] + size[2] * 0.45)

fov = 2 * math.atan(cam_data.sensor_width / 2 / cam_data.lens)
# Radius horizontal objek: jarak terjauh dari poros, jadi sisi terpanjang mobil
# pun tetap muat saat berputar. 1.12 = ruang napas di tepi bingkai.
radius = 0.5 * math.hypot(size[0], size[1])
DIST = radius * 1.12 / math.tan(fov / 2)
print(f'radius {radius:.2f} m, jarak kamera {DIST:.2f} m')


def place_light(name, energy, size, color=(1, 1, 1)):
    data = bpy.data.lights.new(name, 'AREA')
    data.energy = energy
    data.size = size
    data.color = color
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    c = obj.constraints.new('TRACK_TO')
    c.target = target
    return obj


# Rig diikat ke kamera, bukan ke dunia. Dengan lampu yang diam di dunia, ekor
# bayangan ikut berpindah saat mobil berputar (x 248..419 dari tengah 320) dan
# komposisi di desktop jadi bergoyang; rig kamera-relative membuat bayangan
# selalu jatuh ke arah yang sama di layar, seperti studio turntable.
# Kunci: ukuran kecil supaya contact shadow di shadow catcher terbaca.
key = place_light('key', 1500, 2.5)
rim = place_light('rim', 1400, 2.0, (1.0, 0.08, 0.05))
fill = place_light('fill', 320, 8.0, (0.75, 0.82, 1.0))

Z_UP = Vector((0, 0, 1))
TARGET = Vector(target.location)


def cam_pos(yaw):
    return TARGET + Vector((
      DIST * math.cos(ELEV) * math.sin(yaw),
      DIST * math.cos(ELEV) * math.cos(yaw),
      DIST * math.sin(ELEV)))


def rig(yaw):
    eye = cam_pos(yaw)
    fwd = (TARGET - eye).normalized()
    right = fwd.cross(Z_UP).normalized()
    up = right.cross(fwd)
    key.location = eye + fwd * DIST * 0.60 - right * DIST * 0.10 \
        + up * DIST * 0.50
    rim.location = TARGET - fwd * DIST * 0.55 + up * DIST * 0.30
    fill.location = eye + fwd * DIST * 0.45 + right * DIST * 0.5 \
        + up * DIST * 0.08

world = bpy.data.worlds.new('world')
scene.world = world
world.use_nodes = True
world.node_tree.nodes['Background'].inputs[0].default_value = (0.01, 0.012, 0.02, 1)
world.node_tree.nodes['Background'].inputs[1].default_value = 0.35

scene.render.resolution_x = W
scene.render.resolution_y = H
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'RGBA'

only = os.environ.get('VITRINE_ONLY')
idxs = [int(x) for x in only.split(',')] if only else range(YAW)
for i in idxs:
    yaw = 2 * math.pi * i / YAW
    scene.camera.location = cam_pos(yaw)
    rig(yaw)
    bpy.context.view_layer.update()
    c = scene.camera.constraints.new('TRACK_TO')
    c.target = target
    c.track_axis = 'TRACK_NEGATIVE_Z'
    c.up_axis = 'UP_Y'
    scene.render.filepath = os.path.join(OUT, f'frame_{i:02d}')
    bpy.ops.render.render(write_still=True)
    for con in list(scene.camera.constraints):
        scene.camera.constraints.remove(con)
    print(f'frame {i + 1}/{YAW}')

print(f'selesai -> {OUT}')
