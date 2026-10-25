"""
Batch experiments: repeatable runs, scenario comparison and bottleneck optimisation.

* Runs are fully determined by (scenario, seed), so any result can be reproduced.
* Comparisons use common random numbers: replication i of every scenario uses seed
  base_seed + i, and every machine draws from its own random stream. Differences are
  therefore caused by the scenario change, not by luck, and are reported as paired
  differences with 95% confidence intervals.
* The optimiser measures line *capacity* (saturated mode: unlimited raw material),
  evaluates a catalogue of improvement options against the explicit baseline, and
  greedily picks the best gain per euro.
"""
from __future__ import annotations

import copy
import statistics
from concurrent.futures import Executor

from .analysis import bottleneck_analysis, mean_ci, paired_diff
from .config import ScenarioConfig
from .model import Factory

HEADLINE = {
    "throughput_per_h": ("Throughput", "parts/h", +1),
    "lead_time_mean_min": ("Lead time", "min", -1),
    "lead_time_p95_min": ("Lead time p95", "min", -1),
    "wip_avg": ("Work in progress", "parts", -1),
    "energy_per_part_kwh": ("Energy per part", "kWh", -1),
    "line_availability": ("Avg. availability", "%", +1),
    "failures": ("Breakdowns", "count", -1),
}


def run_once(cfg_dict: dict, seed: int, hours: float = 72, warmup_h: float = 8,
             saturated: bool = False, sample_interval: float = 30) -> dict:
    cfg = ScenarioConfig.model_validate(cfg_dict)
    f = Factory(cfg, seed=seed, saturated=saturated, sample_interval=sample_interval)
    f.run(warmup_h * 60)
    f.reset_stats()
    f.run((warmup_h + hours) * 60)
    k = f.kpis()
    k["line_availability"] = statistics.fmean(m["availability"] for m in k["machines"].values()) * 100
    k["failures"] = sum(m["failures"] for m in k["machines"].values())
    k["bottlenecks"] = bottleneck_analysis(f)
    k["samples"] = [{"t": s["t"], "throughput_h": s["throughput_h"], "wip": s["wip"],
                     "energy_kwh": s["energy_kwh"], "queues": s["queues"]} for s in f.samples]
    k["seed"] = seed
    return k


def _map(executor: Executor | None, fn, *iterables):
    return list(executor.map(fn, *iterables)) if executor else list(map(fn, *iterables))


def replicate(cfg: ScenarioConfig, reps: int = 5, hours: float = 72, warmup_h: float = 8,
              base_seed: int = 1, saturated: bool = False, executor: Executor | None = None) -> list[dict]:
    seeds = [base_seed + i for i in range(reps)]
    n = len(seeds)
    return _map(executor, run_once, [cfg.model_dump()] * n, seeds, [hours] * n, [warmup_h] * n, [saturated] * n)


def summarize(runs: list[dict]) -> dict:
    out = {k: mean_ci([r[k] for r in runs]) for k in HEADLINE}
    machine_ids = list(runs[0]["machines"])
    out["machines"] = {}
    for mid in machine_ids:
        rows = [r["machines"][mid] for r in runs]
        out["machines"][mid] = {
            "name": rows[0]["name"], "station": rows[0]["station"],
            "utilization": statistics.fmean(x["utilization"] for x in rows),
            "availability": statistics.fmean(x["availability"] for x in rows),
            "failures": statistics.fmean(x["failures"] for x in rows),
            "energy_kwh": statistics.fmean(x["energy_kwh"] for x in rows),
            "state_share": {s: statistics.fmean(x["state_share"][s] for x in rows) for s in rows[0]["state_share"]},
        }
    st = runs[0]["bottlenecks"]["stations"]
    out["bottlenecks"] = {sid: {
        "name": st[sid]["name"],
        "bottleneck_share": statistics.fmean(r["bottlenecks"]["stations"][sid]["bottleneck_share"] for r in runs),
        "utilization": statistics.fmean(r["bottlenecks"]["stations"][sid]["utilization"] for r in runs),
        "starved": statistics.fmean(r["bottlenecks"]["stations"][sid]["starved"] for r in runs),
        "blocked": statistics.fmean(r["bottlenecks"]["stations"][sid]["blocked"] for r in runs),
    } for sid in st}
    out["bottleneck"] = max(out["bottlenecks"], key=lambda s: out["bottlenecks"][s]["bottleneck_share"])
    out["queue_avg"] = {b: statistics.fmean(r["queue_avg"][b] for r in runs) for b in runs[0]["queue_avg"]}
    out["wait_mean_min"] = {s: statistics.fmean(r["wait_mean_min"][s] for r in runs) for s in runs[0]["wait_mean_min"]}
    return out


