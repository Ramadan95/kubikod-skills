"""Снять медианные пробы sRGB с согласованных участков рисунка и рендера."""
import argparse
import json
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

def measure(panel, xy, radius):
    x,y=map(int,xy)
    if x-radius<0 or y-radius<0 or x+radius>=panel.width or y+radius>=panel.height:
        raise ValueError(f'Квадрат пробы выходит за изображение {xy}')
    patch=panel.crop((x-radius,y-radius,x+radius+1,y+radius+1))
    return np.median(np.asarray(patch),axis=(0,1)).astype(int)
def lab(rgb):
    return cv2.cvtColor(np.array([[rgb]],np.float32)/255,cv2.COLOR_RGB2LAB)[0,0]
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('spec',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    base=args.spec.resolve().parent
    records=[]
    for group in json.loads(args.spec.read_text(encoding='utf8')):
        with Image.open(base/group['reference']) as src, Image.open(base/group['render']) as result:
            reference,result=src.convert('RGB'),result.convert('RGB')
            for name,xy,uv in group['points']:
                r=measure(reference,xy,group.get('radius',7))
                s=measure(result,uv,group.get('radius',7))
                records.append(dict(group=group['name'],site=name,reference=r.tolist(),render=s.tolist(),
                                    delta_e76=round(float(np.linalg.norm(lab(r)-lab(s))),2)))
    args.output.write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf8')
if __name__=='__main__':
    main()
