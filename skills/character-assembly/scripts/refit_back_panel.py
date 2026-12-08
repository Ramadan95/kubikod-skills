"""Восстановить наружную поверхность плоского заднего полотнища с исходной картой цвета."""
from pathlib import Path
import math
import sys
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
sys.path.insert(0,str(Path(__file__).resolve().parent))
import fitlib as F

src, dst = map(Path,sys.argv[sys.argv.index("--")+1:])
dst.parent.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
hi=F.load_glb(str(src.resolve()),"source")
mesh=hi.data
mesh.calc_loop_triangles()
coords=F.V(hi)
tri=np.array([list(t.vertices) for t in mesh.loop_triangles])
tree=BVHTree.FromPolygons(coords.tolist(),tri.tolist(),all_triangles=True)
low,high=coords.min(0),coords.max(0)
margin=(high[2]-low[2])*0.004
x0,z0=low[0]-margin,low[2]-margin
width,height=high[0]-low[0]+2*margin,high[2]-low[2]+2*margin
def hit(u,v):
    return tree.ray_cast((x0+width*u,high[1]+0.1,z0+height*v),(0,-1,0))
# Поверхность имеет одну глубину на узел. Любая диагональ остаётся внутри своей ячейки.
nz=82
nx=round(nz*width/height)
vertices=[]
indices={}
for j in range(nz+1):
    for i in range(nx+1):
        p,_,_,_=hit(i/nx,j/nz)
        if p is not None:
            indices[i,j]=len(vertices)
            vertices.append(tuple(p))
faces=[]
for j in range(nz):
    for i in range(nx):
        corners=[indices[k] for k in ((i,j),(i,j+1),(i+1,j+1),(i+1,j)) if k in indices]
        if len(corners)>=3:
            faces.append(corners)
out=bpy.data.meshes.new(dst.stem)
out.from_pydata(vertices,[],faces)
out.update()
panel=bpy.data.objects.new(dst.stem,out)
bpy.context.collection.objects.link(panel)
uv=out.uv_layers.new(name="Panel")
for lp in out.loops:
    p=out.vertices[lp.vertex_index].co
    uv.data[lp.index].uv=((p.x-x0)/width,(p.z-z0)/height)
# Перенести цвет с переднего пересечения луча, вычисляя UV внутри исходного треугольника.
if len(mesh.materials)!=1 or not mesh.uv_layers.active:
    raise ValueError("Для проекции нужен один материал с UV и изображением базового цвета")
mat=mesh.materials[0]
bs=next(n for n in mat.node_tree.nodes if n.type=="BSDF_PRINCIPLED")
color_node=bs.inputs["Base Color"].links[0].from_node
texture=color_node.image
pixels=np.empty(texture.size[0]*texture.size[1]*4,dtype=np.float32)
texture.pixels.foreach_get(pixels)
pixels=pixels.reshape(texture.size[1],texture.size[0],4)
uvs=np.array([[list(mesh.uv_layers.active.data[l].uv) for l in t.loops] for t in mesh.loop_triangles])
W,H=round(768*width/height),768
atlas=np.zeros((H,W,4),dtype=np.float32)
atlas[:,:,3]=1
points=[]; faces_hit=[]; target=[]
for j in range(H):
    for i in range(W):
        pos,_,fi,_=hit((i+0.5)/W,(j+0.5)/H)
        if pos is not None:
            points.append(tuple(pos)); faces_hit.append(fi); target.append(j*W+i)
p=coords[tri[faces_hit]]
a,b=p[:,1]-p[:,0],p[:,2]-p[:,0]
q=np.asarray(points)-p[:,0]
dot=lambda x,y: np.einsum("ij,ij->i",x,y)
aa,ab,bb=dot(a,a),dot(a,b),dot(b,b)
den=np.maximum(aa*bb-ab*ab,1e-20)
s=(bb*dot(q,a)-ab*dot(q,b))/den
t=(aa*dot(q,b)-ab*dot(q,a))/den
uv0=uvs[faces_hit]
st=uv0[:,0]+s[:,None]*(uv0[:,1]-uv0[:,0])+t[:,None]*(uv0[:,2]-uv0[:,0])
ix=(st[:,0]%1*texture.size[0]).astype(int)
iy=(st[:,1]%1*texture.size[1]).astype(int)
atlas.reshape(-1,4)[target]=pixels[iy,ix]
tex=bpy.data.images.new(dst.stem+"_color",W,H,alpha=False)
tex.pixels.foreach_set(atlas.ravel())
tex.pack()
material=bpy.data.materials.new(dst.stem+"_cloth")
material.use_nodes=True
nodes=material.node_tree.nodes
dest=next(n for n in nodes if n.type=="BSDF_PRINCIPLED")
dest.inputs["Roughness"].default_value=0.85
node=nodes.new("ShaderNodeTexImage");node.image=tex
material.node_tree.links.new(node.outputs["Color"],dest.inputs["Base Color"])
out.materials.append(material)
for poly in out.polygons:
    poly.use_smooth=True
bpy.ops.object.select_all(action="DESELECT")
panel.select_set(True)
bpy.context.view_layer.objects.active=panel
bpy.ops.export_scene.gltf(filepath=str(dst.resolve()),use_selection=True,export_format="GLB")

