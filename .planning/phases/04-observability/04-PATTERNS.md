# Phase 4: Observability - Pattern Map

**Mapped:** 2026-05-03
**Files analyzed:** 9 (6 production + 3 test)
**Analogs found:** 8 / 9

---

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match Quality |
|---|---|---|---|---|
| `src/trading_harness/config/settings.py` | config | request-response | `src/trading_harness/config/settings.py` (same file, extend) | exact |
| `src/trading_harness/agents/loop.py` | service | event-driven | `src/trading_harness/agents/loop.py` (same file, modify) | exact |
| `src/trading_harness/observability/__init__.py` | config | — | `src/trading_harness/agents/__init__.py` | exact |
| `src/trading_harness/observability/query.py` | service | CRUD | `src/trading_harness/agents/logger.py` | role-match |
| `src/trading_harness/cli/__init__.py` | config | — | `src/trading_harness/agents/__init__.py` | exact |
| `src/trading_harness/cli/__main__.py` | utility | request-response | none — no CLI entry point exists yet | no analog |
| `tests/observability/__init__.py` | config | — | `tests/agents/__init__.py` | exact |
| `tests/observability/test_query_engine.py` | test | CRUD | `tests/agents/test_decision_logger.py` | exact |
| `tests/cli/test_cli_decisions.py` | test | request-response | `tests/agents/test_agent_loop.py` | role-match |
| `.env.example` | config | — | `.env.example` (same file, extend) | exact |

---

## Pattern Assignments

### `src/trading_harness/config/settings.py` — ADD `ObservabilitySettings` (config, BaseSettings sub-model)

**Analog:** Same file (`src/trading_harness/config/settings.py`)

**Existing sub-model pattern to copy** (lines 86–118, `AgentSettings`):

```python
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
    # ... more fields
```

**Optional secrets pattern** (lines 151–158, root `Settings` for optional API keys):

```python
alpaca_api_key: Optional[str] = Field(
    default=None,
    description="Alpaca API key. Required for Phase 5 live equities trading.",
)
```

**Root nested-field registration pattern** (lines 161–167):

```python
# --- Nested risk settings ---
risk: RiskSettings = Field(default_factory=RiskSettings)

# --- Nested indicator settings (Phase 2: DATA-03) ---
indicators: IndicatorSettings = Field(default_factory=IndicatorSettings)

# --- Nested agent settings (Phase 3: AGENT-01, D-01, D-06, D-07) ---
agent: AgentSettings = Field(default_factory=AgentSettings)
```

**New class to add** (following the exact same structure):

```python
class ObservabilitySettings(BaseSettings):
    """Langfuse Cloud configuration (D-02, Phase 4).

    Override via .env:
        OBSERVABILITY__LANGFUSE_PUBLIC_KEY=pk-lf-...
        OBSERVABILITY__LANGFUSE_SECRET_KEY=sk-lf-...
        OBSERVABILITY__LANGFUSE_HOST=https://cloud.langfuse.com

    Security (INFRA-04): Keys are Optional[str] with default=None — never hardcoded.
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
```

Add to root `Settings` class after `agent: AgentSettings` (line 167):

```python
# --- Nested observability settings (Phase 4: OBS-01, OBS-02, OBS-03) ---
observability: ObservabilitySettings = Field(default_factory=ObservabilitySettings)
```

**Imports already present** (lines 14–18) — no new imports needed:

```python
from typing import Optional
from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict
```

---

### `src/trading_harness/agents/loop.py` — MODIFY `_decide()` and `stop()` (service, event-driven)

**Analog:** Same file (`src/trading_harness/agents/loop.py`)

**Existing `_decide()` method to modify** (lines 116–169):

The current call to `graph.ainvoke` at line 133:

```python
final_state = await self._graph.ainvoke(initial_state)
```

becomes:

```python
# Phase 4: Create per-cycle Langfuse handler (D-03)
langfuse_handler = CallbackHandler() if self._settings.observability.enabled else None
invoke_config = {"callbacks": [langfuse_handler]} if langfuse_handler else {}

final_state = await self._graph.ainvoke(initial_state, config=invoke_config)
```

**Existing `stop()` to extend** (lines 105–107):

```python
async def stop(self) -> None:
    """Close DecisionLogger SQLite connection."""
    await self._logger_db.stop()
```

becomes:

```python
async def stop(self) -> None:
    """Close DecisionLogger SQLite connection and flush Langfuse queue."""
    await self._logger_db.stop()
    # Phase 4: flush Langfuse background queue before process exit (Pitfall 2)
    if self._settings.observability.enabled:
        from langfuse import get_client
        get_client().shutdown()
```

