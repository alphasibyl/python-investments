"""
Render the backtest result figure used in the README.

Reads the per-rebalance CSV written by `run.py backtest` and produces a two-panel
figure: cumulative net-of-cost return of the long-short book, and the per-rebalance
information coefficient with its mean. The point of the figure is to show the honest
result plainly -- a flat-to-negative curve and a mean IC on top of zero -- not to
flatter it.

    python scripts/plot_results.py [periods_csv] [out_png]
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent

def main() -> None:
    csv = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "backtest_periods.csv"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "docs" / "results.png"
    out.parent.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(csv, parse_dates=["date"]).set_index("date")
    cum = (1 + df["net"]).cumprod() - 1
    mean_ic = df["ic"].mean()

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9, 7), sharex=True)

    ax1.plot(cum.index, cum.values * 100, color="#1f4e79", lw=1.8)
    ax1.axhline(0, color="#999", lw=0.8, ls="--")
    ax1.set_ylabel("Cumulative net return (%)")
    ax1.set_title("Long-short demand>supply book, net of 10 bps/turnover — "
                  f"ends {cum.iloc[-1] * 100:+.1f}%")

    colors = ["#2e7d32" if v >= 0 else "#c62828" for v in df["ic"]]
    ax2.bar(df.index, df["ic"], width=60, color=colors, alpha=0.8)
    ax2.axhline(mean_ic, color="#1f4e79", lw=1.5,
                label=f"mean IC = {mean_ic:+.3f}")
    ax2.axhline(0, color="#999", lw=0.8, ls="--")
    ax2.set_ylabel("Information coefficient")
    ax2.set_xlabel("Rebalance date")
    ax2.legend(loc="upper right")

    fig.tight_layout()
    fig.savefig(out, dpi=130)
    print(f"wrote {out}")

if __name__ == "__main__":
    main()
