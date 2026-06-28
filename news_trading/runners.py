"""
runners.py — Notebook-friendly entry points.

Unlike a CLI script, these return the engine and a results dict so you can poke
at them in a Jupyter cell:

    import news_trading as nt
    result = nt.run_backtest()          # uses the bundled sample tape
    result["pnl"]                       # dict summary, net of costs
    result["engine"].portfolio.positions

Both functions configure logging so output shows up in a notebook, but you can
pass quiet=True to suppress it and just read the returned objects.
"""

from __future__ import annotations

import logging

from .feeds import MockNewsFeed, ReplayNewsFeed
from .scoring import LexiconScorer
from .signals import SignalGenerator
from .risk import RiskManager, RiskLimits
from .execution import PaperBroker, BacktestBroker
from .portfolio import Portfolio
from .prices import Clock, SyntheticPriceModel
from .engine import TradingEngine, SizingPolicy
from .data import sample_tape_path


def setup_logging(level: int = logging.INFO) -> None:
    """Configure logging so it renders in Jupyter (force replaces handlers)."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        force=True,
    )


def _default_signal_gen() -> SignalGenerator:
    return SignalGenerator(
        value_threshold=0.35,
        confidence_threshold=0.5,
        dedup_window_seconds=300,
        conflict_window_seconds=120,
    )


def _default_risk() -> RiskManager:
    return RiskManager(
        RiskLimits(
            max_capital=10_000, max_position_value=1_000, max_positions=10,
            daily_loss_limit=500, max_order_value=1_000,
        )
    )


def run_stream_demo(quiet: bool = False, delay_seconds: float = 0.0):
    """
    Run the live-style mock stream in dry-run mode (no PnL). Returns the engine.
    """
    if not quiet:
        setup_logging()
    engine = TradingEngine(
        feed=MockNewsFeed(delay_seconds=delay_seconds),
        scorer=LexiconScorer(),
        signal_gen=_default_signal_gen(),
        risk=_default_risk(),
        broker=PaperBroker(seed=42),
        sizing=SizingPolicy(base_notional=200, max_notional=1_000),
        dry_run=True,
    )
    engine.run()
    return {"engine": engine}


def run_backtest(tape_path: str | None = None, quiet: bool = False,
                 slippage_bps: float = 5.0, seed: int = 7):
    """
    Backtest over a recorded JSONL tape. Defaults to the bundled sample tape.
    Returns {"engine", "portfolio", "pnl"} where "pnl" is the summary dict.

    NOTE: the default SyntheticPriceModel is news-INDEPENDENT, so the PnL here
    teaches mechanics and cost-drag only — it cannot demonstrate edge. Swap in
    CsvPriceModel with real prices for an honest backtest.
    """
    if not quiet:
        setup_logging()
    if tape_path is None:
        tape_path = sample_tape_path()

    clock = Clock()
    feed = ReplayNewsFeed(tape_path, speed=0.0)
    clock.now = feed.start_time  # start the clock at the tape's first story

    price_model = SyntheticPriceModel(clock, seed=seed)
    broker = BacktestBroker(price_model, slippage_bps=slippage_bps)
    portfolio = Portfolio(mark_fn=price_model.price, commission_per_trade=0.0)

    engine = TradingEngine(
        feed=feed,
        scorer=LexiconScorer(),
        signal_gen=_default_signal_gen(),
        risk=_default_risk(),
        broker=broker,
        sizing=SizingPolicy(base_notional=200, max_notional=1_000),
        dry_run=False,
        clock=clock,
        portfolio=portfolio,
    )
    engine.run()
    return {"engine": engine, "portfolio": portfolio, "pnl": portfolio.summary()}


def _backtest_cli() -> int:
    """Console-script entry point. Runs the bundled backtest, returns exit 0."""
    run_backtest()
    return 0
