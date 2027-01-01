from __future__ import annotations

import re
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.strategies import DataObject

from helpers import BROKER, FIXTURES, MT5_REPORT, NEW_YORK, REAL, SYNTHETIC, mt5
from parity import ParityError, compare, load
from parity.parsers import mt5 as mt5_parser
from parity.parsers import tradingview
from parity.parsers.tables import parse_executions, parse_normalised, write_normalised

REPORT = MT5_REPORT.read_bytes()
TEXT = REPORT.decode("utf-16")
ONE = Decimal(1)
NEW_TV = (SYNTHETIC / "tradingview_2026.csv").read_bytes()


def read(tmp_path: Path, raw: bytes, **options: object) -> object:
    path = tmp_path / "file"
    path.write_bytes(raw)
    return load(path, **options)  # type: ignore[arg-type]


# --- MetaTrader 5 ---------------------------------------------------------------------------------------------------


def test_mt5_report_matches_its_own_figures() -> None:
    trades = mt5().trades
    assert len(trades) == 242
    assert sum(t.pnl for t in trades if t.pnl is not None) == Decimal("3369.81")  # Total Net Profit
    assert sum(t.swap for t in trades if t.swap is not None) == Decimal("-340.49")
    assert sum(t.side == "sell" for t in trades) == 121
    first = trades[0]
    assert (first.trade_id, first.symbol, first.side, first.qty) == ("2", "XAUUSD", "buy", Decimal(10))
    assert first.entry_time == datetime(2024, 1, 2, 10, tzinfo=UTC)  # 12:00 server time, winter
    assert (first.entry_price, first.exit_price, first.exit_reason) == (Decimal("2077.15"), Decimal("2071.38"), "sl")
    last = trades[-1]
    assert last.exit_time == datetime(2026, 6, 30, 1, 6, 38, tzinfo=UTC)  # 04:06:38 server time, summer
    assert (last.pnl, last.exit_reason) == (Decimal("559.73"), "tp")


def test_mt5_report_agrees_with_an_independent_parser() -> None:
    """Project 04 wrote these executions from the same report with its own code."""
    report = compare(mt5(), load(REAL / "mt5_executions.csv"))
    assert report.identical
    assert report.inside_bar == 0


def tampered(old: str, new: str, count: int = 1) -> bytes:
    assert old in TEXT
    return TEXT.replace(old, new, count).encode("utf-16")


LAST = TEXT.rindex("<tr", 0, TEXT.index("tp 3970.36", TEXT.index("<b>Deals</b>")))
LAST_ROW = TEXT[LAST : TEXT.index("</tr>", LAST) + 5]


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (TEXT.encode("utf-8"), "UTF-16"),
        (REPORT[:-201], "cut off|broken UTF-16"),
        (TEXT[: TEXT.index("</body>")].encode("utf-16"), "closing </html> is missing"),
        (tampered(LAST_ROW, ""), "never closed|Total Deals"),
        (tampered(">-437.10<", ">-437.11<"), "running balance"),
        (tampered("<b>13 369.81</b></td>\r\n      <td nowrap></td>", "<b>1.00</b></td><td></td>"), "totals row"),
        (tampered("<td>in</td>", "<td>in/out</td>"), "unsupported direction"),
        (tampered("<td>out</td>", "<td>in</td>"), "second entry"),
        (tampered("<b>Strategy Tester Report</b>", "<b>Отчет Тестера стратегий</b>"), "English"),
        (tampered("<b>Strategy Tester Report</b>", "<b>X</b>").replace(*(x.encode("utf-16-le") for x in
            ("strategy tester", "client terminal")), 1), "not a Strategy Tester report"),
        (tampered("<b>Direction</b>", "<b>Richtung</b>"), "unknown columns"),
        (tampered("<b>242</b>", "<b>243</b>"), "Total Trades"),
        (tampered("<b>484</b>", "<b>486</b>"), "Total Deals"),
        (tampered("<b>Deals</b>", "<b>Positions</b>"), "no section 'Deals'"),
    ],
)  # fmt: skip
def test_mt5_damaged_or_unsupported_report_is_refused(raw: bytes, message: str) -> None:
    with pytest.raises(ParityError, match=message):
        mt5_parser.parse(raw, "r", BROKER, ONE)


