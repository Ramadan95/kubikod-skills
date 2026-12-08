"""Стартовый модульный набор локации кодом: заготовка, которую исполнитель меняет под биом.

Фоновый Blender, без окна и звука:
  & $B -b -noaudio --factory-startup --python-exit-code 2 -P kit_starter.py --
      --out <папка_набора> [--grid 4] [--height 4] [--thick 0.6] [--cut 1.0] [--seed 7] [--prefix crypt]

Что строит (все размеры в метрах, Z вверх, лицо стены смотрит в -Y = в комнату):
  пол 3 варианта (плиты 1 м, швы, просевшие и выбитые плиты), стена целая, стена
  разрушенная (урон только в середине - торцы как у целой), низкая стена для стороны
  камеры, стена с проходом 2 x 2.8 м, колонна в узле сетки (высокая и низкая), лестница
  на 1 м, мелкий мусор (без столкновения), завал (со столкновением), бочка (LOD0/LOD1),
  ящик целый и разбитый, настенный факел с гнездом света.

Правила, которые заготовка уже соблюдает (их проверяет kit_check.py):
  - у каждого модуля корень - Empty в пивоте: пол - центр клетки, стена - середина
    ребра клетки, колонна - узел сетки; всё на уровне пола z = 0;
  - торцы стен у стыка удалены (их закрывает сосед или колонна), профиль торцов
    одинаковый у всех вариантов семейства;
  - UV по миру: 1 единица UV = 2 м, поэтому модули со сдвигом кратным 2 м продолжают
    текстуру через стык; отделка (цоколь, карниз, рама) - в полосы trim sheet;
  - столкновение - дочерние `<имя>_COL` из простых коробок, гнёзда - Empty `SOCKET_*`;
  - LOD у пропсов - `_LOD0/_LOD1` (Unity сам делает LODGroup).

Пишет: <out>/kit.blend (галерея), <out>/fbx/<имя>.fbx (по модулю), <out>/kit.json.
"""
import argparse
import json
import math
import random
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

TRIM_BANDS = {"plinth": 0.0, "cap": 0.25, "frame": 0.5, "edge": 0.75}  # низ полосы v
BAND = 0.25
UV_M = 2.0  # метров на 1 единицу UV у тайлящихся материалов


def parse():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--grid", type=float, default=4.0)
    p.add_argument("--height", type=float, default=4.0)
    p.add_argument("--thick", type=float, default=0.6)
    p.add_argument("--cut", type=float, default=1.0)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--prefix", default="crypt")
    return p.parse_args(argv)


# ---------- материалы (для предпросмотра; в игру идут свои текстуры) ----------

