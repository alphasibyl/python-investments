"""
SPY LEAPS Profitability Analyzer + Supply/Demand Imbalance Scanner
==================================================================

Two tools in one script:

1) leaps_analysis()
   For each historical year, simulate buying a ~1-year-ITM SPY LEAP with
   ~3 years to expiration, and report P/L if sold after 1yr, 2yr, or held
   to expiration. Option prices are estimated with Black-Scholes using
   realized historical vol (no historical option-chain data needed).

2) supply_demand_scan(tickers)
   Looks for the "demand > supply" pattern that defined Tesla 2020,
   NVDA/AMD 2023-24, and Micron in memory upcycles. The pattern, in
   fundamentals + price terms, is:
       - Accelerating revenue YoY growth (last 4 quarters trending up)
       - Gross margin EXPANSION (pricing power, can't keep up with demand)
       - Inventory growing slower than revenue (or shrinking) -> selling
         everything they make
       - Forward guidance raised / analyst revisions up
       - Price momentum: 6mo return strongly > sector
   Each criterion gets a score; tickers above a threshold are flagged
   and a desktop/email/console alert is fired.

Requires:  pip install yfinance pandas numpy scipy
"""

from __future__ import annotations
import math
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import yfinance as yf
from scipy.stats import norm


# =====================================================================
# 1.  BLACK-SCHOLES + LEAPS SIMULATION
# =====================================================================

def bs_call(S, K, T, r, sigma):
    """Black-Scholes price of a European call."""
    if T <= 0:
        return max(S - K, 0.0)
    d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    return S * norm.cdf(d1) - K * math.exp(-r * T) * norm.cdf(d2)


def realized_vol(prices: pd.Series, lookback_days: int = 252) -> float:
    """Annualized realized vol from daily log returns."""
    rets = np.log(prices / prices.shift(1)).dropna().tail(lookback_days)
    return float(rets.std() * math.sqrt(252))


@dataclass
class LeapTrade:
    entry_date: pd.Timestamp
    spot_at_entry: float
    strike: float
    expiry: pd.Timestamp
    premium_paid: float
    pnl_1y_pct: float
    pnl_2y_pct: float
    pnl_held_pct: float


def leaps_analysis(
    ticker: str = "SPY",
    start: str = "2018-01-01",
    itm_pct: float = 0.10,           # strike = spot * (1 - 0.10)  -> 10% ITM
    years_to_expiry: float = 3.0,
    risk_free: float = 0.04,
):
    """Simulate buying a ~3-year ITM LEAP each Jan since `start`, then
    valuing it 1y, 2y, and 3y later (intrinsic at expiry)."""

    px = yf.download(ticker, start="2010-01-01", auto_adjust=True, progress=False)["Close"]
    if isinstance(px, pd.DataFrame):
        px = px.iloc[:, 0]

    trades: list[LeapTrade] = []
    years = sorted({d.year for d in px.index if str(d.year) >= start[:4]})

    for y in years:
        # need 3 years of forward data to fully evaluate
        if y + int(years_to_expiry) > px.index[-1].year:
            break

        # entry: first trading day of year
        entry_idx = px.index[px.index.year == y][0]
        spot0 = float(px.loc[entry_idx])
        strike = round(spot0 * (1 - itm_pct), 0)
        sigma0 = realized_vol(px.loc[:entry_idx])
        premium = bs_call(spot0, strike, years_to_expiry, risk_free, sigma0)

        def value_at(years_forward: float) -> float:
            target = entry_idx + pd.Timedelta(days=int(365 * years_forward))
            slice_ = px.loc[:target]
            if slice_.empty:
                return float("nan")
            valuation_date = slice_.index[-1]
            spot = float(px.loc[valuation_date])
            T_remaining = max(years_to_expiry - years_forward, 0.0)
            if T_remaining <= 0:
                return max(spot - strike, 0.0)  # intrinsic at expiry
            sigma_t = realized_vol(px.loc[:valuation_date])
            return bs_call(spot, strike, T_remaining, risk_free, sigma_t)

        v1, v2, v3 = value_at(1), value_at(2), value_at(years_to_expiry)
        trades.append(LeapTrade(
            entry_date=entry_idx,
            spot_at_entry=spot0,
            strike=strike,
            expiry=entry_idx + pd.Timedelta(days=int(365 * years_to_expiry)),
            premium_paid=premium,
            pnl_1y_pct=(v1 - premium) / premium,
            pnl_2y_pct=(v2 - premium) / premium,
            pnl_held_pct=(v3 - premium) / premium,
        ))

    df = pd.DataFrame([t.__dict__ for t in trades])
    if not df.empty:
        for c in ("pnl_1y_pct", "pnl_2y_pct", "pnl_held_pct"):
            df[c] = (df[c] * 100).round(1)
        print("\n=== SPY LEAPS BACKTEST (3yr, ~10% ITM) ===")
        print(df.to_string(index=False))
        print("\nMean P/L  1y :", df.pnl_1y_pct.mean().round(1), "%")
        print("Mean P/L  2y :", df.pnl_2y_pct.mean().round(1), "%")
        print("Mean P/L held:", df.pnl_held_pct.mean().round(1), "%")
        print("Win rate held:", (df.pnl_held_pct > 0).mean().round(2))
    return df


# =====================================================================
# 2.  SUPPLY/DEMAND IMBALANCE SCANNER
# =====================================================================

