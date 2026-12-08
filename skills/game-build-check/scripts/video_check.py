"""video_check.py - проверка записи игры перед сдачей (навык game-build-check).

  py -I video_check.py <capture.mp4 или папка записи> [--res 2560x1440] [--fps 60]
                       [--combatlog packs_s7.jsonl] [--sheet]

Проверяет:
  format  - размер кадра и частота как заказано (2560x1440, 60 к/с);
  game_dt - в frames.csv рядом шаг игрового времени ровно 1/60 на кадр (нет пропусков и скачков);
  freeze  - картинка не стоит 3-29 кадров подряд (50-480 мс) посреди движения: так выглядит рывок игры
            (код на реальном времени, подвисший кадр). Остановки кадра от удара (hitstop) не считаются,
            если дан --combatlog с полями frame и hitstop_ms. Стоп-кадры от 30 кадров - WARN со временем:
            меню, пауза или зависание - решают глазами по листу;
  black   - нет чёрных кусков дольше 1 с (затемнение по умолчанию, камера не нашлась).
--sheet собирает sheet.jpg: 32 кадра равномерно по записи - смотреть глазами.
Итог: REC GATE PASS/FAIL, report в video_check.json рядом с записью.
"""
import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
KNOWN = Path(__file__).resolve().parent  # ffmpeg.exe и ffprobe.exe можно положить рядом со скриптом, иначе берутся из PATH
FF = str(KNOWN / "ffmpeg.exe") if (KNOWN / "ffmpeg.exe").exists() else "ffmpeg"
FP = str(KNOWN / "ffprobe.exe") if (KNOWN / "ffprobe.exe").exists() else "ffprobe"
W, H = 320, 180
STILL_PX = 3      # кадр «стоит», если изменилось не больше 3 точек из 57600 (|разница| > 6)
MOVING_PX = 30    # «движение вокруг»: в среднем меняется 30+ точек на кадр


def probe(f: Path):
    o = subprocess.run([FP, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                        "stream=width,height,r_frame_rate,nb_read_packets:format=duration", "-of", "json", str(f)],
                       capture_output=True, text=True).stdout
    j = json.loads(o)
    s = j["streams"][0]
    a, b = s["r_frame_rate"].split("/")
    return int(s["width"]), int(s["height"]), float(a) / float(b), int(s["nb_read_packets"]), float(j["format"]["duration"])


def hitstop_frames(path):
    """Кадры, где стоит законная остановка кадра: frame .. frame + hitstop_ms*60/1000 + 1."""
    ok = set()
    if not path:
        return ok
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("ev") == "hit" and r.get("frame") is not None and r.get("hitstop_ms"):
            n = int(round(r["hitstop_ms"] * 60 / 1000)) + 2
            ok.update(range(int(r["frame"]), int(r["frame"]) + n))
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--res", default="2560x1440")
    ap.add_argument("--fps", type=float, default=60)
    ap.add_argument("--combatlog", default=None)
    ap.add_argument("--sheet", action="store_true")
    a = ap.parse_args()
    p = Path(a.path)
    mp4 = p / "capture.mp4" if p.is_dir() else p
    checks = []

    def check(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    w, h, fps, n, dur = probe(mp4)
    rw, rh = (int(x) for x in a.res.lower().split("x"))
    check("format", (w, h) == (rw, rh) and abs(fps - a.fps) < 0.01,
          f"{w}x{h} {fps:g} к/с, кадров {n}, {dur:.1f} с (нужно {rw}x{rh} {a.fps:g})")

    fcsv = mp4.parent / "frames.csv"
    if fcsv.exists():
        ts = [float(r["t"]) for r in csv.DictReader(fcsv.open(encoding="utf-8"))]
        d = np.diff(np.array(ts)) * 1000 if len(ts) > 1 else np.array([1000 / a.fps])
        bad = int(np.sum(np.abs(d - 1000 / a.fps) > 0.5))
        check("game_dt", bad == 0, f"шаг игры {d.min():.2f}-{d.max():.2f} мс, кадров не по 1/{a.fps:g}: {bad}")

    excuse = hitstop_frames(a.combatlog)
    proc = subprocess.Popen([FF, "-v", "error", "-i", str(mp4), "-vf", f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                            stdout=subprocess.PIPE)
    prev, run, i, moving = None, 0, 0, 0.0
    freezes, black_run, blacks = [], 0, []
    while True:
        buf = proc.stdout.read(W * H)
        if len(buf) < W * H:
            break
        fr = np.frombuffer(buf, np.uint8).astype(np.int16)
        if fr.mean() < 8:
            black_run += 1
        else:
            if black_run >= fps:
                blacks.append((round((i - black_run) / fps, 2), round(black_run / fps, 2)))
            black_run = 0
        if prev is not None:
            # средняя разница не годится: мелкие враги на 3440x1440 двигаются, а среднее < 0.15 - ложные рывки (проверено 08.12)
            dd = int((np.abs(fr - prev) > 6).sum())
            if dd <= STILL_PX:
                run += 1
            else:
                if run >= 2 and moving >= MOVING_PX:
                    start = i - run
                    frames = set(range(start - 1, i))
                    if not frames <= excuse:
                        freezes.append((round(start / fps, 2), run + 1))
                run = 0
                moving = 0.8 * moving + 0.2 * dd
        prev = fr
        i += 1
    proc.wait()
    if black_run >= fps:
        blacks.append((round((i - black_run) / fps, 2), round(black_run / fps, 2)))
    # рывок - короткая остановка 3-29 кадров посреди движения (FAIL); 30+ кадров - стоп-кадр: меню, пауза или зависание,
    # решают глазами по листу (WARN, в отчёт со временем)
    long_f = [f for f in freezes if 3 <= f[1] < 30]
    stills = [f for f in freezes if f[1] >= 30]
    check("freeze", not long_f, f"рывков {len(long_f)}" + (": " + ", ".join(f"{t} с ({k} к.)" for t, k in long_f[:10]) if long_f else ""))
    if stills:
        print("WARN стоп-кадры (посмотреть на листе - меню/пауза или зависание): " + ", ".join(f"{t} с ({k / fps:.1f} с)" for t, k in stills[:10]))
    check("black", not blacks, f"чёрные куски: {blacks[:5]}" if blacks else "нет")

    if a.sheet:
        step = max(dur / 32, 0.1)
        subprocess.run([FF, "-v", "error", "-y", "-i", str(mp4), "-vf", f"fps=1/{step:.3f},scale=480:-1,tile=4x8",
                        "-frames:v", "1", str(mp4.parent / "sheet.jpg")])
        print(f"лист: {mp4.parent / 'sheet.jpg'} (плитка k = {step:.1f}*k с)")

    ok = all(c["ok"] for c in checks)
    for c in checks:
        print(f"{'OK  ' if c['ok'] else 'FAIL'} {c['check']}: {c['detail']}")
    print(f"REC GATE {'PASS' if ok else 'FAIL'} {mp4}")
    (mp4.parent / "video_check.json").write_text(json.dumps({"pass": ok, "checks": checks}, ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
