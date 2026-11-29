"""Demo companies for website visitors: each visitor gets their own fake company, signed in,
for a limited time; it cannot reach real people, money or outside services; it is never
billed; and it is deleted when its time is up."""

from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
from sqlalchemy import text

from flowforge.billing import scheduler
from flowforge.core.config import settings
from flowforge.db.session import engine
from flowforge.demo import pool

from .conftest import Harness


async def _exec(statement: str, **params: object) -> list[object]:
    async with engine.begin() as conn:
        result = await conn.execute(text(statement), params)
        return list(result.all()) if result.returns_rows else []


@pytest.fixture
async def demo(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[UUID]:
    """One ready (empty) demo company; filling it is the generator's job, tested elsewhere."""
    monkeypatch.setattr(settings, "demo_pool", 1)
    tenant_id, _ = await pool.create_empty()
    # Older than any the pool made (so it is handed out first), younger than the
    # week after which an unclaimed one is replaced.
    await _exec(
        "UPDATE demo_workspaces SET ready_at = now() - interval '6 days' WHERE demo_tenant_id = :t",
        t=tenant_id,
    )
    try:
        yield tenant_id
    finally:
        await _exec("DELETE FROM tenants WHERE id = :t", t=tenant_id)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _start(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.post("/api/v1/demo/start", json={})
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_visitor_gets_their_own_demo_company(harness: Harness, demo: UUID) -> None:
    client = harness.client
    assert (await client.get("/api/v1/demo/config")).json()["enabled"] is True
    started = await _start(client)
    me = (await client.get("/api/v1/me", headers=_auth(started["access_token"]))).json()
    assert UUID(me["tenant_id"]) == demo
    status = (await client.get("/api/v1/demo/status", headers=_auth(started["access_token"]))).json()
    assert status["demo"] is True and status["expires_at"]
    # A real company is not a demo.
    assert (await client.get("/api/v1/demo/status", headers=harness.owner)).json() == {"demo": False}

    # The same browser comes back to the same company; nobody else gets it.
    again = await client.post("/api/v1/demo/resume", json={"resume_key": started["resume_key"]})
    assert again.status_code == 200
    me = (await client.get("/api/v1/me", headers=_auth(again.json()["access_token"]))).json()
    assert UUID(me["tenant_id"]) == demo
    if await pool.ready_count() == 0:  # a running pool may have others ready
        busy = await client.post("/api/v1/demo/start", json={})
        assert busy.status_code == 503 and "try again" in busy.json()["detail"]
    wrong = await client.post("/api/v1/demo/resume", json={"resume_key": "x" * 40})
    assert wrong.status_code == 410


async def test_demo_cannot_reach_real_people_money_or_services(harness: Harness, demo: UUID) -> None:
    client = harness.client
    owner = _auth((await _start(client))["access_token"])
    for method, path, body in [
        ("POST", "/api/v1/me/password", {"current_password": "x" * 12, "new_password": "y" * 12}),
        ("POST", "/api/v1/me/mfa/setup", {}),
        ("POST", "/api/v1/users", {"email": "a@example.com", "display_name": "A", "password": "z" * 16}),
        ("POST", "/api/v1/account-billing/card", {}),
        ("PUT", "/api/v1/compliance", {"part11_enabled": True}),
        ("POST", "/api/v1/banking/link", {"provider": "plaid"}),
        ("POST", "/api/v1/payroll-migration/gusto/start", {}),
    ]:
        response = await client.request(method, path, json=body, headers=owner)
        assert response.status_code == 403, f"{path}: {response.status_code} {response.text}"
        assert response.json()["detail"]["code"] == "demo_limited"
    # Everything else works: reading, and the built-in demo bank.
    assert (await client.get("/api/v1/business/customers", headers=owner)).status_code == 200
    linked = await client.post("/api/v1/banking/link", json={"provider": "demo"}, headers=owner)
    assert linked.status_code == 200, linked.text


async def test_demo_companies_are_never_billed(harness: Harness, demo: UUID) -> None:
    billed = {t.id for t in await scheduler._tenants()}
    assert demo not in billed and harness.tenant_id in billed


async def test_expired_demo_companies_are_deleted(harness: Harness, demo: UUID) -> None:
    await _start(harness.client)
    await _exec("UPDATE demo_workspaces SET expires_at = now() - interval '1 minute' WHERE demo_tenant_id = :t", t=demo)
    assert await pool.remove_expired() >= 1
    assert await _exec("SELECT 1 FROM tenants WHERE id = :t", t=demo) == []
    # Real companies are never touched.
    assert await _exec("SELECT 1 FROM tenants WHERE id = :t", t=harness.tenant_id) == [(1,)]
