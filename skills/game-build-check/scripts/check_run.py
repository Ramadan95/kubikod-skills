"""check_run.py - разбор проверочного прогона игры (навык game-build-check).

  py -I check_run.py <папка прогона или run.jsonl> [--stages boot,menu,level_loaded,fight,victory]
                     [--expect "bot=full"] [--targets targets.json] [--out check.json]

Читает run.jsonl (GameCheckLog) и player.log рядом. Печатает GAME GATE PASS/FAIL и числа.
FAIL: нет meta или end; итог не pass; хоть одна ошибка или исключение (в run.jsonl или в player.log);
не дошли до нужного этапа; шаг игры больше 34 мс при -fast/-record; замер времени кадра или загрузки хуже порога.
Пороги по умолчанию - DEFAULTS ниже (ПК уровня RTX 4070 SUPER, цель 60 к/с); свои - файлом --targets с теми же ключами.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

DEFAULTS = {
    "max_dt_ms_fast": 34.0,       # шаг игры в ускоренном прогоне (1/60 = 16.7, допускаем 1/30)
    "load_menu_s": 15.0,          # от старта процесса до меню
    "load_level_s": 10.0,         # от нажатия «играть» (этап перед level_loaded) до level_loaded
    "perf_avg_ms": 16.7,          # средний кадр: 60 к/с
    "perf_p99_ms": 25.0,          # 99-й процентиль
    "perf_low1_fps": 40.0,        # средний fps худшего 1% кадров
    "perf_hitch50": 0,            # кадров дольше 50 мс внутри окна замера
    "mem_growth_mb": 150.0,       # рост памяти процесса: меню до уровня -> меню после уровня (утечка)
}

# строки player.log, которые всегда считаются ошибкой (даже если игра не поймала их в run.jsonl)
LOG_BAD = re.compile(r"(Exception|NullReference|MissingReference|IndexOutOfRange|Shader error|"
                     r"error CS\d+|Crash!!!|The referenced script .* is missing|Assertion failed)")
LOG_IGNORE = re.compile(r"(\[GameCheck\]|Fallback handler could not load library|"
                        r"Failed to initialize Steam|d3d12: .*not supported)")


def load(path: Path):
    run = path / "run.jsonl" if path.is_dir() else path
    rows = []
    for i, line in enumerate(run.read_text(encoding="utf-8-sig").splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as e:
            rows.append({"ev": "error", "type": "BadJson", "msg": f"строка {i + 1}: {e}"})
    return run, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--stages", default="", help="этапы, до которых обязан дойти прогон, через запятую")
    ap.add_argument("--expect", default="", help="подстроки, которые обязаны быть в meta.args, через пробел")
    ap.add_argument("--targets", default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    tg = dict(DEFAULTS)
    if a.targets:
        tg.update(json.loads(Path(a.targets).read_text(encoding="utf-8")))
    run, rows = load(Path(a.path))
    checks = []

    def check(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    meta = next((r for r in rows if r.get("ev") == "meta"), None)
    end = next((r for r in reversed(rows) if r.get("ev") == "end"), None)
    check("meta", meta is not None, meta.get("args") if meta else "нет первой строки meta")
    if meta and a.expect:
        miss = [w for w in a.expect.split() if w not in meta.get("args", "")]
        check("args_as_expected", not miss, f"нет в meta: {miss}" if miss else meta["args"])
    check("end", end is not None and end.get("result") == "pass",
          f"{end.get('result')} {end.get('reason', '')}" if end else "нет строки end: игра упала или снята")

    errs = [r for r in rows if r.get("ev") == "error"]
    log_errs = []
    plog = run.parent / "player.log"
    if plog.exists():
        for ln in plog.read_text(encoding="utf-8", errors="replace").splitlines():
            if LOG_BAD.search(ln) and not LOG_IGNORE.search(ln):
                log_errs.append(ln.strip()[:200])
    check("no_errors", not errs and not log_errs,
          f"run.jsonl: {len(errs)}, player.log: {len(log_errs)}; первые: "
          + "; ".join([e.get("msg", "")[:120] for e in errs[:3]] + log_errs[:3]) if (errs or log_errs) else "0")

    stages = {}
    for r in rows:
        if r.get("ev") == "stage":
            stages.setdefault(r["name"], r)
    if a.stages:
        need = [s for s in a.stages.split(",") if s]
        miss = [s for s in need if s not in stages]
        check("stages", not miss, f"не дошли: {miss}; были: {list(stages)}" if miss else " -> ".join(need))

    args = meta.get("args", "") if meta else ""
    if end and ("fast=1" in args or "record=1" in args):
        md = end.get("max_dt_ms", 0)
        check("game_step", md <= tg["max_dt_ms_fast"], f"max_dt_ms {md} (порог {tg['max_dt_ms_fast']})")

    # загрузка
    if "menu" in stages:
        t = stages["menu"]["real"]
        check("load_menu", t <= tg["load_menu_s"], f"{t:.1f} с от старта процесса (порог {tg['load_menu_s']})")
    if "level_loaded" in stages:
        names = list(stages)
        i = names.index("level_loaded")
        if i > 0:
            prev = stages[names[i - 1]]
            dt = stages["level_loaded"]["real"] - prev["real"]
            check("load_level", dt <= tg["load_level_s"], f"{dt:.1f} с от '{names[i - 1]}' (порог {tg['load_level_s']})")

    # время кадра
    perf = [r for r in rows if r.get("ev") == "perf"]
    for p in perf:
        bad = []
        if p["avg_ms"] > tg["perf_avg_ms"]:
            bad.append(f"avg {p['avg_ms']} > {tg['perf_avg_ms']}")
        if p["p99_ms"] > tg["perf_p99_ms"]:
            bad.append(f"p99 {p['p99_ms']} > {tg['perf_p99_ms']}")
        if p["low1_fps"] < tg["perf_low1_fps"]:
            bad.append(f"1% low {p['low1_fps']} < {tg['perf_low1_fps']}")
        if p["hitch50"] > tg["perf_hitch50"]:
            bad.append(f"рывков >50 мс {p['hitch50']}")
        check(f"perf_{p['window']}", not bad,
              f"{p['res']} кадров {p['frames']}: avg {p['avg_ms']} мс, p99 {p['p99_ms']}, 1% low {p['low1_fps']} fps, "
              f"max {p['max_ms']}, gpu {p['gpu_avg_ms']}, cpu {p['cpu_main_avg_ms']}, gc {p['gc_kb_frame']} КБ/кадр"
              + (" | " + "; ".join(bad) if bad else ""))
    if "perf=" in args and "perf=-" not in args and not perf:
        check("perf_present", False, "запуск с -perf, а строки perf нет: сценарий не вызвал PerfProbe.Begin/End")

    mem = [r for r in rows if r.get("ev") == "mem"]
    if mem:
        peak = max(mem, key=lambda r: r["process_private_mb"])
        by_tag = {r["tag"]: r for r in mem}
        detail = (f"пик процесса {peak['process_private_mb']} МБ на '{peak['tag']}', unity {peak['unity_alloc_mb']} МБ, "
                  f"mono {peak['mono_used_mb']} МБ")
        if "menu" in by_tag and "menu#2" in by_tag and "record=1" not in args:   # запись держит свои буферы - утечку мерить без неё
            grow = by_tag["menu#2"]["process_private_mb"] - by_tag["menu"]["process_private_mb"]
            check("memory_leak", grow <= tg["mem_growth_mb"],
                  f"меню -> меню после уровня: +{grow:.0f} МБ (порог {tg['mem_growth_mb']}); {detail}")
        else:
            check("memory", True, detail)

    ok = all(c["ok"] for c in checks)
    for c in checks:
        print(f"{'OK  ' if c['ok'] else 'FAIL'} {c['check']}: {c['detail']}")
    print(f"GAME GATE {'PASS' if ok else 'FAIL'} ({sum(c['ok'] for c in checks)}/{len(checks)}) {run}")
    out = Path(a.out) if a.out else run.parent / "check.json"
    out.write_text(json.dumps({"pass": ok, "checks": checks, "meta": meta, "end": end, "perf": perf, "mem": mem,
                               "stages": {k: {"t": v["t"], "real": v["real"]} for k, v in stages.items()}},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
