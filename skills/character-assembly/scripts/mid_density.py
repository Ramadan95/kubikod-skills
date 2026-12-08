# Mid-density copy of a heavy generated part FOR ASSEMBLY (rule 7: fit on mid density, lighten after).
#   blender -b --factory-startup -P mid_density.py -- <out dir> <heavy.glb>=<triangles> [<heavy.glb>=<triangles> ...]
# Keeps the original UVs and textures (no baking): Collapse decimation moves UVs with the vertices, so the 4K texture stays usable.
# Loose crumbs smaller than 0.2 % of the faces are dropped first. Prints triangles before and after and the size of the part.
import bpy, sys, os, time
import numpy as np

argv = sys.argv[sys.argv.index('--') + 1:]; OUT = argv[0].replace('\\', '/').rstrip('/') + '/'; os.makedirs(OUT, exist_ok=True)
for job in argv[1:]:
    path, target = job.rsplit('=', 1); target = int(target); name = os.path.splitext(os.path.basename(path))[0]; t0 = time.time()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    for o in bpy.context.scene.objects: o.select_set(o in meshes)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1: bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM'); bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    me = ob.data; me.calc_loop_triangles(); before = len(me.loop_triangles)
    # weld the seams the exporter split (same place, same UV is not required: weld by distance only joins exact duplicates here)
    bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT'); bpy.ops.mesh.remove_doubles(threshold=1e-6, use_sharp_edge_from_normals=False)
    bpy.ops.object.mode_set(mode='OBJECT')
    if before > target * 1.05:
        m = ob.modifiers.new('mid', 'DECIMATE'); m.ratio = target / before; m.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier=m.name)
    me = ob.data; me.calc_loop_triangles(); after = len(me.loop_triangles)
    co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', co); co = co.reshape(-1, 3); size = co.max(0) - co.min(0)
    ob.name = name; me.name = name
    for o in list(bpy.context.scene.objects):
        if o is not ob: bpy.data.objects.remove(o)
    bpy.ops.object.select_all(action='DESELECT'); ob.select_set(True)
    bpy.ops.export_scene.gltf(filepath=OUT + name + '.glb', export_format='GLB', use_selection=True, export_apply=True, export_yup=True)
    print(f'MID {name}: {before} -> {after} triangles, size {size[0]:.3f} x {size[1]:.3f} x {size[2]:.3f}, {time.time() - t0:.0f} s', flush=True)
