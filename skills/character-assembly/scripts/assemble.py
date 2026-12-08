# Assembly of a character from separately generated parts, driven by a spec (character.json), with an ACCEPTANCE GATE.
#   blender -b --factory-startup -P assemble.py -- <character.json> [part names to include ...]
# NOTHING IS FITTED TO THE DRAWING. Generated parts and a drawn sheet never share proportions (tried: the skirt had to be squashed 24%,
# the arms hung at another angle). The goal is a character that reads as ONE piece, so every part is placed by the ANATOMY OF THE
# GENERATED BODY: each role has one main anchor that must be exact (head: the neck; hair: the hairline; skirt: the waistband on the
# waist; greave/bracer: the limb's axis; pauldron: the shoulder joint; hood: the skull; cloak: the shoulders), sizes are given relative
# to the body, and the shape is then fitted to what lies under it. The sheet says only WHAT is worn; it is used for a side-by-side picture.
# Clothes are fitted to the body, never the body to the clothes. Nothing is shown before the gate prints PASS, and a PASS only means
# "nothing pokes through, floats or is missing": the renders are still judged by eye, in rounds.
# Roles: body, head, hair, wrap (skirt, belt, sash), shell (a piece between two heights, pulled out of the body), sleeve (greave,
# bracer, boot: follows a limb), rigid (pauldron, crown: keeps its shape), helmet (hood, helmet: over head and hair), drape (cloak),
# rest_on (quiver, sheath on the back), prop (weapon in a hand). Spec format: see references/spec.md.
import bpy, bmesh, sys, os, json, math, time
from contextlib import contextmanager
import numpy as np
from mathutils import Vector, Matrix
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fitlib as F, bodymarks as BM
from fitlib import V

argv = sys.argv[sys.argv.index('--') + 1:]
SPEC_PATH = os.path.abspath(argv[0]); SPEC = json.load(open(SPEC_PATH, encoding='utf8')); BASE = os.path.dirname(SPEC_PATH)
pth = lambda p: (p if os.path.isabs(p) else os.path.join(BASE, p)).replace('\\', '/')
OUT = pth(SPEC.get('out', 'assembly')).rstrip('/') + '/'; os.makedirs(OUT, exist_ok=True)
ONLY = set(argv[1:])
for o in list(bpy.data.objects): bpy.data.objects.remove(o, do_unlink=True)
sc = bpy.context.scene; sc.view_settings.view_transform = 'Standard'
REPORT, NOTES = [], []
import fabric_geometry as fabric
fabric_source = {}
fabric_placed = {}
fabric_steps = {}
fabric_trials = {}
HIDE = []          # zones of the body under closed rigid armour (filled by the parts, applied at the end)


def gate(part, name, ok, text):
    REPORT.append((part, name, bool(ok), text)); print(('PASS ' if ok else 'FAIL ') + f'[{part}] {name}: {text}')


def note(part, text):
    NOTES.append((part, text)); print(f'NOTE [{part}] {text}')


PARTS = [p for p in SPEC['parts'] if not ONLY or p['name'] in ONLY or p['role'] == 'body']
# dressing order, from the body outwards: every layer is fitted over everything already on. The cloak goes on before the hood
# (the hood's mantle lies over the cloak's collar; the other way round they fought at the neck and left points inside the body)
ORDER = ['body', 'head', 'wrap', 'shell', 'sleeve', 'rigid', 'garment', 'crown', 'hair', 'drape', 'helmet', 'rest_on', 'prop']
PARTS.sort(key=lambda p: ORDER.index(p['role']))
HF = float(SPEC.get('height', 1.8))
OBJ = {}                      # name -> object (mirrored twins too)


def is_fabric(ps):
    return ps.get('fabric', ps['role'] in ('drape', 'garment'))


def fabric_state(ob):
    bpy.context.view_layer.update()
    return fabric.snapshot(ob, bpy.context.evaluated_depsgraph_get(), sc.unit_settings.scale_length)


@contextmanager
def cloth_edit(ob, label):
    if not ob.get('check_fabric'):
        yield
        return
    from collar_fit import limit_new_crossings
    before = F.V(ob)
    reference = fabric_state(ob)
    yield
    trial = limit_new_crossings(ob, before, reference, fabric_state)
    fabric_trials.setdefault(ob.name, {})[label] = trial
    fabric_steps.setdefault(ob.name, {})[label] = fabric.measure(fabric_state(ob), fabric_placed[ob.name])


def load_part(ps, name=None):
    ob = F.load_glb(pth(ps['file']), name or ps['name'])
    if is_fabric(ps):
        fabric_source[ps['name']] = fabric.measure(fabric_state(ob))
    return ob


def tag(ob, ps, side=None):
    ob['check_fabric'] = bool(is_fabric(ps))
    ob['role'] = ps['role']; ob['part'] = ps['name']; ob['side'] = side or ps.get('side', 'C')
    if ps.get('bone'): ob['bone'] = ps['bone']
    if ps.get('cloth_anchor'): ob['cloth_anchor'] = ps['cloth_anchor']
    OBJ[ob.name] = ob


# ================================================================== body: the base everything is measured on
bs = PARTS[0]; assert bs['role'] == 'body', 'the spec needs a part with role "body"'
HEADLESS = bs.get('headless', True)
body = load_part(bs, 'body'); p = V(body)
# The head is sized by the BODY'S NECK (its neck as wide as the neck stump), or by "heads" (how many head heights tall the figure is:
# realistic 7.5, heroic 8-9) when the spec says so. The body is then scaled so that body + head together are `height` metres.
hps = next((q for q in PARTS if q['role'] == 'head'), None); HEAD0 = None
registered_body = bs.get('fit') == 'registered'
if registered_body:
    HB = float(np.ptp(p[:, 2]))
    if hps:
        hd = load_part(hps, 'head')
        fm, fbad = BM.face_marks(hd, hps.get('marks'))
        if hps.get('fit') == 'registered':
            hs = 1.0
        else:
            hs = (HF - HB) / (fm['top'] - fm['neck'])
        HEAD0 = (hd, fm, fbad, hs)
elif HEADLESS and hps:
    hd = load_part(hps, 'head'); fm, fbad = BM.face_marks(hd, hps.get('marks')); raw_h = float(np.ptp(p[:, 2]))
    topb = p[p[:, 2] > p[:, 2].max() - 0.012 * raw_h]; neck_raw = float(np.ptp(topb[:, 0])) / raw_h          # neck width / body model height
    chin_top = fm['top'] - (fm['mouth'] - 0.45 * fm['unit']); above = fm['top'] - fm['neck']                  # chin to crown; neck joint to crown
    if SPEC.get('heads'): hs = HF / float(SPEC['heads']) / chin_top; HB = HF - above * hs
    else:                  # hs * neck_w_head = neck_raw * HB and HB = HF - above * hs  ->  hs
        hs = neck_raw * HF / (fm['neck_w'] / hps.get('neck_k', 1.0) + neck_raw * above); HB = HF - above * hs
    hs *= hps.get('scale', 1.0); HB = HF - above * hs; HEAD0 = (hd, fm, fbad, hs)
else: HB = HF
if not registered_body:
    F.transform(body, Matrix.Scale(HB / float(np.ptp(p[:, 2])), 4) @ Matrix.Translation((0, 0, -p[:, 2].min())))
    p = V(body); top = p[p[:, 2] > p[:, 2].max() - 0.015 * HB] if HEADLESS else p
    F.transform(body, Matrix.Translation((-(top[:, 0].min() + top[:, 0].max()) / 2, -(top[:, 1].min() + top[:, 1].max()) / 2, 0)))
tag(body, bs)
M, bad = BM.body_marks(body, HEADLESS)
gate('body', 'body usable (A-pose, legs apart, symmetric, human proportions)', not bad, '; '.join(bad) or f'crotch {M["crotch"]:.3f}, armpits {M["armpit"]:.3f}, arms {M["arm_angle_R"]:.0f}/{M["arm_angle_L"]:.0f} degrees below horizontal')
SZ = HB if HEADLESS else 0.87 * HF                 # the size the fitting constants are tuned to (body without head)
NB = np.array(M['neck_base'])
note('body', f'figure {HF} m, body model {HB:.3f} m; waist {M["waist_w"]:.3f} m wide at {M["waist"]:.3f} m, hips {M["hip_w"]:.3f} m, shoulders {2 * M["shoulder_out"]:.3f} m')
BP, BN = F.surface_points(body, 200000); BBVH = F.tree(body)
EXTRA = {}                                            # head landmarks in world space, for hair and helmet
J2 = lambda k: (M[k + '_R'][2] + M[k + '_L'][2]) / 2
LEVELS = {'sole': 0.0, 'ankle': J2('ankle'), 'knee': J2('knee'), 'crotch': M['crotch'], 'hips': M['pelvis'][2], 'waist': M['waist'], 'chest': M['chest'],
          'armpit': M['armpit'], 'shoulder': J2('shoulder'), 'neck': float(NB[2])}
LEVELS['mid_shin'] = (LEVELS['ankle'] + LEVELS['knee']) / 2; LEVELS['mid_thigh'] = (LEVELS['knee'] + LEVELS['crotch']) / 2


def find_belt():
    """a belt painted on the body: the ring between the hips and the chest that is dark (or simply different from the torso) all the
    way round. Returns (middle height, half height) or None."""
    pts, _, col = F.surface_points(body, 120000, colours=True)
    tors = (pts[:, 2] > M['crotch'] + 0.03 * HF) & (pts[:, 2] < M['armpit'] - 0.03 * HF) & (pts[:, 0] > M['torso_edge'][0]) & (pts[:, 0] < M['torso_edge'][1])
    if tors.sum() < 500: return None
    dark = col.max(1) < 0.4; edges = np.linspace(M['crotch'] + 0.03 * HF, M['armpit'] - 0.03 * HF, 61); ib = np.clip(np.digitize(pts[tors][:, 2], edges) - 1, 0, 59)
    frac = np.array([dark[tors][ib == i].mean() if (ib == i).sum() > 30 else 0.0 for i in range(60)])
    pk = int(np.argmax(np.convolve(frac, np.ones(5) / 5, mode='same')))
    if frac[pk] < 0.6: return None
    lo, hi = pk, pk
    while lo > 0 and frac[lo - 1] > 0.5: lo -= 1
    while hi < 59 and frac[hi + 1] > 0.5: hi += 1
    return float((edges[lo] + edges[hi + 1]) / 2), float(edges[hi + 1] - edges[lo]) / 2


def level(v, default=None):
    """a height on the body: a number (share of the figure height), a landmark name, [name, offset as a share of the height],
    or [name, name, t] (t of the way from the first to the second). Names: sole ankle mid_shin knee mid_thigh crotch hips waist
    chest armpit shoulder neck, and belt (bottom edge of a belt painted on the body; falls back to the waist)."""
    if v is None: v = default
    if isinstance(v, (int, float)): return float(v) * HF
    if isinstance(v, str): v = [v]
    def nm(n):
        if n == 'belt':
            b = find_belt()
            if b is None: note('body', 'no painted belt found: the waist is used instead'); return LEVELS['waist']
            return b[0] - 0.7 * b[1]
        return LEVELS[n]
    if len(v) == 3: return nm(v[0]) + (nm(v[1]) - nm(v[0])) * float(v[2])
    return nm(v[0]) + (float(v[1]) * HF if len(v) > 1 else 0.0)


def limb_at(limb, side, v, sole_drop=0.0):
    """a point on a limb: a joint name (leg: sole ankle knee hip; arm: fingertip wrist elbow shoulder) or [joint, joint, t]"""
    def nm(n):
        if n == 'sole': a = M[f'ankle_{side}']; return np.array([a[0], a[1], -sole_drop])
        return np.array(M[f'{n}_{side}'], float)
    if isinstance(v, str): v = [v]
    return nm(v[0]) if len(v) == 1 else nm(v[0]) + (nm(v[1]) - nm(v[0])) * float(v[2])


def limb_line(limb, side):
    s = side
    if limb == 'leg': pts = [M[f'hip_{s}'], M[f'knee_{s}'], M[f'ankle_{s}'], [M[f'ankle_{s}'][0], M[f'ankle_{s}'][1], 0.0]]
    else: pts = [M[f'shoulder_{s}'], M[f'elbow_{s}'], M[f'wrist_{s}'], M[f'fingertip_{s}']]
    return np.array(pts, float)


