"""Post-deployment compliance check for document control (read-only).

Run where the API runs, after every update:

    python -m flowforge.doccontrol.verify

It inspects the live database and the running code, never changes anything, prints one
line per control with the requirement it serves, and exits 1 if any control is missing:

* the migration is applied and every document-control table has forced row-level
  security, a tenant isolation policy, same-tenant reference checks and record history
  (21 CFR 11.10(d), (e); ISO 13485 4.2.5);
* audit records and signatures cannot be changed or deleted (11.10(c), (e));
* every document-control endpoint has an authorization policy, decisions need the
  approve permission, and nothing deletes a document or revision (11.10(d), (g);
  ISO 13485 4.2.4 h);
* every decision endpoint demands an electronic signature (11.50, 11.70, 11.200);
* the permission catalog holds the document-control permissions.
"""

import asyncio
import inspect
import sys
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

TABLES = (
    "dc_document_types",
    "dc_documents",
    "dc_change_orders",
    "dc_revisions",
    "dc_change_order_items",
    "dc_tasks",
    "dc_comments",
    "dc_training_requirements",
    "dc_training_records",
    "dc_links",
    "dc_periodic_reviews",
    "dc_import_batches",
    "dc_import_files",
)
PROTECTED = ("audit_entries", "record_history", "record_history_seals", "e_signatures")
# Endpoint -> what its handler must call to demand a signature.
SIGNED = {
    "approve_task": "_decision_signature",
    "reject_task": "_decision_signature",
    "release_revision": "_signed",
    "obsolete_document": "_signed",
    "acknowledge_training": "_signed",
    "certify_import": "_signed",
}
ALLOWED_DELETES = {
    "remove_link",
    "remove_revision_file",
    "remove_change_order_item",
    "remove_training_requirement",
}


@dataclass
class Result:
    requirement: str
    control: str
    ok: bool
    detail: str = ""


async def _scalar(conn: AsyncConnection, sql: str, **params: object) -> object:
    return (await conn.execute(text(sql), params)).scalar()


async def database_checks(conn: AsyncConnection) -> list[Result]:
    results: list[Result] = []
    applied = await _scalar(conn, "SELECT to_regclass('public.dc_documents') IS NOT NULL")
    results.append(
        Result("Change control", "Database migration ff_doccontrol_001 is applied", applied is True)
    )
    for table in TABLES:
        row = (
            await conn.execute(
                text(
                    "SELECT c.relrowsecurity, c.relforcerowsecurity,"
                    " EXISTS (SELECT 1 FROM pg_policies p WHERE p.tablename = c.relname"
                    "   AND p.policyname = c.relname || '_tenant_isolation'),"
                    " EXISTS (SELECT 1 FROM pg_trigger g WHERE g.tgrelid = c.oid"
                    "   AND g.tgname = 'ff_history'),"
                    " EXISTS (SELECT 1 FROM pg_trigger g WHERE g.tgrelid = c.oid"
                    "   AND g.tgname = 'ff_same_tenant')"
                    " FROM pg_class c WHERE c.relname = :t AND c.relkind = 'r'"
                ),
                {"t": table},
            )
        ).first()
        if row is None:
            results.append(Result("11.10(d)", f"{table} exists", False, "table missing"))
            continue
        rls, forced, policy, history, same_tenant = row
        results.append(
            Result(
                "11.10(d) limited access",
                f"{table}: forced row-level security with tenant policy",
                bool(rls and forced and policy),
            )
        )
        results.append(
            Result(
                "11.10(e) audit trail",
                f"{table}: record-history trigger (old and new values in Part 11 mode)",
                bool(history),
            )
        )
        needs_same_tenant = table != "dc_document_types"
        if needs_same_tenant:
            results.append(
                Result(
                    "11.10(d) record integrity",
                    f"{table}: references stay inside one company",
                    bool(same_tenant),
                )
            )
    for table in PROTECTED:
        protected = await _scalar(
            conn,
            "SELECT EXISTS (SELECT 1 FROM pg_trigger g JOIN pg_class c ON c.oid = g.tgrelid"
            " WHERE c.relname = :t AND g.tgname = 'ff_protect')",
            t=table,
        )
        results.append(
            Result(
                "11.10(c)/(e) protected records",
                f"{table}: cannot be changed or deleted (ff_protect)",
                protected is True,
            )
        )
    app_role = await _scalar(
        conn, "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'flowforge_app')"
    )
    if app_role:
        for table in PROTECTED:
            writable = await _scalar(
                conn,
                "SELECT has_table_privilege('flowforge_app', :t, 'UPDATE')"
                " OR has_table_privilege('flowforge_app', :t, 'DELETE')",
                t=f"public.{table}",
            )
            results.append(
                Result(
                    "11.10(e) audit trail",
                    f"application role cannot update or delete {table}",
                    writable is False,
                )
            )
    codes = {
        str(r[0])
        for r in await conn.execute(
            text("SELECT code FROM permissions WHERE code LIKE 'doccontrol.%'")
        )
    }
    wanted = {"doccontrol.read", "doccontrol.write", "doccontrol.approve", "doccontrol.setup"}
    results.append(
        Result(
            "11.10(g) authority checks",
            "permission catalog holds the document-control permissions",
            wanted <= codes,
            f"missing: {sorted(wanted - codes)}" if wanted - codes else "",
        )
    )
    return results


