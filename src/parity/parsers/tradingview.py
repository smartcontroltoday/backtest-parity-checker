"""TradingView "List of trades" CSV.

NOT CHECKED AGAINST A REAL EXPORT OF OUR OWN. The columns come from TradingView's documentation and from public
descriptions of the file; docs/TRADINGVIEW_FORMAT.md lists the sources and where they disagree. An unknown
column is an error, so that a changed format is noticed instead of half-read.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from itertools import pairwise

from parity.model import ParityError, Side, Trade, TradeList, number
from parity.parsers.tables import decode, read_rows
from parity.timezones import Zone

UNVERIFIED = "the TradingView parser has not been checked against a real export of our own"

# Column -> the names it has had. "<CUR>" stands for the currency code that TradingView appends.
_NAMES: dict[str, tuple[str, ...]] = {
    "number": ("Trade number", "Trade #"),
    "type": ("Type",),
    "time": ("Date and time", "Date/Time"),
    "signal": ("Signal",),
    "price": ("Price <CUR>", "Price"),
    "qty": ("Size (qty)", "Position size (qty)", "Contracts"),
    "value": ("Size (value)", "Position size (value)"),
    "pnl": ("Net PnL <CUR>", "Net P&L <CUR>", "Profit <CUR>"),
    "return": ("Return %", "Net PnL %", "Net P&L %", "Profit %"),
    "favourable": ("Favorable excursion <CUR>", "Run-up <CUR>"),
    "favourable %": ("Favorable excursion %", "Run-up %"),
    "adverse": ("Adverse excursion <CUR>", "Drawdown <CUR>"),
    "adverse %": ("Adverse excursion %", "Drawdown %"),
    "cumulative": ("Cumulative PnL <CUR>", "Cumulative P&L <CUR>", "Cum. Profit <CUR>"),
    "cumulative %": ("Cumulative PnL %", "Cumulative P&L %", "Cum. Profit %"),
    "duration": ("Duration (bars)",),
}
_REQUIRED = ("number", "type", "time", "price", "qty", "pnl")
_PER_ROW = ("number", "type", "time", "signal", "price")  # the other columns describe the whole trade
_TYPES: dict[str, tuple[str, Side]] = {
    "Entry long": ("entry", "buy"),
    "Exit long": ("exit", "buy"),
    "Entry short": ("entry", "sell"),
    "Exit short": ("exit", "sell"),
}


def looks_like(first_line: str) -> bool:
    return re.match(r'"?Trade (#|number)"?,', first_line) is not None


def _columns(header: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    for index, title in enumerate(header):
        for key, names in _NAMES.items():
            if any(re.fullmatch(re.escape(n).replace("<CUR>", "[A-Z][A-Z0-9]{1,9}"), title) for n in names):
                if key in found:
                    raise ParityError(f"two columns for the same value: {header[found[key]]!r} and {title!r}")
                found[key] = index
                break
        else:
            raise ParityError(f"unknown column {title!r}; the export format may have changed")
    missing = [_NAMES[key][0] for key in _REQUIRED if key not in found]
    if missing:
        raise ParityError(f"required columns are missing: {', '.join(missing)}")
    return found


def parse(raw: bytes, name: str, zone: Zone | None, contract_size: Decimal) -> TradeList:
    header, rows = read_rows(decode(raw))
    columns = _columns(header)
    if zone is None:
        raise ParityError("the export prints the chart's wall-clock time without a zone; give the zone of the chart")

    trades: list[Trade] = []
    for index in range(0, len(rows), 2):
        pair = [(line, {key: row[i] for key, i in columns.items()}) for line, row in rows[index : index + 2]]
        line, first = pair[0]
        if len(pair) == 1 or pair[1][1]["number"] != first["number"]:
            raise ParityError(f"line {line}: trade {first['number']!r} does not have an entry row and an exit row")
        legs: dict[str, tuple[str, dict[str, str]]] = {}
        sides = set()
        for row_line, row in pair:
            if row["type"] not in _TYPES:
                raise ParityError(f"line {row_line}: unknown type {row['type']!r}; only English exports are supported")
            leg, side = _TYPES[row["type"]]
            sides.add(side)
            legs[leg] = (f"line {row_line}", row)
        if len(legs) != 2 or len(sides) != 1:
            raise ParityError(f"line {line}: the two rows of trade {first['number']} are not one entry and one exit")
        trades.append(_trade(legs["entry"], legs["exit"], sides.pop(), zone, contract_size))

    numbers = [int(t.trade_id) for t in trades]
    step = -1 if len(numbers) > 1 and numbers[1] < numbers[0] else 1
    if any(b - a != step for a, b in pairwise(numbers)):
        raise ParityError("the trade numbers are not consecutive: rows are missing")
    trades.sort(key=lambda t: int(t.trade_id))
    notes = [f"times read as {zone.name}", UNVERIFIED]
    if min(numbers) > 1:
        notes.append(f"the list starts at trade {min(numbers)}: earlier trades are not in the file")
    return TradeList(name, "tradingview-csv", tuple(trades), tuple(notes))


def _trade(
    entry: tuple[str, dict[str, str]], out: tuple[str, dict[str, str]], side: Side, zone: Zone, contract_size: Decimal
) -> Trade:
    (where_in, a), (where_out, b) = entry, out
    if not re.fullmatch(r"[1-9]\d*", a["number"]):
        raise ParityError(f"{where_in}: trade number {a['number']!r}")
    for key in a:
        # Values of the whole trade are printed in both rows. Some descriptions show them empty or 0 at the entry.
        if key not in _PER_ROW and a[key] != b[key] and (key == "qty" or a[key] not in ("", "0")):
            raise ParityError(f"{where_out}: the two rows of trade {a['number']} disagree ({a[key]!r}, {b[key]!r})")
    return Trade(
        trade_id=a["number"],
        symbol=None,  # the export does not name the symbol
        side=side,
        qty=number(b["qty"], where_out) * contract_size,
        entry_time=_time(a["time"], where_in, zone),
        entry_price=number(a["price"], where_in),
        exit_time=_time(b["time"], where_out, zone),
        exit_price=number(b["price"], where_out),
        pnl=number(b["pnl"], where_out),
        exit_reason="open" if b.get("signal") == "Open" else None,
    )


def _time(text: str, where: str, zone: Zone) -> datetime:
    for pattern in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return zone.to_utc(datetime.strptime(text, pattern))  # noqa: DTZ007 (made aware by the zone)
        except ValueError:
            continue
    raise ParityError(f"{where}: {text!r} is not a time of the form 2026-01-31 23:59")
