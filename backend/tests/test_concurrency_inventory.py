from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from app.db import session as db_session
from app.db.models import InventoryItem, Order
from app.domains.inventory.service import (
    InsufficientStockError,
    reserve_single_sku_optimistic,
)


def test_optimistic_locking_prevents_flash_sale_oversell(isolated_db: str):
    """10 concurrent buyers race for exactly 5 units; invariant: zero oversell."""
    with db_session.SessionLocal() as db:
        item = db.execute(
            select(InventoryItem).where(
                InventoryItem.warehouse_code == "WH-BOM",
                InventoryItem.sku_code == "SKU-ELC-101",
            )
        ).scalar_one()
        item.available_qty = 5
        item.reserved_qty = 0
        item.version = 1
        for idx in range(10):
            db.add(
                Order(
                    order_id=f"ORD-RACE-{idx}",
                    customer_name=f"Buyer {idx}",
                    customer_email=f"buyer{idx}@flash.in",
                    warehouse_code="WH-BOM",
                    destination_city="Pune",
                    destination_hub_code="HUB-PNQ",
                    destination_lat=18.5204,
                    destination_lng=73.8567,
                    priority="PRIME",
                    status="PENDING",
                    total_amount=4299.0,
                )
            )
        db.commit()

    def attempt_buy(idx: int) -> bool:
        with db_session.SessionLocal() as db:
            try:
                reserve_single_sku_optimistic(
                    db,
                    order_id=f"ORD-RACE-{idx}",
                    warehouse_code="WH-BOM",
                    sku_code="SKU-ELC-101",
                    qty=1,
                    max_attempts=10,
                )
                db.commit()
                return True
            except InsufficientStockError:
                db.rollback()
                return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        outcomes = list(pool.map(attempt_buy, range(10)))

    assert sum(outcomes) == 5, f"Expected exactly 5 successes, got {sum(outcomes)}"
    with db_session.SessionLocal() as db:
        final = db.execute(
            select(InventoryItem).where(
                InventoryItem.warehouse_code == "WH-BOM",
                InventoryItem.sku_code == "SKU-ELC-101",
            )
        ).scalar_one()
        assert final.available_qty == 0
        assert final.reserved_qty == 5
        assert final.version >= 6
