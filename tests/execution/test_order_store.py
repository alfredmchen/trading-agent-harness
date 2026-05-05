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
    """INSERT OR REPLACE — second upsert with same id does not error."""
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
