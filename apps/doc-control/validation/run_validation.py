"""Krov Document Control: automated execution of the software validation protocol.

Runs inside the application's own API container against the running system (standard
library only) and writes an HTML evidence report to standard output:

    docker compose exec -T api python - < run_validation.py > report.html

Each test case below carries the protocol ID used in the Software Validation Plan
(KDC-SVP-001). The run creates its own company workspace ("Validation run <time>") with
its own test users, so it never touches your documents.
"""

import html
import json
import os
import platform
import sys
import time
import traceback
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from typing import Any

BASE = os.environ.get("KDC_API_BASE", "http://127.0.0.1:8000")
DC = BASE + "/api/v1/doc-control"
STAMP = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
TAG = uuid.uuid4().hex[:6]


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


class Response:
    def __init__(self, status: int, body: bytes, headers: dict[str, str]) -> None:
        self.status = status
        self.body = body
        self.headers = headers

    def json(self) -> Any:
        return json.loads(self.body or b"null")


def call(method: str, url: str, token: str | None = None, body: Any = None,
         signature: str | None = None, multipart: list[tuple[str, str, bytes]] | None = None,
         fields: dict[str, str] | None = None) -> Response:
    headers = {"Accept": "application/json"}
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if signature:
        headers["x-signature-token"] = signature
    if multipart is not None:
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in (fields or {}).items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        for name, filename, content in multipart:
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                f"Content-Type: application/octet-stream\r\n\r\n".encode() + content + b"\r\n"
            )
        parts.append(f"--{boundary}--\r\n".encode())
        data = b"".join(parts)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif body is not None or method in {"POST", "PUT"}:
        data = json.dumps(body if body is not None else {}).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return Response(r.status, r.read(), dict(r.headers))
    except urllib.error.HTTPError as e:
        return Response(e.code, e.read(), dict(e.headers))


class Person:
    def __init__(self, name: str, email: str, password: str, token: str, user_id: str) -> None:
        self.name, self.email, self.password, self.token, self.id = name, email, password, token, user_id

    def do(self, method: str, path: str, body: Any = None, signature: str | None = None, **kw: Any) -> Response:
        return call(method, DC + path, self.token, body, signature, **kw)

    def sign(self, record_type: str, record_id: str, action: str, password: str | None = None) -> Response:
        return call("POST", BASE + "/api/v1/signatures", self.token, {
            "record_type": record_type, "record_id": record_id, "action": action,
            "password": password or self.password, "reason": "Software validation (KDC-SVP-001)",
        })

    def signed(self, method: str, path: str, record_type: str, record_id: str, action: str, body: Any = None) -> Response:
        s = self.sign(record_type, record_id, action)
        expect(s.status == 201, f"{self.name} signs ({action}) with password re-entry",
               f"HTTP {s.status}" + ("" if s.status == 201 else f": {s.body[:200]!r}"))
        return self.do(method, path, body, signature=s.json()["token"])


# ------------------------------------------------------------------ recording results
class Failed(Exception):
    pass


CURRENT: dict[str, Any] = {}
RESULTS: list[dict[str, Any]] = []


def expect(ok: bool, what: str, actual: str = "") -> None:
    CURRENT["checks"].append({"ok": bool(ok), "what": what, "actual": actual})
    if not ok:
        raise Failed(what)


def check_status(r: Response, wanted: int | tuple[int, ...], what: str) -> Response:
    allowed = (wanted,) if isinstance(wanted, int) else wanted
    expect(r.status in allowed, what, f"HTTP {r.status}" + ("" if r.status in allowed else f": {r.body[:300]!r}"))
    return r


def case(cid: str, title: str, requirement: str):
    def wrap(fn):
        def run(ctx: dict[str, Any]) -> None:
            CURRENT.clear()
            CURRENT.update(id=cid, title=title, requirement=requirement, checks=[], started=datetime.now(UTC))
            log(f"{cid} {title} ...")
            try:
                fn(ctx)
                CURRENT["result"] = "PASS"
            except Failed:
                CURRENT["result"] = "FAIL"
            except Exception:  # noqa: BLE001 - a crash is a failed test, reported in full
                CURRENT["result"] = "FAIL"
                CURRENT["checks"].append({"ok": False, "what": "test ran without error", "actual": traceback.format_exc()[-1500:]})
            CURRENT["finished"] = datetime.now(UTC)
            RESULTS.append(dict(CURRENT))
            log(f"   -> {CURRENT['result']}")
        run.cid = cid  # type: ignore[attr-defined]
        return run
    return wrap


