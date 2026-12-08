"""Читаемость персонажей на полу локации по паре кадров с игровой камеры.

  py frame_check.py --empty empty.png --full full.png --out <папка> [--mask mask.png] [--hero 1280,760] [--min-area 400]

empty.png - тот же кадр без персонажей: камера, свет, туман, постобработка те же; у героя
и врагов выключены только Renderer (свет вокруг героя остаётся включён!).
full.png  - герой и пачка врагов.
mask.png  - лучше всего: тот же кадр, где видны только персонажи на чёрном или прозрачном
фоне (в Unity - камера с Culling Mask = слои персонажей, фон чёрный; в Blender - film
transparent). Без него маска берётся из разницы кадров, и тени персонажей попадают в
неё частично (тень - «темнее, цвет почти тот же» - выкидывается, но тени от тёплого
света меняют цвет): тогда ΔL* занижен, смотри overlay.png.
Для каждого пятна: средняя светлота L* персонажа и пола вокруг него (кольцо 4-16 px по
пустому кадру), ΔL*. Пятно, где лежит точка --hero, - герой, остальные - враги.
Пороги (стартовые, общие с enemies-and-bosses): враг ΔL* >= 15 (FAIL ниже), герой
светлее любого врага по среднему L* (WARN), пол: средний L* 12-40 и насыщенность C* <= 18
(WARN вне), рябь пола - стандартное отклонение L* по пустому кадру после размытия 3 px <= 9 (WARN).
Пишет frame_check.json и overlay.png (контуры пятен и ΔL*), печатает FRAME PASS/FAIL.
Несколько персонажей, слипшихся в одно пятно, считаются одним - разводи их в сцене.
"""
import argparse
import json
import sys
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

MIN_DL, FLOOR_L, FLOOR_C, FLOOR_STD = 15.0, (12.0, 40.0), 18.0, 9.0