**`__init__()` addition** — initialize Langfuse singleton once (after line 90, inside `__init__`):

```python
# Phase 4: Initialize Langfuse singleton (D-03) — reads keys from settings
if settings.observability.enabled and settings.observability.langfuse_public_key:
    from langfuse import Langfuse
    Langfuse(
        public_key=settings.observability.langfuse_public_key,
        secret_key=settings.observability.langfuse_secret_key,
        host=settings.observability.langfuse_host,
    )
else:
    logger.info("langfuse_tracing_disabled")
```

**New imports to add** (top of file, after existing imports at lines 19–34):

```python
from langfuse.langchain import CallbackHandler  # v3 import path — NOT langfuse.callback
```

**Existing structlog pattern** (line 35) — follow exactly:

```python
logger = structlog.get_logger(__name__)
```

**Existing exception isolation pattern** (lines 135–147) — do NOT change this block:

```python
except Exception as exc:
    # T-03-18: exception isolation — never crash the bus consumer
    logger.error("agent_cycle_failed", symbol=symbol, exc_info=True)
    final_state = {
        "symbol": symbol,
        "snapshot": snapshot,
        ...
    }
```

---

### `src/trading_harness/observability/query.py` — CREATE (service, CRUD)

**Analog:** `src/trading_harness/agents/logger.py`

**Imports pattern** (from logger.py, lines 1–26):

```python
"""QueryEngine — async read interface for the decisions SQLite table (Phase 4, D-05)."""
from __future__ import annotations

from typing import Optional

import aiosqlite
import structlog

logger = structlog.get_logger(__name__)
```

**Lifecycle pattern** (logger.py lines 121–132, `start()` / `stop()`):

```python
async def start(self) -> None:
    """Open persistent connection ..."""
    self._conn = await aiosqlite.connect(target)
    ...

async def stop(self) -> None:
    """Close the connection. Idempotent — safe to call multiple times."""
    if self._conn is not None:
        await self._conn.close()
        self._conn = None
        logger.info("decision_logger_stopped")
```

**aiosqlite parameterized query pattern** (logger.py lines 143–160):

```python
await self._conn.execute(
    """INSERT INTO decisions
       (ts, symbol, ...) VALUES (?, ?, ...)""",
    (row.ts.isoformat(), row.symbol, ...),
)
await self._conn.commit()
```

**`QueryEngine` class to create** — follows the lifecycle pattern above:

```python
class QueryEngine:
    """Async read interface for the decisions SQLite table (Phase 4, D-05)."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._conn: Optional[aiosqlite.Connection] = None

    async def start(self) -> None:
        """Open persistent read connection (WAL allows concurrent readers)."""
        self._conn = await aiosqlite.connect(self._db_path)
        self._conn.row_factory = aiosqlite.Row
        logger.info("query_engine_started", db_path=self._db_path)

    async def stop(self) -> None:
        """Close the connection. Idempotent."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
            logger.info("query_engine_stopped")
```

**Filter query pattern** (parameterized WHERE clauses — security V5):

```python
async def list_decisions(
    self,
    agent_id: str | None = None,
    symbol: str | None = None,
    from_dt: str | None = None,
    to_dt: str | None = None,
    limit: int = 20,
) -> list[aiosqlite.Row]:
    clauses, params = [], []
    if agent_id:
        clauses.append("agent_id = ?"); params.append(agent_id)
    if symbol:
        clauses.append("symbol = ?"); params.append(symbol)
    if from_dt:
        clauses.append("ts >= ?"); params.append(from_dt)
    if to_dt:
        clauses.append("ts <= ?"); params.append(to_dt)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = f"SELECT * FROM decisions {where} ORDER BY ts DESC LIMIT ?"
    params.append(limit)
    async with self._conn.execute(sql, params) as cursor:
        return await cursor.fetchall()
```

**Snapshot key names** (verified from `snapshot.py` lines 56–64) — for use in replay renderer:

```
snapshot dict keys: "symbol", "available_bars", "context_bars_target", "warmup", "indicators", "news"
```

- "Market Snapshot" section: `snapshot["indicators"]` (list of bar dicts with ts + values)
- "Indicators" section: same `snapshot["indicators"]` list OR render separately from `snapshot["news"]`
- Note: there is no separate `snapshot["bars"]` key. The RESEARCH.md Pattern 8 example uses `snapshot.get("bars", [])` which will return `[]`. Use `snapshot["indicators"]` for the "Market Snapshot" bars panel.

---

### `src/trading_harness/cli/__init__.py` — CREATE (package marker)

**Analog:** `src/trading_harness/agents/__init__.py` (empty package marker)

```python
"""Trading harness CLI entry points (Phase 4)."""
```

