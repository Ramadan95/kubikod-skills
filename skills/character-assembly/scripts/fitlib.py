# Shared geometry helpers for the character pipeline (Blender 5.x, numpy). Run inside Blender only.
# Conventions: Z up, the character faces -Y, its RIGHT side is -X (as seen on a front sheet: the viewer's left = the character's right),
# soles at z = 0, all sizes in metres.
# Every helper here replaced an "by eye" step that had failed.
import bpy, bmesh, math, os
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree


# ------------------------------------------------------------------ objects
def V(ob):
    """world-space vertex coordinates (N x 3, float64)"""
    a = np.empty(len(ob.data.vertices) * 3, np.float32); ob.data.vertices.foreach_get('co', a); a = a.reshape(-1, 3)
    m = np.array(ob.matrix_world); return (a @ m[:3, :3].T + m[:3, 3]).astype(np.float64)


def setV(ob, co):
    inv = np.array(ob.matrix_world.inverted()); loc = co @ inv[:3, :3].T + inv[:3, 3]
    ob.data.vertices.foreach_set('co', loc.astype(np.float32).ravel()); ob.data.update()


def apply(ob):
    """bake the object transform into the mesh"""
    bpy.ops.object.select_all(action='DESELECT'); ob.select_set(True); bpy.context.view_layer.objects.active = ob
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)


def load_glb(path, name):
    """imports a GLB, joins all its meshes into one object called `name`, clears parents, applies transforms, smooth shading"""
    before = set(bpy.data.objects); bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]; ms = [o for o in new if o.type == 'MESH']
    if not ms: raise RuntimeError('no mesh in ' + path)
    bpy.ops.object.select_all(action='DESELECT')
    for o in ms: o.select_set(True)
    bpy.context.view_layer.objects.active = ms[0]
    if len(ms) > 1: bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM'); bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    for o in new:
        if o != ob and o.name in bpy.data.objects: bpy.data.objects.remove(o, do_unlink=True)
    ob.name = name; ob.data.name = name
    for pl in ob.data.polygons: pl.use_smooth = True
    return ob


def transform(ob, M):
    ob.matrix_world = M @ ob.matrix_world; apply(ob)


def tris(ob):
    return sum(len(p.vertices) - 2 for p in ob.data.polygons)


def tree(ob):
    co = V(ob); me = ob.data; me.calc_loop_triangles(); lt = me.loop_triangles
    tv = np.empty(len(lt) * 3, np.int32); lt.foreach_get('vertices', tv)
    return BVHTree.FromPolygons(co.tolist(), tv.reshape(-1, 3).tolist())


def tree_of(obs):
    """one BVH over several objects (world space)"""
    vs, fs, off = [], [], 0
    for ob in obs:
        co = V(ob); me = ob.data; me.calc_loop_triangles(); lt = me.loop_triangles
        tv = np.empty(len(lt) * 3, np.int32); lt.foreach_get('vertices', tv)
        vs.append(co); fs.append(tv.reshape(-1, 3) + off); off += len(co)
    return BVHTree.FromPolygons(np.concatenate(vs).tolist(), np.concatenate(fs).tolist())


def base_image(ob):
    for m in ob.data.materials:
        if not m or not m.node_tree: continue
        for n in m.node_tree.nodes:
            if n.type == 'BSDF_PRINCIPLED' and n.inputs['Base Color'].links:
                src = n.inputs['Base Color'].links[0].from_node
                if getattr(src, 'image', None): return src.image
    return None


def surface_points(ob, n=120000, seed=1, colours=False, tex=1024):
    """points spread evenly over the surface (area-weighted), their face normals and optionally the texture colour there.
    A light game mesh has too few vertices to find landmarks by; these points are dense everywhere."""
    me = ob.data; me.calc_loop_triangles(); lt = me.loop_triangles; nt = len(lt)
    tv = np.empty(nt * 3, np.int32); lt.foreach_get('vertices', tv); tv = tv.reshape(-1, 3)
    A = V(ob)[tv]; cr = np.cross(A[:, 1] - A[:, 0], A[:, 2] - A[:, 0]); area = 0.5 * np.linalg.norm(cr, axis=1)
    rng = np.random.default_rng(seed); ti = rng.choice(nt, n, p=area / area.sum())
    b = rng.random((n, 2)); fl = b.sum(1) > 1; b[fl] = 1 - b[fl]; w = np.c_[1 - b.sum(1), b]
    pos = np.einsum('nk,nkc->nc', w, A[ti]); nrm = cr[ti] / (np.linalg.norm(cr[ti], axis=1)[:, None] + 1e-12)
    if not colours: return pos, nrm
    img = base_image(ob); col = np.full((n, 3), 0.5)
    if img is not None and me.uv_layers.active:
        small = img.copy(); small.scale(tex, tex); px = np.empty(tex * tex * 4, np.float32); small.pixels.foreach_get(px); px = px.reshape(tex, tex, 4); bpy.data.images.remove(small)
        tl = np.empty(nt * 3, np.int32); lt.foreach_get('loops', tl); uv = np.empty(len(me.loops) * 2, np.float32); me.uv_layers.active.data.foreach_get('uv', uv); uv = uv.reshape(-1, 2)
        st = np.einsum('nk,nkc->nc', w, uv[tl.reshape(-1, 3)][ti])
        x = np.clip((st[:, 0] % 1.0) * tex, 0, tex - 1).astype(int); y = np.clip((st[:, 1] % 1.0) * tex, 0, tex - 1).astype(int); col = px[y, x, :3].astype(np.float64)
    return pos, nrm, col


# ------------------------------------------------------------------ distances and "inside"
def signed(bvh, co, idx=None):
    """signed distance of points to a closed surface (+ outside) and the surface normals there"""
    idx = range(len(co)) if idx is None else idx; d = np.full(len(idx), 9.0); nrm = np.zeros((len(idx), 3))
    for j, i in enumerate(idx):
        loc, no, _, dist = bvh.find_nearest((co[i, 0], co[i, 1], co[i, 2]))
        if loc is None: continue
        s = (co[i, 0] - loc.x) * no.x + (co[i, 1] - loc.y) * no.y + (co[i, 2] - loc.z) * no.z
        d[j] = dist if s >= 0 else -dist; nrm[j] = (no.x, no.y, no.z)
    return d, nrm


