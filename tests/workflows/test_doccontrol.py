"""Document control (ISO 13485 4.2.4 / 4.2.5 / 6.2, 21 CFR Part 11): numbering, the
revision lifecycle, signed review and approval, change orders, read-and-understood
training, redlines, links, periodic review, retirement, export and the audit trail.

Every decision needs the decider's electronic signature (password re-entered), in every
workspace: these tests prove the API refuses unsigned decisions and records who signed,
when, with what meaning, and the exact content they signed."""

from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import pytest

from flowforge.main import app
from flowforge.platform import ratelimit
from flowforge.platform.authorization import iter_routes_with_paths

from .conftest import Harness

BASE = "/api/v1/doc-control"


@dataclass
class Person:
    id: str
    auth: dict[str, str]
    password: str


async def _person(h: Harness, name: str, role: str) -> Person:
    password = f"Dc-{uuid4().hex}"
    email = f"{name.lower().replace(' ', '-')}-{uuid4().hex[:8]}@example.com"
    made = await h.post(
        "/api/v1/users",
        json={"email": email, "display_name": name, "password": password, "roles": [role]},
    )
    login = await h.client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    auth = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return Person(id=str(made["id"]), auth=auth, password=password)


async def _as(
    h: Harness,
    who: Person,
    method: str,
    path: str,
    *,
    json: Any = None,
    expect: int | tuple[int, ...] = (200, 201),
    signature: str | None = None,
) -> Any:
    headers = dict(who.auth)
    if signature:
        headers["x-signature-token"] = signature
    r = await h.client.request(method, BASE + path, json=json, headers=headers)
    allowed = (expect,) if isinstance(expect, int) else expect
    assert r.status_code in allowed, f"{method} {path} -> {r.status_code}: {r.text}"
    return r.json() if r.content else None


async def _sign(h: Harness, who: Person, record_type: str, record_id: str, action: str) -> str:
    r = await h.client.post(
        "/api/v1/signatures",
        headers=who.auth,
        json={
            "record_type": record_type,
            "record_id": record_id,
            "action": action,
            "password": who.password,
            "reason": "Document control test",
        },
    )
    assert r.status_code == 201, r.text
    return str(r.json()["token"])


async def _decide(h: Harness, who: Person, task_id: str, action: str, comment: str = "") -> Any:
    """Decide an assignment: refused unsigned (428), accepted with a fresh signature."""
    body = {"comment": comment or None}
    refused = await _as(h, who, "POST", f"/tasks/{task_id}/{action}", json=body, expect=428)
    assert refused["detail"]["code"] == "signature_required"
    token = await _sign(h, who, "tasks", task_id, action)
    return await _as(h, who, "POST", f"/tasks/{task_id}/{action}", json=body, signature=token)


async def _type(h: Harness, who: Person, code: str) -> str:
    types = await _as(h, who, "GET", "/types")
    return next(t["id"] for t in types if t["code"] == code)


@pytest.fixture(autouse=True)
def _fresh_limits() -> None:
    ratelimit.reset()


async def _team(h: Harness) -> dict[str, Person]:
    return {
        "author": await _person(h, "Doc Author", "Clerk"),
        "reviewer": await _person(h, "Doc Reviewer", "Viewer"),
        "approver": await _person(h, "QA Approver", "Approver"),
        "manager": await _person(h, "QA Manager", "Manager"),
    }


async def _effective_sop(
    h: Harness, t: dict[str, Person], title: str = "Instrument cleaning"
) -> dict[str, Any]:
    doc = await _as(
        h,
        t["author"],
        "POST",
        "/documents",
        json={
            "type_id": await _type(h, t["author"], "SOP"),
            "title": title,
            "category": "Reprocessing",
            "content": "1. Rinse instruments.\n2. Inspect.\n",
        },
    )
    rev = doc["latest_revision_id"]
    await _as(
        h,
        t["author"],
        "POST",
        f"/revisions/{rev}/submit",
        json={"approvers": [t["approver"].id]},
    )
    task = (await _as(h, t["approver"], "GET", "/tasks"))[0]
    await _decide(h, t["approver"], task["id"], "approve")
    return doc


