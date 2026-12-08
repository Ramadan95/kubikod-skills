# Проверка клипа числами и кадрами в фоновом Blender (без окон и звука).
#   & $Blender -b --factory-startup -noaudio hero_anim.blend -P clip_check.py -- --out <папка> [опции]
# Опции:
#   --action Walk --action Run   какие Actions (по умолчанию все с ключами на этом скелете)
#   --speed 1.5                  скорость контроллера, м/с, для клипа на месте (in-place); без неё берётся замер по опорной ступне
#   --loop                       считать все клипы циклами (иначе: свойство Action "loop" или Manual Frame Range + Cyclic)
#   --tip RightHandWeapon:0.55   точка на оси Y кости на расстоянии 0,55 м (кромка топора); можно несколько
#   --every 2                    снимать каждый N-й кадр (0 = само, ~14 кадров на клип; кадры событий снимаются всегда)
#   --views iso_front,iso_back,side   --res 480   --no-render   --armature Имя   --plant 0.01 (м, порог опоры)
#   --rig Humanoid|Generic       тип рига для Unity, пишется в clips.json (по умолчанию Humanoid)
#   --end-match Idle             конец каждого клипа не-цикла сравнить с кадром 0 стойки (переход без рывка), допуск 3 см
# Пишет <out>/<Action>/metrics.json, кадры <вид>_<кадр>.png. Лист и графики делает clip_sheet.py.
import bpy, sys, os, json, math, statistics
from mathutils import Vector, Euler, Matrix

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
opt = {'action': [], 'tip': [], 'speed': None, 'loop': False, 'every': 0, 'views': 'iso_front,iso_back,side',
       'res': 480, 'render': True, 'out': None, 'armature': None, 'plant': 0.01, 'rig': 'Humanoid', 'end-match': None}
i = 0
while i < len(argv):
    a = argv[i]
    if a == '--loop': opt['loop'] = True
    elif a == '--no-render': opt['render'] = False
    elif a in ('--action', '--tip'): opt[a[2:]].append(argv[i + 1]); i += 1
    elif a.startswith('--'): opt[a[2:]] = argv[i + 1]; i += 1
    i += 1
OUT = os.path.abspath(opt['out'] or os.path.join(os.path.dirname(bpy.data.filepath), 'clip_check'))
SLIP_MAX = 0.01      # м: ступня в опоре
PLANT_Z = float(opt['plant'])  # м: подушечка стопы не выше этого над своим низом = опора
SEAM_POS = 0.005     # м: поза первого и последнего кадра цикла
SEAM_VEL = 0.01      # м/кадр²: рывок на стыке цикла, если он больше и этого числа, и 1,2 от худшего рывка внутри клипа

scene = bpy.context.scene
arm = bpy.data.objects.get(opt['armature']) if opt['armature'] else next(o for o in scene.objects if o.type == 'ARMATURE')
FPS = scene.render.fps / scene.render.fps_base
FWD = Vector((0, -1, 0))  # герой смотрит в -Y

ALIASES = {
    'Root': ['Root'], 'Hips': ['Hips'], 'UpperChest': ['UpperChest', 'Spine2', 'Chest', 'Spine1'], 'Head': ['Head'],
    'LeftHand': ['LeftHand'], 'RightHand': ['RightHand'],
    'LeftFoot': ['LeftFoot'], 'RightFoot': ['RightFoot'],
    'LeftToes': ['LeftToes', 'LeftToeBase'], 'RightToes': ['RightToes', 'RightToeBase'],
    'LeftUpperLeg': ['LeftUpperLeg', 'LeftUpLeg'], 'RightUpperLeg': ['RightUpperLeg', 'RightUpLeg'],
    'LeftLowerLeg': ['LeftLowerLeg', 'LeftLeg'], 'RightLowerLeg': ['RightLowerLeg', 'RightLeg'],
}
def bone(key):
    for a in ALIASES.get(key, [key]):
        for n in (a, 'mixamorig:' + a):
            if n in arm.pose.bones:
                return arm.pose.bones[n]
    return None

