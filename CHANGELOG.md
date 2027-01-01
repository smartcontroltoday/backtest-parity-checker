# Changelog

## 0.1.0 - 2027-01-01

First version.

- Parsers: MetaTrader 5 Strategy Tester report, TradingView "List of trades" CSV (not checked against a real export),
  executions CSV, normalised CSV.
- Time offset of a whole list, also with seasonal clock changes; `parity zones` to find an unknown zone.
- One-to-one minimum-cost matching.
- Seven classes of differences and `unexplained`, with money effects.
- Text, HTML and JSON reports; exit status as in `diff`.
- Demo on three real lists of one strategy.
