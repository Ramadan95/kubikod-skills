import cv2
import numpy as np
from landmarks import smooth, field

def read_rgb(path):
    rgb=cv2.imread(str(path))
    if rgb is None:
        raise FileNotFoundError(path)
    return cv2.cvtColor(rgb, cv2.COLOR_BGR2RGB)

def extend_background(rgb,threshold=232,erosion=13):
    # Цвет у границы острова берём у ближайшего внутреннего пикселя.
    mask=cv2.dilate((rgb.min(2)>threshold).astype('uint8'),np.ones((erosion,erosion),np.uint8))
    _,labels=cv2.distanceTransformWithLabels(mask,cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
    table=np.zeros((labels.max()+1,3),np.uint8)
    table[labels[mask==0]]=rgb[mask==0]
    return table[labels]

def register_portrait(close, pairs, head_size, portrait_size, resolution):
    width,height=head_size
    gw,gh=resolution
    grid=np.stack(np.meshgrid(np.linspace(0,width,140),np.linspace(0,height,140)),axis=-1)
    before,after=np.asarray(pairs).transpose(1,0,2)
    mapping=field(before,after,grid.reshape(-1,2)).reshape(140,140,2)
    mapping=cv2.resize(mapping,(gw,gh),interpolation=cv2.INTER_CUBIC)
    mapping*=np.array([close.shape[1],close.shape[0]])/portrait_size
    return cv2.remap(close,mapping.astype('f'),None,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)

def blend_views(front, side, back, lateral_weight, rear_weight):
    mixed=front*(1-lateral_weight[:,None])+side*lateral_weight[:,None]
    return mixed*(1-rear_weight[:,None])+back*rear_weight[:,None]

def sample(img,x,y,sx=760,sy=760):
    x=np.clip(x*img.shape[1]/sx,0,img.shape[1]-1.001);y=np.clip(y*img.shape[0]/sy,0,img.shape[0]-1.001)
    ix=x.astype(int);iy=y.astype(int);dx=(x-ix)[:,None];dy=(y-iy)[:,None]
    return ((1-dx)*img[iy,ix]+dx*img[iy,ix+1])*(1-dy)+((1-dx)*img[iy+1,ix]+dx*img[iy+1,ix+1])*dy
def bake_atlas(mesh_file, destination, colors, size=4096):
    d=np.load(mesh_file);uv=d['uv'];t=d['tri'];l=d['loops'];v=d['v'];n=d['n']
    loc=uv[l]*[size-1,-(size-1)]+[0,size-1]
    ids=np.full((size,size),-1,np.int32)
    for i,coords in enumerate(np.int32(np.round(loc*16))):cv2.fillConvexPoly(ids,coords,i,shift=4)
    tex=np.full((size,size,3),180,np.uint8);rough=np.full((size,size),132,np.uint8)
    for start in range(0,size,32):
        iy,ix=np.where(ids[start:start+32]>=0);iy+=start
        if not len(ix):continue
        row=ids[iy,ix];a,b,c=loc[row].transpose(1,0,2)
        def cross(p,q):return p[:,0]*q[:,1]-p[:,1]*q[:,0]
        area=cross(b-a,c-a);area[np.abs(area)<1e-8]=1
        p=np.stack([ix,iy],axis=1)-a
        g=np.clip(cross(p,c-a)/area,0,1);h=np.clip(cross(b-a,p)/area,0,1-g)
        wt=np.stack([1-g-h,g,h],axis=1)
        pos=np.einsum('ij,ijk->ik',wt,v[t[row]])
        nor=np.einsum('ij,ijk->ik',wt,n[t[row]])
        rgb,r=colors(pos,nor,np.stack([ix/(size-1),1-iy/(size-1)],axis=1))
        tex[iy,ix]=rgb;rough[iy,ix]=r
    mask=(ids<0).astype(np.uint8)
    dist,labels=cv2.distanceTransformWithLabels(mask,cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
    near=(dist<=12)&(mask!=0)
    for img in (tex,rough):
        img[near]=img[mask==0][labels[near]-1]
    cv2.imwrite(str(destination/'Body_color.png'),tex[:,:,::-1])
    cv2.imwrite(str(destination/'Body_roughness.png'),rough)
def bake_eyes(close, destination, rect, iris_centers, photo_centers, photo_size, radius, stretch, sclera, feather=.58):
    # Каждая половина текстуры получает собственный центр радужки на крупном портрете.
    left, top, width, height = rect
    W,H=1100,360
    v,u=np.mgrid[0:H,0:W];fx=left+width*u.ravel()/(W-1);fy=top+height*v.ravel()/(H-1)
    right=fx>np.mean([p[0] for p in iris_centers])
    cx,cy=np.asarray(iris_centers)[right.astype(int)].T
    px,py=np.asarray(photo_centers)[right.astype(int)].T
    dx,dy=fx-cx,fy-cy
    sr=sample(close,px+dx*stretch[0],py+dy*stretch[1],*photo_size)
    ring=np.hypot(dx/radius[0],dy/radius[1])
    base=np.asarray(sclera)-(smooth(20,50,abs(dx))*27)[:,None]*[.3,1,1]
    m=1-smooth(.94,1.055,ring)
    rgb=base*(1-m[:,None])+sr*m[:,None]
    # Continue the painted lid shadow onto the ocular surface at its upper and lower margins.
    eyePhoto=sr
    use=feather*(1-smooth(39,51,np.abs(dx)))
    rgb=rgb*(1-use[:,None])+eyePhoto*use[:,None]
    cv2.imwrite(str(destination/'Eyes_color.png'),np.uint8(rgb.reshape(H,W,3))[:,:,::-1])
