import bpy
import math
from mathutils import Vector
from job import stage, cfg, dump

scene = bpy.context.scene
cam = scene.camera
folder = stage/'renders'
folder.mkdir(exist_ok=True)
settings = cfg['cameras']
prefs = bpy.context.preferences.addons['cycles'].preferences
try:
    prefs.compute_device_type = 'OPTIX'
    prefs.get_devices()
    for device in prefs.devices:
        device.use = device.type == 'OPTIX'
    if any(d.use for d in prefs.devices):
        scene.cycles.device = 'GPU'
except (RuntimeError, TypeError):
    scene.cycles.device = 'CPU'

scene.render.film_transparent = True
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'RGBA'
scene.render.resolution_percentage = 100
metadata = {}
def shoot(name, target, azimuth, box):
    scale,width,height = box
    ctr = Vector(target)
    angle = math.radians(azimuth)
    cam.location = ctr + Vector((4*math.sin(angle),-4*math.cos(angle),0))
    cam.rotation_euler = (ctr-cam.location).to_track_quat('-Z','Y').to_euler()
    cam.data.ortho_scale = scale
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.cycles.samples = settings.get('samples',32)
    scene.render.filepath = str(folder/(name+'.png'))
    bpy.ops.render.render(write_still=True)
    metadata[name] = dict(center=list(target), angle=azimuth, ppm=max(width,height)/scale, size=[width,height])

for a in range(0,360,45):
    shoot(f'orbit_{a:03d}', settings['body'][0], a, settings['body'][1])
for name in ('face_detail','head_side'):
    center, ang, box = settings[name]
    shoot(name, center, ang, box)
for side,center in settings['hands'].items():
    for view,azimuth in settings.get('hand_angles',{'palm':0,'back':180}).items():
        shoot(f'hand_{side}_{view}',center,azimuth,settings['hand_box'])
dump(folder/'cameras.json', metadata)
