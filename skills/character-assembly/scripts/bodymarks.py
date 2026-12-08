# Landmarks found ON THE MODELS (never "by eye"): joints of an A-pose body and the features of a bald head.
# Used by assemble.py (where parts go) and rig.py (where bones go). Conventions as in fitlib: Z up, faces -Y, right side = -X.
import numpy as np
from fitlib import V, surface_points


def _comps(xs, gap):
    """1D clusters of sorted values separated by more than gap -> list of (start, end)"""
    if not len(xs): return []
    xs = np.sort(xs); br = np.where(np.diff(xs) > gap)[0]
    return list(zip(np.r_[xs[0], xs[br + 1]], np.r_[xs[br], xs[-1]]))


def _centre(pts):
    lo = np.percentile(pts, 2, 0); hi = np.percentile(pts, 98, 0); return (lo + hi) / 2, (hi - lo) / 2


def body_marks(body, headless=True, n=200000):
    """Joints of a body standing in an A-pose (arms ~45 degrees away from the body, feet apart, soles at z=0, centred).
    Returns a dict of floats / 3-lists (JSON ready) and a list of problems (empty = the pose is usable)."""
    P, N = surface_points(body, n); H = float(P[:, 2].max()); bad = []
    sl = lambda z, pts=P, dz=0.004: pts[np.abs(pts[:, 2] - z) < dz * H]
    m = {'height': H}
    # crotch: going up, the first height where the body is as deep in the middle as through the thighs. Below it the legs are apart,
    # or (generated bodies often have the thighs fused) the middle is a thin seam between two thick thighs.
    full = H / 0.87 if headless else H; crotch = None
    for z in np.arange(0.28 * H, 0.66 * H, 0.002 * H):
        s = sl(z); s = s[np.abs(s[:, 0]) < 0.2 * H]; mid = s[np.abs(s[:, 0]) < 0.008 * H]; th = s[(np.abs(s[:, 0]) > 0.03 * H) & (np.abs(s[:, 0]) < 0.1 * H)]
        if len(th) < 20: continue
        if len(mid) > 3 and np.ptp(mid[:, 1]) > 0.8 * np.ptp(th[:, 1]): crotch = float(z); break
    if crotch is None or not 0.40 < crotch / full < 0.56:
        bad.append(f'crotch not found by shape ({"none" if crotch is None else f"{crotch / full:.2f} of the full height"}): taken at 0.47 of the full height')
        crotch = 0.47 * full
    m['crotch'] = crotch
    # leg points: below the crotch, the pieces of each slice nearest the middle (the hands hang at the same heights further out)
    zb = np.floor(P[:, 2] / (0.004 * H)).astype(int); legmask = np.zeros(len(P), bool)
    for b in np.unique(zb[P[:, 2] < crotch]):
        idx = np.where(zb == b)[0]; xs = P[idx, 0]
        for c0, c1 in _comps(xs, 0.006 * H):
            if min(abs(c0), abs(c1)) < 0.12 * H or c0 < 0 < c1: legmask[idx[(xs >= c0) & (xs <= c1)]] = True
    # arms: above the crotch a slice is [right arm | torso | left arm]; the armpit is the top of that run
    armpit = None; torso_edge = None
    for z in np.arange(crotch + 0.04 * H, 0.92 * H, 0.002 * H):
        c = _comps(sl(z)[:, 0], 0.006 * H)
        if len(c) >= 3:
            mid = [k for k in c if k[0] < 0 < k[1]]
            if mid: armpit = float(z); torso_edge = (float(mid[0][0]), float(mid[0][1]))
        elif armpit is not None and z > armpit + 0.02 * H: break
    if armpit is None: bad.append('arms touch the body (no gap at the armpits): regenerate the body in a real A-pose'); armpit = 0.72 * H; torso_edge = (-0.1 * H, 0.1 * H)
    m['armpit'] = armpit
    # neck: headless body -> its top; otherwise the narrowest slice between the shoulders and the head
    if headless:
        top = P[P[:, 2] > H - 0.012 * H]; c, h = _centre(top); m['neck_base'] = [float(c[0]), float(c[1]), H]; m['neck_w'] = float(2 * h[0])
    else:
        best = None
        for z in np.arange(armpit + 0.05 * H, 0.93 * H, 0.002 * H):
            s = sl(z); s = s[np.abs(s[:, 0]) < 0.12 * H]
            if len(s) < 30: continue
            w = float(np.ptp(s[:, 0]))
            if best is None or w < best[0]: best = (w, z, s)
        w, z, s = best; c, h = _centre(s); m['neck_base'] = [float(c[0]), float(c[1]), float(z)]; m['neck_w'] = w
    nb = np.array(m['neck_base'])
    # torso: centre line, waist (narrowest between the hips and the chest), widths used to compare with the sheet
    widths = []
    for z in np.arange(crotch + 0.03 * H, armpit - 0.02 * H, 0.003 * H):
        s = sl(z); s = s[(s[:, 0] > torso_edge[0] - 0.02 * H) & (s[:, 0] < torso_edge[1] + 0.02 * H)]
        c = [k for k in _comps(s[:, 0], 0.006 * H) if k[0] < 0 < k[1]]
        if c: widths.append((float(z), float(c[0][1] - c[0][0]), s))
    wz = np.array([w[0] for w in widths]); ww = np.array([w[1] for w in widths])
    lo = (wz > crotch + 0.08 * H) & (wz < armpit - 0.06 * H)
    iw = int(np.argmin(np.where(lo, ww, 9))); m['waist'] = float(wz[iw]); m['waist_w'] = float(ww[iw])
    s = widths[iw][2]; m['waist_y'] = float(_centre(s)[0][1])
    hz = crotch + 0.02 * H; s = sl(hz); m['hip_w'] = float(np.ptp(s[np.abs(s[:, 0]) < 0.2 * H][:, 0]))
    ch = sl(armpit - 0.015 * H); ch = ch[(ch[:, 0] > torso_edge[0]) & (ch[:, 0] < torso_edge[1])]; m['chest'] = float(armpit - 0.015 * H)
    m['chest_y'] = float(_centre(ch)[0][1]); m['chest_front'] = float(np.percentile(ch[:, 1], 1)); m['chest_back'] = float(np.percentile(ch[:, 1], 99))
    sh = sl(armpit + 0.03 * H); m['shoulder_out'] = float(np.percentile(np.abs(sh[:, 0]), 99.5))
    hip_y = float(_centre(sl(crotch + 0.05 * H, dz=0.006)[np.abs(sl(crotch + 0.05 * H, dz=0.006)[:, 0]) < 0.15 * H])[0][1])
    for side, sg in (('R', -1), ('L', 1)):
        leg = P[legmask & (P[:, 0] * sg > 0.002 * H)]
        # ankle: going up from the sole, where the slice stops being a foot (much longer than wide)
        ank = None
        for z in np.arange(0.02 * H, 0.14 * H, 0.002 * H):
            s = sl(z, leg);
            if len(s) < 20: continue
            if np.ptp(s[:, 1]) < 1.5 * np.ptp(s[:, 0]): ank = float(z); break
        if ank is None: bad.append(f'{side} foot not found'); ank = 0.045 * H
        s = sl(ank + 0.01 * H, leg); c, _ = _centre(s); ankle = np.array([c[0], c[1], ank + 0.005 * H])
        foot = leg[leg[:, 2] < ank]; tip = foot[np.argmin(foot[:, 1])]; heel_y = float(np.percentile(foot[:, 1], 99))
        ball = np.array([float(np.median(foot[foot[:, 1] < tip[1] + 0.03 * H][:, 0])), heel_y + 0.74 * (tip[1] - heel_y), 0.02 * H])
        th = sl(crotch - 0.03 * H, leg); tc, _ = _centre(th); hip = np.array([tc[0], hip_y, crotch + 0.045 * H])
        kz = (hip[2] + ankle[2]) / 2 + 0.01 * H; kc, _ = _centre(sl(kz, leg)); knee = np.array([kc[0], kc[1], kz])
        m.update({f'hip_{side}': hip.tolist(), f'knee_{side}': knee.tolist(), f'ankle_{side}': ankle.tolist(), f'ball_{side}': ball.tolist(),
                  f'toe_{side}': [float(tip[0]), float(tip[1]), 0.02 * H]})
        # arm: everything beyond the torso edge above the hands' lowest point; its centre line runs from the shoulder to the fingertips
        xe = torso_edge[1] if sg > 0 else -torso_edge[0]
        arm = P[(P[:, 0] * sg > xe + 0.002 * H) & (P[:, 2] > crotch - 0.25 * H) & (P[:, 2] < nb[2] + 0.02 * H)]
        tipi = int(np.argmax(arm[:, 0] * sg - 0.3 * arm[:, 2])); ftip = arm[tipi]
        root = np.array([sg * (xe + 0.01 * H), float(np.median(arm[np.abs(arm[:, 0] * sg - xe) < 0.03 * H][:, 1])), armpit + 0.045 * H])
        d = ftip - root; L = float(np.linalg.norm(d)); d /= L; t = (arm - root) @ d
        pts = []
        for k in np.linspace(0.02, 0.98, 49):
            s = arm[np.abs(t - k * L) < 0.012 * H]
            off = s - root - np.outer((s - root) @ d, d); s = s[np.linalg.norm(off, axis=1) < 0.09 * H]
            if len(s) > 8: c, hh = _centre(s); pts.append((k, c, float(np.mean(hh))))
        line = np.array([p[1] for p in pts]); ks = np.array([p[0] for p in pts]); rad = np.array([p[2] for p in pts])
        at = lambda k: np.array([np.interp(k, ks, line[:, j]) for j in range(3)])
        # proportions along the arm (shoulder 0 .. fingertip 1): elbow 0.42, wrist 0.755; the wrist moved to the thinnest place nearby
        win = (ks > 0.68) & (ks < 0.82); kw = float(ks[win][np.argmin(rad[win])]) if win.sum() > 2 else 0.755
        shoulder = root.copy()                                   # the joint sits above the armpit, just outside the torso edge
        m.update({f'shoulder_{side}': shoulder.tolist(), f'elbow_{side}': at(0.42).tolist(), f'wrist_{side}': at(kw).tolist(), f'fingertip_{side}': ftip.tolist(),
                  f'clavicle_{side}': [sg * 0.015 * H, float(nb[1]), float(min(nb[2] - 0.02 * H, armpit + 0.06 * H))]})
    m['pelvis'] = [0.0, hip_y, crotch + 0.045 * H]
    m['spine'] = [0.0, m['waist_y'], m['waist']]
    m['spine2'] = [0.0, m['chest_y'], m['chest']]
    m['torso_edge'] = list(torso_edge)
    # sanity: proportions of a standing human body
    leg_len = m['hip_R'][2] / full; m['full_height_est'] = full
    if not 0.44 < leg_len < 0.62: bad.append(f'hip joints at {leg_len:.2f} of the full height (expected 0.44-0.62)')
    a = [np.linalg.norm(np.array(m[f'fingertip_{s}']) - np.array(m[f'shoulder_{s}'])) for s in 'RL']
    if abs(a[0] / a[1] - 1) > 0.05: bad.append(f'arms differ in length by {abs(a[0] / a[1] - 1):.0%} (body not symmetric or arms bent)')
    for s in 'RL':
        ang = np.degrees(np.arctan2(m[f'shoulder_{s}'][2] - m[f'wrist_{s}'][2], abs(m[f'wrist_{s}'][0] - m[f'shoulder_{s}'][0])))
        m[f'arm_angle_{s}'] = float(ang)
        if not 20 < ang < 70: bad.append(f'{s} arm hangs {ang:.0f} degrees below horizontal (A-pose expects 30-60)')
    return {k: (float(v) if isinstance(v, (np.floating, float)) else v) for k, v in m.items()}, bad


