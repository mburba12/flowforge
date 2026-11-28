# Standard operating procedure templates

Adapt to your organization, approve through your document control, train users, and keep
the training records. Bracketed text is for you to fill in.

## SOP 1 — Electronic signature policy (§11.10(j), 11.100, 11.200)

1. Electronic signatures in Krov WorkAgent are the legally binding equivalent of the
   signer's handwritten signature.
2. Each person signs only with their own account and never shares their password,
   authenticator app or recovery codes. Sharing is a disciplinary matter.
3. A signature's meaning is the one shown in the signature dialog ("Approved",
   "Posted", …). Sign only what you have reviewed.
4. Report a lost phone, a suspected password leak, or a signature you did not make to
   [quality contact] immediately; the account is deactivated or its password reset.
5. Each user signs an acknowledgement of this policy before their account is enabled
   for Part 11 records.

## SOP 2 — Access control (§11.10(d), (g), 11.100(a)-(b), 11.300)

1. Accounts are created only by an owner after verifying the person's identity
   [how: e.g. government ID checked by HR].
2. One account per person; no shared or generic accounts; email addresses are personal.
3. Roles follow least privilege: [role → duties table].
4. Owners and anyone managing users or billing use two-step sign-in (enforced).
5. Passwords: at least 12 characters, changed every [N] days and immediately if exposed.
6. Leavers are deactivated on their last day (takes effect immediately). Accounts are
   reviewed [quarterly]: Settings → Users.

## SOP 3 — Audit trail review (§11.10(e))

1. [Weekly/monthly], [role] reviews Audit trail → Record history for the regulated
   record types, looking for unexpected changes, deletions or users.
2. [Monthly], run Audit trail → Check now and file the result. Any "NOT intact"
   result is a deviation: preserve the system, notify [quality], investigate.
3. Review "sign_in_failed" and "signature_failed" entries in Latest changes.

## SOP 4 — Backup, restore and retention (§11.10(c))

1. Encrypted backups run daily at 2:30 AM and are copied to [off-computer location].
2. The backup key is stored in [password manager / safe], accessible to [two people].
3. [Quarterly], restore the latest backup into a scratch database (runbook) and record
   the result.
4. Records and their history are retained for [period from predicate rules]. Archive
   copies of backups for that period [where, how].

## SOP 5 — Change control (§11.10(a), (k))

1. Every update is tested in a rehearsal on a copy of production before going live
   (`Invoke-FlowForgeRehearsal.ps1`); the rehearsal report is the test evidence.
2. Updates are applied with `Update-FlowForge.ps1` (automatic backup, rollback on failure).
3. [Quality] assesses each update's impact and decides whether to repeat the OQ/PQ.
4. The version (git commit) in use is recorded in the update log.

## SOP 6 — Training (§11.10(i))

1. Before using Part 11 records, users are trained on: signing in and two-step sign-in,
   the meaning of each signature, this SOP set. Record date, trainer and trainee.
2. Retrain after significant changes.
