# The assembly next to the approved sheet (and the previous shown version): [sheet | model | silhouettes overlaid (+ previous)].
#   py compare_sheet.py <sheet.png> <front_sheetscale.png> <out.jpg> [previous front_sheetscale.png]
# Prints the silhouette overlap (IoU). It is a sanity number, not a verdict: the generated body never has the drawn proportions,
# but a missing or misplaced big part (cloak, skirt, pauldrons) drops it sharply. Look at the picture.
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont
sheet = Image.open(sys.argv[1]).convert('RGB'); rend = Image.open(sys.argv[2]).convert('RGBA').resize(sheet.size); out = sys.argv[3]
prev = Image.open(sys.argv[4]).convert('RGBA').resize(sheet.size) if len(sys.argv) > 4 else None
a = np.asarray(sheet).astype(int); sm = np.abs(a - 255).sum(2) > 40; rm = np.asarray(rend)[:, :, 3] > 128
iou = (sm & rm).sum() / max(1, (sm | rm).sum()); print(f'silhouette IoU {iou:.3f} (sheet only {(sm & ~rm).sum() / sm.sum():.1%} of the drawn figure, model only {(rm & ~sm).sum() / sm.sum():.1%})')
bg = Image.new('RGB', sheet.size, (40, 42, 48)); bg.paste(rend, mask=rend.split()[3])
ov = np.zeros(a.shape, np.uint8) + 30; ov[sm & rm] = (200, 200, 200); ov[sm & ~rm] = (230, 60, 60); ov[rm & ~sm] = (60, 140, 255); ovi = Image.fromarray(ov)
panels = [('лист', sheet), ('сборка', bg), (f'силуэты: серое - совпало, красное - только на листе, синее - только у модели; IoU {iou:.2f}', ovi)]
if prev is not None:
    pb = Image.new('RGB', sheet.size, (40, 42, 48)); pb.paste(prev, mask=prev.split()[3]); panels.insert(2, ('прошлая версия', pb))
W = 520; k = W / sheet.size[0]; H = int(sheet.size[1] * k)
try: font = ImageFont.truetype('C:/Windows/Fonts/segoeui.ttf', 18)
except OSError: font = ImageFont.load_default()
img = Image.new('RGB', (W * len(panels), H + 50), (22, 23, 27)); d = ImageDraw.Draw(img)
for i, (t, p) in enumerate(panels):
    img.paste(p.resize((W, H), Image.LANCZOS), (i * W, 50)); d.text((i * W + 8, 6), t[:60], fill=(235, 235, 235), font=font)
    if len(t) > 60: d.text((i * W + 8, 26), t[60:120], fill=(235, 235, 235), font=font)
img.save(out, quality=90); print('compare ->', out)
