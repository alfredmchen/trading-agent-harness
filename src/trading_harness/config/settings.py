"""Application settings loaded from .env and environment variables.

Design (D-08, D-09, D-10):
- Pydantic BaseSettings reads .env + environment variables
- Required fields (API keys) have no defaults — missing fields raise ValidationError at startup
- load_settings() wraps construction with a human-readable error listing missing keys
- NEVER call Settings() inline in component constructors — always use load_settings() at startup

Security (INFRA-04):
- .env is in .gitignore — API keys never reach git history
- load_settings() catches ValidationError before it can echo env var values to logs
- Never log the Settings object or any of its fields (keys would appear in logs)
"""
import sys
from typing import Optional

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict


class RiskSettings(BaseSettings):
    """Risk circuit breaker thresholds.

    Override via .env using double-underscore delimiter:
        RISK__MAX_DRAWDOWN_PCT=0.03
        RISK__DAILY_LOSS_LIMIT_USD=500
    """
    model_config = SettingsConfigDict(
        extra="ignore",
    )

    max_drawdown_pct: float = Field(
        default=0.05,
        gt=0.0,
        le=1.0,
        description="Fraction of portfolio; 0.05 = 5% peak-to-trough drawdown halts trading",
    )
    daily_loss_limit_usd: float = Field(
        default=1000.0,
        gt=0.0,
        description="USD; cumulative realized loss for today before halt",
    )


class IndicatorSettings(BaseSettings):
    """Global indicator configuration (D-04: single global config in Phase 2).

    Override via .env using double-underscore delimiter:
        INDICATORS__SMA_PERIOD=20
        INDICATORS__RSI_PERIOD=14
    """
    model_config = SettingsConfigDict(
        extra="ignore",
    )

    sma_period: int = Field(
        default=20,
        gt=0,
        description="Simple moving average lookback in bars (D-05)",
    )
    rsi_period: int = Field(
        default=14,
        gt=0,
        description="RSI lookback in bars (D-05)",
    )


class Settings(BaseSettings):
    """Root settings. Constructed once at startup by load_settings().

    Required fields (no defaults) — startup fails if these are absent:
        BINANCE_API_KEY
        BINANCE_API_SECRET

    Optional fields have safe defaults:
        RISK__MAX_DRAWDOWN_PCT (default: 0.05)
        RISK__DAILY_LOSS_LIMIT_USD (default: 1000.0)
        LOG_LEVEL (default: INFO)
    """
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",   # RISK__MAX_DRAWDOWN_PCT -> risk.max_drawdown_pct
        extra="ignore",
    )

    # --- Required secrets (no defaults — startup fails if absent) ---
    binance_api_key: str = Field(
        ...,
        description="Binance API key. Set BINANCE_API_KEY in .env",
    )
    binance_api_secret: str = Field(
        ...,
        description="Binance API secret. Set BINANCE_API_SECRET in .env",
    )

    # --- Optional secrets (will be required when Phase 5 activates live brokers) ---
    alpaca_api_key: Optional[str] = Field(
        default=None,
        description="Alpaca API key. Required for Phase 5 live equities trading.",
    )
    alpaca_api_secret: Optional[str] = Field(
        default=None,
        description="Alpaca API secret. Required for Phase 5 live equities trading.",
    )

    # --- Nested risk settings ---
    risk: RiskSettings = Field(default_factory=RiskSettings)

    # --- Nested indicator settings (Phase 2: DATA-03) ---
    indicators: IndicatorSettings = Field(default_factory=IndicatorSettings)

    # --- Misc ---
    log_level: str = Field(default="INFO", description="Logging level (DEBUG, INFO, WARNING, ERROR)")


def load_settings(_env_file: Optional[str] = None) -> Settings:
    """Load and validate settings. Call once at harness startup.

    Exits with code 1 and a human-readable error listing missing keys on failure.
    Never lets the raw Pydantic ValidationError propagate — it may echo env var values.

    Args:
        _env_file: Override .env file path (used in tests to point to /nonexistent/.env).
    """
    kwargs = {}
    if _env_file is not None:
        kwargs["_env_file"] = _env_file

    try:
        return Settings(**kwargs)
    except ValidationError as exc:
        # CR-04: surface ALL validation error types, not just "missing".
        # Value-constraint violations (e.g. le=1.0 exceeded) and type errors
        # were previously silently swallowed, producing a misleading empty error
        # message. The input value is intentionally omitted to avoid leaking secrets.
        lines = ["[trading_harness] Startup failed — settings validation error:"]
        for e in exc.errors():
            loc = ".".join(str(p) for p in e.get("loc", []))
            lines.append(f"  - {loc}: {e['msg']} (type={e['type']})")
        lines += ["", "Check your .env file. See .env.example for the full list."]
        print("\n".join(lines), file=sys.stderr)
        raise SystemExit(1) from exc
