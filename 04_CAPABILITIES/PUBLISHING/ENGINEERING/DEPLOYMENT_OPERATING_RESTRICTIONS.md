# Deployment operating restrictions and certification requirements

**Date:** 2026-12-10 · **Scope:** the deployment safety work merged from PR #20. Accepted for
controlled local engineering only. **No production publishing or credential expansion is
authorized.**

## 1. One machine, one receipts folder

The execution lock is a local file lock. It does not coordinate separate computers, separate
checkouts, separate receipts folders, hosted agents or hosted connectors.

- Run deployments from one designated machine, using one receipts folder.
- Do not place that folder on a network or cloud-synced drive and treat the lock as shared.
- Do not run a hosted connector or manual publish for the same publication while this runs.
- Keep the folder's records. Deleting both an intent and its receipt is not detected.

Lifting this needs a shared lock or a destination-side idempotency guarantee, separately reviewed.

## 2. Reconciliation authority

A reconciliation records what a person found at the destination. It **releases or confirms a
blocked attempt and nothing else**: it does not approve content, change a package or replace
Founder approval.

- **Authorized:** the Founder, or a person the Founder names for it in writing. No one is named yet.
- **Not authorized:** agents and automated runs deciding on their own that an attempt may be retried.
- Check the destination first, then record what was seen with `python -m control_plane.reconcile`.
- **Not enforced by code:** the operator name is recorded as typed. Anyone who can write to the
  receipts folder can add a record. Treat folder access as the real boundary.

The authority rule above is accepted institutional policy (2026-12-10). The four #14 items below are
mandatory before unattended production deployment; a compensating control does not replace them.

## 3. Required before production certification

| Requirement | Tracked |
|---|---|
| WordPress staging and PCP-CERT-001 | #9 |
| Authenticated requests and writes with the institutional `User-Agent` | #9 |
| Readback verification against real WordPress, including its content filtering | #9 |
| Duplicate lookup with `status=` and `context=edit` under the publishing account's permissions | #9 |
| Orchestrator credential handling and `preflight()`; it can do neither today | not yet filed |
| Write intent for any media upload; `upload_media()` has none | not yet filed |
| **Unattended only:** authenticated reconciliation authority | #14 |
| **Unattended only:** protected append-only records | #14 |
| **Unattended only:** tamper detection | #14 |
| **Unattended only:** execution and reconciliation privileges separated | #14 |
| Unattended runner and its authentication, using the publishing environment | #14 |
| Buffer native media, if used | #12 |

Also unverified: durability under actual power loss.
