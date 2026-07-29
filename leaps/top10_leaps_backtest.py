"""
Top-10 SPY Holdings — 3-Year LEAPS Backtest
============================================

For each of the top-10 SPY components, simulate buying a ~10% ITM
3-year call LEAP on the FIRST TRADING DAY OF DECEMBER each year, then
report P/L if you sold after 1y, 2y, or held to expiration.

Option premiums are estimated with Black-Scholes using realized vol
from yfinance (real historical option chains aren't free). Treat the
output as a model approximation: real bid/ask, IV skew, and IV crush
will move actual fills.

    pip install yfinance pandas numpy scipy
    python top10_leaps_backtest.py
"""

from __future__ import annotations
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
import yfinance as yf
from scipy.stats import norm


TOP10 = ["AAPL", "MSFT", "NVDA", "AMZN", "META",
         "GOOGL", "GOOG", "BRK-B", "TSLA", "AVGO"]

ITM_PCT       = 0.10   # strike = spot * (1 - 0.10)
YEARS_TO_EXP  = 3.0
RISK_FREE     = 0.04
START_YEAR    = 2020
END_YEAR      = 2024   # last December entry that has >=1y of forward data


# ---------- Black-Scholes ----------
def bs_call(S, K, T, r, sigma):
    if T <= 0:
        return max(S - K, 0.0)
    d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    return S * norm.cdf(d1) - K * math.exp(-r * T) * norm.cdf(d2)


def realized_vol(prices: pd.Series, lookback: int = 252) -> float:
    rets = np.log(prices / prices.shift(1)).dropna().tail(lookback)
    return float(rets.std() * math.sqrt(252))


# ---------- Backtest ----------
@dataclass
class Trade:
    ticker: str
    entry: pd.Timestamp
    spot: float
    strike: float
    premium: float
    pnl_1y: float
    pnl_2y: float
    pnl_held: float


def first_trading_day_of_december(px: pd.Series, year: int):
    dec = px.index[(px.index.year == year) & (px.index.month == 12)]
    return dec[0] if len(dec) else None


def backtest_ticker(ticker: str) -> list[Trade]:
    px = yf.download(ticker, start="2015-01-01", auto_adjust=True, progress=False)["Close"]
    if isinstance(px, pd.DataFrame):
        px = px.iloc[:, 0]
    if px.empty:
        print(f"  ! {ticker}: no data")
        return []

    trades: list[Trade] = []
    last_date = px.index[-1]

    for y in range(START_YEAR, END_YEAR + 1):
        entry = first_trading_day_of_december(px, y)
        if entry is None:
            continue

        spot0 = float(px.loc[entry])
        strike = round(spot0 * (1 - ITM_PCT), 2)
        sigma0 = realized_vol(px.loc[:entry])
        premium = bs_call(spot0, strike, YEARS_TO_EXP, RISK_FREE, sigma0)

        def value_at(years_forward: float) -> float:
            target = entry + pd.Timedelta(days=int(365 * years_forward))
            if target > last_date:
                return float("nan")
            valuation = px.loc[:target].index[-1]
            spot = float(px.loc[valuation])
            T_rem = max(YEARS_TO_EXP - years_forward, 0.0)
            if T_rem <= 0:
                return max(spot - strike, 0.0)
            sigma_t = realized_vol(px.loc[:valuation])
            return bs_call(spot, strike, T_rem, RISK_FREE, sigma_t)

        v1, v2, v3 = value_at(1), value_at(2), value_at(YEARS_TO_EXP)

        def pct(v):
            return float("nan") if math.isnan(v) else (v - premium) / premium * 100

        trades.append(Trade(
            ticker=ticker, entry=entry, spot=spot0, strike=strike,
            premium=premium, pnl_1y=pct(v1), pnl_2y=pct(v2), pnl_held=pct(v3),
        ))
    return trades


def main():
    all_trades: list[Trade] = []
    for tk in TOP10:
        print(f"Backtesting {tk}...")
        all_trades.extend(backtest_ticker(tk))

    if not all_trades:
        print("No trades produced.")
        return

    df = pd.DataFrame([t.__dict__ for t in all_trades])
    df["entry"] = df["entry"].dt.strftime("%Y-%m-%d")
    for c in ("spot", "strike", "premium"):
        df[c] = df[c].round(2)
    for c in ("pnl_1y", "pnl_2y", "pnl_held"):
        df[c] = df[c].round(1)

    print("\n=== PER-TRADE RESULTS (December entries, 3yr ~10% ITM LEAPs) ===")
    print(df.to_string(index=False))

    print("\n=== SUMMARY BY TICKER ===")
    summary = df.groupby("ticker")[["pnl_1y", "pnl_2y", "pnl_held"]].mean().round(1)
    summary["trades"] = df.groupby("ticker").size()
    summary["win_rate_held"] = df.groupby("ticker").pnl_held.apply(
        lambda s: (s.dropna() > 0).mean()).round(2)
    print(summary.to_string())

    print("\n=== SUMMARY BY ENTRY YEAR ===")
    df["year"] = pd.to_datetime(df["entry"]).dt.year
    print(df.groupby("year")[["pnl_1y", "pnl_2y", "pnl_held"]].mean().round(1).to_string())

    print("\n=== OVERALL ===")
    print(f"Mean P/L  1y : {df.pnl_1y.mean():+.1f}%")
    print(f"Mean P/L  2y : {df.pnl_2y.mean():+.1f}%")
    print(f"Mean P/L held: {df.pnl_held.mean():+.1f}%")
    print(f"Win rate held: {(df.pnl_held.dropna() > 0).mean():.0%}")

    df.to_csv("leaps_backtest_results.csv", index=False)
    print("\nSaved -> leaps_backtest_results.csv")


if __name__ == "__main__":
    main()
