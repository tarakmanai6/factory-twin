# Smart Factory Digital Twin

> **Simulated factory.** Every machine, part and reading in this project is simulated. It is a virtual model built for a portfolio, not a validated digital twin of a real plant.

A software representation of a 4-station production line, built at the **Advanced** level of the brief:

| Level | What's built | Evidence in this repo |
|---|---|---|
| MVP | Event-driven machine state machine, live status page | `tests/test_states.py`, **Live twin** tab |
| Strong | Production queues, KPIs, multiple scenarios, repeatable runs | `tests/test_model.py` (same seed = identical result), **Compare scenarios** tab |
| Advanced | Bottleneck optimisation, anomaly detection, scenario comparison | Evaluated against explicit baselines: **Bottleneck optimizer** and **Anomaly lab** tabs, `tests/test_analysis.py` |

![Live twin](docs/live.png)

## Architecture

```
 Machine model            Simulation engine           Backend                     Dashboard
 sim/states.py      ──▶   sim/model.py (SimPy)  ──▶   backend/ (FastAPI)    ──▶   frontend/ (React)
 6 states, explicit       stations, buffers, jobs,    live twin loop, REST,       line diagram, KPIs,
 legal transitions        failures, repairs, PM,      WebSocket, experiment       operator controls,
                          energy, operators           queue, PostgreSQL           charts, experiments
                                │
                          sim/analysis.py   bottleneck detection, statistics
                          sim/experiments.py replications, comparison, optimiser
                          sim/anomaly.py    CUSUM condition monitoring + benchmark
```

## Run it

```bash
docker compose up --build
```

Open **http://localhost:8080** (API docs at http://localhost:8080/docs). This uses ports 8080 and 5433, so it can run next to the IoT project.

Without Docker (Python 3.11+, Node 18+, PostgreSQL):

```bash
pip install -r requirements.txt
createuser twin -P && createdb twin -O twin        # password: twin
cd backend && uvicorn app:app --reload --port 8000
cd frontend && npm install && npm run dev           # http://localhost:5173
```

Simulation only, no database or web server:

```bash
python -m sim list
python -m sim run baseline --reps 5
python -m sim compare baseline second_welder overspeed lean_buffers
python -m sim optimize baseline --budget 250
python -m sim anomaly baseline --runs 40
pytest                                              # 28 tests, ~5 s
```

## The simulated factory

```
orders ─▶ [backlog] ─▶ Laser cutting ─▶ [8] ─▶ Robotic welding ─▶ [8] ─▶ Paint booth ─▶ [8] ─▶ Assembly & QC ─▶ shipped
```

**Machine states:** `idle` (starved), `running`, `blocked` (downstream buffer full), `failed`, `maintenance`, `stopped`. Transitions are explicit, and an illegal one raises an error.

| Aspect | How it's modelled |
|---|---|
| Timing | Lognormal processing times (mean + CV per station); Poisson order arrivals; finite buffers with blocking |
| Failures | Weibull wear-out: wear accumulates with running time × speed². Repairs are imperfect and keep part of the wear; preventive maintenance resets it |
| Repairs | Need one of a limited pool of technicians (repairs before planned maintenance), lognormal repair time |
| Operator actions | Start/stop, change speed (0.5–1.5×), schedule maintenance, inject a breakdown or a hidden degradation, change order rate |
| Energy | Idle power when idle/blocked/stopped/maintenance, run power × speed^1.5 when running, none when failed |
| History | Production count, throughput, WIP, queues, energy, availability every 10 simulated minutes, plus all events, in PostgreSQL |

**Repeatable runs:** every random draw comes from its own stream per (seed, machine, purpose). The same scenario and seed always give identical results, and changing one machine doesn't reshuffle the others (common random numbers).

**Built-in scenarios:** Baseline, High demand, Unreliable equipment, Paint booth maintenance ×2, Third technician, Second welding robot, Overspeed, Lean buffers. You can create your own in the Scenarios tab.

## Advanced analysis, and how it's evaluated

### Scenario comparison
Each scenario is run *n* times on the same seeds. The dashboard reports paired differences against the baseline, with 95% confidence intervals and a significance flag.
*Example (5 × 72 h):* a second welding robot does **not** raise throughput when demand is 20/h (n.s.). It does cut lead time by about 27% and WIP by about 27%, at +7% energy per part. Lean buffers reduce WIP but lose about 6% throughput to blocking.

### Bottleneck detection and optimisation
- **Detection:** the *active-period method* (Roser et al.) finds the momentary bottleneck, the machine with the longest uninterrupted active period. It's compared with the naive "highest utilisation" rule.
- **Optimiser:** measures line capacity with unlimited orders. It evaluates about 20 improvement options against the explicit baseline (extra machine, faster cycle, better reliability, faster repairs, bigger buffers, extra technician; costs are labelled assumptions), then greedily applies the best statistically significant gain per euro within the budget.
- **Validation:** the station where what-if simulation gains most is the ground truth for the detectors.

*Example result (budget €250k):* capacity **21.4 → 24.0 parts/h (+12%) for €83k**. Steps: welding buffer +5, welding retrofit, paint-booth spare-parts kit (×2). The bottleneck moves from welding to the paint booth.

### Anomaly detection
- **Proposed:** a self-calibrating **CUSUM** per machine and signal (log processing time, power draw). It learns each machine's normal behaviour from its first 80 parts.
- **Baseline:** a classic **3-sigma threshold** on each reading.
- **Benchmark:** 40 labelled runs of 48 h. 30 have a hidden degradation of random size on a random machine at a random time; 10 control runs have no fault.

| | CUSUM (proposed) | 3σ threshold (baseline) |
|---|---|---|
| Detection rate | 100% | 100% |
| Precision | **94%** | 40% |
| False alarms per day | **0.25** | 5.5 |
| Median / mean delay | 0.37 h / **0.57 h** | **0.24 h** / 1.18 h |

The threshold rule reacts fastest to large power jumps, but it raises about 20× more false alarms and needs hours to notice a small slowdown.

## Project layout

```
sim/            simulation engine + analysis (pure Python, no web dependencies)
backend/        FastAPI app, live twin loop, experiment queue, PostgreSQL schema
frontend/       React dashboard (Vite + Recharts)
tests/          state machine, model behaviour, analysis
docs/           screenshots
```

## Limitations
- The parameters are plausible but invented. Nothing is calibrated against a real line.
- One product type and a serial line (with parallel machines per station); there are no product mixes, routing or changeovers.
- The optimiser is greedy, so it doesn't guarantee the globally best plan. Costs are indicative assumptions.
- The degradations in the anomaly benchmark come from the same simulator that is monitored, so real sensor data would be harder.
