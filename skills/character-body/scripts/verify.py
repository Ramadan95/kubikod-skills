import bpy
import json
import struct
from pathlib import Path
import numpy as np
from job import cfg,out,dump

def scene_meshes():
    return [obj for obj in bpy.context.scene.objects if obj.type=='MESH']

def measure(objects):
    world_points=np.concatenate([np.array([obj.matrix_world@v.co for v in obj.data.vertices])
                                 for obj in objects])
    assert np.isfinite(world_points).all()
    low,high=world_points.min(0),world_points.max(0)
    return dict(min=low.tolist(),max=high.tolist(),dimensions=(high-low).tolist())

def triangle_counts(objects):
    counts={}
    for obj in objects:
        obj.data.calc_loop_triangles()
        counts[obj.name]=len(obj.data.loop_triangles)
    return counts

objects=scene_meshes()
bounds=measure(objects)
counts=triangle_counts(objects)
assert not any(obj.type=='ARMATURE' for obj in bpy.context.scene.objects)
assert all(not obj.vertex_groups and not obj.data.shape_keys for obj in objects)
assert not bpy.data.actions
used_images={node.image for obj in objects for slot in obj.material_slots
             for node in slot.material.node_tree.nodes if node.type=='TEX_IMAGE'}
assert len(used_images)>=3 and all(image and image.packed_file for image in used_images)
raw=(out/'body.glb').read_bytes()
magic,version,total,length,chunk_type=struct.unpack_from('<4sIIII',raw)
assert (magic,version,total,chunk_type)==(b'glTF',2,len(raw),0x4E4F534A)
gltf=json.loads(raw[20:20+length])
assert not any(gltf.get(key) for key in ('animations','skins','cameras'))
assert len(gltf['images'])>=len(used_images)
assert all('bufferView' in image and 'uri' not in image for image in gltf['images'])
exported={}
for mesh in gltf['meshes']:
    count=0
    for part in mesh['primitives']:
        attrs=part['attributes']
        assert part.get('mode',4)==4 and not part.get('targets')
        assert not any(key.startswith(('JOINTS_','WEIGHTS_')) for key in attrs)
        assert {'NORMAL','TEXCOORD_0','POSITION'}<=attrs.keys()
        count+=gltf['accessors'][part['indices']]['count']//3
    exported[mesh['name']]=count
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj,do_unlink=True)
bpy.ops.import_scene.gltf(filepath=str(out/'body.glb'))
imported=scene_meshes()
actual=measure(imported)
assert counts==triangle_counts(imported)
for key in ('min','max'):
    np.testing.assert_allclose(actual[key],bounds[key],atol=2e-6,rtol=0)
assert abs(actual['min'][2])<2e-6 and abs(actual['max'][2]-cfg['height'])<2e-6
assert sum(exported.values())==sum(counts.values())
review=out/'review'
review.mkdir(exist_ok=True)
result=dict(blend=bounds,glb_reimport=actual,triangle_counts=exported,total=sum(counts.values()),
            mesh_objects=[o.name for o in imported],embedded_images=[i.get('name') for i in gltf['images']],
            packed_blend_images=sorted(im.name for im in used_images),nodes=[n.get('name') for n in gltf['nodes']])
dump(review/'verified.json',result)
print(result)
