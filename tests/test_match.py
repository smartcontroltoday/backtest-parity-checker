from __future__ import annotations

import itertools
import random
from datetime import timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from helpers import mt5, trade
from parity import Config, ParityError, Trade
from parity.match import MAX_GROUP, match, pair_cost, unmatched_cost

CONFIG = Config()


def names(left: list[Trade], right: list[Trade], config: Config = CONFIG) -> set[tuple[str, str]]:
    return {(left[i].trade_id, right[j].trade_id) for i, j in match(left, right, config)}


def test_side_and_window_are_hard_limits() -> None:
    assert names([trade("a", 0)], [trade("x", 0, side="sell")]) == set()
    assert names([trade("a", 0)], [trade("x", 6)]) == {("a", "x")}
    assert names([trade("a", 0)], [trade("x", 7)]) == set()


def test_neighbours_do_not_stretch_the_window() -> None:
    left = [trade("a", 0), trade("b", 5)]
    right = [trade("y", 5), trade("x", 7)]
    assert names(left, right) == {("b", "y")}


def test_close_trades_are_matched_by_price_when_the_bar_is_the_same() -> None:
    left = [trade("a", 0, price="100"), trade("b", 0, price="100.05"), trade("c", 0, price="100.02")]
    right = [trade("y", 0, price="100.05"), trade("z", 0, price="100.03"), trade("x", 0, price="100")]
    assert names(left, right) == {("a", "x"), ("b", "y"), ("c", "z")}


def test_close_trades_are_matched_by_size_when_time_and_price_are_the_same() -> None:
    left = [trade("a", 0, qty="1"), trade("b", 0, qty="2")]
    assert names(left, [trade("y", 0, qty="2"), trade("x", 0, qty="1")]) == {("a", "x"), ("b", "y")}


def test_a_missing_trade_does_not_shift_its_neighbours() -> None:
    """A greedy or order-based matcher would pair a-y and b-z."""
    left = [trade("a", 0), trade("b", 3), trade("c", 6)]
    right = [trade("y", 3), trade("z", 6), trade("w", 9)]
    assert names(left, right) == {("b", "y"), ("c", "z")}


def test_shifted_trades_are_followed_when_prices_show_it() -> None:
    left = [trade("a", 0, price="100"), trade("b", 1, price="105")]
    right = [trade("x", 1, price="100"), trade("y", 2, price="105")]
    assert names(left, right) == {("a", "x"), ("b", "y")}


def test_a_greedy_choice_is_not_enough() -> None:
    """x is nearest to b, but then a or y stays alone although both pairs are possible."""
    left = [trade("a", 0), trade("b", 6)]
    right = [trade("x", 4), trade("y", 10)]
    assert names(left, right) == {("a", "x"), ("b", "y")}


def small_lists() -> st.SearchStrategy[list[Trade]]:
    one = st.builds(
        lambda hour, side, price, qty: trade("t", hour, side=side, price=str(price), qty=str(qty)),
        st.integers(0, 12),
        st.sampled_from(["buy", "sell"]),
        st.sampled_from([Decimal("100"), Decimal("100.05"), Decimal("101")]),
        st.integers(1, 2),
    )
    return st.lists(one, max_size=5)


def total(pairs: list[tuple[int, int]], left: list[Trade], right: list[Trade]) -> int:
    skip = unmatched_cost(CONFIG)
    cost = skip * (len(left) + len(right) - 2 * len(pairs))  # doubled, because skip counts two trades
    for i, j in pairs:
        value = pair_cost(left[i], right[j], CONFIG)
        assert value is not None
        cost += 2 * value
    return cost


@given(small_lists(), small_lists())
@settings(max_examples=150, deadline=None)
def test_matching_is_one_to_one_and_the_cheapest_possible(left: list[Trade], right: list[Trade]) -> None:
    pairs = match(left, right, CONFIG)
    assert len({i for i, _ in pairs}) == len({j for _, j in pairs}) == len(pairs)
    best = None
    for size in range(min(len(left), len(right)) + 1):
        for chosen in itertools.combinations(range(len(left)), size):
            for partner in itertools.permutations(range(len(right)), size):
                option = list(zip(chosen, partner, strict=True))
                if all(pair_cost(left[i], right[j], CONFIG) is not None for i, j in option):
                    cost = total(option, left, right)
                    best = cost if best is None else min(best, cost)
    assert total(pairs, left, right) == best


def test_order_of_the_files_does_not_matter() -> None:
    left, right = list(mt5().trades), list(mt5().trades)
    random.Random(5).shuffle(right)
    assert {(a, b) for a, b in names(left, right) if a == b} == names(left, right)
    assert len(names(left, right)) == 242


def test_too_dense_lists_are_refused_instead_of_running_for_hours() -> None:
    crowd = [trade(str(i), 0) for i in range(MAX_GROUP + 1)]
    with pytest.raises(ParityError, match="smaller window"):
        match(crowd, crowd, CONFIG)


def test_config_is_checked() -> None:
    for minutes in (0, 7, 240):
        with pytest.raises(ParityError, match="bar"):
            Config(bar=timedelta(minutes=minutes))
    with pytest.raises(ParityError, match="window"):
        Config(window_bars=1, max_shift_bars=2)
    with pytest.raises(ParityError, match="tolerances"):
        Config(pnl_tolerance=Decimal(-1))
