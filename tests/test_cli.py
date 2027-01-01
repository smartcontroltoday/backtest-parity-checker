from __future__ import annotations

import json
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path

import pytest

from helpers import MT5_REPORT, REAL, SYNTHETIC, listed, mt5, trade
from parity import ParityError, compare
from parity.cli import main
from parity.report import as_html, as_json

MT5 = ["--left-tz", "America/New_York+07:00", "--left-contract-size", "100"]
EXECUTIONS = str(REAL / "mt5_executions.csv")


def test_status_0_without_differences(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["compare", str(MT5_REPORT), EXECUTIONS, *MT5]) == 0
    assert "no differences" in capsys.readouterr().out


def test_status_1_with_differences_and_reports(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    html, data = tmp_path / "a" / "r.html", tmp_path / "r.json"
    python = str(REAL / "python_executions.csv")
    options = ["--html", str(html), "--json", str(data), "--details", "--from", "2026-01-01", "--to", "2026-02-01"]
    assert main(["compare", EXECUTIONS, python, *options]) == 1
    found = json.loads(data.read_text())
    assert found["schema"] == "parity-report/1"
    assert found["left"]["trades"] == found["matched"] == len(found["pairs"]) == 8
    assert "<script" not in html.read_text()
    assert "fill_price" in capsys.readouterr().out


def test_wrong_contract_size_is_visible(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["compare", str(MT5_REPORT), EXECUTIONS, *MT5[:2], "--details"]) == 1
    assert "check the contract size" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["compare", "nothing.csv", EXECUTIONS], "cannot be read"),
        (["compare", str(MT5_REPORT), EXECUTIONS], "without a zone"),
        (["compare", str(MT5_REPORT), EXECUTIONS, "--left-tz", "Mars/Base"], "unknown IANA name"),
        (["compare", EXECUTIONS, EXECUTIONS, "--from", "2030-01-01"], "no trades left"),
        (["compare", EXECUTIONS, EXECUTIONS, "--left-format", "mt5-report"], "UTF-16"),
        (["compare", EXECUTIONS, EXECUTIONS, "--bar", "240"], "60 minutes"),
        (["zones", EXECUTIONS, EXECUTIONS], "already have a zone"),
        (["demo", "--data", "nowhere"], "repository folder"),
    ],
)
def test_status_2_and_one_line_on_errors(
    arguments: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(arguments) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert message in captured.err
    assert captured.err.count("\n") == 1


def test_convert_then_compare(tmp_path: Path) -> None:
    out = tmp_path / "n.csv"
    assert main(["convert", str(MT5_REPORT), "--tz", MT5[1], "--contract-size", "100", "--out", str(out)]) == 0
    assert main(["compare", str(MT5_REPORT), str(out), *MT5]) == 0


def test_zones_command(capsys: pytest.CaptureFixture[str]) -> None:
    arguments = ["zones", EXECUTIONS, str(REAL / "tradingview_transcription.csv")]
    assert main(arguments) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[4].split() == ["America/New_York", "21", "6", "67", "94"]


def test_help_says_that_the_tradingview_parser_is_unverified(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])
    assert "has not been checked against a real export" in " ".join(capsys.readouterr().out.split())
    main(["convert", str(SYNTHETIC / "tradingview_2026.csv"), "--tz", "UTC"])
    assert "has not been checked against a real export" in capsys.readouterr().out


class Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)


def test_html_escapes_everything_from_the_files() -> None:
    bad = "<script>alert(1)</script>"
    left = replace(listed([trade(bad, 0), trade("b", 40)]), name=bad, notes=(bad,))
    page = as_html(compare(left, listed([trade("b", 40, price="100.01", exit_reason=bad)])))
    tags = Tags()
    tags.feed(page)
    assert "script" not in tags.tags
    assert "missing_trade" in page


def test_json_keeps_decimals_as_text() -> None:
    found = json.loads(as_json(compare(mt5(), mt5())))
    assert found["identical"] is True
    assert found["pairs"][0]["left"]["entry_price"] == "2077.15"


def test_different_symbols_are_refused() -> None:
    other = listed([replace(t, symbol="EURUSD") for t in mt5().trades])
    with pytest.raises(ParityError, match="different symbols"):
        compare(mt5(), other)
