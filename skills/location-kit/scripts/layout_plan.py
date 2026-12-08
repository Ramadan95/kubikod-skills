"""План уровня символами → расстановка модулей для Unity + проверки проходимости и повторов.

  py layout_plan.py level.txt --out <папка> [--kit kit.json] [--grid 4] [--near S,E] [--seed 1]

level.txt - одна буква = одна клетка сетки (по умолчанию 4 м). Строка сверху - север
(дальняя от камеры сторона, Unity +Z), столбец вправо - восток (Unity +X).
  ' ' или '#'  пусто / сплошная порода (не проходимо, стен не ставит)
  '.'          пол
  'D'          пол-проход: со стороны большей комнаты ставится стена с проходом
  's'          лестница (подъём на 1 м в сторону '^' не задаётся: только отметка, правится руками)
  Отметки (это тоже пол):
  'H' старт героя   'e' пачка врагов   'E' элита   'B' босс (центр арены)
  'l' сундук/лут    'c' ящик (разрушаемый)   'b' бочка (разрушаемая)
  'r' завал в клетке (обходится сбоку)   't' факел у ближайшей дальней стены
  Завал на всю клетку, который перекрывает проход, - это '#': вокруг него встанут стены.
Строки после пустой строки с '---' - комментарии, не читаются.

Правила, которые скрипт применяет:
  стена ставится на ребро «пол | пусто»; на ближних к камере сторонах (--near, по
  умолчанию S,E при камере по диагонали с юго-востока) - низкая стена wall_cut;
  колонны - в узлах на углах, на смене типа стены и на прямых не реже чем через 2 клетки;
  варианты пола и стен - по весам, без одинаковых особых вариантов рядом, без 4
  одинаковых стен подряд; поворот пола случайный 0/90/180/270.
Проверки: все отметки достижимы от H по полу (без 'r'), арена босса 16-24 м (4-6
клеток) поперёк, есть ли повторы. Пишет placements.json, plan_report.json, plan.png
(вид сверху: пол по вариантам, стены по типам, отметки) и печатает PLAN PASS/FAIL.
Unity-сборщик: scripts/unity/KitLevelBuilder.cs.
"""
import argparse
import json
import random
import sys
from collections import deque
from pathlib import Path

DIRS = {"N": (0, 1), "S": (0, -1), "E": (1, 0), "W": (-1, 0)}
FLOORISH = set(".DsHeEBlcbrt")
MARKERS = {"H": "hero_start", "e": "enemy_pack", "E": "elite", "B": "boss", "l": "loot_chest",
           "c": "crate", "b": "barrel", "r": "rubble", "t": "torch"}
BLOCKING = set()  # клетки целиком непроходимы только как '#'
DEFAULT_KIT = {
    "floor": [("floor_A", 6, False), ("floor_B", 3, False), ("floor_C", 1, True)],
    "wall": [("wall_A", 6, False), ("wall_B", 2, True)],
    "wall_cut": [("wall_cut_A", 1, False)],
    "wall_door": [("wall_door_A", 1, False)],
    "pillar": [("pillar_A", 1, False)],
    "pillar_low": [("pillar_low_A", 1, False)],
    "stairs": [("stairs_A", 1, False)],
    "crate": [("crate_A", 1, False)], "barrel": [("barrel_A", 1, False)],
    "rubble": [("debris_pile_A", 1, False)], "torch": [("torch_wall_A", 1, False)],
}


