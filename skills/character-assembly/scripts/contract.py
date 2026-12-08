"""Опись и входной контроль одного набора изображений или статических слотов."""
import argparse
import json
import math
from pathlib import Path
import re
import struct
import sys
from statistics import median
from inspect_glb import file_digest, inventory, read_header

FRAME = {"unit": "m", "up": "+Y", "front": "+Z", "right": "-X", "pose": "A"}
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,62}")

def require(ok, message):
    if not ok:
        raise ValueError(message)

def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def triangles(data, primitive, raw, start, vertices):
    indices = range(len(vertices))
    if "indices" in primitive:
        idx = data["accessors"][primitive["indices"]]
        fmt = {5121:"B", 5123:"H", 5125:"I"}.get(idx.get("componentType"))
        require(fmt and idx["type"]=="SCALAR" and "sparse" not in idx, "неверный тип индексов")
        view = data["bufferViews"][idx["bufferView"]]
        offset, size = idx.get("byteOffset",0), struct.calcsize("<"+fmt)
        require(offset >= 0 and idx["count"] > 0 and offset+size*idx["count"] <= view["byteLength"], "повреждён буфер индексов")
        base = start + view.get("byteOffset",0) + offset
        indices = struct.unpack_from(f"<{idx['count']}{fmt}",raw,base)
    require(len(indices)>0 and len(indices)%3==0, "число индексов не кратно трём")
    require(max(indices)<len(vertices), "индекс вне массива вершин")
    for i in range(0,len(indices),3):
        a,b,c = (vertices[j] for j in indices[i:i+3])
        u = tuple(x-y for x,y in zip(b,a))
        v = tuple(x-y for x,y in zip(c,a))
        if any(u[k]*v[(k+1)%3] != v[k]*u[(k+1)%3] for k in range(3)):
            return
    raise ValueError("все грани примитива имеют нулевую площадь")

def geometry(path, slot):
    data = read_header(path)
    info = inventory(path)
    require(not data.get("skins") and not data.get("animations"), "ожидается статическая деталь")
    require(info["mesh_nodes_in_scene"] == len(data["nodes"]) == len(data["meshes"]) == 1, "нужен один узел с одной сеткой")
    node = data["nodes"][0]
    require(node.get("name") == slot, f"имя узла должно быть {slot}")
    require(not any(k in node for k in ("rotation","scale","translation","matrix")), "примените трансформации при экспорте")
    require(not info["resources"], "все буферы и текстуры должны быть внутри GLB")
    require(info["triangles_in_scene"] > 0, "нет треугольников")
    mats = [m.get("name") for m in data.get("materials", [])]
    require(all(isinstance(n,str) and n.strip() for n in mats) and len(mats)==len(set(mats)), "нужны уникальные имена материалов")
    raw = path.read_bytes()
    start = 20 + struct.unpack_from("<I",raw,12)[0]
    length, kind = struct.unpack_from("<I4s",raw,start)
    require(kind == b"BIN\0" and start+8+length == len(raw), "повреждён бинарный блок GLB")
    for view in data["bufferViews"]:
        require(view.get("buffer",0)==0 and 0 <= view.get("byteOffset",0) <= view.get("byteOffset",0)+view["byteLength"] <= length, "выход за пределы бинарного буфера")
    points = []
    for p in data["meshes"][0]["primitives"]:
        require(p.get("mode",4)==4 and p.get("material",-1) in range(len(mats)), "нужны треугольники с материалом")
        a = data["accessors"][p["attributes"]["POSITION"]]
        require(a.get("componentType")==5126 and a["type"]=="VEC3" and "sparse" not in a, "нужны обычные координаты FLOAT VEC3")
        v = data["bufferViews"][a["bufferView"]]
        offset, stride = a.get("byteOffset",0), v.get("byteStride",12)
        require(0 <= offset and stride >= 12 and a["count"]>0 and offset+(a["count"]-1)*stride+12 <= v["byteLength"], "повреждены координаты вершин")
        base = start+8+v.get("byteOffset",0)+offset
        vertices = [struct.unpack_from("<3f",raw,base+i*stride) for i in range(a["count"])]
        triangles(data,p,raw,start+8,vertices)
        points.extend(vertices)
    require(all(math.isfinite(x) for pt in points for x in pt), "есть бесконечные координаты")
    bounds = [[round(fn(x),6) for x in zip(*points)] for fn in (min,max)]
    if slot == "body":
        lo,hi = bounds
        h=hi[1]-lo[1]
        require(h>0 and abs(lo[1]) < 0.02*h, "у тела подошвы должны быть на Y=0")
        require(0.35*h < hi[0]-lo[0] < 1.4*h and hi[2]-lo[2] < 0.5*h, "проверьте оси тела и A-позу")
        feet=[p for p in points if p[1]<lo[1]+0.065*h]
        require(feet and min(p[0] for p in feet)<0<max(p[0] for p in feet), "опора должна быть между ступнями")
        require(max(p[2] for p in feet)+min(p[2] for p in feet)>0, "направьте носки к +Z, ноль в центре опоры")
        for side in (-1,1):
            reach = max(side*p[0] for p in points)
            hand = [p[1] for p in points if side*p[0]>reach*.88]
            shoulder = [p[1] for p in points if .065*h<side*p[0]<.16*h]
            require(shoulder and max(shoulder)-median(hand)>.08*h, "нужна A-поза с кистями ниже плеч")
    return {"triangles":info["triangles_in_scene"],"materials":mats,"bounds_m":bounds,"sha256":file_digest(path)}

