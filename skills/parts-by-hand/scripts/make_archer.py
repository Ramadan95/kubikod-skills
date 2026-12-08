"""Пример героини-лучницы. Запуск в фоновом Blender: -P make_archer.py -- ПАПКА_ДЕТАЛЕЙ.

Формы заданы в метрах относительно середины между подошвами. Скрипту не
нужны готовые меши, текстуры, дополнения или подключение к интернету.
Флаг --preview сохраняет фронтальный и профильный виды рядом с деталями.
"""
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Vector


TAU = math.tau
sin, cos, pi = math.sin, math.cos, math.pi
SLOTS = ('body', 'head', 'hair', 'hood', 'cloak', 'skirt', 'bracer',
         'bracer_L', 'greave', 'greave_L', 'pauldron', 'pauldron_L', 'quiver', 'bow')
args = sys.argv[sys.argv.index('--') + 1:]
parts_dir = Path(args[0]).resolve()
parts_dir.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'


def mat(name, hex_color, metal=0, rough=.45):
    rgb = tuple(int(hex_color[i:i + 2], 16) / 255 for i in (0, 2, 4))
    rgba = tuple(v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb) + (1,)
    m = bpy.data.materials.new(name)
    m.diffuse_color = rgba
    m.use_nodes = True
    shader = m.node_tree.nodes.get('Principled BSDF')
    for key, value in [('Base Color', rgba), ('Metallic', metal), ('Roughness', rough)]:
        shader.inputs[key].default_value = value
    return m


skin = mat('Porcelain rose', 'DB9C83')
blush = mat('Warm contour', 'AD655E')
lips = mat('Mulberry lip', 'A54755')
ink = mat('Kohl', '2A1D29')
ivory = mat('Sclera', 'F3DDD0')
iris = mat('Jade iris', '47877A')
pale = mat('Moon silver hair', 'E3D8C6', .16)
strand = mat('Pale champagne highlight', 'FAEACD', .18)
gold = mat('Gilt edge', 'EBBC64', .72, .29)
bronze = mat('Antique gold', '9D6235', .62)
plate = mat('Midnight enamel', '24414B', .53, .32)
lightplate = mat('Blue steel', '4F6A70', .64, .31)
red = mat('Vermilion velvet', 'A9253B', rough=.68)
rose = mat('Scarlet piping', 'D4464D')
wine = mat('Burgundy shadow', '591A32')
cloth = mat('Ink blue doublet', '20303E')
leather = mat('Oxide leather', '59333A')
gem = mat('Garnet', 'A9133C', .32, .21)
wood = mat('Yew', '74402B')


class Mesh:
    def __init__(self):
        self.v, self.f, self.materials, self.indices = [], [], [], []

    def patch(self, points, faces, material):
        if material not in self.materials:
            self.materials.append(material)
        i = len(self.v)
        self.v.extend(points)
        self.f.extend(tuple(i + j for j in face) for face in faces)
        self.indices.extend([self.materials.index(material)] * len(faces))

    def grid(self, rows, material, wrap=True, caps=False):
        n = len(rows[0])
        faces = [(a*n + b, a*n + (b+1)%n, (a+1)*n + (b+1)%n, (a+1)*n + b)
                 for a in range(len(rows)-1) for b in range(n if wrap else n-1)]
        if caps:
            faces.extend([tuple(reversed(range(n))), tuple(range((len(rows)-1)*n, len(rows)*n))])
        self.patch([p for row in rows for p in row], faces, material)

    def create(self, name):
        data = bpy.data.meshes.new(name)
        data.from_pydata(self.v, [], self.f)
        for m in self.materials:
            data.materials.append(m)
        for face, index in zip(data.polygons, self.indices):
            face.material_index = index
            face.use_smooth = len(face.vertices) <= 4
        bm = bmesh.new()
        bm.from_mesh(data)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.to_mesh(data)
        bm.free()
        data.update()
        ob = bpy.data.objects.new(name, data)
        scene.collection.objects.link(ob)
        return ob


meshes = {name: Mesh() for name in SLOTS}