def really_inside(bvh, pts):
    """inside = rays to three sides each cross the surface an odd number of times (the sign of the nearest normal lies next to open rims)"""
    out = np.zeros(len(pts), bool)
    for j, p in enumerate(pts):
        odd = 0
        for dr in ((1, 0.013, 0.007), (-1, 0.011, -0.006), (0.009, 1, 0.012)):
            o = Vector(p); d = Vector(dr).normalized(); hits = 0
            for _ in range(40):
                loc, no, idx, dist = bvh.ray_cast(o, d)
                if loc is None: break
                hits += 1; o = loc + d * 1e-4
            odd += hits % 2
        out[j] = odd >= 2
    return out


def inside_count(bvh, pts, size, tol=0.004):
    """how many points are really inside a surface (deeper than tol*size) and the deepest depth in units of size"""
    d, _ = signed(bvh, pts); cand = np.where(d < -tol * size)[0]
    if not len(cand): return 0, 0.0
    ins = really_inside(bvh, pts[cand]); return int(ins.sum()), (float(-d[cand][ins].min()) / size if ins.any() else 0.0)


def nearest_dist(bvh, pts):
    out = np.zeros(len(pts))
    for j, p in enumerate(pts):
        loc, no, i, dist = bvh.find_nearest((p[0], p[1], p[2])); out[j] = dist if loc is not None else 9.0
    return out


# ------------------------------------------------------------------ fitting
def soft_fit(ob, base_bvh, size, clear=0.005, cell=0.012, relax=1.6, iters=14, stride=1, exact=0, weight=None, max_move=9.0, edges=False):
    """Scripted Grab brush. Where the base (body, head) comes through `ob` or is closer than clear*size, `ob` is pulled out along the
    base normal. Raw pushes are only accumulated; what is applied is their blurred sum read trilinearly, so the part moves in broad soft
    patches and keeps its relief (a per-vertex push printed the body's folds into the armour and left steps). Only `ob` changes: clothes
    are fitted to the body, never the body to the clothes. weight: per-vertex share of the pull (0 = this vertex stays).
    edges=True: the middles of the edges are tested too and push both ends of their edge. On light meshes (faces of 2-3 cm) every
    vertex can be outside while a face between them cuts through the base: use it wherever two light parts cross in plain view.
    Returns (points inside before, after)."""
    co = V(ob); n = len(co); C = clear * size; h = cell * size
    EV = None
    if edges:
        me_ = ob.data; EV = np.empty(len(me_.edges) * 2, np.int32); me_.edges.foreach_get('vertices', EV); EV = EV.reshape(-1, 2)
    mn = co.min(0) - 3 * h; shape = tuple(((co.max(0) + 3 * h - mn) / h).astype(int) + 2)

    def box(a):
        for ax in range(3): a = (np.roll(a, 1, ax) + a + np.roll(a, -1, ax) + np.roll(a, 2, ax) + np.roll(a, -2, ax)) / 5
        return a
    co0 = co.copy(); D = np.zeros_like(co); g = ((co0 - mn) / h).astype(int); gi = (g[:, 0], g[:, 1], g[:, 2])
    W = np.zeros(shape); np.add.at(W, gi, 1.0)
    for _ in range(2): W = box(W)
    W = np.maximum(W, 1e-6)[..., None]; q = (co0 - mn) / h - 0.5; i0 = np.floor(q).astype(int); t = q - i0

    def sample(F):
        out = np.zeros_like(co0)
        for dx in (0, 1):
            for dy in (0, 1):
                for dz in (0, 1):
                    w = (t[:, 0] if dx else 1 - t[:, 0]) * (t[:, 1] if dy else 1 - t[:, 1]) * (t[:, 2] if dz else 1 - t[:, 2])
                    out += F[i0[:, 0] + dx, i0[:, 1] + dy, i0[:, 2] + dz] * w[:, None]
        return out
    near = np.arange(0, n, stride); first = None
    wv = np.ones(n) if weight is None else np.asarray(weight, float)
    near = near[wv[near] > 0.5]
    for it in range(iters):
        if not len(near): break
        d, nrm = signed(base_bvh, co, near)
        if first is None: first = int((d < 0).sum()) * stride
        if it == 0: keep = d < 0.06 * size; near, d, nrm = near[keep], d[keep], nrm[keep]
        need = (d < C) & (d > -0.1 * size)          # deeper than that = the nearest normal lies (open rims, far points), not an overlap
        em_need = False
        if EV is not None:
            if it == 0: EV = EV[(wv[EV[:, 0]] > 0.5) & (wv[EV[:, 1]] > 0.5)]
            mid = (co[EV[:, 0]] + co[EV[:, 1]]) / 2; dm, nm = signed(base_bvh, mid)
            if it == 0: kp = dm < 0.06 * size; EV, mid, dm, nm = EV[kp], mid[kp], dm[kp], nm[kp]
            mn_ = (dm < C) & (dm > -0.1 * size); em_need = bool(mn_.any())
            if em_need:
                push = nm[mn_] * (C - dm[mn_])[:, None] * relax
                np.add.at(D, EV[mn_, 0], push); np.add.at(D, EV[mn_, 1], push)
        if not need.any() and not em_need: break
        D[near[need]] += nrm[need] * (C - d[need])[:, None] * relax * stride
        ln = np.linalg.norm(D, axis=1); cap = max_move * size          # a point squeezed between two pieces is pushed back and forth:
        D *= np.minimum(1.0, cap / np.maximum(ln, 1e-12))[:, None]      # without a cap the pushes add up and the part flies away
        S = np.zeros(shape + (3,)); np.add.at(S, gi, D)
        for _ in range(2): S = np.stack([box(S[..., k]) for k in range(3)], -1)
        co[:] = co0 + sample(S / W) * wv[:, None]
    d, nrm = signed(base_bvh, co, near) if len(near) else (np.zeros(0), None)
    if exact and 0 < (d < 0).sum() <= exact:          # a few stragglers (thin tips deep inside): put on the surface one by one
        for _ in range(4):
            bad = np.where((d < 0.3 * C) & (d > -0.1 * size))[0]
            if len(bad):                  # only points that are truly inside (or just too close). The ray test is slow, so it runs only
                keep = d[bad] > 0         # for points the normal calls inside: with thousands of points lying close to a surface
                neg = ~keep               # (hair on a hood) testing them all took minutes
                if neg.any(): keep[neg] = really_inside(base_bvh, co[near[bad[neg]]])
                bad = bad[keep]
            if not len(bad): break
            co[near[bad]] += nrm[bad] * np.minimum(0.6 * C - d[bad], 6 * C)[:, None]; d, nrm = signed(base_bvh, co, near)
    setV(ob, co)
    return (first or 0), int(((d < 0) & (d > -0.1 * size)).sum()) * stride