def project(line, q):
    """closest point of a polyline to q"""
    best = None
    for a, b in zip(line[:-1], line[1:]):
        t = float(np.clip(np.dot(q - a, b - a) / np.dot(b - a, b - a), 0, 1)); c = a + t * (b - a); d = np.linalg.norm(q - c)
        if best is None or d < best[0]: best = (d, c)
    return best[1]


def limb_points(line, side):
    sg = -1 if side == 'R' else 1; out = np.zeros(len(BP), bool)
    for a, b in zip(line[:-1], line[1:]):
        ab = b - a; t = np.clip(((BP - a) @ ab) / (ab @ ab), 0, 1); d = np.linalg.norm(BP - (a + t[:, None] * ab), axis=1); out |= d < 0.09 * HF
    return BP[out & (BP[:, 0] * sg > 0.003 * HF)]


def fit_rounds(ob, unders, size, rounds=9, clear=0.003, weight=None, exact=12000):
    """pulls ob out of several pieces in turn; pushing out of one can push into the next, so rounds until nothing is inside.
    Returns {piece: points still inside}"""
    per = {}; unders = [o for o in unders if o != body] + ([body] if body in unders else [])          # the body last: it matters most
    for rnd in range(rounds):
        for o in unders: F.soft_fit(ob, F.tree(o), size, clear=clear, cell=(0.02, 0.01, 0.006)[min(rnd, 2)], relax=1.6, iters=12, stride=1, exact=exact, weight=weight, max_move=0.04)
        a_ = V(ob) if weight is None else V(ob)[np.asarray(weight) > 0.5]
        per = {o.name: F.inside_count(F.tree(o), a_, size)[0] for o in unders}
        if not sum(per.values()): break
        if rnd >= 2 and sum(per.values()) < 60:          # a handful of stragglers the soft push does not see: carried out one by one
            for o in unders:
                if per[o.name]: F.eject(ob, F.tree(o), size, weight=weight)
            a_ = V(ob) if weight is None else V(ob)[np.asarray(weight) > 0.5]
            per = {o.name: F.inside_count(F.tree(o), a_, size)[0] for o in unders}
            if not sum(per.values()): break
    return per


def pca_axis(co):
    c = co.mean(0); ax = np.linalg.svd(co - c, full_matrices=False)[2][0]; return c, ax


def covered_check(part_name, obs, centre, radius, views, reach=0.05, limit=0.004, region=None, erode=2):
    """body under the part must not be seen: the covered zone (rays from the body along its normals that meet the part) is painted and
    its seen share counted from several views. limit: allowed share (0.4%: antialiasing at the rim)."""
    zone = F.covered_zone(body, F.tree_of(obs), reach * SZ, erode=erode)
    if region is not None: zone &= region(V(body))
    if zone.sum() < 20: gate(part_name, 'body under it hidden', False, f'only {int(zone.sum())} body vertices are under the part: it does not cover the body at all'); return
    F.paint_zone(body, zone); res = F.hidden_pixels(sc, body, [o for o in OBJ.values() if o != body], centre, radius, out=OUT, views=views, tag='cov_' + part_name, share=True)
    worst = max(res.values()); gate(part_name, 'body under it hidden', worst <= limit, 'seen share of the covered body: ' + ', '.join(f'{k}={v:.2%}' for k, v in res.items() if v > 0) if worst > 0 else f'seen from none of {len(res)} views')


# ================================================================== head (bald, with its neck down to the base)
def do_head(ps):
    head, fm, bad, hs = HEAD0
    gate('head', 'face landmarks found', not bad, '; '.join(bad) or f'by {fm["source"]}: eye-to-mouth {fm["unit"] / fm["hh"]:.3f} of the head model')
    nose = fm['nose']                       # main anchor: the neck joint of the head on the top of the body's neck
    T = Matrix.Translation((float(NB[0]), float(NB[1]), float(NB[2]) + ps.get('up', 0.0) * HF)) @ Matrix.Scale(hs, 4) @ Matrix.Translation((-nose[0], -fm['neck_cy'], -fm['neck']))
    if ps.get('fit') == 'registered':
        T = Matrix.Identity(4)
    head.matrix_world = T; F.apply(head); tag(head, ps)
    hv = V(head); uw = fm['unit'] * hs; mouth_w = float((T @ Vector((0, 0, fm['mouth'])))[2]); z_chin = mouth_w - 0.45 * uw; z_nk = z_chin - 0.5 * uw
    nk0 = hv[np.abs(hv[:, 2] - z_nk) < 0.004 * HF]; wide = M['neck_w'] * 1.04 / max(1e-6, float(np.ptp(nk0[:, 0]))) if len(nk0) > 5 else 1.0
    if wide > 1.0 and ps.get('fit') != 'registered':      # the neck and collar of the head are fitted to the body's neck (clothes to the body); above the chin nothing moves
        wz = np.clip((z_chin - hv[:, 2]) / max(1e-6, z_chin - z_nk), 0, 1); wz = wz * wz * (3 - 2 * wz); kx = 1 + (wide - 1) * wz
        back_ = hv[:, 1] > NB[1]; hv[:, 0] = NB[0] + (hv[:, 0] - NB[0]) * kx
        hv[:, 1] = NB[1] + (hv[:, 1] - NB[1]) * np.where(back_ | (hv[:, 2] < z_nk + 0.005 * HF), kx, 1 + (kx - 1) * 0.35)      # no double chin
        F.setV(head, hv); note('head', f'neck and collar widened x{wide:.2f} to the body neck')
    tp = lambda v: np.array(T @ Vector(v))
    E = {'EYE': tp((nose[0], nose[1], fm['eyes'])), 'MOUTH': tp((nose[0], nose[1], fm['mouth'])), 'HL': tp(tuple(fm['hairline'])), 'hh': fm['hh'] * hs,
         'sk_w': fm['skull_w'] * hs, 'sk_back': float(tp((0, fm['skull_back'], 0))[1]), 'TOP': float(V(head)[:, 2].max()), 'z_nk': z_nk}
    EXTRA.update(E); hv = V(head)
    nk = hv[np.abs(hv[:, 2] - z_nk) < 0.004 * HF]; nkw = float(np.ptp(nk[:, 0])) if len(nk) > 5 else 0.0
    gate('head', 'neck joins the body', 0.9 <= nkw / M['neck_w'] <= 1.25 and float(hv[:, 2].min()) < NB[2] - 0.005 * HF,
         f'neck of the head {nkw / M["neck_w"]:.2f} of the body neck; the head reaches {(NB[2] - hv[:, 2].min()) / HF:.3f} H below the top of the neck stump')
    heads = E['TOP'] / (E['TOP'] - (E['MOUTH'][2] - 0.45 * uw))
    gate('head', 'head in proportion to the body', 6.0 <= heads <= 10.5 and abs(E['TOP'] - HF) < 0.02 * HF, f'the figure is {heads:.1f} heads tall (allowed 6-10.5; realistic 7.5, heroic 8-9.5) and {E["TOP"]:.3f} m high (asked {HF})')
    n_in = F.inside_count(BBVH, hv[hv[:, 2] > NB[2] + 0.01 * HF], SZ)[0]
    gate('head', 'body not inside the head above the neck', n_in == 0, f'{n_in} head points inside the body above the stump')


# ================================================================== hair (a wig: cap + locks, with an opening for the face)
def do_hair(ps):
    head = OBJ['head']; E = EXTRA; hh = E['hh']; q = V(head); HL, EYE, MOUTH = E['HL'], E['EYE'], E['MOUTH']
    hair = load_part(ps, 'hair'); r = V(hair); rz0, rz1 = r[:, 2].min(), r[:, 2].max(); rw = float(np.ptp(r[:, 0])); rcx = float((r[:, 0].min() + r[:, 0].max()) / 2)
    cap = r[r[:, 2] > rz1 - 0.15 * (rz1 - rz0)]; cap_cy = float((cap[:, 1].min() + cap[:, 1].max()) / 2)
    mid = r[(np.abs(r[:, 0] - rcx) < 0.02 * rw) & (r[:, 1] < cap_cy)]
    apex_z = float(mid[:, 2].min()); apex_y = float(mid[mid[:, 2] < apex_z + 0.01 * (rz1 - rz0)][:, 1].min())
    rd = float(np.ptp(r[:, 1])); fr_ = r[r[:, 1] < apex_y + 0.3 * rd]

    def opening(dz):
        q_ = fr_[np.abs(fr_[:, 2] - (apex_z - dz)) < 0.008 * (rz1 - rz0)]; L = q_[q_[:, 0] < rcx][:, 0]; R_ = q_[q_[:, 0] > rcx][:, 0]
        return (R_.min() - L.max()) if len(L) and len(R_) else 0.0
    ef = q[(np.abs(q[:, 2] - EYE[2]) < 0.01 * hh) & (q[:, 1] < HL[1] + 0.33 * (E['sk_back'] - HL[1]))]; face_w = float(np.ptp(ef[:, 0]))
    want = ps.get('open', 0.95) * face_w; ks = None
    for kk in np.arange(0.4, 2.5, 0.005):                       # the face opening of the hair at eye level = 0.95 of the face width there
        if kk * opening((HL[2] - EYE[2]) / kk) >= want: ks = float(kk); break
    k_w = E['sk_w'] * 1.14 / float(np.ptp(cap[:, 0])); ks = float(np.clip(ks if ks else k_w, k_w * 0.92, k_w * 1.2)) * ps.get('scale', 1.0)
    note('hair', f'scale {ks:.3f} by the face opening (by the skull width it would be {k_w:.3f})')
    hair.matrix_world = Matrix.Translation((float(HL[0]), float(HL[1]) - ps.get('gap', 0.006) * hh, float(HL[2]))) @ Matrix.Scale(ks, 4) @ Matrix.Translation((-rcx, -apex_y, -apex_z)); F.apply(hair); tag(hair, ps)
    hbvh = F.tree(head)
    i0, _ = F.soft_fit(hair, hbvh, hh, clear=ps.get('clear', 0.012), cell=0.05, relax=2.0, iters=22, stride=2)
    _, i1 = F.soft_fit(hair, hbvh, hh, clear=ps.get('clear', 0.012), cell=0.02, relax=1.7, iters=18, stride=1, exact=3000)
    note('hair', f'pulled over the head: points inside {i0} -> {i1}')
    others = [body] + [o for o in OBJ.values() if o.get('role') in ('rigid', 'shell', 'wrap')]
    for rnd in range(2):
        for o in others:
            bv = F.tree(o); F.soft_fit(hair, bv, hh, clear=0.008 if rnd == 0 else 0.006, cell=0.05 if rnd == 0 else 0.02, relax=2.0 if rnd == 0 else 1.6, iters=14, stride=1, exact=6000)
    F.soft_fit(hair, hbvh, hh, clear=ps.get('clear', 0.012), cell=0.02, relax=1.7, iters=10, stride=1, exact=3000)
    fit_rounds(hair, [head] + others, hh, clear=0.006)             # the last stragglers, in rounds over everything it touches
    r = V(hair); q = V(head)
    zone = (q[:, 2] > HL[2] + 0.03 * hh) | ((q[:, 2] > EYE[2]) & (q[:, 1] > (HL[1] + E['sk_back']) / 2))
    F.paint_zone(head, zone); px = F.hidden_pixels(sc, head, [hair, body] + [o for o in OBJ.values() if o.get('role') in ('rigid',)], (0, float((HL[1] + E['sk_back']) / 2), float(EYE[2])), hh * 0.9, out=OUT, tag='scalp')
    badv = {k: v for k, v in px.items() if v > 0}
    gate('hair', 'scalp hidden by the hair', not badv, 'seen from no side' if not badv else 'scalp pixels: ' + ', '.join(f'{k}={v}' for k, v in sorted(badv.items(), key=lambda t: -t[1])[:6]))
    mid = r[(np.abs(r[:, 0] - HL[0]) < 0.02 * E['sk_w']) & (r[:, 1] < HL[1] + 0.25 * hh) & (r[:, 2] > EYE[2])]
    ratio = (float(mid[:, 2].min()) - EYE[2]) / (EYE[2] - MOUTH[2]) if len(mid) else 9
    gate('hair', 'hairline height', 0.7 <= ratio <= 1.1, f'forehead = {ratio:.2f} of the eye-to-mouth distance (allowed 0.70-1.10)')
    fb = r[(np.abs(r[:, 0] - HL[0]) < 0.11 * hh) & (r[:, 2] > MOUTH[2] - 0.05 * hh) & (r[:, 2] < EYE[2] + 0.04 * hh) & (r[:, 1] < HL[1] + 0.02 * hh)]
    gate('hair', 'face open', len(fb) == 0, f'{len(fb)} hair points in front of the face')
    n_in, dp = F.inside_count(hbvh, r, hh); gate('hair', 'hair outside the head', n_in == 0, f'{n_in} points inside the head, deepest {dp:.4f} head heights')
    gap_top = (float(r[:, 2].max()) - E['TOP']) / hh; rb = r[(r[:, 2] > EYE[2]) & (np.abs(r[:, 0] - HL[0]) < 0.3 * E['sk_w'])]; gap_back = (float(rb[:, 1].max()) - E['sk_back']) / hh
    gate('hair', 'hair lies on the head', 0.0 < gap_top < 0.16 and -0.01 < gap_back < 0.2, f'above the skull {gap_top:.3f}, behind it {gap_back:.3f} head heights (allowed 0-0.16, 0-0.20)')
    tot = sum(F.inside_count(F.tree(o), r, hh)[0] for o in others)
    gate('hair', 'hair outside the body and the clothes', tot == 0, f'{tot} hair points inside')


