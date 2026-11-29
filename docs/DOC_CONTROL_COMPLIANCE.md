# Document control: requirements traceability

Module: Krov WorkAgent → Quality → Document control (`src/flowforge/doccontrol/`,
migration `ff_doccontrol_001`, workspace `web/src/release/workspaces/doc-control.tsx`).
Intended use: controlled documents and quality records for a medical device OEM
(orthopedic surgical instruments) under FDA's Quality Management System Regulation
(21 CFR 820, which incorporates ISO 13485:2016 by reference since 2 February 2026) and
21 CFR Part 11.

Evidence columns:

* **Test**: automated test in `tests/workflows/test_doccontrol.py` (API, real database,
  forced row-level security) or `web/e2e/doc-control.spec.ts` (browser).
* **Check**: control verified on the live system after every update by
  `python -m flowforge.doccontrol.verify` (read-only, exits 1 on any failure).

This module supports compliance; it does not by itself make an organisation compliant.
The manufacturer still owns its procedures (document control SOP, Part 11 SOP, training),
its risk-based validation of the system for its intended use (FDA Computer Software
Assurance guidance), its retention periods and its certification to FDA that electronic
signatures are the legal equivalent of handwritten ones (21 CFR 11.100(c)).

## ISO 13485:2016 (via 21 CFR 820, QMSR)

| Clause | Requirement | How the system meets it | Evidence |
|---|---|---|---|
| 4.2.4 a | Review and approve documents for adequacy before issue | Revisions are drafts until routed; reviewers then approvers decide; a version is issued (effective) only after every approval is signed | Test: lifecycle; e2e |
| 4.2.4 b | Review, update and re-approve as necessary | Periodic review per document type (interval in months), recorded with outcome; "revise" starts a new draft that is routed again | Test: change order / periodic review |
| 4.2.4 c | Identify changes and current revision status | Version numbers (major.minor), status per revision, reason for change (required), change summary, line-by-line redline against the previous version | Test: lifecycle (redline) |
| 4.2.4 d | Relevant versions available at points of use | One effective version per document; search and filters; effective version shown first | Test: lifecycle (search) |
| 4.2.4 e | Legible and readily identifiable | Unique number per type (SOP-0001), title, version, status on every screen and export | Test: numbering |
| 4.2.4 f | External documents identified and distribution controlled | Type "External document" forces origin = external and requires the source (publisher, standard, edition) | Test: external documents |
| 4.2.4 g | Prevent deterioration or loss | Database storage with encrypted file attachments, backups (existing platform), no delete routes for documents, revisions, signatures or training | Check: no deletes; Test: route list |
| 4.2.4 h | Prevent unintended use of obsolete documents | Superseded and obsolete versions are marked "not for use"; retiring needs a signed reason; obsolete documents cannot be revised | Test: obsolete |
| 4.2.4 (changes) | Changes reviewed and approved by the original or designated function with access to background information | Change orders bundle revisions with reason and impact; approvers see redlines, comments and history | Test: change order |
| 4.2.4 (retention) | Keep at least one copy of obsolete documents for at least the lifetime of the device | Retention years per document type (default 15); `retain_until` shown on obsolete documents; nothing is deleted | Test: obsolete (retain_until) |
| 4.2.3 | Medical device file | Standard type "Medical device file" (MDF) | Test: standard types |
| 4.2.5 | Control of records: identifiable, retrievable, changes identifiable, retained | Audit trail of every action, complete-record export, record history in Part 11 mode | Test: audit actions, export; Check |
| 5.6 / 8.2.4 / 7.4 | Management review, internal audit, supplier records (inspectable under the QMSR) | Standard types AUD, MR, SAR, controlled like any document | Test: AUD numbering |
| 6.2 | Competence, training, records of training | Training required per person or role; assigned automatically when a version becomes effective; signed read-and-understood; overdue tracking; superseded training replaced | Test: lifecycle (training) |
| 7.3.10 | Design and development file | Standard type DDF | Test: standard types |
| ISO 14971 | Risk management file | Standard type RMF | Test: standard types |
| 4.2.4 / 4.2.5 (migration) | Records from the previous system stay identifiable, retrievable and complete when moved | Import of the existing QMS with every revision (status, effective date, approver and date in the old system, reason, files, legacy reference); the manifest is kept with the import; imported documents are locked until a second person compares them with the old system and certifies the import with an electronic signature; an uncertified import can only be cancelled as a whole | Test: import (history, lock, files, certification, cancel) |

## 21 CFR Part 11

| Section | Requirement | How the system meets it | Evidence |
|---|---|---|---|
| 11.10(a) | Validation | Automated workflow tests, browser test, post-deployment check; manufacturer performs risk-based assurance (CSA) for its intended use | Tests; Check |
| 11.10(b) | Accurate and complete copies, human-readable and electronic | "Export complete record" (every version's text, files with SHA-256, reviews, signatures, training, audit trail); record-history CSV export (existing) | Test: export; e2e |
| 11.10(c) | Protection of records for retention | No delete routes; audit entries, record history, seals and signatures cannot be updated or deleted (trigger and database privileges) | Check: protected records, privileges |
| 11.10(d) | Limit system access to authorized individuals | Sign-in (two-step optional), role permissions `doccontrol.read/write/approve/setup`, forced row-level security per company | Check: RLS, policies; Test: permissions |
| 11.10(e) | Secure, computer-generated, time-stamped audit trail; changes do not obscure prior information | Every action writes an audit entry (who, server time, what, details); every revision is kept; Part 11 mode adds database-level old/new values with tamper seals | Test: audit actions; Check: history triggers |
| 11.10(f) | Operational system checks (sequence of steps) | State machine: draft → in review → approved → effective; reviews before approvals; locked text in review; one open revision at a time | Test: lifecycle, rejection |
| 11.10(g) | Authority checks | Permission per endpoint (deny by default); only the assignee decides; approvals and import certification need `doccontrol.approve`; nobody approves or certifies their own work, with no role exception (owners included) | Check: policies, two-person rule; Test: permissions, import self-certification refused |
| 11.10(h) | Device checks | Web application; sign-in tokens bound to user and company | Existing platform |
| 11.50 | Signature manifestation: printed name, date and time, meaning | Shown on the revision and change order, in the export and the Audit trail | Test: signatures; e2e |
| 11.70 | Signature/record linking | Each signature carries a fingerprint; each decision stores the SHA-256 of the exact content decided on; text cannot change after submission | Test: content_hash; Check |
| 11.100 | Unique to one individual | Signatures use the signed-in person's own account; tokens are single-use and bound to person, company, record and action | Test: wrong-record signature refused |
| 11.200(a) | Two components (identification and password) at each signing | Each signature re-enters the password (and authenticator code when enrolled) | Test: unsigned decisions refused (428) |
| 11.300 | Password controls | Existing platform (password rules, lockout, change, two-step sign-in) | Existing tests |

## Decisions that are signed

Always, in every workspace (not only Part 11 mode): accept a review, approve, ask for
changes, release early, make obsolete, confirm read-and-understood training, certify an
import of the previous system.

Imported approvals are shown as facts from the previous system ("approved in previous
system by … on …"), never as signatures made here; the signature made here is the
certification that the import is an accurate and complete copy.

## Running the post-deployment check

After each live update, on the server:

```
docker exec flowforge-api-1 python -m flowforge.doccontrol.verify
```

All lines must read PASS. Keep the output with the release record.
