"""Подготовить статические слоты из локальных файлов по явной карте объектов."""
from pathlib import Path
import math
import sys
import tempfile
import bpy
from mathutils import Matrix, Vector
from contract import FRAME, NAME, describe, load, require, save
from inspect_glb import file_digest

def convert(plan_file, dst, source):
    require(not dst.exists(), f"Выходная папка уже существует: {dst}")
    dst.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent) as temp:
        staged = Path(temp)/"parts"
        _convert(plan_file,staged,source)
        staged.rename(dst)

def _convert(plan_file, dst, source):
    plan = load(plan_file)
    require(isinstance(plan["items"],list) and plan["items"], "пустая карта слотов")
    dst.mkdir(parents=True,exist_ok=False)
    rows, history = [], []
    for item in plan["items"]:
        slot = item["slot"]
        require(NAME.fullmatch(slot) and slot not in {r["slot"] for r in rows}, f"неверное или повторное имя {slot}")
        src=(plan_file.parent/item["input"]).resolve()
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if src.suffix.lower()==".fbx":
            bpy.ops.import_scene.fbx(filepath=str(src))
        elif src.suffix.lower()==".glb":
            bpy.ops.import_scene.gltf(filepath=str(src))
        else:
            raise ValueError(f"{src}: нужен FBX или GLB")
        for arm in bpy.context.scene.objects:
            if arm.type=="ARMATURE":
                arm.data.pose_position="REST"
        bpy.context.view_layer.update()
        meshes=[o for o in bpy.context.scene.objects if o.type=="MESH" and not o.hide_render]
        wanted=item.get("objects")
        if wanted is not None:
            require(isinstance(wanted,list) and wanted and all(isinstance(n,str) and n for n in wanted), f"{slot}: objects должен содержать имена объектов")
            meshes=[o for o in meshes if o.name in wanted]
            require(set(wanted)=={o.name for o in meshes}, f"{slot}: проверьте список объектов")
        require(meshes, f"{slot}: нет геометрии")
        deps=bpy.context.evaluated_depsgraph_get()
        copies=[]
        correction=Matrix.Translation(Vector(item.get("offset_m",[0,0,0]))) @ Matrix.Rotation(math.radians(item.get("yaw_deg",0)),4,"Z") @ Matrix.Scale(item.get("scale",1.0),4)
        for obj in meshes:
            evaluated=obj.evaluated_get(deps)
            mesh=bpy.data.meshes.new_from_object(evaluated,preserve_all_data_layers=True,depsgraph=deps)
            mesh.transform(correction @ obj.matrix_world)
            if (correction @ obj.matrix_world).to_3x3().determinant()<0:
                mesh.flip_normals()
            static=bpy.data.objects.new("baked_mesh",mesh)
            bpy.context.collection.objects.link(static)
            copies.append(static)
        for obj in list(bpy.context.scene.objects):
            if obj not in copies:
                bpy.data.objects.remove(obj,do_unlink=True)
        bpy.ops.object.select_all(action="SELECT")
        bpy.context.view_layer.objects.active=copies[0]
        if len(copies)>1:
            bpy.ops.object.join()
        obj=bpy.context.object
        obj.name=slot
        obj.data.name=slot
        before=sum(len(p.vertices)-2 for p in obj.data.polygons)
        budget=item.get("max_triangles",before)
        require(type(budget) is int and budget>0, "неверный бюджет")
        if before>budget:
            modifier=obj.modifiers.new("LOD","DECIMATE")
            modifier.ratio=budget/before
            bpy.ops.object.modifier_apply(modifier=modifier.name)
        if not obj.data.materials:
            mat=bpy.data.materials.new(slot+"_base")
            obj.data.materials.append(mat)
        bpy.ops.export_scene.gltf(filepath=str(dst/(slot+".glb")),export_format="GLB",use_selection=True,export_skins=False,export_animations=False)
        row=describe(dst,slot,source)
        rows.append(row)
        history.append({"slot":slot,"input":str(src),"input_sha256":file_digest(src),"before":before,"after":row["triangles"]})
    save(dst/"manifest.json",{"version":1,"kind":"parts","frame":FRAME,"items":rows})
    save(dst/"conversion.json",history)

