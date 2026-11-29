"""Fill a workspace with a year of realistic, random demo data through the public API.

Every record goes through the same endpoints and rules as a person would use (balanced
journals, approvals, stock reservations, payroll calculation), so the books add up.

    DEMO_API=http://127.0.0.1:8000 DEMO_TENANT=<id> DEMO_USER=<id> DEMO_SCALE=10 \
        python -m flowforge.demo.generator

DEMO_SCALE 1 = a small business (25 customers, 40 products, ...); 10 = busy company.
Tokens are minted for DEMO_USER with the server's signing key (run where the API's
FLOWFORGE_JWT_SECRET is set, e.g. inside the API container) and renewed every 20 minutes.
Re-running adds more data; it never edits or deletes anything.
"""

import asyncio
import calendar
import os
import random
import sys
import time
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import httpx

from flowforge.core.security import create_access_token

API = os.environ.get("DEMO_API", "http://127.0.0.1:8000").rstrip("/")
TENANT = os.environ["DEMO_TENANT"]
USER = os.environ["DEMO_USER"]
SCALE = max(1, int(os.environ.get("DEMO_SCALE", "1")))
YEAR = int(os.environ.get("DEMO_YEAR", "2026"))
LAST_MONTH = int(os.environ.get("DEMO_LAST_MONTH", "11"))  # activity through this month
SEED = int(os.environ.get("DEMO_SEED", "20261128"))
rng = random.Random(SEED)
CENT = Decimal("0.01")

FIRST = "Olivia Liam Emma Noah Ava Elijah Sophia James Mia Lucas Amelia Mason Harper Ethan Evelyn Logan Abigail Aiden Emily Jackson Ella Sebastian Madison Mateo Scarlett Henry Grace Owen Chloe Daniel Lily Samuel Aria Michael Zoey Carter Nora Wyatt Riley Jayden Hannah Leo Layla Julian Zoe Levi Stella Isaac Natalie Gabriel Leah".split()
LAST = "Smith Johnson Williams Brown Jones Garcia Miller Davis Rodriguez Martinez Hernandez Lopez Gonzalez Wilson Anderson Thomas Taylor Moore Jackson Martin Lee Perez Thompson White Harris Sanchez Clark Ramirez Lewis Robinson Walker Young Allen King Wright Scott Torres Nguyen Hill Flores Green Adams Nelson Baker Hall Rivera Campbell Mitchell Carter Roberts".split()
WORDS = "Summit Harbor Pine Cedar Granite Blue Iron Maple River Copper Northern Golden Prairie Lakeside Redwood Silver Oak Coastal Eagle Highland Valley Liberty Pioneer Atlas Beacon Crescent Evergreen Falcon Horizon Keystone Meridian Orchard Pinnacle Quarry Riverside Sterling Union Vista Willow".split()
KINDS = "Supply Logistics Retail Foods Outfitters Hardware Builders Market Distributors Industries Trading Goods Tools Labs Works Partners Brands Studio Co".split()
SUFFIX = ["LLC", "Inc", "Co", "Group", "Ltd"]
PRODUCTS = [
    ("Widget", "12.00", "6.40"),
    ("Gadget", "24.50", "13.10"),
    ("Bracket", "4.75", "2.05"),
    ("Valve", "38.00", "21.50"),
    ("Sensor", "59.00", "31.00"),
    ("Cable", "9.99", "3.80"),
    ("Panel", "120.00", "68.00"),
    ("Pump", "249.00", "141.00"),
    ("Filter", "18.50", "8.20"),
    ("Hinge", "3.25", "1.30"),
    ("Motor", "189.00", "104.00"),
    ("Gasket", "2.40", "0.90"),
    ("Switch", "14.00", "6.70"),
    ("Bearing", "7.80", "3.40"),
    ("Clamp", "5.60", "2.30"),
    ("Fitting", "6.90", "2.95"),
    ("Controller", "310.00", "172.00"),
    ("Lamp", "29.00", "13.50"),
]
VARIANTS = ["Mini", "Standard", "Pro", "Max", "Lite", "XL", "Heavy-Duty", "Compact", "Plus", "Eco"]
EXPENSES = [
    ("Office rent", "6000", "3800.00", "4800.00"),
    ("Electric utility", "6000", "420.00", "980.00"),
    ("Internet and phones", "6000", "180.00", "260.00"),
    ("Insurance premium", "6000", "640.00", "720.00"),
    ("Software subscriptions", "6000", "300.00", "900.00"),
    ("Marketing campaign", "6000", "500.00", "4200.00"),
]


