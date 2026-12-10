# Merge record: PR #16 and PR #17

Approved by independent architectural review; merged 2026-12-10 in that order, merge commits.

| PR | Subject | Head | Merge SHA |
|---|---|---|---|
| #16 | Refuse redirects on authenticated `wordpress_v1` requests (closes #15) | `2aff871` | `884ac73ba312ea214f03017ff41a7ec2cbcf3da7` |
| #17 | Python 3.14.11 runtime evaluation (#13 stays open) | `a6b9629` | `3883400993f0442eb3c343f8828cdaec99a955f9` |

## Verification of `main` at `3883400`

| Interpreter | TLS | Result |
|---|---|---|
| 3.14.3 (installed) | OpenSSL 3.6.1 | 144 passed, 6 skipped |
| 3.14.10 (isolated) | OpenSSL 3.5.10 | 144 passed, 6 skipped |
| 3.14.11 (isolated, patched) | OpenSSL 4.1.1 | 144 passed, 6 skipped |

Four script runners exit 0 (3.14.10). `pip-audit` 2.10.1 on `requirements.lock`, PyPI and OSV: no
known vulnerabilities. The 6 skips are WordPress staging tests.

Nothing was published and no interpreter was promoted.
