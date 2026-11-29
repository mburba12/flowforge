"""Role-based access control for every API operation.

* CATALOG: every permission code with its description (seeded by migrations
  ff_rbac_001/ff_rbac_002 and kept current by sync_standard_roles at startup).
* STANDARD_ROLES: permission sets for the built-in roles created for every tenant.
* POLICY: the permission each release-scope endpoint requires, keyed by the endpoint
  function ("module:qualname") because nested include_router prefixes make route
  paths unreliable for matching.
* EXTENDED_POLICY: derived per operation for the extended domains by
  build_extended_policy(app) (read / write / approve per domain).
* enforce(): app-wide dependency. Except for PUBLIC endpoints it requires a valid
  token, an active user in an active tenant, and the mapped permission. An endpoint
  without a policy is denied (deny by default).
"""

import hashlib
import re
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text

from flowforge.accounts.policy import (
    ENROLLMENT_MARKER,
    MFA_REQUIRED_FOR,
    enrollment_allows,
    owner_mfa_required,
)
from flowforge.compliance.esign import (
    ESIGN_MARKER,
    SIGN_ACTIONS,
    read_token,
    signature_required,
    signing_target,
)
from flowforge.core.request_context import change_reason
from flowforge.core.security import Principal, current_principal
from flowforge.demo.routes import DEMO_MARKER, DEMO_REFUSED
from flowforge.demo.routes import refused as demo_refused
from flowforge.platform.approval import SELF_APPROVE, SELF_APPROVE_ROLE, set_request_permissions

CATALOG: dict[str, str] = {
    # platform
    "tenant.read": "View own tenant",
    "tenant.manage": "Manage tenant settings",
    "platform.tenants.create": "Create tenants (platform operators; no tenant role)",
    "users.manage": "Create, update, deactivate users and assign roles",
    "roles.manage": "Create roles and set role permissions",
    "audit.read": "Read the audit trail",
    "approvals.self_approve": (
        "Approve journals, purchase orders, payroll runs, tax returns and other work"
        " they created themselves"
    ),
    "documents.manage": "Manage documents",
    "documents.read": "View and download uploaded files",
    "documents.upload": "Upload files (invoices, receipts, contracts) in any section",
    # document control (ISO 13485 4.2.4 / 4.2.5 / 6.2, 21 CFR Part 11)
    "doccontrol.read": (
        "View controlled documents, revisions, change orders and training; review, comment"
        " and confirm their own read-and-understood training"
    ),
    "doccontrol.write": "Draft controlled documents, revisions and change orders and route them",
    "doccontrol.approve": (
        "Approve (with electronic signature), release and retire controlled documents"
    ),
    "doccontrol.setup": "Set up document types, numbering, review intervals and retention",
    # connections
    "account.billing.read": "See the workspace's usage, estimated bill and invoices",
    "account.billing.manage": "Change the plan, add or remove the card on file and pay invoices",
    "banking.read": "See bank accounts, balances and transactions",
    "banking.import": "Import bank statements and refresh bank feeds",
    "banking.connect": "Connect and disconnect bank accounts",
    "shipping.read": "See shipments and their tracking status",
    "shipping.track": "Add shipments to track and refresh tracking",
    "shipping.connect": "Connect and disconnect shipping carrier accounts",
    "payroll.migrate": "Import employees and pay history from a previous payroll provider",
    "workflows.manage": "Manage workflow definitions",
    "integrations.manage": "Manage integration connections",
    "notifications.manage": "Create notifications",
    "business.read": "Browse business records (generic read-only browser)",
    # master data
    "masterdata.read": "Read parties and organization units",
    "masterdata.write": "Create parties and organization units",
    # general ledger
    "gl.read": "Read ledgers, periods and trial balance",
    "gl.setup": "Create currencies, calendars, ledgers and accounts",
    "gl.journal.write": "Create journals",
    "gl.journal.approve": "Approve journals",
    "gl.journal.post": "Post journals",
    "gl.period.manage": "Create, close and reopen accounting periods",
    # accounts payable
    "ap.read": "Read AP documents, open items and aging",
    "ap.vendor.write": "Create vendors",
    "ap.po.write": "Create and submit purchase orders",
    "ap.po.approve": "Approve purchase orders",
    "ap.receive": "Record goods receipts",
    "ap.invoice.write": "Create and match vendor invoices",
    "ap.invoice.post": "Post vendor invoices to the ledger",
    "ap.pay": "Pay AP open items",
    "ap.reconcile": "Run AP reconciliation",
    # accounts receivable, orders, inventory
    "ar.read": "Read customers, orders, invoices, open items and aging",
    "ar.customer.write": "Create customers",
    "ar.order.write": "Create sales orders",
    "ar.order.fulfill": "Reserve, ship and invoice sales orders",
    "ar.receipt.write": "Record customer receipts",
    "inventory.setup": "Create products, warehouses and locations",
    "inventory.write": "Adjust inventory",
    # workforce and payroll
    "workforce.read": "Read workers and workforce records",
    "workforce.write": "Maintain workers, compensation, profiles, schedules, time and leave",
    "workforce.approve": "Approve time entries",
    "payroll.read": "Read payroll runs and results",
    "payroll.setup": "Create pay groups and pay periods",
    "payroll.run.write": "Create and calculate payroll runs",
    "payroll.run.approve": "Approve payroll runs",
    "payroll.run.post": "Post payroll runs to the ledger",
    "payroll.pay": "Pay workers",
    "payroll.reconcile": "Reconcile payroll runs",
    # tax
    "tax.read": "Read tax configuration, liabilities and returns",
    "tax.setup": "Maintain jurisdictions, rules, authorities and worker elections",
    "tax.calculate": "Run tax calculations",
    "tax.liability.write": "Create tax liabilities",
    "tax.return.write": "Create tax returns",
    "tax.return.approve": "Approve tax returns",
    "tax.remit": "Remit tax payments",
    "tax.notice.manage": "Record and resolve tax notices",
    "tax.reconcile": "Reconcile tax accounts",
    # extended domains (policy derived per operation by build_extended_policy)
    "integrations.read": "Read integration providers and connections",
    "crm.read": "Read leads, opportunities, quotes, campaigns and pricing",
    "crm.write": "Maintain leads, opportunities, quotes, activities, campaigns and pricing",
    "crm.approve": "Decide CRM transitions (win/lose, approve quotes)",
    "commerce.read": "Read requisitions, transfers, counts, shipments and returns",
    "commerce.write": "Create requisitions, reservations, transfers, receipts and shipments",
    "commerce.approve": "Approve requisitions, transfers and inventory counts",
    "finance.advanced.read": "Read close runs, budgets, assets, consolidations and controls",
    "finance.advanced.write": "Prepare accruals, allocations, recurring journals and budgets",
    "finance.advanced.approve": "Post, close, reverse, release and certify advanced finance work",
    "payroll.advanced.read": "Read payroll adjustments, filings, garnishments and year-end forms",
    "payroll.advanced.write": "Prepare payroll adjustments, imports, filings and payment batches",
    "payroll.advanced.approve": "Approve payroll adjustments, filings and payment batches",
    "billing.read": "Read plans, subscriptions, projects, billing runs and fixed assets",
    "billing.write": "Maintain plans, subscriptions, projects, time, expenses and usage",
    "billing.approve": "Execute billing runs, post project billing and depreciation",
    "manufacturing.read": "Read manufacturing and quality records",
    "manufacturing.write": "Create manufacturing and quality records and genealogy",
    "manufacturing.approve": "Approve, release and close manufacturing and quality records",
    "intelligence.read": "Search and read knowledge records and copilot proposals",
    "intelligence.write": "Create knowledge records, copilot proposals and upload inspections",
    "intelligence.approve": "Accept or reject copilot proposals",
    "operations.read": "Read operations runs",
    "operations.write": "Start and complete operations runs",
    "operations.approve": "Approve operations runs",
    "entities.read": "Read entities, relationships and lineage",
    "entities.write": "Create entities, relationships, lineage and match proposals",
    "entities.approve": "Approve entity merges",
    "governance.read": "Read entitlements, access reviews, delegations and controls",
    "governance.write": "Maintain entitlements, delegations, approval limits and SoD rules",
    "governance.approve": "Decide access reviews, revoke delegations and disable entitlements",
}

