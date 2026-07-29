# leaps/ — SPY LEAPS backtest & the original demand scan

The earlier, rough version of this project: two `yfinance`-based scripts on long-dated
call options (LEAPS) and a fundamentals demand screen. Kept here because the demand
scan below is the direct ancestor of the point-in-time screen in `../sds/` — seeing
the quick version next to the rigorous rebuild is the point.

> Historical option chains aren't free, so premiums are **modeled** with Black-Scholes
> on realized volatility, not taken from real quotes. Every P/L is a model
> approximation — real bid/ask, IV skew, and IV crush move actual fills.

## Scripts

- **`spy_leaps_analyzer.py`** — buys a ~10% ITM ~3-year SPY LEAP each year and values
  it at 1yr / 2yr / expiry; plus a `supply_demand_scan()` that scores names on
  accelerating revenue, margin expansion, inventory-vs-revenue, and relative strength.
- **`top10_leaps_backtest.py`** — the same LEAPS logic across the top-10 SPY holdings,
  December entries, with per-ticker and per-year summaries.

## Running

```bash
pip install yfinance pandas numpy scipy
python leaps/spy_leaps_analyzer.py
python leaps/top10_leaps_backtest.py
```

## Why the rebuild exists

`supply_demand_scan()` here reads *current* fundamentals from `yfinance` — restated,
with no filing dates. That's fine for a live glance and wrong for a backtest (look-ahead
and restatement bias). The `sds/` package in the parent folder fixes exactly that:
point-in-time SEC EDGAR fundamentals gated on filing date, a survivorship-bias-free
universe, and an evaluation harness with an information coefficient, turnover, decay,
costs, and a shuffled-signal control.
