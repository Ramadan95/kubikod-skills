# Review pictures of a model - what the acceptance by numbers cannot see.
#   blender -b <any.blend> -P review.py -- <out dir> [frame=N] [only=head,full,up]
# Makes, for 8 directions (and close-ups of the head and the upper body):
#   lit_*   - "as in the game": lights and the materials as they are (colour AND normal maps). Judge beauty by these.
#             The old check renders (flat, no light) never showed the normal maps the light parts carry.
#   clay_*  - no textures, one grey, with every pair of FACES of different parts that cut through each other painted red.
#             Judge geometry by these. Faces, not vertices: light meshes cross between their vertices.
# and review.json: triangles per part and the number of crossing face pairs for every pair of parts.
# The file is not changed (nothing is saved).
import bpy, sys, os, json, math
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fitlib as F

argv = sys.argv[sys.argv.index('--') + 1:]; OUT = argv[0].replace('\\', '/').rstrip('/') + '/'; os.makedirs(OUT, exist_ok=True)
opts = dict(a.split('=', 1) for a in argv[1:] if '=' in a); only = opts.get('only', 'full,up,head').split(',')
sc = bpy.context.scene
if 'frame' in opts: sc.frame_set(int(opts['frame']))
obs = [o for o in bpy.data.objects if o.type == 'MESH' and not o.hide_render and len(o.data.polygons)]
dg = bpy.context.evaluated_depsgraph_get()


def ev(o):
    e = o.evaluated_get(dg); me = e.to_mesh(); me.calc_loop_triangles()
    a = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', a); m = np.array(o.matrix_world); co = a.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
    tv = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get('vertices', tv); tp = np.empty(len(me.loop_triangles), np.int32); me.loop_triangles.foreach_get('polygon_index', tp)
    e.to_mesh_clear(); return co.astype(np.float64), tv.reshape(-1, 3), tp


G = {o.name: ev(o) for o in obs}
allco = np.concatenate([g[0] for g in G.values()]); z0, z1 = float(allco[:, 2].min()), float(allco[:, 2].max()); H = z1 - z0
cx = 0.0; cy = float(np.median(allco[:, 1]))
# the head: the top eighth of the figure
top = allco[allco[:, 2] > z1 - 0.2 * H]; hc = (0.0, float(np.median(top[:, 1])), z1 - 0.14 * H)

# ------------------------------------------------------------------ faces that cut through each other
BV = {n: BVHTree.FromPolygons(g[0].tolist(), g[1].tolist()) for n, g in G.items()}
names = list(G); pairs = {}; hit = {n: np.zeros(len(G[n][0]), bool) for n in names}
for i, a in enumerate(names):
    for b in names[i + 1:]:
        ov = BV[a].overlap(BV[b])
        if not ov: continue
        ia = np.unique([p[0] for p in ov]); ib = np.unique([p[1] for p in ov]); pairs[f'{a} x {b}'] = [int(len(ia)), int(len(ib))]
        hit[a][G[a][1][ia].ravel()] = True; hit[b][G[b][1][ib].ravel()] = True
rep = {'height': H, 'triangles': {n: int(len(G[n][1])) for n in names}, 'total_triangles': int(sum(len(g[1]) for g in G.values())),
       'crossing_faces': dict(sorted(pairs.items(), key=lambda t: -sum(t[1])))}
json.dump(rep, open(OUT + 'review.json', 'w'), indent=1)
print('REVIEW total triangles', rep['total_triangles'])
for k, v in list(rep['crossing_faces'].items())[:14]: print(f'REVIEW crossing {k}: {v[0]} + {v[1]} faces')

VIEWS = {'full': (H * 1.1, (cx, cy, z0 + H * 0.5), (720, 1000), range(0, 360, 45)),
         'up': (H * 0.5, (cx, cy, z0 + H * 0.78), (900, 900), range(0, 360, 45)),
         'head': (H * 0.3, hc, (900, 900), range(0, 360, 45))}


def cam_shot(path, yaw, scale, centre, res):
    F.shot(sc, path, yaw, 0, scale, centre, res)


# ------------------------------------------------------------------ lit: as in the game
# Light strength was set by eye on pale skin next to white trim: at 900 W key the skin, the blond hair and the trim all burnt out to one white
# and the reviewer (rightly) reported 'the face has no border with the hair'. Check the exposure on the head sheet before judging colours.
keep_engine = sc.render.engine
for eng in ('BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT'):
    try: sc.render.engine = eng; break
    except TypeError: continue
sc.view_settings.view_transform = 'Standard'
try: sc.view_settings.look = 'None'
except TypeError: pass
w = bpy.data.worlds.new('review'); w.use_nodes = True; bg = w.node_tree.nodes['Background']; bg.inputs[0].default_value = (0.33, 0.35, 0.40, 1); bg.inputs[1].default_value = 0.35; sc.world = w
sc.render.film_transparent = False
rig = bpy.data.objects.new('review_lights', None); sc.collection.objects.link(rig); lights = []
for nm, az, el, energy, size, colr in (('key', -35, 40, 330, 2.5, (1.0, 0.97, 0.92)), ('fill', 60, 15, 90, 4.0, (0.85, 0.9, 1.0)), ('rim', 160, 35, 200, 2.0, (1.0, 1.0, 1.0))):
    ld = bpy.data.lights.new(nm, 'AREA'); ld.energy = energy * (H / 1.8) ** 2; ld.size = size * H / 1.8; ld.color = colr
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.parent = rig
    a, e = math.radians(az), math.radians(el); c = Vector((cx, cy, z0 + H * 0.6)); lo.location = c + Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e))) * H * 2.2
    lo.rotation_euler = (c - lo.location).to_track_quat('-Z', 'Y').to_euler(); lights.append(lo)
for reg in only:
    scale, centre, res, yaws = VIEWS[reg]
    for yaw in yaws:
        rig.rotation_euler = (0, 0, math.radians(yaw))          # the light turns with the camera: every side is lit the same way
        cam_shot(f'{OUT}lit_{reg}_{yaw:03d}.png', yaw, scale, centre, res)

# ------------------------------------------------------------------ clay with the crossing faces in red
sc.render.engine = 'BLENDER_WORKBENCH'; sh = sc.display.shading; sh.light = 'STUDIO'; sh.color_type = 'VERTEX'; sh.show_cavity = True; sh.show_shadows = False; sh.show_specular_highlight = False
sc.world.color = (0.16, 0.17, 0.2)
for o in obs:
    me = o.data; ca = me.color_attributes.get('review') or me.color_attributes.new('review', 'FLOAT_COLOR', 'POINT')
    col = np.tile(np.array((0.72, 0.72, 0.75, 1.0), np.float32), (len(me.vertices), 1))
    hv = hit[o.name]
    if len(hv) == len(me.vertices): col[hv] = (1.0, 0.05, 0.05, 1.0)
    ca.data.foreach_set('color', col.ravel()); me.color_attributes.active_color = ca
for reg in only:
    scale, centre, res, yaws = VIEWS[reg]
    for yaw in yaws: cam_shot(f'{OUT}clay_{reg}_{yaw:03d}.png', yaw, scale, centre, res)
print('REVIEW rendered', OUT)
