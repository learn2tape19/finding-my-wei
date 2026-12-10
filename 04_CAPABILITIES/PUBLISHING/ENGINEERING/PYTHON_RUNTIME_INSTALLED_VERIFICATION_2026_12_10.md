# Installed python.org 3.14.11: verification (closes #13)

**Run:** 2026-12-10, macOS 15.8.3 x86_64. Installed by the Founder at 16:46.

## Result: passes

| Check | Result |
|---|---|
| Installed files | all 3,473 non-cache files of the framework package match the verified installer; extras are pip and documentation |
| Code signature | Team `BMM5U3QVKW`; no file modified or missing (it reports added files) |
| Interpreter and TLS | 3.14.11, OpenSSL 3.5.10 |
| Certificate trust | **fails by default**; passes with `SSL_CERT_FILE=/etc/ssl/cert.pem` (anonymous `GET`, 200) |
| Publishing environment | `~/.venvs/pcp-publishing-3.14.11`, lock installed with `--require-hashes` |
| `main` (`bbcb88f`) | 147 passed, 6 skipped; four script runners exit 0 |
| PR #20 (`8bb9e8d`) | 258 passed, 6 skipped |
| CPython tests, 11 files | 1,340 run, 51 skipped, pass |

**Publishing must run from that environment with `SSL_CERT_FILE=/etc/ssl/cert.pem`.** No scheduled
publishing runner exists yet (#14), so none was repointed.

## Rollback: rehearsed

A new environment from the untouched Homebrew keg
(`/usr/local/Cellar/python@3.14/3.14.3_1`, OpenSSL 3.6.1) installed the lock, passed 147 tests
(6 skipped) and completed the live read. Rolling back publishing means using that environment.
Do not run `brew cleanup` on that keg while it is the rollback.

## Side effect: the machine's default `python3` changed

The installer's two optional boxes stayed selected:

- 12 links in `/usr/local/bin` (`python3`, `pip3` and others) now point to 3.14.11;
- `~/.zprofile` prepends the framework's `bin` to `PATH`.

Terminal commands that run `python3` no longer see packages installed for Homebrew's Python,
including `pandas`, `openpyxl`, `reportlab`, `python-docx` and `python-dotenv`. Homebrew's own tools
(for example `whisper`) call their interpreter directly and are unaffected.

To restore the previous default and keep 3.14.11 side by side (not done, not rehearsed):
`brew link --overwrite python@3.14`, then delete the three "Setting PATH for Python 3.14" lines from
`~/.zprofile`. The publishing environment is unaffected by this.
