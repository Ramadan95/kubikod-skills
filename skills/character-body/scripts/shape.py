import bpy,sys,numpy as np
from pathlib import Path
from job import cfg, stage
bpy.context.preferences.filepaths.save_version=0
for name in ['Body','Eyes']:
    o=bpy.data.objects[name]
    a=np.load(stage/(name+'_coords.npy')).astype('f')
    if a.shape!=(len(o.data.vertices),3) or not np.isfinite(a).all():
        raise ValueError(f'Некорректные координаты сетки {name}')
    o.data.vertices.foreach_set('co',a.ravel());o.data.update()
    # Relax small nipple tips under the garment without changing the chest contour.
    if name=='Body' and cfg.get('smooth_chest'):
        zone=cfg['smooth_chest']
        ed=np.array([list(e.vertices) for e in o.data.edges]);v=a.copy()
        region=(np.abs(v[:,0])>zone['x'][0])&(np.abs(v[:,0])<zone['x'][1])&(v[:,1]<zone['front'])&(v[:,2]>zone['z'][0])&(v[:,2]<zone['z'][1])
        for t in range(zone['iterations']):
            sums=np.zeros_like(v);count=np.zeros(len(v));np.add.at(sums,ed[:,0],v[ed[:,1]]);np.add.at(sums,ed[:,1],v[ed[:,0]]);np.add.at(count,ed[:,0],1);np.add.at(count,ed[:,1],1)
            v[region,1]=v[region,1]*.58+.42*(sums[region,1]/count[region])
        o.data.vertices.foreach_set('co',v.ravel());o.data.update()
    sub=o.modifiers.new('Чистовой силуэт','SUBSURF');sub.levels=1;sub.render_levels=sub.levels
    
    bpy.context.view_layer.objects.active=o;bpy.ops.object.modifier_apply(modifier=sub.name)
    me=o.data;me.calc_loop_triangles();co=np.array([v.co[:] for v in me.vertices]);norm=np.array([v.normal[:] for v in me.vertices]);uv=np.array([l.uv[:] for l in me.uv_layers.active.data]);tri=np.array([t.vertices[:] for t in me.loop_triangles]);loops=np.array([t.loops[:] for t in me.loop_triangles]);faces=np.array([t.polygon_index for t in me.loop_triangles])
    np.savez(stage/(name+'_final.npz'),v=co,n=norm,uv=uv,tri=tri,loops=loops,faces=faces)
    print(name,co.min(0),co.max(0),len(tri))
bpy.ops.wm.save_as_mainfile(filepath=str(stage/'shape.blend'))
