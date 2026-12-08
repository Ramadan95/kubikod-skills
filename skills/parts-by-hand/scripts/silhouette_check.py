"""Три ортографических рендера GLB, регистрация по высоте и центру, IoU, лист и JSON.
Обычный Python: python silhouette_check.py --parts input/parts --slot greave
  --model input/models/greave.glb --out review/greave (одной строкой).
Рендер — фоновый Blender/Cycles CPU; --blender задаёт путь. --label задаёт подпись листа.
"""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from view_profiles import VIEWS

DEFAULT_BLENDER = r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
TARGET = 640
MATCH, MISSING, EXTRA = (119,122,128), (211,54,59), (42,111,203)


def render(model, folder):
    import bpy
    from mathutils import Vector
    from ref_board import bounds, camera, import_model
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objs = import_model(model)
    lo, hi = bounds(objs)
    center, size = (hi+lo)/2, hi-lo
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 8
    scene.cycles.use_denoising = False
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "Standard"
    scene.world = bpy.data.worlds.new("Студия")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = (.8,.8,.8,1)
    bg.inputs[1].default_value = .85
    for i, offset in enumerate(((-2,-3,4), (2,2,3))):
        data = bpy.data.lights.new(f"Софтбокс {i}", "AREA")
        data.energy, data.shape, data.size = (100 if i == 0 else 65)*size.z**2, "DISK", 3*size.z
        obj = bpy.data.objects.new(data.name,data)
        scene.collection.objects.link(obj)
        obj.location = center+Vector(offset)*size.z
        obj.rotation_euler = (center-obj.location).to_track_quat("-Z","Y").to_euler()
    for view in VIEWS:
        zspan = size.z*1.08
        yres = 768
        xres = max(128, math.ceil(yres*(size.y if view=="side" else size.x)*1.12/zspan))
        span = zspan*max(1,xres/yres)
        scene.camera = camera(view, center, span, 4*max(size), scene.collection)
        scene.render.resolution_x, scene.render.resolution_y = xres, yres
        scene.render.resolution_percentage = 100
        scene.render.filepath = str(folder/f"{view}.png")
        bpy.ops.render.render(write_still=True)


def normalized(rgb, alpha, box):
    from PIL import Image
    w = max(1, round((box[2]-box[0])*TARGET/(box[3]-box[1])))
    part = rgb.convert("RGBA")
    part.putalpha(alpha)
    return part.crop(box).resize((w,TARGET), Image.Resampling.LANCZOS)


def register(a, b):
    from PIL import Image
    w = max(a.width,b.width)+16
    images, masks = [], []
    for im in (a,b):
        canvas = Image.new("RGB",(w,TARGET),"white")
        x = (w-im.width)//2
        canvas.paste(im,(x,0),im.getchannel("A"))
        mask = np.zeros((TARGET,w),bool)
        mask[:,x:x+im.width] = np.asarray(im.getchannel("A")) >= 128
        images.append(canvas)
        masks.append(mask)
    return images, masks


def row_spans(mask):
    return np.where(mask.any(axis=1),
                    mask.shape[1]-mask[:,::-1].argmax(axis=1)-mask.argmax(axis=1),0)


def compare(a, b):
    from PIL import Image
    overlay = np.full((*a.shape,3),255,np.uint8)
    overlay[a & b], overlay[a & ~b], overlay[b & ~a] = MATCH, MISSING, EXTRA
    delta = row_spans(b)-row_spans(a)
    k = int(np.argmax(abs(delta)))
    bands = np.array_split(delta, 20)
    j = int(np.argmax([abs(band).mean() for band in bands]))
    iou = int((a & b).sum())/int((a | b).sum())
    return Image.fromarray(overlay), dict(iou=iou, normalized_height_px=TARGET,
            worst_row_z_from_bottom=(TARGET-k-.5)/TARGET,
            worst_row_model_minus_ref_width_px=int(delta[k]),
            worst_band_z_from_bottom=[(19-j)*.05,(20-j)*.05],
            worst_band_mean_abs_width_error_px=float(abs(bands[j]).mean()))


def font(size, bold=False):
    from PIL import ImageFont
    for path in (("C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf"),
                 ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(path,size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def sheet(rows, title, output):
    from PIL import Image, ImageDraw
    width, header, row_h, gutter = 1080, 109, 270, 165
    result = Image.new("RGB",(width, header+3*row_h+30), "#f4f3ef")
    d = ImageDraw.Draw(result)
    d.text((24,12),title,font=font(30,True),fill="#222833")
    d.text((25,57),"Серый  ·  совпало",font=font(17),fill="#525866")
    d.text((252,57),"Красный  ·  только рисунок",font=font(17),fill=MISSING)
    d.text((555,57),"Синий  ·  только модель",font=font(17),fill=EXTRA)
    cw = (width-gutter-22)//3
    for col, label in enumerate(("РИСУНОК","РЕНДЕР","НАЛОЖЕНИЕ")):
        d.text((gutter+cw*(col+.5),91),label,anchor="mm",font=font(13,True),fill="#4b505b")
    for row,(view,ims,metrics) in enumerate(rows):
        top = header+row*row_h
        d.text((24,top+22),{"front":"Спереди","back":"Сзади","side":"Сбоку"}[view],
               font=font(22,True),fill="#232831")
        d.text((24,top+59),f"IoU  {metrics['iou']:.3f}",font=font(17),fill="#525866")
        for col,im in enumerate(ims):
            left = gutter+col*cw
            d.rectangle((left,top,left+cw-3,top+row_h-5),fill="white")
            thumb = im.copy()
            thumb.thumbnail((cw-16,row_h-15),Image.Resampling.LANCZOS)
            result.paste(thumb,(left+(cw-thumb.width)//2,top+(row_h-5-thumb.height)//2))
    result.save(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--parts", required=True, type=Path)
    parser.add_argument("--slot", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--label")
    parser.add_argument("--blender", default=os.environ.get("BLENDER",DEFAULT_BLENDER))
    args = parser.parse_args()
    from PIL import Image
    from view_profiles import read_view
    args.out.mkdir(parents=True,exist_ok=True)
    records, rows = {}, []
    with tempfile.TemporaryDirectory(dir=args.out.resolve()) as temp:
        run = [args.blender,"--background","-noaudio","--factory-startup","--python-exit-code","2",
               "-P",str(Path(__file__).resolve()),"--",str(args.model.resolve()),temp]
        subprocess.run(run, check=True)
        for view in VIEWS:
            reference = normalized(*read_view(args.parts,args.slot,view))
            with Image.open(Path(temp)/f"{view}.png") as im:
                alpha = im.getchannel("A")
                box = alpha.point(lambda a: 255 if a>=128 else 0).getbbox()
                if not box:
                    raise RuntimeError(f"Пустой рендер {view}")
                rendered = normalized(im,alpha,box)
            images,masks = register(reference,rendered)
            overlay,info = compare(*masks)
            records[view] = info
            overlay.save(args.out/f"{view}_overlay.png")
            rows.append((view,[*images,overlay],info))
    title = args.label or f"{args.slot}  /  {args.model.stem}"
    sheet(rows,title,args.out/"sheet.png")
    (args.out/"metrics.json").write_text(json.dumps(dict(model=args.model.name,slot=args.slot,
             views=records),indent=2),encoding="utf-8")


if __name__ == "__main__":
    if "--" in sys.argv and "bpy" in sys.modules:
        model, folder = sys.argv[sys.argv.index("--")+1:]
        render(Path(model), Path(folder))
    else:
        main()

