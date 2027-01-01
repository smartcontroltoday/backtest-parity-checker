# backtest-parity-checker

The same strategy, run in MetaTrader 5, TradingView and Python, rarely gives the same trades. This tool reads two trade
lists, matches them one to one and says **how** they differ: a wrong time zone, a bar shift, costs, fills, size rounding,
missing or extra trades. What fits no pattern is reported as `unexplained`, not given a made-up cause.

It is a command line tool in Python with no dependencies except time zone data.

## Quick start

Needs [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/smartcontroltoday/backtest-parity-checker.git
cd backtest-parity-checker
uv run parity demo
```

The demo compares three real lists of one gold strategy (XAUUSD, H1) and writes HTML and JSON reports to `out/demo`.
All output shown below is printed by it, and a test compares this page with it.

## Demo: three platforms, one strategy

The strategy and the MetaTrader and Python lists come from my `strategy-research-case` project, development period only
([provenance](tests/fixtures/README.md)).

### MetaTrader 5 and Python, 2024-01 to 2026-06

```text
242 trades left, 242 right, 242 matched, 16 without any difference
240 matched trades have times that differ only inside a bar (not a difference)
time: no offset of the whole list found

class             where        trades  effect
bar_timing_shift  exit time         1  -44.80
fill_price        entry price     110  +99.90
fill_price        exit price      217  -76.00
unexplained       entry price       1  +44.90
unexplained       exit price        3  -66.30
unexplained       exit time         3   -3.90
effect: right minus left in quote currency, where it can be computed
```

Every trade has its partner. Most fills differ by cents, because MetaTrader fills on ticks and the Python engine on bars.
Seven trades contain something that the tool does not explain. It lists them; what is known about them:

* Three exits are 2, 3 and 16 bars apart. Near a stop or target, a small difference in spread or entry price decides
  whether the level is touched now or hours later. The lists alone do not prove that, so the class stays `unexplained`.
* One entry differs by 4.49 USD at 23:05 UTC, which is 01:05 broker time. The source project documents the reason: this
  broker quotes from 01:00 but accepts orders from 01:05. That knowledge is not in the lists.
* Three exits differ by more than 0.1 % in the same bar. The comments of these deals in the MetaTrader report name the level
  that was hit: the fills are 3.07 and 6.31 USD beyond the stop and 15.16 USD beyond the target. Python fills at the level.
  The tool does not read that price from the comment, so it does not claim it.

The effects add up to -46.20 USD. With the swap difference of 1.03 USD, which this Python list does not contain, that is the
-45.17 USD net difference which the source project reports with its own code. A test checks this sum.

### Which time zone is the TradingView list in?

TradingView prints the chart's wall clock without naming the zone. `parity zones` tries zones against the MetaTrader
list and counts entries and exits that fall into the same hour:

```text
zone              US winter, EU winter  US summer, EU winter  US summer, EU summer  total
(possible)                          22                     6                    68     96
America/New_York                    21                     6                    67     94
UTC-04:00                            1                     6                    67     74
UTC-05:00                           20                     0                     0     20
```

New York time fits 94 of 96. Neither fixed offset fits both winter and summer, and the weeks in March when only the US
had changed its clocks rule out European rules. Another zone with the same clock rules, such as Toronto, would
look identical. The two misses are the entries of trades 1 and 48, which differ for another reason (below).

### MetaTrader 5 and TradingView, 2026

**The TradingView list is a hand transcription of five screenshots, not an export.** It has no prices, and the price feed is
not the broker's. This part shows how the tool behaves on real, incomplete data. It is not a claim of parity.

```text
51 trades left, 48 right, 48 matched, 1 without any difference
48 matched trades have times that differ only inside a bar (not a difference)
result per matched trade: absolute difference median 3.69, maximum 63.77
time: no offset of the whole list found

class             where       trades   effect
bar_timing_shift  entry time       1
missing_trade     trade            3  -111.07
unexplained       entry time       1
unexplained       result          47  +250.34
effect: right minus left in quote currency, where it can be computed
```

* All 48 TradingView trades have a partner with the same side. 46 agree in the hour of entry and of exit.
* Two entries differ: trade 48 by one bar (`bar_timing_shift`) and trade 1 by two bars (`unexplained`). The feeds
  may have crossed in different hours; without TradingView's bars this cannot be checked.
* Three MetaTrader trades of 2 to 5 January come before the first TradingView trade. The screenshots do not show why.
* 47 results differ, by 3.69 USD in the median for 10 ounces. Without prices the cause cannot be determined, so all 47 are
  `unexplained`. The MetaTrader results also contain swap, and the screen does not say whether TradingView's do.

### The same list with a wrong zone

Declaring the TradingView times as UTC shows the detection of a zone error that changes with the clocks:

```text
time: the offset changes with the clocks: wrong zone with summer time

season                left  right   offset  same bar*                                            status
US winter, EU winter    14     11  +5:00 h    0 -> 20                                       established
US summer, EU winter     3      3  +4:00 h     0 -> 6  few trades, confirms an offset of another season
US summer, EU summer    34     34  +4:00 h    0 -> 67                                       established
* entries and exits in the same bar, before -> after the offset
```

## Use your own lists

```bash
uv run parity compare report.htm trades.csv \
  --left-tz America/New_York+07:00 --left-contract-size 100 \
  --right-tz America/New_York --html report.html --details
```

| Input | Status |
|---|---|
| MetaTrader 5 Strategy Tester report (HTML) | English terminal; one symbol, one position at a time, closed in full. Checked with a real report: deals add up to the printed totals, and the result equals that of an independent parser |
| TradingView "List of trades" (CSV) | **has not been checked against a real export.** Built from documentation, [sources and open points](docs/TRADINGVIEW_FORMAT.md). XLSX is refused |
| Executions CSV | `trade_id,symbol,side,qty,price,ts,commission`, entry and exit alternating |
| Normalised CSV | written by `parity convert`; the format for any other engine |

* `--left-tz`: MetaTrader and TradingView files do not contain their zone, so it has to be given. Many MetaTrader brokers
  use New York time + 7 hours, written `America/New_York+07:00`; check yours.
* `--left-contract-size`: units per lot, so that 0.10 lot of gold and 10 ounces are the same size.
* Exit status as in `diff`: 0 no differences, 1 differences, 2 error. This makes it usable in CI.

Anything the parser does not fully understand is an error with the reason, never a partial list: cut files, other languages,
unknown columns, partial closes, hedged positions, wall-clock times that a clock change repeats.

## Classes

| Class | Given when |
|---|---|
| `timezone_offset` | one offset per clock-change season brings the whole list into place |
| `bar_timing_shift` | entry or exit lies one bar away, or the whole list is shifted by one bar |
| `spread_commission` | commission or swap differ, or buys and sells show a constant price gap |
| `fill_price` | same bar, price within 0.1 % |
| `size_rounding` | sizes differ by less than one quantity step |
| `missing_trade`, `extra_trade` | no partner in the right or left list |
| `unexplained` | everything else |

A trade can have several classes. A class names a pattern; it does not prove a cause. All limits are
options. The defaults are round numbers, and they were not widened to make the demo look better.

## How it works

```mermaid
flowchart LR
    A[MT5 report] --> P[parsers<br/>complete list or error]
    B[TradingView CSV] --> P
    C[executions or<br/>normalised CSV] --> P
    P --> M[Trade<br/>UTC, Decimal]
    M --> Z[align<br/>offset of the whole list]
    Z --> G[match<br/>one to one, lowest cost]
    G --> K[classify<br/>pattern or unexplained]
    K --> R[text, HTML, JSON]
```

## Design decisions

* **The offset comes from the whole list**, per clock-change season, and needs clear evidence. One late trade is never
  called a zone error.
* **Matching is an exact minimum-cost assignment.** With a greedy matcher one missing trade can shift all its neighbours.
* **Money is accounted for.** For each pair the difference in result is broken down into price, size and costs. A rest
  that does not fit is reported.
* **Empty is not zero.** Values that a source does not give are "not compared".

More in [ARCHITECTURE.md](ARCHITECTURE.md).

## Known limitations

* The TradingView parser is unverified (see above). A file cut exactly between two trades cannot be noticed.
* On H1 a list shifted by one bar and a zone error of one hour look the same. The report says so.
* Bars are 1 to 60 minutes long. For H4 and D1 use `--bar 60` and a larger `--max-shift` and `--window`.
* Differences inside one bar are not counted as differences; the report gives their number.
* A spread that changes from trade to trade is reported as `fill_price`.
* Results are checked as price difference x size. Instruments quoted in another currency than the account will show
  `unexplained` results.

## Development

```bash
uv run ruff format --check . && uv run ruff check .
uv run mypy
uv run pytest
uv run python tools/mutation_check.py   # breaks the code on purpose; every break must be caught
```

## License

MIT. A tool for checking backtests, not financial advice.
