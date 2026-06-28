"""
risk.py — The layer that keeps a bug from emptying the account.

Non-negotiable and built BEFORE going live. A runaway automated trader can lose
money faster than a human can react, so risk checks sit between every signal and
every order. Nothing reaches the broker without passing through here.

Teaching point: risk limits are not an afterthought bolted on at the end — they
are a first-class component with their own tests. Students should try to break
them deliberately (feed a giant order, trip the loss limit, spam one ticker).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class RiskLimits:
    max_capital: float = 10_000.0        # total capital this system may deploy
    max_position_value: float = 1_000.0  # cap per single position
    max_positions: int = 10              # cap on simultaneous open names
    daily_loss_limit: float = 500.0      # halt for the day if realized loss hits this
    max_order_value: float = 1_000.0     # reject any single order above this


@dataclass
class RiskState:
    realized_pnl_today: float = 0.0
    open_positions: dict = field(default_factory=dict)  # ticker -> position value
    trading_day: date = field(default_factory=date.today)
    halted: bool = False
    halt_reason: str = ""


class RiskManager:
    def __init__(self, limits: RiskLimits | None = None):
        self.limits = limits or RiskLimits()
        self.state = RiskState()

    # --- kill switch -------------------------------------------------------

    def halt(self, reason: str) -> None:
        """Global stop. Once halted, every order is rejected until reset."""
        self.state.halted = True
        self.state.halt_reason = reason

    def reset_day(self) -> None:
        self.state = RiskState(trading_day=date.today())

    # --- the gate every order must pass ------------------------------------

    def approve(self, ticker: str, order_value: float) -> tuple[bool, str]:
        """
        Returns (approved, reason). The engine must check this before sending
        anything to the broker. `order_value` is the notional dollar amount.
        """
        self._roll_day_if_needed()

        if self.state.halted:
            return False, f"HALTED: {self.state.halt_reason}"

        if order_value <= 0:
            return False, "order_value must be positive"

        if order_value > self.limits.max_order_value:
            return False, (
                f"order ${order_value:.0f} exceeds per-order cap "
                f"${self.limits.max_order_value:.0f}"
            )

        # daily loss limit -> trip the kill switch for the rest of the day
        if self.state.realized_pnl_today <= -self.limits.daily_loss_limit:
            self.halt(
                f"daily loss limit hit ({self.state.realized_pnl_today:.0f})"
            )
            return False, self.state.halt_reason

        projected = self._projected_position_value(ticker, order_value)
        if projected > self.limits.max_position_value:
            return False, (
                f"position in {ticker} would reach ${projected:.0f}, over cap "
                f"${self.limits.max_position_value:.0f}"
            )

        deployed = sum(self.state.open_positions.values()) + order_value
        if deployed > self.limits.max_capital:
            return False, (
                f"total deployed ${deployed:.0f} would exceed capital limit "
                f"${self.limits.max_capital:.0f}"
            )

        is_new = ticker not in self.state.open_positions
        if is_new and len(self.state.open_positions) >= self.limits.max_positions:
            return False, (
                f"already holding {self.limits.max_positions} positions (max)"
            )

        return True, "approved"

    # --- bookkeeping the engine calls after fills --------------------------

    def record_fill(self, ticker: str, position_value: float) -> None:
        self.state.open_positions[ticker] = (
            self.state.open_positions.get(ticker, 0.0) + position_value
        )

    def record_realized_pnl(self, pnl: float) -> None:
        self.state.realized_pnl_today += pnl
        if self.state.realized_pnl_today <= -self.limits.daily_loss_limit:
            self.halt(f"daily loss limit hit ({self.state.realized_pnl_today:.0f})")

    # --- helpers -----------------------------------------------------------

    def _projected_position_value(self, ticker: str, order_value: float) -> float:
        return self.state.open_positions.get(ticker, 0.0) + order_value

    def _roll_day_if_needed(self) -> None:
        if self.state.trading_day != date.today():
            # New day: realized PnL resets, but open positions carry over.
            carried = self.state.open_positions
            self.state = RiskState(trading_day=date.today())
            self.state.open_positions = carried
