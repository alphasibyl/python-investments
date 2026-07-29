# Demand > Supply — a point-in-time cross-sectional equity screen

A small, honest reconstruction of a fundamentals-based equity screen I first built
on Quantopian at 18 and lost when the platform shut down in 2020. This version is
rebuilt from scratch with the bias controls the original didn't have, because the
point of the repo is not the returns — it's whether the research is defensible.

## Hypothesis

Companies whose **demand is outrunning their supply** tend to keep beating
expectations for a few quarters, because sell-side estimates and price adjust with
a lag. "Demand > supply" is operationalized from three fundamentals:

| Signal | Reads as | Sign |
|---|---|---|
| Revenue-growth **acceleration** (Δ YoY growth) | demand inflecting up | + |
| Gross-margin **expansion** | pricing power, can't keep up with demand | + |
| Revenue growth **minus** inventory growth | selling everything they make | + |

The three are winsorized, z-scored **cross-sectionally** each rebalance, and
equal-weighted into a composite. Cross-sectional standardization makes this a
*relative* bet on the day's universe, not an absolute threshold that drifts with
the macro cycle.

**Prior on the result:** this is fundamental momentum / a cousin of post-earnings
drift. It's real in the literature but **weak and largely arbitraged in large
caps**. A marginal or negative net-of-cost result is the expected, honest outcome,
and the harness is built to surface that rather than hide it.

## Why this isn't the yfinance version

The rough earlier version scored names off `yfinance.quarterly_financials`. That
is fine for a live dashboard and wrong for a backtest:

1. **Look-ahead.** A fiscal-2021 10-K isn't public until it's *filed* (Feb–Mar
   2022). yfinance carries no filing date, so a backtest silently uses numbers
   before they existed.
2. **Restatement bias.** yfinance shows *currently restated* figures — values you
   couldn't have known at the time.
3. **Survivorship bias.** Scoring today's S&P 500 backward only ever tests the
   companies that survived and stayed in the index.

This version fixes all three:

- Fundamentals come from **SEC EDGAR's XBRL `companyfacts` API**, where every
  figure carries the SEC acceptance date it was `filed`. Signals for a name on
  date *D* use only facts with `filed <= D`, taking the most recently filed value
  per fiscal period. Enforced with an assertion in `edgar._as_of`, not a comment.
- Quarterly revenue/COGS are separated from annual figures by fact duration, and
  **Q4 is derived** as `FY − (Q1+Q2+Q3)` (10-Ks report the full year, not Q4).
- The **universe is point-in-time** (`universe.members_asof`). With no
  reconstructed membership file it raises `SurvivorshipBiasError` rather than
  quietly falling back to today's index.

## What the evaluation reports

Returns are the least informative output, so the harness (`sds/backtest.py`) leads
with everything else an interviewer asks about:

- **Information coefficient** — Spearman corr of score vs forward return per
  rebalance; mean IC, its t-stat, and hit rate.
- **Turnover & transaction costs** — costs charged on realized turnover
  (`cost_bps`, default 10 bps/unit turnover). A signal that only works gross is
  not a strategy.
- **Signal decay** — IC at 1/3/6/12-month horizons.
- **Benchmarks** — equal-weight universe and SPY (cap-weight proxy).
- **Shuffled-signal control** — the identical pipeline with scores permuted across
  names. If the shuffle does as well as the real signal, the "alpha" is a
  backtest artifact.

## Layout

```
sds/edgar.py       EDGAR companyfacts client + point-in-time fact extraction  (the core)
sds/universe.py    point-in-time S&P 500 membership + ticker→CIK map
sds/prices.py      adjusted closes (yfinance) + forward-return helper (eval only)
sds/signals.py     demand>supply components + cross-sectional standardization
sds/backtest.py    IC / turnover / decay / costs / benchmarks / shuffle control
run.py             CLI: `scan` (one date) and `backtest` (walk-forward)
tests/             offline unit tests for the PIT logic and the harness math
```

## Running it

```bash
pip install -r requirements.txt
python -m pytest tests/ -q          # verifies the point-in-time + harness logic, no network
```

Live screen on a single date (current index is fine here):

```bash
python run.py --allow-biased-universe scan --date 2024-12-31
```

Walk-forward backtest (needs the membership file below; first run is slow while it
caches one companyfacts JSON per name):

```bash
python run.py backtest --start 2016-01-01 --end 2024-12-31 --freq Q
```

## The known hard part: point-in-time membership

`data/sp500_membership.csv` with columns `ticker,start_date,end_date` (blank
end_date = still a member; a name that left and rejoined gets two rows). CRSP and
Compustat solve this cleanly and cost money. The free reconstruction walks the
historical S&P 500 add/remove change log (Wikipedia's "Selected changes to the
list of S&P 500 components", or a maintained constituents CSV) backward from
today's list. It's imperfect — ticker changes and same-day swaps introduce small
errors — and I'd rather say "reconstructed list, these known gaps" than pretend to
CRSP precision. Without the file, `backtest` refuses to run unless you pass
`--allow-biased-universe`, which is labelled biased on purpose.

## Results

Run the backtest to populate this section with your own numbers — mean IC, IC
t-stat, net-of-cost Sharpe, decay curve, and the shuffle comparison — and **report
them including the negative ones**. "I built this, tested it properly, and it
doesn't survive transaction costs" is a stronger portfolio statement than a
suspiciously clean equity curve nobody can defend.

## What I'd do with more time / data

- **Point-in-time consensus estimates** (paid: I/B/E/S). The drift story is really
  about *surprise vs expectations*; raw fundamental change is a proxy.
- **As-reported CRSP/Compustat point-in-time** to remove the reconstruction gaps.
- **Segment-level demand** from XBRL dimensional facts, not just consolidated.
- **Neutralize** the composite to sector and size before ranking, so it isn't just
  a bet on whichever sector is accelerating.
- Swap the hand-rolled vectorized engine for `vectorbt` if intraday fills or richer
  cost modeling become worth it; kept transparent here for auditability.

## Limitations (read before trusting anything)

- Free fundamentals: EDGAR is point-in-time for *original* filings but tag drift
  across companies/years means some names are dropped when a concept can't be
  resolved. Coverage is reported per rebalance.
- Q4 derivation assumes the three prior quarters that roll into the annual figure
  are all present; otherwise Q4 is left absent rather than guessed.
- No estimate revisions, no analyst data, no intraday — this is a slow quarterly
  cross-sectional signal, evaluated as one.