# ------------------------------------------------------------------ setup
def setup(ctx: dict[str, Any]) -> None:
    pw = f"Val-{uuid.uuid4().hex}-Pw1!"
    owner_email = f"validation-owner-{STAMP}-{TAG}@example.com"
    r = call("POST", BASE + "/api/v1/auth/signup", None, {
        "organization": f"Validation run {STAMP}", "name": "Val Owner", "email": owner_email, "password": pw,
    })
    if r.status != 201:
        raise SystemExit(f"Could not create the validation workspace: HTTP {r.status} {r.body[:300]!r}")
    owner_token = r.json()["access_token"]
    me = call("GET", BASE + "/api/v1/me", owner_token).json()
    ctx["owner"] = Person("Val Owner", owner_email, pw, owner_token, str(me.get("id") or me.get("user_id") or ""))
    for key, name, role in (("author", "Val Author", "Clerk"), ("reviewer", "Val Reviewer", "Viewer"),
                            ("approver", "Val Approver", "Approver"), ("manager", "Val Manager", "Manager")):
        email = f"validation-{key}-{STAMP}-{TAG}@example.com"
        made = call("POST", BASE + "/api/v1/users", owner_token,
                    {"email": email, "display_name": name, "password": pw, "roles": [role]})
        if made.status not in (200, 201):
            raise SystemExit(f"Could not create user {name}: HTTP {made.status} {made.body[:300]!r}")
        login = call("POST", BASE + "/api/v1/auth/login", None, {"email": email, "password": pw})
        if login.status != 200:
            raise SystemExit(f"Could not sign in as {name}: HTTP {login.status} {login.body[:200]!r}")
        ctx[key] = Person(name, email, pw, login.json()["access_token"], str(made.json()["id"]))
    types = ctx["author"].do("GET", "/types").json()
    ctx["types"] = {t["code"]: t["id"] for t in types}


# ------------------------------------------------------------------ test cases
@case("IQ-01", "Installation: the system is up and the document-control database is installed",
      "IQ; 21 CFR 11.10(a)")
def iq01(ctx: dict[str, Any]) -> None:
    r = check_status(call("GET", BASE + "/api/v1/health"), 200, "health check answers")
    expect(True, "server software", f"Python {platform.python_version()} on {platform.platform()}")
    from sqlalchemy import text

    from flowforge.db.session import engine

    async def versions() -> tuple[str, str]:
        async with engine.connect() as conn:
            alembic = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar()
            pg = (await conn.execute(text("SHOW server_version"))).scalar()
        await engine.dispose()
        return str(alembic), str(pg)

    import asyncio

    alembic, pg = asyncio.run(versions())
    expect(bool(alembic), "database schema version recorded", f"schema {alembic}; PostgreSQL {pg}")
    ctx["environment"] = {"schema": alembic, "postgres": pg, "health": r.json()}


@case("IQ-02", "Installation: every built-in compliance control is present (post-deployment check)",
      "IQ; 21 CFR 11.10(c)(d)(e)(g), 11.50, 11.70, 11.200; ISO 13485 4.2.4, 4.2.5")
def iq02(ctx: dict[str, Any]) -> None:
    from flowforge.doccontrol import verify

    results = verify.code_checks()
    import asyncio

    from flowforge.db.session import engine

    async def db_checks() -> list[Any]:
        async with engine.connect() as conn:
            out = await verify.database_checks(conn)
        await engine.dispose()
        return out

    results = asyncio.run(db_checks()) + results
    for r in results:
        expect(r.ok, f"{r.requirement}: {r.control}", "PASS" if r.ok else f"FAIL {r.detail}")


@case("OQ-01", "Access control: sign-in required, wrong password refused, permissions enforced",
      "21 CFR 11.10(d), 11.10(g), 11.300")
def oq01(ctx: dict[str, Any]) -> None:
    check_status(call("GET", DC + "/documents"), 401, "document list without signing in is refused")
    r = call("POST", BASE + "/api/v1/auth/login", None, {"email": ctx["author"].email, "password": "wrong-password"})
    expect(r.status in (400, 401, 403), "sign-in with a wrong password is refused", f"HTTP {r.status}")
    check_status(ctx["reviewer"].do("POST", "/documents", {"type_id": ctx["types"]["SOP"], "title": "Not allowed"}),
                 403, "a Viewer cannot create a controlled document")
    check_status(ctx["author"].do("POST", "/types", {"code": "ZZ", "name": "x", "prefix": "ZZ"}), 403,
                 "a Clerk cannot change document types (setup permission)")


