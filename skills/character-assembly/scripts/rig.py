# Skeleton, weights and pose tests for an assembly made by assemble.py, then a game GLB checked by re-import.
#   blender -b <name>_assembled.blend -P rig.py -- <assembly dir> [prefix=] [no_chains]
# Bones get Mixamo names (Hips, Spine, Spine1, Spine2, Neck, Head, LeftShoulder, LeftArm, LeftForeArm, LeftHand, LeftUpLeg, LeftLeg,
# LeftFoot, LeftToeBase ...). Match the source hierarchy and rest axes before retargeting. Joints come from the body landmarks (marks.json).
# Weights: bone heat on a WATERTIGHT voxel copy of body+head (heat fails on generated meshes with holes and shells), then carried to every
# part by the nearest surface, with rules per role: hair, hood and cloak never take arm or leg weights; rigid parts move as one; a prop
# goes to its hand bone; a cloak gets its own chains. Then: poses (arms up/forward, elbows, walk, squat, twist) with numeric checks.
import bpy, sys, os, json, math, time
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fitlib as F
from fitlib import V

argv = sys.argv[sys.argv.index('--') + 1:]; OUT = argv[0].replace('\\', '/').rstrip('/') + '/'
opts = dict(a.split('=', 1) if '=' in a else (a, True) for a in argv[1:]); PRE = opts.get('prefix', '')
MK = json.load(open(OUT + 'marks.json')); M = MK['body']; E = MK.get('head', {}); HF = MK['height']; SZ = MK['size']
sc = bpy.context.scene; REPORT, NOTES = [], []
gate = lambda name, ok, text: (REPORT.append((name, bool(ok), text)), print(('PASS ' if ok else 'FAIL ') + name + ': ' + text))
note = lambda text: (NOTES.append(text), print('NOTE ' + text))
meshes = [o for o in bpy.data.objects if o.type == 'MESH' and o.get('role')]
body = next(o for o in meshes if o['role'] == 'body'); head = next((o for o in meshes if o['role'] == 'head'), None)
A = lambda k: Vector(M[k])

started = time.perf_counter()
timing = {}
# ================================================================== joints
P = A('pelvis'); NB = A('neck_base')
def spine_pt(t):
    p = P.lerp(NB, t); p.y = float(np.interp(t, [0, 0.45, 0.75, 1], [P.y, M['spine'][1], M['spine2'][1], NB.y])); return p
if E:
    cy = (E['HL'][1] + E['sk_back']) / 2; u = E['EYE'][2] - E['MOUTH'][2]
    HJ = Vector((0, (NB.y + cy) / 2, E['MOUTH'][2] - 0.3 * u)); HT = Vector((0, cy, E['TOP']))
else:
    top = float(V(body)[:, 2].max()); HT = Vector((0, NB.y, top)); HJ = NB.lerp(HT, 0.35)
J = {'Hips': (P, spine_pt(0.2), None), 'Spine': (spine_pt(0.2), spine_pt(0.45), 'Hips'), 'Spine1': (spine_pt(0.45), spine_pt(0.7), 'Spine'),
     'Spine2': (spine_pt(0.7), NB, 'Spine1'), 'Neck': (NB, HJ, 'Spine2'), 'Head': (HJ, HT, 'Neck'), 'HeadTop_End': (HT, HT + Vector((0, 0, 0.05 * HF)), 'Head')}
for S, s in (('Left', 'L'), ('Right', 'R')):
    w, t = A(f'wrist_{s}'), A(f'fingertip_{s}')
    J.update({f'{S}Shoulder': (A(f'clavicle_{s}'), A(f'shoulder_{s}'), 'Spine2'), f'{S}Arm': (A(f'shoulder_{s}'), A(f'elbow_{s}'), f'{S}Shoulder'),
              f'{S}ForeArm': (A(f'elbow_{s}'), w, f'{S}Arm'), f'{S}Hand': (w, w.lerp(t, 0.55), f'{S}ForeArm'),
              f'{S}UpLeg': (A(f'hip_{s}'), A(f'knee_{s}'), 'Hips'), f'{S}Leg': (A(f'knee_{s}'), A(f'ankle_{s}'), f'{S}UpLeg'),
              f'{S}Foot': (A(f'ankle_{s}'), A(f'ball_{s}'), f'{S}Leg'), f'{S}ToeBase': (A(f'ball_{s}'), A(f'toe_{s}'), f'{S}Foot'),
              f'{S}Toe_End': (A(f'toe_{s}'), A(f'toe_{s}') + Vector((0, -0.03 * HF, 0)), f'{S}ToeBase')})