def money(value: float | Decimal) -> str:
    return str(Decimal(str(value)).quantize(CENT, ROUND_HALF_UP))


def company() -> str:
    return f"{rng.choice(WORDS)} {rng.choice(KINDS)} {rng.choice(SUFFIX)}"


def months() -> list[int]:
    return list(range(1, LAST_MONTH + 1))


def day_in(month: int, lo: int = 1, hi: int | None = None) -> date:
    last = calendar.monthrange(YEAR, month)[1]
    return date(YEAR, month, rng.randint(lo, min(hi or last, last)))


class Api:
    def __init__(self) -> None:
        self.client = httpx.AsyncClient(base_url=API, timeout=httpx.Timeout(60.0))
        self.sem = asyncio.Semaphore(int(os.environ.get("DEMO_CONCURRENCY", "6")))
        self.token = ""
        self.minted = 0.0
        self.calls = 0
        self.errors: dict[str, int] = {}

    def auth(self) -> dict[str, str]:
        if time.time() - self.minted > 20 * 60:
            self.token = create_access_token(USER, TENANT, mfa=True)
            self.minted = time.time()
        return {"Authorization": f"Bearer {self.token}"}

    async def call(self, method: str, path: str, *, quiet: bool = False, **kw: Any) -> Any:
        async with self.sem:
            for attempt in range(3):
                try:
                    r = await self.client.request(method, path, headers=self.auth(), **kw)
                    break
                except httpx.HTTPError:
                    if attempt == 2:
                        raise
                    await asyncio.sleep(1 + attempt)
        self.calls += 1
        if r.status_code >= 400:
            key = f"{method} {path.split('?')[0].rsplit('/', 1)[0] if '{' not in path else path} {r.status_code}"
            self.errors[key] = self.errors.get(key, 0) + 1
            if not quiet:
                print(f"  ! {method} {path} -> {r.status_code}: {r.text[:200]}", flush=True)
            return None
        return r.json() if r.content else {}

    async def post(self, path: str, **kw: Any) -> Any:
        return await self.call("POST", path, **kw)

    async def rows(self, table: str, field: str, value: str) -> list[dict[str, Any]]:
        page = await self.call(
            "GET",
            f"/api/v1/business/{table}",
            params={"field": field, "value": value, "limit": 200},
        )
        return list((page or {}).get("items", []))


async def gather(tasks: list[Any]) -> list[Any]:
    return list(await asyncio.gather(*tasks))