def eject(ob, base_bvh, size, tol=0.004, clearance=0.003, weight=None, rounds=3):
    """The last few points that are really inside a surface (the same test the gate counts with) are carried out THROUGH THE NEAREST
    SURFACE POINT and a little beyond. It does not rely on the sign of the normal (which lies at thin edges and rims: soft_fit then sees
    such a point as outside and leaves it). Only for stragglers: it moves single vertices, so use it after soft_fit. Returns how many are left."""
    co = V(ob); idx = np.arange(len(co)) if weight is None else np.where(np.asarray(weight) > 0.5)[0]; left = 0
    for _ in range(rounds):
        if not len(idx): break
        d, _ = signed(base_bvh, co, idx); cand = idx[d < -tol * size]
        if not len(cand): left = 0; break
        ins = cand[really_inside(base_bvh, co[cand])]; left = len(ins)
        if not left: break
        for i in ins:
            loc, no, _, dist = base_bvh.find_nearest((co[i, 0], co[i, 1], co[i, 2])); v = np.array(loc) - co[i]; n = np.linalg.norm(v)
            if n > 1e-9: co[i] = np.array(loc) + v / n * clearance * size
    setV(ob, co); return left


def hug(ob, base_bvh, size, gap=0.0015, reach=0.03, weight=None, iters=3):
    """A band (waistband, cuff, collar) is pressed ONTO the body: its points that stand further than gap*size from the surface (but
    within reach*size) are moved to the surface along its normal. soft_fit only pushes out; this closes what is left open.
    Use it on the band only (weight), never on a whole skirt or cloak: it prints the body's shape into whatever it moves."""
    co = V(ob); wv = np.ones(len(co)) if weight is None else np.asarray(weight, float); idx = np.where(wv > 0.5)[0]
    for _ in range(iters):
        if not len(idx): break
        d, nrm = signed(base_bvh, co, idx); need = (d > gap * size) & (d < reach * size)
        if not need.any(): break
        co[idx[need]] -= nrm[need] * (d[need] - gap * size)[:, None] * 0.9
    setV(ob, co)


def ring_fit(ob, base_pts, cx, cy, z0, z1, size, thick=None, fade=None, sectors=72, limit=0.05):
    """A band (waistband, cuff, collar ring) is RIGID in section: it may only move radially, sector by sector around the vertical axis
    (cx, cy), so that its OUTER wall stands `thick` metres off the body between z0 and z1 (thick=None: the thickness it has now, on
    average). Below z0 the shift fades out over `fade` metres. Replaces soft_fit + hug on bands.
    Why the outer wall: a generated skirt is a closed solid, under the rim its inner side runs inwards like a bowl (down to 0.4 of
    the radius). That bowl sat inside the waist; soft_fit pushed it out and hug() pressed it flat: the steel ring came out as a torn
    fringe under the belt (dense core, 24.11). The inner side says nothing about the size of the ring - cut it off with cut_inside().
    A per-vertex push is for cloth; anything that is a ring, a plate or a rim keeps its section and gets one smooth field.
    base_pts: surface points of what the band sits on, already limited to the torso or limb (no hands hanging nearby).
    Returns (thickness used, largest outward shift, largest inward shift) in metres."""
    co = V(ob); fade = 2.0 * (z1 - z0) if fade is None else fade
    th = np.arctan2(co[:, 1] - cy, co[:, 0] - cx); r = np.hypot(co[:, 0] - cx, co[:, 1] - cy)
    sb = base_pts[(base_pts[:, 2] >= z0) & (base_pts[:, 2] <= z1)]
    key = lambda t: ((t + np.pi) / (2 * np.pi) * sectors).astype(int) % sectors
    Rb = np.zeros(sectors); np.maximum.at(Rb, key(np.arctan2(sb[:, 1] - cy, sb[:, 0] - cx)), np.hypot(sb[:, 0] - cx, sb[:, 1] - cy))
    band = (co[:, 2] >= z0) & (co[:, 2] <= z1 + 1e-6)
    Ro = np.zeros(sectors); np.maximum.at(Ro, key(th[band]), r[band])
    ok = (Ro > 0) & (Rb > 0)
    if not ok.any(): return 0.0, 0.0, 0.0
    if thick is None: thick = float(np.clip(np.median((Ro - Rb)[ok]), 0.003 * size, 0.012 * size))
    idx = np.arange(sectors); need = np.interp(idx, idx[ok], (Rb + thick - Ro)[ok], period=sectors)
    for _ in range(3): need = (np.roll(need, 1) + need + np.roll(need, -1)) / 3        # smooth round the ring
    need = np.clip(need, -limit * size, limit * size)
    centres = (idx + 0.5) / sectors * 2 * np.pi - np.pi
    sh = np.interp(th, centres, need, period=2 * np.pi)
    w = np.clip((co[:, 2] - (z0 - fade)) / max(fade, 1e-9), 0, 1); w = w * w * (3 - 2 * w)
    k = (r + sh * w) / np.maximum(r, 1e-9)
    co[:, 0] = cx + (co[:, 0] - cx) * k; co[:, 1] = cy + (co[:, 1] - cy) * k; setV(ob, co)
    return thick, float(max(need.max(), 0.0)), float(max(-need.min(), 0.0))


def facing_axis(ob, cx, cy, limit=0.15):
    """bool per vertex: its normal looks towards the vertical axis (cx, cy) - the inner side of a skirt, a sleeve, a hood"""
    me = ob.data; n = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('normal', n); n = n.reshape(-1, 3)
    n = n @ np.array(ob.matrix_world)[:3, :3].T; co = V(ob); rx, ry = co[:, 0] - cx, co[:, 1] - cy; rl = np.maximum(np.hypot(rx, ry), 1e-9)
    return (n[:, 0] * rx + n[:, 1] * ry) / rl < limit


def facing_line(ob, a, b, limit=0.15):
    """bool per vertex: its normal looks towards the line a-b (the inner side of a bracer or a greave around its limb)"""
    me = ob.data; n = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('normal', n); n = n.reshape(-1, 3)
    n = n @ np.array(ob.matrix_world)[:3, :3].T; a = np.array(a, float); ax = np.array(b, float) - a; ax /= np.linalg.norm(ax)
    rel = V(ob) - a; rad = rel - np.outer(rel @ ax, ax); rad /= np.maximum(np.linalg.norm(rad, axis=1), 1e-9)[:, None]
    return (n * rad).sum(1) < limit


