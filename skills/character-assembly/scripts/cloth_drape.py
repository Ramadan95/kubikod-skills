# EXPERIMENT (24.11.2026, not yet a proven step): a hood is put on the character by Blender's CLOTH SIMULATION with collisions instead of
# being pushed around vertex by vertex. Cloth collides by faces and with a thickness, so wedges between vertices cannot appear, and the
# folds are made by physics.
#   blender -b <name>_assembled.blend -P cloth_drape.py -- <assembly dir> hood=<dense hood.glb> [width=2.4] [up=0.2] [tris=40000] [frames=90]
# The assembly must NOT contain the hood (assemble it without: `assemble.py -- character.json head hair ...`), and the hair must be
# in its natural volume. Steps: dense hood -> one layer of cloth -> its crown (dark, rigid) is pinned -> colliders: head, the hair behind
# the face (it grows from 0.8 to full size during the first frames, so the hood starts without anything through it), body, pauldrons ->
# simulate -> freeze the shape. Writes <dir>/<name>_cloth.blend and check renders cloth_*.png.
import bpy, bmesh, sys, os, json, math, time
import numpy as np
from mathutils import Vector, Matrix
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fitlib as F
from fitlib import V

argv = sys.argv[sys.argv.index('--') + 1:]; OUT = argv[0].replace('\\', '/').rstrip('/') + '/'
opts = dict(a.split('=', 1) for a in argv[1:] if '=' in a)
MK = json.load(open(OUT + 'marks.json')); E = MK['head']; M = MK['body']; HF = MK['height']; hh = E['hh']; NB = np.array(M['neck_base'])
sc = bpy.context.scene; T0 = time.time()
meshes = [o for o in bpy.data.objects if o.type == 'MESH' and o.get('role')]; by = {o.name: o for o in meshes}
head, hair, body = by['head'], by['hair'], by['body']
hy = float((E['HL'][1] + E['sk_back']) / 2); C = Vector((0.0, hy, float(E['EYE'][2] + 0.1 * hh)))          # middle of the skull


def snap(tag):
    """a picture of the step: head and shoulders from the front, the side and the back (steps_sheet.py puts the steps side by side)"""
    F.setup_look(sc, 'tex')
    for yaw in (0, 90, 180): F.shot(sc, f'{OUT}step_{tag}_{yaw:03d}.png', yaw, 0, hh * 2.6, (0, hy, float(NB[2])), (600, 600))


def act(ob):
    bpy.ops.object.select_all(action='DESELECT'); ob.select_set(True); bpy.context.view_layer.objects.active = ob


def dense(path, name, tris):
    """heavy generated model -> one welded surface of a density cloth can be simulated on (UVs and texture kept)"""
    ob = F.load_glb(path, name); size = max(ob.dimensions)
    bm = bmesh.new(); bm.from_mesh(ob.data); bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0004 * size); bm.to_mesh(ob.data); bm.free()
    act(ob)
    if ob.data.has_custom_normals: bpy.ops.mesh.customdata_custom_splitnormals_clear()
    m = ob.modifiers.new('dec', 'DECIMATE'); m.ratio = min(1.0, tris / max(1, F.tris(ob))); bpy.ops.object.modifier_apply(modifier='dec')
    for p in ob.data.polygons: p.use_smooth = True
    return ob


def vertex_colours(ob, size=1024):
    me = ob.data; img = F.base_image(ob); small = img.copy(); small.scale(size, size)
    px = np.empty(size * size * 4, np.float32); small.pixels.foreach_get(px); px = px.reshape(size, size, 4); bpy.data.images.remove(small)
    nl = len(me.loops); uv = np.empty(nl * 2, np.float32); me.uv_layers.active.data.foreach_get('uv', uv); uv = uv.reshape(-1, 2)
    vi = np.empty(nl, np.int32); me.loops.foreach_get('vertex_index', vi); vuv = np.zeros((len(me.vertices), 2), np.float32); vuv[vi] = uv
    x = np.clip((vuv[:, 0] % 1.0) * size, 0, size - 1).astype(int); y = np.clip((vuv[:, 1] % 1.0) * size, 0, size - 1).astype(int)
    return px[y, x, :3]