def code_checks() -> list[Result]:
    from flowforge.doccontrol import routes
    from flowforge.main import app
    from flowforge.platform.authorization import POLICY, endpoint_key, iter_routes_with_paths

    results: list[Result] = []
    module_routes = [
        (route, path)
        for route, path in iter_routes_with_paths(list(app.routes))
        if route.endpoint.__module__ == routes.__name__
    ]
    unmapped = [
        endpoint_key(r.endpoint) for r, _ in module_routes if endpoint_key(r.endpoint) not in POLICY
    ]
    results.append(
        Result(
            "11.10(d)/(g) limited access",
            f"all {len(module_routes)} document-control endpoints have an authorization policy",
            not unmapped and bool(module_routes),
            ", ".join(unmapped),
        )
    )
    for name in ("release_revision", "obsolete_document", "reassign_task"):
        results.append(
            Result(
                "11.10(g) authority checks",
                f"{name} needs doccontrol.approve",
                POLICY.get(f"{routes.__name__}:{name}") == "doccontrol.approve",
            )
        )
    for name, call in SIGNED.items():
        source = inspect.getsource(getattr(routes, name))
        results.append(
            Result(
                "11.50 / 11.70 / 11.200 e-signatures",
                f"{name} demands an electronic signature",
                f"await {call}(" in source,
            )
        )
    decision = inspect.getsource(routes._decision_signature)
    results.append(
        Result(
            "11.10(g) authority checks",
            "only the assignee decides; approvals need doccontrol.approve",
            "assignee_user_id != p.user_id" in decision and "APPROVE not in" in decision,
        )
    )
    deletes = {r.endpoint.__name__ for r, _ in module_routes if "DELETE" in (r.methods or set())}
    results.append(
        Result(
            "ISO 13485 4.2.4 / 4.2.5 retention",
            "no endpoint deletes a document, revision, signature or training record",
            deletes <= ALLOWED_DELETES,
            ", ".join(sorted(deletes - ALLOWED_DELETES)),
        )
    )
    from flowforge.doccontrol import service

    results.append(
        Result(
            "11.10(f) operational checks / two-person rule",
            "nobody approves or certifies their own work (no role exception)",
            "own_work(" in inspect.getsource(service.decide)
            and "own_work(" in inspect.getsource(service.assign)
            and "own_work(" in inspect.getsource(routes.certify_import)
            and "may_approve_own" not in inspect.getsource(service.own_work),
        )
    )
    results.append(
        Result(
            "11.70 signature/record linking",
            "each decision stores the fingerprint of the exact content decided on",
            "task.content_hash" in inspect.getsource(service.decide),
        )
    )
    return results


async def run() -> list[Result]:
    from flowforge.db.session import engine

    async with engine.connect() as conn:
        results = await database_checks(conn)
    await engine.dispose()
    return results + code_checks()


def main() -> int:
    results = asyncio.run(run())
    width = max(len(r.requirement) for r in results)
    for r in results:
        mark = "PASS" if r.ok else "FAIL"
        extra = f"  ({r.detail})" if r.detail and not r.ok else ""
        print(f"{mark}  {r.requirement.ljust(width)}  {r.control}{extra}")
    failed = [r for r in results if not r.ok]
    print(f"\n{len(results) - len(failed)} of {len(results)} document-control controls pass.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
