# Управление ригом для постановки клипов кодом (рутина; позы придумываешь сам).
# В своём скрипте прогона:
#   import sys; sys.dont_write_bytecode = True
#   sys.path.insert(0, r'<папка навыков>/blender-game-animation/scripts')
#   import anim_ctrl as ac
#   rig = ac.Rig()                      # первый скелет сцены; имена костей Unity (или Mixamo без префикса)
#   rig.add_leg_ik()                    # кости IK_Foot_L/R и Pole_Knee_L/R, сгиб колена подобран сам
#   act = rig.new_action('Walk', loop=32)   # цикл 32 кадра: каждый ключ кадра f ставится и в f±32, стык гладкий сам;
#                                           # ключ ставь в 0..31, кадр 32 не ключуй; запекание 0..32
#   rig.rot('Spine', f, pitch=5)        # градусы в осях героя: pitch>0 наклон вперёд, yaw>0 поворот влево, roll>0 наклон влево
#   rig.move('Hips', f, (0, 0, -0.04))  # метры в осях героя: +X влево, -Y вперёд, +Z вверх (от позы покоя)
#   rig.foot('L', f, (0, -0.35, 0), heel_up=0)   # ступня В МИРЕ: сдвиг опорной точки от покоя; heel_up>0 пятка вверх вокруг подушечки, <0 носок вверх вокруг пятки
#   rig.marker(act, 'HitOn', 12)
#   rig.bake(act)                       # -> Action '<имя>' только на деформирующих костях (исходник переименован в '<имя>_ctrl')
# Повороты задаются относительно родителя, как FK: rot('Spine', pitch=5) и rot('Chest', pitch=5) дают 10° у груди.
import bpy, math
from mathutils import Matrix, Vector, Quaternion, Euler

ALIASES = {
    'Root': ['Root'], 'Hips': ['Hips'], 'Spine': ['Spine'], 'Chest': ['Chest', 'Spine1'], 'UpperChest': ['UpperChest', 'Spine2'],
    'Neck': ['Neck'], 'Head': ['Head'],
    'LeftShoulder': ['LeftShoulder'], 'LeftUpperArm': ['LeftUpperArm', 'LeftArm'], 'LeftLowerArm': ['LeftLowerArm', 'LeftForeArm'],
    'LeftHand': ['LeftHand'], 'LeftUpperLeg': ['LeftUpperLeg', 'LeftUpLeg'], 'LeftLowerLeg': ['LeftLowerLeg', 'LeftLeg'],
    'LeftFoot': ['LeftFoot'], 'LeftToes': ['LeftToes', 'LeftToeBase'],
}
for _k in list(ALIASES):
    if _k.startswith('Left'):
        ALIASES['Right' + _k[4:]] = ['Right' + a[4:] for a in ALIASES[_k]]


def char_rot(pitch=0.0, yaw=0.0, roll=0.0):
    """Поворот в осях героя (герой смотрит в -Y): yaw вокруг Z, pitch вокруг X, roll вокруг Y."""
    return (Matrix.Rotation(math.radians(yaw), 3, 'Z') @ Matrix.Rotation(math.radians(pitch), 3, 'X')
            @ Matrix.Rotation(math.radians(roll), 3, 'Y'))


