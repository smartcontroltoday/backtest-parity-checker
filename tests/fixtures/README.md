# Fixtures

## `real/`

Copies from the repository `strategy-research-case` (project 04 of this portfolio), tag `v0.1.0`, commit
`6b601c9afb9f53701979ca6c6764936b1ec49ece`, development period only (2024-01-01 to 2026-06-30). Nothing from its
holdout, which begins on 2026-07-01, was opened or copied. A test checks the dates and the checksums.

| File | Path in the source | SHA-256 |
|---|---|---|
| `ema_rsi_atr_report.htm` | `reports/mt5/development/ema_rsi_atr_report.htm` | `aaf5d641e93d21a0f53d3d5f0ee32fc8619ddb9c04697f3e789eb55cda2562f9` |
| `mt5_executions.csv` | `reports/results/development/mt5_executions.csv` | `12e42ac362cb8cb0f667a2e38f5c34df4f0c3a9e63f276827ac588896c3a6080` |
| `python_executions.csv` | `reports/results/development/python_executions.csv` | `c1cf01b7dad6aa9c7e5c1f0298e7c91ccefa001227d2c5000efe093ef76b6699` |

The report is the unchanged output of the MetaTrader 5 Strategy Tester (UTF-16). It was searched for account numbers and
personal names; it contains neither. The server and company names are public names of the broker.

| File | Origin |
|---|---|
| `tradingview_screen.csv` | typed by hand from five screenshots of the TradingView trade list (trades 1 to 48) |
| `tradingview_transcription.csv` | the same in the normalised format, written by `tools/build_transcription.py` |

The transcription is **not an export**. Limits:

* The screen shows side (arrow), status, entry and exit time, size, rounded position value, result and percentage. It
  does not show prices, symbol, costs or signal names. Those cells are empty.
* The screen shows no year. 2026 is inferred: position values fit the gold price of the MetaTrader trades on those
  dates, and the list is regular in that year's weekdays (exits at 18:00 or later on Sundays).
* The screen shows no time zone. `parity zones` tests it, see the main README.
* `tools/build_transcription.py` checks numbers 1 to 48, sign against WIN/LOSS, percentage against result and position
  value within rounding, and the order of times. A wrong minute or day that keeps the order would not be noticed by it.
* The screenshots themselves are not committed.

## `synthetic/`

Made by hand for the tests. **None of them came from TradingView**; prices and trades are invented, the column names
follow `docs/TRADINGVIEW_FORMAT.md`.

| File | Columns |
|---|---|
| `tradingview_2026.csv` | current names (`Trade number`, `Net PnL USD`, `Duration (bars)`), exit row first, one open position |
| `tradingview_2025.csv` | names before that (`Trade #`, `Net P&L USD`), newest trade first |
| `tradingview_old.csv` | oldest names (`Date/Time`, `Contracts`, `Profit USD`), entry row first |
