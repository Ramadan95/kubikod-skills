"""Разбор съёмки UiCapture: лист «все экраны», размеченные кадры и вердикт UI GATE для самопроверки интерфейса.

Вход - папка съёмки (UI_OUT), в ней по папке на экран: <W>x<H>.png, <W>x<H>_ui.png, <W>x<H>_noui.png, <W>x<H>.json.
Выход в ту же папку:
  sheet_all.jpg            - лист: строка = экран, столбец = разрешение; рамки ошибок (красные FAIL, жёлтые WARN),
                             бирюзовая - безопасная зона, пурпурная - зона героя (на экранах kind=hud);
  <экран>/<W>x<H>_marked.jpg - тот же кадр в полный размер с номерами ошибок (номер = порядок в выводе);
  <экран>/texts.jpg        - все надписи экрана крупно (из 2560x1440 или первого разрешения) - смотреть глазами:
                             буквы одного роста, нет чужого шрифта, нет обрезки, читается на своей подложке;
  report.json              - все ошибки и вердикт.

Запуск:
  python ui_sheet.py <папка_съёмки> [--expect hud_combat,main_menu,pause,...] [--res 1920x1080,2560x1440,3440x1440]

Пороги - стартовые; правка - в references/capture.md (таблица порогов) и здесь, в одном заходе.
"""
import argparse
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HUD_COV_WARN, HUD_COV_FAIL = 0.12, 0.18     # доля кадра под интерфейсом в бою
CENTER_FAIL = 0.03                           # доля зоны героя под интерфейсом
CONTRAST_WARN = 3.0                          # грубый контраст текста к подложке
THUMB_H = 324


def font(size, bold=False):
    for name in (("arialbd.ttf" if bold else "arial.ttf"), "DejaVuSans.ttf"):
        for base in ("C:/Windows/Fonts", "/usr/share/fonts/truetype/dejavu"):
            p = os.path.join(base, name)
            if os.path.exists(p):
                return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def lum(rgb):
    c = rgb / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * c[..., 0] + 0.7152 * c[..., 1] + 0.0722 * c[..., 2]


def center_zone(w, h):
    zw = 0.30 * min(w, h * 16 / 9)
    zh = 0.45 * h
    return (w - zw) / 2, (h - zh) / 2, zw, zh


