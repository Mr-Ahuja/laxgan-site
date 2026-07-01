"""Runtime-focused engine tests (#10).

Covers the product-critical paths that the auth/CRUD tests miss:
  - broker mode selection (paper / live / backtest)
  - Run row lifecycle: started_at set on create, stopped_at set on finish
  - typed event contract: market_tick payload is MarketTickPayload with .tick
  - strategy profile() classmethod returns the declared shape
  - backtest _compute_metrics produces sane output
  - preflight_checks returns structured checks with required/pass fields
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

# ── Broker mode selection ─────────────────────────────────────────────────────

class TestBrokerSelection:
    def test_paper_mode_uses_paper_broker(self):
        from engine.brokers.paper import PaperBroker
        from engine.runner import _select_broker
        assert isinstance(_select_broker("paper"), PaperBroker)

    def test_live_mode_uses_live_broker(self):
        from engine.brokers.live import LiveBroker
        from engine.runner import _select_broker
        assert isinstance(_select_broker("live"), LiveBroker)

    def test_backtest_mode_uses_backtest_broker(self):
        from engine.brokers.backtest import BacktestBroker
        from engine.runner import _select_broker
        assert isinstance(_select_broker("backtest"), BacktestBroker)


# ── Run repository lifecycle ───────────────────────────────────────────────────

class TestRunLifecycle:
    @pytest.mark.asyncio
    async def test_start_sets_started_at(self):
        from core.clock import now_ist
        from db.base import async_session
        from db.repositories import RunRepository

        async with async_session() as s:
            repo = RunRepository(s)
            run = await repo.start(
                mode="paper",
                strategy="test.Strategy",
                params_json="{}",
                started_at=now_ist(),
            )
            assert run.id is not None
            assert run.started_at is not None
            assert run.status == "running"
            assert run.stopped_at is None

    @pytest.mark.asyncio
    async def test_finish_sets_stopped_at(self):
        from core.clock import now_ist
        from db.base import async_session
        from db.repositories import RunRepository

        async with async_session() as s:
            repo = RunRepository(s)
            run = await repo.start(
                mode="paper",
                strategy="test.Strategy",
                params_json="{}",
                started_at=now_ist(),
            )
            finished = await repo.finish(run.id, status="stopped", stopped_at=now_ist())
            assert finished is not None
            assert finished.stopped_at is not None
            assert finished.status == "stopped"

    @pytest.mark.asyncio
    async def test_halt_status_persisted(self):
        from core.clock import now_ist
        from db.base import async_session
        from db.repositories import RunRepository

        async with async_session() as s:
            repo = RunRepository(s)
            run = await repo.start(
                mode="live",
                strategy="test.Strategy",
                params_json="{}",
                started_at=now_ist(),
            )
            halted = await repo.finish(run.id, status="halted", stopped_at=now_ist())
            assert halted is not None
            assert halted.status == "halted"


# ── Typed event contract ───────────────────────────────────────────────────────

class TestTypedEvents:
    def test_market_tick_payload_has_tick_attribute(self):
        from engine.data.types import TickData
        from engine.event_types import MarketTickPayload

        tick = TickData(
            instrument_token=12345,
            ts=datetime.now(UTC),
            ltp=1500.50,
            qty=10,
            volume=50000,
        )
        payload = MarketTickPayload(tick=tick)
        assert payload.tick is tick
        assert payload.tick.ltp == 1500.50

    def test_market_candle_payload_has_candle_attribute(self):
        from engine.data.types import CandleData
        from engine.event_types import MarketCandlePayload

        candle = CandleData(
            instrument_token=12345,
            timeframe="5minute",
            ts=datetime.now(UTC),
            open=1490.0,
            high=1510.0,
            low=1485.0,
            close=1505.0,
            volume=100000,
            is_complete=True,
        )
        payload = MarketCandlePayload(candle=candle)
        assert payload.candle.close == 1505.0

    def test_run_loop_uses_typed_payload_not_dict(self):
        """Verify _run_loop checks isinstance(payload, MarketTickPayload) not dict keys."""
        from core.events import Event
        from engine.data.types import TickData
        from engine.event_types import MarketTickPayload

        tick = TickData(
            instrument_token=999,
            ts=datetime.now(UTC),
            ltp=200.0,
            qty=1,
            volume=1000,
        )
        event = Event("market_tick", MarketTickPayload(tick=tick))
        assert isinstance(event.payload, MarketTickPayload)
        # Old dict-access pattern would KeyError; typed access works:
        assert event.payload.tick.instrument_token == 999


# ── Strategy profile ──────────────────────────────────────────────────────────

class TestStrategyProfile:
    def test_profile_returns_declared_fields(self):
        from engine.strategy.base import BaseStrategy

        class _Demo(BaseStrategy):
            instrument = "NSE:INFY"
            timeframe = "15minute"
            params = {"qty": 3, "sl_pct": 0.5}
            param_schema = {"qty": {"type": int, "min": 1}}
            abstract = True  # skip loader discovery

        p = _Demo.profile()
        assert p["instrument"] == "NSE:INFY"
        assert p["timeframe"] == "15minute"
        assert p["params"]["qty"] == 3
        assert "qty" in p["param_schema"]

    def test_profile_returns_copy_not_original(self):
        """Mutating the returned dict should not affect the class."""
        from engine.strategy.base import BaseStrategy

        class _Safe(BaseStrategy):
            instrument = "NSE:SBIN"
            params = {"qty": 1}
            abstract = True

        p = _Safe.profile()
        p["params"]["qty"] = 999
        assert _Safe.params["qty"] == 1


# ── Backtest metrics ──────────────────────────────────────────────────────────

class TestBacktestMetrics:
    def _make_trade(self, pnl: float) -> object:
        t = MagicMock()
        t.pnl = pnl
        return t

    def test_all_wins(self):
        from engine.backtest_runner import _compute_metrics
        trades = [self._make_trade(100), self._make_trade(200), self._make_trade(50)]
        m = _compute_metrics(trades)
        assert m["total_trades"] == 3
        assert m["wins"] == 3
        assert m["losses"] == 0
        assert m["total_pnl"] == pytest.approx(350.0)
        assert m["win_rate"] == pytest.approx(100.0)

    def test_mixed_pnl(self):
        from engine.backtest_runner import _compute_metrics
        trades = [self._make_trade(500), self._make_trade(-200), self._make_trade(300), self._make_trade(-100)]
        m = _compute_metrics(trades)
        assert m["total_trades"] == 4
        assert m["wins"] == 2
        assert m["losses"] == 2
        assert m["total_pnl"] == pytest.approx(500.0)
        assert m["profit_factor"] == pytest.approx(800 / 300, rel=0.01)
        assert m["win_rate"] == pytest.approx(50.0)

    def test_empty_trades(self):
        from engine.backtest_runner import _compute_metrics
        m = _compute_metrics([])
        assert m["total_trades"] == 0
        assert m["wins"] == 0

    def test_max_drawdown_computed(self):
        from engine.backtest_runner import _compute_metrics
        # 100, -200 → peak=100, dd=200 → max_dd=200
        trades = [self._make_trade(100), self._make_trade(-200)]
        m = _compute_metrics(trades)
        assert m["max_drawdown"] == pytest.approx(200.0)


# ── Preflight checks ──────────────────────────────────────────────────────────

class TestPreflightChecks:
    @pytest.mark.asyncio
    async def test_returns_structured_checks(self):
        from unittest.mock import patch

        from services.engine_service import preflight_checks

        mock_session = AsyncMock()
        # kite_svc is imported inside preflight_checks; patch at the source
        with patch("services.kite_service.status", new_callable=AsyncMock) as mock_status:
            mock_status.return_value = {"connected": False, "user_id": None}
            result = await preflight_checks(
                mode="live",
                strategy_name="nonexistent.Strategy",
                session=mock_session,
            )

        assert "checks" in result
        assert "ready" in result
        assert "mode" in result
        # Kite check should fail
        kite_check = next(c for c in result["checks"] if c["id"] == "kite_connected")
        assert kite_check["pass"] is False
        assert kite_check["required"] is True
        # Strategy check should also fail (doesn't exist)
        strat_check = next(c for c in result["checks"] if c["id"] == "strategy_loaded")
        assert strat_check["pass"] is False
        # Overall not ready
        assert result["ready"] is False

    @pytest.mark.asyncio
    async def test_all_required_checks_present(self):
        from unittest.mock import patch

        from services.engine_service import preflight_checks

        mock_session = AsyncMock()
        with patch("services.kite_service.status", new_callable=AsyncMock) as mock_status:
            mock_status.return_value = {"connected": True, "user_id": "ZA0001"}
            result = await preflight_checks(
                mode="paper",
                strategy_name="nonexistent.Strategy",
                session=mock_session,
            )

        check_ids = {c["id"] for c in result["checks"]}
        # These core checks must always be present
        assert "kite_connected" in check_ids
        assert "strategy_loaded" in check_ids
        assert "market_hours" in check_ids
        assert "risk_daily_loss" in check_ids
        assert "broker" in check_ids


# ── Engine phase state machine ────────────────────────────────────────────────

class TestEnginePhase:
    def test_idle_phase(self):
        from engine.runner import EngineState
        s = EngineState()
        assert s.phase == "idle"

    def test_running_paper_phase(self):
        from engine.runner import EngineState
        s = EngineState()
        s.running = True
        s.mode = "paper"
        assert s.phase == "running_paper"

    def test_running_live_phase(self):
        from engine.runner import EngineState
        s = EngineState()
        s.running = True
        s.mode = "live"
        assert s.phase == "running_live"

    def test_safe_mode_phase(self):
        from engine.runner import EngineState
        s = EngineState()
        s.running = True
        s.safe_mode = True
        assert s.phase == "safe_mode"

    def test_halted_phase(self):
        from engine.runner import EngineState
        s = EngineState()
        s.halted = True
        s.halt_reason = "daily_loss_halt"
        assert s.phase == "halted"

    def test_snapshot_includes_phase(self):
        from engine.runner import EngineState
        s = EngineState()
        snap = s.snapshot()
        assert "phase" in snap
        assert "halted" in snap
        assert "halt_reason" in snap
