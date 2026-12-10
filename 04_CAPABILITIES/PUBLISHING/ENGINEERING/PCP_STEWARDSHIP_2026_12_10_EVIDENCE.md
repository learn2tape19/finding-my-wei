# December 2026 stewardship — verification evidence

**Work order:** [PCP_STEWARDSHIP_2026_12_10.md](PCP_STEWARDSHIP_2026_12_10.md) · PR #11
**Run:** 2026-12-10, macOS 15 (Darwin 24.6.0, x86_64), uv 0.10.4 / 0.13.14

| Workstream | Result |
|---|---|
| Dependency security remediation | **PASS** |
| Regression suite and dependency audit | **PASS** (6 staging tests skipped: no staging exists) |
| Buffer native upload, live sandbox | **BLOCKED**: institutional API key rejected (401) |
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

Several of these tests guard the approval gate, so **before this change that gate had less test
coverage than the suite suggested.**

### Observed, not changed (frozen core)

- A missing approval file raises `ApprovalFileError`, never `ApprovalNotFoundError`. It still fails closed.
- `datetime.utcnow()` deprecation warnings in `receipts.py` and `wordpress_v1.py`.
- `test_orchestrator_recomputes_hash_on_mutation` returns a value instead of only asserting.
- Compiled `.pyc` files are tracked in git, so running the suite dirties the tree.

## 3. Buffer native upload

### Blocker

`{ account { id } }` with the stored key returns HTTP 401, `UNAUTHENTICATED`, "Access token is not
valid". The adapter records a successful read on 2026-09-13 and the config file was last modified
2026-08-18, so the key was revoked or expired server-side. Why was not determined. No other
credential was searched for or created.

Consequences: queue readback, duplicate checks and any new scheduling through the API are
unavailable. Posts already scheduled live on Buffer's servers and do not use this key; their state
could **not** be re-verified in this run.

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

### To finish the evaluation

Founder creates a Buffer API key with `assets:write`, `assets:read` and post read access, stores it
in `~/.config/buffer/config.json`, then:

```
python3 04_CAPABILITIES/PUBLISHING/ENGINEERING/buffer_media_sandbox.py \
  --organization 6a3d317b545b077504a4771b --receipt buffer_sandbox_receipt.json
```

The harness uploads two identical synthetic PNGs, compares stored bytes, checks refusal of a bad
key, a foreign organization and a bad format, terminates an unfinished upload, and compares the
scheduled/draft queue before and after. It refuses GraphQL mutations. Its offline tests
(`tests/test_buffer_media_sandbox.py`) verify the harness against a local fake, **not** Buffer.

Not covered by the harness: whether a token without `assets:write` gets 403 (needs a second,
narrower key), JPEG handling, and attaching an asset to a post (no isolated test channel exists).

**Recommendation:** keep the WordPress-hosted media pathway. Do not adopt native upload until the
live run shows byte preservation.

## Rollback

Dependency pins: revert the PR, or restore `pytest==7.4.3` / `PyYAML==6.0.1` from commit `4d6efe5`
(this reintroduces CVE-2025-71176). Nothing was deployed.
