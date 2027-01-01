"""Differences are injected into the 242 real MetaTrader trades and must come back with the right class."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from helpers import HOUR, listed, mt5, settle, trade
from parity import Config, Report, Trade, compare
from parity.classify import CLASSES, Class

BASE = [replace(t, trade_id=f"m{i}") for i, t in enumerate(mt5().trades)]
LONG = [i for i, t in enumerate(BASE) if t.exit_time - t.entry_time > 3 * HOUR]
D = Decimal


def classes(report: Report) -> dict[str, set[Class]]:
    """Classes of every trade that has any, by trade id."""
    return {(p.left or p.right).trade_id: set(p.classes) for p in report.pairs if p.classes}  # type: ignore[union-attr]


def changed(edits: dict[int, Callable[[Trade], Trade]]) -> Report:
    return compare(listed(BASE), listed([edits[i](t) if i in edits else t for i, t in enumerate(BASE)]))


def fill_exit(t: Trade) -> Trade:
    assert t.exit_price is not None
    return settle(replace(t, exit_price=t.exit_price + D("0.37")))


def late_entry(t: Trade) -> Trade:
    return replace(t, entry_time=t.entry_time + HOUR)


def smaller(t: Trade) -> Trade:
    return settle(replace(t, qty=D("9.97")))


def commission(t: Trade) -> Trade:
    return settle(replace(t, commission=D("0.70")))


def other_result(t: Trade) -> Trade:
    assert t.pnl is not None
    return replace(t, pnl=t.pnl + 5)


# The pnl of the base follows from its prices, so a recomputed one differs only by what was injected.
def test_base_is_consistent() -> None:
    assert [settle(t).pnl for t in BASE] == [t.pnl for t in BASE]


def test_identical_lists_give_zero_differences() -> None:
    report = compare(listed(BASE), listed(BASE))
    assert report.identical
    assert len(report.matched) == 242
    assert set(report.trades_by_class().values()) == {0}
    assert report.by_field() == []


INJECTIONS: dict[Class, Callable[[Trade], Trade]] = {
    "fill_price": fill_exit,
    "bar_timing_shift": late_entry,
    "size_rounding": smaller,
    "spread_commission": commission,
    "unexplained": other_result,
}


@pytest.mark.parametrize("cls", INJECTIONS)
def test_one_injected_difference_is_found_and_nothing_else(cls: Class) -> None:
    chosen = [LONG[3], LONG[50], LONG[-1]]
    assert classes(changed(dict.fromkeys(chosen, INJECTIONS[cls]))) == {f"m{i}": {cls} for i in chosen}


def test_swap_is_a_cost() -> None:
    i = LONG[7]
    report = changed({i: lambda t: settle(replace(t, swap=D("-9.99")))})
    assert classes(report) == {f"m{i}": {"spread_commission"}}


def test_missing_and_extra_trades() -> None:
    extra = trade("new", 0)  # 2026-02-03 00:00
    left = [t for t in BASE if abs(t.entry_time - extra.entry_time) > 24 * HOUR]
    report = compare(listed(left), listed([*left[:10], *left[11:], replace(extra, symbol="XAUUSD")]))
    assert classes(report) == {left[10].trade_id: {"missing_trade"}, "new": {"extra_trade"}}


def shifted(hours: float) -> list[Trade]:
    step = timedelta(hours=hours)
    return [replace(t, entry_time=t.entry_time + step, exit_time=t.exit_time + step) for t in BASE]


@pytest.mark.parametrize("hours", [-7, -3, 2, 5.5, 9])
def test_wrong_fixed_offset(hours: float) -> None:
    report = compare(listed(BASE), listed(shifted(hours)))
    assert report.alignment.kind == "constant"
    assert {s.offset for s in report.alignment.seasons} == {-timedelta(hours=hours)}
    assert report.trades_by_class() == {c: 242 if c == "timezone_offset" else 0 for c in CLASSES}


def relabelled(zone: str) -> list[Trade]:
    """Wall-clock times of a zone, wrongly declared as UTC."""

    def wall(moment: datetime) -> datetime:
        return moment.astimezone(ZoneInfo(zone)).replace(tzinfo=UTC)

    return [replace(t, entry_time=wall(t.entry_time), exit_time=wall(t.exit_time)) for t in BASE]


@pytest.mark.parametrize(
    ("zone", "offsets"),
    [
        # US/EU season of the trade: winter/winter, summer/winter, summer/summer
        ("America/New_York", (5, 4, 4)),
        ("Europe/Berlin", (-1, -1, -2)),
        ("Europe/London", (0, 0, -1)),
    ],
)
def test_offset_that_depends_on_summer_time(zone: str, offsets: tuple[int, int, int]) -> None:
    report = compare(listed(BASE), listed(relabelled(zone)))
    assert report.alignment.kind == "seasonal"
    found = {s.season: s.offset // HOUR for s in report.alignment.seasons}
    names = ("US winter, EU winter", "US summer, EU winter", "US summer, EU summer")
    assert tuple(found[n] for n in names) == offsets
    counts = report.trades_by_class()
    assert len(report.matched) == 242
    assert counts.pop("timezone_offset") == (242 if offsets[0] else found_in_summer(report))
    assert set(counts.values()) == {0}


def found_in_summer(report: Report) -> int:
    return next(s.right for s in report.alignment.seasons if s.season == "US summer, EU summer")


def test_every_trade_one_bar_late_is_a_bar_shift_and_says_that_it_is_ambiguous() -> None:
    report = compare(listed(BASE), listed(shifted(1)))
    assert report.alignment.kind == "one bar"
    assert report.trades_by_class()["bar_timing_shift"] == 242
    assert report.trades_by_class()["timezone_offset"] == 0
    assert "one-hour zone error looks the same" in report.pairs[0].differences[0].detail


def test_few_trades_do_not_establish_an_offset() -> None:
    report = compare(listed(BASE[:4]), listed(shifted(9)[:4]))
    assert report.alignment.kind == "none"
    assert report.trades_by_class()["timezone_offset"] == 0


def test_entries_in_the_next_bar_with_unchanged_exits_are_not_an_offset() -> None:
    chosen = [BASE[i] for i in LONG]
    report = compare(listed(chosen), listed([late_entry(t) for t in chosen]))
    assert report.alignment.kind == "none"
    assert report.trades_by_class()["bar_timing_shift"] == len(chosen)


def test_constant_spread_is_told_apart_from_other_fills() -> None:
    def ask(t: Trade) -> Trade:
        assert t.entry_price is not None
        assert t.exit_price is not None
        extra = D("0.30")
        if t.side == "buy":
            return settle(replace(t, entry_price=t.entry_price + extra))
        return settle(replace(t, exit_price=t.exit_price + extra))

    index = next(i for i, t in enumerate(BASE) if t.side == "buy")
    right = [ask(t) for t in BASE]
    right[index] = fill_exit(right[index])
    report = compare(listed(BASE), listed(right))
    assert report.spread is not None
    assert (report.spread.buy, report.spread.sell) == (D("0.30"), D(0))
    found = classes(report)
    assert found.pop(f"m{index}") == {"spread_commission", "fill_price"}
    assert len(found) == 241
    assert set(map(frozenset, found.values())) == {frozenset({"spread_commission"})}


def test_equal_shift_of_buys_and_sells_is_not_a_spread() -> None:
    right = [
        replace(t, entry_price=t.entry_price + D("0.3"), exit_price=t.exit_price + D("0.3"))  # type: ignore[operator]
        for t in BASE
    ]
    report = compare(listed(BASE), listed(right))
    assert report.spread is None
    assert report.trades_by_class()["fill_price"] == 242
    assert report.trades_by_class()["unexplained"] == 0


def test_scattered_price_differences_are_not_a_spread() -> None:
    """Buys differ on average and sells do not, but the buys do not agree on an amount."""

    def scattered(i: int, t: Trade) -> Trade:
        assert t.entry_price is not None
        return replace(t, entry_price=t.entry_price + D(i % 11) / 10, pnl=None) if t.side == "buy" else t

    report = compare(listed(BASE), listed([scattered(i, t) for i, t in enumerate(BASE)]))
    assert report.spread is None
    assert report.trades_by_class()["spread_commission"] == 0
    assert report.trades_by_class()["fill_price"] > 100


# --- "unexplained" instead of a forced cause ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("edit", "text"),
    [
        (lambda t: settle(replace(t, exit_price=t.exit_price * D("1.01"))), "in the same bar"),
        (lambda t: replace(t, exit_time=t.exit_time + 5 * HOUR), "more than 1"),
        (lambda t: settle(replace(t, qty=D(8))), "not a rounding"),
        (lambda t: settle(replace(t, qty=D("0.1"))), "check the contract size"),
        (other_result, "does not follow from prices"),
        (lambda t: replace(t, entry_price=None, exit_price=None, pnl=t.pnl + 1), "prices are missing"),
    ],
)
def test_patternless_differences_stay_unexplained(edit: Callable[[Trade], Trade], text: str) -> None:
    i = LONG[11]
    report = changed({i: edit})
    assert classes(report) == {f"m{i}": {"unexplained"}}
    assert any(text in d.detail for p in report.pairs for d in p.differences)


def test_missing_values_are_reported_as_not_compared() -> None:
    i = LONG[11]
    report = changed({i: lambda t: replace(t, entry_price=None, exit_price=None, pnl=None, swap=None)})
    assert report.identical
    notes = [n for p in report.pairs for n in p.notes]
    assert "entry price not compared: not given in both lists" in notes


def test_cost_that_only_one_list_contains() -> None:
    i = next(i for i in LONG if BASE[i].swap)
    report = changed({i: lambda t: replace(t, swap=None, pnl=t.pnl - t.swap)})  # type: ignore[operator]
    assert classes(report) == {f"m{i}": {"spread_commission"}}


# --- Combinations ---------------------------------------------------------------------------------------------------

edits = st.dictionaries(
    st.sampled_from(LONG), st.sets(st.sampled_from(sorted(INJECTIONS)), min_size=1), min_size=1, max_size=12
)


@given(edits, st.sets(st.sampled_from(range(242)), max_size=5), st.integers(0, 3), st.sampled_from([0, 3, -8]))
@settings(max_examples=40, deadline=None)
def test_any_combination_of_injected_differences(
    chosen: dict[int, set[Class]], missing: set[int], extras: int, hours: int
) -> None:
    order: list[Class] = ["bar_timing_shift", "size_rounding", "spread_commission", "fill_price", "unexplained"]
    expected: dict[str, set[Class]] = {}
    right = []
    for i, t in enumerate(BASE):
        if i in missing:
            expected[t.trade_id] = {"missing_trade"}
            continue
        for cls in order:
            if cls in chosen.get(i, ()):
                t = INJECTIONS[cls](t)
                expected.setdefault(t.trade_id, set()).add(cls)
        right.append(t)
    for n in range(extras):  # Saturdays, when nothing else trades
        start = datetime(2025, 1, 4, 12, tzinfo=UTC) + timedelta(weeks=n)
        right.append(replace(BASE[0], trade_id=f"new{n}", entry_time=start, exit_time=start + HOUR))
        expected[f"new{n}"] = {"extra_trade"}
    step = timedelta(hours=hours)
    right = [replace(t, entry_time=t.entry_time + step, exit_time=t.exit_time + step) for t in right]
    if hours:
        for t in right:
            expected.setdefault(t.trade_id, set()).add("timezone_offset")
        for n in range(extras):
            expected[f"new{n}"] = {"extra_trade"}  # without a partner there is no offset to report

    report = compare(listed(BASE), listed(right))
    assert classes(report) == expected
    # The money effects of all differences add up to the difference of the results.
    effects = sum(d.effect for p in report.pairs for d in p.differences if d.effect is not None)
    results = [sum(t.pnl for t in side if t.pnl is not None) for side in (BASE, right)]
    assert effects == results[1] - results[0]


def test_bar_length_is_a_setting() -> None:
    i = LONG[5]
    edit = {i: lambda t: replace(t, entry_time=t.entry_time + timedelta(minutes=16))}
    right = [edit[j](t) if j in edit else t for j, t in enumerate(BASE)]
    assert compare(listed(BASE), listed(right)).identical  # inside the hour
    report = compare(listed(BASE), listed(right), Config(bar=timedelta(minutes=15)))
    assert classes(report) == {f"m{i}": {"bar_timing_shift"}}