POINTS = {}  # имя -> функция мировой точки
for k in ALIASES:
    pb = bone(k)
    if pb is not None:
        POINTS[k] = (lambda pb: lambda: arm.matrix_world @ pb.head)(pb)
for t in opt['tip']:
    name, _, L = t.partition(':'); pb = arm.pose.bones.get(name)
    if pb is None:
        print('нет кости для --tip', name); continue
    L = float(L or 0.5)
    POINTS['tip:' + name] = (lambda pb, L: lambda: arm.matrix_world @ (pb.matrix @ Vector((0, L, 0))))(pb, L)

def action_paths(act):
    paths = []
    for layer in act.layers:
        for strip in layer.strips:
            for cb in strip.channelbags:
                paths += [fc.data_path for fc in cb.fcurves]
    return paths

def actions():
    if opt['action']:
        return [bpy.data.actions[n] for n in opt['action']]
    names = {pb.name for pb in arm.pose.bones}
    return [act for act in bpy.data.actions if not act.name.endswith('_ctrl')   # исходники управления не клипы игры
            and any(p.startswith('pose.bones["') and p.split('"')[1] in names for p in action_paths(act))]

def hull(pts):
    pts = sorted(set(pts))
    if len(pts) < 3: return pts
    def cross(o, a, b): return (a[0]-o[0])*(b[1]-o[1]) - (a[1]-o[1])*(b[0]-o[0])
    lo, up = [], []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0: lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(up) >= 2 and cross(up[-2], up[-1], p) <= 0: up.pop()
        up.append(p)
    return lo[:-1] + up[:-1]

def dist_outside(p, poly):
    """0 если точка внутри многоугольника опоры, иначе расстояние до него (м)."""
    def seg(p, a, b):
        ax, ay, bx, by = *a, *b; dx, dy = bx-ax, by-ay; L = dx*dx+dy*dy
        t = 0 if L == 0 else max(0, min(1, ((p[0]-ax)*dx+(p[1]-ay)*dy)/L))
        return math.hypot(p[0]-ax-t*dx, p[1]-ay-t*dy)
    if len(poly) == 1: return math.hypot(p[0]-poly[0][0], p[1]-poly[0][1])
    if len(poly) == 2: return seg(p, poly[0], poly[1])
    inside = all(((b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])) >= 0 for a, b in zip(poly, poly[1:]+poly[:1]))
    return 0.0 if inside else min(seg(p, a, b) for a, b in zip(poly, poly[1:]+poly[:1]))

def use(act):
    """Назначить клип скелету так, как он будет играть в игре."""
    ad = arm.animation_data or arm.animation_data_create()
    ad.action = act
    if act.slots and ad.action_slot is None:
        ad.action_slot = act.slots[0]
    # запечённый клип (без ключей на костях управления IK_/Pole_) смотреть без ограничений управления, иначе IK тянет ноги к старым целям
    paths = action_paths(act)
    has_ctrl = any(p.startswith('pose.bones["IK_') or p.startswith('pose.bones["Pole_') for p in paths)
    for pb in arm.pose.bones:
        for c in pb.constraints:
            if c.name.startswith('ctrl_'):
                c.mute = not has_ctrl
        # режим поворота по кривым клипа (иначе кривые другого режима молча не действуют) и сброс позы прошлого клипа
        pre = f'pose.bones["{pb.name}"].'
        if pre + 'rotation_quaternion' in paths: pb.rotation_mode = 'QUATERNION'
        elif pre + 'rotation_euler' in paths and pb.rotation_mode in ('QUATERNION', 'AXIS_ANGLE'): pb.rotation_mode = 'XYZ'
        pb.matrix_basis = Matrix.Identity(4)
    return paths

