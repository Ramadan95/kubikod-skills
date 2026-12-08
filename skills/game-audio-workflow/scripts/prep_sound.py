#!/usr/bin/env python3
"""Подготовка исходного звука к игре (навык game-audio-workflow, справка references/sources.md).

Обрезка тишины, срез низа, фейды, моно, выравнивание по пику или по LUFS, петля с перекрёстным
затуханием, 48 кГц 24 бит WAV. Исходник не трогается. С --inventory дописывает строку в опись.

Примеры:
  py -I prep_sound.py src/fs_412345_axe_chop.wav Assets/Audio/Sfx/axe_flesh_01.wav --mono --peak -3
  py -I prep_sound.py src/wind.ogg Assets/Audio/Amb/wind_loop.wav --lufs -24 --loop-xfade-ms 800 --no-trim
  ... --inventory Assets/Audio/sounds.csv --event axe_flesh --license CC0 \
      --source-url https://freesound.org/s/412345/ --author "ник автора"

Нужны: Python 3.10+, numpy, ffmpeg в PATH.
"""
import argparse
import csv
import datetime
import hashlib
import os
import re
import subprocess
import sys
import tempfile

import numpy as np

RATE = 48000


def decode(path, hp):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                        "stream=channels", "-of", "csv=p=0", path], capture_output=True, text=True)
    ch = min(2, max(1, int((r.stdout.strip() or "1").splitlines()[0])))
    af = ["-af", f"highpass=f={hp}"] if hp > 0 else []
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, *af, "-f", "f32le", "-ac", str(ch),
                        "-ar", str(RATE), "-"], capture_output=True)
    if r.returncode != 0:
        sys.exit(r.stderr.decode(errors="replace"))
    return np.frombuffer(r.stdout, dtype=np.float32).reshape(-1, ch).copy()


def encode(x, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", str(x.shape[1]),
                        "-i", "-", "-c:a", "pcm_s24le", path], input=x.astype(np.float32).tobytes(),
                       capture_output=True)
    if r.returncode != 0:
        sys.exit(r.stderr.decode(errors="replace"))


