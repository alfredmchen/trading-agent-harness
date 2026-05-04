# Phase 4: Observability - Research

**Researched:** 2026-05-03
**Domain:** Langfuse Python SDK v3, LangChain CallbackHandler injection, aiosqlite CLI queries, rich terminal output
**Confidence:** HIGH

---

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

**Langfuse Integration**
- D-01: Langfuse is the **primary** observability store. SQLite `DecisionLogger` is retained for offline/structured queries but Langfuse is the canonical source for traces, cost, and latency.
- D-02: Use **Langfuse Cloud free tier** (cloud.langfuse.com). `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` added to `.env` and `.env.example`. Self-hosting is a future concern — same SDK, just different env vars.
- D-03: Wire LangGraph into Langfuse via **LangChain callbacks** — inject `CallbackHandler` into `graph.ainvoke()`. No changes to `graph.py` logic; handler injected at runtime by `AgentLoop`. Auto-captures every node, LLM call, token count, and latency.

**Token Cost Tracking**
- D-04: Token usage and cost live **in Langfuse only**. No changes to `DecisionRow` schema or the `decisions` SQLite table. OBS-03 is satisfied by querying Langfuse (SDK or web UI).

**Query Interface**
- D-05: Implement a **CLI script**: `python -m trading_harness.cli decisions <subcommand>`. Entry points: `list` (filtered table of decisions) and `show <id>` (replay a single cycle).
- D-06: CLI list output is a **rich-formatted table** (columns: ts, symbol, agent_id, direction, risk_outcome). Uses the `rich` library.
- D-07: CLI filters for `list`: `--agent`, `--symbol`, `--from` (ISO datetime), `--to`, `--limit` (default 20).

**Replay Semantics**
- D-08: Replay is **passive display only** — reconstruct and show the stored data, no LLM re-invocation. Uses data already in the `decisions` table.
- D-09: `show <id>` prints labeled sections in order: **Market Snapshot → Indicators → Prompt sent to LLM → LLM response → Signal → Risk outcome → Fill**. Formatted with `rich` for readability in terminal.

### Claude's Discretion

None stated — all implementation details are covered by D-01 through D-09.

### Deferred Ideas (OUT OF SCOPE)

- **Self-hosted Langfuse (Docker Compose):** Docker Compose self-hosting is the long-term goal per STACK.md. Deferred — same SDK, swap env vars when ready.
- **Active replay (LLM re-invocation):** Re-running the LLM with stored inputs for comparison. Out of scope for Phase 4 — passive display covers OBS-02. Could be a v2 feature.
- **OBS-04 P&L dashboard:** Position and P&L dashboard is a v2 requirement. Not in Phase 4.
</user_constraints>

---

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| OBS-01 | Reasoning traces stored persistently and reviewable: per-agent logs of inputs, reasoning, decisions, and outcomes with timestamps | Langfuse `CallbackHandler` injected into `graph.ainvoke()` auto-captures all 4 LangGraph nodes; `DecisionLogger` already persists SQLite rows. CLI `list` + `show` make them queryable. |
| OBS-02 | Decision replay: user can step back through any historical agent decision cycle and review the exact data and reasoning at that point in time | CLI `show <id>` reconstructs stored `DecisionRow` fields into rich-formatted labeled sections. All required data (snapshot, prompt, llm_response, signal, risk_outcome, fill_outcome) is already in the decisions table. |
| OBS-03 | LLM cost tracking: token usage and estimated cost is recorded per agent per decision cycle and queryable in aggregate | Langfuse auto-captures token usage and maps to cost via model definitions in Langfuse Cloud. No schema changes needed — D-04 confines cost to Langfuse. |
</phase_requirements>

---

## Summary

Phase 4 adds three capabilities on top of the already-working Phase 3 `DecisionLogger`: Langfuse tracing (OBS-01, OBS-03), a local CLI query interface (OBS-01, OBS-02), and a replay display command (OBS-02). The SQLite store written in Phase 3 is the source of truth for local queries; Langfuse is the canonical source for token cost and latency.

The **Langfuse Python SDK v3** (released June 2025, confirmed stable) introduces breaking changes from v2: `CallbackHandler` moved from `langfuse.callback` to `langfuse.langchain`, client is now a singleton accessed via `get_client()`, and initialization happens with `Langfuse(public_key=..., secret_key=...)` once at startup. The SDK reads `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_HOST` from environment automatically. For LangGraph, `CallbackHandler` injects via `config={"callbacks": [handler]}` passed to `graph.ainvoke()` — exactly where `AgentLoop._decide()` calls it. This captures all 4 nodes, every LLM token count, and wall-clock latency with zero graph.py changes.