# ================================================================== wrap: skirt, belt, sash - its top ring sits on the body
def do_wrap(ps):
    ob = load_part(ps); k_ = V(ob); kz0, kz1 = k_[:, 2].min(), k_[:, 2].max(); kh = kz1 - kz0
    ring = k_[k_[:, 2] > kz1 - 0.03 * kh]; rcx, rcy = float((ring[:, 0].min() + ring[:, 0].max()) / 2), float((ring[:, 1].min() + ring[:, 1].max()) / 2)
    ang = np.degrees(np.arctan2(ring[:, 1] - rcy, ring[:, 0] - rcx)); rr = np.hypot(ring[:, 0] - rcx, ring[:, 1] - rcy)
    sect = lambda c: rr[np.abs(((ang - c) + 180) % 360 - 180) < 20]
    in_x = float(min(sect(0).min(), sect(180).min())); in_y = float(min(sect(90).min(), sect(-90).min()))
    out_x = float(max(sect(0).max(), sect(180).max())); out_y = float(max(sect(90).max(), sect(-90).max()))
    if in_x < 0.6 * out_x or in_y < 0.6 * out_y: in_x, in_y = 0.9 * out_x, 0.9 * out_y          # the top is closed by a lid: wall taken as 10%
    zt = level(ps.get('top'), ['belt', 0.0])                  # main anchor: the waistband on the body just under the belt (or the waist)
    s_ = BP[(np.abs(BP[:, 2] - (zt - 0.01 * HF)) < 0.006 * HF) & (BP[:, 0] > M['torso_edge'][0] - 0.03 * HF) & (BP[:, 0] < M['torso_edge'][1] + 0.03 * HF)]
    cx, cy = float((s_[:, 0].min() + s_[:, 0].max()) / 2), float((s_[:, 1].min() + s_[:, 1].max()) / 2); hwx, hwy = float(np.ptp(s_[:, 0]) / 2), float(np.ptp(s_[:, 1]) / 2)
    cl = ps.get('tight', -0.0018) * SZ                       # a touch tighter than the body: the body then pushes the band out to its own shape
    sx, sy = (hwx + cl) / in_x, (hwy + cl) / in_y
    # width from the body; length: to the asked level ("hem": e.g. "knee", ["knee", 0.05]) or, without one, the part keeps its own shape
    if ps.get('hem') is not None: want_len = zt - level(ps['hem']); sz = want_len / kh
    else: sz = (sx + sy) / 2; want_len = kh * sz
    asp = sz / ((sx + sy) / 2); note(ps['name'], f'height scaled {asp:.2f}x relative to its width')
    gate(ps['name'], 'shape not distorted much', 0.7 < asp < 1.4, f'height/width scale ratio {asp:.2f} (allowed 0.7-1.4; beyond that choose another hem level or regenerate the part)')
    ob.matrix_world = Matrix.Translation((cx, cy, zt)) @ Matrix.Diagonal((sx, sy, sz, 1)) @ Matrix.Translation((-rcx, -rcy, -kz1)); F.apply(ob); tag(ob, ps)
    ring_h = 0.045 * kh * sz
    k_ = V(ob); wd0 = float(np.ptp(k_[:, 0])); want_w = ps['flare'] * M['hip_w'] if ps.get('flare') else wd0; kf = float(np.clip(want_w / wd0, 0.7, 1.3))
    if abs(kf - 1) > 0.03:                # "flare": how wide the skirt is below the band, in hip widths (the band itself stays on the waist)
        wf = np.clip((zt - 1.5 * ring_h - k_[:, 2]) / (0.25 * want_len), 0, 1); wf = wf * wf * (3 - 2 * wf)
        k_[:, 0] = cx + (k_[:, 0] - cx) * (1 + (kf - 1) * wf); F.setV(ob, k_); note(ps['name'], f'flare set to {ps["flare"]} hip widths: x{kf:.2f}')
    # the band is a rigid ring: one smooth radial field, its section untouched; what is left inside the body is cut off, not pushed out
    tors = BP[(BP[:, 0] > M['torso_edge'][0] - 0.03 * HF) & (BP[:, 0] < M['torso_edge'][1] + 0.03 * HF)]
    r_t, r_out, r_in = F.ring_fit(ob, tors, cx, cy, zt - 1.0 * ring_h, zt, SZ, fade=2.5 * ring_h)
    n_cut = F.cut_inside(ob, BBVH, SZ, weight=F.facing_axis(ob, cx, cy) | (V(ob)[:, 2] > zt - 1.0 * ring_h))      # the inner side and the band
    k0 = V(ob); wr = np.clip((zt - 1.2 * ring_h - k0[:, 2]) / (1.5 * ring_h), 0, 1)       # 0 on the band, 1 below it
    si0, _ = F.soft_fit(ob, BBVH, SZ, clear=0.004, cell=0.03, relax=1.8, iters=20, stride=1, weight=wr)               # broad: plates hang over the hips
    k1 = V(ob); F.setV(ob, k0 + (k1 - k0) * wr[:, None])
    _, si1 = F.soft_fit(ob, BBVH, SZ, clear=0.0015, cell=0.012, relax=1.5, iters=16, stride=1, exact=8000, weight=wr)
    k1 = V(ob); F.setV(ob, k0 + (k1 - k0) * wr[:, None])
    n_cut += F.cut_inside(ob, BBVH, SZ, weight=F.facing_axis(ob, cx, cy))
    note(ps['name'], f'band ring: outer wall {r_t * 1000:.1f} mm off the body, moved out up to {r_out * 1000:.1f} mm, in up to {r_in * 1000:.1f} mm; {n_cut} faces inside the body cut off')
    note(ps['name'], f'band scaled x{sx:.3f} y{sy:.3f}, top at {zt:.3f} m; points inside the body {si0} -> {si1}')
    k_ = V(ob); gap = F.nearest_dist(BBVH, k_[k_[:, 2] > k_[:, 2].max() - ring_h])
    gate(ps['name'], 'sits on the body at its top', float(np.percentile(gap, 10)) < 0.0036 * SZ and float(gap.max()) < 0.027 * SZ,
         f'inner side of the band to the body {np.percentile(gap, 10) / SZ:.4f}, outermost {gap.max() / SZ:.3f} of the body height (allowed 0.0036 / 0.027)')
    n_in, dp = F.inside_count(BBVH, k_, SZ); gate(ps['name'], 'outside the body', n_in == 0, f'{n_in} points inside, deepest {dp:.4f}')
    wd = float(np.ptp(k_[:, 0])) / M['hip_w']; hem = float(k_[:, 2].min())
    gate(ps['name'], 'size in proportion to the body', 1.0 <= wd <= 2.4 and hem > 0.02 * HF, f'{wd:.2f} hip widths wide (allowed 1.0-2.4), hem at {hem:.3f} m = {hem / HF:.2f} of the height')
    covered_check(ps['name'], [ob], (0, 0, zt - 0.5 * want_len), want_len * 0.8 + 0.1 * HF, F.VIEWS8, erode=1,
                  region=lambda bv: (bv[:, 2] < zt - 0.35 * ring_h) & (bv[:, 2] > zt - 0.9 * ring_h))
    # only the BAND must hide the body. Below it a skirt hangs open: a thigh seen beside the edge of a plate or a tabard is how it is
    # worn (the check over the whole skirt kept flagging 2-3 pixels of thigh next to the tabard).


# ================================================================== shell: placed by its box and pulled out of the body
def do_shell(ps):
    ob = load_part(ps); k_ = V(ob)          # between two heights of the body ("top", "bottom"), centred at "x" (share of the height)
    zt, zb = level(ps['top']), level(ps['bottom']); s = (zt - zb) / float(np.ptp(k_[:, 2])) * ps.get('scale', 1.0); zc = (zt + zb) / 2; xc = ps.get('x', 0.0) * HF
    s_ = BP[np.abs(BP[:, 2] - zc) < 0.01 * HF]; s_ = s_[np.abs(s_[:, 0] - xc) < 0.15 * HF]; yc = float((s_[:, 1].min() + s_[:, 1].max()) / 2) + ps.get('back', 0.0) * SZ
    c = (k_.min(0) + k_.max(0)) / 2
    ob.matrix_world = Matrix.Translation((xc, yc, zc)) @ Matrix.Scale(s, 4) @ Matrix.Translation(tuple(-c)); F.apply(ob); tag(ob, ps)
    a, b = F.soft_fit(ob, BBVH, SZ, clear=0.004, cell=0.02, relax=1.7, iters=18, stride=1); _, b = F.soft_fit(ob, BBVH, SZ, clear=0.002, cell=0.008, relax=1.5, iters=12, exact=8000)
    note(ps['name'], f'scale {s:.3f}; points inside the body {a} -> {b}')
    k_ = V(ob); n_in, dp = F.inside_count(BBVH, k_, SZ); gate(ps['name'], 'outside the body', n_in == 0, f'{n_in} points inside')
    gp = F.nearest_dist(BBVH, k_); gate(ps['name'], 'lies on the body', float(np.percentile(gp, 10)) < 0.01 * SZ, f'10% of it within {np.percentile(gp, 10) / SZ:.4f} of the body height from the body (allowed 0.010)')
    if ps.get('mirror'): tag(F.mirror_x(ob, ps['name'] + '_L'), ps, 'L')