NODEFORM = {'HeadTop_End', 'LeftToe_End', 'RightToe_End'}
# cloak chains: three columns from the shoulder blades to the hem, three bones each, on the inner side of the cloak
CHAINS = {}
if not opts.get('no_chains'):
    for cl in [o for o in meshes if o['role'] == 'drape']:
        c = V(cl); zt, zb = float(c[:, 2].max()), float(c[:, 2].min()); hw = float(np.ptp(c[np.abs(c[:, 2] - (zt + zb) / 2) < 0.03 * HF][:, 0])) / 2
        for tag_, xk in (('R', -0.55), ('C', 0.0), ('L', 0.55)):
            pts = []
            for z in np.linspace(zt - 0.15 * (zt - zb), zb + 0.03 * (zt - zb), 4):
                q = c[(np.abs(c[:, 2] - z) < 0.03 * HF) & (np.abs(c[:, 0] - xk * hw) < 0.05 * HF)]
                pts.append(Vector((xk * hw, float(np.percentile(q[:, 1], 30)) if len(q) else float(M['chest_back']), float(z))))
            for i in range(3):
                nm = f'{cl.name}_{tag_}{i + 1}'; J[nm] = (pts[i], pts[i + 1], 'Spine2' if i == 0 else f'{cl.name}_{tag_}{i}'); CHAINS.setdefault(cl.name, []).append(nm)

# ================================================================== armature
ad = bpy.data.armatures.new('rig'); arm = bpy.data.objects.new('rig', ad); sc.collection.objects.link(arm)
bpy.ops.object.select_all(action='DESELECT'); arm.select_set(True); bpy.context.view_layer.objects.active = arm; bpy.ops.object.mode_set(mode='EDIT')
for nm, (h, t, par) in J.items():
    b = ad.edit_bones.new(PRE + nm); b.head, b.tail = h, t; b.use_deform = nm not in NODEFORM
for nm, (h, t, par) in J.items():
    if par: b = ad.edit_bones[PRE + nm]; b.parent = ad.edit_bones[PRE + par]; b.use_connect = (b.parent.tail - b.head).length < 1e-5
for b in ad.edit_bones: b.select = True
bpy.ops.armature.calculate_roll(type='GLOBAL_NEG_Y')
bpy.ops.object.mode_set(mode='OBJECT')
BN = [b.name for b in ad.bones if b.use_deform]; IDX = {n: i for i, n in enumerate(BN)}; nb = len(BN)
ARMB = [PRE + f'{S}{p}' for S in ('Left', 'Right') for p in ('Shoulder', 'Arm', 'ForeArm', 'Hand')]
LEGB = [PRE + f'{S}{p}' for S in ('Left', 'Right') for p in ('UpLeg', 'Leg', 'Foot', 'ToeBase')]
CHAINB = [PRE + n for v in CHAINS.values() for n in v]
note(f'{len(ad.bones)} bones ({len(CHAINB)} in cloak chains)')

timing['skeleton'] = time.perf_counter()-started
started = time.perf_counter()
# ================================================================== proxy: watertight body+head, bone heat
srcs = [body] + ([head] if head else [])
cps = []
for o in srcs:
    c = o.copy(); c.data = o.data.copy(); c.modifiers.clear(); sc.collection.objects.link(c); cps.append(c)