---

### `src/trading_harness/cli/__main__.py` — CREATE (utility, request-response)

**No direct analog in codebase** — no CLI entry point exists yet. Use RESEARCH.md Pattern 5 directly.

**structlog pattern** (used by all modules — from loop.py line 35):

```python
import structlog
logger = structlog.get_logger(__name__)
```

**asyncio.run() entry point pattern** — use stdlib; matches pytest-asyncio note from RESEARCH.md (Pitfall 6):

```python
def main():
    parser = build_parser()
    args = parser.parse_args()
    asyncio.run(args.func(args))

if __name__ == "__main__":
    main()
```

**Input validation pattern** (security V5 — `--from`/`--to` dates):

```python
# Parse and validate ISO date before passing to SQL
from datetime import datetime
try:
    from_dt = datetime.fromisoformat(args.from_dt).isoformat() if args.from_dt else None
except ValueError:
    parser.error(f"--from: invalid ISO datetime '{args.from_dt}'")
```

**rich rendering** — no analog in codebase; use RESEARCH.md Patterns 7 and 8 directly.

---

### `tests/observability/__init__.py` — CREATE (test package marker)

**Analog:** `tests/agents/__init__.py` (empty)

Empty file — just `__init__.py` with no content.

---

### `tests/observability/test_query_engine.py` — CREATE (test, CRUD)

**Analog:** `tests/agents/test_decision_logger.py`

**Test file header pattern** (logger test lines 1–12):

```python
"""Phase 4 tests for QueryEngine — async read interface for decisions SQLite table.

Tests cover:
- start() opens connection and sets row_factory
- list_decisions() returns all rows without filters
- list_decisions() filters by agent_id, symbol, from_dt, to_dt, limit
- get_decision() returns correct row by id
- get_decision() returns None for missing id
- stop() is idempotent
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json

import aiosqlite
import pytest

from trading_harness.observability.query import QueryEngine
```

**In-memory SQLite fixture pattern** (logger test lines 108–121):

```python
@pytest.mark.asyncio
async def test_write_persists_row() -> None:
    logger = DecisionLogger(":memory:")
    await logger.start()
    try:
        ...
    finally:
        await logger.stop()
```

**For QueryEngine tests**, seed a `:memory:` DB with the decisions schema (copy `CREATE_TABLE_SQL` from logger.py lines 32–45), insert rows via direct `aiosqlite` calls, then assert `QueryEngine.list_decisions()` returns expected rows.

**`_make_row()` helper pattern** (logger test lines 52–69):

```python
def _make_row(...) -> DecisionRow:
    return DecisionRow(
        ts=datetime(2024, 1, 1, tzinfo=timezone.utc),
        symbol="BTC/USDT",
        agent_id="test-agent",
        snapshot={"indicators": [...], "news": []},
        prompt="What should I trade?",
        llm_response='{"direction": "BUY", "size": 0.1}',
        ...
    )
```

**`monkeypatch.chdir()` pattern** (logger test line 82) — only needed for path-validation tests, not for `:memory:` tests.

**`assert` style** (logger test lines 97–100, 118–119):

```python
assert result is not None
assert result[0].lower() == "wal"
# count-based assertions:
assert result[0] == 1
```

---

### `tests/cli/test_cli_decisions.py` — CREATE (test, request-response)

**Analog:** `tests/agents/test_agent_loop.py` (async test + mock pattern)

**AsyncMock/MagicMock import pattern** (agent loop test lines 1–11):

```python
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
```

**Test invocation pattern** (agent loop test lines 129–137):

```python
async def test_agent_loop_subscribes_before_bus_start(bus, sim_clock):
    """AgentLoop registers subscribers at construction time (Pitfall 5)."""
    loop, _ = await _build_agent_loop(bus, sim_clock)
    ...
    assert IndicatorEvent in bus._subscribers
```

**For CLI tests** — call command functions directly as coroutines (not via `asyncio.run()` — Pitfall 6):

```python
async def test_list_filter_by_symbol(tmp_path, monkeypatch):
    """decisions list --symbol BTC/USDT returns only matching rows."""
    # Seed in-memory DB, build args SimpleNamespace, await cmd_list(args) directly
    args = SimpleNamespace(symbol="BTC/USDT", agent=None, from_dt=None, to_dt=None, limit=20)
    # Patch QueryEngine db_path to point at seeded test DB
    await cmd_list(args)
    # Capture stdout via capsys or rich Console(file=...) injection
```

**`mock_env` fixture** (conftest.py lines 41–56) — extend it in `conftest.py` (not repeat it in test file). The Phase 4 addition needed there:

```python
# Phase 4: Disable Langfuse network calls in tests
monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
```