def collider(ob, thick=0.004):
    md = ob.modifiers.new('col', 'COLLISION'); ob.collision.thickness_outer = thick; ob.collision.thickness_inner = 0.02; ob.collision.cloth_friction = 20.0; return md


# ---------------------------------------------------------------- the hood: dense, placed on the skull, one layer
snap('1_base')
hood = dense(opts['hood'], 'hood', int(opts.get('tris', 40000))); a = V(hood)
s = float(opts.get('width', 2.4)) * E['sk_w'] / float(np.ptp(a[:, 0])); c = (a.min(0) + a.max(0)) / 2
hood.matrix_world = Matrix.Translation((0, hy, E['TOP'] + float(opts.get('up', 0.2)) * hh)) @ Matrix.Scale(s, 4) @ Matrix.Translation((-c[0], -c[1], -a[:, 2].max())); F.apply(hood)
print(f'CLOTH hood: {F.tris(hood)} triangles, {len(hood.data.vertices)} vertices, scale {s:.3f}')
snap('2_placed')
hb = F.tree(head); F.soft_fit(hood, hb, hh, clear=0.014, cell=0.05, relax=2.0, iters=16); F.soft_fit(hood, hb, hh, clear=0.01, cell=0.02, relax=1.6, iters=10, exact=4000)
if opts.get('mode', 'cloth') == 'locks':
    # VARIANT B (no simulation). The cloth test showed the real cause: this hood was made for a plain head and the wig is three times
    # as voluminous - a hood stretched over it crumples whatever puts it on. On a drawn hooded character hair is seen only in front.
    # So under a hood only the FRONT of the wig is kept (the hairline and the locks beside the face and on the chest); the hood then
    # sits on the head the way the generator made it. The full wig stays in the archive for a look without the hood.
    for o in [body] + [x for x in meshes if x.get('role') == 'rigid']:          # the mantle lies on the shoulders, not in them
        F.soft_fit(hood, F.tree(o), hh, clear=0.012, cell=0.04, relax=1.8, iters=14); F.soft_fit(hood, F.tree(o), hh, clear=0.008, cell=0.02, relax=1.6, iters=8, exact=4000)
    F.soft_fit(hood, hb, hh, clear=0.008, cell=0.02, relax=1.6, iters=8, exact=4000); F.eject(hood, hb, hh)          # and still clear of the head
    zc = float(E['MOUTH'][2] - 0.45 * (E['EYE'][2] - E['MOUTH'][2])); k = float(opts.get('slope', 0.5)); bm = bmesh.new(); bm.from_mesh(hood.data); n0 = len(bm.faces)
    for co_, no_ in (((0, 0, zc), (k, 0, 1)), ((0, 0, zc), (-k, 0, 1)), ((0, hy, 0), (0, 1, 0))):
        bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=co_, plane_no=no_, clear_inner=False, clear_outer=False)
    kill = [f for f in bm.faces if f.calc_center_median().z < zc - k * abs(f.calc_center_median().x) and f.calc_center_median().y < hy]
    bmesh.ops.delete(bm, geom=kill, context='FACES'); bm.to_mesh(hood.data); bm.free(); hood.data.update(); F.clean_cut(hood, hh, min_faces=150)
    print(f'LOCKS hood: front flaps below the chin cut away ({len(kill)} of {n0} faces)'); snap('3_hood_trimmed')
    # Which hair stays is decided by the hood itself: a ray from the middle of the skull through a piece of hair that LEAVES THROUGH THE
    # OPENING (does not meet the cloth) is hair one sees - it stays. Hair whose ray meets the cloth is under it or sticks through it:
    # it goes, except a margin of a few faces under the rim (so the cut edge of the hair is hidden by the rim).
    hb2 = F.tree(hood); bm = bmesh.new(); bm.from_mesh(hair.data); bm.faces.ensure_lookup_table(); n0 = len(bm.faces); state = {}
    for f in bm.faces:
        p = f.calc_center_median(); d = p - C; L = d.length
        if p.z < E['z_nk'] and p.y < NB[1]: state[f.index] = 0; continue           # locks on the chest: always kept
        loc, no, _, dist = hb2.ray_cast(C, d.normalized(), 10.0) if L > 1e-9 else (None, None, None, None)
        state[f.index] = 0 if loc is None else (1 if L < dist - 0.004 else 2)       # 0 seen through the opening, 1 under the cloth, 2 through it
        if state[f.index] == 0 and p.y > hy: state[f.index] = 2                      # behind the head and below the hood's edge: ends of the
                                                                                     # back hair whose upper part is gone - they would hang in the air
    ring = {i: 0 for i, s_ in state.items() if s_ == 0}; front_ = list(ring); margin = int(opts.get('margin', 3))
    for step in range(1, margin + 1):
        nxt = []
        for i in front_:
            for e in bm.faces[i].edges:
                for g in e.link_faces:
                    if g.index not in ring and state[g.index] == 1: ring[g.index] = step; nxt.append(g.index)
        front_ = nxt
    gone = [f for f in bm.faces if f.index not in ring]
    bmesh.ops.delete(bm, geom=gone, context='FACES'); bm.to_mesh(hair.data); bm.free(); hair.data.update(); F.clean_cut(hair, hh, min_faces=40)
    print(f'LOCKS hair: {n0 - len(gone)} of {n0} faces kept (seen through the opening, on the chest, and a margin under the rim)'); snap('4_hair_trimmed')
    hood['role'] = 'helmet'; hood['part'] = 'hood'; hood['side'] = 'C'; hv = V(hood)
    for o in (head, body):
        n_in, dp = F.inside_count(F.tree(o), hv[::3], hh); print(f'LOCKS check: {n_in} of {len(hv[::3])} sampled hood points inside the {o.name}')
    name = os.path.basename(bpy.data.filepath).replace('_assembled.blend', ''); bpy.ops.wm.save_as_mainfile(filepath=OUT + name + '_locks.blend')
    F.turnaround(sc, OUT, 'locks', meshes + [hood], HF, regions=('up', 'full')); F.setup_look(sc, 'tex')
    for yaw in range(0, 360, 45): F.shot(sc, f'{OUT}locks_head_tex_{yaw:03d}.png', yaw, 0, hh * 1.5, (0, hy, float(E['MOUTH'][2])), (600, 600))
    print('LOCKS SAVED', OUT, f'{time.time() - T0:.0f} s'); raise SystemExit
