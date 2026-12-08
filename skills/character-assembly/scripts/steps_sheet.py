# Steps of one piece of work side by side: one row per step, columns = views. For showing the user HOW a result was reached.
#   py steps_sheet.py <dir> <out.jpg> <cell px> "подпись=prefix" ["подпись=prefix" ...] [views=0,90,180]
#   files: <dir>/<prefix>_<yaw:03d>.png   (cloth_drape.py writes step_1_base, step_2_placed, ...)
import sys, os
from PIL import Image, ImageDraw, ImageFont
d, out, cell = sys.argv[1], sys.argv[2], int(sys.argv[3])
rows = [a.split('=', 1) for a in sys.argv[4:] if not a.startswith('views=')]
views = [int(v) for v in next((a[6:] for a in sys.argv[4:] if a.startswith('views=')), '0,90,180').split(',')]
NAMES = {0: 'спереди', 45: 'спереди-слева', 90: 'слева', 135: 'сзади-слева', 180: 'сзади', 225: 'сзади-справа', 270: 'справа', 315: 'спереди-справа'}
try: font = ImageFont.truetype('C:/Windows/Fonts/segoeui.ttf', 22)
except OSError: font = ImageFont.load_default()
sheet = Image.new('RGB', (cell * len(views), (cell + 36) * len(rows)), (22, 23, 27)); dr = ImageDraw.Draw(sheet)
for r, (label, pre) in enumerate(rows):
    for c, yaw in enumerate(views):
        f = os.path.join(d, f'{pre}_{yaw:03d}.png')
        if os.path.exists(f): sheet.paste(Image.open(f).convert('RGB').resize((cell, cell), Image.LANCZOS), (c * cell, r * (cell + 36) + 36))
        dr.text((c * cell + 8, r * (cell + 36) + 4), f'{label} · {NAMES.get(yaw, yaw)}', fill=(235, 235, 235), font=font)
sheet.save(out, quality=92); print('steps ->', out)
