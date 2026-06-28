"""
feeds.py — News ingestion layer.

Teaching point: the rest of the system should NOT know or care where news
comes from. It depends only on the `NewsFeed` interface and the `NewsItem`
shape. That lets students build and grade their logic against a deterministic
replay feed, then switch to live Bloomberg by changing one line of config.
"""

from __future__ import annotations

import hashlib
import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterator


@dataclass(frozen=True)
class NewsItem:
    """One news story, normalized to a provider-independent shape."""

    id: str                  # stable unique id from the provider
    timestamp: datetime      # when the story was published (UTC)
    headline: str
    body: str
    tickers: list[str]       # securities the story is tagged to
    source: str              # e.g. "BLOOMBERG", "MOCK"

    @staticmethod
    def make_id(headline: str, ts: datetime) -> str:
        """Deterministic id helper for feeds that don't supply one."""
        raw = f"{ts.isoformat()}::{headline}".encode("utf-8")
        return hashlib.sha1(raw).hexdigest()[:16]


class NewsFeed(ABC):
    """A source of NewsItem objects."""

    @abstractmethod
    def stream(self) -> Iterator[NewsItem]:
        """Yield NewsItem objects as they arrive (blocking generator)."""
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Classroom feed: deterministic, runs with zero external dependencies.
# ---------------------------------------------------------------------------

# A small canned dataset. In a real course you'd load a CSV/JSONL of historical
# headlines (which you ARE allowed to store under most data licenses for
# research) so every student replays the exact same tape and results compare.
_SAMPLE_STORIES = [
    ("AAPL", "Apple beats quarterly earnings, raises guidance on services growth",
     "Apple reported revenue above consensus and lifted its forward guidance..."),
    ("AAPL", "Apple beats quarterly earnings, raises guidance on services growth",
     "DUPLICATE rebroadcast of the same story to test de-duplication..."),
    ("TSLA", "Tesla recalls vehicles over software defect, shares slide",
     "Tesla announced a recall affecting a software system..."),
    ("MSFT", "Microsoft cloud revenue disappoints, misses analyst estimates",
     "Azure growth decelerated more than expected..."),
    ("TSLA", "Tesla unveils record delivery numbers, analysts upgrade rating",
     "Conflicting positive story on TSLA shortly after the negative one..."),
    ("NVDA", "Nvidia announces new chip; reception is mixed and uncertain",
     "Commentary was divided on whether the launch changes the roadmap..."),
]


class MockNewsFeed(NewsFeed):
    """
    Replays a fixed list of stories at a configurable cadence. Deterministic,
    offline, and safe for a whole classroom to run simultaneously.
    """

    def __init__(self, stories=None, delay_seconds: float = 1.0):
        self._stories = stories or _SAMPLE_STORIES
        self._delay = delay_seconds

    def stream(self) -> Iterator[NewsItem]:
        for ticker, headline, body in self._stories:
            ts = datetime.now(timezone.utc)
            yield NewsItem(
                id=NewsItem.make_id(headline, ts),
                timestamp=ts,
                headline=headline,
                body=body,
                tickers=[ticker],
                source="MOCK",
            )
            time.sleep(self._delay)


# ---------------------------------------------------------------------------
# Replay feed: drive a backtest from a timestamped JSONL tape.
# ---------------------------------------------------------------------------


