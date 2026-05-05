"""Tests for OrdersTable idempotency (Phase 5: RISK-03, D-10, T-5-03)."""
import pytest


async def test_orders_table_upsert_then_exists():
    from trading_harness.execution.order_store import OrdersTable
    table = OrdersTable(":memory:")
    await table.start()
    try:
        assert await table.exists("order-1") is False
        await table.upsert("order-1", "AAPL", "BUY", 10.0, "filled", "alpaca")
        assert await table.exists("order-1") is True
        assert await table.exists("nonexistent") is False
    finally:
        await table.stop()


async def test_orders_table_upsert_is_idempotent():
    """ON CONFLICT DO UPDATE — second upsert with same id updates status, does not error."""
    from trading_harness.execution.order_store import OrdersTable
    table = OrdersTable(":memory:")
    await table.start()
    try:
        await table.upsert("order-1", "AAPL", "BUY", 10.0, "new", "alpaca")
        await table.upsert("order-1", "AAPL", "BUY", 10.0, "filled", "alpaca")
        assert await table.exists("order-1") is True
    finally:
        await table.stop()


async def test_orders_table_upsert_before_start_raises():
    from trading_harness.execution.order_store import OrdersTable
    table = OrdersTable(":memory:")
    with pytest.raises(RuntimeError, match="start"):
        await table.upsert("order-1", "AAPL", "BUY", 10.0, "filled", "alpaca")


async def test_orders_table_exists_before_start_raises():
    from trading_harness.execution.order_store import OrdersTable
    table = OrdersTable(":memory:")
    with pytest.raises(RuntimeError, match="start"):
        await table.exists("order-1")


async def test_orders_table_stop_idempotent():
    from trading_harness.execution.order_store import OrdersTable
    table = OrdersTable(":memory:")
    await table.start()
    await table.stop()
    await table.stop()  # MUST NOT raise


async def test_orders_table_path_traversal_rejected(tmp_path, monkeypatch):
    """T-03-12 carryover: paths outside cwd are rejected at construction."""
    from trading_harness.execution.order_store import OrdersTable
    # tmp_path is outside cwd (project root)
    with pytest.raises(ValueError, match="outside project root"):
        OrdersTable(str(tmp_path / "evil.db"))


async def test_orders_table_uses_parameterized_sql():
    """T-5-03: queries use ? placeholders. Inject ' OR 1=1 -- and verify it's just a literal."""
    from trading_harness.execution.order_store import OrdersTable
    table = OrdersTable(":memory:")
    await table.start()
    try:
        injection = "x' OR 1=1 --"
        await table.upsert(injection, "AAPL", "BUY", 10.0, "new", "alpaca")
        # Stored as literal — exists with that exact string, not as a SQL fragment
        assert await table.exists(injection) is True
        assert await table.exists("benign") is False
    finally:
        await table.stop()


async def test_orders_table_upsert_preserves_submitted_at():
    """CR-04: ON CONFLICT DO UPDATE preserves submitted_at from first insert.

    Previously INSERT OR REPLACE deleted and re-inserted, overwriting submitted_at
    on every status update and destroying the original submission timestamp.
    """
    import asyncio
    from trading_harness.execution.order_store import OrdersTable

    table = OrdersTable(":memory:")
    await table.start()
    try:
        # First insert — sets submitted_at
        await table.upsert("order-cr04", "AAPL", "BUY", 10.0, "submitted", "alpaca")

        # Fetch submitted_at from the first insert
        async with table._conn.execute(
            "SELECT submitted_at FROM orders WHERE order_id = ?", ("order-cr04",)
        ) as cursor:
            row = await cursor.fetchone()
        first_submitted_at = row[0]
        assert first_submitted_at is not None

        # Small delay to ensure a second insert would produce a different timestamp
        await asyncio.sleep(0.01)

        # Status-update upsert — submitted_at must NOT change
        await table.upsert("order-cr04", "AAPL", "BUY", 10.0, "filled", "alpaca")

        async with table._conn.execute(
            "SELECT submitted_at, status FROM orders WHERE order_id = ?", ("order-cr04",)
        ) as cursor:
            row = await cursor.fetchone()
        second_submitted_at, status = row

        # submitted_at preserved from original insert
        assert second_submitted_at == first_submitted_at, (
            f"submitted_at changed from {first_submitted_at!r} to {second_submitted_at!r}"
        )
        # Status updated to the new value
        assert status == "filled"
    finally:
        await table.stop()
