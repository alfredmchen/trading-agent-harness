"""Tests for agents.toml loading, Settings.agents_config_path, and DecisionLogger agent_id index.

TDD RED phase (Plan 01):
- Tests 1-5 are active and green after settings.py/logger.py edits.
- Tests 6-8 are skipped stubs — Plan 03 (TradingPipeline) will unskip them.

Phase 6: AGENT-03 — multi-agent config loading and agent_id indexing.
"""
import asyncio
import tomllib
from pathlib import Path

import aiosqlite
import pytest

from trading_harness.config.settings import Settings, load_settings
from trading_harness.agents.logger import DecisionLogger


# ---------------------------------------------------------------------------
# Test 1: Settings.agents_config_path defaults to "agents.toml"
# ---------------------------------------------------------------------------

def test_agents_config_path_default(mock_env, monkeypatch):
    """Settings().agents_config_path defaults to 'agents.toml' when env var is absent."""
    monkeypatch.delenv("AGENTS_CONFIG_PATH", raising=False)
    s = Settings()
    assert s.agents_config_path == "agents.toml"


# ---------------------------------------------------------------------------
# Test 2: AGENTS_CONFIG_PATH env var overrides the default
# ---------------------------------------------------------------------------

def test_agents_config_path_env_override(mock_env, monkeypatch):
    """AGENTS_CONFIG_PATH env var overrides Settings.agents_config_path."""
    monkeypatch.setenv("AGENTS_CONFIG_PATH", "custom/agents.toml")
    s = Settings()
    assert s.agents_config_path == "custom/agents.toml"


# ---------------------------------------------------------------------------
# Test 3: tomllib correctly loads a two-agent TOML config in binary mode
# ---------------------------------------------------------------------------

def test_tomllib_loads_two_agents_correctly(tmp_path):
    """tomllib.load() correctly parses a TOML file with two [[agents]] entries."""
    toml_content = """\
[[agents]]
id = "momentum-equity"
model = "claude-sonnet-4-6"
symbols = ["AAPL", "MSFT"]
system_prompt = "You are a momentum equity trader."
timeframe = "1m"

[[agents]]
id = "crypto-swing"
model = "gpt-4o"
symbols = ["BTC/USDT", "ETH/USDT"]
system_prompt = "You are a crypto swing trader."
timeframe = "5m"
"""
    config_path = tmp_path / "agents.toml"
    config_path.write_text(toml_content, encoding="utf-8")

    with open(config_path, "rb") as f:
        config = tomllib.load(f)

    assert len(config["agents"]) == 2
    assert config["agents"][0]["id"] == "momentum-equity"
    assert config["agents"][1]["symbols"] == ["BTC/USDT", "ETH/USDT"]


# ---------------------------------------------------------------------------
# Test 4: tomllib raises TypeError if opened in text mode (Pitfall 1 documentation)
# ---------------------------------------------------------------------------

def test_tomllib_text_mode_raises(tmp_path):
    """tomllib.load() raises TypeError when file is opened in text mode (not binary).

    This test documents Pitfall 1: tomllib requires 'rb' mode, not 'r'.
    """
    config_path = tmp_path / "agents.toml"
    config_path.write_text("[config]\nkey = 'value'\n", encoding="utf-8")

    with open(config_path, "r") as f:
        with pytest.raises(TypeError):
            tomllib.load(f)


# ---------------------------------------------------------------------------
# Test 5: DecisionLogger.start() creates idx_decisions_agent_id index
# ---------------------------------------------------------------------------

async def test_decision_logger_creates_agent_id_index(tmp_path, monkeypatch):
    """DecisionLogger.start() creates idx_decisions_agent_id index on the decisions table.

    Uses monkeypatch.chdir(tmp_path) so _validate_db_path accepts the tmp_path location
    (mirrors the pattern in tests/agents/test_decision_logger.py).
    """
    monkeypatch.chdir(tmp_path)
    db_path = tmp_path / "decisions.db"
    logger_inst = DecisionLogger(db_path=str(db_path))
    await logger_inst.start()
    try:
        async with aiosqlite.connect(str(db_path)) as conn:
            cursor = await conn.execute("PRAGMA index_list('decisions')")
            rows = await cursor.fetchall()
            index_names = {row[1] for row in rows}
            assert "idx_decisions_agent_id" in index_names, f"got: {index_names}"
    finally:
        await logger_inst.stop()


# ---------------------------------------------------------------------------
# Plan 03 stubs (Tests 6-8) — skipped; Plan 03 will unskip and implement
# ---------------------------------------------------------------------------

@pytest.mark.skip(reason="Implemented in 06-03-PLAN — TradingPipeline composition")
def test_fallback_when_no_toml(tmp_path, mock_env, monkeypatch):
    """TradingPipeline falls back to single-agent mode when agents.toml does not exist (D-11)."""
    pass


@pytest.mark.skip(reason="Implemented in 06-03-PLAN — TradingPipeline composition")
def test_load_agents_toml_validates_required_fields(tmp_path, mock_env, monkeypatch):
    """TradingPipeline._load_agent_loops() raises ValueError for agents missing required fields."""
    pass


@pytest.mark.skip(reason="Implemented in 06-03-PLAN — TradingPipeline composition")
def test_load_agents_toml_rejects_duplicate_ids(tmp_path, mock_env, monkeypatch):
    """TradingPipeline._load_agent_loops() raises ValueError when two agents share the same id."""
    pass
