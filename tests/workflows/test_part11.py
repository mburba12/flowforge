"""21 CFR Part 11 mode (opt-in per workspace): record history with old and new values,
protected audit records, electronic signatures, sealing and tamper detection."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from flowforge.compliance import seals
from flowforge.db.session import SessionLocal
from flowforge.platform import ratelimit

from .conftest import Harness
from .test_gl_journal_controls import _journal


async def _officer(h: Harness) -> tuple[dict[str, str], str]:
    """A second Owner with a known password (signing needs the password)."""
    password = f"Officer-{uuid4().hex}"
    email = f"officer-{uuid4().hex[:8]}@example.com"
    await h.post(
        "/api/v1/users",
        json={
            "email": email,
            "display_name": "Quality Officer",
            "password": password,
            "roles": ["Owner"],
        },
    )
    login = (
        await h.client.post("/api/v1/auth/login", json={"email": email, "password": password})
    ).json()
    return {"Authorization": f"Bearer {login['access_token']}"}, password


async def _switch(h: Harness, auth: dict[str, str], password: str, on: bool) -> None:
    r = await h.client.put(
        "/api/v1/compliance", headers=auth, json={"part11_enabled": on, "password": password}
    )
    assert r.status_code == 200, r.text


async def test_off_by_default_and_switch_needs_password(harness: Harness) -> None:
    h = harness
    status = await h.call("GET", "/api/v1/compliance")
    assert status["part11_enabled"] is False and status["esign_required"] is False
    await h.post("/api/v2/journals", json=_journal(h, "5.00", "5.00"))
    rows = await h.sql("SELECT count(*) FROM record_history WHERE tenant_id = :t", t=h.tenant_id)
    assert rows[0][0] == 0  # no history unless the workspace turns Part 11 mode on
    auth, password = await _officer(h)
    wrong = await h.client.put(
        "/api/v1/compliance", headers=auth, json={"part11_enabled": True, "password": "nope"}
    )
    assert wrong.status_code == 400
    await _switch(h, auth, password, True)
    assert (await h.call("GET", "/api/v1/compliance"))["part11_enabled"] is True
    # Turning it off is recorded too.
    await _switch(h, auth, password, False)
    switches = await h.sql(
        "SELECT operation, new_values FROM record_history WHERE tenant_id = :t AND table_name = 'tenant_compliance' ORDER BY id",
        t=h.tenant_id,
    )
    assert [s[1].get("part11_enabled") for s in switches] == [True, False]


async def test_history_keeps_old_and_new_values(harness: Harness) -> None:
    h = harness
    auth, password = await _officer(h)
    await _switch(h, auth, password, True)
    await h.call(
        "PUT",
        "/api/v1/compliance",
        json={"part11_enabled": True, "password": "x"},
        expect=400,
    )
    # Signatures are required in Part 11 mode; turn only them off for this test.
    await h.sql(
        "UPDATE tenant_compliance SET esign_required = false WHERE tenant_id = :t", t=h.tenant_id
    )
    journal = await h.post("/api/v2/journals", json=_journal(h, "7.00", "7.00"))
    await h.call("POST", f"/api/v2/journals/{journal['id']}/approve", as_approver=True)
    history = await h.call("GET", "/api/v1/record-history", params={"record_id": journal["id"]})
    ops = [(e["operation"], e["table"]) for e in history["items"]]
    assert ("INSERT", "journal_entries") in ops and ("UPDATE", "journal_entries") in ops
    update = next(e for e in history["items"] if e["operation"] == "UPDATE")
    assert (
        update["old_values"]["status"] == "draft" and update["new_values"]["status"] == "approved"
    )
    assert update["user"] == "Workflow Approver"
    # Secrets never appear in the history.
    await h.post("/api/v1/me/mfa/setup")
    mfa = await h.sql(
        "SELECT new_values FROM record_history WHERE tenant_id = :t AND table_name = 'user_mfa'",
        t=h.tenant_id,
    )
    assert mfa and mfa[0][0]["secret"] == "[protected]"


async def test_audit_records_cannot_be_changed(harness: Harness) -> None:
    h = harness
    auth, password = await _officer(h)
    await _switch(h, auth, password, True)
    for statement in (
        "UPDATE audit_entries SET action = 'x' WHERE tenant_id = :t",
        "DELETE FROM audit_entries WHERE tenant_id = :t",
        "UPDATE record_history SET reason = 'x' WHERE tenant_id = :t",
        "DELETE FROM record_history WHERE tenant_id = :t",
    ):
        with pytest.raises(DBAPIError):
            await h.sql(statement, t=h.tenant_id)


async def test_electronic_signature_is_required_and_single_use(harness: Harness) -> None:
    h = harness
    ratelimit.reset()
    auth, password = await _officer(h)
    await _switch(h, auth, password, True)
    journal = await h.post("/api/v2/journals", json=_journal(h, "9.00", "9.00"))
    approve = f"/api/v2/journals/{journal['id']}/approve"
    missing = await h.client.post(approve, headers=auth)
    assert missing.status_code == 428
    detail = missing.json()["detail"]
    assert detail["code"] == "signature_required" and detail["meaning"] == "Approved"
    bad = await h.client.post(
        "/api/v1/signatures",
        headers=auth,
        json={
            "record_type": detail["record_type"],
            "record_id": journal["id"],
            "action": "approve",
            "password": "wrong",
        },
    )
    assert bad.status_code == 400
    signed = await h.client.post(
        "/api/v1/signatures",
        headers=auth,
        json={
            "record_type": detail["record_type"],
            "record_id": journal["id"],
            "action": "approve",
            "password": password,
            "reason": "Checked against the bank statement",
        },
    )
    assert signed.status_code == 201, signed.text
    token = signed.json()["token"]
    # A signature for another record or action is refused.
    other = await h.client.post(
        f"/api/v2/journals/{journal['id']}/post", headers={**auth, "X-Signature-Token": token}
    )
    assert other.status_code == 428
    ok = await h.client.post(approve, headers={**auth, "X-Signature-Token": token})
    assert ok.status_code == 200, ok.text
    reused = await h.client.post(approve, headers={**auth, "X-Signature-Token": token})
    assert reused.status_code == 428
    sigs = (
        await h.client.get("/api/v1/signatures", headers=auth, params={"record_id": journal["id"]})
    ).json()
    assert sigs[0]["printed_name"] == "Quality Officer" and sigs[0]["meaning"] == "Approved"
    assert (
        sigs[0]["reason"] == "Checked against the bank statement"
        and len(sigs[0]["signature_hash"]) == 64
    )
    history = (
        await h.client.get(
            "/api/v1/record-history", headers=auth, params={"record_id": journal["id"]}
        )
    ).json()["items"]
    update = next(e for e in history if e["operation"] == "UPDATE")
    assert update["reason"].startswith(f"Electronic signature {sigs[0]['id']}: Approved")
    failed = await h.sql(
        "SELECT count(*) FROM audit_entries WHERE tenant_id = :t AND action = 'signature_failed'",
        t=h.tenant_id,
    )
    assert failed[0][0] == 1


async def test_failed_sign_in_is_recorded(harness: Harness) -> None:
    h = harness
    ratelimit.reset()
    users = await h.call("GET", "/api/v1/users")
    email = next(u["email"] for u in users if str(u["email"]).startswith("approver-"))
    assert (
        await h.client.post(
            "/api/v1/auth/login", json={"email": email, "password": "wrong-password"}
        )
    ).status_code == 401
    rows = await h.sql(
        "SELECT count(*) FROM audit_entries WHERE tenant_id = :t AND action = 'sign_in_failed'",
        t=h.tenant_id,
    )
    assert rows[0][0] == 1


async def test_seals_detect_tampering(harness: Harness) -> None:
    h = harness
    auth, password = await _officer(h)
    await _switch(h, auth, password, True)
    await h.sql(
        "UPDATE tenant_compliance SET esign_required = false WHERE tenant_id = :t", t=h.tenant_id
    )
    for _ in range(3):
        await h.post("/api/v2/journals", json=_journal(h, "3.00", "3.00"))
    session = SessionLocal()
    session.info["tenant_id"] = h.tenant_id
    session.info["user_id"] = h.tenant_id  # any id; sealing reads and writes as the workspace
    async with session as db:
        assert await seals.seal_tenant(db, h.tenant_id) > 0
    result = await h.call("GET", "/api/v1/record-history/verify")
    assert result["intact"] is True and result["unsealed_entries"] == 0 and result["seals"] == 1

    owner_url = os.environ.get("FLOWFORGE_TEST_OWNER_URL")
    if not owner_url:
        pytest.skip("set FLOWFORGE_TEST_OWNER_URL (database owner) to run the tamper simulation")
    engine = create_async_engine(owner_url)
    try:
        async with engine.begin() as conn:  # an attacker with database-owner rights
            await conn.execute(text("ALTER TABLE record_history DISABLE TRIGGER ff_protect"))
            target = (
                await conn.execute(
                    text(
                        "SELECT id FROM record_history WHERE tenant_id = :t AND table_name = 'journal_entries' ORDER BY id LIMIT 1"
                    ),
                    {"t": h.tenant_id},
                )
            ).scalar()
            await conn.execute(
                text(
                    'UPDATE record_history SET new_values = new_values || \'{"description": "edited"}\' WHERE id = :i'
                ),
                {"i": target},
            )
            await conn.execute(text("ALTER TABLE record_history ENABLE TRIGGER ff_protect"))
        edited = await h.call("GET", "/api/v1/record-history/verify")
        assert edited["intact"] is False and target in edited["altered_entry_ids"]
        async with engine.begin() as conn:  # also recompute its fingerprint, and delete another row
            await conn.execute(text("ALTER TABLE record_history DISABLE TRIGGER ff_protect"))
            await conn.execute(
                text(
                    "UPDATE record_history SET row_hash = ff_history_hash(tenant_id, table_name, record_id, operation, actor_user_id, occurred_at, old_values, new_values, reason) WHERE id = :i"
                ),
                {"i": target},
            )
            await conn.execute(text("ALTER TABLE record_history ENABLE TRIGGER ff_protect"))
        rehashed = await h.call("GET", "/api/v1/record-history/verify")
        assert (
            rehashed["intact"] is False
            and rehashed["broken_seals"][0]["problem"] == "entries were changed after sealing"
        )
    finally:
        await engine.dispose()
