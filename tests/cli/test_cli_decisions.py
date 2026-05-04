"""Phase 4 GREEN tests for the `python -m trading_harness.cli decisions` CLI subcommands.

Tests call command coroutines directly (Pitfall 6 — never asyncio.run inside pytest-asyncio loop).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import aiosqlite
import pytest

from trading_harness.agents.logger import CREATE_TABLE_SQL
from trading_harness.cli import __main__ as cli_main


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _seed_one_row(db_path: str, *,
                         row_id: int = 1,
                         symbol: str = "BTC/USDT",
                         agent_id: str = "agent-001",
                         signal: dict | None = None,
                         fill: dict | None = None,
                         snapshot: dict | None = None) -> None:
    snapshot = snapshot or {
        "symbol": symbol,
        "available_bars": 3,
        "context_bars_target": 3,
        "warmup": False,
        "indicators": [{"ts": "2024-01-01T00:00:00+00:00", "sma": 100.0, "rsi": 55.0}],
        "news": [{"published_at": "2024-01-01T00:00:00+00:00", "headline": "test"}],
    }
    signal = signal or {"direction": "BUY", "size": 0.1, "rationale": "test", "confidence": 0.7}
    fill_json = json.dumps(fill) if fill is not None else None
    conn = await aiosqlite.connect(db_path)
    try:
        await conn.execute(CREATE_TABLE_SQL)
        await conn.execute(
            """INSERT INTO decisions
               (id, ts, symbol, agent_id, snapshot, prompt, llm_response,
                signal, risk_outcome, fill_outcome)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                row_id,
                datetime(2024, 1, 1, tzinfo=timezone.utc).isoformat(),
                symbol,
                agent_id,
                json.dumps(snapshot),
                "What should I trade?",
                json.dumps({"text": "BUY signal"}),
                json.dumps(signal),
                "approved",
                fill_json,
            ),
        )
        await conn.commit()
    finally:
        await conn.close()


# ---------------------------------------------------------------------------
# Sanity / parser tests
# ---------------------------------------------------------------------------

def test_cli_module_importable() -> None:
    assert cli_main is not None
    assert hasattr(cli_main, "build_parser")
    assert hasattr(cli_main, "cmd_list")
    assert hasattr(cli_main, "cmd_show")


def test_build_parser_has_decisions_subcommands() -> None:
    parser = cli_main.build_parser()
    # decisions list with no filters parses
    args = parser.parse_args(["decisions", "list"])
    assert args.command == "decisions"
    assert args.subcommand == "list"
    assert args.limit == 20  # default
    # decisions show <id>
    args2 = parser.parse_args(["decisions", "show", "5"])
    assert args2.subcommand == "show"
    assert args2.id == 5


def test_parser_rejects_invalid_iso_datetime(capsys: pytest.CaptureFixture) -> None:
    """argparse's ArgumentTypeError makes invalid --from raise SystemExit (security V5)."""
    parser = cli_main.build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["decisions", "list", "--from", "not-a-date"])


# ---------------------------------------------------------------------------
# cmd_list tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_list_filter_by_symbol_invokes_query(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """cmd_list passes --symbol through to QueryEngine.list_decisions."""
    db = str(tmp_path / "test.db")
    await _seed_one_row(db, symbol="BTC/USDT")

    args = SimpleNamespace(
        agent=None, symbol="BTC/USDT",
        from_dt=None, to_dt=None,
        limit=20, db=db,
    )
    # Spy on QueryEngine.list_decisions to verify kwargs
    with patch.object(cli_main.QueryEngine, "list_decisions",
                       new=AsyncMock(return_value=[])) as spy:
        await cli_main.cmd_list(args)
        spy.assert_awaited_once()
        kwargs = spy.await_args.kwargs
        assert kwargs.get("symbol") == "BTC/USDT"
        assert kwargs.get("agent_id") is None


@pytest.mark.asyncio
async def test_list_renders_table_with_columns(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """cmd_list prints a rich Table with the documented columns (D-06)."""
    db = str(tmp_path / "test.db")
    await _seed_one_row(db, symbol="BTC/USDT", agent_id="agent-001")

    args = SimpleNamespace(
        agent=None, symbol=None,
        from_dt=None, to_dt=None,
        limit=20, db=db,
    )
    await cli_main.cmd_list(args)
    out = capsys.readouterr().out
    # Column headers / values present (rich strips ANSI when stdout is not a TTY)
    assert "Agent Decisions" in out
    assert "BTC/USDT" in out
    assert "agent-001" in out


# ---------------------------------------------------------------------------
# cmd_show tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_show_renders_all_seven_panels(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """cmd_show prints all seven D-09 section titles for a found row."""
    db = str(tmp_path / "test.db")
    await _seed_one_row(db, row_id=1, fill={"fill_price": 50000.0, "quantity": 0.01})

    args = SimpleNamespace(id=1, db=db)
    await cli_main.cmd_show(args)
    out = capsys.readouterr().out
    for title in [
        "Market Snapshot",
        "Indicators",
        "Prompt sent to LLM",
        "LLM Response",
        "Signal",
        "Risk Outcome",
        "Fill",
    ]:
        assert title in out, f"D-09 panel title missing from output: {title}"


@pytest.mark.asyncio
async def test_show_not_found_prints_message(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """cmd_show prints 'not found' when the row id does not exist; no traceback."""
    db = str(tmp_path / "test.db")
    # Empty DB with one row so schema exists
    await _seed_one_row(db, row_id=1)

    args = SimpleNamespace(id=99999, db=db)
    await cli_main.cmd_show(args)
    out = capsys.readouterr().out
    assert "not found" in out.lower()


@pytest.mark.asyncio
async def test_show_handles_null_fill_outcome(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """When fill_outcome is NULL (HOLD/rejected), the Fill panel renders without crash (Pitfall 5)."""
    db = str(tmp_path / "test.db")
    await _seed_one_row(db, row_id=1, fill=None)

    args = SimpleNamespace(id=1, db=db)
    await cli_main.cmd_show(args)
    out = capsys.readouterr().out
    assert "Fill" in out
    assert ("None" in out) or ("HOLD" in out) or ("rejected" in out)