def rings(m, sections, material, n=32):
    """Горизонтальные сечения: x центра, y центра, z, полуоси x и y."""
    m.grid([[(x + rx*cos(TAU*i/n), y + ry*sin(TAU*i/n), z) for i in range(n)]
            for x, y, z, rx, ry in sections], material, caps=True)


def trunk(m, sections, material, n=40):
    rings(m, [(0, y, z, rx, ry) for z, rx, ry, y in sections], material, n)


def oval(m, center, size, material, n=24, levels=12):
    x, y, z = center
    rx, ry, rz = size
    rings(m, [(x, y, z+rz*sin(t), rx*cos(t), ry*cos(t))
              for t in [-1.565 + 3.13*j/levels for j in range(levels+1)]], material, n)


def interpolate(path, steps):
    p = [Vector(v) for v in path]
    points = []
    for j in range(len(p)-1):
        a, b, c, d = p[max(0,j-1)], p[j], p[j+1], p[min(len(p)-1,j+2)]
        for k in range(steps):
            t = k / steps
            points.append(.5*((2*b) + (-a+c)*t + (2*a-5*b+4*c-d)*t*t + (-a+3*b-3*c+d)*t**3))
    return points + [p[-1]]


def tube(m, path, radii, material, *, n=12, steps=3, flat=1):
    points = interpolate(path, steps)
    r = interpolate([(v,0) for v in radii], steps)
    rows = []
    for j,(p,rad) in enumerate(zip(points,r)):
        t = (points[min(len(points)-1,j+1)]-points[max(0,j-1)]).normalized()
        ref = Vector((0,1,0)) if abs(t.y) < .95 else Vector((1,0,0))
        u = t.cross(ref).normalized()
        v = t.cross(u).normalized()
        rows.append([p + max(.00015,rad.x)*(cos(TAU*i/n)*u + flat*sin(TAU*i/n)*v) for i in range(n)])
    m.grid(rows, material, caps=True)


def seam(m, path, radius, material=gold):
    tube(m, path, [radius]*len(path), material, n=8, steps=3)


def shield(m, poly, y, depth, material):
    """Гранёная накладка на фронтальной плоскости."""
    v = [(x,y,z) for x,z in poly]
    v.append((sum(x for x,z in poly)/len(poly), y-depth, sum(z for x,z in poly)/len(poly)))
    m.patch(v, [(i,(i+1)%len(poly),len(poly)) for i in range(len(poly))], material)


def jewel(m,x,y,z,w,h):
    for radius,height,offset,ma in [(w,h,0,gold),(w*.66,h*.72,-.002,gem)]:
        shield(m, [(x,z+height),(x+radius,z),(x,z-height),(x-radius,z)],y+offset,.003,ma)


body = meshes['body']
trunk(body,[(.825,.091,.065,0),(.87,.147,.093,.003),(.94,.174,.115,.008),
            (1,.171,.112,.006),(1.095,.128,.088,0),(1.16,.124,.088,0),
            (1.24,.146,.099,-.003),(1.32,.169,.116,-.008),(1.385,.181,.106,0),
            (1.435,.179,.088,.004),(1.462,.146,.074,.006),(1.49,.072,.062,.004)],cloth)
trunk(body,[(1.438,.085,.067,.007),(1.48,.065,.060,.005),(1.515,.050,.054,.001),
            (1.57,.049,.052,-.001)],skin)
# Грудная пластина и швы повторяют сечения дублета.
trunk(body,[(1.04,.15,.105,.004),(1.07,.145,.105,0),(1.155,.131,.098,-.001),
            (1.23,.148,.111,-.002),(1.31,.172,.12,-.008),(1.365,.179,.11,-.004)],plate)
