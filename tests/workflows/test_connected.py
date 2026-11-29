"""One connected system: a sales order takes stock off the shelf, low stock reaches
purchasing, receiving a purchase order puts stock back (and fills orders waiting for it),
shipping posts revenue to the books, and every step is in the audit trail."""

from decimal import Decimal
from typing import Any

from .conftest import IN_PERIOD, Harness
from .test_ar_order_to_cash import _balance, _customer, _stocked_product


async def _vendor(h: Harness) -> str:
    party = await h.organization("Acme Supply Co")
    vendor = await h.post(
        "/api/v3/vendors",
        json={"party_id": party, "default_currency": "USD", "ap_account_id": h.accounts["ap"]},
    )
    return str(vendor["id"])


async def _order(h: Harness, customer: str, product: str, qty: str) -> dict[str, Any]:
    order: dict[str, Any] = await h.post(
        "/api/v3b/orders",
        json={
            "customer_id": customer,
            "ledger_id": h.ledger_id,
            "period_id": h.period_id,
            "order_date": IN_PERIOD.isoformat(),
            "lines": [{"product_id": product, "quantity": qty, "unit_price": "10.00"}],
            "auto_reserve": True,
        },
    )
    return order


async def _audit(h: Harness, action: str, resource: str) -> list[Any]:
    return await h.sql(
        "SELECT resource_id, payload FROM audit_entries WHERE action = :a AND resource_type = :r",
        a=action,
        r=resource,
    )


async def test_order_stock_purchasing_books_and_audit_are_connected(harness: Harness) -> None:
    h = harness
    customer = await _customer(h, "Globex Retail Inc", "100000")
    product, _, _ = await _stocked_product(h, on_hand="30")
    await h.client.put(
        f"/api/v1/replenishment/products/{product}",
        json={"reorder_point": "10", "reorder_quantity": "25"},
        headers=h.owner,
    )
    low = (await h.client.get("/api/v1/replenishment/low-stock", headers=h.owner)).json()
    assert low == []

    # Sales creates an order: the stock is reserved at once.
    order = await _order(h, customer, product, "22")
    assert order["status"] == "reserved"
    assert await _balance(h, product) == (Decimal("30"), Decimal("22"))

    # 8 left available, under the reorder point of 10: purchasing sees it.
    low = (await h.client.get("/api/v1/replenishment/low-stock", headers=h.owner)).json()
    assert [(x["product_id"], x["available"], x["suggested_quantity"]) for x in low] == [
        (product, "8.0000", "25.0000")
    ]
    assert await _audit(h, "low_stock", "product")

    # An order bigger than what is left waits for stock (and shows as waiting).
    waiting = await _order(h, customer, product, "15")
    assert waiting["status"] == "approved"
    low = (await h.client.get("/api/v1/replenishment/low-stock", headers=h.owner)).json()
    assert low[0]["waiting_for_orders"] == "15.0000"
    assert Decimal(low[0]["suggested_quantity"]) >= Decimal("17")  # 15 waiting + back over 10

    # Purchasing orders it for the product; receiving puts it into stock and the waiting
    # order is reserved automatically.
    vendor = await _vendor(h)
    po = await h.post(
        "/api/v3/purchase-orders",
        json={
            "vendor_id": vendor,
            "currency_code": "USD",
            "order_date": IN_PERIOD.isoformat(),
            "lines": [
                {
                    "description": "Gadget",
                    "quantity": "25",
                    "unit_price": "6.00",
                    "expense_account_id": h.accounts["inventory"],
                    "product_id": product,
                }
            ],
        },
    )
    low = (await h.client.get("/api/v1/replenishment/low-stock", headers=h.owner)).json()
    assert low[0]["on_order"] == "25.0000"
    await h.post(f"/api/v3/purchase-orders/{po['id']}/submit")
    await h.post(f"/api/v3/purchase-orders/{po['id']}/approve", as_approver=True)
    line = (
        await h.sql("SELECT id FROM purchase_order_lines WHERE purchase_order_id = :p", p=po["id"])
    )[0][0]
    await h.post(
        "/api/v3/goods-receipts",
        json={
            "purchase_order_id": po["id"],
            "receipt_date": IN_PERIOD.isoformat(),
            "lines": [{"po_line_id": str(line), "quantity": "25"}],
        },
    )
    assert await _balance(h, product) == (Decimal("55"), Decimal("37"))
    status = await h.sql("SELECT status FROM sales_orders WHERE id = :o", o=waiting["id"])
    assert status[0][0] == "reserved"
    assert await _audit(h, "received_into_stock", "product")
    # 55 on hand - 37 reserved = 18 available, above the reorder point again.
    low = (await h.client.get("/api/v1/replenishment/low-stock", headers=h.owner)).json()
    assert low == []

    # Shipping invoices the customer and accounting records the revenue.
    revenue_before = await h.account_balance("revenue")
    await h.post(
        f"/api/v3b/orders/{order['id']}/ship-invoice",
        params={"ship_date": IN_PERIOD.isoformat(), "due_date": "2026-02-14"},
    )
    assert abs(await h.account_balance("revenue") - revenue_before) == Decimal("220.00")
    await h.assert_ledger_integrity()


async def test_every_change_is_in_the_audit_trail(harness: Harness) -> None:
    """Operations that do not write their own audit entry get one automatically."""
    h = harness
    warehouse = await h.post("/api/v3b/warehouses", json={"code": "W2", "name": "Second"})
    rows = await _audit(h, "created", "warehouse")
    assert [r[0] for r in rows] == [warehouse["id"]]
    assert rows[0][1]["request"] == "POST /api/v3b/warehouses"
    # An operation that writes its own entry is not recorded twice.
    vendor = await _vendor(h)
    po = await h.post(
        "/api/v3/purchase-orders",
        json={
            "vendor_id": vendor,
            "currency_code": "USD",
            "order_date": IN_PERIOD.isoformat(),
            "lines": [
                {
                    "description": "Paper",
                    "quantity": "1",
                    "unit_price": "5",
                    "expense_account_id": h.accounts["expense"],
                }
            ],
        },
    )
    assert len(await _audit(h, "created", "purchase_order")) == 1
    await h.post(f"/api/v3/purchase-orders/{po['id']}/submit")
    # Failed changes are not recorded as changes.
    before = await h.audit_count()
    await h.post("/api/v3b/warehouses", json={"code": "W2"}, expect=422)
    assert await h.audit_count() == before
    # The screen shows details and finds changes by search.
    found = (await h.client.get("/api/v1/audit", params={"q": "warehouse"}, headers=h.owner)).json()
    assert found and all("details" in r for r in found)
    assert any(r["resource_id"] == warehouse["id"] for r in found)
