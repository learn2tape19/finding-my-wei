# Python runtime patch evaluation: 3.14.11

**Issue:** #13 · **Run:** 2026-12-10, macOS 15.8.3 x86_64 · **Code:** `main` at `cb79679`
**Status:** evaluated in isolation, awaiting independent architectural review. **Nothing promoted.**
The system interpreter (3.14.3, OpenSSL 3.6.1) was not changed.

## Result

**3.14.11 is compatible** with the publishing control plane. The risk is in *how* it is installed:
Homebrew's build also moves the TLS library to a new major version.

| Candidate | CPython source | TLS | Tested here |
|---|---|---|---|
| A. Source build | unmodified | OpenSSL 3.6.1 (Homebrew keg) | Yes |
| B. Homebrew-equivalent | 5 upstream backports | OpenSSL 4.1.1 | Yes (own build, not Homebrew's binary) |
| C. python.org macOS installer | unmodified | OpenSSL 3.5.10 | **No** |

3.15.x is a new feature series, not a patch, and was not evaluated.

## Verification

Source `Python-3.14.11.tar.xz`, SHA-256 `700b6544…e6335`, Sigstore-verified against release manager
`hugo@python.org` (issuer `https://github.com/login/oauth`). Dependencies from
`control_plane/requirements.lock` with `--require-hashes`.

| Check | A: OpenSSL 3.6.1 | B: OpenSSL 4.1.1 |
|---|---|---|
| Regression suite | 92 passed, 6 skipped | 92 passed, 6 skipped |
| Four script runners | exit 0 | exit 0 |
| CPython's own tests | 8 files, 1,102 tests: pass | 11 files, 1,341 tests: pass |
| YAML parse and package hashes | identical to 3.14.3 | identical to 3.14.3 |

The 6 skips are WordPress staging tests; no staging exists. `pip-audit` (PyPI and OSV): no known
vulnerabilities in the lock. It does not cover the interpreter or OpenSSL.

## OpenSSL 4 compatibility

- **Unmodified CPython 3.14.11 does not provide `ssl` with OpenSSL 4.1.1 here.** It compiles, then
  fails to load: `symbol not found: _SSLv3_method`. An interpreter without `ssl` cannot publish.
- Homebrew backports five CPython commits (`3364e7e6`, `c5e4ae03`, `3c2a3014`, `1e21cf6f`,
  `4974d8e8`; see cpython issue 148600). With them, checksum-verified against Homebrew's formula,
  everything in column B passed.
- Certificate trust depends on the CA bundle the build points at. The isolated build had none and
  rejected the live site; with `/etc/ssl/cert.pem` the handshake succeeded. **Re-check one live HTTPS
  request after any install.**

## Security findings

**Interpreter.** The 3.14.4 to 3.14.11 changelogs list 65 security entries (15 in 3.14.11), some of
them platform-specific. Relevant areas: `http.client` limits, `ssl` argument validation, proxy
credential handling, `tempfile` cleanup, bundled expat. Source:
https://docs.python.org/release/3.14.11/whatsnew/changelog.html

**TLS library.** The installed OpenSSL 3.6.1 has 49 later-fixed CVEs listed (2 High, 9 Moderate,
38 Low): https://openssl-library.org/news/vulnerabilities-3.6/. The two High ones (DTLS retransmit,
`PKCS7_verify`) are in features this code does not use. Candidate A keeps 3.6.1.

**Not fixed by any Python patch.** `urllib` forwards `Authorization` across redirects on 3.14.3 and
3.14.11 alike: issue #15, handled on its own branch.

## Recommendation

1. **Upgrade.** 3.14.3 is eight patch releases behind.
2. **Prefer a side-by-side runtime for publishing (candidate C)** over upgrading the machine's
   Python: unmodified source, current 3.5 LTS OpenSSL, and rollback is switching interpreters. It
   must pass this evaluation first.
3. If Homebrew is chosen instead, treat it as an OpenSSL 3 to 4 migration. `openai-whisper` on this
   machine also depends on `python@3.14`.

## Promotion procedure (not performed)

1. Record the current state: `python3 -VV`, `python3 -c 'import ssl;print(ssl.OPENSSL_VERSION)'`,
   `brew list --versions python@3.14 openssl@3`.
2. Install the chosen build. For C, deselect "UNIX command-line tools" in the installer's Customize
   step so `/usr/local/bin/python3` is not replaced.
3. Create a new virtual environment from it and install with
   `uv pip sync --require-hashes control_plane/requirements.lock`.
4. Run the full suite, the four script runners, and one anonymous HTTPS `GET` of the WordPress API.
5. Point publishing at the new environment only after all pass. Keep the old environment.

## Rollback

- **Side-by-side (C):** point publishing back at the previous environment. Remove the new framework
  folder later if unwanted.
- **Homebrew:** weaker. Before upgrading set `HOMEBREW_NO_INSTALL_CLEANUP=1` so the `3.14.3_1` keg
  survives, and rebuild the publishing environment from that keg's interpreter if needed. This
  rollback has **not been rehearsed**.
- Repository content is unaffected either way; no code or lock-file change is required.
