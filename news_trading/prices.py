"""
prices.py — Price sources and the simulation clock.

This module is where "look-ahead bias" stops being a warning and becomes a
structural impossibility. The idea:

  - A single `Clock` holds the current simulation time.
  - The engine advances the clock to each news item's timestamp, in order,
    and never further.
  - Every price lookup is "the price as of the clock". A price model PHYSICALLY
    CANNOT return a future price, because the only time it knows about is the
    clock, and the clock never points at the future.

If a student tries to peek ahead (mark a position at tomorrow's close to make a
backtest look good), there is no API that lets them. That is the lesson.
"""

from __future__ import annotations

import bisect
import csv
import hashlib
import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class Clock:
    """The single source of 'now' for a backtest. The engine owns advancing it."""
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def advance_to(self, ts: datetime) -> None:
        # Time only moves forward. Refusing to go backwards prevents replaying
        # an out-of-order tape as if it were in order.
        if ts < self.now:
            raise ValueError(
                f"Clock cannot move backwards: now={self.now.isoformat()} "
                f"requested={ts.isoformat()}. Is your tape sorted by timestamp?"
            )
        self.now = ts


class PriceModel(ABC):
    """Returns the price of a ticker AS OF the clock — never the future."""

    def __init__(self, clock: Clock):
        self.clock = clock

    @abstractmethod
    def price(self, ticker: str) -> float:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Synthetic prices: deterministic, zero-setup, reproducible.
# ---------------------------------------------------------------------------


class SyntheticPriceModel(PriceModel):
    """
    A seeded, deterministic price as a function of (ticker, clock-time). No
    external data needed, fully reproducible across machines.

    IMPORTANT TEACHING NOTE: these prices are a random walk INDEPENDENT of the
    news. There is no real relationship between a story's sentiment and the
    subsequent price move here. That is deliberate. A backtest on synthetic,
    news-independent prices CANNOT demonstrate that a signal has edge — all it
    can show is that costs (slippage) are a certain drag while price moves are
    zero-mean. To do an honest backtest, swap in `CsvPriceModel` with REAL
    historical prices.
    """

    def __init__(self, clock: Clock, seed: int = 7, bucket_seconds: int = 60):
        super().__init__(clock)
        self._seed = seed
        self._bucket = bucket_seconds

    def _base_price(self, ticker: str) -> float:
        h = hashlib.sha1(f"{self._seed}:{ticker}".encode()).hexdigest()
        return 50.0 + (int(h[:8], 16) % 25000) / 100.0  # 50.00 .. 300.00

    def price(self, ticker: str) -> float:
        bucket = int(self.clock.now.timestamp() // self._bucket)
        base = self._base_price(ticker)
        # Deterministic pseudo-random walk: sum of per-bucket signed steps.
        # O(1) closed form using hashed noise so we never store a path.
        h = hashlib.sha1(f"{self._seed}:{ticker}:{bucket}".encode()).hexdigest()
        # noise in roughly [-1, 1]
        noise = (int(h[:8], 16) / 0xFFFFFFFF) * 2 - 1
        # a slow sinusoidal drift plus noise; bounded, reproducible
        drift = math.sin(bucket / 90.0) * 0.03
        return round(base * (1 + drift + 0.01 * noise), 2)


# ---------------------------------------------------------------------------
# Real prices from a CSV tape — the look-ahead guard made concrete.
# ---------------------------------------------------------------------------


class CsvPriceModel(PriceModel):
    """
    Loads a CSV of real historical prices and returns the most recent price
    AT OR BEFORE the clock. Rows after the clock are invisible — that is the
    look-ahead guard. CSV columns: timestamp,ticker,price (timestamp ISO-8601).

    Example honest backtest: load minute bars for your universe, replay the
    news tape, and you can only ever mark/fill at a price that existed by the
    time of the news. Asking for a price before any data exists raises.
    """

    def __init__(self, clock: Clock, csv_path: str):
        super().__init__(clock)
        # ticker -> (sorted list of epoch seconds, parallel list of prices)
        self._times: dict[str, list[float]] = {}
        self._prices: dict[str, list[float]] = {}
        self._load(csv_path)

    def _load(self, path: str) -> None:
        rows: dict[str, list[tuple[float, float]]] = {}
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                ts = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                rows.setdefault(row["ticker"], []).append(
                    (ts.timestamp(), float(row["price"]))
                )
        for ticker, pairs in rows.items():
            pairs.sort()
            self._times[ticker] = [t for t, _ in pairs]
            self._prices[ticker] = [p for _, p in pairs]

    def price(self, ticker: str) -> float:
        times = self._times.get(ticker)
        if not times:
            raise KeyError(f"No price data for {ticker}")
        now = self.clock.now.timestamp()
        # rightmost index with time <= now  → the look-ahead guard
        idx = bisect.bisect_right(times, now) - 1
        if idx < 0:
            raise LookupError(
                f"No price for {ticker} at or before {self.clock.now.isoformat()} "
                f"— the clock is earlier than any available bar."
            )
        return self._prices[ticker][idx]