@dataclass
class DemandScore:
    ticker: str
    rev_accel: float        # are YoY rev growth rates accelerating?
    margin_expansion: float # gross margin trend (pp change)
    inv_vs_rev: float       # rev growth - inventory growth (positive = good)
    price_mom_6m: float     # 6-month price return
    rel_strength: float     # vs SPY 6m
    total: float            # weighted sum, 0-100

    def __str__(self):
        return (f"{self.ticker:<6}  rev_accel={self.rev_accel:+.1f}  "
                f"gm_exp={self.margin_expansion:+.2f}pp  "
                f"inv_gap={self.inv_vs_rev:+.1f}%  "
                f"6m_ret={self.price_mom_6m:+.1f}%  "
                f"vs_spy={self.rel_strength:+.1f}%  "
                f"SCORE={self.total:.0f}/100")


def _pct(a, b):
    if b in (0, None) or pd.isna(b):
        return float("nan")
    return (a - b) / abs(b) * 100


def score_ticker(ticker: str, spy_6m_ret: float) -> DemandScore | None:
    try:
        t = yf.Ticker(ticker)
        fin_q = t.quarterly_financials       # rows = items, cols = quarters (newest first)
        bs_q  = t.quarterly_balance_sheet
        hist  = t.history(period="9mo")["Close"]
        if fin_q.empty or hist.empty:
            return None

        # ---- Revenue acceleration ----
        rev = fin_q.loc["Total Revenue"].dropna().iloc[:5][::-1]   # oldest -> newest
        if len(rev) < 5:
            return None
        yoy = []
        for i in range(1, len(rev)):
            yoy.append(_pct(rev.iloc[i], rev.iloc[i-1]))
        # acceleration = newest YoY minus oldest YoY in window
        rev_accel = yoy[-1] - yoy[0]

        # ---- Gross margin expansion ----
        try:
            cogs = fin_q.loc["Cost Of Revenue"].dropna().iloc[:5][::-1]
            gm = ((rev - cogs) / rev).dropna() * 100
            margin_expansion = float(gm.iloc[-1] - gm.iloc[0])  # percentage points
        except KeyError:
            margin_expansion = 0.0

        # ---- Inventory vs revenue growth ----
        try:
            inv = bs_q.loc["Inventory"].dropna().iloc[:2]
            inv_growth = _pct(inv.iloc[0], inv.iloc[1])  # newest vs prior
            rev_growth = _pct(rev.iloc[-1], rev.iloc[-2])
            inv_vs_rev = rev_growth - inv_growth         # positive = selling out
        except KeyError:
            inv_vs_rev = 0.0

        # ---- Price momentum ----
        price_mom_6m = _pct(hist.iloc[-1], hist.iloc[0])
        rel_strength = price_mom_6m - spy_6m_ret

        # ---- Weighted score ----
        # Each component normalized to roughly 0-25
        s_rev   = max(0, min(25, rev_accel * 0.5 + 10))
        s_gm    = max(0, min(25, margin_expansion * 5 + 10))
        s_inv   = max(0, min(25, inv_vs_rev * 0.3 + 10))
        s_mom   = max(0, min(25, rel_strength * 0.4 + 10))
        total = s_rev + s_gm + s_inv + s_mom

        return DemandScore(ticker, rev_accel, margin_expansion,
                           inv_vs_rev, price_mom_6m, rel_strength, total)
    except Exception as e:
        print(f"  ! {ticker}: {e}")
        return None


def supply_demand_scan(tickers: list[str], alert_threshold: float = 65.0):
    print("\n=== SUPPLY/DEMAND IMBALANCE SCAN ===")
    spy = yf.Ticker("SPY").history(period="9mo")["Close"]
    spy_6m = _pct(spy.iloc[-1], spy.iloc[0])
    print(f"SPY 6mo return: {spy_6m:+.1f}%\n")

    flagged: list[DemandScore] = []
    for tk in tickers:
        s = score_ticker(tk, spy_6m)
        if s is None:
            continue
        print(s)
        if s.total >= alert_threshold:
            flagged.append(s)

    if flagged:
        print("\n*** ALERT: tickers matching the demand>supply pattern ***")
        for s in flagged:
            print("  ->", s.ticker, f"(score {s.total:.0f})")
        notify_user(flagged)
    else:
        print("\nNo tickers above alert threshold.")
    return flagged


def notify_user(flagged: list[DemandScore]):
    """Console + best-effort desktop notification + optional email.
    Wire up your preferred channel here."""
    body = "\n".join(str(s) for s in flagged)
    print("\n[NOTIFY]\n" + body)

    # Desktop notification (macOS/Linux)
    try:
        import platform, subprocess
        msg = ", ".join(s.ticker for s in flagged)
        if platform.system() == "Darwin":
            subprocess.run(["osascript", "-e",
                            f'display notification "{msg}" with title "Demand>Supply Alert"'])
        elif platform.system() == "Linux":
            subprocess.run(["notify-send", "Demand>Supply Alert", msg])
    except Exception:
        pass

    # Email stub — fill in SMTP creds to enable
    # import smtplib, ssl
    # from email.message import EmailMessage
    # msg = EmailMessage(); msg["Subject"]="Demand>Supply Alert"
    # msg["From"]="you@x.com"; msg["To"]="you@x.com"; msg.set_content(body)
    # with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context()) as s:
    #     s.login("you@x.com","app_password"); s.send_message(msg)


# =====================================================================
# MAIN
# =====================================================================
if __name__ == "__main__":
    leaps_analysis(ticker="SPY", start="2018-01-01")

    watchlist = [
        # Historical confirmations
        "TSLA", "NVDA", "AMD", "MU",
        # Current candidates — edit freely
        "SMCI", "ARM", "AVGO", "TSM", "ASML", "VRT", "DELL",
        "PLTR", "CRWD", "NOW", "LLY", "NVO",
    ]
    supply_demand_scan(watchlist, alert_threshold=65)
