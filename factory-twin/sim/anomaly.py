"""
Condition monitoring: detect hidden machine degradation from the data the
machines produce (per-part processing time and power draw).

Proposed detector  : self-calibrating CUSUM on standardised signals.
                     It learns each machine's normal behaviour from its first N parts,
                     then accumulates small persistent deviations, so it catches gradual
                     wear that never produces a single extreme reading.
Baseline detector  : static 3-sigma threshold (Shewhart rule) on each individual reading.

`evaluate_detectors` runs labelled experiments: a degradation of random size is
injected on a random machine at a random time (and some runs have no anomaly at all),
then both detectors are scored on recall, false alarms and detection delay.
"""
from __future__ import annotations

import math
import random
import statistics

from .config import ScenarioConfig
from .model import Factory

CHANNELS = ("proc_time", "power")


class _Calibrated:
    """Collects the first `calibration` observations per (machine, channel) to learn normal behaviour."""

    def __init__(self, calibration: int = 80, cooldown_min: float = 120):
        self.calibration = calibration
        self.cooldown = cooldown_min
        self.ref: dict[tuple, list[float]] = {}
        self.params: dict[tuple, tuple[float, float]] = {}
        self.last_alarm: dict[tuple, float] = {}
        self.alarms: list[dict] = []

    def observe(self, t: float, machine: str, channel: str, x: float) -> dict | None:
        key = (machine, channel)
        if key not in self.params:
            buf = self.ref.setdefault(key, [])
            buf.append(x)
            if len(buf) >= self.calibration:
                mu = statistics.fmean(buf)
                sd = statistics.stdev(buf) or 1e-9
                self.params[key] = (mu, sd)
            return None
        mu, sd = self.params[key]
        z = (x - mu) / sd
        fired, score = self._update(key, z)
        if fired and t - self.last_alarm.get(key, -1e18) >= self.cooldown:
            self.last_alarm[key] = t
            a = {"t": t, "machine": machine, "channel": channel, "score": round(score, 2),
                 "shift_pct": None}
            self.alarms.append(a)
            return a
        return None

    def _update(self, key, z) -> tuple[bool, float]:
        raise NotImplementedError

    def reset(self, machine: str):
        """Forget a machine's reference (e.g. after it has been repaired/recalibrated)."""
        for ch in CHANNELS:
            self.ref.pop((machine, ch), None)
            self.params.pop((machine, ch), None)


class CusumDetector(_Calibrated):
    name = "CUSUM (proposed)"

    def __init__(self, k: float = 0.5, h: float = 10.0, **kw):
        super().__init__(**kw)
        self.k, self.h = k, h
        self.s: dict[tuple, float] = {}
        self.recent: dict[tuple, list[float]] = {}

    def _update(self, key, z):
        s = max(0.0, self.s.get(key, 0.0) + z - self.k)
        r = self.recent.setdefault(key, [])
        r.append(z)
        del r[:-30]
        if s > self.h:
            self.s[key] = 0.0
            return True, s
        self.s[key] = s
        return False, s

    def reset(self, machine: str):
        super().reset(machine)
        for ch in CHANNELS:
            self.s.pop((machine, ch), None)
            self.recent.pop((machine, ch), None)

    def shift_estimate(self, machine: str, channel: str) -> float:
        """Estimated % shift of the signal over the last 30 parts."""
        key = (machine, channel)
        if key not in self.params or not self.recent.get(key):
            return 0.0
        mu, sd = self.params[key]
        z = statistics.fmean(self.recent[key])
        if channel == "proc_time":           # signal is log(processing time)
            return (math.exp(z * sd) - 1) * 100
        return z * sd / mu * 100

    def status(self) -> dict:
        out = {}
        for (m, ch), s in self.s.items():
            out.setdefault(m, {})[ch] = {"score": round(s / self.h, 3), "shift_pct": round(self.shift_estimate(m, ch), 1)}
        return out


class ThresholdDetector(_Calibrated):
    name = "3-sigma threshold (baseline)"

    def __init__(self, sigmas: float = 3.0, **kw):
        super().__init__(**kw)
        self.sigmas = sigmas

    def _update(self, key, z):
        return z > self.sigmas, z


def attach(f: Factory, *detectors) -> None:
    def on_job(machine, job, proc_norm, power_ratio):
        t = f.env.now
        for d in detectors:
            d.observe(t, machine.id, "proc_time", math.log(proc_norm))   # log: processing times are skewed
            d.observe(t, machine.id, "power", power_ratio)
    f.job_listeners.append(on_job)


