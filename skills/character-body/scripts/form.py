"""Рабочая поза и голова из пар точек. Тело, веки и глазные яблоки приводятся к общей системе."""
import json
import numpy as np
from job import cfg,stage,profile,refs
from landmarks import smooth,project_head,fit_head
from contours import fit_width,fit_depth

def warp(points, spec):
    anterior,lateral=project_head(points,spec['source'])
    # На веках высоту задаёт фас, ближе к уху и затылку — профиль.
    weight=smooth(*spec['side_blend'],lateral[:,0])
    return fit_head(points,spec['source'],spec['target'],spec['front'],spec['side'],weight)

def correct_body(points,triangles,settings):
    from PIL import Image
    def mask(view):
        view_spec=cfg['silhouette'][view]
        im=Image.open(refs/view_spec.get('mask',view_spec['file'])).convert('RGBA')
        im=im.resize(tuple(view_spec['frame']),Image.Resampling.LANCZOS)
        if 'mask' in view_spec:
            return np.asarray(im.convert('L'))>=128
        if im.getchannel('A').getextrema()[0]<128:
            return np.asarray(im)[:,:,3]>=128
        return np.asarray(im)[:,:,:3].min(2)<view_spec.get('white_threshold',224)
    for label,options in settings.items():
        view='side' if label=='depth' else 'front'
        calibration=cfg['silhouette'][view]
        axis,floor,ppm=(calibration[k] for k in ('axis','floor','ppm'))
        lo0,lo1,hi0,hi1=options['rows']
        def band(row):
            return smooth(lo0,lo1,row)*(1-smooth(hi0,hi1,row))
        if label=='width':
            back=cfg['silhouette']['back']
            if any(back[k]!=calibration[k] for k in ('axis','floor','ppm','frame')):
                raise ValueError('Для общей ширины совместите сетки разметки фаса и спины')
            points=fit_width(points,triangles,[mask('front'),mask('back')],axis,floor,ppm,options['limit_px'],band)
        elif label=='depth':
            points=fit_depth(points,triangles,mask('side'),axis,floor,ppm,options['limit_px'],lambda row,pts:band(row))
        else:
            raise ValueError(label)
    return points

spec=json.loads((profile.parent/cfg['points']).read_text(encoding='utf8'))
for name in ('Body','Eyes'):
    data=np.load(stage/(name+'.npz'))
    original=data['v']
    result=original.copy()
    if name=='Body' and 'body' in spec:
        result=warp(original,spec['body'])
    neck=spec['head']['neck_z']
    weight=smooth(*neck,original[:,2]) if name=='Body' else np.ones(len(original))
    active=weight>0
    head=warp(original[active],spec['head'])
    result[active]+=weight[active,None]*(head-result[active])
    if name=='Body' and spec.get('contours'):
        result=correct_body(result,data['t'],spec['contours'])
    np.save(stage/(name+'_coords.npy'),result)
