"""The whole comparison: align, match, classify, count."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from statistics import median

from parity.align import Alignment, bar_index, find_alignment
from parity.classify import CLASSES, Class, Difference, Spread, classify, find_spread, quantity_step
from parity.config import Config
from parity.match import holding_at, match
from parity.model import ParityError, Trade, TradeList

__all__ = ["Config", "Pair", "Report", "compare"]


@dataclass(frozen=True, slots=True)
class Pair:
    left: Trade | None
    right: Trade | None  # as read, before the alignment
    differences: tuple[Difference, ...]
    notes: tuple[str, ...]

    @property
    def classes(self) -> frozenset[Class]:
        return frozenset(d.cls for d in self.differences)


@dataclass(frozen=True, slots=True)
class Report:
    left: TradeList
    right: TradeList
    config: Config
    alignment: Alignment
    spread: Spread | None
    pairs: tuple[Pair, ...]
    inside_bar: int  # matched trades whose times differ only inside a bar

    @property
    def matched(self) -> tuple[Pair, ...]:
        return tuple(p for p in self.pairs if p.left and p.right)

    @property
    def identical(self) -> bool:
        return not any(p.differences for p in self.pairs)

    def trades_by_class(self) -> dict[Class, int]:
        """A trade with several classes is counted in each of them."""
        found = Counter(c for p in self.pairs for c in p.classes)
        return {c: found[c] for c in CLASSES}

    def by_field(self) -> list[tuple[Class, str, int, Decimal | None]]:
        """(class, field, trades, sum of the money effects or None if no effect is known)."""
        order = list(CLASSES)
        groups: dict[tuple[Class, str], list[Decimal | None]] = {}
        for pair in self.pairs:
            for d in pair.differences:
                groups.setdefault((d.cls, d.field), []).append(d.effect)
        rows = []
        for (cls, field), effects in sorted(groups.items(), key=lambda g: (order.index(g[0][0]), g[0][1])):
            known = [e for e in effects if e is not None]
            rows.append((cls, field, len(effects), sum(known, Decimal(0)) if known else None))
        return rows

    def result_gaps(self) -> tuple[int, Decimal, Decimal] | None:
        """(pairs, median, maximum) of the absolute difference of the results, where both lists give one."""
        gaps = [
            abs(p.right.pnl - p.left.pnl)
            for p in self.pairs
            if p.left and p.right and p.left.pnl is not None and p.right.pnl is not None
        ]
        return (len(gaps), median(gaps), max(gaps)) if gaps else None


def _sorted(trades: tuple[Trade, ...]) -> list[Trade]:
    return sorted(trades, key=lambda t: (t.entry_time, t.exit_time))


def compare(left: TradeList, right: TradeList, config: Config | None = None) -> Report:
    """Differences are described as "right compared with left"."""
    config = config or Config()
    symbols = left.symbol(), right.symbol()
    if symbols[0] and symbols[1] and symbols[0] != symbols[1]:
        raise ParityError(f"different symbols: {symbols[0]} in {left.name}, {symbols[1]} in {right.name}")

    a, raw = _sorted(left.trades), _sorted(right.trades)
    alignment = find_alignment(a, raw, config)
    aligned = sorted(((alignment.apply(t), t) for t in raw), key=lambda p: (p[0].entry_time, p[0].exit_time))
    b, raw = [p[0] for p in aligned], [p[1] for p in aligned]

    index = match(a, b, config)
    spread = find_spread([(a[i], b[j]) for i, j in index], config)
    step = config.qty_step or max(quantity_step(a), quantity_step(b))
    found: list[tuple[Trade, Pair]] = []
    inside = 0
    for i, j in index:
        differences, notes = classify(a[i], raw[j], b[j], alignment, spread, step, config)
        inside += any(
            x != y and bar_index(x, config.bar) == bar_index(y, config.bar)
            for x, y in ((a[i].entry_time, b[j].entry_time), (a[i].exit_time, b[j].exit_time))
        )
        found.append((a[i], Pair(a[i], raw[j], tuple(differences), tuple(notes))))
    used_a, used_b = {i for i, _ in index}, {j for _, j in index}
    for i, trade in enumerate(a):
        if i not in used_a:
            found.append((trade, Pair(trade, None, (_single("missing_trade", trade),), _hints(trade, b, "right"))))
    for j, trade in enumerate(b):
        if j not in used_b:
            found.append((trade, Pair(None, raw[j], (_single("extra_trade", trade),), _hints(trade, a, "left"))))
    found.sort(key=lambda p: (p[0].entry_time, p[1].left is None))
    return Report(left, right, config, alignment, spread, tuple(p for _, p in found), inside)


def _single(cls: Class, trade: Trade) -> Difference:
    text = f"{trade.side} {trade.entry_time:%Y-%m-%d %H:%M}"
    missing = cls == "missing_trade"
    effect = trade.pnl if trade.pnl is None or not missing else -trade.pnl
    return Difference(cls, "trade", text if missing else "", "" if missing else text, CLASSES[cls], effect)


def _hints(trade: Trade, other: list[Trade], name: str) -> tuple[str, ...]:
    """Observations next to an unmatched trade. They are not a cause."""
    if not other:
        return (f"the {name} list is empty",)
    checks: list[tuple[Callable[[], bool], str]] = [
        (lambda: trade.entry_time < other[0].entry_time, f"before the first trade of the {name} list"),
        (lambda: trade.entry_time > other[-1].entry_time, f"after the last trade of the {name} list"),
    ]
    hints = [text for check, text in checks if check()]
    held = holding_at(other, trade)
    if held:
        hints.append(f"the {name} list holds trade {held.trade_id} ({held.side}) at this moment")
    return tuple(hints)
