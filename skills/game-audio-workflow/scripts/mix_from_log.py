#!/usr/bin/env python3
"""Дорожка боя по логу событий (навык game-audio-workflow, справка references/self-check.md).

Берёт лог боя JSONL из game-combat (ev, t, src, crit, ability...) и карту звуков sound_map.json,
раскладывает звуки по времени событий по тем же правилам, что SfxPlayer в игре (вариант без повтора
подряд, разброс высоты и громкости, лимит копий, минимальный интервал, приглушение фона), и пишет WAV,
метки (формат AudioTap) и cues.csv. Это слух без Unity: проверить карту звуков и микс числами
(audio_check.py) и подложить звук под запись боя.

  py -I mix_from_log.py --log out/packs_s7.jsonl --map Assets/Audio/sound_map.json --out out/mix_on.wav
  py -I mix_from_log.py ... --mute hit,swing --out out/mix_off.wav     # «без» для сравнения

Формат карты - в references/self-check.md. Нужны: Python 3.10+, numpy, ffmpeg в PATH.
"""
import argparse
import csv
import json
import os
import random
import subprocess
import sys

import numpy as np

RATE = 48000
_cache = {}


def load(path):
    if path in _cache:
        return _cache[path]
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "2", "-ar", str(RATE), "-"],
                       capture_output=True)
    if r.returncode != 0:
        sys.exit(f"не читается {path}: {r.stderr.decode(errors='replace')}")
    x = np.frombuffer(r.stdout, dtype=np.float32).reshape(-1, 2).copy()
    _cache[path] = x
    return x


def match(cond, e):
    for k, v in (cond or {}).items():
        ev = e.get(k)
        if isinstance(v, list):
            if ev not in v:
                return False
        elif isinstance(v, str) and v[:2] in (">=", "<="):
            try:
                n = float(v[2:])
                if ev is None or (v[:2] == ">=" and float(ev) < n) or (v[:2] == "<=" and float(ev) > n):
                    return False
            except ValueError:
                return False
        elif ev != v:
            return False
    return True


def pitch(x, semis):
    if abs(semis) < 1e-3:
        return x
    f = 2 ** (semis / 12)
    n = int(len(x) / f)
    src = np.arange(n) * f
    return np.stack([np.interp(src, np.arange(len(x)), x[:, c]) for c in range(2)], axis=1).astype(np.float32)