class Demo:
    def __init__(self, api: Api) -> None:
        self.api = api
        self.accounts: dict[str, str] = {}
        self.periods: dict[int, str] = {}
        self.ledger = ""
        self.customers: list[str] = []
        self.vendors: list[str] = []
        self.products: list[dict[str, Any]] = []
        self.warehouse = ""
        self.location = ""
        self.workers: list[str] = []

    def acct(self, key: str) -> str:
        return self.accounts[key]

    # -------------------------------------------------------------- books
    async def ledger_setup(self) -> None:
        api = self.api
        await api.post("/api/v2/currencies", json={"code": "USD", "name": "US Dollar"}, quiet=True)
        cal = await api.post(
            "/api/v2/fiscal-calendars", json={"name": f"FY{YEAR}", "start_month": 1}
        )
        for m in range(1, 13):
            last = calendar.monthrange(YEAR, m)[1]
            p = await api.post(
                "/api/v2/accounting-periods",
                json={
                    "calendar_id": cal["id"],
                    "period_code": f"{YEAR}-{m:02d}",
                    "start_date": f"{YEAR}-{m:02d}-01",
                    "end_date": f"{YEAR}-{m:02d}-{last}",
                },
            )
            self.periods[m] = p["id"]
        ledger = await api.post(
            "/api/v2/ledgers", json={"code": "GL", "name": "General Ledger", "base_currency": "USD"}
        )
        self.ledger = ledger["id"]
        chart = {
            "cash": ("1000", "Operating Cash", "asset", "debit"),
            "ar": ("1100", "Accounts Receivable", "asset", "debit"),
            "inventory": ("1200", "Inventory", "asset", "debit"),
            "ap": ("2000", "Accounts Payable", "liability", "credit"),
            "employee_tax_payable": ("2100", "Employee Taxes Payable", "liability", "credit"),
            "employer_tax_payable": ("2110", "Employer Taxes Payable", "liability", "credit"),
            "deductions_payable": ("2120", "Benefit Deductions Payable", "liability", "credit"),
            "net_pay_payable": ("2130", "Net Pay Payable", "liability", "credit"),
            "equity": ("3000", "Owner Equity", "equity", "credit"),
            "revenue": ("4000", "Product Sales", "revenue", "credit"),
            "cogs": ("5000", "Cost of Goods Sold", "expense", "debit"),
            "expense": ("6000", "Operating Expenses", "expense", "debit"),
            "wages": ("6100", "Wages", "expense", "debit"),
            "employer_tax_expense": ("6110", "Employer Payroll Taxes", "expense", "debit"),
        }
        for key, (code, name, kind, normal) in chart.items():
            a = await api.post(
                "/api/v2/accounts",
                json={
                    "ledger_id": self.ledger,
                    "account_code": code,
                    "name": name,
                    "account_type": kind,
                    "normal_balance": normal,
                    "posting_allowed": True,
                },
            )
            self.accounts[key] = a["id"]
        print(f"books: ledger, 12 periods, {len(chart)} accounts", flush=True)

    async def journal(
        self, when: date, description: str, debit: str, credit: str, amount: str
    ) -> None:
        api = self.api
        j = await api.post(
            "/api/v2/journals",
            json={
                "ledger_id": self.ledger,
                "period_id": self.periods[when.month],
                "journal_date": when.isoformat(),
                "description": description,
                "lines": [
                    {
                        "account_id": self.acct(debit),
                        "debit": amount,
                        "credit": "0",
                        "currency_code": "USD",
                    },
                    {
                        "account_id": self.acct(credit),
                        "debit": "0",
                        "credit": amount,
                        "currency_code": "USD",
                    },
                ],
            },
        )
        if j and await api.post(f"/api/v2/journals/{j['id']}/approve"):
            await api.post(f"/api/v2/journals/{j['id']}/post")

    async def journals(self) -> None:
        await self.journal(
            date(YEAR, 1, 2), "Owner capital contribution", "cash", "equity", money(250000 * SCALE)
        )
        tasks = []
        for m in months():
            for name, _, lo, hi in EXPENSES:
                amount = money(rng.uniform(float(lo), float(hi)) * (1 + (SCALE - 1) * 0.3))
                tasks.append(
                    self.journal(
                        day_in(m, 1, 10),
                        f"{name} - {calendar.month_name[m]}",
                        "expense",
                        "cash",
                        amount,
                    )
                )
        await gather(tasks)
        print(f"journals: {len(tasks) + 1} posted", flush=True)

    # -------------------------------------------------------------- parties
    async def org(self, name: str) -> str | None:
        party = await self.api.post("/api/v2/organizations", json={"legal_name": name})
        return party["id"] if party else None

    async def make_customer(self) -> None:
        pid = await self.org(company())
        if pid:
            c = await self.api.post(
                "/api/v3b/customers",
                json={
                    "party_id": pid,
                    "default_currency": "USD",
                    "ar_account_id": self.acct("ar"),
                    "revenue_account_id": self.acct("revenue"),
                    "credit_limit": money(rng.choice([25000, 50000, 100000, 250000]) * SCALE),
                },
            )
            if c:
                self.customers.append(c["id"])

    async def make_vendor(self) -> None:
        pid = await self.org(company())
        if pid:
            v = await self.api.post(
                "/api/v3/vendors",
                json={"party_id": pid, "default_currency": "USD", "ap_account_id": self.acct("ap")},
            )
            if v:
                self.vendors.append(v["id"])

    async def parties(self) -> None:
        await gather([self.make_customer() for _ in range(25 * SCALE)])
        await gather([self.make_vendor() for _ in range(12 * SCALE)])
        print(f"customers: {len(self.customers)}, vendors: {len(self.vendors)}", flush=True)

    # -------------------------------------------------------------- products and stock
    async def make_product(self, n: int) -> None:
        base, price, cost = PRODUCTS[n % len(PRODUCTS)]
        variant = VARIANTS[(n // len(PRODUCTS)) % len(VARIANTS)]
        bump = Decimal(1) + Decimal(n // (len(PRODUCTS) * len(VARIANTS))) / 10
        price_d, cost_d = Decimal(price) * bump, Decimal(cost) * bump
        p = await self.api.post(
            "/api/v3b/products",
            json={
                "sku": f"SKU-{1000 + n}",
                "name": f"{base} {variant}",
                "base_uom": "EA",
                "sales_price": money(price_d),
                "standard_cost": money(cost_d),
                "inventory_account_id": self.acct("inventory"),
                "cogs_account_id": self.acct("cogs"),
            },
        )
        if not p:
            return
        qty = rng.randint(400, 1200) * SCALE
        ok = await self.api.post(
            "/api/v3b/inventory/adjust",
            json={
                "product_id": p["id"],
                "warehouse_id": self.warehouse,
                "location_id": self.location,
                "quantity": str(qty),
                "unit_cost": money(cost_d),
                "idempotency_key": f"demo-open-{p['id']}",
                "accounting": {
                    "ledger_id": self.ledger,
                    "period_id": self.periods[1],
                    "offset_account_id": self.acct("equity"),
                    "adjustment_date": f"{YEAR}-01-01",
                },
            },
        )
        if ok:
            self.products.append({"id": p["id"], "price": price_d, "cost": cost_d, "stock": qty})

    async def catalog(self) -> None:
        api = self.api
        w = await api.post("/api/v3b/warehouses", json={"code": "MAIN", "name": "Main Warehouse"})
        self.warehouse = w["id"]
        loc = await api.post(
            "/api/v3b/locations", json={"warehouse_id": self.warehouse, "code": "A-01"}
        )
        self.location = loc["id"]
        for code, name in (
            ("EAST", "East Distribution Center"),
            ("WEST", "West Distribution Center"),
        ):
            extra = await api.post("/api/v3b/warehouses", json={"code": code, "name": name})
            if extra:
                await api.post(
                    "/api/v3b/locations", json={"warehouse_id": extra["id"], "code": "R-01"}
                )
        await gather([self.make_product(n) for n in range(40 * SCALE)])
        print(f"products: {len(self.products)} stocked in 3 warehouses", flush=True)

    # -------------------------------------------------------------- sales
    async def sale(self, month: int) -> None:
        api = self.api
        when = day_in(month)
        lines = []
        for prod in rng.sample(self.products, k=min(len(self.products), rng.randint(1, 4))):
            qty = rng.randint(1, 12)
            if prod["stock"] < qty + 5:
                continue
            prod["stock"] -= qty
            lines.append(
                {"product_id": prod["id"], "quantity": str(qty), "unit_price": money(prod["price"])}
            )
        if not lines:
            return
        order = await api.post(
            "/api/v3b/orders",
            json={
                "customer_id": rng.choice(self.customers),
                "ledger_id": self.ledger,
                "period_id": self.periods[month],
                "order_date": when.isoformat(),
                "lines": lines,
            },
        )
        if not order or order.get("status") != "approved":
            return
        if month == LAST_MONTH and rng.random() < 0.35:
            return  # some recent orders still open
        if not await api.post(f"/api/v3b/orders/{order['id']}/reserve"):
            return
        ship = min(
            when + timedelta(days=rng.randint(0, 3)),
            date(YEAR, month, calendar.monthrange(YEAR, month)[1]),
        )
        invoice = await api.post(
            f"/api/v3b/orders/{order['id']}/ship-invoice",
            params={
                "ship_date": ship.isoformat(),
                "due_date": (ship + timedelta(days=30)).isoformat(),
            },
        )
        if not invoice:
            return
        paid_chance = 0.9 if month < LAST_MONTH - 1 else 0.45
        if rng.random() > paid_chance:
            return  # leaves receivables to collect
        items = await api.rows("ar_open_items", "invoice_id", invoice["id"])
        if not items:
            return
        pay_month = min(month + rng.choice([0, 0, 1]), LAST_MONTH)
        pay_day = (
            day_in(pay_month)
            if pay_month != month
            else min(
                ship + timedelta(days=rng.randint(3, 25)),
                date(YEAR, month, calendar.monthrange(YEAR, month)[1]),
            )
        )
        await api.post(
            "/api/v3b/receipts",
            json={
                "open_item_id": items[0]["id"],
                "amount": str(items[0]["open_amount"]),
                "receipt_date": pay_day.isoformat(),
                "cash_account_id": self.acct("cash"),
                "ar_account_id": self.acct("ar"),
                "ledger_id": self.ledger,
                "period_id": self.periods[pay_day.month],
                "currency_code": "USD",
            },
        )

    async def sales(self) -> None:
        total = 0
        for m in months():
            count = int((12 + 6 * (m / 12)) * SCALE * rng.uniform(0.85, 1.15))
            await gather([self.sale(m) for _ in range(count)])
            total += count
            print(f"  sales {calendar.month_abbr[m]}: {count} orders", flush=True)
        print(f"sales orders: {total}", flush=True)

    # -------------------------------------------------------------- purchasing
    async def purchase(self, month: int) -> None:
        api = self.api
        when = day_in(month)
        chosen = rng.sample(self.products, k=min(len(self.products), rng.randint(1, 3)))
        lines = [
            {
                "description": f"Restock {p['id'][:6]}",
                "quantity": str(rng.randint(20, 120)),
                "unit_price": money(p["cost"]),
                "expense_account_id": self.acct("inventory"),
            }
            for p in chosen
        ]
        vendor = rng.choice(self.vendors)
        po = await api.post(
            "/api/v3/purchase-orders",
            json={
                "vendor_id": vendor,
                "currency_code": "USD",
                "order_date": when.isoformat(),
                "lines": lines,
            },
        )
        if (
            not po
            or not await api.post(f"/api/v3/purchase-orders/{po['id']}/submit")
            or not await api.post(f"/api/v3/purchase-orders/{po['id']}/approve")
        ):
            return
        if month == LAST_MONTH and rng.random() < 0.4:
            return  # recent orders awaiting delivery
        po_lines = sorted(
            await api.rows("purchase_order_lines", "purchase_order_id", po["id"]),
            key=lambda r: r.get("line_number", 0),
        )
        if len(po_lines) != len(lines):
            return
        got = when + timedelta(days=rng.randint(2, 8))
        got = min(got, date(YEAR, month, calendar.monthrange(YEAR, month)[1]))
        if not await api.post(
            "/api/v3/goods-receipts",
            json={
                "purchase_order_id": po["id"],
                "receipt_date": got.isoformat(),
                "lines": [
                    {"po_line_id": pl["id"], "quantity": str(pl["quantity"])} for pl in po_lines
                ],
            },
        ):
            return
        inv = await api.post(
            "/api/v3/vendor-invoices",
            json={
                "vendor_id": vendor,
                "purchase_order_id": po["id"],
                "invoice_number": f"V-{rng.randint(100000, 999999)}",
                "invoice_date": got.isoformat(),
                "due_date": (got + timedelta(days=30)).isoformat(),
                "currency_code": "USD",
                "lines": [
                    {
                        "po_line_id": pl["id"],
                        "description": pl.get("description") or "Restock",
                        "quantity": str(pl["quantity"]),
                        "unit_price": str(pl["unit_price"]),
                        "account_id": self.acct("inventory"),
                    }
                    for pl in po_lines
                ],
            },
        )
        if not inv:
            return
        await api.post(f"/api/v3/vendor-invoices/{inv['id']}/match")
        posted = await api.post(
            f"/api/v3/vendor-invoices/{inv['id']}/post",
            params={
                "ledger_id": self.ledger,
                "period_id": self.periods[got.month],
                "ap_account_id": self.acct("ap"),
            },
        )
        if not posted or rng.random() > (0.88 if month < LAST_MONTH - 1 else 0.4):
            return
        items = await api.rows("ap_open_items", "invoice_id", inv["id"])
        if items:
            pay = min(got + timedelta(days=rng.randint(5, 28)), date(YEAR, LAST_MONTH, 25))
            await api.post(
                f"/api/v3/ap/open-items/{items[0]['id']}/pay",
                params={
                    "amount": str(items[0]["open_amount"]),
                    "payment_date": pay.isoformat(),
                    "ledger_id": self.ledger,
                    "period_id": self.periods[pay.month],
                    "ap_account_id": self.acct("ap"),
                    "cash_account_id": self.acct("cash"),
                    "currency_code": "USD",
                },
            )

    async def purchasing(self) -> None:
        total = 0
        for m in months():
            count = max(2, int(3 * SCALE * rng.uniform(0.8, 1.2)))
            await gather([self.purchase(m) for _ in range(count)])
            total += count
        print(f"purchase orders: {total}", flush=True)

    # -------------------------------------------------------------- people and payroll
    async def make_worker(self) -> None:
        api = self.api
        person = await api.post(
            "/api/v2/people",
            json={"given_name": rng.choice(FIRST), "family_name": rng.choice(LAST)},
        )
        if not person:
            return
        hired = date(YEAR - rng.randint(1, 6), rng.randint(1, 12), rng.randint(1, 28))
        w = await api.post(
            "/api/v4a/workers",
            json={
                "party_id": person["id"],
                "worker_type": "employee",
                "hire_date": hired.isoformat(),
                "default_currency": "USD",
                "pay_frequency": "semimonthly",
            },
        )
        if not w:
            return
        await api.post(
            f"/api/v4a/workers/{w['id']}/compensation",
            json={
                "compensation_type": "hourly",
                "amount": money(rng.uniform(17, 58)),
                "currency_code": "USD",
                "effective_from": hired.isoformat(),
            },
        )
        self.workers.append(w["id"])

    async def payroll_run(self, group: str, month: int, half: int) -> None:
        api = self.api
        last = calendar.monthrange(YEAR, month)[1]
        start, end = (1, 15) if half == 1 else (16, last)
        period = await api.post(
            "/api/v4a/pay-periods",
            json={
                "pay_group_id": group,
                "period_code": f"{YEAR}-{month:02d}{'AB'[half - 1]}",
                "start_date": f"{YEAR}-{month:02d}-{start:02d}",
                "end_date": f"{YEAR}-{month:02d}-{end:02d}",
                "pay_date": f"{YEAR}-{month:02d}-{min(end, last):02d}",
            },
        )
        if not period:
            return
        run = await api.post(
            "/api/v4a/payroll/runs",
            json={
                "pay_group_id": group,
                "pay_period_id": period["id"],
                "ledger_id": self.ledger,
                "accounting_period_id": self.periods[month],
            },
        )
        if not run:
            return
        inputs = [
            {
                "worker_id": w,
                "regular_hours": str(rng.choice([72, 76, 80, 80, 80, 84])),
                "overtime_hours": str(rng.choice([0, 0, 0, 2, 4, 6])),
                "bonus": rng.choice(["0", "0", "0", "150.00"]),
                "pretax_deductions": money(rng.choice([0, 45, 90, 120])),
                "posttax_deductions": money(rng.choice([0, 0, 15, 25])),
                "employee_tax_rate": "0.11",
                "employer_tax_rate": "0.0765",
            }
            for w in self.workers
        ]
        if not await api.post(
            f"/api/v4a/payroll/runs/{run['id']}/calculate", json={"workers": inputs}
        ):
            return
        if month == LAST_MONTH and half == 2:
            return  # the latest run waits for approval
        if not await api.post(f"/api/v4a/payroll/runs/{run['id']}/approve"):
            return
        post = {
            "wage_expense_account_id": self.acct("wages"),
            "employer_tax_expense_account_id": self.acct("employer_tax_expense"),
            "employee_tax_payable_account_id": self.acct("employee_tax_payable"),
            "employer_tax_payable_account_id": self.acct("employer_tax_payable"),
            "deductions_payable_account_id": self.acct("deductions_payable"),
            "net_pay_payable_account_id": self.acct("net_pay_payable"),
            "currency_code": "USD",
        }
        if not await api.post(f"/api/v4a/payroll/runs/{run['id']}/post", json=post):
            return
        workers = await api.rows("payroll_run_workers", "payroll_run_id", run["id"])
        await gather(
            [
                api.post(
                    f"/api/v4a/payroll/runs/{run['id']}/payments",
                    json={
                        "worker_id": w["worker_id"],
                        "cash_account_id": self.acct("cash"),
                        "net_pay_payable_account_id": self.acct("net_pay_payable"),
                        "amount": str(w["net_pay"]),
                        "currency_code": "USD",
                    },
                )
                for w in workers
            ]
        )
        self.runs.append(
            (
                run["id"],
                month,
                sum((Decimal(str(w.get("employee_taxes", 0) or 0)) for w in workers), Decimal(0)),
            )
        )

    async def payroll(self) -> None:
        self.runs: list[tuple[str, int, Decimal]] = []
        await gather([self.make_worker() for _ in range(8 * SCALE)])
        group = await self.api.post(
            "/api/v4a/pay-groups",
            json={
                "code": "SEMI",
                "name": "Semimonthly staff",
                "pay_frequency": "semimonthly",
                "currency_code": "USD",
            },
        )
        for m in months():
            for half in (1, 2):
                await self.payroll_run(group["id"], m, half)
        print(f"employees: {len(self.workers)}, payroll runs: {2 * len(months())}", flush=True)

    async def taxes(self) -> None:
        api = self.api
        juris = await api.post(
            "/api/v4b/jurisdictions",
            json={
                "code": "US-FED",
                "name": "United States Federal",
                "level": "federal",
                "country_code": "US",
            },
        )
        if not juris:
            return
        await api.post(
            "/api/v4b/tax-rules",
            json={
                "jurisdiction_id": juris["id"],
                "code": "FIT-EE",
                "responsibility": "employee",
                "rate": "0.11",
                "effective_from": f"{YEAR}-01-01",
            },
        )
        auth = await api.post(
            "/api/v4b/authorities",
            json={
                "jurisdiction_id": juris["id"],
                "code": "IRS",
                "name": "Internal Revenue Service",
            },
        )
        if not auth:
            return
        quarters: dict[int, list[tuple[str, Decimal]]] = {}
        for run_id, month, ee_tax in self.runs:
            if ee_tax <= 0:
                continue
            due = date(YEAR, month, 1) + timedelta(days=45)
            li = await api.post(
                "/api/v4b/liabilities",
                json={
                    "authority_id": auth["id"],
                    "payroll_run_id": run_id,
                    "liability_type": "employee_tax",
                    "amount": money(ee_tax),
                    "due_date": due.isoformat(),
                },
            )
            if li:
                quarters.setdefault((month - 1) // 3 + 1, []).append((li["id"], ee_tax))
        done = 0
        for q, items in sorted(quarters.items()):
            first, last_m = 3 * q - 2, min(3 * q, LAST_MONTH)
            total = sum((a for _, a in items), Decimal(0))
            ret = await api.post(
                "/api/v4b/returns",
                json={
                    "authority_id": auth["id"],
                    "period_code": f"{YEAR}-Q{q}",
                    "period_start": f"{YEAR}-{first:02d}-01",
                    "period_end": f"{YEAR}-{last_m:02d}-{calendar.monthrange(YEAR, last_m)[1]}",
                    "due_date": (date(YEAR, last_m, 1) + timedelta(days=45)).isoformat(),
                    "taxable_wages": money(total / Decimal("0.11")),
                    "tax_amount": money(total),
                    "tax_code": "FIT-EE",
                },
            )
            if not ret or 3 * q > LAST_MONTH:
                continue  # the current quarter's return stays a draft
            if not await api.post(f"/api/v4b/returns/{ret['id']}/approve"):
                continue
            pay = min(date(YEAR, last_m, 1) + timedelta(days=40), date(YEAR, LAST_MONTH, 20))
            for liability_id, amount in items:
                await api.post(
                    f"/api/v4b/returns/{ret['id']}/remit",
                    json={
                        "liability_id": liability_id,
                        "payment_date": pay.isoformat(),
                        "amount": money(amount),
                        "ledger_id": self.ledger,
                        "accounting_period_id": self.periods[pay.month],
                        "tax_payable_account_id": self.acct("employee_tax_payable"),
                        "cash_account_id": self.acct("cash"),
                        "currency_code": "USD",
                    },
                )
            done += 1
        print(
            f"tax: {sum(len(v) for v in quarters.values())} liabilities, {len(quarters)} returns ({done} filed and paid)",
            flush=True,
        )

    # -------------------------------------------------------------- connections, files, CRM
    async def extras(self) -> None:
        api = self.api
        if await api.post("/api/v1/banking/link", json={"provider": "demo"}):
            await api.post(
                "/api/v1/banking/connections",
                json={"provider": "demo", "public_token": "demo-link"},
            )
        lines = ["Date,Description,Amount"]
        for m in months():
            for _ in range(15 * SCALE):
                d = day_in(m)
                if rng.random() < 0.55:
                    lines.append(
                        f"{d.isoformat()},Deposit {company()},{money(rng.uniform(150, 9000))}"
                    )
                else:
                    lines.append(
                        f"{d.isoformat()},Card {rng.choice(['Fuel', 'Office supplies', 'Freight', 'Travel', 'Meals', 'Software'])} - {rng.choice(WORDS)},-{money(rng.uniform(12, 1800))}"
                    )
        await api.post(
            "/api/v1/banking/statements",
            files={"file": (f"operating-{YEAR}.csv", "\n".join(lines).encode(), "text/csv")},
            data={"account_name": "Operating Account (statement)", "currency": "USD"},
        )
        await gather(
            [
                api.post(
                    "/api/v1/shipping/shipments",
                    json={
                        "tracking_number": f"DEMO-{rng.randint(10000, 99999)}",
                        "reference": f"Order {rng.randint(1000, 9999)}",
                    },
                )
                for _ in range(6 * SCALE)
            ]
        )
        pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
        sections = ["ap", "ar", "payroll", "tax", "finance", "inventory", "orders", "crm"]
        await gather(
            [
                api.post(
                    "/api/v1/files",
                    files={
                        "file": (
                            f"{rng.choice(['invoice', 'receipt', 'contract', 'statement'])}-{rng.randint(1000, 9999)}.pdf",
                            pdf,
                            "application/pdf",
                        )
                    },
                    data={"section": rng.choice(sections)},
                )
                for _ in range(3 * SCALE)
            ]
        )
        await gather(
            [
                api.post(
                    "/api/v2/crm/leads",
                    json={
                        "lead_number": f"L-{YEAR}-{n:05d}",
                        "company_name": company(),
                        "contact_name": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
                        "email": f"lead{n}@example.com",
                        "source": rng.choice(
                            ["website", "referral", "trade show", "cold call", "partner"]
                        ),
                        "score": rng.randint(5, 95),
                    },
                )
                for n in range(15 * SCALE)
            ]
        )
        print(
            f"bank: demo feed + {len(lines) - 1} statement lines; shipments: {6 * SCALE}; files: {3 * SCALE}; leads: {15 * SCALE}",
            flush=True,
        )


async def main() -> None:
    api = Api()
    demo = Demo(api)
    started = time.time()
    print(
        f"Generating demo data (scale {SCALE}, {YEAR}-01..{YEAR}-{LAST_MONTH:02d}) at {API}",
        flush=True,
    )
    try:
        await demo.ledger_setup()
        await demo.journals()
        await demo.parties()
        await demo.catalog()
        await demo.purchasing()
        await demo.sales()
        await demo.payroll()
        await demo.taxes()
        await demo.extras()
    finally:
        await api.client.aclose()
    print(
        f"DONE: {api.calls} requests in {int(time.time() - started)}s; refused: {sum(api.errors.values())}",
        flush=True,
    )
    for key, n in sorted(api.errors.items(), key=lambda kv: -kv[1])[:12]:
        print(f"  {n} x {key}", flush=True)


if __name__ == "__main__":
    if not TENANT or not USER:
        sys.exit("Set DEMO_TENANT and DEMO_USER")
    asyncio.run(main())