# Extended modules: module prefix -> permission domain. Longest prefix wins.
EXTENDED_DOMAINS: dict[str, str] = {
    "flowforge.crm_": "crm",
    "flowforge.commerce_": "commerce",
    "flowforge.finance.": "finance.advanced",
    "flowforge.finance_": "finance.advanced",
    "flowforge.phase3final.routes": "finance.advanced",
    "flowforge.phase4e.routes": "finance.advanced",
    "flowforge.foundation_": "governance",
    "flowforge.master_data.": "masterdata",
    "flowforge.workforce_": "workforce",
    "flowforge.payroll_tax_": "payroll.advanced",
    "flowforge.bg08_": "billing",
    "flowforge.bg09_": "manufacturing",
    "flowforge.bg10_": "intelligence",
    "flowforge.phase4f.routes": "intelligence",
    "flowforge.bg11_": "integrations",
    "flowforge.phase4c": "integrations",
    "flowforge.bg13_": "operations",
    "flowforge.phase4d.routes": "entities",
}
# domain -> (read, write, approve) permission codes
DOMAIN_CODES: dict[str, tuple[str, str, str]] = {
    "masterdata": ("masterdata.read", "masterdata.write", "masterdata.write"),
    "workforce": ("workforce.read", "workforce.write", "workforce.approve"),
    "integrations": ("integrations.read", "integrations.manage", "integrations.manage"),
    **{
        d: (f"{d}.read", f"{d}.write", f"{d}.approve")
        for d in (
            "crm",
            "commerce",
            "finance.advanced",
            "payroll.advanced",
            "billing",
            "manufacturing",
            "intelligence",
            "operations",
            "entities",
            "governance",
        )
    },
}
# Last path segments of operations that commit a decision (approve level).
APPROVE_SEGMENTS = {
    "approve",
    "post",
    "close",
    "reopen",
    "certify",
    "release",
    "reverse",
    "execute",
    "apply",
    "depreciate",
    "decide",
    "revoke",
    "disable",
    "merge",
}
# Generic state-change endpoints: approve level only when the requested target is a decision.
DECISION_SEGMENTS = {"action", "transition"}
DECISION_FIELDS = ("target", "stage", "action", "decision", "status", "to_status")
DECISION_VALUES = {
    "approve",
    "approved",
    "reject",
    "rejected",
    "post",
    "posted",
    "release",
    "released",
    "simulated_released",
    "close",
    "closed",
    "won",
    "lost",
    "accept",
    "accepted",
    "paid",
    "executed",
    "voided",
    "recalled",
    "activate",
    "terminate",
    "terminated",
}