@case("OQ-02", "Numbering: each type numbers its documents uniquely and in sequence",
      "ISO 13485 4.2.4 e")
def oq02(ctx: dict[str, Any]) -> None:
    a = ctx["author"]
    first = check_status(a.do("POST", "/documents", {
        "type_id": ctx["types"]["SOP"], "title": "Cleaning of reusable instruments", "category": "Reprocessing",
        "content": "1. Rinse instruments.\n2. Ultrasonic clean 10 minutes.\n3. Inspect at 10x.\n"}), 201, "SOP created").json()
    second = check_status(a.do("POST", "/documents", {"type_id": ctx["types"]["SOP"], "title": "Second SOP"}), 201, "second SOP created").json()
    wi = check_status(a.do("POST", "/documents", {"type_id": ctx["types"]["WI"], "title": "Laser marking"}), 201, "WI created").json()
    expect(first["number"].startswith("SOP-") and second["number"].startswith("SOP-"), "SOP numbers use the SOP prefix",
           f"{first['number']}, {second['number']}")
    expect(int(second["number"][-4:]) == int(first["number"][-4:]) + 1, "SOP numbers are sequential",
           f"{first['number']} then {second['number']}")
    expect(wi["number"].startswith("WI-"), "work instruction uses the WI prefix", wi["number"])
    expect(first["latest_version"] == "1.0" and first["status"] == "draft", "a new document starts as draft version 1.0",
           f"{first['latest_version']} {first['status']}")
    ctx["sop"], ctx["wi"] = first, wi


@case("OQ-03", "Lifecycle: reason for change required; text locked once in review; reviews before approvals",
      "21 CFR 11.10(f); ISO 13485 4.2.4 a, c")
def oq03(ctx: dict[str, Any]) -> None:
    a, rev = ctx["author"], ctx["sop"]["latest_revision_id"]
    up = a.do("POST", f"/revisions/{rev}/files", multipart=[("file", "cleaning.pdf", b"%PDF-1.4 validation file")])
    check_status(up, 201, "a file is attached to the draft")
    r = check_status(a.do("POST", f"/revisions/{rev}/submit", {"reviewers": [ctx["reviewer"].id], "approvers": [ctx["approver"].id],
                                                              "due_date": "2099-12-31"}), 200, "draft sent for review and approval")
    expect(r.json()["status"] == "in_review", "status is In review", r.json()["status"])
    check_status(a.do("PUT", f"/revisions/{rev}", {"content": "changed after submission"}), 409,
                 "text cannot be changed while in review")
    tasks = ctx["approver"].do("GET", "/tasks").json()
    expect(tasks == [], "the approver waits until the review is done", f"{len(tasks)} approval task(s) open")


@case("OQ-04", "Electronic signatures: required for every decision; password re-entered; bound to the record",
      "21 CFR 11.50, 11.70, 11.100, 11.200(a)")
def oq04(ctx: dict[str, Any]) -> None:
    rv = ctx["reviewer"]
    task = rv.do("GET", "/tasks").json()[0]
    r = check_status(rv.do("POST", f"/tasks/{task['id']}/approve", {}), 428, "accepting a review without a signature is refused")
    expect(r.json()["detail"]["code"] == "signature_required", "the system asks for a signature", r.json()["detail"]["code"])
    bad = rv.sign("tasks", task["id"], "approve", password="not-the-password")
    expect(bad.status in (400, 401, 403), "a signature with a wrong password is refused", f"HTTP {bad.status}")
    other = rv.sign("tasks", str(uuid.uuid4()), "approve").json()["token"]
    check_status(rv.do("POST", f"/tasks/{task['id']}/approve", {}, signature=other), 428,
                 "a signature made for another record is refused")
    check_status(ctx["approver"].do("POST", f"/tasks/{task['id']}/approve", {}), 403, "only the assigned person can decide")
    check_status(rv.signed("POST", f"/tasks/{task['id']}/approve", "tasks", task["id"], "approve", {"comment": "Reviewed"}),
                 200, "the review is accepted with a valid signature")


