# Карта осей рига: куда уходит конец кости при повороте +30° вокруг её локальных X, Y, Z.
# Запускать один раз на риг до первых ключей, таблицу класть рядом с клипами (axes.json).
#   & $Blender -b --factory-startup -noaudio rigged.blend -P rig_probe.py -- <out_dir> [Armature]
# Направления в словах героя: вперёд = -Y мира, влево (левая сторона героя) = +X, вверх = +Z.
import bpy, sys, os, json, math
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
out = argv[0] if argv else os.path.dirname(bpy.data.filepath)
arm = bpy.data.objects.get(argv[1]) if len(argv) > 1 else next(o for o in bpy.data.objects if o.type == 'ARMATURE')
os.makedirs(out, exist_ok=True)

ALIASES = {
    'Hips': ['Hips'], 'Spine': ['Spine'], 'Chest': ['Chest', 'Spine1'], 'UpperChest': ['UpperChest', 'Spine2'],
    'Neck': ['Neck'], 'Head': ['Head'],
    'LeftShoulder': ['LeftShoulder'], 'LeftUpperArm': ['LeftUpperArm', 'LeftArm'], 'LeftLowerArm': ['LeftLowerArm', 'LeftForeArm'],
    'LeftHand': ['LeftHand'], 'LeftUpperLeg': ['LeftUpperLeg', 'LeftUpLeg'], 'LeftLowerLeg': ['LeftLowerLeg', 'LeftLeg'],
    'LeftFoot': ['LeftFoot'], 'LeftToes': ['LeftToes', 'LeftToeBase'], 'LeftIndexProximal': ['LeftIndexProximal', 'LeftHandIndex1'],
}
for k in list(ALIASES):
    if k.startswith('Left'):
        ALIASES['Right' + k[4:]] = ['Right' + a[4:] for a in ALIASES[k]]

def find(key):
    for a in ALIASES[key]:
        for n in (a, 'mixamorig:' + a):
            if n in arm.pose.bones:
                return arm.pose.bones[n]
    return None

WORDS = [(Vector((0, -1, 0)), 'вперёд'), (Vector((0, 1, 0)), 'назад'), (Vector((1, 0, 0)), 'влево'),
         (Vector((-1, 0, 0)), 'вправо'), (Vector((0, 0, 1)), 'вверх'), (Vector((0, 0, -1)), 'вниз')]

def word(v):
    if v.length < 1e-4:
        return 'скрутка'
    v = v.normalized()
    best = max(WORDS, key=lambda w: v.dot(w[0]))
    return best[1] if v.dot(best[0]) > 0.5 else best[1] + '~'

bpy.context.view_layer.objects.active = arm
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()
res = {}
print('\nкость              | +X 30°        | +Y 30°        | +Z 30°        | оси')
for key in ALIASES:
    pb = find(key)
    if pb is None:
        continue
    t0 = arm.matrix_world @ pb.tail
    row = {'bone': pb.name}
    for i, ax in enumerate('XYZ'):
        rot = [0, 0, 0]; rot[i] = math.radians(30)
        pb.rotation_mode = 'XYZ'; pb.rotation_euler = rot
        bpy.context.view_layer.update()
        row['+' + ax] = word(arm.matrix_world @ pb.tail - t0)
        pb.rotation_euler = (0, 0, 0)
    bpy.context.view_layer.update()
    m = (arm.matrix_world.to_3x3() @ pb.bone.matrix_local.to_3x3())
    row['local_axes_world'] = {a: [round(c, 3) for c in m.col[i]] for i, a in enumerate('XYZ')}
    res[key] = row
    print(f"{key:18} | {row['+X']:13} | {row['+Y']:13} | {row['+Z']:13} | {pb.name}")

# зеркальность пар: +X левой и правой кости дают зеркальные направления (влево <-> вправо)
MIR = {'влево': 'вправо', 'вправо': 'влево', 'влево~': 'вправо~', 'вправо~': 'влево~'}
bad = []
for key in res:
    if key.startswith('Left') and 'Right' + key[4:] in res:
        l, r = res[key], res['Right' + key[4:]]
        if l['+X'] != MIR.get(r['+X'], r['+X']):
            bad.append(f"{key}: +X {l['+X']} / {r['+X']}")
res['_mirror_mismatch_X'] = bad
with open(os.path.join(out, 'axes.json'), 'w', encoding='utf-8') as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
print('\nсгиб +X у пар:', 'зеркальный' if not bad else
      'НЕ ЗЕРКАЛЬНЫЙ (зеркалить клипы нельзя, оси править в character-rig): ' + '; '.join(bad))
print('axes ->', os.path.join(out, 'axes.json'))
