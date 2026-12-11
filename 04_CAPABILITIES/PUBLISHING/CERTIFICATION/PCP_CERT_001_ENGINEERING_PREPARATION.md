# PCP-CERT-001 engineering preparation

**Issue:** #9 · **Date:** 2026-12-10 · **Status:** proposed, for architectural review. **No code is
changed.** No production destination or credential is involved.

## Verdict

PCP-CERT-001 cannot run yet, for two independent reasons: no staging site exists (#9), and the control
plane cannot drive the WordPress adapter. The second needs the narrow amendment below.

## Demonstrated gaps

Reproduced offline on `main` at `327b939`, with a fake site and network connections blocked.

| # | Observed | Needed for |
|---|---|---|
| G1 | The orchestrator passes `{}` as credentials, so the real adapter fails before any write | every write step |
| G2 | The orchestrator never calls `preflight()`, which `publish()` requires | CERT-02 |
| G3 | `preflight()` passes with media, categories and tags all refusing | CERT-02 |
| G4 | `preflight()` passes on any HTTPS host, as any user; `username` comes back empty | preflight 4, 9, 10 |
| G5 | The registry entry can be repointed after approval and the approval stays valid | production isolation |
| G6 | `upload_media()` sends a write with no approval, preflight or intent | CERT-04 |
| G7 | With no adapter supplied, the dry-run adapter records `PUBLISHED` / `applied`, and that receipt then blocks the real run | evidence integrity |

By inspection: there is no deployment entry point (script or CLI), and no certification destination.

## Required invariant

On the sanctioned path, every authenticated write happens in this order. Nothing authenticates before
step 3, and nothing writes before step 6.

1. Execution lock.
2. Package hash, **Founder approval**, payload and asset bytes, destination, history.
3. Load credentials.
4. **Preflight**, including destination identity (reads only).
5. Prepare; the approved payload must be unchanged.
6. **Durable write intent.**
7. Writes: media, then post.
8. Readback, receipt.

Today steps 1, 2, 5, 6 and 8 hold, and post creation and update sit at step 7. Media upload is outside
it. Python cannot stop other code holding the credential from calling the client directly, so the
second half of the control is procedural: **only the certification entry point is given the
credential.**

## Minimum amendment

### A. Credential injection

- The orchestrator takes a credential provider and calls it only at step 3.
- The provider reads the values named by the destination's `secret_refs` from the process environment.
  For this supervised run the operator fills the environment from the macOS Keychain at launch.
- Only `username` and `app_password` are secrets. `base_url` is configuration, from the registry.
- No credential in arguments, files in the repository, intents, receipts, logs or evidence.
- Use a staging-only account and Application Password, revoked after the run.

### B. Destination identity

- A certification-only registry file with one enabled destination,
  `tao.wordpress.staging-certification`, holding `base_url`, `expected_user_id`, `expected_username`
  and `environment: certification`. Production entries are not in that file.
- The manifest destination declares `base_url`, and the package hash includes it when present, as it
  already does for `publish_at`. The Founder's approval then covers the host. Existing hashes do not
  change. (Closes G5.)
- Preflight requires all of: registry `base_url` equals the approved one; the site's own `url` and
  `home` from `/wp-json/` match it; `/users/me?context=edit` returns the expected ID and username.
- The entry point refuses `taoclinicaltouch.com` and its `www` form outright.

### C. Mandatory preflight

- The orchestrator calls `preflight()` for every adapter; an adapter without one cannot run.
- It requires posts, media, categories and tags to all answer. (Closes G3.)
- 401 and 403 are recorded as `BLOCKED_AUTH` / `not_applied` (CERT-11); today they would be
  `FAILED_REQUIRES_FOUNDER`.
- No intent is written when preflight fails.

### D. Media upload

One featured image, taken from the approved package:

- The payload names a package asset; the orchestrator checks its bytes against the approved hash and
  passes them to the adapter. Alt text and media type come from the hashed manifest.
- `publish()` resolves taxonomy and the duplicate check first, then uploads, then writes the post.
  Both writes are covered by the **one existing write intent**, so the receipt contract and the
  reconciliation records do not change.
- Once an upload has been sent, no later failure may be recorded as `not_applied`.
- The upload method is no longer public. The receipt's details name the media ID.
- A retry after reconciliation can leave a second media object. Record it; CERT-06 allows this.

### E. Entry point

A small supervised script: explicit WordPress adapter (never the dry-run default, closing G7),
certification registry only, its own receipts folder on local disk, outside the repository and any
synced folder.

### Not included

Media idempotency, delete operations, other platforms, unattended operation (#14), any refactor.

## Tests required before the amendment is reviewed

Against fake sites: no credential is loaded when approval or hash fails; no write when any preflight
or identity check fails; wrong host, user or manifest `base_url` is refused; upload without intent is
impossible on the orchestrated path; uncertain upload blocks retry; secrets absent from every record.

## Decisions needed

1. **Authorize amendment A to E?** The certification runbook requires authorization before frozen
   code changes. Without D, CERT-04 is `BLOCKED` and the result cannot be `CERTIFIED`.
2. **Bind `base_url` into the package hash (recommended)?** The alternative is to trust the registry
   file and review it by hand.
3. **Cleanup (CERT-12).** The control plane cannot delete. Proposed: a named person removes the test
   objects in wp-admin and records it. These are authenticated writes outside the gate, so the
   exception should be explicit.

## Not verified until staging exists

Authenticated requests through Cloudflare with the institutional `User-Agent`; the shape of
`/wp-json/` and `/users/me` on this site; content filtering on readback; schedule and timezone
behaviour; whether the clone rewrites its own URL and is protected from public access.

## Order of work

1. Taylor: staging recovery with SiteGround.
2. Amendment A to E, offline, in one pull request; independent review. Can run in parallel with 1.
3. Staging identity recorded, certification account created by a person.
4. Run PCP-CERT-001 against the reviewed commit.