def check(act):
    paths = use(act)
    unkeyed = [pb.name for pb in arm.pose.bones if pb.bone.use_deform and not any(p.startswith(f'pose.bones["{pb.name}"]') for p in paths)]
    f0, f1 = (int(act.frame_start), int(act.frame_end)) if act.use_frame_range else (int(act.frame_range[0]), int(act.frame_range[1]))
    loop = opt['loop'] or bool(act.get('loop', False)) or (act.use_frame_range and act.use_cyclic)
    frames = list(range(f0, f1 + 1))
    tr = {k: [] for k in POINTS}
    for f in frames:
        scene.frame_set(f)
        for k, fn in POINTS.items():
            tr[k].append(tuple(fn()))
    V = {k: [Vector(p) for p in v] for k, v in tr.items()}
    rootk = 'Root' if 'Root' in V else 'Hips'
    disp = V[rootk][-1] - V[rootk][0]; disp.z = 0
    root_motion = disp.length > 0.05
    m = {'action': act.name, 'fps': FPS, 'frame_start': f0, 'frame_end': f1, 'duration_s': round((f1 - f0) / FPS, 4),
         'loop': loop, 'root_motion': root_motion, 'root_displacement_m': [round(c, 3) for c in disp],
         'root_speed_mps': round(disp.length / max((f1 - f0) / FPS, 1e-6), 3),
         'markers': [{'name': mk.name, 'frame': mk.frame, 'time_s': round((mk.frame - f0) / FPS, 4)}
                     for mk in sorted(act.pose_markers, key=lambda x: x.frame)],
         'traces': {k: [[round(c, 4) for c in p] for p in v] for k, v in tr.items()}, 'checks': {}}
    ok = True
    m['unkeyed_deform_bones'] = unkeyed  # кости без ключей в этом клипе: в игре они возьмут позу из соседнего клипа

    # --- ступни: опора, проскальзывание, скорость ---
    feet = [s for s in ('Left', 'Right') if s + 'Toes' in V]
    if feet:
        ground = min(min(p.z for p in V[s + 'Toes']) for s in feet)
        meas = []
        for s in feet:
            ball = V[s + 'Toes']
            for j in range(1, len(ball)):
                if ball[j].z <= ground + PLANT_Z and ball[j-1].z <= ground + PLANT_Z:
                    meas.append(-(ball[j] - ball[j-1]).dot(FWD) * FPS)
        stance_speed = statistics.median(meas) if meas else 0.0
        speed = 0.0 if root_motion else (float(opt['speed']) if opt['speed'] is not None else stance_speed)
        m['ground_z'] = round(ground, 4); m['stance_speed_mps'] = round(stance_speed, 3); m['controller_speed_mps'] = round(speed, 3)
        feet_res = {}
        for s in feet:
            ball = V[s + 'Toes']; ank = V.get(s + 'Foot', ball)
            plant = [p.z <= ground + PLANT_Z for p in ball]
            spans, st = [], None
            for j, pl in enumerate(plant + [False]):
                if pl and st is None: st = j
                if not pl and st is not None:
                    if j - st >= 2: spans.append((st, j - 1))
                    st = None
            out = []
            for a, b in spans:
                pts = [ball[j] + FWD * speed * (j / FPS) for j in range(a, b + 1)]
                cx = statistics.median(p.x for p in pts); cy = statistics.median(p.y for p in pts)
                dev = [math.hypot(p.x - cx, p.y - cy) for p in pts]; w = max(range(len(dev)), key=lambda j: dev[j])
                out.append({'frames': [frames[a], frames[b]], 'slip_m': round(dev[w], 4), 'worst_frame': frames[a + w],
                            'ok': dev[w] < SLIP_MAX})
            worst = max((o['slip_m'] for o in out), default=0.0)
            wf = max(out, key=lambda o: o['slip_m'])['worst_frame'] if out else None
            # выпрямление ноги: расстояние бедро-лодыжка к сумме длин бедра и голени; >0.995 - IK не дотягивается
            stretch = None
            if s + 'UpperLeg' in V and s + 'Foot' in V:
                L = bone(s + 'UpperLeg').bone.length + bone(s + 'LowerLeg').bone.length
                st_v = [(V[s + 'Foot'][j] - V[s + 'UpperLeg'][j]).length / L for j in range(len(frames))]
                jm = max(range(len(st_v)), key=lambda j: st_v[j])
                stretch = {'max': round(st_v[jm], 4), 'frame': frames[jm], 'ok': st_v[jm] <= 0.995}
                ok &= st_v[jm] <= 0.995
            feet_res[s] = {'plants': out, 'max_slip_m': worst, 'worst_frame': wf, 'ok': worst < SLIP_MAX, 'leg_stretch': stretch,
                           'planted_frames': [frames[j] for j, pl in enumerate(plant) if pl]}
            ok &= worst < SLIP_MAX
        m['checks']['feet'] = feet_res
        # баланс: проекция центра (таз + верх груди) над опорой из опорных ступней
        if 'UpperChest' in V:
            bal = []
            for j, f in enumerate(frames):
                sup = []
                for s in feet:
                    if V[s + 'Toes'][j].z <= ground + PLANT_Z:
                        sup += [(V[s + 'Toes'][j].x, V[s + 'Toes'][j].y), (V[s + 'Foot'][j].x, V[s + 'Foot'][j].y)] if s + 'Foot' in V else [(V[s + 'Toes'][j].x, V[s + 'Toes'][j].y)]
                if not sup: continue
                c = V['Hips'][j] * 0.6 + V['UpperChest'][j] * 0.4
                bal.append((f, round(dist_outside((c.x, c.y), hull(sup)), 3)))
            out_frames = [b for b in bal if b[1] > 0.05]
            m['checks']['balance'] = {'frames_with_support': len(bal), 'outside_support_gt_5cm': len(out_frames),
                                      'worst': max(bal, key=lambda b: b[1]) if bal else None}

    # --- стык цикла ---
    if loop and len(frames) > 3:
        def rel(k, j): return V[k][j] - V[rootk][j] + Vector((0, 0, V[rootk][j].z))
        keys = [k for k in V if k != 'Root']
        n = len(frames)
        pos = max((rel(k, 0) - rel(k, -1)).length for k in keys)
        # рывок на стыке = вторая разность через стык (кадр n-1 совпадает с 0); сравниваем с худшей внутри клипа
        vel, bad_seam = 0.0, []
        for k in keys:
            a_seam = ((rel(k, 1) - rel(k, 0)) - (rel(k, n - 1) - rel(k, n - 2))).length
            a_in = max(((rel(k, j + 1) - rel(k, j)) - (rel(k, j) - rel(k, j - 1))).length for j in range(1, n - 1))
            vel = max(vel, a_seam)
            if a_seam > max(SEAM_VEL, 1.2 * a_in):
                bad_seam.append(k)
        seam_ok = pos < SEAM_POS and not bad_seam
        m['checks']['loop_seam'] = {'pose_delta_m': round(pos, 4), 'velocity_jump_m_per_frame': round(vel, 4),
                                    'jump_points': bad_seam, 'ok': seam_ok}
        ok &= seam_ok

    # --- рывки: всплески второй разности ---
    jerks = []
    for k, v in V.items():
        if k == 'Root' or len(v) < 5: continue
        acc = [(v[j+1] - 2*v[j] + v[j-1]).length for j in range(1, len(v) - 1)]
        med = statistics.median(acc) or 1e-6
        for j, a in enumerate(acc, 1):
            if a > 0.01 and a > 4 * med:
                jerks.append({'point': k, 'frame': frames[j], 'accel_m_per_frame2': round(a, 4), 'x_median': round(a / med, 1)})
    m['checks']['spikes'] = sorted(jerks, key=lambda x: -x['x_median'])[:8]

    # --- кромка оружия: пик скорости против события hit ---
    for k, v in V.items():
        if not k.startswith('tip:'): continue
        sp = [0.0] + [(v[j] - v[j-1]).length * FPS for j in range(1, len(v))]
        pk = max(range(len(sp)), key=lambda j: sp[j])
        hits = [mk['frame'] for mk in m['markers'] if mk['name'].split(':')[0] == 'HitOn']
        # HitOn ставят на кадр пика скорости кромки или соседний; у серии и вихря пиков несколько - берём ближайший
        peaks = local_peaks(sp)
        near = [min(abs(h - frames[j]) for j in peaks) if peaks else 99 for h in hits]
        m['checks'][k] = {'peak_speed_mps': round(sp[pk], 2), 'peak_frame': frames[pk], 'speed_mps': [round(x, 2) for x in sp],
                          'hit_minus_peak_frames': [h - frames[pk] for h in hits], 'hit_to_nearest_peak_frames': near,
                          'ok': all(n <= 1 for n in near)}
        ok &= all(n <= 1 for n in near)
    # позы первого и последнего кадра относительно корня - для --end-match
    m['_rel_first'] = {k: list(V[k][0] - V[rootk][0]) for k in V if k != 'Root'}
    m['_rel_last'] = {k: list(V[k][-1] - V[rootk][-1]) for k in V if k != 'Root'}
    m['ok'] = bool(ok)
    return m, frames

