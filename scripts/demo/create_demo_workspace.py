"""Create (or find) a demo workspace owned by an existing person, with the same sign-in.

    DEMO_SOURCE_SLUG=flowforge-production DEMO_EMAIL=you@example.com \
        python scripts/demo/create_demo_workspace.py

Run inside the API container. The owner gets the same email and the same stored password
hash as in the source workspace (the password itself is never read or shown), a confirmed
email, and the Owner role. Prints "<tenant id> <user id>". Safe to run again.
"""

import asyncio
import os
import secrets
import sys
from datetime import UTC, datetime

from sqlalchemy import select

from flowforge.api.routes.auth import _create_workspace
from flowforge.db.session import SessionLocal, enter_tenant_context
from flowforge.platform.models import Tenant, User
from flowforge.platform.schemas import BootstrapRequest, TenantCreate

SOURCE = os.environ.get("DEMO_SOURCE_SLUG", "flowforge-production")
EMAIL = os.environ["DEMO_EMAIL"].strip().lower()
NAME = os.environ.get("DEMO_NAME", "Krov Demo Co")
SLUG = os.environ.get("DEMO_SLUG", "krov-demo-co")


async def main() -> None:
    async with SessionLocal() as db:
        source = await db.scalar(select(Tenant).where(Tenant.slug == SOURCE))
        if source is None:
            sys.exit(f"No workspace {SOURCE}")
        await enter_tenant_context(db, source.id)
        person = await db.scalar(
            select(User).where(User.tenant_id == source.id, User.email == EMAIL)
        )
        if person is None:
            sys.exit(f"{EMAIL} is not in {SOURCE}")
        password_hash, display_name = person.password_hash, person.display_name
        await db.rollback()

        demo = await db.scalar(select(Tenant).where(Tenant.slug == SLUG))
        if demo is None:
            demo, owner = await _create_workspace(
                db,
                BootstrapRequest(
                    tenant=TenantCreate(name=NAME, slug=SLUG),
                    email=EMAIL,
                    password=secrets.token_urlsafe(24),  # replaced just below
                    display_name=display_name,
                ),
            )
            owner_id, demo_id = owner.id, demo.id
        else:
            demo_id = demo.id
            await enter_tenant_context(db, demo_id)
            existing = await db.scalar(
                select(User).where(User.tenant_id == demo_id, User.email == EMAIL)
            )
            if existing is None:
                sys.exit(f"{SLUG} exists but {EMAIL} is not its owner")
            owner_id = existing.id
            await db.rollback()

        await enter_tenant_context(db, demo_id)
        owner = await db.get(User, owner_id)
        assert owner is not None
        owner.password_hash = password_hash  # same password as the source workspace
        owner.email_verified_at = owner.email_verified_at or datetime.now(UTC)
        await db.commit()
        print(f"{demo_id} {owner_id}")


if __name__ == "__main__":
    asyncio.run(main())
