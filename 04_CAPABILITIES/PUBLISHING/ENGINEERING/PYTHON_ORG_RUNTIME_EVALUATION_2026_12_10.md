# python.org 3.14.11 runtime, side by side

**Issue:** #13 (stays open) · **Run:** 2026-12-10, macOS 15.8.3 x86_64 · **Status:** awaiting
independent architectural review. **Not installed and not promoted.** Follows
`PYTHON_RUNTIME_EVALUATION_2026_12_10.md`, candidate C.

## Method and its limit

The official installer was **extracted, not installed** (`pkgutil --expand-full`; installing needs
an administrator password). The signed binaries ran from a scratch folder, redirected with
`DYLD_FRAMEWORK_PATH`, `DYLD_LIBRARY_PATH` and `PYTHONHOME`. This tests the shipped code, not the
installed layout, install scripts or a virtual environment built on it. Repeat the checks after
installing.

## Installer authenticity

`python-3.14.11-macos11.pkg`, SHA-256
`ce89b7aaf6567e80fb08ff2e99626c5779ebf40cba81bcae477060a4b7eefbf9`

| Check | Result |
|---|---|
| Apple signature | Developer ID Installer: Python Software Foundation (BMM5U3QVKW), notarized |
| Gatekeeper (`spctl -a -t install`) | accepted |
| Sigstore (`sigstore` 4.0.0) | OK, `hugo@python.org`, issuer `https://github.com/login/oauth` |

## TLS and bundled libraries

Own `libssl` and `libcrypto`, **OpenSSL 3.5.10** (confirmed by loader trace), SQLite 3.50.4,
Expat 2.11.0. zlib 1.2.12 is the system's.

## Certificate trust

**Out of the box, HTTPS fails** (`CERTIFICATE_VERIFY_FAILED`): no CA bundle is present. With
`SSL_CERT_FILE=/etc/ssl/cert.pem` (the macOS bundle) an anonymous `GET` of the production API
returned 200. Prefer that over `Install Certificates.command`, which downloads an unpinned package.

## Security advisories (checked 2026-12-10)

- **OpenSSL:** 3.5.10 is the newest 3.5 release; the project's 3.5 list shows nothing fixed later.
  https://openssl-library.org/news/vulnerabilities-3.5/
- **CPython:** 3.14.11 is the current 3.14 patch. A web search found no advisory published against
  it. That is not proof of none.
- `pip-audit` on the lock (PyPI, OSV): no known vulnerabilities. It does not cover the interpreter.

## Tests

Locked dependencies installed with the runtime's bundled pip 26.3, `--require-hashes`
(PyYAML 6.0.4 with libyaml, pytest 9.0.3).

| Check | Result |
|---|---|
| `main` (`b4244b8`) | 144 passed, 6 skipped |
| Branch for #18 | 181 passed, 6 skipped |
| User-Agent branch | 147 passed, 6 skipped |
| Four script runners (`main`) | exit 0 |
| CPython's own tests, 11 files | 1,340 run, 51 skipped, pass |
| YAML parse and package hashes | identical to 3.14.3 |

The first project run had 21 errors from the test method: the redirect variables leaked into the
`openssl` command used to make a test certificate. A wrapper that clears them fixed it. No code
changed.

## Rollback

Verified here: the installed 3.14.3 and its OpenSSL 3.6.1 are unchanged, and `main` still passes on
a 3.14.3 environment. After a real install, rollback is pointing publishing back at the old
environment; this has not been rehearsed against an installed copy.

## Promotion (needs a person at the machine)

1. Run the verified installer. Click **Customize** and **untick "UNIX command-line tools" and
   "Shell profile updater"**. Both are selected by default and would change what `python3` means.
2. Create the publishing environment:
   `/Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14 -m venv <path>`
3. Set `SSL_CERT_FILE=/etc/ssl/cert.pem` for publishing and install the lock with
   `--require-hashes`.
4. Repeat the tests above and one anonymous HTTPS read. Then close #13.

**Recommendation:** select this runtime. It carries the current 3.5 LTS OpenSSL, needs no source
patches and leaves the existing installation alone.
