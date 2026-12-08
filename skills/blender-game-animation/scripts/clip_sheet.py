# Листы для приёмки клипа по кадрам clip_check.py (обычный Python с Pillow, Blender не нужен).
#   py clip_sheet.py <папка клипа из clip_check> [--gif iso_front] [--cols 12]
# Делает рядом с кадрами:
#   storyboard.jpg  раскадровка: ряд на вид, кадры по времени, события подписаны и обведены
#   traces.png      траектории (сверху и сбоку) кистей, кромок оружия, ступней; высота ступней и скорость кромки по времени
#   onion_<вид>.png все снятые кадры одного вида поверх друг друга (дуги и размах движения)
#   <вид>.gif       клип в реальном темпе (если снимали каждый кадр: --every 1)
#   sheet.json      пересечение силуэтов (IoU) соседних кадров-событий с изометрической камеры
import sys, os, json, glob
from PIL import Image, ImageDraw, ImageFont, ImageChops
sys.stdout.reconfigure(encoding='utf-8')

d = sys.argv[1]
args = sys.argv[2:]
gif_view = args[args.index('--gif') + 1] if '--gif' in args else None
cols = int(args[args.index('--cols') + 1]) if '--cols' in args else 12
m = json.load(open(os.path.join(d, 'metrics.json'), encoding='utf-8'))
fps = m['fps']; f0 = m['frame_start']
try:
    font = ImageFont.truetype('C:/Windows/Fonts/segoeui.ttf', 18); big = ImageFont.truetype('C:/Windows/Fonts/segoeuib.ttf', 22)
except OSError:
    font = big = ImageFont.load_default()
BG = (24, 25, 30); FG = (235, 235, 235); EV = (255, 90, 70)
VIEW_RU = {'iso_front': 'изометрия спереди', 'iso_back': 'изометрия сзади', 'side': 'сбоку', 'front': 'спереди', 'top': 'сверху'}
markers = {}
for mk in m['markers']:
    markers.setdefault(mk['frame'], []).append(mk['name'])
rend = m.get('renders', {})
views = [v for v in rend.get('views', []) if glob.glob(os.path.join(d, f'{v}_*.png'))]

