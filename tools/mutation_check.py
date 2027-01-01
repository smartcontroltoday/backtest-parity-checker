# ruff: noqa: E501
"""Break a temporary copy of the code in known ways. Every break must make the tests fail."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parents[1]
MUTATIONS = [
    ("cut MT5 report accepted", "parsers/mt5.py", "if not page.complete:", "if False:"),
    ("MT5 balance not checked", "parsers/mt5.py", 'if balance != _money(deal["Balance"], where):', "if False:"),
    ("MT5 deal count not checked", "parsers/mt5.py", "if figures.get(name) != str(count):", "if False:"),
    ("MT5 swap left out of the result", "parsers/mt5.py", "pnl=gross + swap - commission", "pnl=gross - commission"),
    ("MT5 partial close accepted", "parsers/mt5.py", 'if entry["Volume"] != out["Volume"]:', "if False:"),
    ("unknown TradingView column ignored", "parsers/tradingview.py", "raise ParityError(f\"unknown column {title!r}; the export format may have changed\")", "pass"),
    ("TradingView gap in the numbers ignored", "parsers/tradingview.py", "if any(b - a != step for a, b in pairwise(numbers)):", "if False:"),
    ("TradingView rows may disagree", "parsers/tradingview.py", 'if key not in _PER_ROW and a[key] != b[key]', "if False and a[key] != b[key]"),
    ("row count of our format ignored", "parsers/tables.py", "if len(rows) != int(declared[1]):", "if False:"),
    ("unfinished last line accepted", "parsers/tables.py", 'if not text.endswith("\\n"):', "if False:"),
    ("short rows accepted", "parsers/tables.py", "if len(row) != len(header):", "if False:"),
    ("repeated clock time guessed", "timezones.py", "if first.utcoffset() != second.utcoffset():", "if False:"),
    ("matching ignores the side", "match.py", "if a.side != b.side or distance", "if distance"),
    ("matching ignores the window", "match.py", "distance > config.window_bars", "distance > 9"),
    ("matching ignores the price", "match.py", "price = _ratio(a.entry_price, b.entry_price)", "price = 0"),
    ("matching ignores the size", "match.py", "_ratio(a.qty, b.qty),", "0,"),
    ("unmatched trades cost nothing extra", "match.py", "(2 * config.window_bars + 2) * _BASE**4", "(4 * config.window_bars + 2) * _BASE**4"),
    ("one offset for all seasons", "align.py", "groups.setdefault(season(trade.entry_time.date()), ([], []))", 'groups.setdefault("US winter, EU winter", ([], []))'),
    ("offset from any evidence", "align.py", "if 2 * zero > best:", "if zero > best:"),
    ("offset from a handful of trades", "align.py", "if possible < 2 * MIN_TRADES:", "if possible < 1:"),
    ("one-bar shift called a zone", "align.py", 'kind = "one bar" if', 'kind = "one bar" if False and'),
    ("large price gap called a fill", "classify.py", "percent is not None and percent <= config.max_fill_percent", "percent is not None"),
    ("any shift called bar timing", "classify.py", 'if abs(shift) <= config.max_shift_bars else "unexplained"', 'if True else "unexplained"'),
    ("any size called rounding", "classify.py", "if gap < step:", "if gap < 100 * step:"),
    ("spread without evidence", "classify.py", "if 10 * near < 8 * len(values):", "if False:"),
    ("common price shift called spread", "classify.py", 'spread = middle["buy"] - middle["sell"]', 'spread = middle["buy"]'),
    ("commission not compared", "classify.py", '(("commission", -1), ("swap", 1))', '(("swap", 1),)'),
    ("unexplained result hidden", "classify.py", "if abs(rest) <= config.pnl_tolerance:", "if True:"),
    ("missing prices hidden", "classify.py", 'detail = "prices are missing, so the cause cannot be determined"', "return found"),
    ("extra trades dropped", "compare.py", "if j not in used_b:", "if False:"),
    ("missing trades dropped", "compare.py", "if i not in used_a:", "if False:"),
    ("HTML not escaped", "report.py", "    e = html.escape\n", "    e = str\n"),
    ("differences give status 0", "cli.py", "return 0 if result.identical else 1", "return 0"),
]  # fmt: skip


def main() -> int:
    survivors = 0
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "repo"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".venv", ".git", "out", "TradingView", "__pycache__"))
        for name, file, old, new in MUTATIONS:
            path = copy / "src" / "parity" / file
            original = path.read_text(encoding="utf-8")
            if original.count(old) != 1:
                raise SystemExit(f"{name}: expected one occurrence, found {original.count(old)}")
            path.write_text(original.replace(old, new), encoding="utf-8")
            # test_real_lists.py is left out: it compares printed output, which would catch almost any change.
            done = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--ignore", "tests/test_real_lists.py"],
                cwd=copy, env={"PYTHONPATH": str(copy / "src"), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True,
            )  # fmt: skip
            path.write_text(original, encoding="utf-8")
            failed = re.search(r"FAILED \S+::(\w+)", done.stdout)
            caught = done.returncode == 1 and failed
            survivors += not caught
            print(f"{'caught' if caught else 'SURVIVED'}: {name} ({failed[1] if failed else '-'})", flush=True)
    print(f"{len(MUTATIONS) - survivors} of {len(MUTATIONS)} caught")
    return survivors


if __name__ == "__main__":
    sys.exit(main())
