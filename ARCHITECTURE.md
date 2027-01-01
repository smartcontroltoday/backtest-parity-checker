# Architecture

| Module | Task |
|---|---|
| `model.py` | `Trade` (one closed position, UTC, `Decimal`), `TradeList`, `ParityError` |
| `timezones.py` | IANA zone plus fixed shift to UTC; clock-change seasons |
| `parsers/` | one file per format; `detect` looks at the content, never at the file name |
| `config.py` | tolerances |
| `align.py` | time offset of a whole list |
| `match.py` | one-to-one matching |
| `classify.py` | names the differences of a pair |
| `compare.py` | runs the steps, holds the result |
| `zonescore.py` | scores zones for a list of bare wall-clock times |
| `report.py`, `cli.py` | output and command line |

## Trade, not execution

The shared portfolio contract is a list of executions. The tool works on closed positions, because TradingView exports
them, and because "the exit is one bar late" needs both ends. Executions are paired only when they strictly alternate.
Anything else would need an allocation rule such as FIFO, and the two sides may use different rules.

## A parser returns everything or nothing

A half-read list would show up as "missing trades", the very thing the tool measures. So each parser looks for proof of
completeness:

* MT5: running balance after each deal, totals row, `Total Deals`, `Total Trades`, closing `</html>`.
* Own format: the number of rows is in the first line, and the last line must be finished.
* Executions: entries and exits alternate. A missing complete pair at the end cannot be noticed.
* TradingView: consecutive numbers, equal values in both rows of a trade. No count exists, so a cut exactly between two
  trades cannot be noticed.

The price of this rule: reports with partial closes, hedging or another language are refused for now. Supporting them without a real
sample would be guessing.

## Order of the steps

Align, then match, then classify. An offset of five hours would otherwise pair trades with the wrong neighbours.

**Align.** For each offset from -14 to +14 hours in steps of 15 minutes, count the entries and exits that share side and
bar. This happens per season, defined by US and EU summer time, because a wrong zone often has other clock rules. An offset is
accepted when at least five trades exist, it fits at least half of them, zero fits at most half as well, and no other
offset comes close. A season with fewer trades may only confirm an offset found in another one. Exits are counted too:
if all entries move by one bar and the exits stay, no offset wins, and the shift is reported per trade.

**Match.** Trades form groups that no gap larger than the window divides. In each group the Hungarian algorithm finds the
cheapest complete assignment. The cost is a tuple packed into one integer: anomalies and bar distance, price, size, exit,
result. Integers of any length make this exact. Leaving a pair apart costs slightly more than two anomalies, so "one exact
pair and two single trades" beats "two doubtful pairs". The algorithm is cubic; groups above 300 trades are refused with advice.

Alternatives: sorting and walking both lists is fast, but one missing trade shifts the rest. SciPy has the assignment, but
only with floating point costs, and it would be a large dependency for groups of a few trades.

**Classify.** Each leg is checked for time first. If the bar differs, the price difference belongs to the other bar and is
not reported a second time. A constant spread is looked for in entries only, since stops and targets also depend on the
entry price. Then

```text
result right - result left = entry + exit + size + commission + swap + rest
```

A rest above the tolerance is `unexplained`. If prices are missing, the whole remainder is.

## Honest limits of classification

Lists show patterns, not causes. `fill_price` can be slippage, another feed or a changing spread. Limits keep a class from
absorbing everything: 0.1 % for fills, one bar for shifts, one step for sizes. The real lists
were looked at while the tool was built, so these values are not blind choices. They are round numbers with a reason (one
bar is what open/close labels or next-bar execution can cause), and they were not widened to clear the demo: a fill limit
of 0.2 % would have "explained" three of its four unexplained prices.

## Numbers and time

`Decimal` everywhere, no binary floating point. All times are aware UTC. Wall-clock times that a clock change skips or
repeats are errors; the program does not choose one.

## Report

HTML without scripts or external files, all values from input files escaped. JSON (`parity-report/1`) keeps decimals as text.