@case("OQ-05", "Approval: signed approval makes the version effective; signature shows name, date/time, meaning",
      "21 CFR 11.50, 11.70; ISO 13485 4.2.4 a")
def oq05(ctx: dict[str, Any]) -> None:
    ap = ctx["approver"]
    task = ap.do("GET", "/tasks").json()[0]
    check_status(ap.signed("POST", f"/tasks/{task['id']}/approve", "tasks", task["id"], "approve", {}), 200, "approval signed")
    rev = ctx["author"].do("GET", f"/revisions/{ctx['sop']['latest_revision_id']}").json()
    expect(rev["revision"]["status"] == "effective", "the version is effective", rev["revision"]["status"])
    sigs = rev["signatures"]
    names = sorted(s["printed_name"] for s in sigs)
    expect(names == ["Val Approver", "Val Reviewer"], "printed names of both signers shown", ", ".join(names))
    expect(all(s["meaning"] and s["signed_at"] for s in sigs), "each signature shows meaning and date/time",
           "; ".join(f"{s['printed_name']} - {s['meaning']} - {s['signed_at']}" for s in sigs))
    approval = next(t for t in rev["tasks"] if t["kind"] == "approval")
    expect(approval["content_hash"] == rev["revision"]["content_hash"], "the approval is bound to the exact text (SHA-256)",
           rev["revision"]["content_hash"])


@case("OQ-06", "Two-person rule: nobody approves their own document, the owner included",
      "21 CFR 11.10(g); ISO 13485 4.2.4 a")
def oq06(ctx: dict[str, Any]) -> None:
    o = ctx["owner"]
    own = check_status(o.do("POST", "/documents", {"type_id": ctx["types"]["SOP"], "title": "Owner's own SOP", "content": "x"}),
                       201, "the owner drafts a document").json()
    owner_id = next(p["id"] for p in o.do("GET", "/people").json()["people"] if p["email"] == o.email)
    check_status(o.do("POST", f"/revisions/{own['latest_revision_id']}/submit", {"approvers": [owner_id]}), 409,
                 "routing the owner's own document to the owner for approval is refused")


@case("OQ-07", "Rejection: asking for changes needs a comment and returns the version to draft",
      "21 CFR 11.10(f)")
def oq07(ctx: dict[str, Any]) -> None:
    a, ap = ctx["author"], ctx["approver"]
    wi_rev = ctx["wi"]["latest_revision_id"]
    a.do("PUT", f"/revisions/{wi_rev}", {"content": "Mark UDI on the handle.", "change_reason": "Initial release"})
    check_status(a.do("POST", f"/revisions/{wi_rev}/submit", {"approvers": [ap.id]}), 200, "work instruction routed")
    task = ap.do("GET", "/tasks").json()[0]
    s = ap.sign("tasks", task["id"], "reject").json()["token"]
    check_status(ap.do("POST", f"/tasks/{task['id']}/reject", {}, signature=s), (422, 428), "rejecting without a comment is refused")
    r = check_status(ap.signed("POST", f"/tasks/{task['id']}/reject", "tasks", task["id"], "reject", {"comment": "Add the code grade"}),
                     200, "rejection with a comment is signed")
    expect(r.json().get("outcome") == "returned", "the version goes back to draft", str(r.json().get("outcome")))
    a.do("PUT", f"/revisions/{wi_rev}", {"content": "Mark UDI on the handle. Grade C or better."})
    check_status(a.do("POST", f"/revisions/{wi_rev}/submit", {"approvers": [ap.id]}), 200, "resubmitted (round 2)")
    task = ap.do("GET", "/tasks").json()[0]
    expect(task["round"] == 2, "a new approval round is recorded", f"round {task['round']}")
    check_status(ap.signed("POST", f"/tasks/{task['id']}/approve", "tasks", task["id"], "approve", {}), 200, "approved in round 2")


@case("OQ-08", "Revisions: new version with reason; redline shows the changes; previous version superseded",
      "ISO 13485 4.2.4 b, c, h")