def hide_under(body, zones, group='under_armour'):
    """The body under CLOSED rigid armour (bracer, greave with boot) is hidden, not fought with: its vertices inside each zone go into
    a vertex group that a Mask modifier switches off. Rigid armour then never has to be dented to let the limb through, and skin can
    not poke through it in any pose. Nothing is deleted: remove the modifier (or the group) to get the whole body back for another
    outfit. zone: dict(a=, b= ends of the limb axis, t0=, t1= shares of its length that are covered, radius=, foot=(sign of x, z)
    to take also everything of that side below z). Returns the number of hidden vertices."""
    co = V(body); hid = np.zeros(len(co), bool)
    for z in zones:
        a = np.array(z['a'], float); ax = np.array(z['b'], float) - a; L = np.linalg.norm(ax); ax /= L
        rel = co - a; t = rel @ ax / L; rad = np.linalg.norm(rel - np.outer(rel @ ax, ax), axis=1)
        hid |= (t > z['t0']) & (t < z['t1']) & (rad < z['radius'])
        if z.get('foot'): sg, zz = z['foot']; hid |= (co[:, 0] * sg > 0) & (co[:, 2] < zz) & (t < z['t1'])
    vg = body.vertex_groups.get(group) or body.vertex_groups.new(name=group)
    idx = np.where(hid)[0].tolist()
    if idx: vg.add(idx, 1.0, 'REPLACE')
    if not any(m.type == 'MASK' and m.vertex_group == group for m in body.modifiers):
        m = body.modifiers.new('hide ' + group, 'MASK'); m.vertex_group = group; m.invert_vertex_group = True
    return int(hid.sum())


def cut_inside(ob, base_bvh, size, depth=0.0006, weight=None):
    """Deletes the part of `ob` that lies inside the base deeper than depth*size: nobody can see it, and every later fit would try to
    drag it out through the surface (see ring_fit). Only faces with ALL corners inside go, so the cut line itself stays under the
    surface. weight: bool per vertex - where cutting is allowed. Give it ALWAYS for cloth: cut only the inner side (facing_axis) and
    the rigid band. Cutting everything that is inside removed the back of the skirt where the buttocks stand out further than the
    cloth - an outer side that is inside the body has to be pushed out (soft_fit), not cut. Returns the number of faces removed."""
    co = V(ob); d, _ = signed(base_bvh, co); ins = (d < -depth * size) & (d > -0.2 * size)
    if weight is not None: ins &= np.asarray(weight, bool)
    cand = np.where(ins)[0]
    if len(cand): ins[cand] = really_inside(base_bvh, co[cand]) if len(cand) < 40000 else True
    bm = bmesh.new(); bm.from_mesh(ob.data); bm.verts.ensure_lookup_table()
    dead = [f for f in bm.faces if all(ins[v.index] for v in f.verts)]; n = len(dead)
    if n:
        bmesh.ops.delete(bm, geom=dead, context='FACES')
        loose = [v for v in bm.verts if not v.link_faces]
        if loose: bmesh.ops.delete(bm, geom=loose, context='VERTS')
        bm.to_mesh(ob.data); ob.data.update()
    bm.free(); return n


def press_under(ob, base_bvh, armour_bvh, size, clear=0.003, reach=0.15, slope=10):
    """Cloth that lies UNDER rigid armour (a cowl or a cloak under the pauldrons) is pressed down between the body and the armour.
    For every cloth point: the nearest body point and the way out from it; a ray from there outwards that meets the armour within
    reach*size means the point is under that armour, and if it stands further out than the armour's underside it is brought in to
    just below it (never closer to the body than clear*size). The amount is then spread to the neighbours along the mesh edges
    (`slope` rounds, each passing on 85 %), so the cloth slopes down under the armour's edge instead of stepping. What still ends up
    inside the armour is cut afterwards (cut_inside with the armour): it is hidden there. Cutting alone (the old way) left the cloth
    standing OVER the armour round its edges, and the pauldron looked pushed through the cowl. Returns the number of points pressed."""
    co = V(ob); n = len(co); dlt = np.zeros(n); dirs = np.zeros((n, 3)); dv = np.zeros(n)
    for i in range(n):
        loc, no, _, dist = base_bvh.find_nearest((co[i, 0], co[i, 1], co[i, 2]))
        if loc is None or dist > reach * size: continue
        v = Vector(tuple(co[i])) - loc
        d = v.normalized() if v.length > 1e-6 and v.dot(no) > 0 else no.normalized()
        hit = armour_bvh.ray_cast(loc + d * 0.0005 * size, d, reach * size)
        dirs[i] = d; dv[i] = dist if v.dot(no) > 0 else 0.0
        if hit[0] is None: continue
        t = (hit[0] - loc).length; want = max(t - 0.003 * size, clear * size)
        if dv[i] > want: dlt[i] = dv[i] - want
    me = ob.data; ev = np.empty(len(me.edges) * 2, np.int32); me.edges.foreach_get('vertices', ev); ev = ev.reshape(-1, 2)
    hit_n = int((dlt > 0).sum())
    for _ in range(slope):
        nb = np.zeros(n); np.maximum.at(nb, ev[:, 0], dlt[ev[:, 1]]); np.maximum.at(nb, ev[:, 1], dlt[ev[:, 0]])
        dlt = np.maximum(dlt, 0.85 * nb)
    dlt = np.minimum(dlt, np.maximum(dv - clear * size, 0.0))
    co -= dirs * dlt[:, None]; setV(ob, co); return hit_n


