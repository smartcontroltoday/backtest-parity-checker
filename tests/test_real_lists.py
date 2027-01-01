"""The committed real lists: what the README reports, and what the fixtures must not contain."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import re
import subprocess
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from helpers import FIXTURES, NEW_YORK, REAL, mt5
from parity import cli, compare, load

ROOT = Path(__file__).parents[1]


def test_mt5_and_python_match_completely() -> None:
    report = compare(mt5(), load(REAL / "python_executions.csv"))
    assert len(report.matched) == len(report.pairs) == 242
    effects = [d.effect for p in report.pairs for d in p.differences]
    swap = Decimal("-339.46") - Decimal("-340.49")  # both figures from project 04's REPORT.md
    assert sum(e for e in effects if e is not None) + swap == Decimal("-45.17")  # its net profit difference


def test_mt5_and_transcription() -> None:
    left = mt5().between(datetime(2026, 1, 1, tzinfo=UTC), None)
    right = load(REAL / "tradingview_transcription.csv", zone=NEW_YORK)
    report = compare(left, right)
    counts = report.trades_by_class()
    assert (len(left.trades), len(right.trades), len(report.matched)) == (51, 48, 48)
    assert (counts["missing_trade"], counts["extra_trade"], counts["bar_timing_shift"]) == (3, 0, 1)
    assert all(t.entry_price is None and t.exit_price is None for t in right.trades)
    signs = [(p.left.pnl > 0) == (p.right.pnl > 0) for p in report.matched]  # type: ignore[union-attr, operator]
    assert all(signs)


def test_no_trade_of_the_holdout() -> None:
    limit = datetime(2026, 6, 30, 21, tzinfo=UTC)  # 2026-07-01 00:00 broker time
    lists = [mt5(), load(REAL / "python_executions.csv"), load(REAL / "tradingview_transcription.csv", zone=NEW_YORK)]
    assert max(t.exit_time for trades in lists for t in trades.trades) < limit


@pytest.fixture(scope="module")
def tool() -> object:
    spec = importlib.util.spec_from_file_location("build", ROOT / "tools" / "build_transcription.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def screen() -> list[dict[str, str]]:
    with (REAL / "tradingview_screen.csv").open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def test_transcription_is_consistent_and_up_to_date(tool: object) -> None:
    assert tool.problems(screen()) == []  # type: ignore[attr-defined]
    written = (REAL / "tradingview_transcription.csv").read_text(encoding="utf-8")
    assert tool.normalised(screen()) == written  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("key", "value"),
    [("trade", "8"), ("status", "WIN"), ("pnl", "-230.33"), ("pnl_pct", "-0.64"), ("position_value", "54.31K"),
     ("exit", "Jan 7 10:00"), ("arrow", "up")],
)  # fmt: skip
def test_transcription_checks_notice_typing_errors(tool: object, key: str, value: str) -> None:
    rows = screen()
    rows[0][key] = value
    assert tool.problems(rows) != []  # type: ignore[attr-defined]


def test_copies_are_unchanged_and_provenance_is_recorded() -> None:
    text = (FIXTURES / "README.md").read_text(encoding="utf-8")
    for name in ("ema_rsi_atr_report.htm", "mt5_executions.csv", "python_executions.csv"):
        assert hashlib.sha256((REAL / name).read_bytes()).hexdigest() in text, name


def test_no_private_data_in_tracked_files() -> None:
    names = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True).stdout
    for name in names.splitlines():
        path = ROOT / name
        if path.suffix == ".lock" or not path.exists():
            continue
        text = path.read_bytes().decode("utf-16" if path.suffix == ".htm" else "utf-8")
        assert "/Users/" + "smart" not in text, name
        assert not re.search(r"(?i)\b(login|account)\s*[:=#]\s*\d{5,}", text), name


def test_readme_shows_the_real_output_of_the_demo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(ROOT)
    assert cli.main(["demo", "--out", str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    blocks = re.findall(r"```text\n(.*?)```", (ROOT / "README.md").read_text(encoding="utf-8"), re.S)
    assert len(blocks) >= 3
    for block in blocks:
        assert block in printed
    assert len(list(tmp_path.glob("*.html"))) == len(list(tmp_path.glob("*.json"))) == 3
