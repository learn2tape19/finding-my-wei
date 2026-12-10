# December 2026 stewardship — verification evidence

**Work order:** [PCP_STEWARDSHIP_2026_12_10.md](PCP_STEWARDSHIP_2026_12_10.md) · PR #11
**Run:** 2026-12-10, macOS 15 (Darwin 24.6.0, x86_64), uv 0.10.4 / 0.13.14

| Workstream | Result |
|---|---|
| Dependency security remediation | **PASS** |
| Regression suite and dependency audit | **PASS** (6 staging tests skipped: no staging exists) |
| Connected Buffer integration | `upload_asset` and `list_assets` **availability confirmed** by Taylor, 2026-12-10 (Founder-reported); **live execution unverified** |
| Locally stored Buffer API key | **Rejected (401)**: a separate authentication path |
| Buffer native upload, live sandbox | **Not run.** Tracked separately; does not gate this PR |
| Integrity, permissions, readback, idempotency, rollback | **Not verified live.** Harness ready; documentation and schema findings below |

## 1. Dependencies

| Package | Before | After |
|---|---|---|
| pytest | 7.4.3 | 9.0.3 (minimum release fixing CVE-2025-71176; latest is 9.2.0) |
| PyYAML | 6.0.1 | 6.0.4 (latest) |

`control_plane/requirements.lock` pins direct and transitive dependencies with hashes. Install:

```
uv pip sync --require-hashes control_plane/requirements.lock
```

**Compatibility:** both new pins require **Python 3.10 or newer**. macOS `/usr/bin/python3` is 3.9.6
and can no longer be used. No GitHub workflow exists in this repository, so no runner needed changing.
The lock file resolves for 3.10+ but was exercised only on 3.14.

### Audit (pip-audit 2.10.1)

| Set | Source | Result |
|---|---|---|
| Baseline pins | PyPI | pytest 7.4.3: PYSEC-2026-1845 (CVE-2025-71176), fixed in 9.0.3 |
| Candidate lock | PyPI | No known vulnerabilities |
| Candidate lock | OSV | No known vulnerabilities |

The audit covers Python packages, not the interpreter. The suite passed on 3.14.3 (installed on this
machine) and on 3.14.10 (isolated, newest build uv offered). python.org lists 3.14.11, which was not
tested. **The machine interpreter is several patch releases behind and was not changed.**

## 2. Regression results

| Run | Python | pytest result |
|---|---|---|
| Baseline pins, tests as committed | 3.14.3 | 59 passed, **8 failed**, 6 skipped |
| Candidate pins, tests as committed | 3.14.3 | 59 passed, **8 failed**, 6 skipped |
| Baseline pins, corrected tests | 3.14.3 | 71 passed, 6 skipped |
| Candidate pins, corrected tests | 3.14.3 | 71 passed, 6 skipped |
| Candidate lock, corrected tests + sandbox tests | 3.14.10 | 75 passed, 6 skipped |

| Final correction pass | 3.14.3 and 3.14.10 | 92 passed, 6 skipped; 4 script runners exit 0; pip-audit (PyPI and OSV) clean |

The four script runners (`run_tests.py`, `run_complete_tests.py`, `run_remediation_tests.py`,
`test_remediation_behavioral.py`) exit 0.

Parity between baseline and candidate: the 4 YAML files in the repository parse to an identical
digest (`8580dc7c…1685`) and fixture package hashes are identical.

### The 8 failures predate this work and were test defects

No file under `control_plane/` changed except the new lock file and `requirements.txt`.

| Test | Defect |
|---|---|
| hash format validation | "valid" sample hash was not 64 hex characters |
| destination not approved; valid deployment | same malformed literal, so the gate stopped at hash mismatch |
| unapproved package | expected the wrong error for a missing approval file |
| wrong approval state | fixture lacked a hash, so the state check was never reached |
| missing asset | `PackageHashError` was never imported |
| two orchestrator recomputation tests | referenced asset files that did not exist |
| valid deployment (second defect) | asserted a field `resolve_destination` does not return |

Added coverage: incomplete approval, and malformed or unsafe registry YAML (3 cases).

The correction pass also removed a `return True` from `test_orchestrator_recomputes_hash_on_mutation`; its
assertions are unchanged and its pytest warning is gone.

Several of these tests guard the approval gate, so **before this change that gate had less test
coverage than the suite suggested.**

### Observed, not changed (frozen core)

- A missing approval file raises `ApprovalFileError`, never `ApprovalNotFoundError`. It still fails closed.
- `datetime.utcnow()` deprecation warnings in `receipts.py` and `wordpress_v1.py`.
- Compiled `.pyc` files are tracked in git, so running the suite dirties the tree.

## 3. Buffer native upload

### Local API key (separate from the connected integration)

`{ account { id } }` with the stored key returns HTTP 401, `UNAUTHENTICATED`, "Access token is not
valid". The adapter records a successful read on 2026-09-13 and the config file was last modified
2026-08-18, so the key was revoked or expired server-side. Why was not determined. No other
credential was searched for or created.

Consequences are limited to direct GraphQL with this key, including the upload harness. It says
nothing about the connected integration. The queue was **not** re-verified by this run.

The Founder reports that Taylor independently verified the connected Buffer integration on
December 10. This record has no method or output for that check, and this run did not reproduce it:
no Buffer connector was connected in its session, and none was added.

### What this run touched

Two authenticated read queries (both rejected), unauthenticated public schema introspection, and an
unauthenticated `OPTIONS` plus empty `POST` to the upload service (204 and 401). **No asset, post,
draft or idea was created or changed.**

### From Buffer's documentation and public schema (not live-verified)

Source: https://developers.buffer.com/guides/hosting-media.md

