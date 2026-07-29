"""
The demand > supply signal, computed point-in-time and cross-sectionally.

Hypothesis (stated plainly so it can be tested and falsified):
    Companies whose demand is outrunning their supply -- accelerating revenue,
    expanding gross margin (pricing power), and inventory growing slower than
    revenue (selling everything they make) -- tend to keep surprising to the
    upside for a few quarters, because sell-side estimates and price adjust with
    a lag. That lag, if it exists, is the alpha.

    This is a real effect in the literature (post-earnings-announcement drift,
    fundamental momentum) but it is *weak and largely arbitraged in large caps*.
    A negative or marginal result here is an honest and expected outcome; the
    evaluation harness is built to detect exactly that (see backtest.py).

Every component is built from EDGAR facts gated on the rebalance date, so the
score for company X on date D uses only what was public about X by D.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from . import edgar

@dataclass(frozen=True)
class Components:
    ticker: str
    rev_accel: float
    margin_expansion: float
    inv_gap: float
    n_quarters: int

def _yoy(series: pd.Series) -> pd.Series:
    """Year-over-year growth of a quarterly series (needs same quarter y-1)."""
    return series / series.shift(4) - 1.0

def compute_components(company_facts: dict, ticker: str, as_of: date) -> Components | None:
    """Raw (un-standardized) demand>supply components for one name at `as_of`.
    Returns None when there isn't enough point-in-time history."""
    rev = edgar.quarterly_revenue(company_facts, as_of)
    rev = rev[rev > 0]
    if rev.shape[0] < 6:
        return None

    yoy = _yoy(rev).replace([np.inf, -np.inf], np.nan).dropna()
    if yoy.shape[0] < 2:
        return None
    rev_accel = float((yoy.iloc[-1] - yoy.iloc[-2]) * 100)
    if not np.isfinite(rev_accel):
        return None

    cogs = edgar.quarterly_cogs(company_facts, as_of)
    gm = ((rev - cogs).reindex(rev.index) / rev).replace([np.inf, -np.inf], np.nan).dropna()
    margin_expansion = float((gm.iloc[-1] - gm.iloc[-5]) * 100) if gm.shape[0] >= 5 else 0.0

    inv = edgar.quarterly_inventory(company_facts, as_of)
    inv = inv[inv > 0]
    if inv.shape[0] >= 5 and rev.iloc[-5] > 0:
        inv_yoy = float(inv.iloc[-1] / inv.iloc[-5] - 1.0)
        rev_yoy = float(rev.iloc[-1] / rev.iloc[-5] - 1.0)
        inv_gap = (rev_yoy - inv_yoy) * 100
        if not np.isfinite(inv_gap):
            inv_gap = 0.0
    else:
        inv_gap = 0.0

    return Components(ticker, rev_accel, margin_expansion, inv_gap, rev.shape[0])

def cross_sectional_score(rows: list[Components]) -> pd.DataFrame:
    """Standardize each component cross-sectionally (z-score, winsorized) and
    sum into a composite. Cross-sectional standardization is what makes this a
    *relative* bet on the day's universe rather than an absolute threshold that
    drifts with the macro cycle."""
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([r.__dict__ for r in rows]).set_index("ticker")

    comp_cols = ["rev_accel", "margin_expansion", "inv_gap"]
    z = pd.DataFrame(index=df.index)
    for c in comp_cols:
        x = df[c].clip(*df[c].quantile([0.02, 0.98]).values)
        std = x.std(ddof=0)
        z[c] = 0.0 if std == 0 or np.isnan(std) else (x - x.mean()) / std

    df["score"] = z[comp_cols].mean(axis=1)
    df["rank"] = df["score"].rank(ascending=False)
    return df.sort_values("score", ascending=False)
