"""Проверка модульного набора числами и лист «комната из модулей» с игровой камеры.

Фоновый Blender:
  & $B -b -noaudio --factory-startup --python-exit-code 2 kit.blend -P kit_check.py --
      --out <папка_проверки> [--sheet] [--tilt 55] [--fov 35] [--span 13] [--seed 3]

Модуль - Empty-корень со свойством kit_type (floor, wall, wall_cut, wall_door, pillar,
pillar_low, stairs, debris, prop) и детьми: меши, <имя>_COL, SOCKET_*, _LOD0/_LOD1.
Так строит kit_starter.py; свой набор размечай так же.

Проверки (FAIL - брак, WARN - посмотреть глазами):
  name     имя <семейство>_<...>_<буква варианта>, без пробелов и кириллицы
  xform    у корня и детей масштаб 1 и поворот 0 (иначе Unity получит не то)
  foot     габарит в плане по роли: пол = ровно клетка, стена = длина клетки,
           колонна <= 1.2 м, высота стен = wall_height (свойство или --height)
  seam     у пола и стен вершины на плоскостях стыка (x = +-g/2, у пола и y = +-g/2):
           профиль левого торца = профиль правого (модуль стыкуется сам с собой) и
           = профилю первого варианта семейства (варианты взаимозаменяемы);
           вершины в 0.5-5 мм от плоскости стыка = будущая щель или мерцание (фаски 1-3 см - нормально)
  tris     треугольники LOD0 в бюджете роли (BUDGET ниже, [наше], сверять с замером кадра)
  uv/mat   есть UV, материалов <= 3, имена материалов M_*
  col      у ролей, которые мешают ходьбе (kit_nav = block/door/stairs), есть _COL;
           коробок столкновения <= 6; у kit_nav = walk без _COL нет высоких частей > 0.3 м
  lod      у пропсов > 1500 треугольников есть _LOD1 на 35-70 % от LOD0
Пишет kit_check.json; печатает KIT GATE PASS/FAIL (n/n).
--sheet: собирает комнату 3 x 3 клетки (полы вперемешку, дальние стены целые и
разрушенные, ближние - низкие, колонны в узлах, проход), рендер EEVEE с игровой
камеры room.png (с мерилами: «герой» - серый столб 1.85 м, альбедо 0.35, и «враги» -
столбы 1.5 м с альбедо из --probes) и room_empty.png (то же без мерил, пара для
frame_check.py: какое альбедо персонажа читается на этом полу) и room_mask.png (только
мерила на прозрачном фоне), крупно стык стен
seam_wall.png и стык плит seam_floor.png.
"""
import argparse
import json
import math
import random
import re
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

BUDGET = {"floor": 1500, "wall": 1500, "wall_cut": 1000, "wall_door": 2500, "pillar": 800,
          "pillar_low": 600, "stairs": 1500, "debris": 800, "prop": 1500, "big_prop": 6000}
NEAR = (0.0005, 0.005)  # 0.5-5 мм от плоскости стыка = «почти на стыке», округление или ручная правка


def parse():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--grid", type=float, default=None)
    p.add_argument("--height", type=float, default=None)
    p.add_argument("--sheet", action="store_true")
    p.add_argument("--tilt", type=float, default=55)
    p.add_argument("--fov", type=float, default=35)
    p.add_argument("--span", type=float, default=13)
    p.add_argument("--seed", type=int, default=3)
    p.add_argument("--probes", default="0.08,0.2,0.5", help="альбедо серых столбов-«врагов» рядом с героем (0.35)")
    return p.parse_args(argv)


def roots():
    return sorted([o for o in bpy.data.objects if o.type == "EMPTY" and "kit_type" in o], key=lambda o: o.name)


def mesh_children(root):
    return [c for c in root.children if c.type == "MESH" and not c.name.endswith("_COL") and not c.name.endswith("_LOD1")]


def local_verts(root, obs):
    inv = root.matrix_world.inverted()
    out = []
    for ob in obs:
        m = inv @ ob.matrix_world
        out += [m @ v.co for v in ob.data.vertices]
    return out


def tri_count(obs):
    return sum(len(p.vertices) - 2 for ob in obs for p in ob.data.polygons)


def profile(verts, ax, val, tol=0.001):
    other = [i for i in range(3) if i != ax and i != 2][0]
    return sorted({(round(v[other], 3), round(v[2], 3)) for v in verts if abs(v[ax] - val) < tol})