def parse():
    p = argparse.ArgumentParser()
    p.add_argument("--empty", required=True, type=Path)
    p.add_argument("--full", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--mask", type=Path, default=None, help="кадр только с персонажами на чёрном/прозрачном фоне")
    p.add_argument("--hero", default=None, help="x,y пикселя внутри героя на full.png")
    p.add_argument("--min-area", type=int, default=400, help="минимальная площадь пятна, px полного кадра")
    p.add_argument("--de", type=float, default=10.0, help="порог разницы ΔE для маски")
    return p.parse_args()


def lab(img):
    c = np.asarray(img.convert("RGB"), dtype=np.float64) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    M = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = lin @ M.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    return L, a, b


def morph(mask, size, op):
    im = Image.fromarray((mask * 255).astype(np.uint8))
    im = im.filter(ImageFilter.MaxFilter(size) if op == "dilate" else ImageFilter.MinFilter(size))
    return np.asarray(im) > 127


def components(mask, min_area):
    h, w = mask.shape
    lab_ = np.zeros((h, w), dtype=np.int32)
    out, cur = [], 0
    ys, xs = np.nonzero(mask)
    for y0, x0 in zip(ys, xs):
        if lab_[y0, x0]:
            continue
        cur += 1
        q = deque([(y0, x0)])
        lab_[y0, x0] = cur
        pix = []
        while q:
            y, x = q.popleft()
            pix.append((y, x))
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, x + dx
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not lab_[ny, nx]:
                    lab_[ny, nx] = cur
                    q.append((ny, nx))
        if len(pix) >= min_area:
            out.append(np.array(pix))
    return out


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    a = parse()
    E, F = Image.open(a.empty).convert("RGB"), Image.open(a.full).convert("RGB")
    if E.size != F.size:
        print("FRAME FAIL: кадры разного размера")
        sys.exit(2)
    Le, ae, be = lab(E)
    Lf, af, bf = lab(F)
    de = np.sqrt((Lf - Le) ** 2 + (af - ae) ** 2 + (bf - be) ** 2)
    dab = np.sqrt((af - ae) ** 2 + (bf - be) ** 2)
    shadow = (Lf < Le - 2) & (dab < 6)
    if a.mask:
        Mi = Image.open(a.mask)
        if Mi.size != F.size:
            print("FRAME FAIL: маска другого размера")
            sys.exit(2)
        if "A" in Mi.getbands():
            mask = np.asarray(Mi.getchannel("A")) > 128
        else:
            mask = np.asarray(Mi.convert("L")) > 2
        shadow = np.zeros_like(mask)
    else:
        mask = (de > a.de) & ~shadow
    # маска на 1/2 размера: быстрее и чище
    k = 2
    small = mask[::k, ::k]
    small = morph(morph(small, 3, "erode"), 5, "dilate")
    small = morph(small, 3, "erode")
    blobs = components(small, max(1, a.min_area // (k * k)))
    hero_pt = None
    if a.hero:
        hx, hy = [int(v) for v in a.hero.split(",")]
        hero_pt = (hy // k, hx // k)
    res, fails, warns = [], [], []
    H, W = small.shape
    Les = Le[::k, ::k]
    Lfs = Lf[::k, ::k]
    for i, pix in enumerate(blobs):
        m = np.zeros((H, W), bool)
        m[pix[:, 0], pix[:, 1]] = True
        ring = morph(m, 17, "dilate") & ~morph(m, 5, "dilate") & ~small
        if ring.sum() < 20:
            continue
        L_char = float(Lfs[m].mean())
        L_floor = float(Les[ring].mean())
        y0, x0 = pix.min(0)
        y1, x1 = pix.max(0)
        d = {"id": i, "bbox": [int(x0 * k), int(y0 * k), int(x1 * k), int(y1 * k)], "area_px": int(len(pix) * k * k),
             "L_char": round(L_char, 1), "L_floor": round(L_floor, 1), "dL": round(L_char - L_floor, 1), "role": "enemy"}
        if hero_pt and m[min(hero_pt[0], H - 1), min(hero_pt[1], W - 1)]:
            d["role"] = "hero"
        res.append(d)
    if hero_pt and not any(r["role"] == "hero" for r in res) and res:
        cy, cx = hero_pt
        best = min(res, key=lambda r: ((r["bbox"][0] + r["bbox"][2]) / 2 / k - cx) ** 2 + ((r["bbox"][1] + r["bbox"][3]) / 2 / k - cy) ** 2)
        best["role"] = "hero"
        warns.append("точка --hero не попала в пятно, взят ближайший")
    enemies = [r for r in res if r["role"] == "enemy"]
    hero = [r for r in res if r["role"] == "hero"]
    for r in enemies:
        if abs(r["dL"]) < MIN_DL:
            fails.append(f"враг #{r['id']} (bbox {r['bbox']}): ΔL* {r['dL']} < {MIN_DL}")
    if hero and enemies and hero[0]["L_char"] <= max(r["L_char"] for r in enemies):
        warns.append("герой не самое светлое пятно среди персонажей")
    if not res:
        fails.append("персонажи не найдены: кадры одинаковые или свет разный")
    # пол по пустому кадру (центр без 8 % краёв)
    h, w = Le.shape
    cy0, cy1, cx0, cx1 = int(h * .08), int(h * .92), int(w * .08), int(w * .92)
    Lc = Le[cy0:cy1, cx0:cx1]
    C = np.sqrt(ae ** 2 + be ** 2)[cy0:cy1, cx0:cx1]
    blur = np.asarray(Image.fromarray(np.clip(Le * 2.55, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(3)), dtype=np.float64) / 2.55
    floor = {"L_mean": round(float(Lc.mean()), 1), "L_p10": round(float(np.percentile(Lc, 10)), 1),
             "L_p90": round(float(np.percentile(Lc, 90)), 1), "C_mean": round(float(C.mean()), 1),
             "L_std_blur3": round(float(blur[cy0:cy1, cx0:cx1].std()), 1)}
    if not FLOOR_L[0] <= floor["L_mean"] <= FLOOR_L[1]:
        warns.append(f"средний L* пустого кадра {floor['L_mean']} вне {FLOOR_L}")
    if floor["C_mean"] > FLOOR_C:
        warns.append(f"насыщенность фона C* {floor['C_mean']} > {FLOOR_C} - персонажи потеряются в цвете")
    if floor["L_std_blur3"] > FLOOR_STD:
        warns.append(f"рябь фона (σL* {floor['L_std_blur3']}) > {FLOOR_STD} - пол пёстрый")
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    rep = {"characters": res, "floor": floor, "fails": fails, "warns": warns,
           "shadow_px_excluded": int(shadow.sum())}
    (out / "frame_check.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    ov = F.copy()
    dr = ImageDraw.Draw(ov)
    try:
        font = ImageFont.load_default(size=max(14, F.size[1] // 50))
    except TypeError:
        font = ImageFont.load_default()
    for r in res:
        x0, y0, x1, y1 = r["bbox"]
        ok = r["role"] == "hero" or abs(r["dL"]) >= MIN_DL
        col = (80, 220, 255) if r["role"] == "hero" else ((90, 230, 90) if ok else (255, 60, 60))
        dr.rectangle([x0, y0, x1, y1], outline=col, width=3)
        dr.text((x0, max(0, y0 - font.size - 4)), f"{'H' if r['role'] == 'hero' else '#' + str(r['id'])} dL*{r['dL']:+.0f}", fill=col, font=font)
    ov.save(out / "overlay.png")
    for f in fails:
        print("FAIL", f)
    for wn in warns:
        print("WARN", wn)
    print(f"персонажей: {len(res)} (враги {len(enemies)}), пол L* {floor['L_mean']}, C* {floor['C_mean']}")
    print("FRAME", "PASS" if not fails else "FAIL")
    sys.exit(0 if not fails else 1)


main()