bpy.ops.object.select_all(action='DESELECT')
for c in cps: c.select_set(True)
bpy.context.view_layer.objects.active = cps[0]
if len(cps) > 1: bpy.ops.object.join()
px = bpy.context.view_layer.objects.active; px.name = 'weight_proxy'; px.vertex_groups.clear()
px.data.remesh_voxel_size = float(opts.get('voxel', 0.0045)) * HF; px.data.remesh_voxel_adaptivity = 0.0; bpy.ops.object.voxel_remesh()
note(f'proxy {len(px.data.vertices)} vertices (voxel {float(opts.get("voxel", 0.0045)) * HF * 1000:.1f} mm)')
for n in CHAINB: ad.bones[n].use_deform = False                    # chains are weighted by rule, not by heat
bpy.ops.object.select_all(action='DESELECT'); px.select_set(True); arm.select_set(True); bpy.context.view_layer.objects.active = arm
bpy.ops.object.parent_set(type='ARMATURE_AUTO')
for n in CHAINB: ad.bones[n].use_deform = True
Wp = np.zeros((len(px.data.vertices), nb)); gi = {g.index: g.name for g in px.vertex_groups}
for v in px.data.vertices:
    for g in v.groups:
        nm = gi[g.group]
        if nm in IDX: Wp[v.index, IDX[nm]] = g.weight
zero = Wp.sum(1) < 1e-6
if zero.all():
    raise ValueError('Тепловые веса не построены ни для одной вершины. Проверьте связность тела и положение суставов.')
if zero.any():                         # bone heat left some islands without weights: they take the nearest weighted vertex
    from mathutils.kdtree import KDTree
    pv = V(px); ok = np.where(~zero)[0]; kd = KDTree(len(ok))
    for j, i in enumerate(ok): kd.insert(pv[i], j)
    kd.balance()
    for i in np.where(zero)[0]: Wp[i] = Wp[ok[kd.find(pv[i])[1]]]
gate('bone heat found weights', zero.mean() < 0.02, f'{zero.mean():.2%} of the proxy had none (filled from neighbours; heat failing on more means the proxy has open holes)')
Wp /= np.maximum(Wp.sum(1), 1e-9)[:, None]
pco = V(px); pme = px.data; pme.calc_loop_triangles(); tv = np.empty(len(pme.loop_triangles) * 3, np.int32); pme.loop_triangles.foreach_get('vertices', tv); tv = tv.reshape(-1, 3)
PBVH = BVHTree.FromPolygons(pco.tolist(), tv.tolist())
bpy.data.objects.remove(px, do_unlink=True)


def from_proxy(ob):
    co = V(ob); W = np.zeros((len(co), nb))
    for i, p in enumerate(co):
        loc, no, fi, d = PBVH.find_nearest(Vector(p))
        a, b, c = pco[tv[fi]]; v0, v1, v2 = b - a, c - a, np.array(loc) - a
        d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1; den = d00 * d11 - d01 * d01
        if abs(den) < 1e-18: W[i] = Wp[tv[fi][0]]; continue
        bv = (d11 * d20 - d01 * d21) / den; cv = (d00 * d21 - d01 * d20) / den; bary = np.clip(np.array([1 - bv - cv, bv, cv]), 0, 1)
        W[i] = bary @ Wp[tv[fi]]
    return W


def remap(W, names, to, k=1.0):
    t = IDX[PRE + to] if PRE + to in IDX else IDX[to]
    for n in names:
        if n in IDX: W[:, t] += k * W[:, IDX[n]]; W[:, IDX[n]] *= (1 - k)
    return W


def smooth(ob, W, n=4):
    me = ob.data; ev = np.empty(len(me.edges) * 2, np.int32); me.edges.foreach_get('vertices', ev); ev = ev.reshape(-1, 2)
    for _ in range(n):
        acc = W.copy(); cnt = np.ones(len(W)); np.add.at(acc, ev[:, 0], W[ev[:, 1]]); np.add.at(acc, ev[:, 1], W[ev[:, 0]]); np.add.at(cnt, ev[:, 0], 1); np.add.at(cnt, ev[:, 1], 1)
        W = 0.5 * W + 0.5 * acc / cnt[:, None]
    return W


def rigid(W, k=2):
    s = W.sum(0); top = np.argsort(-s)[:k]; w = np.zeros(nb); w[top] = s[top]; w /= w.sum(); return np.tile(w, (len(W), 1))


