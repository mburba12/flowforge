"""Concurrent document creation in one tenant gets distinct numbers (no unique-key collisions)."""

import asyncio

from .conftest import IN_PERIOD, Harness
from .test_ar_order_to_cash import _customer, _stocked_product


async def test_concurrent_parties_get_distinct_numbers(harness: Harness) -> None:
    h = harness
    responses = await asyncio.gather(
        *(
            h.client.post("/api/v2/organizations", headers=h.owner, json={"legal_name": f"Org {i}"})
            for i in range(12)
        )
    )
    assert [r.status_code for r in responses] == [201] * 12, [r.text for r in responses]
    numbers = [r[0] for r in await h.sql("SELECT party_number FROM parties")]
    assert len(numbers) == len(set(numbers)) == 12


async def test_concurrent_orders_get_distinct_numbers(harness: Harness) -> None:
    h = harness
    customer_id = await _customer(h, "Busy Buyer", "100000")
    product_id, _, _ = await _stocked_product(h)
    body = {
        "customer_id": customer_id,
        "ledger_id": h.ledger_id,
        "period_id": h.period_id,
        "order_date": IN_PERIOD.isoformat(),
        "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "10.00"}],
    }
    responses = await asyncio.gather(
        *(h.client.post("/api/v3b/orders", headers=h.owner, json=body) for _ in range(6))
    )
    assert [r.status_code for r in responses] == [201] * 6, [r.text for r in responses]
    numbers = [r[0] for r in await h.sql("SELECT order_number FROM sales_orders")]
    assert len(numbers) == len(set(numbers)) == 6


async def test_concurrent_postings_to_new_account_balances(harness: Harness) -> None:
    """Many journals posting at once to accounts with no balance row yet all succeed and
    the trial balance matches (found by the demo-data stress run: uq_account_balance)."""
    h = harness
    from .test_gl_journal_controls import _journal

    journals = [
        await h.post("/api/v2/journals", json=_journal(h, "10.00", "10.00")) for _ in range(8)
    ]
    for j in journals:
        await h.post(f"/api/v2/journals/{j['id']}/approve", as_approver=True)
    responses = await asyncio.gather(
        *(h.client.post(f"/api/v2/journals/{j['id']}/post", headers=h.approver) for j in journals)
    )
    assert [r.status_code for r in responses] == [200] * 8, [r.text for r in responses]
    await h.assert_ledger_integrity()
    assert await h.account_balance("cash") == 80


async def test_concurrent_reservations_do_not_deadlock(harness: Harness) -> None:
    """Orders reserving the same two products in opposite line order at once all succeed."""
    h = harness
    customer_id = await _customer(h, "Two Product Buyer", "100000")
    first, warehouse, location = await _stocked_product(h)
    second = await h.post(
        "/api/v3b/products",
        json={
            "sku": "SKU-200",
            "name": "Doohickey",
            "base_uom": "EA",
            "sales_price": "5.00",
            "standard_cost": "2.00",
            "inventory_account_id": h.accounts["inventory"],
            "cogs_account_id": h.accounts["cogs"],
        },
    )
    await h.post(
        "/api/v3b/inventory/adjust",
        json={
            "product_id": second["id"],
            "warehouse_id": warehouse,
            "location_id": location,
            "quantity": "50",
            "unit_cost": "2.00",
            "idempotency_key": "second-stock",
        },
    )
    orders = []
    for i in range(8):
        pair = [first, second["id"]] if i % 2 else [second["id"], first]
        orders.append(
            await h.post(
                "/api/v3b/orders",
                json={
                    "customer_id": customer_id,
                    "ledger_id": h.ledger_id,
                    "period_id": h.period_id,
                    "order_date": IN_PERIOD.isoformat(),
                    "lines": [
                        {"product_id": p, "quantity": "1", "unit_price": "10.00"} for p in pair
                    ],
                },
            )
        )
    responses = await asyncio.gather(
        *(h.client.post(f"/api/v3b/orders/{o['id']}/reserve", headers=h.owner) for o in orders)
    )
    assert [r.status_code for r in responses] == [200] * 8, [r.text for r in responses]
