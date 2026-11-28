# 21 CFR Part 11 traceability matrix

"Test" names refer to `tests/workflows/*.py` (backend) and `web/e2e/*.spec.ts` (browser).
Rows marked **Customer** are met by your procedures (templates in `sop-templates.md`).

## Subpart B — Electronic records

| Clause | Requirement | How it is met | Evidence |
|---|---|---|---|
| 11.10(a) | Validation: accuracy, reliability, consistent performance, ability to discern invalid or altered records | Automated test suites run on every release; rehearsal on a copy of production before every update; integrity check detects altered records | Test runs; rehearsal reports (`var\rehearsal\…`); `test_seals_detect_tampering`; **Customer**: validation plan executed and approved |
| 11.10(b) | Accurate and complete copies, human-readable and electronic, for inspection | Audit trail → Record history: filter, Print, Export (CSV with old/new values, fingerprints); signatures listed with the record | `part11.spec.ts` (export download); `/api/v1/record-history/export` |
| 11.10(c) | Protection of records for the retention period | Nothing deletes history or audit entries (database trigger + no grants); encrypted daily backups copied off the computer, 30 days of dailies plus every pre-update backup | `test_audit_records_cannot_be_changed`; backup runbook; **Customer**: retention schedule, archive backups for the required period |
| 11.10(d) | Limiting system access to authorized individuals | Personal accounts, roles and permissions on every operation, workspace isolation (row-level security), two-step sign-in, sign-out revocation | `test_rbac.py`, `test_account_security.py`, isolation audit |
| 11.10(e) | Secure, computer-generated, time-stamped audit trail of operator entries and actions that create, modify or delete records; changes don't obscure previous information; retained and available | Database trigger on every business table records server time, user, record, old and new values, reason; immutable; sealed and verifiable | `test_history_keeps_old_and_new_values`, `test_audit_records_cannot_be_changed`, `test_seals_detect_tampering`, `part11.spec.ts` |
| 11.10(f) | Operational system checks to enforce permitted sequencing | Document state machines (draft → approved → posted, …), two-person approval option, closed periods refuse postings | `test_gl_journal_controls.py`, `test_ap_procure_to_pay.py`, `test_payroll_run.py` |
| 11.10(g) | Authority checks | Permission per operation; signing requires the permission for the action plus the person's own password | `test_rbac.py`, `test_electronic_signature_is_required_and_single_use` |
| 11.10(h) | Device checks (validity of the source of input) | Signed sign-in tokens bound to the person and workspace; signature tokens bound to the record and action | `test_electronic_signature_is_required_and_single_use`; **Customer**: if instruments feed data, document their identification |
| 11.10(i) | Persons are trained | **Customer** | Training SOP and records |
| 11.10(j) | Written policies holding individuals accountable for actions under their e-signatures | **Customer** | E-signature policy (SOP template 1), signed by each user |
| 11.10(k) | Controls over system documentation | Documentation is versioned in the source repository with history | Git history; **Customer**: document control SOP |
| 11.30 | Open systems: additional controls | HTTPS end to end through Cloudflare; data encrypted at rest; signatures fingerprinted | Runbook "Security"; **Customer**: decide whether your deployment is open or closed |

## Subpart C — Electronic signatures

| Clause | Requirement | How it is met | Evidence |
|---|---|---|---|
| 11.50(a) | Signed records show printed name, date and time, meaning | Signature stores printed name, email, signed time (server, UTC), meaning; shown with the record in Audit trail → Electronic signatures and in the record history reason | `test_electronic_signature_is_required_and_single_use`, `part11.spec.ts` |
| 11.50(b) | These items are part of the record's human-readable form | Print and export of the record history include the signature reason; signatures table printable | `part11.spec.ts` |
| 11.70 | Signatures linked to records so they can't be excised, copied or transferred | Signature carries a fingerprint of the exact record version (latest history entry) and its own fingerprint; the signature token is single-use and valid only for that record and action; signatures are immutable and sealed in the history | `test_electronic_signature_is_required_and_single_use` |
| 11.100(a) | Unique to one individual, not reused or reassigned | Accounts are personal (email unique per workspace); users are deactivated, never reassigned | **Customer**: access-control SOP (no shared accounts) |
| 11.100(b) | Verify identity before assigning signature | **Customer** | Access-control SOP: identity check before creating an account |
| 11.100(c) | Certify to FDA that e-signatures are legally binding | **Customer** | `fda-certification-letter.md` |
| 11.200(a)(1) | Two distinct identification components (ID + password) | Signing requires the signed-in account (ID) plus re-entering the password at the moment of signing; plus the authenticator code when two-step sign-in is on | `test_electronic_signature_is_required_and_single_use` |
| 11.200(a)(2) | Used only by genuine owners | Personal accounts; failed signatures recorded | **Customer**: e-signature policy |
| 11.200(a)(3) | Attempted use by others requires collaboration of two or more | Password known only to the person (hashed with Argon2); two-step sign-in | **Customer**: policy |
| 11.300(a) | Uniqueness of ID/password combinations | Unique email per workspace; passwords hashed | `test_rbac.py` |
| 11.300(b) | Periodic checking, recall or revision of passwords | Password change and reset, sign-out everywhere on change | **Customer**: password-revision interval in access-control SOP |
| 11.300(c) | Loss management (deauthorize lost tokens/credentials) | Deactivate user takes effect immediately; password reset ends every session; two-step recovery codes | `test_rbac.py`, `test_account_security.py` |
| 11.300(d) | Safeguards to detect and report unauthorized use attempts | Failed sign-ins and failed signatures recorded in the audit trail; rate limits on sign-in and signing | `test_failed_sign_in_is_recorded`, `test_electronic_signature_is_required_and_single_use` |
| 11.300(e) | Periodic testing of devices that generate codes | Authenticator apps (TOTP) verified at every use; **Customer** if hardware tokens are used | — |
