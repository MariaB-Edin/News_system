"""
signals.py — Turn scored news into trade intentions.

This is where most naive systems quietly lose money, so it gets the most care.
Three jobs, each a distinct lesson:

  1. De-duplication: the same story gets rebroadcast, corrected, and picked up
     by wires. Re-firing on each copy double-counts the signal. We suppress
     repeats within a time window.

  2. Thresholding: weak sentiment is noise. Only act when |value| and
     confidence both clear a bar. Sizing scales with strength above the bar.

  3. Conflict resolution: two opposing stories on one ticker inside a short
     window should not produce two opposite trades. We net them and require a
     clear winner.

The deeper lesson — printed in the README — is that even a perfect pipeline
here faces alpha decay: by the time a retail path reacts, fast players may have
already moved the price. Signal logic cannot fix a latency disadvantage; it can
only avoid making obvious mistakes on top of it.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .feeds import NewsItem
from .scoring import SentimentScore


@dataclass(frozen=True)
class Signal:
    ticker: str
    direction: str        # "BUY" | "SELL"
    strength: float       # 0.0 .. 1.0, drives position size downstream
    reason: str           # human-readable, for logging/teaching transparency


class SignalGenerator:
    def __init__(
        self,
        value_threshold: float = 0.35,
        confidence_threshold: float = 0.55,
        dedup_window_seconds: float = 300.0,
        conflict_window_seconds: float = 120.0,
    ):
        self.value_threshold = value_threshold
        self.confidence_threshold = confidence_threshold
        self.dedup_window = timedelta(seconds=dedup_window_seconds)
        self.conflict_window = timedelta(seconds=conflict_window_seconds)

        # headline-key -> last time we saw it
        self._recent_headlines: dict[str, datetime] = {}
        # ticker -> deque of (timestamp, signed_value) recently acted on
        self._recent_by_ticker: dict[str, deque] = defaultdict(deque)

    def _is_duplicate(self, item: NewsItem, now: datetime) -> bool:
        key = item.headline.strip().lower()
        last = self._recent_headlines.get(key)
        self._recent_headlines[key] = now
        return last is not None and (now - last) < self.dedup_window

    def _net_with_recent(self, ticker: str, value: float, now: datetime) -> float:
        """
        Combine this score with recent scores on the same ticker, dropping
        anything outside the conflict window. Returns a netted signed value.
        """
        dq = self._recent_by_ticker[ticker]
        # purge stale entries
        while dq and (now - dq[0][0]) > self.conflict_window:
            dq.popleft()
        dq.append((now, value))
        # simple average of recent signed values within the window
        return sum(v for _, v in dq) / len(dq)

    def generate(self, item: NewsItem, score: SentimentScore) -> list[Signal]:
        now = item.timestamp or datetime.now(timezone.utc)

        if self._is_duplicate(item, now):
            return []  # already counted this story

        if score.confidence < self.confidence_threshold:
            return []  # not confident enough to act

        signals: list[Signal] = []
        for ticker in item.tickers:
            netted = self._net_with_recent(ticker, score.value, now)

            if abs(netted) < self.value_threshold:
                # either inherently weak, or two stories cancelled out
                continue

            direction = "BUY" if netted > 0 else "SELL"
            # strength = how far past the threshold we are, normalized to 0..1
            strength = min(
                1.0,
                (abs(netted) - self.value_threshold) / (1.0 - self.value_threshold),
            )
            signals.append(
                Signal(
                    ticker=ticker,
                    direction=direction,
                    strength=round(strength, 3),
                    reason=(
                        f"netted_sentiment={netted:+.2f} "
                        f"conf={score.confidence:.2f} from '{item.headline[:60]}'"
                    ),
                )
            )
        return signals
