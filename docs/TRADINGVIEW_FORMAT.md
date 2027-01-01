# TradingView "List of trades" CSV

**The parser has not been checked against a real export of our own.** The TradingView plan used for this project has no
export. The columns below come from TradingView's documentation and from public descriptions, all read on 2027-01-01.

## What TradingView says

| Topic | Statement | Source |
|---|---|---|
| CSV | the download button of the Trades tab writes "all available data for the list as a CSV file", with all columns, whichever are displayed | [Pine docs, Strategies][pine] |
| XLSX | "Download data as XLSX" in the context menu exports the report data | [Pine docs, Strategies][pine] |
| CSV | the help page names only CSV, exported separately per tab | [Help: export][export] |
| Time | "The transaction time in the chart's time zone" | [Help: date and time][time] |
| Size | "The number of units bought or sold" | [Help: position size][size] |
| Result | net P&L is "the profit per trade and the gain/loss percentage of that trade"; the example is exit minus entry, so losses are negative | [Help: net P&L][pnl] |
| Count | with the default testing range at most the latest 9000 trades are kept | [Pine docs, Strategies][pine] |

**Not documented:** exact column titles in the file, encoding, order of rows, date format, sheets and columns of the
XLSX, how an open position is written. TradingView's two official pages also use different words for the same columns
(`Net P&L` in the help, `PnL` in the Pine docs).

## What others describe

| Source | Used for |
|---|---|
| [pineforge-engine, `scripts/verify_corpus.py`][forge], commit `e714d44` | both current generations of titles; UTF-8 byte order mark; times without a zone; adverse excursion negative; exit signal `Open` for an open position |
| [auto_trader, pull request 2868][auto] | older titles (`Date/Time`, `Contracts`, `Profit <CUR>`, `Run-up`, `Drawdown`); entry and exit share a number; currency code in the title |
| [dev.to article][dev] | older titles; two rows per trade, entry first; result 0 in the entry row |

## Where they disagree, and what the parser does

| Point | Descriptions | Parser |
|---|---|---|
| Titles | three generations | accepts all three, listed in `parsers/tradingview.py`; any other title is an error |
| Order | exit row first, or entry row first; oldest or newest trade first | accepts each; the two rows of a trade must be neighbours and the numbers consecutive |
| Result in the entry row | repeated, empty, or 0 | repeated values must agree; empty or 0 is accepted in the entry row; the exit row counts |
| Sign of the adverse excursion | negative, or positive in older descriptions | not used |
| Dates | `2026-01-31 23:59` everywhere, sometimes with seconds | both; a date without a time, as reported for daily charts, is an error |
| Open position | exit signal `Open`, or an empty signal | `Open` is marked; an empty signal cannot be told from a normal exit |
| XLSX | layout described nowhere we found | refused, with the advice to use CSV |

Three files found in public repositories whose titles look like exports were also read with the parser without an error.
They are not committed, because their origin cannot be confirmed and two of them carry no license. That is a hint, not a
verification.

If you have a real export and it is refused, the error names the unknown title. Add it to `_NAMES`.

[pine]: https://www.tradingview.com/pine-script-docs/concepts/strategies/
[export]: https://www.tradingview.com/support/solutions/43000613680-how-to-export-strategy-data/
[time]: https://www.tradingview.com/support/solutions/43000681742-list-of-trades-date-and-time/
[size]: https://www.tradingview.com/support/solutions/43000681745-list-of-trades-position-size/
[pnl]: https://www.tradingview.com/support/solutions/43000681746-list-of-trades-net-p-l/
[forge]: https://github.com/pineforge-4pass/pineforge-engine/blob/e714d4450260aa87005a73ba5914f35c7042359f/scripts/verify_corpus.py
[auto]: https://github.com/mgh3326/auto_trader/pull/2868
[dev]: https://dev.to/gpt_desk/why-your-sharpe-24-tradingview-backtest-fails-live-deflated-sharpe-ratio-2-row-csv-parsing-in-26ed
