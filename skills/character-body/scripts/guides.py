"""Рисует ортографические проекции исходной сетки для разметки точек TPS."""
import cv2
import numpy as np
from job import stage,cfg
from landmarks import project_head

def draw(mesh_path, camera, size, tag):
    data=np.load(mesh_path)
    vertices,triangles=data['v'],data['t']
    front,side=project_head(vertices,camera)
    normal=np.cross(vertices[triangles[:,1]]-vertices[triangles[:,0]],
                    vertices[triangles[:,2]]-vertices[triangles[:,0]])
    normal/=np.maximum(1e-10,np.linalg.norm(normal,axis=1)[:,None])
    for name,pix,depth,light in [('front',front,-vertices[:,1],[-.28,-.85,.45]),
                                 ('side',side,vertices[:,0],[.85,-.28,.45])]:
        image=np.full((size[1],size[0],3),248,np.uint8)
        shade=(145+75*np.clip(normal@light,-1,1)).astype(int)
        for i in np.argsort(depth[triangles].mean(1)):
            corners=pix[triangles[i]].round().astype(np.int32)
            cv2.fillConvexPoly(image,corners,(int(shade[i]),)*3,lineType=cv2.LINE_AA)
        cv2.imwrite(str(stage/f'{tag}_{name}.png'),image)

if __name__=='__main__':
    for name,spec in cfg['guides'].items():
        draw(stage/'Body.npz',spec['camera'],spec['size'],name)
