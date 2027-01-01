"""CSV inputs of our own: the normalised format and the executions of the shared Trades contract."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from parity.model import ParityError, Side, Trade, TradeList, number, utc
from parity.timezones import Zone

MAGIC = "# parity-trades/1 "
COLUMNS = (
    "trade_id", "symbol", "side", "qty", "entry_time", "entry_price", "exit_time", "exit_price",
    "pnl", "commission", "swap", "exit_reason",
)  # fmt: skip
EXECUTION_COLUMNS = ("trade_id", "symbol", "side", "qty", "price", "ts", "commission")


def decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        raise ParityError("the file is UTF-16 text; CSV files must be UTF-8")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ParityError(f"not UTF-8 text (byte {error.start}); wrong encoding or a binary file") from None
    if "\x00" in text:
        raise ParityError("the file contains NUL bytes; it is not a text file")
    return text


def _finished(raw: bytes) -> str:
    text = decode(raw)
    if not text.endswith("\n"):
        raise ParityError("the last line is not finished; the file is cut off")
    return text


def read_rows(text: str, first_line: int = 1) -> tuple[list[str], list[tuple[int, list[str]]]]:
    """Header and (line number, cells) of every row. Every row must have all columns."""
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        rows = [(reader.line_num + first_line - 1, row) for row in reader]
    except csv.Error as error:
        raise ParityError(f"broken CSV: {error}") from None
    if not rows:
        raise ParityError("no header line")
    header = rows[0][1]
    for line, row in rows[1:]:
        if len(row) != len(header):
            raise ParityError(
                f"line {line}: {len(row)} columns instead of {len(header)}; the file is cut off or damaged"
            )
    if len(rows) == 1:
        raise ParityError("the file has a header but no trades")
    return header, rows[1:]


def _side(text: str, where: str) -> Side:
    if text == "buy":
        return "buy"
    if text == "sell":
        return "sell"
    raise ParityError(f"{where}: side must be buy or sell, got {text!r}")


def _time(text: str, where: str, zone: Zone | None) -> datetime:
    if not re.match(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", text):
        raise ParityError(f"{where}: {text!r} is not an ISO 8601 date and time")
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise ParityError(f"{where}: {text!r} is not an ISO 8601 date and time") from None
    if moment.tzinfo is not None:
        return utc(moment)
    if zone is None:
        raise ParityError(f"{where}: {text!r} has no time zone; say which zone the list uses")
    return zone.to_utc(moment)


def parse_executions(raw: bytes, name: str, contract_size: Decimal) -> TradeList:
    """Executions ``trade_id,symbol,side,qty,price,ts,commission``: entry and exit must alternate."""
    header, rows = read_rows(_finished(raw))
    if tuple(header) != EXECUTION_COLUMNS:
        raise ParityError(f"unknown columns: {', '.join(header)}")
    if len(rows) % 2:
        raise ParityError(f"{len(rows)} executions: the last position is never closed, or a line is missing")
    ids = [row[0] for _, row in rows]
    if len(set(ids)) != len(ids):
        raise ParityError("a trade_id appears twice")
    trades = []
    for (line, a), (line_out, b) in zip(rows[::2], rows[1::2], strict=True):
        where = f"line {line}"
        side, side_out = _side(a[2], where), _side(b[2], f"line {line_out}")
        quantities = number(a[3], where), number(b[3], f"line {line_out}")
        if side == side_out or quantities[0] != quantities[1] or a[1] != b[1]:
            raise ParityError(
                f"line {line_out} does not close the position of line {line}; "
                "only one position at a time, closed in full, is supported"
            )
        trades.append(
            Trade(
                trade_id=a[0],
                symbol=a[1] or None,
                side=side,
                qty=quantities[0] * contract_size,
                entry_time=_time(a[5], where, None),
                entry_price=number(a[4], where),
                exit_time=_time(b[5], f"line {line_out}", None),
                exit_price=number(b[4], f"line {line_out}"),
                commission=number(a[6], where) + number(b[6], f"line {line_out}"),
            )
        )
    return TradeList(name, "executions-csv", tuple(trades), ("no profit, swap or exit reason in this format",))


def parse_normalised(raw: bytes, name: str, zone: Zone | None, contract_size: Decimal) -> TradeList:
    """Our own format. ``rows=`` in the first line proves that nothing is missing."""
    lines = _finished(raw).split("\n")
    declared = re.fullmatch(re.escape(MAGIC) + r"rows=(\d+)", lines[0].rstrip("\r"))
    if not declared:
        raise ParityError(f"the first line must be '{MAGIC}rows=<number of trades>'")
    start = next((i for i, line in enumerate(lines) if not line.startswith("#")), len(lines))
    notes = tuple(line[1:].strip() for line in lines[1:start])
    header, rows = read_rows("\n".join(lines[start:]), start + 1)
    if tuple(header) != COLUMNS:
        raise ParityError(f"unknown columns: {', '.join(header)}")
    if len(rows) != int(declared[1]):
        raise ParityError(f"the first line promises {declared[1]} trades, the file has {len(rows)}")
    ids = [row[0] for _, row in rows]
    if len(set(ids)) != len(ids):
        raise ParityError("a trade_id appears twice")

    trades = []
    for line, row in rows:
        where = f"line {line}"
        cell = dict(zip(COLUMNS, row, strict=True))
        optional = {
            key: number(cell[key], where) if cell[key] else None
            for key in ("entry_price", "exit_price", "pnl", "commission", "swap")
        }
        trades.append(
            Trade(
                trade_id=cell["trade_id"],
                symbol=cell["symbol"] or None,
                side=_side(cell["side"], where),
                qty=number(cell["qty"], where) * contract_size,
                entry_time=_time(cell["entry_time"], where, zone),
                exit_time=_time(cell["exit_time"], where, zone),
                exit_reason=cell["exit_reason"] or None,
                **optional,
            )
        )
    return TradeList(name, "parity-csv", tuple(trades), notes)


def write_normalised(trades: Sequence[Trade], notes: Sequence[str] = ()) -> str:
    out = io.StringIO()
    out.write(f"{MAGIC}rows={len(trades)}\n")
    for note in notes:
        out.write(f"# {note}\n")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for t in trades:
        cells = [getattr(t, name) for name in COLUMNS]
        writer.writerow(
            "" if c is None else c.isoformat() if isinstance(c, datetime) else f"{c:f}" if isinstance(c, Decimal) else c
            for c in cells
        )
    return out.getvalue()