# ================================================================== sleeve: a hollow piece around a limb (greave with boot, bracer)
def do_sleeve(ps):
    side = ps.get('side', 'R'); line = limb_line(ps['limb'], side)
    # main anchor: the limb's own axis between two of its points, e.g. greave with boot "from": "sole", "to": ["knee", "hip", 0.3];
    # bracer "from": ["wrist", "elbow", 0.08], "to": ["wrist", "elbow", 1.05]
    boot = ps['limb'] == 'leg' and ps['from'] in ('sole', ['sole'])
    A = limb_at(ps['limb'], side, ps['from'], ps.get('sole', 0.004) * SZ); B = limb_at(ps['limb'], side, ps['to'])   # a boot's sole a little under the body's (not the same plane)
    ob = load_part(ps); co = V(ob); c, ax = pca_axis(co); ax = ax if ax[2] > 0 else -ax
    if ps.get('flip'): ax = -ax
    t = (co - c) @ ax; L = float(t.max() - t.min()); s = float(np.linalg.norm(B - A)) / L * ps.get('scale', 1.0)
    bot = c + ax * t.min(); R = F.align_dirs(ax, B - A)
    # "face": where the front of the generated piece (its -Y, the side drawn on the front view) looks once it is on the limb:
    # "front" (default), "back", "out", "in". A bracer's plate belongs on the back-of-the-hand side: in an A-pose with the palms to
    # the camera that is "back" (the first dense assembly had the plates on the palm side).
    d0 = (B - A) / np.linalg.norm(B - A); fr_now = np.array(R.to_3x3() @ Vector((0, -1, 0))); sgx = -1 if side == 'R' else 1
    want = {'front': (0, -1, 0), 'back': (0, 1, 0), 'out': (sgx, 0, 0), 'in': (-sgx, 0, 0)}[ps.get('face', 'front')]
    pa, pb = fr_now - d0 * float(fr_now @ d0), np.array(want, float) - d0 * float(np.array(want, float) @ d0)
    roll = math.atan2(float(np.cross(pa, pb) @ d0), float(pa @ pb)) if np.linalg.norm(pa) > 1e-6 and np.linalg.norm(pb) > 1e-6 else 0.0
    R = Matrix.Rotation(roll, 4, Vector(d0)) @ R
    ob.matrix_world = Matrix.Translation(tuple(A)) @ R @ Matrix.Scale(s, 4) @ Matrix.Translation(tuple(-bot)); F.apply(ob); tag(ob, ps)
    co = V(ob); d = (B - A) / np.linalg.norm(B - A); tt = (co - A) @ d; upper = co[(tt > 0.55 * tt.max()) & (tt < 0.9 * tt.max())]
    if len(upper) > 20:                   # the shaft (not the foot of a boot) is centred on the limb
        uc = upper.mean(0); ac = A + d * float((uc - A) @ d); off = ac - uc; off -= d * float(off @ d); F.transform(ob, Matrix.Translation(tuple(off)))
    if boot:                              # the foot of the boot is stretched to cover the body's foot (toe, heel, sides) with a little ease
        sg = -1 if side == 'R' else 1; az = M[f'ankle_{side}'][2]; foot = BP[(BP[:, 2] < az) & (BP[:, 0] * sg > 0)]; co = V(ob); e = 0.006 * SZ
        w = np.clip((az + 0.02 * HF - co[:, 2]) / (0.03 * HF), 0, 1); w = w * w * (3 - 2 * w); fm = co[:, 2] < az
        for k in (1, 0):
            b0, b1 = float(co[fm][:, k].min()), float(co[fm][:, k].max()); n0, n1 = min(b0, float(foot[:, k].min()) - e), max(b1, float(foot[:, k].max()) + e)
            co[:, k] = co[:, k] + ((n0 + (co[:, k] - b0) * (n1 - n0) / (b1 - b0)) - co[:, k]) * w
        # the sole is brought under the foot along its length (a toe spring lifted the front of the sole into the toes)
        yb = np.linspace(float(foot[:, 1].min()) - e, float(foot[:, 1].max()) + e, 25); low = np.zeros(len(yb))
        for i in range(len(yb) - 1):
            fb_ = foot[(foot[:, 1] >= yb[i]) & (foot[:, 1] < yb[i + 1])]; bb_ = co[fm & (co[:, 1] >= yb[i]) & (co[:, 1] < yb[i + 1])]
            if len(fb_) > 5 and len(bb_) > 5: low[i] = max(0.0, float(bb_[:, 2].min()) - (float(fb_[:, 2].min()) - e))
        low = np.convolve(np.pad(low, 2, mode='edge'), np.ones(5) / 5, mode='valid'); dz = np.interp(co[:, 1], (yb[:-1] + yb[1:]) / 2, low[:len(yb) - 1])
        ws = np.clip((az - co[:, 2]) / max(az, 1e-6), 0, 1); co[:, 2] -= dz * ws
        F.setV(ob, co)
    lp = limb_points(line, side); hb_ = ps.get('hide_body', True)
    fr = F.fit_tube(ob, lp, A, B, HF, ease=tuple(ps.get('ease', (0.0022, 0.004))), squeeze=tuple(ps.get('squeeze', (0.8, 1.7) if hb_ else (0.85, 1.3))), outer=tuple(ps.get('thick', (0.004, 0.005))) if hb_ else None)
    # Rigid armour is not dented to let the limb through (a fine soft_fit printed the limb into the plates). Its inner side that ended
    # up inside the limb is cut off, and the limb under the closed part is hidden (F.hide_under); only the rims have to sit on the limb.
    n_cut = F.cut_inside(ob, BBVH, SZ, weight=F.facing_line(ob, A, B, limit=-0.3))      # only what clearly looks inwards: the lips of the rims stay whole
    Ln = float(np.linalg.norm(B - A))
    i0 = i1 = 0
    if not ps.get('hide_body', True): i0, i1 = F.soft_fit(ob, BBVH, SZ, clear=0.003, cell=0.03, relax=1.6, iters=16, stride=1, exact=6000)
    else:
        sg_ = -1 if side == 'R' else 1; t0_, t1_ = (-9.0 if boot else ps.get('hide_from', 0.12)), ps.get('hide_to', 0.88)
        for sgn in ((1, -1) if ps.get('mirror', True) else (1,)):
            zone = dict(a=A * [sgn, 1, 1], b=B * [sgn, 1, 1], t0=t0_, t1=t1_, radius=ps.get('hide_radius', 0.075) * HF)
            if boot: zone['foot'] = (sg_ * sgn, float(M[f'ankle_{side}'][2]))
            HIDE.append(zone)
    note(ps['name'], f'scale {s:.3f}, along the {ps["limb"]} from {A.round(3).tolist()} to {B.round(3).tolist()}; ring fit {np.round(fr[::4], 2).tolist() if fr is not None else "no closed ring"}; {n_cut} inner faces inside the limb cut off; points inside the body {i0} -> {i1}')
    co = V(ob); tt = (co - A) @ d; rim = (tt > 0.88 * Ln) | ((tt < 0.12 * Ln) & (not boot))
    if ps.get('hide_body', True):          # what shows is the OUTER side: none of it may be under the skin at the rims (the lips and the inner side may)
        rim &= ~F.facing_line(ob, A, B, limit=0.3); n_in, dp = F.inside_count(BBVH, co[rim], SZ, tol=0.002)
    else: n_in, dp = F.inside_count(BBVH, co, SZ)
    gate(ps['name'], 'outer side of the rims not under the skin', n_in <= ps.get('rim_stragglers', 12), f'{n_in} outward points of its rims deeper than 0.002 inside, deepest {dp:.4f}')
    lt = (lp - A) @ d; lr_ = np.linalg.norm(lp - A - np.outer(lt, d), axis=1); at_rim = lp[(lt > 0.89 * Ln) & (lt < 0.95 * Ln) & (lr_ < 0.1 * HF)]
    if len(at_rim) > 20:
        gp_ = F.nearest_dist(F.tree(ob), at_rim[::max(1, len(at_rim) // 1500)]); g90 = float(np.percentile(gp_, 90)) / SZ
        gate(ps['name'], 'no gap between its upper rim and the limb', g90 < 0.008, f'90% of the limb at the rim is closer than {g90:.4f} of the height (allowed 0.008)')
    top_err = abs(float(((co - A) @ d).max()) - float(np.linalg.norm(B - A))) / HF
    gate(ps['name'], 'covers the limb between the asked points', top_err < 0.03, f'its top is {top_err:.3f} H from the asked point (allowed 0.03)')
    if boot:                              # the foot is wholly inside the boot (seen from below a bare sole was showing)
        sg = -1 if side == 'R' else 1; foot = BP[(BP[:, 2] < M[f'ankle_{side}'][2]) & (BP[:, 0] * sg > 0)][::10]
        ins = F.really_inside(F.tree(ob), foot); o_ = foot[~ins]
        where = f'; outside: z {np.percentile(o_[:, 2], 10):.3f}-{np.percentile(o_[:, 2], 90):.3f} m, y {np.percentile(o_[:, 1], 10):.3f}-{np.percentile(o_[:, 1], 90):.3f}' if len(o_) else ''
        gate(ps['name'], 'foot inside the boot', ins.mean() > 0.98, f'{ins.mean():.1%} of the foot surface inside (needed 98%){where}')
    twin = None
    if ps.get('mirror', True): twin = F.mirror_x(ob, ps['name'] + '_' + ('L' if side == 'R' else 'R')); tag(twin, ps, 'L' if side == 'R' else 'R')
    mid = (A + B) / 2; obs = [ob] + ([twin] if twin else [])
    lo_t, hi_t = 0.12, 0.88
    def region(bv):
        out = np.zeros(len(bv), bool)
        for sgn in ([1, -1] if twin else [1]):
            A2, B2 = A * [sgn, 1, 1], B * [sgn, 1, 1]; d2 = (B2 - A2) / np.linalg.norm(B2 - A2); tt2 = (bv - A2) @ d2 / np.linalg.norm(B2 - A2)
            out |= (tt2 > lo_t) & (tt2 < hi_t) & (np.linalg.norm(bv - A2 - np.outer(tt2 * np.linalg.norm(B2 - A2), d2), axis=1) < 0.08 * HF)
        return out
    if not ps.get('hide_body', True): covered_check(ps['name'], obs, (0, 0, float(mid[2])), max(abs(float(mid[0])) + 0.12 * HF, 0.5 * np.linalg.norm(B - A) + 0.05 * HF), F.VIEWS8, region=region)
    if twin is not None:
        dl = float(np.abs(np.sort(V(twin)[:, 0]) - np.sort(-V(ob)[:, 0])).max()); gate(ps['name'], 'left and right mirror each other', dl < 1e-4, f'largest difference {dl:.6f} m')


# ================================================================== rigid: keeps its shape (pauldron, crown, buckle)
def do_rigid(ps):
    side = ps.get('side', 'R'); sg = -1 if side == 'R' else 1
    # main anchor: a joint of the body ("joint": shoulder by default). The piece is centred over it ("out", "up", "back" move it, as
    # shares of the height) and is as tall as "height" (or as wide as "width") says, also a share of the figure height.
    ob = load_part(ps); a_ = V(ob); jt = np.array(M[f'{ps.get("joint", "shoulder")}_{side}'], float)
    s = (ps['height'] * HF / float(np.ptp(a_[:, 2])) if 'height' in ps else ps['width'] * HF / float(np.ptp(a_[:, 0]))) * ps.get('scale', 1.0)
    c0 = (a_.min(0) + a_.max(0)) / 2; flip = (ps.get('raw_side', 'R') != side)
    Mx = Matrix.Diagonal((-1 if flip else 1, 1, 1, 1))
    at = (float(jt[0]) + sg * ps.get('out', 0.0) * HF, float(jt[1]) + ps.get('back', 0.0) * HF, float(jt[2]) + ps.get('up', 0.02) * HF)
    ob.matrix_world = Matrix.Translation(at) @ Matrix.Scale(s, 4) @ Mx @ Matrix.Translation(tuple(-c0)); F.apply(ob)
    if flip:
        import bmesh; bm = bmesh.new(); bm.from_mesh(ob.data); bmesh.ops.reverse_faces(bm, faces=bm.faces); bm.to_mesh(ob.data); bm.free()
    tag(ob, ps, side)
    a_ = V(ob); cf = ps.get('plate', 0.62); plate = a_[a_[:, 2] > a_[:, 2].min() + cf * np.ptp(a_[:, 2])]; lift = 0.0; out_k = ps.get('lift_out', 0.5)
    for _ in range(40):                    # kept rigid: raised (and moved out) just enough for its plate to clear the body
        if F.inside_count(BBVH, plate + np.array((sg * out_k * lift, 0, lift)), SZ, tol=0.001)[0] == 0: break
        lift += 0.0018 * SZ
    F.transform(ob, Matrix.Translation((sg * out_k * lift, 0, lift)))
    if 'head' in OBJ: F.soft_fit(ob, F.tree(OBJ['head']), SZ, clear=0.002, cell=0.02, relax=1.6, iters=12, stride=1, exact=4000)
    note(ps['name'], f'scale {s:.3f}, over the {ps.get("joint", "shoulder")} joint, lifted {lift:.3f} m to clear its plate')
    twin = F.mirror_x(ob, ps['name'] + '_' + ('L' if side == 'R' else 'R')) if ps.get('mirror', True) else None
    if twin: tag(twin, ps, 'L' if side == 'R' else 'R')
    a_ = V(ob); gp = F.nearest_dist(BBVH, a_); plate = a_[a_[:, 2] > a_[:, 2].min() + cf * np.ptp(a_[:, 2])]
    n_in, _ = F.inside_count(BBVH, plate, SZ, tol=0.002)
    d_, _ = F.signed(BBVH, a_); cand = np.where(d_ < 0)[0]; buried = int(F.really_inside(BBVH, a_[cand]).sum()) / len(a_) if len(cand) else 0.0
    gate(ps['name'], 'rests on the body', float(gp.min()) < 0.0054 * SZ and n_in == 0 and buried < ps.get('buried', 0.45),
         f'touching ({gp.min() / SZ:.4f}), plate points inside {n_in}, share of it the body passes through {buried:.0%} (allowed {ps.get("buried", 0.45):.0%})')
    if 'head' in OBJ: n_h = F.inside_count(F.tree(OBJ['head']), a_, SZ)[0]; gate(ps['name'], 'clear of the head and collar', n_h == 0, f'{n_h} points inside')
    pc = (a_.min(0) + a_.max(0)) / 2; dx, dz = abs(float(pc[0] - jt[0])) / HF, float(pc[2] - jt[2]) / HF
    gate(ps['name'], 'sits over its joint', dx < 0.06 and -0.02 < dz < 0.12, f'its middle is {dx:.3f} H to the side of the joint and {dz:.3f} H above it (allowed 0.06; -0.02..0.12)')
    if twin is not None:
        dl = float(np.abs(np.sort(V(twin)[:, 0]) - np.sort(-a_[:, 0])).max()); gate(ps['name'], 'left and right mirror each other', dl < 1e-4, f'largest difference {dl:.6f} m')
    if ps.get('covers_shoulder', True):
        zs = M['armpit'] + 0.04 * HF
        covered_check(ps['name'], [ob] + ([twin] if twin else []), (0, 0, float(NB[2])), 0.3 * HF, [(0, 89), (0, 0), (180, 0)], reach=0.08, region=lambda bv: bv[:, 2] > zs)


# ================================================================== garment: cloth drawn ON a render of this very assembly
def picture_box(pic):
    """Where a part stands in a picture that was drawn over a render of the assembly (closeup.py: orthographic, `size` metres across
    the frame, aimed at `centre` = (x, z); view "front" or "back"). Returns x0, x1, z0, z1 in metres. The part was painted in place on
    the model, so - unlike a concept sheet - its place and size in the picture ARE its place and size on the body."""
    img = bpy.data.images.load(pth(pic['file'])); W, Hh = img.size; a = np.empty(W * Hh * 4, np.float32); img.pixels.foreach_get(a); a = a.reshape(Hh, W, 4)
    bpy.data.images.remove(img); m = (1.0 - a[:, :, :3]).max(2) > pic.get('thresh', 0.12)
    cols = np.where(m.mean(0) > 0.004)[0]; rows = np.where(m.mean(1) > 0.004)[0]; size = float(pic.get('size', 2.0)); cx, cz = pic.get('centre', (0.0, 0.93))
    x0, x1 = (cols.min() / W - 0.5) * size, ((cols.max() + 1) / W - 0.5) * size
    if pic.get('view', 'front') == 'back': x0, x1 = -x1, -x0
    return x0 + cx, x1 + cx, (rows.min() / Hh - 0.5) * size * Hh / W + cz, ((rows.max() + 1) / Hh - 0.5) * size * Hh / W + cz


def do_garment(ps):
    """Hood with a cowl, cloak, scarf: a soft piece generated from pictures that were drawn on a render of this assembly ("in
    context"). Main anchor: its box in that picture ("picture": {file, view, size, centre}). Depth ("y"): "skull" - the upper third
    is centred on the skull front to back; "back" - it hangs just behind the back. Then it is treated as cloth: pushed out of what is
    under it in broad patches, its inner side that ended up inside the body cut off, and whatever of it runs through rigid armour
    that lies on top of it (pauldrons) cut away - that part is hidden under the armour."""
    ob = load_part(ps); a_ = V(ob); x0, x1, z0, z1 = picture_box(ps['picture'])
    if ps.get('turn'): F.transform(ob, Matrix.Rotation(math.radians(ps['turn']), 4, 'Z')); a_ = V(ob)
    mh, mw = float(np.ptp(a_[:, 2])), float(np.ptp(a_[:, 0])); s = (z1 - z0) / mh; wr = (x1 - x0) / (mw * s)
    gate(ps['name'], 'proportions as drawn', 0.8 < wr < 1.25, f'drawn {x1 - x0:.3f} x {z1 - z0:.3f} m; the model at that height is {mw * s:.3f} m wide (ratio {wr:.2f}, allowed 0.80-1.25)')
    kx = float(np.clip(wr, 0.88, 1.14)); c0 = ((a_[:, 0].min() + a_[:, 0].max()) / 2, (a_[:, 1].min() + a_[:, 1].max()) / 2, a_[:, 2].min())
    ob.matrix_world = Matrix.Translation(((x0 + x1) / 2, 0, z0 + ps.get('up', 0.0) * HF)) @ Matrix.Diagonal((s * kx, s * (1 + (kx - 1) / 2), s, 1)) @ Matrix.Translation(tuple(-np.array(c0)))
    F.apply(ob); tag(ob, ps); a_ = V(ob)
    if ps.get('y', 'back') == 'skull' and 'head' in OBJ:
        E = EXTRA; top = a_[a_[:, 2] > a_[:, 2].max() - 0.33 * float(np.ptp(a_[:, 2]))]
        dy = (E['HL'][1] + E['sk_back']) / 2 - float((top[:, 1].min() + top[:, 1].max()) / 2) + ps.get('back', 0.0) * E['hh']
    elif ps.get('y') == 'back_half':
        # A cloak generated from a front and a back picture comes as a closed pleated BELL (both pictures became outer sides, the
        # trim runs down the two side seams). The front half is cut off at the seam plane; the back half is flattened in depth
        # until it lies just behind everything it hangs over, and its side edges are set just behind the arms.
        side = a_[np.abs(a_[:, 0] - a_[:, 0].mean()) > 0.47 * float(np.ptp(a_[:, 0]))]; yc = float(np.median(side[:, 1]))
        bm = bmesh.new(); bm.from_mesh(ob.data); bm.verts.ensure_lookup_table(); mw_ = np.array(ob.matrix_world)
        yv = np.array([v.co.y for v in bm.verts]) * mw_[1, 1] + mw_[1, 3]
        dead = [f for f in bm.faces if all(yv[v.index] < yc - 0.002 * SZ for v in f.verts)]; n_front = len(dead)
        bmesh.ops.delete(bm, geom=dead, context='FACES'); bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
        bm.to_mesh(ob.data); bm.free(); ob.data.update(); a_ = V(ob)
        zl, zh = float(a_[:, 2].min()) + 0.05 * HF, LEVELS['shoulder']; pts = [BP] + [F.surface_points(o, 30000)[0] for o in OBJ.values() if o.get('role') in ('wrap', 'sleeve')]
        und = np.concatenate(pts); und = und[(und[:, 2] > zl) & (und[:, 2] < zh) & (np.abs(und[:, 0]) < 0.48 * float(np.ptp(a_[:, 0])))]
        y_far = float(und[:, 1].max()) + ps.get('gap', 0.02) * SZ        # the furthest thing behind her that it hangs over (the tips of the skirt plates)
        arms = BP[(np.abs(BP[:, 0]) > M['shoulder_out']) & (BP[:, 2] > M['waist']) & (BP[:, 2] < LEVELS['shoulder'])]
        y_edge = (float(np.percentile(arms[:, 1], 98)) if len(arms) else 0.0) + ps.get('edge', 0.01) * SZ
        k = float(np.clip((y_far - y_edge) / max(float(a_[:, 1].max()) - yc, 1e-6), 0.4, 1.0)); a_[:, 1] = y_edge + (a_[:, 1] - yc) * k; F.setV(ob, a_); dy = 0.0
        note(ps['name'], f'bell cut at its side seams ({n_front} faces of the front half removed), depth x{k:.2f}: side edges at y {y_edge:.3f} m, back at y {y_far:.3f} m')
    else:                                   # just behind the back at the shoulder blades
        zb0, zb1 = M['armpit'], LEVELS['shoulder']; bb = BP[(BP[:, 2] > zb0) & (BP[:, 2] < zb1) & (np.abs(BP[:, 0]) < 0.6 * M['shoulder_out'])]
        gg = a_[(a_[:, 2] > zb0) & (a_[:, 2] < zb1) & (np.abs(a_[:, 0]) < 0.6 * M['shoulder_out'])]
        dy = (float(np.percentile(bb[:, 1], 98)) + 0.006 * SZ - float(np.percentile(gg[:, 1], 2))) if len(gg) > 50 else 0.0
        dy += ps.get('back', 0.0) * HF
    F.transform(ob, Matrix.Translation((0, dy, 0)))
    if ps.get('top_over_skull') is not None and 'head' in OBJ:
        # The picture was drawn over a head WITH a full wig: the hood there is as big as the hair. Worn over the bald head (and the
        # few locks kept under it) it must sit close: its top `top_over_skull` head heights over the crown of the skull, the lower
        # edge of the cowl staying where it was drawn (on the shoulders).
        E = EXTRA; a_ = V(ob); zb = float(a_[:, 2].min()); want = E['TOP'] + ps['top_over_skull'] * E['hh']; k = (want - zb) / (float(a_[:, 2].max()) - zb)
        yc_ = (E['HL'][1] + E['sk_back']) / 2
        F.transform(ob, Matrix.Translation((0, yc_, zb)) @ Matrix.Scale(k, 4) @ Matrix.Translation((0, -yc_, -zb)))
        note(ps['name'], f'brought down to the skull: x{k:.3f} round its lower edge (top now {want:.3f} m)')
        z1 = want; x0, x1 = x0 * k, x1 * k
    if ps.get('bulb') and 'head' in OBJ:
        # The picture of the piece ALONE (second edit) is not drawn at the scale of the in-context picture: the hood came out 1.6x
        # too big there, its cowl covered the pauldrons. The size that counts is the one in the CONTEXT picture (measured on it in
        # metres: "bulb": {"z": level, "width": w} - the width of the hood round the head at that level, and "top" of it). The
        # piece is scaled round its top until its width at the same depth under the top is w.
        bz, bw = ps['bulb']['z'], ps['bulb']['width']; top_d = ps['bulb'].get('top', z1); below = top_d - bz; kk = 1.0
        yc_ = (EXTRA['HL'][1] + EXTRA['sk_back']) / 2
        for _ in range(4):
            a_ = V(ob); zt = float(a_[:, 2].max()); sl = a_[np.abs(a_[:, 2] - (zt - below)) < 0.015]
            k = bw / float(np.ptp(sl[:, 0])); kk *= k
            if abs(k - 1) < 0.005: break
            F.transform(ob, Matrix.Translation((0, yc_, zt)) @ Matrix.Scale(k, 4) @ Matrix.Translation((0, -yc_, -zt)))
        a_ = V(ob); x0, x1, z0 = float(a_[:, 0].min()), float(a_[:, 0].max()), float(a_[:, 2].min())
        note(ps['name'], f'sized by the context picture: x{kk:.3f} round its top, {bw:.3f} m wide {below:.3f} m under the top; now {x1 - x0:.3f} m wide, down to {z0:.3f} m')
    if ps.get('taper'):
        # The cowl of a generated hood is wider than the gap between the pauldrons where it was drawn: pressed and cut under them it
        # came out torn. Below "from" it is narrowed smoothly (sideways only) until its lower edge is "width" wide - a little
        # wider than the gap, so only its rim goes under the plates.
        tz, tw = ps['taper']['from'], ps['taper']['width']; a_ = V(ob); zb = float(a_[:, 2].min())
        low = a_[a_[:, 2] < tz]; kb = tw / max(float(np.ptp(low[:, 0])), 1e-6)          # its widest below "from"
        if kb < 1:
            u = np.clip((tz - a_[:, 2]) / max(tz - zb, 1e-6), 0, 1); u = u * u * (3 - 2 * u); f = 1 + (kb - 1) * u
            xc = (float(a_[:, 0].min()) + float(a_[:, 0].max())) / 2; a_[:, 0] = xc + (a_[:, 0] - xc) * f; F.setV(ob, a_)
            x0, x1 = float(a_[:, 0].min()), float(a_[:, 0].max())
        note(ps['name'], f'cowl narrowed below {tz:.3f} m: lower edge x{kb:.2f} -> {tw:.3f} m wide')
    rayfit = None
    if ps.get('ray_fit') is not None and ps.get('ray_fit') is not False and 'head' in OBJ:
        # carried out of the body, the head and the clothes under it along rays from the middle of the neck (see F.ray_fit) -
        # instead of the nearest-normal pushes that crumpled the cowl at the neck and the cuts that then tore it
        rf = ps['ray_fit'] if isinstance(ps['ray_fit'], dict) else {}; yc_ = float((EXTRA['HL'][1] + EXTRA['sk_back']) / 2)
        C = (0.0, yc_, float(EXTRA['z_nk']) + rf.get('up', 0.0))
        under_ = [o for o in OBJ.values() if o != ob and o.get('role') in ('body', 'head', 'garment', 'wrap')] + [body]
        under_ = list({o.name: o for o in under_}.values()); t0 = time.time()
        rayfit = F.ray_fit(ob, [F.tree(o) for o in under_], C, SZ, clear=ps.get('clear', 0.004), cell=rf.get('cell', 0.03), iters=rf.get('iters', 4))
        note(ps['name'], f'carried out along rays from the neck ({C[2]:.3f} m): points inside {rayfit[0]} -> {rayfit[1]}, {time.time() - t0:.0f} s')
    over = tuple(ps.get('over', ('body', 'head', 'wrap', 'garment')))          # what it lies over (pushed out of it); the rest of the armour cuts it
    soft = [o for o in OBJ.values() if o != ob and o.get('role') in over and o.name != ob.name] + [body]
    soft = list({o.name: o for o in soft}.values()); hard = [o for o in OBJ.values() if o.get('role') in ('rigid', 'sleeve') and o.get('role') not in over]
    cut0 = 0 if rayfit else F.cut_inside(ob, BBVH, SZ, weight=F.facing_axis(ob, 0.0, float(np.median(V(ob)[:, 1])))); ins = []
    # "cells": blur sizes of the push passes. A thick generated cowl crumpled and tore under the fine pass (0.03) and the one-by-one
    # stragglers: give it only broad passes ("cells": [0.08]) and "cut_hidden": true - what is still inside the body after that is its
    # inner side or the cavity under it (never seen), and it is removed instead of being dragged out through the skin.
    for cell in ps.get('cells', (0.06, 0.03)):
        for o in soft: ins.append(F.soft_fit(ob, F.tree(o), SZ, clear=ps.get('clear', 0.004), cell=cell, relax=1.7, iters=14, stride=1, exact=(8000 if cell < 0.05 else 0) if not ps.get('cut_hidden') else 0, max_move=0.08))
    if ps.get('cut_hidden'):
        cut0 += sum(F.cut_inside(ob, F.tree(o), SZ, depth=0.0) for o in soft)
    pressed = 0
    if ps.get('under_armour', True):        # it goes UNDER the pauldrons: pressed down between the shoulder and the plate, not cut round it
        for o in hard:
            if o.get('role') == 'rigid': pressed += F.press_under(ob, BBVH, F.tree(o), SZ, clear=ps.get('clear', 0.004), slope=ps.get('slope', 20))
        note(ps['name'], f'pressed under the rigid armour: {pressed} points')
    n_hard = sum(F.cut_inside(ob, F.tree(o), SZ, depth=0.0) for o in hard)
    cl = F.clean_cut(ob, SZ)
    note(ps['name'], f'placed by its picture: x {x0:.3f}..{x1:.3f}, z {z0:.3f}..{z1:.3f} m, scale {s:.3f} (x{kx:.2f} wide), moved {dy:+.3f} m in depth; inner faces in the body cut {cut0}; '
                     f'points inside what is under it {ins[0][0]} -> {ins[-1][1]}; faces inside rigid armour cut {n_hard}; scraps removed {cl[1]}')
    a_ = V(ob); tot = sum(F.inside_count(F.tree(o), a_, SZ)[0] for o in soft)
    gate(ps['name'], 'outside the body and the clothes under it', tot <= ps.get('stragglers', 10), f'{tot} points inside')
    gate(ps['name'], 'stands where it was drawn', abs(float(a_[:, 2].max()) - z1) < 0.03 * HF and abs(float(np.ptp(a_[:, 0])) - (x1 - x0)) < 0.2 * (x1 - x0),
         f'top {a_[:, 2].max():.3f} m (drawn {z1:.3f}), width {np.ptp(a_[:, 0]):.3f} m (drawn {x1 - x0:.3f})')


# ================================================================== crown: a rigid ring round the head (circlet, crown) over the hood
def do_crown(ps):
    """Main anchor: the skull. Width and height from the picture it was drawn in on the assembly ("picture"), else "width" in skull
    widths and "at" in head heights above the eyes. Then it is widened evenly (never bent: it is metal) until nothing it is worn over
    (the hood, the hair, the head) comes through its band, plus `gap`."""
    E = EXTRA; head = OBJ['head']; hh = E['hh']; ob = load_part(ps); a_ = V(ob)
    if ps.get('picture'): x0, x1, z0, z1 = picture_box(ps['picture']); w = x1 - x0; zc = (z0 + z1) / 2
    else: w = ps.get('width', 1.25) * E['sk_w']; zc = float(E['EYE'][2]) + ps.get('at', 0.45) * hh
    c0 = (a_.min(0) + a_.max(0)) / 2; s = w / float(np.ptp(a_[:, 0])); yc = (E['HL'][1] + E['sk_back']) / 2 + ps.get('back', 0.0) * hh
    ob.matrix_world = Matrix.Translation((0.0, yc, zc)) @ Matrix.Rotation(math.radians(ps.get('tilt', 0.0)), 4, 'X') @ Matrix.Scale(s, 4) @ Matrix.Translation(tuple(-c0)); F.apply(ob); tag(ob, ps)
    a_ = V(ob); zb0, zb1 = float(a_[:, 2].min()), float(a_[:, 2].max())
    under = [o for o in OBJ.values() if o.get('role') in ('garment', 'hair', 'head', 'helmet') and o != ob]
    pts = np.concatenate([V(o) for o in under]); pts = pts[(pts[:, 2] > zb0) & (pts[:, 2] < zb1)]
    # The ring follows the section of what it is worn over (an oval, not the skull's circle): centred on that section, scaled in X
    # and in Y separately so it just clears it. Centred on the skull it stood off the back of the hood like a halo.
    cx_, cy_ = float((pts[:, 0].min() + pts[:, 0].max()) / 2), float((pts[:, 1].min() + pts[:, 1].max()) / 2)
    ac = (a_.min(0) + a_.max(0)) / 2; F.transform(ob, Matrix.Translation((cx_ - float(ac[0]), cy_ - float(ac[1]), 0))); a_ = V(ob)
    g = ps.get('gap', 0.004) * hh; ks = []
    for axis in (0, 1):
        need = (float(np.ptp(pts[:, axis])) / 2 + g) / (float(np.ptp(a_[:, axis])) / 2 - 0.5 * ps.get('band', 0.03) * hh)
        ks.append(float(np.clip(need, 0.7, 1.6)))
    kx_, ky_ = ks; k = max(kx_, ky_)
    F.transform(ob, Matrix.Translation((cx_, cy_, 0)) @ Matrix.Diagonal((kx_, ky_, 1, 1)) @ Matrix.Translation((-cx_, -cy_, 0)))
    note(ps['name'], f'width {w:.3f} m at {zc:.3f} m; fitted to the section of what it is worn over: x{kx_:.3f}, y{ky_:.3f}')
    a_ = V(ob); n_in = sum(F.inside_count(F.tree(o), a_, hh, tol=0.002)[0] for o in under)
    gate(ps['name'], 'worn over the hood, nothing through its band', n_in <= 5, f'{n_in} of its points inside what it is worn over')
    gate(ps['name'], 'not much bigger than drawn', k < 1.3, f'scaled x{k:.2f} from the drawn size (allowed < 1.30: beyond that the drawn size or height was wrong)')


# ================================================================== helmet: hood, helmet, crown over head and hair
def do_helmet(ps):
    E = EXTRA; head = OBJ['head']; hh = E['hh']
    # main anchor: the skull. "width": its whole width in skull widths (a plain helmet ~1.3, a hood with a mantle 2-2.5);
    # "up": how far its top stands above the skull, in head heights (a crown or spikes on top count)
    ob = load_part(ps); a_ = V(ob)
    s = ps.get('width', 2.0) * E['sk_w'] / float(np.ptp(a_[:, 0])) * ps.get('scale', 1.0)
    c = (a_.min(0) + a_.max(0)) / 2; hy = (E['HL'][1] + E['sk_back']) / 2 + ps.get('back', 0.0) * hh
    ob.matrix_world = Matrix.Translation((0, hy, E['TOP'] + ps.get('up', 0.1) * hh)) @ Matrix.Scale(s, 4) @ Matrix.Translation((-c[0], -c[1], -a_[:, 2].max())); F.apply(ob); tag(ob, ps)
    # Fitted over the head and the hair CAP; the long locks come out of the face opening and lie OVER the hood's edges
    # (pushing the hood out of every lock bloats it): below the eyes the hair is laid over the hood instead.
    bv = F.tree(head); F.soft_fit(ob, bv, hh, clear=0.012, cell=0.05, relax=2.0, iters=18, stride=1); F.soft_fit(ob, bv, hh, clear=0.008, cell=0.02, relax=1.6, iters=12, exact=6000)
    # "trim_front" (on by default): the hood's front flaps below the chin are cut away. A generated hood often has a mantle that comes
    # forward onto the chest, exactly where the locks lie. Making cloth and locks share that place was tried (cloth pressed under the
    # locks, locks pushed over it, rounds until the picture was clean): the wedges went, but the light locks came out torn and ragged.
    # A drawn hood frames the face and goes to the shoulders BEHIND the hair; in front of the neck there is no cloth. So it is removed:
    # everything below the chin and in front of the ears. The mantle over the shoulders and the back stays.
    if ps.get('trim_front', True):
        import bmesh
        zc = float(E['MOUTH'][2] - 0.45 * (E['EYE'][2] - E['MOUTH'][2]) - ps.get('trim_below', 0.0) * hh); yc = float((E['HL'][1] + E['sk_back']) / 2 + ps.get('trim_back', 0.0) * hh)
        # The cut is a "Λ": from under the chin down and outwards to the shoulders ("trim_slope": metres down per metre sideways),
        # the way the edge of a real hood runs. A level cut at the chin left a straight line across both cheeks.
        k = float(ps.get('trim_slope', 0.5)); bm = bmesh.new(); bm.from_mesh(ob.data); n0 = len(bm.faces)
        for co_, no_ in (((0, 0, zc), (k, 0, 1)), ((0, 0, zc), (-k, 0, 1)), ((0, yc, 0), (0, 1, 0))):          # clean cut lines first, then the faces between them go
            bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=co_, plane_no=no_, clear_inner=False, clear_outer=False)
        kill = [f for f in bm.faces if f.calc_center_median().z < zc - k * abs(f.calc_center_median().x) and f.calc_center_median().y < yc]
        bmesh.ops.delete(bm, geom=kill, context='FACES'); bm.to_mesh(ob.data); bm.free(); ob.data.update(); F.clean_cut(ob, hh)
        note(ps['name'], f'front flaps below the chin cut away: {len(kill)} of {n0} faces (from {zc:.3f} m under the chin, sloping {k} down to the shoulders)')
    hair = OBJ.get('hair'); capo = None
    if hair is not None:
        # the hair BEHIND the face (cap, back locks) goes under it; only the front locks (beside the face, below the eyes) lie over it
        # which hair lies over it is decided by the hood itself: a ray from the middle of the skull through the hair point that leaves
        # through the face opening (or below the hood's rim) means "outside" - those locks lie over; the rest is under the hood
        r = V(hair); C0 = Vector((0.0, float((E['HL'][1] + E['sk_back']) / 2), float(E['EYE'][2] + 0.1 * hh))); hb0 = F.tree(ob); miss = np.zeros(len(r))
        for i in range(len(r)):
            d = Vector(tuple(r[i])) - C0
            if d.length > 1e-9: miss[i] = hb0.ray_cast(C0, d.normalized(), 10.0)[0] is None
        miss[(r[:, 2] < E['z_nk']) & (r[:, 1] < NB[1])] = 1.0          # locks on the chest, below and in front of the neck: always over
        me = hair.data; ev = np.empty(len(me.edges) * 2, np.int32); me.edges.foreach_get('vertices', ev); ev = ev.reshape(-1, 2)
        for _ in range(6):                  # smoothed along the locks so one lock does not tear between "under" and "over"
            acc = miss.copy(); cnt = np.ones(len(r)); np.add.at(acc, ev[:, 0], miss[ev[:, 1]]); np.add.at(acc, ev[:, 1], miss[ev[:, 0]]); np.add.at(cnt, ev[:, 0], 1); np.add.at(cnt, ev[:, 1], 1); miss = acc / cnt
        wl = np.clip((miss - 0.3) / 0.4, 0, 1); wl = wl * wl * (3 - 2 * wl)
    drapes = [o for o in OBJ.values() if o.get('role') == 'drape']
    per = fit_rounds(ob, [head, body] + drapes, hh, clear=0.006)          # over the cloak; its lower edge may go under a pauldron (hidden there, as worn)
    if hair is not None:
        # hair is soft: under the hood it is PRESSED IN (towards the middle of the skull), the hood is not blown up over it
        C = (0.0, float((E['HL'][1] + E['sk_back']) / 2), float(E['EYE'][2] + 0.1 * hh)); hb = F.tree(ob)
        t0, t1 = F.tuck_inside(hair, hb, C, hh, margin=0.012, cell=0.03, weight=(1 - wl), iters=4)
        F.soft_fit(hair, hb, hh, clear=0.008, cell=0.03, relax=1.8, iters=16, stride=1, weight=wl)
        for _ in range(3):                # the two halves share locks: a few rounds until both hold
            fit_rounds(hair, [head], hh, clear=0.006, weight=(1 - wl)); fit_rounds(hair, [ob, head], hh, clear=0.006, weight=wl)
            t2 = F.tuck_inside(hair, hb, C, hh, margin=0.01, cell=0.02, weight=(1 - wl), iters=3)[1]      # last word: nothing shows through the hood
            low = V(hair); low = low[(wl > 0.5) & (low[:, 2] < E['EYE'][2] - 0.05 * hh)]
            if t2 == 0 and (not len(low) or F.inside_count(hb, low, hh)[0] == 0): break
        F.eject(hair, hb, hh, weight=(wl > 0.5) & (V(hair)[:, 2] < E['EYE'][2] - 0.05 * hh))          # single lock points left inside the hood
        note(ps['name'], f'hair pressed in under it: points through it {t0} -> {t1} -> {t2}')
        # The other half of "locks lie over it": no cloth of the hood in front of the locks on the chest. Testing only the hair's vertices
        # missed it - on light meshes (2-3 cm faces) a lock's vertices stood outside while the hood's rim cut through the lock between
        # them (red wedges across the locks at the neck). THE LOCKS ARE NOT MOVED to cure it: every variant that pushed them (even only
        # as soft patches, even with edge middles tested) left the light hair torn and ragged. What is left of the cloth in front of
        # the locks after the trim above is cut away instead - it is cloth nobody should see.
        def locks_only():
            lk = hair.copy(); lk.data = hair.data.copy(); lk.name = 'locks_over'; bpy.context.scene.collection.objects.link(lk)
            import bmesh; bm = bmesh.new(); bm.from_mesh(lk.data); bm.verts.ensure_lookup_table()
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if wl[v.index] <= 0.5], context='VERTS'); bm.to_mesh(lk.data); bm.free(); return lk
        def locks_seen():                  # what the eye sees from the front: the share of the chest locks not covered by the hood
            r_ = V(hair); zn = (wl > 0.5) & (r_[:, 2] < E['z_nk']) & (r_[:, 1] < NB[1])
            if zn.sum() < 10: return None
            F.paint_zone(hair, zn); px_ = F.hidden_pixels(sc, hair, [ob], (0, float(NB[1]), float(NB[2])), hh * 1.5, out=OUT, res=480, views=[(0, 0), (40, 0), (320, 0), (0, 30)], tag='locks_' + ps['name'], share=True)
            F.clear_gate_colours([hair]); return px_
        hv = V(ob); wm = ((hv[:, 2] < E['z_nk'] + 0.1 * hh) & (hv[:, 1] < NB[1])).astype(float); seen = locks_seen(); s0 = min(seen.values()) if seen else 1.0
        if wm.any() and seen and min(seen.values()) < 0.985:
            import bmesh
            lk = locks_only(); lb = F.tree(lk); bpy.data.objects.remove(lk, do_unlink=True)
            dirs = [Vector((-math.sin(math.radians(a)), math.cos(math.radians(a)), 0.0)) for a in (0, 40, -40)]      # the ways the front views look
            bm = bmesh.new(); bm.from_mesh(ob.data); mw = ob.matrix_world; kill = []
            for f in bm.faces:
                c = mw @ f.calc_center_median()
                if c.z < E['z_nk'] + 0.1 * hh and c.y < NB[1] and any(lb.ray_cast(c + d * 1e-4, d, 0.4 * hh)[0] is not None for d in dirs): kill.append(f)
            bmesh.ops.delete(bm, geom=kill, context='FACES'); bm.to_mesh(ob.data); bm.free(); ob.data.update(); _, scr = F.clean_cut(ob, hh)
            seen = locks_seen()
            note(ps['name'], f'cloth left in front of the chest locks cut away ({len(kill)} faces): share of the locks seen {s0:.1%} -> {min(seen.values()):.1%}')
        # beside the cheeks single lock points can still sit inside the hood's wall (the cut changed the wall): carried out one by one
        F.eject(hair, F.tree(ob), hh, weight=(wl > 0.5) & (V(hair)[:, 2] < E['EYE'][2] - 0.05 * hh), rounds=5)
    a_ = V(ob)
    gate(ps['name'], 'outside the head and the body', not sum(per.values()), ', '.join(f'{k} {v}' for k, v in per.items() if v) or 'no points inside')
    if hair is not None:
        r = V(hair); low = r[(wl > 0.5) & (r[:, 2] < E['EYE'][2] - 0.05 * hh)]; n_l = F.inside_count(F.tree(ob), low, hh)[0] if len(low) else 0
        gate(ps['name'], 'locks below the eyes lie over it', n_l == 0, f'{n_l} hair points below the eyes inside it')
        # ... and what the eye sees: from the front the locks on the chest (below the neck joint) are not covered by the hood anywhere.
        # Beside the face the hood's front rim rightly overhangs the hair (7-9% of the locks), so that part is not counted.
        px = locks_seen()
        if px: gate(ps['name'], 'locks are not cut by its cloth', min(px.values()) >= 0.985, 'share of the chest locks seen in front of it: ' + ', '.join(f'{k}={v:.1%}' for k, v in px.items()) + ' (needed 98.5%)')
        # hair that must stay under it: nothing shows through. Well inside the "under" half (wl < 0.25): right at the hood's rim hair
        # comes out and is seen, as worn (rim only: 0.2-0.5% seen; real show-through measured 0.9-21%)
        # ... and BEHIND THE FACE: at the temples hair is seen inside the face opening from the side, as it should be.
        r = V(hair); zone = (wl < 0.25) & (r[:, 2] > float(a_[:, 2].min()) + 0.08 * hh) & (r[:, 1] > E['HL'][1] + 0.3 * hh)
        F.paint_zone(hair, zone); px = F.hidden_pixels(sc, hair, [o for o in OBJ.values() if o not in (hair,)], (0, float(E['sk_back']), float(E['EYE'][2])), hh * 1.1, out=OUT,
                                                       views=[(y, e) for e in (0, 35) for y in (90, 135, 180, 225, 270)], tag='under_' + ps['name'], share=True)
        worst = max(px.values()); gate(ps['name'], 'hair under it does not show through', worst <= 0.004, 'seen share: ' + ', '.join(f'{k}={v:.2%}' for k, v in px.items() if v > 0) if worst > 0 else 'seen from no side')
        F.clear_gate_colours([hair])
    fb = a_[(np.abs(a_[:, 0]) < 0.11 * hh) & (a_[:, 2] > E['MOUTH'][2] - 0.05 * hh) & (a_[:, 2] < E['EYE'][2] + 0.04 * hh) & (a_[:, 1] < E['HL'][1] + 0.02 * hh)]
    gate(ps['name'], 'face open', len(fb) == 0, f'{len(fb)} points in front of the face')
    gt = (float(a_[:, 2].max()) - E['TOP']) / hh; gate(ps['name'], 'sits on the head (not hovering)', gt < ps.get('top_gap', 0.35), f'top {gt:.2f} head heights above the skull (allowed {ps.get("top_gap", 0.35)})')
    ey = a_[np.abs(a_[:, 2] - E['EYE'][2]) < 0.04 * hh]; wk = float(np.ptp(ey[:, 0])) / E['sk_w'] if len(ey) > 5 else 0.0
    gate(ps['name'], 'in proportion to the head', 1.05 <= wk <= 2.2, f'at eye level it is {wk:.2f} skull widths wide (allowed 1.05-2.2: tighter squeezes the head, wider is a tent)')


