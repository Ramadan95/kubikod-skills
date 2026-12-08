"""Проверка лога боя (JSONL) от бота Unity.

Формат строк и смысл проверок - references/acceptance.md навыка game-combat.

Запуск:
  py combat_log_check.py run.jsonl                       # проверки + сводка
  py combat_log_check.py run.jsonl --compare run_x1.jsonl # сравнить два прогона (ускоренный и обычный)
  py combat_log_check.py run.jsonl --targets my_ttk.json  # свои цели TTK и пределы
  py combat_log_check.py run.jsonl --sample-hits 20       # моменты попаданий для кадров из записи
  py combat_log_check.py run.jsonl --out report.json      # сводка в файл

Выход: код 0 и строка "COMBAT GATE PASS (n/n)" или код 1 и "COMBAT GATE FAIL".
"""
import argparse
import json
import random
import statistics
import sys
from collections import defaultdict

# Стартовые цели (references/balance.md), расширены на ~25 % - это ворота, а не точная настройка.
DEFAULTS = {
    "ttk_s": {  # медиана времени убийства по ролям: [мин, макс]
        "swarm": [0.6, 1.5], "ranged": [0.75, 1.9], "fast": [0.75, 1.9],
        "summoner": [1.5, 3.75], "tank": [3.0, 7.5], "elite": [2.25, 17.5],
        "miniboss": [22.0, 56.0], "boss": [45.0, 150.0],
    },
    "max_attackers": {"melee": 3, "ranged": 2, "heavy": 1},
    "hitstop_ms_max": 120,
    "telegraph_ms_min": 400,
    "shake_share_max": 0.30,
    "compare_tolerance": 0.05,
    "max_dt_ms": 34.0,
}


def load(path):
    events = []
    with open(path, encoding="utf-8-sig") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError as e:
                sys.exit(f"{path}:{n}: не JSON ({e})")
    events.sort(key=lambda e: e.get("t", 0.0))
    return events


def pctl(values, q):
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, int(round(q * (len(v) - 1))))]


def summarize(ev):
    meta = next((e for e in ev if e.get("ev") == "meta"), {})
    hits = [e for e in ev if e.get("ev") == "hit"]
    hero_hits = [h for h in hits if h.get("src") == "hero"]
    swings = [e for e in ev if e.get("ev") == "swing"]
    hero_swings = [s for s in swings if s.get("src") == "hero"]
    kills = [e for e in ev if e.get("ev") == "kill"]
    t_hits = [h["t"] for h in hits] or [0.0]
    span = max(1e-6, max(t_hits) - min(t_hits))
    swings_with_hit = {h.get("swing") for h in hero_hits if not h.get("tick")}
    hit_swings = [s for s in hero_swings if s.get("swing") in swings_with_hit]
    dmg_out = sum(h.get("amount", 0) for h in hero_hits)
    dmg_in = sum(h.get("amount", 0) for h in hits if h.get("tgt") == "hero")
    by_ability = defaultdict(lambda: [0, 0.0])
    for h in hero_hits:
        a = by_ability[h.get("ability", "?")]
        a[0] += 1
        a[1] += h.get("amount", 0)
    kills_by_role = defaultdict(int)
    for k in kills:
        kills_by_role[k.get("role", "?")] += 1
    return {
        "meta": meta,
        "combat_span_s": round(span, 2),
        "hero_swings": len(hero_swings),
        "hero_hits": len(hero_hits),
        "swing_hit_rate": round(len(hit_swings) / len(hero_swings), 3) if hero_swings else None,
        "kills": len(kills),
        "kills_by_role": dict(kills_by_role),
        "hero_damage": round(dmg_out, 1),
        "hero_dps": round(dmg_out / span, 1),
        "incoming_dps": round(dmg_in / span, 1),
        "hits_by_ability": {k: {"hits": v[0], "damage": round(v[1], 1)} for k, v in by_ability.items()},
    }


