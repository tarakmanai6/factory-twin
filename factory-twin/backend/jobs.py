"""
Background experiments (scenario comparison, optimisation, anomaly-detector evaluation).

Experiments are queued in PostgreSQL, executed one at a time by a worker thread,
and each experiment fans its simulation runs out over a process pool.
"""
from __future__ import annotations

import logging
import multiprocessing
import os
import threading
import traceback
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

from sim.anomaly import evaluate_detectors
from sim.config import ScenarioConfig
from sim.experiments import compare, optimize

import db

log = logging.getLogger("jobs")
WORKERS = int(os.getenv("SIM_WORKERS", str(max(1, min(4, (os.cpu_count() or 2) - 1)))))


class JobRunner:
    def __init__(self, notify):
        self.notify = notify
        self.pool = ProcessPoolExecutor(WORKERS, mp_context=multiprocessing.get_context("spawn"))
        self.queue = ThreadPoolExecutor(1, thread_name_prefix="experiments")
        self._lock = threading.Lock()

    def shutdown(self):
        self.queue.shutdown(wait=False, cancel_futures=True)
        self.pool.shutdown(wait=False, cancel_futures=True)

    def recover(self):
        """Experiments interrupted by a restart are marked failed."""
        db.execute("""UPDATE experiments SET status='failed', error='interrupted by server restart'
                      WHERE status IN ('queued','running')""")

    def submit(self, kind: str, title: str, params: dict, configs: dict[str, dict]) -> dict:
        row = db.query("""INSERT INTO experiments(kind, title, params) VALUES (%s,%s,%s)
                          RETURNING id, kind, title, status, progress, created_at""",
                       (kind, title, db.Jsonb(params)), one=True)
        self.queue.submit(self._run, row["id"], kind, params, configs)
        self.notify("experiment", row)
        return row

    def _progress(self, exp_id, value):
        db.execute("UPDATE experiments SET progress=%s WHERE id=%s", (value, exp_id))
        self.notify("experiment", {"id": exp_id, "status": "running", "progress": value})

    def _run(self, exp_id: int, kind: str, p: dict, configs: dict[str, dict]):
        db.execute("UPDATE experiments SET status='running' WHERE id=%s", (exp_id,))
        self.notify("experiment", {"id": exp_id, "status": "running", "progress": 0})
        try:
            if kind == "compare":
                result = compare(ScenarioConfig.model_validate(configs["baseline"]),
                                 [ScenarioConfig.model_validate(c) for c in configs["candidates"]],
                                 reps=p["reps"], hours=p["hours"], warmup_h=p["warmup_h"],
                                 base_seed=p["seed"], saturated=p["saturated"], executor=self.pool)
            elif kind == "optimize":
                def progress(step, i, n):
                    self._progress(exp_id, min(0.99, (step + i / max(n, 1)) / p["max_steps"]))
                result = optimize(ScenarioConfig.model_validate(configs["baseline"]), budget_k=p["budget_k"],
                                  reps=p["reps"], hours=p["hours"], base_seed=p["seed"],
                                  max_steps=p["max_steps"], executor=self.pool, progress=progress)
            elif kind == "anomaly_eval":
                result = evaluate_detectors(ScenarioConfig.model_validate(configs["baseline"]),
                                            n_runs=p["runs"], hours=p["hours"], seed=p["seed"], executor=self.pool)
            else:
                raise ValueError(kind)
            db.execute("""UPDATE experiments SET status='done', progress=1, result=%s, finished_at=now()
                          WHERE id=%s""", (db.Jsonb(result), exp_id))
            self.notify("experiment", {"id": exp_id, "status": "done", "progress": 1})
        except Exception as exc:
            log.exception("experiment %s failed", exp_id)
            db.execute("UPDATE experiments SET status='failed', error=%s, finished_at=now() WHERE id=%s",
                       (f"{exc}\n{traceback.format_exc()[-1500:]}", exp_id))
            self.notify("experiment", {"id": exp_id, "status": "failed", "error": str(exc)})
