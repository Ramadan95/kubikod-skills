import numpy as np

def smooth(a,b,x):
    t=np.clip((x-a)/(b-a),0,1)
    return t*t*(3-2*t)
def field(src,dst,q):
    # Интерполяция смещений регуляризованным сплайном тонкой пластины.
    src=np.asarray(src,float)/500; dst=np.asarray(dst,float)/500
    q=np.asarray(q,float)/500
    def kernel(a,b):
        r=((a[:,None]-b[None])**2).sum(2)
        return r*np.log(np.maximum(1e-14,r))
    P=np.c_[np.ones(len(src)),src]
    k=np.block([[kernel(src,src)+np.eye(len(src))*0.000002,P],[P.T,np.zeros((3,3))]])
    sol=np.linalg.solve(k,np.vstack([dst-src,np.zeros((3,2))]))
    return (q+kernel(q,src)@sol[:-3]+np.c_[np.ones(len(q)),q]@sol[-3:])*500

def project_head(points, spec):
    # Рабочие координаты в пикселях. В фасе +X вправо, в левом профиле +Y вправо.
    scale, center_x, center_y, top, height = spec
    x, y, z = points.T
    row = top + scale * (height-z)
    return np.column_stack((center_x + scale*x, row)), np.column_stack((center_y + scale*y, row))

def fit_head(points, source_camera, target_camera, front_pairs, side_pairs, side_weight):
    front, side = project_head(points, source_camera)
    def warp(guide, pairs):
        coords=np.asarray(pairs,dtype=float)
        if coords.ndim!=3 or coords.shape[1:]!=(2,2) or len(coords)<3:
            raise ValueError("Разметьте минимум три пары [[x,y],[x,y]] на каждой проекции")
        before, after = coords.transpose(1,0,2)
        return field(before, after, guide)
    f, s = warp(front, front_pairs), warp(side, side_pairs)
    scale, center_x, center_y, top, height = target_camera
    row = f[:,1]*(1-side_weight) + s[:,1]*side_weight
    return np.column_stack(((f[:,0]-center_x)/scale, (s[:,0]-center_y)/scale,
                            height-(row-top)/scale))