async def test_document_lifecycle_signed_approval_training_and_redline(harness: Harness) -> None:
    h = harness
    t = await _team(h)
    sop = await _type(h, t["author"], "SOP")
    types = await _as(h, t["author"], "GET", "/types")
    assert {"SOP", "WI", "EXT", "AUD", "MR", "SAR", "MDF", "DDF", "RMF", "VAL"} <= {
        x["code"] for x in types
    }

    doc = await _as(
        h,
        t["author"],
        "POST",
        "/documents",
        json={
            "type_id": sop,
            "title": "Passivation of stainless instruments",
            "category": "Manufacturing",
            "content": "1. Clean parts.\n2. Immerse in citric acid bath.\n3. Rinse.\n",
        },
    )
    assert doc["number"] == "SOP-0001" and doc["status"] == "draft"
    assert doc["latest_version"] == "1.0" and doc["latest_status"] == "draft"
    second = await _as(
        h, t["author"], "POST", "/documents", json={"type_id": sop, "title": "Second SOP"}
    )
    assert second["number"] == "SOP-0002"
    rev1 = doc["latest_revision_id"]

    # A file per revision, while it is a draft.
    pdf = b"%PDF-1.4 passivation procedure"
    up = await h.client.post(
        f"{BASE}/revisions/{rev1}/files",
        headers=t["author"].auth,
        files={"file": ("passivation.pdf", pdf, "application/pdf")},
    )
    assert up.status_code == 201, up.text

    # Training: everyone with the Viewer role must read each new effective version.
    roles = (await _as(h, t["author"], "GET", "/people"))["roles"]
    viewer_role = next(r["id"] for r in roles if r["name"] == "Viewer")
    await _as(
        h, t["manager"], "POST", f"/documents/{doc['id']}/training", json={"role_id": viewer_role}
    )

    # Route: one reviewer, then one approver (the approver waits for the review).
    submitted = await _as(
        h,
        t["author"],
        "POST",
        f"/revisions/{rev1}/submit",
        json={
            "reviewers": [t["reviewer"].id],
            "approvers": [t["approver"].id],
            "due_date": "2099-01-31",
        },
    )
    assert submitted["status"] == "in_review"
    # The text is locked once in review.
    await _as(h, t["author"], "PUT", f"/revisions/{rev1}", json={"content": "x"}, expect=409)
    approver_tasks = await _as(h, t["approver"], "GET", "/tasks", json=None)
    assert approver_tasks == []  # waiting for the review
    review = (await _as(h, t["reviewer"], "GET", "/tasks"))[0]
    assert review["kind"] == "review" and review["subject"].startswith("SOP-0001 v1.0")
    # Only the assignee may decide it.
    await _as(h, t["approver"], "POST", f"/tasks/{review['id']}/approve", json={}, expect=403)
    await _as(
        h,
        t["reviewer"],
        "POST",
        f"/revisions/{rev1}/comments",
        json={"body": "Add the bath temperature."},
    )
    await _decide(h, t["reviewer"], review["id"], "approve", "Looks right")

    approval = (await _as(h, t["approver"], "GET", "/tasks"))[0]
    assert approval["kind"] == "approval"
    # A signature for another record or action is refused.
    other = await _sign(h, t["approver"], "tasks", str(uuid4()), "approve")
    await _as(
        h,
        t["approver"],
        "POST",
        f"/tasks/{approval['id']}/approve",
        json={},
        signature=other,
        expect=428,
    )
    result = await _decide(h, t["approver"], approval["id"], "approve")
    assert result["outcome"] == "approved"

    detail = await _as(h, t["author"], "GET", f"/documents/{doc['id']}")
    assert detail["document"]["status"] == "effective"
    assert detail["document"]["effective_version"] == "1.0"
    assert detail["document"]["next_review_date"]
    rev_detail = await _as(h, t["author"], "GET", f"/revisions/{rev1}")
    assert rev_detail["revision"]["status"] == "effective"
    assert len(rev_detail["files"]) == 1
    signatures = rev_detail["signatures"]
    assert {s["meaning"] for s in signatures} == {"Approved"}
    assert {s["printed_name"] for s in signatures} == {"Doc Reviewer", "QA Approver"}
    decided = {x["kind"]: x for x in rev_detail["tasks"]}
    assert decided["approval"]["content_hash"] == rev_detail["revision"]["content_hash"]
    assert decided["approval"]["signature_id"]

    # The reviewer (Viewer role) was assigned read-and-understood training.
    mine = await _as(h, t["reviewer"], "GET", "/training?mine=true")
    assert [(x["number"], x["version"], x["status"]) for x in mine] == [
        ("SOP-0001", "1.0", "pending")
    ]
    await _as(h, t["author"], "POST", f"/training/{mine[0]['id']}/acknowledge", expect=403)
    refused = await _as(
        h, t["reviewer"], "POST", f"/training/{mine[0]['id']}/acknowledge", expect=428
    )
    assert refused["detail"]["meaning"] == "Certified"
    token = await _sign(h, t["reviewer"], "training", mine[0]["id"], "certify")
    await _as(h, t["reviewer"], "POST", f"/training/{mine[0]['id']}/acknowledge", signature=token)

    # Revision 1.1: copies the text and files; the redline shows what changed.
    rev2 = await _as(
        h,
        t["author"],
        "POST",
        f"/documents/{doc['id']}/revisions",
        json={"level": "minor", "change_reason": "Add bath temperature"},
    )
    assert rev2["version"] == "1.1"
    await _as(
        h,
        t["author"],
        "POST",
        f"/documents/{doc['id']}/revisions",
        json={"level": "minor", "change_reason": "again"},
        expect=409,
    )
    await _as(
        h,
        t["author"],
        "PUT",
        f"/revisions/{rev2['id']}",
        json={
            "content": "1. Clean parts.\n2. Immerse in citric acid bath at 50 C.\n3. Rinse.\n",
            "change_summary": "Step 2 gives the bath temperature",
        },
    )
    red = await _as(h, t["author"], "GET", f"/revisions/{rev2['id']}/redline")
    assert red["against"] == "1.0" and red["added"] == 1 and red["removed"] == 1
    assert {"op": "insert", "text": "2. Immerse in citric acid bath at 50 C."} in red["lines"]
    assert len((await _as(h, t["author"], "GET", f"/revisions/{rev2['id']}"))["files"]) == 1

    await _as(
        h,
        t["author"],
        "POST",
        f"/revisions/{rev2['id']}/submit",
        json={"approvers": [t["approver"].id]},
    )
    task = (await _as(h, t["approver"], "GET", "/tasks"))[0]
    await _decide(h, t["approver"], task["id"], "approve")
    detail = await _as(h, t["author"], "GET", f"/documents/{doc['id']}")
    statuses = {r["version"]: r["status"] for r in detail["revisions"]}
    assert statuses == {"1.1": "effective", "1.0": "superseded"}
    # A new effective version needs new training.
    mine = await _as(h, t["reviewer"], "GET", "/training?mine=true&status=pending")
    assert [x["version"] for x in mine] == ["1.1"]

    # Search finds text inside the document.
    found = await _as(h, t["author"], "GET", "/documents?q=citric")
    assert [d["number"] for d in found["items"]] == ["SOP-0001"]
    assert (await _as(h, t["author"], "GET", "/documents?status=effective"))["total"] == 1

    # Every step is in the audit trail.
    actions = {
        r[0]
        for r in await h.sql(
            "SELECT action FROM audit_entries WHERE resource_type LIKE 'dc_%' OR"
            " resource_type = 'attachment'"
        )
    }
    assert {
        "created",
        "file_attached",
        "training_required",
        "submitted",
        "review_approved",
        "approval_approved",
        "approved",
        "made_effective",
        "read_and_understood",
        "revision_started",
        "edited",
    } <= actions
    signed = await h.sql("SELECT meaning, printed_name FROM e_signatures ORDER BY signed_at")
    assert ("Certified", "Doc Reviewer") in [tuple(s) for s in signed]