def lufs(x):
    if len(x) < RATE * 0.4:
        return None
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.wav")
        encode(x, p)
        r = subprocess.run(["ffmpeg", "-nostats", "-hide_banner", "-i", p, "-filter_complex", "ebur128",
                            "-f", "null", "-"], capture_output=True, text=True, errors="replace")
    m = re.findall(r"I:\s*(-?[\d.]+)\s*LUFS", r.stderr)
    return float(m[-1]) if m else None


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:16]


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("src")
    p.add_argument("dst")
    p.add_argument("--mono", action="store_true", help="3D-звуки и удары - моно")
    p.add_argument("--hp", type=float, default=30.0, help="срез низа, Гц (0 - выкл.)")
    p.add_argument("--no-trim", action="store_true")
    p.add_argument("--trim-db", type=float, default=-50.0, help="порог тишины от пика, дБ")
    p.add_argument("--pre-ms", type=float, default=2.0, help="запас перед началом, мс")
    p.add_argument("--start", type=float, help="вырезать с, с (до обрезки тишины)")
    p.add_argument("--end", type=float, help="вырезать по, с")
    p.add_argument("--fade-in-ms", type=float, default=1.0)
    p.add_argument("--fade-out-ms", type=float, default=30.0)
    p.add_argument("--max-len", type=float, help="обрезать до, с (с фейдом)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--peak", type=float, help="пик, dBFS (удары -1…-3, шаги -6…-10)")
    g.add_argument("--lufs", type=float, help="громкость, LUFS (петли и музыка; от 0.4 с)")
    p.add_argument("--loop-xfade-ms", type=float, default=0.0, help="петля: хвост плавно в начало")
    p.add_argument("--inventory")
    p.add_argument("--event", default="")
    p.add_argument("--license", default="")
    p.add_argument("--source-url", default="")
    p.add_argument("--author", default="")
    p.add_argument("--note", default="")
    a = p.parse_args()

    x = decode(a.src, a.hp)
    edits = [f"hp{a.hp:g}"] if a.hp > 0 else []
    if a.start is not None or a.end is not None:
        s = int((a.start or 0) * RATE)
        e = int(a.end * RATE) if a.end else len(x)
        x = x[s:e]
        edits.append(f"cut{a.start or 0:g}-{a.end or 'end'}")
    if a.mono and x.shape[1] > 1:
        x = x.mean(axis=1, keepdims=True)
        edits.append("mono")
    x -= x.mean(axis=0, keepdims=True)
    peak = float(np.abs(x).max()) or 1e-9
    if not a.no_trim:
        lvl = np.abs(x).max(axis=1)
        idx = np.nonzero(lvl >= peak * 10 ** (a.trim_db / 20))[0]
        if len(idx):
            s = max(0, idx[0] - int(a.pre_ms * RATE / 1000))
            e = min(len(x), idx[-1] + int(0.005 * RATE))
            x = x[s:e]
            edits.append(f"trim{a.trim_db:g}dB")
    if a.max_len and len(x) > a.max_len * RATE:
        x = x[: int(a.max_len * RATE)]
        edits.append(f"len{a.max_len:g}")
    if a.loop_xfade_ms > 0:
        n = int(a.loop_xfade_ms * RATE / 1000)
        if len(x) > 3 * n:
            w = np.sin(np.linspace(0, np.pi / 2, n))[:, None]
            head = x[:n].copy()
            x = x[n:].copy()
            x[-n:] = x[-n:] * np.cos(np.linspace(0, np.pi / 2, n))[:, None] + head * w
            edits.append(f"loop{a.loop_xfade_ms:g}ms")
    else:
        fi = int(a.fade_in_ms * RATE / 1000)
        fo = int(a.fade_out_ms * RATE / 1000)
        if fi > 0 and len(x) > fi:
            x[:fi] *= np.linspace(0, 1, fi)[:, None]
        if fo > 0 and len(x) > fo:
            x[-fo:] *= (np.cos(np.linspace(0, np.pi, fo)) * 0.5 + 0.5)[:, None]
        edits.append(f"fade{a.fade_in_ms:g}/{a.fade_out_ms:g}")
    peak = float(np.abs(x).max()) or 1e-9
    if a.peak is not None:
        x *= 10 ** (a.peak / 20) / peak
        edits.append(f"peak{a.peak:g}")
    elif a.lufs is not None:
        cur = lufs(x)
        if cur is None:
            sys.exit("короче 0.4 с - LUFS не считается, выравнивать по --peak")
        x *= 10 ** ((a.lufs - cur) / 20)
        edits.append(f"lufs{a.lufs:g}")
        if np.abs(x).max() > 10 ** (-1 / 20):
            print("WARN: после выравнивания пик выше -1 dBFS - звук слишком пиковый для такой громкости, "
                  "опустить цель LUFS или сжать отдельно")
    if np.abs(x).max() >= 0.999:
        x *= 0.89 / np.abs(x).max()
        edits.append("safety-1dB")
    encode(x, a.dst)
    dur = len(x) / RATE
    pk = 20 * np.log10(np.abs(x).max() + 1e-12)
    print(f"{a.dst}: {dur:.3f} с, {x.shape[1]} кан., пик {pk:.1f} dBFS, LUFS {lufs(x)}; {' '.join(edits)}")

    if a.inventory:
        new = not os.path.exists(a.inventory)
        base = os.path.dirname(os.path.abspath(a.inventory))
        rel = os.path.relpath(os.path.abspath(a.dst), base).replace("\\", "/")
        with open(a.inventory, "a", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(["file", "event", "license", "source_url", "author", "checked",
                            "original", "sha_original", "sha_file", "edits", "note"])
            w.writerow([rel, a.event, a.license, a.source_url, a.author, datetime.date.today().isoformat(),
                        os.path.basename(a.src), sha(a.src), sha(a.dst), " ".join(edits), a.note])
        print(f"опись: + {rel}")


if __name__ == "__main__":
    main()
