"""Разбор съёмки VfxCapture: листы кадров, видео и числа «без / с» для самопроверки эффекта.

Вход - папка съёмки (on/, off/, hero/, frames.csv, meta.json от VfxCapture.cs).
Выход в ту же папку:
  sheet.jpg       - лист: ряд OFF, ряд ON, ряд «где эффект» (пурпур) и контур героя (бирюза);
  sheet_zoom.jpg  - тот же лист, обрезанный вокруг эффекта и героя (мелкие эффекты видно);
  on.mp4          - запись ON в fps съёмки (при slow=4 это замедление 0.25x);
  off_on.mp4      - слева OFF, справа ON, кадр в кадр;
  metrics.csv     - числа по кадрам; report.json - итог и вердикт.

Запуск:
  python vfx_review.py <папка_съёмки> --kind hit [--impact 0.10] [--expect-end 0.6] [--ffmpeg PATH]

Пороги - стартовые, правятся по приёмке автором и координатором (записывать в references/acceptance.md).
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# kind: cov - пик доли экрана; particles, lights - максимум; hero_s - сколько секунд игры герой может быть под эффектом;
# fill - перерисовка эффекта в «полных экранах» (сумма слоёв / пикселей экрана); od4 - доля экрана, где 4+ слоя прозрачного
LIMITS = {
    "hit":   dict(cov=0.05, particles=80,   lights=1, hero_s=0.10, fill=0.05, od4=0.01),
    "slash": dict(cov=0.10, particles=150,  lights=1, hero_s=0.10, fill=0.10, od4=0.02),
    "skill": dict(cov=0.25, particles=400,  lights=2, hero_s=0.10, fill=0.40, od4=0.05),
    "ult":   dict(cov=0.45, particles=1200, lights=3, hero_s=0.25, fill=1.00, od4=0.12),
    "boss":  dict(cov=0.35, particles=400,  lights=2, hero_s=0.10, fill=0.40, od4=0.05),
    "aura":  dict(cov=0.04, particles=60,   lights=1, hero_s=0.00, fill=0.05, od4=0.01),
    "loot":  dict(cov=0.02, particles=40,   lights=1, hero_s=0.00, fill=0.02, od4=0.005),
    "death": dict(cov=0.06, particles=150,  lights=1, hero_s=0.10, fill=0.08, od4=0.015),
}
EFFECT_DIFF = 24 / 255.0   # пиксель «тронут эффектом», если канал изменился больше
HERO_DIFF = 40 / 255.0     # пиксель героя «закрыт», если изменился больше
HERO_LOST = 0.40           # доля героя, при которой он считается закрытым


def lum(a):
    return a[..., 0] * 0.2126 + a[..., 1] * 0.7152 + a[..., 2] * 0.0722


def box(a, r):
    """Среднее по квадрату (2r+1)^2 через интегральную картинку."""
    p = np.pad(a.astype(np.float64), r + 1, mode="edge")
    c = p.cumsum(0).cumsum(1)
    k = 2 * r + 1
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return (s / (k * k))[: a.shape[0], : a.shape[1]].astype(np.float32)


def outline_visible(L, hm, ring, edge):
    """Доля контура героя, где он отличается от фона рядом по яркости больше 0.06."""
    lin = box(L * hm, 6) / np.maximum(box(hm.astype(np.float32), 6), 1e-4)
    lout = box(L * ring, 6) / np.maximum(box(ring.astype(np.float32), 6), 1e-4)
    return float((np.abs(lin - lout)[edge] > 0.06).mean())


def get_font(size):
    for f in (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default()


def load(path):
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0


def find_ffmpeg(arg):
    if arg:
        return arg
    p = shutil.which("ffmpeg")
    if p:
        return p
    base = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages")
    if os.path.isdir(base):
        for root, _dirs, files in os.walk(base):
            if "ffmpeg.exe" in files:
                return os.path.join(root, "ffmpeg.exe")
    return None


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("shot")
    ap.add_argument("--kind", default="hit", choices=sorted(LIMITS))
    ap.add_argument("--impact", type=float, default=None, help="игровое время удара от начала съёмки, с")
    ap.add_argument("--expect-end", type=float, default=None, help="к какому игровому времени эффект должен погаснуть, с")
    ap.add_argument("--columns", type=int, default=8)
    ap.add_argument("--ffmpeg", default=None)
    a = ap.parse_args()

    shot = os.path.abspath(a.shot)
    meta = json.load(open(os.path.join(shot, "meta.json"), encoding="utf-8"))
    rows = list(csv.DictReader(open(os.path.join(shot, "frames.csv"), encoding="utf-8")))
    n = len(rows)
    has_off = meta.get("off", False) and os.path.isdir(os.path.join(shot, "off"))
    has_hero = meta.get("hero", False) and os.path.isdir(os.path.join(shot, "hero"))
    has_od = meta.get("overdraw", False) and os.path.isdir(os.path.join(shot, "overdraw"))
    od_max = meta.get("overdraw_max", 10)
    if not has_off:
        sys.exit("нет кадров off/ - без них сравнения «без / с» не будет; включи settings.off")
    lim = LIMITS[a.kind]

    per = []
    union = None
    hero_union = None
    for i, r in enumerate(rows):
        name = r["frame"]
        on = load(os.path.join(shot, "on", name + ".jpg"))
        off = load(os.path.join(shot, "off", name + ".jpg"))
        d = np.abs(on - off).max(axis=2)
        eff = d > EFFECT_DIFF
        lon, loff = lum(on), lum(off)
        cov = float(eff.mean())
        lift = float((lon - loff)[eff].mean()) if eff.any() else 0.0
        mx, mn = on.max(axis=2), on.min(axis=2)
        sat = float(np.median(((mx - mn) / np.maximum(mx, 1e-4))[eff])) if eff.any() else 0.0
        env_bright = float((loff > 0.9).mean())
        energy = float(np.clip(lon - loff, 0, None).sum() / eff.size)
        hero_cov = hero_outline = None
        if has_hero:
            hm_img = Image.open(os.path.join(shot, "hero", name + ".png")).convert("L").point(lambda v: 255 if v > 2 else 0)
            hm = np.asarray(hm_img) > 0
            if hm.sum() > 30:
                hero_cov = float((d[hm] > HERO_DIFF).mean())
                ring = (np.asarray(hm_img.filter(ImageFilter.MaxFilter(13))) > 0) & ~hm
                edge = hm & (box(ring.astype(np.float32), 1) > 0)
                if ring.any() and edge.any():
                    vis_off = outline_visible(loff, hm, ring, edge)
                    vis_on = outline_visible(lon, hm, ring, edge)
                    hero_outline = vis_on / vis_off if vis_off > 0.05 else None
                hero_union = hm if hero_union is None else (hero_union | hm)
        fill = od4 = od_peak = None
        if has_od:
            v = np.asarray(Image.open(os.path.join(shot, "overdraw", name + ".png")).convert("L"), dtype=np.float32)
            cnt = np.rint(v * od_max / 255.0)   # слоёв прозрачного на пиксель, od_max и выше - насыщение
            fill = float(cnt.mean())
            od4 = float((cnt >= 4).mean())
            od_peak = int(cnt.max())
        if cov > 0.0005:
            union = eff if union is None else (union | eff)
        per.append(dict(frame=name, t=float(r["game_time"]), cov=cov, lift=lift, energy=energy, sat=sat, env_bright=env_bright,
                        hero_cov=hero_cov, hero_outline=hero_outline, fill=fill, od4=od4, od_peak=od_peak,
                        particles=int(r["particles"]) + int(r.get("vfx_alive", 0) or 0),
                        roots=int(r["root_systems"]), lights=int(r["vfx_lights"])))

    with open(os.path.join(shot, "metrics.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(per[0].keys()))
        w.writeheader()
        w.writerows(per)

    dt = 1.0 / (meta["fps"] * meta["slow"])
    live = [p for p in per if p["cov"] > 0.0005]
    fails, warns = [], []
    rep = dict(shot=shot, kind=a.kind, frames=n, game_dt=dt, limits=lim)
    if not live:
        fails.append("эффект не виден: ON и OFF совпадают (не тот слой в vfxLayers или эффект не запустился)")
    else:
        t_first, t_last = live[0]["t"], live[-1]["t"]
        peak = max(per, key=lambda p: p["cov"])
        epeak = max(per, key=lambda p: p["energy"])
        rep.update(first=t_first, last=t_last, duration=t_last - t_first,
                   peak_cov=peak["cov"], peak_cov_t=peak["t"], peak_energy_t=epeak["t"],
                   max_particles=max(p["particles"] for p in per), max_lights=max(p["lights"] for p in per),
                   max_roots=max(p["roots"] for p in per),
                   median_lift=float(np.median([p["lift"] for p in live])),
                   median_sat=float(np.median([p["sat"] for p in live])),
                   max_env_bright=max(p["env_bright"] for p in per))
        if rep["max_env_bright"] > 0.02:
            warns.append(f"без эффекта уже {rep['max_env_bright']:.1%} экрана почти белое: окружение спорит с эффектами по яркости (urp-postprocessing, свет сцены)")
        if peak["cov"] > lim["cov"]:
            fails.append(f"эффект занял {peak['cov']:.0%} экрана при {a.kind} (предел {lim['cov']:.0%}) на {peak['t']:.3f} с")
        if rep["max_particles"] > lim["particles"]:
            warns.append(f"частиц до {rep['max_particles']} (ориентир для {a.kind} - {lim['particles']})")
        if rep["max_lights"] > lim["lights"]:
            warns.append(f"источников света эффекта {rep['max_lights']} (ориентир {lim['lights']})")
        if has_od:
            rep["max_fill"] = max(p["fill"] for p in per)
            rep["max_od4"] = max(p["od4"] for p in per)
            rep["max_layers"] = max(p["od_peak"] for p in per)
            if rep["max_fill"] > lim["fill"]:
                fails.append(f"перерисовка эффекта {rep['max_fill']:.2f} экрана (предел для {a.kind} {lim['fill']:.2f}): меньше и мельче частицы, обрезать пустые углы спрайтов")
            if rep["max_od4"] > lim["od4"]:
                warns.append(f"4+ слоя прозрачного на {rep['max_od4']:.1%} экрана (ориентир {lim['od4']:.1%}): частицы стопкой в одном месте")
        if abs(rep["median_lift"]) < 0.06:
            warns.append(f"эффект почти не меняет яркость фона (медиана {rep['median_lift']:+.3f}): сливается с полом")
        emax = epeak["energy"]
        onset = next(p for p in per if p["energy"] >= 0.25 * emax and p["cov"] > 0.0005)
        rep["onset_t"] = onset["t"]
        if a.kind in ("hit", "slash") and onset["cov"] < 0.002:
            warns.append(f"в кадр набора силы эффект занимает {onset['cov']:.2%} экрана: удар может не читаться в одном кадре")
        if a.impact is not None:
            off_t = onset["t"] - a.impact
            rep["impact_offset"] = off_t
            if abs(off_t) > 2.5 / 60:
                fails.append(f"эффект набрал силу через {off_t * 1000:+.0f} мс от удара (норма ±40 мс): не в кадр попадания")
            lag = epeak["t"] - a.impact
            if a.kind in ("hit", "slash") and lag > 0.15:
                warns.append(f"пик яркости через {lag * 1000:.0f} мс после удара: удар без резкого начала, ядро и вспышку сделать ярче в первые 2-3 кадра")
            if t_first < a.impact - 1.5 and a.kind in ("hit", "slash"):
                warns.append("эффект начался задолго до удара - проверь, что это задуманный замах")
        if a.expect_end is not None:
            tail = [p for p in per if p["t"] > a.expect_end + 0.1]
            if tail and max(p["cov"] for p in tail) > 0.001:
                fails.append(f"эффект не погас к {a.expect_end:.2f} с (+0.1): осталось {max(p['cov'] for p in tail):.2%} экрана")
            elif not tail:
                warns.append("съёмка кончилась раньше expect-end + 0.1 с: угасание не проверено, увеличь seconds")
        if has_hero:
            run = best = 0.0
            for p in per:
                run = run + dt if (p["hero_cov"] or 0) > HERO_LOST else 0.0
                best = max(best, run)
            rep["hero_hidden_s"] = best
            rep["max_hero_cov"] = max((p["hero_cov"] or 0) for p in per)
            if best > lim["hero_s"] + 1e-6:
                fails.append(f"герой под эффектом (изменено больше {HERO_LOST:.0%} его пикселей) подряд {best:.2f} с (можно {lim['hero_s']:.2f} с): цвет и силуэт героя не читаются")
            run = worst = 0.0
            for p in per:
                lost = p["hero_outline"] is not None and p["hero_outline"] < 0.5
                run = run + dt if lost else 0.0
                worst = max(worst, run)
            outl = [p["hero_outline"] for p in per if p["hero_outline"] is not None]
            if outl:
                rep["min_hero_outline"] = min(outl)
                rep["hero_outline_lost_s"] = worst
                if worst > lim["hero_s"] + 1e-6:
                    warns.append(f"контур героя виден меньше чем наполовину от «без эффекта» подряд {worst:.2f} с: герой теряется на фоне эффекта")

    rep["fails"], rep["warns"] = fails, warns
    rep["verdict"] = "FAIL" if fails else "PASS"

    make_sheets(shot, per, union, hero_union, has_hero, a.columns)
    ff = find_ffmpeg(a.ffmpeg)
    if ff:
        make_videos(ff, shot, meta)
    else:
        warns.append("ffmpeg не найден - видео не собраны, есть только листы")

    json.dump(rep, open(os.path.join(shot, "report.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"VFX GATE {rep['verdict']}  kind={a.kind}  кадров={n}")
    for k in ("duration", "peak_cov", "peak_cov_t", "peak_energy_t", "impact_offset", "max_particles", "max_lights",
              "median_lift", "median_sat", "max_env_bright", "max_fill", "max_od4", "max_layers", "onset_t", "max_hero_cov", "hero_hidden_s", "min_hero_outline", "hero_outline_lost_s"):
        if k in rep:
            v = rep[k]
            print(f"  {k}: {v:.4f}" if isinstance(v, float) else f"  {k}: {v}")
    for f_ in fails:
        print("  FAIL:", f_)
    for w_ in warns:
        print("  WARN:", w_)
    print("  листы:", os.path.join(shot, "sheet.jpg"), os.path.join(shot, "sheet_zoom.jpg"))
    return 0 if not fails else 1


def pick_columns(per, k):
    live = [i for i, p in enumerate(per) if p["cov"] > 0.0005]
    lo, hi = (live[0], live[-1]) if live else (0, len(per) - 1)
    lo = max(0, lo - 2)
    idx = sorted(set(int(round(x)) for x in np.linspace(lo, hi, k)))
    peak = max(range(len(per)), key=lambda i: per[i]["energy"])
    if peak not in idx:
        idx[min(range(len(idx)), key=lambda j: abs(idx[j] - peak))] = peak
    return sorted(set(idx))


def bbox(mask, pad, w, h):
    if mask is None or not mask.any():
        return None
    ys, xs = np.where(mask)
    return (max(0, xs.min() - pad), max(0, ys.min() - pad), min(w, xs.max() + pad), min(h, ys.max() + pad))


def make_sheets(shot, per, union, hero_union, has_hero, k):
    cols = pick_columns(per, k)
    first = Image.open(os.path.join(shot, "on", per[0]["frame"] + ".jpg"))
    W, H = first.size
    boxes = [b for b in (bbox(union, 24, W, H), bbox(hero_union, 24, W, H)) if b]
    zoom = None
    if boxes:
        x0 = min(b[0] for b in boxes); y0 = min(b[1] for b in boxes)
        x1 = max(b[2] for b in boxes); y1 = max(b[3] for b in boxes)
        if (x1 - x0) * (y1 - y0) < 0.6 * W * H:
            zoom = (x0, y0, x1, y1)
    for out, crop in (("sheet.jpg", None), ("sheet_zoom.jpg", zoom)):
        if out == "sheet_zoom.jpg" and crop is None:
            crop = (0, 0, W, H)
        cw, ch = (crop[2] - crop[0], crop[3] - crop[1]) if crop else (W, H)
        tw = min(320, max(160, cw))
        th = int(round(tw * ch / cw))
        label = 30
        sheet = Image.new("RGB", (tw * len(cols), (th + label) * 3), (12, 12, 14))
        dr = ImageDraw.Draw(sheet)
        font = get_font(13)
        for c, i in enumerate(cols):
            p = per[i]
            on = Image.open(os.path.join(shot, "on", p["frame"] + ".jpg")).convert("RGB")
            off = Image.open(os.path.join(shot, "off", p["frame"] + ".jpg")).convert("RGB")
            a_on = np.asarray(on, dtype=np.float32) / 255
            a_off = np.asarray(off, dtype=np.float32) / 255
            eff = np.abs(a_on - a_off).max(axis=2) > EFFECT_DIFF
            ov = a_on * 0.35
            ov[eff] = ov[eff] * 0.3 + np.array([1.0, 0.1, 0.9]) * 0.7
            if has_hero:
                hm_img = Image.open(os.path.join(shot, "hero", p["frame"] + ".png")).convert("L").point(lambda v: 255 if v > 2 else 0)
                edge = np.asarray(hm_img.filter(ImageFilter.FIND_EDGES)) > 0
                ov[edge] = [0.1, 1.0, 1.0]
            ovi = Image.fromarray((np.clip(ov, 0, 1) * 255).astype(np.uint8))
            for r, im in enumerate((off, on, ovi)):
                if crop:
                    im = im.crop(crop)
                sheet.paste(im.resize((tw, th), Image.LANCZOS), (c * tw, r * (th + label) + label))
            hc = "-" if p["hero_cov"] is None else f"{p['hero_cov']:.0%}"
            dr.text((c * tw + 4, 2), f"#{p['frame']} t={p['t']:.3f}s", fill=(230, 230, 230), font=font)
            dr.text((c * tw + 4, 15), f"экран {p['cov']:.1%} герой {hc}", fill=(200, 200, 120), font=font)
        for r, t in enumerate(("OFF", "ON", "где эффект / контур героя")):
            dr.text((4, r * (th + label) + label + 4), t, fill=(255, 255, 255), font=font)
        sheet.save(os.path.join(shot, out), quality=92)


def make_videos(ff, shot, meta):
    fps = str(meta["fps"])
    common = ["-y", "-loglevel", "error"]
    enc = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"]
    subprocess.run([ff, *common, "-framerate", fps, "-i", os.path.join(shot, "on", "%05d.jpg"),
                    "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", *enc, os.path.join(shot, "on.mp4")], check=False)
    subprocess.run([ff, *common, "-framerate", fps, "-i", os.path.join(shot, "off", "%05d.jpg"),
                    "-framerate", fps, "-i", os.path.join(shot, "on", "%05d.jpg"),
                    "-filter_complex", "[0][1]hstack,scale=trunc(iw/2)*2:trunc(ih/2)*2", *enc,
                    os.path.join(shot, "off_on.mp4")], check=False)


if __name__ == "__main__":
    sys.exit(main())
