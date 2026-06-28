"""
engine.py — Wires the five stages into one loop.

    feed -> scorer -> signal generator -> risk gate -> broker

The engine owns sizing policy (how a signal's strength becomes a dollar amount)
and logs every decision, including REJECTED ones. For teaching, the rejections
are as valuable as the trades — they show the risk layer doing its job.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .feeds import NewsFeed
from .scoring import Scorer
from .signals import SignalGenerator, Signal
from .risk import RiskManager
from .execution import Broker, Order
from .portfolio import Portfolio
from .prices import Clock

logger = logging.getLogger("news_trading")


@dataclass
class SizingPolicy:
    """Translate signal strength (0..1) into a dollar notional."""
    base_notional: float = 200.0
    max_notional: float = 1_000.0

    def notional_for(self, signal: Signal) -> float:
        amt = self.base_notional + signal.strength * (
            self.max_notional - self.base_notional
        )
        return round(min(amt, self.max_notional), 2)


class TradingEngine:
    def __init__(
        self,
        feed: NewsFeed,
        scorer: Scorer,
        signal_gen: SignalGenerator,
        risk: RiskManager,
        broker: Broker,
        sizing: SizingPolicy | None = None,
        dry_run: bool = True,
        clock: Clock | None = None,
        portfolio: Portfolio | None = None,
    ):
        self.feed = feed
        self.scorer = scorer
        self.signal_gen = signal_gen
        self.risk = risk
        self.broker = broker
        self.sizing = sizing or SizingPolicy()
        self.dry_run = dry_run  # if True, never actually submit, just log
        self.clock = clock          # set for backtests; advances per news item
        self.portfolio = portfolio  # set to track PnL net of costs

    def run(self, max_items: int | None = None) -> None:
        processed = 0
        for item in self.feed.stream():
            self._handle(item)
            processed += 1
            if max_items is not None and processed >= max_items:
                logger.info("Reached max_items=%s, stopping.", max_items)
                break
        if self.portfolio is not None:
            logger.info("Run complete.\n%s", self.portfolio.report())

    def _handle(self, item) -> None:
        # Advance the simulation clock to this story's time FIRST. From here on,
        # every price lookup is "as of now" and cannot see the future.
        if self.clock is not None:
            self.clock.advance_to(item.timestamp)

        score = self.scorer.score(item)
        logger.info(
            "NEWS  %-5s | %-9s (%.2f, conf %.2f) | %s",
            ",".join(item.tickers), score.label, score.value,
            score.confidence, item.headline[:70],
        )

        for signal in self.signal_gen.generate(item, score):
            notional = self.sizing.notional_for(signal)
            approved, reason = self.risk.approve(signal.ticker, notional)

            if not approved:
                logger.warning(
                    "REJECT %-5s %-4s $%-7.0f | %s",
                    signal.ticker, signal.direction, notional, reason,
                )
                continue

            order = Order(
                ticker=signal.ticker, side=signal.direction, notional=notional
            )

            if self.dry_run:
                logger.info(
                    "DRYRUN %-5s %-4s $%-7.0f | %s",
                    signal.ticker, signal.direction, notional, signal.reason,
                )
                # still record against limits so caps behave realistically
                self.risk.record_fill(signal.ticker, notional)
                continue

            fill = self.broker.submit(order)
            self.risk.record_fill(signal.ticker, notional)

            if self.portfolio is not None:
                ref = getattr(self.broker, "last_reference_price", None)
                realized = self.portfolio.apply_fill(fill, reference_price=ref)
                # Feed realized PnL to the risk manager so the daily-loss
                # kill switch can trip during a backtest too.
                if realized:
                    self.risk.record_realized_pnl(realized)

            logger.info(
                "FILL   %-5s %-4s $%-7.0f @ %.2f via %s",
                fill.ticker, fill.side, fill.notional, fill.price, fill.broker,
            )
