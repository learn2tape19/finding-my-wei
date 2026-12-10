# December 2026 runner stewardship remediation

**Founder decision:** Recommendations approved, 2026-12-10.
**Authority:** Runner Stewardship Standard. Approval covers investigation, remediation, sandbox testing and verified infrastructure-only promotion; not public launch or permission expansion.
**Status:** Dependency remediation CLOSED, merged at `4f5cd8d` (PR #11). Open work: #9, #12, #13, #14. See [evidence](PCP_STEWARDSHIP_2026_12_10_EVIDENCE.md).

## Dependency security

- Existing control_plane/requirements.txt pins pytest 7.4.3 and PyYAML 6.0.1.
- Investigate CVE-2025-71176 using https://github.com/advisories and https://pypi.org/project/pytest/. Confirm affected/fixed versions and supported Python versions. Prefer minimum supported patched pytest version with verified compatibility; evaluate newer major releases separately.
- Evaluate current maintained PyYAML release and merge-key/recursion hardening using https://pypi.org/project/PyYAML/ and upstream release notes.
- Evaluate maintained Python security patch releases using https://www.python.org/downloads/; do not assume newest major/minor is necessary.
- On a dedicated branch or isolated environment, install verified pinned dependencies, capture Python version, resolved transitive dependencies and advisory audit, and run the entire test suite. Include hash, approval gate, malformed YAML, idempotency, receipt, WordPress mocks and error classification tests. Preserve baseline vs candidate results. No credentials or live destinations in tests.
- Do not promote untested changes to frozen core or change production runtime before acceptance. Record rollback commit and immutable dependency pins.

## Buffer migration evaluation

- September Buffer and Brevo operational doctrines establish live readback, not formal PCP certification. Registry now distinguishes them.
- Current Buffer connector exposes upload_asset and list_assets; official GraphQL capability must be verified separately against the institutional credential and organization. See https://developers.buffer.com/changelog.html and https://developers.buffer.com/guides/hosting-media.html.
- Audit all actual call sites for retired legacy link attachment fields, and validate supported GraphQL inputs and readback fields.
- Sandbox: checksum a synthetic non-editorial image locally; upload directly to Buffer in a designated test organization or authorized isolated asset-only context; confirm asset ID, processing status, file identity/metadata, and readback. Never schedule or publish a test object to a live channel. Use a draft only where isolated and explicitly safe. Check cleanup capabilities before uploading.
- Compare permissions (assets:write/read), account capability, hash preservation or documented transformations, retries, duplicate protection, processing timeout, errors, and receipts against WordPress-hosted media baseline. Do not broaden credentials or adopt the new path without verified parity.
- Preserve WordPress-hosted canonical article/email assets and existing queues. Evaluate Buffer parity before engineering separate direct Meta/LinkedIn publishing runners.

## GitHub Actions

- Phase 3 roadmap updated: immutable SHA pins, supported workflow lockfiles with enforcement, Node 24 compatible Actions, maintained runner, durable receipts, untrusted PR isolation. Validate actual feature availability against official GitHub docs during implementation. No live workflow is authorized by this document.

## API watch and WordPress

- December review reported Meta v21.0 retirement January 21, 2027 and LinkedIn 202601 retirement January 15, 2027. These are upstream watch dates, not active pinned-version deadlines. Verify official dates and select supported pins when engineering.
- December review reported Tao WordPress 7.2/PHP 8.2.36; retain previous authenticated evidence separately and obtain fresh readback for the registry. SiteGround issue #9 remains blocked until isolated staging exists and passes certification.
- Brevo M2M design remains a candidate; no credential migration or audience change.

## Closure evidence

Per workstream: exact commit, official sources, baseline and candidate test results, scope comparison, receipt/readback, rollback, outstanding blockers. No claim of completed implementation until evidence exists.
