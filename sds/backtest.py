"""
Evaluation harness.

Returns are the least informative output of a factor study, because a lucky
equity curve is easy to produce and hard to defend. This harness reports the
things an interviewer actually asks about:

  * Information coefficient (IC): rank correlation of signal with forward return,
    per rebalance. Mean IC and its t-stat say whether the signal has any
    monotone relationship with returns at all.
  * Turnover and transaction costs: a signal that only works before costs is not
    a strategy. Costs are charged on realized turnover.
  * Signal decay: IC across horizons (1/3/6/12m). A signal that decays instantly
    is noise; one that persists a few quarters matches the drift hypothesis.
  * Benchmarks: equal-weight universe and SPY (cap-weight proxy).
  * Shuffled-signal control: the identical pipeline with scores randomly permuted
    across names. If the shuffle performs as well as the real signal, the "alpha"
    is an artifact of the backtest, not the signal.

The engine is deliberately decoupled from EDGAR/yfinance: it consumes a
precomputed {rebalance_date -> score Series} panel and a price frame, so it can
be unit-tested offline and so signal construction can't accidentally see future
prices.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from .prices import forward_return

@dataclass
class BacktestConfig:
    horizon_days: int = 63
    quantile: float = 0.2
    cost_bps: float = 10.0
    long_only: bool = False
    decay_horizons: tuple = (21, 63, 126, 252)
    seed: int = 7

@dataclass
class BacktestResult:
    periods: pd.DataFrame
    summary: dict
    decay: pd.Series
    shuffle_summary: dict
    benchmarks: pd.DataFrame = field(default_factory=pd.DataFrame)

def _weights(scores: pd.Series, cfg: BacktestConfig) -> pd.Series:
    """Map scores to portfolio weights that sum to 0 (long-short) or 1 (long-only)."""
    s = scores.dropna()
    if s.shape[0] < 5:
        return pd.Series(dtype=float)
    n = max(1, int(round(len(s) * cfg.quantile)))
    ranked = s.sort_values(ascending=False)
    longs = ranked.index[:n]
    if cfg.long_only:
        w = pd.Series(0.0, index=s.index)
        w[longs] = 1.0 / n
        return w
    shorts = ranked.index[-n:]
    w = pd.Series(0.0, index=s.index)
    w[longs] = 0.5 / n
    w[shorts] = -0.5 / n
    return w

def _portfolio_return(weights: pd.Series, fwd: pd.Series) -> float:
    common = weights.index.intersection(fwd.index)
    if len(common) == 0:
        return np.nan
    return float((weights.loc[common] * fwd.loc[common]).sum())

def _run_once(panel: dict, prices: pd.DataFrame, cfg: BacktestConfig,
              shuffle: bool) -> pd.DataFrame:
    rng = np.random.default_rng(cfg.seed)
    prev_w = pd.Series(dtype=float)
    recs = []
    for asof in sorted(panel.keys()):
        scores = panel[asof].dropna()
        if scores.empty:
            continue
        if shuffle:
            scores = pd.Series(rng.permutation(scores.values), index=scores.index)

        fwd = forward_return(prices, pd.Timestamp(asof), cfg.horizon_days)
        if fwd.empty:
            continue

        common = scores.index.intersection(fwd.index)
        if len(common) < 10:
            continue
        ic = spearmanr(scores.loc[common], fwd.loc[common]).correlation

        w = _weights(scores.loc[common], cfg)
        gross = _portfolio_return(w, fwd)

        turnover = (w.subtract(prev_w, fill_value=0.0)).abs().sum()
        cost = turnover * cfg.cost_bps / 1e4
        prev_w = w

        recs.append({
            "date": pd.Timestamp(asof), "ic": ic, "n": len(common),
            "gross": gross, "turnover": turnover, "cost": cost,
            "net": gross - cost,
        })
    return pd.DataFrame(recs).set_index("date") if recs else pd.DataFrame()

def _summarize(periods: pd.DataFrame, horizon_days: int) -> dict:
    if periods.empty:
        return {"n_periods": 0}
    ic = periods["ic"].dropna()
    per_year = 252 / horizon_days
    net = periods["net"].dropna()
    ann_ret = net.mean() * per_year
    ann_vol = net.std(ddof=0) * np.sqrt(per_year)
    return {
        "n_periods": int(len(periods)),
        "mean_ic": float(ic.mean()),
        "ic_t_stat": float(ic.mean() / (ic.std(ddof=0) / np.sqrt(len(ic)))) if len(ic) > 1 else np.nan,
        "ic_hit_rate": float((ic > 0).mean()),
        "gross_ann_return": float(periods["gross"].mean() * per_year),
        "net_ann_return": float(ann_ret),
        "ann_vol": float(ann_vol),
        "net_sharpe": float(ann_ret / ann_vol) if ann_vol else np.nan,
        "avg_turnover": float(periods["turnover"].mean()),
    }

def _decay(panel: dict, prices: pd.DataFrame, cfg: BacktestConfig) -> pd.Series:
    out = {}
    for h in cfg.decay_horizons:
        ics = []
        for asof in sorted(panel.keys()):
            scores = panel[asof].dropna()
            fwd = forward_return(prices, pd.Timestamp(asof), h)
            common = scores.index.intersection(fwd.index)
            if len(common) >= 10:
                ics.append(spearmanr(scores.loc[common], fwd.loc[common]).correlation)
        out[h] = float(np.nanmean(ics)) if ics else np.nan
    return pd.Series(out, name="mean_ic")

def _benchmarks(prices: pd.DataFrame, panel: dict, cfg: BacktestConfig) -> pd.DataFrame:
    """Equal-weight universe and SPY (cap-weight proxy), same horizons/dates."""
    recs = []
    for asof in sorted(panel.keys()):
        fwd = forward_return(prices, pd.Timestamp(asof), cfg.horizon_days)
        universe = panel[asof].dropna().index.intersection(fwd.index)
        ew = float(fwd.loc[universe].mean()) if len(universe) else np.nan
        spy = float(fwd.loc["SPY"]) if "SPY" in fwd.index else np.nan
        recs.append({"date": pd.Timestamp(asof), "equal_weight": ew, "spy": spy})
    return pd.DataFrame(recs).set_index("date") if recs else pd.DataFrame()

def run_backtest(panel: dict, prices: pd.DataFrame,
                 cfg: BacktestConfig | None = None) -> BacktestResult:
    """`panel`: {rebalance_date -> Series(score, index=ticker)}. `prices`: wide
    adjusted closes including 'SPY' for the benchmark."""
    cfg = cfg or BacktestConfig()
    periods = _run_once(panel, prices, cfg, shuffle=False)
    shuffled = _run_once(panel, prices, cfg, shuffle=True)
    return BacktestResult(
        periods=periods,
        summary=_summarize(periods, cfg.horizon_days),
        decay=_decay(panel, prices, cfg),
        shuffle_summary=_summarize(shuffled, cfg.horizon_days),
        benchmarks=_benchmarks(prices, panel, cfg),
    )
