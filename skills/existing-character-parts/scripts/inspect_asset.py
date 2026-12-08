"""Import a 3D asset, inventory its mesh parts, and render a labeled preview."""

import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def arguments():
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--source")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--split-loose", action="store_true")
    return parser.parse_args(argv)


def clear_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)


def import_asset(path):
    suffix = path.suffix.lower()
    if suffix == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    elif suffix in {".glb", ".gltf"}:
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif suffix == ".obj":
        bpy.ops.wm.obj_import(filepath=str(path))
    elif suffix == ".stl":
        bpy.ops.wm.stl_import(filepath=str(path))
    else:
        raise ValueError(f"Unsupported source format: {suffix}")


def split_loose(meshes):
    for obj in list(meshes):
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.separate(type="LOOSE")
        bpy.ops.object.mode_set(mode="OBJECT")


def bounds(objects):
    points = [obj.matrix_world @ Vector(corner) for obj in objects for corner in obj.bound_box]
    if not points:
        raise RuntimeError("No mesh geometry found")
    low = Vector(tuple(min(p[i] for p in points) for i in range(3)))
    high = Vector(tuple(max(p[i] for p in points) for i in range(3)))
    return low, high


def object_bounds(obj):
    points = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    low = Vector(tuple(min(p[i] for p in points) for i in range(3)))
    high = Vector(tuple(max(p[i] for p in points) for i in range(3)))
    return low, high


def ensure_material(obj):
    if obj.data.materials:
        return
    material = bpy.data.materials.get("InspectionMetal") or bpy.data.materials.new("InspectionMetal")
    material.diffuse_color = (0.22, 0.25, 0.3, 1.0)
    material.metallic = 0.7
    material.roughness = 0.32
    obj.data.materials.append(material)


def point_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def make_preview(meshes, output_path):
    low, high = bounds(meshes)
    center = (low + high) * 0.5
    span = high - low
    thin_axis = min(range(3), key=lambda i: max(span[i], 1e-6))
    view_span = [span[i] for i in range(3) if i != thin_axis]
    distance = max(max(span), 1.0) * 2.2
    location = center.copy()
    location[thin_axis] += distance

    camera_data = bpy.data.cameras.new("InspectionCamera")
    camera = bpy.data.objects.new("InspectionCamera", camera_data)
    bpy.context.scene.collection.objects.link(camera)
    camera.location = location
    point_at(camera, center)
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = max(max(view_span) * 1.28, 1.0)
    bpy.context.scene.camera = camera

    key_data = bpy.data.lights.new("InspectionKey", "AREA")
    key_data.energy = 1100
    key_data.shape = "DISK"
    key_data.size = max(max(span), 1.0)
    key = bpy.data.objects.new("InspectionKey", key_data)
    bpy.context.scene.collection.objects.link(key)
    key.location = center + Vector((distance * 0.5, -distance * 0.35, distance * 0.65))
    point_at(key, center)

    label_material = bpy.data.materials.new("InspectionLabels")
    label_material.diffuse_color = (1.0, 0.72, 0.12, 1.0)
    label_material.use_nodes = True
    bsdf = label_material.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (1.0, 0.52, 0.04, 1.0)
        bsdf.inputs["Emission Color"].default_value = (1.0, 0.2, 0.01, 1.0)
        bsdf.inputs["Emission Strength"].default_value = 1.5

    text_size = max(max(span) * 0.018, 0.015)
    for mesh in meshes:
        part_low, part_high = object_bounds(mesh)
        text_data = bpy.data.curves.new(f"label_{mesh.name}", "FONT")
        text_data.body = mesh.name
        text_data.align_x = "CENTER"
        text_data.size = text_size
        text_data.materials.append(label_material)
        label = bpy.data.objects.new(f"label_{mesh.name}", text_data)
        bpy.context.scene.collection.objects.link(label)
        label.location = (part_low + part_high) * 0.5
        label.location[2] = part_high[2] + text_size * 1.5
        label.rotation_euler = camera.rotation_euler

    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.show_shadows = True
    scene.display.shading.show_cavity = True
    scene.display.shading.cavity_type = "WORLD"
    scene.render.resolution_x = 1200
    scene.render.resolution_y = 900
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(output_path)
    scene.render.film_transparent = False
    scene.world.color = (0.025, 0.03, 0.045)
    bpy.ops.render.render(write_still=True)


def main():
    args = arguments()
    output = Path(args.output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    if args.source:
        source = Path(args.source).resolve()
        clear_scene()
        import_asset(source)

    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    if not meshes:
        raise RuntimeError("The scene contains no mesh objects")
    if args.split_loose:
        split_loose(meshes)
        meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]

    for obj in meshes:
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        bpy.ops.object.origin_set(type="ORIGIN_GEOMETRY", center="BOUNDS")

    meshes.sort(key=lambda obj: (-object_bounds(obj)[1].z, object_bounds(obj)[0].x, object_bounds(obj)[0].y))
    for index, obj in enumerate(meshes, 1):
        obj.name = f"part_{index:03d}"
        obj.data.name = f"part_{index:03d}_mesh"
        ensure_material(obj)

    inventory = {"parts": []}
    for obj in meshes:
        low, high = object_bounds(obj)
        inventory["parts"].append(
            {
                "name": obj.name,
                "vertices": len(obj.data.vertices),
                "faces": len(obj.data.polygons),
                "location": list(obj.location),
                "dimensions": list(obj.dimensions),
                "bounds_min": list(low),
                "bounds_max": list(high),
            }
        )
    (output / "parts.json").write_text(json.dumps(inventory, indent=2), encoding="utf-8")

    make_preview(meshes, output / "parts_preview.png")
    bpy.ops.wm.save_as_mainfile(filepath=str(output / "inspection.blend"))
    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.export_scene.gltf(filepath=str(output / "inspection.glb"), export_format="GLB", use_selection=True)
    print(f"Inspected {len(meshes)} mesh part(s) in {output}")


if __name__ == "__main__":
    main()