async def test_rejection_self_approval_and_permissions(harness: Harness) -> None:
    h = harness
    t = await _team(h)
    viewer = t["reviewer"]
    sop = await _type(h, t["author"], "SOP")
    # Viewers read; they cannot create documents. Clerks cannot set up types.
    await _as(h, viewer, "POST", "/documents", json={"type_id": sop, "title": "x"}, expect=403)
    await _as(
        h,
        t["author"],
        "POST",
        "/types",
        json={"code": "X", "name": "X", "prefix": "X"},
        expect=403,
    )
    doc = await _as(h, t["author"], "POST", "/documents", json={"type_id": sop, "title": "Torque"})
    rev = doc["latest_revision_id"]

    # The author cannot approve their own revision (two-person rule).
    await h.require_two_people()
    author_mgr = t["manager"]
    own = await _as(h, author_mgr, "POST", "/documents", json={"type_id": sop, "title": "Own work"})
    await _as(
        h,
        author_mgr,
        "POST",
        f"/revisions/{own['latest_revision_id']}/submit",
        json={"approvers": [author_mgr.id]},
        expect=409,
    )

    # A clerk cannot hold an approval decision even if assigned.
    await _as(
        h,
        t["author"],
        "POST",
        f"/revisions/{rev}/submit",
        json={"approvers": [t["approver"].id]},
    )
    task = (await _as(h, t["approver"], "GET", "/tasks"))[0]
    # Asking for changes needs a reason, is signed, and returns the draft.
    await _as(h, t["approver"], "POST", f"/tasks/{task['id']}/reject", json={}, expect=422)
    result = await _decide(h, t["approver"], task["id"], "reject", "Add torque values")
    assert result["outcome"] == "returned"
    detail = await _as(h, t["author"], "GET", f"/revisions/{rev}")
    assert detail["revision"]["status"] == "draft"
    assert [x["status"] for x in detail["tasks"]] == ["rejected"]
    # Fixed and resubmitted: a second round.
    await _as(h, t["author"], "PUT", f"/revisions/{rev}", json={"content": "Torque 5 Nm"})
    await _as(
        h, t["author"], "POST", f"/revisions/{rev}/submit", json={"approvers": [t["approver"].id]}
    )
    task = (await _as(h, t["approver"], "GET", "/tasks"))[0]
    assert task["round"] == 2
    # Already-decided assignments cannot be decided again.
    old = next(x for x in detail["tasks"] if x["status"] == "rejected")
    await _as(h, t["approver"], "POST", f"/tasks/{old['id']}/approve", json={}, expect=409)