- Uploads use tus 1.0.0 at `uploads.buffer.com`, outside GraphQL. The adapter's "no upload capability" is out of date.
- Scopes: `assets:write` to upload, `assets:read` to read back.
- Attach by `image.id`. `ImageAssetInput` still also accepts `url`.
- Images up to 10 MB. HEIC and AVIF are converted, so hashes will not match for those.
- **Rollback is limited:** an unfinished upload can be terminated, a finished one cannot be deleted.
  The schema has no delete-asset mutation. Unattached assets expire after 7 days.
- **No idempotency mechanism is documented**, and `CreatePostInput` has no idempotency key. A retried
  upload should be assumed to create a second asset, so the control plane must record asset IDs by
  file SHA-256 and keep its own duplicate-post check.
- The response gives a storage `source` URL. Whether it is anonymously readable, and returns the
  exact bytes, is the main open question for hash parity with the WordPress pathway.
- Limits: 30 uploads per minute, 300 per hour.
- No code in this repository calls Buffer, so there are no legacy link-attachment call sites to migrate.

### Sandbox harness (not yet run against Buffer)

`ENGINEERING/buffer_media_sandbox.py` uploads two identical synthetic PNGs, compares stored bytes,
checks refusal of a bad key, a foreign organization and a bad format, terminates an unfinished
upload, and compares the scheduled and draft queue before and after.

Safeguards, covered by offline tests against a local fake (they verify the harness, **not** Buffer):

- GraphQL mutations are refused; redirects are not followed.
- The key is sent only to Buffer's two endpoints (or `http://127.0.0.1` in tests); media is fetched
  without it, only over HTTPS from the documented storage host.
- Receipts keep an allow-list of fields: no storage URLs or response bodies. They are created
  owner-only and never overwrite an earlier file. Errors never echo service text.
- A failure after upload still records created asset IDs and takes the closing queue snapshot.

It needs an API key with `assets:write`, `assets:read` and post read access. Creating one is a
Founder decision and is **not requested now**. Not covered: a token lacking `assets:write`, JPEG
handling, and attaching an asset to a post (no isolated test channel exists).

**Recommendation:** keep the WordPress-hosted media pathway. Do not adopt native upload until a
live run shows byte preservation.

## 4. Can the connected integration meet institutional requirements?

Sources: https://developers.buffer.com/guides/integrations/mcp.md and the connector directory entry,
read 2026-12-10. **Assessed from documentation; no connector call was made in this run.**

| Requirement (BUFFER_V1_ADAPTER) | Connector | Fit |
|---|---|---|
| Resolve account and organization | `get_account` | Yes |
| Resolve destinations by ID; check disconnected and locked | `list_channels`, `get_channel` ("connection status") | Disconnected: yes. **Locked: confirm in a live read** |
| Duplicate-check the window | `list_posts` with `dueAt`, channel and status filters | Yes |
| Create approved objects with WordPress HTTPS media | `create_post` with asset `url` | Yes |
| Independent readback and reconciliation | `get_post` | Yes. Doctrine still requires it, even though Buffer says it is unnecessary |
| Receipts | None; the operator writes them | Manual |
| Idempotency | None documented | Manual duplicate check |
| Least privilege | OAuth reaches the whole account, including delete and publish-now | **Weaker than a scoped key** |
| Unattended execution (remote runner) | Interactive OAuth | **No** |
| Reproducible version pin | Hosted service | No |
| Native upload | `upload_asset`, `list_assets` exposed (not in the public documentation) | **Available; execution unverified, not certified** |

| Capability | Status on December 10 |
|---|---|
| Connector exposes `upload_asset` and `list_assets` | **Confirmed** by Taylor, independently (Founder-reported; method and output not attached) |
| A file uploaded through it, read back and byte-compared | **Not verified** |
| Permissions, idempotency and rollback of that path | **Not verified** |
| Approval for institutional use | **None.** Native upload stays uncertified |

Buffer's public documentation lists 17 connector tools and neither of these; the connector directory
lists 22, with only some names visible. This run made no connector call of its own.

**Conclusion:** the connected integration is sufficient for supervised, Founder-approved scheduling and
readback on the existing WordPress media pathway, subject to the locked-channel check. **No new
locally stored API key is needed for that.** Revisit when an unattended runner is engineered, which
will need a scoped credential. Connecting additional clients is itself an access grant and needs
Founder approval.

## 5. Merge readiness

This PR changes dependency pins, tests, documentation and an uninvoked sandbox script. No control
plane code, workflow, credential or publication changes. It does not depend on Buffer live
certification, which stays open along with WordPress staging.

## Rollback

Dependency pins: revert the PR, or restore `pytest==7.4.3` / `PyYAML==6.0.1` from commit `4d6efe5`
(this reintroduces CVE-2025-71176). Nothing was deployed.

## 6. Merge record and final status

**Merged 2026-12-10 20:18 UTC:** PR #11 into `main` as merge commit
`4f5cd8dd20528398324a3526e9be0b9278977b9a` (parents `4d6efe5`, `7ba13e7`; branch history preserved).
Approved by the Founder after architectural review.

**Verified on a clean clone of the merge commit:** its tree matches the reviewed head; 92 passed,
6 skipped on Python 3.14.3 and 3.14.10; the four script runners exit 0; pip-audit (PyPI and OSV)
reports no known vulnerabilities.

**Dependency remediation: CLOSED.** Remaining work, tracked separately:

| Work | Issue |
|---|---|
| Buffer native media certification | #12 |
| SiteGround staging recovery and PCP-CERT-001 | #9 |
| Maintained Python runtime patch evaluation | #13 |
| Unattended publishing runner authentication | #14 |
