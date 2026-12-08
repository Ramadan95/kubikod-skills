"""Три проекции в один baseColor 2048 и статический GLB. Запуск в фоновом Blender:
blender --background -noaudio -P project_paint.py -- --model module.glb --parts input/parts
  --slot greave --out painted.glb [--blend scene.blend] [--keep-uv] (одной строкой).
В сборке: paint(objects, parts, slot, output_glb, keep_uv=False). Исходный файл сохраняется.
"""
import argparse
import math
from pathlib import Path
import sys
import tempfile

import bpy

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from ref_board import VIEWS, arguments, bounds, import_model, prepare


def select(objects):
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]


def projection_material(meta, folder, lo, hi, power, target):
    mat = bpy.data.materials.new("Проекция исходных видов")
    mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    node, link = tree.nodes.new, tree.links.new
    geom = node("ShaderNodeNewGeometry")
    xyz, n = node("ShaderNodeSeparateXYZ"), node("ShaderNodeSeparateXYZ")
    link(geom.outputs["Position"],xyz.inputs[0])
    link(geom.outputs["Normal"],n.inputs[0])

    def plug(value, inp):
        if isinstance(value,(int,float)):
            inp.default_value = value
        else:
            link(value,inp)

    def calc(op, a, b=0):
        expr = node("ShaderNodeMath")
        expr.operation = op
        plug(a,expr.inputs[0])
        plug(b,expr.inputs[1])
        return expr.outputs[0]

    def texture(name, uv, mask=False):
        tex = node("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(str(folder/name))
        if mask:
            tex.image.colorspace_settings.name = "Non-Color"
        tex.extension = "EXTEND"
        link(uv,tex.inputs["Vector"])
        return tex.outputs["Color"]

    center = (lo+hi)/2
    height = hi.z-lo.z
    weights, colors = {}, {}
    for view in VIEWS:
        l,t,r,b = meta[view]["box"]
        w,h = meta[view]["size"]
        side = view == "side"
        axis, sign = ("Y" if side else "X"), (-1 if view == "back" else 1)
        # Пиксельный центр рамки предмета соответствует мировому центру XY.
        local = calc("SUBTRACT",xyz.outputs[axis],center.y if side else center.x)
        u = calc("ADD",calc("MULTIPLY",local,sign*(b-t)/(height*w)),(l+r)/(2*w))
        z = calc("SUBTRACT",xyz.outputs["Z"],lo.z)
        v = calc("ADD",calc("MULTIPLY",z,(b-t)/(height*h)),1-b/h)
        coord = node("ShaderNodeCombineXYZ")
        link(u,coord.inputs[0])
        link(v,coord.inputs[1])
        uv = coord.outputs[0]
        colors[view] = texture(f"{view}_color.png",uv)
        valid = texture(f"{view}_mask.png",uv,True)
        alignment = (calc("ABSOLUTE",n.outputs["X"]) if side else
                     calc("MAXIMUM",calc("MULTIPLY",n.outputs["Y"],-sign),0))
        # Небольшой вес протянутой каймы нужен, когда все три точки вне масок.
        confidence = calc("ADD",calc("MULTIPLY",valid,.999),.001)
        weights[view] = calc("MULTIPLY",calc("POWER",alignment,power),confidence)

    def mix(a,b,factor):
        m = node("ShaderNodeMixRGB")
        link(factor,m.inputs[0])
        link(a,m.inputs[1])
        link(b,m.inputs[2])
        return m.outputs[0]

    fb = calc("ADD",weights["front"],weights["back"])
    front_back = mix(colors["front"],colors["back"],calc("DIVIDE",weights["back"],fb))
    painted = mix(front_back,colors["side"],
                  calc("DIVIDE",weights["side"],calc("ADD",fb,weights["side"])))
    emit = node("ShaderNodeEmission")
    link(painted,emit.inputs["Color"])
    link(emit.outputs[0],node("ShaderNodeOutputMaterial").inputs["Surface"])
    dst = node("ShaderNodeTexImage")
    dst.image = target
    tree.nodes.active = dst
    return mat


def paint(objects, parts, slot, output_glb, resolution=2048, keep_uv=False, power=5., python=None):
    """Заменяет материалы переданных мешей. Для keep_uv нужен общий атлас без перекрытий."""
    if not objects or resolution < 64 or not math.isfinite(power) or power <= 0:
        raise ValueError("Нужны меши, размер >= 64 и положительный показатель смешивания")
    output = Path(output_glb).resolve()
    output.parent.mkdir(parents=True,exist_ok=True)
    lo, hi = bounds(objects)
    select(objects)
    for obj in objects:
        if obj.data.users > 1:
            obj.data = obj.data.copy()
    if keep_uv:
        if any(not obj.data.uv_layers.active for obj in objects):
            raise ValueError("При --keep-uv каждому мешу нужен UV-атлас")
    else:
        for obj in objects:
            uv = obj.data.uv_layers.new(name="PaintAtlas")
            obj.data.uv_layers.active = uv
            uv.active_render = True
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(65), island_margin=.012)
        bpy.ops.object.mode_set(mode="OBJECT")

    target = bpy.data.images.new(f"{slot}_baseColor",resolution,resolution,alpha=False)
    target.colorspace_settings.name = "sRGB"
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        meta = prepare(parts,slot,temp,"paint",python)
        proj = projection_material(meta,Path(temp),lo,hi,power,target)
        source_images = [nd.image for nd in proj.node_tree.nodes
                         if nd.type == "TEX_IMAGE" and nd.image != target]
        lining = None
        for obj in objects:
            mesh = obj.data
            # Необязательный атрибут граней сборщика для внутренней подкладки.
            inside = mesh.attributes.get("paint_lining")
            mesh.materials.clear()
            mesh.materials.append(proj)
            if inside:
                if lining is None:
                    lining = bpy.data.materials.new("Подкладка для запекания")
                    lining.use_nodes = True
                    tree = lining.node_tree
                    emission = tree.nodes.new("ShaderNodeEmission")
                    emission.inputs[0].default_value = (.045,.014,.017,1)
                    tree.links.new(emission.outputs[0],tree.nodes.get("Material Output").inputs[0])
                    dst = tree.nodes.new("ShaderNodeTexImage")
                    dst.image = target
                    tree.nodes.active = dst
                mesh.materials.append(lining)
                for poly in mesh.polygons:
                    poly.material_index = int(inside.data[poly.index].value)
        ret = bpy.ops.object.bake(type="EMIT", use_clear=True, margin=max(2,resolution//320),
                                  margin_type="EXTEND",use_selected_to_active=False)
        if "FINISHED" not in ret:
            raise RuntimeError(f"Запекание прервано: {ret}")
        target.pack()
        final = bpy.data.materials.new(f"{slot} · расписной металл")
        final.use_nodes = True
        tree = final.node_tree
        sample = tree.nodes.new("ShaderNodeTexImage")
        sample.image = target
        shader = tree.nodes.get("Principled BSDF")
        shader.inputs["Metallic"].default_value = .12
        shader.inputs["Roughness"].default_value = .56
        tree.links.new(sample.outputs[0],shader.inputs["Base Color"])
        for obj in objects:
            mesh = obj.data
            mesh.materials.clear()
            mesh.materials.append(final)
            # У всех материалов один атлас. Сделать его явным и для glTF.
            mesh.uv_layers.active.active_render = True
        bpy.data.materials.remove(proj)
        if lining:
            bpy.data.materials.remove(lining)
        for img in source_images:
            bpy.data.images.remove(img)
    select(objects)
    bpy.ops.export_scene.gltf(filepath=str(output),export_format="GLB",use_selection=True,
                              export_texcoords=True,export_cameras=False,export_lights=False)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",required=True,type=Path)
    parser.add_argument("--slot",required=True)
    parser.add_argument("--parts",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--blend",type=Path)
    parser.add_argument("--size",type=int,default=2048)
    parser.add_argument("--power",type=float,default=5)
    parser.add_argument("--keep-uv",action="store_true")
    args = parser.parse_args(arguments())
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objs = import_model(args.model)
    paint(objs,args.parts,args.slot,args.out,args.size,args.keep_uv,args.power)
    if args.blend:
        args.blend.parent.mkdir(parents=True,exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))


if __name__ == "__main__":
    main()