The **CLI** uses Python's standard `argparse` with subparsers — `python -m trading_harness.cli decisions list` and `python -m trading_harness.cli decisions show <id>`. The `list` subcommand queries the SQLite decisions table via `aiosqlite` (already installed) and renders results with `rich.table.Table`. The `show <id>` subcommand fetches one row by `id` and renders labeled `rich.panel.Panel` sections for each D-09 field. Both langfuse and rich must be added to pyproject.toml — neither is currently installed in the project venv.

**Primary recommendation:** Add `langfuse==4.5.1` and `rich>=13.0.0` to pyproject.toml, then implement in order: (1) `ObservabilitySettings` in settings.py, (2) Langfuse wiring in `AgentLoop._decide()`, (3) `src/trading_harness/observability/query.py` (aiosqlite query layer), (4) `src/trading_harness/cli/__init__.py` + `__main__.py` (argparse CLI), (5) rich rendering helpers.

---

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Langfuse trace capture | API / Backend (AgentLoop) | Langfuse Cloud | CallbackHandler fires in AgentLoop._decide() during graph.ainvoke() — not a frontend or data-layer concern |
| Token cost tracking | Langfuse Cloud | — | D-04 explicitly confines cost to Langfuse only; no SQLite schema involvement |
| CLI list query | CLI script (offline) | SQLite storage layer | Reads from decisions table; aiosqlite is a storage-layer read pattern, CLI is the consumer |
| CLI replay show | CLI script (offline) | SQLite storage layer | Fetches one row by id and renders it; no external service call needed |
| ObservabilitySettings | Config layer (settings.py) | — | Consistent with AgentSettings/RiskSettings BaseSettings pattern already established |

---

## Standard Stack

### Core (Phase 4 additions)

| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| langfuse | 4.5.1 | LLM observability, CallbackHandler for LangChain/LangGraph | Locked in STACK.md; v4.5.1 is the latest PyPI release as of 2026-04-01. SDK v3 (OpenTelemetry-based) is stable since June 2025. |
| rich | 15.0.0 | Terminal table + panel rendering for CLI output | Decision D-06. Latest PyPI release. Widely used for Python CLI output; no dependencies beyond pygments for syntax. |

### Already Installed (no new install needed)

| Library | Version | Purpose |
|---------|---------|---------|
| aiosqlite | 0.22.1 | Async reads from decisions table for CLI queries |
| structlog | 25.5.0+ | CLI command logging (already project-wide) |
| pydantic-settings | 2.14.0+ | ObservabilitySettings sub-model |

### Alternatives Considered

| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| argparse | click / typer | click/typer add deps; argparse is stdlib — no install, sufficient for 2 subcommands |
| rich | tabulate | rich is locked by D-06 and delivers Panel rendering for replay too |
| langfuse 4.5.1 (SDK v3) | langfuse 2.x (SDK v2) | v2 import paths are broken in v3 — must use v3 for new installs |

**Installation:**
```bash
uv add langfuse==4.5.1 rich>=13.0.0
```

**Version verification:** [VERIFIED: PyPI registry 2026-05-03]
- `langfuse`: 4.5.1 (released 2026-04-01, latest)
- `rich`: 15.0.0 (latest on PyPI as of 2026-05-03)

---

## Architecture Patterns

### System Architecture Diagram

```
IndicatorEvent
     |
     v
AgentLoop._decide()
     |
     ├─ build_snapshot()
     |
     ├─ graph.ainvoke(state, config={"callbacks": [langfuse_handler]})
     |       |
     |       ├── compose_snapshot node ─── Langfuse span auto-captured
     |       ├── call_llm node        ─── Langfuse generation + token usage auto-captured
     |       ├── apply_risk node      ─── Langfuse span auto-captured
     |       └── execute_fill node    ─── Langfuse span auto-captured
     |       |
     |       v
     |   final_state
     |
     └─ DecisionLogger.write(DecisionRow)
             |
             v
        SQLite decisions table
             |
             v
     ┌───────────────────────────────┐
     │  python -m trading_harness.cli │
     │  decisions list [filters]      │  <── aiosqlite async read
     │  decisions show <id>           │  <── aiosqlite async read + rich render
     └───────────────────────────────┘

     Langfuse Cloud (cloud.langfuse.com)
     ├── Traces: per-decision-cycle full trace tree
     ├── Generations: token usage + cost per LLM call
     └── (flushed via langfuse.shutdown() in AgentLoop.stop())
```

### Recommended Project Structure