def analyse(dirpath, screen, res):
    stem = os.path.join(dirpath, res)
    out = {"screen": screen, "res": res, "issues": [], "kind": "?", "ui_cov": None, "center_cov": None}
    if not os.path.exists(stem + ".png") or not os.path.exists(stem + ".json"):
        out["issues"].append({"sev": "FAIL", "type": "missing", "msg": f"нет снимка {res}", "x": 0, "y": 0, "w": 0, "h": 0, "path": ""})
        return out, None
    rep = json.load(open(stem + ".json", encoding="utf-8"))
    out["kind"] = rep.get("kind", "menu")
    out["safe"] = (rep["safeX"], rep["safeY"], rep["safeW"], rep["safeH"])
    out["issues"] = list(rep["issues"])
    img = np.array(Image.open(stem + ".png").convert("RGB"))
    H, W = img.shape[:2]
    if img.std() < 2:
        out["issues"].append({"sev": "FAIL", "type": "blank", "msg": "пустой кадр (один цвет)", "x": 0, "y": 0, "w": W, "h": H, "path": ""})

    if os.path.exists(stem + "_ui.png"):
        alpha = np.array(Image.open(stem + "_ui.png"))[..., 3] / 255.0
        mask = alpha > 0.5
        out["ui_cov"] = float(mask.mean())
        cx, cy, cw, ch = (int(round(v)) for v in center_zone(W, H))
        out["center_cov"] = float(mask[cy:cy + ch, cx:cx + cw].mean())
        if out["ui_cov"] == 0:
            out["issues"].append({"sev": "FAIL", "type": "no_ui", "msg": "интерфейса нет в кадре", "x": 0, "y": 0, "w": W, "h": H, "path": ""})
        if out["kind"] == "hud":
            if out["ui_cov"] > HUD_COV_FAIL:
                out["issues"].append({"sev": "FAIL", "type": "hud_heavy", "msg": f"HUD занимает {out['ui_cov']*100:.1f}% кадра (предел {HUD_COV_FAIL*100:.0f}%)", "x": 0, "y": 0, "w": 0, "h": 0, "path": ""})
            elif out["ui_cov"] > HUD_COV_WARN:
                out["issues"].append({"sev": "WARN", "type": "hud_heavy", "msg": f"HUD занимает {out['ui_cov']*100:.1f}% кадра (желательно до {HUD_COV_WARN*100:.0f}%)", "x": 0, "y": 0, "w": 0, "h": 0, "path": ""})
            if out["center_cov"] > CENTER_FAIL:
                out["issues"].append({"sev": "FAIL", "type": "hud_center", "msg": f"интерфейс закрывает зону героя: {out['center_cov']*100:.1f}%", "x": cx, "y": cy, "w": cw, "h": ch, "path": ""})

    # грубый контраст текста: светлые и тёмные пиксели внутри прямоугольника текста
    L = lum(img.astype(np.float64))
    for it in rep.get("items", []):
        if it["kind"] != "text":
            continue
        x0, y0 = max(0, int(it["x"])), max(0, int(it["y"]))
        x1, y1 = min(W, int(it["x"] + it["w"])), min(H, int(it["y"] + it["h"]))
        if (x1 - x0) * (y1 - y0) < 60:
            continue
        patch = L[y0:y1, x0:x1].ravel()
        hi, lo = np.percentile(patch, 97), np.percentile(patch, 10)
        ratio = (max(hi, lo) + 0.05) / (min(hi, lo) + 0.05)
        if ratio < CONTRAST_WARN:
            out["issues"].append({"sev": "WARN", "type": "contrast", "msg": f"низкий контраст текста {ratio:.1f}:1 «{(it.get('text') or '')[:30]}»",
                                  "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "path": it["path"]})
    return out, img


def mark(img, res_info, scale=1.0, numbers=True):
    im = Image.fromarray(img)
    if scale != 1.0:
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.LANCZOS)
    d = ImageDraw.Draw(im)
    s = scale
    if "safe" in res_info:
        x, y, w, h = res_info["safe"]
        d.rectangle([x * s, y * s, (x + w) * s, (y + h) * s], outline=(0, 200, 200), width=max(1, int(2 * s)))
    if res_info["kind"] == "hud":
        W, H = img.shape[1], img.shape[0]
        x, y, w, h = center_zone(W, H)
        d.rectangle([x * s, y * s, (x + w) * s, (y + h) * s], outline=(200, 0, 200), width=max(1, int(2 * s)))
    f = font(max(12, int(26 * s)), True)
    for n, i in enumerate(res_info["issues"], 1):
        if i["w"] <= 0 or i["h"] <= 0:
            continue
        col = (255, 40, 40) if i["sev"] == "FAIL" else (255, 210, 0)
        box = [i["x"] * s, i["y"] * s, (i["x"] + i["w"]) * s, (i["y"] + i["h"]) * s]
        d.rectangle(box, outline=col, width=max(2, int(3 * s)))
        if numbers:
            d.text((box[0] + 2, box[1] + 2), str(n), fill=col, font=f, stroke_width=2, stroke_fill=(0, 0, 0))
    return im


def text_sheet(img, rep, path, max_items=80):
    """Лист надписей: каждая надпись крупно (высота строки не меньше 48 px), подпись - кегль в пикселях кадра."""
    H, W = img.shape[:2]
    crops = []
    for it in rep.get("items", [])[:max_items]:
        if it["kind"] != "text" or it["w"] < 2 or it["h"] < 2:
            continue
        m = 6
        x0, y0 = max(0, int(it["x"]) - m), max(0, int(it["y"]) - m)
        x1, y1 = min(W, int(it["x"] + it["w"]) + m), min(H, int(it["y"] + it["h"]) + m)
        c = Image.fromarray(img[y0:y1, x0:x1])
        k = max(1.0, 48.0 / max(1, c.height))
        k = min(k, 4.0, 1200.0 / max(1, c.width))
        c = c.resize((max(1, int(c.width * k)), max(1, int(c.height * k))), Image.NEAREST)
        crops.append((c, f"{it.get('px', 0):.0f}px  {it['path'].split('/')[-2] if '/' in it['path'] else it['path']}"))
    if not crops:
        return
    f = font(16)
    Wd = max(600, max(c.width for c, _ in crops) + 20)
    Hd = sum(c.height + 30 for c, _ in crops) + 10
    sheet = Image.new("RGB", (Wd, Hd), (30, 30, 34))
    d = ImageDraw.Draw(sheet)
    y = 6
    for c, label in crops:
        d.text((10, y), label, fill=(150, 200, 255), font=f)
        sheet.paste(c, (10, y + 22))
        y += c.height + 30
    sheet.save(path, quality=90)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--expect", default="", help="экраны, которые обязаны быть, через запятую")
    ap.add_argument("--res", default="1920x1080,2560x1440,3440x1440")
    a = ap.parse_args()
    resl = [r.strip() for r in a.res.split(",") if r.strip()]
    screens = sorted(d for d in os.listdir(a.root)
                     if os.path.isdir(os.path.join(a.root, d)) and any(f.endswith(".json") for f in os.listdir(os.path.join(a.root, d))))
    expect = [e.strip() for e in a.expect.split(",") if e.strip()]
    missing = [e for e in expect if e not in screens]

    rows, report = [], {"screens": {}, "missing_screens": missing}
    for sc in screens:
        row = []
        for r in resl:
            info, img = analyse(os.path.join(a.root, sc), sc, r)
            report["screens"].setdefault(sc, {})[r] = info
            if img is not None:
                mark(img, info).convert("RGB").save(os.path.join(a.root, sc, f"{r}_marked.jpg"), quality=88)
                row.append((info, mark(img, info, THUMB_H / img.shape[0], numbers=False)))
            else:
                row.append((info, None))
        pick = "2560x1440" if "2560x1440" in resl else resl[0]
        stem = os.path.join(a.root, sc, pick)
        if os.path.exists(stem + ".png") and os.path.exists(stem + ".json"):
            text_sheet(np.array(Image.open(stem + ".png").convert("RGB")), json.load(open(stem + ".json", encoding="utf-8")),
                       os.path.join(a.root, sc, "texts.jpg"))
        rows.append((sc, row))

    # лист «все экраны»
    pad, head = 12, 56
    colw = []
    for r in resl:
        w, h = (int(v) for v in r.split("x"))
        colw.append(int(w * THUMB_H / h))
    W = pad + sum(c + pad for c in colw)
    H = pad + len(rows) * (THUMB_H + head + pad)
    sheet = Image.new("RGB", (W, max(H, 80)), (18, 18, 20))
    d = ImageDraw.Draw(sheet)
    f, fb = font(18), font(20, True)
    y = pad
    for sc, row in rows:
        x = pad
        for (info, th), cw in zip(row, colw):
            nf = sum(1 for i in info["issues"] if i["sev"] == "FAIL")
            nw = sum(1 for i in info["issues"] if i["sev"] == "WARN")
            col = (255, 80, 80) if nf else ((255, 210, 0) if nw else (120, 220, 120))
            d.text((x, y), f"{sc}  {info['res']}  [{info['kind']}]", fill=(230, 230, 230), font=fb)
            cov = "" if info["ui_cov"] is None else f"   UI {info['ui_cov']*100:.1f}%  центр {info['center_cov']*100:.1f}%"
            d.text((x, y + 26), f"FAIL {nf}  WARN {nw}{cov}", fill=col, font=f)
            if th is not None:
                sheet.paste(th, (x, y + head))
            else:
                d.rectangle([x, y + head, x + cw, y + head + THUMB_H], outline=(255, 80, 80), width=3)
            x += cw + pad
        y += THUMB_H + head + pad
    sheet_path = os.path.join(a.root, "sheet_all.jpg")
    sheet.save(sheet_path, quality=88)

    fails = len(missing)
    for sc, row in rows:
        for info, _ in row:
            nf = sum(1 for i in info["issues"] if i["sev"] == "FAIL")
            nw = sum(1 for i in info["issues"] if i["sev"] == "WARN")
            fails += nf
            cov = "" if info["ui_cov"] is None else f" UI {info['ui_cov']*100:.1f}% центр {info['center_cov']*100:.1f}%"
            print(f"{sc:18s} {info['res']:10s} FAIL {nf:2d} WARN {nw:2d}{cov}")
            for n, i in enumerate(info["issues"], 1):
                print(f"   {n:2d}. {i['sev']} {i['type']}: {i['msg']}  [{i.get('path', '')}]")
    for m in missing:
        print(f"FAIL нет экрана {m}")
    report["verdict"] = "PASS" if fails == 0 else "FAIL"
    with open(os.path.join(a.root, "report.json"), "w", encoding="utf-8") as fp:
        json.dump(report, fp, ensure_ascii=False, indent=1)
    print(f"лист: {sheet_path}")
    print(f"UI GATE {report['verdict']}")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
