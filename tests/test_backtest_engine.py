"""
Synthetic smoke test for the evaluation harness (no network).

We plant a signal that genuinely predicts forward returns, then check that:
  * the engine runs end to end and produces finite stats,
  * the real signal's mean IC is clearly positive,
  * the shuffled control's mean IC is ~0 and well below the real signal.
This guards the harness math itself; it says nothing about the real strategy.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from sds.backtest import BacktestConfig, run_backtest

def _synthetic(n_names=60, n_rebals=12, horizon=21, seed=1):
    rng = np.random.default_rng(seed)
    tickers = [f"T{i:03d}" for i in range(n_names)] + ["SPY"]
    dates = pd.bdate_range("2015-01-01", periods=n_rebals * horizon + 300)

    panel = {}
    prices = pd.DataFrame(100.0, index=dates, columns=tickers)
    rebal_dates = dates[100:100 + n_rebals * horizon:horizon]
    for d in rebal_dates:
        scores = pd.Series(rng.normal(size=n_names), index=tickers[:-1])
        panel[d] = scores
        pos = dates.searchsorted(d)

        fwd = 0.02 * scores + rng.normal(scale=0.03, size=n_names)
        for tk, r in fwd.items():
            prices.iloc[pos + horizon:, prices.columns.get_loc(tk)] *= (1 + r)
    return panel, prices

def test_engine_runs_and_signal_beats_shuffle():
    panel, prices = _synthetic()
    cfg = BacktestConfig(horizon_days=21, cost_bps=10.0)
    res = run_backtest(panel, prices, cfg)

    assert res.summary["n_periods"] > 0
    assert np.isfinite(res.summary["mean_ic"])

    assert res.summary["mean_ic"] > 0.1

    assert res.summary["mean_ic"] > res.shuffle_summary["mean_ic"] + 0.1

    assert res.summary["net_ann_return"] < res.summary["gross_ann_return"]