# one layer: the generated hood is a shell with an inner lining; the faces that look inwards (towards the axis of the head or neck) go
bm = bmesh.new(); bm.from_mesh(hood.data); kill = []
for f in bm.faces:
    cc = f.calc_center_median(); ax = Vector((0.0, hy if cc.z > E['z_nk'] else float(NB[1]), cc.z))
    if f.normal.dot(cc - ax) < 0: kill.append(f)
n0 = len(bm.faces); bmesh.ops.delete(bm, geom=kill, context='FACES'); bm.to_mesh(hood.data); bm.free(); hood.data.update()
removed, scraps = F.clean_cut(hood, hh, min_faces=150)
print(f'CLOTH one layer: {len(kill)} inner faces of {n0} removed, {scraps} scraps cleaned, {F.tris(hood)} triangles left')
# the crown of thorns is rigid: its dark vertices above the eyes are pinned, the cloth hangs from it
col = vertex_colours(hood); hv = V(hood); dark = (col.max(1) < float(opts.get('dark', 0.33))) & (hv[:, 2] > E['EYE'][2])
vg = hood.vertex_groups.new(name='pin'); vg.add([int(i) for i in np.where(dark)[0]], 1.0, 'REPLACE')
print(f'CLOTH pinned (crown): {int(dark.sum())} vertices of {len(hv)}')
snap('3_one_layer')

