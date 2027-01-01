"""Text, JSON and HTML views of a report."""

from __future__ import annotations

import html
import json
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Any

from parity.align import Alignment
from parity.classify import CLASSES, Difference, hours
from parity.compare import Report
from parity.model import Trade, TradeList
from parity.zonescore import ZoneScore

_KINDS = {
    "none": "no offset of the whole list found",
    "constant": "constant offset: wrong zone or fixed offset",
    "seasonal": "the offset changes with the clocks: wrong zone with summer time",
    "one bar": "constant shift of one bar",
}


def money(value: Decimal | None) -> str:
    return "" if value is None else f"{value:+,.2f}"


def table(header: Sequence[str], rows: Iterable[Sequence[object]], left: int = 1) -> str:
    """Plain text columns; the first ``left`` columns are left-aligned."""
    cells = [[str(c) for c in row] for row in (header, *rows)]
    widths = [max(len(row[i]) for row in cells) for i in range(len(header))]
    lines = [
        "  ".join(c.ljust(w) if i < left else c.rjust(w) for i, (c, w) in enumerate(zip(row, widths, strict=True)))
        for row in cells
    ]
    return "\n".join(line.rstrip() for line in lines)


def _alignment_rows(alignment: Alignment) -> list[tuple[str, int, int, str, str, str]]:
    return [
        (s.season, s.left, s.right, hours(s.offset) if s.offset else "0", f"{s.before} -> {s.after}", s.status)
        for s in alignment.seasons
    ]


_ALIGNMENT_HEADER = ("season", "left", "right", "offset", "same bar*", "status")


def _headline(report: Report) -> list[str]:
    matched = len(report.matched)
    clean = sum(not p.differences for p in report.matched)
    lines = [
        f"{len(report.left.trades)} trades left, {len(report.right.trades)} right, {matched} matched, "
        f"{clean} without any difference"
    ]
    if report.inside_bar:
        lines.append(f"{report.inside_bar} matched trades have times that differ only inside a bar (not a difference)")
    gaps = report.result_gaps()
    if gaps:
        lines.append(f"result per matched trade: absolute difference median {gaps[1]:.2f}, maximum {gaps[2]:.2f}")
    return lines


def text(report: Report) -> str:
    lines = [f"left   {report.left.name} ({report.left.format})"]
    lines += [f"       {note}" for note in report.left.notes]
    lines.append(f"right  {report.right.name} ({report.right.format})")
    lines += [f"       {note}" for note in report.right.notes]
    lines += ["", *_headline(report), f"time: {_KINDS[report.alignment.kind]}"]
    if report.alignment.kind != "none":
        lines += ["", table(_ALIGNMENT_HEADER, _alignment_rows(report.alignment))]
        lines.append("* entries and exits in the same bar, before -> after the offset")
    if report.identical:
        return "\n".join([*lines, "", "no differences"]) + "\n"
    rows = [(cls, field, count, money(effect)) for cls, field, count, effect in report.by_field()]
    lines += ["", table(("class", "where", "trades", "effect"), rows, 2)]
    lines.append("effect: right minus left in quote currency, where it can be computed")
    return "\n".join(lines) + "\n"


def details(report: Report, results: bool = True) -> str:
    """One line per unmatched trade, shifted time and unexplained difference; ``results=False`` leaves out results."""
    lines = []
    for pair in report.pairs:
        trade = pair.left or pair.right
        assert trade
        name = f"{pair.left.trade_id if pair.left else '-'}/{pair.right.trade_id if pair.right else '-'}"
        for d in pair.differences:
            shifted = d.cls == "bar_timing_shift" and d.field != "times"  # "times" is the whole list
            if not (shifted or d.cls in ("missing_trade", "extra_trade", "unexplained")):
                continue
            if d.field == "result" and not results:
                continue
            hints = f" [{'; '.join(pair.notes)}]" if pair.notes and d.field == "trade" else ""
            entry = f"{trade.entry_time:%Y-%m-%d %H:%M}"
            lines.append(f"{name:>9}  {trade.side:<4}  {entry}  {d.cls}: {d.field}: {d.detail}{hints}")
    return "\n".join(lines)


def _trade(trade: Trade | None) -> dict[str, Any] | None:
    if trade is None:
        return None
    return {
        name: value.isoformat()
        if hasattr(value, "isoformat")
        else f"{value:f}"
        if isinstance(value, Decimal)
        else value
        for name in Trade.__dataclass_fields__
        for value in (getattr(trade, name),)
    }


def _difference(d: Difference) -> dict[str, Any]:
    return {
        "class": d.cls,
        "field": d.field,
        "left": d.left,
        "right": d.right,
        "detail": d.detail,
        "effect": None if d.effect is None else f"{d.effect:f}",
    }


