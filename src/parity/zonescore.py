"""Score which time zone a list of bare wall-clock times was printed in, against a list with known times."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, timedelta

from parity.align import same_bars
from parity.model import ParityError, Trade
from parity.timezones import Zone, season

ZONES = (
    "UTC", "America/New_York", "America/Chicago", "America/Los_Angeles", "Europe/London", "Europe/Berlin",
    "Europe/Athens", "Europe/Moscow", "Asia/Dubai", "Asia/Kolkata", "Asia/Singapore", "Asia/Tokyo",
    "Australia/Sydney", "America/New_York+07:00",
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class ZoneScore:
    zone: str
    hits: dict[str, int]  # season -> entries and exits in the same bar as the reference
    total: int
    problem: str = ""


def score_zones(
    wall: Sequence[Trade], reference: Sequence[Trade], zones: Sequence[str], bar: timedelta
) -> tuple[dict[str, int], list[ZoneScore]]:
    """``wall`` carries wall-clock times labelled as UTC. Returns the possible hits per season and the scores.

    The whole-hour fixed offsets are added, because a fixed offset is the alternative to a zone with summer time.
    """
    fixed = [f"UTC{'-' if h < 0 else '+'}{abs(h):02d}:00" for h in range(-12, 15) if h]
    possible: dict[str, int] = {}
    for trade in wall:
        name = season(trade.entry_time.date())
        possible[name] = possible.get(name, 0) + 2
    scores = []
    for name in dict.fromkeys([*zones, *fixed]):
        zone = Zone.parse(name)
        try:
            groups: dict[str, list[Trade]] = {}
            for t in wall:
                moved = replace(
                    t,
                    entry_time=zone.to_utc(t.entry_time.astimezone(UTC).replace(tzinfo=None)),
                    exit_time=zone.to_utc(t.exit_time.astimezone(UTC).replace(tzinfo=None)),
                )
                groups.setdefault(season(t.entry_time.date()), []).append(moved)
        except ParityError as error:
            scores.append(ZoneScore(name, {}, 0, str(error)))
            continue
        hits = {s: same_bars(reference, trades, timedelta(0), bar) for s, trades in groups.items()}
        scores.append(ZoneScore(name, hits, sum(hits.values())))
    scores.sort(key=lambda s: -s.total)
    return possible, scores
