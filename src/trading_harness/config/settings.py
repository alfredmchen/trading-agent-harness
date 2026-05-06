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
from typing import Literal, Optional

from pydantic import Field, ValidationError, field_validator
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
    max_position_pct: float = Field(
        default=0.20,
        gt=0.0,
        le=1.0,
        description="Position cap per symbol (D-09)",
    )
    max_trade_size: float = Field(
        default=0.25,
        gt=0.0,
        le=1.0,
        description="Per-trade size cap (D-09)",
    )
    daily_loss_pct: float = Field(
        default=0.10,
        gt=0.0,
        le=1.0,
        description="Daily loss halt threshold (D-09)",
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


class AgentSettings(BaseSettings):
    """LLM agent configuration (D-01, D-06, D-07, D-15).

    Override via .env using double-underscore delimiter:
        AGENT__LLM_PROVIDER=openai
        AGENT__LLM_MODEL=gpt-4o
        AGENT__CONTEXT_BARS=5
        AGENT__REASONING_DB=data/reasoning.db

    Security (INFRA-04): NO api_key fields here — ANTHROPIC_API_KEY and OPENAI_API_KEY
    are read directly from environment by langchain-anthropic / langchain-openai.
    """
    model_config = SettingsConfigDict(
        extra="ignore",
    )

    llm_provider: str = Field(
        default="anthropic",
        description="anthropic | openai (D-06)",
    )
    llm_model: str = Field(
        default="claude-sonnet-4-6",
        description="Provider-specific model id (D-07)",
    )
    context_bars: int = Field(
        default=3,
        gt=0,
        description="Indicator bars per snapshot (D-01)",
    )
    reasoning_db: str = Field(
        default="data/reasoning.db",
        description="SQLite path for decision logging (D-15)",
    )


class ObservabilitySettings(BaseSettings):
    """Langfuse Cloud configuration (D-02, Phase 4: OBS-01, OBS-03).

    Override via .env using double-underscore delimiter:
        OBSERVABILITY__LANGFUSE_PUBLIC_KEY=pk-lf-...
        OBSERVABILITY__LANGFUSE_SECRET_KEY=sk-lf-...
        OBSERVABILITY__LANGFUSE_HOST=https://cloud.langfuse.com
        OBSERVABILITY__ENABLED=true

    Security (INFRA-04, T-4-01): Keys are Optional[str] with default=None — never hardcoded.
    Disable in tests via LANGFUSE_TRACING_ENABLED=false (set in tests/conftest.py mock_env).
    """
    model_config = SettingsConfigDict(extra="ignore")

    langfuse_public_key: Optional[str] = Field(
        default=None,
        description="Langfuse public key (INFRA-04: env only)",
    )
    langfuse_secret_key: Optional[str] = Field(
        default=None,
        description="Langfuse secret key (INFRA-04: env only)",
    )
    langfuse_host: str = Field(
        default="https://cloud.langfuse.com",
        description="Langfuse endpoint. Change when self-hosting.",
    )
    enabled: bool = Field(
        default=True,
        description="Set False to disable tracing (e.g., for local-only dev)",
    )


class LiveBrokerSettings(BaseSettings):
    """Live broker and kill server configuration (Phase 5: RISK-03).

    Override via .env using double-underscore delimiter:
        LIVE_BROKER__KILL_SWITCH_TOKEN=secret
        LIVE_BROKER__KILL_SWITCH_HOST=0.0.0.0
        LIVE_BROKER__KILL_SWITCH_PORT=8765
        LIVE_BROKER__RECONCILIATION_TIMEOUT_SECONDS=30

    Security (INFRA-04, D-07): Token is Optional[str] with default=None — never hardcoded.
    """
    model_config = SettingsConfigDict(extra="ignore")

    kill_switch_token: Optional[str] = Field(
        default=None,
        description="Kill server auth token (INFRA-04: env only). Required in live mode.",
    )
    kill_switch_host: str = Field(
        default="127.0.0.1",
        description=(
            "Interface the kill server binds to. Defaults to loopback only (RISK-03). "
            "Set LIVE_BROKER__KILL_SWITCH_HOST=0.0.0.0 only if external access is required."
        ),
    )
    kill_switch_port: int = Field(default=8765)
    reconciliation_timeout_seconds: int = Field(default=30)

    @field_validator("kill_switch_token")
    @classmethod
    def _token_length(cls, v: Optional[str]) -> Optional[str]:
        """Enforce a minimum of 32 characters to prevent weak tokens (RISK-03)."""
        if v is not None and len(v) < 32:
            raise ValueError("kill_switch_token must be at least 32 characters")
        return v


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

    # --- Nested agent settings (Phase 3: AGENT-01, D-01, D-06, D-07) ---
    agent: AgentSettings = Field(default_factory=AgentSettings)

    # --- Nested observability settings (Phase 4: OBS-01, OBS-03) ---
    observability: ObservabilitySettings = Field(default_factory=ObservabilitySettings)

    # --- Nested live broker settings (Phase 5: RISK-03, D-01, D-06, D-07, D-08, D-14) ---
    live_broker: LiveBrokerSettings = Field(default_factory=LiveBrokerSettings)

    # --- Execution mode (Phase 5: D-01) ---
    # WR-04: Literal constraint rejects typos (e.g. "liv") at startup with a clear error
    # rather than silently falling through to paper mode and discarding live signals.
    execution_mode: Literal["paper", "live"] = Field(
        default="paper",
        description="paper | live — selects broker at startup, no code change needed (D-01)",
    )

    # --- Multi-agent config (Phase 6: AGENT-03, D-09, D-10, D-11) ---
    # Path to agents TOML config file. If absent, TradingPipeline falls back
    # to single-agent mode from existing AgentSettings (D-11).
    # Set AGENTS_CONFIG_PATH in .env to override.
    # Flat field — no nested delimiter; env var name is AGENTS_CONFIG_PATH.
    agents_config_path: str = Field(
        default="agents.toml",
        description=(
            "agents_config_path: Path to agents TOML config file. If absent, harness falls back to "
            "single-agent mode from existing AgentSettings (D-11). "
            "Set AGENTS_CONFIG_PATH in .env to override."
        ),
    )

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
