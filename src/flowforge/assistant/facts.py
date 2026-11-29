"""Krov AI's view of the signed-in person's data.

Every lookup is an ordinary read of the app's own API made with the person's own sign-in
token, so it passes the same permission checks and workspace isolation as the screens:
Krov AI can never see more than the person asking. Results are summarised in a few lines
for the model; nothing is stored.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Awaitable, Callable
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

Get = Callable[[str, dict[str, Any] | None], Awaitable[Any]]


class NoAccess(Exception):
    """The person may not read this (403) or it does not exist here (404)."""


def money(value: Any, currency: str = "USD") -> str:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)
    sign = "-" if d < 0 else ""
    symbol = "$" if currency == "USD" else f"{currency} "
    return f"{sign}{symbol}{abs(d):,.2f}"


def _items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        return list(payload.get("items") or [])
    return list(payload or [])


async def bank(get: Get, _q: str) -> list[str]:
    overview = await get("/api/v1/banking/overview", None)
    lines = []
    for t in overview.get("totals", []):
        lines.append(
            f"Cash in all bank accounts: {money(t['cash'], t['currency'])}; owed on cards/loans: {money(t['owed'], t['currency'])}."
        )
    for a in overview.get("accounts", [])[:8]:
        bal = a.get("current_balance")
        kind = "owed" if a.get("owed") else "balance"
        lines.append(
            f"Account {a.get('name')}{' ••' + a['mask'] if a.get('mask') else ''}: {kind} {money(bal, a.get('currency', 'USD')) if bal is not None else 'unknown'}."
        )
    txns = await get("/api/v1/banking/transactions", {"limit": 5})
    for t in txns[:5]:
        amount = (
            f"in {money(t['money_in'])}"
            if t.get("money_in")
            else f"out {money(t.get('money_out'))}"
        )
        lines.append(
            f"Recent transaction {t.get('date')}: {t.get('description')} ({t.get('account')}) {amount}."
        )
    return lines or ["No bank accounts are connected or imported yet."]


async def _aging(get: Get, path: str, who: str) -> list[str]:
    aging = await get(path, None)
    buckets = ", ".join(
        f"{k.replace('_', ' ')}: {money(v)}" for k, v in (aging.get("buckets") or {}).items()
    )
    return [f"{who}: {money(aging.get('total_open', 0))} open in total ({buckets})."]


async def _largest(
    get: Get, open_path: str, party_key: str, resource: str, number_key: str
) -> list[str]:
    """The five largest open balances, by name (customers or vendors)."""
    items = await get(open_path, {"limit": 200})
    totals: dict[str, Decimal] = {}
    for item in items:
        pid = str(item.get(party_key))
        totals[pid] = totals.get(pid, Decimal(0)) + Decimal(str(item.get("open_amount") or 0))
    lines = []
    for pid, amount in sorted(totals.items(), key=lambda kv: -kv[1])[:5]:
        name = pid
        row = _items(
            await get(f"/api/v1/business/{resource}", {"field": "id", "value": pid, "limit": 1})
        )
        if row:
            name = str(row[0].get(number_key) or pid)
            party = _items(
                await get(
                    "/api/v1/business/parties",
                    {"field": "id", "value": str(row[0].get("party_id")), "limit": 1},
                )
            )
            if party and party[0].get("display_name"):
                name = f"{party[0]['display_name']} ({name})"
        lines.append(f"{name}: {money(amount)} open.")
    return lines


async def receivables(get: Get, _q: str) -> list[str]:
    lines = await _aging(get, "/api/v3b/aging", "Customers owe you")
    customers = await get("/api/v1/business/customers", {"limit": 1})
    lines.append(f"Customers on file: {customers.get('total', 0)}. Largest open customer balances:")
    lines.extend(
        await _largest(get, "/api/v3b/open-items", "customer_id", "customers", "customer_number")
    )
    return lines


async def payables(get: Get, _q: str) -> list[str]:
    lines = await _aging(get, "/api/v3/aging", "You owe vendors")
    vendors = await get("/api/v1/business/vendors", {"limit": 1})
    lines.append(f"Vendors on file: {vendors.get('total', 0)}. Largest open vendor balances:")
    lines.extend(await _largest(get, "/api/v3/open-items", "vendor_id", "vendors", "vendor_number"))
    return lines


_SKU = re.compile(r"\b[A-Za-z]{1,6}-?\d{1,8}[A-Za-z0-9-]*\b")


async def inventory(get: Get, q: str) -> list[str]:
    lines: list[str] = []
    for token in dict.fromkeys(_SKU.findall(q)):
        for sku in dict.fromkeys((token, token.upper())):
            found = _items(
                await get("/api/v1/business/products", {"field": "sku", "value": sku, "limit": 1})
            )
            if not found:
                continue
            p = found[0]
            stock = _items(
                await get(
                    "/api/v1/business/inventory",
                    {"field": "product_id", "value": p["id"], "limit": 50},
                )
            )
            on_hand = sum((Decimal(str(s.get("on_hand") or 0)) for s in stock), Decimal(0))
            reserved = sum((Decimal(str(s.get("reserved") or 0)) for s in stock), Decimal(0))
            lines.append(
                f"Product {p.get('sku')} {p.get('name')}: on hand {on_hand.normalize():f}, reserved {reserved.normalize():f}, "
                f"in {len(stock)} location(s); price {money(p.get('sales_price'))}, standard cost {money(p.get('standard_cost'))}."
            )
            break
    products = await get("/api/v1/business/products", {"limit": 1})
    stock = await get("/api/v1/business/inventory", {"limit": 200})
    rows = _items(stock)
    lines.append(
        f"Products on file: {products.get('total', 0)}; stock lines: {stock.get('total', 0)}."
    )
    if rows and not lines[:-1]:
        total = sum((Decimal(str(r.get("on_hand") or 0)) for r in rows), Decimal(0))
        zero = sum(1 for r in rows if Decimal(str(r.get("on_hand") or 0)) <= 0)
        lines.append(
            f"Units on hand (first {len(rows)} stock lines): {total.normalize():f}; lines at zero: {zero}."
        )
    return lines


async def payroll(get: Get, _q: str) -> list[str]:
    runs = _items(await get("/api/v1/business/payroll-runs", {"limit": 200}))
    workers = await get("/api/v1/business/workers", {"limit": 1})
    status = Counter(str(r.get("status")) for r in runs)
    lines = [
        f"Workers on file: {workers.get('total', 0)}. Payroll runs: {len(runs)} ({', '.join(f'{k}: {v}' for k, v in status.items()) or 'none'})."
    ]
    latest = sorted(runs, key=lambda r: str(r.get("created_at") or ""), reverse=True)[:3]
    for r in latest:
        lines.append(f"Run {r.get('run_number') or r.get('id')}: status {r.get('status')}.")
    return lines


async def shipments(get: Get, _q: str) -> list[str]:
    data = await get("/api/v1/shipping/shipments", {"status": "active", "limit": 5})
    counts = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in (data.get("counts") or {}).items())
    lines = [f"Shipment counts: {counts or 'none'}."]
    for s in data.get("shipments", [])[:5]:
        lines.append(
            f"{s.get('carrier_name')} {s.get('tracking_number')}: {s.get('status')}{', arrives ' + s['estimated_delivery'] if s.get('estimated_delivery') else ''}{' (ref ' + s['reference'] + ')' if s.get('reference') else ''}."
        )
    return lines


async def accounting(get: Get, _q: str) -> list[str]:
    journals = _items(await get("/api/v1/business/journals", {"limit": 200}))
    status = Counter(str(j.get("status")) for j in journals)
    periods = _items(await get("/api/v1/business/accounting_periods", {"limit": 200}))
    open_periods = [p.get("period_code") for p in periods if p.get("status") == "open"]
    return [
        f"Journals (latest {len(journals)}): "
        + (", ".join(f"{k}: {v}" for k, v in status.items()) or "none")
        + ".",
        f"Open accounting periods: {', '.join(map(str, open_periods[:6])) or 'none'}.",
    ]


async def billing(get: Get, _q: str) -> list[str]:
    s = await get("/api/v1/account-billing/summary", None)
    if s.get("exempt"):
        return ["This workspace is not billed."]
    est = s.get("estimate") or {}
    total = est.get("total") or est.get("amount_due") or "0"
    lines = [
        f"This month so far: {s.get('so_far', {}).get('storage_gb')} GB stored, {s.get('so_far', {}).get('requests')} requests; estimated bill {money(total)}.",
        f"Card on file: {'yes' if s.get('card') else 'no'}; the card is charged {s.get('charge_after_business_days', 3)} business days after the monthly invoice.",
    ]
    rates = s.get("rates") or {}
    if rates:
        lines.append(
            f"Prices: storage {money(rates.get('storage_gb_month'))} per GB-month; {money(rates.get('per_1k_requests'))} per 1,000 requests."
        )
    return lines


async def people(get: Get, _q: str) -> list[str]:
    users = await get("/api/v1/business/users", {"limit": 1})
    return [f"People who can sign in to this workspace: {users.get('total', 0)}."]


async def taxes(get: Get, _q: str) -> list[str]:
    returns = _items(await get("/api/v1/business/tax-returns", {"limit": 200}))
    status = Counter(str(r.get("status")) for r in returns)
    return [
        f"Tax returns: {len(returns)} ({', '.join(f'{k}: {v}' for k, v in status.items()) or 'none'})."
    ]


# (name, trigger words, lookup)
LOOKUPS: list[tuple[str, tuple[str, ...], Callable[[Get, str], Awaitable[list[str]]]]] = [
    (
        "bank accounts",
        ("bank", "cash", "balance", "transaction", "deposit", "statement", "money"),
        bank,
    ),
    (
        "customers and receivables",
        ("customer", "owe me", "owes", "receivable", "invoice", "overdue", "collect", "ar "),
        receivables,
    ),
    (
        "vendors and bills",
        ("vendor", "supplier", "bill", "payable", "i owe", "we owe", "ap "),
        payables,
    ),
    (
        "inventory",
        ("stock", "inventory", "sku", "product", "on hand", "warehouse", "item"),
        inventory,
    ),
    ("payroll", ("payroll", "employee", "worker", "paycheck", "salary", "wage", "staff"), payroll),
    (
        "shipments",
        ("ship", "package", "tracking", "deliver", "carrier", "fedex", "ups", "usps", "dhl"),
        shipments,
    ),
    (
        "accounting",
        ("journal", "ledger", "period", "posted", "accounting", "trial balance"),
        accounting,
    ),
    (
        "billing",
        (
            "bill me",
            "my bill",
            "cost",
            "price",
            "pricing",
            "charge",
            "invoice from krov",
            "usage",
            "plan",
        ),
        billing,
    ),
    ("users", ("user", "people", "who can sign", "team", "members"), people),
    ("taxes", ("tax", "return", "remit"), taxes),
]
_OVERVIEW = (
    "how is",
    "how are",
    "summary",
    "overview",
    "doing",
    "status of",
    "what's happening",
    "my business",
    "my company",
)


_HOW_TO = re.compile(
    r"^\s*(how (do|can|to|should)|where (do|can|is)|what (is|are|does)|can i|is there|explain|show me how)\b"
)
_ABOUT_MINE = re.compile(r"\b(my|our|we have|do i have|how (much|many))\b")


def pick(question: str) -> list[str]:
    q = f" {question.lower()} "
    # "How do I import a statement?" needs the guide, not the company's figures.
    if _HOW_TO.match(question.lower()) and not _ABOUT_MINE.search(question.lower()):
        return []
    chosen = [name for name, words, _ in LOOKUPS if any(w in q for w in words)]
    if not chosen and any(w in q for w in _OVERVIEW):
        chosen = ["bank accounts", "customers and receivables", "vendors and bills"]
    return chosen[:3]


async def gather(
    client: httpx.AsyncClient, token: str, question: str
) -> tuple[list[str], list[str]]:
    """(the lookups made, fact lines) for a question."""
    headers = {"Authorization": token}

    async def get(path: str, params: dict[str, Any] | None) -> Any:
        response = await client.get(path, params=params, headers=headers)
        if response.status_code in (401, 403, 404):
            raise NoAccess(path)
        response.raise_for_status()
        return response.json()

    names = pick(question)
    lines: list[str] = []
    for name in names:
        lookup = next(fn for n, _, fn in LOOKUPS if n == name)
        try:
            lines.extend(await lookup(get, question))
        except NoAccess:
            lines.append(f"(The person's role does not allow reading {name}.)")
        except (httpx.HTTPError, KeyError, ValueError, TypeError, InvalidOperation):
            lines.append(f"({name} could not be read just now.)")
    return names, lines
