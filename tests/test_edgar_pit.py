"""
Offline unit tests for the point-in-time fact logic -- the part that makes or
breaks the backtest's honesty. No network: we hand-build companyfacts payloads.

Run:  python -m pytest tests/ -q      (from the package root)
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from sds import edgar

def _fact(start, end, val, filed, form="10-Q"):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": form}

def _facts(rev_rows):
    return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": rev_rows}}}}}

def test_lookahead_gate_excludes_unfiled():

    cf = _facts([
        _fact("2021-01-01", "2021-03-31", 100.0, "2021-05-01"),
        _fact("2020-10-01", "2020-12-31", 90.0, "2021-02-01"),
    ])
    s = edgar.quarterly_revenue(cf, date(2021, 4, 15))
    assert pd.Timestamp("2021-03-31") not in s.index
    assert pd.Timestamp("2020-12-31") in s.index

def test_restatement_uses_latest_filing_by_asof():

    cf = _facts([
        _fact("2020-10-01", "2020-12-31", 90.0, "2021-02-01"),
        _fact("2020-10-01", "2020-12-31", 95.0, "2021-08-01", "10-K/A"),
    ])
    before = edgar.quarterly_revenue(cf, date(2021, 3, 1))
    after = edgar.quarterly_revenue(cf, date(2021, 9, 1))
    assert before.loc["2020-12-31"] == 90.0
    assert after.loc["2020-12-31"] == 95.0

def test_q4_derived_from_annual_minus_three_quarters():

    cf = _facts([
        _fact("2021-01-01", "2021-03-31", 80.0, "2021-05-01"),
        _fact("2021-04-01", "2021-06-30", 90.0, "2021-08-01"),
        _fact("2021-07-01", "2021-09-30", 100.0, "2021-11-01"),
        _fact("2021-01-01", "2021-12-31", 400.0, "2022-02-15", "10-K"),
    ])
    s = edgar.quarterly_revenue(cf, date(2022, 3, 1))
    assert s.loc["2021-12-31"] == 130.0

def test_annual_only_not_treated_as_quarter():

    cf = _facts([_fact("2021-01-01", "2021-12-31", 400.0, "2022-02-15", "10-K")])
    s = edgar.quarterly_revenue(cf, date(2022, 3, 1))
    assert s.empty