# ---------------------------------------------------------------- colliders
r = V(hair); me = hair.data
under = hair.copy(); under.data = hair.data.copy(); under.name = 'hair_under'; sc.collection.objects.link(under)
bm = bmesh.new(); bm.from_mesh(under.data)            # the locks beside the face and on the chest come OUT of the hood: they are not under it
front = [f for f in bm.faces if f.calc_center_median().y < E['HL'][1] + 0.3 * hh and f.calc_center_median().z < E['EYE'][2] + 0.05 * hh]
bmesh.ops.delete(bm, geom=front, context='FACES'); bm.to_mesh(under.data); bm.free()
sc.cursor.location = C; act(under); bpy.ops.object.origin_set(type='ORIGIN_CURSOR')
N = int(opts.get('frames', 90)); grow = int(N * 0.45)
under.scale = (0.8, 0.8, 0.8); under.keyframe_insert('scale', frame=1); under.scale = (1, 1, 1); under.keyframe_insert('scale', frame=grow)
cols = [head, under, body] + [o for o in meshes if o.get('role') == 'rigid']
for o in cols: collider(o)
act(hood); md = hood.modifiers.new('cloth', 'CLOTH'); cs = md.settings; cc = md.collision_settings
cs.quality = 12; cs.mass = 0.3; cs.tension_stiffness = 20; cs.compression_stiffness = 20; cs.shear_stiffness = 10; cs.bending_stiffness = float(opts.get('bend', 1.5))
cs.tension_damping = 8; cs.compression_damping = 8; cs.shear_damping = 8; cs.bending_damping = 1.0; cs.air_damping = 3.0
cs.vertex_group_mass = 'pin'; cs.pin_stiffness = 1.0
cc.use_collision = True; cc.distance_min = 0.004; cc.collision_quality = 4; cc.use_self_collision = True; cc.self_distance_min = 0.003; cc.self_friction = 5
sc.frame_start = 1; sc.frame_end = N; md.point_cache.frame_start = 1; md.point_cache.frame_end = N
z_before = float(V(hood)[:, 2].min())
for f in range(1, N + 1):
    sc.frame_set(f)
    if f in (1, grow, N): print(f'CLOTH frame {f}/{N}, {time.time() - T0:.0f} s')
    if f == grow: under.hide_render = True; snap('4_hair_grown'); under.hide_render = False
act(hood); bpy.ops.object.modifier_apply(modifier='cloth')
bpy.data.objects.remove(under, do_unlink=True)
for o in cols:
    if o.name in bpy.data.objects and o.modifiers.get('col'): o.modifiers.remove(o.modifiers['col'])
hood['role'] = 'helmet'; hood['part'] = 'hood'; hood['side'] = 'C'
hv = V(hood); print(f'CLOTH done: lowest point {z_before:.3f} -> {hv[:, 2].min():.3f} m; {time.time() - T0:.0f} s')
snap('5_settled')
# what the numbers can say: nothing of the head or the body inside, and how much hair behind the face shows
for o in (head, body):
    n_in, dp = F.inside_count(F.tree(o), hv[::3], hh); print(f'CLOTH check: {n_in} of {len(hv[::3])} sampled hood points inside the {o.name}')
name = os.path.basename(bpy.data.filepath).replace('_assembled.blend', '')
bpy.ops.wm.save_as_mainfile(filepath=OUT + name + '_cloth.blend')
objs = meshes + [hood]; F.turnaround(sc, OUT, 'cloth', objs, HF, regions=('up', 'full'))
F.setup_look(sc, 'tex')
for yaw in range(0, 360, 45): F.shot(sc, f'{OUT}cloth_head_tex_{yaw:03d}.png', yaw, 0, hh * 1.5, (0, hy, float(E['MOUTH'][2])), (600, 600))
print('CLOTH SAVED', OUT)