def as_json(report: Report) -> str:
    def source(trades: TradeList) -> dict[str, Any]:
        return {"name": trades.name, "format": trades.format, "trades": len(trades.trades), "notes": trades.notes}

    c = report.config
    return json.dumps(
        {
            "schema": "parity-report/1",
            "left": source(report.left),
            "right": source(report.right),
            "config": {
                "bar_minutes": int(c.bar.total_seconds() // 60),
                "window_bars": c.window_bars,
                "max_shift_bars": c.max_shift_bars,
                "price_tolerance": str(c.price_tolerance),
                "max_fill_percent": str(c.max_fill_percent),
                "qty_step": None if c.qty_step is None else str(c.qty_step),
                "pnl_tolerance": str(c.pnl_tolerance),
                "align": c.align,
            },
            "identical": report.identical,
            "matched": len(report.matched),
            "trades_by_class": report.trades_by_class(),
            "alignment": {
                "kind": report.alignment.kind,
                "seasons": [
                    {
                        "season": s.season,
                        "offset_minutes": int(s.offset.total_seconds() // 60),
                        "left": s.left,
                        "right": s.right,
                        "same_bar_before": s.before,
                        "same_bar_after": s.after,
                        "status": s.status,
                    }
                    for s in report.alignment.seasons
                ],
            },
            "pairs": [
                {
                    "left": _trade(p.left),
                    "right": _trade(p.right),
                    "differences": [_difference(d) for d in p.differences],
                    "notes": p.notes,
                }
                for p in report.pairs
            ],
        },
        indent=1,
    )


_STYLE = """
:root { color-scheme: light dark; --line: #8884; --soft: #8881; }
body { font: 15px/1.5 system-ui, sans-serif; max-width: 76rem; margin: 2rem auto; padding: 0 1rem; }
h1 { font-size: 1.5rem; } h2 { font-size: 1.15rem; margin-top: 2rem; }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { text-align: left; vertical-align: top; padding: .3rem .6rem; border-bottom: 1px solid var(--line); }
th { background: var(--soft); } td.n, th.n { text-align: right; white-space: nowrap; }
.cls { border: 1px solid currentColor; border-radius: .3rem; padding: 0 .35rem; font-size: .8rem; white-space: nowrap; }
.unexplained { color: light-dark(#c2410c, #fb923c); }
.missing_trade, .extra_trade { color: light-dark(#7e22ce, #c084fc); }
.note { opacity: .75; font-size: .9rem; }
"""


def _html_table(header: Sequence[str], rows: Iterable[Sequence[str]], numeric: frozenset[int]) -> str:
    """Cells are HTML already: escape them before."""

    def cell(tag: str, index: int, content: str) -> str:
        return f"<{tag}{' class="n"' if index in numeric else ''}>{content}</{tag}>"

    lines = ["<tr>" + "".join(cell("td", i, c) for i, c in enumerate(row)) + "</tr>" for row in rows]
    head = "".join(cell("th", i, html.escape(c)) for i, c in enumerate(header))
    return (
        f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>\n'
        + "\n".join(lines)
        + "\n</tbody></table></div>"
    )


def _badge(cls: str) -> str:
    return f'<span class="cls {cls}">{cls}</span>'


def as_html(report: Report) -> str:
    """One self-contained page: no script and nothing loaded from elsewhere."""
    e = html.escape
    parts = ["<h1>Backtest parity report</h1>"]
    for label, source in (("Left", report.left), ("Right", report.right)):
        notes = "".join(f"<br><span class='note'>{e(n)}</span>" for n in source.notes)
        parts.append(f"<p><b>{label}:</b> {e(source.name)} ({e(source.format)}){notes}</p>")
    parts.append("<p>" + "<br>".join(e(line) for line in _headline(report)) + "</p>")

    parts.append("<h2>Time of the whole list</h2>")
    parts.append(f"<p>{e(_KINDS[report.alignment.kind])}</p>")
    rows = [[e(str(c)) for c in row] for row in _alignment_rows(report.alignment)]
    parts.append(_html_table(_ALIGNMENT_HEADER, rows, frozenset({1, 2, 3, 4})))
    parts.append('<p class="note">* entries and exits in the same bar, before and after the offset.</p>')

    parts.append("<h2>Differences by class</h2>")
    rows = [
        [_badge(cls), e(field), str(count), e(money(effect)), e(CLASSES[cls])]
        for cls, field, count, effect in report.by_field()
    ]
    if rows:
        parts.append(_html_table(("Class", "Where", "Trades", "Effect", "Meaning"), rows, frozenset({2, 3})))
        parts.append('<p class="note">Effect: right minus left in quote currency, where it can be computed.</p>')
    else:
        parts.append("<p>No differences.</p>")

    parts.append("<h2>Trades with differences</h2>")
    rows = []
    for p in report.pairs:
        if not p.differences:
            continue
        t = p.left or p.right
        assert t
        lines = [
            f"{_badge(d.cls)} {e(d.field)}: {e(d.left)} | {e(d.right)} <span class='note'>{e(d.detail)}</span>"
            for d in p.differences
        ]
        lines += [f"<span class='note'>{e(n)}</span>" for n in p.notes]
        ids = [e(x.trade_id) if x else "" for x in (p.left, p.right)]
        rows.append([*ids, t.side, f"{t.entry_time:%Y-%m-%d&nbsp;%H:%M}", "<br>".join(lines)])
    if rows:
        parts.append(
            _html_table(("Left", "Right", "Side", "Entry, UTC", "Differences: left | right"), rows, frozenset())
        )
    else:
        parts.append("<p>None.</p>")
    parts.append(
        '<p class="note">A class describes the pattern of a difference. It is not proof of its cause. '
        "Not financial advice.</p>"
    )
    body = "\n".join(parts)
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Backtest parity report</title><style>{_STYLE}</style></head>\n<body>\n{body}\n</body></html>\n"
    )


def zones_text(possible: dict[str, int], scores: Sequence[ZoneScore], limit: int = 8) -> str:
    seasons = list(possible)
    rows: list[list[object]] = [["(possible)", *possible.values(), sum(possible.values())]]
    rows += [[s.zone, *(s.hits.get(x, 0) for x in seasons), s.total] for s in scores[:limit] if not s.problem]
    lines = [table(("zone", *seasons, "total"), rows)]
    lines += [f"{s.zone}: impossible, {s.problem}" for s in scores if s.problem]
    return "\n".join(lines) + "\n"
