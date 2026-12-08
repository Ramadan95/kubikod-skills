# High-poly generated part -> light game mesh that LOOKS like the high-poly one:
# the detail of the heavy mesh is baked into a normal map and its colours into a base-colour map on a new clean UV layout.
#   blender -b --factory-startup -P bake_lowpoly.py -- <high.glb> <out dir> <name> <target tris> <texture px> [quad] [voxel]   (env BAKE_CAGE, BAKE_RAY: shares of the size, defaults 0.02 and 0.05)
# Out: <out dir>/<name>.glb (low mesh + base colour + normal map), <name>_high|flat|baked.png (same view); prints BAKE GATE PASS/FAIL.
# voxel: for a head or anything with inner shells (the plain reduction tears it). Short rays (BAKE_CAGE=0.006 BAKE_RAY=0.016) for
# layered or feathered parts (skirt of plates, feather pauldron): long rays pick the wrong layer.
import bpy, bmesh, sys, os, math
from mathutils import Vector

a = sys.argv[sys.argv.index('--') + 1:]
src, out, name, tris, tex = a[0], a[1].replace('\\', '/').rstrip('/') + '/', a[2], int(a[3]), int(a[4]); quad = 'quad' in a[5:]; voxel = 'voxel' in a[5:]
src = os.path.abspath(src); out = os.path.abspath(out).replace(chr(92), '/') + '/'
os.makedirs(out, exist_ok=True)
for o in list(bpy.data.objects): bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.import_scene.gltf(filepath=src)
ms = [o for o in bpy.context.scene.objects if o.type == 'MESH']
bpy.ops.object.select_all(action='DESELECT')
for o in ms: o.select_set(True)
bpy.context.view_layer.objects.active = ms[0]
if len(ms) > 1: bpy.ops.object.join()
hi = bpy.context.view_layer.objects.active; hi.name = 'high'
bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM'); bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
for o in list(bpy.context.scene.objects):
    if o != hi: bpy.data.objects.remove(o, do_unlink=True)
size = max(hi.dimensions); n_hi = sum(len(p.vertices) - 2 for p in hi.data.polygons)

# ---- low mesh: a welded copy, reduced; smooth shading
lo = hi.copy(); lo.data = hi.data.copy(); lo.name = name; bpy.context.scene.collection.objects.link(lo)
bm = bmesh.new(); bm.from_mesh(lo.data); bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0004 * size); bm.to_mesh(lo.data); bm.free()
bpy.ops.object.select_all(action='DESELECT'); lo.select_set(True); bpy.context.view_layer.objects.active = lo
if lo.data.has_custom_normals: bpy.ops.mesh.customdata_custom_splitnormals_clear()
if voxel:     # one clean outer skin first (inner shells, eye sockets and doubled walls make the plain reduction tear the surface)
    lo.data.remesh_voxel_size = 0.0035 * size; lo.data.remesh_voxel_adaptivity = 0.0
    bpy.ops.object.voxel_remesh()
if quad:      # even quads that follow the form: better for parts that bend (body, face)
    try: bpy.ops.object.quadriflow_remesh(target_faces=tris // 2, use_mesh_symmetry=False, use_preserve_sharp=True, use_preserve_boundary=True, smooth_normals=True)
    except Exception as e: print('QUADRIFLOW failed, falling back to decimation:', e); quad = False
if not quad:
    n0 = sum(len(p.vertices) - 2 for p in lo.data.polygons)
    m = lo.modifiers.new('dec', 'DECIMATE'); m.ratio = min(1.0, tris / n0); bpy.ops.object.modifier_apply(modifier='dec')
me = lo.data
for p in me.polygons: p.use_smooth = True
n_lo = sum(len(p.vertices) - 2 for p in me.polygons)

# ---- new clean UV layout
while me.uv_layers: me.uv_layers.remove(me.uv_layers[0])
me.uv_layers.new(name='UVMap')
bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.004, area_weight=0.0, correct_aspect=True)
bpy.ops.object.mode_set(mode='OBJECT')

# ---- material of the low mesh with two fresh images
mat = bpy.data.materials.new(name + '_baked'); mat.use_nodes = True; nt = mat.node_tree
bs = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'); bs.inputs['Roughness'].default_value = 0.65; bs.inputs['Metallic'].default_value = 0.0
col = bpy.data.images.new(name + '_color', tex, tex, alpha=False); nrm = bpy.data.images.new(name + '_normal', tex, tex, alpha=False); nrm.colorspace_settings.name = 'Non-Color'
tc = nt.nodes.new('ShaderNodeTexImage'); tc.image = col; tn = nt.nodes.new('ShaderNodeTexImage'); tn.image = nrm
me.materials.clear(); me.materials.append(mat)

# ---- colours are taken as painted: a metallic surface has no diffuse colour and would bake black
for m_ in hi.data.materials:
    if not m_ or not m_.node_tree: continue
    for n_ in m_.node_tree.nodes:
        if n_.type == 'BSDF_PRINCIPLED':
            for l_ in list(n_.inputs['Metallic'].links): m_.node_tree.links.remove(l_)
            n_.inputs['Metallic'].default_value = 0.0

