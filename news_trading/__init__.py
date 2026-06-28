"""
news_trading — a teaching skeleton for a news-sentiment trading pipeline.

Quick start in a notebook:

    import news_trading as nt

    nt.run_backtest()          # backtest the bundled tape, prints a PnL summary
    nt.run_stream_demo()       # live-style mock stream (dry-run, no PnL)

Or build the pipeline yourself from the exported components:

    from news_trading import (
        ReplayNewsFeed, LexiconScorer, SignalGenerator,
        RiskManager, BacktestBroker, Portfolio, Clock,
        SyntheticPriceModel, TradingEngine,
    )

See the README for the architecture and the teaching progression.
"""

from __future__ import annotations

__version__ = "0.1.0"

from .feeds import NewsItem, NewsFeed, MockNewsFeed, ReplayNewsFeed, BloombergNewsFeed
from .scoring import Scorer, SentimentScore, LexiconScorer, FinBertScorer
from .signals import Signal, SignalGenerator
from .risk import RiskManager, RiskLimits, RiskState
from .execution import (
    Order, Fill, Broker, PaperBroker, BacktestBroker, AlpacaBroker,
)
from .prices import Clock, PriceModel, SyntheticPriceModel, CsvPriceModel
from .portfolio import Portfolio, Position
from .engine import TradingEngine, SizingPolicy
from .runners import run_backtest, run_stream_demo, setup_logging
from .data import sample_tape_path

__all__ = [
    "__version__",
    # feeds
    "NewsItem", "NewsFeed", "MockNewsFeed", "ReplayNewsFeed", "BloombergNewsFeed",
    # scoring
    "Scorer", "SentimentScore", "LexiconScorer", "FinBertScorer",
    # signals
    "Signal", "SignalGenerator",
    # risk
    "RiskManager", "RiskLimits", "RiskState",
    # execution
    "Order", "Fill", "Broker", "PaperBroker", "BacktestBroker", "AlpacaBroker",
    # prices
    "Clock", "PriceModel", "SyntheticPriceModel", "CsvPriceModel",
    # portfolio
    "Portfolio", "Position",
    # engine
    "TradingEngine", "SizingPolicy",
    # runners / helpers
    "run_backtest", "run_stream_demo", "setup_logging", "sample_tape_path",
]