_READ = {c for c in CATALOG if c.endswith(".read")} - {"audit.read", "account.billing.read"}
_APPROVE = {
    "doccontrol.approve",
    "ap.po.approve",
    "gl.journal.approve",
    "gl.journal.post",
    "payroll.run.approve",
    "tax.return.approve",
    "workforce.approve",
}
_CLERK_WRITE = {
    "doccontrol.write",
    "masterdata.write",
    "gl.journal.write",
    "ap.vendor.write",
    "ap.po.write",
    "ap.receive",
    "ap.invoice.write",
    "ar.customer.write",
    "ar.order.write",
    "ar.order.fulfill",
    "ar.receipt.write",
    "inventory.write",
    "workforce.write",
    "payroll.run.write",
    "tax.calculate",
    "tax.liability.write",
    "tax.return.write",
    "tax.notice.manage",
    "documents.manage",
    "documents.upload",
    "banking.import",
    "shipping.track",
    "notifications.manage",
}
_ADMIN_ONLY = {
    "users.manage",
    "roles.manage",
    "tenant.manage",
    "platform.tenants.create",
    SELF_APPROVE,
    "account.billing.manage",
}
# Extended domains: clerks prepare, approvers decide. Governance and integrations stay
# with owners and managers.
_ADMIN_DOMAINS = {"governance", "integrations"}
_APPROVE |= {
    codes[2] for d, codes in DOMAIN_CODES.items() if d not in _ADMIN_DOMAINS | {"masterdata"}
}
_CLERK_WRITE |= {codes[1] for d, codes in DOMAIN_CODES.items() if d not in _ADMIN_DOMAINS}

STANDARD_ROLES: dict[str, set[str]] = {
    "Owner": set(CATALOG) - {"platform.tenants.create"},
    "Manager": set(CATALOG) - _ADMIN_ONLY,
    "Approver": _READ | _APPROVE,
    "Clerk": _READ | _CLERK_WRITE,
    "Viewer": set(_READ),
    # Designated people: give a user this role to let them approve their own work.
    SELF_APPROVE_ROLE: {SELF_APPROVE},
}

RELEASE_MODULES = {
    "flowforge.api.routes.platform",
    "flowforge.api.routes.tenants",
    "flowforge.api.routes.users",
    "flowforge.phase2a.routes",
    "flowforge.phase2b.routes",
    "flowforge.phase3a.routes",
    "flowforge.phase3a.integration_routes",
    "flowforge.phase3a.payment_routes",
    "flowforge.phase3b.routes",
    "flowforge.phase4a.routes",
    "flowforge.phase4a_stage2.routes",
    "flowforge.phase4a_stage3.routes",
    "flowforge.phase4b.routes",
    "flowforge.phase4b_stage2.routes",
    "flowforge.resource_contracts.router",
    "flowforge.release.read_routes",
    "flowforge.release.admin_routes",
    "flowforge.release.operations_routes",
    "flowforge.connect.files",
    "flowforge.connect.replenishment",
    "flowforge.connect.banking",
    "flowforge.connect.payroll",
    "flowforge.connect.shipping",
    "flowforge.connect.status",
    "flowforge.billing.routes",
    "flowforge.accounts.routes",
    "flowforge.compliance.routes",
    "flowforge.doccontrol.routes",
    "flowforge.assistant.routes",
    "flowforge.demo.routes",
}

AUTHENTICATED = ""  # mapped, but any active user of the tenant may call it