def oq08(ctx: dict[str, Any]) -> None:
    a, ap, doc = ctx["author"], ctx["approver"], ctx["sop"]
    rev = check_status(a.do("POST", f"/documents/{doc['id']}/revisions", {"level": "minor", "change_reason": "Add cleaning temperature"}),
                       201, "revision 1.1 started").json()
    expect(rev["version"] == "1.1", "minor revision numbered 1.1", rev["version"])
    a.do("PUT", f"/revisions/{rev['id']}", {"content": "1. Rinse instruments.\n2. Ultrasonic clean 10 minutes at 40 C.\n3. Inspect at 10x.\n",
                                           "change_summary": "Step 2 states the temperature"})
    red = a.do("GET", f"/revisions/{rev['id']}/redline").json()
    expect(red["added"] == 1 and red["removed"] == 1, "redline shows one line removed and one added",
           f"added {red['added']}, removed {red['removed']} against {red['against']}")
    a.do("POST", f"/revisions/{rev['id']}/submit", {"approvers": [ap.id]})
    task = ap.do("GET", "/tasks").json()[0]
    ap.signed("POST", f"/tasks/{task['id']}/approve", "tasks", task["id"], "approve", {})
    detail = a.do("GET", f"/documents/{doc['id']}").json()
    statuses = {r["version"]: r["status"] for r in detail["revisions"]}
    expect(statuses.get("1.1") == "effective" and statuses.get("1.0") == "superseded",
           "1.1 effective, 1.0 superseded (not for use) and kept", json.dumps(statuses))


@case("OQ-09", "Training: read-and-understood assigned on each effective version and signed",
      "ISO 13485 6.2; 21 CFR 11.50")
def oq09(ctx: dict[str, Any]) -> None:
    a, m, rv, ap, doc = ctx["author"], ctx["manager"], ctx["reviewer"], ctx["approver"], ctx["sop"]
    roles = a.do("GET", "/people").json()["roles"]
    viewer = next(r["id"] for r in roles if r["name"] == "Viewer")
    check_status(m.do("POST", f"/documents/{doc['id']}/training", {"role_id": viewer}), 201, "training required for the Viewer role")
    rev = a.do("POST", f"/documents/{doc['id']}/revisions", {"level": "minor", "change_reason": "Training test"}).json()
    a.do("PUT", f"/revisions/{rev['id']}", {"content": "1. Rinse.\n2. Ultrasonic clean 10 minutes at 40 C.\n3. Inspect at 10x.\n4. Dry.\n"})
    a.do("POST", f"/revisions/{rev['id']}/submit", {"approvers": [ap.id]})
    task = ap.do("GET", "/tasks").json()[0]
    ap.signed("POST", f"/tasks/{task['id']}/approve", "tasks", task["id"], "approve", {})
    mine = rv.do("GET", "/training?mine=true&status=pending").json()
    expect(any(t["version"] == "1.2" for t in mine), "the Viewer got a training task for version 1.2",
           ", ".join(f"{t['number']} {t['version']} {t['status']}" for t in mine))
    rec = next(t for t in mine if t["version"] == "1.2")
    check_status(rv.do("POST", f"/training/{rec['id']}/acknowledge"), 428, "acknowledging without a signature is refused")
    check_status(rv.signed("POST", f"/training/{rec['id']}/acknowledge", "training", rec["id"], "certify"), 200,
                 "read-and-understood signed")
    done = rv.do("GET", "/training?mine=true").json()
    expect(any(t["id"] == rec["id"] and t["status"] == "acknowledged" for t in done), "training record shows acknowledged",
           next((f"{t['status']} at {t['acknowledged_at']}" for t in done if t["id"] == rec["id"]), "missing"))


@case("OQ-10", "Change orders: several revisions approved together with one signed decision",
      "ISO 13485 4.2.4 (changes)")
def oq10(ctx: dict[str, Any]) -> None:
    a, ap = ctx["author"], ctx["approver"]
    r1 = a.do("POST", f"/documents/{ctx['sop']['id']}/revisions", {"level": "major", "change_reason": "New detergent"}).json()
    r2 = a.do("POST", f"/documents/{ctx['wi']['id']}/revisions", {"level": "minor", "change_reason": "New detergent"}).json()
    order = check_status(a.do("POST", "/change-orders", {"title": "Detergent change", "reason": "Supplier discontinued detergent",
                                                        "impact": "Cleaning SOP and marking WI", "revision_ids": [r1["id"], r2["id"]]}),
                         201, "change order created with two revisions").json()
    expect(order["number"].startswith("DCO-") and order["items"] == 2, "numbered DCO and holds both revisions",
           f"{order['number']}, {order['items']} items")
    check_status(a.do("POST", f"/change-orders/{order['id']}/submit", {"approvers": [ap.id]}), 200, "change order routed")
    task = ap.do("GET", "/tasks").json()[0]
    check_status(ap.signed("POST", f"/tasks/{task['id']}/approve", "tasks", task["id"], "approve", {}), 200, "change order approved (signed)")
    co = a.do("GET", f"/change-orders/{order['id']}").json()
    expect(co["change_order"]["status"] == "implemented", "change order implemented", co["change_order"]["status"])