async def test_change_order_future_date_release_links_review_obsolete_export(
    harness: Harness,
) -> None:
    h = harness
    t = await _team(h)
    first = await _effective_sop(h, t, "Instrument inspection")
    wi_type = await _type(h, t["author"], "WI")
    wi = await _as(
        h, t["author"], "POST", "/documents", json={"type_id": wi_type, "title": "Laser marking"}
    )
    assert wi["number"] == "WI-0001"
    rev_a = await _as(
        h,
        t["author"],
        "POST",
        f"/documents/{first['id']}/revisions",
        json={"level": "major", "change_reason": "New inspection gauge"},
    )
    assert rev_a["version"] == "2.0"
    # The WI's planned effective date is in the future.
    await _as(
        h,
        t["author"],
        "PUT",
        f"/revisions/{wi['latest_revision_id']}",
        json={"effective_date": "2099-06-01", "content": "Mark UDI on handle."},
    )
    order = await _as(
        h,
        t["author"],
        "POST",
        "/change-orders",
        json={
            "title": "Gauge change",
            "reason": "Supplier change of inspection gauge",
            "impact": "Inspection SOP and marking WI",
            "revision_ids": [rev_a["id"], wi["latest_revision_id"]],
        },
    )
    assert order["number"] == "DCO-0001" and order["items"] == 2
    # A revision in a change order is routed with it, not alone.
    await _as(
        h,
        t["author"],
        "POST",
        f"/revisions/{rev_a['id']}/submit",
        json={"approvers": [t["approver"].id]},
        expect=409,
    )
    await _as(
        h,
        t["author"],
        "POST",
        f"/change-orders/{order['id']}/submit",
        json={"reviewers": [t["manager"].id], "approvers": [t["approver"].id]},
    )
    review = (await _as(h, t["manager"], "GET", "/tasks"))[0]
    await _decide(h, t["manager"], review["id"], "approve")
    approval = (await _as(h, t["approver"], "GET", "/tasks"))[0]
    assert approval["change_order_id"] == order["id"]
    await _decide(h, t["approver"], approval["id"], "approve")
    co = await _as(h, t["author"], "GET", f"/change-orders/{order['id']}")
    assert co["change_order"]["status"] == "approved"  # the WI waits for its date
    versions = {r["document_number"]: r["status"] for r in co["revisions"]}
    assert versions == {"SOP-0001": "effective", "WI-0001": "approved"}
    assert len(co["signatures"]) == 2

    # Releasing early is signed, and completes the change order.
    wi_rev = wi["latest_revision_id"]
    await _as(h, t["author"], "POST", f"/revisions/{wi_rev}/release", expect=403)
    await _as(h, t["approver"], "POST", f"/revisions/{wi_rev}/release", expect=428)
    token = await _sign(h, t["approver"], "revisions", wi_rev, "release")
    await _as(h, t["approver"], "POST", f"/revisions/{wi_rev}/release", signature=token)
    co = await _as(h, t["author"], "GET", f"/change-orders/{order['id']}")
    assert co["change_order"]["status"] == "implemented"

    # Links to another document and to any other record.
    await _as(
        h,
        t["author"],
        "POST",
        f"/documents/{first['id']}/links",
        json={"target_document_id": wi["id"], "relation": "references"},
    )
    await _as(
        h,
        t["author"],
        "POST",
        f"/documents/{first['id']}/links",
        json={"target_type": "product", "target_ref": "RET-2201 Retractor", "relation": "related"},
    )
    linked = await _as(h, t["author"], "GET", f"/documents/{wi['id']}")
    assert [lk["direction"] for lk in linked["links"]] == ["in"]

    # Periodic review: no change schedules the next one; revise starts a draft.
    reviewed = await _as(
        h,
        t["author"],
        "POST",
        f"/documents/{wi['id']}/periodic-review",
        json={"outcome": "revise", "note": "Marker replaced"},
    )
    assert reviewed["revision_id"]
    await _as(h, t["author"], "PUT", f"/documents/{first['id']}", json={"review_months": 1})
    due = await _as(h, t["author"], "GET", "/reviews-due?days=60")
    assert {d["number"] for d in due} >= {"SOP-0001"}

    # Retiring is signed; the document keeps its history and a retention date.
    await _as(
        h,
        t["approver"],
        "POST",
        f"/documents/{first['id']}/obsolete",
        json={"reason": "Replaced"},
        expect=428,
    )
    token = await _sign(h, t["approver"], "documents", first["id"], "void")
    await _as(
        h,
        t["approver"],
        "POST",
        f"/documents/{first['id']}/obsolete",
        json={"reason": "Replaced by WI-0001"},
        signature=token,
    )
    gone = await _as(h, t["author"], "GET", f"/documents/{first['id']}")
    assert gone["document"]["status"] == "obsolete" and gone["document"]["retain_until"]
    assert {r["status"] for r in gone["revisions"]} == {"obsolete", "superseded"}
    await _as(
        h,
        t["author"],
        "POST",
        f"/documents/{first['id']}/revisions",
        json={"change_reason": "x"},
        expect=409,
    )

    # A complete copy for inspection.
    r = await h.client.get(f"{BASE}/documents/{first['id']}/export", headers=t["author"].auth)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    record = r.json()
    assert record["document"]["number"] == "SOP-0001"
    assert all("content" in rev for rev in record["revisions"])
    assert any(rev["signatures"] for rev in record["revisions"])