---

### `.env.example` — MODIFY (config)

**Analog:** Same file. Existing phase section delimiter pattern (`.env.example` lines 24–36):

```bash
# ============================================================
# Phase 3: LLM Agent keys (INFRA-04: keys in env only — never in code)
# ============================================================

# LLM provider API keys (loaded directly by langchain-anthropic / langchain-openai)
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
```

**New block to append** (following exact same format):

```bash
# ============================================================
# Phase 4: Langfuse Observability (INFRA-04: keys in env only)
# ============================================================
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
# LANGFUSE_HOST=https://cloud.langfuse.com   # EU (default)
# LANGFUSE_HOST=https://us.cloud.langfuse.com  # US region
# OBSERVABILITY__ENABLED=true
```

---

## Shared Patterns

### Lifecycle (start/stop)
**Source:** `src/trading_harness/agents/logger.py` lines 121–167
**Apply to:** `QueryEngine` in `observability/query.py`

```python
async def start(self) -> None:
    self._conn = await aiosqlite.connect(target)
    ...

async def stop(self) -> None:
    if self._conn is not None:
        await self._conn.close()
        self._conn = None
        logger.info("..._stopped")
```

### structlog Usage
**Source:** All existing modules (`agents/loop.py` line 35, `agents/logger.py` line 26)
**Apply to:** `observability/query.py`, `cli/__main__.py`

```python
import structlog
logger = structlog.get_logger(__name__)
```

### aiosqlite Parameterized Queries (Security V5)
**Source:** `src/trading_harness/agents/logger.py` lines 143–160
**Apply to:** `observability/query.py` — all WHERE clauses MUST use `?` placeholders, never f-string interpolation.

```python
async with self._conn.execute(sql, params) as cursor:
    return await cursor.fetchall()
```

### BaseSettings Sub-model Pattern
**Source:** `src/trading_harness/config/settings.py` lines 21–118
**Apply to:** `ObservabilitySettings` in `settings.py`

```python
class XxxSettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")
    field_name: type = Field(default=..., description="...")
```

### Optional[str] for API Keys (INFRA-04)
**Source:** `src/trading_harness/config/settings.py` lines 151–158
**Apply to:** `langfuse_public_key`, `langfuse_secret_key` in `ObservabilitySettings`

```python
field_name: Optional[str] = Field(
    default=None,
    description="...(INFRA-04: env only)",
)
```

### pytest-asyncio Test Structure
**Source:** `tests/agents/test_decision_logger.py` lines 76–101
**Apply to:** All tests in `tests/observability/` and `tests/cli/`

```python
@pytest.mark.asyncio
async def test_something(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # use :memory: for fast tests, tmp_path for path tests
    engine = QueryEngine(":memory:")
    await engine.start()
    try:
        ...
    finally:
        await engine.stop()
```

Note: `asyncio_mode = "auto"` is already configured in `pyproject.toml` line 40, so `@pytest.mark.asyncio` decorator is optional but conventionally included in this codebase.

### `mock_env` Fixture Extension
**Source:** `tests/conftest.py` lines 41–56
**Apply to:** `tests/conftest.py` (extend existing fixture, not duplicate)

Add inside the existing `mock_env` fixture body:
```python
monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
```

---

## Snapshot Key Map (Verified)

From reading `src/trading_harness/agents/snapshot.py` lines 56–64, the actual `snapshot` dict keys are:

| Key | Type | D-09 Section |
|---|---|---|
| `"symbol"` | str | context |
| `"available_bars"` | int | context |
| `"context_bars_target"` | int | context |
| `"warmup"` | bool | context |
| `"indicators"` | list[dict] | "Market Snapshot" AND "Indicators" |
| `"news"` | list[dict] | part of "Market Snapshot" |

**Important:** There is NO `"bars"` key. The RESEARCH.md Pattern 8 reference to `snapshot.get("bars", [])` will return `[]`. The correct key for bar data is `"indicators"`. The `show` renderer should use:
- "Market Snapshot" panel → `snapshot["indicators"]` (the OHLCV-equivalent indicator bars)
- "Indicators" panel → `snapshot["indicators"]` with indicator values (sma, rsi, vwap per bar)
- These share the same source list; render as one block or split by column if desired.

---

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| `src/trading_harness/cli/__main__.py` | utility | request-response | No CLI entry point exists in codebase. Use RESEARCH.md Patterns 5, 7, 8 directly. argparse stdlib + asyncio.run() + rich Console. |

---

## Metadata

**Analog search scope:** `src/trading_harness/`, `tests/`
**Files read:** 12 source + test files
**Pattern extraction date:** 2026-05-03