POLICY: dict[str, str] = {
    # platform
    "flowforge.api.routes.platform:me": AUTHENTICATED,
    "flowforge.api.routes.platform:audit": "audit.read",
    "flowforge.api.routes.platform:audit_export": "audit.read",
    "flowforge.api.routes.platform:create_role": "roles.manage",
    "flowforge.api.routes.platform:document": "documents.manage",
    "flowforge.api.routes.platform:integration": "integrations.manage",
    "flowforge.api.routes.platform:notification": "notifications.manage",
    "flowforge.api.routes.platform:workflow": "workflows.manage",
    "flowforge.api.routes.tenants:create_tenant": "platform.tenants.create",
    "flowforge.api.routes.tenants:list_tenants": "tenant.read",
    "flowforge.resource_contracts.router:resources": "business.read",
    "flowforge.resource_contracts.router:list_records": "business.read",
    "flowforge.resource_contracts.router:get_record": "business.read",
    # users and roles
    "flowforge.api.routes.users:list_users": "users.manage",
    "flowforge.api.routes.users:create_user": "users.manage",
    "flowforge.api.routes.users:update_user": "users.manage",
    "flowforge.api.routes.users:assign_role": "users.manage",
    "flowforge.api.routes.users:remove_role": "users.manage",
    "flowforge.api.routes.users:list_roles": "roles.manage",
    "flowforge.api.routes.users:set_role_permissions": "roles.manage",
    "flowforge.api.routes.users:list_permissions": "roles.manage",
    "flowforge.api.routes.users:my_permissions": AUTHENTICATED,
    # master data
    "flowforge.phase2a.routes:create_organization": "masterdata.write",
    "flowforge.phase2a.routes:create_person": "masterdata.write",
    "flowforge.phase2a.routes:create_unit": "masterdata.write",
    "flowforge.phase2a.routes:get_party": "masterdata.read",
    "flowforge.phase2a.routes:search_parties": "masterdata.read",
    # general ledger
    "flowforge.phase2b.routes:create_currency": "gl.setup",
    "flowforge.phase2b.routes:create_calendar": "gl.setup",
    "flowforge.phase2b.routes:create_ledger": "gl.setup",
    "flowforge.phase2b.routes:create_account": "gl.setup",
    "flowforge.phase2b.routes:create_period": "gl.period.manage",
    "flowforge.phase2b.routes:create_journal": "gl.journal.write",
    "flowforge.phase2b.routes:approve_journal": "gl.journal.approve",
    "flowforge.phase2b.routes:post_journal": "gl.journal.post",
    "flowforge.phase2b.routes:trial_balance": "gl.read",
    # accounts payable
    "flowforge.phase3a.routes:vendor": "ap.vendor.write",
    "flowforge.phase3a.routes:purchase_order": "ap.po.write",
    "flowforge.phase3a.routes:submit": "ap.po.write",
    "flowforge.phase3a.routes:approve": "ap.po.approve",
    "flowforge.phase3a.routes:receipt": "ap.receive",
    "flowforge.phase3a.routes:invoice": "ap.invoice.write",
    "flowforge.phase3a.integration_routes:match_invoice": "ap.invoice.write",
    "flowforge.phase3a.integration_routes:post_invoice": "ap.invoice.post",
    "flowforge.phase3a.payment_routes:pay": "ap.pay",
    "flowforge.phase3a.payment_routes:reconcile": "ap.reconcile",
    # accounts receivable, orders, inventory
    "flowforge.phase3b.routes:create_customer": "ar.customer.write",
    "flowforge.phase3b.routes:create_product": "inventory.setup",
    "flowforge.phase3b.routes:create_warehouse": "inventory.setup",
    "flowforge.phase3b.routes:create_location": "inventory.setup",
    "flowforge.phase3b.routes:adjust_inventory": "inventory.write",
    "flowforge.phase3b.routes:create_order": "ar.order.write",
    "flowforge.phase3b.routes:reserve_order": "ar.order.fulfill",
    "flowforge.phase3b.routes:ship_and_invoice_order": "ar.order.fulfill",
    "flowforge.phase3b.routes:create_receipt": "ar.receipt.write",
    # workforce
    "flowforge.phase4a.routes:create_worker": "workforce.write",
    "flowforge.phase4a.routes:create_location": "workforce.write",
    "flowforge.phase4a.routes:assign": "workforce.write",
    "flowforge.phase4a.routes:compensation": "workforce.write",
    "flowforge.phase4a.routes:bank_account": "workforce.write",
    "flowforge.phase4a.routes:tax_profile": "workforce.write",
    "flowforge.phase4a.routes:benefit_plan": "workforce.write",
    "flowforge.phase4a.routes:enroll": "workforce.write",
    "flowforge.phase4a_stage2.routes:schedule": "workforce.write",
    "flowforge.phase4a_stage2.routes:time_entry": "workforce.write",
    "flowforge.phase4a_stage2.routes:approve_time": "workforce.approve",
    "flowforge.phase4a_stage2.routes:leave_type": "workforce.write",
    "flowforge.phase4a_stage2.routes:leave_request": "workforce.write",
    # payroll
    "flowforge.phase4a_stage2.routes:pay_group": "payroll.setup",
    "flowforge.phase4a_stage2.routes:pay_period": "payroll.setup",
    "flowforge.phase4a_stage3.routes:create_run": "payroll.run.write",
    "flowforge.phase4a_stage3.routes:calculate": "payroll.run.write",
    "flowforge.phase4a_stage3.routes:approve": "payroll.run.approve",
    "flowforge.phase4a_stage3.routes:post": "payroll.run.post",
    "flowforge.phase4a_stage3.routes:payment": "payroll.pay",
    "flowforge.phase4a_stage3.routes:reconcile": "payroll.reconcile",
    # tax
    "flowforge.phase4b.routes:jurisdiction": "tax.setup",
    "flowforge.phase4b.routes:rule": "tax.setup",
    "flowforge.phase4b.routes:election": "tax.setup",
    "flowforge.phase4b.routes:calculate": "tax.calculate",
    "flowforge.phase4b_stage2.routes:create_liability": "tax.liability.write",
    "flowforge.phase4b_stage2.routes:create_return": "tax.return.write",
    "flowforge.phase4b_stage2.routes:approve_return": "tax.return.approve",
    "flowforge.phase4b_stage2.routes:remit_return": "tax.remit",
    "flowforge.phase4b_stage2.routes:create_notice": "tax.notice.manage",
    "flowforge.phase4b_stage2.routes:resolve_notice": "tax.notice.manage",
    "flowforge.phase4b_stage2.routes:reconcile_tax": "tax.reconcile",
    # release completion: period close, tax authorities, liabilities from payroll
    "flowforge.release.admin_routes:list_periods": "gl.read",
    "flowforge.release.admin_routes:close_period": "gl.period.manage",
    "flowforge.release.admin_routes:reopen_period": "gl.period.manage",
    "flowforge.release.admin_routes:list_authorities": "tax.read",
    "flowforge.release.admin_routes:create_authority": "tax.setup",
    "flowforge.release.admin_routes:liabilities_from_payroll": "tax.liability.write",
    # release completion: read models
    "flowforge.release.read_routes:list_orders": "ar.read",
    "flowforge.release.read_routes:get_order": "ar.read",
    "flowforge.release.read_routes:ar_open_items": "ar.read",
    "flowforge.release.read_routes:ar_aging": "ar.read",
    "flowforge.release.read_routes:ap_open_items": "ap.read",
    "flowforge.release.read_routes:ap_aging": "ap.read",
    "flowforge.release.read_routes:get_payroll_run": "payroll.read",
    "flowforge.release.read_routes:list_tax_liabilities": "tax.read",
    "flowforge.release.read_routes:list_tax_returns": "tax.read",
    # operation catalog for the UI (each operation keeps its own permission)
    "flowforge.release.operations_routes:list_operations": AUTHENTICATED,
    # uploads in every section
    "flowforge.connect.replenishment:list_low_stock": "ap.read",
    "flowforge.connect.replenishment:set_reorder": "inventory.setup",
    "flowforge.connect.files:upload_file": "documents.upload",
    "flowforge.connect.files:list_files": "documents.read",
    "flowforge.connect.files:download_file": "documents.read",
    "flowforge.connect.files:file_table": "documents.read",
    "flowforge.connect.files:delete_file": "documents.manage",
    # bank accounts
    "flowforge.connect.banking:banking_overview": "banking.read",
    "flowforge.connect.banking:bank_transactions": "banking.read",
    "flowforge.connect.banking:start_bank_link": "banking.connect",
    "flowforge.connect.banking:connect_bank": "banking.connect",
    "flowforge.connect.banking:sync_bank": "banking.import",
    "flowforge.connect.banking:disconnect_bank": "banking.connect",
    "flowforge.connect.banking:import_bank_statement": "banking.import",
    # payroll migration
    "flowforge.connect.payroll:payroll_providers": "payroll.read",
    "flowforge.connect.payroll:payroll_imports": "payroll.read",
    "flowforge.connect.payroll:payroll_ytd": "payroll.read",
    "flowforge.connect.payroll:preview_payroll_file": "payroll.migrate",
    "flowforge.connect.payroll:import_payroll_file": "payroll.migrate",
    "flowforge.connect.payroll:start_gusto_connection": "payroll.migrate",
    "flowforge.connect.payroll:complete_gusto_connection": "payroll.migrate",
    "flowforge.connect.payroll:sync_gusto": "payroll.migrate",
    # shipping carriers and tracking
    "flowforge.connect.shipping:shipping_carriers": "shipping.read",
    "flowforge.connect.shipping:connect_carrier": "shipping.connect",
    "flowforge.connect.shipping:disconnect_carrier": "shipping.connect",
    "flowforge.connect.shipping:list_shipments": "shipping.read",
    "flowforge.connect.shipping:add_shipment": "shipping.track",
    "flowforge.connect.shipping:import_shipments": "shipping.track",
    "flowforge.connect.shipping:refresh_shipment": "shipping.track",
    "flowforge.connect.shipping:refresh_all_shipments": "shipping.track",
    "flowforge.connect.shipping:remove_shipment": "shipping.track",
    # setup checklist
    "flowforge.connect.status:connection_status": AUTHENTICATED,
    # billing & usage, preferences
    "flowforge.billing.routes:summary": "account.billing.read",
    "flowforge.billing.routes:change_plan": "account.billing.manage",
    "flowforge.billing.routes:add_card": "account.billing.manage",
    "flowforge.billing.routes:complete_card": "account.billing.manage",
    "flowforge.billing.routes:remove_card": "account.billing.manage",
    "flowforge.billing.routes:pay_now": "account.billing.manage",
    "flowforge.billing.routes:get_preferences": AUTHENTICATED,
    "flowforge.billing.routes:put_preferences": AUTHENTICATED,
    # account security (each person manages their own)
    "flowforge.accounts.routes:logout": AUTHENTICATED,
    "flowforge.accounts.routes:security_status": AUTHENTICATED,
    "flowforge.accounts.routes:mfa_setup": AUTHENTICATED,
    "flowforge.accounts.routes:mfa_enable": AUTHENTICATED,
    "flowforge.accounts.routes:mfa_disable": AUTHENTICATED,
    "flowforge.accounts.routes:resend_verification": AUTHENTICATED,
    "flowforge.accounts.routes:change_password": AUTHENTICATED,
    # 21 CFR Part 11
    "flowforge.compliance.routes:sign": AUTHENTICATED,
    "flowforge.compliance.routes:list_signatures": AUTHENTICATED,
    "flowforge.compliance.routes:compliance_status": AUTHENTICATED,
    "flowforge.compliance.routes:change_compliance": "users.manage",
    "flowforge.compliance.routes:record_history": "audit.read",
    "flowforge.compliance.routes:record_history_tables": "audit.read",
    "flowforge.compliance.routes:export_record_history": "audit.read",
    "flowforge.compliance.routes:verify_record_history": "audit.read",
    # document control (approvals also check doccontrol.approve and are e-signed)
    "flowforge.doccontrol.routes:overview": "doccontrol.read",
    "flowforge.doccontrol.routes:people": "doccontrol.read",
    "flowforge.doccontrol.routes:list_types": "doccontrol.read",
    "flowforge.doccontrol.routes:list_documents": "doccontrol.read",
    "flowforge.doccontrol.routes:get_document": "doccontrol.read",
    "flowforge.doccontrol.routes:export_document": "doccontrol.read",
    "flowforge.doccontrol.routes:reviews_due": "doccontrol.read",
    "flowforge.doccontrol.routes:get_revision": "doccontrol.read",
    "flowforge.doccontrol.routes:revision_redline": "doccontrol.read",
    "flowforge.doccontrol.routes:comment_revision": "doccontrol.read",
    "flowforge.doccontrol.routes:list_tasks": "doccontrol.read",
    "flowforge.doccontrol.routes:approve_task": "doccontrol.read",
    "flowforge.doccontrol.routes:reject_task": "doccontrol.read",
    "flowforge.doccontrol.routes:list_change_orders": "doccontrol.read",
    "flowforge.doccontrol.routes:get_change_order": "doccontrol.read",
    "flowforge.doccontrol.routes:comment_change_order": "doccontrol.read",
    "flowforge.doccontrol.routes:list_training": "doccontrol.read",
    "flowforge.doccontrol.routes:acknowledge_training": "doccontrol.read",
    "flowforge.doccontrol.routes:create_document": "doccontrol.write",
    "flowforge.doccontrol.routes:update_document": "doccontrol.write",
    "flowforge.doccontrol.routes:start_revision": "doccontrol.write",
    "flowforge.doccontrol.routes:periodic_review": "doccontrol.write",
    "flowforge.doccontrol.routes:add_link": "doccontrol.write",
    "flowforge.doccontrol.routes:remove_link": "doccontrol.write",
    "flowforge.doccontrol.routes:update_revision": "doccontrol.write",
    "flowforge.doccontrol.routes:upload_revision_file": "doccontrol.write",
    "flowforge.doccontrol.routes:remove_revision_file": "doccontrol.write",
    "flowforge.doccontrol.routes:submit_revision": "doccontrol.write",
    "flowforge.doccontrol.routes:withdraw_revision": "doccontrol.write",
    "flowforge.doccontrol.routes:resolve_comment": "doccontrol.write",
    "flowforge.doccontrol.routes:create_change_order": "doccontrol.write",
    "flowforge.doccontrol.routes:update_change_order": "doccontrol.write",
    "flowforge.doccontrol.routes:add_change_order_item": "doccontrol.write",
    "flowforge.doccontrol.routes:remove_change_order_item": "doccontrol.write",
    "flowforge.doccontrol.routes:submit_change_order": "doccontrol.write",
    "flowforge.doccontrol.routes:withdraw_change_order": "doccontrol.write",
    "flowforge.doccontrol.routes:cancel_change_order": "doccontrol.write",
    "flowforge.doccontrol.routes:add_training_requirement": "doccontrol.write",
    "flowforge.doccontrol.routes:remove_training_requirement": "doccontrol.write",
    "flowforge.doccontrol.routes:obsolete_document": "doccontrol.approve",
    "flowforge.doccontrol.routes:release_revision": "doccontrol.approve",
    "flowforge.doccontrol.routes:reassign_task": "doccontrol.approve",
    "flowforge.doccontrol.routes:create_type": "doccontrol.setup",
    "flowforge.doccontrol.routes:update_type": "doccontrol.setup",
    "flowforge.doccontrol.routes:import_template": "doccontrol.setup",
    "flowforge.doccontrol.routes:preview_import": "doccontrol.setup",
    "flowforge.doccontrol.routes:create_import": "doccontrol.setup",
    "flowforge.doccontrol.routes:list_imports": "doccontrol.read",
    "flowforge.doccontrol.routes:get_import": "doccontrol.read",
    "flowforge.doccontrol.routes:upload_import_files": "doccontrol.setup",
    "flowforge.doccontrol.routes:certify_import": "doccontrol.approve",
    "flowforge.doccontrol.routes:cancel_import": "doccontrol.setup",
    # Krov AI: anyone signed in; its lookups use the person's own permissions.
    "flowforge.assistant.routes:status": AUTHENTICATED,
    "flowforge.assistant.routes:chat": AUTHENTICATED,
    "flowforge.demo.routes:demo_status": AUTHENTICATED,
}