def finish(W, limit=4):
    W = np.where(W < 0.01, 0, W); keep = np.argsort(-W, 1)[:, :limit]; m = np.zeros_like(W, bool); np.put_along_axis(m, keep, True, 1)
    W = np.where(m, W, 0); return W / np.maximum(W.sum(1), 1e-9)[:, None]


def chain_weights(ob, W):
    co = V(ob); ch = CHAINS.get(ob.name, [])
    if not ch: return W
    segs = [(np.array(ad.bones[PRE + n].head_local), np.array(ad.bones[PRE + n].tail_local)) for n in ch]; D = np.zeros((len(co), len(segs)))
    for j, (a, b) in enumerate(segs):
        ab = b - a; t = np.clip(((co - a) @ ab) / (ab @ ab), 0, 1); D[:, j] = np.linalg.norm(co - (a + t[:, None] * ab), axis=1)
    C = 1 / np.maximum(D, 0.01 * HF) ** 4; top2 = np.argsort(-C, 1)[:, :2]; m = np.zeros_like(C, bool); np.put_along_axis(m, top2, True, 1); C = np.where(m, C, 0); C /= C.sum(1)[:, None]
    zt = co[:, 2].max(); s = np.clip((zt - 0.08 * HF - co[:, 2]) / (0.15 * HF), 0, 1); s = s * s * (3 - 2 * s)      # the top stays on the back
    out = W * (1 - s)[:, None]
    for j, n in enumerate(ch): out[:, IDX[PRE + n]] += s * C[:, j]
    return out


WEIGHTS = {}
for ob in meshes:
    role = ob['role']; W = from_proxy(ob) if role != 'prop' else np.zeros((len(ob.data.vertices), nb))
    if ob.get('bone') and PRE + ob['bone'] in IDX:
        W[:] = 0; W[:, IDX[PRE + ob['bone']]] = 1.0
    elif role in ('hair', 'helmet', 'drape', 'rest_on'):
        W = remap(W, ARMB, 'Spine2'); W = remap(W, LEGB, 'Hips')       # never follows an arm or a leg
        if role == 'drape':
            if ob.get('cloth_anchor'):
                W[:] = 0
                W[:, IDX[PRE + ob['cloth_anchor']]] = 1.0
            W = chain_weights(ob, W)
        # hood and hair: a WIDE blend between the head and the shoulders (a narrow one stretched the cloth 3.5x on a head turn)
        W = rigid(W, 1) if role == 'rest_on' else smooth(ob, W, 24 if role in ('hair', 'helmet') else 6)
        if role == 'helmet' and E:
            # A hood: the head's share grows with HEIGHT, from nothing at the bottom of its mantle to all of it at the mouth. Smoothing
            # along the mesh depends on how the mesh is cut: with the front flaps trimmed the whole turn of the head (45 degrees) fell on
            # a narrow strip and stretched it 3.9x. Over the full height of the mantle the same turn stretches the cloth about 1.4x.
            co = V(ob); z0_, z1_ = float(co[:, 2].min()), float(E['MOUTH'][2]); t = np.clip((co[:, 2] - z0_) / max(1e-6, z1_ - z0_), 0, 1); t = t * t * (3 - 2 * t)
            Wc = W.copy(); Wc[:, IDX[PRE + 'Head']] = 0; s_ = Wc.sum(1); Wc[s_ < 1e-6, IDX[PRE + 'Spine2']] = 1.0; Wc /= Wc.sum(1)[:, None]
            W = Wc * (1 - t)[:, None]; W[:, IDX[PRE + 'Head']] += t
    elif role == 'wrap':
        # A skirt of plates: the middle (front and back) stays on the pelvis, the sides follow their own thigh part of the way, more
        # towards the hem. Left-following and right-following vertices are never neighbours (the middle band is between them):
        # carried over from the body they were, and a step tore the skirt 15x between the legs.
        co = V(ob); zt, zb = co[:, 2].max(), co[:, 2].min(); hw = M['hip_w'] / 2; sst = lambda t: np.clip(t, 0, 1) ** 2 * (3 - 2 * np.clip(t, 0, 1))
        s = sst((np.abs(co[:, 0]) - 0.15 * hw) / (0.4 * hw)); k = float(opts.get('skirt_follow', 0.8)) * sst(      # measured at a 35 degree step: 0.6 lets the thigh through (2.7%), 1.0 stretches the plates 2.9x, 0.8 passes both
(zt - 0.1 * (zt - zb) - co[:, 2]) / (0.5 * (zt - zb)))
        W[:] = 0; f = s * k; W[:, IDX[PRE + 'Hips']] = 1 - f
        W[co[:, 0] > 0, IDX[PRE + 'LeftUpLeg']] = f[co[:, 0] > 0]; W[co[:, 0] <= 0, IDX[PRE + 'RightUpLeg']] = f[co[:, 0] <= 0]
    elif role == 'sleeve':
        # rigid armour on a limb (bracer, greave with boot): it moves with the segment it sits on and never bends at the joint above it
        # (a knee plate belongs to the shin, the top of a bracer to the forearm); below, a boot still bends at the ankle
        main = BN[int(np.argmax(W.sum(0)))]; anc = []; b = ad.bones[main].parent
        while b: anc.append(b.name); b = b.parent
        W = remap(W, anc, main[len(PRE):] if PRE else main); W = smooth(ob, W, 2); ob['main_bone'] = main
    elif role == 'shell':
        W = smooth(ob, W, 3)
    elif role == 'rigid':
        # ONE bone: a shape shared between two bones shrinks when they turn apart (linear blending: 21% at a 75 degree arm raise)
        W = rigid(W, int(ob.get('bones', 1))); ob['main_bone'] = BN[int(np.argmax(W.sum(0)))]
    WEIGHTS[ob.name] = finish(W)
