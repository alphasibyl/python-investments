"""
Daily adjusted close prices.

Prices are the one input where yfinance is legitimate: split/dividend-adjusted
closes are not "restated fundamentals", and we only ever use *past* prices to
build a signal. Forward prices are used solely by the evaluation harness to
compute realized returns -- never inside signal construction.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

CACHE = Path(__file__).resolve().parent.parent / "data" / "prices.parquet"

def load_prices(tickers: list[str], start: str, end: str,
                use_cache: bool = True) -> pd.DataFrame:
    """Wide DataFrame of adjusted closes: index=date, columns=ticker."""
    if use_cache and CACHE.exists():
        cached = pd.read_parquet(CACHE)
        have = set(cached.columns)
        need = [t for t in tickers if t not in have]
        if not need and cached.index.min() <= pd.Timestamp(start):
            return cached.loc[start:end, [t for t in tickers if t in have]]

    import yfinance as yf

    raw = yf.download(tickers, start=start, end=end, auto_adjust=True,
                      progress=False)["Close"]
    if isinstance(raw, pd.Series):
        raw = raw.to_frame(tickers[0])
    raw = raw.sort_index()
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    raw.to_parquet(CACHE)
    return raw

def forward_return(prices: pd.DataFrame, asof: pd.Timestamp,
                   horizon_days: int) -> "pd.Series":
    """Realized return from the close on/after `asof` to `horizon_days` later.
    Used ONLY for evaluation, never for signal construction."""
    idx = prices.index
    start_pos = idx.searchsorted(asof)
    end_pos = start_pos + horizon_days
    if end_pos >= len(idx):
        return pd.Series(dtype=float)
    p0 = prices.iloc[start_pos]
    p1 = prices.iloc[end_pos]
    return (p1 / p0 - 1.0).dropna()
