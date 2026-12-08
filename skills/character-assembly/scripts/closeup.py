# Close-up of one place of an assembled model from several sides, one strip picture.
#   blender -b <file.blend> -P closeup.py -- <out.jpg> <x,y,z centre in metres> <size in metres> [yaws=0,90,180,270] [el=0] [look=tex|lit] [res=700] [show=name1,name2]
# look=lit: three lights that turn with the camera (as review.py); look=tex: flat check look.
import bpy, sys, os, math
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fitlib as F
argv = sys.argv[sys.argv.index('--') + 1:]; out = argv[0]; c = tuple(float(v) for v in argv[1].split(',')); size = float(argv[2])
o = dict(a.split('=', 1) for a in argv[3:] if '=' in a); yaws = [int(v) for v in o.get('yaws', '0,90,180,270').split(',')]; el = float(o.get('el', 0)); res = int(o.get('res', 700))
sc = bpy.context.scene; rig = None
if o.get('show'):                       # show=name1,name2 - render only these objects
    for ob_ in bpy.data.objects:
        if ob_.type == 'MESH' and ob_.name not in o['show'].split(','): ob_.hide_render = True
if o.get('look', 'lit') == 'lit':
    for eng in ('BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT'):
        try: sc.render.engine = eng; break
        except TypeError: continue
    sc.view_settings.view_transform = 'Standard'
    w = bpy.data.worlds.new('closeup'); w.use_nodes = True; bg = w.node_tree.nodes['Background']; bg.inputs[0].default_value = (0.33, 0.35, 0.40, 1); bg.inputs[1].default_value = 0.35; sc.world = w
    rig = bpy.data.objects.new('closeup_lights', None); sc.collection.objects.link(rig); rig.location = c
    for nm, az, e_, energy, sz, col in (('key', -35, 40, 330, 2.5, (1.0, 0.97, 0.92)), ('fill', 60, 15, 90, 4.0, (0.85, 0.9, 1.0)), ('rim', 160, 35, 200, 2.0, (1, 1, 1))):
        ld = bpy.data.lights.new(nm, 'AREA'); ld.energy = energy; ld.size = sz; ld.color = col; lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.parent = rig
        a, e = math.radians(az), math.radians(e_); lo.location = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e))) * 4.0
        lo.rotation_euler = (-lo.location).to_track_quat('-Z', 'Y').to_euler()
else: F.setup_look(sc, 'tex')
tmp = [out + f'.{y:03d}.png' for y in yaws]
for y, p in zip(yaws, tmp):
    if rig: rig.rotation_euler = (0, 0, math.radians(y))
    F.shot(sc, p, y, el, size, c, (res, res))
imgs = [bpy.data.images.load(p) for p in tmp]
import numpy as np
strip = np.zeros((res, res * len(imgs), 4), np.float32)
for i, im in enumerate(imgs):
    px = np.empty(res * res * 4, np.float32); im.pixels.foreach_get(px); strip[:, i * res:(i + 1) * res] = px.reshape(res, res, 4)
o_ = bpy.data.images.new('strip', res * len(imgs), res); o_.pixels.foreach_set(strip.ravel()); o_.filepath_raw = out; o_.file_format = 'JPEG'
sc.render.image_settings.quality = 92; o_.save()
for p in tmp: os.remove(p)
print('CLOSEUP', out)
