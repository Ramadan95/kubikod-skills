"""Лист иконок умений и предметов: единый стиль и читаемость - смотреть глазами + числа.

Вход - папка с PNG (мастера иконок, квадрат, от 256 px). Выход - <папка>/icons_sheet.jpg и вывод в консоль:
  ряд на иконку: 80 px на тёмной панели | 80 px на светлой | 48 px | 48 px серым (как «недоступно») | 32 px серым;
  числа: размер, средняя яркость, разброс к остальным, похожие пары (по серому 32 px), светлая кайма у прозрачного края.

Запуск: python icon_sheet.py <папка_иконок> [--out путь.jpg]
Итог: ICONS PASS / ICONS WARN (WARN - объяснить в отчёте или переделать; размер не квадрат или меньше 256 - FAIL).
"""
import argparse
import glob
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

DARK, LIGHT = (20, 16, 17), (216, 208, 192)


def font(size):
    for p in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def on(bg, im, size):
    t = im.resize((size, size), Image.LANCZOS)
    b = Image.new("RGBA", (size, size), bg + (255,))
    b.alpha_composite(t)
    return b.convert("RGB")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--out")
    a = ap.parse_args()
    files = sorted(glob.glob(os.path.join(a.folder, "*.png")))
    if not files:
        print("нет PNG"); return 2
    icons, fails, warns = [], 0, 0
    for f in files:
        im = Image.open(f).convert("RGBA")
        name = os.path.splitext(os.path.basename(f))[0]
        notes = []
        if im.width != im.height or im.width < 256:
            notes.append(f"FAIL размер {im.width}x{im.height} (нужен квадрат от 256)"); fails += 1
        arr = np.asarray(im).astype(np.float32) / 255
        a_ = arr[..., 3]
        L = (0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2])
        mean_l = float((L * a_).sum() / max(1e-6, a_.sum()))
        fringe = (a_ > 0.1) & (a_ < 0.6)
        halo = float((L[fringe] > 0.8).mean()) if fringe.any() else 0.0
        if halo > 0.3:
            notes.append(f"WARN светлая кайма у края ({halo*100:.0f}% полупрозрачных пикселей почти белые)"); warns += 1
        g32 = np.asarray(on(DARK, im, 32).convert("L")).astype(np.float32) / 255
        icons.append(dict(name=name, im=im, mean_l=mean_l, g32=g32, notes=notes))

    med = float(np.median([i["mean_l"] for i in icons]))
    for i in icons:
        if med > 0 and abs(i["mean_l"] - med) / med > 0.35:
            i["notes"].append(f"WARN яркость {i['mean_l']:.2f} против средней {med:.2f} - выпадает из набора"); warns += 1
    for x in range(len(icons)):
        for y in range(x + 1, len(icons)):
            d = float(np.abs(icons[x]["g32"] - icons[y]["g32"]).mean())
            if d < 0.04:
                icons[x]["notes"].append(f"WARN похожа на «{icons[y]['name']}» (разница {d:.3f}) - различить силуэтом"); warns += 1

    row_h, pad = 96, 8
    cols = [80, 80, 48, 48, 32]
    W = pad + sum(c + pad for c in cols) + 520
    H = pad + len(icons) * (row_h + pad)
    sheet = Image.new("RGB", (W, H), (34, 34, 38))
    d = ImageDraw.Draw(sheet)
    f = font(15)
    y = pad
    for i in icons:
        x = pad
        tiles = [on(DARK, i["im"], 80), on(LIGHT, i["im"], 80), on(DARK, i["im"], 48),
                 on(DARK, i["im"], 48).convert("L").convert("RGB")]
        tiles.append(on(DARK, i["im"], 32).convert("L").convert("RGB"))   # по нему ищутся похожие пары
        for t, c in zip(tiles, cols):
            sheet.paste(t, (x, y + (row_h - c) // 2)); x += c + pad
        d.text((x + 6, y + 8), i["name"], fill=(235, 235, 235), font=f)
        for k, n in enumerate(i["notes"][:3]):
            d.text((x + 6, y + 30 + 18 * k), n[:70], fill=(255, 200, 80) if n.startswith("WARN") else (255, 90, 90), font=f)
        y += row_h + pad
    out = a.out or os.path.join(a.folder, "icons_sheet.jpg")
    sheet.save(out, quality=90)
    for i in icons:
        print(f"{i['name']:24s} яркость {i['mean_l']:.2f}  " + ("; ".join(i["notes"]) or "ok"))
    print(f"лист: {out}")
    verdict = "FAIL" if fails else ("WARN" if warns else "PASS")
    print(f"ICONS {verdict}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