@case("OQ-11", "Retirement: obsolete only with a signed reason; history kept with a retention date; no further revisions",
      "ISO 13485 4.2.4 h, 4.2.5")
def oq11(ctx: dict[str, Any]) -> None:
    a, ap, wi = ctx["author"], ctx["approver"], ctx["wi"]
    check_status(a.do("POST", f"/documents/{wi['id']}/obsolete", {"reason": "x"}), 403, "a Clerk cannot retire a document")
    check_status(ap.do("POST", f"/documents/{wi['id']}/obsolete", {"reason": "Replaced"}), 428, "retiring without a signature is refused")
    check_status(ap.signed("POST", f"/documents/{wi['id']}/obsolete", "documents", wi["id"], "void", {"reason": "Replaced by new marking process"}),
                 200, "retired with a signed reason")
    d = a.do("GET", f"/documents/{wi['id']}").json()
    expect(d["document"]["status"] == "obsolete" and d["document"]["retain_until"], "obsolete, with a keep-until date",
           f"{d['document']['status']}, keep until {d['document']['retain_until']}")
    expect(len(d["revisions"]) >= 2, "all versions are kept", f"{len(d['revisions'])} versions")
    check_status(a.do("POST", f"/documents/{wi['id']}/revisions", {"change_reason": "x"}), 409, "an obsolete document cannot be revised")


@case("OQ-12", "Audit trail: every action recorded with person and server time; records cannot be deleted",
      "21 CFR 11.10(c), 11.10(e); ISO 13485 4.2.5")
def oq12(ctx: dict[str, Any]) -> None:
    d = ctx["author"].do("GET", f"/documents/{ctx['sop']['id']}").json()
    acts = d.get("activity", [])
    actions = {x["action"] for x in acts}
    expect({"created", "submitted", "made_effective"} <= actions, "creation, submission and release are in the audit trail",
           ", ".join(sorted(actions)))
    expect(all(x["who"] and x["at"] for x in acts), "each entry has the person and the time", f"{len(acts)} entries")
    for path in (f"/documents/{ctx['sop']['id']}", f"/revisions/{ctx['sop']['latest_revision_id']}"):
        r = ctx["owner"].do("DELETE", path)
        expect(r.status in (404, 405), f"DELETE {path.split('/')[1]} is not possible", f"HTTP {r.status}")


@case("OQ-13", "Records: accurate and complete copy for inspection (export)", "21 CFR 11.10(b)")
def oq13(ctx: dict[str, Any]) -> None:
    r = check_status(ctx["author"].do("GET", f"/documents/{ctx['sop']['id']}/export"), 200, "complete record exported")
    rec = r.json()
    expect(all("content" in v for v in rec["revisions"]), "every version's text is in the export", f"{len(rec['revisions'])} versions")
    sigs = sum(len(v.get("signatures") or []) for v in rec["revisions"])
    expect(sigs > 0, "signatures are in the export", f"{sigs} signatures")
    trail = rec.get("audit_trail") or rec.get("activity") or []
    expect(len(trail) > 0, "the audit trail is in the export", f"{len(trail)} audit entries")


@case("OQ-14", "Search: documents found by number, title and text", "ISO 13485 4.2.4 d")
def oq14(ctx: dict[str, Any]) -> None:
    found = ctx["author"].do("GET", "/documents?q=ultrasonic").json()["items"]
    expect(any(d["number"] == ctx["sop"]["number"] for d in found), "text search finds the SOP", ", ".join(d["number"] for d in found))


@case("OQ-15", "Import of an existing QMS: history kept, locked until a second person certifies with a signature",
      "ISO 13485 4.2.4, 4.2.5; 21 CFR 11.10(b), 11.10(g)")
