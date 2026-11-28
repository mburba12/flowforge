# Validation plan (template)

Fill in the bracketed parts, execute, attach the evidence, and have the plan and report
approved (signed) by your quality unit before relying on Krov WorkAgent for regulated
records. Repeat the OQ for every update that changes the system.

**System:** Krov WorkAgent, version [git commit, e.g. from `var\updates\<stamp>\update.log`]
**Intended use:** [which regulated records, e.g. batch release approvals]
**Risk assessment:** [summary; what happens if a record or signature were wrong]

## 1. Installation qualification (IQ)

| # | Check | How | Expected | Result / evidence |
|---|---|---|---|---|
| IQ-1 | Correct version deployed | `git -C <folder> rev-parse --short HEAD` and the update log | Matches the approved version | |
| IQ-2 | Database at the expected schema | `Test-FlowForgeStack.ps1` "migration at head" | PASS | |
| IQ-3 | Security controls in place | `Test-FlowForgeStack.ps1` (row-level security, restricted role, isolation) | All PASS | |
| IQ-4 | Record-history trigger on every business table | `Test-FlowForgeStack.ps1` "record history on every tenant table" | PASS | |
| IQ-5 | Time source | Windows time synchronization on (Settings → Time & language → Set time automatically) | On | |
| IQ-6 | Backups encrypted and scheduled | Task "Krov WorkAgent daily backup" exists; latest backup ends in `.enc` | Yes | |
| IQ-7 | Disk encryption | `Get-BitLockerVolume` / Device encryption | On | |

## 2. Operational qualification (OQ)

| # | Check | How | Expected | Result / evidence |
|---|---|---|---|---|
| OQ-1 | Full automated regression | `.\scripts\production\Invoke-FlowForgeRehearsal.ps1 -FromProductionBackup` (runs the backend and browser test suites on a copy of production) | REHEARSAL PASSED | Report folder `var\rehearsal\<stamp>` |
| OQ-2 | Part 11 behaviour | Included in OQ-1: `tests/workflows/test_part11.py`, `web/e2e/part11.spec.ts` | Passed | |
| OQ-3 | Tamper detection | In a test workspace, run `test_seals_detect_tampering` with `FLOWFORGE_TEST_OWNER_URL` set | Passed | |
| OQ-4 | Backup and restore | Included in OQ-1 (R10) | Passed | |

## 3. Performance qualification (PQ) — in your workspace, with your process

| # | Check | How | Expected | Result |
|---|---|---|---|---|
| PQ-1 | Turn on Part 11 mode | Settings → Compliance (owner) | Status "on"; Audit trail shows the switch | |
| PQ-2 | Create and change a regulated record | [your record] | History shows created / changed with old and new values, your name and server time | |
| PQ-3 | Sign | Approve / post the record | Signature dialog; printed name, time and meaning recorded and shown | |
| PQ-4 | Wrong password when signing | Enter a wrong password | Refused; "signature_failed" in the audit log | |
| PQ-5 | Inspection copy | Audit trail → Export and Print | Complete, readable | |
| PQ-6 | Integrity | Audit trail → Check now | "Intact" | |
| PQ-7 | Restore | Restore a backup into a scratch database (runbook) | Records and history present | |

## 4. Report

Deviations: [list and resolution]  •  Conclusion: [fit for intended use]  •
Approved by: [name, title, date, signature]