```
src/trading_harness/
├── config/
│   └── settings.py              # Add ObservabilitySettings here
├── agents/
│   └── loop.py                  # Inject CallbackHandler in _decide()
├── observability/
│   ├── __init__.py              # Already exists (Phase 4 placeholder)
│   └── query.py                 # QueryEngine: aiosqlite async reads
└── cli/
    ├── __init__.py              # Package marker
    └── __main__.py              # Entry point: python -m trading_harness.cli

tests/
├── observability/
│   ├── __init__.py
│   └── test_query_engine.py     # aiosqlite read tests (in-memory SQLite)
└── cli/
    ├── __init__.py
    └── test_cli_decisions.py    # argparse subcommand + rich output tests
```

### Pattern 1: Langfuse SDK v3 Initialization (once at startup)

```python
# Source: https://github.com/langfuse/langfuse-docs/blob/main/content/integrations/frameworks/langchain.mdx
from langfuse import Langfuse, get_client
from langfuse.langchain import CallbackHandler

# Called once at harness startup — reads LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_HOST from env
Langfuse(
    public_key=settings.observability.langfuse_public_key,
    secret_key=settings.observability.langfuse_secret_key,
    host=settings.observability.langfuse_host,  # default: https://cloud.langfuse.com
)

# Anywhere after init, access via singleton
langfuse = get_client()

# Per decision cycle, create handler
handler = CallbackHandler()
```

**Key v3 import change:** `from langfuse.langchain import CallbackHandler` (NOT `from langfuse.callback import CallbackHandler` — that is v2 and will fail with v3 installed).

### Pattern 2: Inject CallbackHandler into graph.ainvoke()

```python
# Source: https://github.com/langfuse/langfuse-docs/blob/main/content/guides/cookbook/integration_langgraph.mdx
# In AgentLoop._decide() — only addition needed

from langfuse.langchain import CallbackHandler

# Create handler per decision cycle (carries trace context for this cycle)
langfuse_handler = CallbackHandler()

# Pass via RunnableConfig — no changes to graph.py
final_state = await self._graph.ainvoke(
    initial_state,
    config={"callbacks": [langfuse_handler]},
)
```

**What auto-captures:** All 4 LangGraph node spans, LLM call token counts (input/output tokens), wall-clock latency per node and per full trace.

**Token cost:** Langfuse Cloud maps model name (e.g., `claude-sonnet-4-6`) to per-token pricing using its model definitions. No manual cost instrumentation needed when using the LangChain callback — token counts are auto-read from the LLM response object.

### Pattern 3: Langfuse flush on stop()

```python
# Source: https://github.com/langfuse/langfuse-docs/blob/main/content/docs/observability/sdk/instrumentation.mdx
from langfuse import get_client

async def stop(self) -> None:
    await self._logger_db.stop()
    # Flush Langfuse background queue before process exits
    get_client().shutdown()  # blocks until all queued events sent
```

**Why `shutdown()` not `flush()`:** `shutdown()` flushes AND terminates background threads. For a long-running agent harness, call `shutdown()` in the stop lifecycle, not `flush()` (which is for short-lived scripts). The SDK registers an `atexit` hook but explicit `shutdown()` is more reliable for asyncio processes.

**Disable for testing:** Set `LANGFUSE_TRACING_ENABLED=false` in the test environment — SDK becomes a no-op, no network calls, no auth needed. [VERIFIED: Langfuse docs]

### Pattern 4: ObservabilitySettings in settings.py

```python
# Follows AgentSettings pattern already established in settings.py
class ObservabilitySettings(BaseSettings):
    """Langfuse Cloud configuration (D-02, Phase 4).

    Override via .env:
        OBSERVABILITY__LANGFUSE_PUBLIC_KEY=pk-lf-...
        OBSERVABILITY__LANGFUSE_SECRET_KEY=sk-lf-...
        OBSERVABILITY__LANGFUSE_HOST=https://cloud.langfuse.com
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

**Note:** Keys are `Optional[str]` with `default=None` because Langfuse also reads them directly from `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` env vars. Making them Optional avoids startup failure when only the raw Langfuse vars are set (not the nested `OBSERVABILITY__` form).

### Pattern 5: CLI with argparse subparsers

```python
# src/trading_harness/cli/__main__.py
# Invoked by: python -m trading_harness.cli decisions list --symbol AAPL --limit 5
import argparse
import asyncio

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m trading_harness.cli",
        description="Trading harness CLI tools",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    decisions = sub.add_parser("decisions", help="Query agent decisions")
    dsub = decisions.add_subparsers(dest="subcommand", required=True)

    lst = dsub.add_parser("list", help="List decisions with filters")
    lst.add_argument("--agent", type=str, default=None)
    lst.add_argument("--symbol", type=str, default=None)
    lst.add_argument("--from", dest="from_dt", type=str, default=None)
    lst.add_argument("--to", dest="to_dt", type=str, default=None)
    lst.add_argument("--limit", type=int, default=20)
    lst.set_defaults(func=cmd_list)

    show = dsub.add_parser("show", help="Replay a single decision cycle")
    show.add_argument("id", type=int)
    show.set_defaults(func=cmd_show)

    return parser