def compare(baseline: ScenarioConfig, candidates: list[ScenarioConfig], reps: int = 5, hours: float = 72,
            warmup_h: float = 8, base_seed: int = 1, saturated: bool = False,
            executor: Executor | None = None) -> dict:
    """Run baseline + candidates on the same seeds and report paired differences."""
    configs = [baseline] + candidates
    seeds = [base_seed + i for i in range(reps)]
    jobs = [(c.model_dump(), s) for c in configs for s in seeds]
    n = len(jobs)
    results = _map(executor, run_once, [j[0] for j in jobs], [j[1] for j in jobs],
                   [hours] * n, [warmup_h] * n, [saturated] * n)
    by_cfg = [results[i * reps:(i + 1) * reps] for i in range(len(configs))]
    base_runs = by_cfg[0]
    scenarios = []
    for cfg, runs in zip(configs, by_cfg):
        entry = {"name": cfg.name, "description": cfg.description, "summary": summarize(runs),
                 "series": runs[0]["samples"]}
        if runs is not base_runs:
            entry["vs_baseline"] = {k: {**paired_diff([b[k] for b in base_runs], [r[k] for r in runs]),
                                        "better": None}
                                    for k in HEADLINE}
            for k, (_, _, direction) in HEADLINE.items():
                d = entry["vs_baseline"][k]
                d["better"] = d["significant"] and (d["diff"] * direction > 0)
                d["worse"] = d["significant"] and (d["diff"] * direction < 0)
        scenarios.append(entry)
    return {"settings": {"reps": reps, "hours": hours, "warmup_h": warmup_h, "base_seed": base_seed,
                         "saturated": saturated, "seeds": seeds},
            "metrics": {k: {"label": v[0], "unit": v[1], "higher_is_better": v[2] > 0} for k, v in HEADLINE.items()},
            "scenarios": scenarios}


# --------------------------------------------------------------------------- #
# Bottleneck optimisation
# --------------------------------------------------------------------------- #
DEFAULT_COSTS = {          # indicative investment costs, k EUR (assumptions, editable via the API)
    "add_machine": 150,
    "speed_upgrade": 45,
    "reliability_upgrade": 35,
    "faster_repair": 15,
    "buffer_expansion": 8,
    "extra_technician": 60,
}


def improvement_options(cfg: ScenarioConfig, costs: dict | None = None) -> list[dict]:
    costs = {**DEFAULT_COSTS, **(costs or {})}
    opts = []
    for st in cfg.stations:
        opts += [
            {"key": f"add_machine:{st.id}", "station": st.id, "label": f"Add a parallel machine at {st.name}",
             "cost_k": costs["add_machine"]},
            {"key": f"speed_upgrade:{st.id}", "station": st.id,
             "label": f"Retrofit {st.name}: 10% shorter cycle time", "cost_k": costs["speed_upgrade"]},
            {"key": f"reliability_upgrade:{st.id}", "station": st.id,
             "label": f"Reliability upgrade at {st.name}: MTBF +50%", "cost_k": costs["reliability_upgrade"]},
            {"key": f"faster_repair:{st.id}", "station": st.id,
             "label": f"Spare-parts kit at {st.name}: repairs 30% faster", "cost_k": costs["faster_repair"]},
        ]
        if st.buffer_after:
            opts.append({"key": f"buffer_expansion:{st.id}", "station": st.id,
                         "label": f"Buffer after {st.name}: +5 places", "cost_k": costs["buffer_expansion"]})
    opts.append({"key": "extra_technician", "station": None, "label": "Hire one more technician",
                 "cost_k": costs["extra_technician"]})
    return opts


