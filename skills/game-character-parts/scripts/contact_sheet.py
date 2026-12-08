# Контактный лист: все PNG папки на одном листе с подписью "имя ширина x высота".
# python contact_sheet.py <папка> <лист.png|jpg> [колонок=6]
import sys, os, glob
from PIL import Image, ImageDraw, ImageFont
src, out = sys.argv[1], sys.argv[2]
cols = int(sys.argv[3]) if len(sys.argv) > 3 else 6
files = sorted(f for f in glob.glob(os.path.join(src, "*.png")) if "contact" not in os.path.basename(f))
cell = 300
rows = (len(files) + cols - 1) // cols
sheet = Image.new("RGB", (cols * cell, rows * (cell + 24)), "white")
d = ImageDraw.Draw(sheet)
try:
    font = ImageFont.truetype("arial.ttf", 16)
except Exception:
    font = ImageFont.load_default()
for i, f in enumerate(files):
    im = Image.open(f).convert("RGB")
    w, h = im.size
    im.thumbnail((cell - 8, cell - 8))
    x, y = (i % cols) * cell, (i // cols) * (cell + 24)
    sheet.paste(im, (x + (cell - im.width) // 2, y + 4))
    d.text((x + 6, y + cell + 2), f"{os.path.basename(f)[:-4]} {w}x{h}", fill="black", font=font)
sheet.save(out, quality=88)
print(out, len(files))
