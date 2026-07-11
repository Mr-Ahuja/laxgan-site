"""Open Drive Trailing — enter near the open, arm after a favourable move,
then ratchet the trailing stop upward (LONG) or downward (SHORT).

Two runnable variants share one engine:
    open_drive_trailing.Long   — buys at the open, arms when price rises
    open_drive_trailing.Short  — sells at the open, arms when price falls

Behaviour per variant:
  1. ENGINE WAITS for the first valid tick at or after 09:15 IST.
  2. ENTRY — submits one MARKET MIS order within the configured entry window
     (default 60 s from 09:15). Quantity = floor(capital × leverage / price).
  3. UNARMED — holds the position; no trailing stop is active yet.
  4. ARMING — activates when the favourable move reaches arm_pct (default 0.20%).
     The arm tick itself does NOT trigger an exit.
  5. TRAILING — ratchets the protected profit level by trail_step_pct (0.05%)
     each time a new step milestone is reached; the exit trigger stays
     trail_gap_pct (0.05%) behind the current milestone.
  6. EXIT — exits when LTP crosses back to the exit trigger price.
  7. FORCED EXIT — the engine's RiskGuard squares off at 15:15 IST regardless.

One trade per session. No re-entry after any exit.

All percentages in params are in percentage-point units (0.20 means 0.20%, not 20%).
"""

from __future__ import annotations

import math
from decimal import Decimal

from core.clock import IST
from core.logging import get_logger
from engine.data.types import TickData
from engine.market.open_price import SessionOpenResolver
from engine.strategy import BaseStrategy, Position, StrategyOrder
from engine.strategy.ratchet import RatchetState, compute_ratchet

log = get_logger(__name__)


