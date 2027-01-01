"""Application settings, read from environment variables and an optional .env file."""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

from pydantic import SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.domain.risk import RiskLimits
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
        _ = self.risk_limits, self.data_quality_limits
        return self

    @property
    def risk_limits(self) -> RiskLimits:
        return RiskLimits(
            risk_per_trade=self.risk_per_trade,
            daily_loss_limit=self.daily_loss_limit,
            maximum_open_positions=self.max_open_positions,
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