def check(ev, cfg):
    results = []  # (имя, статус PASS/FAIL/SKIP, подробности)
    meta = dict(next((e for e in ev if e.get("ev") == "meta"), {}))
    end = next((e for e in ev if e.get("ev") == "end"), {})
    if "max_dt_ms" in end:  # наибольший шаг известен только в конце прогона
        meta["max_dt_ms"] = end["max_dt_ms"]
    frame_s = meta.get("max_dt_ms", 1000.0 / meta.get("fps", 60)) / 1000.0
    eps = frame_s + 1e-4

    def add(name, ok, detail, skip=False):
        results.append((name, "SKIP" if skip else ("PASS" if ok else "FAIL"), detail))

    # 0. Шаг игрового времени: иначе активные кадры проскакивают
    if "max_dt_ms" in meta:
        add("game_step", meta["max_dt_ms"] <= cfg["max_dt_ms"],
            f"макс. шаг кадра {meta['max_dt_ms']} мс (нужно <= {cfg['max_dt_ms']})")
    else:
        add("game_step", True, "в meta нет max_dt_ms", skip=True)

    # 1. Ошибки и исключения
    errors = [e for e in ev if e.get("ev") == "error"]
    add("no_errors", not errors, f"ошибок {len(errors)}" + (f": {errors[0].get('msg', '')[:120]}" if errors else ""))

    # 2. Попадания только внутри окна хитбокса своего удара
    windows = defaultdict(list)
    open_on = {}
    for e in ev:
        if e.get("ev") == "hitbox_on":
            open_on[e["swing"]] = e["t"]
        elif e.get("ev") == "hitbox_off" and e.get("swing") in open_on:
            windows[e["swing"]].append((open_on.pop(e["swing"]), e["t"]))
    for sw, t0 in open_on.items():
        windows[sw].append((t0, float("inf")))
    hits = [e for e in ev if e.get("ev") == "hit"]
    swing_hits = [h for h in hits if h.get("swing") is not None]
    outside = [h for h in swing_hits
               if not any(a - eps <= h["t"] <= b + eps for a, b in windows.get(h["swing"], []))]
    add("hits_in_hitbox_window", not outside,
        f"вне окна {len(outside)} из {len(swing_hits)}" + (f", первый swing={outside[0]['swing']} t={outside[0]['t']}" if outside else ""))

    # 3. Один удар - одно попадание по цели
    per = defaultdict(int)
    for h in swing_hits:
        if not h.get("tick"):
            per[(h["swing"], h.get("tgt"))] += 1
    dup = {k: v for k, v in per.items() if v > 1}
    add("one_hit_per_target_per_swing", not dup,
        f"повторов {len(dup)}" + (f", пример swing={next(iter(dup))[0]} цель={next(iter(dup))[1]}" if dup else ""))

    # 4. Тики (вихрь) не чаще своего интервала
    last = {}
    bad_ticks = 0
    for h in hits:
        if h.get("tick") and h.get("tick_ms"):
            key = (h.get("src"), h.get("ability"), h.get("tgt"))
            if key in last and (h["t"] - last[key]) * 1000 < h["tick_ms"] - eps * 1000:
                bad_ticks += 1
            last[key] = h["t"]
    n_ticks = sum(1 for h in hits if h.get("tick"))
    add("tick_interval", bad_ticks == 0, f"частых тиков {bad_ticks} из {n_ticks}", skip=n_ticks == 0)

    # 5. Остановка кадра в пределах
    hs = [h.get("hitstop_ms", 0) for h in hits]
    too_long = [x for x in hs if x > cfg["hitstop_ms_max"] or x < 0]
    add("hitstop_range", not too_long, f"макс {max(hs) if hs else 0} мс, вне 0..{cfg['hitstop_ms_max']}: {len(too_long)}")

    # 6. Время убийства по ролям
    first_hit = {}
    for h in hits:
        if h.get("src") == "hero" and h.get("amount", 0) > 0:
            first_hit.setdefault(h.get("tgt"), h["t"])
    ttk = defaultdict(list)
    for k in (e for e in ev if e.get("ev") == "kill"):
        if k.get("id") in first_hit:
            ttk[k.get("role", "?")].append(k["t"] - first_hit[k["id"]])
    if not ttk:
        add("ttk_by_role", True, "убийств нет", skip=True)
    for role, vals in sorted(ttk.items()):
        med = statistics.median(vals)
        rng = cfg["ttk_s"].get(role)
        if rng is None:
            add(f"ttk_{role}", True, f"медиана {med:.2f} с (n={len(vals)}), цели нет", skip=True)
        else:
            add(f"ttk_{role}", rng[0] <= med <= rng[1], f"медиана {med:.2f} с (n={len(vals)}), цель {rng[0]}-{rng[1]}")

    # 7. Лимит одновременно атакующих
    active = defaultdict(set)
    peak = defaultdict(int)
    start_kind = {}
    for e in ev:
        if e.get("ev") == "enemy_attack_start":
            kind = e.get("kind", "melee")
            start_kind[e["swing"]] = kind
            active[kind].add(e["swing"])
            peak[kind] = max(peak[kind], len(active[kind]))
        elif e.get("ev") == "enemy_attack_end" and e.get("swing") in start_kind:
            active[start_kind[e["swing"]]].discard(e["swing"])
    if not start_kind:
        add("attackers_limit", True, "атак врагов нет", skip=True)
    for kind, lim in cfg["max_attackers"].items():
        if kind in peak:
            add(f"attackers_{kind}", peak[kind] <= lim, f"пик {peak[kind]}, предел {lim}")

    # 8. Телеграфы: не короче минимума и урон в кадр конца заливки
    first_on = {}
    for e in ev:
        if e.get("ev") == "hitbox_on":
            first_on.setdefault(e["swing"], e["t"])
    short, drift = [], []
    starts = [e for e in ev if e.get("ev") == "enemy_attack_start"]
    for s in starts:
        tm = s.get("telegraph_ms", 0)
        if tm < cfg["telegraph_ms_min"]:
            short.append(s)
        if s["swing"] in first_on:
            real = (first_on[s["swing"]] - s["t"]) * 1000
            if abs(real - tm) > eps * 1000:
                drift.append((s.get("attack"), tm, round(real)))
    if starts:
        add("telegraph_min", not short, f"короче {cfg['telegraph_ms_min']} мс: {len(short)} из {len(starts)}")
        add("telegraph_honest", not drift,
            f"урон не в конец заливки: {len(drift)}" + (f", пример {drift[0][0]}: обещано {drift[0][1]} мс, было {drift[0][2]}" if drift else ""))

    # 9. Неуязвимость рывка
    inv = [(e["inv_start"], e["inv_end"]) for e in ev if e.get("ev") == "dodge" and "inv_start" in e]
    leaked = [h for h in hits if h.get("tgt") == "hero" and h.get("amount", 0) > 0
              and any(a <= h["t"] <= b for a, b in inv)]
    add("dodge_iframes", not leaked, f"урон в неуязвимости: {len(leaked)} (рывков {len(inv)})", skip=not inv)

    # 10. Застрявшие враги
    stuck = [e for e in ev if e.get("ev") == "stuck"]
    add("no_stuck_enemies", not stuck, f"застреваний {len(stuck)}")

    # 11. Задержка ввода
    inputs = {e["input_id"]: e["t"] for e in ev if e.get("ev") == "input" and "input_id" in e}
    lat = [(s["t"] - inputs[s["input_id"]]) * 1000 for s in ev
           if s.get("ev") == "swing" and s.get("input_id") in inputs and not s.get("buffered")]
    if lat:
        p95 = pctl(lat, 0.95)
        add("input_latency", p95 <= eps * 1000, f"p95 {p95:.0f} мс (нужно <= 1 кадр, {eps * 1000:.0f} мс), n={len(lat)}")
    else:
        add("input_latency", True, "нет пар input/swing", skip=True)

    # 12. Доля времени с тряской
    shakes = [e for e in ev if e.get("ev") == "shake"]
    if shakes and hits:
        span = max(1e-6, max(h["t"] for h in hits) - min(h["t"] for h in hits))
        share = sum(s.get("dur_ms", 0) for s in shakes) / 1000 / span
        add("shake_share", share <= cfg["shake_share_max"], f"тряска {share:.0%} времени боя (предел {cfg['shake_share_max']:.0%})")
    else:
        add("shake_share", True, "тряски нет в логе", skip=True)

    return results