async def test_external_documents_and_audit_records_are_inspectable(harness: Harness) -> None:
    h = harness
    t = await _team(h)
    ext = await _type(h, t["author"], "EXT")
    await _as(
        h,
        t["author"],
        "POST",
        "/documents",
        json={"type_id": ext, "title": "ISO 13485:2016"},
        expect=422,
    )
    doc = await _as(
        h,
        t["author"],
        "POST",
        "/documents",
        json={
            "type_id": ext,
            "title": "ISO 13485:2016",
            "origin": "external",
            "external_source": "ISO, edition 2016",
        },
    )
    assert doc["number"] == "EXT-0001" and doc["origin"] == "external"
    aud = await _type(h, t["author"], "AUD")
    audit = await _as(
        h, t["author"], "POST", "/documents", json={"type_id": aud, "title": "Internal audit Q3"}
    )
    assert audit["number"] == "AUD-0001"
    # Nothing in document control can be deleted outright: there is no delete route for
    # documents or revisions, and the audit trail itself refuses changes.
    routes = iter_routes_with_paths(list(app.routes))
    assert any(path == f"{BASE}/documents/{{document_id}}" for _, path in routes)
    deletes = {
        path for route, path in routes if path.startswith(BASE) and "DELETE" in route.methods
    }
    assert deletes == {
        f"{BASE}/links/{{link_id}}",
        f"{BASE}/revisions/{{revision_id}}/files/{{file_id}}",
        f"{BASE}/change-orders/{{order_id}}/items/{{revision_id}}",
        f"{BASE}/training-requirements/{{requirement_id}}",
    }


