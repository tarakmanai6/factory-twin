"""
Discrete-event model of the simulated factory (SimPy).

    orders ──▶ [backlog] ──▶ Station 1 ──▶ [buffer] ──▶ Station 2 ──▶ ... ──▶ Station N ──▶ shipped

* Each station has 1..n identical machines pulling parts from the same input buffer.
* Buffers have finite capacity: a machine that cannot hand its part on is BLOCKED.
* Failures follow a Weibull wear-out model: wear accumulates with running time and
  faster with higher speed (wear rate = speed^2). Repairs are imperfect (they remove
  only part of the wear); preventive maintenance resets wear to zero.
* Repairs and maintenance need one of a limited pool of technicians (repairs first).
* Operators can stop/start machines, change speed, request maintenance, inject a
  failure or inject a hidden degradation (used to test anomaly detection).
* Energy: idle/blocked/stopped machines draw idle power, running machines draw
  run power x speed^1.5, failed machines draw nothing, maintenance draws idle power.

Every random draw comes from a dedicated stream per (seed, machine, purpose), so
runs are exactly repeatable and changing one machine doesn't reshuffle the others
(common random numbers for fair scenario comparisons).
"""
from __future__ import annotations

import math
import random
import zlib
from collections import deque
from dataclasses import dataclass, field

import simpy

from .config import ScenarioConfig, StationConfig
from .states import DOWN_STATES, MachineState, StateMachine

S = MachineState
EPS = 1e-9


def rng_stream(seed: int, key: str) -> random.Random:
    return random.Random(zlib.crc32(f"{seed}|{key}".encode()))


def lognormal(rng: random.Random, mean: float, cv: float) -> float:
    if cv <= 0:
        return mean
    sigma2 = math.log(1 + cv * cv)
    return rng.lognormvariate(math.log(mean) - sigma2 / 2, math.sqrt(sigma2))


class MonitoredStore(simpy.Store):
    """simpy.Store that keeps a time-weighted average of its length."""

    def __init__(self, env, capacity=float("inf"), name=""):
        super().__init__(env, capacity)
        self.name = name
        self._area = 0.0
        self._t = env.now
        self._t0 = env.now
        self.max_len = 0

    def _touch(self):
        now = self._env.now
        self._area += len(self.items) * (now - self._t)
        self._t = now

    def _do_put(self, event):
        self._touch()
        r = super()._do_put(event)
        self.max_len = max(self.max_len, len(self.items))
        return r

    def _do_get(self, event):
        self._touch()
        return super()._do_get(event)

    def avg_len(self) -> float:
        self._touch()
        span = self._env.now - self._t0
        return self._area / span if span > 0 else float(len(self.items))

    def reset_stats(self):
        self._touch()
        self._area, self._t0, self.max_len = 0.0, self._env.now, len(self.items)

    @property
    def full(self) -> bool:
        return len(self.items) >= self.capacity


@dataclass
class Job:
    id: int
    created: float
    stations: dict = field(default_factory=dict)  # sid -> [queued_at, started_at, finished_at]
    completed: float | None = None


