"""The widget line: same words as the page's room tile, never a stale number."""
from datetime import datetime, timedelta

import pytest

from heating_core import summary_line
from heating_core.summary import rounded_temp

from household import TZ

NOW = datetime(2026, 11, 28, 17, 0, tzinfo=TZ)  # a Saturday


def line(**kw):
    kw.setdefault("reading", 19.2)
    kw.setdefault("reason_code", "warm")
    kw.setdefault("next_change", NOW.replace(hour=21))
    return summary_line(NOW, TZ, **kw)


def test_the_plan_example():
    assert line() == "19° · Warm until 21:00"


@pytest.mark.parametrize(
    ("reading", "shown"),
    [(19.2, "19°"), (19.5, "20°"), (20.5, "21°"), (18.49, "18°"), (-0.4, "0°")],
)
def test_whole_degrees_with_halves_rounded_up_like_the_page(reading, shown):
    assert rounded_temp(reading) == shown


def test_no_reading_means_no_number():
    assert line(reading=None) == "Warm until 21:00"
    assert line(reading=float("nan")) == "Warm until 21:00"


def test_eco_until_tomorrow_and_later_in_the_week():
    assert line(reason_code="eco", next_change=NOW + timedelta(hours=13, minutes=30)) == "19° · Eco until 06:30 tomorrow"
    assert line(reason_code="eco", next_change=datetime(2026, 12, 1, 6, 30, tzinfo=TZ)) == "19° · Eco until Tue 06:30"
    assert line(reason_code="eco", next_change=None) == "19° · Eco"


def test_overnight_eco_after_midnight_says_today_not_tomorrow():
    after_midnight = datetime(2026, 11, 29, 0, 30, tzinfo=TZ)
    out = summary_line(after_midnight, TZ, reading=17.0, reason_code="eco", next_change=datetime(2026, 11, 29, 6, 30, tzinfo=TZ))
    assert out == "17° · Eco until 06:30"


def test_empty_is_short_without_who_is_away():
    out = line(reason_code="away", next_change=datetime(2026, 12, 3, 15, 0, tzinfo=TZ))
    assert out == "19° · Empty until Thu 15:00"
    assert line(reason_code="holiday", next_change=None) == "19° · Empty"


def test_boost_counts_minutes_left_rounded_up():
    out = line(reason_code="boost", boost_until=NOW + timedelta(minutes=11, seconds=5))
    assert out == "19° · Boost 12 min left"


def test_a_boost_wins_over_a_hold():
    out = line(reason_code="boost", boost_until=NOW + timedelta(minutes=5), hold_kind="eco", hold_until=None)
    assert out == "19° · Boost 5 min left"


@pytest.mark.parametrize(
    ("kind", "until", "expected"),
    [
        ("frost", None, "Frost until you turn it on"),
        ("eco", None, "Eco hold until you turn it on"),
        ("eco", NOW.replace(hour=19), "Eco hold until 19:00"),
        ("skip", NOW.replace(hour=19), "Skipped back 19:00"),
        ("skip", None, "Skipped until you turn it on"),
        ("temp", NOW.replace(hour=19), "Set until 19:00"),
        ("temp", None, "Set until you change it"),
    ],
)
def test_holds_always_say_when_they_end(kind, until, expected):
    assert line(reason_code="hold", hold_kind=kind, hold_until=until) == f"19° · {expected}"


def test_a_change_at_the_radiator_is_manual():
    assert line(reason_code="manual", next_change=NOW.replace(hour=21)) == "19° · Manual until 21:00"


@pytest.mark.parametrize("problem", ["not_responding", "unavailable"])
def test_a_controlled_room_that_is_not_responding_says_so_instead_of_a_time(problem):
    assert line(control=True, problem=problem) == "19° · Not responding"


def test_a_watched_room_with_a_problem_keeps_its_time_as_the_page_does():
    assert line(control=False, problem="not_responding") == "19° · Warm until 21:00"
