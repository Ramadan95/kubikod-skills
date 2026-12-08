# Grid of the pose-test renders made by rig.py: one row per pose, columns = front, left side, back, front-right.
#   py pose_sheet.py <assembly dir> <out.jpg> [cell height px=420]
import sys, os, glob
from PIL import Image, ImageDraw, ImageFont
d, out = sys.argv[1], sys.argv[2]; ch = int(sys.argv[3]) if len(sys.argv) > 3 else 420
NAMES = {'arms_up': 'руки вверх', 'arms_forward': 'руки вперёд', 'elbows': 'локти согнуты', 'walk': 'шаг', 'squat': 'присед', 'twist': 'поворот', 'draw_bow': 'натяжение лука', 'arms_down': 'руки вниз'}
VIEWS = [(0, 'спереди'), (90, 'слева'), (180, 'сзади'), (315, 'спереди-справа')]
poses = sorted({os.path.basename(f)[5:-8] for f in glob.glob(os.path.join(d, 'pose_*_000.png'))}, key=lambda p: list(NAMES).index(p) if p in NAMES else 99)
try: font = ImageFont.truetype('C:/Windows/Fonts/segoeui.ttf', 20)
except OSError: font = ImageFont.load_default()
im0 = Image.open(os.path.join(d, f'pose_{poses[0]}_000.png')); k = ch / im0.size[1]; cw = int(im0.size[0] * k)
label_width = 170
sheet = Image.new('RGB', (label_width + cw * len(VIEWS), ch * len(poses) + 35), (22, 23, 27))
dr = ImageDraw.Draw(sheet)
for c, (_, caption) in enumerate(VIEWS):
    dr.text((label_width + c*cw + 8, 4), caption, fill='white', font=font)
for r, p in enumerate(poses):
    y = 35 + r*ch
    dr.text((8, y+ch//2), NAMES.get(p,p), fill='white', font=font)
    for c, (yaw, _) in enumerate(VIEWS):
        f = os.path.join(d, f'pose_{p}_{yaw:03d}.png')
        with Image.open(f) as im:
            sheet.paste(im.convert('RGB').resize((cw,ch),Image.LANCZOS),(label_width+c*cw,y))
sheet.save(out,quality=90)
