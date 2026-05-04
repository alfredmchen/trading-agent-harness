"""Phase 4 tests for the `python -m trading_harness.cli decisions` CLI subcommands.

Tests cover (Wave 1 Plan 03 will make these pass):
- build_parser() returns an ArgumentParser exposing `decisions list` and `decisions show <id>`
- `decisions list --symbol BTC/USDT` invokes QueryEngine.list_decisions with symbol filter
- `decisions list --from <iso> --to <iso>` validates ISO datetime input (T-4-02 mitigation)
- `decisions show <id>` renders all 7 D-09 panels (Market Snapshot, Indicators, Prompt, LLM Response, Signal, Risk Outcome, Fill)
- `decisions show <missing-id>` prints "not found" message and does not crash

Tests call command coroutines directly (Pitfall 6 — never asyncio.run inside pytest-asyncio loop).
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


@pytest.mark.asyncio
async def test_cli_module_importable() -> None:
    """Sanity: trading_harness.cli package and __main__ are importable."""
    from trading_harness.cli import __main__ as cli_main  # noqa: F401


@pytest.mark.asyncio
async def test_build_parser_has_decisions_subcommands() -> None:
    """build_parser() exposes `decisions list` and `decisions show <id>` subcommands."""
    raise NotImplementedError("Wave 1 Plan 03 must implement build_parser")


@pytest.mark.asyncio
async def test_list_filter_by_symbol_invokes_query() -> None:
    """`decisions list --symbol BTC/USDT` calls QueryEngine.list_decisions(symbol='BTC/USDT')."""
    raise NotImplementedError("Wave 1 Plan 03 must implement cmd_list")


@pytest.mark.asyncio
async def test_list_rejects_invalid_iso_datetime() -> None:
    """`decisions list --from not-a-date` calls parser.error (security V5)."""
    raise NotImplementedError("Wave 1 Plan 03 must implement cmd_list ISO validation")


@pytest.mark.asyncio
async def test_show_renders_all_seven_panels(capsys: pytest.CaptureFixture) -> None:
    """`decisions show <id>` prints panels for: Market Snapshot, Indicators, Prompt, LLM Response, Signal, Risk Outcome, Fill (D-09)."""
    raise NotImplementedError("Wave 1 Plan 03 must implement cmd_show with rich rendering")


@pytest.mark.asyncio
async def test_show_not_found_prints_message(capsys: pytest.CaptureFixture) -> None:
    """`decisions show 99999` prints 'not found' and exits without traceback."""
    raise NotImplementedError("Wave 1 Plan 03 must implement cmd_show not-found path")
