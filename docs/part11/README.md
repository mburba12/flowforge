# Krov WorkAgent and 21 CFR Part 11

Part 11 mode is **optional and off by default**. A workspace owner turns it on in
**Settings → Compliance: 21 CFR Part 11** (password confirmation; the switch itself is
recorded). It is meant for businesses that keep FDA-regulated electronic records.

Software alone is never "Part 11 compliant": compliance is the combination of a validated
system, your written procedures, training and records. This folder gives you the system
side and templates for your side.

| Document | Purpose |
|---|---|
| [traceability-matrix.md](traceability-matrix.md) | Each Part 11 requirement → how Krov WorkAgent meets it → the automated test that proves it, or your procedure |
| [validation-plan.md](validation-plan.md) | Installation, operational and performance qualification (IQ / OQ / PQ) using the built-in tests and rehearsal |
| [sop-templates.md](sop-templates.md) | Procedure templates: e-signatures, access control, audit trail review, backup and restore, change control, training |
| [fda-certification-letter.md](fda-certification-letter.md) | The letter §11.100(c) requires before you use electronic signatures |

## What Part 11 mode does

* **Record history (§11.10(e))** — the database itself records every create, change and
  delete of every business record: server time (UTC), the signed-in person, the record,
  the old and new value of every changed field, and the reason (the e-signature that
  authorized it, or an `X-Change-Reason` given with the change). Passwords, keys and
  tokens are never copied into it. Earlier values are never overwritten.
* **Protected audit records** — history entries, signatures, seals and the audit log can't
  be edited or deleted by the application or any user (database permissions and a
  blocking trigger). Every entry carries a SHA-256 fingerprint; every 5 minutes new
  entries are chained and sealed with a key-signed (HMAC-SHA256) seal. **Audit trail →
  Check now** recomputes everything and reports any entry that was changed, removed or
  added, even by someone with database administrator rights.
* **Electronic signatures (§11.50, 11.70, 11.100, 11.200)** — approve, post, close, reopen,
  release, reject, certify, void, reverse and remit need a signature at that moment: the
  person re-enters their password (and authenticator code when they use two-step sign-in),
  and the signature records the printed name, email, date and time, the meaning
  ("Approved", "Posted", …) and a fingerprint of the exact version of the record. It
  authorizes that one action on that one record once, within 2 minutes, and is shown with
  the record in the Audit trail.
* **Copies for inspection (§11.10(b))** — the record history and signatures can be
  filtered, printed (Print), and exported in full as CSV.

## Always on, for every workspace

Personal accounts and role permissions; two-step sign-in for owners; sessions end at
sign-out and on password change; failed sign-ins and failed signatures are recorded;
the audit log can't be edited or deleted; encrypted secrets, files and backups.

## What remains your responsibility

Written procedures, training records, periodic audit-trail review, validation of your
configuration (see the validation plan), the certification letter to the FDA, and the
record-retention periods your predicate rules require (nothing in Krov WorkAgent deletes
history; keep backups for the same period).