# ================================================================== drape: a cloak, laid on the shoulders and back
def do_drape(ps):
    ob = load_part(ps)
    if ps.get('from_back', True): F.transform(ob, Matrix.Rotation(math.pi, 4, 'Z'))          # generated from a back view: its outside faced the camera
    # main anchor: the shoulders. "top" and "hem" are heights on the body (defaults: the neck, the middle of the shin);
    # "width": how wide it hangs at the hem, in shoulder widths (default: the model's own proportions)
    a_ = V(ob); zt, zb = level(ps.get('top'), 'neck'), level(ps.get('hem'), 'mid_shin'); s = (zt - zb) / float(np.ptp(a_[:, 2]))
    kw = ps['width'] * 2 * M['shoulder_out'] / (float(np.ptp(a_[:, 0])) * s) if ps.get('width') else 1.0
    c = (a_.min(0) + a_.max(0)) / 2
    ob.matrix_world = Matrix.Translation((0, M['chest_back'] + 0.03 * SZ, zt)) @ Matrix.Diagonal((s * kw, s, s, 1)) @ Matrix.Translation((-c[0], -c[1], -a_[:, 2].max())); F.apply(ob); tag(ob, ps)
    if is_fabric(ps):
        fabric_placed[ob.name] = fabric_state(ob)
        fabric_steps[ob.name] = {'placed': fabric.measure(fabric_placed[ob.name])}
    arms = np.zeros(len(BP), bool)
    for sd in 'RL':
        line = limb_line('arm', sd)
        for a, b in zip(line[:-1], line[1:]):
            ab = b - a; t = np.clip(((BP - a) @ ab) / (ab @ ab), 0, 1); arms |= np.linalg.norm(BP - (a + t[:, None] * ab), axis=1) < 0.05 * HF
    base = [BP[~arms]] + [F.surface_points(o, 40000)[0] for o in OBJ.values() if o.get('role') in ('wrap', 'shell', 'sleeve', 'rigid', 'hair', 'helmet') and not (o.get('role') == 'sleeve' and 'arm' in str(o.get('part')))]
    basep = np.concatenate(base)
    with cloth_edit(ob, 'draped'):
        F.drape(ob, basep, HF, gap=ps.get('gap', 0.006), collar=ps.get('collar', 0.03))
    under = [body] + [o for o in OBJ.values() if o.get('role') in ('wrap', 'shell', 'sleeve', 'rigid', 'hair', 'helmet') and o != ob]
    if 'back_seam_gap_m' in ps:
        from collar_fit import seat_back_panel
        with cloth_edit(ob, 'collar_adjusted'):
            contacts = seat_back_panel(ob, under, M['chest'], zt, M['shoulder_out'], HF, float(ps['back_seam_gap_m']))
        note(ps['name'], f'upper back panel fitted using {contacts} paired surface rays')
    with cloth_edit(ob, 'body_clearance'):
        per = fit_rounds(ob, under, SZ)
    a_ = V(ob)
    if fabric_trials.get(ob.name, {}).get('body_clearance', {}).get('applied_strength', 1) != 1:
        per = {o.name: F.inside_count(F.tree(o), a_, SZ)[0] for o in under}
    gate(ps['name'], 'outside the body and the clothes', not sum(per.values()), ', '.join(f'{k} {v}' for k, v in per.items() if v) or 'no points inside')
    up = a_[(a_[:, 2] > M['chest']) & (a_[:, 2] < NB[2]) & (np.abs(a_[:, 0]) < 0.08 * HF)]
    gb = F.nearest_dist(F.tree_of([body]), up[up[:, 1] < np.percentile(up[:, 1], 50)]) if len(up) > 20 else np.array([9.0])
    gate(ps['name'], 'lies on the back (not hanging in the air)', float(np.percentile(gb, 10)) < 0.03 * SZ, f'inner side to the back on the upper back {np.percentile(gb, 10) / SZ:.3f} of the body height (allowed 0.03)')
    hem = float(a_[:, 2].min()); gate(ps['name'], 'hem where asked', abs(hem - zb) < 0.04 * HF, f'hem at {hem:.3f} m (asked {zb:.3f})')
    wd = float(np.ptp(a_[a_[:, 2] < zb + 0.15 * (zt - zb)][:, 0])) / (2 * M['shoulder_out'])
    gate(ps['name'], 'in proportion to the body', 0.9 <= wd <= 2.2, f'{wd:.2f} shoulder widths wide at the hem (allowed 0.9-2.2: narrower is a strip, wider is a tent)')


