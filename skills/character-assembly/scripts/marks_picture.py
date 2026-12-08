# Landmark picture: finds the landmarks of a body (A-pose) or a bald head and renders them as coloured balls, front and side,
# so they can be checked by eye before anything is placed by them.
#   blender -b --factory-startup -P marks_picture.py -- <body|head> <model.glb> <out dir> [headless|full]
# Writes <out>/<kind>_marks.json, <kind>_marks_front.png, <kind>_marks_side.png; prints PROBLEM lines if the model is not usable.
import bpy, sys, os, json
import numpy as np
from mathutils import Matrix
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fitlib as F, bodymarks as BM

a = sys.argv[sys.argv.index('--') + 1:]; kind, src, out = a[0], a[1], a[2].replace('\\', '/').rstrip('/') + '/'; os.makedirs(out, exist_ok=True)
for o in list(bpy.data.objects): bpy.data.objects.remove(o, do_unlink=True)
ob = F.load_glb(src, kind); p = F.V(ob)
if kind == 'body':           # soles on the ground, centred: as assemble.py does it
    F.transform(ob, Matrix.Translation((-(p[:, 0].min() + p[:, 0].max()) / 2, -(p[:, 1].min() + p[:, 1].max()) / 2, -p[:, 2].min())))
    m, bad = BM.body_marks(ob, headless=(a[3:] or ['headless'])[0] == 'headless')
    pts = {k: v for k, v in m.items() if isinstance(v, list) and len(v) == 3}
    H = m['height']; size = H
else:
    m, bad = BM.face_marks(ob); H = m['hh']; size = H
    n = m['nose']; pts = {'nose': n, 'eyes': [n[0], n[1], m['eyes']], 'mouth': [n[0], n[1], m['mouth']], 'hairline': m['hairline'], 'neck': [n[0], m['neck_cy'], m['neck']]}
json.dump({'marks': m, 'problems': bad}, open(out + kind + '_marks.json', 'w'), indent=1)
for b in bad: print('PROBLEM', b)
cols = [(1, 0.1, 0.1, 1), (0.1, 0.5, 1, 1), (1, 0.9, 0.1, 1), (0.1, 1, 0.3, 1), (1, 0.2, 1, 1), (0.2, 1, 1, 1)]
for i, (k, v) in enumerate(pts.items()):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.012 * size if kind == 'body' else 0.025 * size, location=v); s = bpy.context.active_object; s.name = 'mk_' + k
    mat = bpy.data.materials.new(k); mat.diffuse_color = cols[i % len(cols)]; s.data.materials.append(mat); s.show_in_front = True
sc = bpy.context.scene; F.setup_look(sc, 'tex'); sc.display.shading.color_type = 'MATERIAL'
for mt in ob.data.materials:
    if mt: mt.diffuse_color = (0.75, 0.75, 0.78, 1)
sc.display.shading.show_xray = True; sc.display.shading.xray_alpha = 0.45          # the joints are inside the body: see through it
pz = F.V(ob)[:, 2]; c = (0, 0, float((pz.min() + pz.max()) / 2)); hgt = float(np.ptp(pz))
sc.render.film_transparent = False
for tag, yaw in (('front', 0), ('side', 90)):
    F.shot(sc, f'{out}{kind}_marks_{tag}.png', yaw, 0, hgt * 1.1, c, (700, 900) if kind == 'body' else (700, 700))
print('MARKS', kind, json.dumps({k: (round(v, 3) if isinstance(v, float) else [round(x, 3) for x in v] if isinstance(v, list) else v) for k, v in m.items()}))
