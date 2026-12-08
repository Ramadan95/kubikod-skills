# Pixel grid over a reference sheet, to read landmarks and part boxes off it (rows and columns in sheet pixels).
#   py sheet_grid.py <sheet.png> <out.png> [step=25] [x0 y0 x1 y1 zoom]
# With a box: only that region, enlarged `zoom` times, with a finer grid (step/5) - for reading eyes, mouth, belt edges exactly.
# Also prints the silhouette rows: top of the figure, soles, and the left/right edges of the figure on every 25th row.
import sys
from PIL import Image, ImageDraw
import numpy as np
src, out = sys.argv[1], sys.argv[2]; step = int(sys.argv[3]) if len(sys.argv) > 3 else 25
im = Image.open(src).convert('RGB'); W, H = im.size; a = np.asarray(im).astype(int)
fig = (np.abs(a - 255).sum(2) > 40)                       # not background (white)
rows = np.where(fig.any(1))[0]; cols = np.where(fig.any(0))[0]
print(f'sheet {W}x{H}; figure rows {rows.min()}..{rows.max()} (top of the figure, soles), columns {cols.min()}..{cols.max()}')
for y in range(int(rows.min()), int(rows.max()) + 1, 25):
    xs = np.where(fig[y])[0]
    if len(xs): print(f'row {y}: figure from x {xs.min()} to {xs.max()}')
if len(sys.argv) > 8:
    x0, y0, x1, y1, z = map(int, sys.argv[4:9]); crop = im.crop((x0, y0, x1, y1)).resize(((x1 - x0) * z, (y1 - y0) * z), Image.NEAREST); d = ImageDraw.Draw(crop); fine = max(1, step // 5)
    for x in range(x0 - x0 % fine, x1, fine):
        c = (255, 0, 0) if x % step == 0 else (255, 170, 170); d.line([((x - x0) * z, 0), ((x - x0) * z, crop.size[1])], fill=c, width=1)
        if x % step == 0: d.text(((x - x0) * z + 2, 2), str(x), fill=(200, 0, 0))
    for y in range(y0 - y0 % fine, y1, fine):
        c = (0, 0, 255) if y % step == 0 else (170, 170, 255); d.line([(0, (y - y0) * z), (crop.size[0], (y - y0) * z)], fill=c, width=1)
        if y % step == 0: d.text((2, (y - y0) * z + 2), str(y), fill=(0, 0, 200))
    crop.save(out)
else:
    d = ImageDraw.Draw(im)
    for x in range(0, W, step):
        d.line([(x, 0), (x, H)], fill=(255, 0, 0) if x % (step * 4) == 0 else (255, 180, 180), width=1)
        if x % (step * 4) == 0: d.text((x + 2, 2), str(x), fill=(200, 0, 0))
    for y in range(0, H, step):
        d.line([(0, y), (W, y)], fill=(0, 0, 255) if y % (step * 4) == 0 else (180, 180, 255), width=1)
        if y % (step * 4) == 0: d.text((2, y + 2), str(y), fill=(0, 0, 200))
    im.save(out)
print('grid ->', out)