for s in (-1,1):
    seam(body,[(s*.135,-.084,1.35),(s*.108,-.106,1.28),(s*.056,-.103,1.22),(0,-.106,1.193)],.005)
    seam(body,[(s*.15,-.068,1.315),(s*.116,-.096,1.25),(s*.066,-.097,1.16),(s*.034,-.108,1.08)],.0028,bronze)
    # Мягкие брюки и высокие сапоги; у сапога полноценная подошва с носком и каблуком.
    rings(body,[(s*x,y,z,rx,ry) for x,y,z,rx,ry in
                [(.087,.004,.954,.085,.096),(.093,.004,.872,.09,.106),
                 (.101,.001,.79,.084,.093),(.114,-.004,.666,.068,.071),
                 (.127,-.014,.547,.05,.058),(.13,-.014,.498,.054,.056),
                 (.134,.003,.441,.054,.053),(.14,.015,.356,.062,.064),
                 (.146,.022,.265,.051,.056),(.149,.01,.15,.036,.043),
                 (.15,.005,.087,.036,.039)]],cloth)
    rings(body,[(s*x,y,z,rx,ry) for x,y,z,rx,ry in
                [(.15,-.04,.001,.049,.105),(.15,-.042,.015,.050,.108),
                 (.15,-.045,.034,.051,.106),(.15,-.042,.051,.049,.100),
                 (.15,-.015,.077,.043,.071),(.15,.004,.112,.04,.05),
                 (.147,.013,.18,.042,.048),(.143,.018,.32,.058,.061),
                 (.137,.007,.425,.058,.06)]],leather)
    rings(body,[(s*.15,-.043,.001,.05,.106),(s*.15,-.043,.014,.051,.109)],bronze)
    # Плечо опускается в А-позе. Фаланги сделаны отдельно и входят в ладонь.
    path=[(s*.154,.006,1.425),(s*.204,.007,1.412),(s*.246,.008,1.365),
          (s*.298,.002,1.303),(s*.361,-.003,1.226),(s*.405,-.009,1.176),
          (s*.446,-.014,1.126),(s*.496,-.018,1.062),(s*.535,-.021,1.011)]
    tube(body,path,[.065,.073,.065,.054,.046,.048,.045,.038,.029],cloth,n=24)
    tube(body,[(s*.527,-.021,1.023),(s*.54,-.024,1.004),(s*.556,-.026,.981),
               (s*.57,-.026,.957),(s*.58,-.025,.941)],[.028,.03,.036,.033,.024],skin,n=20,flat=.62)
    for i, length in enumerate([.043,.052,.049,.038]):
        base=.551+i*.013
        z=.947+i*.007
        tube(body,[(s*base,-.029,z),(s*(base+.014),-.032,z-length*.46),
                   (s*(base+.019),-.041,z-length*.82),(s*(base+.014),-.049,z-length)],
             [.008,.008,.0065,.003],skin,n=10)
    tube(body,[(s*.545,-.036,.984),(s*.54,-.046,.964),(s*.541,-.055,.946),
               (s*.549,-.054,.94)],[.012,.011,.008,.004],skin)
    # Канты плеч и перчаток.
    for a,b,ra,rb in [(path[2],path[3],.066,.055),(path[4],path[5],.048,.05)]:
        tube(body,[a,b],[ra,rb],wine,n=24,steps=1)


head=meshes['head']
# Меньший подбородок, выступ надбровья, более широкий затылок, острый угол челюсти.
trunk(head,[(1.53,.047,.049,-.001),(1.545,.049,.051,-.002),
            (1.551,.050,.054,-.008),(1.56,.052,.059,-.014),
            (1.577,.063,.071,-.011),(1.604,.080,.082,-.006),
            (1.635,.091,.088,-.003),(1.662,.094,.088,.001),
            (1.69,.093,.092,0),(1.728,.091,.093,.002),(1.76,.08,.08,.005),
            (1.788,.047,.05,.006),(1.8,.008,.012,.008)],skin,64)