def local_peaks(sp):
    """Кадры заметных пиков скорости (не ниже 50% наибольшей)."""
    top = max(sp) if sp else 0
    return [j for j in range(1, len(sp) - 1) if sp[j] >= sp[j - 1] and sp[j] >= sp[j + 1] and sp[j] >= 0.5 * top]

def setup_render():
    r = scene.render
    r.engine = 'BLENDER_WORKBENCH'; r.film_transparent = True
    r.resolution_x = r.resolution_y = int(opt['res']); r.resolution_percentage = 100
    r.image_settings.file_format = 'PNG'; r.image_settings.color_mode = 'RGBA'
    sh = scene.display.shading; sh.light = 'STUDIO'; sh.color_type = 'MATERIAL'; sh.show_cavity = True
    keep = set()
    for o in scene.objects:
        if o.type != 'MESH': continue
        if o.parent == arm or any(md.type == 'ARMATURE' and md.object == arm for md in o.modifiers):
            keep.add(o.name)
    for o in scene.objects:
        if o.type in ('MESH', 'CURVE', 'SURFACE', 'FONT', 'GPENCIL', 'GREASEPENCIL', 'EMPTY') and o.name not in keep:
            o.hide_render = True
    cam_data = bpy.data.cameras.new('clipcheck_cam'); cam_data.type = 'ORTHO'
    cam = bpy.data.objects.new('clipcheck_cam', cam_data); scene.collection.objects.link(cam); scene.camera = cam
    return cam