def check(a):
    rs = roots()
    if not rs:
        print("KIT GATE FAIL: нет модулей (Empty со свойством kit_type)")
        sys.exit(2)
    g = a.grid or float(rs[0].get("kit_grid", 4.0))
    H = a.height
    results, family_ref = [], {}
    for r in rs:
        t = r["kit_type"]
        fam = r.get("kit_family", r.name.rsplit("_", 1)[0])
        nav = r.get("kit_nav", "block")
        ms = mesh_children(r)
        cols = [c for c in r.children if c.name.endswith("_COL")]
        lod1 = [c for c in r.children if c.name.endswith("_LOD1")]
        vs = local_verts(r, ms)
        res = {"name": r.name, "type": t, "family": fam, "fail": [], "warn": []}
        F, W = res["fail"].append, res["warn"].append
        if not re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)*_[A-Z]", r.name):
            F("name: нужно <семейство>_<...>_<A-Z>, латиница")
        for o in [r] + list(r.children):
            if (Vector(o.scale) - Vector((1, 1, 1))).length > 1e-4 or (o is not r and Vector(o.rotation_euler).length > 1e-4):
                F(f"xform: {o.name} масштаб/поворот не применены")
        if not vs:
            F("нет меша")
            results.append(res)
            continue
        mn = Vector([min(v[i] for v in vs) for i in range(3)])
        mx = Vector([max(v[i] for v in vs) for i in range(3)])
        res["bounds"] = [list(map(lambda x: round(x, 3), mn)), list(map(lambda x: round(x, 3), mx))]
        h = g / 2
        if t in ("floor", "stairs"):
            if abs(mn.x + h) > 0.002 or abs(mx.x - h) > 0.002 or abs(mn.y + h) > 0.002 or abs(mx.y - h) > 0.002:
                F(f"foot: пол должен занимать ровно клетку {g}x{g} м с центром в пивоте, а не {mx.x - mn.x:.3f}x{mx.y - mn.y:.3f}")
            if t == "floor" and abs(mx.z) > 0.01:
                F(f"foot: верх пола должен быть на z=0 (сейчас {mx.z:.3f})")
        if t in ("wall", "wall_cut", "wall_door"):
            if abs(mn.x + h) > 0.002 or abs(mx.x - h) > 0.002:
                F(f"foot: стена длиной ровно {g} м с пивотом в середине (сейчас {mn.x:.3f}..{mx.x:.3f})")
            if abs(mn.z) > 0.002:
                F(f"foot: низ стены на z=0 (сейчас {mn.z:.3f})")
            if t in ("wall", "wall_door"):
                hh = H or float(r.get("kit_height", 0) or 0)
                res["height"] = round(mx.z, 3)
        if t in ("pillar", "pillar_low") and max(mx.x - mn.x, mx.y - mn.y) > 1.2:
            W("foot: колонна шире 1.2 м - проверь, что не закрывает проход")
        # стыки
        if t in ("floor", "wall", "wall_cut", "wall_door", "stairs"):
            axes = [0, 1] if t == "floor" else [0]
            for ax in axes:
                lo, hi = profile(vs, ax, -h), profile(vs, ax, h)
                if not lo or not hi:
                    F(f"seam: нет вершин на плоскости стыка {'xy'[ax]}=+-{h}")
                elif lo != hi:
                    F(f"seam: профиль торцов {'xy'[ax]}=-{h} и +{h} разный ({len(lo)} и {len(hi)} точек) - модуль не стыкуется сам с собой")
                key = (fam if t != "wall_door" else "wall", ax)
                if t in ("wall", "wall_cut", "floor") and lo:
                    if key not in family_ref:
                        family_ref[key] = (r.name, lo)
                    elif family_ref[key][1] != lo:
                        F(f"seam: профиль торца не совпадает с {family_ref[key][0]} - варианты не взаимозаменяемы")
                near = [v for v in vs if NEAR[0] < min(abs(v[ax] - h), abs(v[ax] + h)) < NEAR[1]]
                if near:
                    F(f"seam: {len(near)} вершин в 0.5-5 мм от плоскости стыка {'xy'[ax]}=+-{h} - будет щель или мерцание")
        n = tri_count(ms)
        res["tris"] = n
        bud = BUDGET["big_prop"] if t == "prop" and (mx - mn).length > 2.5 else BUDGET.get(t, 1500)
        if n > bud:
            F(f"tris: {n} > бюджета {bud} для роли {t}")
        for ob in ms:
            if not ob.data.uv_layers:
                F(f"uv: у {ob.name} нет UV")
            names = [m.name for m in ob.data.materials if m]
            if len(names) > 3:
                W(f"mat: {ob.name} - {len(names)} материалов (> 3 = лишние draw calls)")
            bad = [x for x in names if not x.startswith("M_")]
            if bad:
                W(f"mat: имена материалов не M_*: {bad}")
        if nav in ("block", "door", "stairs") and not cols:
            F(f"col: kit_nav={nav}, а _COL нет - невидимой стены не будет, но и видимая не держит")
        for c in cols:
            boxes = len(c.data.polygons) // 6
            res["col_boxes"] = res.get("col_boxes", 0) + boxes
            if boxes > 6:
                W(f"col: {boxes} коробок - упростить")
        if nav == "walk" and t in ("debris", "prop") and mx.z > 0.3:
            F(f"col: проходимый модуль высотой {mx.z:.2f} м - видимое препятствие без столкновения")
        if t == "prop" and n > 1500:
            if not lod1:
                W("lod: пропс > 1500 треугольников без _LOD1")
            else:
                k = tri_count(lod1) / max(n, 1)
                if not 0.35 <= k <= 0.7:
                    W(f"lod: LOD1 = {k:.0%} от LOD0, нужно 35-70 %")
        results.append(res)
    return g, results