class _OpenDriveTrailingBase(BaseStrategy):
    """Shared logic. Not runnable on its own (abstract=True)."""

    abstract = True
    direction: str = ""          # "LONG" | "SHORT" — set by concrete subclass

    instrument = "NSE:SBIN"      # default; overridden at runtime via API instrument field
    timeframe = "minute"

    params: dict = {
        "capital": 100_000,          # principal — full amount allocated to this trade
        "arm_pct": 0.20,             # pp — activate trailing at this favourable move
        "trail_step_pct": 0.05,      # pp — ratchet step size
        "trail_gap_pct": 0.05,       # pp — gap between milestone and exit trigger
        "minimum_lock_pct": 0.20,    # pp — minimum protected profit after arming
        "entry_window_seconds": 60,  # only enter within N seconds of 09:15
        "max_entry_deviation_pct": 0.10,  # skip entry if price moved too far from open
    }

    param_schema = {
        "capital":               {"type": (int, float), "min": 1},
        "arm_pct":               {"type": float,        "min": 0.01},
        "trail_step_pct":        {"type": float,        "min": 0.001},
        "trail_gap_pct":         {"type": float,        "min": 0.0},
        "minimum_lock_pct":      {"type": float,        "min": 0.0},
        "entry_window_seconds":  {"type": int,          "min": 1, "max": 300},
        "max_entry_deviation_pct": {"type": (float, type(None))},
    }

    # ── Session lifecycle ─────────────────────────────────────────────────────

    def on_start(self) -> None:
        self._trade_date: str | None = None      # date we attempted/skipped for
        self._entry_attempted: bool = False
        self._session_skipped: bool = False
        self._open_resolver = SessionOpenResolver()
        self._arm_skip_tick: bool = False        # True on the exact arm tick
        self._exit_submitted: bool = False       # debounce: only one exit per session
        self._phase: str = "PRE_OPEN"

    # ── Entry ─────────────────────────────────────────────────────────────────

    def entry(self, tick: TickData) -> StrategyOrder | None:
        today = self._session_date  # set by BaseStrategy._observe()

        # New IST date — reset session state
        if today != self._trade_date:
            self._trade_date = today
            self._entry_attempted = False
            self._session_skipped = False
            self._exit_submitted = False
            self._arm_skip_tick = False
            self._open_resolver.reset()
            self._phase = "PRE_OPEN"

        if self._entry_attempted or self._session_skipped:
            return None

        # Reject pre-market ticks
        mins = self.minutes_since_open(tick)
        if mins < 0:
            return None

        # Capture opening reference on the first qualifying tick
        self._open_resolver.try_capture_from_tick(tick.ltp, tick.ts)

        # Skip if entry window has elapsed
        entry_window_s = self.params["entry_window_seconds"]
        if mins * 60 > entry_window_s:
            self._session_skipped = True
            self._phase = "SESSION_SKIPPED"
            self.log("session_skipped", direction=self.direction,
                     mins_since_open=round(mins, 2), window_s=entry_window_s)
            return None

        opening_ref = self._open_resolver.reference
        if opening_ref is None:
            return None

        # Optional: skip entry if price has already moved too far from open
        max_dev = self.params.get("max_entry_deviation_pct")
        if max_dev is not None and max_dev > 0:
            dev = abs(tick.ltp - opening_ref) / opening_ref * 100
            if dev > max_dev:
                self._session_skipped = True
                self._phase = "SESSION_SKIPPED"
                self.log("entry_deviation_exceeded", direction=self.direction,
                         dev_pct=round(dev, 4), max_dev=max_dev)
                return None

        # Qty = floor(principal / opening price). No leverage — capital is fully deployed.
        capital = float(self.params["capital"])
        qty = math.floor(capital / opening_ref) if opening_ref > 0 else 0
        if qty <= 0:
            self.log("entry_qty_zero", price=tick.ltp,
                     capital=capital, opening_ref=opening_ref, level="warning")
            return None

        self._entry_attempted = True
        self._phase = "ENTRY_PENDING"
        self.log(
            "open_drive_entry",
            direction=self.direction,
            price=tick.ltp,
            opening_reference=opening_ref,
            qty=qty,
            notional=round(qty * opening_ref, 2),
        )
        return self.buy(qty=qty) if self.direction == "LONG" else self.sell(qty=qty)

    # ── In-position: ratchet tracking ─────────────────────────────────────────

    def on_tick(self, tick: TickData, pos: Position) -> None:
        # Clear arm-skip flag for this tick
        # (it was set on the previous tick's arm event; exit() will use it
        #  before we clear it again here on the following tick)
        self._arm_skip_tick = False

        # Recover opening reference after a restart (may not be in memory)
        if not self._open_resolver.captured:
            ref = pos.vars.get("opening_reference")
            if ref:
                from core.clock import now_ist
                self._open_resolver.force_set(
                    price=ref,
                    session_date=pos.vars.get("session_date", ""),
                    ts=now_ist(),
                )

        opening_ref = self._open_resolver.reference
        if opening_ref is None:
            return

        prev_best = Decimal(str(pos.vars.get("best_favourable_pct", 0.0)))
        prev_milestone = Decimal(str(pos.vars.get("current_milestone_pct", 0.0)))
        was_armed = pos.vars.get("armed", False)

        state: RatchetState = compute_ratchet(
            direction=self.direction,
            opening_reference=opening_ref,
            current_ltp=tick.ltp,
            prev_best_fav=prev_best,
            prev_milestone=prev_milestone,
            armed=was_armed,
            arm_pct=Decimal(str(self.params["arm_pct"])),
            step_pct=Decimal(str(self.params["trail_step_pct"])),
            gap_pct=Decimal(str(self.params["trail_gap_pct"])),
            minimum_lock_pct=Decimal(str(self.params["minimum_lock_pct"])),
        )

        # Persist into pos.vars (only on first tick and on state changes to
        # avoid writing on every tick)
        changed = (
            state.armed != was_armed
            or state.ratchet_transition
            or float(state.best_favourable_pct) != float(prev_best)
            or "opening_reference" not in pos.vars
        )

        if changed:
            pos.vars.update({
                "opening_reference": opening_ref,
                "session_date": self._trade_date or "",
                "direction": self.direction,
                "armed": state.armed,
                "arm_pct": float(self.params["arm_pct"]),
                "trail_step_pct": float(self.params["trail_step_pct"]),
                "trail_gap_pct": float(self.params["trail_gap_pct"]),
                "minimum_lock_pct": float(self.params["minimum_lock_pct"]),
                "best_favourable_pct": float(state.best_favourable_pct),
                "current_milestone_pct": float(state.current_milestone_pct),
                "next_milestone_pct": float(state.next_milestone_pct),
                "protected_move_pct": float(state.protected_move_pct),
                "exit_trigger_price": state.exit_trigger_price,
                "favourable_move_pct": float(state.favourable_move_pct),
                "phase": self._phase,
            })

        # Always update real-time fields without dirtying vars unnecessarily
        # (exit_crossed is always current)
        if state.exit_crossed != pos.vars.get("exit_crossed", False):
            pos.vars["exit_crossed"] = state.exit_crossed

        # State transitions
        if state.arm_transition:
            self._phase = "TRAILING_ARMED"
            self._arm_skip_tick = True  # exit() must skip this tick
            pos.vars["phase"] = self._phase
            self.log(
                "trailing_armed",
                direction=self.direction,
                best_fav_pct=float(state.best_favourable_pct),
                protected_pct=float(state.protected_move_pct),
                exit_trigger=state.exit_trigger_price,
                next_milestone=float(state.next_milestone_pct),
            )
        elif state.ratchet_transition and state.armed:
            self._phase = "TRAILING_ARMED"
            self.log(
                "ratchet_advanced",
                direction=self.direction,
                milestone=float(state.current_milestone_pct),
                protected_pct=float(state.protected_move_pct),
                exit_trigger=state.exit_trigger_price,
            )
        elif state.armed:
            self._phase = "TRAILING_ARMED"
        else:
            self._phase = "POSITION_UNARMED"

    def exit(self, tick: TickData, pos: Position) -> bool:
        # Never exit on the exact tick that armed the trailing stop
        if self._arm_skip_tick:
            return False
        # Debounce: only signal exit once per session
        if self._exit_submitted:
            return False
        if pos.vars.get("exit_crossed", False):
            self._exit_submitted = True
            self._phase = "EXIT_PENDING"
            pos.vars["phase"] = self._phase
            self.log(
                "exit_triggered",
                direction=self.direction,
                ltp=tick.ltp,
                exit_trigger=pos.vars.get("exit_trigger_price"),
                best_fav_pct=pos.vars.get("best_favourable_pct"),
                protected_pct=pos.vars.get("protected_move_pct"),
            )
            return True
        return False

    def on_stop(self) -> None:
        self.log("open_drive_trailing_stopped", direction=self.direction, phase=self._phase)


# ── Concrete variants ──────────────────────────────────────────────────────────

class Long(_OpenDriveTrailingBase):
    """Open Drive Trailing — long side: buys near the open, arms on a rise."""

    direction = "LONG"


class Short(_OpenDriveTrailingBase):
    """Open Drive Trailing — short side: sells near the open, arms on a fall."""

    direction = "SHORT"
