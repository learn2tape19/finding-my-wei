# Merge record: PR #20

Architecturally accepted for controlled local engineering; merged 2026-12-10 with a merge commit.

| Item | Value |
|---|---|
| Head | `1c8ebae` |
| Merge SHA | `9f08965619c7713d41df8f633d806490faecd6fe` |

## Verification

Before merging, on the branch combined with `main` and the PR #23 record: 260 passed, 6 skipped on
3.14.11 and 3.14.3; four script runners exit 0; `pip-audit` (PyPI, OSV) found nothing; generated
records validate against the schemas.

After merging, on `main`: 260 passed, 6 skipped on 3.14.11 and 3.14.3; four script runners exit 0.

Recorded with this merge: receipt contract 1.1 and `DEPLOYMENT_OPERATING_RESTRICTIONS.md` (single
machine, reconciliation authority, certification requirements).

**Not authorized:** production publishing or credential expansion. Nothing was published.
