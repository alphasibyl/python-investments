"""
Point-in-time S&P 500 membership + ticker -> CIK mapping.

Survivorship bias is the quiet killer of long-only equity backtests: if you take
*today's* index and run it backward, you are only ever testing companies that
survived and stayed in the index. Failures and deletions vanish. So membership
must be reconstructed as of each rebalance date.

The honest free approach is a reconstructed membership file built from the
historical list of S&P 500 additions and removals. CRSP/Compustat solve this
cleanly but cost money. This module loads a reconstructed file if present and
FAILS LOUDLY (or warns, if you opt in) when it has to fall back to the static
current list -- because that fallback silently reintroduces the bias.

Expected reconstructed file: data/sp500_membership.csv with columns
    ticker,start_date,end_date
where end_date is blank for still-current members. One row per membership spell
(a ticker that left and rejoined has two rows). See README for how to build it.
"""
from __future__ import annotations

import io
import warnings
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from .edgar import USER_AGENT

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
MEMBERSHIP_CSV = DATA_DIR / "sp500_membership.csv"
CIK_CACHE = DATA_DIR / "ticker_cik.csv"
WIKI_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"


def read_wiki_tables(url: str = WIKI_URL) -> list[pd.DataFrame]:
    """Fetch a Wikipedia page with a real User-Agent (its default urllib UA is
    403-blocked) and parse every HTML table on it."""
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
    resp.raise_for_status()
    return pd.read_html(io.StringIO(resp.text))

class SurvivorshipBiasError(RuntimeError):
    """Raised when point-in-time membership is required but unavailable."""

def load_membership(strict: bool = True) -> pd.DataFrame:
    """Load reconstructed membership spells. If missing, either raise (strict)
    or warn and return the current static list flagged as biased."""
    if MEMBERSHIP_CSV.exists():
        df = pd.read_csv(MEMBERSHIP_CSV, dtype={"ticker": str})
        df["start_date"] = pd.to_datetime(df["start_date"])
        df["end_date"] = pd.to_datetime(df["end_date"])
        return df

    msg = (
        f"No reconstructed membership file at {MEMBERSHIP_CSV}. Any backtest that "
        f"uses the current index run backward is survivorship-biased. See the "
        f"README section 'Point-in-time universe' for how to build the file."
    )
    if strict:
        raise SurvivorshipBiasError(msg)
    warnings.warn(msg, stacklevel=2)
    current = current_sp500()
    return pd.DataFrame({
        "ticker": current,
        "start_date": pd.Timestamp("1990-01-01"),
        "end_date": pd.NaT,
    })

def members_asof(as_of: date, strict: bool = True) -> list[str]:
    """Tickers that were index members on `as_of`."""
    df = load_membership(strict=strict)
    ts = pd.Timestamp(as_of)
    live = df[(df["start_date"] <= ts) & (df["end_date"].isna() | (df["end_date"] > ts))]
    return sorted(live["ticker"].unique().tolist())

def current_sp500() -> list[str]:
    """Current constituents from Wikipedia. Current only -- never for backtests."""
    tables = read_wiki_tables()
    tickers = tables[0]["Symbol"].astype(str).str.replace(".", "-", regex=False)
    return sorted(tickers.tolist())

def ticker_cik_map(use_cache: bool = True) -> dict[str, int]:
    """Map ticker -> CIK using the SEC's official file. Cached to CSV."""
    if use_cache and CIK_CACHE.exists():
        df = pd.read_csv(CIK_CACHE, dtype={"ticker": str, "cik": int})
        return dict(zip(df["ticker"], df["cik"]))

    resp = requests.get(
        "https://www.sec.gov/files/company_tickers.json",
        headers={"User-Agent": USER_AGENT}, timeout=30,
    )
    resp.raise_for_status()
    rows = resp.json()
    recs = [
        {"ticker": v["ticker"].replace(".", "-"), "cik": int(v["cik_str"])}
        for v in rows.values()
    ]
    df = pd.DataFrame(recs)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(CIK_CACHE, index=False)
    return dict(zip(df["ticker"], df["cik"]))