note('bones of the rigid parts: ' + ', '.join(f'{o.name} -> {o["main_bone"]}' for o in meshes if o.get('main_bone')))

for ob in meshes:
    W = WEIGHTS[ob.name]; ob.vertex_groups.clear()
    for j in np.where(W.sum(0) > 0)[0]:
        g = ob.vertex_groups.new(name=BN[j]); idx = np.where(W[:, j] > 0)[0]
        for i in idx: g.add([int(i)], float(W[i, j]), 'REPLACE')
    md = ob.modifiers.new('rig', 'ARMATURE'); md.object = arm; ob.parent = arm; ob.matrix_parent_inverse = arm.matrix_world.inverted()

timing['weights'] = time.perf_counter()-started
started = time.perf_counter()
# ================================================================== checks at rest
leak = {}; total = 0
for ob in meshes:
    if ob['role'] in ('hair', 'helmet', 'drape', 'rest_on', 'prop', 'rigid'): continue
    co = V(ob); W = WEIGHTS[ob.name]
    lb = [IDX[n] for n in BN if n.startswith(PRE + 'Left')]; rb = [IDX[n] for n in BN if n.startswith(PRE + 'Right')]
    # Near the middle both sides rightly share the pelvis and the base of the neck (the first version of this check flagged 269 such
    # vertices 4-9 cm from the middle). A leak is a vertex clearly on one side (beyond 6% of the height from the middle: a thigh, an
    # arm, a flank) that moves with a bone of the other side.
    bad = ((co[:, 0] < -0.06 * HF) & (W[:, lb].sum(1) > 0.1)) | ((co[:, 0] > 0.06 * HF) & (W[:, rb].sum(1) > 0.1)); total += len(co)
    if bad.any(): leak[ob.name] = (int(bad.sum()), float(co[bad][:, 2].min()), float(co[bad][:, 2].max()), float(np.abs(co[bad][:, 0]).max()))
gate('no weights from the other side', not leak, ', '.join(f'{k}: {v[0]} vertices at heights {v[1]:.2f}-{v[2]:.2f} m, up to {v[3]:.2f} m from the middle' for k, v in leak.items()) or f'none of {total} vertices moves with a bone of the other side')
mx = max(int((WEIGHTS[o.name] > 0).sum(1).max()) for o in meshes); gate('at most 4 bones per vertex', mx <= 4, f'max {mx}')
unw = sum(int((WEIGHTS[o.name].sum(1) < 0.99).sum()) for o in meshes); gate('every vertex weighted', unw == 0, f'{unw} vertices without full weight')