# ================================================================== rest_on: quiver, sheath, bag on the back
def do_rest_on(ps):
    ob = load_part(ps); co = V(ob); c, ax = pca_axis(co); ax = ax if ax[2] > 0 else -ax
    L = float(np.ptp((co - c) @ ax)); s = ps['len_h'] * HF / L
    lean = math.degrees(math.atan2(ax[0], ax[2])); roll = ps.get('roll', 0.0)
    xz = ps.get('at_h', [0.0, 0.6]); at = Vector((xz[0] * HF, M['chest_back'] + 0.1 * HF, xz[1] * HF))
    tilt = ps.get('tilt', 0.0)               # top leaning back (degrees)
    ob.matrix_world = Matrix.Translation(at) @ Matrix.Rotation(math.radians(tilt), 4, 'X') @ Matrix.Rotation(math.radians(roll - lean), 4, 'Y') @ Matrix.Scale(s, 4) @ Matrix.Translation(tuple(-c)); F.apply(ob); tag(ob, ps)
    base = np.concatenate([BP] + [F.surface_points(o, 40000)[0] for o in OBJ.values() if o.get('role') in ('drape', 'hair', 'rigid', 'helmet', 'wrap')])
    under = [body] + [o for o in OBJ.values() if o.get('role') in ('drape', 'hair', 'rigid', 'helmet', 'wrap') and o != ob]; ut = F.tree_of(under)

    def ray_gaps(p_):                    # from the front side of the part straight forward (-Y) to whatever it lies on
        fr = p_[p_[:, 1] < np.percentile(p_[:, 1], 30)][::3]; g = np.full(len(fr), np.nan)
        for i, q in enumerate(fr):
            loc, no, _, dist = ut.ray_cast(Vector((q[0], q[1] + 0.05 * HF, q[2])), Vector((0, -1, 0)), 0.5 * HF)
            if loc is not None: g[i] = dist - 0.05 * HF
        ok = ~np.isnan(g); return fr[ok], g[ok]
    for _ in range(4):                    # moved forward until its nearest part touches, then leaned so the top and the bottom lie alike
        fr, g = ray_gaps(V(ob)); F.transform(ob, Matrix.Translation((0, ps.get('gap', 0.0) * HF - float(np.percentile(g, 3)), 0)))
        fr, g = ray_gaps(V(ob)); zm = np.median(fr[:, 2]); lo, hi = g[fr[:, 2] < zm], g[fr[:, 2] >= zm]
        ang = math.atan2(float(np.median(hi) - np.median(lo)), float(np.median(fr[fr[:, 2] >= zm][:, 2]) - np.median(fr[fr[:, 2] < zm][:, 2])))
        if abs(ang) < math.radians(1.0): break
        pv = Vector(tuple(V(ob).mean(0))); F.transform(ob, Matrix.Translation(pv) @ Matrix.Rotation(ang, 4, 'X') @ Matrix.Translation(-pv))
    fr, g = ray_gaps(V(ob)); F.transform(ob, Matrix.Translation((0, ps.get('gap', 0.0) * HF - float(np.percentile(g, 3)), 0)))
    a_ = V(ob); n_in = F.inside_count(BBVH, a_, SZ)[0]; fr, g = ray_gaps(a_)
    eb = np.linspace(fr[:, 2].min(), fr[:, 2].max(), 9); bm_ = np.array([g[(fr[:, 2] >= eb[i]) & (fr[:, 2] <= eb[i + 1])].min() for i in range(8) if ((fr[:, 2] >= eb[i]) & (fr[:, 2] <= eb[i + 1])).sum() > 3])
    g0, g1 = float(np.median(bm_)), float(bm_.max())             # it touches along its length: the closest point of every eighth of it
    note(ps['name'], f'scale {s:.3f}, own lean {lean:.1f} deg set to {roll} deg; moved onto the back')
    gate(ps['name'], 'lies on the back along its length', g0 < 0.006 * HF and g1 < 0.02 * HF and n_in == 0,
         f'closest gap per eighth of its length: median {g0 / HF:.4f}, largest {g1 / HF:.4f} H (allowed 0.006 / 0.020); {n_in} points inside the body')


