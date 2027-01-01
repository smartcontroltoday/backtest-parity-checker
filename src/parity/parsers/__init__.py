"""File formats. Every parser returns a complete list or raises ``ParityError``."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from parity.model import ParityError, TradeList
from parity.parsers import mt5, tables, tradingview
from parity.timezones import Zone

FORMATS = ("mt5-report", "tradingview-csv", "executions-csv", "parity-csv")


def detect(raw: bytes) -> str:
    """Recognise a format by its content. The file name is never used."""
    if not raw.strip():
        raise ParityError("the file is empty")
    if raw[:4] == b"PK\x03\x04":
        raise ParityError(
            "this is a ZIP container, probably an XLSX workbook, which is not supported. In TradingView use the "
            "Download button of the Trades tab, which writes CSV"
        )
    if mt5.looks_like(raw):
        return "mt5-report"
    first = tables.decode(raw).split("\n", 1)[0].strip()
    if first.startswith(tables.MAGIC):
        return "parity-csv"
    if first == ",".join(tables.EXECUTION_COLUMNS):
        return "executions-csv"
    if tradingview.looks_like(first):
        return "tradingview-csv"
    raise ParityError(f"unknown format; the first line is {first[:120]!r}. Supported: {', '.join(FORMATS)}")


def load(path: Path, *, zone: Zone | None = None, contract_size: Decimal = Decimal(1), fmt: str = "auto") -> TradeList:
    """Read one file.

    ``zone`` is needed by formats that print wall-clock times without a zone. ``contract_size`` converts
    lots or contracts to units: 100 for XAUUSD lots at most brokers.
    """
    if contract_size <= 0:
        raise ParityError("the contract size must be positive")
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise ParityError(f"{path.name}: cannot be read ({error.strerror})") from None
    try:
        found = detect(raw) if fmt == "auto" else fmt
        if found == "mt5-report":
            return mt5.parse(raw, path.name, zone, contract_size)
        if found == "tradingview-csv":
            return tradingview.parse(raw, path.name, zone, contract_size)
        if found == "executions-csv":
            return tables.parse_executions(raw, path.name, contract_size)
        if found == "parity-csv":
            return tables.parse_normalised(raw, path.name, zone, contract_size)
        raise ParityError(f"unknown format name {found!r}")
    except ParityError as error:
        raise ParityError(f"{path.name}: {error}") from None