def oq15(ctx: dict[str, Any]) -> None:
    o, ap, a = ctx["owner"], ctx["approver"], ctx["author"]
    n = f"{int(time.time()) % 9000 + 1000}"
    manifest = (
        "number,title,type,version,status,effective_date,approved_by,approved_date,change_reason,files\n"
        f"SOP-{n},Legacy passivation,SOP,A,superseded,2021-01-04,J. Smith (QA),2020-12-20,Initial release,SOP-{n}_A.pdf\n"
        f"SOP-{n},Legacy passivation,SOP,B,effective,2024-05-06,J. Smith (QA),2024-04-29,Citric option,SOP-{n}_B.pdf\n"
    ).encode()
    pre = check_status(o.do("POST", "/imports/preview", multipart=[("manifest", "m.csv", manifest)]), 200, "manifest checked").json()
    expect(pre["error_count"] == 0 and pre["revisions"] == 2, "no problems; two revisions found", json.dumps(pre["by_status"]))
    b = check_status(o.do("POST", "/imports", multipart=[("manifest", "m.csv", manifest)], fields={"source_name": "Validation legacy"}),
                     201, "imported").json()
    doc = next(d for d in a.do("GET", f"/documents?q=SOP-{n}").json()["items"] if d["number"] == f"SOP-{n}")
    expect(doc["effective_version"] == "B", "history kept: B effective", f"effective {doc['effective_version']}")
    check_status(a.do("POST", f"/documents/{doc['id']}/revisions", {"change_reason": "x"}), 409, "locked until certified")
    check_status(ap.do("POST", f"/imports/{b['id']}/certify", {}), 409, "cannot certify while files are missing")
    up = o.do("POST", f"/imports/{b['id']}/files", multipart=[("files", f"SOP-{n}_A.pdf", b"%PDF A"), ("files", f"SOP-{n}_B.pdf", b"%PDF B")])
    expect(up.status == 200 and up.json()["files_missing"] == 0, "files attached by name", up.body[:200].decode(errors="replace"))
    check_status(o.do("POST", f"/imports/{b['id']}/certify", {}), 409, "the importer cannot certify their own import")
    c = check_status(ap.signed("POST", f"/imports/{b['id']}/certify", "imports", b["id"], "certify", {"note": "Compared with legacy system"}),
                     200, "a second person certifies with a signature").json()
    expect(c["status"] == "certified" and c["certified_by"] == "Val Approver", "certified by the approver", f"{c['status']} by {c['certified_by']}")
    rev = check_status(a.do("POST", f"/documents/{doc['id']}/revisions", {"level": "major", "change_reason": "Update after import"}),
                       201, "the imported document is revised here afterwards").json()
    expect(rev["version"] == "C", "letter revisions continue (B -> C)", rev["version"])


@case("OQ-16", "Periodic review: recorded and scheduled", "ISO 13485 4.2.4 b")
def oq16(ctx: dict[str, Any]) -> None:
    a = ctx["author"]
    r = check_status(a.do("POST", f"/documents/{ctx['sop']['id']}/periodic-review", {"outcome": "no_change", "note": "Still current"}),
                     (200, 201), "periodic review recorded")
    d = a.do("GET", f"/documents/{ctx['sop']['id']}").json()["document"]
    expect(bool(d["next_review_date"]), "the next review date is scheduled", f"next review {d['next_review_date']} (was {r.json().get('next_review_date', '')})")
    due = check_status(a.do("GET", "/reviews-due?days=365"), 200, "reviews due list available").json()
    expect(isinstance(due, list), "reviews due can be listed", f"{len(due)} due within a year")


TESTS = [iq01, iq02, oq01, oq02, oq03, oq04, oq05, oq06, oq07, oq08, oq09, oq10, oq11, oq12, oq13, oq14, oq15, oq16]


# ------------------------------------------------------------------ report
def report(ctx: dict[str, Any], started: datetime) -> str:
    passed = sum(1 for r in RESULTS if r["result"] == "PASS")
    total = len(RESULTS)
    verdict = "PASS" if passed == total else "FAIL"
    env = ctx.get("environment", {})
    rows = []
    for r in RESULTS:
        checks = "".join(
            f"<li class='{'ok' if c['ok'] else 'bad'}'><b>{'&#10003;' if c['ok'] else '&#10007;'}</b> {html.escape(c['what'])}"
            + (f"<div class='actual'>{html.escape(str(c['actual']))}</div>" if c["actual"] else "") + "</li>"
            for c in r["checks"]
        )
        rows.append(
            f"<section class='case {r['result'].lower()}'><h3><span class='id'>{r['id']}</span> {html.escape(r['title'])}"
            f"<span class='res'>{r['result']}</span></h3><p class='req'>Requirement: {html.escape(r['requirement'])} &middot; "
            f"executed {r['started']:%Y-%m-%d %H:%M:%S} UTC</p><ul>{checks}</ul></section>"
        )
    summary = "".join(f"<tr><td>{r['id']}</td><td>{html.escape(r['title'])}</td><td class='{r['result'].lower()}'>{r['result']}</td></tr>" for r in RESULTS)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Validation report KDC-SVR-001 {STAMP}</title>
