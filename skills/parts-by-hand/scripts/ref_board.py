"""Чертёж в метрах, три односторонние плоскости и ортокамеры Blender.
blender --background -noaudio -P ref_board.py -- --parts input/parts --slot greave
  --height .57 --out board.blend  (одной строкой; вместо --height можно --model исходник.glb).
В сборке: add_board(parts, slot, height, origin=(cx,cy,zmin), objects=[obj]).
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import bpy
from mathutils import Vector

SCRIPTS = Path(__file__).resolve().parent
VIEWS = ("front", "back", "side")
RIGHT = {"front": Vector((1,0,0)), "back": Vector((-1,0,0)), "side": Vector((0,1,0))}
TOWARD = {"front": Vector((0,-1,0)), "back": Vector((0,1,0)), "side": Vector((1,0,0))}
UP = Vector((0,0,1))


def arguments():
    return sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []


def import_model(path):
    bpy.ops.import_scene.gltf(filepath=str(Path(path).resolve()))
    return [o for o in bpy.context.selected_objects if o.type == "MESH"]


def bounds(objects):
    import numpy as np
    # Вершины, а не восемь углов локальной рамки повёрнутого объекта.
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for obj in objects:
        evaluated = obj.evaluated_get(deps)
        mesh = evaluated.to_mesh()
        try:
            if not len(mesh.vertices):
                continue
            points = np.empty(3*len(mesh.vertices), dtype=np.float32)
            mesh.vertices.foreach_get("co", points)
            m = np.asarray(evaluated.matrix_world)
            points = points.reshape(-1,3) @ m[:3,:3].T + m[:3,3]
            lo, hi = np.minimum(lo, points.min(axis=0)), np.maximum(hi, points.max(axis=0))
        finally:
            evaluated.to_mesh_clear()
    if not np.all(np.isfinite(lo)) or hi[2] <= lo[2]:
        raise ValueError("Нужен меш положительной высоты")
    return Vector(lo), Vector(hi)


def prepare(parts, slot, folder, mode, python=None):
    python = python or os.getenv("PARTS_PYTHON") or shutil.which("python")
    if not python:
        raise RuntimeError("Укажите PARTS_PYTHON — внешний Python с Pillow и numpy")
    subprocess.run([python, "-B", str(SCRIPTS/"view_profiles.py"), "--parts", str(parts),
                    "--slot", slot, "--out", str(folder), "--prepare", mode], check=True)
    return json.loads((Path(folder)/"views.json").read_text(encoding="utf-8"))


def camera(view, center, span, distance, collection):
    data = bpy.data.cameras.new(f"Ortho.{view}")
    obj = bpy.data.objects.new(data.name, data)
    collection.objects.link(obj)
    data.type, data.ortho_scale = "ORTHO", span
    data.clip_start, data.clip_end = distance*.001, distance*4
    obj.location = Vector(center) + TOWARD[view]*distance
    obj.rotation_euler = (-TOWARD[view]).to_track_quat("-Z","Y").to_euler()
    return obj


def activate_view(cam):
    scene = bpy.context.scene
    scene.camera = cam
    scene.render.resolution_x, scene.render.resolution_y = cam["source_size"]
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1


def studio_world():
    """Мягкое освещение для создаваемого отдельного файла чертежа."""
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 12
    scene.world = bpy.data.worlds.new("Рассеянный свет")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes.get("Background").inputs[0].default_value = (.86,.86,.86,1)
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"


def add_board(parts, slot, height=None, origin=None, objects=(), work=None, python=None):
    """origin задаёт центр XY и низ Z. Если указан objects, высота и начало выводятся из мешей."""
    extent = 0
    if objects:
        lo, hi = bounds(objects)
        extent = max(hi-lo)
        if height is None:
            height = hi.z-lo.z
        if origin is None:
            origin = ((lo.x+hi.x)/2, (lo.y+hi.y)/2, lo.z)
    if height is None or height <= 0:
        raise ValueError("Укажите height > 0 или objects")
    origin = Vector(origin if origin is not None else (0,0,0))
    coll = bpy.data.collections.new(f"Чертёж · {slot}")
    bpy.context.scene.collection.children.link(coll)
    cams = {}
    with tempfile.TemporaryDirectory(dir=work or Path.cwd()) as temp:
        meta = prepare(parts, slot, temp, "board", python)
        for view in VIEWS:
            w,h = meta[view]["size"]
            l,t,r,b = meta[view]["box"]
            px = height/(b-t)
            right, normal = RIGHT[view], TOWARD[view]
            center = origin + right*((w-l-r)*px/2) + UP*(height/2+(t+b-h)*px/2)
            dist = 3*max(extent, height, w*px, h*px)
            plane_center = center-normal*(dist/3)
            vertices = [plane_center+right*(u*w*px/2)+UP*(v*h*px/2)
                        for u,v in ((-1,-1),(1,-1),(1,1),(-1,1))]
            mesh = bpy.data.meshes.new(f"Референс.{view}")
            mesh.from_pydata(vertices, [], [(0,1,2,3)])
            obj = bpy.data.objects.new(mesh.name, mesh)
            coll.objects.link(obj)
            uv = mesh.uv_layers.new()
            for loop, co in zip(uv.data, ((0,0),(1,0),(1,1),(0,1))):
                loop.uv = co
            img = bpy.data.images.load(str(Path(temp)/f"{view}.png"))
            img.name = f"{slot}.{view}.board"
            img.pack()
            mat = bpy.data.materials.new(obj.name)
            mat.use_nodes = True
            mat.use_backface_culling = True
            tree = mat.node_tree
            tree.nodes.clear()
            node, link = tree.nodes.new, tree.links.new
            tex = node("ShaderNodeTexImage")
            tex.image = img
            emission = node("ShaderNodeEmission")
            link(tex.outputs["Color"], emission.inputs["Color"])
            opacity = node("ShaderNodeMath")
            opacity.operation = "MULTIPLY"
            facing = node("ShaderNodeMath")
            facing.operation = "SUBTRACT"
            facing.inputs[0].default_value = 1
            link(node("ShaderNodeNewGeometry").outputs["Backfacing"], facing.inputs[1])
            link(facing.outputs[0], opacity.inputs[0])
            link(tex.outputs["Alpha"], opacity.inputs[1])
            mix = node("ShaderNodeMixShader")
            link(opacity.outputs[0], mix.inputs[0])
            link(node("ShaderNodeBsdfTransparent").outputs[0], mix.inputs[1])
            link(emission.outputs[0], mix.inputs[2])
            link(mix.outputs[0], node("ShaderNodeOutputMaterial").inputs["Surface"])
            mesh.materials.append(mat)
            obj.visible_shadow = False
            obj.visible_diffuse = obj.visible_glossy = obj.visible_transmission = False
            cam = camera(view, center, max(w,h)*px, dist, coll)
            cam["source_size"] = [w,h]
            cams[view] = cam
    activate_view(cams["front"])
    bpy.context.scene.unit_settings.system = "METRIC"
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.region_3d.view_perspective = "CAMERA"
                area.spaces.active.shading.type = "MATERIAL"
    return coll, cams


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", required=True, type=Path)
    parser.add_argument("--slot", required=True)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--height", type=float)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(arguments())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objs = import_model(args.model) if args.model else []
    studio_world()
    add_board(args.parts, args.slot, args.height, objects=objs, work=args.out.parent)
    bpy.ops.wm.save_as_mainfile(filepath=str(args.out.resolve()))


if __name__ == "__main__":
    main()