# --------------------------------------------------------------------------- #
# Machine
# --------------------------------------------------------------------------- #
class Machine:
    def __init__(self, factory: "Factory", station: StationConfig, index: int,
                 upstream: MonitoredStore, downstream: MonitoredStore | None):
        self.f = factory
        self.env = factory.env
        self.cfg = station
        self.station_id = station.id
        self.id = f"{station.id}{index + 1}"
        self.name = station.name if station.machines == 1 else f"{station.name} #{index + 1}"
        self.upstream, self.downstream = upstream, downstream

        seed = factory.seed
        self.rng_proc = rng_stream(seed, f"{self.id}/proc")
        self.rng_fail = rng_stream(seed, f"{self.id}/fail")
        self.rng_repair = rng_stream(seed, f"{self.id}/repair")
        self.rng_meter = rng_stream(seed, f"{self.id}/meter")

        self.speed = station.speed
        k = station.weibull_shape
        self._weibull_k = k
        self._weibull_scale = station.mtbf_h * 60 / math.gamma(1 + 1 / k)
        self.age = 0.0                    # wear-minutes since last preventive maintenance
        self.fail_at_age = self._sample_failure_age()

        # operator / anomaly controls
        self.stop_requested = False
        self.pm_requested = False
        self.pending_failure: str | None = None
        self.degradation = {"slowdown": 0.0, "power": 0.0}   # hidden faults (fractions)

        # statistics
        self.energy_kwh = 0.0
        self._energy_t = self.env.now
        self.jobs_done = 0
        self.failures = 0
        self.downtime_events: list[float] = []   # minutes from failure to repaired
        self.repair_waits: list[float] = []      # minutes waiting for a technician
        self.pm_count = 0
        self.current_job: Job | None = None
        self._in_processing = False

        self.sm = StateMachine(self.env.now, S.IDLE)
        self.wake = self.env.event()
        self.process = self.env.process(self._run())

    # ---- helpers ---------------------------------------------------------- #
    def _sample_failure_age(self) -> float:
        """Weibull failure age conditional on surviving to the current age."""
        a, lam, k = self.age, self._weibull_scale, self._weibull_k
        u = 1.0 - self.rng_fail.random()
        return lam * ((a / lam) ** k - math.log(u)) ** (1 / k)

    def power_kw(self, state: MachineState | None = None) -> float:
        state = state or self.sm.state
        if state == S.RUNNING:
            return self.cfg.power_run_kw * self.speed ** 1.5 * (1 + self.degradation["power"])
        if state == S.FAILED:
            return 0.0
        return self.cfg.power_idle_kw

    def _accrue_energy(self):
        now = self.env.now
        self.energy_kwh += self.power_kw() * (now - self._energy_t) / 60
        self._energy_t = now

    def to(self, new: MachineState, reason: str = ""):
        if new == self.sm.state:
            return
        self._accrue_energy()
        self.sm.to(new, self.env.now, reason)

    def _poke(self):
        if not self.wake.triggered:
            self.wake.succeed()

    # ---- operator actions (callable from outside the simulation) ---------- #
    def request_stop(self):
        self.stop_requested = True
        self._poke()

    def request_start(self):
        self.stop_requested = False
        self._poke()

    def set_speed(self, speed: float):
        self._accrue_energy()
        self.speed = max(0.5, min(1.5, speed))

    def request_maintenance(self):
        self.pm_requested = True
        self._poke()

    def inject_failure(self, cause: str = "operator-injected failure"):
        if self.sm.state == S.FAILED:
            return
        self.pending_failure = cause
        if self._in_processing:
            self.process.interrupt(cause)
        else:
            self._poke()

    def set_degradation(self, slowdown: float = 0.0, power: float = 0.0):
        self._accrue_energy()
        self.degradation = {"slowdown": slowdown, "power": power}

    # ---- process ---------------------------------------------------------- #
    def _run(self):
        while True:
            yield from self._between_jobs()
            if not self.upstream.items:
                self.to(S.IDLE, "starved")
            get = self.upstream.get()
            yield get | self.wake
            if not get.triggered:
                get.cancel()
                continue                      # an operator action woke us up
            job = get.value
            self.to(S.RUNNING, "part loaded")
            yield from self._process_part(job)
            if self.downstream is None:
                self.f._complete(job)
            else:
                if self.downstream.full:
                    self.to(S.BLOCKED, "downstream buffer full")
                yield self.downstream.put(job)
                self.f._queued(job, self.downstream)

    def _between_jobs(self):
        self.wake = self.env.event()
        if self.pending_failure:
            cause, self.pending_failure = self.pending_failure, None
            yield from self._fail(cause, resume=S.IDLE)
        while self.stop_requested:
            if self.sm.state != S.STOPPED:
                self.to(S.STOPPED, "operator stop")
                self.f._event("stopped", self, "Stopped by operator")
            if self.pm_requested:
                yield from self._maintain()
                continue
            yield self.wake
            self.wake = self.env.event()
        pm_due = self.cfg.pm_interval_h is not None and self.age >= self.cfg.pm_interval_h * 60
        if pm_due or self.pm_requested:
            yield from self._maintain()

    def _process_part(self, job: Job):
        job_speed = self.speed
        nominal = lognormal(self.rng_proc, self.cfg.proc_time_min, self.cfg.proc_cv)
        work = nominal * (1 + self.degradation["slowdown"]) / job_speed     # real minutes
        self.current_job = job
        # the next machine can pick the part up in the same instant it was queued
        job.stations.setdefault(self.station_id, [self.env.now, None, None])[1] = self.env.now
        remaining = work
        wear_rate = job_speed ** 2
        while remaining > EPS:
            if self.pending_failure:
                cause, self.pending_failure = self.pending_failure, None
                yield from self._fail(cause, resume=S.RUNNING)
                continue
            until_failure = max(0.0, (self.fail_at_age - self.age) / wear_rate)
            step = min(remaining, until_failure)
            start = self.env.now
            self._in_processing = True
            try:
                yield self.env.timeout(step)
            except simpy.Interrupt:
                pass
            finally:
                self._in_processing = False
            elapsed = self.env.now - start
            remaining -= elapsed
            self.age += elapsed * wear_rate
            if self.age >= self.fail_at_age - EPS and not self.pending_failure:
                yield from self._fail("wear-out breakdown", resume=S.RUNNING)
        job.stations[self.station_id][2] = self.env.now
        self.current_job = None
        self.jobs_done += 1
        # measured signals for condition monitoring (normalised for the speed setting)
        power_ratio = (1 + self.degradation["power"]) * (1 + self.rng_meter.gauss(0, 0.03))
        self.f._job_processed(self, job, proc_norm=work * job_speed, power_ratio=power_ratio)

    def _fail(self, cause: str, resume: MachineState):
        t0 = self.env.now
        self.to(S.FAILED, cause)
        self.failures += 1
        self.f._event("failure", self, cause.capitalize())
        with self.f.technicians.request(priority=0) as req:
            yield req
            self.repair_waits.append(self.env.now - t0)
            yield self.env.timeout(lognormal(self.rng_repair, self.cfg.mttr_min, 0.5))
        self.age *= self.cfg.repair_restoration          # imperfect repair (Kijima type I)
        self.fail_at_age = self._sample_failure_age()
        self.downtime_events.append(self.env.now - t0)
        self.f._event("repaired", self, f"Repaired after {self.env.now - t0:.0f} min")
        self.to(resume, "repaired")

    def _maintain(self):
        t0 = self.env.now
        planned = not self.pm_requested
        self.pm_requested = False
        self.to(S.MAINTENANCE, "preventive maintenance")
        with self.f.technicians.request(priority=1) as req:
            yield req
            yield self.env.timeout(self.cfg.pm_duration_min)
        self.age = 0.0
        self.fail_at_age = self._sample_failure_age()
        self.pm_count += 1
        self.f._event("maintenance", self,
                      f"{'Scheduled' if planned else 'Requested'} maintenance done ({self.env.now - t0:.0f} min)")

    # ---- reporting -------------------------------------------------------- #
    def reset_stats(self):
        self._accrue_energy()
        self.sm.reset_stats(self.env.now)
        self.energy_kwh = 0.0
        self.jobs_done = self.failures = self.pm_count = 0
        self.downtime_events, self.repair_waits = [], []

    def snapshot(self) -> dict:
        now = self.env.now
        return {
            "id": self.id, "station": self.station_id, "name": self.name,
            "state": self.sm.state.value, "since": self.sm.since, "speed": round(self.speed, 3),
            "age_h": round(self.age / 60, 2), "jobs": self.jobs_done, "failures": self.failures,
            "energy_kwh": round(self.energy_kwh + self.power_kw() * (now - self._energy_t) / 60, 2),
            "power_kw": round(self.power_kw(), 2),
            "stop_requested": self.stop_requested, "pm_requested": self.pm_requested,
            "degraded": any(v > 0 for v in self.degradation.values()),
            "job": self.current_job.id if self.current_job else None,
        }


