"""
execution.py — Order routing.

Same pattern as the feed: an abstract Broker, a fully simulated PaperBroker for
the classroom (no account, no network), and an AlpacaBroker adapter for
paper/live trading once students are ready.

Teaching point: keep order sizing OUT of the broker. The broker just executes a
fully-specified order. Sizing is a policy decision that belongs upstream where
it can be reviewed and risk-checked.
"""

from __future__ import annotations

import random
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class Order:
    ticker: str
    side: str         # "BUY" | "SELL"
    notional: float   # dollar amount to trade


@dataclass(frozen=True)
class Fill:
    ticker: str
    side: str
    notional: float
    price: float
    timestamp: datetime
    broker: str


class Broker(ABC):
    @abstractmethod
    def submit(self, order: Order) -> Fill:
        raise NotImplementedError

    @abstractmethod
    def last_price(self, ticker: str) -> float:
        raise NotImplementedError


class PaperBroker(Broker):
    """
    Pure simulation. Invents prices and fills instantly. Use this for the whole
    first phase of the course so nobody needs credentials and results are
    reproducible (seed the RNG). It even models a little slippage so students
    see costs eat into naive strategies.
    """

    def __init__(self, slippage_bps: float = 5.0, seed: int | None = 42):
        self._prices: dict[str, float] = {}
        self._slippage = slippage_bps / 10_000.0
        self._rng = random.Random(seed)

    def last_price(self, ticker: str) -> float:
        # Random-walk a starting price so the sim feels alive.
        if ticker not in self._prices:
            self._prices[ticker] = self._rng.uniform(50, 300)
        else:
            drift = self._rng.uniform(-0.01, 0.01)
            self._prices[ticker] *= (1 + drift)
        return round(self._prices[ticker], 2)

    def submit(self, order: Order) -> Fill:
        mid = self.last_price(order.ticker)
        # Slippage always works against you — that's the point.
        if order.side == "BUY":
            fill_price = mid * (1 + self._slippage)
        else:
            fill_price = mid * (1 - self._slippage)
        return Fill(
            ticker=order.ticker,
            side=order.side,
            notional=order.notional,
            price=round(fill_price, 4),
            timestamp=datetime.now(timezone.utc),
            broker="PAPER_SIM",
        )


class BacktestBroker(Broker):
    """
    Fills against a clock-bound PriceModel. Because the model only knows prices
    as of the simulation clock, fills can never use future information. Slippage
    is applied against the current price so the portfolio can measure its cost.

    This is the broker to use with ReplayNewsFeed + a Clock for backtests.
    """

    def __init__(self, price_model, slippage_bps: float = 5.0):
        self._prices = price_model        # prices.PriceModel (clock-bound)
        self._slippage = slippage_bps / 10_000.0
        self.last_reference_price: float | None = None  # mid before slippage

    def last_price(self, ticker: str) -> float:
        return self._prices.price(ticker)

    def submit(self, order: Order) -> Fill:
        mid = self._prices.price(order.ticker)
        self.last_reference_price = mid
        if order.side == "BUY":
            fill_price = mid * (1 + self._slippage)
        else:
            fill_price = mid * (1 - self._slippage)
        return Fill(
            ticker=order.ticker,
            side=order.side,
            notional=order.notional,
            price=round(fill_price, 4),
            timestamp=self._prices.clock.now,
            broker="BACKTEST",
        )


class AlpacaBroker(Broker):
    """
    Adapter for Alpaca (commission-free US equities, clean API, identical paper
    and live endpoints). Lazily imports the SDK. Default is the PAPER endpoint;
    going live is a deliberate config change, never an accident.

    Requires: `pip install alpaca-py` and API keys (paper keys for class).
    """

    def __init__(self, api_key: str, api_secret: str, paper: bool = True):
        try:
            from alpaca.trading.client import TradingClient
            from alpaca.data.historical import StockHistoricalDataClient
        except ImportError as e:  # pragma: no cover
            raise RuntimeError(
                "alpaca-py not installed. `pip install alpaca-py`, or use "
                "PaperBroker for offline classroom runs."
            ) from e
        self._trading = TradingClient(api_key, api_secret, paper=paper)
        self._data = StockHistoricalDataClient(api_key, api_secret)
        self._paper = paper

    def last_price(self, ticker: str) -> float:
        from alpaca.data.requests import StockLatestQuoteRequest
        req = StockLatestQuoteRequest(symbol_or_symbols=ticker)
        quote = self._data.get_stock_latest_quote(req)[ticker]
        return float(quote.ask_price or quote.bid_price)

    def submit(self, order: Order) -> Fill:
        from alpaca.trading.requests import MarketOrderRequest
        from alpaca.trading.enums import OrderSide, TimeInForce

        side = OrderSide.BUY if order.side == "BUY" else OrderSide.SELL
        req = MarketOrderRequest(
            symbol=order.ticker,
            notional=round(order.notional, 2),  # fractional notional order
            side=side,
            time_in_force=TimeInForce.DAY,
        )
        submitted = self._trading.submit_order(req)
        price = self.last_price(order.ticker)
        return Fill(
            ticker=order.ticker,
            side=order.side,
            notional=order.notional,
            price=price,
            timestamp=datetime.now(timezone.utc),
            broker="ALPACA_PAPER" if self._paper else "ALPACA_LIVE",
        )
