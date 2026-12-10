# Security remediation: authenticated redirects in wordpress_v1

**Issue:** #15 (High) · **Date:** 2026-12-10 · **Status:** awaiting independent architectural review

## Finding

`wordpress_v1` set `Authorization` as an ordinary header and used `urllib`'s default opener, which
follows redirects and copies the header to the new location:

- to a different origin;
- from HTTPS to plain HTTP;
- and it turns a redirected `POST` (301, 302, 303) into a `GET`. A 200 from that `GET` could be
  read as a successful write.

Reproduced with synthetic credentials on Python 3.14.3 and 3.14.11. No Python patch changes it.

**Exposure:** none known. The adapter is an uncertified candidate with no recorded production
execution. **No credential was rotated** and none was used in testing.

## Decision: refuse every redirect on authenticated requests

Rejecting only cross-origin and downgrade redirects would leave the `POST`-to-`GET` problem, need
origin comparison code that can be wrong, and gain nothing: the API base is a fixed canonical URL.
Seven REST paths on the production site were checked anonymously and none redirects. A future
redirect means misconfiguration and should stop the run.

## Change

Only `control_plane/adapters/wordpress_v1.py`:

- a private opener whose redirect handler follows nothing, for JSON and multipart requests;
- `Authorization` added as an unredirected header, as a second safeguard;
- a 3xx raises `WordPressHTTPError` with that status. The `Location` value is not reported.

Approval, hashing, idempotency and receipt code are unchanged. The error takes the existing path:
the orchestrator records it as a failure and does not retry. Existing mocks were retargeted from
`urllib.request.urlopen` to the private opener; their assertions are unchanged.

## Evidence

`tests/test_wordpress_v1_redirects.py` uses real local HTTP and HTTPS servers and synthetic
credentials: statuses 301, 302, 303, 307, 308 × GET, JSON POST, multipart POST × cross-origin, same
origin and HTTPS-to-HTTP. The redirect target receives **no request at all**. Also: normal HTTPS
requests still authenticate, an untrusted certificate is still rejected, and a control test shows
the standard library does forward the header, so the servers would detect a leak.

| Run | Result |
|---|---|
| New tests against the old adapter | 33 failed, 19 passed |
| Full suite, 3.14.3 and 3.14.10 | 144 passed, 6 skipped |
| Full suite, 3.14.11 with OpenSSL 4.1.1 | 144 passed, 6 skipped |
| Four script runners | exit 0 |
| pip-audit (PyPI, OSV) | no known vulnerabilities |

Some old-adapter cases passed because `urllib` already refuses a `POST` on 307 and 308.

## Audit of other authenticated clients

Searched tracked code for HTTP libraries, `curl`, and credential headers.

| Client | Sends a credential | Redirect behavior |
|---|---|---|
| `adapters/wordpress_v1.py` | Basic | **Fixed here** |
| `ENGINEERING/buffer_media_sandbox.py` | Bearer | Already refuses all redirects |
| Brevo, Meta, LinkedIn adapters | not implemented | Must meet this rule when built |
| Deployed signup form (`reference/…AS_DEPLOYED.html`) | No | Browser rules apply |

Not covered: hosted connectors (Buffer, WordPress), commands typed ad hoc by agents, and untracked
scripts.

## Observed, not changed

1. `publish()` ignores a failed slug search and creates a post anyway, so a transient error could
   duplicate content. Tracked separately.
2. The production site returns 403 to Python's default `User-Agent` and 200 to a named one. The
   adapter sends the default, so it would fail preflight there. Noted on #9.

## Rollback

Revert the merge commit. That restores the vulnerable behavior, so prefer fixing forward.