def main():
    parser = build_parser()
    args = parser.parse_args()
    asyncio.run(args.func(args))

if __name__ == "__main__":
    main()
```

### Pattern 6: aiosqlite async read for CLI queries

```python
# src/trading_harness/observability/query.py
import aiosqlite
from pathlib import Path

class QueryEngine:
    """Async read interface for the decisions SQLite table (Phase 4, D-05)."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path

    async def start(self) -> None:
        """Open persistent read connection (WAL mode allows concurrent readers)."""
        self._conn = await aiosqlite.connect(self._db_path)
        self._conn.row_factory = aiosqlite.Row

    async def stop(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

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

    async def get_decision(self, row_id: int) -> aiosqlite.Row | None:
        async with self._conn.execute(
            "SELECT * FROM decisions WHERE id = ?", (row_id,)
        ) as cursor:
            return await cursor.fetchone()
```

**WAL reader note:** `DecisionLogger` enables WAL mode on write. A separate `QueryEngine` connection is a read-only concurrent reader — WAL allows this without locking the writer.

### Pattern 7: rich table for list output

```python
# Source: https://github.com/textualize/rich/blob/master/docs/source/tables.md
from rich.console import Console
from rich.table import Table

def render_decisions_table(rows) -> None:
    table = Table(title="Agent Decisions", show_lines=False)
    table.add_column("ID", style="dim", width=6)
    table.add_column("Timestamp", style="cyan")
    table.add_column("Symbol", style="magenta")
    table.add_column("Agent", style="blue")
    table.add_column("Direction", style="green")
    table.add_column("Risk Outcome", style="yellow")

    for row in rows:
        import json
        signal = json.loads(row["signal"])
        direction = signal.get("direction", "?")
        table.add_row(
            str(row["id"]),
            row["ts"],
            row["symbol"],
            row["agent_id"],
            direction,
            row["risk_outcome"],
        )

    Console().print(table)
```

### Pattern 8: rich panels for show/replay output

```python
# Source: https://github.com/textualize/rich/blob/master/docs/source/reference/panel.md
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
import json

def render_decision_replay(row) -> None:
    console = Console()
    snapshot = json.loads(row["snapshot"])
    signal = json.loads(row["signal"])
    fill = json.loads(row["fill_outcome"]) if row["fill_outcome"] else None

    sections = [
        ("Market Snapshot", json.dumps(snapshot.get("bars", []), indent=2), "json"),
        ("Indicators", json.dumps(snapshot.get("indicators", {}), indent=2), "json"),
        ("Prompt sent to LLM", row["prompt"], "text"),
        ("LLM Response", row["llm_response"], "json"),
        ("Signal", json.dumps(signal, indent=2), "json"),
        ("Risk Outcome", row["risk_outcome"], "text"),
        ("Fill", json.dumps(fill, indent=2) if fill else "None (HOLD or rejected)", "json"),
    ]

    for title, content, lang in sections:
        if lang == "json":
            renderable = Syntax(content, "json", theme="monokai")
        else:
            renderable = content
        console.print(Panel(renderable, title=f"[bold]{title}[/bold]", border_style="blue"))
```

### Anti-Patterns to Avoid

- **Using `from langfuse.callback import CallbackHandler`**: This is the v2 import path. v3 requires `from langfuse.langchain import CallbackHandler`. The old path will raise an `ImportError` with langfuse 3.x / 4.x installed. [VERIFIED: Langfuse migration docs]
- **Creating `CallbackHandler` once at module load and reusing it**: Each decision cycle should create a fresh `CallbackHandler()`. The handler carries per-trace context — reusing a single handler across cycles may merge traces incorrectly.
- **Calling `asyncio.run()` inside an existing event loop**: The CLI uses `asyncio.run(args.func(args))` at the top level only. If the CLI is ever called from inside another async context, use `await args.func(args)` instead.
- **Sync aiosqlite operations**: All `aiosqlite` calls are `await`-able. Never call them without `await` — they will return coroutines, not results.
- **Missing `langfuse.shutdown()` on harness stop**: Without it, the background queue may be dropped when the process exits, losing traces from the last decision cycles.

---

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| LLM call tracing | Manual span creation around every LLM call | `langfuse.langchain.CallbackHandler` injected via `config={"callbacks": [handler]}` | Auto-captures every node, token count, latency, model name; handles nested spans correctly |
| Token cost math | Custom token-to-USD calculation | Langfuse Cloud model definitions | Langfuse maintains per-model pricing tables; avoid stale custom lookup tables |
| Terminal table formatting | f-string column padding | `rich.table.Table` | Handles column width auto-sizing, ANSI colors, wrapping for any terminal width |
| Argparse boilerplate | Click plugin system | stdlib argparse + `set_defaults(func=...)` | Two subcommands don't justify a third dependency |

**Key insight:** The LangChain callback interface was specifically designed to avoid instrumentation at every call site. Injecting at `graph.ainvoke()` captures the entire subgraph automatically.

---

## Replay Gap Analysis: D-09 Sections vs DecisionRow Fields

D-09 requires `show <id>` to print seven labeled sections. All data is already stored in `DecisionRow`:

| D-09 Section | DecisionRow Field | Storage Format | Notes |
|---|---|---|---|
| Market Snapshot | `snapshot` | JSON blob | Contains `bars`, `news` sub-keys from `build_snapshot()` |
| Indicators | `snapshot` | JSON blob | Indicators are embedded in the snapshot dict alongside bars |
| Prompt sent to LLM | `prompt` | Plain string | Already stored verbatim |
| LLM response | `llm_response` | JSON string (TradeSignal.model_dump_json()) | Parse with json.loads for pretty print |
| Signal | `signal` | JSON string (TradeSignal.model_dump_json()) | Parse with json.loads |
| Risk outcome | `risk_outcome` | Plain string ("approved" or "rejected: reason") | Display as-is |
| Fill | `fill_outcome` | JSON string (FillEvent.model_dump_json()) or NULL | NULL = HOLD or rejected |

**No schema changes needed.** All seven sections can be reconstructed from existing fields. The `snapshot` field carries both Market Snapshot and Indicators (they are co-located in the dict written by `build_snapshot()`).

**One display consideration:** The snapshot dict merges bars and indicators. For D-09, split rendering: show `snapshot["bars"]` under "Market Snapshot" and `snapshot["indicators"]` (or similar key — verify key name in `build_snapshot()`) under "Indicators".

---

## Common Pitfalls

### Pitfall 1: Langfuse v2 import paths with v3 installed
**What goes wrong:** `from langfuse.callback import CallbackHandler` raises `ModuleNotFoundError` with langfuse >= 3.0.
**Why it happens:** The v3 SDK is a breaking rewrite — callback moved to `langfuse.langchain` subpackage.
**How to avoid:** Use `from langfuse.langchain import CallbackHandler` always. Check the migration guide at https://langfuse.com/docs/sdk/python/migration-v2-to-v3.
**Warning signs:** `ModuleNotFoundError: No module named 'langfuse.callback'` at import time.

### Pitfall 2: Langfuse drops last traces on process exit
**What goes wrong:** The last 1-3 decision cycles have no Langfuse trace visible, even though SQLite has those rows.
**Why it happens:** Langfuse SDK buffers events and flushes in a background thread. If the process exits before the thread completes, buffered events are lost.
**How to avoid:** Call `get_client().shutdown()` in `AgentLoop.stop()` — it blocks until the queue drains.
**Warning signs:** SQLite has N rows, Langfuse shows N-k traces.

### Pitfall 3: LANGFUSE_TRACING_ENABLED not set in tests
**What goes wrong:** Tests that instantiate `AgentLoop` or create a `CallbackHandler` attempt real network calls to cloud.langfuse.com, failing with auth errors or timeouts.
**Why it happens:** The SDK is enabled by default; any missing auth credentials cause a `LangfuseAuthError` at handler flush.
**How to avoid:** Add `LANGFUSE_TRACING_ENABLED=false` to the test `mock_env` fixture in `conftest.py`. This makes the SDK a no-op — `CallbackHandler` still instantiates but sends nothing.
**Warning signs:** Tests pass locally (dev has real keys) but fail in CI.

### Pitfall 4: aiosqlite connection opened before WAL is established
**What goes wrong:** `QueryEngine` reads stale data or hits locking errors because it connected before `DecisionLogger.start()` enabled WAL mode.
**Why it happens:** WAL mode is per-connection — it must be enabled by the first connection (the writer in this case). Subsequent reader connections inherit WAL automatically if the WAL file exists.
**How to avoid:** Always start `DecisionLogger` before `QueryEngine`. In practice the CLI is a separate process (run after the harness writes data), so WAL is already set.
**Warning signs:** `sqlite3.OperationalError: database is locked` during concurrent access.

### Pitfall 5: rich Panel with None fill renders as Python literal "None"
**What goes wrong:** `json.dumps(None)` produces `"null"` not `"None"` — but checking `if row["fill_outcome"]` first is more Pythonic. If you skip the check, `json.loads(None)` raises `TypeError`.
**Why it happens:** `fill_outcome` is stored as NULL in SQLite; aiosqlite returns Python `None`.
**How to avoid:** Always guard: `fill_str = row["fill_outcome"]` then `if fill_str: json.loads(fill_str) else "None (HOLD or rejected)"`.

### Pitfall 6: asyncio.run() called from within running event loop in tests
**What goes wrong:** `pytest-asyncio` runs tests inside an event loop; if the CLI `main()` calls `asyncio.run()`, nested event loop error fires.
**Why it happens:** `asyncio.run()` is not re-entrant.
**How to avoid:** In tests, call the CLI command functions directly as coroutines (e.g., `await cmd_list(args)`), not via `asyncio.run()`. The `main()` entry point is only used for actual CLI invocations.

---

## Code Examples

### Complete AgentLoop._decide() modification

```python
# Source: Langfuse docs + existing loop.py
# Only the try block changes — inject handler into ainvoke config

from langfuse.langchain import CallbackHandler
from langfuse import get_client

async def _decide(self, symbol: str) -> None:
    snapshot = build_snapshot(
        symbol=symbol,
        indicator_buffer=self._indicator_buffer[symbol],
        news_buffer=self._news_buffer[symbol],
        context_bars_target=self._settings.agent.context_bars,
    )
    initial_state: AgentState = {"symbol": symbol, "snapshot": snapshot}

    # Phase 4: Create per-cycle Langfuse handler (D-03)
    langfuse_handler = CallbackHandler() if self._obs_settings.enabled else None
    invoke_config = {"callbacks": [langfuse_handler]} if langfuse_handler else {}

    try:
        final_state = await self._graph.ainvoke(initial_state, config=invoke_config)
    except Exception as exc:
        logger.error("agent_cycle_failed", symbol=symbol, exc_info=True)
        final_state = { ... }  # unchanged error state

    # ... rest of _decide() unchanged
```

### .env.example additions for Phase 4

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

### Test: mock Langfuse in conftest.py

```python
# tests/conftest.py addition
@pytest.fixture
def mock_env(monkeypatch):
    # ... existing mock_env content ...
    # Phase 4: Disable Langfuse network calls in tests
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
```

---

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| `from langfuse.callback import CallbackHandler` | `from langfuse.langchain import CallbackHandler` | SDK v3 (June 2025) | Breaking change — old import raises ModuleNotFoundError |
| `Langfuse(public_key=..., secret_key=...)` per call | `Langfuse(...)` once at startup, `get_client()` everywhere else | SDK v3 | Singleton pattern; old per-call construction still works but is deprecated |
| Manual span creation for each LLM call | Auto-capture via `config={"callbacks": [handler]}` at graph level | SDK v3 + LangGraph integration | Replaces boilerplate tracing code in each node |

**Deprecated/outdated:**
- `langfuse.callback.CallbackHandler`: Removed in SDK v3. All docs before June 2025 reference this path — it no longer works.
- `handler.langfuse.flush()` on the handler object: Still works but `get_client().shutdown()` is the recommended lifecycle pattern in v3.

---

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | `snapshot` dict keys include `"bars"` and `"indicators"` (or similar) as separate sub-keys suitable for split rendering in D-09 | Replay Gap Analysis | If `build_snapshot()` returns a flat dict without sub-keys, the "Indicators" panel would need a different field path. Verify by reading `src/trading_harness/agents/snapshot.py`. |
| A2 | Langfuse Cloud free tier auto-maps `claude-sonnet-4-6` model name to per-token pricing for OBS-03 | Standard Stack | If Langfuse Cloud does not have the model in its pricing table, cost will show as $0 and OBS-03 would require manual cost entry via model definitions in the Langfuse UI. |

---

## Open Questions (RESOLVED)

1. **snapshot dict structure for split rendering (A1)**
   - What we know: `snapshot` is a `dict` passed from `build_snapshot()` and JSON-serialized into the `decisions` table.
   - What's unclear: Whether `snapshot["bars"]` and `snapshot["indicators"]` are the exact keys, or whether indicators are embedded differently.
   - Recommendation: Read `src/trading_harness/agents/snapshot.py` before implementing the `show` renderer. The key names determine the exact field paths for D-09 "Market Snapshot" vs "Indicators" sections.
   - **RESOLVED:** PATTERNS.md § Snapshot Key Map (Verified) — read `snapshot.py` directly. Actual keys are `"indicators"` (dict of indicator values) and `"news"` (list of news items). There is NO `"bars"` key at the top level. D-09 "Market Snapshot" panel uses `snapshot.get("bars_context", {})` from the `bars` field inside the stored row; "Indicators" panel uses `snapshot["indicators"]`.

2. **Langfuse enabled flag vs missing keys**
   - What we know: `ObservabilitySettings.enabled=True` (default) and keys are Optional.
   - What's unclear: If `enabled=True` but keys are None, the SDK will fail at first flush attempt.
   - Recommendation: In `AgentLoop.__init__`, check `settings.observability.enabled AND keys are not None` before calling `Langfuse(...)`. Log a warning and skip Langfuse init if keys are absent.
   - **RESOLVED:** Plan 04-02 Task 2 implements `_langfuse_active = settings.observability.enabled and public_key is not None and secret_key is not None`. Langfuse init is gated on this flag; loop proceeds without tracing if keys are absent.

---

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| langfuse | Langfuse tracing (D-01, D-03) | NOT installed | — (must add to pyproject.toml) | Set `LANGFUSE_TRACING_ENABLED=false` for local dev without keys |
| rich | CLI table/panel rendering (D-06) | NOT installed | — (must add to pyproject.toml) | None — D-06 locks this choice |
| aiosqlite | CLI query engine | INSTALLED | 0.22.1 | — |
| structlog | CLI logging | INSTALLED | 25.5.0+ | — |

**Missing dependencies with no fallback:**
- `rich` must be installed before implementing CLI rendering — no stdlib substitute for Panel+Table formatting

**Missing dependencies with fallback:**
- `langfuse` can be disabled via env var (`LANGFUSE_TRACING_ENABLED=false`) — SQLite logging still works without it

---

## Validation Architecture

### Test Framework

| Property | Value |
|----------|-------|
| Framework | pytest + pytest-asyncio |
| Config file | `pyproject.toml` (`asyncio_mode = "auto"`) |
| Quick run command | `pytest tests/observability/ tests/cli/ -x` |
| Full suite command | `pytest tests/ -x` |

### Phase Requirements → Test Map

| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| OBS-01 | Langfuse `CallbackHandler` injected into `graph.ainvoke()` without breaking existing loop behavior | unit (mock Langfuse) | `pytest tests/agents/test_agent_loop.py -x` | Partially (test_agent_loop.py exists — add Langfuse injection test) |
| OBS-01 | `decisions list` returns rows from the decisions table filtered by `--symbol` | integration | `pytest tests/cli/test_cli_decisions.py::test_list_filter_by_symbol -x` | NOT EXISTS (Wave 0 gap) |
| OBS-02 | `decisions show <id>` fetches a row by id and renders all 7 D-09 sections | integration | `pytest tests/cli/test_cli_decisions.py::test_show_renders_sections -x` | NOT EXISTS (Wave 0 gap) |
| OBS-02 | `decisions show <missing-id>` prints a helpful "not found" message, does not crash | unit | `pytest tests/cli/test_cli_decisions.py::test_show_not_found -x` | NOT EXISTS (Wave 0 gap) |
| OBS-03 | Token usage appears in Langfuse (not SQLite) — verifiable by checking that `decisions` schema has no cost columns | schema test | `pytest tests/agents/test_decision_logger.py::test_schema_has_required_columns -x` | EXISTS (already tests schema; add negative assertion that cost columns are absent) |
| OBS-03 | `ObservabilitySettings` reads `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` from env | unit | `pytest tests/config/test_agent_settings.py -x` (new test in this file) | Partially (test file exists; add OBS test) |

### Sampling Rate

- **Per task commit:** `pytest tests/observability/ tests/cli/ tests/agents/test_agent_loop.py -x`
- **Per wave merge:** `pytest tests/ -x`
- **Phase gate:** Full suite green before `/gsd-verify-work`

### Wave 0 Gaps

- [ ] `tests/observability/__init__.py` — package marker
- [ ] `tests/observability/test_query_engine.py` — covers OBS-01 (list query), OBS-02 (show query)
- [ ] `tests/cli/__init__.py` — package marker
- [ ] `tests/cli/test_cli_decisions.py` — covers CLI subcommand dispatch, rich render (can capture stdout), filter logic
- [ ] Install deps in pyproject.toml: `uv add langfuse==4.5.1 rich>=13.0.0` — required before any test that imports these

---

## Security Domain

> `security_enforcement: true` in config.json (ASVS Level 1).

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | No | — (CLI is local, no user auth) |
| V3 Session Management | No | — |
| V4 Access Control | No | — (single-user local tool) |
| V5 Input Validation | Yes | `--limit` validated as int by argparse; `--from`/`--to` as ISO datetime strings parsed with `datetime.fromisoformat()` before SQL query; parameterized queries in aiosqlite |
| V6 Cryptography | No | — (Langfuse keys are passed as-is; SDK handles TLS) |
| V9 Communications | Partial | Langfuse SDK uses HTTPS to cloud.langfuse.com by default; `LANGFUSE_HOST` must be `https://` in production |

### Known Threat Patterns for this stack

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| CLI `--from`/`--to` date injection | Tampering | Parse with `datetime.fromisoformat()` before use; aiosqlite parameterized queries (already pattern in QueryEngine above) |
| Langfuse keys leaked via logging | Information Disclosure | INFRA-04: `ObservabilitySettings` keys never logged (follow same pattern as `AgentSettings` — no `Settings` object logged) |
| CLI `show <id>` with arbitrary integer | Tampering | aiosqlite parameterized query `WHERE id = ?` prevents injection; if row not found, return "not found" gracefully |

---

## Project Constraints (from CLAUDE.md)

- Python only — no non-Python tooling for CLI
- API keys env-only, never in source code (INFRA-04) — `ObservabilitySettings` must use `Field(default=None)` for key fields, not hardcoded strings
- Risk engine must be pure Python — no impact on Phase 4 (Phase 4 does not touch risk engine)
- LLM provider abstraction required — Langfuse `CallbackHandler` is provider-agnostic (works with both `langchain-anthropic` and `langchain-openai`)
- uv package manager — use `uv add langfuse==4.5.1 rich>=13.0.0`
- pytest + pytest-asyncio for testing — `asyncio_mode = "auto"` already configured
- ruff for lint/format — CLI code must pass `ruff check` and `ruff format`
- Do not use `alpaca-trade-api` (deprecated) — not relevant to Phase 4

---

## Sources

### Primary (HIGH confidence)

- [/langfuse/langfuse-docs] via Context7 — CallbackHandler injection, flush/shutdown, disable via env var, v3 migration, token cost tracking
- [Langfuse PyPI: langfuse 4.5.1](https://pypi.org/project/langfuse/) — version 4.5.1 confirmed latest, released 2026-04-01 [VERIFIED]
- [/textualize/rich] via Context7 — Table.add_column, Panel, Syntax, Console.print patterns
- [rich PyPI: 15.0.0](https://pypi.org/project/rich/) — version 15.0.0 confirmed latest [VERIFIED]
- [Langfuse docs: LangChain integration](https://github.com/langfuse/langfuse-docs/blob/main/content/integrations/frameworks/langchain.mdx) — v2→v3 migration import path change [CITED]
- [Langfuse docs: LangGraph cookbook](https://github.com/langfuse/langfuse-docs/blob/main/content/guides/cookbook/integration_langgraph.mdx) — graph.ainvoke config={"callbacks": [handler]} pattern [CITED]
- [Langfuse docs: disable tracing](https://github.com/langfuse/langfuse-docs/blob/main/content/faq/all/enable-disable-tracing.mdx) — LANGFUSE_TRACING_ENABLED=false [CITED]

### Secondary (MEDIUM confidence)

- [Python argparse official docs](https://docs.python.org/3/library/argparse.html) — subparsers + set_defaults(func=...) pattern [CITED]
- [rich docs: tables](https://rich.readthedocs.io/en/stable/tables.html) — Table API reference [CITED]
- Existing project test patterns in `tests/agents/test_decision_logger.py` — in-memory SQLite, monkeypatch.chdir(), `_make_row()` helpers [VERIFIED: codebase read]

### Tertiary (LOW confidence)

None — all claims verified or cited from official sources.

---

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH — langfuse 4.5.1 and rich 15.0.0 verified on PyPI; aiosqlite 0.22.1 verified installed
- Architecture: HIGH — verified against actual loop.py, graph.py, logger.py source; Langfuse injection pattern verified from official docs
- Pitfalls: HIGH — v2→v3 import breakage verified from Langfuse migration docs; others derived from known Python asyncio patterns
- Replay gap analysis: MEDIUM — DecisionRow fields read from source; snapshot key names (A1) assumed from context, require verification of `snapshot.py`

**Research date:** 2026-05-03
**Valid until:** 2026-06-03 (Langfuse SDK moves fast — re-verify if >30 days before planning)

---

## RESEARCH COMPLETE
