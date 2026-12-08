# Экспорт запечённых клипов в FBX для Unity и проверка повторным импортом.
# Исходник с управлением (IK_, Pole_, Actions *_ctrl) не меняется: снимаем управление в памяти и сохраняем копию *_export.blend.
#   & $Blender -b --factory-startup -noaudio hero_anim.blend -P export_clips.py -- --out <папка>\hero_clips.fbx [--clips <clips.json>]
# Рядом кладёт hero_clips_export.blend; печатает EXPORT PASS / FAIL.
import bpy, sys, os, json

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
out = os.path.abspath(argv[argv.index('--out') + 1])
clips_json = argv[argv.index('--clips') + 1] if '--clips' in argv else None
os.makedirs(os.path.dirname(out), exist_ok=True)
arm = next(o for o in bpy.context.scene.objects if o.type == 'ARMATURE')

# 1. убрать управление: Actions *_ctrl, ограничения ctrl_*, кости IK_/Pole_
for a in [a for a in bpy.data.actions if a.name.endswith('_ctrl')]:
    bpy.data.actions.remove(a)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='POSE')
for pb in arm.pose.bones:
    for c in list(pb.constraints):
        if c.name.startswith('ctrl_'):
            pb.constraints.remove(c)
bpy.ops.object.mode_set(mode='EDIT')
eb = arm.data.edit_bones
for b in [b for b in eb if b.name.startswith(('IK_', 'Pole_'))]:
    eb.remove(b)
bpy.ops.object.mode_set(mode='OBJECT')

names = {pb.name for pb in arm.pose.bones}
def keyed(act):
    for layer in act.layers:
        for strip in layer.strips:
            for cb in strip.channelbags:
                if any(fc.data_path.startswith('pose.bones["') and fc.data_path.split('"')[1] in names for fc in cb.fcurves):
                    return True
    return False
acts = [a for a in bpy.data.actions if keyed(a)]
for a in bpy.data.actions:
    if a not in acts:
        a.use_fake_user = False
want = {a.name: (int(a.frame_start), int(a.frame_end)) if a.use_frame_range else (int(a.frame_range[0]), int(a.frame_range[1])) for a in acts}
if clips_json:
    cj = json.load(open(clips_json, encoding='utf-8'))
    missing = [c['name'] for c in cj['clips'] if c['name'] not in want]
    if missing:
        print('в clips.json есть клипы, которых нет в файле:', missing)
nbones = len(arm.data.bones)
arm.animation_data.action = acts[0] if acts else None

# 2. FBX: масштаб FBX All, -Z вперёд, Y вверх, без листовых костей; все кости (гнёзда оружия не деформируют, но нужны)
bpy.ops.object.select_all(action='DESELECT')
arm.select_set(True)
for o in bpy.context.scene.objects:
    if o.type == 'MESH' and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers)):
        o.select_set(True)
bpy.ops.export_scene.fbx(filepath=out, use_selection=True, object_types={'ARMATURE', 'MESH'},
                         apply_scale_options='FBX_SCALE_ALL', axis_forward='-Z', axis_up='Y', add_leaf_bones=False,
                         use_armature_deform_only=False, bake_anim=True, bake_anim_use_all_actions=True,
                         bake_anim_use_nla_strips=False, bake_anim_force_startend_keying=True, bake_anim_simplify_factor=0.0)
bpy.ops.wm.save_as_mainfile(filepath=out[:-4] + '_export.blend', copy=True)

# 3. повторный импорт в пустую сцену: те же клипы, та же длина, то же число костей
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=out)
got = {a.name.split('|')[-1]: int(round(a.frame_range[1] - a.frame_range[0])) for a in bpy.data.actions}
arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
bad = []
for n, (f0, f1) in want.items():
    if n not in got: bad.append(f'{n}: нет в FBX')
    elif got[n] != f1 - f0: bad.append(f'{n}: {got[n]} кадров вместо {f1 - f0}')
if not arms or len(arms[0].data.bones) != nbones:
    bad.append(f'костей {len(arms[0].data.bones) if arms else 0} вместо {nbones}')
for n, (f0, f1) in want.items():
    print(f'  {n}: {f1 - f0} кадров -> в FBX {got.get(n)}')
print('EXPORT PASS' if not bad else 'EXPORT FAIL: ' + '; '.join(bad), '->', out)