def compare(a, b, tol):
    sa, sb = summarize(a), summarize(b)
    rows = []
    for key in ("hero_hits", "kills", "hero_damage"):
        va, vb = sa[key], sb[key]
        d = abs(va - vb) / max(1e-6, max(va, vb))
        rows.append((f"compare_{key}", "PASS" if d <= tol else "FAIL", f"{va} против {vb}, разница {d:.1%} (допуск {tol:.0%})"))
    return rows


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Проверка лога боя game-combat")
    ap.add_argument("log")
    ap.add_argument("--compare")
    ap.add_argument("--targets", help="JSON с заменой целей (ключи как в DEFAULTS)")
    ap.add_argument("--sample-hits", type=int, default=0)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out")
    args = ap.parse_args()

    cfg = json.loads(json.dumps(DEFAULTS))
    if args.targets:
        with open(args.targets, encoding="utf-8") as f:
            for k, v in json.load(f).items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v

    ev = load(args.log)
    results = check(ev, cfg)
    if args.compare:
        results += compare(ev, load(args.compare), cfg["compare_tolerance"])
    summary = summarize(ev)

    print("Сводка:")
    for k, v in summary.items():
        if k != "meta":
            print(f"  {k}: {v}")
    print(f"  meta: {summary['meta']}")
    print("Проверки:")
    for name, status, detail in results:
        print(f"  [{status}] {name}: {detail}")

    if args.sample_hits:
        hero_hits = [e for e in ev if e.get("ev") == "hit" and e.get("src") == "hero"]
        random.Random(args.seed).shuffle(hero_hits)
        pick = sorted(hero_hits[:args.sample_hits], key=lambda e: e["t"])
        print(f"Попадания для кадров из записи ({len(pick)}): t - игровое время, frame - кадр записи, если есть в логе")
        for h in pick:
            print(f"  t={h['t']:.3f} frame={h.get('frame', '-')} {h.get('ability')} -> {h.get('tgt')} {h.get('amount')}{' крит' if h.get('crit') else ''}")

    counted = [r for r in results if r[1] != "SKIP"]
    passed = sum(1 for r in counted if r[1] == "PASS")
    ok = passed == len(counted)
    print(f"COMBAT GATE {'PASS' if ok else 'FAIL'} ({passed}/{len(counted)})")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({"pass": ok, "summary": summary,
                       "checks": [{"name": n, "status": s, "detail": d} for n, s, d in results]},
                      f, ensure_ascii=False, indent=2)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