async def test_post_deployment_compliance_check_passes(harness: Harness) -> None:
    """The same read-only check run on production after each update (verify.py)."""
    from flowforge.db.session import engine
    from flowforge.doccontrol import verify

    async with engine.connect() as conn:
        results = await verify.database_checks(conn)
    results += verify.code_checks()
    failed = [f"{r.requirement}: {r.control} {r.detail}" for r in results if not r.ok]
    assert not failed, failed
    assert len(results) >= 50


_PASSIVATION = "SOP-0901,Instrument passivation,SOP"
MANIFEST = "\n".join(
    [
        "number,title,type,version,status,effective_date,approved_by,approved_date,"
        "change_reason,files,legacy_id,content",
        f"{_PASSIVATION},A,superseded,2020-01-10,J. Smith (QA),2020-01-05,"
        "Initial release,SOP-0901_A.pdf,DMS-1,Passivate per ASTM A967.",
        f"{_PASSIVATION},B,superseded,2022-04-01,J. Smith (QA),2022-03-20,"
        "Nitric bath time,SOP-0901_B.pdf,DMS-1,Passivate per ASTM A967. 30 min.",
        f"{_PASSIVATION},C,effective,2024-09-15,R. Lee (QA),2024-09-01,"
        "Citric option,SOP-0901_C.pdf,DMS-1,Passivate per ASTM A967. Citric allowed.",
        "WI-0900,Old deburring method,WI,3,obsolete,2019-05-01,J. Smith (QA),2019-04-20,"
        "Initial release,,DMS-2,Deburr by hand.",
        "",
    ]
)