for s in (-1,1):
    oval(head,(s*.089,-.001,1.633),(.018,.014,.032),skin)
    oval(head,(s*.100,-.011,1.634),(.006,.008,.019),blush)
    oval(head,(s*.098,-.012,1.609),(.007,.006,.008),gold)
    # Миндалевидная поверхность глаза утоплена в лицо у обоих уголков.
    eye = [(s*.017,-.089,1.659),(s*.030,-.091,1.667),
           (s*.046,-.086,1.668),(s*.061,-.075,1.663),
           (s*.049,-.084,1.655),(s*.032,-.089,1.653)]
    upper=interpolate(eye[:4],5)
    lower=interpolate([eye[0],eye[5],eye[4],eye[3]],5)
    middle=[(a+b)*.5+Vector((0,-.003,0)) for a,b in zip(upper,lower)]
    head.grid([upper,middle,lower],ivory,wrap=False)
    oval(head,(s*.039,-.0915,1.6607),(.0077,.0025,.0074),iris)
    oval(head,(s*.039,-.0936,1.6609),(.0035,.0012,.0048),ink)
    oval(head,(s*.037,-.095,1.664),(.0018,.001,.0018),ivory,n=10,levels=6)
    tube(head,eye[:4]+[(s*.067,-.072,1.669)],[.0007,.0017,.0024,.0019,.0002],ink,n=8)
    tube(head,[eye[0],eye[5],eye[4],eye[3]],[.0004,.0007,.0007,.0005],blush,n=8)
    tube(head,[(s*.016,-.091,1.679),(s*.033,-.089,1.685),(s*.048,-.082,1.686),
               (s*.065,-.069,1.68)],[.0028,.0038,.0032,.0007],leather,n=10)
    # Ноздри и боковые плоскости носа.
    oval(head,(s*.009,-.092,1.628),(.007,.007,.0047),skin,n=16)
    oval(head,(s*.009,-.0977,1.6268),(.0024,.0015,.0012),blush,n=12)
tube(head,[(0,-.086,1.671),(0,-.090,1.651),(0,-.096,1.636),(0,-.102,1.631),
           (0,-.099,1.628)],[.005,.006,.0068,.0076,.005],skin,n=20)
for s in (-1,1):
    tube(head,[(0,-.091,1.607),(s*.006,-.091,1.609),(s*.012,-.0895,1.607),
               (s*.023,-.085,1.605)],[.0022,.003,.0024,.0004],lips,n=10)
tube(head,[(-.022,-.085,1.605),(0,-.092,1.601),(.022,-.085,1.605)],
     [.0005,.0034,.0005],lips,n=12)


hair=meshes['hair']
oval(hair,(0,.012,1.712),(.098,.089,.092),pale)
for s in (-1,1):
    for j in range(5):
        path=[(s*(.011+.012*j),-.084+.003*j,1.773+.002*j),
              (s*(.047+.01*j),-.091+.006*j,1.746),
              (s*(.069+.006*j),-.078+.008*j,1.706),
              (s*(.079+.006*j),-.065+.009*j,1.653),
              (s*(.081+.008*j),-.064+.009*j,1.589),
              (s*(.071+.009*j),-.078+.008*j,1.535-.006*j),
              (s*(.091+.007*j),-.084+.008*j,1.493+.006*j)]
        tube(hair,path,[.016,.025,.022,.017,.016,.013,.0007],pale,n=14,flat=.55)
        seam(hair,[(x,y-.008,z) for x,y,z in path[1:-1]],.0016,strand)
    for j in range(3):
        path=[(s*(.014+.018*j),-.061,1.789),(s*(.019+.019*j),-.087,1.765),
              (s*(.043+.016*j),-.096+.004*j,1.742),(s*(.061+.009*j),-.085+.005*j,1.717)]
        tube(hair,path,[.012,.022,.017,.0008],strand if j==1 else pale,n=12,flat=.45)
for j in range(9):
    x=(j-4)*.021
    tube(hair,[(x,.054,1.754),(x*1.12,.079,1.679),(x*1.04,.082,1.57),
               (x*1.31,.083,1.463),(x*1.5,.075,1.412+.008*abs(j-4))],
         [.019,.031,.03,.026,.001],pale,n=12,flat=.64)

# Примятые капюшоном пряди компактнее свободных концов у подбородка.
for i,(x,y,z) in enumerate(hair.v):
    root=min(1,max(0,(z-1.715)/.048))
    back=min(1,max(0,y/.06))
    hair.v[i]=(x*(1-.18*root-.13*back),y*(1-.18*root-.15*back),z-.015*root)


