"""Профили рисунка (обычный Python с Pillow/numpy) и полая оболочка (Blender).
python view_profiles.py --parts input/parts --slot greave --height .57 --out rows.json
В Blender: obj = build_shell(profile, name="greave", wall=.003, exponent=2.4).
Координаты рядов в метрах относительно середины рамки XY и нижней точки Z.
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np

VIEWS = ("front", "back", "side")


def read_view(parts, slot, view):
    from PIL import Image, ImageOps, ImageDraw, ImageFilter
    parts = Path(parts)
    index = parts / "index.json"
    files = json.loads(index.read_text(encoding="utf-8-sig")) if index.exists() else []
    name = next((e["file"] for e in files if (e["slot"], e["view"]) == (slot, view)),
                f"{slot}_{view}.png")
    with Image.open(parts / name) as src:
        rgba = src.convert("RGBA")
    rgb = rgba.convert("RGB")
    alpha = rgba.getchannel("A")
    if alpha.getextrema()[0] == 255:
        # От края убираем почти белую бумагу. В просветах ищем плоское
        # белое ядро 5×5; тонкие светлые штрихи на металле сохраняются.
        neutral = np.asarray(rgb).min(axis=2)
        is_paper = neutral >= 244
        paper = ImageOps.expand(Image.fromarray(is_paper.astype("uint8") * 255), 1, 255)
        ImageDraw.floodfill(paper, (0, 0), 128)
        core = Image.fromarray((neutral >= 253).astype("uint8") * 255).filter(ImageFilter.BoxBlur(2))
        seeds = (np.asarray(core) == 255) & (np.asarray(paper)[1:-1,1:-1] == 255)
        for y, x in zip(*np.nonzero(seeds)):
            seed = (int(x)+1, int(y)+1)
            if paper.getpixel(seed) == 255:
                ImageDraw.floodfill(paper, seed, 128)
        alpha = Image.fromarray((np.asarray(paper)[1:-1, 1:-1] != 128).astype("uint8") * 255)
    box = alpha.point(lambda value: 255 if value >= 128 else 0).getbbox()
    if box is None:
        raise ValueError(f"Пустая маска {name}")
    return rgb, alpha, box


def prepare_views(parts, slot, output, paint=False):
    """Файлы для Blender без Pillow. Рамки полуоткрытые, начало слева сверху."""
    from PIL import Image
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    metadata = {}
    for view in VIEWS:
        rgb, alpha, box = read_view(parts, slot, view)
        metadata[view] = {"box": box, "size": rgb.size}
        if paint:
            # Протяжка только цвета предмета. Нужна при выходе проекции за маску.
            # Пирамида усредняет только покрытые пиксели, затем заполняет пустые.
            mask = alpha.point(lambda a: 255 if a >= 128 else 0)
            layer = rgb.copy()
            layer.putalpha(mask)
            levels = [layer]
            while max(layer.size) > 1:
                layer = layer.resize(tuple((n + 1) // 2 for n in layer.size), Image.Resampling.BOX)
                levels.append(layer)
            filled = levels.pop().convert("RGB")
            for level in reversed(levels):
                filled = filled.resize(level.size, Image.Resampling.BILINEAR)
                filled.paste(level.convert("RGB"), mask=level.getchannel("A"))
            filled.save(output / f"{view}_color.png")
            mask.save(output / f"{view}_mask.png")
        else:
            rgb.putalpha(alpha)
            rgb.save(output / f"{view}.png")
    (output / "views.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")


def measure(parts, slot, height, count):
    if height <= 0 or count < 3:
        raise ValueError("Нужны положительная высота и минимум три сечения")
    profiles = []
    for view in ("front", "side"):
        _, alpha, box = read_view(parts, slot, view)
        mask = np.asarray(alpha.crop(box)) >= 128
        h, w = mask.shape
        valid = np.flatnonzero(mask.any(axis=1))
        left = mask[valid].argmax(axis=1)
        right = w - np.flip(mask[valid], axis=1).argmax(axis=1)
        sample = np.linspace(h - 1, 0, count)
        profiles.append([(np.interp(sample, valid, edge) - w / 2) * height / h
                         for edge in (left, right)])
    (left, right), (near, far) = profiles
    rows = [dict(z=float(z), width=float(r-l), depth=float(f-n),
                 cx=float((l+r)/2), cy=float((n+f)/2))
            for z, l, r, n, f in zip(np.linspace(0, height, count), left, right, near, far)]
    return dict(slot=slot, height_m=height, units="m", rows=rows)


def build_shell(profile, name=None, wall=.003, exponent=2.4, segments=64, origin=(0, 0, 0)):
    """Внешние/внутренние кольца с ободком. wall — отступ по полуосям сечения."""
    import bpy
    if isinstance(profile, (str, Path)):
        profile = json.loads(Path(profile).read_text(encoding="utf-8"))
    rows = profile["rows"]
    if segments < 8 or segments % 4 or wall <= 0 or exponent < 1:
        raise ValueError("Нужно минимум 8 сегментов, кратно 4, wall > 0, exponent >= 1")
    if len(rows) < 2 or any(b["z"] <= a["z"] for a, b in zip(rows, rows[1:])):
        raise ValueError("Нужны ряды от нижнего к верхнему с возрастающим z")
    vertices, faces, uvs = [], [], []
    for inside in (False, True):
        for row in rows:
            a, b = row["width"] / 2, row["depth"] / 2
            if min(a, b) <= 0:
                raise ValueError("Пустое сечение")
            shrink = min(wall, .75 * min(a, b)) if inside else 0
            for i in range(segments):
                angle = math.tau * i / segments
                c, s = math.cos(angle), math.sin(angle)
                vertices.append((row["cx"] + (a-shrink)*math.copysign(abs(c)**(2/exponent), c),
                                 row["cy"] + (b-shrink)*math.copysign(abs(s)**(2/exponent), s),
                                 row["z"]))
    rings = len(rows)
    stride = rings * segments

    def strip(first, second, reverse, yrange, xspan):
        for i in range(segments):
            j = (i+1) % segments
            face = [first+i, first+j, second+j, second+i]
            u, v = [xspan[0]+(xspan[1]-xspan[0])*k/segments for k in (i, i+1)]
            y, z = yrange
            coords = [(u,y), (v,y), (v,z), (u,z)]
            faces.append(face[::-1] if reverse else face)
            uvs.append(coords[::-1] if reverse else coords)

    for inside, span in ((False, (.005, .785)), (True, (.80, .995))):
        for k in range(rings-1):
            start = inside*stride + k*segments
            yr = [.035 + .93*(rows[j]["z"]-rows[0]["z"])/(rows[-1]["z"]-rows[0]["z"])
                  for j in (k,k+1)]
            strip(start, start+segments, inside, yr, span)
    strip(0, stride, True, (.004, .022), (.005,.995))
    strip(stride-segments, 2*stride-segments, False, (.978,.996), (.005,.995))
    name = name or profile["slot"]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    uv = mesh.uv_layers.new(name="ProfileAtlas")
    for polygon, coords in zip(mesh.polygons, uvs):
        polygon.use_smooth = polygon.index < 2*(rings-1)*segments
        for loop, co in zip(polygon.loop_indices, coords):
            uv.data[loop].uv = co
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.location = origin
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parts", required=True, type=Path)
    parser.add_argument("--slot", required=True)
    parser.add_argument("--height", type=float)
    parser.add_argument("--rows", type=int, default=97)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--prepare", choices=["board", "paint"])
    args = parser.parse_args()
    if args.prepare:
        prepare_views(args.parts, args.slot, args.out, args.prepare == "paint")
    elif args.height:
        result = measure(args.parts, args.slot, args.height, args.rows)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    else:
        parser.error("Укажите --height в метрах")


if __name__ == "__main__":
    main()