# ================================================================== poses
def bones_order():
    out = []; todo = [b for b in arm.pose.bones if b.parent is None]
    while todo: b = todo.pop(0); out.append(b); todo += list(b.children)
    return out


def rest_pose():
    for pb in arm.pose.bones: pb.matrix_basis = Matrix()
    bpy.context.view_layer.update()


def turn(name, axis, deg):
    pb = arm.pose.bones[PRE + name]; h = pb.head.copy(); R = Matrix.Rotation(math.radians(deg), 4, Vector(axis).normalized())
    pb.matrix = Matrix.Translation(h) @ R @ Matrix.Translation(-h) @ pb.matrix; bpy.context.view_layer.update()


def bend(name, toward, deg):
    pb = arm.pose.bones[PRE + name]; d = (pb.tail - pb.head).normalized(); ax = d.cross(Vector(toward))
    if ax.length > 1e-6: turn(name, ax, deg)


POSES = {
    'arms_up': lambda: [turn('LeftArm', (0, -1, 0), 75), turn('RightArm', (0, 1, 0), 75)],
    'arms_forward': lambda: [turn('LeftArm', (0, 0, -1), 70), turn('RightArm', (0, 0, 1), 70)],
    'elbows': lambda: [bend('LeftForeArm', (0, -1, 0), 100), bend('RightForeArm', (0, -1, 0), 100)],
    'walk': lambda: [bend('LeftUpLeg', (0, -1, 0), 35), bend('LeftLeg', (0, 1, 0), 45), bend('RightUpLeg', (0, 1, 0), 22), bend('RightLeg', (0, 1, 0), 15)],
    'squat': lambda: [bend('LeftUpLeg', (0, -1, 0), 70), bend('RightUpLeg', (0, -1, 0), 70), bend('LeftLeg', (0, 1, 0), 100), bend('RightLeg', (0, 1, 0), 100)],
    'twist': lambda: [turn('Spine2', (0, 0, 1), 30), turn('Head', (0, 0, 1), 45), turn('Neck', (1, 0, 0), 15)],
    # Working poses of the role (rule 15). An archer at full draw, the bow in the LEFT hand, the target to her left (+X):
    # bow arm straight out to the side, head turned to the target, string hand at the jaw, its elbow pointing away from the target.
    'draw_bow': lambda: [turn('LeftArm', (0, -1, 0), 57), turn('Neck', (0, 0, 1), 25), turn('Head', (0, 0, 1), 50),
                         turn('RightArm', (0, 1, 0), 60), turn('RightArm', (0, 0, 1), -18), bend('RightForeArm', (1, -0.45, 0.25), 138)],
    'arms_down': lambda: [turn('LeftArm', (0, 1, 0), 25), turn('RightArm', (0, -1, 0), 25)],
}
if opts.get('poses'): POSES = {k: v for k, v in POSES.items() if k in str(opts['poses']).split(',')}
cover = [o for o in meshes if o['role'] in ('wrap', 'sleeve', 'rigid', 'shell')]
zone = np.zeros(len(body.data.vertices), bool); ZONES = {}
for o in cover:
    ZONES[o.name] = F.covered_zone(body, F.tree(o), (0.08 if o['role'] == 'rigid' else 0.05) * SZ, erode=3); zone |= ZONES[o.name]
rest_co = {o.name: V(o) for o in meshes}
dg = bpy.context.evaluated_depsgraph_get()


def posed(o):
    e = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); me = e.to_mesh(); a = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', a); e.to_mesh_clear()
    m = np.array(o.matrix_world); return a.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


rng = np.random.default_rng(1)
# Poses a game hero really takes are a hard gate. A deep squat is beyond what plate armour over the hips can do without helper bones:
# it is measured and reported as a WARNING (decide per game whether it matters), it does not fail the rig.
EXTREME = set(str(opts.get('extreme', 'squat')).split(','))
_gate = gate