hood=meshes['hood']
hood_profile=[(1.452,.145,.131,.010,.97),(1.485,.155,.145,.008,.92),
              (1.55,.152,.145,.003,.91),(1.635,.144,.146,.002,.82),
              (1.697,.137,.150,.002,.72),(1.731,.123,.149,.003,.62),
              (1.753,.113,.146,.005,.39),(1.765,.099,.141,.008,.16),
              (1.77,.091,.137,.010,0),(1.788,.082,.122,.01,0),
              (1.802,.061,.084,.011,0),(1.810,.034,.045,.009,0),
              (1.811,.002,.002,.008,0)]
hood_rows=[]
for z,rx,ry,y,opening in hood_profile:
    row=[]
    for i in range(65):
        a=opening+(TAU-2*opening)*i/64
        fold=1+.025*cos(9*a)
        row.append((rx*sin(a)*fold,y-ry*cos(a)*fold,z-min(.005,rx*.04)*cos(a)))
    hood_rows.append(row)
hood.grid(hood_rows,red,wrap=False)
hood.patch(hood_rows[-1][:-1],[tuple(range(64))],red)
for col in (0,-1):
    line=[row[col] for row in hood_rows[:9]]
    seam(hood,line,.0045,gold)
    seam(hood,[row[1 if col==0 else -2] for row in hood_rows[:9]],.0023,rose)
for i in [8,56]:
    seam(hood,[row[i] for row in hood_rows[1:-1]],.0018,wine)
# Корона встроена в сменный капюшон. Парные листья обрамляют центральный гранат.
for s in (-1,1):
    browline=[(0,-.116,1.704),(s*.028,-.113,1.714),(s*.056,-.107,1.721),
              (s*.079,-.096,1.73),(s*.094,-.087,1.74)]
    seam(hood,browline,.0033,gold)
    for j in range(3):
        x=s*(.020+.021*j)
        y=-.116+.004*j
        z=1.712+.008*j
        shield(hood,[(x,z),(x+s*.004,z+.017),(x+s*.015,z+.026),
                     (x+s*.012,z+.013)],y,.002,gold)
jewel(hood,0,-.118,1.715,.009,.017)


cloak=meshes['cloak']
# Воротник у плеч переходит в раскрытый сзади сборчатый плащ.
cape_profile=[(1.47,.085,.081,.013,.26),(1.443,.157,.106,.01,.32),
              (1.397,.208,.122,.014,.54),(1.31,.221,.136,.021,.99),
              (1.15,.224,.141,.032,1.13),(.97,.249,.15,.046,1.18),
              (.77,.281,.164,.061,1.20),(.54,.308,.181,.076,1.20),
              (.292,.343,.193,.095,1.18)]
cape_knots=[]
for k,(z,rx,ry,y,a0) in enumerate(cape_profile):
    row=[]
    progress=k/(len(cape_profile)-1)
    for i in range(81):
        a=a0+(TAU-2*a0)*i/80
        fold=(.02+.075*progress)*cos(14*a+.5)
        hem=(.077*(.5+.5*cos(8*a))+.061*cos(a))*progress**5
        row.append((rx*(1+fold)*sin(a), y-ry*(1+fold)*cos(a),z+hem))
    cape_knots.append(row)
# Каждый столбец проходит от воротника до подола. Вышивка меняет цвет ткани.
columns=[interpolate(list(col),4) for col in zip(*cape_knots)]
cape_rows=list(zip(*columns))
fabric=mat('Scarlet mantle with woven trim','FFFFFF',rough=.68)
cloak.grid(cape_rows,fabric,wrap=False)
resolution=1024
v,u=np.mgrid[0:resolution,0:resolution].astype(np.float32)/(resolution-1)
side=np.minimum(u,1-u)
border=np.minimum(side,v)
diamonds=np.abs((u*22)%1-.5)*2+np.abs((v-.062)/.025)
weave=np.zeros((resolution,resolution,4),dtype=np.float32)
def dye(mask,material):
    linear=np.array(material.diffuse_color[:3])
    srgb=np.where(linear<=.0031308,12.92*linear,1.055*linear**(1/2.4)-.055)
    weave[mask]=[*srgb,1]
