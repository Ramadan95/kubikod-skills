# Contact sheet of the check renders with Russian captions (8 directions of one region and mode).
#   py contact_sheet.py <dir> <prefix> <out.jpg> [cell px=420] [cols=4]
#   prefix example: turn_full_tex  -> turn_full_tex_000.png ... turn_full_tex_315.png
import sys, os
from PIL import Image, ImageDraw, ImageFont
d, pre, out = sys.argv[1:4]; cell = int(sys.argv[4]) if len(sys.argv) > 4 else 420; cols = int(sys.argv[5]) if len(sys.argv) > 5 else 4
NAMES = {0: 'спереди', 45: 'спереди-слева', 90: 'слева', 135: 'сзади-слева', 180: 'сзади', 225: 'сзади-справа', 270: 'справа', 315: 'спереди-справа'}
files = [(y, os.path.join(d, f'{pre}_{y:03d}.png')) for y in range(0, 360, 45)]
files = [(y, f) for y, f in files if os.path.exists(f)]
try: font = ImageFont.truetype('C:/Windows/Fonts/segoeui.ttf', 22)
except OSError: font = ImageFont.load_default()
ims = [Image.open(f).convert('RGB') for _, f in files]; k = cell / max(ims[0].size); w, h = int(ims[0].size[0] * k), int(ims[0].size[1] * k)
rows = (len(ims) + cols - 1) // cols; sheet = Image.new('RGB', (cols * w, rows * (h + 34)), (22, 23, 27)); dr = ImageDraw.Draw(sheet)
for i, ((y, _), im) in enumerate(zip(files, ims)):
    x0, y0 = (i % cols) * w, (i // cols) * (h + 34); sheet.paste(im.resize((w, h), Image.LANCZOS), (x0, y0 + 34)); dr.text((x0 + 8, y0 + 4), NAMES.get(y, str(y)), fill=(235, 235, 235), font=font)
sheet.save(out, quality=90); print('sheet ->', out)
