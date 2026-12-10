# Installed python.org 3.14.11: post-install verification (#13)

**Run:** 2026-12-10, macOS 15.8.3 x86_64. Installed by the Founder at 16:46.
**Status: one acceptance criterion fails. #13 stays open.**

## Acceptance criteria

| Criterion | Result |
|---|---|
| Interpreter and OpenSSL versions | **pass**: 3.14.11, OpenSSL 3.5.10 |
| Existing installation and shell paths unchanged | **FAIL**: see below. The Homebrew 3.14.3 installation itself is intact |
| Dedicated publishing environment | **pass**: `~/.venvs/pcp-publishing-3.14.11` |
| Certificate trust with TLS verification on | **pass** |
| Locked dependencies | **pass**: `requirements.lock`, `--require-hashes` |
| Regression suite and security audit | **pass** |
| HTTPS connectivity | **pass** |
| Rollback rehearsed | **pass** |

## Failed criterion: the default `python3` changed

The installer's "UNIX command-line tools" and "Shell profile updater" options stayed selected.

- 12 links in `/usr/local/bin` (`python3`, `pip3` and others) point to 3.14.11.
- `~/.zprofile` prepends the framework `bin` to `PATH`.
- Terminal `python3` no longer sees packages installed for Homebrew's Python (`pandas`, `openpyxl`,
  `reportlab`, `python-docx`, `python-dotenv` and others). Tools that call their interpreter
  directly, such as `whisper`, are unaffected.

**Restore (needs Founder approval; not done, not rehearsed):** `brew link --overwrite python@3.14`,
then delete the three "Setting PATH for Python 3.14" lines from `~/.zprofile`. The publishing
environment does not depend on either.

## Verified runtime configuration

| Item | Value |
|---|---|
| Interpreter | `/Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14` |
| Environment | `~/.venvs/pcp-publishing-3.14.11` (call its `bin/python` directly) |
| Trust | `sitecustomize.py` in the environment sets `SSL_CERT_FILE=/etc/ssl/cert.pem` unless already set |
| Packages | iniconfig 2.3.1, packaging 26.4, pluggy 1.7.0, Pygments 2.21.0, pytest 9.0.3, PyYAML 6.0.4, pip 26.3 |

`sitecustomize.py` is local configuration, not in the repository. Recreate it with the environment:

```python
import os

os.environ.setdefault("SSL_CERT_FILE", "/etc/ssl/cert.pem")
```

## Evidence

- Installed files: all 3,473 non-cache framework files match the verified installer; extras are pip
  and documentation. Signed by team `BMM5U3QVKW`; no file modified or missing.
- Trust, with no variable set by the caller: `CERT_REQUIRED`, hostname checking on, 123 CA
  certificates. Production API anonymous `GET` 200. Self-signed, wrong-host and expired test
  certificates (badssl.com) all refused.
- `main` (`bbcb88f`): 147 passed, 6 skipped (WordPress staging); four script runners exit 0.
- PR #20 head: 260 passed, 6 skipped on this runtime and on 3.14.3.
- CPython tests, 11 files: 1,340 run, 51 skipped, pass.
- `pip-audit` 2.10.1: lock (PyPI, OSV) and the installed environment: no known vulnerabilities.
  It does not audit the interpreter or OpenSSL.
- Rollback: a 3.14.3 environment from the Homebrew keg (OpenSSL 3.6.1) passed 147 tests and the live
  read; returning to 3.14.11 passed again. Keep that keg: do not `brew cleanup` it.

No scheduled publishing runner exists (#14), so none was repointed.
