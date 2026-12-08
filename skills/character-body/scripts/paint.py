"""Перенос головы и портрета в UV по калибровке героя. Базовый комбинезон без рукавов."""
import json
import numpy as np
from job import cfg,stage,refs,profile
from landmarks import smooth,project_head
from portrait import read_rgb,extend_background,register_portrait,sample,blend_views,bake_atlas,bake_eyes

spec=json.loads((profile.parent/cfg['paint_settings']).read_text(encoding='utf8'))
maps={view:extend_background(read_rgb(refs/spec[view]['file'])) for view in ('front','side','back')}
close=read_rgb(refs/spec['close'])
front_size=spec['front']['size']
detail=register_portrait(close,spec['portrait_pairs'],front_size,spec['portrait_size'],
                         (maps['front'].shape[1],maps['front'].shape[0]))
skin=read_rgb(json.loads((stage/'assets.json').read_text(encoding='utf8'))['skin'])
iris=spec['iris']
def colors(position,normal,uv):
    x,y,z=position.T
    albedo=sample(skin,uv[:,0],1-uv[:,1],1,1)+np.asarray(spec.get('skin_delta',[0,0,0]))
    rough=np.full(len(z),.52)
    mask=z>spec['neck_z'][0]
    if mask.any():
        front,side=project_head(position[mask],spec['camera'])
        fx,fy=front.T
        sx,sy=side.T
        c1=sample(maps['front'],fx,fy,*front_size)
        # Эллипс защищает уши и череп от растяжения обрезанного портрета.
        cx,cy,rx,ry=spec['detail_ellipse']
        amount=1-smooth(.78,1,np.hypot((fx-cx)/rx,(fy-cy)/ry))
        c1+=(sample(detail,fx,fy,*front_size)-c1)*amount[:,None]
        c2=sample(maps['side'],sx,sy,*spec['side']['size'])
        scale,axis,floor=spec['back']['camera']
        c3=sample(maps['back'],axis-scale*x[mask],floor-scale*z[mask],*spec['back']['size'])
        color=blend_views(c1,c2,c3,smooth(*spec['side_blend'],sx),smooth(*spec['rear_blend'],sx))
        albedo[mask]+=(color-albedo[mask])*smooth(*spec['neck_z'],z[mask])[:,None]
    suit=spec['suit']
    levels,limits=np.asarray(suit['half_width']).T
    signed=np.minimum.reduce([np.interp(z,levels,limits)-abs(x),z-suit['cuff_z'],suit['collar_z']-z])
    fabric=smooth(-.0007,.0007,signed)
    albedo+=(np.asarray(suit['rgb'])-albedo)*fabric[:,None]
    rough+=(.75-rough)*fabric
    return np.uint8(np.clip(albedo,0,255)),np.uint8(255*rough)
bake_atlas(stage/'Body_final.npz',stage,colors,spec.get('atlas_size',4096))
bake_eyes(close,stage,cfg['eye_projection'][3:],iris['centers'],iris['portrait_centers'],
          spec['portrait_size'],iris['radius'],iris['stretch'],iris['sclera'])
