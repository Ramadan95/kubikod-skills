# Before / after picture of one region from two (or more) assembly folders: rows = versions, columns = views.
#   py before_after.py <out.jpg> <prefix, e.g. turn_up_tex> <x0,y0,x1,y1 crop in the render> <zoom> <label=dir> [<label=dir> ...] [views=315,0,45]
import sys, os
from PIL import Image, ImageDraw, ImageFont
out, pre, crop, zoom = sys.argv[1], sys.argv[2], tuple(int(v) for v in sys.argv[3].split(',')), float(sys.argv[4])
rows = [a.split('=', 1) for a in sys.argv[5:] if not a.startswith('views=')]
views = [int(v) for v in next((a[6:] for a in sys.argv[5:] if a.startswith('views=')), '315,0,45').split(',')]
NAMES = {0: 'спереди', 45: 'спереди-слева', 90: 'слева', 135: 'сзади-слева', 180: 'сзади', 225: 'сзади-справа', 270: 'справа', 315: 'спереди-справа'}
try: font = ImageFont.truetype('C:/Windows/Fonts/segoeui.ttf', 22)
except OSError: font = ImageFont.load_default()
w, h = int((crop[2] - crop[0]) * zoom), int((crop[3] - crop[1]) * zoom)
sheet = Image.new('RGB', (w * len(views), (h + 36) * len(rows)), (22, 23, 27)); d = ImageDraw.Draw(sheet)
for r, (label, folder) in enumerate(rows):
    for c, yaw in enumerate(views):
        fo, pr = (folder.split('::') + [pre])[:2] if '::' in folder else (folder, pre)          # a row may have its own prefix: label=dir::prefix
        f = os.path.join(fo, f'{pr}_{yaw:03d}.png')
        if os.path.exists(f): sheet.paste(Image.open(f).convert('RGB').crop(crop).resize((w, h), Image.LANCZOS), (c * w, r * (h + 36) + 36))
        d.text((c * w + 8, r * (h + 36) + 4), f'{label} · {NAMES.get(yaw, yaw)}', fill=(235, 235, 235), font=font)
sheet.save(out, quality=92); print('before/after ->', out)
