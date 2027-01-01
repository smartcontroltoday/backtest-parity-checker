"""Command line. Exit status as in diff: 0 no differences, 1 differences, 2 error."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from parity import report as views
from parity.compare import Report, compare
from parity.config import Config
from parity.model import ParityError, TradeList, number
from parity.parsers import FORMATS, load
from parity.parsers.tables import write_normalised
from parity.parsers.tradingview import UNVERIFIED
from parity.timezones import Zone
from parity.zonescore import ZONES, score_zones

MT5_ZONE = "America/New_York+07:00"


def _decimal(text: str) -> Decimal:
    try:
        return number(text, "argument")
    except ParityError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def _day(text: str) -> datetime:
    try:
        day = date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a date of the form 2026-01-31") from None
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="parity",
        description="Compare the trade lists of two backtests and classify the differences.",
        epilog=f"Note: {UNVERIFIED}; see docs/TRADINGVIEW_FORMAT.md. Not financial advice.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    def source(p: argparse.ArgumentParser, name: str, prefix: str = "") -> None:
        p.add_argument(name, type=Path)
        p.add_argument(f"--{prefix}tz", metavar="ZONE", help="zone of the printed times: IANA name, optionally +HH:MM")
        p.add_argument(
            f"--{prefix}contract-size", type=_decimal, default=Decimal(1), metavar="N", help="units per lot (default 1)"
        )
        p.add_argument(f"--{prefix}format", choices=("auto", *FORMATS), default="auto")

    c = commands.add_parser("compare", help="compare two lists; differences mean 'right compared with left'")
    source(c, "left", "left-")
    source(c, "right", "right-")
    default = Config()
    c.add_argument("--bar", type=int, default=60, metavar="MIN", help="bar length in minutes, 1 to 60 (default 60)")
    c.add_argument("--window", type=int, default=default.window_bars, metavar="BARS", help="largest entry distance")
    c.add_argument("--max-shift", type=int, default=default.max_shift_bars, metavar="BARS", help="largest timing shift")
    c.add_argument("--price-tolerance", type=_decimal, default=default.price_tolerance, metavar="P")
    c.add_argument("--max-fill-percent", type=_decimal, default=default.max_fill_percent, metavar="PCT")
    c.add_argument("--qty-step", type=_decimal, metavar="Q", help="default: taken from the lists")
    c.add_argument("--pnl-tolerance", type=_decimal, default=default.pnl_tolerance, metavar="M")
    c.add_argument("--no-align", action="store_true", help="do not look for a time offset of the whole list")
    c.add_argument("--from", dest="start", type=_day, metavar="DATE", help="entries from this UTC date")
    c.add_argument("--to", dest="end", type=_day, metavar="DATE", help="entries before this UTC date")
    c.add_argument("--html", type=Path, metavar="FILE")
    c.add_argument("--json", type=Path, metavar="FILE")
    c.add_argument("--details", action="store_true", help="also list single trades that need a look")

    n = commands.add_parser("convert", help="write a list in the normalised CSV format")
    source(n, "file")
    n.add_argument("--out", type=Path, help="default: standard output")

    z = commands.add_parser("zones", help="find the time zone of a list by comparing it with a list of known times")
    source(z, "reference", "reference-")
    z.add_argument("file", type=Path)
    z.add_argument("--zone", action="append", help="zone to test; can be repeated")
    z.add_argument("--bar", type=int, default=60, metavar="MIN")

    d = commands.add_parser("demo", help="compare the real lists in tests/fixtures/real")
    d.add_argument("--data", type=Path, default=Path("tests/fixtures/real"))
    d.add_argument("--out", type=Path, default=Path("out/demo"))
    return parser


def _zone(text: str | None) -> Zone | None:
    return None if text is None else Zone.parse(text)


def _write(path: Path, content: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as error:
        raise ParityError(f"{path}: cannot be written ({error.strerror})") from None


def _compare(args: argparse.Namespace) -> int:
    left = load(args.left, zone=_zone(args.left_tz), contract_size=args.left_contract_size, fmt=args.left_format)
    right = load(args.right, zone=_zone(args.right_tz), contract_size=args.right_contract_size, fmt=args.right_format)
    config = Config(
        bar=timedelta(minutes=args.bar),
        window_bars=args.window,
        max_shift_bars=args.max_shift,
        price_tolerance=args.price_tolerance,
        max_fill_percent=args.max_fill_percent,
        qty_step=args.qty_step,
        pnl_tolerance=args.pnl_tolerance,
        align=not args.no_align,
    )
    if args.start or args.end:
        left, right = left.between(args.start, args.end), right.between(args.start, args.end)
        if not left.trades or not right.trades:
            raise ParityError("no trades left in the chosen dates in at least one list")
    result = compare(left, right, config)
    print(views.text(result), end="")
    if args.details and not result.identical:
        print("\n" + views.details(result))
    if args.html:
        _write(args.html, views.as_html(result))
    if args.json:
        _write(args.json, views.as_json(result))
    return 0 if result.identical else 1


def _convert(args: argparse.Namespace) -> int:
    trades = load(args.file, zone=_zone(args.tz), contract_size=args.contract_size, fmt=args.format)
    content = write_normalised(trades.trades, [f"source: {trades.name} ({trades.format})", *trades.notes])
    if args.out:
        _write(args.out, content)
    else:
        print(content, end="")
    return 0


def _load_wall(path: Path) -> TradeList:
    """Times as printed, labelled UTC. Refuse a list whose times already have a zone."""
    wall = load(path, zone=Zone.parse("UTC"))
    try:
        load(path)
    except ParityError:
        return wall
    raise ParityError(f"{path.name}: the times already have a zone; there is nothing to find")


def _zones(args: argparse.Namespace) -> int:
    reference = load(
        args.reference,
        zone=_zone(args.reference_tz),
        contract_size=args.reference_contract_size,
        fmt=args.reference_format,
    )
    bar = Config(bar=timedelta(minutes=args.bar)).bar
    possible, scores = score_zones(_load_wall(args.file).trades, reference.trades, args.zone or ZONES, bar)
    print("entries and exits in the same bar as the reference, by clock-change season\n")
    print(views.zones_text(possible, scores), end="")
    return 0


def _demo(args: argparse.Namespace) -> int:
    def real(name: str) -> Path:
        path: Path = args.data / name
        if not path.exists():
            raise ParityError(f"{path} not found; run the demo from the repository folder")
        return path

    mt5 = load(real("ema_rsi_atr_report.htm"), zone=Zone.parse(MT5_ZONE), contract_size=Decimal(100))
    python = load(real("python_executions.csv"))
    screen = real("tradingview_transcription.csv")
    tradingview = load(screen, zone=Zone.parse("America/New_York"))
    start = datetime(2026, 1, 1, tzinfo=UTC)

    def show(title: str, name: str, result: Report) -> None:
        print(f"{title}\n{'=' * len(title)}\n{views.text(result)}")
        if name != "mt5_tradingview_as_utc":
            print(f"{views.details(result, results=False)}\n")
        _write(args.out / f"{name}.html", views.as_html(result))
        _write(args.out / f"{name}.json", views.as_json(result))

    show("1. MetaTrader 5 and Python, 2024-01 to 2026-06", "mt5_python", compare(mt5, python))

    title = "2. Which zone are the TradingView times in?"
    print(f"{title}\n{'=' * len(title)}")
    print("entries and exits in the same bar as MetaTrader 5, by clock-change season\n")
    print(views.zones_text(*score_zones(_load_wall(screen).trades, mt5.trades, ZONES, timedelta(hours=1)), limit=6))

    show(
        "3. MetaTrader 5 and the TradingView transcription, 2026",
        "mt5_tradingview",
        compare(mt5.between(start, None), tradingview),
    )
    wrong = compare(mt5.between(start, None), load(screen, zone=Zone.parse("UTC")))
    show("4. The same with the TradingView times wrongly declared as UTC", "mt5_tradingview_as_utc", wrong)
    print(f"reports: {args.out}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    commands: dict[str, Callable[[argparse.Namespace], int]] = {
        "compare": _compare,
        "convert": _convert,
        "zones": _zones,
        "demo": _demo,
    }
    try:
        return commands[args.command](args)
    except ParityError as error:
        print(f"parity: error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
