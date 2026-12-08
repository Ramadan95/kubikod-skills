"""Базовый набор текстур эффектов без покупных паков (numpy + Pillow).

Пишет PNG в папку (по умолчанию ./FxTextures), все маски в градациях серого (в Unity: sRGB выкл.,
Alpha Source = From Gray Scale). Шумы бесшовные (повторяются по краям) - для бегущего шума и растворения.

  soft_dot.png       мягкая точка - свечение, дым, базовая частица
  spark.png          вытянутая искра с горячей серединой - Stretched Billboard
  ring.png           кольцо с мягкими краями - ударная волна, предупреждение
  ring_hard.png      кольцо с резкой кромкой - контур зоны на земле
  disc_fill.png      диск с плотным краем - заливка предупреждения (порог по радиусу в шейдере)
  slash_arc.png      маска дуги удара (UV: x - вдоль дуги, y - поперёк) для меша-дуги
  noise_fbm.png      бесшовный облачный шум - бегущий шум, растворение
  noise_cells.png    бесшовные ячейки (Вороной) - трещины, лёд, яд, энергия
  noise_streaks.png  бесшовные полосы вдоль X - ветер, следы, вихрь
  smoke_8x8.png      flipbook дыма 8x8 кадров (Texture Sheet Animation: Tiles 8x8)
  gradient_*.png     полоски 256x8 - Color over Lifetime для шейдера (белый → цвет → тёмный)

Запуск: python make_fx_textures.py [--out DIR] [--size 256] [--seed 7]
"""
import argparse
import os

import numpy as np
from PIL import Image


def save(a, path):
    Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8)).save(path)


def grid(n):
    y, x = np.mgrid[0:n, 0:n].astype(np.float32)
    return (x + 0.5) / n * 2 - 1, (y + 0.5) / n * 2 - 1


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def fbm(shape, rng, beta=3.0):
    """Бесшовный шум с наклоном спектра 1/f^beta (FFT периодичен по всем осям)."""
    freqs = np.meshgrid(*[np.fft.fftfreq(s) for s in shape], indexing="ij")
    f = np.sqrt(sum(q * q for q in freqs))
    f[(0,) * len(shape)] = 1
    spec = np.fft.fftn(rng.standard_normal(shape)) / f ** (beta / 2)
    spec[(0,) * len(shape)] = 0
    a = np.real(np.fft.ifftn(spec))
    a = (a - a.min()) / (a.max() - a.min())
    return a.astype(np.float32)


