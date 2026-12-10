# Installed python.org 3.14.11: post-install verification (#13)

**Run:** 2026-12-10, macOS 15.8.3 x86_64. Installed by the Founder at 16:46.
**Status: every acceptance criterion passes**, after the default environment was restored with Founder
approval.

## Acceptance criteria

| Criterion | Result |
|---|---|
| Interpreter and OpenSSL versions | **pass**: 3.14.11, OpenSSL 3.5.10 |
| Existing installation and shell paths unchanged | **pass after restoration** (failed as installed): see below |
| Dedicated publishing environment | **pass**: `~/.venvs/pcp-publishing-3.14.11` |
| Certificate trust with TLS verification on | **pass** |
| Locked dependencies | **pass**: `requirements.lock`, `--require-hashes` |
| Regression suite and security audit | **pass** |
| HTTPS connectivity | **pass** |
| Rollback rehearsed | **pass** |

## Default environment: changed by the installer, then restored

As installed, the two optional boxes stayed selected: `python3`, `pip3` and other links pointed to
3.14.11 and `~/.zprofile` prepended the framework to `PATH`.

**Restoration**

- Backup first: `~/python-default-restore-backup-2026-12-10/` (shell files and 18 links with targets).
- 10 links relinked to the Homebrew 3.14.3 keg. 8 installer-only links removed (two `intel64`, six
  free-threaded ones that pointed to a framework that is not installed).
- Only the installer's block was removed from `~/.zprofile`; the file is byte-identical to the
  copy the installer saved before editing. No other shell file was changed.

**Verified in a clean login shell**

- `python3`, `pip3`, `python3.14`, `pip3.14`, `wheel3` resolve to Homebrew; `python3 -V` is 3.14.3.
- `PATH` has no framework entry; no dangling Python links.
- All 28 packages previously installed for Homebrew's Python import. `whisper` runs.
- The publishing environment still uses 3.14.11.

The framework stays installed side by side. The regression, audit, TLS and rollback checks below were
rerun after restoration with the same results.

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
