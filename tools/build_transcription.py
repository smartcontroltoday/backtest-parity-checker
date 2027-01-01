"""Check the hand-typed screenshot table and write it in the normalised format.

``tradingview_screen.csv`` holds what the five screenshots show, as shown. The checks below catch typing errors;
they cannot prove that every digit is right. Run with ``--check`` to compare with the committed file only.
"""

from __future__ import annotations

import csv
import io
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

REAL = Path(__file__).parents[1] / "tests" / "fixtures" / "real"
YEAR = 2026  # not on the screen; inferred, see tests/fixtures/README.md
NOTES = (
    "HAND TRANSCRIPTION of five TradingView screenshots, not an export and not a parity reference",
    "times are the chart's wall clock without a zone, labels of H1 bars; the year 2026 is inferred",
    "not on the screen and therefore empty: symbol, prices, commission, swap, exit reason",
    "written by tools/build_transcription.py from tradingview_screen.csv",
)
COLUMNS = "trade_id,symbol,side,qty,entry_time,entry_price,exit_time,exit_price,pnl,commission,swap,exit_reason"


def problems(rows: list[dict[str, str]]) -> list[str]:
    found = []
    if [r["trade"] for r in rows] != [str(n) for n in range(1, 49)]:
        found.append("trade numbers are not 1 to 48")
    last = datetime(YEAR, 1, 1)  # noqa: DTZ001 (wall clock)
    for r in rows:
        name = f"trade {r['trade']}"
        pnl, percent = Decimal(r["pnl"]), Decimal(r["pnl_pct"])
        if (pnl > 0) != (r["status"] == "WIN") or (percent > 0) != (pnl > 0):
            found.append(f"{name}: the sign of the result contradicts {r['status']}")
        # The position value is printed in thousands with two decimals: +-5 USD. The percentage: +-0.005.
        value = Decimal(r["position_value"].removesuffix("K")) * 1000
        low, high = sorted((pnl / (value - 5) * 100, pnl / (value + 5) * 100))
        if not low - Decimal("0.005") <= percent <= high + Decimal("0.005"):
            found.append(f"{name}: {percent} % does not fit {pnl} of {value}")
        entry, out = _time(r["entry"]), _time(r["exit"])
        if not last <= entry <= out:
            found.append(f"{name}: times are out of order")
        last = out
        if r["arrow"] not in ("long", "short"):
            found.append(f"{name}: arrow {r['arrow']!r}")
    return found


def _time(text: str) -> datetime:
    return datetime.strptime(f"{YEAR} {text}", "%Y %b %d %H:%M")  # noqa: DTZ007 (wall clock)


def normalised(rows: list[dict[str, str]]) -> str:
    out = io.StringIO()
    out.write(f"# parity-trades/1 rows={len(rows)}\n" + "".join(f"# {n}\n" for n in NOTES) + COLUMNS + "\n")
    for r in rows:
        side = "buy" if r["arrow"] == "long" else "sell"
        entry, close = (_time(r[k]).isoformat(timespec="minutes") for k in ("entry", "exit"))
        out.write(f"{r['trade']},,{side},{r['size']},{entry},,{close},,{r['pnl']},,,\n")
    return out.getvalue()


def main() -> int:
    with (REAL / "tradingview_screen.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    found = problems(rows)
    if found:
        print("\n".join(found))
        return 1
    target, content = REAL / "tradingview_transcription.csv", normalised(rows)
    if "--check" in sys.argv[1:]:
        if target.read_text(encoding="utf-8") != content:
            print(f"{target.name} is not up to date")
            return 1
    else:
        target.write_text(content, encoding="utf-8")
    print(f"{len(rows)} trades: numbers, signs, percentages and time order are consistent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
