"""Enable `python -m news_trading` to run the bundled backtest."""

from __future__ import annotations

from .runners import run_backtest

if __name__ == "__main__":
    run_backtest()
