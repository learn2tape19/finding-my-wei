# Merge record: PR #21 and PR #22

Approved by independent architectural review; merged 2026-12-10, merge commits.

| PR | Subject | Head | Merge SHA |
|---|---|---|---|
| #21 | Truthful `User-Agent` for `wordpress_v1` | `ff8131e` | `7def102e65bfbf71c03585559085878a6f6231cb` |
| #22 | python.org 3.14.11 side-by-side evaluation | `a34e0f7` | `41d08a048fcc077097cdb1b5c710cbcecb989670` |

## Verification of `main` at `41d08a0`

147 passed, 6 skipped (WordPress staging) on 3.14.3, 3.14.10, 3.14.11 with OpenSSL 4.1.1, and the
extracted python.org 3.14.11. Four script runners exit 0. `pip-audit` 2.10.1 (PyPI, OSV): no known
vulnerabilities.

## Runtime selection

The verified python.org 3.14.11 distribution is the **preferred side-by-side runtime**. It is not
yet installed. #13 stays open until the installed copy passes: environment, certificate trust,
locked dependencies, regression suite and rollback.

PR #20 was not approved and was not merged. Nothing was published.