def make_mat(name, rgb, rough=0.85, metal=0.0, noise=0.25):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    tex = nt.nodes.new("ShaderNodeTexNoise")
    tex.inputs["Scale"].default_value = 6.0
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    lo = [c * (1 - noise) for c in rgb] + [1]
    hi = [min(1, c * (1 + noise)) for c in rgb] + [1]
    ramp.color_ramp.elements[0].color = lo
    ramp.color_ramp.elements[1].color = hi
    nt.links.new(tex.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    return m


def materials(prefix):
    P = prefix.capitalize()
    return {
        "stone": make_mat(f"M_{P}_Stone", (0.045, 0.040, 0.036)),
        "floor": make_mat(f"M_{P}_Floor", (0.035, 0.032, 0.030)),
        "trim": make_mat(f"M_{P}_Trim", (0.060, 0.052, 0.045)),
        "wood": make_mat(f"M_{P}_PropWood", (0.060, 0.035, 0.018)),
        "metal": make_mat(f"M_{P}_PropMetal", (0.08, 0.08, 0.085), rough=0.5, metal=1.0, noise=0.1),
    }


# ---------- геометрия в bmesh ----------

class Builder:
    """Собирает один меш; каждая коробка знает свой материал и способ UV."""

    def __init__(self, mats_order):
        self.bm = bmesh.new()
        self.uv = self.bm.loops.layers.uv.new("UVMap")
        self.mats = mats_order  # список имён ключей материалов по индексу слота

    def box(self, x0, x1, y0, y1, z0, z1, mat="stone", bevel=0.0, drop=(), uv="world", band=None, rot=None, at=None):
        """Коробка. drop: какие грани убрать ('x-','x+','y-','y+','z-','z+'). rot/at - поворот вокруг Z и сдвиг."""
        bm = self.bm
        res = bmesh.ops.create_cube(bm, size=1.0)
        vs = res["verts"]
        sx, sy, sz = x1 - x0, y1 - y0, z1 - z0
        for v in vs:
            v.co = Vector(((v.co.x + 0.5) * sx + x0, (v.co.y + 0.5) * sy + y0, (v.co.z + 0.5) * sz + z0))
        faces = list({f for v in vs for f in v.link_faces})
        if bevel > 0:
            edges = list({e for v in vs for e in v.link_edges})
            r = bmesh.ops.bevel(bm, geom=edges + vs, offset=bevel, segments=1, affect="EDGES", profile=0.5)
            faces = list(set(faces) | set(r["faces"]))
            faces = [f for f in faces if f.is_valid]
        eps = 1e-4
        kill = []
        for f in faces:
            c, n = f.calc_center_median(), f.normal
            for d in drop:
                ax = "xyz".index(d[0])
                lim = (x0, y0, z0)[ax] if d[1] == "-" else (x1, y1, z1)[ax]
                if all(abs(v.co[ax] - lim) < eps for v in f.verts):
                    kill.append(f)
        if kill:
            bmesh.ops.delete(bm, geom=list(set(kill)), context="FACES")
        faces = [f for f in faces if f.is_valid]
        self.paint(faces, mat, uv, band, (x0, x1, y0, y1, z0, z1))
        if rot is not None or at is not None:
            m = Matrix.Translation(Vector(at or (0, 0, 0))) @ Matrix.Rotation(rot or 0.0, 4, "Z")
            bmesh.ops.transform(bm, matrix=m, verts=list({v for f in faces for v in f.verts}))
        return faces

    def paint(self, faces, mat, uv, band, bounds):
        idx = self.mats.index(mat)
        x0, x1, y0, y1, z0, z1 = bounds
        for f in faces:
            f.material_index = idx
            n = f.normal
            ax = max(range(3), key=lambda i: abs(n[i]))
            for loop in f.loops:
                p = loop.vert.co
                if uv == "trim" and band is not None:
                    b0 = TRIM_BANDS[band]
                    if ax == 2:  # верх/низ отделки: поперёк - по y
                        t = (p.y - y0) / max(y1 - y0, 1e-6)
                        u = p.x / UV_M
                    else:
                        t = (p.z - z0) / max(z1 - z0, 1e-6)
                        u = (p.x if ax == 1 else p.y) / UV_M
                    loop[self.uv].uv = (u, b0 + 0.02 + (BAND - 0.04) * min(max(t, 0), 1))
                else:
                    s = UV_M if uv == "world" else 1.0
                    a, b = [(1, 2), (0, 2), (0, 1)][ax]
                    loop[self.uv].uv = (p[a] / s, p[b] / s)

    def wall_strip(self, length, thick, heights, mat="stone"):
        """Тело стены колонками: heights - высоты по x от -L/2 до L/2 (n+1 точек). Без торцов и дна."""
        bm = self.bm
        n = len(heights) - 1
        xs = [-length / 2 + length * i / n for i in range(n + 1)]
        yf, yb = -thick / 2, thick / 2
        fb = [bm.verts.new((x, yf, 0)) for x in xs]
        ft = [bm.verts.new((x, yf, h)) for x, h in zip(xs, heights)]
        bb = [bm.verts.new((x, yb, 0)) for x in xs]
        bt = [bm.verts.new((x, yb, h)) for x, h in zip(xs, heights)]
        faces = []
        for i in range(n):
            faces.append(bm.faces.new((fb[i], fb[i + 1], ft[i + 1], ft[i])))
            faces.append(bm.faces.new((bb[i + 1], bb[i], bt[i], bt[i + 1])))
            faces.append(bm.faces.new((ft[i], ft[i + 1], bt[i + 1], bt[i])))
        bm.normal_update()
        self.paint(faces, mat, "world", None, (-length / 2, length / 2, yf, yb, 0, max(heights)))
        return faces

    def cylinder(self, r, z0, z1, seg, mat, at=(0, 0, 0), caps=True):
        bm = self.bm
        res = bmesh.ops.create_cone(bm, cap_ends=caps, cap_tris=False, segments=seg, radius1=r, radius2=r, depth=z1 - z0)
        vs = res["verts"]
        for v in vs:
            v.co = Vector((v.co.x + at[0], v.co.y + at[1], v.co.z + (z0 + z1) / 2 + at[2]))
        faces = list({f for v in vs for f in v.link_faces})
        bm.normal_update()
        self.paint(faces, mat, "local", None, (0, 0, 0, 0, 0, 0))
        return faces

    def to_object(self, name, mats):
        me = bpy.data.meshes.new(name)
        bmesh.ops.remove_doubles(self.bm, verts=self.bm.verts, dist=1e-5)
        bmesh.ops.recalc_face_normals(self.bm, faces=self.bm.faces)
        self.bm.to_mesh(me)
        self.bm.free()
        for k in self.mats:
            me.materials.append(mats[k])
        ob = bpy.data.objects.new(name, me)
        return ob


def collider_boxes(name, boxes):
    """Простые коробки столкновения одним мешем <name>_COL."""
    bm = bmesh.new()
    for (x0, x1, y0, y1, z0, z1) in boxes:
        res = bmesh.ops.create_cube(bm, size=1.0)
        for v in res["verts"]:
            v.co = Vector(((v.co.x + 0.5) * (x1 - x0) + x0, (v.co.y + 0.5) * (y1 - y0) + y0, (v.co.z + 0.5) * (z1 - z0) + z0))
    me = bpy.data.meshes.new(name + "_COL")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name + "_COL", me)
    ob.display_type = "WIRE"
    return ob