def parse():
    p = argparse.ArgumentParser()
    p.add_argument("level", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--kit", type=Path, help="kit.json набора: имена модулей берутся из него по type/family")
    p.add_argument("--grid", type=float, default=4.0)
    p.add_argument("--near", default="S,E")
    p.add_argument("--seed", type=int, default=1)
    return p.parse_args()


def load_kit(path):
    if not path:
        return DEFAULT_KIT
    d = json.loads(path.read_text(encoding="utf-8"))
    kit = {k: [] for k in DEFAULT_KIT}
    for m in d["modules"]:
        t, fam, name = m["type"], m.get("family", ""), m["name"]
        var = name.rsplit("_", 1)[-1]
        special = m.get("special", var not in ("A",) and t in ("floor", "wall"))
        w = m.get("weight", 6 if var == "A" else (3 if var == "B" and t == "floor" else 2 if t == "wall" else 1))
        key = {"prop": {"crate": "crate", "barrel": "barrel", "torch": "torch"}.get(fam), "debris": "rubble" if m.get("nav") == "block" else None}.get(t, t)
        if name.startswith("crate_broken"):
            key = None
        if key in kit:
            kit[key].append((name, w, special))
    for k, v in DEFAULT_KIT.items():
        if not kit[k]:
            kit[k] = v
    return kit


def read_level(path):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() == "---":
            break
        rows.append(line.rstrip("\n"))
    while rows and not rows[-1].strip():
        rows.pop()
    h = len(rows)
    w = max(len(r) for r in rows)
    cells = {}
    for r, line in enumerate(rows):
        for c, ch in enumerate(line.ljust(w)):
            cells[(c, h - 1 - r)] = ch  # (x, z): z растёт на север
    return cells, w, h


def floor_at(cells, x, z):
    return cells.get((x, z), " ") in FLOORISH


def choose(opts, rng, avoid=()):
    pool = [o for o in opts if not (o[2] and o[0] in avoid)] or opts
    tot = sum(o[1] for o in pool)
    r = rng.uniform(0, tot)
    for o in pool:
        r -= o[1]
        if r <= 0:
            return o
    return pool[-1]


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    a = parse()
    g = a.grid
    rng = random.Random(a.seed)
    kit = load_kit(a.kit)
    near = set(a.near.replace(" ", "").split(","))
    cells, W, H = read_level(a.level)
    mods, marks, fails, warns = [], [], [], []

    def add(role, name, x, z, rot, y=0.0, **kw):
        m = {"role": role, "name": name, "x": round(x, 3), "y": y, "z": round(z, 3), "rotY": rot % 360}
        m.update(kw)
        mods.append(m)
        return m

    # --- пол
    floor_pick = {}
    for (x, z), ch in sorted(cells.items(), key=lambda t: (t[0][1], t[0][0])):
        if ch not in FLOORISH:
            continue
        cx, cz = (x + 0.5) * g, (z + 0.5) * g
        if ch == "s":
            add("stairs", kit["stairs"][0][0], cx, cz, 0, cell=[x, z])
            continue
        avoid = {floor_pick.get((x - 1, z)), floor_pick.get((x, z - 1)), floor_pick.get((x - 1, z - 1)), floor_pick.get((x + 1, z - 1))}
        o = choose(kit["floor"], rng, avoid)
        floor_pick[(x, z)] = o[0]
        add("floor", o[0], cx, cz, rng.choice([0, 90, 180, 270]), cell=[x, z])
        if ch in MARKERS:
            marks.append({"kind": MARKERS[ch], "x": cx, "z": cz, "cell": [x, z]})

    # --- рёбра стен: (x, z, dir) где клетка пол, сосед пусто
    edges = {}
    for (x, z), ch in cells.items():
        if ch not in FLOORISH:
            continue
        for d, (dx, dz) in DIRS.items():
            if not floor_at(cells, x + dx, z + dz):
                edges[(x, z, d)] = "wall_cut" if d in near else "wall"
    # проходы: у клетки D к стороне большей комнаты ставим стену с проходом поперёк
    for (x, z), ch in cells.items():
        if ch != "D":
            continue
        best = None
        for d, (dx, dz) in DIRS.items():
            if floor_at(cells, x + dx, z + dz):
                nb = sum(floor_at(cells, x + dx + ex, z + dz + ez) for ex, ez in DIRS.values())
                if best is None or nb > best[0]:
                    best = (nb, d)
        if best:
            edges[(x, z, best[1], "door")] = "wall_door"

    # --- стены по прямым участкам: варианты без повторов
    def edge_pos(x, z, d):
        dx, dz = DIRS[d]
        return (x + 0.5 + dx * 0.5) * g, (z + 0.5 + dz * 0.5) * g

    def face_rot(d):  # лицо модуля (Unity forward +Z) смотрит в клетку, т.е. против d
        return {"N": 180, "S": 0, "E": 270, "W": 90}[d]

    runs_report = []
    for d in DIRS:
        lines = {}
        for k, t in edges.items():
            if len(k) == 3 and k[2] == d:
                x, z, _ = k
                key = z if d in "NS" else x
                lines.setdefault(key, []).append((x if d in "NS" else z, t, k))
        for key, items in lines.items():
            items.sort()
            prev, run, run_name = None, 0, None
            for pos, t, k in items:
                x, z, _ = k
                door = edges.get((x, z, d, "door"))
                role = "wall_door" if door else t
                if role == "wall":
                    contiguous = prev is not None and pos == prev + 1
                    avoid = {run_name} if contiguous and run >= 3 else set()
                    o = choose(kit["wall"], rng, avoid=())
                    if contiguous and run_name == o[0] and o[2]:  # особый вариант рядом с таким же
                        o = kit["wall"][0]
                    if contiguous and run >= 3 and run_name == o[0]:
                        alt = [w for w in kit["wall"] if w[0] != o[0]]
                        if alt:
                            o = alt[0]
                        else:
                            warns.append(f"стена {o[0]}: 4+ одинаковых подряд у клетки {x},{z} - нужен второй вариант")
                    name = o[0]
                    run = run + 1 if contiguous and name == run_name else 1
                    run_name = name
                else:
                    name = kit[role][0][0]
                    run, run_name = 0, None
                px, pz = edge_pos(x, z, d)
                add(role, name, px, pz, face_rot(d), cell=[x, z], side=d)
                prev = pos
                runs_report.append(run)
    # двери поперёк коридора, у которых нет ребра «пол | пусто» (проход между полами)
    for k, t in edges.items():
        if len(k) == 4:
            x, z, d, _ = k
            if (x, z, d) not in edges:
                px, pz = edge_pos(x, z, d)
                add("wall_door", kit["wall_door"][0][0], px, pz, face_rot(d), cell=[x, z], side=d)

    # --- колонны в узлах
    node_walls = {}
    for m in mods:
        if m["role"] not in ("wall", "wall_cut", "wall_door"):
            continue
        x, z = m["cell"]
        d = m["side"]
        if d in "NS":
            zz = z + (1 if d == "N" else 0)
            nodes = [(x, zz), (x + 1, zz)]
        else:
            xx = x + (1 if d == "E" else 0)
            nodes = [(xx, z), (xx, z + 1)]
        for n in nodes:
            node_walls.setdefault(n, []).append((m["role"], "NS" if d in "NS" else "EW", m["name"]))
    for (nx, nz), ws in sorted(node_walls.items()):
        roles = {w[0] for w in ws}
        axes = {w[1] for w in ws}
        names = {w[2] for w in ws}
        corner = len(axes) > 1 or len(ws) == 1
        change = len(roles) > 1 or len(names) > 1
        rhythm = (nx + nz) % 2 == 0
        if corner or change or rhythm:
            low = roles <= {"wall_cut"}
            role = "pillar_low" if low else "pillar"
            add(role, kit[role][0][0], nx * g, nz * g, 0, node=[nx, nz])

    # --- пропсы и факелы по отметкам
    for mk in marks:
        k = mk["kind"]
        if k in ("crate", "barrel", "rubble"):
            add(k, kit[k][0][0], mk["x"], mk["z"], rng.choice([0, 90, 180, 270]), destructible=k != "rubble")
        if k == "torch":
            x, z = mk["cell"]
            for d in ("N", "W", "E", "S"):
                if d not in near and (x, z, d) in edges and edges[(x, z, d)] == "wall":
                    px, pz = edge_pos(x, z, d)
                    dx, dz = DIRS[d]
                    add("torch", kit["torch"][0][0], px - dx * 0.4, pz - dz * 0.4, face_rot(d))
                    break
            else:
                warns.append(f"факел у клетки {x},{z}: рядом нет дальней целой стены")

    # --- проверки: достижимость
    start = [m for m in marks if m["kind"] == "hero_start"]
    reach = set()
    if not start:
        fails.append("нет старта героя 'H'")
    else:
        q = deque([tuple(start[0]["cell"])])
        reach.add(q[0])
        while q:
            x, z = q.popleft()
            for dx, dz in DIRS.values():
                n = (x + dx, z + dz)
                if n not in reach and floor_at(cells, *n) and cells[n] not in BLOCKING:
                    reach.add(n)
                    q.append(n)
        for mk in marks:
            if mk["kind"] in ("rubble", "torch"):
                continue
            if tuple(mk["cell"]) not in reach:
                fails.append(f"{mk['kind']} в клетке {mk['cell']} недостижим от старта")
        walk = [c for c, ch in cells.items() if ch in FLOORISH and ch not in BLOCKING]
        lost = [c for c in walk if c not in reach]
        if lost:
            warns.append(f"{len(lost)} клеток пола недостижимы (отрезаны завалом или стенами)")
    # арена босса: наибольший прямоугольник пола вокруг B
    for mk in marks:
        if mk["kind"] != "boss":
            continue
        bx, bz = mk["cell"]
        def span(dx, dz):
            n = 0
            while floor_at(cells, bx + dx * (n + 1), bz + dz * (n + 1)) and cells[(bx + dx * (n + 1), bz + dz * (n + 1))] not in BLOCKING:
                n += 1
            return n
        wx, wz = (span(-1, 0) + span(1, 0) + 1) * g, (span(0, -1) + span(0, 1) + 1) * g
        mk["arena_m"] = [wx, wz]
        if min(wx, wz) < 16 or max(wx, wz) > 24:
            fails.append(f"арена босса {wx:.0f}x{wz:.0f} м, нужно 16-24 м поперёк (enemies-and-bosses)")
    # повторы
    max_run = max(runs_report or [0])
    if max_run > 3:
        warns.append(f"самый длинный ряд одинаковых стен - {max_run}")
    for (x, z), n in floor_pick.items():
        for dx, dz in ((1, 0), (0, 1)):
            o = floor_pick.get((x + dx, z + dz))
            if o == n and any(f[0] == n and f[2] for f in kit["floor"]):
                warns.append(f"особый пол {n} рядом с таким же: {x},{z}")

    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    plan = {"grid": g, "near_sides": sorted(near), "size_cells": [W, H], "units": "Unity: x восток, z север, метры; rotY - градусы, лицо модуля = +Z",
            "modules": mods, "markers": marks}
    (out / "placements.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    counts = {}
    for m in mods:
        counts[m["name"]] = counts.get(m["name"], 0) + 1
    rep = {"fails": fails, "warns": warns, "counts": counts, "modules_total": len(mods),
           "floor_cells": len(floor_pick), "reachable_cells": len(reach), "max_same_wall_run": max_run}
    (out / "plan_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    draw(out / "plan.png", plan, W, H, g, kit)
    for f in fails:
        print("FAIL", f)
    for w in warns:
        print("WARN", w)
    print(f"modules: {len(mods)}, floor cells: {len(floor_pick)}")
    print("PLAN", "PASS" if not fails else "FAIL")
    sys.exit(0 if not fails else 1)


def draw(path, plan, W, H, g, kit):
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return
    s = 48
    pad = 24
    im = Image.new("RGB", (W * s + 2 * pad, H * s + 2 * pad), (18, 18, 22))
    dr = ImageDraw.Draw(im)
    fcol = {}
    pal = [(70, 66, 60), (88, 80, 70), (110, 90, 70), (60, 70, 80)]
    for i, f in enumerate(kit["floor"]):
        fcol[f[0]] = pal[i % len(pal)]

    def P(x, z):  # метры -> пиксели, север вверху
        return pad + x / g * s, pad + (H - z / g) * s

    for m in plan["modules"]:
        if m["role"] in ("floor", "stairs"):
            x0, y0 = P(m["x"] - g / 2, m["z"] + g / 2)
            x1, y1 = P(m["x"] + g / 2, m["z"] - g / 2)
            dr.rectangle([x0 + 1, y0 + 1, x1 - 1, y1 - 1], fill=fcol.get(m["name"], (90, 90, 120)))
            cx, cy = P(m["x"], m["z"])
            dr.line([cx, cy, cx + 8 * [0, 1, 0, -1][m["rotY"] // 90], cy - 8 * [1, 0, -1, 0][m["rotY"] // 90]], fill=(40, 40, 40))
    wc = {"wall": (200, 200, 200), "wall_cut": (90, 160, 220), "wall_door": (240, 200, 60)}
    for m in plan["modules"]:
        if m["role"] in wc:
            vert = m["side"] in "EW"
            x, z = m["x"], m["z"]
            a = P(x, z - g / 2) if vert else P(x - g / 2, z)
            b = P(x, z + g / 2) if vert else P(x + g / 2, z)
            col = (150, 150, 150) if m["name"].endswith("_A") or m["role"] != "wall" else (230, 120, 120)
            dr.line([a, b], fill=wc[m["role"]] if m["role"] != "wall" else col, width=5)
        elif m["role"].startswith("pillar"):
            cx, cy = P(m["x"], m["z"])
            r = 5 if m["role"] == "pillar" else 3
            dr.rectangle([cx - r, cy - r, cx + r, cy + r], fill=(240, 240, 240))
    mc = {"hero_start": (60, 220, 90), "enemy_pack": (220, 60, 60), "elite": (230, 60, 230), "boss": (255, 30, 30),
          "loot_chest": (255, 210, 60), "crate": (170, 120, 70), "barrel": (150, 100, 60), "rubble": (120, 120, 120), "torch": (255, 150, 40)}
    for mk in plan["markers"]:
        cx, cy = P(mk["x"], mk["z"])
        r = 12 if mk["kind"] == "boss" else 7
        dr.ellipse([cx - r, cy - r, cx + r, cy + r], fill=mc.get(mk["kind"], (255, 255, 255)))
    im.save(path)


main()