# ================================================================== prop: in a hand (bound to the hand bone by the rig)
def do_prop(ps):
    side = ps.get('hand', 'L'); sg = -1 if side == 'R' else 1
    ob = load_part(ps); co = V(ob); c, ax = pca_axis(co); ax = ax if ax[2] > 0 else -ax
    t = (co - c) @ ax; L = float(np.ptp(t)); s = ps['len_h'] * HF / L; grip = c + ax * (t.min() + ps.get('grip', 0.5) * L)
    w, f = np.array(M[f'wrist_{side}']), np.array(M[f'fingertip_{side}']); palm = w + 0.38 * (f - w) + np.array((0, -ps.get('front', 0.025) * HF, 0))
    R = F.align_dirs(ax, ps.get('dir', (0, 0, 1)))
    ob.matrix_world = Matrix.Translation(tuple(palm)) @ R @ Matrix.Scale(s, 4) @ Matrix.Translation(tuple(-grip)); F.apply(ob); tag(ob, ps, side); ob['bone'] = ('Left' if side == 'L' else 'Right') + 'Hand'
    n_in = F.inside_count(BBVH, V(ob), SZ)[0]; gate(ps['name'], 'not through the body', n_in < 0.02 * len(co), f'{n_in} points inside the body (the hand around the grip is allowed)')


