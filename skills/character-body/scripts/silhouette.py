"""Общий ортографический масштаб для каждого рисунка. Ограничение строк фиксируют до подгонки."""
from pathlib import Path
import cv2
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from job import stage,refs,out,cfg,dump

ANGLES = {'front':0,'side':90,'back':180}
LABELS = {'front':'Спереди','side':'Сбоку','back':'Сзади'}
MATCH, MISSING, EXTRA = (112,119,124),(192,62,47),(43,112,171)

def font(size,bold=False):
    for name in (('C:/Windows/Fonts/segoeuib.ttf' if bold else 'C:/Windows/Fonts/segoeui.ttf'),
                 ('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf')):
        try:
            return ImageFont.truetype(name,size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)

def aligned(view, spec, camera, render):
    width,height=spec['frame']
    ref=Image.open(refs/spec['file']).convert('RGBA').resize((width,height),Image.Resampling.LANCZOS)
    ppm=spec['ppm']
    cx,cy,cz=camera['center']
    axis={'front':cx,'side':cy,'back':-cx}[view]
    scale=camera['ppm']/ppm
    rw,rh=camera['size']
    matrix=(scale,0,rw/2-camera['ppm']*axis-scale*spec['axis'],
            0,scale,rh/2+camera['ppm']*cz-scale*spec['floor'])
    rend=render.convert('RGBA').transform((width,height),Image.Transform.AFFINE,matrix,Image.Resampling.BICUBIC)
    if 'mask' in spec:
        ref_mask=np.asarray(Image.open(refs/spec['mask']).convert('L').resize((width,height),Image.Resampling.NEAREST))>=128
    elif ref.getchannel('A').getextrema()[0]<128:
        ref_mask=np.asarray(ref)[:,:,3]>=128
    else:
        ref_mask=np.asarray(ref)[:,:,:3].min(2)<spec.get('white_threshold',224)
    render_mask=np.asarray(rend)[:,:,3]>=128
    start,end=spec.get('rows',[0,height])
    valid=(np.arange(height)>=start)&(np.arange(height)<end)
    a=ref_mask & valid[:,None]
    b=render_mask & valid[:,None]
    if not a.any() or not b.any():
        raise ValueError(f'Пустая маска {view}')
    overlay=np.full((height,width,3),255,np.uint8)
    overlay[a&b]=MATCH
    overlay[a&~b]=MISSING
    overlay[b&~a]=EXTRA
    overlay[~valid]=(242,240,236)
    white=Image.new('RGBA',(width,height),'white')
    panels=[Image.alpha_composite(white,ref).convert('RGB'),Image.alpha_composite(white,rend).convert('RGB'),Image.fromarray(overlay)]
    record=dict(iou=float((a&b).sum()/(a|b).sum()),intersection=int((a&b).sum()),union=int((a|b).sum()),
                reference_only=int((a&~b).sum()),model_only=int((b&~a).sum()),rows=[start,end],ppm=ppm,
                axis=spec['axis'],floor=spec['floor'])
    return panels,record,a,b

def main():
    import json
    renders=stage/'renders'
    cameras=json.loads((renders/'cameras.json').read_text(encoding='utf8'))
    review=out/'review'
    review.mkdir(exist_ok=True)
    records={}
    width,row=1660,660
    canvas=Image.new('RGB',(width,170+3*row),'#f5f3f0')
    draw=ImageDraw.Draw(canvas)
    draw.text((34,15),'Силуэт тела в рабочей позе',font=font(43,True),fill='#272428')
    draw.text((36,82),'Серый — совпало     Красный — только рисунок     Синий — только модель',
              font=font(23),fill='#4b4949')
    for j,title in enumerate(('Рисунок','Рендер','Наложение')):
        draw.text((420+j*495,138),title,anchor='mm',font=font(23,True),fill='#322c30')
    for i,view in enumerate(ANGLES):
        spec=cfg['silhouette'][view]
        name='orbit_%03d'%ANGLES[view]
        with Image.open(renders/(name+'.png')) as im:
            panels,record,a,b=aligned(view,spec,cameras[name],im)
        records[view]=record
        y=168+i*row
        draw.text((29,y+55),LABELS[view],font=font(27,True),fill='#302a2d')
        draw.text((30,y+103),f"IoU {record['iou']:.3f}",font=font(25),fill='#784354')
        yy,xx=np.where(a|b)
        x0,x1=max(0,xx.min()-14),min(a.shape[1],xx.max()+15)
        y0,y1=max(record["rows"][0],yy.min()-16),min(record["rows"][1],yy.max()+15)
        for j,panel in enumerate(panels):
            box=panel.crop((x0,y0,x1,y1))
            box.thumbnail((475,row-22),Image.Resampling.LANCZOS)
            cx=420+j*495
            draw.rectangle((cx-237,y,cx+237,y+row-14),fill='white')
            canvas.paste(box,(int(cx-box.width/2),int(y+(row-14-box.height)/2)))
    canvas.save(review/'01_body.jpg',quality=95,subsampling=0)
    dump(review/'silhouette.json',records)
    print({v: round(r['iou'],4) for v,r in records.items()})

if __name__=='__main__':
    main()
