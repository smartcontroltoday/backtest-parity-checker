"""Find a time offset that applies to a whole list.

A wrong zone moves every trade, so the evidence is the whole list and never one trade. Offsets are estimated per
clock-change season: a wrong zone with its own summer time gives a different offset in winter and in summer.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Literal

from parity.config import Config
from parity.model import Trade
from parity.timezones import season

MIN_TRADES = 5  # a season with fewer trades cannot establish an offset, only confirm one found elsewhere
_ZERO = timedelta(0)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
Kind = Literal["none", "constant", "seasonal", "one bar"]


def bar_index(moment: datetime, bar: timedelta) -> int:
    return (moment - _EPOCH) // bar


@dataclass(frozen=True, slots=True)
class SeasonOffset:
    season: str
    left: int  # trades
    right: int
    offset: timedelta  # add this to the right list
    before: int  # entries and exits in the same bar without the offset
    after: int  # with it
    status: str


@dataclass(frozen=True, slots=True)
class Alignment:
    kind: Kind
    seasons: tuple[SeasonOffset, ...]

    def offset_of(self, moment: datetime) -> timedelta:
        offsets = {s.season: s.offset for s in self.seasons}
        offset = offsets.get(season(moment.date()), _ZERO)
        # Next to a clock change the corrected time may belong to the other season.
        return offsets.get(season((moment + offset).date()), offset)

    def apply(self, trade: Trade) -> Trade:
        return replace(
            trade,
            entry_time=trade.entry_time + self.offset_of(trade.entry_time),
            exit_time=max(
                trade.exit_time + self.offset_of(trade.exit_time),
                trade.entry_time + self.offset_of(trade.entry_time),
            ),
        )


def same_bars(left: Iterable[Trade], right: Iterable[Trade], offset: timedelta, bar: timedelta) -> int:
    """Entries plus exits that fall into the same bar, each counted once."""
    score = 0
    for name in ("entry_time", "exit_time"):
        a = Counter((t.side, bar_index(getattr(t, name), bar)) for t in left)
        b = Counter((t.side, bar_index(getattr(t, name) + offset, bar)) for t in right)
        score += (a & b).total()
    return score


def _candidates(bar: timedelta) -> list[timedelta]:
    """Zones differ by multiples of 15 minutes. Simple offsets come first and win a tie."""
    quarter = timedelta(minutes=15)
    found = {quarter * n for n in range(-14 * 4, 14 * 4 + 1)} | {bar, -bar}
    return sorted(found, key=lambda o: (o != _ZERO, o % timedelta(hours=1) != _ZERO, abs(o), o))


def _estimate(left: Sequence[Trade], right: Sequence[Trade], bar: timedelta) -> tuple[timedelta, str]:
    possible = 2 * min(len(left), len(right))
    if possible < 2 * MIN_TRADES:
        return _ZERO, "too few trades"
    scores = [(same_bars(left, right, offset, bar), offset) for offset in _candidates(bar)]
    best, offset = max(scores, key=lambda s: s[0])  # the first of equals
    zero = scores[0][0]
    if offset == _ZERO:
        return _ZERO, "no offset"
    if 2 * best < possible:
        return _ZERO, "no offset fits half of the trades"
    if 2 * zero > best:
        return _ZERO, "no offset clearly better than none"
    rival = max((score for score, other in scores if abs(other - offset) >= bar), default=0)
    if 10 * rival > 8 * best:
        return _ZERO, "several offsets fit equally well"
    return offset, "established"


def find_alignment(left: Sequence[Trade], right: Sequence[Trade], config: Config) -> Alignment:
    groups: dict[str, tuple[list[Trade], list[Trade]]] = {}
    for index, trades in enumerate((left, right)):
        for trade in trades:
            groups.setdefault(season(trade.entry_time.date()), ([], []))[index].append(trade)
    estimates = {
        name: _estimate(a, b, config.bar) if config.align else (_ZERO, "not searched")
        for name, (a, b) in groups.items()
    }
    established = sorted({offset for offset, status in estimates.values() if status == "established"})

    seasons = []
    for name, (a, b) in groups.items():
        offset, status = estimates[name]
        before = same_bars(a, b, _ZERO, config.bar)
        if status == "too few trades" and established and a and b:
            best, candidate = max((same_bars(a, b, o, config.bar), o) for o in established)
            if best > before and best >= min(len(a), len(b)):  # half of all entries and exits
                offset, status = candidate, "few trades, confirms an offset of another season"
        after = same_bars(a, b, offset, config.bar)
        seasons.append(SeasonOffset(name, len(a), len(b), offset, before, after, status))

    used = {s.offset for s in seasons if s.left and s.right}
    kind: Kind
    if not any(used):
        kind = "none"
    elif len(used) > 1:
        kind = "seasonal"
    else:
        kind = "one bar" if abs(next(iter(used))) == config.bar else "constant"
    return Alignment(kind, tuple(seasons))
