"""Tests for agents.toml loading, Settings.agents_config_path, and DecisionLogger agent_id index.

TDD RED phase (Plan 01):
- Tests 1-5 are active and green after settings.py/logger.py edits.
- Tests 6-13 are Plan 03 implementations (TradingPipeline composition).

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
# Test 6: Fallback when no agents.toml — single-agent mode (D-11)
# ---------------------------------------------------------------------------

async def test_fallback_when_no_toml(tmp_path, mock_env, monkeypatch):
    """When agents.toml does not exist, TradingPipeline constructs a single AgentLoop (D-11)."""
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.core.bus import EventBus
    from trading_harness.core.clock import SimulatedClock
    from datetime import datetime, timezone
    from unittest.mock import MagicMock
    from trading_harness.agents.llm_provider import LLMProvider

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AGENT__REASONING_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("AGENTS_CONFIG_PATH", str(tmp_path / "nonexistent_agents.toml"))
    settings = load_settings()
    bus = EventBus()
    clock = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    mock_llm = MagicMock(spec=LLMProvider)

    pipeline = TradingPipeline(bus=bus, clock=clock, settings=settings, llm_provider_override=mock_llm)
    assert len(pipeline._agent_loops) == 1
    assert pipeline.agent_loop is pipeline._agent_loops[0]


# ---------------------------------------------------------------------------
# Test 7: Validates required fields in agents.toml (Pitfall 7)
# ---------------------------------------------------------------------------

async def test_load_agents_toml_validates_required_fields(tmp_path, mock_env, monkeypatch):
    """Missing required field 'model' raises ValueError at TradingPipeline construction (Pitfall 7)."""
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.core.bus import EventBus
    from trading_harness.core.clock import SimulatedClock
    from datetime import datetime, timezone
    from unittest.mock import MagicMock
    from trading_harness.agents.llm_provider import LLMProvider

    toml_path = tmp_path / "agents.toml"
    toml_path.write_text(
        '[[agents]]\nid = "x"\nsymbols = ["AAPL"]\n'  # missing model
    )
    monkeypatch.setenv("AGENTS_CONFIG_PATH", str(toml_path))
    monkeypatch.setenv("AGENT__REASONING_DB", str(tmp_path / "test.db"))
    monkeypatch.chdir(tmp_path)  # so path-traversal validation passes
    settings = load_settings()
    bus = EventBus()
    clock = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    mock_llm = MagicMock(spec=LLMProvider)

    with pytest.raises(ValueError, match="missing required field 'model'"):
        TradingPipeline(bus=bus, clock=clock, settings=settings, llm_provider_override=mock_llm)


# ---------------------------------------------------------------------------
# Test 8: Rejects duplicate agent IDs (T-06-17)
# ---------------------------------------------------------------------------

async def test_load_agents_toml_rejects_duplicate_ids(tmp_path, mock_env, monkeypatch):
    """Duplicate [[agents]].id values are rejected at startup (T-06-17)."""
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.core.bus import EventBus
    from trading_harness.core.clock import SimulatedClock
    from datetime import datetime, timezone
    from unittest.mock import MagicMock
    from trading_harness.agents.llm_provider import LLMProvider

    toml_path = tmp_path / "agents.toml"
    toml_path.write_text(
        '[[agents]]\nid = "dup"\nmodel = "m"\nsymbols = ["A"]\n'
        '[[agents]]\nid = "dup"\nmodel = "m"\nsymbols = ["B"]\n'
    )
    monkeypatch.setenv("AGENTS_CONFIG_PATH", str(toml_path))
    monkeypatch.setenv("AGENT__REASONING_DB", str(tmp_path / "test.db"))
    monkeypatch.chdir(tmp_path)
    settings = load_settings()
    bus = EventBus()
    clock = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    mock_llm = MagicMock(spec=LLMProvider)

    with pytest.raises(ValueError, match="duplicate agent IDs"):
        TradingPipeline(bus=bus, clock=clock, settings=settings, llm_provider_override=mock_llm)


# ---------------------------------------------------------------------------
# Test 9: Two agents constructed from valid agents.toml
# ---------------------------------------------------------------------------

async def test_load_agents_toml_two_agents_constructed(tmp_path, mock_env, monkeypatch):
    """Valid two-agent agents.toml produces two AgentLoop instances with correct agent_ids."""
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.core.bus import EventBus
    from trading_harness.core.clock import SimulatedClock
    from datetime import datetime, timezone
    from unittest.mock import MagicMock
    from trading_harness.agents.llm_provider import LLMProvider

    toml_path = tmp_path / "agents.toml"
    toml_path.write_text(
        '[[agents]]\nid = "agent-a"\nmodel = "claude-sonnet-4-6"\nsymbols = ["AAPL"]\n'
        '[[agents]]\nid = "agent-b"\nmodel = "gpt-4o"\nsymbols = ["BTC/USDT"]\n'
    )
    monkeypatch.setenv("AGENTS_CONFIG_PATH", str(toml_path))
    monkeypatch.setenv("AGENT__REASONING_DB", str(tmp_path / "test.db"))
    monkeypatch.chdir(tmp_path)
    settings = load_settings()
    bus = EventBus()
    clock = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    mock_llm = MagicMock(spec=LLMProvider)

    pipeline = TradingPipeline(bus=bus, clock=clock, settings=settings, llm_provider_override=mock_llm)
    assert len(pipeline._agent_loops) == 2
    agent_ids = [loop._agent_id for loop in pipeline._agent_loops]
    assert "agent-a" in agent_ids
    assert "agent-b" in agent_ids


# ---------------------------------------------------------------------------
# Test 10: Each agent has its own DecisionLogger (Pitfall 5 isolation)
# ---------------------------------------------------------------------------

async def test_load_agents_toml_each_agent_has_own_decision_logger(tmp_path, mock_env, monkeypatch):
    """Two agents constructed → each has its own DecisionLogger instance (not shared)."""
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.core.bus import EventBus
    from trading_harness.core.clock import SimulatedClock
    from datetime import datetime, timezone
    from unittest.mock import MagicMock
    from trading_harness.agents.llm_provider import LLMProvider

    toml_path = tmp_path / "agents.toml"
    toml_path.write_text(
        '[[agents]]\nid = "agent-a"\nmodel = "claude-sonnet-4-6"\nsymbols = ["AAPL"]\n'
        '[[agents]]\nid = "agent-b"\nmodel = "gpt-4o"\nsymbols = ["BTC/USDT"]\n'
    )
    monkeypatch.setenv("AGENTS_CONFIG_PATH", str(toml_path))
    monkeypatch.setenv("AGENT__REASONING_DB", str(tmp_path / "test.db"))
    monkeypatch.chdir(tmp_path)
    settings = load_settings()
    bus = EventBus()
    clock = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    mock_llm = MagicMock(spec=LLMProvider)

    pipeline = TradingPipeline(bus=bus, clock=clock, settings=settings, llm_provider_override=mock_llm)
    assert len(pipeline._agent_loops) == 2
    logger_a = pipeline._agent_loops[0]._logger_db
    logger_b = pipeline._agent_loops[1]._logger_db
    assert logger_a is not logger_b, "Each agent must have its own DecisionLogger instance"


# ---------------------------------------------------------------------------
# Test 11: Each agent has its own LLMProvider (D-05)
# ---------------------------------------------------------------------------

async def test_load_agents_toml_each_agent_has_own_llm_provider(tmp_path, mock_env, monkeypatch):
    """Two agents with different models → each has its own LLMProvider instance."""
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.core.bus import EventBus
    from trading_harness.core.clock import SimulatedClock
    from datetime import datetime, timezone
    from unittest.mock import MagicMock
    from trading_harness.agents.llm_provider import LLMProvider

    toml_path = tmp_path / "agents.toml"
    toml_path.write_text(
        '[[agents]]\nid = "agent-a"\nmodel = "claude-sonnet-4-6"\nsymbols = ["AAPL"]\n'
        '[[agents]]\nid = "agent-b"\nmodel = "gpt-4o"\nsymbols = ["BTC/USDT"]\n'
    )
    monkeypatch.setenv("AGENTS_CONFIG_PATH", str(toml_path))
    monkeypatch.setenv("AGENT__REASONING_DB", str(tmp_path / "test.db"))
    monkeypatch.chdir(tmp_path)
    settings = load_settings()
    bus = EventBus()
    clock = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    mock_llm = MagicMock(spec=LLMProvider)

    pipeline = TradingPipeline(bus=bus, clock=clock, settings=settings, llm_provider_override=mock_llm)
    assert len(pipeline._agent_loops) == 2
    # Each AgentLoop stores its LLMProvider in its graph (we verify the graph object differs)
    loop_a = pipeline._agent_loops[0]
    loop_b = pipeline._agent_loops[1]
    assert loop_a._graph is not loop_b._graph, "Each agent must have its own graph/LLMProvider"


# ---------------------------------------------------------------------------
# Test 12: Path traversal rejected (T-06-06)
# ---------------------------------------------------------------------------

async def test_agents_config_path_traversal_rejected(tmp_path, mock_env, monkeypatch):
    """T-06-06: agents_config_path resolving outside cwd is rejected at startup."""
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.core.bus import EventBus
    from trading_harness.core.clock import SimulatedClock
    from datetime import datetime, timezone
    from unittest.mock import MagicMock
    from trading_harness.agents.llm_provider import LLMProvider

    monkeypatch.chdir(tmp_path)
    # Construct a path that resolves outside tmp_path
    outside = tmp_path.parent.parent / "evil_agents.toml"
    monkeypatch.setenv("AGENTS_CONFIG_PATH", str(outside))
    monkeypatch.setenv("AGENT__REASONING_DB", str(tmp_path / "test.db"))
    settings = load_settings()
    bus = EventBus()
    clock = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    mock_llm = MagicMock(spec=LLMProvider)

    with pytest.raises(ValueError, match="outside project root"):
        TradingPipeline(bus=bus, clock=clock, settings=settings, llm_provider_override=mock_llm)


# ---------------------------------------------------------------------------
# Test 13: Pipeline start/stop iterates all agent loops
# ---------------------------------------------------------------------------

async def test_pipeline_start_stop_iterates_all_agent_loops(tmp_path, mock_env, monkeypatch):
    """Two agents in toml → pipeline.start() and pipeline.stop() completes without raising."""
    from trading_harness.agents.pipeline import TradingPipeline
    from trading_harness.core.bus import EventBus
    from trading_harness.core.clock import SimulatedClock
    from datetime import datetime, timezone
    from unittest.mock import MagicMock
    from trading_harness.agents.llm_provider import LLMProvider

    toml_path = tmp_path / "agents.toml"
    toml_path.write_text(
        '[[agents]]\nid = "agent-a"\nmodel = "claude-sonnet-4-6"\nsymbols = ["AAPL"]\n'
        '[[agents]]\nid = "agent-b"\nmodel = "gpt-4o"\nsymbols = ["BTC/USDT"]\n'
    )
    monkeypatch.setenv("AGENTS_CONFIG_PATH", str(toml_path))
    monkeypatch.setenv("AGENT__REASONING_DB", str(tmp_path / "test.db"))
    monkeypatch.chdir(tmp_path)
    settings = load_settings()
    bus = EventBus()
    clock = SimulatedClock(start=datetime(2024, 1, 1, tzinfo=timezone.utc))
    mock_llm = MagicMock(spec=LLMProvider)

    pipeline = TradingPipeline(bus=bus, clock=clock, settings=settings, llm_provider_override=mock_llm)
    assert len(pipeline._agent_loops) == 2

    # Should not raise
    await pipeline.start(run_adapters=False)
    await pipeline.stop()
