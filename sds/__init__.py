"""Point-in-time demand>supply cross-sectional equity screen.

Submodules are imported explicitly (``from sds import edgar``) rather than eagerly
here, so the pure point-in-time logic in ``edgar`` can be used and tested without
pulling in the network/data dependencies (yfinance) that only ``prices`` needs.
"""

__all__ = ["backtest", "edgar", "prices", "signals", "universe"]