async def _upload(
    h: Harness, headers: dict[str, str], path: str, files: Any, data: Any = None
) -> Any:
    return await h.client.post(BASE + path, headers=headers, files=files, data=data)


async def test_import_existing_qms_with_history_certify_and_continue(harness: Harness) -> None:
    """An existing QMS comes in with every revision; it is locked until a second person
    certifies it (signed), and then it is revised here like any other document."""
    h = harness
    t = await _team(h)
    owner = h.owner

    bad = MANIFEST.replace("C,effective", "C,superseded")
    r = await _upload(h, owner, "/imports/preview", {"manifest": ("m.csv", bad.encode())})
    assert r.status_code == 200, r.text
    assert r.json()["error_count"] >= 1

    r = await _upload(h, owner, "/imports/preview", {"manifest": ("m.csv", MANIFEST.encode())})
    preview = r.json()
    assert preview["error_count"] == 0, preview["errors"]
    assert (preview["documents"], preview["revisions"], preview["files"]) == (2, 4, 3)
    assert preview["by_status"] == {"effective": 1, "obsolete": 1, "draft": 0}

    r = await _upload(
        h,
        owner,
        "/imports",
        {"manifest": ("legacy-dms.csv", MANIFEST.encode())},
        {"source_name": "Legacy DMS"},
    )
    assert r.status_code == 201, r.text
    batch = r.json()
    assert batch["status"] == "open" and batch["files_missing"] == 3
    assert batch["manifest_file_id"]

    docs = (await _as(h, t["author"], "GET", "/documents?q=SOP-0901"))["items"]
    sop = next(d for d in docs if d["number"] == "SOP-0901")
    assert sop["status"] == "effective" and sop["effective_version"] == "C"
    detail = await _as(h, t["author"], "GET", f"/documents/{sop['id']}")
    by_version = {r["version"]: r for r in detail["revisions"]}
    assert set(by_version) == {"A", "B", "C"}
    assert by_version["A"]["status"] == "superseded" and by_version["C"]["status"] == "effective"
    assert by_version["C"]["imported"] and by_version["C"]["legacy_approved_by"] == "R. Lee (QA)"
    assert by_version["C"]["legacy_approved_on"] == "2024-09-01"

    # locked until certified
    locked = await _as(
        h,
        t["author"],
        "POST",
        f"/documents/{sop['id']}/revisions",
        json={"change_reason": "Update"},
        expect=409,
    )
    assert "certif" in str(locked["detail"]).lower()

    # certification needs every file named in the manifest
    early = await _as(
        h, t["approver"], "POST", f"/imports/{batch['id']}/certify", json={}, expect=409
    )
    assert "not uploaded" in str(early["detail"])
    r = await _upload(
        h,
        owner,
        f"/imports/{batch['id']}/files",
        [
            ("files", ("SOP-0901_A.pdf", b"%PDF-1.4 A")),
            ("files", ("sop-0901_b.pdf", b"%PDF-1.4 B")),
            ("files", ("SOP-0901_C.pdf", b"%PDF-1.4 C")),
            ("files", ("stray.pdf", b"%PDF-1.4 x")),
        ],
    )
    assert r.status_code == 200, r.text
    assert r.json()["files_missing"] == 0 and r.json()["not_in_manifest"] == ["stray.pdf"]

    # a second person certifies, with an electronic signature bound to this import
    refused = await _as(
        h, t["approver"], "POST", f"/imports/{batch['id']}/certify", json={}, expect=428
    )
    assert refused["detail"]["code"] == "signature_required"
    wrong = await _sign(h, t["approver"], "imports", str(uuid4()), "certify")
    await _as(
        h,
        t["approver"],
        "POST",
        f"/imports/{batch['id']}/certify",
        json={},
        signature=wrong,
        expect=(403, 409, 428),
    )
    token = await _sign(h, t["approver"], "imports", batch["id"], "certify")
    done = await _as(
        h,
        t["approver"],
        "POST",
        f"/imports/{batch['id']}/certify",
        json={"note": "Compared with the legacy DMS export"},
        signature=token,
    )
    assert done["status"] == "certified" and done["certified_by"] and done["signature_id"]
    full = await _as(h, t["author"], "GET", f"/imports/{batch['id']}")
    assert all(f["attached"] for f in full["files"]) and full["signatures"]
    late = await _upload(
        h, owner, f"/imports/{batch['id']}/files", [("files", ("SOP-0901_A.pdf", b"x"))]
    )
    assert late.status_code == 409

    # keep updating the QMS: the letter scheme continues (C -> D), routed and signed as usual
    rev = await _as(
        h,
        t["author"],
        "POST",
        f"/documents/{sop['id']}/revisions",
        json={"change_reason": "Add electropolish option", "level": "major"},
    )
    assert rev["version"] == "D" and not rev["imported"]
    await _as(
        h,
        t["author"],
        "PUT",
        f"/revisions/{rev['id']}",
        json={"content": "Passivate. Electropolish allowed."},
    )
    await _as(
        h,
        t["author"],
        "POST",
        f"/revisions/{rev['id']}/submit",
        json={"approvers": [t["approver"].id]},
    )
    task = (await _as(h, t["approver"], "GET", "/tasks"))[0]
    await _decide(h, t["approver"], task["id"], "approve")
    after = await _as(h, t["author"], "GET", f"/documents/{sop['id']}")
    assert after["document"]["effective_version"] == "D"
    assert {r["version"]: r["status"] for r in after["revisions"]}["C"] == "superseded"

    wi_list = (await _as(h, t["author"], "GET", "/documents?q=WI-0900&status=obsolete"))["items"]
    wi = next(d for d in wi_list if d["number"] == "WI-0900")
    assert wi["status"] == "obsolete" and wi["retain_until"]

    # the same numbers cannot be imported twice
    r = await _upload(h, owner, "/imports/preview", {"manifest": ("m.csv", MANIFEST.encode())})
    assert r.json()["error_count"] >= 2