def ray_fit(ob, bvhs, centre, size, clear=0.004, cell=0.03, iters=4, weight=None, reach=0.6):
    """A cowl or collar that was generated for another figure is carried out of the body ALONG RAYS FROM ONE POINT (`centre`, inside
    the neck): a point of it that is inside one of `bvhs` (odd number of crossings outwards) goes to where that ray leaves it, plus
    clear*size. The moves are blurred on a grid (as in soft_fit), so both sides of the cloth shell and their neighbours move together.
    soft_fit pushes along the nearest normal: at the neck and the shoulders the normals of the neck, the shoulder top and the head
    point every way, the cowl was pushed apart in different directions, crumpled and then torn by the cuts. Rays from one point never
    cross: the cloth keeps its folds and only grows. weight: share of the move per vertex (0 = stays, e.g. the part round the head).
    Returns (points inside before, after)."""
    co = V(ob); n = len(co); C = np.array(centre, float); h = cell * size; wv = np.ones(n) if weight is None else np.asarray(weight, float)
    mn = co.min(0) - 3 * h; shape = tuple(((co.max(0) + 3 * h - mn) / h).astype(int) + 2)

    def box(a):
        for ax in range(3): a = (np.roll(a, 1, ax) + a + np.roll(a, -1, ax) + np.roll(a, 2, ax) + np.roll(a, -2, ax)) / 5
        return a
    co0 = co.copy(); g = ((co0 - mn) / h).astype(int); gi = (g[:, 0], g[:, 1], g[:, 2]); W = np.zeros(shape); np.add.at(W, gi, 1.0)
    for _ in range(2): W = box(W)
    W = np.maximum(W, 1e-6)[..., None]; q = (co0 - mn) / h - 0.5; i0 = np.floor(q).astype(int); t = q - i0

    def sample(Fd):
        out = np.zeros_like(co0)
        for dx in (0, 1):
            for dy in (0, 1):
                for dz in (0, 1):
                    w = (t[:, 0] if dx else 1 - t[:, 0]) * (t[:, 1] if dy else 1 - t[:, 1]) * (t[:, 2] if dz else 1 - t[:, 2])
                    out += Fd[i0[:, 0] + dx, i0[:, 1] + dy, i0[:, 2] + dz] * w[:, None]
        return out

    def push_of(co):
        P = np.zeros_like(co); cnt = 0
        for i in np.where(wv > 0.01)[0]:
            v = Vector(tuple(co[i])); d = v - Vector(tuple(C)); L = d.length
            if L < 1e-6: continue
            d /= L; best = 0.0
            for b in bvhs:
                o = v; hits = []; 
                for _ in range(12):
                    loc, no, idx, dist = b.ray_cast(o, d, reach * size)
                    if loc is None: break
                    hits.append((loc - v).length); o = loc + d * 1e-4
                if len(hits) % 2 == 1: best = max(best, hits[0] + clear * size)
            if best > 0: P[i] = np.array(d) * best; cnt += 1
        return P, cnt
    D = np.zeros_like(co); first = None
    for it in range(iters):
        P, cnt = push_of(co)
        if first is None: first = cnt
        if not cnt: break
        D += P * 1.3; S = np.zeros(shape + (3,)); np.add.at(S, gi, D)
        for _ in range(2): S = np.stack([box(S[..., k]) for k in range(3)], -1)
        co[:] = co0 + sample(S / W) * wv[:, None]
    P, cnt = push_of(co)
    if cnt: co += P * wv[:, None]        # the last few one by one
    setV(ob, co); return (first or 0), push_of(co)[1]


def tuck_inside(ob, shell_bvh, centre, size, margin=0.012, cell=0.03, weight=None, iters=3, axial=False, edges=False):
    """The opposite of soft_fit, for soft things UNDER a shell (hair under a hood or helmet, cloth under armour): every point of `ob`
    that sticks out through the shell is pulled back towards `centre` until it is margin*size inside it. The pulls are blurred on a grid
    (as in soft_fit), so the hair is pressed down as a whole and keeps its locks. Pushing the shell out instead bloats it and still
    leaves the deep locks showing through. Returns the number of points that stuck out before and after.
    axial=True: the pull is horizontal, towards the vertical line through `centre` (for things lying on a neck, chest or limb:
    cloth of a hood under the locks that lie over it)."""
    co = V(ob); n = len(co); c0 = np.asarray(centre, float); h = cell * size; M_ = margin * size
    wv = np.ones(n) if weight is None else np.asarray(weight, float); idx = np.where(wv > 0.5)[0]
    EV = None
    if edges:          # the middles of the edges are tested too (see soft_fit): they pull both ends of their edge
        EV = np.empty(len(ob.data.edges) * 2, np.int32); ob.data.edges.foreach_get('vertices', EV); EV = EV.reshape(-1, 2); EV = EV[(wv[EV[:, 0]] > 0.5) & (wv[EV[:, 1]] > 0.5)]

    def pull(p):
        c = np.array((c0[0], c0[1], p[2])) if axial else c0
        d = p - c; L = float(np.linalg.norm(d))
        if L < 1e-9: return None, False
        loc, no, _, dist = shell_bvh.ray_cast(Vector(c), Vector(d / L), 10.0)
        if loc is None or L <= dist - M_: return None, False
        return d / L * ((dist - M_) - L), L > dist

    def out_vec(co):
        D = np.zeros_like(co); cnt = 0
        for i in idx:
            v, out = pull(co[i])
            if v is not None: D[i] = v; cnt += out
        if EV is not None:
            for a, b in EV:
                v, out = pull((co[a] + co[b]) / 2)
                if v is None: continue
                cnt += out
                for k in (a, b):
                    if v @ v > D[k] @ D[k]: D[k] = v
        return D, cnt
    first = None
    for _ in range(iters):
        D, cnt = out_vec(co)
        if first is None: first = cnt
        if not np.abs(D).any(): break
        mn = co.min(0) - 3 * h; shape = tuple(((co.max(0) + 3 * h - mn) / h).astype(int) + 2); g = ((co - mn) / h).astype(int); gi = (g[:, 0], g[:, 1], g[:, 2])
        S = np.zeros(shape + (3,)); Wt = np.zeros(shape); np.add.at(S, gi, D); np.add.at(Wt, gi, 1.0)
        def box(a):
            for ax in range(3): a = (np.roll(a, 1, ax) + a + np.roll(a, -1, ax)) / 3
            return a
        for _ in range(2): S = np.stack([box(S[..., k]) for k in range(3)], -1); Wt = box(Wt)
        blurred = (S / np.maximum(Wt, 1e-6)[..., None])[gi]          # the neighbours follow, fading with the share of points pulled nearby
        need = (np.abs(D).sum(1) > 0)[:, None]
        co = co + np.where(need, D, blurred) * wv[:, None]
    setV(ob, co); _, last = out_vec(co)
    return first or 0, last


def mirror_x(ob, name):
    """left/right twin: vertices reflected in x, faces turned back outwards, stored custom normals dropped"""
    c = ob.copy(); c.data = ob.data.copy(); c.name = name; c.data.name = name; bpy.context.scene.collection.objects.link(c)
    bm = bmesh.new(); bm.from_mesh(c.data)
    for v in bm.verts: v.co.x = -v.co.x
    bmesh.ops.reverse_faces(bm, faces=bm.faces); bm.normal_update(); bm.to_mesh(c.data); bm.free()
    bpy.ops.object.select_all(action='DESELECT'); c.select_set(True); bpy.context.view_layer.objects.active = c
    if c.data.has_custom_normals: bpy.ops.mesh.customdata_custom_splitnormals_clear()
    for q in c.data.polygons: q.use_smooth = True
    for k in list(c.keys()): c[k] = ob[k]
    return c


