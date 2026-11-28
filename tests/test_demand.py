"""Minutes calling for heat: counted by elapsed time, never guessed."""
from datetime import datetime, timedelta

import pytest

from heating_core import DemandCounter, calls_for_heat
from heating_core.demand import CALL_MARGIN, MAX_STEP

from household import TZ

T0 = datetime(2026, 11, 28, 17, 0, tzinfo=TZ)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


@pytest.mark.parametrize(
    ("mode", "setpoint", "reading", "expected"),
    [
        ("heat", 20.0, 19.7, True),  # exactly the margin
        ("heat", 20.0, 19.75, False),  # inside the margin
        ("heat", 20.0, 21.0, False),  # warmer than asked
        ("off", 20.0, 15.0, False),  # off never calls
        ("heat", None, 15.0, None),  # heating with no setpoint: unknown
        ("heat", 20.0, None, None),  # no reading: unknown
        (None, 20.0, 15.0, None),  # unavailable: unknown
    ],
)
def test_calls_for_heat(mode, setpoint, reading, expected):
    assert calls_for_heat(mode, setpoint, reading) is expected


def test_margin_is_three_tenths():
    assert CALL_MARGIN == 0.3


def test_minutes_are_elapsed_time_credited_to_the_state_at_the_start():
    c = DemandCounter()
    c.feed("r", at(0), True)
    c.feed("r", at(1), True)  # +1
    c.feed("r", at(2), False)  # +1 (calling from 1 to 2)
    c.feed("r", at(3), False)  # +0
    c.feed("r", at(4), True)  # +0 (not calling from 3 to 4)
    c.feed("r", at(5), True)  # +1
    assert c.minutes("r") == pytest.approx(3.0)


def test_extra_samples_between_minutes_do_not_add_extra_minutes():
    one_per_minute = DemandCounter()
    busy = DemandCounter()
    for m in range(11):
        one_per_minute.feed("r", at(m), True)
    for s in range(0, 601, 7):  # an event every 7 seconds for ten minutes
        busy.feed("r", T0 + timedelta(seconds=s), True)
    busy.feed("r", at(10), True)
    assert one_per_minute.minutes("r") == pytest.approx(10.0)
    assert busy.minutes("r") == pytest.approx(10.0)


def test_a_long_gap_counts_nothing():
    c = DemandCounter()
    c.feed("r", at(0), True)
    c.feed("r", at(0) + MAX_STEP + timedelta(seconds=1), True)  # a stalled loop or a restart
    assert c.minutes("r") == 0.0
    c.feed("r", at(0) + MAX_STEP * 2, True)  # counting resumes from the last known sample
    assert c.minutes("r") == pytest.approx((MAX_STEP - timedelta(seconds=1)).total_seconds() / 60)


def test_an_unavailable_valve_is_never_counted():
    c = DemandCounter()
    c.feed("r", at(0), True)
    c.feed("r", at(1), None)  # unavailable: the interval into it is not credited
    c.feed("r", at(2), True)  # back: the interval from unavailable is not credited either
    assert c.minutes("r") == 0.0
    assert c.calling_now("r") is True
    c.feed("r", at(3), True)
    assert c.minutes("r") == pytest.approx(1.0)


def test_a_room_never_read_has_no_total_and_no_since():
    c = DemandCounter()
    c.feed("r", at(0), None)
    assert c.minutes("r") == 0.0
    assert "r" not in c.since
    assert c.calling_now("r") is None


def test_since_is_the_first_known_sample_and_does_not_move():
    c = DemandCounter()
    c.feed("r", at(0), None)
    c.feed("r", at(1), False)
    c.feed("r", at(2), True)
    assert c.since["r"] == at(1)


def test_totals_and_since_survive_a_restart_but_the_first_interval_after_is_not_counted():
    c = DemandCounter()
    for m in range(6):
        c.feed("r", at(m), True)
    restored = DemandCounter.from_dict(c.to_dict())
    assert restored.minutes("r") == pytest.approx(5.0)
    assert restored.since["r"] == at(0)
    restored.feed("r", at(6), True)  # first sample after the restart
    assert restored.minutes("r") == pytest.approx(5.0)
    restored.feed("r", at(7), True)
    assert restored.minutes("r") == pytest.approx(6.0)


def test_unreadable_stored_entries_are_skipped():
    raw = {"totals": {"a": 12.5, "b": -3, "c": "lots", "d": True}, "since": {"a": T0.isoformat(), "b": "not a date"}}
    c = DemandCounter.from_dict(raw)
    assert c.totals == {"a": 12.5}
    assert c.since == {"a": T0}
    assert DemandCounter.from_dict(None).totals == {}
    assert DemandCounter.from_dict(["nope"]).totals == {}


def test_prune_drops_rooms_that_are_gone():
    c = DemandCounter()
    c.feed("keep", at(0), True)
    c.feed("gone", at(0), True)
    assert c.prune({"keep"}) is True
    assert set(c.totals) == {"keep"}
    assert c.prune({"keep"}) is False


def test_rooms_are_counted_independently():
    c = DemandCounter()
    for m in range(4):
        c.feed("warm", at(m), True)
        c.feed("cold", at(m), False)
    assert c.minutes("warm") == pytest.approx(3.0)
    assert c.minutes("cold") == 0.0