# ---------- модули ----------

class Kit:
    def __init__(self, a, mats, coll):
        self.a, self.mats, self.coll = a, mats, coll
        self.rng = random.Random(a.seed)
        self.items = []

    def module(self, name, role, family, nav, parts, cols=(), sockets=(), lod1=None):
        root = bpy.data.objects.new(name, None)
        root.empty_display_size = 0.5
        root["kit_type"] = role
        root["kit_family"] = family
        root["kit_nav"] = nav
        root["kit_grid"] = self.a.grid
        self.coll.objects.link(root)
        meshes = []
        if lod1 is None:
            ob = parts.to_object(name, self.mats)
            meshes.append(ob)
        else:
            meshes.append(parts.to_object(name + "_LOD0", self.mats))
            meshes.append(lod1.to_object(name + "_LOD1", self.mats))
        if cols:
            meshes.append(collider_boxes(name, cols))
        for ob in meshes:
            self.coll.objects.link(ob)
            ob.parent = root
        for sname, loc in sockets:
            s = bpy.data.objects.new("SOCKET_" + sname, None)
            s.location = loc
            s.empty_display_size = 0.2
            self.coll.objects.link(s)
            s.parent = root
        self.items.append(root)
        return root

    # пол: плиты 1 м, шов 4 см, база под плитами на всю клетку
    def floor(self, var):
        g = self.a.grid
        b = Builder(["floor", "stone"])
        b.box(-g / 2, g / 2, -g / 2, g / 2, -0.3, -0.02, mat="stone", drop=("z-",))
        n = int(round(g))
        missing = set()
        if var == "C":
            missing = set(self.rng.sample(range(n * n), 3))
        for i in range(n):
            for j in range(n):
                k = i * n + j
                x0, y0 = -g / 2 + i * g / n + 0.02, -g / 2 + j * g / n + 0.02
                x1, y1 = x0 + g / n - 0.04, y0 + g / n - 0.04
                top = 0.0
                if var in ("B", "C"):
                    top = -self.rng.uniform(0.0, 0.03)
                if k in missing:
                    # выбитая плита: два осколка ниже уровня
                    xm = (x0 + x1) / 2 + self.rng.uniform(-0.15, 0.15)
                    b.box(x0, xm - 0.03, y0, y1, -0.1, -0.05, mat="floor", bevel=0.02, drop=("z-",))
                    b.box(xm + 0.03, x1, y0, y1 - 0.2, -0.1, -0.07, mat="floor", bevel=0.02, drop=("z-",))
                    continue
                b.box(x0, x1, y0, y1, -0.08, top, mat="floor", bevel=0.015, drop=("z-",))
        return self.module(f"floor_{var}", "floor", "floor", "walk", b,
                           cols=[(-g / 2, g / 2, -g / 2, g / 2, -0.3, 0.0)])

    def _trims(self, b, x0, x1, t, cap_h=None, cap_spans=None):
        b.box(x0, x1, -t / 2 - 0.12, t / 2 + 0.12, 0.0, 0.35, mat="trim", bevel=0.03,
              drop=("x-", "x+", "z-"), uv="trim", band="plinth")
        if cap_h is not None:
            for (c0, c1) in (cap_spans or [(x0, x1)]):
                drop = tuple(d for d, v in (("x-", c0 == x0), ("x+", c1 == x1)) if v)
                b.box(c0, c1, -t / 2 - 0.08, t / 2 + 0.08, cap_h, cap_h + 0.2, mat="trim", bevel=0.03,
                      drop=drop, uv="trim", band="cap")

    def wall(self, var):
        g, H, t = self.a.grid, self.a.height, self.a.thick
        b = Builder(["stone", "trim"])
        n = 8
        hs = [H] * (n + 1)
        if var == "B":  # разрушенный верх: только середина, торцы - как у целой
            for i in range(2, n - 1):
                hs[i] = H - self.rng.uniform(0.6, 1.8)
        b.wall_strip(g, t, hs)
        spans = [(-g / 2, -g / 2 + 0.5), (g / 2 - 0.5, g / 2)] if var == "B" else None
        self._trims(b, -g / 2, g / 2, t, cap_h=H, cap_spans=spans)
        if var == "B":  # обломки у подножия со стороны комнаты
            for _ in range(4):
                x = self.rng.uniform(-1.2, 1.2)
                s = self.rng.uniform(0.2, 0.4)
                b.box(-s / 2, s / 2, -s / 2, s / 2, 0, s * 0.7, mat="stone", bevel=0.04, drop=("z-",),
                      rot=self.rng.uniform(0, 3.14), at=(x, -t / 2 - 0.4, 0))
        return self.module(f"wall_{var}", "wall", "wall", "block", b,
                           cols=[(-g / 2, g / 2, -t / 2 - 0.12, t / 2 + 0.12, 0, H)])

    def wall_cut(self):
        g, t, h = self.a.grid, self.a.thick, self.a.cut
        b = Builder(["stone", "trim"])
        n = 8
        hs = [h] + [h + self.rng.uniform(-0.3, 0.15) for _ in range(n - 1)] + [h]
        b.wall_strip(g, t, hs)
        self._trims(b, -g / 2, g / 2, t)
        return self.module("wall_cut_A", "wall_cut", "wall_cut", "block", b,
                           cols=[(-g / 2, g / 2, -t / 2 - 0.12, t / 2 + 0.12, 0, h)])

    def wall_door(self):
        g, H, t = self.a.grid, self.a.height, self.a.thick
        w, dh = 2.0, 2.8
        b = Builder(["stone", "trim"])
        b.box(-g / 2, -w / 2, -t / 2, t / 2, 0, H, drop=("x-", "z-"))
        b.box(w / 2, g / 2, -t / 2, t / 2, 0, H, drop=("x+", "z-"))
        b.box(-w / 2, w / 2, -t / 2, t / 2, dh, H, drop=("x-", "x+"))
        # рама прохода (trim), цоколь и карниз - те же профили, что у стены
        for xa, xb in ((-w / 2 - 0.25, -w / 2), (w / 2, w / 2 + 0.25)):
            b.box(xa, xb, -t / 2 - 0.1, t / 2 + 0.1, 0, dh + 0.25, mat="trim", bevel=0.03, drop=("z-",), uv="trim", band="frame")
        b.box(-w / 2 - 0.25, w / 2 + 0.25, -t / 2 - 0.1, t / 2 + 0.1, dh, dh + 0.3, mat="trim", bevel=0.03, uv="trim", band="frame")
        b.box(-g / 2, -w / 2 - 0.25, -t / 2 - 0.12, t / 2 + 0.12, 0, 0.35, mat="trim", bevel=0.03, drop=("x-", "z-"), uv="trim", band="plinth")
        b.box(w / 2 + 0.25, g / 2, -t / 2 - 0.12, t / 2 + 0.12, 0, 0.35, mat="trim", bevel=0.03, drop=("x+", "z-"), uv="trim", band="plinth")
        b.box(-g / 2, g / 2, -t / 2 - 0.08, t / 2 + 0.08, H, H + 0.2, mat="trim", bevel=0.03, drop=("x-", "x+"), uv="trim", band="cap")
        return self.module("wall_door_A", "wall_door", "wall", "door", b,
                           cols=[(-g / 2, -w / 2 - 0.25, -t / 2 - 0.12, t / 2 + 0.12, 0, H),
                                 (w / 2 + 0.25, g / 2, -t / 2 - 0.12, t / 2 + 0.12, 0, H)],
                           sockets=[("door", (0, 0, 0))])

    def pillar(self, low=False):
        H = self.a.cut + 0.3 if low else self.a.height + 0.3
        b = Builder(["stone", "trim"])
        b.box(-0.45, 0.45, -0.45, 0.45, 0, H, bevel=0.04, drop=("z-",))
        b.box(-0.55, 0.55, -0.55, 0.55, 0, 0.45, mat="trim", bevel=0.03, drop=("z-",), uv="trim", band="plinth")
        b.box(-0.55, 0.55, -0.55, 0.55, H - 0.05, H + 0.2, mat="trim", bevel=0.03, uv="trim", band="cap")
        name = "pillar_low_A" if low else "pillar_A"
        return self.module(name, "pillar_low" if low else "pillar", "pillar", "block", b,
                           cols=[(-0.55, 0.55, -0.55, 0.55, 0, H + 0.2)])

    def stairs(self):
        g = self.a.grid
        b = Builder(["floor", "stone"])
        steps, rise = 5, 1.0
        d = g / steps
        for i in range(steps):
            z1 = rise * (i + 1) / steps
            b.box(-g / 2, g / 2, -g / 2 + i * d, -g / 2 + (i + 1) * d, 0, z1, mat="floor", bevel=0.02, drop=("z-",))
        return self.module("stairs_A", "stairs", "stairs", "walk", b,
                           cols=[(-g / 2, g / 2, -g / 2 + i * d, g / 2, 0, rise * (i + 1) / steps) for i in range(steps)])

    def debris(self, pile):
        b = Builder(["stone"])
        cnt, hmax, r = (9, 0.8, 0.9) if pile else (6, 0.18, 1.1)
        for _ in range(cnt):
            s = self.rng.uniform(0.15, 0.45 if pile else 0.25)
            ang, dist = self.rng.uniform(0, 6.28), self.rng.uniform(0, r)
            h = min(s * 0.8, hmax)
            b.box(-s / 2, s / 2, -s / 2, s / 2, 0, h, bevel=0.03, drop=("z-",),
                  rot=self.rng.uniform(0, 3.14), at=(math.cos(ang) * dist, math.sin(ang) * dist, 0))
        if pile:
            b.box(-0.6, 0.6, -0.5, 0.5, 0, 0.55, bevel=0.08, drop=("z-",), rot=0.4)
            return self.module("debris_pile_A", "debris", "debris", "block", b,
                               cols=[(-0.75, 0.75, -0.65, 0.65, 0, 0.8)])
        return self.module("debris_small_A", "debris", "debris", "walk", b)

    def barrel(self):
        def build(seg):
            b = Builder(["wood", "metal"])
            b.cylinder(0.38, 0, 0.95, seg, "wood")
            for z in (0.15, 0.8):
                b.cylinder(0.395, z - 0.03, z + 0.03, seg, "metal", caps=False)
            return b
        return self.module("barrel_A", "prop", "barrel", "block", build(16), lod1=build(8),
                           cols=[(-0.4, 0.4, -0.4, 0.4, 0, 0.95)])

    def crate(self, broken):
        b = Builder(["wood", "metal"])
        if not broken:
            b.box(-0.4, 0.4, -0.4, 0.4, 0, 0.8, mat="wood", bevel=0.03, drop=("z-",), uv="local")
            return self.module("crate_A", "prop", "crate", "block", b, cols=[(-0.4, 0.4, -0.4, 0.4, 0, 0.8)],
                               sockets=[("loot", (0, 0, 0.4)), ("break", (0, 0, 0))])
        for i in range(7):  # доски разбитого ящика
            L = self.rng.uniform(0.4, 0.8)
            b.box(-L / 2, L / 2, -0.06, 0.06, 0, 0.03, mat="wood", bevel=0.01, uv="local",
                  rot=self.rng.uniform(0, 3.14), at=(self.rng.uniform(-0.6, 0.6), self.rng.uniform(-0.6, 0.6), 0))
        return self.module("crate_broken_A", "prop", "crate", "walk", b)

    def torch(self):
        b = Builder(["metal", "wood"])
        b.box(-0.08, 0.08, -0.06, 0.0, 1.9, 2.25, mat="metal", bevel=0.01, uv="local")
        b.box(-0.03, 0.03, -0.32, -0.06, 2.0, 2.04, mat="metal", uv="local")
        b.cylinder(0.035, 2.0, 2.45, 6, "wood", at=(0, -0.32, 0))
        return self.module("torch_wall_A", "prop", "torch", "none", b,
                           sockets=[("light", (0, -0.34, 2.55)), ("fx", (0, -0.32, 2.45))])