def clean_cut(ob, size, min_faces=24, weld=0.0012):
    """After faces were cut out of a part: weld the slivers the cut left (vertices closer than weld*size), drop degenerate faces and
    delete the small torn-off scraps (islands of fewer than min_faces faces). Scraps show as ragged bits along the cut, and their tiny
    edges stretch wildly when the part bends. Returns (faces removed, scraps removed)."""
    bm = bmesh.new(); bm.from_mesh(ob.data); n0 = len(bm.faces)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld * size); bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-5)
    bm.faces.ensure_lookup_table(); seen = set(); scraps = 0; kill = []
    for f in bm.faces:
        if f.index in seen: continue
        isl = [f]; seen.add(f.index); i = 0
        while i < len(isl):
            for e in isl[i].edges:
                for g in e.link_faces:
                    if g.index not in seen: seen.add(g.index); isl.append(g)
            i += 1
        if len(isl) < min_faces: kill += isl; scraps += 1
    if kill: bmesh.ops.delete(bm, geom=kill, context='FACES')
    loose = [v for v in bm.verts if not v.link_faces]
    if loose: bmesh.ops.delete(bm, geom=loose, context='VERTS')
    n1 = len(bm.faces); bm.to_mesh(ob.data); bm.free(); ob.data.update()
    for p in ob.data.polygons: p.use_smooth = True
    return n0 - n1, scraps


def align_dirs(a, b):
    """rotation matrix (4x4) turning direction a into direction b the shortest way"""
    return Vector(a).normalized().rotation_difference(Vector(b).normalized()).to_matrix().to_4x4()