VIEWS = {  # (наклон вниз от горизонта, поворот вокруг Z: 0 = камера спереди героя)
    'iso_front': (55, 45), 'iso_back': (55, 180 + 45), 'side': (0, 90), 'front': (0, 0), 'top': (89.9, 0)}

def render(cam, act, frames, m, out):
    use(act)
    every = int(opt['every']) or max(1, round(len(frames) / 14))
    shots = sorted(set(frames[::every]) | {frames[-1]} | {mk['frame'] for mk in m['markers'] if frames[0] <= mk['frame'] <= frames[-1]})
    allp = [Vector(p) for v in m['traces'].values() for p in v]
    for view in opt['views'].split(','):
        pitch, yaw = VIEWS[view]
        rot = Euler((math.radians(90 - pitch), 0, math.radians(yaw)), 'XYZ')
        # камера смотрит на героя с его стороны -Y: базовый поворот (90°,0,0) смотрит в +Y из точки -Y
        cam.rotation_euler = rot; cam.location = (0, 0, 0); bpy.context.view_layer.update()
        inv = cam.matrix_world.inverted()
        loc = [inv @ p for p in allp]
        xs = [p.x for p in loc]; ys = [p.y for p in loc]
        pad = 0.45
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        cam.data.ortho_scale = max(max(xs) - min(xs), max(ys) - min(ys)) + 2 * pad
        cam.location = cam.matrix_world @ Vector((cx, cy, 20)); bpy.context.view_layer.update()
        for f in shots:
            scene.frame_set(f)
            scene.render.filepath = os.path.join(out, f'{view}_{f:04d}.png')
            bpy.ops.render.render(write_still=True)
    m['renders'] = {'views': opt['views'].split(','), 'frames': shots, 'every': every}

cam = setup_render() if opt['render'] else None
summary = []; clips = []
results = []
for act in actions():
    results.append(check(act) + (act,))
ref = next((r[0] for r in results if r[0]['action'] == opt['end-match']), None) if opt['end-match'] else None
if opt['end-match'] and ref is None:
    print('нет клипа для --end-match:', opt['end-match'])
