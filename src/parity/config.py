"""Tolerances. The defaults are round numbers; ARCHITECTURE.md gives the reasons."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from parity.model import ParityError


@dataclass(frozen=True, slots=True)
class Config:
    bar: timedelta = timedelta(hours=1)  # two times inside one bar count as equal
    window_bars: int = 6  # entries further apart are never the same trade
    max_shift_bars: int = 1  # a larger shift is not explained by bar labels or next-bar execution
    price_tolerance: Decimal = Decimal(0)
    max_fill_percent: Decimal = Decimal("0.1")  # a larger price difference is not called a fill difference
    qty_step: Decimal | None = None  # None: the coarser of the two lists' own steps
    pnl_tolerance: Decimal = Decimal("0.01")
    align: bool = True  # look for a time offset of the whole list

    def __post_init__(self) -> None:
        if not timedelta(minutes=1) <= self.bar <= timedelta(hours=1) or timedelta(hours=1) % self.bar:
            raise ParityError(
                "the bar must be 1 to 60 minutes and divide the hour; use 60 minutes for H4 and D1 charts"
            )
        if self.max_shift_bars < 0 or self.window_bars < self.max_shift_bars:
            raise ParityError("need 0 <= max shift <= window")
        if min(self.price_tolerance, self.max_fill_percent, self.pnl_tolerance) < 0 or (
            self.qty_step is not None and self.qty_step <= 0
        ):
            raise ParityError("tolerances must not be negative and the quantity step must be positive")