def describe(folder, slot, source):
    require(NAME.fullmatch(slot), f"недопустимое имя слота {slot}")
    path=folder/(slot+".glb")
    try:
        return {"slot":slot,"source":source,"file":path.name,**geometry(path,slot)}
    except Exception as exc:
        raise ValueError(f"{path.name} — {exc}") from exc

def checked(path):
    manifest=load(path)
    require(manifest.get("version")==1, "неизвестная версия manifest")
    rows=manifest.get("items")
    require(isinstance(rows,list) and rows, "пустая опись")
    keys=set()
    if manifest.get("kind")=="references":
        from PIL import Image
        for row in rows:
            key=(row["slot"],row["view"])
            require(NAME.fullmatch(key[0]) and key not in keys and key[1].strip(), f"неверная пара слот/вид {key}")
            keys.add(key)
            image=(path.parent/row["file"]).resolve()
            require(image.is_relative_to(path.parent.resolve()) and image.suffix.lower() in (".png",".jpg",".jpeg"), "нужна локальная картинка PNG/JPEG")
            with Image.open(image) as im:
                require(im.format==("PNG" if image.suffix.lower()==".png" else "JPEG"), f"{image.name} — формат не совпадает с расширением")
                im.verify()
            with Image.open(image) as im:
                im.load()
            require(row["sha256"]==file_digest(image) and row["source"].strip() and row["status"] in ("original","reconstructed"), f"{image.name} — проверьте происхождение и хеш")
        return manifest
    require(manifest.get("kind")=="parts" and manifest.get("frame")==FRAME, "нужны parts, метры, +Y вверх, +Z лицо, −X справа, A-поза")
    for row in rows:
        slot=row["slot"]
        require(slot not in keys and isinstance(row["source"],str) and row["source"].strip(), f"{slot} — повтор слота или пустой источник")
        keys.add(slot)
        actual=describe(path.parent,slot,row["source"])
        for key,value in actual.items():
            require(row.get(key)==value, f"{slot} — поле {key} расходится с файлом")
    return manifest

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    part=sub.add_parser("pack")
    part.add_argument("folder",type=Path)
    part.add_argument("--source",required=True)
    check=sub.add_parser("check")
    check.add_argument("manifest",type=Path)
    args=parser.parse_args()
    if args.action=="pack":
        path=args.folder/"manifest.json"
        files=sorted(args.folder.glob("*.glb"))
        require(files and args.source.strip(),"нет деталей или имени источника")
        save(path,{"version":1,"kind":"parts","frame":FRAME,"items":[describe(args.folder,f.stem,args.source) for f in files]})
    else:
        path=args.manifest
    data=checked(path)
    print(f"Принято записей: {len(data['items'])} ({path})")

if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"Отказ в приёме: {exc}")