DO = {'garment': do_garment, 'crown': do_crown, 'head': do_head, 'hair': do_hair, 'wrap': do_wrap, 'shell': do_shell, 'sleeve': do_sleeve, 'rigid': do_rigid, 'helmet': do_helmet, 'drape': do_drape, 'rest_on': do_rest_on, 'prop': do_prop}
for ps in PARTS[1:]:
    if ps.get("fit") == "registered" and ps["role"] != "head":
        ob = load_part(ps)
        tag(ob, ps)
        if ps.get("role") == "prop" and not ob.get("bone"):
            ob["bone"] = ("Left" if ps.get("hand","L") == "L" else "Right") + "Hand"
        support = OBJ[ps.get("support","body")]
        distances = F.nearest_dist(F.tree(support), V(ob))
        contact = float(np.percentile(distances, 2))
        limit = ps.get("contact_m", 0.035)
        gate(ps["name"], "contact with " + support.name, contact <= limit, f"p02 {contact:.4f} m, limit {limit:.4f} m")
    else:
        DO[ps["role"]](ps)

# ================================================================== totals, save, renders
objs = list(OBJ.values()); tot = sum(F.tris(o) for o in objs)
fabric_results = {}
for item in objs:
    if item.get('check_fabric'):
        source = fabric_source[item['part']]
        fitted = fabric.measure(fabric_state(item), fabric_placed.get(item.name))
        fabric_results[item.name] = {'source': source, **fabric_steps.get(item.name, {}), 'fitted': fitted}
        if item.name in fabric_trials:
            fabric_results[item.name]['fit_trials'] = fabric_trials[item.name]
        gate(item.name, 'fabric self-crossings after fitting', fitted['crossing_pairs'] == 0,
             f"source {source['crossing_pairs']}, fitted {fitted['crossing_pairs']} transverse triangle pairs")
if fabric_results:
    with open(OUT + 'fabric-fit.json', 'w', encoding='utf8') as handle:
        json.dump(fabric_results, handle, indent=2)
budget = SPEC.get('budget_tris')
if budget: gate('all', 'triangle budget', tot <= budget, f'{tot} triangles (budget {budget}): ' + ', '.join(f'{o.name} {F.tris(o)}' for o in objs))
else: note('all', f'{tot} triangles: ' + ', '.join(f'{o.name} {F.tris(o)}' for o in objs))
if HIDE and 'body' in OBJ: note('body', f'{F.hide_under(OBJ["body"], HIDE)} body vertices under closed armour hidden by a Mask modifier (group under_armour)')
ok = all(g[2] for g in REPORT); npass = sum(g[2] for g in REPORT)
print('GATE ' + ('PASS' if ok else 'FAIL') + f' ({npass}/{len(REPORT)})')
marks = {'ground': min(float(V(o)[:, 2].min()) for o in objs), 'body': M, 'head': {k: (v.tolist() if hasattr(v, 'tolist') else v) for k, v in EXTRA.items()}, 'height': HF, 'body_height': HB, 'size': SZ, 'headless': HEADLESS,
         'parts': {o.name: {'role': o['role'], 'part': o['part'], 'side': o['side'], 'bone': o.get('bone')} for o in objs}}
json.dump(marks, open(OUT + 'marks.json', 'w'), indent=1)
json.dump([{'part': a, 'check': b, 'ok': c, 'text': d} for a, b, c, d in REPORT] + [{'part': a, 'note': b} for a, b in NOTES], open(OUT + 'gate.json', 'w', encoding='utf8'), ensure_ascii=False, indent=1)
F.clear_gate_colours(objs)
bpy.ops.wm.save_as_mainfile(filepath=OUT + SPEC.get('name', 'character') + '_assembled.blend')
if SPEC.get('preview', 'full') == 'quick':
    F.setup_look(sc, 'tex')
    for yaw in (0, 90, 180):
        F.shot(sc, OUT + f'turn_full_tex_{yaw:03d}.png', yaw, 0, HF * 1.12, (0, 0, HF * 0.5), (520, 760))
else:
    F.turnaround(sc, OUT, 'turn', objs, HF)
top_z = max(float(V(o)[:, 2].max()) for o in objs)
if 'head' in OBJ and SPEC.get('preview', 'full') != 'quick':
    E = EXTRA; F.setup_look(sc, 'tex')
    for yaw in range(0, 360, 45): F.shot(sc, f'{OUT}turn_head_tex_{yaw:03d}.png', yaw, 0, E['hh'] * 1.5, (0, float((E['HL'][1] + E['sk_back']) / 2), float(E['MOUTH'][2])), (600, 600))
# Optional: a front view framed like the reference sheet, only for the side-by-side picture (compare_sheet.py). Nothing is placed by it.
# "sheet": {"file": ..., "soles": row of the soles, "top": row of the top of the figure, "centre": column of the body's middle}
sh_ = SPEC.get('sheet')
if sh_ and os.path.exists(pth(sh_['file'])):
    sheet_img = bpy.data.images.load(pth(sh_['file'])); W, Hs = sheet_img.size
    ppm = (sh_['soles'] - sh_['top']) / top_z; F.setup_look(sc, 'tex'); sc.render.film_transparent = True
    cx_m = (W / 2 - sh_['centre']) / ppm; cz_m = (sh_['soles'] - Hs / 2) / ppm
    F.shot(sc, OUT + 'front_sheetscale.png', 0, 0, max(W, Hs) / ppm, (cx_m, 0, cz_m), (W, Hs)); sc.render.film_transparent = False
print('SAVED', OUT)
