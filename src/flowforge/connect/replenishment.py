"""Low stock and replenishment: the link from sales and stock to purchasing.

A product with a reorder point shows on Purchasing's "Low stock: reorder" list as soon as
its available stock (on hand, less what open orders have reserved) falls to that point.
The list is worked out live from the stock itself, so it is always current: reserving or
shipping an order puts a product on it, and receiving a purchase order or counting stock
takes it off. Each time a sale or adjustment takes a product to its reorder point, a
"low_stock" entry is also written to the audit trail.

Receiving a purchase order line that is for a product adds the received quantity to that
product's stock (received_into_stock).
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from flowforge.core.security import Principal, current_principal
from flowforge.db.session import get_tenant_db
from flowforge.platform.services import record_change

router = APIRouter(prefix="/api/v1/replenishment", tags=["replenishment"])
P = Annotated[Principal, Depends(current_principal)]
D = Annotated[AsyncSession, Depends(get_tenant_db)]

# Purchase orders whose unreceived quantity is still coming.
OPEN_PO = ("draft", "submitted", "pending_approval", "approved", "sent", "partially_received")

_LOW_STOCK = """
    WITH stock AS (
        SELECT product_id, sum(on_hand) AS on_hand,
               sum(on_hand - reserved - allocated) AS available
        FROM inventory_balances WHERE tenant_id = :t GROUP BY product_id
    ), coming AS (
        SELECT l.product_id, sum(l.quantity - l.received_quantity) AS on_order
        FROM purchase_order_lines l JOIN purchase_orders o ON o.id = l.purchase_order_id
        WHERE l.tenant_id = :t AND l.product_id IS NOT NULL AND o.status = ANY(:open)
        GROUP BY l.product_id
    ), waiting AS (
        -- Approved sales orders that could not be reserved yet (not enough stock).
        SELECT l.product_id, sum(l.quantity - l.reserved_quantity) AS waiting
        FROM sales_order_lines l JOIN sales_orders o ON o.id = l.order_id
        WHERE l.tenant_id = :t AND o.status = 'approved'
        GROUP BY l.product_id
    )
    SELECT p.id, p.sku, p.name, p.standard_cost, p.reorder_point, p.reorder_quantity,
           p.inventory_account_id,
           coalesce(s.on_hand, 0) AS on_hand, coalesce(s.available, 0) AS available,
           coalesce(c.on_order, 0) AS on_order, coalesce(w.waiting, 0) AS waiting
    FROM products p
    LEFT JOIN stock s ON s.product_id = p.id
    LEFT JOIN coming c ON c.product_id = p.id
    LEFT JOIN waiting w ON w.product_id = p.id
    WHERE p.tenant_id = :t AND p.active
      AND ((p.reorder_point IS NOT NULL AND coalesce(s.available, 0) <= p.reorder_point)
           OR coalesce(w.waiting, 0) > coalesce(s.available, 0))
      {only}
    ORDER BY coalesce(s.available, 0) - coalesce(p.reorder_point, 0) - coalesce(w.waiting, 0),
             p.sku
    """


def _suggest(
    point: Decimal | None,
    quantity: Decimal | None,
    available: Decimal,
    on_order: Decimal,
    waiting: Decimal = Decimal(0),
) -> Decimal:
    """Enough to fill orders waiting for stock and get back above the reorder point, in the
    product's usual order size."""
    target = (point if point is not None else Decimal(-1)) + waiting
    need = target - available - on_order
    if need < 0:
        return Decimal(0)
    step = quantity if quantity and quantity > 0 else None
    if step is None:
        if point is None:
            return need.quantize(Decimal("0.0001"))  # just what the waiting orders need
        step = max(point, Decimal(1))
    lots = (need // step) + 1
    return (lots * step).quantize(Decimal("0.0001"))


async def low_stock(
    db: AsyncSession, tenant_id: UUID, only: Iterable[UUID] | None = None
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"t": tenant_id, "open": list(OPEN_PO)}
    if only is not None:
        params["only"] = list(only)
    sql = _LOW_STOCK.format(only="AND p.id = ANY(:only)" if only is not None else "")
    rows = await db.execute(text(sql), params)
    out = []
    for r in rows.mappings():
        suggested = _suggest(
            Decimal(r["reorder_point"]) if r["reorder_point"] is not None else None,
            Decimal(r["reorder_quantity"]) if r["reorder_quantity"] is not None else None,
            Decimal(r["available"]),
            Decimal(r["on_order"]),
            Decimal(r["waiting"]),
        )
        out.append(
            {
                "product_id": str(r["id"]),
                "sku": r["sku"],
                "name": r["name"],
                "on_hand": str(r["on_hand"]),
                "available": str(r["available"]),
                "reorder_point": None if r["reorder_point"] is None else str(r["reorder_point"]),
                "waiting_for_orders": str(r["waiting"]),
                "reorder_quantity": None
                if r["reorder_quantity"] is None
                else str(r["reorder_quantity"]),
                "on_order": str(r["on_order"]),
                "suggested_quantity": str(suggested),
                "unit_cost": str(r["standard_cost"]),
                "inventory_account_id": str(r["inventory_account_id"]),
                # Already covered by purchase orders on the way.
                "covered": suggested == 0,
            }
        )
    return out


async def note_low_stock(
    db: AsyncSession, tenant_id: UUID, user_id: UUID | None, product_ids: Iterable[UUID]
) -> None:
    """Record a low-stock alert in the audit trail for each of these products that is now at
    or below its reorder point (call before committing the change that moved the stock)."""
    ids = list({p for p in product_ids})
    if not ids:
        return
    await db.flush()
    for item in await low_stock(db, tenant_id, ids):
        await record_change(
            db,
            tenant_id,
            user_id,
            "low_stock",
            "product",
            item["product_id"],
            {
                "sku": item["sku"],
                "available": item["available"],
                "reorder_point": item["reorder_point"],
                "suggested_quantity": item["suggested_quantity"],
            },
        )


async def receive_into_stock(
    db: AsyncSession,
    tenant_id: UUID,
    user_id: UUID | None,
    product_id: UUID,
    quantity: Decimal,
    unit_cost: Decimal,
    reference: str,
) -> None:
    """Add received goods to the product's stock (at the location that holds most of it, or
    the first location of the first warehouse) with a stock movement."""
    from flowforge.phase3b.models import (
        InventoryBalance,
        InventoryMovement,
        Warehouse,
        WarehouseLocation,
    )

    balance = await db.scalar(
        select(InventoryBalance)
        .where(InventoryBalance.tenant_id == tenant_id, InventoryBalance.product_id == product_id)
        .order_by(InventoryBalance.on_hand.desc())
        .limit(1)
        .with_for_update()
    )
    if balance is None:
        location = (
            await db.execute(
                select(WarehouseLocation.id, WarehouseLocation.warehouse_id)
                .join(Warehouse, Warehouse.id == WarehouseLocation.warehouse_id)
                .where(WarehouseLocation.tenant_id == tenant_id, WarehouseLocation.active)
                .order_by(Warehouse.code, WarehouseLocation.code)
                .limit(1)
            )
        ).first()
        if location is None:
            raise ValueError(
                "Set up a warehouse and a location (Inventory) before receiving stocked products."
            )
        balance = InventoryBalance(
            tenant_id=tenant_id,
            product_id=product_id,
            warehouse_id=location[1],
            location_id=location[0],
            on_hand=Decimal(0),
            reserved=Decimal(0),
            allocated=Decimal(0),
        )
        db.add(balance)
        await db.flush()
    balance.on_hand += quantity
    db.add(
        InventoryMovement(
            tenant_id=tenant_id,
            product_id=product_id,
            warehouse_id=balance.warehouse_id,
            location_id=balance.location_id,
            movement_type="purchase_receipt",
            quantity=quantity,
            unit_cost=unit_cost,
            idempotency_key=f"rcv-{reference}-{uuid4().hex}"[:100],
        )
    )
    await record_change(
        db,
        tenant_id,
        user_id,
        "received_into_stock",
        "product",
        str(product_id),
        {"quantity": str(quantity), "receipt": reference},
    )


# ------------------------------------------------------------------------------- API
@router.get("/low-stock")
async def list_low_stock(db: D, p: P) -> list[dict[str, Any]]:
    """Products at or below their reorder point, with how many to order."""
    return await low_stock(db, p.tenant_id)


class ReorderSettings(BaseModel):
    reorder_point: Decimal | None = Field(default=None, ge=0)
    reorder_quantity: Decimal | None = Field(default=None, gt=0)


@router.put("/products/{product_id}")
async def set_reorder(product_id: UUID, body: ReorderSettings, db: D, p: P) -> dict[str, Any]:
    """Set (or clear, with nulls) when a product should be reordered and how many."""
    from flowforge.phase3b.models import Product

    product = await db.scalar(
        select(Product).where(Product.id == product_id, Product.tenant_id == p.tenant_id)
    )
    if product is None:
        raise HTTPException(404, "Product not found")
    before = {
        "reorder_point": None if product.reorder_point is None else str(product.reorder_point),
        "reorder_quantity": None
        if product.reorder_quantity is None
        else str(product.reorder_quantity),
    }
    product.reorder_point = body.reorder_point
    product.reorder_quantity = body.reorder_quantity
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "reorder_point_set",
        "product",
        str(product.id),
        {"before": before, "after": body.model_dump(mode="json")},
    )
    await db.commit()
    return {
        "product_id": str(product.id),
        "reorder_point": None if body.reorder_point is None else str(body.reorder_point),
        "reorder_quantity": None if body.reorder_quantity is None else str(body.reorder_quantity),
    }