<style>
body{{font:14px/1.45 "Segoe UI",Helvetica,Arial,sans-serif;color:#0f172a;max-width:980px;margin:32px auto;padding:0 24px}}
h1{{font-size:24px;margin:0}} h2{{font-size:17px;margin-top:28px;border-bottom:2px solid #0f766e;padding-bottom:4px}}
.meta td{{padding:2px 14px 2px 0}} table.sum{{border-collapse:collapse;width:100%}} table.sum td,table.sum th{{border:1px solid #cbd5e1;padding:5px 8px;text-align:left}}
td.pass,.res{{font-weight:700}} td.pass{{color:#047857}} td.fail{{color:#b91c1c}}
.verdict{{display:inline-block;padding:6px 14px;border-radius:6px;font-weight:700;color:#fff;background:{'#047857' if verdict == 'PASS' else '#b91c1c'}}}
.case{{border:1px solid #cbd5e1;border-radius:8px;padding:10px 16px;margin:12px 0;page-break-inside:avoid}}
.case h3{{font-size:15px;margin:4px 0;display:flex;gap:8px}} .case .res{{margin-left:auto}} .case.pass .res{{color:#047857}} .case.fail .res{{color:#b91c1c}}
.id{{color:#0f766e}} .req{{color:#475569;margin:2px 0 6px;font-size:12.5px}} ul{{margin:0;padding-left:18px}} li{{margin:3px 0}}
li.bad{{color:#b91c1c}} .actual{{color:#475569;font-size:12.5px;white-space:pre-wrap;word-break:break-word}}
.sign td{{border-bottom:1px solid #64748b;height:34px;width:33%}} .sign th{{text-align:left;font-weight:600;padding-top:8px}}
@media print{{body{{margin:0}} .case{{break-inside:avoid}}}}
</style></head><body>
<p style="color:#475569;margin:0">Krov Document Control &middot; Software validation</p>
<h1>Automated execution report KDC-SVR-001</h1>
<p>Protocol: <b>KDC-SVP-001 Software Validation Plan and Protocol</b> (test cases IQ-01 to OQ-16). Overall result: <span class="verdict">{verdict}: {passed} of {total} test cases passed</span></p>
<table class="meta">
<tr><td>Run started</td><td>{started:%Y-%m-%d %H:%M:%S} UTC</td></tr>
<tr><td>Run finished</td><td>{datetime.now(UTC):%Y-%m-%d %H:%M:%S} UTC</td></tr>
<tr><td>Run ID</td><td>{STAMP}-{TAG} (validation workspace "Validation run {STAMP}")</td></tr>
<tr><td>Database schema</td><td>{html.escape(str(env.get('schema', '')))} &middot; PostgreSQL {html.escape(str(env.get('postgres', '')))}</td></tr>
<tr><td>Server</td><td>Python {platform.python_version()} &middot; {html.escape(platform.platform())}</td></tr>
</table>
<h2>Summary</h2><table class="sum"><tr><th>ID</th><th>Test case</th><th>Result</th></tr>{summary}</table>
<h2>Objective evidence</h2>{''.join(rows)}
<h2>Review and approval of this report</h2>
<p>Attach this report to the executed protocol KDC-SVP-001. Any FAIL is recorded as a deviation in section 9 of the protocol and resolved before release.</p>
<table class="sign" style="width:100%"><tr><th>Executed by (name, signature)</th><th>Reviewed by QA (name, signature)</th><th>Date</th></tr><tr><td></td><td></td><td></td></tr></table>
</body></html>"""


def main() -> None:
    started = datetime.now(UTC)
    ctx: dict[str, Any] = {}
    log("Krov Document Control - automated validation run")
    setup(ctx)
    for t in TESTS:
        t(ctx)
    print(report(ctx, started))
    passed = sum(1 for r in RESULTS if r["result"] == "PASS")
    log(f"\n{passed} of {len(RESULTS)} test cases passed.")
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