class Rig:
    def __init__(self, arm=None):
        self.arm = arm or next(o for o in bpy.context.scene.objects if o.type == 'ARMATURE')
        self.scene = bpy.context.scene
        self.ctrl = set()

    # --- имена ---
    def name(self, key):
        if key in self.arm.pose.bones:
            return key
        for a in ALIASES.get(key, []):
            for n in (a, 'mixamorig:' + a):
                if n in self.arm.pose.bones:
                    return n
        raise KeyError(f'нет кости {key}')

    def pb(self, key):
        return self.arm.pose.bones[self.name(key)]

    def _mode(self, mode):
        bpy.context.view_layer.objects.active = self.arm
        if self.arm.mode != mode:
            bpy.ops.object.mode_set(mode=mode)

    # --- управление ---
    def add_leg_ik(self, pole_dist=0.5):
        """IK ног: IK_Foot_<s> (копия ступни, ведёт ступню и конец голени) и Pole_Knee_<s> перед коленом.
        Обе кости без родителя (в мире): сдвиг Root их не тащит. Полюс колена при повороте героя ключуй сам (move)."""
        self._mode('EDIT')
        eb = self.arm.data.edit_bones
        # кости управления без родителя: опорная ступня стоит в мире, даже когда Root несёт root motion
        parent = None
        for s, side in (('L', 'Left'), ('R', 'Right')):
            foot = eb[self.name(side + 'Foot')]; shin = eb[self.name(side + 'LowerLeg')]
            c = eb.new(f'IK_Foot_{s}'); c.head, c.tail, c.roll = foot.head.copy(), foot.tail.copy(), foot.roll
            c.parent = parent; c.use_deform = False
            p = eb.new(f'Pole_Knee_{s}'); p.head = shin.head + Vector((0, -pole_dist, 0)); p.tail = p.head + Vector((0, 0, 0.1))
            p.parent = parent; p.use_deform = False
        self._mode('POSE')
        for s, side in (('L', 'Left'), ('R', 'Right')):
            shin = self.pb(side + 'LowerLeg'); foot = self.pb(side + 'Foot')
            ik = shin.constraints.new('IK'); ik.name = 'ctrl_IK'
            ik.target, ik.subtarget = self.arm, f'IK_Foot_{s}'
            ik.pole_target, ik.pole_subtarget = self.arm, f'Pole_Knee_{s}'
            ik.chain_count = 2
            cr = foot.constraints.new('COPY_ROTATION'); cr.name = 'ctrl_rot'
            cr.target, cr.subtarget = self.arm, f'IK_Foot_{s}'
            self.ctrl |= {f'IK_Foot_{s}', f'Pole_Knee_{s}'}
            # угол полюса: тот, при котором колено в покое остаётся на месте
            knee0 = (self.arm.matrix_world @ shin.bone.head_local).copy()
            best = min(range(-180, 180, 2), key=lambda a: self._knee_err(ik, shin, knee0, a))
            best = min([best + d * 0.25 for d in range(-8, 9)], key=lambda a: self._knee_err(ik, shin, knee0, a))
            ik.pole_angle = math.radians(best)
            print(f'pole_angle {side}: {best:.2f}°, ошибка колена {self._knee_err(ik, shin, knee0, best)*1000:.1f} мм')

    def _knee_err(self, ik, shin, knee0, ang):
        ik.pole_angle = math.radians(ang)
        bpy.context.view_layer.update()
        return ((self.arm.matrix_world @ shin.head) - knee0).length

    def new_action(self, name, loop=0):
        """loop = длина цикла в кадрах (0 - не цикл)."""
        ad = self.arm.animation_data or self.arm.animation_data_create()
        act = bpy.data.actions.new(name); act.use_fake_user = True
        act['loop'] = bool(loop); self.period = int(loop) if loop and loop is not True else 0
        if loop is True:
            raise ValueError('loop = длина цикла в кадрах, например loop=32')
        ad.action = act
        for pb in self.arm.pose.bones:
            # все кости в кватернионах: иначе запечённые клипы с разными режимами поворота молча теряют кривые
            pb.rotation_mode = 'QUATERNION'
            pb.matrix_basis = Matrix.Identity(4)
        return act

    # --- ключи ---
    def _rest3(self, pb):
        return pb.bone.matrix_local.to_3x3()

    def rot(self, key, frame, pitch=0.0, yaw=0.0, roll=0.0, interp=None):
        pb = self.pb(key); B = self._rest3(pb)
        q = (B.inverted() @ char_rot(pitch, yaw, roll) @ B).to_quaternion()
        pb.rotation_mode = 'QUATERNION'; pb.rotation_quaternion = q
        self._key(pb, 'rotation_quaternion', frame, interp)

    def move(self, key, frame, offset, interp=None):
        pb = self.pb(key)
        pb.location = self._rest3(pb).inverted() @ Vector(offset)
        self._key(pb, 'location', frame, interp)

    def _key(self, pb, path, frame, interp):
        P = getattr(self, 'period', 0)
        frames = [frame % P - P, frame % P, frame % P + P] if P else [frame]
        for f in frames:
            pb.keyframe_insert(path, frame=f, group=pb.name)
        if interp:
            for f in frames:
                self.interp(pb.name, f, interp)

    def foot(self, s, frame, offset=(0, 0, 0), heel_up=0.0, yaw=0.0, interp=None):
        side = 'Left' if s == 'L' else 'Right'
        ankle = self.pb(side + 'Foot').bone.head_local; ball = self.pb(side + 'Toes').bone.head_local
        heel = Vector((ankle.x, ankle.y + 0.04, ball.z))
        pivot = ball if heel_up > 0 else heel if heel_up < 0 else ankle
        R = char_rot(pitch=heel_up, yaw=yaw)
        target = pivot + Vector(offset) + R @ (ankle - pivot)
        self.move(f'IK_Foot_{s}', frame, target - ankle, interp)
        self.rot(f'IK_Foot_{s}', frame, pitch=heel_up, yaw=yaw, interp=interp)

    def interp(self, bone_name, frame, kind='BEZIER'):
        for fc in self.fcurves():
            if fc.data_path.startswith(f'pose.bones["{bone_name}"]'):
                for kp in fc.keyframe_points:
                    if abs(kp.co.x - frame) < 0.01:
                        kp.interpolation = kind

    def fcurves(self, act=None):
        from bpy_extras import anim_utils
        ad = self.arm.animation_data
        act = act or ad.action
        cb = anim_utils.action_get_channelbag_for_slot(act, ad.action_slot)
        return cb.fcurves if cb else []

    def marker(self, act, name, frame):
        m = act.pose_markers.new(name); m.frame = int(frame)
        return m

    # --- запекание ---
    def bake(self, act, f0=None, f1=None, name=None):
        """Запекает видимое движение (IK и ограничения) в Action только деформирующих костей.
        Исходник с управлением переименовывается в '<имя>_ctrl' и остаётся для правок."""
        name = name or act.name
        P = getattr(self, 'period', 0)
        f0 = (0 if P else int(act.frame_range[0])) if f0 is None else f0
        f1 = (P if P else int(act.frame_range[1])) if f1 is None else f1
        markers = [(m.name, m.frame) for m in act.pose_markers]
        loop = act.get('loop', False)
        act.name = name + '_ctrl'
        ad = self.arm.animation_data; ad.action = act
        self._mode('POSE')
        root = self.name('Root') if 'Root' in self.arm.pose.bones else None
        for pb in self.arm.pose.bones:
            sel = pb.bone.use_deform or pb.name == root
            if hasattr(pb, 'select'): pb.select = sel        # Blender 5.x
            else: pb.bone.select = sel                         # Blender 4.x
        bpy.ops.nla.bake(frame_start=f0, frame_end=f1, step=1, only_selected=True, visual_keying=True,
                         clear_constraints=False, clear_parents=False, use_current_action=False,
                         clean_curves=False, bake_types={'POSE'})
        baked = ad.action
        baked.name = name; baked.use_fake_user = True; baked['loop'] = loop
        baked.use_frame_range = True; baked.frame_start, baked.frame_end = f0, f1
        baked.use_cyclic = bool(loop)
        for n, f in markers:
            self.marker(baked, n, f)
        return baked

    def strip_controls(self):
        """Для файла экспорта: снять ограничения управления и удалить кости управления (исходник не сохранять поверх!)."""
        self._mode('POSE')
        for pb in self.arm.pose.bones:
            for c in list(pb.constraints):
                if c.name.startswith('ctrl_'):
                    pb.constraints.remove(c)
        self._mode('EDIT')
        eb = self.arm.data.edit_bones
        for n in list(self.ctrl) + [b.name for b in eb if b.name.startswith(('IK_', 'Pole_'))]:
            if n in eb:
                eb.remove(eb[n])
        self._mode('OBJECT')