def gate(name, ok, text):
    if name.split(':')[0] in EXTREME and not ok: note(f'WARNING (extreme pose) {name}: {text}'); return
    _gate(name, ok, text)


import fabric_geometry as fabric
fabric_meshes = [o for o in meshes if o.get('check_fabric', o.get('role') in ('drape', 'garment'))]
def fabric_state(o):
    return fabric.snapshot(o, bpy.context.evaluated_depsgraph_get(), sc.unit_settings.scale_length)
fabric_rest = {o.name: fabric_state(o) for o in fabric_meshes}
fabric_poses = {}
for pname, fn in POSES.items():
    rest_pose(); fn(); worst_s = (None, 1.0, 1.0)
    for item in fabric_meshes:
        sample = fabric.measure(fabric_state(item), fabric_rest[item.name])
        fabric_poses.setdefault(pname, {})[item.name] = sample
        gate(f'{pname}: {item.name} cloth self-crossings', sample['crossing_pairs'] == 0,
             f"{sample['crossing_pairs']} transverse triangle pairs")
    for o in meshes:
        me = o.data; ev = np.empty(len(me.edges) * 2, np.int32); me.edges.foreach_get('vertices', ev); ev = ev.reshape(-1, 2)
        r0 = rest_co[o.name]; r1 = posed(o); l0 = np.linalg.norm(r0[ev[:, 0]] - r0[ev[:, 1]], axis=1); l1 = np.linalg.norm(r1[ev[:, 0]] - r1[ev[:, 1]], axis=1)
        ok = l0 > 0.001 * HF          # edges under ~2 mm are slivers: their ratio says nothing about the surface (a cut hood showed 22x on them)
        q = l1[ok] / l0[ok]; hi, lo = float(np.percentile(q, 99.9)), float(np.percentile(q, 0.1))
        if hi > worst_s[1] or lo < worst_s[2]: worst_s = (o.name, max(hi, worst_s[1]), min(lo, worst_s[2]))
        if o['role'] in ('rigid', 'rest_on', 'prop'):
            i = rng.integers(0, len(r0), (300, 2)); d0 = np.linalg.norm(r0[i[:, 0]] - r0[i[:, 1]], axis=1); d1 = np.linalg.norm(r1[i[:, 0]] - r1[i[:, 1]], axis=1)
            k = d0 > 0.01 * HF; ch = float(np.abs(d1[k] / d0[k] - 1).max()) if k.any() else 0.0
            if ch > 0.06: gate(f'{pname}: {o.name} keeps its shape', False, f'distances inside it change up to {ch:.0%} (allowed 6%)')
    # limits set on the first rigged character: a clean armpit at a 75 degree raise stretches its edges 2.2x; tears started at 2.8x and more
    gate(f'{pname}: no torn or collapsed surface', worst_s[1] < 2.6 and worst_s[2] > 0.25, f'edge length change {worst_s[2]:.2f}..{worst_s[1]:.2f} (allowed 0.25..2.60), worst in {worst_s[0]}')
    F.paint_zone(body, zone); res = F.hidden_pixels(sc, body, [o for o in meshes if o != body], (0, 0, HF * 0.5), HF * 0.55, out=OUT, res=300, views=F.VIEWS8, tag=f'pose_{pname}', share=True)
    w = max(res.values()); where = ''
    if w > 0.02:                          # which piece lets the body through
        wv = max(res, key=res.get); yaw, el = int(wv[:3]), int(wv[4:]); per = {}
        for nm, zn in ZONES.items():
            F.paint_zone(body, zn); r1 = F.hidden_pixels(sc, body, [o for o in meshes if o != body], (0, 0, HF * 0.5), HF * 0.55, res=300, views=[(yaw, el)], share=True)
            if max(r1.values()) > 0.02: per[nm] = max(r1.values())
        where = '; under: ' + ', '.join(f'{k} {v:.0%}' for k, v in sorted(per.items(), key=lambda t: -t[1]))
    gate(f'{pname}: body under the clothes hidden', w <= 0.02, f'worst view {max(res, key=res.get)}: {w:.2%} of the covered body seen (allowed 2%){where}')
    F.clear_gate_colours([body]); F.setup_look(sc, 'tex')
    points = np.concatenate([posed(obj) for obj in meshes])
    for yaw in (0, 90, 180, 315):
        angle = math.radians(yaw)
        horizontal = points[:,0]*math.cos(angle) + points[:,1]*math.sin(angle)
        centre_x = (horizontal.min()+horizontal.max())/2
        centre = (math.cos(angle)*centre_x, math.sin(angle)*centre_x, (points[:,2].max()+points[:,2].min())/2)
        scale = max(HF*1.04, np.ptp(points[:,2])*1.06, np.ptp(horizontal)*1.06)
        F.shot(sc, f'{OUT}pose_{pname}_{yaw:03d}.png', yaw, 0, scale, centre, (540,540))