# Endpoints anyone may call without signing in.
PUBLIC: set[str] = {
    "flowforge.api.routes.auth:bootstrap",
    "flowforge.api.routes.auth:login",
    "flowforge.api.routes.auth:signup",
    "flowforge.accounts.routes:auth_config",
    "flowforge.accounts.routes:mfa_verify",
    "flowforge.accounts.routes:forgot_password",
    "flowforge.accounts.routes:reset_password",
    "flowforge.accounts.routes:verify_email",
    "flowforge.api.routes.health:health",
    "flowforge.support_feedback:submit_problem_report",
    "flowforge.demo.routes:config",
    "flowforge.demo.routes:start",
    "flowforge.demo.routes:resume",
}
# Read-only module diagnostics (/phase*/status, /phase1b/health): static, no tenant data.
_DIAGNOSTIC_PATH = re.compile(r"^/phase[\w/]*/(status|health)$")
# Explicit choices for extended endpoints that the derivation would get wrong.
EXTENDED_OVERRIDES: dict[str, str] = {
    "flowforge.control_plane.router:capabilities": AUTHENTICATED,
    "flowforge.control_plane.router:capability": AUTHENTICATED,
    "flowforge.control_plane.router:readiness": AUTHENTICATED,
}

# Filled by build_extended_policy(app) once every router is included.
EXTENDED_POLICY: dict[str, str] = {}
DECISIONS: dict[str, tuple[str, str]] = {}  # endpoint key -> (write code, approve code)

