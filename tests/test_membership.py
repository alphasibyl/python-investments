"""
Offline test of the membership reconstruction (no network).

Scenario:
  * Today's members: AAA, BBB, CCC.
  * 2022-06-01: DDD added, CCC removed.
  * 2020-03-01: AAA added, EEE removed.
Expected spells walking backward:
  * CCC was a member until 2022-06-01 (removed), started at the floor.
  * DDD is current, started 2022-06-01.
  * AAA is current, started 2020-03-01.
  * EEE was a member until 2020-03-01, started at the floor.
  * BBB is current with no events -> floor start, still open.
"""
from __future__ import annotations

import pandas as pd

from sds.build_membership import FLOOR_DATE, build

def _tables():
    current = pd.DataFrame({"Symbol": ["AAA", "BBB", "DDD"]})
    changes = pd.DataFrame({
        "Date": ["June 1, 2022", "March 1, 2020"],
        "Added Ticker": ["DDD", "AAA"],
        "Removed Ticker": ["CCC", "EEE"],
    })
    return current, changes

def test_reconstruction_spells():
    spells = build(*_tables())
    by = {(r.ticker): r for r in spells.itertuples()}

    assert pd.Timestamp(by["DDD"].start_date) == pd.Timestamp("2022-06-01")
    assert pd.isna(by["DDD"].end_date)

    assert pd.Timestamp(by["AAA"].start_date) == pd.Timestamp("2020-03-01")
    assert pd.isna(by["AAA"].end_date)

    assert pd.Timestamp(by["CCC"].end_date) == pd.Timestamp("2022-06-01")
    assert pd.Timestamp(by["CCC"].start_date) == FLOOR_DATE

    assert pd.Timestamp(by["EEE"].end_date) == pd.Timestamp("2020-03-01")

    assert pd.Timestamp(by["BBB"].start_date) == FLOOR_DATE
    assert pd.isna(by["BBB"].end_date)