dye(np.ones_like(u,dtype=bool),red)
dye((np.abs((u*10)%1-.5)<.013)&(v>.083)&(v<.77),rose)
dye((v<.105)|(side<.027),wine)
dye((border<.009)|((border>.019)&(border<.022)),gold)
dye((np.abs(v-.101)<.0017)&(side>.023),gold)
dye((np.abs(diamonds-.83)<.102)&(side>.028),gold)
dye((diamonds<.29)&(side>.028),rose)
# Байтовая текстура хранит закодированные sRGB-цвета.
image=bpy.data.images.new('Mantle embroidery',width=resolution,height=resolution,alpha=False)
image.pixels.foreach_set(weave.ravel())
image.pack()
tex=fabric.node_tree.nodes.new('ShaderNodeTexImage')
tex.image=image
tex.extension='EXTEND'
fabric.node_tree.links.new(tex.outputs['Color'],fabric.node_tree.nodes['Principled BSDF'].inputs['Base Color'])
# Цепь с застёжкой крепится к нагрудной броне между полами плаща.
seam(body,[(-.095,-.078,1.444),(-.057,-.094,1.423),(0,-.106,1.408),
            (.057,-.094,1.423),(.095,-.078,1.444)],.003,gold)
jewel(body,0,-.108,1.402,.018,.028)


skirt=meshes['skirt']
trunk(skirt,[(.99,.179,.121,.003),(1.011,.169,.116,0),
             (1.086,.145,.108,0),(1.102,.14,.103,.001)],leather)
for z,rx,ry in [(1.013,.17,.117),(1.09,.144,.109)]:
    trunk(skirt,[(z-.003,rx,ry,0),(z+.003,rx,ry,0)],gold)
jewel(skirt,0,-.119,1.052,.024,.029)
# Двенадцать лепестков: средний передний длиннее, части возле бедра свободны.
for j in range(12):
    mid=TAU*j/12
    front=cos(mid)
    length=.29+.13*max(front,0)**5+.075*max(-front,0)
    rows=[]
    for k in range(10):
        t=k/9
        row=[]
        for i in range(9):
            v=i/4-1
            a=mid+v*(.272-.046*t)
            rx=.17+.04*t+.027*sin(t*pi/2)
            ry=.119+.035*t+.026*sin(t*pi/2)
            z=1.018-length*t+.059*v*v*t**4
            swelling=.007*(1-v*v)*sin(t*pi/2)
            row.append(((rx+swelling)*sin(a),-(ry+swelling)*cos(a)+.002,z))
        rows.append(row)
    skirt.grid(rows, wine if j%2 else red,wrap=False)
    seam(skirt,rows[-1],.0035,gold)
    for col in (0,-1):
        seam(skirt,[r[col] for r in rows],.0028,bronze)
    if j%2==0:
        # Вышитая стрела, нашитая на каждый второй лепесток.
        center=[Vector(r[4]) for r in rows]
        offset=Vector((.003*sin(mid),-.003*cos(mid),0))
        seam(skirt,[p+offset for p in center[3:9]],.0028,gold)
        for col in (2,6):
            seam(skirt,[Vector(rows[6][col])+offset,center[8]+offset],.0026,gold)


