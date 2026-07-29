"""
Reconstruct point-in-time S&P 500 membership from the public change log.

Writes data/sp500_membership.csv with columns ticker,start_date,end_date
(blank end_date = still a member). One row per membership spell, so a name that
left and later rejoined gets two rows.

Method: start from today's constituents and walk the historical add/remove log
backward. An "added on date d" event means the name's current spell began at d
(and it was not a member before d); a "removed on date d" event means the name
was a member before d, so a spell ending at d is opened. Names still open after
the whole log is consumed get a floor start date, flagged below.

This is the free reconstruction. It is imperfect: same-day swaps, ticker
renames, and pre-log history introduce small errors. That is a documented,
defensible limitation -- far better than running today's index backward.

Run:  python -m sds.build_membership
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .universe import DATA_DIR, MEMBERSHIP_CSV

WIKI_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"

FLOOR_DATE = pd.Timestamp("1990-01-01")

def _norm(ticker: str) -> str:
    return str(ticker).strip().upper().replace(".", "-")

def _flatten_columns(df: pd.DataFrame) -> pd.DataFrame:
    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = [" ".join(str(x) for x in tup).strip() for tup in df.columns]
    return df

def _find_col(df: pd.DataFrame, *needles: str) -> str | None:
    for col in df.columns:
        low = str(col).lower()
        if all(n.lower() in low for n in needles):
            return col
    return None

def fetch_tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (current_constituents, changes) from Wikipedia."""
    tables = pd.read_html(WIKI_URL)
    current = _flatten_columns(tables[0])
    changes = _flatten_columns(tables[1])
    return current, changes

def build(current: pd.DataFrame, changes: pd.DataFrame) -> pd.DataFrame:
    """Reconstruct membership spells from the current list and the change log."""
    sym_col = _find_col(current, "symbol") or _find_col(current, "ticker")
    live = {_norm(t) for t in current[sym_col].dropna()}

    date_col = _find_col(changes, "date")
    add_col = _find_col(changes, "added", "ticker") or _find_col(changes, "added")
    rem_col = _find_col(changes, "removed", "ticker") or _find_col(changes, "removed")

    log = changes[[date_col, add_col, rem_col]].copy()
    log.columns = ["date", "added", "removed"]
    log["date"] = pd.to_datetime(log["date"], errors="coerce")
    log = log.dropna(subset=["date"]).sort_values("date", ascending=False)

    spell_end = {t: pd.NaT for t in live}
    spells: list[dict] = []

    for _, row in log.iterrows():
        d = row["date"]
        added = _norm(row["added"]) if pd.notna(row["added"]) else ""
        removed = _norm(row["removed"]) if pd.notna(row["removed"]) else ""

        if added and added in spell_end:
            spells.append({"ticker": added, "start_date": d, "end_date": spell_end[added]})
            del spell_end[added]

        if removed:
            spell_end[removed] = d

    for ticker, end in spell_end.items():
        spells.append({"ticker": ticker, "start_date": FLOOR_DATE, "end_date": end})

    out = pd.DataFrame(spells).sort_values(["ticker", "start_date"]).reset_index(drop=True)
    return out

def main() -> None:
    current, changes = fetch_tables()
    spells = build(current, changes)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    spells.to_csv(MEMBERSHIP_CSV, index=False)
    n_current = spells["end_date"].isna().sum()
    print(f"Wrote {len(spells)} spells ({n_current} current members) -> {MEMBERSHIP_CSV}")
    print("Reconstruction is imperfect by design; see build_membership docstring.")

if __name__ == "__main__":
    main()
