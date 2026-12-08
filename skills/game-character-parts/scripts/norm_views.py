# Bring a front and a back picture of one part to one canvas: upright, same height, centred.
import sys, numpy as np
from PIL import Image

def mask_of(im):
    a = np.asarray(im.convert('RGB')).astype(int)
    return (255 - a).max(axis=2) > 22          # anything that is not the white paper

def axis_angle(m):
    ys, xs = np.nonzero(m); p = np.stack([xs - xs.mean(), ys - ys.mean()], 1)
    w, v = np.linalg.eigh(p.T @ p); d = v[:, 1]
    if d[1] < 0: d = -d
    return float(np.degrees(np.arctan2(d[0], d[1])))   # tilt of the long axis from the vertical

def norm(path, out, size=1024, fill=0.80, upright=True):
    im = Image.open(path).convert('RGB'); m = mask_of(im); ang = axis_angle(m) if upright else 0.0
    if abs(ang) > 1.0:
        im = im.rotate(-ang, resample=Image.BICUBIC, expand=True, fillcolor=(255, 255, 255)); m = mask_of(im)
    ys, xs = np.nonzero(m); box = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1); crop = im.crop(box)
    k = size * fill / max(crop.height, crop.width)          # the LONGER side fills `fill` of the canvas (a wide ring overflowed when only the height counted)
    crop = crop.resize((max(1, round(crop.width * k)), max(1, round(crop.height * k))), Image.LANCZOS)
    cv = Image.new('RGB', (size, size), (255, 255, 255)); cv.paste(crop, ((size - crop.width) // 2, (size - crop.height) // 2)); cv.save(out)
    print(path.split('/')[-1], 'tilt %.1f' % ang, 'box', crop.size)


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('source')
    p.add_argument('output')
    p.add_argument('--keep-angle', action='store_true')
    args=p.parse_args()
    norm(args.source,args.output,upright=not args.keep_angle)