for s in (-1,1):
    suffix='_L' if s==1 else ''
    shoulder=meshes['pauldron'+suffix]
    for j in range(3):
        x=s*(.193+.013*j)
        z=1.428-.032*j
        rings(shoulder,[(x,.005,z-.018,.091-.007*j,.087-.009*j),
                        (x,.003,z-.011,.093-.007*j,.09-.009*j),
                        (x,.004,z+.008,.085-.007*j,.086-.009*j),
                        (x-s*.01,.005,z+.036,.055-.006*j,.059-.006*j),
                        (x-s*.018,.006,z+.046,.016,.02)],plate if j%2==0 else lightplate)
        rings(shoulder,[(x,.004,z-.017,.092-.007*j,.088-.009*j),
                        (x,.003,z-.009,.094-.007*j,.091-.009*j)],gold)
    jewel(shoulder,s*.193,-.088,1.437,.013,.014)
    for dx in [-.037,.037]:
        oval(shoulder,(s*.194+dx,-.073,1.429),(.006,.004,.006),gold,n=12,levels=7)
    arm=meshes['bracer'+suffix]
    base=Vector((s*.404,-.009,1.174))
    tip=Vector((s*.535,-.021,1.008))
    along=lambda a: base.lerp(tip,a)
    tube(arm,[along(a) for a in [0,.08,.23,.55,.91,1]],
         [.051,.056,.054,.047,.036,.034],plate,n=24)
    for a,r in [(.045,.054),(.23,.054),(.87,.0375),(.975,.035)]:
        tube(arm,[along(a-.021),along(a+.021)],[r+.002,r+.001],gold,n=24,steps=1)
    seam(arm,[along(a)+Vector((0,-r,0)) for a,r in [(0,.052),(.25,.055),(.57,.047),(1,.034)]],.004,gold)
    leg=meshes['greave'+suffix]
    prof=[(.15,.006,.115,.041,.049),(.148,.013,.16,.045,.052),
          (.144,.018,.295,.06,.066),(.137,.011,.404,.061,.063),
          (.133,-.006,.471,.055,.057)]
    rings(leg,[(s*x,y,z,rx,ry) for x,y,z,rx,ry in prof],plate)
    for x,y,z,rx,ry in [prof[0],prof[3],prof[-1]]:
        rings(leg,[(s*x,y,z-.004,rx+.002,ry+.002),(s*x,y,z+.004,rx+.003,ry+.003)],gold)
    seam(leg,[(s*x,y-ry-.001,z) for x,y,z,rx,ry in prof],.0045,gold)
    for side in (-1,1):
        seam(leg,[(s*.148,-.037,.171),(s*.144+side*.026,-.047,.31),
                  (s*.137+side*.032,-.045,.402),(s*.133,-.063,.46)],.0025,bronze)
    shield(leg,[(s*.132,.516),(s*.132+.049,.475),(s*.132+.034,.439),
                (s*.132,.417),(s*.132-.034,.439),(s*.132-.049,.475)],-.052,.021,lightplate)
    jewel(leg,s*.132,-.074,.47,.011,.018)


quiver=meshes['quiver']
bottom=Vector((-.155,.178,.939))
top=Vector((.134,.221,1.528))
qaxis=(top-bottom).normalized()
tube(quiver,[bottom,bottom.lerp(top,.09),bottom.lerp(top,.88),top],
     [.034,.046,.054,.055],leather,n=24)
for t in [.028,.16,.85,.968,1]:
    p=bottom.lerp(top,t)
    r=.038+.019*t
    tube(quiver,[p-.006*qaxis,p+.006*qaxis],[r+.003,r+.003],gold,n=24,steps=1)
for i in range(6):
    angle=TAU*i/6
    shift=Vector((.031*cos(angle),.027*sin(angle),0))
    root=top+shift-.025*qaxis
    tail=top+shift+qaxis*(.17+.022*cos(2*angle))
    tube(quiver,[root,tail],[.0028,.0028],wood,n=8,steps=1)
    for j in range(3):
        a=TAU*j/3+angle
        n=Vector((cos(a),sin(a),0))*.012
        ps=[tail-.065*qaxis,tail-.038*qaxis+n,tail-.009*qaxis+n*.82,tail-.013*qaxis]
        quiver.patch(ps,[(0,1,2,3)],rose if j==0 else ivory)


bow=meshes['bow']
# Изгиб и тетива лежат в плоскости, чуть развёрнутой к фронтальной камере.
grip=Vector((.576,-.055,.955))
outward=Vector((.87,.49,0)).normalized()
def bow_point(radius,z):
    return grip+radius*outward+Vector((0,0,z))
