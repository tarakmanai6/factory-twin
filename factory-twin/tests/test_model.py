"""Simulation behaviour: repeatability, conservation of parts, operator actions, physics sanity."""
import pytest

from sim.config import preset
from sim.experiments import run_once
from sim.model import Factory
from sim.states import MachineState as S


def run(cfg, seed=1, hours=24, **kw):
    f = Factory(cfg, seed=seed, **kw)
    f.run(hours * 60)
    return f


def test_same_seed_gives_identical_results():
    a = run_once(preset("baseline").model_dump(), seed=7, hours=24)
    b = run_once(preset("baseline").model_dump(), seed=7, hours=24)
    a.pop("bottlenecks"); b.pop("bottlenecks")
    assert a == b


def test_different_seeds_differ():
    a = run_once(preset("baseline").model_dump(), seed=1, hours=24)
    b = run_once(preset("baseline").model_dump(), seed=2, hours=24)
    assert a["completed"] != b["completed"] or a["energy_kwh"] != b["energy_kwh"]


def test_parts_are_conserved():
    f = run(preset("baseline"), hours=48)
    in_system = len(f.backlog.items) + sum(len(b.items) for k, b in f.buffers.items() if k != "backlog")
    in_machines = sum(1 for m in f.machines if m.current_job is not None)
    blocked_holding = sum(1 for m in f.machines if m.sm.state == S.BLOCKED)
    assert f.jobs_created == f.completed_total + f.wip
    assert f.wip == in_system + in_machines + blocked_holding


def test_buffers_never_exceed_capacity():
    f = run(preset("lean_buffers"), hours=24)
    for name, b in f.buffers.items():
        if name != "backlog":
            assert b.max_len <= b.capacity


def test_state_time_accounts_for_whole_run():
    f = run(preset("baseline"), hours=12)
    for m in f.machines:
        assert sum(m.sm.snapshot_durations(f.env.now).values()) == pytest.approx(12 * 60)


def test_throughput_cannot_exceed_demand_or_bottleneck():
    k = run_once(preset("baseline").model_dump(), seed=3, hours=72)
    assert k["throughput_per_h"] <= 20 * 1.1          # demand is 20/h
    assert k["throughput_per_h"] <= 60 / 2.55 + 0.5    # welding: 2.55 min per part


def test_operator_stop_and_start():
    f = Factory(preset("baseline"), seed=1)
    f.run(60)
    w = f.machine("weld1")
    w.request_stop()
    f.run(80)
    assert w.sm.state == S.STOPPED
    done = w.jobs_done
    f.run(120)
    assert w.jobs_done == done                        # nothing processed while stopped
    w.request_start()
    f.run(140)
    assert w.sm.state != S.STOPPED and w.jobs_done > done


def test_injected_failure_is_repaired():
    f = Factory(preset("baseline"), seed=1)
    f.run(60)
    m = f.machine("cut1")
    before = m.failures
    m.inject_failure()
    f.run(61)
    assert m.sm.state == S.FAILED and m.failures == before + 1
    f.run(60 * 5)
    assert m.sm.state != S.FAILED
    assert any(e["kind"] == "repaired" and e["machine"] == "cut1" for e in f.events)


def test_requested_maintenance_resets_wear():
    f = Factory(preset("baseline"), seed=1)
    f.run(120)
    m = f.machine("paint1")
    assert m.age > 0
    m.request_maintenance()
    f.run(200)
    assert m.pm_count >= 1 and m.age < 80


def test_preventive_maintenance_reduces_failures():
    base = [run_once(preset("baseline").model_dump(), seed=s, hours=72)["machines"]["paint1"]["failures"] for s in range(1, 6)]
    pm = [run_once(preset("preventive_maintenance").model_dump(), seed=s, hours=72)["machines"]["paint1"]["failures"] for s in range(1, 6)]
    assert sum(pm) < sum(base)


def test_overspeed_costs_energy_per_part():
    a = run_once(preset("baseline").model_dump(), seed=1, hours=48)
    b = run_once(preset("overspeed").model_dump(), seed=1, hours=48)
    assert b["energy_per_part_kwh"] > a["energy_per_part_kwh"]


def test_saturated_mode_measures_capacity():
    normal = run_once(preset("high_demand").model_dump(), seed=1, hours=48)
    sat = run_once(preset("high_demand").model_dump(), seed=1, hours=48, saturated=True)
    assert sat["throughput_per_h"] >= normal["throughput_per_h"] - 0.5
    assert sat["backlog_end"] <= 3
