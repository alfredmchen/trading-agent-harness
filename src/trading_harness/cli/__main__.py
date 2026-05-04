"""CLI for querying agent decisions (Phase 4, D-05/D-06/D-07/D-08/D-09).

Invocation:
    python -m trading_harness.cli decisions list [--agent A] [--symbol S] [--from ISO] [--to ISO] [--limit N]
    python -m trading_harness.cli decisions show <id>

Security (T-4-02): --from / --to are validated as ISO datetime via datetime.fromisoformat
before reaching SQL. Invalid input causes parser.error (SystemExit), no SQL executed.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime
from typing import Optional

import structlog

from trading_harness.config.settings import load_settings
from trading_harness.observability.query import QueryEngine

logger = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Argparse setup
# ---------------------------------------------------------------------------

def _validate_iso(value: Optional[str]) -> Optional[str]:
    """Validate that `value` parses as ISO-8601 datetime. Returns the original string on success.

    Raises argparse.ArgumentTypeError on failure (security V5 / T-4-02).
    """
    if value is None:
        return None
    try:
        datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"invalid ISO-8601 datetime: {value!r} ({exc})"
        ) from exc
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m trading_harness.cli",
        description="Trading harness CLI tools (Phase 4: D-05)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    decisions = sub.add_parser("decisions", help="Query agent decisions (OBS-01, OBS-02)")
    dsub = decisions.add_subparsers(dest="subcommand", required=True)

    # decisions list
    lst = dsub.add_parser("list", help="List decisions with filters (D-07)")
    lst.add_argument("--agent", type=str, default=None, dest="agent")
    lst.add_argument("--symbol", type=str, default=None, dest="symbol")
    lst.add_argument("--from", type=_validate_iso, default=None, dest="from_dt",
                     help="ISO-8601 datetime (inclusive lower bound)")
    lst.add_argument("--to", type=_validate_iso, default=None, dest="to_dt",
                     help="ISO-8601 datetime (inclusive upper bound)")
    lst.add_argument("--limit", type=int, default=20, dest="limit")
    lst.add_argument("--db", type=str, default=None, dest="db",
                     help="SQLite path (defaults to settings.agent.reasoning_db)")
    lst.set_defaults(func=cmd_list)

    # decisions show <id>
    show = dsub.add_parser("show", help="Replay a single decision cycle (D-08, D-09)")
    show.add_argument("id", type=int)
    show.add_argument("--db", type=str, default=None, dest="db",
                      help="SQLite path (defaults to settings.agent.reasoning_db)")
    show.set_defaults(func=cmd_show)

    return parser


def _resolve_db_path(args: argparse.Namespace) -> str:
    """Resolve the SQLite path: --db arg > settings.agent.reasoning_db."""
    if getattr(args, "db", None):
        return args.db
    settings = load_settings()
    return settings.agent.reasoning_db


# ---------------------------------------------------------------------------
# cmd_list — D-06 rich Table output
# ---------------------------------------------------------------------------

async def cmd_list(args: argparse.Namespace) -> None:
    """Render a rich-formatted table of filtered decisions (D-06, D-07)."""
    from rich.console import Console
    from rich.table import Table

    db_path = _resolve_db_path(args)
    engine = QueryEngine(db_path)
    await engine.start()
    try:
        rows = await engine.list_decisions(
            agent_id=args.agent,
            symbol=args.symbol,
            from_dt=args.from_dt,
            to_dt=args.to_dt,
            limit=args.limit,
        )
    finally:
        await engine.stop()

    table = Table(title="Agent Decisions", show_lines=False)
    table.add_column("ID", style="dim", width=6)
    table.add_column("Timestamp", style="cyan")
    table.add_column("Symbol", style="magenta")
    table.add_column("Agent", style="blue")
    table.add_column("Direction", style="green")
    table.add_column("Risk Outcome", style="yellow")

    for row in rows:
        try:
            signal = json.loads(row["signal"])
            direction = signal.get("direction", "?")
        except (json.JSONDecodeError, TypeError):
            direction = "?"
        table.add_row(
            str(row["id"]),
            str(row["ts"]),
            str(row["symbol"]),
            str(row["agent_id"]),
            str(direction),
            str(row["risk_outcome"]),
        )

    Console().print(table)


# ---------------------------------------------------------------------------
# cmd_show — D-08 passive replay, D-09 seven labeled panels
# ---------------------------------------------------------------------------

# D-09 section order. Keys are the panel titles emitted to stdout — tests grep for these.
D09_SECTIONS = [
    "Market Snapshot",
    "Indicators",
    "Prompt sent to LLM",
    "LLM Response",
    "Signal",
    "Risk Outcome",
    "Fill",
]


async def cmd_show(args: argparse.Namespace) -> None:
    """Render a single decision row as 7 labeled rich Panels (D-08, D-09)."""
    from rich.console import Console
    from rich.panel import Panel
    from rich.syntax import Syntax

    console = Console()
    db_path = _resolve_db_path(args)
    engine = QueryEngine(db_path)
    await engine.start()
    try:
        row = await engine.get_decision(args.id)
    finally:
        await engine.stop()

    if row is None:
        console.print(f"[bold red]Decision id={args.id} not found.[/bold red]")
        return

    # Pitfall 5: NULL fill_outcome must not crash json.loads
    fill_str = row["fill_outcome"]
    fill_render: str
    if fill_str:
        try:
            fill_render = json.dumps(json.loads(fill_str), indent=2)
        except (json.JSONDecodeError, TypeError):
            fill_render = str(fill_str)
    else:
        fill_render = "None (HOLD or rejected)"

    # Snapshot key map (verified from snapshot.py): "indicators", "news" — no "bars" key.
    try:
        snapshot = json.loads(row["snapshot"])
    except (json.JSONDecodeError, TypeError):
        snapshot = {}

    indicators_blob = json.dumps(snapshot.get("indicators", []), indent=2)
    market_snapshot_blob = json.dumps(
        {
            "symbol": snapshot.get("symbol"),
            "available_bars": snapshot.get("available_bars"),
            "context_bars_target": snapshot.get("context_bars_target"),
            "warmup": snapshot.get("warmup"),
            "indicators": snapshot.get("indicators", []),
            "news": snapshot.get("news", []),
        },
        indent=2,
        default=str,
    )

    try:
        signal_blob = json.dumps(json.loads(row["signal"]), indent=2)
    except (json.JSONDecodeError, TypeError):
        signal_blob = str(row["signal"])

    sections = [
        ("Market Snapshot", market_snapshot_blob, "json"),
        ("Indicators", indicators_blob, "json"),
        ("Prompt sent to LLM", str(row["prompt"]), "text"),
        ("LLM Response", str(row["llm_response"]), "text"),
        ("Signal", signal_blob, "json"),
        ("Risk Outcome", str(row["risk_outcome"]), "text"),
        ("Fill", fill_render, "json" if fill_str else "text"),
    ]

    for title, content, lang in sections:
        if lang == "json":
            try:
                renderable = Syntax(content, "json", theme="monokai", word_wrap=True)
            except Exception:
                renderable = content
        else:
            renderable = content
        console.print(Panel(renderable, title=f"[bold]{title}[/bold]", border_style="blue"))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    # Pitfall 6: asyncio.run only at top-level entry — never inside an existing loop.
    asyncio.run(args.func(args))


if __name__ == "__main__":
    main()