_optional_bearer = HTTPBearer(auto_error=False)


def endpoint_key(endpoint: Any) -> str:
    return f"{getattr(endpoint, '__module__', '')}:{getattr(endpoint, '__qualname__', '')}"


def iter_routes_with_paths(routes: list[Any], prefix: str = "") -> list[tuple[APIRoute, str]]:
    """All API routes with their served path, including lazily included routers.

    A lazily included router keeps its routes' own paths; its include context holds
    the prefix added by the router(s) it is included in.
    """
    found: list[tuple[APIRoute, str]] = []
    for route in routes:
        if isinstance(route, APIRoute):
            found.append((route, prefix + route.path))
        elif type(route).__name__ == "_IncludedRouter":
            base = prefix + route.include_context.prefix
            child = route.original_router
            for sub in child.routes:
                if isinstance(sub, APIRoute):
                    found.append((sub, base + sub.path))
                else:
                    found.extend(iter_routes_with_paths([sub], prefix))
    return found


def iter_api_routes(routes: list[Any]) -> list[APIRoute]:
    """All API routes, including those inside lazily included routers."""
    return [route for route, _ in iter_routes_with_paths(routes)]


def extended_domain(module: str) -> str | None:
    matches = [prefix for prefix in EXTENDED_DOMAINS if module.startswith(prefix)]
    return EXTENDED_DOMAINS[max(matches, key=len)] if matches else None


