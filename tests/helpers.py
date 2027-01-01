from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

from parity import Trade, TradeList, load
from parity.model import Side
from parity.timezones import Zone

FIXTURES = Path(__file__).parent / "fixtures"
REAL = FIXTURES / "real"
SYNTHETIC = FIXTURES / "synthetic"
MT5_REPORT = REAL / "ema_rsi_atr_report.htm"
BROKER = Zone.parse("America/New_York+07:00")
NEW_YORK = Zone.parse("America/New_York")
HOUR = timedelta(hours=1)


@cache
def mt5() -> TradeList:
    """The 242 real trades. Injected differences start from them."""
    return load(MT5_REPORT, zone=BROKER, contract_size=Decimal(100))


def listed(trades: Sequence[Trade]) -> TradeList:
    return TradeList("made", "test", tuple(trades))


def gross(t: Trade) -> Decimal:
    assert t.entry_price is not None
    assert t.exit_price is not None
    return t.direction * (t.exit_price - t.entry_price) * t.qty


def settle(t: Trade) -> Trade:
    """Result that follows from prices, size and costs."""
    return replace(t, pnl=gross(t) + (t.swap or 0) - (t.commission or 0))


def trade(
    name: str, hour: float, side: Side = "buy", price: str = "100", qty: str = "1", length: float = 3, **more: Any
) -> Trade:
    start = datetime(2026, 2, 3, tzinfo=UTC) + timedelta(hours=hour)
    return Trade(
        trade_id=name,
        symbol=None,
        side=side,
        qty=Decimal(qty),
        entry_time=start,
        entry_price=Decimal(price),
        exit_time=start + timedelta(hours=length),
        exit_price=Decimal(price) + 1,
        **more,
    )
