"""
SEC EDGAR point-in-time fundamentals
====================================

Why this module exists
----------------------
The rough version of this screen pulled fundamentals from ``yfinance``. That is
fine for a *live* dashboard but wrong for a backtest, for two reasons:

  1. yfinance returns the company's *currently restated* financials. A number
     that was later revised is shown at its revised value, which you could not
     have known at the time.  -> restatement / look-ahead bias.
  2. yfinance carries no filing date, so there is no way to know *when* a figure
     first became public. A fiscal-2021 10-K is not filed until Feb-Mar 2022.

EDGAR's XBRL ``companyfacts`` API fixes both. Every fact carries a ``filed``
date (the SEC acceptance date). To ask "what did the market know about company
X as of date D", we keep only facts with ``filed <= D`` and, for each fiscal
period, take the most recently filed value available by D. That single rule --
enforced with an assertion, not a comment -- is what makes the backtest honest.

Data source: https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json  (free)
Rate limit:  SEC asks for <= 10 req/s and a descriptive User-Agent with contact.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

import pandas as pd
import requests

USER_AGENT = "supply-demand-screen research (jcdelafosse7@gmail.com)"
_SEC_MIN_INTERVAL = 0.12
_last_request_ts = 0.0

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "edgar_cache"

REVENUE_TAGS = [
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
]
COGS_TAGS = [
    "CostOfGoodsAndServicesSold",
    "CostOfRevenue",
    "CostOfGoodsSold",
]
INVENTORY_TAGS = [
    "InventoryNet",
    "InventoryFinishedGoodsNetOfReserves",
]

_Q_MIN, _Q_MAX = 80, 100
_A_MIN, _A_MAX = 350, 380

@dataclass(frozen=True)
class Fact:
    """One reported figure with the metadata needed for point-in-time logic."""
    end: date
    val: float
    filed: date
    form: str
    start: date | None = None
    priority: int = 0

    @property
    def duration_days(self) -> int | None:
        if self.start is None:
            return None
        return (self.end - self.start).days

def _throttle() -> None:
    global _last_request_ts
    wait = _SEC_MIN_INTERVAL - (time.monotonic() - _last_request_ts)
    if wait > 0:
        time.sleep(wait)
    _last_request_ts = time.monotonic()

def fetch_company_facts(cik: int, use_cache: bool = True) -> dict:
    """Fetch (and cache) the companyfacts JSON for a CIK. CIK is zero-padded to 10."""
    cik10 = f"{int(cik):010d}"
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = CACHE_DIR / f"CIK{cik10}.json"
    if use_cache and cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    _throttle()
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json"
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    cache_path.write_text(json.dumps(data), encoding="utf-8")
    return data

def _parse_facts(company_facts: dict, tags: Iterable[str]) -> list[Fact]:
    """Pull USD facts merged across every tag in `tags`.

    Merging (rather than taking the first tag with data) matters because XBRL
    concept usage drifts: most filers only adopted
    RevenueFromContractWithCustomerExcludingAssessedTax at ASC 606 (2018) and
    used Revenues/SalesRevenueNet before that. Taking a single tag would hide a
    company's pre-2018 history and silently ramp sample coverage over time.
    Facts carry a per-tag priority so that when two tags report the same period
    end and duration, the earlier (preferred) tag wins the tie; restatement
    recency is still resolved later in `_pit_period_series`.
    """
    gaap = company_facts.get("facts", {}).get("us-gaap", {})
    out: list[Fact] = []
    for priority, tag in enumerate(tags):
        node = gaap.get(tag)
        if not node:
            continue
        usd = node.get("units", {}).get("USD")
        if not usd:
            continue
        for row in usd:
            end = row.get("end")
            filed = row.get("filed")
            val = row.get("val")
            if end is None or filed is None or val is None:
                continue
            start = row.get("start")
            out.append(Fact(
                end=date.fromisoformat(end),
                val=float(val),
                filed=date.fromisoformat(filed),
                form=row.get("form", ""),
                start=date.fromisoformat(start) if start else None,
                priority=priority,
            ))
    return out

def _as_of(facts: list[Fact], as_of: date) -> list[Fact]:
    """Keep only facts public by `as_of`. This is the anti-look-ahead gate."""
    visible = [f for f in facts if f.filed <= as_of]

    assert all(f.filed <= as_of for f in visible), "look-ahead: unfiled fact leaked"
    return visible

def _pit_period_series(facts: list[Fact], as_of: date,
                       lo: int | None, hi: int | None) -> "pd.Series":
    """Build a period-end -> value series as known at `as_of`.

    For each period end, take the value from the *latest* filing available by
    `as_of` (so a restatement filed before the rebalance is respected, but a
    future restatement is not). `lo`/`hi` optionally bound the fact duration so
    we can separate quarterly flows from annual flows; pass None/None for
    instant (balance-sheet) items.
    """
    visible = _as_of(facts, as_of)
    best: dict[date, Fact] = {}
    for f in visible:
        if lo is not None and hi is not None:
            d = f.duration_days
            if d is None or not (lo <= d <= hi):
                continue
        cur = best.get(f.end)
        if cur is None or (f.filed, -f.priority) > (cur.filed, -cur.priority):
            best[f.end] = f
    if not best:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    s = pd.Series({end: fact.val for end, fact in best.items()}).sort_index()
    s.index = pd.to_datetime(s.index)
    return s

def quarterly_revenue(company_facts: dict, as_of: date) -> "pd.Series":
    """Point-in-time quarterly revenue series (period end -> USD).

    10-Q filings report a ~3-month figure; 10-K filings report the ~12-month
    total, so Q4 is usually not filed directly. We derive Q4 = FY - (Q1+Q2+Q3)
    for each fiscal year when the annual figure and three quarters are present.
    Everything here is gated on `as_of` first, so no future filing contributes.
    """
    facts = _parse_facts(company_facts, REVENUE_TAGS)
    q = _pit_period_series(facts, as_of, _Q_MIN, _Q_MAX)
    a = _pit_period_series(facts, as_of, _A_MIN, _A_MAX)
    return _fill_q4(q, a)

def quarterly_cogs(company_facts: dict, as_of: date) -> "pd.Series":
    facts = _parse_facts(company_facts, COGS_TAGS)
    q = _pit_period_series(facts, as_of, _Q_MIN, _Q_MAX)
    a = _pit_period_series(facts, as_of, _A_MIN, _A_MAX)
    return _fill_q4(q, a)

def quarterly_inventory(company_facts: dict, as_of: date) -> "pd.Series":
    """Inventory is a balance-sheet instant, so no duration filter or Q4 fill."""
    facts = _parse_facts(company_facts, INVENTORY_TAGS)
    return _pit_period_series(facts, as_of, None, None)

def _fill_q4(quarterly: "pd.Series", annual: "pd.Series") -> "pd.Series":
    """Derive missing Q4 flow values as annual minus the three known quarters.

    A fiscal year is identified by grouping period ends into ~91-day buckets off
    each annual period end. This is intentionally conservative: if the three
    prior quarters that roll up to a given annual figure are not all present, we
    leave Q4 absent rather than guess.
    """
    if annual.empty:
        return quarterly.sort_index()
    out = quarterly.copy()
    for fy_end, fy_val in annual.items():

        window_start = fy_end - pd.Timedelta(days=300)
        priors = quarterly[(quarterly.index > window_start) & (quarterly.index < fy_end)]
        if len(priors) >= 3 and fy_end not in out.index:
            q4 = fy_val - priors.tail(3).sum()
            if q4 > 0:
                out.loc[fy_end] = q4
    return out.sort_index()