for m, frames, act in results:
    if ref is not None and not m['loop'] and m['action'] != ref['action']:
        dmax, worst = 0.0, None
        for k, p in m['_rel_last'].items():
            if k in ref['_rel_first']:
                d = (Vector(p) - Vector(ref['_rel_first'][k])).length
                if d > dmax: dmax, worst = d, k
        m['checks']['end_match'] = {'to': ref['action'], 'max_m': round(dmax, 4), 'point': worst, 'ok': dmax < 0.03}
        m['ok'] = m['ok'] and dmax < 0.03
    m.pop('_rel_first', None); m.pop('_rel_last', None)
    d = os.path.join(OUT, act.name); os.makedirs(d, exist_ok=True)
    if cam: render(cam, act, frames, m, d)
    with open(os.path.join(d, 'metrics.json'), 'w', encoding='utf-8') as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    c = m['checks']
    line = f"{act.name}: {m['frame_end'] - m['frame_start']} кадров, {m['duration_s']} с, {'цикл' if m['loop'] else 'не цикл'}, " \
           f"{'root motion ' + str(m['root_speed_mps']) + ' м/с' if m['root_motion'] else 'на месте, ступня в опоре ' + str(m.get('stance_speed_mps')) + ' м/с'}"
    if 'feet' in c:
        line += ' | скольжение ' + ', '.join(f"{s} {v['max_slip_m']*100:.1f} см (кадр {v['worst_frame']})" for s, v in c['feet'].items())
        line += ' | нога выпрямлена ' + ', '.join(f"{s} {v['leg_stretch']['max']:.3f} (кадр {v['leg_stretch']['frame']})"
                                                for s, v in c['feet'].items() if v.get('leg_stretch'))
    if 'loop_seam' in c:
        ls = c['loop_seam']; line += f" | стык {ls['pose_delta_m']*100:.1f} см / {ls['velocity_jump_m_per_frame']*100:.1f} см/кадр"
    for k, v in c.items():
        if k.startswith('tip:'):
            line += f" | {k[4:]} пик {v['peak_speed_mps']} м/с на {v['peak_frame']}, HitOn от пика {v['hit_to_nearest_peak_frames']} кадр"
    if c.get('spikes'):
        line += f" | рывков {len(c['spikes'])} (худший {c['spikes'][0]['point']} кадр {c['spikes'][0]['frame']})"
    if 'end_match' in c:
        em = c['end_match']; line += f" | конец против {em['to']}[0]: {em['max_m']*100:.1f} см ({em['point']})"
    if m['unkeyed_deform_bones']:
        line += f" | без ключей {len(m['unkeyed_deform_bones'])} костей"
    line += ' | ' + ('CLIP PASS' if m['ok'] else 'CLIP FAIL')
    print(line); summary.append(line)
    # опись для игры: события из маркеров вида 'HitOn:0', 'Step:L', 'SwingStart:1'
    ev = []
    for mk in m['markers']:
        n, _, prm = mk['name'].partition(':')
        ev.append({'name': n, 'param': prm, 'frame': mk['frame'] - m['frame_start'], 'time_s': mk['time_s']})
    clips.append({'name': act.name, 'fps': m['fps'], 'frame_start': m['frame_start'], 'frame_end': m['frame_end'],
                  'frames': m['frame_end'] - m['frame_start'], 'duration_s': m['duration_s'], 'loop': m['loop'],
                  'root_motion': m['root_motion'], 'root_displacement_m': m['root_displacement_m'],
                  'speed_mps': m['root_speed_mps'] if m['root_motion'] else m.get('stance_speed_mps', 0.0),
                  'events': ev, 'check': 'PASS' if m['ok'] else 'FAIL'})
if not opt['action']:
    with open(os.path.join(OUT, 'clips.json'), 'w', encoding='utf-8') as f:
        json.dump({'source': os.path.basename(bpy.data.filepath), 'fps': FPS, 'rig': opt['rig'], 'clips': clips}, f, ensure_ascii=False, indent=1)
else:
    print('clips.json пишется только при проверке всех клипов (без --action)')
with open(os.path.join(OUT, 'summary.txt'), 'w', encoding='utf-8') as f:
    f.write('\n'.join(summary) + '\n')
print('clip_check ->', OUT)