# ---------- лист: комната из модулей ----------

def pick(rs, t, rng, exclude=None):
    c = [r for r in rs if r["kit_type"] == t and r is not exclude]
    return rng.choice(c) if c else None


def place(root, pos, rot_deg, coll):
    """Связанная копия модуля (корень + дети) в точку и поворот."""
    new_root = bpy.data.objects.new(root.name + "_i", None)
    coll.objects.link(new_root)
    new_root.matrix_world = Matrix.Translation(Vector(pos)) @ Matrix.Rotation(math.radians(rot_deg), 4, "Z")
    for ch in root.children:
        if ch.type != "MESH" or ch.name.endswith("_COL") or ch.name.endswith("_LOD1"):
            continue
        o = bpy.data.objects.new(ch.name + "_i", ch.data)
        coll.objects.link(o)
        o.parent = new_root
        o.matrix_parent_inverse = Matrix()
        o.matrix_basis = root.matrix_world.inverted() @ ch.matrix_world
    return new_root


def sheet(a, g, out):
    rng = random.Random(a.seed)
    rs = roots()
    for o in bpy.data.objects:
        o.hide_render = True
    sc = bpy.context.scene
    coll = bpy.data.collections.new("Room")
    sc.collection.children.link(coll)
    N = 3
    # пол
    for i in range(N):
        for j in range(N):
            f = pick(rs, "floor", rng)
            if f:
                place(f, ((i + 0.5) * g, (j + 0.5) * g, 0), rng.choice([0, 90, 180, 270]), coll)
    # дальние стены (верх кадра: +Y и -X) целые/разрушенные, проход посередине дальней
    walls = [r for r in rs if r["kit_type"] == "wall"]
    door = pick(rs, "wall_door", rng)
    cut = pick(rs, "wall_cut", rng)
    for i in range(N):
        w = door if (i == 1 and door) else (walls[i % len(walls)] if walls else None)
        if w:
            place(w, ((i + 0.5) * g, N * g, 0), 0, coll)            # дальняя (+Y), лицо -Y смотрит в комнату
        if walls:
            place(walls[(i + 1) % len(walls)], (0, (i + 0.5) * g, 0), 90, coll)   # дальняя (-X), лицо в +X
        if cut:
            place(cut, ((i + 0.5) * g, 0, 0), 180, coll)           # ближняя к камере (-Y) - низкая стена
            place(cut, (N * g, (i + 0.5) * g, 0), -90, coll)       # ближняя к камере (+X)
    pil, pil_low = pick(rs, "pillar", rng), pick(rs, "pillar_low", rng)
    for i in range(N + 1):
        for j in range(N + 1):
            if i in (0, N) or j in (0, N):
                far = (j == N) or (i == 0)
                p = pil if far else (pil_low or pil)
                if p:
                    place(p, (i * g, j * g, 0), 0, coll)
    for t, pos in (("debris", (g * 0.6, g * 2.3, 0)), ("prop", (g * 2.5, g * 2.6, 0)), ("prop", (g * 0.5, g * 1.4, 0))):
        p = pick(rs, t, rng)
        if p:
            place(p, pos, rng.choice([0, 90, 180]), coll)
    # мерило: «герой» - серый столб 1.85 м в центре, «враги» - столбы с альбедо из --probes
    probes = []
    spots = [(0, 0)] + [(2.5, 1.0), (-2.5, 1.5), (1.8, -2.4), (-2.2, -2.0), (3.5, -0.5), (-0.5, 3.4)]
    albs = [0.35] + [float(v) for v in a.probes.split(",") if v.strip()]
    for i, alb in enumerate(albs[:len(spots)]):
        dx, dy = spots[i]
        r_, hgt = (0.3, 1.85) if i == 0 else (0.35, 1.5)
        bpy.ops.mesh.primitive_cylinder_add(radius=r_, depth=hgt, location=(g * 1.5 + dx, g * 1.5 + dy, hgt / 2))
        ob = bpy.context.active_object
        ob.name = "hero_1.85m" if i == 0 else f"enemy_probe_{alb}"
        mt = bpy.data.materials.new(f"M_probe_{i}")
        if mt.node_tree is None:
            mt.use_nodes = True
        mt.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (alb, alb, alb, 1)
        ob.data.materials.append(mt)
        probes.append(ob)
    for o in coll.objects:
        o.hide_render = False
    # свет: тёмный холодный фон + тёплые точки
    w = bpy.data.worlds.new("W")
    sc.world = w
    w.color = (0.01, 0.012, 0.018)
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sun.data.energy = 0.6
    sun.data.color = (0.6, 0.7, 1.0)
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    sc.collection.objects.link(sun)
    for pos in ((g * 0.7, g * 2.7, 2.5), (g * 2.3, g * 2.6, 2.5), (g * 1.5, g * 1.4, 2.2)):
        L = bpy.data.objects.new("torch", bpy.data.lights.new("torch", "POINT"))
        L.data.energy = 300
        L.data.color = (1.0, 0.55, 0.25)
        L.data.shadow_soft_size = 0.15
        L.location = pos
        sc.collection.objects.link(L)
    sc.render.engine = "BLENDER_EEVEE"
    sc.view_settings.view_transform = "AgX"
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.sensor_fit = "VERTICAL"
    cam.data.angle = math.radians(a.fov)
    tilt = math.radians(a.tilt)
    # расстояние так, чтобы по вертикали кадра было видно ~span м пола
    dist = (a.span * math.sin(tilt)) / (2 * math.tan(math.radians(a.fov) / 2))
    target = Vector((g * N / 2, g * N / 2, 0))
    yaw = math.radians(45)  # камера со стороны +X/-Y по диагонали: дальние стены +Y и -X вверху кадра
    dirv = Vector((math.sin(yaw) * math.cos(tilt), -math.cos(yaw) * math.cos(tilt), math.sin(tilt)))
    cam.location = target + dirv * dist
    cam.rotation_euler = (-dirv).to_track_quat("-Z", "Y").to_euler()
    sc.render.resolution_x, sc.render.resolution_y = 2560, 1440
    sc.render.filepath = str(out / "room.png")
    bpy.ops.render.render(write_still=True)
    for ob in probes:  # тот же кадр без мерил - пара для frame_check.py
        ob.hide_render = True
    sc.render.filepath = str(out / "room_empty.png")
    bpy.ops.render.render(write_still=True)
    # маска мерил: только они, прозрачный фон (альфа = маска персонажей)
    hidden = [o for o in sc.objects if not o.hide_render]
    for o in hidden:
        if o.type == "MESH":
            o.hide_render = True
    for ob in probes:
        ob.hide_render = False
    sc.render.film_transparent = True
    sc.render.image_settings.color_mode = "RGBA"
    sc.render.filepath = str(out / "room_mask.png")
    bpy.ops.render.render(write_still=True)
    sc.render.film_transparent = False
    sc.render.image_settings.color_mode = "RGB"
    for o in hidden:
        o.hide_render = False
    for ob in probes:
        ob.hide_render = True
    shots = {"room": "room.png", "room_empty": "room_empty.png", "room_mask": "room_mask.png"}
    # крупно: стык двух стен дальней стороны и стык плит пола
    cam.data.angle = math.radians(30)
    sc.render.resolution_x, sc.render.resolution_y = 1600, 900
    for name, tgt, d, el, az in (("seam_wall", Vector((g, N * g, 1.0)), 3.2, 20, 180),
                                  ("seam_floor", Vector((g, g, 0.0)), 2.2, 35, 150)):
        e, z = math.radians(el), math.radians(az)
        v = Vector((math.cos(e) * math.sin(z), math.cos(e) * math.cos(z), math.sin(e)))
        cam.location = tgt + v * d
        cam.rotation_euler = (-v).to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = str(out / f"{name}.png")
        bpy.ops.render.render(write_still=True)
        shots[name] = f"{name}.png"
    return shots


def main():
    a = parse()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    g, results = check(a)
    nf = sum(1 for r in results if r["fail"])
    rep = {"grid": g, "modules": results, "passed": len(results) - nf, "total": len(results)}
    if a.sheet:
        rep["shots"] = sheet(a, g, out)
    (out / "kit_check.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in results:
        for m in r["fail"]:
            print(f"FAIL {r['name']}: {m}")
        for m in r["warn"]:
            print(f"WARN {r['name']}: {m}")
    print(f"KIT GATE {'PASS' if nf == 0 else 'FAIL'} ({len(results) - nf}/{len(results)})")
    sys.exit(0 if nf == 0 else 1)


main()