def test_mt5_partial_close_is_refused() -> None:
    start = TEXT.index("<b>Deals</b>")
    place = TEXT.index("<td>out</td><td>0.1</td>", start)
    raw = (TEXT[:place] + "<td>out</td><td>0.05</td>" + TEXT[place + 24 :]).encode("utf-16")
    with pytest.raises(ParityError, match="partial closes"):
        mt5_parser.parse(raw, "r", BROKER, ONE)


@given(st.integers(min_value=0, max_value=TEXT.index("</html>") * 2))
def test_mt5_cut_anywhere_is_never_a_partial_result(length: int) -> None:
    with pytest.raises(ParityError):
        mt5_parser.parse(REPORT[:length], "r", BROKER, ONE)


def test_mt5_needs_a_zone(tmp_path: Path) -> None:
    with pytest.raises(ParityError, match="without a zone"):
        read(tmp_path, REPORT)


# --- TradingView (synthetic files only) -----------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["tradingview_2026.csv", "tradingview_2025.csv", "tradingview_old.csv"])
def test_tradingview_three_generations_of_columns(name: str) -> None:
    found = load(SYNTHETIC / name, zone=NEW_YORK)
    first, second = found.trades[:2]
    assert found.format == "tradingview-csv"
    assert (first.trade_id, first.side, first.qty, first.pnl) == ("1", "buy", Decimal(10), Decimal(300))
    assert (first.entry_price, first.exit_price) == (Decimal(2000), Decimal(2030))
    assert first.entry_time == datetime(2026, 2, 2, 15, tzinfo=UTC)
    assert (second.side, second.pnl) == ("sell", Decimal(-155))
    assert second.entry_time == datetime(2026, 7, 6, 13, tzinfo=UTC)  # summer time
    assert first.commission is None  # the file does not say
    assert tradingview.UNVERIFIED in found.notes


def test_tradingview_open_position_is_marked() -> None:
    assert load(SYNTHETIC / "tradingview_2026.csv", zone=NEW_YORK).trades[2].exit_reason == "open"


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("Duration (bars)", "Duration", "unknown column 'Duration'"),
        ("Size (value)", "Net P&L USD", "two columns for the same value"),
        ("Net PnL USD", "Cum. Profit %", "required columns are missing|two columns"),
        ("Exit long", "Ausstieg long", "unknown type"),
        ("1,Entry long", "1,Entry short", "not one entry and one exit"),
        ("1,Entry long", "9,Entry long", "does not have an entry row and an exit row"),
        ("2026-02-02 15:00", "02.02.2026 15:00", "not a time"),
        ("2026-02-02 15:00", "2026-02-02", "not a time"),
        ("2026-02-02 15:00", "2026-02-02 09:00", "before entry"),
        ("2030.00", '"2,030.00"', "not a number"),
        ("2030.00", "NaN", "not a plain number"),
        ("2000.00,10,20000,300.00", "2000.00,10,20000,301.00", "disagree"),
        ("2000.00,10,20000,300.00", "2000.00,9,20000,300.00", "disagree"),
        ("2026-02-02 10:00", "2026-03-08 02:30", "does not exist"),
    ],
)
def test_tradingview_damaged_file_is_refused(old: str, new: str, message: str) -> None:
    text = NEW_TV.decode()
    assert old in text
    with pytest.raises(ParityError, match=message):
        tradingview.parse(text.replace(old, new, 1).encode(), "t", NEW_YORK, ONE)


def test_tradingview_missing_trade_in_the_middle_is_refused() -> None:
    lines = NEW_TV.decode().splitlines(keepends=True)
    with pytest.raises(ParityError, match="not consecutive"):
        tradingview.parse("".join(lines[:3] + lines[5:]).encode(), "t", NEW_YORK, ONE)


@given(st.integers(min_value=0, max_value=len(NEW_TV) - 2))
def test_tradingview_cut_gives_an_error_or_complete_trades(length: int) -> None:
    """A cut exactly between two trades cannot be noticed: the file holds no count. That limit is documented."""
    whole = tradingview.parse(NEW_TV, "t", NEW_YORK, ONE).trades
    try:
        found = tradingview.parse(NEW_TV[:length], "t", NEW_YORK, ONE).trades
    except ParityError:
        return
    assert found == whole[: len(found)]
    assert NEW_TV[:length].count(b",") == 15 * (1 + 2 * len(found))


# --- Own CSV formats ------------------------------------------------------------------------------------------------


