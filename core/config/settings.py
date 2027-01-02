"""Application settings, read from environment variables and an optional .env file."""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

from pydantic import SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.domain.costs import ExecutionCosts
from core.domain.instrument import InstrumentSpec
from core.domain.risk import RiskLimits
from core.domain.validation import require_positive
from core.market_data.quality import DataQualityLimits


class ConfigurationError(RuntimeError):
    """The configuration is unusable. The message is safe to log."""


class Settings(BaseSettings):
    """Validated settings. Use load_settings, whose errors never carry raw input values.

    Settings without a default are critical: startup fails if they are missing.
    """

    model_config = SettingsConfigDict(
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
    )

    execution_mode: Literal["paper"]
    symbol: Literal["XAUUSD"]
    risk_per_trade: Decimal
    daily_loss_limit: Decimal
    max_open_positions: int
    max_consecutive_losses: int
    loss_pause_minutes: int
    min_stop_distance: Decimal
    max_position_lots: Decimal
    slippage_allowance: Decimal
    max_entry_deviation: Decimal
    commission_per_lot: Decimal
    decision_validity_seconds: int
    entry_cutoff_minutes: int
    contract_size: Decimal
    tick_size: Decimal
    min_lot: Decimal
    lot_step: Decimal
    margin_rate: Decimal
    paper_market_slippage: Decimal
    paper_stop_slippage: Decimal
    paper_latency_ms: int
    stale_after_seconds: int
    unexpected_gap_seconds: int
    max_spread: Decimal
    max_tick_move: Decimal
    max_rejected_rows: Decimal

    enable_live_trading: bool = False
    broker_provider: Literal["none"] = "none"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    database_url: SecretStr | None = None
    redis_url: SecretStr | None = None

    @field_validator("enable_live_trading")
    @classmethod
    def _reject_live_trading(cls, value: bool) -> bool:
        if value:
            raise ValueError("live trading is not supported")
        return value

    @model_validator(mode="after")
    def _check_limits(self) -> Self:
        try:
            self._require_usable_limits()
        except ArithmeticError:  # Not a ValueError, so pydantic would not report it.
            raise ValueError("a number is too large or too small to calculate with") from None
        return self

    def _require_usable_limits(self) -> None:
        _ = self.risk_limits, self.data_quality_limits, self.execution_costs
        if not self.instrument.is_valid_quantity(self.max_position_lots):
            raise ValueError("MAX_POSITION_LOTS must be at least MIN_LOT and fit LOT_STEP")
        require_positive("MARGIN_RATE", self.margin_rate)
        if self.margin_rate > 1:
            raise ValueError("MARGIN_RATE must be at most 1; use a fraction, not a percent")
        for name in ("paper_market_slippage", "paper_stop_slippage"):
            if getattr(self, name) % self.tick_size != 0:
                raise ValueError(f"{name.upper()} must be a multiple of TICK_SIZE")
        if self.execution_costs.largest_round_trip_slippage > self.slippage_allowance:
            raise ValueError(
                "SLIPPAGE_ALLOWANCE must cover PAPER_MARKET_SLIPPAGE at entry and the larger "
                "PAPER_ slippage at exit"
            )
        if self.paper_market_slippage > self.max_entry_deviation:
            raise ValueError("MAX_ENTRY_DEVIATION must cover PAPER_MARKET_SLIPPAGE")

    @property
    def risk_limits(self) -> RiskLimits:
        return RiskLimits(
            risk_per_trade=self.risk_per_trade,
            daily_loss_limit=self.daily_loss_limit,
            maximum_open_positions=self.max_open_positions,
            maximum_consecutive_losses=self.max_consecutive_losses,
            loss_pause=timedelta(minutes=self.loss_pause_minutes),
            minimum_stop_distance=self.min_stop_distance,
            maximum_lots=self.max_position_lots,
            slippage_allowance=self.slippage_allowance,
            commission_per_lot=self.commission_per_lot,
            maximum_entry_deviation=self.max_entry_deviation,
            decision_validity=timedelta(seconds=self.decision_validity_seconds),
            entry_cutoff=timedelta(minutes=self.entry_cutoff_minutes),
        )

    @property
    def instrument(self) -> InstrumentSpec:
        """Values to be checked against the broker's specification before any real use."""
        return InstrumentSpec(
            symbol=self.symbol,
            quote_currency="USD",
            contract_size=self.contract_size,
            tick_size=self.tick_size,
            minimum_lot=self.min_lot,
            lot_step=self.lot_step,
        )

    @property
    def execution_costs(self) -> ExecutionCosts:
        """What the paper broker simulates. Placeholders, like the instrument values."""
        return ExecutionCosts(
            market_slippage=self.paper_market_slippage,
            stop_slippage=self.paper_stop_slippage,
            commission_per_lot=self.commission_per_lot,
            latency=timedelta(milliseconds=self.paper_latency_ms),
        )

    @property
    def data_quality_limits(self) -> DataQualityLimits:
        return DataQualityLimits(
            stale_after=timedelta(seconds=self.stale_after_seconds),
            unexpected_gap=timedelta(seconds=self.unexpected_gap_seconds),
            maximum_spread=self.max_spread,
            maximum_tick_move=self.max_tick_move,
            maximum_rejected_rows=self.max_rejected_rows,
        )


def load_settings(env_file: Path | None = Path(".env")) -> Settings:
    """Load and validate settings, or raise ConfigurationError listing every problem."""
    try:
        return Settings(_env_file=env_file)
    except ValidationError as error:
        problems = [
            f"{'.'.join(map(str, item['loc'])).upper() or 'LIMITS'}: {item['msg']}"
            for item in error.errors(include_input=False, include_context=False, include_url=False)
        ]
    # Raised outside the handler so the original error, which holds raw input, is not chained.
    raise ConfigurationError("Invalid configuration:\n  " + "\n  ".join(problems))
