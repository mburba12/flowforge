"""Monthly plans: a flat price per workspace, with how many people, how much storage and how
many Krov AI questions each includes. Every plan has every feature.

The workspace's plan is kept on its billing account (billing_accounts.plan, migration
ff_billing_002); a workspace without one is on Starter. Usage is still measured, for the
"what's included" figures and for our own cost and margin.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from flowforge.platform.models import User

from .models import BillingAccount
from .pricing import Usage, current_rates, quote

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Plan:
    code: str
    name: str
    price: Decimal
    description: str
    users: int
    storage_gb: int
    archive_gb: int
    ai_questions: int

    def view(self) -> dict[str, Any]:
        data = asdict(self)
        data["price"] = str(self.price)
        return data


PLANS: dict[str, Plan] = {
    p.code: p
    for p in (
        Plan(
            "starter",
            "Starter",
            Decimal("199.00"),
            "For small teams that need connected core operations.",
            users=5,
            storage_gb=100,
            archive_gb=250,
            ai_questions=500,
        ),
        Plan(
            "business",
            "Business",
            Decimal("499.00"),
            "For growing organizations with payroll, inventory, compliance and heavier use.",
            users=25,
            storage_gb=500,
            archive_gb=1000,
            ai_questions=2500,
        ),
        Plan(
            "enterprise",
            "Enterprise",
            Decimal("1199.00"),
            "Higher capacity, administration and integrations for larger teams.",
            users=50,
            storage_gb=2000,
            archive_gb=5000,
            ai_questions=7500,
        ),
    )
}
DEFAULT_PLAN = "starter"

# Custom: for companies bigger than Enterprise, priced by size. It starts from Enterprise
# and adds, for each person beyond its 50, a little less than Enterprise's own price per
# person ($1,199 / 50 = about $24; Business is about $20), with Enterprise's storage and
# Krov AI per person.
CUSTOM_MIN_USERS = PLANS["enterprise"].users + 1
CUSTOM_MAX_USERS = 5000
CUSTOM_PER_USER = Decimal("22.00")
CUSTOM_STORAGE_GB_PER_USER = 40
CUSTOM_ARCHIVE_GB_PER_USER = 100
CUSTOM_AI_PER_USER = 150


def custom_plan(users: int) -> Plan:
    """The Custom plan for a company of `users` people (at least 51)."""
    users = max(CUSTOM_MIN_USERS, min(CUSTOM_MAX_USERS, int(users)))
    base = PLANS["enterprise"]
    extra = users - base.users
    return Plan(
        "custom",
        "Custom",
        base.price + CUSTOM_PER_USER * extra,
        f"Sized for {users:,} people: every feature, with storage and Krov AI to match.",
        users=users,
        storage_gb=base.storage_gb + CUSTOM_STORAGE_GB_PER_USER * extra,
        archive_gb=base.archive_gb + CUSTOM_ARCHIVE_GB_PER_USER * extra,
        ai_questions=base.ai_questions + CUSTOM_AI_PER_USER * extra,
    )


def custom_pricing() -> dict[str, Any]:
    """How Custom is priced, for calculators (the app's and the website's must match)."""
    base = PLANS["enterprise"]
    return {
        "base_users": base.users,
        "base_price": str(base.price),
        "per_user": str(CUSTOM_PER_USER),
        "min_users": CUSTOM_MIN_USERS,
        "max_users": CUSTOM_MAX_USERS,
        "base_storage_gb": base.storage_gb,
        "storage_gb_per_user": CUSTOM_STORAGE_GB_PER_USER,
        "base_archive_gb": base.archive_gb,
        "archive_gb_per_user": CUSTOM_ARCHIVE_GB_PER_USER,
        "base_ai_questions": base.ai_questions,
        "ai_questions_per_user": CUSTOM_AI_PER_USER,
    }


def plan_named(code: str | None, users: int | None = None) -> Plan:
    code = (code or "").strip().lower()
    if code == "custom":
        return custom_plan(users or CUSTOM_MIN_USERS)
    return PLANS.get(code, PLANS[DEFAULT_PLAN])


async def plan_of(db: AsyncSession, tenant_id: UUID) -> Plan:
    row = (
        await db.execute(
            select(BillingAccount.plan, BillingAccount.custom_users).where(
                BillingAccount.tenant_id == tenant_id
            )
        )
    ).first()
    return plan_named(row[0], row[1]) if row else PLANS[DEFAULT_PLAN]


async def set_plan(db: AsyncSession, tenant_id: UUID, code: str, users: int | None = None) -> Plan:
    if code != "custom" and code not in PLANS:
        raise ValueError(f"Unknown plan {code!r}")
    plan = plan_named(code, users)
    account = await db.scalar(select(BillingAccount).where(BillingAccount.tenant_id == tenant_id))
    if account is None:
        account = BillingAccount(tenant_id=tenant_id)
        db.add(account)
    account.plan = plan.code
    account.custom_users = plan.users if plan.code == "custom" else None
    return plan


async def active_people(db: AsyncSession, tenant_id: UUID) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(User)
            .where(
                User.tenant_id == tenant_id, User.is_active.is_(True), User.is_deleted.is_(False)
            )
        )
        or 0
    )


async def ai_questions(db: AsyncSession, tenant_id: UUID, start: date, end: date) -> int:
    return int(
        await db.scalar(
            text(
                "SELECT coalesce(sum(ai_questions), 0) FROM usage_days"
                " WHERE tenant_id = :t AND day BETWEEN :s AND :e"
            ),
            {"t": tenant_id, "s": start, "e": end},
        )
        or 0
    )


def bill(plan: Plan, usage: Usage, share: Decimal = Decimal(1)) -> dict[str, Any]:
    """The month's bill on a plan (share < 1 for a first, partial month), in the same shape
    as a usage quote, with our cost of the usage and the margin that leaves."""
    rates = current_rates()
    amount = (plan.price * share).quantize(CENT, ROUND_HALF_UP)
    cost = Decimal(quote(usage, rates)["cost_basis"])
    card_fee = (
        (amount * rates.card_percent + rates.card_fixed).quantize(Decimal("0.0001"))
        if amount
        else Decimal(0)
    )
    profit = amount - cost - card_fee
    partial = share < 1
    return {
        "lines": [
            {
                "code": "plan",
                "description": f"{plan.name} plan" + (" (part of the month)" if partial else ""),
                "quantity": str(share.quantize(Decimal("0.0001"))),
                "unit": "month",
                "unit_price": str(plan.price),
                "amount": str(amount),
                "cost": str(cost.quantize(Decimal("0.0001"))),
            }
        ],
        "total": str(amount),
        "currency": rates.currency,
        "cost_basis": str(cost.quantize(Decimal("0.0001"))),
        "card_fee": str(card_fee),
        "profit": str(profit.quantize(CENT)),
        "margin": str((profit / amount).quantize(Decimal("0.001")) if amount else Decimal(0)),
    }


def share_of_month(start: date, end: date, joined: date | None) -> Decimal:
    """1 for a full month; the fraction of days from joining for the first month."""
    if joined is None or joined <= start:
        return Decimal(1)
    if joined > end:
        return Decimal(0)
    days = (end - start).days + 1
    return Decimal((end - joined).days + 1) / Decimal(days)


async def ai_question_allowed(tenant_id: UUID) -> tuple[bool, Plan]:
    """Whether the workspace has Krov AI questions left this month (own workspace: always)."""
    from datetime import UTC, datetime

    from flowforge.core.config import settings
    from flowforge.db.session import SessionLocal, enter_tenant_context
    from flowforge.platform.models import Tenant

    today = datetime.now(UTC).date()
    async with SessionLocal() as db:
        await enter_tenant_context(db, tenant_id)
        plan = await plan_of(db, tenant_id)
        slug = await db.scalar(select(Tenant.slug).where(Tenant.id == tenant_id))
        exempt = {x.strip() for x in settings.billing_exempt.split(",") if x.strip()}
        if slug in exempt:
            return True, plan
        used = await ai_questions(db, tenant_id, today.replace(day=1), today)
    return used < plan.ai_questions, plan


async def count_ai_question(tenant_id: UUID) -> None:
    from datetime import UTC, datetime

    from flowforge.db.session import SessionLocal, enter_tenant_context

    async with SessionLocal() as db:
        await enter_tenant_context(db, tenant_id)
        await db.execute(
            text(
                "INSERT INTO usage_days (tenant_id, day, ai_questions) VALUES (:t, :d, 1)"
                " ON CONFLICT (tenant_id, day)"
                " DO UPDATE SET ai_questions = usage_days.ai_questions + 1"
            ),
            {"t": tenant_id, "d": datetime.now(UTC).date()},
        )
        await db.commit()
