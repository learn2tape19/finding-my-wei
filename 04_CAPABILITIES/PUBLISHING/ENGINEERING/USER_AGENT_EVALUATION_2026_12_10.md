# wordpress_v1 client identification

**Run:** 2026-12-10 · **Status:** awaiting independent architectural review

## Finding

`taoclinicaltouch.com` answers Python's default `User-Agent` with **403, `error code: 1010`**,
`server: cloudflare`. The block is Cloudflare's browser-signature check, in front of the site. It is
not a SiteGround or WordPress rule (corrects the earlier note, which did not identify the source).

Cloudflare's documented client-side remedy is a descriptive `User-Agent` naming the application; a
browser string is not required:
https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-1xxx-errors/error-1010/

## Change

Every `wordpress_v1` request sends `FindingMyWei-PublishingControlPlane/1.0`. No personal data, no
browser imitation. No Cloudflare, SiteGround or WordPress setting was changed.

## Anonymous, read-only checks against production

| Request | Default agent | Institutional agent |
|---|---|---|
| `GET /wp-json/` | 403 | 200 |
| `GET /wp-json/wp/v2/posts` | 403 | 200 |
| `GET /wp-json/wp/v2/users/me` | 403 | 401 (reaches WordPress, no credential sent) |
| `OPTIONS /wp-json/wp/v2/media` | not run | 200 |

## Not verified

Authenticated requests and any write. Compatibility is shown for anonymous reads only; PCP-CERT-001
must confirm the rest. If a later rule blocks a write, ask the site owner for a specific allow rule.
Do not change the client name to get past it.

`robots.txt` disallows named AI and training crawlers and does not name this client.
