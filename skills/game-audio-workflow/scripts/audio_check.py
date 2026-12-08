#!/usr/bin/env python3
"""Замеры звука игры числами (навык game-audio-workflow, справка references/self-check.md).

Режимы:
  measure  - запись боя, дорожка по логу или один звук: LUFS, true peak, пики, срез,
             доля тишины, полосы спектра, задержка «событие -> звук» по меткам, сравнение «без / с».
  inventory - опись звуков (sounds.csv): у каждого файла есть лицензия и источник, файлы на месте.

Примеры:
  py -I audio_check.py measure out/fight.wav --kind fight --markers out/fight.wav.markers.csv --event hit
  py -I audio_check.py measure out/fight_on.wav --kind fight --markers m.csv --compare out/fight_off.wav
  py -I audio_check.py measure Assets/Audio/Sfx/axe_flesh_01.wav --kind sfx
  py -I audio_check.py inventory Assets/Audio/sounds.csv --assets Assets/Audio

Нужны: Python 3.10+, numpy, ffmpeg и ffprobe в PATH. Итог - строка AUDIO GATE PASS/FAIL и report.json.
"""
import argparse
import csv
import json
import math
import os
import re
import subprocess
import sys

import numpy as np

RATE = 48000

# Пороги по видам. LUFS - интегральная громкость (EBU R128), TP - true peak.
KINDS = {
    # микс боя целиком (запись Unity или дорожка по логу)
    "fight":    dict(lufs=(-20.0, -14.0), tp_max=-1.0, silence_max=0.10, sync_ms=17.0, sync_share=0.9),
    # исследование: музыка + окружение + шаги
    "explore":  dict(lufs=(-26.0, -18.0), tp_max=-1.0, silence_max=0.05, sync_ms=17.0, sync_share=0.9),
    # музыкальный трек отдельно (перед микшером)
    "music":    dict(lufs=(-20.0, -14.0), tp_max=-1.0, silence_max=0.02),
    # петля окружения
    "ambience": dict(lufs=(-30.0, -20.0), tp_max=-3.0, silence_max=0.0),
    # один звук-событие (удар, шаг, интерфейс)
    "sfx":      dict(tp_max=-1.0, lead_ms_max=10.0, tail_ms_max=60.0),
}
SILENCE_DBFS = -60.0           # окно 100 мс тише этого = тишина
CLIP_LEVEL = 0.999
BANDS = [("sub<60", 20, 60), ("low60-250", 60, 250), ("lowmid250-2k", 250, 2000),
         ("presence2k-6k", 2000, 6000), ("air6k+", 6000, 20000)]


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def probe_channels(path):
    r = run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
             "stream=channels", "-of", "csv=p=0", path])
    try:
        return max(1, int(r.stdout.strip().splitlines()[0]))
    except (ValueError, IndexError):
        sys.exit(f"не удалось прочитать звук: {path}\n{r.stderr}")


def decode(path):
    ch = min(2, probe_channels(path))
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-acodec", "pcm_f32le",
                        "-ac", str(ch), "-ar", str(RATE), "-"], capture_output=True)
    if r.returncode != 0:
        sys.exit(f"ffmpeg не прочитал {path}: {r.stderr.decode(errors='replace')}")
    x = np.frombuffer(r.stdout, dtype=np.float32).reshape(-1, ch)
    return x


def ebur128(path):
    r = run(["ffmpeg", "-nostats", "-hide_banner", "-i", path, "-filter_complex",
             "ebur128=peak=true", "-f", "null", "-"])
    err = r.stderr
    out = {}
    m = re.findall(r"I:\s*(-?[\d.]+|-inf)\s*LUFS", err)
    if m:
        v = m[-1]
        out["lufs_i"] = None if v == "-inf" else float(v)
    m = re.search(r"LRA:\s*(-?[\d.]+)\s*LU", err)
    if m:
        out["lra"] = float(m.group(1))
    m = re.search(r"True peak:\s*\n\s*Peak:\s*(-?[\d.]+|-inf)", err)
    if m:
        out["true_peak_dbtp"] = None if m.group(1) == "-inf" else float(m.group(1))
    st = [float(v) for v in re.findall(r"S:\s*(-?[\d.]+)\s", err)]
    st = [v for v in st if v > -120]
    if st:
        out["short_term_max"] = max(st)
    return out