def export_fbx(root, path):
    bpy.ops.object.select_all(action="DESELECT")
    root.select_set(True)
    for ch in root.children:
        ch.select_set(True)
    bpy.context.view_layer.objects.active = root
    bpy.ops.export_scene.fbx(
        filepath=str(path), use_selection=True, object_types={"EMPTY", "MESH"},
        apply_scale_options="FBX_SCALE_ALL", axis_forward="-Z", axis_up="Y",
        bake_space_transform=True, mesh_smooth_type="FACE", add_leaf_bones=False,
        use_mesh_modifiers=True)


def tris(ob):
    return sum(len(p.vertices) - 2 for p in ob.data.polygons)


def main():
    a = parse()
    out = a.out.resolve()
    (out / "fbx").mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    coll = bpy.data.collections.new("Kit")
    bpy.context.scene.collection.children.link(coll)
    mats = materials(a.prefix)
    k = Kit(a, mats, coll)
    for v in "ABC":
        k.floor(v)
    k.wall("A"); k.wall("B"); k.wall_cut(); k.wall_door()
    k.pillar(False); k.pillar(True); k.stairs()
    k.debris(False); k.debris(True)
    k.barrel(); k.crate(False); k.crate(True); k.torch()

    info = []
    for i, root in enumerate(k.items):
        fbx = out / "fbx" / f"{root.name}.fbx"
        export_fbx(root, fbx)
        lod0 = [c for c in root.children if c.type == "MESH" and not c.name.endswith("_COL") and not c.name.endswith("_LOD1")]
        lod1 = [c for c in root.children if c.name.endswith("_LOD1")]
        info.append({
            "name": root.name, "type": root["kit_type"], "family": root["kit_family"], "nav": root["kit_nav"],
            "tris": sum(tris(c) for c in lod0), "tris_lod1": sum(tris(c) for c in lod1) or None,
            "colliders": sum(len(c.data.polygons) // 6 for c in root.children if c.name.endswith("_COL")),
            "sockets": [c.name for c in root.children if c.name.startswith("SOCKET_")],
            "fbx": str(fbx.relative_to(out)).replace("\\", "/"),
        })
        root.location = ((i % 6) * (a.grid + 2), -(i // 6) * (a.grid + 2), 0)  # галерея
    kit = {"grid": a.grid, "wall_height": a.height, "wall_thick": a.thick, "cut_height": a.cut,
           "uv_meters_per_unit": UV_M, "trim_bands": TRIM_BANDS, "pivot": {
               "floor": "центр клетки", "wall": "середина ребра клетки, лицо в -Y", "pillar": "узел сетки"},
           "modules": info}
    (out / "kit.json").write_text(json.dumps(kit, ensure_ascii=False, indent=1), encoding="utf-8")
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "kit.blend"))
    print(f"KIT BUILT: {len(info)} modules -> {out}")


main()
