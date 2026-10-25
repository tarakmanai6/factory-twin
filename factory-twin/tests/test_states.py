"""State-machine tests: legal/illegal transitions and time accounting."""
import pytest

from sim.states import ACTIVE_STATES, TRANSITIONS, IllegalTransition, MachineState as S, StateMachine


def test_every_state_has_a_way_out():
    for state in S:
        assert TRANSITIONS[state], f"{state} is a dead end"


def test_failed_machine_can_only_be_repaired():
    assert TRANSITIONS[S.FAILED] == {S.RUNNING, S.IDLE}


def test_cannot_jump_from_failed_to_maintenance_or_stopped():
    sm = StateMachine(0)
    sm.to(S.RUNNING, 1)
    sm.to(S.FAILED, 2)
    for bad in (S.MAINTENANCE, S.STOPPED, S.BLOCKED):
        with pytest.raises(IllegalTransition):
            sm.to(bad, 3)


def test_idle_cannot_become_blocked():
    sm = StateMachine(0)
    with pytest.raises(IllegalTransition):
        sm.to(S.BLOCKED, 1)


def test_same_state_is_a_no_op():
    sm = StateMachine(0)
    sm.to(S.IDLE, 5)
    assert sm.transitions == 0


def test_durations_add_up_to_elapsed_time():
    sm = StateMachine(0)
    sm.to(S.RUNNING, 10)
    sm.to(S.BLOCKED, 25)
    sm.to(S.RUNNING, 30)
    sm.to(S.FAILED, 40)
    sm.to(S.RUNNING, 70)
    d = sm.snapshot_durations(100)
    assert d == {"idle": 10, "running": 15 + 10 + 30, "blocked": 5, "failed": 30,
                 "maintenance": 0, "stopped": 0}
    assert sum(d.values()) == 100


def test_active_periods_merge_running_and_failure():
    sm = StateMachine(0)
    sm.to(S.RUNNING, 10)
    sm.to(S.FAILED, 20)      # still active
    sm.to(S.RUNNING, 50)     # still active
    sm.to(S.BLOCKED, 60)     # inactive -> period closes
    sm.to(S.RUNNING, 65)
    assert sm.active_periods == [(10, 60)]
    assert sm.periods_until(80) == [(10, 60), (65, 80)]


def test_on_change_callback_and_reset():
    seen = []
    sm = StateMachine(0, on_change=lambda old, new, t, why: seen.append((old, new, t, why)))
    sm.to(S.RUNNING, 3, "part loaded")
    assert seen == [(S.IDLE, S.RUNNING, 3, "part loaded")]
    sm.reset_stats(10)
    assert sum(sm.snapshot_durations(10).values()) == 0
    assert sm.periods_until(12) == [(10, 12)]


def test_active_states():
    assert ACTIVE_STATES == {S.RUNNING, S.FAILED, S.MAINTENANCE}
