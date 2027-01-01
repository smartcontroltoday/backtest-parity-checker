"""MetaTrader 5 Strategy Tester report (HTML, English terminal).

Supported is what the real sample contains: one symbol and one position at a time, closed in full. Reversals
(``in/out``), partial closes, added entries and overlapping hedged positions raise an error, because pairing
them would be a guess. The figures printed in the report are used to prove that every deal was read.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from html.parser import HTMLParser
from itertools import pairwise

from parity.model import ParityError, Side, Trade, TradeList, number
from parity.timezones import Zone

DEALS = (
    "Time", "Deal", "Symbol", "Type", "Direction", "Volume", "Price",
    "Order", "Commission", "Swap", "Profit", "Balance", "Comment",
)  # fmt: skip
ORDERS = (
    "Open Time", "Order", "Symbol", "Type", "Volume", "Price", "S / L", "T / P", "Time", "State", "Comment",
)  # fmt: skip
_ZERO = Decimal(0)


class _Rows(HTMLParser):
    """Cell texts of every table row."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self.generator = ""
        self.complete = False
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "meta" and dict(attrs).get("name") == "generator":
            self.generator = dict(attrs).get("content") or ""
        elif tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None and self.rows:
            self.rows[-1].append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "html":
            self.complete = True

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def looks_like(raw: bytes) -> bool:
    """HTML in any encoding; ``parse`` explains what is wrong with it."""
    head = raw[:4000].replace(b"\x00", b"").lower()
    return b"<html" in head or b"<!doctype html" in head


