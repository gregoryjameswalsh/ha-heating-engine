"""Minutes each room spent calling for heat: a running total per room.

The engine cannot see whether a valve is open. Tado X over Matter reports
neither its valve opening nor `ThermostatRunningState`, so Home Assistant's
`hvac_action` stays empty. What it does report is what the valve itself
decides from: its mode, its setpoint and its own reading. So a room counts as
**calling for heat** when its climate entity is in `heat` mode and its setpoint
is at least `CALL_MARGIN` above the device's own reading (`basis: inferred`).

The device's own reading is used on purpose, even for a room with a
`temp_sensor`: the valve never sees the room sensor, so only its own reading
says what it is doing. (For a wall thermostat that reading is the room's air.)
A proportional valve may be only partly open, so a counted minute is a minute
of asking for heat, not a measure of heat delivered.

Counting is by elapsed time, not by sample: the engine evaluates every minute
and also on every state change and request, so each interval between two
samples is credited to the state at its start, and an interval longer than
`MAX_STEP` (a restart, a stalled loop) is credited to nothing. An unknown
reading (valve unavailable, no setpoint) is never counted. A gap is honest; a
guess is not. Rooms count in observe mode too.

Pure: no Home Assistant imports. The totals and the moment counting began
survive a restart; the last sample does not, so the first interval after a
restart is never counted.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

HEAT_MODE = "heat"
CALL_MARGIN = 0.3  # degrees the setpoint must sit above the reading
MAX_STEP = timedelta(minutes=2)  # a longer interval between samples counts nothing
BASIS_INFERRED = "inferred"
_EPSILON = 1e-9


def calls_for_heat(mode: str | None, setpoint: float | None, reading: float | None) -> bool | None:
    """True or False when known; None when the valve cannot be read (unavailable,
    no mode, no reading, or heating with no setpoint)."""
    if mode is None or reading is None:
        return None
    if mode != HEAT_MODE:
        return False
    if setpoint is None:
        return None
    return setpoint - reading >= CALL_MARGIN - _EPSILON


@dataclass
class DemandCounter:
    totals: dict[str, float] = field(default_factory=dict)  # room id -> minutes
    since: dict[str, datetime] = field(default_factory=dict)  # room id -> first known sample
    _last: dict[str, tuple[datetime, bool]] = field(default_factory=dict)  # not stored
    _now_calling: dict[str, bool | None] = field(default_factory=dict)  # not stored

    def feed(self, room: str, now: datetime, calling: bool | None) -> float:
        """Record one sample; return the minutes added to the room's total."""
        added = 0.0
        prev = self._last.get(room)
        if prev is not None and calling is not None:
            prev_at, prev_calling = prev
            step = now - prev_at
            if prev_calling and timedelta(0) < step <= MAX_STEP:
                added = step.total_seconds() / 60
                self.totals[room] = self.totals.get(room, 0.0) + added
        self._now_calling[room] = calling
        if calling is None:
            self._last.pop(room, None)  # the next interval starts from a known reading
            return added
        self._last[room] = (now, calling)
        self.totals.setdefault(room, 0.0)
        self.since.setdefault(room, now)
        return added

    def minutes(self, room: str) -> float:
        return self.totals.get(room, 0.0)

    def calling_now(self, room: str) -> bool | None:
        return self._now_calling.get(room)

    def prune(self, room_ids: set[str]) -> bool:
        """Drop rooms no longer in the config. True if anything was dropped."""
        gone = (set(self.totals) | set(self.since) | set(self._last) | set(self._now_calling)) - room_ids
        for rid in gone:
            self.totals.pop(rid, None)
            self.since.pop(rid, None)
            self._last.pop(rid, None)
            self._now_calling.pop(rid, None)
        return bool(gone)

    def to_dict(self) -> dict[str, Any]:
        return {
            "totals": {rid: round(m, 3) for rid, m in self.totals.items()},
            "since": {rid: t.isoformat() for rid, t in self.since.items()},
        }

    @classmethod
    def from_dict(cls, raw: Any) -> DemandCounter:
        """Unreadable entries are skipped, never fatal; a negative total is dropped."""
        out = cls()
        if not isinstance(raw, dict):
            return out
        totals = raw.get("totals")
        if isinstance(totals, dict):
            for rid, m in totals.items():
                if isinstance(m, (int, float)) and not isinstance(m, bool) and m >= 0:
                    out.totals[str(rid)] = float(m)
        since = raw.get("since")
        if isinstance(since, dict):
            for rid, t in since.items():
                try:
                    out.since[str(rid)] = datetime.fromisoformat(str(t))
                except (ValueError, TypeError):
                    continue
        return out