@given(st.data())
def test_normalised_round_trip_and_every_cut_is_noticed(data: DataObject) -> None:
    trades = data.draw(st.lists(st.sampled_from(mt5().trades), min_size=1, max_size=5, unique_by=lambda t: t.trade_id))
    raw = write_normalised(trades, ["a note"]).encode()
    assert parse_normalised(raw, "n", None, ONE).trades == tuple(trades)
    with pytest.raises(ParityError):
        parse_normalised(raw[: data.draw(st.integers(0, len(raw) - 1))], "n", None, ONE)


def without_line(raw: bytes, index: int) -> bytes:
    lines = raw.splitlines(keepends=True)
    return b"".join(lines[:index] + lines[index + 1 :])


EXECUTIONS = (REAL / "python_executions.csv").read_bytes()
NORMALISED = write_normalised(mt5().trades[:3]).encode()


@pytest.mark.parametrize(
    ("parser", "raw", "message"),
    [
        (parse_executions, without_line(EXECUTIONS, 5), "never closed|does not close"),
        (parse_executions, without_line(without_line(EXECUTIONS, 5), 5).replace(b",sell,", b",buy,", 1), "not close"),
        (parse_executions, EXECUTIONS[:-1], "cut off"),
        (parse_executions, EXECUTIONS.replace(b"+00:00", b"", 1), "no time zone"),
        (parse_executions, EXECUTIONS.replace(b"qty", b"size", 1), "unknown columns"),
        (parse_executions, EXECUTIONS.replace(b"\n2,", b"\n1,", 1), "twice"),
        (parse_executions, EXECUTIONS.splitlines(keepends=True)[0], "no trades"),
        (lambda *a: parse_normalised(a[0], a[1], None, a[2]), without_line(NORMALISED, 2), "promises 3 trades"),
        (lambda *a: parse_normalised(a[0], a[1], None, a[2]), without_line(NORMALISED, 0), "first line"),
        (lambda *a: parse_normalised(a[0], a[1], None, a[2]), NORMALISED.replace(b",buy,", b",long,", 1), "side"),
        (lambda *a: parse_normalised(a[0], a[1], None, a[2]), NORMALISED.replace(b",10.0,", b",-1,", 1), "positive"),
    ],
)
def test_damaged_csv_is_refused(parser: Callable[..., object], raw: bytes, message: str) -> None:
    with pytest.raises(ParityError, match=message):
        parser(raw, "n", ONE)


# --- Recognition ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (b"", "empty"),
        (b" \n\n", "empty"),
        (b"\x89PNG\r\n\x1a\n\x00\x00", "not UTF-8|NUL"),
        (NEW_TV.decode().encode("utf-16"), "UTF-16 text"),
        (b"Trade #,Type\n\xc0\xe1\xe2", "not UTF-8"),
        (b"a,b,c\n1,2,3\n", "unknown format"),
        (b"<!DOCTYPE html><html></html>", "UTF-16"),
        (b"side,entry_time\nbuy,2024\n", "unknown format"),
    ],
)
def test_wrong_files_give_a_clear_error_with_the_file_name(tmp_path: Path, raw: bytes, message: str) -> None:
    with pytest.raises(ParityError, match=rf"^file: .*({message})"):
        read(tmp_path, raw, zone=NEW_YORK)


def test_workbook_is_refused_with_advice(tmp_path: Path) -> None:
    path = tmp_path / "list.xlsx"
    with zipfile.ZipFile(path, "w") as file:
        file.writestr("xl/workbook.xml", "<x/>")
    with pytest.raises(ParityError, match="writes CSV"):
        load(path)


def test_missing_file_and_directory(tmp_path: Path) -> None:
    for path in (tmp_path / "nothing.csv", tmp_path):
        with pytest.raises(ParityError, match="cannot be read"):
            load(path)


@given(st.binary(max_size=300))
def test_random_bytes_never_give_trades(raw: bytes) -> None:
    for parser in (
        lambda: mt5_parser.parse(raw, "x", BROKER, ONE),
        lambda: tradingview.parse(raw, "x", BROKER, ONE),
        lambda: parse_executions(raw, "x", ONE),
        lambda: parse_normalised(raw, "x", BROKER, ONE),
    ):
        with pytest.raises(ParityError):
            parser()


def test_every_fixture_is_described() -> None:
    text = (FIXTURES / "README.md").read_text(encoding="utf-8")
    for path in [*REAL.iterdir(), *SYNTHETIC.iterdir()]:
        assert re.search(rf"`{re.escape(path.name)}`", text), path.name