def build_extended_policy(app: Any) -> dict[str, str]:
    """Derive the permission of every endpoint outside the release modules.

    GET -> domain read; operations whose last path segment commits a decision
    (approve, post, close, ...) -> domain approve; generic action/transition
    endpoints -> write, escalated to approve at request time for decision targets;
    everything else -> domain write. Diagnostics and PUBLIC endpoints need no
    permission. Endpoints of an unknown module get no policy and are denied.
    """
    EXTENDED_POLICY.clear()
    DECISIONS.clear()
    for route, path in iter_routes_with_paths(list(app.routes)):
        module = route.endpoint.__module__
        key = endpoint_key(route.endpoint)
        methods = route.methods or set()
        if module in RELEASE_MODULES or key in PUBLIC:
            continue
        if methods <= {"GET", "HEAD"} and _DIAGNOSTIC_PATH.match(path):
            PUBLIC.add(key)
            continue
        if key in EXTENDED_OVERRIDES:
            EXTENDED_POLICY[key] = EXTENDED_OVERRIDES[key]
            continue
        domain = extended_domain(module)
        if domain is None:
            continue
        read, write, approve = DOMAIN_CODES[domain]
        segments = [s for s in path.split("/") if s and not s.startswith("{")]
        last = segments[-1] if segments else ""
        if methods <= {"GET", "HEAD"}:
            EXTENDED_POLICY[key] = read
        elif last in APPROVE_SEGMENTS:
            EXTENDED_POLICY[key] = approve
        else:
            EXTENDED_POLICY[key] = write
            if last in DECISION_SEGMENTS and approve != write:
                DECISIONS[key] = (write, approve)
    return EXTENDED_POLICY


async def _decision_requested(request: Request) -> bool:
    try:
        body = await request.json()
    except ValueError:
        return False
    if not isinstance(body, dict):
        return False
    return any(str(body.get(field, "")).lower() in DECISION_VALUES for field in DECISION_FIELDS)


async def load_access(principal: Principal) -> set[str] | None:
    """Permission codes of an active user in an active tenant; None if access is revoked."""
    from flowforge.db.session import SessionLocal

    async with SessionLocal() as session:
        session.info["tenant_id"] = principal.tenant_id
        session.info["user_id"] = principal.user_id
        jti_hash = hashlib.sha256((principal.jti or "").encode()).hexdigest()
        active = (
            await session.execute(
                text(
                    "SELECT u.password_changed_at,"
                    " EXISTS (SELECT 1 FROM user_mfa m WHERE m.user_id = u.id"
                    "  AND m.tenant_id = u.tenant_id AND m.enabled_at IS NOT NULL),"
                    " EXISTS (SELECT 1 FROM revoked_tokens r WHERE r.jti_hash = :j),"
                    " EXISTS (SELECT 1 FROM tenant_compliance c WHERE c.tenant_id = u.tenant_id"
                    "  AND c.esign_required),"
                    " EXISTS (SELECT 1 FROM demo_workspaces d WHERE d.demo_tenant_id = u.tenant_id)"
                    " FROM users u JOIN tenants t ON t.id = u.tenant_id"
                    " WHERE u.id = :u AND u.tenant_id = :t AND u.is_active AND NOT u.is_deleted"
                    " AND NOT t.is_deleted AND t.status = 'active'"
                ),
                {"u": principal.user_id, "t": principal.tenant_id, "j": jti_hash},
            )
        ).first()
        if active is None:
            return None
        changed_at, mfa_enabled, revoked, esign_required, demo = active
        if revoked:
            return None  # signed out
        if changed_at is not None and principal.issued_at is not None:
            if changed_at > principal.issued_at:
                return None  # issued before the password was changed
        if mfa_enabled and not principal.mfa:
            return None  # issued without the two-step code
        rows = await session.execute(
            text(
                "SELECT DISTINCT p.code FROM user_roles ur"
                " JOIN roles r ON r.id = ur.role_id AND r.tenant_id = ur.tenant_id"
                "  AND NOT r.is_deleted"
                " JOIN role_permissions rp ON rp.role_id = ur.role_id"
                "  AND rp.tenant_id = ur.tenant_id"
                " JOIN permissions p ON p.id = rp.permission_id"
                " WHERE ur.user_id = :u AND ur.tenant_id = :t"
            ),
            {"u": principal.user_id, "t": principal.tenant_id},
        )
        codes = {row[0] for row in rows}
        if demo:
            codes.add(DEMO_MARKER)  # a visitor's fake company: no two-step setup to demand
        elif (
            not mfa_enabled
            and not principal.mfa
            and owner_mfa_required()
            and codes & MFA_REQUIRED_FOR
        ):
            codes.add(ENROLLMENT_MARKER)
        if esign_required:
            codes.add(ESIGN_MARKER)
        return codes


