"""
portfolio.py — Position tracking and PnL, net of costs.

Average-cost accounting over signed positions (positive = long, negative =
short). Realized PnL is booked whenever a fill reduces or closes an existing
position; unrealized PnL marks the open position at the current price (from the
price source, which is itself clock-bound and look-ahead-safe).

The summary deliberately separates gross PnL from costs so students can SEE how
much slippage and commissions ate. In the synthetic backtest, where price moves
are zero-mean by construction, the net line trending negative IS the lesson:
costs are certain, edge is not.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .execution import Fill


@dataclass
class Position:
    shares: float = 0.0      # signed: + long, - short
    avg_cost: float = 0.0    # average entry price of the open position


@dataclass
class Portfolio:
    """
    mark_fn(ticker) -> current price, used for marking open positions to market.
    For a backtest pass `price_model.price`; for the live mock pass
    `broker.last_price`.
    """
    mark_fn: Callable[[str], float]
    commission_per_trade: float = 0.0

    positions: dict[str, Position] = field(default_factory=dict)
    realized_pnl: float = 0.0
    total_commissions: float = 0.0
    total_slippage_cost: float = 0.0
    n_trades: int = 0

    def apply_fill(self, fill: Fill, reference_price: float | None = None) -> float:
        """
        Update positions from a fill. Returns the realized PnL booked by THIS
        fill (0 unless it reduced/closed a position), so the engine can feed it
        to the risk manager's daily-loss tracker.

        `reference_price` is the mid/mark the fill was measured against; if
        given, the gap to fill.price is recorded as slippage cost.
        """
        self.n_trades += 1
        self.total_commissions += self.commission_per_trade

        qty = self._signed_qty(fill)
        if reference_price is not None:
            # slippage cost = adverse price difference * shares traded
            self.total_slippage_cost += abs(fill.price - reference_price) * abs(qty)

        pos = self.positions.setdefault(fill.ticker, Position())
        realized = self._book(pos, qty, fill.price)
        self.realized_pnl += realized
        return realized

    @staticmethod
    def _signed_qty(fill: Fill) -> float:
        shares = fill.notional / fill.price if fill.price > 0 else 0.0
        return shares if fill.side == "BUY" else -shares

    @staticmethod
    def _book(pos: Position, qty: float, price: float) -> float:
        """Average-cost update of a signed position. Returns realized PnL."""
        realized = 0.0
        if pos.shares == 0 or (pos.shares > 0) == (qty > 0):
            # opening or adding in the same direction → blend avg cost
            new_shares = pos.shares + qty
            if new_shares != 0:
                pos.avg_cost = (
                    pos.avg_cost * pos.shares + price * qty
                ) / new_shares
            pos.shares = new_shares
        else:
            # reducing / closing / flipping
            closing = min(abs(qty), abs(pos.shares))
            direction = 1.0 if pos.shares > 0 else -1.0
            realized = closing * (price - pos.avg_cost) * direction
            remaining = abs(qty) - closing
            pos.shares += qty
            if abs(pos.shares) < 1e-9:
                pos.shares = 0.0
                pos.avg_cost = 0.0
            elif remaining > 0:
                # flipped to the other side → new position opens at fill price
                pos.avg_cost = price
        return realized

    def unrealized_pnl(self) -> float:
        total = 0.0
        for ticker, pos in self.positions.items():
            if pos.shares == 0:
                continue
            mark = self.mark_fn(ticker)
            total += (mark - pos.avg_cost) * pos.shares
        return total

    def summary(self) -> dict:
        unreal = self.unrealized_pnl()
        gross = self.realized_pnl + unreal
        costs = self.total_commissions  # slippage is already inside fill prices
        net = gross - self.total_commissions
        return {
            "trades": self.n_trades,
            "realized_pnl": round(self.realized_pnl, 2),
            "unrealized_pnl": round(unreal, 2),
            "gross_pnl": round(gross, 2),
            "commissions": round(self.total_commissions, 2),
            "slippage_paid": round(self.total_slippage_cost, 2),
            "net_pnl": round(net, 2),
            "open_positions": {
                t: round(p.shares, 3)
                for t, p in self.positions.items() if p.shares != 0
            },
        }

    def report(self) -> str:
        s = self.summary()
        lines = [
            "──────────── PnL SUMMARY ────────────",
            f"  trades executed : {s['trades']}",
            f"  realized PnL    : {s['realized_pnl']:>10.2f}",
            f"  unrealized PnL  : {s['unrealized_pnl']:>10.2f}",
            f"  gross PnL       : {s['gross_pnl']:>10.2f}",
            f"  slippage paid   : {s['slippage_paid']:>10.2f}   (already in fills)",
            f"  commissions     : {s['commissions']:>10.2f}",
            f"  ── net PnL ──   : {s['net_pnl']:>10.2f}",
            f"  open positions  : {s['open_positions'] or '{}'}",
            "─────────────────────────────────────",
        ]
        return "\n".join(lines)
