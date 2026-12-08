import bpy,math,sys,numpy as np
from pathlib import Path
from mathutils import Vector, Quaternion
from job import stage, cfg, out
bpy.context.preferences.filepaths.save_version=0
def texmat(name,albedo,rough=None,value=.5):
    m=bpy.data.materials.new(name);m.use_nodes=True
    nd=m.node_tree.nodes;bs=nd.get('Principled BSDF');links=m.node_tree.links
    def load(file,role,key,y):
        im=bpy.data.images.load(str(stage/file),check_existing=True)
        im.colorspace_settings.name=role;im.pack()
        t=nd.new('ShaderNodeTexImage');t.image=im;t.location=(-360,y)
        links.new(t.outputs['Color'],bs.inputs[key])
    load(albedo,'sRGB','Base Color',180);bs.inputs['Roughness'].default_value=value
    if rough:load(rough,'Non-Color','Roughness',-130)
    bs.inputs['Specular IOR Level'].default_value=.27
    return m
body=bpy.data.objects['Body'];eyes=bpy.data.objects['Eyes']
bm=texmat('Кожа и ткань','Body_color.png','Body_roughness.png');body.data.materials.append(bm)
em=texmat('Радужка и склера','Eyes_color.png',value=.27);eyes.data.materials.append(em)
ppm, cx, floor, left, top, width, height = cfg['eye_projection']
for lp in eyes.data.loops:
    x,y,z=eyes.data.vertices[lp.vertex_index].co
    eyes.data.uv_layers.active.data[lp.index].uv=((cx+ppm*x-left)/width,1-(floor-ppm*z-top)/height)
body.name='Body';eyes.name='Eyes'
# Привязанная UV-карта следует за последней локальной поправкой объёма.
offsets = cfg.get('surface_offsets', [])
if offsets:
    points = np.empty((len(body.data.vertices),3),dtype=np.float32)
    body.data.vertices.foreach_get('co',points.ravel())
    initial = points.copy()
    for mark in offsets:
        radius = np.asarray(mark['radii'])
        if np.any(radius <= 0):
            raise ValueError('Радиусы области должны быть положительными')
        relative = (initial-np.asarray(mark['center']))/radius
        weight = np.exp(-np.sum(relative**2,axis=1))
        points += weight[:,None]*np.asarray(mark['delta'])
    body.data.vertices.foreach_set('co',points.ravel())
    body.data.update()
zvals=[v.co.z for v in body.data.vertices];low=min(zvals);high=max(zvals);scale=cfg['height']/(high-low)
for o in [body,eyes]:
    for v in o.data.vertices:
        x,y,z=v.co
        blend=min(1,max(0,(z/cfg['height']-.807)/.08));blend=blend*blend*(3-2*blend)
        v.co=(x*scale,(y+cfg.get('head_shift_y',0)*blend)*scale,(z-low)*scale)
    o.data.update()
    for poly in o.data.polygons:poly.use_smooth=True
scene=bpy.context.scene
scene.unit_settings.system='METRIC';scene.unit_settings.scale_length=1
def orient(ob,to):
    ob.rotation_euler=(Vector(to)-ob.location).to_track_quat('-Z','Y').to_euler()
studio=bpy.data.collections.new('Студия просмотра');scene.collection.children.link(studio)
def newobj(name,data):
    o=bpy.data.objects.new(name,data);studio.objects.link(o);return o
cam=newobj('Камера',bpy.data.cameras.new('Ортографическая камера'));cam.data.type='ORTHO';scene.camera=cam
cam.location=(0,-4,.90);orient(cam,(0,-.02,.90));cam.data.ortho_scale=1.95
def area(name,loc,to,energy,size,color):
    d=bpy.data.lights.new(name,'AREA');d.energy=energy*.77;d.shape='DISK';d.size=size;d.color=color
    o=newobj(name,d);o.location=loc;orient(o,to)
area('Основной софтбокс',(-2.1,-3.1,3.8),(0,0,1.10),220,1.85,(1,.94,.91))
area('Заполняющий софтбокс',(2.4,-1.7,2.15),(0,0,1.15),87,2.2,(.91,.94,1))
area('Контровой софтбокс',(1.35,1.6,3.0),(0,0,1.0),220,1.8,(1,.93,.90))
area('Свет на спину',(-1.9,1.9,1.6),(0,0,1.0),115,2.2,(.93,.96,1))
# Поддерживаем освещённость и кадр мастер-сцены при изменении физического роста.
factor=cfg['height']/1.76
for studio_object in studio.objects:
    studio_object.location*=factor
    if studio_object.type=='LIGHT':
        studio_object.data.size*=factor
        studio_object.data.energy*=factor**2
cam.data.ortho_scale*=factor
world=bpy.data.worlds.new('Нейтральная студия');world.use_nodes=True;scene.world=world
nt=world.node_tree;bg=nt.nodes.get('Background');bg.inputs[0].default_value=(.7,.74,.8,1);bg.inputs[1].default_value=.31
other=nt.nodes.new('ShaderNodeBackground');other.inputs[0].default_value=(1.35,1.39,1.42,1);mx=nt.nodes.new('ShaderNodeMixShader')
ray=nt.nodes.new('ShaderNodeLightPath');nt.links.new(ray.outputs['Is Camera Ray'],mx.inputs[0]);nt.links.new(bg.outputs[0],mx.inputs[1]);nt.links.new(other.outputs[0],mx.inputs[2]);nt.links.new(mx.outputs[0],nt.nodes.get('World Output').inputs[0])
scene.render.engine='CYCLES';scene.cycles.samples=24;scene.cycles.use_denoising=True
scene.view_settings.view_transform='Khronos PBR Neutral'
scene.render.resolution_x=800;scene.render.resolution_y=1000;scene.render.resolution_percentage=100
for ar in bpy.context.screen.areas:
    if ar.type=='VIEW_3D':
        sp=ar.spaces.active;sp.region_3d.view_rotation=Quaternion((1,0,0),math.pi/2);sp.region_3d.view_perspective='ORTHO';sp.region_3d.view_location=(0,0,.90);sp.region_3d.view_distance=2.7
        sp.shading.color_type='TEXTURE';sp.overlay.show_overlays=False
bpy.ops.object.select_all(action='DESELECT')
for o in [body,eyes]:o.select_set(True)
bpy.context.view_layer.objects.active=body
# Удаляем неиспользуемые данные MPFB перед упаковкой статической сцены.
bpy.data.orphans_purge(do_recursive=True)
bpy.ops.wm.save_as_mainfile(filepath=str(out/'body.blend'))
bpy.ops.export_scene.gltf(filepath=str(out/'body.glb'),export_format='GLB',use_selection=True,export_animations=False,export_skins=False,export_morph=False,export_yup=True)
