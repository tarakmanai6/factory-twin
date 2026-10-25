"""Analysis layer: statistics, bottleneck detection, comparisons, anomaly detection."""
import copy

from sim.analysis import bottleneck_analysis, mean_ci, paired_diff
from sim.anomaly import CusumDetector, ThresholdDetector, attach, evaluate_detectors
from sim.config import ScenarioConfig, preset
from sim.experiments import apply_option, compare
from sim.model import Factory


def test_mean_ci():
    r = mean_ci([10, 12, 14])
    assert r["mean"] == 12 and 4.9 < r["ci95"] < 5.0   # t(2)=4.303 * 2/sqrt(3)


def test_paired_diff_detects_consistent_improvement():
    d = paired_diff([10, 11, 12, 13], [11, 12, 13, 14])
    assert d["diff"] == 1 and d["significant"]


def _line_with_obvious_bottleneck() -> ScenarioConfig:
    d = copy.deepcopy(preset("baseline").model_dump())
    for s in d["stations"]:
        s["mtbf_h"] = 1000
    d["stations"][2]["proc_time_min"] = 4.0   # paint booth is clearly the slowest
    return ScenarioConfig.model_validate(d)


def test_active_period_method_finds_the_obvious_bottleneck():
    f = Factory(_line_with_obvious_bottleneck(), seed=1, saturated=True)
    f.run(8 * 60)
    f.reset_stats()
    f.run(56 * 60)
    b = bottleneck_analysis(f)
    assert b["bottleneck"] == "paint"
    assert b["stations"]["paint"]["bottleneck_share"] > 0.6


def test_adding_a_machine_at_the_bottleneck_helps_most():
    cfg = _line_with_obvious_bottleneck()
    res = compare(cfg, [apply_option(cfg, "add_machine:paint"), apply_option(cfg, "add_machine:cut")],
                  reps=3, hours=24, saturated=True)
    paint, cut = res["scenarios"][1]["vs_baseline"], res["scenarios"][2]["vs_baseline"]
    assert paint["throughput_per_h"]["diff"] > 3
    assert paint["throughput_per_h"]["diff"] > cut["throughput_per_h"]["diff"] + 2


def test_cusum_detects_injected_slowdown_on_right_machine():
    f = Factory(preset("baseline"), seed=5)
    cusum = CusumDetector()
    attach(f, cusum)
    f.run(12 * 60)
    assert cusum.alarms == []
    f.machine("assy1").set_degradation(slowdown=0.2)
    f.run(24 * 60)
    assert any(a["machine"] == "assy1" and a["channel"] == "proc_time" for a in cusum.alarms)


def test_cusum_beats_threshold_on_false_alarms():
    r = evaluate_detectors(preset("baseline"), n_runs=8, hours=36, seed=11)
    cusum, thr = r["scores"]["CUSUM (proposed)"], r["scores"]["3-sigma threshold (baseline)"]
    assert cusum["recall"] >= 0.8
    assert cusum["false_alarms_per_day"] < thr["false_alarms_per_day"]


def test_threshold_detector_is_a_plain_3_sigma_rule():
    d = ThresholdDetector(calibration=5)
    for x in [10, 10.1, 9.9, 10.05, 9.95]:
        d.observe(0, "m", "power", x)
    assert d.observe(1, "m", "power", 10.1) is None
    assert d.observe(2, "m", "power", 12) is not None
