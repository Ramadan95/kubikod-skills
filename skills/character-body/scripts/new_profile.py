"""Создать стартовую калибровку общей формы. Все координаты изображений требуют разметки по своему герою."""
import argparse
import json
from pathlib import Path

def write(path,data):
    if path.exists():
        raise FileExistsError(path)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--refs',required=True,type=Path)
    parser.add_argument('--height',required=True,type=float)
    args=parser.parse_args()
    if args.height<=0:
        parser.error('Рост задаётся в метрах')
    args.folder.mkdir(exist_ok=True,parents=True)
    h=args.height
    px=700/h
    hh=760/(h*.17)
    cam=[hh,380,380,30,h]
    body=[px,380,380,30,h]
    eye_y=30+hh*h*.063
    iris_offset=hh*h*.019
    rw,rh=iris_offset*3.9,iris_offset*1.35
    rect=[380-rw/2,eye_y-rh/2,rw,rh]
    geometry={'head':dict(source=cam,target=cam,front=[],side=[],side_blend=[300,450],neck_z=[h*.844,h*.884])}
    palette=dict(front=dict(file='head_front.png',size=[760,760]),side=dict(file='head_side.png',size=[760,760]),
                 back=dict(file='head_back.png',size=[760,760],camera=[hh,380,30+h*hh]),close='head_face.png',
                 camera=cam,portrait_size=[760,760],portrait_pairs=[],detail_ellipse=[380,380,200,260],
                 side_blend=[250,420],rear_blend=[475,590],neck_z=geometry['head']['neck_z'],
                 iris=dict(centers=[[380-iris_offset,eye_y],[380+iris_offset,eye_y]],portrait_centers=[],
                           radius=[hh*h*.0034]*2,stretch=[1,1],sclera=[221,204,202]),
                 suit=dict(cuff_z=h*.07,collar_z=h*.85,rgb=[60,58,60],half_width=[
                     [h*.06,h*.145],[h*.58,h*.145],[h*.74,h*.086],[h*.83,h*.069]]))
    views={v:dict(file='body_'+v+'.png',axis=380,floor=730,ppm=px,frame=[760,760],rows=[0,760])
           for v in ('front','side','back')}
    closeup=dict(reference='head_face.png',render='face_detail',frame=[760,760],anchor=[380,380],
                 reference_anchor=[380,380],render_anchor=[380,380],reference_zoom=1,render_zoom=1)
    cfg=dict(height=h,macro={},targets={},eyes='high-poly',skin='young_caucasian_female2',
             references=str(args.refs.resolve()),stage='stage',output='result',
             guides={'head':dict(camera=cam,size=[760,760]),'body':dict(camera=body,size=[760,760])},
             points='points.json',paint_settings='paint.json',eye_projection=[hh,380,30+hh*h,*rect],
             cameras=dict(body=[[0,0,h*.5],[h*1.08,748,1056]],face_detail=[[0,0,h*.92],0,[h*.115,760,760]],
                          head_side=[[0,0,h*.93],90,[h*.16,760,760]],
                          hands={s:[sign*h*.236,0,h*.51] for s,sign in [('r',-1),('l',1)]},
                          hand_box=[h*.15,750,780]),silhouette=views,
             details={'face':closeup,'profile':dict(closeup,reference='head_side.png',render='head_side')})
    for filename in ['body.json','points.json','paint.json']:
        if (args.folder/filename).exists():
            parser.error(f'{filename} уже существует')
    write(args.folder/'body.json',cfg)
    write(args.folder/'points.json',geometry)
    write(args.folder/'paint.json',palette)

if __name__=='__main__':
    main()
