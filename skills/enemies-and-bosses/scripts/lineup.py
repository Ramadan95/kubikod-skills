"""Лист «ряд»: герой и враги в одну линию с игровой камеры ARPG, силуэты и числа.

Фоновый Blender, одной строкой:
  & $Blender -b -noaudio --factory-startup --python-exit-code 2 -P lineup.py --
      --out review\\lineup hero.glb grunt.glb grunt.glb@1.2 boss.fbx
Первая модель - герой (мерило). `путь@k` - тот же файл в равномерном масштабе k
(элита, размерный вариант) без новой модели. Модели смотрят в -Y (как у нас в Blender).
Ключи: --tilt 55 (наклон камеры вниз, градусы) --fov 35 (вертикальный угол)
--span 13 (метров пола по вертикали кадра) --floor 2b2724 (цвет пола биома)
--width 3440 --height 1440 --gap 1.0 (м между моделями) --samples 16
--sun 3 (сила солнца; ставь как в игровой сцене, если она уже есть).
Пишет game.png (игровой свет: солнце 45° и тёмное небо), silhouette.png (чёрное
на белом), sheet.png (оба кадра вполовину, друг под другом) и lineup.json:
высота на экране (px и доля героя), площадь, треугольники, светлота L* врага и
пола рядом, ΔL*, предупреждения. Порядок в json - слева направо.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

MIN_PX, MIN_DL = 70, 15.0


def parse():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("models", nargs="+")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--tilt", type=float, default=55)
    p.add_argument("--fov", type=float, default=35)
    p.add_argument("--span", type=float, default=13)
    p.add_argument("--floor", default="2b2724")
    p.add_argument("--width", type=int, default=3440)
    p.add_argument("--height", type=int, default=1440)
    p.add_argument("--gap", type=float, default=1.0)
    p.add_argument("--samples", type=int, default=16)
    p.add_argument("--sun", type=float, default=3.0)
    return p.parse_args(argv)


def srgb_to_linear(c):
    c = np.asarray(c, dtype=np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def lightness(rgb):
    lin = srgb_to_linear(rgb)
    y = lin[..., 0] * 0.2126 + lin[..., 1] * 0.7152 + lin[..., 2] * 0.0722
    return np.where(y > 216 / 24389, 116 * np.cbrt(y) - 16, y * 24389 / 27)


def import_model(spec):
    path, _, k = spec.partition("@")
    path = Path(path)
    before = set(bpy.data.objects)
    if path.suffix.lower() == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    else:
        bpy.ops.import_scene.gltf(filepath=str(path))
    new = [o for o in bpy.data.objects if o not in before]
    name = path.stem + (f"@{k}" if k else "")
    holder = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(holder)
    for o in new:
        if o.parent is None:
            o.parent = holder
    holder.scale = (float(k or 1),) * 3
    meshes = [o for o in new if o.type == "MESH"]
    if not meshes:
        raise SystemExit(f"в {path} нет сеток")
    return {"name": name, "file": str(path), "scale": float(k or 1),
            "holder": holder, "meshes": meshes}


def bounds(meshes):
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for o in meshes:
        ev = o.evaluated_get(dg)
        pts += [ev.matrix_world @ Vector(c) for c in ev.bound_box]
    lo = Vector(min(p[i] for p in pts) for i in range(3))
    hi = Vector(max(p[i] for p in pts) for i in range(3))
    return lo, hi


def triangles(meshes):
    dg = bpy.context.evaluated_depsgraph_get()
    total = 0
    for o in meshes:
        me = o.evaluated_get(dg).to_mesh()
        total += sum(len(p.vertices) - 2 for p in me.polygons)
        o.evaluated_get(dg).to_mesh_clear()
    return total


def read_png(path):
    img = bpy.data.images.load(str(path), check_existing=False)
    img.colorspace_settings.name = "Non-Color"
    w, h = img.size
    a = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(a)
    bpy.data.images.remove(img)
    return a.reshape(h, w, 4)[::-1]  # строка 0 - верх кадра


def write_png(path, rgb):
    h, w = rgb.shape[:2]
    img = bpy.data.images.new(path.stem, w, h, alpha=True)
    img.colorspace_settings.name = "Non-Color"
    rgba = np.ones((h, w, 4), dtype=np.float32)
    rgba[..., :3] = rgb
    img.pixels.foreach_set(rgba[::-1].ravel())
    img.filepath_raw = str(path)
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def render(scene, path):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def main():
    a = parse()
    a.out.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    items = [import_model(s) for s in a.models]

    # Ряд слева направо, подошвы на Z=0, центр ряда в начале координат.
    x = 0.0
    for it in items:
        lo, hi = bounds(it["meshes"])
        it["holder"].location += Vector((x - lo.x, -(lo.y + hi.y) / 2, -lo.z))
        lo, hi = bounds(it["meshes"])
        it["height_m"] = round(hi.z - lo.z, 3)
        it["width_m"] = round(hi.x - lo.x, 3)
        x = hi.x + a.gap
    shift = -(x - a.gap) / 2
    for it in items:
        it["holder"].location.x += shift
        it["tris"] = triangles(it["meshes"])

    # Игровая камера: смотрит в +Y и вниз на tilt градусов.
    tilt, fov = math.radians(a.tilt), math.radians(a.fov)
    dist = a.span * math.sin(tilt) / (2 * math.tan(fov / 2))
    target = Vector((0, 0, items[0]["height_m"] / 2))
    cam_data = bpy.data.cameras.new("GameCam")
    cam_data.sensor_fit = "VERTICAL"
    cam_data.angle = fov
    cam_data.clip_end = dist * 4
    cam = bpy.data.objects.new("GameCam", cam_data)
    scene.collection.objects.link(cam)
    cam.location = target + Vector((0, -math.cos(tilt), math.sin(tilt))) * dist
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam
    scene.render.resolution_x, scene.render.resolution_y = a.width, a.height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.dither_intensity = 0
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"

    # Пол биома.
    bpy.ops.mesh.primitive_plane_add(size=dist * 6)
    floor = bpy.context.active_object
    mat = bpy.data.materials.new("Floor")
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    fc = srgb_to_linear([int(a.floor[i:i + 2], 16) / 255 for i in (0, 2, 4)])
    bsdf.inputs["Base Color"].default_value = (*fc, 1)
    bsdf.inputs["Roughness"].default_value = 0.9
    floor.data.materials.append(mat)

    # 1. Маски: Workbench, плоский цвет объекта, без сглаживания.
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.render_aa = "OFF"
    sh = scene.display.shading
    sh.light, sh.color_type = "FLAT", "OBJECT"
    sh.show_shadows = sh.show_cavity = sh.show_object_outline = sh.show_specular_highlight = False
    floor.hide_render = True
    scene.render.film_transparent = True
    scene.render.image_settings.color_mode = "RGBA"
    ids = []
    for i, it in enumerate(items):
        c = ((i + 1) * 37 % 256 / 255, (i + 1) * 91 % 256 / 255, (i + 1) * 157 % 256 / 255)
        ids.append(np.array(c))
        for o in it["meshes"]:
            o.color = (*srgb_to_linear(c), 1)
    render(scene, a.out / "_ids.png")
    px = read_png(a.out / "_ids.png")
    alpha = px[..., 3] > 0.5
    dist2 = np.stack([((px[..., :3] - c) ** 2).sum(-1) for c in ids])
    label = np.where(alpha, dist2.argmin(0), -1)
    (a.out / "_ids.png").unlink()

    sil = np.where(alpha[..., None], 0.0, 1.0) * np.ones(3)
    write_png(a.out / "silhouette.png", sil)

    # 2. Игровой кадр: EEVEE (или Cycles, если EEVEE не запустился).
    floor.hide_render = False
    scene.render.film_transparent = False
    scene.render.image_settings.color_mode = "RGB"
    world = bpy.data.worlds.new("Night")
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.02, 0.022, 0.03, 1)
    world.node_tree.nodes["Background"].inputs[1].default_value = 1.0
    scene.world = world
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy = a.sun
    sun.data.angle = math.radians(3)
    sun.rotation_euler = (math.radians(45), 0, math.radians(-35))
    scene.collection.objects.link(sun)
    engine_used = None
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "CYCLES"):
        try:
            scene.render.engine = engine
        except TypeError:
            continue
        if engine == "CYCLES":
            scene.cycles.device = "CPU"
            scene.cycles.samples = a.samples
        else:
            try:
                scene.eevee.taa_render_samples = a.samples
            except AttributeError:
                pass
        try:
            render(scene, a.out / "game.png")
            engine_used = engine
            break
        except RuntimeError as err:
            print("render failed on", engine, err)
    game = read_png(a.out / "game.png")[..., :3]
    L = lightness(game)

    # Числа по каждой модели.
    hero_h, hero_area = None, None
    warnings = []
    rows = []
    for i, it in enumerate(items):
        m = label == i
        ys, xs = np.nonzero(m)
        rec = {"index": i, **{k: it[k] for k in ("name", "file", "scale", "height_m", "width_m", "tris")}}
        if not len(ys):
            rec["warning"] = "не видно в кадре"
            warnings.append(f"{it['name']}: не видно в кадре")
            rows.append(rec)
            continue
        y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
        h, area = int(y1 - y0 + 1), int(m.sum())
        if i == 0:
            hero_h, hero_area = h, area
        pad = max(4, h // 4)
        win = (slice(max(0, y0 - pad), y1 + pad + 1), slice(max(0, x0 - pad), x1 + pad + 1))
        floor_px = (label[win] == -1)
        mean_l = float(L[m].mean())
        floor_l = float(np.median(L[win][floor_px])) if floor_px.any() else float("nan")
        cut = bool(y0 == 0 or x0 == 0 or y1 == a.height - 1 or x1 == a.width - 1)
        rec.update({
            "screen_h_px": h,
            "screen_h_pct": round(100 * h / a.height, 1),
            "screen_area_px": area,
            "vs_hero_h": round(h / hero_h, 2),
            "vs_hero_area": round(area / hero_area, 2),
            "mean_L": round(mean_l, 1),
            "floor_L": round(floor_l, 1),
            "delta_L": round(abs(mean_l - floor_l), 1),
            "cut_off": cut,
        })
        if i > 0 and h < MIN_PX and area < 0.5 * hero_area:
            warnings.append(f"{it['name']}: мелко ({h} px, площадь {rec['vs_hero_area']} героя)")
        if i > 0 and rec["delta_L"] < MIN_DL:
            warnings.append(f"{it['name']}: сливается с полом (ΔL* {rec['delta_L']})")
        if cut:
            warnings.append(f"{it['name']}: обрезан краем кадра")
        rows.append(rec)

    sheet = np.concatenate([game[::2, ::2], sil[::2, ::2]], axis=0)
    write_png(a.out / "sheet.png", sheet)
    report = {
        "camera": {"tilt": a.tilt, "fov": a.fov, "span_m": a.span, "distance_m": round(dist, 2),
                   "resolution": [a.width, a.height], "engine": engine_used},
        "floor": a.floor,
        "thresholds": {"min_px": MIN_PX, "min_delta_L": MIN_DL},
        "models": rows,
        "warnings": warnings,
    }
    (a.out / "lineup.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("LINEUP", "OK" if not warnings else f"WARN {len(warnings)}", a.out)
    for w in warnings:
        print("  -", w)


main()