def limiter(x, thr, block=64, look=4, release_ms=80.0):
    """Простой ограничитель пиков: блоки по 64 отсчёта, взгляд вперёд 4 блока, отпускание 80 мс."""
    n = len(x) // block * block
    if n == 0:
        return x, 0.0
    pk = np.abs(x[:n]).max(axis=1).reshape(-1, block).max(axis=1)
    need = np.minimum(1.0, 0.89 * thr / np.maximum(pk, 1e-9))  # запас 1 дБ: межблочная плавность не даёт перелётов
    ahead = need.copy()
    for k in range(1, look + 1):
        ahead[:-k] = np.minimum(ahead[:-k], need[k:])
    rel = np.exp(-block / (RATE * release_ms / 1000))
    g = np.empty_like(ahead)
    cur = 1.0
    for i, v in enumerate(ahead):
        cur = v if v < cur else v + (cur - v) * rel
        g[i] = cur
    gs = np.interp(np.arange(n), np.arange(len(g)) * block, g)  # плавно между блоками, без щелчков
    y = x.copy()
    y[:n] *= gs[:, None]
    y = np.clip(y, -thr, thr)
    return y, float(-20 * np.log10(g.min()))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--log", required=True)
    p.add_argument("--map", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--time-key", default="t", help="поле времени в логе (t - игровое, rt - реальное)")
    p.add_argument("--start", type=float, default=0.0, help="сдвиг: событие с t=start ляжет в 0 с")
    p.add_argument("--tail", type=float, default=2.0)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--mute", default="", help="события без звука, через запятую (для «без / с»)")
    p.add_argument("--marker-event", default="hit")
    a = p.parse_args()

    rnd = random.Random(a.seed)
    with open(a.map, encoding="utf-8") as fh:
        smap = json.load(fh)
    root = os.path.join(os.path.dirname(os.path.abspath(a.map)), smap.get("root", "."))
    sounds, rules = smap["sounds"], smap["rules"]
    muted = {m for m in a.mute.split(",") if m}

    events = []
    with open(a.log, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                e = json.loads(line)
                if a.time_key in e:
                    events.append(e)
    events.sort(key=lambda e: e[a.time_key])
    if not events:
        sys.exit("в логе нет событий со временем")
    t_end = events[-1][a.time_key] - a.start + a.tail
    n = int(t_end * RATE)
    groups = {}  # имя группы -> буфер

    def buf(g):
        if g not in groups:
            groups[g] = np.zeros((n, 2), dtype=np.float32)
        return groups[g]

    state = {k: {"last_idx": -1, "last_t": -9.0, "voices": []} for k in sounds}
    duck_times = []
    cues, markers = [], []
    stats = {"played": 0, "rejected_interval": 0, "stolen": 0, "repeat_in_row": 0, "events": 0, "silent_events": 0}
    voice_ends = []

    for e in events:
        t = e[a.time_key] - a.start
        if t < 0:
            continue
        ev = e.get("ev")
        if ev == a.marker_event:
            markers.append((t, ev, e.get("src", ""), ""))
        plays = []
        for r in rules:
            if r.get("ev") == ev and match(r.get("if"), e):
                plays += r.get("play", [])
                if r.get("stop", True):
                    break
        if not plays:
            continue
        stats["events"] += 1
        if ev in muted:
            stats["silent_events"] += 1
            continue
        for name in plays:
            s = sounds.get(name)
            if s is None:
                sys.exit(f"правило зовёт неизвестный звук {name}")
            st = state[name]
            if (t - st["last_t"]) * 1000 < s.get("min_interval_ms", 30):
                stats["rejected_interval"] += 1
                cues.append((round(t, 4), ev, name, "", "", "", "rejected_interval"))
                continue
            files = s["files"]
            k = len(files)
            idx = 0 if k == 1 else rnd.randrange(k - 1)
            if k > 1 and st["last_idx"] >= 0 and idx >= st["last_idx"]:
                idx += 1
            if k > 1 and idx == st["last_idx"]:
                stats["repeat_in_row"] += 1
            x = load(os.path.join(root, files[idx]))
            ps = rnd.uniform(-s.get("pitch_st", 1.0), s.get("pitch_st", 1.0))
            gdb = s.get("gain_db", 0.0) + rnd.uniform(-s.get("vol_jitter_db", 1.5), s.get("vol_jitter_db", 1.5))
            y = pitch(x, ps) * (10 ** (gdb / 20))
            pan = float(s.get("pan", 0.0))
            if pan:
                ang = (pan + 1) * np.pi / 4
                y = y * np.array([np.cos(ang), np.sin(ang)], dtype=np.float32) * np.sqrt(2)
            st["voices"] = [v for v in st["voices"] if v[5][1] > t]
            status = "played"
            if len(st["voices"]) >= s.get("max_voices", 4):
                # как SfxPlayer: новый удар забирает голос самой старой копии, её хвост гаснет за 5 мс
                old = min(st["voices"], key=lambda v: v[0])
                st["voices"].remove(old)
                _, _, og, oi0, oy, ospan = old
                ospan[1] = t
                c0 = int(t * RATE)
                rem = oy[c0 - oi0:]
                c1 = min(n, c0 + len(rem))
                rem = rem[: c1 - c0]
                f = min(len(rem), int(0.005 * RATE))
                keep = np.zeros(len(rem), dtype=np.float32)
                keep[:f] = np.linspace(1, 0, f)
                groups[og][c0:c1] -= rem * (1 - keep)[:, None]
                stats["stolen"] += 1
                status = "stole_oldest"
            i0 = int(t * RATE)
            i1 = min(n, i0 + len(y))
            gname = s.get("group", "sfx")
            buf(gname)[i0:i1] += y[: i1 - i0]
            dur = len(y) / RATE
            span = [t, t + dur]
            st["voices"].append((t, t + dur, gname, i0, y, span))
            voice_ends.append(span)
            st["last_idx"], st["last_t"] = idx, t
            stats["played"] += 1
            if s.get("duck"):
                duck_times.append(t)
            cues.append((round(t, 4), ev, name, files[idx], round(ps, 2), round(gdb, 1), status))

    # постели: музыка, окружение (петли)
    for bed in smap.get("beds", []):
        x = load(os.path.join(root, bed["file"]))
        g = buf(bed.get("group", "music"))
        reps = int(np.ceil(n / len(x))) if bed.get("loop", True) else 1
        y = np.tile(x, (reps, 1))[:n] * (10 ** (bed.get("gain_db", -18) / 20))
        g[: len(y)] += y

    # приглушение фона
    dk = smap.get("duck", {})
    env = np.ones(n, dtype=np.float32)
    if duck_times and dk:
        depth = 10 ** (dk.get("db", -6) / 20)
        att, hold, rel = (int(dk.get(k, d) * RATE / 1000) for k, d in
                          (("attack_ms", 20), ("hold_ms", 350), ("release_ms", 300)))
        for t in duck_times:
            i = int(t * RATE)
            seg = np.concatenate([np.linspace(1, depth, max(1, att)), np.full(hold, depth),
                                  np.linspace(depth, 1, max(1, rel))]).astype(np.float32)
            j = min(n, i + len(seg))
            env[i:j] = np.minimum(env[i:j], seg[: j - i])
        for gname in dk.get("groups", ["music", "ambience"]):
            if gname in groups:
                groups[gname] *= env[:, None]

    mix = np.zeros((n, 2), dtype=np.float32)
    for g in groups.values():
        mix += g
    master = smap.get("master_gain_db", 0.0)
    mix *= 10 ** (master / 20)
    lim_db = smap.get("master_limit_db")  # как ограничитель на Master в Audio Mixer игры
    stats_lim = 0.0
    if lim_db is not None:
        mix, stats_lim = limiter(mix, 10 ** (lim_db / 20))

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", "-",
                        "-c:a", "pcm_f32le", a.out], input=mix.tobytes(), capture_output=True)
    if r.returncode != 0:
        sys.exit(r.stderr.decode(errors="replace"))
    with open(a.out + ".markers.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t_s", "name", "arg", "frame"])
        for t, ev, src, fr in markers:
            w.writerow([f"{t:.5f}", ev, src, fr])
    with open(os.path.splitext(a.out)[0] + ".cues.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t_s", "ev", "sound", "file", "pitch_st", "gain_db", "status"])
        w.writerows(cues)
    # наибольшее число одновременных голосов
    pts = sorted([(s, 1) for s, _ in voice_ends] + [(e, -1) for _, e in voice_ends])
    cur = peak_v = 0
    for _, d in pts:
        cur += d
        peak_v = max(peak_v, cur)
    stats["max_simultaneous"] = peak_v
    stats["duration_s"] = round(n / RATE, 2)
    stats["limiter_max_gr_db"] = round(stats_lim, 1)
    stats["peak_dbfs"] = round(float(20 * np.log10(np.abs(mix).max() + 1e-12)), 2)
    print(json.dumps(stats, ensure_ascii=False))
    print(f"-> {a.out} (+ .markers.csv, .cues.csv)")


if __name__ == "__main__":
    main()