class ReplayNewsFeed(NewsFeed):
    """
    Replays a recorded news tape (JSONL, one story per line) IN TIMESTAMP
    ORDER. Each line is an object with keys:

        {"timestamp": "2024-05-01T13:30:00Z", "headline": "...",
         "body": "...", "tickers": ["AAPL"], "id": "optional", "source": "..."}

    Critically, the emitted NewsItem carries the story's ORIGINAL timestamp, not
    `now()`. Downstream code (the clock, the price model, the portfolio) keys
    off that timestamp, which is what makes look-ahead bias structurally
    impossible: you can only ever see prices as of the story's own time.

    `speed`: wall-clock pacing. 0 = as fast as possible (default, for grading);
    >0 sleeps for (gap_between_stories / speed) seconds so a class can watch it
    unfold. e.g. speed=60 replays an hour of tape in a minute.
    """

    def __init__(self, path: str, speed: float = 0.0):
        self._path = path
        self._speed = speed
        self._items = self._load_sorted(path)

    @staticmethod
    def _load_sorted(path: str) -> list[NewsItem]:
        items: list[NewsItem] = []
        with open(path) as f:
            for line_no, line in enumerate(f, 1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                obj = json.loads(line)
                ts = datetime.fromisoformat(obj["timestamp"].replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                headline = obj["headline"]
                items.append(
                    NewsItem(
                        id=obj.get("id") or NewsItem.make_id(headline, ts),
                        timestamp=ts,
                        headline=headline,
                        body=obj.get("body", ""),
                        tickers=list(obj.get("tickers", [])),
                        source=obj.get("source", "REPLAY"),
                    )
                )
        items.sort(key=lambda it: it.timestamp)  # enforce chronological order
        return items

    @property
    def start_time(self):
        """Timestamp of the first story — use to initialize the Clock."""
        return self._items[0].timestamp if self._items else None

    def stream(self) -> Iterator[NewsItem]:
        prev_ts = None
        for item in self._items:
            if self._speed > 0 and prev_ts is not None:
                gap = (item.timestamp - prev_ts).total_seconds()
                if gap > 0:
                    time.sleep(gap / self._speed)
            prev_ts = item.timestamp
            yield item


# ---------------------------------------------------------------------------
# Live feed: Bloomberg BLPAPI. Stubbed structure — wire in once entitlements
# are confirmed with your account rep.
# ---------------------------------------------------------------------------


class BloombergNewsFeed(NewsFeed):
    """
    Subscribes to Bloomberg news via BLPAPI and yields normalized NewsItems.

    NOTE: exact service and topic strings depend on YOUR entitlement. Confirm
    the news service name and required fields with your Bloomberg rep before
    relying on this. The shape below shows the standard subscription pattern;
    treat the strings as placeholders to verify, not gospel.

    Requires: `pip install blpapi` AND the terminal running on this machine.
    """

    def __init__(self, topics: list[str] | None = None):
        # e.g. subscribe to news for specific securities, or a broad news topic
        self._topics = topics or ["//blp/mktnews"]

    def stream(self) -> Iterator[NewsItem]:
        try:
            import blpapi  # imported lazily so the mock path needs no install
        except ImportError as e:  # pragma: no cover
            raise RuntimeError(
                "blpapi not installed. On the terminal machine, install the "
                "Bloomberg Python SDK. For classroom dev, use MockNewsFeed."
            ) from e

        session = blpapi.Session()
        if not session.start():
            raise RuntimeError("Failed to start Bloomberg session.")

        # The news service / subscription details are entitlement-specific.
        # Pattern: open the service, build a SubscriptionList, subscribe, then
        # pump events. Parse each MSG event into a NewsItem.
        subscriptions = blpapi.SubscriptionList()
        for topic in self._topics:
            subscriptions.add(topic)
        session.subscribe(subscriptions)

        try:
            while True:
                event = session.nextEvent(500)  # ms timeout
                if event.eventType() != blpapi.Event.SUBSCRIPTION_DATA:
                    continue
                for msg in event:
                    item = self._parse_message(msg)
                    if item is not None:
                        yield item
        finally:
            session.stop()

    def _parse_message(self, msg) -> NewsItem | None:
        """
        Map a Bloomberg news message into a NewsItem.

        Field names below are illustrative — inspect actual messages with
        `print(msg)` during setup and adjust. Bloomberg typically tags stories
        with the relevant securities, which saves you a hard entity-resolution
        step; rely on that tagging rather than parsing tickers out of text.
        """
        try:
            headline = msg.getElementAsString("HEADLINE")
            body = msg.getElementAsString("BODY") if msg.hasElement("BODY") else ""
            ts = datetime.now(timezone.utc)
            tickers = []
            if msg.hasElement("ASSOCIATED_TICKERS"):
                el = msg.getElement("ASSOCIATED_TICKERS")
                tickers = [el.getValueAsString(i) for i in range(el.numValues())]
            return NewsItem(
                id=NewsItem.make_id(headline, ts),
                timestamp=ts,
                headline=headline,
                body=body,
                tickers=tickers,
                source="BLOOMBERG",
            )
        except Exception:
            return None
