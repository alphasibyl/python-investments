"""
Command-line entry point.

Two modes:

    python run.py scan   --date 2024-12-31
        Point-in-time cross-sectional ranking on a single date. Prints the top
        and bottom names. Good for eyeballing the signal and for a live screen.

    python run.py backtest --start 2016-01-01 --end 2024-12-31 --freq Q
        Walk quarterly rebalances, build the score panel point-in-time, and run
        the full evaluation harness (IC, decay, costs, benchmarks, shuffle).

Both modes gate every fundamental on the rebalance date via EDGAR filing dates.
The first run is slow: it fetches companyfacts JSON per name (cached afterward).
"""
from __future__ import annotations

import argparse
from datetime import date

import pandas as pd

from sds import edgar, prices as prices_mod, signals, universe
from sds.backtest import BacktestConfig, run_backtest

def _score_universe(as_of: date, strict_universe: bool) -> pd.DataFrame:
    tickers = universe.members_asof(as_of, strict=strict_universe)
    cik_map = universe.ticker_cik_map()
    rows = []
    for tk in tickers:
        cik = cik_map.get(tk)
        if cik is None:
            continue
        try:
            facts = edgar.fetch_company_facts(cik)
        except Exception as exc:
            print(f"  ! {tk}: {exc}")
            continue
        comp = signals.compute_components(facts, tk, as_of)
        if comp is not None:
            rows.append(comp)
    return signals.cross_sectional_score(rows)

def cmd_scan(args) -> None:
    as_of = date.fromisoformat(args.date)
    ranked = _score_universe(as_of, strict_universe=not args.allow_biased_universe)
    if ranked.empty:
        print("No names scored -- check membership file and CIK map.")
        return
    pd.set_option("display.max_rows", 40)
    print(f"\n=== demand>supply ranking as of {as_of} "
          f"({len(ranked)} names) ===")
    cols = ["score", "rank", "rev_accel", "margin_expansion", "inv_gap", "n_quarters"]
    print("\nTOP 15:\n", ranked[cols].head(15).round(2).to_string())
    print("\nBOTTOM 15:\n", ranked[cols].tail(15).round(2).to_string())

def cmd_backtest(args) -> None:
    rebalances = pd.date_range(args.start, args.end, freq=args.freq)
    panel = {}
    for ts in rebalances:
        ranked = _score_universe(ts.date(), strict_universe=not args.allow_biased_universe)
        if not ranked.empty:
            panel[ts] = ranked["score"]
        print(f"  scored {ts.date()}: {0 if ranked.empty else len(ranked)} names")

    if not panel:
        print("Empty panel -- nothing to backtest.")
        return

    all_tickers = sorted({t for s in panel.values() for t in s.index} | {"SPY"})
    px = prices_mod.load_prices(all_tickers, start=args.start,
                                end=(pd.Timestamp(args.end) + pd.Timedelta(days=400)).date().isoformat())

    cfg = BacktestConfig(cost_bps=args.cost_bps, long_only=args.long_only)
    res = run_backtest(panel, px, cfg)

    print("\n=== SIGNAL (real) ===")
    for k, v in res.summary.items():
        print(f"  {k:>18}: {v}")
    print("\n=== SHUFFLED CONTROL (should be ~0 / worse) ===")
    for k, v in res.shuffle_summary.items():
        print(f"  {k:>18}: {v}")
    print("\n=== IC DECAY BY HORIZON (days) ===\n", res.decay.round(4).to_string())
    if not res.benchmarks.empty:
        per_year = 252 / cfg.horizon_days
        print("\n=== BENCHMARKS (annualized) ===")
        print(f"  equal_weight: {res.benchmarks['equal_weight'].mean() * per_year:+.3f}")
        print(f"  spy         : {res.benchmarks['spy'].mean() * per_year:+.3f}")

    out = "backtest_periods.csv"
    res.periods.to_csv(out)
    print(f"\nSaved per-rebalance detail -> {out}")

def main() -> None:
    p = argparse.ArgumentParser(description="Point-in-time demand>supply equity screen")
    p.add_argument("--allow-biased-universe", action="store_true",
                   help="fall back to today's index (SURVIVORSHIP BIASED) if no "
                        "reconstructed membership file exists")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan")
    s.add_argument("--date", required=True)
    s.set_defaults(func=cmd_scan)

    b = sub.add_parser("backtest")
    b.add_argument("--start", required=True)
    b.add_argument("--end", required=True)
    b.add_argument("--freq", default="QE", help="pandas offset alias, e.g. QE or ME")
    b.add_argument("--cost-bps", type=float, default=10.0)
    b.add_argument("--long-only", action="store_true")
    b.set_defaults(func=cmd_backtest)

    args = p.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()
