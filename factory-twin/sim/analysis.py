"""
Bottleneck detection and statistics helpers.

Bottleneck detection uses the *active period method* (Roser, Nakano & Tanaka, 2001-2002):
a machine is "active" while running, failed or in maintenance, and inactive while
starved, blocked or stopped. At any instant, the machine with the longest
uninterrupted active period is the momentary bottleneck; the share of time each
machine is the momentary bottleneck shows how much it constrains the line.

As a naive comparison baseline we also report the classic rule of thumb
"the bottleneck is the machine with the highest utilisation".
"""
from __future__ import annotations

import math
import statistics

from .model import Factory

# two-sided 95% Student-t critical values
_T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262,
        10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110,
        18: 2.101, 19: 2.093, 20: 2.086, 25: 2.060, 30: 2.042, 40: 2.021, 60: 2.000, 120: 1.980}


def t95(df: int) -> float:
    if df <= 0:
        return float("nan")
    if df in _T95:
        return _T95[df]
    keys = sorted(_T95)
    for k in keys:
        if k > df:
            return _T95[k]
    return 1.96


def mean_ci(xs: list[float]) -> dict:
    """Mean with a 95% confidence interval half-width."""
    n = len(xs)
    if n == 0:
        return {"mean": 0.0, "ci95": 0.0, "n": 0}
    m = statistics.fmean(xs)
    if n == 1:
        return {"mean": m, "ci95": 0.0, "n": 1}
    return {"mean": m, "ci95": t95(n - 1) * statistics.stdev(xs) / math.sqrt(n), "n": n}


def paired_diff(base: list[float], cand: list[float]) -> dict:
    """Paired comparison (same seeds = common random numbers)."""
    d = [c - b for b, c in zip(base, cand)]
    s = mean_ci(d)
    bm = statistics.fmean(base) if base else 0.0
    lo, hi = s["mean"] - s["ci95"], s["mean"] + s["ci95"]
    return {"diff": s["mean"], "ci95": s["ci95"], "pct": (s["mean"] / bm * 100) if bm else 0.0,
            "significant": len(d) > 1 and (lo > 0 or hi < 0)}


def bottleneck_analysis(f: Factory, step_min: float = 1.0, window_min: float | None = None) -> dict:
    """Active-period bottleneck shares per machine and per station
    (optionally only over the last `window_min` minutes, for the live view)."""
    now, start = f.env.now, f.stats_start
    if window_min:
        start = max(start, now - window_min)
    periods = {}
    for m in f.machines:
        ps = [(max(a, start), b) for a, b in m.sm.periods_until(now) if b > start]
        periods[m.id] = ps
    ptr = {k: 0 for k in periods}
    share = {k: 0.0 for k in periods}
    samples = 0
    t = start + step_min / 2
    while t < now:
        best, best_len = None, 0.0
        for mid, ps in periods.items():
            i = ptr[mid]
            while i < len(ps) and ps[i][1] <= t:
                i += 1
            ptr[mid] = i
            if i < len(ps) and ps[i][0] <= t:
                length = ps[i][1] - ps[i][0]
                if length > best_len:
                    best, best_len = mid, length
        if best:
            share[best] += 1
        samples += 1
        t += step_min
    total = max(samples, 1)
    machine_rows = {}
    for m in f.machines:
        ps = periods[m.id]
        d = m.sm.snapshot_durations(now)
        span = sum(d.values()) or 1
        machine_rows[m.id] = {
            "station": m.station_id,
            "bottleneck_share": share[m.id] / total,
            "mean_active_period_min": statistics.fmean([b - a for a, b in ps]) if ps else 0.0,
            "utilization": d["running"] / span,
            "starved": d["idle"] / span,
            "blocked": d["blocked"] / span,
        }
    stations = {}
    for sid, ms in f.stations.items():
        rows = [machine_rows[m.id] for m in ms]
        stations[sid] = {
            "name": ms[0].cfg.name,
            "bottleneck_share": sum(r["bottleneck_share"] for r in rows),
            "mean_active_period_min": statistics.fmean(r["mean_active_period_min"] for r in rows),
            "utilization": statistics.fmean(r["utilization"] for r in rows),
            "starved": statistics.fmean(r["starved"] for r in rows),
            "blocked": statistics.fmean(r["blocked"] for r in rows),
        }
    return {
        "machines": machine_rows,
        "stations": stations,
        "bottleneck": max(stations, key=lambda s: stations[s]["bottleneck_share"]),
        "bottleneck_naive": max(stations, key=lambda s: stations[s]["utilization"]),
    }
