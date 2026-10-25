"""
Scenario configuration for the simulated factory.

A scenario describes the production line (stations in order, buffers between
them), demand, reliability, maintenance policy, energy use and staffing.
Time unit inside the simulation: minutes.
"""
from __future__ import annotations

import copy
from typing import Optional

from pydantic import BaseModel, Field, model_validator


class StationConfig(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9_]{1,20}$")
    name: str
    machines: int = Field(1, ge=1, le=5, description="identical machines working in parallel")
    proc_time_min: float = Field(gt=0, description="mean processing time per part at speed 1.0")
    proc_cv: float = Field(0.15, ge=0, le=1, description="coefficient of variation of processing time")
    speed: float = Field(1.0, ge=0.5, le=1.5, description="speed factor set by operators")
    mtbf_h: float = Field(gt=0, description="mean running hours between failures for a new machine")
    weibull_shape: float = Field(1.5, ge=1.0, le=4.0, description=">1 means failures get likelier with wear")
    mttr_min: float = Field(gt=0, description="mean repair time once a technician is on site")
    repair_restoration: float = Field(0.5, ge=0, le=1, description="share of wear a repair leaves behind (0 = as good as new, 1 = as bad as old)")
    pm_interval_h: Optional[float] = Field(None, gt=0, description="preventive maintenance every N running hours (None = off)")
    pm_duration_min: float = Field(30, gt=0)
    power_idle_kw: float = Field(2.0, ge=0)
    power_run_kw: float = Field(10.0, ge=0)
    buffer_after: Optional[int] = Field(10, ge=1, le=200, description="capacity of the buffer after this station (None for the last)")


class ScenarioConfig(BaseModel):
    name: str
    description: str = ""
    arrival_rate_per_h: float = Field(20, gt=0, le=200, description="customer orders released to the line per hour")
    technicians: int = Field(2, ge=1, le=10)
    stations: list[StationConfig] = Field(min_length=2, max_length=8)

    @model_validator(mode="after")
    def _check(self):
        ids = [s.id for s in self.stations]
        if len(set(ids)) != len(ids):
            raise ValueError("station ids must be unique")
        return self

    def clone(self, **changes) -> "ScenarioConfig":
        data = copy.deepcopy(self.model_dump())
        data.update(changes)
        return ScenarioConfig.model_validate(data)

    def station(self, sid: str) -> StationConfig:
        return next(s for s in self.stations if s.id == sid)


# --------------------------------------------------------------------------- #
# Built-in scenarios
# --------------------------------------------------------------------------- #
def _baseline() -> dict:
    return {
        "name": "Baseline",
        "description": "4-station bracket line at nominal settings. Routine maintenance every 8 running hours.",
        "arrival_rate_per_h": 20,
        "technicians": 2,
        "stations": [
            {"id": "cut", "name": "Laser cutting", "proc_time_min": 2.0, "proc_cv": 0.10,
             "mtbf_h": 14, "mttr_min": 20, "pm_interval_h": 8, "pm_duration_min": 20,
             "power_idle_kw": 4, "power_run_kw": 22, "buffer_after": 8},
            {"id": "weld", "name": "Robotic welding", "proc_time_min": 2.55, "proc_cv": 0.12,
             "mtbf_h": 20, "mttr_min": 25, "pm_interval_h": 8, "pm_duration_min": 20,
             "power_idle_kw": 3, "power_run_kw": 18, "buffer_after": 8},
            {"id": "paint", "name": "Paint booth", "proc_time_min": 2.3, "proc_cv": 0.15,
             "mtbf_h": 5, "weibull_shape": 2.0, "mttr_min": 30, "pm_interval_h": 8, "pm_duration_min": 20,
             "power_idle_kw": 6, "power_run_kw": 15, "buffer_after": 8},
            {"id": "assy", "name": "Assembly & QC", "proc_time_min": 2.2, "proc_cv": 0.20,
             "mtbf_h": 30, "mttr_min": 15, "pm_interval_h": 8, "pm_duration_min": 20,
             "power_idle_kw": 1, "power_run_kw": 5, "buffer_after": None},
        ],
    }


def _variant(name, description, mutate) -> dict:
    d = _baseline()
    d["name"], d["description"] = name, description
    mutate(d)
    return d


def _st(d, sid):
    return next(s for s in d["stations"] if s["id"] == sid)


PRESETS: dict[str, dict] = {
    "baseline": _baseline(),
    "high_demand": _variant("High demand", "Orders arrive 20% faster (24/h). Does the line keep up?",
                            lambda d: d.update(arrival_rate_per_h=24)),
    "unreliable": _variant("Unreliable equipment", "Every machine breaks down twice as often.",
                           lambda d: [s.update(mtbf_h=s["mtbf_h"] / 2) for s in d["stations"]]),
    "preventive_maintenance": _variant(
        "Paint booth maintenance x2", "Paint booth maintained every 4 running hours instead of 8.",
        lambda d: _st(d, "paint").update(pm_interval_h=4)),
    "extra_technician": _variant("Third technician", "A third maintenance technician joins the shift.",
                                 lambda d: d.update(technicians=3)),
    "second_welder": _variant("Second welding robot", "A second robot is added at the welding station.",
                              lambda d: _st(d, "weld").update(machines=2)),
    "overspeed": _variant("Overspeed", "All machines run at 115% speed: faster, but more wear and energy.",
                          lambda d: [s.update(speed=1.15) for s in d["stations"]]),
    "lean_buffers": _variant("Lean buffers", "Buffers cut to 2 parts to reduce work-in-progress.",
                             lambda d: [s.update(buffer_after=2) for s in d["stations"] if s["buffer_after"]]),
}


def preset(key: str) -> ScenarioConfig:
    return ScenarioConfig.model_validate(copy.deepcopy(PRESETS[key]))
