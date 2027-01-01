"""One-to-one matching by side and time window, then price, size and the rest.

Within every group of trades that could belong together the assignment with the lowest total cost is found, so the
result does not depend on the order of the lists. Costs are integers compared position by position, like a tuple:

1. anomalies: an entry in another bar, or an entry price outside the fill limit
2. distance of the entries in bars
3. relative distance of the entry prices, 4. of the sizes, 5. distance of the exits, 6. of the results

Leaving two trades unmatched costs a little more than two anomalies, so one exact pair is
preferred to two doubtful ones.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from decimal import Decimal

from parity.align import bar_index
from parity.config import Config
from parity.model import ParityError, Trade

MAX_GROUP = 300
_BASE = 10**12  # one digit of the cost; values are capped so that a sum never carries over
_CAP = 10**9
_INFINITE = 10 ** (12 * 7)


def _ratio(a: Decimal | None, b: Decimal | None) -> int:
    """Relative difference in parts per million."""
    if a is None or b is None or a == b:
        return 0
    return min(int(abs(a - b) / max(abs(a), abs(b)) * 1_000_000), _CAP)


def pair_cost(a: Trade, b: Trade, config: Config) -> int | None:
    distance = abs(bar_index(a.entry_time, config.bar) - bar_index(b.entry_time, config.bar))
    if a.side != b.side or distance > config.window_bars:
        return None
    price = _ratio(a.entry_price, b.entry_price)
    anomalies = (distance > 0) + (price > config.max_fill_percent * 10_000)
    exits = abs(bar_index(a.exit_time, config.bar) - bar_index(b.exit_time, config.bar))
    digits = (
        anomalies * config.window_bars + distance,
        price,
        _ratio(a.qty, b.qty),
        min(exits, _CAP),
        _ratio(a.pnl, b.pnl),
    )
    cost = 0
    for digit in digits:
        cost = cost * _BASE + digit
    return cost


def unmatched_cost(config: Config) -> int:
    """Cost of leaving one trade of each list unmatched."""
    return (2 * config.window_bars + 2) * _BASE**4


def match(left: Sequence[Trade], right: Sequence[Trade], config: Config) -> list[tuple[int, int]]:
    """Index pairs (left, right)."""
    pairs: list[tuple[int, int]] = []
    for side in ("buy", "sell"):
        a = sorted((bar_index(t.entry_time, config.bar), i) for i, t in enumerate(left) if t.side == side)
        b = sorted((bar_index(t.entry_time, config.bar), i) for i, t in enumerate(right) if t.side == side)
        for group_a, group_b in _groups(a, b, config.window_bars):
            pairs += _assign(group_a, group_b, left, right, config)
    return sorted(pairs)


def _groups(a: list[tuple[int, int]], b: list[tuple[int, int]], window: int) -> list[tuple[list[int], list[int]]]:
    """Split where the gap between neighbouring entries of both lists exceeds the window."""
    merged = sorted([(bar, 0, i) for bar, i in a] + [(bar, 1, i) for bar, i in b])
    found: list[tuple[list[int], list[int]]] = []
    previous = None
    for bar, which, index in merged:
        if previous is None or bar - previous > window:
            found.append(([], []))
        found[-1][which].append(index)
        previous = bar
    return [g for g in found if g[0] and g[1]]


def _assign(
    a: list[int], b: list[int], left: Sequence[Trade], right: Sequence[Trade], config: Config
) -> list[tuple[int, int]]:
    if max(len(a), len(b)) > MAX_GROUP:
        raise ParityError(
            f"{max(len(a), len(b))} trades lie within {config.window_bars} bars of each other; "
            "use a smaller window or a smaller bar"
        )
    skip = unmatched_cost(config)
    size = max(len(a), len(b))
    cost = [[skip] * size for _ in range(size)]
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            value = pair_cost(left[x], right[y], config)
            if value is not None:
                cost[i][j] = min(value, skip)
    # A pair that costs as much as two unmatched trades is not a pair.
    chosen = _hungarian(cost)
    return [(a[i], b[j]) for i, j in enumerate(chosen) if i < len(a) and j < len(b) and cost[i][j] < skip]


def _hungarian(cost: list[list[int]]) -> list[int]:
    """Column of every row in the cheapest complete assignment of a square matrix, O(n^3), exact integers."""
    n = len(cost)
    u, v = [0] * (n + 1), [0] * (n + 1)
    row_of = [0] * (n + 1)  # 1-based; column 0 is the virtual start
    for row in range(1, n + 1):
        row_of[0], column = row, 0
        least = [_INFINITE] * (n + 1)
        previous = [0] * (n + 1)
        used = [False] * (n + 1)
        while row_of[column]:
            used[column] = True
            current, delta, following = row_of[column], _INFINITE, 0
            for j in range(1, n + 1):
                if used[j]:
                    continue
                reduced = cost[current - 1][j - 1] - u[current] - v[j]
                if reduced < least[j]:
                    least[j], previous[j] = reduced, column
                if least[j] < delta:
                    delta, following = least[j], j
            for j in range(n + 1):
                if used[j]:
                    u[row_of[j]] += delta
                    v[j] -= delta
                else:
                    least[j] -= delta
            column = following
        while column:
            row_of[column] = row_of[previous[column]]
            column = previous[column]
    result = [0] * n
    for j in range(1, n + 1):
        result[row_of[j] - 1] = j - 1
    return result


def holding_at(trades: Sequence[Trade], moment_trade: Trade) -> Trade | None:
    """A position of ``trades`` (sorted by entry) that is open when ``moment_trade`` is entered."""
    entries = [t.entry_time for t in trades]
    last = bisect_right(entries, moment_trade.entry_time)
    first = bisect_left(entries, moment_trade.entry_time)
    for trade in reversed(trades[max(0, first - 1) : last]):
        if trade.entry_time < moment_trade.entry_time < trade.exit_time:
            return trade
    return None