for sign in (-1,1):
    section=[(0,0),(-.004,.083),(.004,.153),(.026,.245),(.068,.345),
             (.132,.43),(.181,.52),(.182,.566),(.171,.592)]
    path=[bow_point(r,sign*z) for r,z in section]
    tube(bow,path,[.014,.016,.021,.024,.022,.015,.008,.006,.002],wood,n=16,flat=.69)
    line=[p+Vector((0,-.009,0)) for p in path[2:-1]]
    tube(bow,line,[.005,.009,.008,.005,.003,.002],gold,n=10,flat=.6)
    tube(bow,path[3:6],[.0245,.0225,.0153],plate,n=16,flat=.71)
    for a in [1,2,5,7]:
        d=(path[a+1]-path[a-1]).normalized()
        r={1:.018,2:.023,5:.017,7:.008}[a]
        tube(bow,[path[a]-.005*d,path[a]+.005*d],[r,r],gold,n=14,steps=1,flat=.72)
    # Увод тетивы к наружной стороне кисти исключает пересечение с рукой.
    seam(bow,[path[-1],bow_point(.171,0)],.00125,ivory)
for j in range(-4,5):
    p=grip+Vector((0,0,.013*j))
    tube(bow,[p-Vector((0,0,.0055)),p+Vector((0,0,.0055))],
         [.016,.016],leather,n=16,steps=1)


objects=[meshes[name].create(name) for name in SLOTS]
cloth_mesh=bpy.data.objects['cloak'].data
cloth_uv=cloth_mesh.uv_layers.new(name='MantleUV')
for loop in cloth_mesh.loops:
    row,col=divmod(loop.vertex_index,len(columns))
    cloth_uv.data[loop.index].uv=(col/(len(columns)-1),1-row/(len(cape_rows)-1))
for ob in objects:
    bpy.ops.object.select_all(action='DESELECT')
    ob.select_set(True)
    bpy.context.view_layer.objects.active=ob
    bpy.ops.export_scene.gltf(filepath=str(parts_dir/(ob.name+'.glb')),export_format='GLB',
                              use_selection=True,export_yup=True,export_animations=False,
                              export_cameras=False,export_lights=False)


if '--preview' in args:
    preview_dir=Path(args[args.index('--preview-dir')+1]).resolve() if '--preview-dir' in args else parts_dir.parent
    preview_dir.mkdir(parents=True,exist_ok=True)
    scene.render.engine='CYCLES'
    scene.cycles.samples=6
    scene.cycles.use_denoising=True
    scene.render.resolution_x=720
    scene.render.resolution_y=720
    scene.render.resolution_percentage=100
    scene.world=bpy.data.worlds.new('Studio')
    scene.world.use_nodes=True
    scene.world.node_tree.nodes['Background'].inputs[0].default_value=(.24,.26,.30,1)
    scene.world.node_tree.nodes['Background'].inputs[1].default_value=.65
    def aim(obj, point):
        obj.rotation_euler=(Vector(point)-obj.location).to_track_quat('-Z','Y').to_euler()
    for loc,power,size in [((-2,-3,3),260,2.1),((2,-1,2.2),180,1.8),((0,2,2.8),220,1.5)]:
        bpy.ops.object.light_add(type='AREA',location=loc)
        light=bpy.context.object
        light.data.energy=power
        light.data.shape='DISK'
        light.data.size=size
        aim(light,(0,0,1))
    bpy.ops.object.camera_add()
    scene.camera=bpy.context.object
    scene.camera.data.type='ORTHO'
    for view,loc,target,scale in [
            ('front',(.05,-4,1.31),(.04,0,.917),1.98),
            ('profile',(3,-.24,1.24),(0,0,.917),1.98),
            ('back',(-.45,3.8,1.36),(0,0,.917),1.98),
            ('face',(.49,-3,1.76),(0,-.018,1.643),.49)]:
        scene.camera.location=loc
        aim(scene.camera,target)
        scene.camera.data.ortho_scale=scale
        scene.render.filepath=str(preview_dir/('hand_'+view+'.png'))
        bpy.ops.render.render(write_still=True)
