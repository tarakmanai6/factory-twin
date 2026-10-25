"""
Machine state machine.

Every machine in the simulated factory is always in exactly one of these states.
Transitions are explicit: an illegal transition raises, so a bug in the
simulation logic is caught immediately instead of silently producing wrong KPIs.

    IDLE         waiting for a part from upstream (starved)
    RUNNING      processing a part
    BLOCKED      finished a part but the downstream buffer is full
    FAILED       broken down: waiting for a technician or being repaired
    MAINTENANCE  planned preventive maintenance
    STOPPED      stopped by an operator
"""
from __future__ import annotations

from enum import Enum


class MachineState(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    BLOCKED = "blocked"
    FAILED = "failed"
    MAINTENANCE = "maintenance"
    STOPPED = "stopped"


S = MachineState

TRANSITIONS: dict[MachineState, frozenset[MachineState]] = {
    S.IDLE: frozenset({S.RUNNING, S.STOPPED, S.MAINTENANCE, S.FAILED}),
    S.RUNNING: frozenset({S.IDLE, S.BLOCKED, S.FAILED, S.STOPPED, S.MAINTENANCE}),
    S.BLOCKED: frozenset({S.IDLE, S.RUNNING, S.STOPPED, S.MAINTENANCE, S.FAILED}),
    S.FAILED: frozenset({S.RUNNING, S.IDLE}),
    S.MAINTENANCE: frozenset({S.IDLE, S.RUNNING, S.STOPPED}),
    S.STOPPED: frozenset({S.IDLE, S.RUNNING, S.MAINTENANCE}),
}

# States that count as "active" for the active-period bottleneck method (Roser et al.):
# the machine is busy (working or being restored) and nothing upstream/downstream is holding it.
ACTIVE_STATES = frozenset({S.RUNNING, S.FAILED, S.MAINTENANCE})
# States counted as downtime for availability
DOWN_STATES = frozenset({S.FAILED, S.MAINTENANCE})


class IllegalTransition(RuntimeError):
    pass


class StateMachine:
    """Tracks the current state, time spent in each state, and active periods."""

    def __init__(self, now: float = 0.0, initial: MachineState = S.IDLE, on_change=None):
        self.state = initial
        self.since = now
        self.durations: dict[MachineState, float] = {s: 0.0 for s in MachineState}
        self.active_periods: list[tuple[float, float]] = []
        self._active_start: float | None = now if initial in ACTIVE_STATES else None
        self.on_change = on_change
        self.transitions = 0

    def can(self, new: MachineState) -> bool:
        return new == self.state or new in TRANSITIONS[self.state]

    def to(self, new: MachineState, now: float, reason: str = "") -> None:
        if new == self.state:
            return
        if new not in TRANSITIONS[self.state]:
            raise IllegalTransition(f"{self.state.value} -> {new.value} ({reason})")
        old = self.state
        self.durations[old] += now - self.since
        was_active, is_active = old in ACTIVE_STATES, new in ACTIVE_STATES
        if was_active and not is_active and self._active_start is not None:
            self.active_periods.append((self._active_start, now))
            self._active_start = None
        elif is_active and not was_active:
            self._active_start = now
        self.state, self.since = new, now
        self.transitions += 1
        if self.on_change:
            self.on_change(old, new, now, reason)

    def snapshot_durations(self, now: float) -> dict[str, float]:
        """Durations including the time spent so far in the current state."""
        d = dict(self.durations)
        d[self.state] += now - self.since
        return {s.value: v for s, v in d.items()}

    def periods_until(self, now: float) -> list[tuple[float, float]]:
        """Closed active periods plus the one in progress."""
        p = list(self.active_periods)
        if self._active_start is not None:
            p.append((self._active_start, now))
        return p

    def reset_stats(self, now: float) -> None:
        """Forget history (used at the end of the warm-up period)."""
        self.durations = {s: 0.0 for s in MachineState}
        self.since = now
        self.active_periods = []
        self._active_start = now if self.state in ACTIVE_STATES else None