def db(v):
    return 20 * math.log10(max(float(v), 1e-12))


def envelope_ms(mono, ms=1.0):
    hop = int(RATE * ms / 1000)
    n = len(mono) // hop
    if n == 0:
        return np.zeros(0)
    fr = mono[: n * hop].reshape(n, hop)
    return np.sqrt((fr ** 2).mean(axis=1) + 1e-20)


def bands(mono):
    seg = mono[: RATE * 120]  # первые 2 минуты хватает
    if len(seg) < 2048:
        return {}
    win = 8192
    hop = win // 2
    spec = np.zeros(win // 2 + 1)
    w = np.hanning(win)
    for s in range(0, len(seg) - win, hop):
        spec += np.abs(np.fft.rfft(seg[s: s + win] * w)) ** 2
    f = np.fft.rfftfreq(win, 1 / RATE)
    total = spec[(f >= 20) & (f < 20000)].sum() + 1e-20
    return {name: round(float(spec[(f >= lo) & (f < hi)].sum() / total), 3) for name, lo, hi in BANDS}


def read_markers(path, event, offset):
    """CSV AudioTap (t_s,name,arg,frame) или JSONL лога боя (ev, t)."""
    times = []
    if path.endswith(".jsonl"):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                e = json.loads(line)
                if e.get("ev") == event and "t" in e:
                    times.append(float(e["t"]) + offset)
    else:
        with open(path, encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row.get("name") == event:
                    times.append(float(row["t_s"]) + offset)
    times.sort()
    merged = []  # тики по нескольким целям в одном кадре = одно событие звука
    for t in times:
        if not merged or t - merged[-1] > 0.03:
            merged.append(t)
    return merged


def onset_after(env, t, pre_ms=12, win_ms=120, rise_db=8.0, floor_dbfs=-50.0):
    """Первый 1-мс кадр после t, где уровень вырос на rise_db над уровнем перед t."""
    k = int(round(t * 1000))
    if k <= 0 or k >= len(env):
        return None
    pre = env[max(0, k - pre_ms): k].mean() if k > 0 else 1e-6
    thr = max(pre * 10 ** (rise_db / 20), 10 ** (floor_dbfs / 20))
    lo = max(0, k - 5)  # звук не может прийти раньше события; 5 мс - на неточность меток
    seg = env[lo: k + win_ms]
    idx = np.nonzero(seg >= thr)[0]
    if len(idx) == 0:
        return None
    return (lo + idx[0]) / 1000.0 - t


def level_at(env, t, ms=60):
    k = int(round(t * 1000))
    seg = env[max(0, k): k + ms]
    return db(seg.max()) if len(seg) else -120.0


def measure(a):
    lim = dict(KINDS[a.kind])
    x = decode(a.file)
    mono = x.mean(axis=1)
    dur = len(x) / RATE
    rep = {"file": os.path.abspath(a.file), "kind": a.kind, "duration_s": round(dur, 3),
           "channels": x.shape[1]}
    checks = []  # (имя, ok, текст), ok=None -> WARN

    peak = float(np.abs(x).max()) if len(x) else 0.0
    clipped = int((np.abs(x) >= CLIP_LEVEL).sum())
    rep["sample_peak_dbfs"] = round(db(peak), 2)
    rep["clipped_samples"] = clipped
    rep["dc_offset"] = round(float(mono.mean()), 5) if len(mono) else 0.0
    env100 = envelope_ms(mono, 100)
    if len(env100):
        rep["silence_share"] = round(float((20 * np.log10(env100 + 1e-12) < SILENCE_DBFS).mean()), 3)
    rep["bands"] = bands(mono)

    if dur >= 0.4:
        rep.update(ebur128(a.file))
    tp = rep.get("true_peak_dbtp", rep["sample_peak_dbfs"])
    checks.append(("no_clipping", clipped == 0, f"срезанных отсчётов {clipped}"))
    checks.append(("true_peak", tp is not None and tp <= lim["tp_max"],
                   f"пик {tp} dBTP, нужно ≤ {lim['tp_max']}"))
    if abs(rep["dc_offset"]) > 0.01:
        checks.append(("dc_offset", None, f"смещение нуля {rep['dc_offset']} - убрать highpass 20 Гц"))

    if "lufs" in lim:
        lo, hi = lim["lufs"]
        v = rep.get("lufs_i")
        checks.append(("loudness", v is not None and lo <= v <= hi,
                       f"{v} LUFS, нужно {lo}…{hi}"))
    if "silence_max" in lim and "silence_share" in rep:
        checks.append(("silence_share", rep["silence_share"] <= lim["silence_max"],
                       f"тишина {rep['silence_share']:.0%}, допустимо ≤ {lim['silence_max']:.0%}"))
    if a.kind == "sfx":
        env1 = envelope_ms(mono, 1)
        thr = peak * 10 ** (-40 / 20)
        above = np.nonzero(env1 >= thr)[0]
        lead = float(above[0]) if len(above) else 0.0
        tail = float(len(env1) - 1 - above[-1]) if len(above) else 0.0
        rep["lead_silence_ms"], rep["tail_silence_ms"] = lead, tail
        checks.append(("lead_silence", lead <= lim["lead_ms_max"], f"тишина в начале {lead:.0f} мс"))
        checks.append(("tail_silence", tail <= lim["tail_ms_max"], f"тишина в конце {tail:.0f} мс"))
        rep["peak_to_rms_db"] = round(db(peak) - db(np.sqrt((mono ** 2).mean() + 1e-20)), 1)
    b = rep.get("bands", {})
    if b:
        if b.get("sub<60", 0) + b.get("low60-250", 0) > 0.75:
            checks.append(("bands", None, "больше 75% энергии ниже 250 Гц - гул, удары сливаются"))
        if b.get("air6k+", 0) > 0.25:
            checks.append(("bands", None, "больше 25% энергии выше 6 кГц - резко, шипит"))

    # синхронность событий и звука
    if a.markers:
        env1 = envelope_ms(mono, 1)
        times = read_markers(a.markers, a.event, a.offset)
        offs = [onset_after(env1, t) for t in times]
        found = [o for o in offs if o is not None]
        frame_ms = 1000.0 / a.fps
        rep["sync"] = {"events": len(times), "with_sound": len(found)}
        if found:
            arr = np.array(found) * 1000
            within = float((np.abs(arr) <= frame_ms).mean())
            rep["sync"].update(median_ms=round(float(np.median(arr)), 1),
                               p90_ms=round(float(np.percentile(arr, 90)), 1),
                               max_ms=round(float(arr.max()), 1), within_1_frame=round(within, 3))
            ok = within >= lim.get("sync_share", 0.9) and abs(float(np.median(arr))) <= lim.get("sync_ms", 17)
            checks.append(("sync", ok, f"медиана {rep['sync']['median_ms']} мс, в 1 кадр {within:.0%} "
                                       f"(кадр {frame_ms:.1f} мс)"))
        share = len(found) / max(1, len(times))
        checks.append(("events_have_sound", share >= 0.95,
                       f"у {len(found)} из {len(times)} событий «{a.event}» есть звук"))
        if a.compare:
            xo = decode(a.compare).mean(axis=1)
            env_off = envelope_ms(xo, 1)
            d = [level_at(env1, t) - level_at(env_off, t) for t in times]
            if d:
                rep["compare_hit_gain_db"] = round(float(np.median(d)), 1)
                md = float(np.median(d))
                checks.append(("compare", (md >= 10.0) or (None if md >= 6.0 else False),
                               f"в момент удара «с» громче «без» на {md:.1f} дБ (нужно ≥ 6, хорошо ≥ 10)"))

    fails = [c for c in checks if c[1] is False]
    warns = [c for c in checks if c[1] is None]
    rep["checks"] = [{"name": n, "ok": ok, "text": t} for n, ok, t in checks]
    rep["gate"] = "FAIL" if fails else "PASS"
    out = a.out or (os.path.splitext(a.file)[0] + ".audio_report.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=2)
    for n, ok, t in checks:
        tag = "OK  " if ok else ("WARN" if ok is None else "FAIL")
        print(f"{tag} {n}: {t}")
    print(f"LUFS {rep.get('lufs_i')}  TP {rep.get('true_peak_dbtp')}  пик {rep['sample_peak_dbfs']} dBFS  "
          f"LRA {rep.get('lra')}  полосы {rep.get('bands')}")
    print(f"AUDIO GATE {rep['gate']} ({len(checks) - len(fails) - len(warns)}/{len(checks)}, WARN {len(warns)}) -> {out}")
    return 0 if not fails else 1


ALLOWED = {"CC0", "CC-BY-4.0", "CC-BY-3.0", "own-synth", "own-record", "elevenlabs-approved"}
TEMP_OK = {"CC-BY-NC-4.0", "CC-BY-NC-3.0"}  # правило: можно до выпуска в Steam, потом заменить
BY = {"CC-BY-4.0", "CC-BY-3.0"} | TEMP_OK
AUDIO_EXT = {".wav", ".ogg", ".mp3", ".flac", ".aif", ".aiff"}


def inventory(a):
    rows = []
    with open(a.csv, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    need = ["file", "event", "license", "source_url", "author", "checked"]
    problems = []
    if rows:
        miss = [c for c in need if c not in rows[0]]
        if miss:
            sys.exit(f"в описи нет колонок: {miss}; нужны {need}")
    listed = set()
    temp = []
    base = a.assets or os.path.dirname(os.path.abspath(a.csv))
    for i, r in enumerate(rows, 2):
        f = r["file"].replace("\\", "/")
        listed.add(os.path.normcase(os.path.normpath(os.path.join(base, f))))
        lic = r["license"].strip()
        if lic in TEMP_OK:
            temp.append(f)
        elif lic not in ALLOWED:
            problems.append(f"строка {i} {f}: лицензия «{lic}» не из {sorted(ALLOWED | TEMP_OK)}")
        if (lic == "CC0" or lic in BY) and not r["source_url"].strip().startswith("http"):
            problems.append(f"строка {i} {f}: нет ссылки на страницу звука")
        if lic in BY and not r["author"].strip():
            problems.append(f"строка {i} {f}: CC BY без автора - строку об авторе в титры не собрать")
        if not r["checked"].strip():
            problems.append(f"строка {i} {f}: нет даты проверки лицензии")
        if not os.path.exists(os.path.join(base, f)):
            problems.append(f"строка {i} {f}: файла нет")
    unlisted = []
    for root, _, files in os.walk(base):
        for fn in files:
            if os.path.splitext(fn)[1].lower() in AUDIO_EXT:
                p = os.path.normcase(os.path.normpath(os.path.join(root, fn)))
                if p not in listed:
                    unlisted.append(os.path.relpath(os.path.join(root, fn), base))
    for u in unlisted:
        problems.append(f"файл не в описи: {u}")
    by = {}
    for r in rows:
        by[r["license"].strip()] = by.get(r["license"].strip(), 0) + 1
    credits = sorted({f"{r['author'].strip()} ({r['source_url'].strip()})"
                      for r in rows if r["license"].strip() in BY})
    for p in problems:
        print("FAIL", p)
    for t in temp:
        print("WARN некоммерческая лицензия - заменить до выпуска в Steam:", t)
    print("лицензии:", by)
    if credits:
        print("в титры и описание видео (CC BY / CC BY-NC):")
        for c in credits:
            print("  ", c)
    print(f"INVENTORY {'PASS' if not problems else 'FAIL'}: строк {len(rows)}, проблем {len(problems)}")
    return 0 if not problems else 1


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure")
    m.add_argument("file")
    m.add_argument("--kind", choices=sorted(KINDS), default="fight")
    m.add_argument("--markers", help="CSV меток AudioTap или JSONL лога боя")
    m.add_argument("--event", default="hit", help="имя метки / ev в логе")
    m.add_argument("--offset", type=float, default=0.0, help="сдвиг меток, с (лог -> WAV)")
    m.add_argument("--fps", type=float, default=60.0)
    m.add_argument("--compare", help="та же запись без звука событий (тумблер выкл.)")
    m.add_argument("--out")
    i = sub.add_parser("inventory")
    i.add_argument("csv")
    i.add_argument("--assets", help="папка со звуками (по умолчанию - папка описи)")
    a = p.parse_args()
    sys.exit(measure(a) if a.cmd == "measure" else inventory(a))


if __name__ == "__main__":
    main()
