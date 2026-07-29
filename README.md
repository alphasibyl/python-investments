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

## Signal construction in detail

Each component is computed per name from its point-in-time quarterly series, then
standardized across the day's universe:

- **Revenue acceleration** — the change in year-over-year quarterly revenue growth:
  `rev_accel = YoY_t − YoY_{t−1}`, where `YoY_t = rev_t / rev_{t−4} − 1`. Positive
  means growth is *inflecting up*, not merely high.
- **Gross-margin expansion** — the change in gross margin over the trailing five
  quarters, `Δ[(rev − cogs) / rev]` in percentage points. Rising margin alongside
  rising revenue is the pricing-power signature of demand outrunning supply.
- **Inventory gap** — revenue's YoY growth minus inventory's YoY growth. Positive
  means the firm is shipping faster than it restocks — selling what it makes.

Each component is winsorized at the 2nd/98th cross-sectional percentiles (so a single
outlier can't dominate), z-scored to mean 0 / unit variance **across that rebalance's
universe**, and the three z-scores are **equal-weighted** into the composite. Equal
weighting is deliberate: fitting component weights on the same data used to test would
manufacture edge (see the multiple-testing note below).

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

### A worked example of the filing-date gate

Scoring Apple on a **2018-03-31** rebalance: its fiscal-2017 10-K (period ending
Sep 2017) was filed in Nov 2017, so it's visible; its fiscal-Q1-2018 10-Q (period
ending Dec 2017) is used only if it was filed by 2018-03-31. Q4-2017 revenue is never
reported directly — the 10-K gives the full year — so it's derived as
`FY2017 − (Q1+Q2+Q3 2017)`. If a period was later restated, the value used is the most
recent one **filed on or before** the rebalance, never the final restatement. All of
this runs through `edgar._as_of`, which asserts no fact with `filed > D` can enter.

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
leaps/             the earlier rough yfinance LEAPS backtester + demand scan this grew out of
```

## Data sources

| Source | Provides | Point-in-time? | Cost |
|---|---|---|---|
| SEC EDGAR `companyfacts` XBRL API | As-reported quarterly/annual fundamentals with `filed` dates | Yes — every fact carries its filing date | Free |
| SEC `company_tickers.json` | ticker → CIK mapping | n/a | Free |
| Wikipedia S&P 500 change log | Add/remove events to reconstruct historical membership | Approximate | Free |
| yfinance | Split/dividend-adjusted daily closes (evaluation only) | Prices only, never fundamentals | Free |

Everything is cached on first fetch (`data/edgar_cache/`, `data/prices.parquet`), so a
re-run is offline and fast. SEC requests are throttled and carry a descriptive
User-Agent, per EDGAR's fair-access policy.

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

Point-in-time backtest, **2017-Q1 → 2023-Q4**, 28 quarterly rebalances, reconstructed
S&P 500 (355 names scored at the start rising to 475 as XBRL history deepens),
long-short top/bottom 20%, 10 bps cost per unit turnover.

![Cumulative net return and per-rebalance information coefficient](docs/results.png)

_Regenerate with `python scripts/plot_results.py` after a backtest run._

| Metric | Signal | Shuffled control |
|---|---:|---:|
| Mean IC | 0.006 | −0.006 |
| **IC t-stat** | **0.32** | −0.63 |
| IC hit rate | 0.54 | 0.46 |
| Gross ann. return | +0.34% | −0.60% |
| **Net ann. return** | **−0.08%** | −1.24% |
| Net Sharpe | −0.02 | −0.74 |
| Avg turnover / qtr | 1.05 | — |

IC decay by horizon: **+0.025 (21d) → +0.006 (63d) → −0.009 (126d) → −0.013 (252d)**.
Long-only benchmarks over the same dates: equal-weight universe +14.2%/yr, SPY +15.4%/yr.

**The signal does not work as a standalone quarterly strategy.** An IC t-stat of 0.32
is indistinguishable from zero (you'd want ~2), and net of a modest 10 bps cost the
long-short book returns roughly nothing (Sharpe ≈ 0). It does clear its own shuffled
control — real IC is positive, the shuffle's is negative — so the construction isn't
manufacturing a phantom edge; there just isn't much edge to find. The decay curve is
the most interesting part: a small positive IC at one month that is gone by a quarter
and reverses after, consistent with a short-lived fundamental-momentum effect that is
already arbitraged out of large caps at the horizon a quarterly rebalance can capture.

This is the honest outcome for large-cap fundamental momentum, and it is reported as
such rather than tuned until an equity curve looked good. The value of the repo is the
*measurement being trustworthy* — point-in-time filings, reconstructed universe,
costs, decay, and a shuffle control — not the result being flattering.

(Reproduce: `python -m sds.build_membership` then
`python run.py backtest --start 2017-01-01 --end 2023-12-31 --freq QE`. Numbers depend
on the membership snapshot and EDGAR/yfinance data at run time.)

## Parameters and the multiple-testing surface

Every knob that could have been tuned, with its default. The more of these you search
over, the more a good-looking backtest is just luck — so they're listed openly, and
the headline result uses these defaults with no per-parameter optimization.

| Parameter | Default | Where |
|---|---|---|
| Rebalance frequency | quarterly (`QE`) | `run.py` |
| Holding horizon | 63 trading days | `BacktestConfig.horizon_days` |
| Portfolio | long-short top/bottom 20% | `BacktestConfig.quantile` |
| Transaction cost | 10 bps per unit turnover | `BacktestConfig.cost_bps` |
| Winsorization | 2nd / 98th percentile | `signals.cross_sectional_score` |
| Component weights | equal | `signals.cross_sectional_score` |
| Minimum PIT history | 6 quarters | `signals.compute_components` |

The composite weights were fixed at equal, not fit; the holding horizon matches the
rebalance; the cost is a single round number. That restraint is the point — for
context, a *real* equity factor typically lands around IC 0.02–0.05, so the observed
0.006 is squarely in the noise band, exactly what an honest test should be able to say.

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

- Free fundamentals: EDGAR is point-in-time for *original* filings. XBRL concept
  usage drifts (most filers only adopted the ASC-606 revenue tag in 2018), so the
  parser merges facts across a tag fallback chain to avoid hiding pre-2018 history.
  A residual coverage ramp remains early in the sample (≈355 → ≈475 names) because
  smaller/newer members genuinely lack six quarters of clean XBRL; coverage is
  printed per rebalance so it's visible, not hidden.
- Q4 derivation assumes the three prior quarters that roll into the annual figure
  are all present; otherwise Q4 is left absent rather than guessed.
- No estimate revisions, no analyst data, no intraday — this is a slow quarterly
  cross-sectional signal, evaluated as one.