def fit_tube(ob, limb_pts, p0, p1, H, ease=(0.004, 0.007), squeeze=(0.85, 1.25), step=0.01, outer=None):
    """A hollow piece (greave, bracer, boot shaft, sleeve) is fitted slice by slice around a limb that runs from p0 to p1:
    every closed ring of the piece is centred on the limb and scaled so its inside clears the limb by `ease` (x H, tight at p0, looser at
    p1); the per-slice factors are smoothed so there are no steps. Slices where the piece is not a closed ring (a foot, a cuff) follow the
    nearest ring. Returns the scale factors along the limb.
    outer=(t0, t1): fit by the OUTER wall instead - in every one of 16 directions round the limb the outside of the piece must stand
    t (x H, t0 at p0 .. t1 at p1) off the limb. For generated armour: its walls are thick and its inner side says little about its
    size (a bracer fitted by the inner wall hit the scale limit and the forearm still came through the cuff). The inner side
    that lands inside the limb is then cut off (cut_inside) and the limb under the piece hidden (hide_under)."""
    a = np.array(p0, float); b = np.array(p1, float); L = np.linalg.norm(b - a); ax = (b - a) / L
    up = np.array((0, -1.0, 0)) if abs(ax[1]) < 0.9 else np.array((1.0, 0, 0)); e1 = np.cross(ax, up); e1 /= np.linalg.norm(e1); e2 = np.cross(ax, e1)
    co = V(ob); rel = co - a; u = rel @ ax; cv = np.c_[rel @ e1, rel @ e2]
    lr = limb_pts - a; lu = lr @ ax; lv = np.c_[lr @ e1, lr @ e2]; keep = np.linalg.norm(lv, axis=1) < 0.12 * H; lu, lv = lu[keep], lv[keep]
    ST = step * H; rows = []; last = None
    for z0 in np.arange(u.min(), u.max() + ST, ST):
        q = cv[(u >= z0) & (u < z0 + ST)]; bq = lv[(lu >= z0) & (lu < z0 + ST)]; ok = len(q) >= 24 and len(bq) >= 12
        if ok:
            bc = (np.percentile(bq, 1, 0) + np.percentile(bq, 99, 0)) / 2; bh = (np.percentile(bq, 99, 0) - np.percentile(bq, 1, 0)) / 2
            sec = np.bincount(((np.degrees(np.arctan2(q[:, 0] - bc[0], q[:, 1] - bc[1])) + 382.5) % 360 // 45).astype(int), minlength=8)
            ok = sec.min() >= 3                                             # a closed ring around the limb
        if ok:
            gc = (np.percentile(q, 2, 0) + np.percentile(q, 98, 0)) / 2; r_in = np.array([np.abs(q[:, k] - bc[k])[np.abs(q[:, 1 - k] - bc[1 - k]) < 0.5 * bh[1 - k] + 1e-6].min() if (np.abs(q[:, 1 - k] - bc[1 - k]) < 0.5 * bh[1 - k] + 1e-6).any() else bh[k] for k in (0, 1)])
            f_ = np.clip((z0 - u.min()) / max(L, 1e-6), 0, 1); c = (ease[0] + (ease[1] - ease[0]) * f_) * H
            f = float(np.clip(max((bh[0] + c) / max(r_in[0], 1e-6), (bh[1] + c) / max(r_in[1], 1e-6)), squeeze[0], squeeze[1]))
            if outer is not None:
                # Where the piece sits on the limb is chosen so that it needs the LEAST scaling: a knee plate or a wing on one side
                # shifts the box centre of the slice, the cuff then stood off the thigh by 3 cm at the back ("a bucket").
                tk = (outer[0] + (outer[1] - outer[0]) * f_) * H; S16 = 16
                kb = ((np.arctan2(bq[:, 1] - bc[1], bq[:, 0] - bc[0]) + np.pi) / (2 * np.pi) * S16).astype(int) % S16
                Rl = np.zeros(S16); np.maximum.at(Rl, kb, np.hypot(bq[:, 0] - bc[0], bq[:, 1] - bc[1]))
                best = None; g_ = np.arange(-0.02, 0.0201, 0.005) * H
                for ox in g_:
                    for oy in g_:
                        cx_, cy_ = gc[0] + ox, gc[1] + oy
                        kq = ((np.arctan2(q[:, 1] - cy_, q[:, 0] - cx_) + np.pi) / (2 * np.pi) * S16).astype(int) % S16
                        Ro = np.zeros(S16); np.maximum.at(Ro, kq, np.hypot(q[:, 0] - cx_, q[:, 1] - cy_))
                        okk = (Ro > 0) & (Rl > 0)
                        if okk.sum() < 12: continue
                        fc = float(((Rl + tk) / np.maximum(Ro, 1e-6))[okk].max())
                        if best is None or fc < best[0]: best = (fc, cx_, cy_)
                if best: f = float(np.clip(best[0], squeeze[0], squeeze[1])); gc = np.array((best[1], best[2]))
            last = [f, gc[0], gc[1], bc[0], bc[1]]
        if last: rows.append([z0 + ST / 2] + last)
    if not rows: return None
    r = np.array(rows); k = np.ones(7) / 7
    first_ok = r[0]
    if outer is not None and len(r) > 2: r[:, 1] = np.maximum(r[:, 1], np.maximum(np.r_[r[1:, 1], r[-1, 1]], np.r_[r[0, 1], r[:-1, 1]]))   # never less than a neighbour needs
    for j in range(1, 6): r[:, j] = np.convolve(np.pad(r[:, j], 3, mode='edge'), k, mode='valid')
    f, g1, g2, t1, t2 = [np.interp(u, r[:, 0], r[:, j]) for j in range(1, 6)]
    nv = np.c_[t1 + (cv[:, 0] - g1) * f, t2 + (cv[:, 1] - g2) * f]
    setV(ob, a + u[:, None] * ax + nv[:, :1] * e1 + nv[:, 1:] * e2)
    return r[:, 1]


def rest_on(ob, base_pts, x0, x1, z0, z1, gap, step=0.02):
    """slides ob along +Y (backwards) or -Y until its front is `gap` behind the back surface of base_pts (the tightest height counts)"""
    p = V(ob); best = None
    for z in np.arange(z0, z1, step):
        a = p[(p[:, 2] >= z) & (p[:, 2] < z + step) & (p[:, 0] >= x0) & (p[:, 0] <= x1)]
        b = base_pts[(base_pts[:, 2] >= z) & (base_pts[:, 2] < z + step) & (base_pts[:, 0] >= x0) & (base_pts[:, 0] <= x1)]
        if len(a) > 10 and len(b) > 10:
            dd = float(np.percentile(a[:, 1], 1)) - float(np.percentile(b[:, 1], 99.5))
            if best is None or dd < best: best = dd
    if best is None: return None
    transform(ob, Matrix.Translation((0, gap - best, 0))); return best


def drape(ob, base_pts, H, gap=0.006, cell=0.008, wrap=0.22, sag=0.06, collar=0.03):
    """A generated cloak is a sheet with folds. It is laid on the figure the way cloth lies: on the shoulders and the upper back, then it
    hangs from the rear-most point above (it may fall back in only slowly) and its sides come a little forward round the body.
    The folds are kept: only the flat base of the sheet is replaced by the draped surface. base_pts: what the cloth lies on (torso, legs,
    the clothes on them; not the arms). The cloak must already face backwards (its outside towards +Y)."""
    U = base_pts / H; X0 = float(U[:, 0].min()) - 0.1; Z0 = 0.0; nx = int((float(U[:, 0].max()) + 0.1 - X0) / cell) + 1; nz = int(1.05 / cell)
    hb = np.full((nx, nz), -9.0); ix = ((U[:, 0] - X0) / cell).astype(int); iz = ((U[:, 2] - Z0) / cell).astype(int)
    ok = (ix >= 0) & (ix < nx) & (iz >= 0) & (iz < nz); np.maximum.at(hb, (ix[ok], iz[ok]), U[ok, 1])
    rows = []
    for k in range(nz):
        r = hb[:, k]; v = np.where(r > -5)[0]
        if len(v) < 3: rows.append(None); continue
        f = np.interp(np.arange(nx), v, r[v]); f[:v[0]] = r[v[0]] - wrap * (v[0] - np.arange(v[0])) * cell; f[v[-1] + 1:] = r[v[-1]] - wrap * (np.arange(v[-1] + 1, nx) - v[-1]) * cell
        rows.append(f)
    good = [k for k in range(nz) if rows[k] is not None]
    for k in range(nz):
        if rows[k] is None: rows[k] = rows[min(good, key=lambda g: abs(g - k))]
    hb = np.stack(rows, 1)

    def blur(a, n=2):
        for _ in range(n):
            for ax in (0, 1):
                q = np.pad(a, [(2, 2) if i == ax else (0, 0) for i in (0, 1)], mode='edge')
                a = sum(np.take(q, range(j, j + a.shape[ax]), axis=ax) for j in range(5)) / 5
        return a
    hb = blur(hb); D = hb + gap
    for k in range(nz - 2, -1, -1): D[:, k] = np.maximum(D[:, k], D[:, k + 1] - sag * cell)        # hanging: it falls back in only slowly
    D = np.maximum(blur(D, 1), hb + gap * 0.7)
    co = V(ob); zt = co[:, 2].max()
    mid = co[(np.abs(co[:, 0]) < 0.1 * H) & (co[:, 2] < zt - 0.1 * H) & (co[:, 2] > zt - 0.5 * H)]
    y0 = float(np.percentile(mid[:, 1], 2)) if len(mid) > 20 else float(co[:, 1].min())          # the flat inner base of the sheet
    fx = np.clip((co[:, 0] / H - X0) / cell - 0.5, 0, nx - 1.001); fz = np.clip((co[:, 2] / H - Z0) / cell - 0.5, 0, nz - 1.001)
    i0, k0 = fx.astype(int), fz.astype(int); tx, tz = fx - i0, fz - k0
    d = D[i0, k0] * (1 - tx) * (1 - tz) + D[i0 + 1, k0] * tx * (1 - tz) + D[i0, k0 + 1] * (1 - tx) * tz + D[i0 + 1, k0 + 1] * tx * tz
    rel = co[:, 1] - y0; top = np.clip((co[:, 2] - (zt - collar * H)) / (collar * H), 0, 1); rel = rel * (1 - 0.55 * top)
    co[:, 1] = rel + d * H; setV(ob, co)


# ------------------------------------------------------------------ acceptance: covered zones and what is seen
def covered_zone(body, part_bvh, reach, erode=2):
    """body vertices that the part covers: a ray from the vertex outward along its normal meets the part within `reach`;
    then the mask is shrunk by `erode` rings of neighbours (the rim of a piece of clothing may legitimately show skin)"""
    me = body.data; co = V(body); nrm = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('normal', nrm)
    m3 = np.array(body.matrix_world)[:3, :3]; nrm = nrm.reshape(-1, 3) @ m3.T; nrm /= np.linalg.norm(nrm, axis=1)[:, None] + 1e-12
    mask = np.zeros(len(co), bool)
    for i in range(len(co)):
        loc, no, idx, dist = part_bvh.ray_cast(Vector(co[i] + nrm[i] * 1e-4), Vector(nrm[i]), reach)
        mask[i] = loc is not None
    if erode:
        ev = np.empty(len(me.edges) * 2, np.int32); me.edges.foreach_get('vertices', ev); ev = ev.reshape(-1, 2)
        for _ in range(erode):
            bad = ~mask; kill = np.zeros_like(mask); kill[ev[bad[ev[:, 0]], 1]] = True; kill[ev[bad[ev[:, 1]], 0]] = True; mask &= ~kill
    return mask


def paint_zone(ob, mask, name='gate'):
    """marks vertices of `ob` (mask True = must NOT be seen) in a colour attribute read by hidden_pixels()"""
    me = ob.data; ca = me.color_attributes.get(name) or me.color_attributes.new(name, 'FLOAT_COLOR', 'POINT')
    col = np.zeros((len(me.vertices), 4), np.float32); col[:, 3] = 1; col[:, 1] = 0.6; col[:, 2] = 0.6
    col[mask] = (1, 0, 0, 1); ca.data.foreach_set('color', col.ravel()); me.color_attributes.active_color = ca
    return ca


def clear_gate_colours(obs):
    for o in obs:
        ca = o.data.color_attributes.get('gate')
        if ca: o.data.color_attributes.remove(ca)


VIEWS8 = [(y, 0) for y in range(0, 360, 45)]
VIEWS17 = [(y, e) for e in (0, 35) for y in range(0, 360, 45)] + [(0, 89)]


def hidden_pixels(scene, zone_ob, others, centre, radius, out=None, res=360, views=None, tag='gate', share=False):
    """Renders zone_ob (painted by paint_zone) with the others from several sides (orthographic) and counts the pixels of the forbidden
    zone that are seen. Returns {view: pixels}; with share=True {view: share of the zone seen}, the zone measured alone from the same view."""
    scene.render.engine = 'BLENDER_WORKBENCH'; sh = scene.display.shading
    keep = (sh.light, sh.color_type, sh.show_cavity, scene.render.resolution_x, scene.render.resolution_y, scene.render.filepath)
    sh.light = 'FLAT'; sh.color_type = 'VERTEX'; sh.show_cavity = False; sh.show_shadows = False
    for o in others:
        ca = o.data.color_attributes.get('gate') or o.data.color_attributes.new('gate', 'FLOAT_COLOR', 'POINT')
        c = np.zeros((len(o.data.vertices), 4), np.float32); c[:, 1] = 0.3; c[:, 2] = 0.9; c[:, 3] = 1; ca.data.foreach_set('color', c.ravel()); o.data.color_attributes.active_color = ca
    cd = bpy.data.cameras.new('gate'); cd.type = 'ORTHO'; cam = bpy.data.objects.new('gate', cd); scene.collection.objects.link(cam); old = scene.camera; scene.camera = cam
    cd.ortho_scale = radius * 2.3; scene.render.resolution_x = scene.render.resolution_y = res; scene.view_settings.view_transform = 'Standard'
    res_d = {}; c = Vector(centre); import tempfile
    tmp = (out or tempfile.gettempdir()).replace('\\', '/').rstrip('/') + '/'
    views = views or VIEWS17
    hidden_state = {o.name: o.hide_render for o in bpy.data.objects}

    def shot(f):
        scene.render.filepath = f; bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(f); px = np.empty(res * res * 4, np.float32); img.pixels.foreach_get(px); px = px.reshape(-1, 4); bpy.data.images.remove(img)
        return int(((px[:, 0] > 0.7) & (px[:, 1] < 0.3) & (px[:, 2] < 0.3)).sum())
    for yaw, el in views:
        r, p = math.radians(yaw), math.radians(el)
        cam.location = c + Vector((math.sin(r) * math.cos(p), -math.cos(r) * math.cos(p), math.sin(p))) * 20
        cam.rotation_euler = (c - cam.location).to_track_quat('-Z', 'Y').to_euler()
        f = f'{tmp}{tag}_{yaw:03d}_{el:02d}.png'; seen = shot(f); key = f'{yaw:03d}/{el:02d}'
        if share:
            for o in others: o.hide_render = True
            alone = shot(tmp + '_alone.png')
            for o in others: o.hide_render = hidden_state.get(o.name, False)
            res_d[key] = seen / alone if alone > 30 else 0.0
        else:
            res_d[key] = seen
        if not out or seen == 0:
            try: os.remove(f)
            except OSError: pass
    bpy.data.objects.remove(cam, do_unlink=True); scene.camera = old
    sh.light, sh.color_type, sh.show_cavity, scene.render.resolution_x, scene.render.resolution_y, scene.render.filepath = keep
    return res_d


# ------------------------------------------------------------------ check renders
def setup_look(scene, mode='tex'):
    scene.render.engine = 'BLENDER_WORKBENCH'; sh = scene.display.shading; sh.light = 'STUDIO'; sh.show_cavity = True; sh.show_shadows = False
    sh.show_specular_highlight = False; sh.show_backface_culling = False
    sh.color_type = 'TEXTURE' if mode == 'tex' else 'OBJECT'
    scene.view_settings.view_transform = 'Standard'          # AgX (the default) dulls saturated reds: colours were judged wrong because of it
    if not scene.world: scene.world = bpy.data.worlds.new('w')
    scene.world.color = (0.16, 0.17, 0.2)


def shot(scene, path, yaw, el, scale, centre, res):
    cam = scene.camera
    if cam is None or cam.name != 'check_cam':
        cd = bpy.data.cameras.new('check_cam'); cd.type = 'ORTHO'; cam = bpy.data.objects.new('check_cam', cd); scene.collection.objects.link(cam); scene.camera = cam
    cam.data.ortho_scale = scale; scene.render.resolution_x, scene.render.resolution_y = res
    a, b = math.radians(yaw), math.radians(el); c = Vector(centre)
    cam.location = c + Vector((math.sin(a) * math.cos(b), -math.cos(a) * math.cos(b), math.sin(b))) * 15; cam.rotation_euler = (c - cam.location).to_track_quat('-Z', 'Y').to_euler()
    scene.render.filepath = path; bpy.ops.render.render(write_still=True)


def turnaround(scene, out, tag, obs, H, xray_names=('body',), regions=('full', 'up', 'legs')):
    """8 directions, textured and x-ray (body bright green, the rest grey: green where something should be covered = a hole)"""
    REG = {'full': (1.12, 0.5, (520, 760)), 'up': (0.5, 0.80, (600, 600)), 'legs': (0.55, 0.26, (600, 600))}
    for o in obs: o.color = (0.1, 0.95, 0.2, 1) if o.name in xray_names else (0.62, 0.62, 0.66, 1)
    files = []
    if 'full' in regions:
        points = np.concatenate([V(o) for o in obs])
        radius = np.hypot(points[:,0],points[:,1]).max()
        scale = max(1.12*H, 2.12*radius*760/640, 2.12*np.abs(points[:,2]-.5*H).max())
        REG['full'] = (scale/H,.5,(640,760))
    for reg in regions:
        k, cz, res = REG[reg]
        for mode in ('tex', 'xray'):
            setup_look(scene, mode)
            for yaw in range(0, 360, 45):
                f = f'{out}{tag}_{reg}_{mode}_{yaw:03d}.png'; shot(scene, f, yaw, 0, H * k, (0, 0, H * cz), res); files.append(f)
    return files
