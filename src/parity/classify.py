"""Name the differences of a matched pair.

A class is given only when the numbers show its pattern. Everything else is ``unexplained``; that is a result, not a
failure. Money effects are "right minus left" in quote currency.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from statistics import median
from typing import Literal

from parity.align import Alignment, bar_index
from parity.config import Config
from parity.model import Side, Trade

Class = Literal[
    "timezone_offset", "bar_timing_shift", "spread_commission", "fill_price",
    "size_rounding", "missing_trade", "extra_trade", "unexplained",
]  # fmt: skip
CLASSES: dict[Class, str] = {
    "timezone_offset": "the whole list is shifted in time by the offset of a wrong zone",
    "bar_timing_shift": "entry or exit lies in a neighbouring bar",
    "spread_commission": "commission or swap differs, or buys and sells show a constant spread",
    "fill_price": "same bar, another price within the fill limit",
    "size_rounding": "sizes differ by less than one quantity step",
    "missing_trade": "only in the left list",
    "extra_trade": "only in the right list",
    "unexplained": "a difference that fits none of the patterns",
}
_ZERO = Decimal(0)
_MIN_LEGS = 5


@dataclass(frozen=True, slots=True)
class Difference:
    cls: Class
    field: str
    left: str
    right: str
    detail: str
    effect: Decimal | None = None


@dataclass(frozen=True, slots=True)
class Spread:
    """Median price difference (right minus left) of executions by side."""

    buy: Decimal
    sell: Decimal

    def fits(self, side: Side, delta: Decimal, config: Config) -> bool:
        expected = self.buy if side == "buy" else self.sell
        if abs(expected) <= config.price_tolerance:
            return False
        return abs(delta - expected) <= max(abs(expected) / 2, config.price_tolerance)


def _bars(a: Trade, b: Trade, name: str, config: Config) -> int:
    return bar_index(getattr(b, name), config.bar) - bar_index(getattr(a, name), config.bar)


def find_spread(pairs: Sequence[tuple[Trade, Trade]], config: Config) -> Spread | None:
    """Buys at the ask against buys at the bid shift all buys by about the same amount, and not the sells.

    Only entries are used: they are market orders, while stop and target prices also depend on the entry. At least
    ``_MIN_LEGS`` entries of each side are needed and 80 % of each side must lie near its median.
    """
    deltas: dict[Side, list[Decimal]] = {"buy": [], "sell": []}
    for a, b in pairs:
        if a.entry_price is not None and b.entry_price is not None and _bars(a, b, "entry_time", config) == 0:
            deltas[a.side].append(b.entry_price - a.entry_price)
    if min(map(len, deltas.values())) < _MIN_LEGS:
        return None
    middle = {side: median(values) for side, values in deltas.items()}
    spread = middle["buy"] - middle["sell"]
    if abs(spread) <= config.price_tolerance:
        return None
    for side, values in deltas.items():
        near = sum(abs(v - middle[side]) <= max(abs(spread) / 4, config.price_tolerance) for v in values)
        if 10 * near < 8 * len(values):
            return None
    return Spread(middle["buy"], middle["sell"])


def quantity_step(trades: Sequence[Trade]) -> Decimal:
    """The finest decimal step that a list uses: 0.01 for 0.1 and 0.25, 1 for 10 and 250."""
    exponents = [t.qty.normalize().as_tuple().exponent for t in trades]
    return Decimal(1).scaleb(min([0, *(e for e in exponents if isinstance(e, int))]))


def classify(
    a: Trade, raw: Trade, b: Trade, alignment: Alignment, spread: Spread | None, step: Decimal, config: Config
) -> tuple[list[Difference], list[str]]:
    """``raw`` is the right trade as read, ``b`` the same trade after the alignment."""
    found: list[Difference] = []
    notes: list[str] = []
    offset = b.entry_time - raw.entry_time
    if offset:
        found.append(_offset(a, raw, offset, alignment, config))

    for leg in ("entry", "exit"):
        found += _leg(a, b, leg, spread, config, notes)
    if a.exit_reason and b.exit_reason and a.exit_reason != b.exit_reason:
        notes.append(f"exit reason differs: {a.exit_reason} / {b.exit_reason}")
    if a.qty != b.qty:
        found.append(_size(a, b, step))
    found += _costs(a, b, config, notes)
    return found, notes


def hours(offset: timedelta) -> str:
    minutes = round(abs(offset).total_seconds() / 60)
    return f"{'-' if offset < timedelta(0) else '+'}{minutes // 60}:{minutes % 60:02d} h"


def _offset(a: Trade, raw: Trade, offset: timedelta, alignment: Alignment, config: Config) -> Difference:
    if alignment.kind == "one bar":
        cls: Class = "bar_timing_shift"
        detail = f"the whole list is shifted by one bar; add {hours(offset)}"
        if config.bar == timedelta(hours=1):
            detail += ". On H1 a one-hour zone error looks the same"
    else:
        cls = "timezone_offset"
        detail = f"add {hours(offset)} to the right list"
        if alignment.kind == "seasonal":
            detail += " in this season; other seasons need another offset"
    return Difference(cls, "times", f"{a.entry_time:%Y-%m-%d %H:%M}", f"{raw.entry_time:%Y-%m-%d %H:%M}", detail)


def _leg(
    a: Trade, b: Trade, leg: Literal["entry", "exit"], spread: Spread | None, config: Config, notes: list[str]
) -> list[Difference]:
    shift = _bars(a, b, f"{leg}_time", config)
    price_a: Decimal | None = getattr(a, f"{leg}_price")
    price_b: Decimal | None = getattr(b, f"{leg}_price")
    delta = None if price_a is None or price_b is None else price_b - price_a
    sign = -a.direction if leg == "entry" else a.direction
    effect = None if delta is None else sign * delta * b.qty

    if shift:
        detail = f"{shift:+d} bar{'s' if abs(shift) > 1 else ''}"
        if abs(shift) > config.max_shift_bars:
            detail += f", more than {config.max_shift_bars}"
        if delta:
            detail += f"; the price differs by {delta:+f}, which belongs to the other bar"
        elif delta is None:
            detail += "; price not given in both lists"
        cls: Class = "bar_timing_shift" if abs(shift) <= config.max_shift_bars else "unexplained"
        before, after = (f"{getattr(t, f'{leg}_time'):%Y-%m-%d %H:%M}" for t in (a, b))
        return [Difference(cls, f"{leg} time", before, after, detail, effect)]
    if delta is None:
        notes.append(f"{leg} price not compared: not given in both lists")
        return []
    if abs(delta) <= config.price_tolerance:
        return []
    assert price_a is not None
    side: Side = a.side if leg == "entry" else ("sell" if a.side == "buy" else "buy")
    percent = abs(delta) / abs(price_a) * 100 if price_a else None
    if spread and spread.fits(side, delta, config):
        cls, detail = "spread_commission", f"{delta:+f}, the constant difference of {side} executions in these lists"
    elif percent is not None and percent <= config.max_fill_percent:
        cls, detail = "fill_price", f"{delta:+f} ({percent:.3f} %)"
    else:
        size = "" if percent is None else f" ({percent:.3f} %)"
        cls, detail = "unexplained", f"{delta:+f}{size}, more than {config.max_fill_percent} % in the same bar"
    return [Difference(cls, f"{leg} price", f"{price_a:f}", f"{price_b:f}", detail, effect)]


def _size(a: Trade, b: Trade, step: Decimal) -> Difference:
    gap = abs(a.qty - b.qty)
    effect = None
    if a.entry_price is not None and a.exit_price is not None:
        effect = (b.qty - a.qty) * a.direction * (a.exit_price - a.entry_price)
    if gap < step:
        return Difference(
            "size_rounding", "size", f"{a.qty:f}", f"{b.qty:f}", f"less than one step of {step:f}", effect
        )
    detail = f"{b.qty / a.qty:.6g} times the left size, not a rounding to {step:f}"
    ratio = (b.qty / a.qty).normalize()
    if ratio.as_tuple().digits == (1,):
        detail += "; check the contract size of both lists"
    return Difference("unexplained", "size", f"{a.qty:f}", f"{b.qty:f}", detail, effect)


def _costs(a: Trade, b: Trade, config: Config, notes: list[str]) -> list[Difference]:
    found = []
    known, one_sided = _ZERO, _ZERO  # effect of costs given in both lists / in one list only
    for name, sign in (("commission", -1), ("swap", 1)):
        x: Decimal | None = getattr(a, name)
        y: Decimal | None = getattr(b, name)
        if x is not None and y is not None:
            if x != y:
                effect = sign * (y - x)
                known += effect
                found.append(Difference("spread_commission", name, f"{x:f}", f"{y:f}", f"{y - x:+f}", effect))
        elif x or y:
            one_sided += sign * ((y or _ZERO) - (x or _ZERO))
            notes.append(f"{name} is given in one list only: {x if y is None else y:f}")

    if a.pnl is None or b.pnl is None:
        return found
    delta = b.pnl - a.pnl
    if abs(delta) <= config.pnl_tolerance:
        return found
    gross = [
        None if t.entry_price is None or t.exit_price is None else t.direction * (t.exit_price - t.entry_price) * t.qty
        for t in (a, b)
    ]
    rest = delta - known
    if gross[0] is not None and gross[1] is not None:
        rest -= gross[1] - gross[0]
    if abs(rest) <= config.pnl_tolerance:
        return found  # follows from the differences already listed
    values = f"{a.pnl:f}", f"{b.pnl:f}"
    if one_sided and abs(rest - one_sided) <= config.pnl_tolerance:
        detail = "equals the cost that only one list contains"
        return [*found, Difference("spread_commission", "result", *values, detail, rest)]
    if None in gross:
        detail = "prices are missing, so the cause cannot be determined"
    else:
        detail = "does not follow from prices, size and costs; check contract size and currency"
    return [*found, Difference("unexplained", "result", *values, f"{rest:+f}: {detail}", rest)]
