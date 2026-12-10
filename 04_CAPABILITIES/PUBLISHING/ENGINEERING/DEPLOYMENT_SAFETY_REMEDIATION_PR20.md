# Deployment safety remediation (PR #20)

**Date:** 2026-12-10 · **Status:** awaiting independent architectural review. Nothing published.

| Review item | Implementation | Tests (`tests/test_deployment_safety.py`) |
|---|---|---|
| 1. History fails closed | Every record is read and validated; any failure raises | corrupt and unreadable records, all three folders |
| 2. Append-only reconciliation | `record_reconciliation()`, `control_plane.reconcile`; references intent and original receipt by hash | originals unchanged; edited or deleted original rejected |
| 3. Durable write intent | Flushed to stable storage (`F_FULLFSYNC` on macOS) before `publish()` | interrupt, killed process, failed receipt write |
| 4. Verification | `success` is false unless `verification.passed` is `True`; WordPress readback now compares title, content, excerpt, slug, status, date, terms, author, media | mismatch cases |
| 5. Single execution | Non-blocking file lock per receipts folder | second thread refused; lock freed on crash |
| 6. Contract 1.1 | `SCHEMAS/RECEIPT_CONTRACT_AMENDMENT_1_1.md` | state mapping, 1.0 fixtures |
| 7. Tests | above | |
| 8. Payload binding | see below | substitution, tampering, escape, adapter rewrite |

## Payload binding

**Before this change the payload was not bound to the approval.** The manifest and approval were
checked, then whatever the caller passed went to the adapter.

Now `payload_ref` must name one manifest asset: a JSON file inside the package. Its `sha256` is part
of `package_hash`, which the Founder approval states. The orchestrator hashes the bytes it parses,
gives the adapter that object, and refuses a different caller-supplied payload or a `prepare()` that
changes it. `deploy_all` now gives each destination its own approved payload.

**Package authors must comply:** a `payload_ref` that is only a label is refused.

## Behaviour a reviewer should weigh

- `VERIFIED` is no longer written; verification lives in `verification.passed`.
- Any unresolved attempt blocks that publication and destination for every package hash.
- A WordPress readback that WordPress itself altered (for example HTML filtering) fails verification
  and needs reconciliation.

## Not covered

- Intents cover orchestrated `publish()` only. `upload_media()` has no orchestrated path; any future one
  needs its own intent.
- Durability was not tested by cutting power.
- The lock covers one machine and one receipts folder. **Run publishing from one place only.**
- Deleting both an intent and its receipt is not detected. Keep the folder under version control.
- Operator names are recorded, not authenticated.
- `payload_sha256` covers the payload. Taxonomy IDs and the post author are resolved on the site.
- The orchestrator still passes no credentials and calls no `preflight()`, so it cannot publish to
  WordPress. That is unchanged and deliberate until certification.