rest_pose(); F.clear_gate_colours(meshes)          # the check colours must not travel into the game file as vertex colours

# ================================================================== save, export, re-import
timing['diagnostic_poses'] = time.perf_counter()-started
started = time.perf_counter()
if fabric_poses:
    with open(OUT + 'fabric-poses.json', 'w', encoding='utf8') as handle:
        json.dump(fabric_poses, handle, indent=2)
ok = all(g[1] for g in REPORT); print('RIG GATE ' + ('PASS' if ok else 'FAIL') + f' ({sum(g[1] for g in REPORT)}/{len(REPORT)})')
json.dump([{'check': a, 'ok': b, 'text': c} for a, b, c in REPORT] + [{'note': n} for n in NOTES], open(OUT + 'rig_gate.json', 'w', encoding='utf8'), ensure_ascii=False, indent=1)
name = os.path.basename(bpy.data.filepath).replace('_assembled.blend', '')
bpy.ops.wm.save_as_mainfile(filepath=OUT + name + '_rigged.blend')
bpy.ops.object.select_all(action='DESELECT'); arm.select_set(True)
for o in meshes: o.select_set(True)
bpy.context.view_layer.objects.active = arm
glb = OUT + name + '_game.glb'
bpy.ops.export_scene.gltf(filepath=glb, export_format='GLB', use_selection=True, export_skins=True, export_animations=False, export_image_format='AUTO')
timing['save_export'] = time.perf_counter()-started
started = time.perf_counter()
nmesh = len(meshes); nbn = len(ad.bones); names = sorted(o.name for o in meshes)
bpy.ops.wm.read_factory_settings(use_empty=True); bpy.ops.import_scene.gltf(filepath=glb)
arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']; ms = [o for o in bpy.data.objects if o.type == 'MESH']
sk = [o for o in ms if any(m.type == 'ARMATURE' for m in o.modifiers)]          # (the importer adds an unskinned icosphere as a bone shape)
got = len(arms[0].data.bones) if arms else 0; missing = [n for n in names if n not in {o.name for o in sk}]
# the file itself is moved: a bone turned in the re-imported file must move the mesh bound to it
moved = 0.0
if arms and sk:
    a = arms[0]; pb = a.pose.bones.get(PRE + 'LeftArm'); tgt = next((o for o in sk if o.name == 'body'), sk[0])
    def pos(o):
        e = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); me = e.to_mesh(); v = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', v); e.to_mesh_clear(); return v.reshape(-1, 3)
    p0 = pos(tgt)
    if pb: pb.rotation_mode = 'XYZ'; pb.rotation_euler = (0.6, 0, 0); bpy.context.view_layer.update(); moved = float(np.abs(pos(tgt) - p0).max())
print(f'REIMPORT {glb}: {len(arms)} armature, {got} bones (sent {nbn}), {len(sk)} skinned meshes (sent {nmesh}), turning LeftArm moves the body by {moved:.3f} m, file {os.path.getsize(glb) // 1024} KB' + (f'; missing: {missing}' if missing else ''))
print('REIMPORT ' + ('PASS' if len(arms) == 1 and got == nbn and len(sk) == nmesh and not missing and moved > 0.05 else 'FAIL'))

timing['clean_reimport'] = time.perf_counter()-started
with open(OUT+'rig-times.json','w',encoding='utf8') as fp:
    json.dump(timing,fp,indent=2)
