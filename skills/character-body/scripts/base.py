import bpy
import addon_utils
import json
import numpy as np
from pathlib import Path
from mathutils import Matrix, Vector
from job import cfg, stage, dump

addon_utils.enable('bl_ext.user_default.mpfb', default_set=True)
from bl_ext.user_default.mpfb.services import HumanService, TargetService, LocationService

def coords(o):
    a=np.empty(len(o.data.vertices)*3,np.float32)
    o.data.vertices.foreach_get('co',a)
    return a.reshape(-1,3)

def snap(o, label):
    dg=bpy.context.evaluated_depsgraph_get(); e=o.evaluated_get(dg)
    me=bpy.data.meshes.new_from_object(e,preserve_all_data_layers=True,depsgraph=dg)
    n=bpy.data.objects.new(label,me); bpy.context.collection.objects.link(n)
    for g in o.vertex_groups:n.vertex_groups.new(name=g.name)
    me.transform(e.matrix_world)
    return n




bpy.context.preferences.filepaths.save_version = 0
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
macro = TargetService.get_default_macro_info_dict()
for key, value in cfg.get('macro', {}).items():
    if key not in macro:
        raise ValueError(key)
    if key == 'race':
        if set(value) != set(macro[key]) or min(value.values()) < 0 or abs(sum(value.values())-1) > .001:
            raise ValueError(value)
    elif not 0 <= value <= 1:
        raise ValueError((key, value))
    macro[key] = value
b=HumanService.create_human(macro_detail_dict=macro)
root=Path(LocationService.get_mpfb_data('targets'))
for key, value in cfg.get('targets', {}).items():
    target = (root / (key + '.target.gz')).resolve(strict=True)
    if not target.is_relative_to(root.resolve()):
        raise ValueError(key)
    TargetService.load_target(b, str(target), weight=value)
data=Path(LocationService.get_user_data())
folder=data/'eyes'/cfg['eyes']
eye=HumanService.add_mhclo_asset(str(folder/(cfg['eyes']+'.mhclo')),b,asset_type='eyes',subdiv_levels=0,material_type='NONE',set_up_rigging=False)
bpy.context.view_layer.update()
for o in (b,eye):
    n=snap(o,'Body' if o==b else 'Eyes')
    n.vertex_groups.clear()
    n.data.materials.clear()
    for p in n.data.polygons:p.use_smooth=True
b.modifiers.get("Hide helpers").show_viewport=False
bpy.context.view_layer.update()
raw=coords(b.evaluated_get(bpy.context.evaluated_depsgraph_get()))
groups=json.loads((root.parent/"mesh_metadata/basemesh_vertex_groups.json").read_text())
j={k:raw[np.concatenate([np.arange(i,j+1) for i,j in ranges])].mean(0) for k,ranges in groups.items() if k.startswith("joint-")}
for o in (eye,b): bpy.data.objects.remove(o,do_unlink=True)
b=bpy.data.objects['Body']; eye=bpy.data.objects['Eyes']
a=coords(b);lo=float(a[:,2].min()); hi=float(a[:,2].max())
tr=Matrix.Scale(cfg['height']/(hi-lo),4)@Matrix.Translation((0,0,-lo))
for o in (b,eye):o.data.transform(tr)
dump(stage/'joints.json',{k:list(tr@Vector(v)) for k,v in j.items()})
bpy.ops.wm.save_as_mainfile(filepath=str(stage/'base.blend'))
for o in (b,eye):
    a=coords(o); ed=np.array([list(e.vertices) for e in o.data.edges]);o.data.calc_loop_triangles()
    tri=np.array([list(t.vertices) for t in o.data.loop_triangles]);np.savez(stage/(o.name+'.npz'),v=a,e=ed,t=tri)
    print('MESH',o.name,len(a),a.min(0),a.max(0),[uv.name for uv in o.data.uv_layers])
print('SKIN',data)



material = data/'skins'/cfg['skin']/(cfg['skin']+'.mhmat')
diffuse = next(line.split(maxsplit=1)[1] for line in material.read_text().splitlines() if line.startswith('diffuseTexture '))
dump(stage/'assets.json', {'skin':str((material.parent/diffuse).resolve(strict=True))})
