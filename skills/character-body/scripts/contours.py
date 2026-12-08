"""Подгонка симметричных фронтальных сечений по нескольким изображениям одной позы."""
import cv2
import numpy as np
from landmarks import smooth

def half_spans(row):
    ends=np.flatnonzero(np.diff(np.r_[False,row,False].astype(int)))
    return [(lo,hi) for lo,hi in ends.reshape(-1,2) if hi-lo>2]

def fit_width(points, triangles, reference_masks, axis, floor, ppm, max_shift, row_weight):
    """Маски на одной сетке. Поправки крайнего и внутреннего края каждой части в пикселях."""
    height,width=reference_masks[0].shape
    mesh=np.zeros((height,width),np.uint8)
    x=axis+ppm*points[:,0]
    row=floor-ppm*points[:,2]
    projected=np.rint(np.column_stack((x,row))).astype(np.int32)
    for tri in triangles:
        cv2.fillConvexPoly(mesh,projected[tri],1)
    right=round(axis)
    targets=[half for mask in reference_masks for half in (mask[:,right:],mask[:,right::-1])]
    field=np.zeros((height,width-right),np.float32)
    for y in range(height):
        model=half_spans(mesh[y,right:])
        guides=[half_spans(m[y]) for m in targets]
        for lo,hi in model:
            corrections=[]
            for spans in guides:
                if not spans:
                    continue
                # Соответствие по перекрытию исключает прыжок с предплечья на талию.
                l,r=max(spans,key=lambda s:max(0,min(s[1],hi)-max(s[0],lo))/max(s[1]-s[0],hi-lo))
                overlap=max(0,min(r,hi)-max(l,lo))/max(r-l,hi-lo)
                if overlap>.36:
                    corrections.append([l-lo,r-hi])
            if not corrections:
                continue
            dl,dr=np.clip(np.median(corrections,axis=0),-max_shift,max_shift)
            field[y,lo:hi]=np.linspace(dl,dr,hi-lo)
            # У вершин контура коррекция должна быть определена с обеих сторон линии.
            field[y,max(0,lo-2):lo]=dl
            field[y,hi:hi+2]=dr
    field=cv2.GaussianBlur(field,(3,0),sigmaX=.55,sigmaY=2.2)
    px=np.clip(np.rint(abs(x-axis)).astype(int),0,field.shape[1]-1)
    py=np.clip(np.rint(row).astype(int),0,height-1)
    result=points.copy()
    result[:,0]+=np.sign(points[:,0])*field[py,px]*row_weight(row)/ppm
    return result

def fit_depth(points, triangles, reference_mask, axis, floor, ppm, max_shift, influence):
    """Профиль от +X. Перенести передний и задний края по отдельности, в метрах."""
    height,width=reference_mask.shape
    rows=np.arange(height)
    row=floor-ppm*points[:,2]
    col=axis+ppm*points[:,1]
    projection=np.rint(np.column_stack((col,row))).astype(np.int32)
    raster=np.zeros((height,width),np.uint8)
    for face in triangles:
        cv2.fillConvexPoly(raster,projection[face],255)
    def edges(mask):
        return np.stack((mask.argmax(1),width-1-mask[:,::-1].argmax(1)),axis=1)
    model=edges(raster>0)
    target=edges(reference_mask)
    valid=reference_mask.any(1)&raster.any(1)
    if not valid.any():
        raise ValueError('У модели и рисунка нет общих строк в профиль')
    # Вне границ рисунка продолжаем ближайшую поправку. Область применения задаёт автор.
    delta=np.clip(target-model,-max_shift,max_shift).astype(float)
    for side in range(2):
        delta[:,side]=np.interp(rows,rows[valid],delta[valid,side])
    delta=cv2.GaussianBlur(delta,(1,0),sigmaX=0,sigmaY=4)
    def at(curve):
        return np.interp(row,rows,curve)
    near,far=map(at,model.T)
    t=np.clip((col-near)/np.maximum(far-near,1),0,1)
    shift=(1-t)*at(delta[:,0])+t*at(delta[:,1])
    result=points.copy()
    result[:,1]+=shift/ppm*influence(row,points)
    return result
