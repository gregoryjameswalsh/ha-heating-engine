"""One readable line per room, for a phone widget: "19° · Warm until 21:00".

It says the same thing a room tile on the heating page says, in the same
words: the room's reading in whole degrees, then the state word and its
detail. A phone widget is read at a glance and never explained, so the line
follows the page's rules rather than inventing its own:

- the word always says what the room is doing (Boost, Frost, Eco hold,
  Skipped, Set, Manual, Warm, Empty, Eco), and a boost or hold always says
  when it ends;
- a controlled room whose radiator is not responding says "Not responding"
  instead of its state, because a state and time would claim the plan is
  happening (the one place the line differs from the tile, which shows the
  word and "Not responding" as two pieces);
- no reading means no number, never a stale or invented one.

Pure: plain values in, a string out, no Home Assistant imports.
"""
from __future__ import annotations

import math
from datetime import datetime, tzinfo

from .timeutil import format_time_until

SEPARATOR = " · "

_PROBLEMS_SHOWN = ("not_responding", "unavailable")


def rounded_temp(reading: float | None) -> str | None:
    """Whole degrees, halves rounded up as the page does ("19.5" -> "20°")."""
    if reading is None or (isinstance(reading, float) and math.isnan(reading)):
        return None
    return f"{math.floor(reading + 0.5)}°"


def minutes_left(until: datetime, now: datetime) -> int:
    """Whole minutes until `until`, rounded up, never negative."""
    return max(0, math.ceil((until - now).total_seconds() / 60))


def summary_line(
    now: datetime,
    tz: tzinfo,
    *,
    reading: float | None,
    reason_code: str | None,
    next_change: datetime | None,
    boost_until: datetime | None = None,
    hold_kind: str | None = None,
    hold_until: datetime | None = None,
    control: bool = False,
    problem: str | None = None,
) -> str:
    """The widget line for one room. `now` and the datetimes must be aware."""

    def until(when: datetime | None) -> str:
        return f"until {format_time_until(now, when, tz)}" if when else ""

    boost_left = minutes_left(boost_until, now) if boost_until else 0
    if reason_code == "boost" or boost_left > 0:
        word, detail = "Boost", f"{boost_left} min left" if boost_left > 0 else ""
    elif hold_kind == "frost":
        word, detail = "Frost", until(hold_until) if hold_until else "until you turn it on"
    elif hold_kind == "eco":
        word, detail = "Eco hold", until(hold_until) if hold_until else "until you turn it on"
    elif hold_kind == "skip":
        word, detail = "Skipped", f"back {format_time_until(now, hold_until, tz)}" if hold_until else "until you turn it on"
    elif hold_kind == "temp":
        word, detail = "Set", until(hold_until) if hold_until else "until you change it"
    elif reason_code == "manual":
        word, detail = "Manual", until(next_change)
    elif reason_code == "warm":
        word, detail = "Warm", until(next_change)
    elif reason_code in ("away", "holiday"):
        word, detail = "Empty", until(next_change)
    else:
        word, detail = "Eco", until(next_change)

    state = f"{word} {detail}" if detail else word
    if control and problem in _PROBLEMS_SHOWN:
        # the page shows the word and "Not responding" as two styled pieces; on
        # one line "Warm Not responding" reads as nonsense, so the problem alone
        state = "Not responding"
    temp = rounded_temp(reading)
    return f"{temp}{SEPARATOR}{state}" if temp else state
