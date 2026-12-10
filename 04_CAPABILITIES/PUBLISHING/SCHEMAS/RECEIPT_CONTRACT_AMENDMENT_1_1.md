# Deployment receipt contract 1.1

**Issue:** #19 (also #18 review) · **Date:** 2026-12-10 · **Status:** accepted by independent architectural
review for **controlled local engineering**. Not certified for production.

## Why

The WordPress adapter returned `draft`, `future` and `publish`, which contract 1.0 rejects. A
successful write was therefore recorded as a failure.

## Changes

| Change | Detail |
|---|---|
| New status | `DRAFT` |
| New fields | `intent_id`, `payload_sha256`, `write_outcome` (`applied`, `not_applied`, `unknown`) |
| New `error_class` values | `WRITE_OUTCOME_UNCERTAIN`, `VERIFICATION_FAILED` |

| Adapter state | Receipt status |
|---|---|
| `draft` | `DRAFT` |
| `future` | `SCHEDULED` |
| `publish` | `PUBLISHED` |
| anything else | `FAILED_REQUIRES_FOUNDER`, outcome `unknown` |

**Verification is separate from status.** `status` says what state the publication reached;
`verification.passed` says whether readback confirmed it. A failed verification is recorded as
`FAILED_REQUIRES_FOUNDER` and is never reported as success. The adapter no longer defaults a missing
state to a success value.

## Compatibility

- Readers accept 1.0 and 1.1. Existing 1.0 receipts keep their meaning and are not rewritten.
- A 1.0 receipt may not use `DRAFT` or the new fields.
- Writers emit 1.1 only. **Software that reads only 1.0 must not share a receipts folder** with this
  code: it would not recognise `DRAFT` as a completed deployment.

## Related records

| Record | Schema | Folder |
|---|---|---|
| Write intent | `write.intent.schema.json` | `<receipts>/intents/` |
| Reconciliation | `reconciliation.schema.json` | `<receipts>/reconciliations/` |

All three are append-only. One unreadable or invalid record in any of the folders stops every
deployment that uses that receipts folder.

## Rollback

Reverting the code leaves 1.1 receipts that 1.0 code reads loosely and may not recognise. Check the
destination by hand before deploying with older code.