# --------------------------------------------------------------------------- #
# Factory
# --------------------------------------------------------------------------- #
class Factory:
    def __init__(self, cfg: ScenarioConfig, seed: int = 1, env: simpy.Environment | None = None,
                 sample_interval: float = 10.0, keep_events: int = 5000, saturated: bool = False):
        """saturated=True: unlimited raw material (the first station is never starved),
        used to measure the maximum capacity of a line configuration."""
        self.saturated = saturated
        self.cfg = cfg
        self.seed = seed
        self.env = env or simpy.Environment()
        self.technicians = simpy.PriorityResource(self.env, capacity=cfg.technicians)
        self.rng_arrivals = rng_stream(seed, "arrivals")
        self.arrival_rate = cfg.arrival_rate_per_h
        self.listeners: list = []          # callables(kind, payload) for live mode
        self.job_listeners: list = []      # callables(machine, job, proc_norm, power_ratio)
        self.events: deque = deque(maxlen=keep_events)
        self.samples: list[dict] = []
        self.sample_interval = sample_interval

        self.backlog = MonitoredStore(self.env, capacity=3 if saturated else float("inf"), name="backlog")
        self.buffers: dict[str, MonitoredStore] = {"backlog": self.backlog}
        self.machines: list[Machine] = []
        self.stations: dict[str, list[Machine]] = {}
        upstream = self.backlog
        for i, st in enumerate(cfg.stations):
            last = i == len(cfg.stations) - 1
            downstream = None if last else MonitoredStore(self.env, st.buffer_after or 10, name=f"after_{st.id}")
            if downstream is not None:
                self.buffers[f"after_{st.id}"] = downstream
            self.stations[st.id] = [Machine(self, st, k, upstream, downstream) for k in range(st.machines)]
            self.machines += self.stations[st.id]
            upstream = downstream
        self.station_input = {st.id: (self.backlog if i == 0 else self.buffers[f"after_{cfg.stations[i - 1].id}"])
                              for i, st in enumerate(cfg.stations)}
        self._first_station = cfg.stations[0].id
        self._next_station = {f"after_{cfg.stations[i].id}": cfg.stations[i + 1].id
                              for i in range(len(cfg.stations) - 1)}

        self.jobs_created = 0
        self.wip = 0
        self._wip_area, self._wip_t = 0.0, self.env.now
        self.completed: list[Job] = []
        self.completed_total = 0
        self.stats_start = self.env.now
        self.env.process(self._source())
        self.env.process(self._sampler())

    # ---- processes -------------------------------------------------------- #
    def _source(self):
        while True:
            if not self.saturated:
                yield self.env.timeout(self.rng_arrivals.expovariate(self.arrival_rate / 60))
            self.jobs_created += 1
            job = Job(self.jobs_created, self.env.now)
            self._wip_change(+1)
            job.stations[self._first_station] = [self.env.now, None, None]
            yield self.backlog.put(job)

    def _sampler(self):
        while True:
            self.samples.append(self.sample())
            yield self.env.timeout(self.sample_interval)

    # ---- hooks from machines ---------------------------------------------- #
    def _queued(self, job: Job, store: MonitoredStore):
        nxt = self._next_station[store.name]
        job.stations.setdefault(nxt, [self.env.now, None, None])

    def _complete(self, job: Job):
        job.completed = self.env.now
        self.completed.append(job)
        self.completed_total += 1
        self._wip_change(-1)

    def _job_processed(self, machine, job, proc_norm, power_ratio):
        for fn in self.job_listeners:
            fn(machine, job, proc_norm, power_ratio)

    def _event(self, kind: str, machine: Machine | None, message: str):
        e = {"t": round(self.env.now, 2), "kind": kind, "machine": machine.id if machine else None,
             "message": message}
        self.events.append(e)
        for fn in self.listeners:
            fn("event", e)

    def _wip_change(self, d: int):
        now = self.env.now
        self._wip_area += self.wip * (now - self._wip_t)
        self._wip_t = now
        self.wip += d

    # ---- control ---------------------------------------------------------- #
    def run(self, until_min: float):
        self.env.run(until=until_min)

    def machine(self, mid: str) -> Machine:
        return next(m for m in self.machines if m.id == mid)

    def reset_stats(self):
        """End of warm-up: discard statistics collected so far."""
        now = self.env.now
        self.stats_start = now
        self.completed = []
        self._wip_change(0)
        self._wip_area = 0.0
        for m in self.machines:
            m.reset_stats()
        for b in self.buffers.values():
            b.reset_stats()
        self.samples = [s for s in self.samples if s["t"] >= now]

    # ---- reporting -------------------------------------------------------- #
    def energy_kwh(self) -> float:
        now = self.env.now
        return sum(m.energy_kwh + m.power_kw() * (now - m._energy_t) / 60 for m in self.machines)

    def sample(self) -> dict:
        now = self.env.now
        recent = sum(1 for j in self.completed[-200:] if j.completed > now - 60)
        return {
            "t": round(now, 2),
            "completed": len(self.completed),
            "throughput_h": recent,
            "wip": self.wip,
            "backlog": len(self.backlog.items),
            "queues": {k: len(b.items) for k, b in self.buffers.items()},
            "states": {m.id: m.sm.state.value for m in self.machines},
            "energy_kwh": round(self.energy_kwh(), 3),
        }

    def snapshot(self) -> dict:
        return {
            "t": round(self.env.now, 3),
            "machines": [m.snapshot() for m in self.machines],
            "buffers": [{"id": k, "len": len(b.items),
                         "capacity": None if b.capacity == float("inf") else b.capacity}
                        for k, b in self.buffers.items()],
            "completed_total": self.completed_total,
            "wip": self.wip,
            "technicians_busy": self.technicians.count,
            "technicians": self.technicians.capacity,
        }

    def kpis(self) -> dict:
        now = self.env.now
        span = max(now - self.stats_start, EPS)
        hours = span / 60
        self._wip_change(0)
        done = self.completed
        lead = sorted(j.completed - j.created for j in done)
        machines = {}
        for m in self.machines:
            d = m.sm.snapshot_durations(now)
            total = sum(d.values()) or EPS
            down = sum(d[s.value] for s in DOWN_STATES)
            machines[m.id] = {
                "name": m.name, "station": m.station_id,
                "state_share": {k: v / total for k, v in d.items()},
                "utilization": d["running"] / total,
                "availability": 1 - down / total,
                "jobs": m.jobs_done,
                "failures": m.failures,
                "mean_downtime_min": _mean(m.downtime_events),
                "mean_tech_wait_min": _mean(m.repair_waits),
                "pm_count": m.pm_count,
                "energy_kwh": m.energy_kwh + m.power_kw() * (now - m._energy_t) / 60,
            }
        waits = {}
        for sid in self.stations:
            w = [j.stations[sid][1] - j.stations[sid][0] for j in done if sid in j.stations]
            waits[sid] = _mean(w)
        energy = sum(v["energy_kwh"] for v in machines.values())
        return {
            "hours": hours,
            "completed": len(done),
            "throughput_per_h": len(done) / hours,
            "lead_time_mean_min": _mean(lead),
            "lead_time_p95_min": lead[int(0.95 * (len(lead) - 1))] if lead else 0.0,
            "wip_avg": self._wip_area / span,
            "backlog_end": len(self.backlog.items),
            "queue_avg": {k: b.avg_len() for k, b in self.buffers.items()},
            "queue_max": {k: b.max_len for k, b in self.buffers.items()},
            "wait_mean_min": waits,
            "energy_kwh": energy,
            "energy_per_part_kwh": energy / len(done) if done else 0.0,
            "machines": machines,
        }


def _mean(xs) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0