# --- раскадровка ---
if views:
    shots = rend['frames']
    if len(shots) > cols:  # не больше cols кадров в ряд: равномерно + все кадры событий
        step = (len(shots) - 1) / (cols - 1)
        pick = {shots[round(i * step)] for i in range(cols)} | {f for f in shots if f in markers}
        shots = sorted(pick)
    cell = 220; lab = 200
    sheet = Image.new('RGB', (lab + cell * len(shots), 40 + (cell + 46) * len(views)), BG)
    dr = ImageDraw.Draw(sheet)
    dr.text((8, 8), f"{m['action']}: {m['frame_end'] - f0} кадров, {m['duration_s']} с при {fps:g} к/с"
            f"{', цикл' if m['loop'] else ''}{', root motion' if m['root_motion'] else ''}", fill=FG, font=big)
    for r, v in enumerate(views):
        y = 40 + r * (cell + 46)
        dr.text((8, y + cell // 2), VIEW_RU.get(v, v), fill=FG, font=font)
        for c, f in enumerate(shots):
            p = os.path.join(d, f'{v}_{f:04d}.png')
            if not os.path.exists(p): continue
            im = Image.open(p).convert('RGBA'); bgc = Image.new('RGBA', im.size, (52, 54, 62, 255))
            im = Image.alpha_composite(bgc, im).convert('RGB').resize((cell, cell), Image.LANCZOS)
            x = lab + c * cell; sheet.paste(im, (x, y))
            if f in markers:
                dr.rectangle([x, y, x + cell - 1, y + cell - 1], outline=EV, width=4)
            dr.text((x + 4, y + cell + 2), f"{f}  {(f - f0) / fps:.2f}с", fill=FG, font=font)
            if f in markers:
                dr.text((x + 4, y + cell + 22), ' '.join(markers[f]), fill=EV, font=font)
    sheet.save(os.path.join(d, 'storyboard.jpg'), quality=90)

# --- траектории и графики ---
tr = m['traces']
pts = [k for k in tr if k.startswith('tip:') or k in ('LeftHand', 'RightHand', 'LeftToes', 'RightToes', 'Head')]
COL = {'LeftHand': (90, 170, 255), 'RightHand': (255, 170, 60), 'LeftToes': (80, 220, 140), 'RightToes': (230, 90, 200),
       'Head': (200, 200, 200)}
extra = [(255, 230, 60), (255, 80, 80), (120, 255, 255)]
for i, k in enumerate([k for k in pts if k.startswith('tip:')]):
    COL[k] = extra[i % 3]
W, Hh = 1500, 1000
img = Image.new('RGB', (W, Hh), BG); dr = ImageDraw.Draw(img)

def panel(box, title, series, xlabel, ylabel, equal=True, vlines=()):
    x0, y0, x1, y1 = box
    dr.rectangle(box, outline=(80, 80, 90)); dr.text((x0 + 6, y0 + 4), title, fill=FG, font=font)
    allx = [x for s in series for x in s[1]]; ally = [y for s in series for y in s[2]]
    if not allx: return
    mnx, mxx, mny, mxy = min(allx), max(allx), min(ally), max(ally)
    sx = (x1 - x0 - 60) / max(mxx - mnx, 1e-6); sy = (y1 - y0 - 60) / max(mxy - mny, 1e-6)
    if equal: sx = sy = min(sx, sy)
    X = lambda v: x0 + 40 + (v - mnx) * sx; Y = lambda v: y1 - 25 - (v - mny) * sy
    for xv in vlines:
        if mnx <= xv <= mxx: dr.line([X(xv), y0 + 25, X(xv), y1 - 20], fill=(110, 50, 45))
    for name, xs, ys, col in series:
        dr.line(list(zip(map(X, xs), map(Y, ys))), fill=col, width=2)
        for j in range(0, len(xs), max(1, len(xs) // 16)):
            dr.ellipse([X(xs[j]) - 2, Y(ys[j]) - 2, X(xs[j]) + 2, Y(ys[j]) + 2], fill=col)
    dr.text((x1 - 260, y1 - 22), f'{xlabel}; {ylabel}', fill=(150, 150, 160), font=font)

ev_frames = [mk['frame'] - f0 for mk in m['markers']]
# сверху: X (влево +) по горизонтали, -Y (вперёд) вверх
panel((10, 10, 740, 490), 'сверху (вперёд - вверх)', [(k, [-p[0] for p in tr[k]], [-p[1] for p in tr[k]], COL[k]) for k in pts], 'вправо', 'вперёд')
panel((750, 10, 1490, 490), 'сбоку (вперёд - вправо)', [(k, [-p[1] for p in tr[k]], [p[2] for p in tr[k]], COL[k]) for k in pts], 'вперёд', 'вверх')
feet = [k for k in ('LeftToes', 'RightToes') if k in tr]
panel((10, 500, 740, 990), 'высота подушечки стопы по кадрам (красные линии - события)',
      [(k, list(range(len(tr[k]))), [p[2] for p in tr[k]], COL[k]) for k in feet], 'кадр', 'м', equal=False, vlines=ev_frames)
tips = [k for k in m['checks'] if k.startswith('tip:')]
if tips:
    panel((750, 500, 1490, 990), 'скорость кромки, м/с (красные линии - события)',
          [(k, list(range(len(m['checks'][k]['speed_mps']))), m['checks'][k]['speed_mps'], COL.get(k, FG)) for k in tips],
          'кадр', 'м/с', equal=False, vlines=ev_frames)
y = 520
for k in pts:
    dr.text((W - 210, 20 + 22 * pts.index(k)), k.replace('tip:', 'кромка '), fill=COL[k], font=font)
img.save(os.path.join(d, 'traces.png'))

# --- луковица и IoU силуэтов кадров-событий ---
out = {}
for v in views:
    files = sorted(glob.glob(os.path.join(d, f'{v}_*.png')))
    if not files: continue
    base = Image.new('RGBA', Image.open(files[0]).size, (52, 54, 62, 255))
    for i, f in enumerate(files):
        im = Image.open(f).convert('RGBA')
        a = im.getchannel('A').point(lambda x: int(x * (0.18 + 0.6 * (i == len(files) - 1))))
        im.putalpha(a); base = Image.alpha_composite(base, im)
    base.convert('RGB').save(os.path.join(d, f'onion_{v}.png'))

def mask(p):
    return Image.open(p).getchannel('A').point(lambda x: 255 if x > 40 else 0)

iso = 'iso_front' if 'iso_front' in views else (views[0] if views else None)
if iso and markers:
    ev = sorted(f for f in markers if os.path.exists(os.path.join(d, f'{iso}_{f:04d}.png')))
    res = []
    for a, b in zip(ev, ev[1:]):
        ma, mb = mask(os.path.join(d, f'{iso}_{a:04d}.png')), mask(os.path.join(d, f'{iso}_{b:04d}.png'))
        inter = ImageChops.multiply(ma, mb).histogram()[255]
        union = ImageChops.lighter(ma, mb).histogram()[255]
        res.append({'from': [a, markers[a]], 'to': [b, markers[b]], 'iou': round(inter / max(union, 1), 3)})
    out['event_silhouette_iou'] = res
    for r in res:
        print(f"силуэт {r['from'][1]}@{r['from'][0]} -> {r['to'][1]}@{r['to'][0]}: IoU {r['iou']}")

# --- GIF в реальном темпе ---
if gif_view:
    files = sorted(glob.glob(os.path.join(d, f'{gif_view}_*.png')))
    every = rend.get('every', 1)
    frames = []
    for f in files:
        im = Image.open(f).convert('RGBA'); bgc = Image.new('RGBA', im.size, (52, 54, 62, 255))
        frames.append(Image.alpha_composite(bgc, im).convert('P', palette=Image.ADAPTIVE))
    if frames:
        frames[0].save(os.path.join(d, f'{gif_view}.gif'), save_all=True, append_images=frames[1:],
                       duration=int(1000 * every / fps), loop=0)
json.dump(out, open(os.path.join(d, 'sheet.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('листы ->', d)
