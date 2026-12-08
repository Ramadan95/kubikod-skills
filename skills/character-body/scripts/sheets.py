"""Пары портретов, восемь направлений и четыре вида кистей. Кадрирование задаёт профиль."""
from PIL import Image,ImageDraw,ImageOps
from job import stage,refs,out,cfg
from silhouette import font

review=out/'review'
review.mkdir(exist_ok=True)
renders=stage/'renders'
def read(path):
    with Image.open(path) as im:
        rgba=im.convert('RGBA')
        return Image.alpha_composite(Image.new('RGBA',im.size,'white'),rgba).convert('RGB')
def page(w,h,title,caption):
    im=Image.new('RGB',(w,h),'#f5f3f0')
    draw=ImageDraw.Draw(im)
    draw.text((32,17),title,font=font(40,True),fill='#292529')
    draw.text((34,77),caption,font=font(20),fill='#575256')
    return im,draw
def pair(key,title,caption,filename):
    spec=cfg['details'][key]
    w,h=spec['frame']
    im,d=page(3*32+2*w,h+208,title,caption)
    for i,(tag,label,path) in enumerate([('reference','Рисунок',refs/spec['reference']),
                                        ('render','Рендер',renders/(spec['render']+'.png'))]):
        px,py=spec[tag+'_anchor']
        ax,ay=spec['anchor']
        scale=1/spec[tag+'_zoom']
        tile=read(path).transform((w,h),Image.Transform.AFFINE,(scale,0,px-ax*scale,0,scale,py-ay*scale),
                                  Image.Resampling.BICUBIC,fillcolor='white')
        x=32+(w+32)*i
        d.text((x,130),label,font=font(24,True),fill='#3a3336')
        im.paste(tile,(x,174))
    im.save(review/filename,quality=95,subsampling=0)

pair('face','Лицо анфас','Регистрация по центрам радужек. Сверьте веки, брови, губы и подбородок.','02_face.jpg')
pair('profile','Профиль головы','Один масштаб головы. Сверьте лоб, кончик носа, губы, угол челюсти и ухо.','03_profile.jpg')

def grid(title,caption,items,cols,w,h,filename):
    rows=(len(items)+cols-1)//cols
    im,d=page(32+cols*(w+20),132+rows*(h+60),title,caption)
    for i,(source,label) in enumerate(items):
        x=24+(i%cols)*(w+20)
        y=128+(i//cols)*(h+60)
        tile=ImageOps.pad(read(renders/(source+'.png')),(w,h),Image.Resampling.LANCZOS,color='white')
        im.paste(tile,(x,y))
        d.text((x+4,y+h+5),label,font=font(21,True),fill='#383237')
    im.save(review/filename,quality=94,subsampling=0)

grid('Круговой обзор','Камера поворачивается на 45°. Свет и поза сохраняются.',
     [(f'orbit_{a:03d}',f'{a}°') for a in range(0,360,45)],4,390,550,'04_turntable.jpg')
grid('Кисти','Сверьте большой палец, промежутки между фалангами, ногти и линию запястья.',
     [(f'hand_{s}_{v}',sl+' · '+vl) for v,vl in [('palm','ладонь'),('back','тыл')]
      for s,sl in [('r','Правая'),('l','Левая')]],2,550,570,'05_hands.jpg')