# --------------------------------------------------------------------------- #
# Labelled evaluation
# --------------------------------------------------------------------------- #
def _one_run(cfg_dict: dict, seed: int, hours: float, inject: dict | None) -> dict:
    cfg = ScenarioConfig.model_validate(cfg_dict)
    f = Factory(cfg, seed=seed, sample_interval=60)
    dets = [CusumDetector(), ThresholdDetector()]
    attach(f, *dets)
    if inject:
        f.run(inject["onset_h"] * 60)
        m = f.machine(inject["machine"])
        m.set_degradation(**{inject["mode"]: inject["magnitude"]})
    f.run(hours * 60)
    return {"seed": seed, "inject": inject,
            "alarms": {d.name: d.alarms for d in dets}}


def score(runs: list[dict], hours: float, n_machines: int) -> dict:
    out = {}
    names = list(runs[0]["alarms"])
    for name in names:
        detected, delays, false_alarms, true_alarms = 0, [], 0, 0
        n_anom = 0
        for r in runs:
            inj = r["inject"]
            alarms = r["alarms"][name]
            if inj:
                n_anom += 1
                onset = inj["onset_h"] * 60
                channel = "proc_time" if inj["mode"] == "slowdown" else "power"
                hits = [a for a in alarms if a["machine"] == inj["machine"] and a["t"] >= onset
                        and a["channel"] == channel]
                if hits:
                    detected += 1
                    delays.append((hits[0]["t"] - onset) / 60)
                true_alarms += len(hits)
                false_alarms += len(alarms) - len(hits)
            else:
                false_alarms += len(alarms)
        total_alarms = true_alarms + false_alarms
        line_days = len(runs) * hours / 24
        out[name] = {
            "recall": detected / n_anom if n_anom else 0.0,
            "precision": true_alarms / total_alarms if total_alarms else 0.0,
            "false_alarms_per_day": false_alarms / line_days,
            "median_delay_h": statistics.median(delays) if delays else None,
            "mean_delay_h": statistics.fmean(delays) if delays else None,
            "detected": detected, "anomalies": n_anom, "runs": len(runs),
        }
    return out


def plan_evaluation(cfg: ScenarioConfig, n_runs: int = 24, hours: float = 48, seed: int = 100,
                    control_share: float = 0.25) -> list[tuple]:
    rng = random.Random(seed)
    machine_ids = [f"{s.id}{k + 1}" for s in cfg.stations for k in range(s.machines)]
    plans = []
    for i in range(n_runs):
        if i < round(n_runs * control_share):
            inject = None
        else:
            mode = rng.choice(["slowdown", "power"])
            inject = {
                "machine": rng.choice(machine_ids),
                "mode": mode,
                "magnitude": round(rng.uniform(0.08, 0.25) if mode == "slowdown" else rng.uniform(0.05, 0.15), 3),
                "onset_h": round(rng.uniform(hours * 0.3, hours * 0.6), 2),
            }
        plans.append((cfg.model_dump(), seed + i, hours, inject))
    return plans


def evaluate_detectors(cfg: ScenarioConfig, n_runs: int = 24, hours: float = 48, seed: int = 100,
                       executor=None) -> dict:
    plans = plan_evaluation(cfg, n_runs, hours, seed)
    mapper = executor.map if executor else map
    runs = list(mapper(_one_run, *zip(*plans)))
    n_machines = sum(s.machines for s in cfg.stations)
    return {
        "scores": score(runs, hours, n_machines),
        "cases": [{"seed": r["seed"], "inject": r["inject"],
                   "first_alarm": {name: _first_hit(r, name) for name in r["alarms"]},
                   "alarms": {name: len(a) for name, a in r["alarms"].items()}} for r in runs],
        "settings": {"runs": n_runs, "hours": hours, "seed": seed,
                     "cusum": {"k": 0.5, "h": 10.0, "calibration_parts": 80},
                     "threshold": {"sigmas": 3.0, "calibration_parts": 80}},
    }


def _first_hit(r, name):
    inj = r["inject"]
    if not inj:
        return None
    ch = "proc_time" if inj["mode"] == "slowdown" else "power"
    hits = [a["t"] for a in r["alarms"][name]
            if a["machine"] == inj["machine"] and a["channel"] == ch and a["t"] >= inj["onset_h"] * 60]
    return round((hits[0] - inj["onset_h"] * 60) / 60, 2) if hits else None