def cells(n, rng, count=24):
    pts = rng.random((count, 2)) * n
    y, x = np.mgrid[0:n, 0:n].astype(np.float32)
    d1 = np.full((n, n), 1e9, np.float32)
    d2 = np.full((n, n), 1e9, np.float32)
    for px, py in pts:
        dx = np.abs(x - px); dx = np.minimum(dx, n - dx)
        dy = np.abs(y - py); dy = np.minimum(dy, n - dy)
        d = np.sqrt(dx * dx + dy * dy)
        d2 = np.where(d < d1, d1, np.minimum(d2, d))
        d1 = np.minimum(d1, d)
    edge = d2 - d1                       # 0 на границе ячеек
    return 1 - smooth(edge / (n / count ** 0.5 * 0.25))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="FxTextures")
    ap.add_argument("--size", type=int, default=256)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    n, rng = a.size, np.random.default_rng(a.seed)
    x, y = grid(n)
    r = np.sqrt(x * x + y * y)

    save((1 - smooth(r)) ** 2, os.path.join(a.out, "soft_dot.png"))
    spark = np.exp(-(x / 0.9) ** 2 * 3) * np.exp(-(y / 0.08) ** 2)
    save(spark + 0.6 * np.exp(-(x / 0.25) ** 2 * 3) * np.exp(-(y / 0.04) ** 2), os.path.join(a.out, "spark.png"))
    save(np.exp(-((r - 0.75) / 0.08) ** 2), os.path.join(a.out, "ring.png"))
    save(smooth((0.03 - np.abs(r - 0.92)) / 0.02 + 0.5), os.path.join(a.out, "ring_hard.png"))
    save(np.where(r < 1, 0.35 + 0.65 * smooth((r - 0.6) / 0.4), 0), os.path.join(a.out, "disc_fill.png"))

    u = (x + 1) / 2; v = (y + 1) / 2
    body = (1 - smooth((u - 0.9) / 0.1)) * u ** 1.5                      # голова (u=1) яркая и резкая, хвост к u=0 длинный
    across = np.exp(-((v - 0.62) / 0.16) ** 2) + 0.5 * np.exp(-((v - 0.8) / 0.06) ** 2)  # толще к внешнему краю
    streak = np.repeat(fbm((n, n // 16), rng, beta=2.0), 16, axis=1)      # полосы вдоль дуги
    save(body * across * (0.75 + 0.25 * np.roll(streak, n // 3, axis=1)), os.path.join(a.out, "slash_arc.png"))

    save(fbm((n, n), rng), os.path.join(a.out, "noise_fbm.png"))
    save(cells(n, rng), os.path.join(a.out, "noise_cells.png"))
    st = fbm((n, n // 16), rng, beta=2.0)
    save(np.repeat(st, 16, axis=1) * 0.8 + 0.2 * fbm((n, n), rng), os.path.join(a.out, "noise_streaks.png"))

    tiles, fs = 8, max(32, n // 2)
    vol = fbm((tiles * tiles, fs, fs), rng, beta=4.6)                    # бесшовно и по времени
    fx, fy = grid(fs)
    fr = np.sqrt(fx * fx + fy * fy)
    sheet = np.zeros((fs * tiles, fs * tiles), np.float32)
    for k in range(tiles * tiles):
        t = k / (tiles * tiles - 1)
        nz = vol[k]
        nz = (nz - nz.min()) / (nz.max() - nz.min() + 1e-6)             # полный размах в каждом кадре
        radius = 0.55 + 0.4 * smooth(t * 1.6)                            # быстро раздувается, потом стоит
        rb = fr * (1 + 0.45 * (nz - 0.5))                                # клубящийся край
        mask = 1 - smooth((rb - radius * 0.3) / (radius * 0.7))
        dens = smooth((nz - 0.6 * t) / 0.45) * (0.55 + 0.45 * nz)        # объём и растворение к концу
        frame = mask * dens * (1 - 0.5 * t)
        rr, cc = divmod(k, tiles)
        sheet[rr * fs:(rr + 1) * fs, cc * fs:(cc + 1) * fs] = frame
    save(sheet, os.path.join(a.out, "smoke_8x8.png"))

    ramps = {
        "fire": [(0, (1, 1, 1)), (0.15, (1, 0.85, 0.4)), (0.5, (1, 0.35, 0.05)), (1, (0.25, 0.02, 0))],
        "frost": [(0, (1, 1, 1)), (0.2, (0.7, 0.95, 1)), (0.6, (0.2, 0.55, 1)), (1, (0.02, 0.08, 0.3))],
        "poison": [(0, (0.95, 1, 0.8)), (0.25, (0.6, 1, 0.2)), (0.6, (0.25, 0.6, 0.05)), (1, (0.05, 0.12, 0))],
        "rage": [(0, (1, 1, 1)), (0.2, (1, 0.6, 0.3)), (0.55, (0.85, 0.08, 0.05)), (1, (0.2, 0, 0))],
    }
    for name, stops in ramps.items():
        t = np.linspace(0, 1, 256)
        rgb = np.stack([np.interp(t, [s[0] for s in stops], [s[1][c] for s in stops]) for c in range(3)], -1)
        save(np.repeat(rgb[None], 8, axis=0), os.path.join(a.out, f"gradient_{name}.png"))
    print("FX TEXTURES OK", os.path.abspath(a.out))


if __name__ == "__main__":
    main()