def apply_option(cfg: ScenarioConfig, key: str) -> ScenarioConfig:
    d = copy.deepcopy(cfg.model_dump())
    kind, _, sid = key.partition(":")
    st = next((s for s in d["stations"] if s["id"] == sid), None)
    if kind == "add_machine":
        st["machines"] += 1
    elif kind == "speed_upgrade":
        st["proc_time_min"] = round(st["proc_time_min"] * 0.9, 4)
    elif kind == "reliability_upgrade":
        st["mtbf_h"] = round(st["mtbf_h"] * 1.5, 4)
    elif kind == "faster_repair":
        st["mttr_min"] = round(st["mttr_min"] * 0.7, 4)
    elif kind == "buffer_expansion":
        st["buffer_after"] += 5
    elif kind == "extra_technician":
        d["technicians"] += 1
    else:
        raise ValueError(key)
    return ScenarioConfig.model_validate(d)


def _capacity(cfg: ScenarioConfig, seeds, hours, warmup_h, executor):
    n = len(seeds)
    runs = _map(executor, run_once, [cfg.model_dump()] * n, seeds, [hours] * n, [warmup_h] * n, [True] * n)
    return runs


def optimize(cfg: ScenarioConfig, budget_k: float = 250, reps: int = 5, hours: float = 72,
             warmup_h: float = 8, base_seed: int = 1, max_steps: int = 4, costs: dict | None = None,
             executor: Executor | None = None, progress=None) -> dict:
    """Greedy what-if search for the best capacity gain per euro under a budget."""
    seeds = [base_seed + i for i in range(reps)]
    base_runs = _capacity(cfg, seeds, hours, warmup_h, executor)
    base_tp = [r["throughput_per_h"] for r in base_runs]
    detected = summarize(base_runs)

    current, current_runs = cfg, base_runs
    spent, steps, first_round = 0.0, [], None
    for step in range(max_steps):
        options = [o for o in improvement_options(current, costs) if spent + o["cost_k"] <= budget_k]
        if not options:
            break
        cur_tp = [r["throughput_per_h"] for r in current_runs]
        evaluated = []
        for i, o in enumerate(options):
            if progress:
                progress(step, i, len(options))
            runs = _capacity(apply_option(current, o["key"]), seeds, hours, warmup_h, executor)
            d = paired_diff(cur_tp, [r["throughput_per_h"] for r in runs])
            evaluated.append({**o, "gain_per_h": d["diff"], "ci95": d["ci95"], "gain_pct": d["pct"],
                              "significant": d["significant"],
                              "gain_per_100k": d["diff"] / o["cost_k"] * 100, "_runs": runs})
        evaluated.sort(key=lambda e: e["gain_per_100k"], reverse=True)
        if first_round is None:
            first_round = [{k: v for k, v in e.items() if k != "_runs"} for e in evaluated]
        best = next((e for e in evaluated if e["significant"] and e["gain_per_h"] > 0), None)
        if best is None:
            break
        current = apply_option(current, best["key"])
        current_runs = best["_runs"]
        spent += best["cost_k"]
        steps.append({k: v for k, v in best.items() if k != "_runs"} | {
            "step": step + 1, "spent_k": spent,
            "capacity_after": mean_ci([r["throughput_per_h"] for r in current_runs]),
            "bottleneck_after": summarize(current_runs)["bottleneck"]})

    final_tp = [r["throughput_per_h"] for r in current_runs]
    # which station does a "what-if" say is the true constraint? (largest gain from adding capacity there)
    station_gain = {}
    for e in first_round or []:
        if e["station"] and e["key"].split(":")[0] in ("add_machine", "speed_upgrade"):
            station_gain[e["station"]] = max(station_gain.get(e["station"], 0), e["gain_per_h"])
    whatif_bottleneck = max(station_gain, key=station_gain.get) if station_gain else None
    return {
        "settings": {"budget_k": budget_k, "reps": reps, "hours": hours, "seeds": seeds,
                     "costs": {**DEFAULT_COSTS, **(costs or {})}},
        "baseline_capacity": mean_ci(base_tp),
        "final_capacity": mean_ci(final_tp),
        "total_gain": paired_diff(base_tp, final_tp),
        "spent_k": spent,
        "steps": steps,
        "options_first_round": first_round or [],
        "final_config": current.model_dump(),
        "bottleneck_validation": {
            "active_period_method": detected["bottleneck"],
            "naive_utilization_method": max(detected["bottlenecks"], key=lambda s: detected["bottlenecks"][s]["utilization"]),
            "what_if_ground_truth": whatif_bottleneck,
            "station_stats": detected["bottlenecks"],
        },
    }
