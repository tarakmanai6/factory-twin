"""
Smart Factory Digital Twin - API.

    uvicorn app:app --port 8000        (docs at /docs)

A clearly labelled SIMULATED factory: this is a virtual model, not a validated
twin of a real plant.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # make `sim` importable in dev

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.encoders import jsonable_encoder  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from pydantic import BaseModel, Field, ValidationError  # noqa: E402

from sim.config import PRESETS, ScenarioConfig  # noqa: E402
from sim.experiments import DEFAULT_COSTS, HEADLINE  # noqa: E402

import db  # noqa: E402
from jobs import JobRunner  # noqa: E402
from live import SPEEDS, LiveTwin  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
FRONTEND_DIR = Path(os.getenv("FRONTEND_DIR", Path(__file__).parent / "static"))


# --------------------------------------------------------------------------- #
# WebSocket hub
# --------------------------------------------------------------------------- #
class Hub:
    def __init__(self):
        self.clients: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    async def _send(self, msg):
        for ws in list(self.clients):
            try:
                await ws.send_json(msg)
            except Exception:
                self.clients.discard(ws)

    def broadcast(self, kind, data):
        """Callable from the event loop or from worker threads."""
        if not self.loop or not self.clients:
            return
        msg = {"kind": kind, "data": jsonable_encoder(data)}
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            self.loop.create_task(self._send(msg))
        else:
            asyncio.run_coroutine_threadsafe(self._send(msg), self.loop)


hub = Hub()
twin = LiveTwin(hub.broadcast)
runner: JobRunner | None = None


def seed_builtin_scenarios():
    for key, raw in PRESETS.items():
        cfg = ScenarioConfig.model_validate(raw).model_dump()   # store with every default filled in
        db.execute("""INSERT INTO scenarios(key, name, description, config, builtin) VALUES (%s,%s,%s,%s,TRUE)
                      ON CONFLICT (key) DO UPDATE SET name=EXCLUDED.name, description=EXCLUDED.description,
                      config=EXCLUDED.config, updated_at=now()""",
                   (key, cfg["name"], cfg["description"], db.Jsonb(cfg)))


@asynccontextmanager
async def lifespan(app: FastAPI):
    global runner
    hub.loop = asyncio.get_running_loop()
    await asyncio.to_thread(db.init_db)
    await asyncio.to_thread(seed_builtin_scenarios)
    runner = JobRunner(hub.broadcast)
    await asyncio.to_thread(runner.recover)
    base = await asyncio.to_thread(db.query, "SELECT * FROM scenarios WHERE key='baseline'", None, True)
    await twin.start(ScenarioConfig.model_validate(base["config"]), base["name"], seed=1)
    twin.run_forever()
    yield
    await twin.stop()
    runner.shutdown()
    db.pool.close()


app = FastAPI(title="Smart Factory Digital Twin (simulated)", version="1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def scenario_or_404(sid: int) -> dict:
    row = db.query("SELECT * FROM scenarios WHERE id=%s", (sid,), one=True)
    if not row:
        raise HTTPException(404, "scenario not found")
    return row


def validate_config(data: dict) -> ScenarioConfig:
    try:
        return ScenarioConfig.model_validate(data)
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False))


# ---- scenarios -------------------------------------------------------------- #
@app.get("/api/scenarios")
def list_scenarios():
    return db.query("SELECT id, key, name, description, builtin, config, updated_at FROM scenarios ORDER BY builtin DESC, id")


@app.get("/api/scenarios/{sid}")
def get_scenario(sid: int):
    return scenario_or_404(sid)


@app.post("/api/scenarios", status_code=201)
def create_scenario(body: dict):
    cfg = validate_config(body)
    return db.query("""INSERT INTO scenarios(name, description, config) VALUES (%s,%s,%s) RETURNING *""",
                    (cfg.name, cfg.description, db.Jsonb(cfg.model_dump())), one=True)


@app.put("/api/scenarios/{sid}")
def update_scenario(sid: int, body: dict):
    row = scenario_or_404(sid)
    if row["builtin"]:
        raise HTTPException(400, "built-in scenarios are read-only: save a copy instead")
    cfg = validate_config(body)
    return db.query("""UPDATE scenarios SET name=%s, description=%s, config=%s, updated_at=now()
                       WHERE id=%s RETURNING *""", (cfg.name, cfg.description, db.Jsonb(cfg.model_dump()), sid), one=True)


@app.delete("/api/scenarios/{sid}", status_code=204)
def delete_scenario(sid: int):
    row = scenario_or_404(sid)
    if row["builtin"]:
        raise HTTPException(400, "built-in scenarios cannot be deleted")
    db.execute("DELETE FROM scenarios WHERE id=%s", (sid,))


# ---- live twin -------------------------------------------------------------- #
class StartLive(BaseModel):
    scenario_id: int
    seed: int = Field(1, ge=0, le=1_000_000)


class LineAction(BaseModel):
    action: Literal["pause", "resume", "speed", "arrival_rate"]
    value: Optional[float] = None


class MachineAction(BaseModel):
    action: Literal["stop", "start", "speed", "maintenance", "fail", "degrade", "clear_degradation"]
    value: Optional[float] = Field(None, ge=0.5, le=1.5)
    mode: Optional[Literal["slowdown", "power"]] = None
    magnitude: Optional[float] = Field(None, gt=0, le=1)


@app.get("/api/live")
def live_describe():
    return twin.describe()


@app.get("/api/live/state")
async def live_state():
    return twin.state()


@app.post("/api/live/start")
async def live_start(body: StartLive):
    row = await asyncio.to_thread(scenario_or_404, body.scenario_id)
    await twin.start(ScenarioConfig.model_validate(row["config"]), row["name"], body.seed)
    return twin.describe()


@app.post("/api/live/control")
async def live_control(body: LineAction):
    if body.action == "speed" and body.value not in SPEEDS:
        raise HTTPException(400, f"speed must be one of {SPEEDS}")
    if body.action == "arrival_rate" and not (body.value and 1 <= body.value <= 100):
        raise HTTPException(400, "arrival rate must be between 1 and 100 orders/h")
    await twin.line_action(body.action, body.value)
    return {"ok": True, "paused": twin.paused, "speed": twin.speed}


@app.post("/api/live/machines/{mid}")
async def live_machine(mid: str, body: MachineAction):
    if not twin.factory or mid not in {m.id for m in twin.factory.machines}:
        raise HTTPException(404, "machine not found")
    if body.action == "speed" and body.value is None:
        raise HTTPException(422, "value required")
    msg = await twin.machine_action(mid, body.action, {"value": body.value, "mode": body.mode or "slowdown",
                                                       "magnitude": body.magnitude or 0.15})
    return {"ok": True, "message": msg}


@app.get("/api/live/history")
def live_history(run_id: Optional[int] = None, limit: int = 2000):
    rid = run_id or twin.run_id
    rows = db.query("""SELECT sim_t, completed, throughput_h, wip, energy_kwh, queues, availability FROM live_snapshots
                       WHERE run_id=%s ORDER BY sim_t DESC LIMIT %s""", (rid, limit))
    return list(reversed(rows))


@app.get("/api/live/events")
def live_events(run_id: Optional[int] = None, limit: int = 200, kind: Optional[str] = None):
    rid = run_id or twin.run_id
    sql, args = "SELECT sim_t AS t, kind, machine, message FROM live_events WHERE run_id=%s", [rid]
    if kind:
        sql += " AND kind=%s"
        args.append(kind)
    return db.query(sql + " ORDER BY id DESC LIMIT %s", args + [limit])


@app.get("/api/live/runs")
def live_runs():
    return db.query("""SELECT id, scenario, seed, started_at, ended_at, final_kpis FROM live_runs
                       ORDER BY id DESC LIMIT 50""")


# ---- experiments ------------------------------------------------------------ #
class CompareIn(BaseModel):
    baseline_id: int
    candidate_ids: list[int] = Field(min_length=1, max_length=6)
    reps: int = Field(5, ge=2, le=30)
    hours: float = Field(72, ge=8, le=720)
    warmup_h: float = Field(8, ge=0, le=72)
    seed: int = Field(1, ge=0)
    saturated: bool = False


class OptimizeIn(BaseModel):
    scenario_id: int
    budget_k: float = Field(250, gt=0, le=5000)
    reps: int = Field(5, ge=2, le=20)
    hours: float = Field(72, ge=24, le=336)
    max_steps: int = Field(4, ge=1, le=8)
    seed: int = Field(1, ge=0)


class AnomalyEvalIn(BaseModel):
    scenario_id: int
    runs: int = Field(24, ge=4, le=200)
    hours: float = Field(48, ge=24, le=240)
    seed: int = Field(100, ge=0)


@app.get("/api/experiments/meta")
def experiments_meta():
    return {"metrics": {k: {"label": v[0], "unit": v[1], "higher_is_better": v[2] > 0} for k, v in HEADLINE.items()},
            "costs_k": DEFAULT_COSTS, "workers": runner.pool._max_workers if runner else 0}


@app.post("/api/experiments/compare", status_code=202)
def run_compare(body: CompareIn):
    base = scenario_or_404(body.baseline_id)
    cands = [scenario_or_404(i) for i in body.candidate_ids]
    title = f"{base['name']} vs " + ", ".join(c["name"] for c in cands)
    return runner.submit("compare", title, body.model_dump(),
                         {"baseline": base["config"], "candidates": [c["config"] for c in cands]})


@app.post("/api/experiments/optimize", status_code=202)
def run_optimize(body: OptimizeIn):
    base = scenario_or_404(body.scenario_id)
    return runner.submit("optimize", f"Optimise {base['name']} (budget {body.budget_k:g} k€)",
                         body.model_dump(), {"baseline": base["config"]})


@app.post("/api/experiments/anomaly-eval", status_code=202)
def run_anomaly_eval(body: AnomalyEvalIn):
    base = scenario_or_404(body.scenario_id)
    return runner.submit("anomaly_eval", f"Anomaly detection benchmark on {base['name']} ({body.runs} runs)",
                         body.model_dump(), {"baseline": base["config"]})


@app.get("/api/experiments")
def list_experiments(kind: Optional[str] = None):
    sql = "SELECT id, kind, title, params, status, progress, error, created_at, finished_at FROM experiments"
    args = []
    if kind:
        sql += " WHERE kind=%s"
        args.append(kind)
    return db.query(sql + " ORDER BY id DESC LIMIT 100", args)


@app.get("/api/experiments/{eid}")
def get_experiment(eid: int):
    row = db.query("SELECT * FROM experiments WHERE id=%s", (eid,), one=True)
    if not row:
        raise HTTPException(404, "experiment not found")
    return row


@app.delete("/api/experiments/{eid}", status_code=204)
def delete_experiment(eid: int):
    db.execute("DELETE FROM experiments WHERE id=%s AND status IN ('done','failed')", (eid,))


# ---- live feed + frontend --------------------------------------------------- #
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    hub.clients.add(ws)
    try:
        await ws.send_json({"kind": "reset", "data": jsonable_encoder(twin.describe())})
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(ws)


if FRONTEND_DIR.exists():
    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = FRONTEND_DIR / path
        if path and f.is_file() and FRONTEND_DIR.resolve() in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(FRONTEND_DIR / "index.html")
