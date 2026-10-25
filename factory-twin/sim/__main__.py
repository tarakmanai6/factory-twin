"""
Command-line runner (no database or web server needed).

    python -m sim list
    python -m sim run baseline --hours 72 --reps 5
    python -m sim compare baseline second_welder overspeed --reps 5
    python -m sim optimize baseline --budget 250
    python -m sim anomaly baseline --runs 40
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor

from .anomaly import evaluate_detectors
from .config import PRESETS, preset
from .experiments import compare, optimize, replicate, summarize


def main():
    ap = argparse.ArgumentParser(prog="python -m sim", description="Smart factory simulation (simulated data)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for name in ("run", "compare", "optimize", "anomaly"):
        p = sub.add_parser(name)
        p.add_argument("scenarios", nargs="+" if name == "compare" else 1, choices=list(PRESETS))
        p.add_argument("--hours", type=float, default=48 if name == "anomaly" else 72)
        p.add_argument("--reps", type=int, default=5)
        p.add_argument("--seed", type=int, default=1)
        p.add_argument("--workers", type=int, default=4)
        p.add_argument("--json", action="store_true", help="print the full JSON result")
        if name == "optimize":
            p.add_argument("--budget", type=float, default=250)
        if name == "anomaly":
            p.add_argument("--runs", type=int, default=40)
        if name in ("run", "compare"):
            p.add_argument("--capacity", action="store_true", help="unlimited orders (measure capacity)")
    a = ap.parse_args()

    if a.cmd == "list":
        for k, v in PRESETS.items():
            print(f"{k:24s} {v['description']}")
        return

    with ProcessPoolExecutor(a.workers) as ex:
        if a.cmd == "run":
            runs = replicate(preset(a.scenarios[0]), a.reps, a.hours, base_seed=a.seed, saturated=a.capacity, executor=ex)
            s = summarize(runs)
            if a.json:
                print(json.dumps(s, indent=2, default=str)); return
            for k in ("throughput_per_h", "lead_time_mean_min", "wip_avg", "energy_per_part_kwh", "line_availability", "failures"):
                print(f"{k:22s} {s[k]['mean']:9.2f} ± {s[k]['ci95']:.2f}")
            print(f"{'bottleneck':22s} {s['bottleneck']}")
        elif a.cmd == "compare":
            base, *cands = a.scenarios
            r = compare(preset(base), [preset(c) for c in cands], a.reps, a.hours, base_seed=a.seed,
                        saturated=a.capacity, executor=ex)
            if a.json:
                print(json.dumps(r, indent=2, default=str)); return
            for sc in r["scenarios"][1:]:
                print(f"\n{sc['name']} vs {r['scenarios'][0]['name']}")
                for k, d in sc["vs_baseline"].items():
                    flag = "better" if d["better"] else "worse" if d["worse"] else "n.s."
                    print(f"  {k:22s} {d['diff']:+9.2f} ± {d['ci95']:.2f}  ({d['pct']:+.1f}%)  {flag}")
        elif a.cmd == "optimize":
            r = optimize(preset(a.scenarios[0]), budget_k=a.budget, reps=a.reps, hours=a.hours, base_seed=a.seed, executor=ex)
            if a.json:
                print(json.dumps(r, indent=2, default=str)); return
            print(f"capacity {r['baseline_capacity']['mean']:.2f} -> {r['final_capacity']['mean']:.2f} parts/h "
                  f"({r['total_gain']['pct']:+.1f}%) for {r['spent_k']:.0f} kEUR")
            for s in r["steps"]:
                print(f"  {s['step']}. {s['label']} ({s['cost_k']:.0f} kEUR): +{s['gain_per_h']:.2f} ± {s['ci95']:.2f} parts/h")
            print("bottleneck:", r["bottleneck_validation"])
        elif a.cmd == "anomaly":
            r = evaluate_detectors(preset(a.scenarios[0]), n_runs=a.runs, hours=a.hours, seed=a.seed, executor=ex)
            print(json.dumps(r["scores"] if not a.json else r, indent=2))


if __name__ == "__main__":
    main()