def face_marks(head, override=None):
    """Features of a BALD head model (raw, before any placement): narrowest neck, nose tip, eyes, mouth, hairline, skull.
    Eyes and mouth are found as places whose colour differs from the skin (eyes = the lowest such band above the nose; the band
    above it is the eyebrows), mouth = the strongest band below the nose near the middle. override: {'eyes': z_frac, 'mouth': z_frac}
    fractions of the head model height from its bottom, read off the landmark picture when the colours fail."""
    q = V(head); z0, z1 = float(q[:, 2].min()), float(q[:, 2].max()); hh = z1 - z0; bad = []
    # the nose tip: the most forward point of the upper part (a collar or gorget below may stick out, so not the whole model)
    face = (q[:, 2] > z0 + 0.3 * hh) & (q[:, 2] < z1 - 0.15 * hh); nose = q[np.where(face)[0][np.argmin(q[face][:, 1])]]
    P, N, C = surface_points(head, 150000, colours=True)
    front = (N[:, 1] < -0.25) & (P[:, 1] < nose[1] + 0.25 * hh) & (np.abs(P[:, 0] - nose[0]) < 0.3 * hh)
    skin = np.median(C[front & (P[:, 2] > nose[2] - 0.05 * hh) & (P[:, 2] < nose[2] + 0.02 * hh) & (np.abs(P[:, 0] - nose[0]) < 0.03 * hh)], 0)
    feat = front & (np.linalg.norm(C - skin, axis=1) > 0.16)
    bins = np.arange(nose[2] - 0.3 * hh, nose[2] + 0.35 * hh, 0.008 * hh)

    def band(sel):
        h_, e_ = np.histogram(P[sel][:, 2], bins); return h_, (e_[:-1] + e_[1:]) / 2
    side = feat & (np.abs(P[:, 0] - nose[0]) > 0.05 * hh) & (np.abs(P[:, 0] - nose[0]) < 0.22 * hh) & (P[:, 2] > nose[2] + 0.01 * hh)
    h_, c_ = band(side); eye_z = None
    if h_.max() > 30:
        pk = [i for i in range(1, len(h_) - 1) if h_[i] >= h_[i - 1] and h_[i] >= h_[i + 1] and h_[i] > 0.35 * h_.max()]
        if pk: eye_z = float(c_[pk[0]])
    mid = feat & (np.abs(P[:, 0] - nose[0]) < 0.07 * hh) & (P[:, 2] < nose[2] - 0.015 * hh) & (P[:, 2] > nose[2] - 0.25 * hh)
    h2, c2 = band(mid); mouth_z = float(c2[int(np.argmax(h2))]) if h2.max() > 20 else None
    src = 'colour'
    if override:
        if 'eyes' in override: eye_z = z0 + override['eyes'] * hh
        if 'mouth' in override: mouth_z = z0 + override['mouth'] * hh
        src = 'override'
    if eye_z is None or mouth_z is None:
        bad.append('eyes or mouth not found by colour: read them off the landmark picture and put them in "marks" of the head part')
        eye_z = eye_z or float(nose[2] + 0.09 * hh); mouth_z = mouth_z or float(nose[2] - 0.075 * hh); src = 'guess'
    unit = eye_z - mouth_z; hl_z = eye_z + 0.9 * unit
    # the neck level where the head meets the body: from the face proportions (chin = mouth - 0.45 u, neck joint half a unit lower).
    # The narrowest slice is not used: a collar or gorget hides the neck and its pointed lower edge is the narrowest place.
    z_neck = max(z0 + 0.01 * hh, mouth_z - 0.95 * unit); nk = q[np.abs(q[:, 2] - z_neck) < 0.01 * hh]
    neck_w = float(np.ptp(nk[:, 0])) if len(nk) > 5 else 0.0; neck_cy = float((nk[:, 1].min() + nk[:, 1].max()) / 2) if len(nk) > 5 else float(nose[1] + 0.3 * hh)
    if z_neck <= z0 + 0.011 * hh: bad.append('the head model ends above the neck: generate the head WITH the neck down to its base')
    bandp = q[(np.abs(q[:, 0] - nose[0]) < 0.02 * hh) & (np.abs(q[:, 2] - hl_z) < 0.012 * hh) & (q[:, 1] < nose[1] + 0.4 * hh)]
    hl_y = float(bandp[:, 1].min()) if len(bandp) else float(nose[1] + 0.1 * hh)
    skull = q[q[:, 2] > eye_z]
    m = {'z0': z0, 'top': z1, 'hh': hh, 'neck': z_neck, 'neck_w': neck_w, 'neck_cy': neck_cy, 'nose': [float(x) for x in nose], 'eyes': eye_z, 'mouth': mouth_z,
         'unit': unit, 'hairline': [float(nose[0]), hl_y, hl_z], 'skull_w': float(np.ptp(skull[:, 0])), 'skull_back': float(skull[:, 1].max()), 'source': src}
    if not (z_neck < mouth_z < nose[2] < eye_z < hl_z < z1): bad.append('face landmarks out of order (neck < mouth < nose < eyes < hairline < top)')
    if not 0.08 < unit / hh < 0.3: bad.append(f'eye-to-mouth {unit / hh:.3f} of the head height (expected 0.08-0.30)')
    return m, bad