async def test_import_cannot_be_self_certified_and_can_be_cancelled(harness: Harness) -> None:
    h = harness
    t = await _team(h)
    manifest = (
        "number,title,type,version,status,effective_date,approved_by\n"
        "FRM-0950,Inspection record,FRM,1,effective,2023-02-01,QA\n"
    )
    r = await _upload(h, t["approver"].auth, "/imports", {"manifest": ("m.csv", manifest.encode())})
    assert r.status_code == 403, r.text  # importing needs doccontrol.setup
    r = await _upload(h, h.owner, "/imports", {"manifest": ("m.csv", manifest.encode())})
    assert r.status_code == 201, r.text
    batch = r.json()
    imports = await _as(h, t["manager"], "GET", "/imports")
    assert imports[0]["id"] == batch["id"]
    r = await h.client.post(BASE + f"/imports/{batch['id']}/certify", headers=h.owner, json={})
    assert r.status_code == 409 and "second person" in r.text
    r = await h.client.post(BASE + f"/imports/{batch['id']}/cancel", headers=h.owner)
    assert r.status_code == 200, r.text
    assert r.json()["removed"] == 1
    left = (await _as(h, t["manager"], "GET", "/documents?q=FRM-0950"))["items"]
    assert not [d for d in left if d["number"] == "FRM-0950"]
    again = await _as(h, t["manager"], "GET", f"/imports/{batch['id']}")
    assert again["status"] == "cancelled" and again["manifest_file_id"]
    template = await h.client.get(BASE + "/imports/template", headers=h.owner)
    assert template.status_code == 200 and "effective_date" in template.text
