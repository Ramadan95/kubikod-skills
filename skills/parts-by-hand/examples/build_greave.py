"""Воспроизводит демонстрационный понож и чертёж. Обычный Python: python out/build_greave.py
Запуск из WORK. Требует Blender 5.2, Pillow и numpy. Путь Blender можно задать через BLENDER.
"""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

OUT = Path(__file__).resolve().parent
WORK = OUT.parent
PARTS = WORK/"input"/"parts"
sys.path.insert(0,str(OUT/"scripts"))


def draw_rims():
    from view_profiles import read_view
    traces = {}
    for view in ("front","side"):
        _, alpha, box = read_view(PARTS,"greave",view)
        mask = np.asarray(alpha.crop(box)) >= 128
        h,w = mask.shape
        # Нижние точки предмета для каждого столбца. Координаты в долях высоты.
        u = np.flatnonzero(mask.any(axis=0))
        bottom = mask[::-1,u].argmax(axis=0)
        traces[view] = [((u+.5-w/2)/h).tolist(),(bottom/h).tolist()]
    return traces


def fit_openings(obj, profile, traces, segments, wall):
    """Форма кромок выбранa для поножа: мысок над стопой и высокая передняя створка."""
    rows = profile["rows"]
    h = profile["height_m"]
    zz = [r["z"] for r in rows]
    fields = {k:[r[k] for r in rows] for k in ("cx","cy","width","depth")}
    rings = len(rows)
    for inside in (False,True):
        for i in range(segments):
            c,s = math.cos(math.tau*i/segments),math.sin(math.tau*i/segments)
            xc = math.copysign(abs(c)**(2/2.5),c)
            yc = math.copysign(abs(s)**(2/2.5),s)
            # Широкая щиколотка, передний и задний вырезы по нижнему контуру рисунка.
            ankle_x, ankle_y = h*.098*xc, h*(-.001+.076*yc)
            lip = h*max(np.interp(ankle_x/h,*traces["front"]),
                        np.interp(ankle_y/h,*traces["side"]))
            for j,row in enumerate(rows):
                t = row["z"]/h
                z = row["z"]
                px, py = xc, yc
                if t > .88:
                    # От полного кольца к U-образному щитку. Две губы среза
                    # идут по задней границе бокового вида; гребень — по передней.
                    end = .892 + .108*((1-s)/2)
                    z = h*(.88 + (t-.88)*(end-.88)/.12)
                    if z/h > .892:
                        q = min(1., (z/h-.892)/.108)
                        limit = math.acos(2*q-1)
                        spread = math.pi*(1-.32*min(1.,q/.6))
                        phi = spread*math.acos(max(-1.,min(1.,-s)))/limit if limit > 1e-6 else 0
                        px = math.copysign(abs(math.sin(phi))**.8,c)
                        depth = -math.copysign(abs(math.cos(phi))**.8,math.cos(phi))
                        far = -math.copysign(abs(math.cos(spread))**.8,math.cos(spread))
                        py = -1+2*(depth+1)/(far+1)
                a,b = [np.interp(z,zz,fields[k])/2 for k in ("width","depth")]
                cx,cy = [np.interp(z,zz,fields[k]) for k in ("cx","cy")]
                shrink = min(wall,.75*min(a,b)) if inside else 0
                x,y = cx+(a-shrink)*px,cy+(b-shrink)*py
                if t < .075:
                    f = t/.075
                    # Плавно перейти от фигурного среза к первому полному кольцу.
                    def at(k):
                        return np.interp(.075*h,zz,fields[k])
                    end_x = at("cx")+(at("width")/2-wall*inside)*xc
                    end_y = at("cy")+(at("depth")/2-wall*inside)*yc
                    x = (1-f)*(ankle_x-wall*inside*xc)+f*end_x
                    y = (1-f)*(ankle_y-wall*inside*yc)+f*end_y
                    z = (1-f)*lip+f*.075*h
                obj.data.vertices[(inside*rings+j)*segments+i].co = (x,y,z)
    inside = obj.data.attributes.new("paint_lining","BOOLEAN","FACE")
    count = (rings-1)*segments
    for face in range(count,2*count):
        inside.data[face].value = True
    obj.data.update()


def build(path):
    import bpy
    from ref_board import add_board, bounds, import_model, studio_world
    from project_paint import paint, select
    from view_profiles import build_shell
    data = json.loads(path.read_text(encoding="utf-8"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objs = import_model(WORK/"input/models_astra/greave.glb")
    lo, hi = bounds(objs)
    origin = ((hi.x+lo.x)/2,(hi.y+lo.y)/2,lo.z)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    # Высота взята у импортированной модели, измерения рисунка заданы в долях метра.
    profile = data["unit_profile"]
    h = hi.z-lo.z
    profile["height_m"] = h
    for row in profile["rows"]:
        for key in row:
            row[key] *= h
    (OUT/"greave_profiles.json").write_text(json.dumps(profile,indent=2),encoding="utf-8")
    wall, segments = .0028, 48
    obj = build_shell(profile,"greave",wall,2.5,segments,origin)
    fit_openings(obj,profile,data["traces"],segments,wall)
    # После фасонного среза привязать крайние точки к исходной высоте и основанию.
    zvals = [v.co.z for v in obj.data.vertices]
    zmin,zmax = min(zvals),max(zvals)
    for v in obj.data.vertices:
        v.co.z = h*(v.co.z-zmin)/(zmax-zmin)
    obj.data.update()
    paint([obj],PARTS,"greave",OUT/"greave_new.glb",keep_uv=True)
    studio_world()
    add_board(PARTS,"greave",objects=[obj],work=OUT)
    select([obj])
    bpy.context.scene.render.film_transparent = True
    bpy.context.scene.view_settings.view_transform = "Standard"
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT/"greave_new.blend"))


if __name__ == "__main__":
    if "--" in sys.argv and "bpy" in sys.modules:
        build(Path(sys.argv[-1]))
    else:
        from view_profiles import measure
        data = dict(traces=draw_rims(),unit_profile=measure(PARTS,"greave",1,97))
        blender = os.getenv("BLENDER",r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe")
        with tempfile.TemporaryDirectory(dir=OUT) as temp:
            path = Path(temp)/"build.json"
            path.write_text(json.dumps(data),encoding="utf-8")
            env = dict(os.environ, PARTS_PYTHON=sys.executable)
            subprocess.run([blender,"--background","-noaudio","--factory-startup","--python-exit-code","2",
                            "-P",str(Path(__file__).resolve()),"--",str(path)],check=True,env=env)