async def _require_signature(
    request: Request, principal: Principal, target: tuple[str, str, str]
) -> None:
    """Part 11: a signing action needs a fresh, single-use electronic signature token."""
    from flowforge.db.session import SessionLocal

    token = request.headers.get("x-signature-token")
    if not token:
        raise signature_required(target)
    data = read_token(token, principal.user_id, principal.tenant_id, target[1], target[2])
    async with SessionLocal() as session:
        used = await session.execute(
            text(
                "INSERT INTO revoked_tokens (jti_hash, expires_at)"
                " VALUES (:h, now() + interval '1 day')"
                " ON CONFLICT DO NOTHING RETURNING jti_hash"
            ),
            {"h": hashlib.sha256(("esign:" + str(data["jti"])).encode()).hexdigest()},
        )
        first_use = used.first() is not None
        await session.commit()
    if not first_use:
        raise signature_required(target)
    change_reason.set(f"Electronic signature {data['sid']}: {SIGN_ACTIONS[target[2]]}")


async def enforce(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_optional_bearer)],
) -> None:
    endpoint = request.scope.get("endpoint")
    key = endpoint_key(endpoint)
    set_request_permissions(frozenset())
    # The reason a person gives for a change goes into the record history.
    change_reason.set(request.headers.get("x-change-reason", "").strip()[:500])
    if key in PUBLIC:
        return
    required = POLICY.get(key, EXTENDED_POLICY.get(key))
    if required is None:
        # Deny by default: every operation must have an explicit or derived policy.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Endpoint has no authorization policy")
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    principal = current_principal(credentials)
    granted = await load_access(principal)
    if granted is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account or tenant is not active")
    if ENROLLMENT_MARKER in granted and not enrollment_allows(request.url.path):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            {"code": "mfa_enrollment_required", "message": "Set up two-step sign-in to continue."},
        )
    if DEMO_MARKER in granted and await demo_refused(request):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, {"code": "demo_limited", "message": DEMO_REFUSED}
        )
    if key in DECISIONS and await _decision_requested(request):
        required = DECISIONS[key][1]
    if required and required not in granted:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {required}")
    if ESIGN_MARKER in granted:
        target = signing_target(request)
        if target is not None:
            await _require_signature(request, principal, target)
    request.state.permissions = granted
    set_request_permissions(granted)
    # Every successful change gets an audit entry (platform/audit_capture.py).
    from flowforge.platform.audit_capture import audit_marks

    marks: list[str] = []
    audit_marks.set(marks)
    request.state.audit_marks = marks
    request.state.audit_principal = principal
    from flowforge.billing.metering import count_request

    count_request(principal.tenant_id, request.url.path)


async def sync_standard_roles() -> dict[str, int]:
    """Ensure the catalog and every tenant's standard roles hold the current permission sets.

    Additive only (never removes a role, grant or assignment), so it is safe on every
    start. Covers tenants created by import or restore after migrations ran, and new
    catalog codes added in later releases.
    """
    from flowforge.db.session import SessionLocal

    added = {"permissions": 0, "roles": 0, "grants": 0}
    async with SessionLocal() as session:
        for code, description in CATALOG.items():
            result = await session.execute(
                text(
                    "INSERT INTO permissions (id, code, description)"
                    " VALUES (gen_random_uuid(), :c, :d) ON CONFLICT (code) DO NOTHING"
                ),
                {"c": code, "d": description},
            )
            added["permissions"] += result.rowcount or 0  # type: ignore[attr-defined]
        await session.commit()
        tenant_ids = [row[0] for row in await session.execute(text("SELECT id FROM tenants"))]
    for tenant_id in tenant_ids:
        async with SessionLocal() as session:
            await session.execute(
                text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": str(tenant_id)}
            )
            for role_name, codes in STANDARD_ROLES.items():
                result = await session.execute(
                    text(
                        "INSERT INTO roles (id, tenant_id, name, description, is_deleted)"
                        " VALUES (gen_random_uuid(), :t, :n, :d, false)"
                        " ON CONFLICT (tenant_id, name) DO NOTHING"
                    ),
                    {"t": tenant_id, "n": role_name, "d": f"Standard {role_name} role"},
                )
                added["roles"] += result.rowcount or 0  # type: ignore[attr-defined]
                result = await session.execute(
                    text(
                        "INSERT INTO role_permissions (role_id, permission_id, tenant_id)"
                        " SELECT r.id, p.id, r.tenant_id FROM roles r JOIN permissions p"
                        " ON p.code = ANY(:codes) WHERE r.tenant_id = :t AND r.name = :n"
                        " AND NOT r.is_deleted ON CONFLICT DO NOTHING"
                    ),
                    {"t": tenant_id, "n": role_name, "codes": sorted(codes)},
                )
                added["grants"] += result.rowcount or 0  # type: ignore[attr-defined]
            await session.commit()
    return added
