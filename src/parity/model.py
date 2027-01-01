"""The normalised trade: one closed position, entry and exit together."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal

Side = Literal["buy", "sell"]


class ParityError(Exception):
    """The input cannot be used. The message is meant for the person who supplied the file."""


@dataclass(frozen=True, slots=True)
class Trade:
    """``None`` means "the source does not say". It never means zero."""

    trade_id: str
    symbol: str | None
    side: Side  # side of the entry: buy = long position
    qty: Decimal  # units of the instrument (lots x contract size)
    entry_time: datetime
    entry_price: Decimal | None
    exit_time: datetime
    exit_price: Decimal | None
    pnl: Decimal | None = None  # net: after commission and swap
    commission: Decimal | None = None  # cost paid, positive
    swap: Decimal | None = None  # signed: negative = paid, positive = received
    exit_reason: str | None = None  # "sl", "tp", "end", "open" or None

    def __post_init__(self) -> None:
        for name in ("entry_time", "exit_time"):
            if getattr(self, name).utcoffset() != timedelta(0):
                raise ParityError(f"trade {self.trade_id}: {name} is not UTC")
        if self.exit_time < self.entry_time:
            raise ParityError(f"trade {self.trade_id}: exit {self.exit_time} is before entry {self.entry_time}")
        if self.side not in ("buy", "sell"):
            raise ParityError(f"trade {self.trade_id}: side must be buy or sell, got {self.side!r}")
        numbers = (self.qty, self.entry_price, self.exit_price, self.pnl, self.commission, self.swap)
        if any(n is not None and not n.is_finite() for n in numbers):
            raise ParityError(f"trade {self.trade_id}: a number is not finite")
        if self.qty <= 0:
            raise ParityError(f"trade {self.trade_id}: quantity must be positive, got {self.qty}")

    @property
    def direction(self) -> int:
        return 1 if self.side == "buy" else -1


@dataclass(frozen=True, slots=True)
class TradeList:
    name: str
    format: str
    trades: tuple[Trade, ...]
    notes: tuple[str, ...] = ()

    def between(self, start: datetime | None, end: datetime | None) -> TradeList:
        """Trades entered in [start, end)."""
        kept = tuple(
            t for t in self.trades if (start is None or t.entry_time >= start) and (end is None or t.entry_time < end)
        )
        return TradeList(self.name, self.format, kept, self.notes)

    def symbol(self) -> str | None:
        found = {t.symbol for t in self.trades}
        if len(found) > 1:
            raise ParityError(f"{self.name}: several symbols in one list ({', '.join(sorted(map(str, found)))})")
        return next(iter(found), None)


def number(text: str, where: str) -> Decimal:
    """Plain decimal notation only: no thousands separators, no exponent, no NaN."""
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ParityError(f"{where}: {text!r} is not a number") from None
    if not value.is_finite() or not set(text) <= set("+-.0123456789"):
        raise ParityError(f"{where}: {text!r} is not a plain number")
    return value


def utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC)
