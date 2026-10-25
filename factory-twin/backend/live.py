"""
Live digital twin: the factory simulation advancing in (scaled) real time.

Every 250 ms of wall-clock time the simulation is advanced by `speed * 0.25`
simulated minutes, then a snapshot (machine states, buffers, KPIs, health scores,
current bottleneck) is pushed to dashboards over WebSocket. Production history,
breakdowns, operator actions and anomaly alarms are persisted to PostgreSQL.
"""
from __future__ import annotations

import asyncio
import logging
import math
import time

from sim.analysis import bottleneck_analysis
from sim.anomaly import CusumDetector
from sim.config import ScenarioConfig
from sim.model import Factory

import db

log = logging.getLogger("live")
TICK_S = 0.25
WARMUP_MIN = 360
SPEEDS = [0.5, 1, 2, 5, 10, 30, 60]          # simulated minutes per real second


class LiveTwin:
    def __init__(self, broadcast):
        self.broadcast = broadcast
        self.factory: Factory | None = None
        self.detector: CusumDetector | None = None
        self.cfg: ScenarioConfig | None = None
        self.scenario_name = ""
        self.seed = 1
        self.run_id: int | None = None
        self.speed = 2.0
        self.paused = False
        self._persisted_samples = 0
        self._pending_events: list[tuple] = []
        self._bottleneck: dict | None = None
        self._bottleneck_at = 0.0
        self._task: asyncio.Task | None = None
        self.lock = asyncio.Lock()

    # ---- lifecycle -------------------------------------------------------- #
    async def start(self, cfg: ScenarioConfig, scenario_name: str, seed: int = 1):
        async with self.lock:
            await self._close_run()
            self.cfg, self.scenario_name, self.seed = cfg, scenario_name, seed
            f = Factory(cfg, seed=seed, sample_interval=10)
            self.detector = CusumDetector()
            f.listeners.append(self._on_factory_event)
            f.job_listeners.append(self._on_job)
            self.factory = f
            self._persisted_samples = 0
            self._bottleneck = None
            row = await asyncio.to_thread(db.query,
                                          "INSERT INTO live_runs(scenario, config, seed) VALUES (%s,%s,%s) RETURNING id",
                                          (scenario_name, db.Jsonb(cfg.model_dump()), seed), True)
            self.run_id = row["id"]
            self.paused = False
            self._event("operator", None, f"Simulation started: scenario '{scenario_name}', seed {seed}")
            # Warm-up: run the first shift instantly so buffers fill and condition monitoring
            # calibrates on healthy machines before anyone can inject a fault.
            f.run(WARMUP_MIN)
            self._event("operator", None, f"Warm-up done: first {WARMUP_MIN // 60} simulated hours run instantly, "
                                          "condition monitoring calibrated")
        self.broadcast("reset", self.describe())

    async def _close_run(self):
        if self.factory and self.run_id:
            await self._flush()
            k = self.factory.kpis()
            k.pop("machines", None)
            await asyncio.to_thread(db.execute, "UPDATE live_runs SET ended_at=now(), final_kpis=%s WHERE id=%s",
                                    (db.Jsonb(k), self.run_id))

    def run_forever(self):
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()
        await self._close_run()

    async def _loop(self):
        last_flush = time.monotonic()
        while True:
            t0 = time.monotonic()
            try:
                if self.factory and not self.paused:
                    async with self.lock:
                        self.factory.run(self.factory.env.now + self.speed * TICK_S)
                if self.factory:
                    self.broadcast("tick", self.state())
                if time.monotonic() - last_flush > 2:
                    last_flush = time.monotonic()
                    await self._flush()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("live loop error")
            await asyncio.sleep(max(0.0, TICK_S - (time.monotonic() - t0)))

    # ---- hooks ------------------------------------------------------------ #
    def _event(self, kind, machine, message):
        t = self.factory.env.now if self.factory else 0
        e = {"t": round(t, 2), "kind": kind, "machine": machine, "message": message}
        self._pending_events.append((self.run_id, t, kind, machine, message))
        self.broadcast("event", e)

    def _on_factory_event(self, _kind, e):
        self._pending_events.append((self.run_id, e["t"], e["kind"], e["machine"], e["message"]))
        self.broadcast("event", e)

    def _on_job(self, machine, job, proc_norm, power_ratio):
        t = self.factory.env.now
        for channel, x in (("proc_time", math.log(proc_norm)), ("power", power_ratio)):
            alarm = self.detector.observe(t, machine.id, channel, x)
            if alarm:
                shift = self.detector.shift_estimate(machine.id, channel)
                what = "processing time" if channel == "proc_time" else "power draw"
                self._event("anomaly", machine.id,
                            f"Anomaly on {machine.name}: {what} {shift:+.0f}% vs. its normal behaviour")

    async def _flush(self):
        """Persist new samples and events (runs in a worker thread)."""
        f, run_id = self.factory, self.run_id
        if not f or not run_id:
            return
        new = f.samples[self._persisted_samples:]
        self._persisted_samples = len(f.samples)
        events, self._pending_events = self._pending_events, []
        avail = self._availability()
        rows = [(run_id, s["t"], s["completed"], s["throughput_h"], s["wip"], s["energy_kwh"],
                 db.Jsonb(s["queues"]), db.Jsonb(s["states"]), db.Jsonb(avail)) for s in new]
        try:
            await asyncio.to_thread(db.executemany, """INSERT INTO live_snapshots
                (run_id, sim_t, completed, throughput_h, wip, energy_kwh, queues, states, availability)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""", rows)
            await asyncio.to_thread(db.executemany, """INSERT INTO live_events(run_id, sim_t, kind, machine, message)
                VALUES (%s,%s,%s,%s,%s)""", [e for e in events if e[0]])
        except Exception:
            log.exception("persist failed")

    # ---- views ------------------------------------------------------------ #
    def _availability(self) -> dict:
        now = self.factory.env.now
        out = {}
        for m in self.factory.machines:
            d = m.sm.snapshot_durations(now)
            total = sum(d.values()) or 1
            out[m.id] = round(1 - (d["failed"] + d["maintenance"]) / total, 4)
        return out

    def describe(self) -> dict:
        """Static layout of the line for the dashboard diagram."""
        if not self.cfg:
            return {}
        return {
            "run_id": self.run_id, "scenario": self.scenario_name, "seed": self.seed,
            "config": self.cfg.model_dump(), "speed": self.speed, "speeds": SPEEDS, "paused": self.paused,
        }

    def state(self) -> dict:
        f = self.factory
        now = f.env.now
        if now - self._bottleneck_at >= 10 or self._bottleneck is None:   # every 10 simulated minutes
            self._bottleneck_at = now
            b = bottleneck_analysis(f, step_min=2, window_min=8 * 60)
            self._bottleneck = {"station": b["bottleneck"],
                                "shares": {k: round(v["bottleneck_share"], 3) for k, v in b["stations"].items()}}
        k = f.kpis()
        hours = max(now / 60, 1e-9)
        energy = f.energy_kwh()
        snap = f.snapshot()
        avail = self._availability()
        health = self.detector.status()
        for m in snap["machines"]:
            m["availability"] = avail[m["id"]]
            m["health"] = health.get(m["id"], {})
        last = f.samples[-1] if f.samples else {}
        return {
            **snap,
            "run_id": self.run_id, "paused": self.paused, "speed": self.speed,
            "kpis": {
                "completed": f.completed_total,
                "throughput_last_h": last.get("throughput_h", 0),
                "throughput_avg_h": f.completed_total / hours,
                "lead_time_mean_min": k["lead_time_mean_min"],
                "wip": f.wip,
                "backlog": len(f.backlog.items),
                "energy_kwh": energy,
                "energy_per_part_kwh": energy / f.completed_total if f.completed_total else 0,
                "availability": sum(avail.values()) / len(avail),
                "arrival_rate_per_h": f.arrival_rate,
            },
            "bottleneck": self._bottleneck,
        }

    # ---- operator actions ------------------------------------------------- #
    async def line_action(self, action: str, value=None):
        async with self.lock:
            if action == "pause":
                self.paused = True
                self._event("operator", None, "Simulation paused")
            elif action == "resume":
                self.paused = False
                self._event("operator", None, "Simulation resumed")
            elif action == "speed":
                self.speed = float(value)
            elif action == "arrival_rate":
                self.factory.arrival_rate = float(value)
                self._event("operator", None, f"Order rate set to {float(value):g}/h")
            else:
                raise ValueError(f"unknown action {action}")
        self.broadcast("tick", self.state())

    async def machine_action(self, mid: str, action: str, params: dict):
        async with self.lock:
            m = self.factory.machine(mid)
            if action == "stop":
                m.request_stop()
                msg = f"Operator stop requested on {m.name} (stops after the current part)"
            elif action == "start":
                m.request_start()
                msg = f"Operator started {m.name}"
            elif action == "speed":
                v = float(params.get("value", 1))
                m.set_speed(v)
                msg = f"{m.name} speed set to {v:.0%}"
            elif action == "maintenance":
                m.request_maintenance()
                msg = f"Maintenance scheduled on {m.name} (after the current part)"
            elif action == "fail":
                m.inject_failure("operator-injected breakdown")
                msg = f"Breakdown injected on {m.name}"
            elif action == "degrade":
                mode = params.get("mode", "slowdown")
                mag = float(params.get("magnitude", 0.15))
                m.set_degradation(**{mode: mag})
                msg = f"Hidden degradation injected on {m.name} ({mode} +{mag:.0%}). Will the detector find it?"
            elif action == "clear_degradation":
                m.set_degradation()
                self.detector.reset(mid)
                msg = f"Degradation on {m.name} fixed; condition monitoring recalibrating"
            else:
                raise ValueError(f"unknown action {action}")
            self._event("operator", mid, msg)
        self.broadcast("tick", self.state())
        return msg