# ---- bake high -> low (Cycles, rays from the low surface both ways within a small distance)
sc = bpy.context.scene; sc.render.engine = 'CYCLES'; sc.cycles.samples = 4; sc.cycles.device = 'CPU'
bk = sc.render.bake; bk.use_selected_to_active = True; bk.cage_extrusion = float(os.environ.get('BAKE_CAGE', 0.02)) * size; bk.max_ray_distance = float(os.environ.get('BAKE_RAY', 0.05)) * size; bk.margin = 8; bk.use_clear = True
bpy.ops.object.select_all(action='DESELECT'); hi.select_set(True); lo.select_set(True); bpy.context.view_layer.objects.active = lo


def bake(kind, node):
    for n in nt.nodes: n.select = False
    node.select = True; nt.nodes.active = node
    if kind == 'DIFFUSE': bk.use_pass_direct = False; bk.use_pass_indirect = False; bk.use_pass_color = True
    bpy.ops.object.bake(type=kind)


bake('DIFFUSE', tc); bake('NORMAL', tn)
nt.links.new(tc.outputs['Color'], bs.inputs['Base Color'])
nm = nt.nodes.new('ShaderNodeNormalMap'); nt.links.new(tn.outputs['Color'], nm.inputs['Color']); nt.links.new(nm.outputs['Normal'], bs.inputs['Normal'])
col.pack(); nrm.pack()

# ---- proof render: high | low without the normal map | low with the maps
sc.cycles.samples = 24; sc.render.resolution_x = 560; sc.render.resolution_y = 700; sc.render.film_transparent = False
sc.view_settings.view_transform = 'Standard'
w = bpy.data.worlds.new('w'); w.use_nodes = True; w.node_tree.nodes['Background'].inputs[0].default_value = (0.55, 0.57, 0.62, 1); w.node_tree.nodes['Background'].inputs[1].default_value = 0.9; sc.world = w
sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN')); sun.data.energy = 2.6; sun.rotation_euler = (math.radians(55), 0, math.radians(35)); sc.collection.objects.link(sun)
cd = bpy.data.cameras.new('c'); cd.type = 'ORTHO'; cam = bpy.data.objects.new('c', cd); sc.collection.objects.link(cam); sc.camera = cam
pts = [hi.matrix_world @ Vector(c) for c in hi.bound_box]; c = sum(pts, Vector()) / 8; cd.ortho_scale = size * 1.12
r = math.radians(28); cam.location = c + Vector((math.sin(r) * size * 4, -math.cos(r) * size * 4, size * 0.5)); cam.rotation_euler = (c - cam.location).to_track_quat('-Z', 'Y').to_euler()
shots = []
for tag, show, use_n in (('high', hi, True), ('flat', lo, False), ('baked', lo, True)):
    hi.hide_render = show != hi; lo.hide_render = show != lo
    for l in list(bs.inputs['Normal'].links): nt.links.remove(l)
    if use_n: nt.links.new(nm.outputs['Normal'], bs.inputs['Normal'])
    f = f'{out}{name}_{tag}.png'; sc.render.filepath = f; bpy.ops.render.render(write_still=True); shots.append(f)
nt.links.new(nm.outputs['Normal'], bs.inputs['Normal'])
bpy.ops.object.select_all(action='DESELECT'); lo.hide_render = False; lo.select_set(True); bpy.context.view_layer.objects.active = lo
bpy.ops.export_scene.gltf(filepath=f'{out}{name}.glb', export_format='GLB', use_selection=True, export_image_format='AUTO', export_apply=True)
# ---- acceptance of the bake: the light mesh with its maps must look like the heavy one from the same camera
import numpy as np


def _px(f):
    im = bpy.data.images.load(f); p_ = np.empty(im.size[0] * im.size[1] * 4, np.float32); im.pixels.foreach_get(p_); bpy.data.images.remove(im); return p_.reshape(-1, 4)[:, :3]


A_, B_ = _px(shots[0]), _px(shots[2]); df = np.abs(A_ - B_).max(1); bad_share = float((df > 0.25).mean()); mean_d = float(df.mean())
print(f'BAKE GATE {"PASS" if bad_share < 0.03 and mean_d < 0.03 else "FAIL"} {name}: {bad_share:.1%} of the picture differs strongly from the heavy model (allowed 3%), mean difference {mean_d:.3f} (allowed 0.03)')
print(f'BAKE {name}: {n_hi} -> {n_lo} tris ({"quads" if quad else "decimated"}), maps {tex}px, file {os.path.getsize(out + name + ".glb") // 1024} KB, shots {"|".join(shots)}')

if not (bad_share < 0.03 and mean_d < 0.03):
    raise ValueError('Запекание не прошло сравнение; см. кадры high, flat, baked.')