def parse(raw: bytes, name: str, zone: Zone | None, contract_size: Decimal) -> TradeList:
    if raw[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        raise ParityError("MetaTrader 5 writes this report in UTF-16; this file is not, so it was changed or re-saved")
    try:
        text = raw.decode("utf-16")
    except UnicodeDecodeError:
        raise ParityError("broken UTF-16, the file is cut off or damaged") from None
    page = _Rows()
    page.feed(text)
    page.close()
    rows = page.rows
    title = next((row[0] for row in rows if row and row[0]), "")
    if title != "Strategy Tester Report":
        if page.generator == "strategy tester":
            raise ParityError(f"report title {title!r}: only reports of an English terminal are supported")
        raise ParityError(f"not a Strategy Tester report (title {title!r})")
    if not page.complete:
        raise ParityError("the report is cut off: the closing </html> is missing")
    if zone is None:
        raise ParityError(
            "the report prints broker server time without a zone; give it, for example America/New_York+07:00"
        )

    figures = {
        name.rstrip(":"): value for row in rows for name, value in pairwise(row) if name.endswith(":") and name != ":"
    }
    orders = {row["Order"]: row for row in _section(rows, "Orders", ORDERS)[0]}
    deals, total = _section(rows, "Deals", DEALS)
    trades = _pair(deals, orders, zone, contract_size)
    _check(figures, "Total Deals", sum(d["Type"] != "balance" for d in deals))
    _check(figures, "Total Trades", len(trades))
    if total is None:
        raise ParityError("the totals row below the deals is missing: the table is cut off")
    sums = [sum((_money(d[c], c) for d in deals), _ZERO) for c in ("Commission", "Swap")]
    printed = [_money(total[i], "totals row") for i in (1, 2, 4)]
    if [*sums, _money(deals[-1]["Balance"], "Balance")] != printed:
        raise ParityError("the deals do not add up to the totals row of the report: deals are missing or changed")
    notes = (f"times read as {zone.name}", f"{len(deals)} deals add up to the totals printed in the report")
    return TradeList(name, "mt5-report", trades, notes)


def _section(
    rows: list[list[str]], title: str, columns: tuple[str, ...]
) -> tuple[list[dict[str, str]], list[str] | None]:
    """Rows of one table and, if present, the shorter totals row that ends it."""
    try:
        start = rows.index([title])
    except ValueError:
        raise ParityError(f"no section {title!r} in the report") from None
    header = tuple(rows[start + 1]) if start + 1 < len(rows) else ()
    if header != columns:
        raise ParityError(f"section {title!r} has unknown columns: {', '.join(header)}")
    found: list[dict[str, str]] = []
    for row in rows[start + 2 :]:
        if len(row) != len(columns):
            return found, row if len(row) == 6 else None
        found.append(dict(zip(columns, row, strict=True)))
    return found, None


def _check(figures: dict[str, str], name: str, count: int) -> None:
    if figures.get(name) != str(count):
        raise ParityError(f"the report says {name} = {figures.get(name)}, but {count} were read")


def _money(text: str, where: str) -> Decimal:
    """Group separators are spaces: 13 369.81."""
    if not re.fullmatch(r"-?\d{1,3}( \d{3})*(\.\d+)?|-?\d+(\.\d+)?", text):
        raise ParityError(f"{where}: {text!r} is not a number")
    return Decimal(text.replace(" ", ""))


def _pair(
    deals: list[dict[str, str]], orders: dict[str, dict[str, str]], zone: Zone, contract_size: Decimal
) -> tuple[Trade, ...]:
    if not deals or deals[0]["Type"] != "balance":
        raise ParityError("the first deal is not the initial deposit")
    balance = _money(deals[0]["Balance"], "initial deposit")
    trades: list[Trade] = []
    entry: dict[str, str] | None = None
    for deal in deals[1:]:
        where = f"deal {deal['Deal']}"
        if deal["Type"] not in ("buy", "sell"):
            raise ParityError(f"{where}: unsupported type {deal['Type']!r}")
        if deal["Order"] not in orders:
            raise ParityError(f"{where}: its order {deal['Order']} is not in the Orders table")
        balance += sum((_money(deal[c], where) for c in ("Commission", "Swap", "Profit")), _ZERO)
        if balance != _money(deal["Balance"], where):
            raise ParityError(f"{where}: the running balance does not add up; a deal before it is missing or changed")
        if deal["Direction"] == "in":
            if entry is not None:
                raise ParityError(f"{where}: second entry while a position is open (netting or hedging) is unsupported")
            entry = deal
        elif deal["Direction"] == "out" and entry is not None:
            trades.append(_trade(entry, deal, zone, contract_size))
            entry = None
        else:
            raise ParityError(f"{where}: unsupported direction {deal['Direction']!r} at this place")
    if entry is not None:
        raise ParityError(f"the position opened by deal {entry['Deal']} is never closed")
    return tuple(trades)


def _trade(entry: dict[str, str], out: dict[str, str], zone: Zone, contract_size: Decimal) -> Trade:
    where = f"deal {out['Deal']}"
    if entry["Symbol"] != out["Symbol"] or entry["Type"] == out["Type"]:
        raise ParityError(f"{where} does not close deal {entry['Deal']}")
    if entry["Volume"] != out["Volume"]:
        raise ParityError(f"{where}: partial closes are unsupported ({out['Volume']} of {entry['Volume']})")
    commission = -sum((_money(d["Commission"], where) for d in (entry, out)), _ZERO)
    swap = sum((_money(d["Swap"], where) for d in (entry, out)), _ZERO)
    gross = sum((_money(d["Profit"], where) for d in (entry, out)), _ZERO)
    side: Side = "buy" if entry["Type"] == "buy" else "sell"
    word = out["Comment"].split(" ")[0]
    return Trade(
        trade_id=entry["Deal"],
        symbol=entry["Symbol"],
        side=side,
        qty=number(entry["Volume"], where) * contract_size,
        entry_time=_time(entry["Time"], zone),
        entry_price=_money(entry["Price"], where),
        exit_time=_time(out["Time"], zone),
        exit_price=_money(out["Price"], where),
        pnl=gross + swap - commission,
        commission=commission + _ZERO,  # + 0 turns -0 into 0
        swap=swap,
        exit_reason="end" if out["Comment"] == "end of test" else word if word in ("sl", "tp") else None,
    )


def _time(text: str, zone: Zone) -> datetime:
    try:
        return zone.to_utc(datetime.strptime(text, "%Y.%m.%d %H:%M:%S"))  # noqa: DTZ007 (made aware by the zone)
    except ValueError:
        raise ParityError(f"{text!r} is not a time of the form 2026.01.31 23:59:59") from None
