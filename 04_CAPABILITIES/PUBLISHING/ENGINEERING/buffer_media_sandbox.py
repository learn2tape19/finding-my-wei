#!/usr/bin/env python3
"""
Asset-only sandbox for Buffer's native media upload (https://uploads.buffer.com).

Creates NO posts, drafts or ideas, and calls no GraphQL mutation. It uploads small
synthetic images to the organization, reads them back, and snapshots the scheduled
queue before and after to prove nothing changed. A finished upload cannot be
deleted; an asset attached to nothing is removed by Buffer after seven days.

Needs a key with assets:write, assets:read and post read access, taken from
BUFFER_API_KEY or ~/.config/buffer/config.json. The key is never printed or
written to the receipt. Standard library only.

    python3 buffer_media_sandbox.py --organization <id> --receipt out.json
"""

import argparse
import base64
import hashlib
import http.client
import json
import os
import re
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path

API = "https://api.buffer.com/graphql"
UPLOADS = "https://uploads.buffer.com"


MEDIA_HOSTS = {"buffer-media-uploads.s3.amazonaws.com"}  # per Buffer's upload guide
HEX_ID = re.compile(r"[0-9a-f]{24}")


class SandboxError(Exception):
    """Messages are written to logs and receipts: never include response bodies, URLs or keys."""


def safe_id(value):
    if not isinstance(value, str) or not HEX_ID.fullmatch(value):
        raise SandboxError("Service returned a malformed ID")
    return value


def safe_word(value):
    """Keep short enum-like service values; drop anything else."""
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_./+-]{1,40}", value):
        return value
    return "unrecognized"


def parse_json(body, what):
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        raise SandboxError(f"{what}: response was not JSON") from None
    if not isinstance(payload, dict):
        raise SandboxError(f"{what}: unexpected response shape")
    return payload


def synthetic_png(nonce: str, size: int = 64) -> bytes:
    """A unique, non-editorial PNG carrying a text chunk (to detect metadata stripping)."""
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    colour = hashlib.sha256(nonce.encode()).digest()[:3]
    rows = (b"\x00" + colour * size) * size
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
        + chunk(b"tEXt", b"Comment\x00pcp-sandbox " + nonce.encode())
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # never forward the key elsewhere
        return None


def http_request(method, url, key=None, headers=None, body=None):
    headers = dict(headers or {}, **{"User-Agent": "pcp-sandbox"})
    if key:
        headers["Authorization"] = "Bearer " + key
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=60) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as error:
            return error.code, dict(error.headers), error.read()
    except (OSError, http.client.HTTPException, ValueError) as error:
        # The exception text can contain URLs or header values; report only its type.
        raise SandboxError(f"{method} request failed: {type(error).__name__}") from None


def is_loopback(url):
    parts = urllib.parse.urlparse(url)
    return parts.scheme == "http" and parts.hostname == "127.0.0.1" and parts.username is None


class Buffer:
    def __init__(self, key, organization, api=API, uploads=UPLOADS):
        for url, default in ((api, API), (uploads, UPLOADS)):
            if url != default and not is_loopback(url):
                raise SandboxError("Endpoint overrides are allowed for http://127.0.0.1 only")
        if not HEX_ID.fullmatch(organization):
            raise SandboxError("Organization ID must be 24 hex characters")
        if not key or any(c.isspace() for c in key):
            raise SandboxError("API key is empty or malformed")
        self.testing = uploads != UPLOADS
        self.key, self.organization, self.api, self.uploads = key, organization, api, uploads

    def query(self, query, variables=None):
        if query.lstrip().startswith("mutation"):
            raise SandboxError("Mutations are not permitted in this sandbox")
        status, _, body = http_request(
            "POST", self.api, self.key, {"Content-Type": "application/json"},
            json.dumps({"query": query, "variables": variables or {}}).encode(),
        )
        if status != 200:
            raise SandboxError(f"GraphQL query failed: HTTP {status}")
        payload = parse_json(body, "GraphQL")
        if payload.get("errors") or not isinstance(payload.get("data"), dict):
            try:
                code = safe_word(payload["errors"][0]["extensions"]["code"])
            except (KeyError, IndexError, TypeError):
                code = "unrecognized"
            raise SandboxError(f"GraphQL query failed: {code}")
        return payload["data"]

    def media_url(self, url):
        """Only fetch media from the documented storage host, over HTTPS."""
        parts = urllib.parse.urlparse(url if isinstance(url, str) else "")
        if self.testing and is_loopback(url):
            return url
        if parts.scheme != "https" or parts.netloc not in MEDIA_HOSTS:
            raise SandboxError("Asset source is not on the expected media host")
        return url

    def queue_snapshot(self):
        """Digest of every scheduled, draft and pending-approval post, all pages."""
        try:
            return self._snapshot()
        except (KeyError, TypeError, IndexError):
            raise SandboxError("Queue response had an unexpected shape") from None

    def _snapshot(self):
        posts, after = [], None
        for _ in range(100):
            page = self.query(
                "query($org: OrganizationId!, $after: String) { posts(first: 100, after: $after,"
                " input: {organizationId: $org, filter: {status: [scheduled, draft, needs_approval]}})"
                " { pageInfo { hasNextPage endCursor } edges { node { id status dueAt channelId text"
                " assets { id source } } } } }",
                {"org": self.organization, "after": after},
            )["posts"]
            posts += [edge["node"] for edge in page["edges"]]
            if not page["pageInfo"]["hasNextPage"]:
                break
            after = page["pageInfo"]["endCursor"]
        else:
            raise SandboxError("Queue pagination did not terminate")
        canonical = json.dumps(sorted(posts, key=lambda p: p["id"]), sort_keys=True)
        return {"count": len(posts), "sha256": hashlib.sha256(canonical.encode()).hexdigest()}

    def asset(self, asset_id):
        data = self.query(
            "query($input: AssetsInput!) { assets(input: $input) { edges { node"
            " { id status type mimeType source } } } }",
            {"input": {"organizationId": self.organization, "ids": [asset_id]}},
        )
        try:
            edges = data["assets"]["edges"]
            return edges[0]["node"] if edges else None
        except (KeyError, TypeError, IndexError):
            raise SandboxError("Asset response had an unexpected shape") from None

    def upload(self, filename, data, declared_length=None, organization=None, key=None):
        meta = ",".join(
            f"{name} {base64.b64encode(value.encode()).decode()}"
            for name, value in (("filename", filename),
                                ("organizationId", organization or self.organization))
        )
        headers = {
            "Tus-Resumable": "1.0.0",
            "Upload-Length": str(len(data) if declared_length is None else declared_length),
            "Upload-Metadata": meta,
            "Content-Type": "application/offset+octet-stream",
        }
        return http_request("POST", self.uploads + "/uploads", key or self.key, headers, data)

    def terminate(self, location):
        url = urllib.parse.urljoin(self.uploads + "/", location)
        got, expected = urllib.parse.urlparse(url), urllib.parse.urlparse(self.uploads)
        if (got.scheme, got.netloc) != (expected.scheme, expected.netloc):
            raise SandboxError("Upload location is on an unexpected host")
        return http_request("DELETE", url, self.key, {"Tus-Resumable": "1.0.0"})[0]


def public_record(node, asset_id):
    """Allow-list: storage URLs and any other service fields stay out of the receipt."""
    if not node:
        return {"id": asset_id, "status": "not_found"}
    return {"id": asset_id, **{k: safe_word(node.get(k)) for k in ("status", "type", "mimeType")}}


def run(client, nonce=None, poll_seconds=5, download=lambda url: http_request("GET", url)):
    """
    Execute the checks. `download` fetches anonymously (no key).

    A rejected key or unreadable queue raises before anything is uploaded. Any later
    failure is recorded in the returned receipt, so created asset IDs are not lost.
    """
    nonce = nonce or uuid.uuid4().hex
    receipt = {"started_at": datetime.now(timezone.utc).isoformat(), "nonce": nonce,
               "checks": {}, "assets": [], "errors": []}
    receipt["queue_before"] = client.queue_snapshot()  # also proves the key works
    try:
        exercise(client, nonce, poll_seconds, download, receipt)
    except SandboxError as error:
        receipt["errors"].append(str(error))
    try:
        receipt["queue_after"] = client.queue_snapshot()
        receipt["checks"]["queue_unchanged"] = receipt["queue_before"] == receipt["queue_after"]
    except SandboxError as error:
        receipt["errors"].append(f"Final queue snapshot: {error}")
        receipt["checks"]["queue_unchanged"] = False
    return receipt


def exercise(client, nonce, poll_seconds, download, receipt):
    checks = receipt["checks"]
    data = synthetic_png(nonce)
    filename = f"pcp-sandbox-{nonce[:12]}.png"

    def upload_ready():
        status, _, body = client.upload(filename, data)
        if status not in (200, 201):
            raise SandboxError(f"Upload failed: HTTP {status}")
        asset_id = safe_id(parse_json(body, "Upload").get("id"))
        record = {"id": asset_id, "status": "unverified"}
        receipt["assets"].append(record)  # recorded before readback can fail
        for attempt in range(6):
            node = client.asset(asset_id)
            if node and node.get("status") != "processing":
                break
            time.sleep(poll_seconds * min(2 ** attempt, 12))
        record.update(public_record(node, asset_id))
        return asset_id, node

    first_id, node = upload_ready()
    checks["readback_ready"] = bool(node) and node.get("status") == "ready"
    checks["bytes_preserved"] = False
    if node:
        status, _, stored = download(client.media_url(node.get("source")))
        checks["anonymous_source_readable"] = status == 200
        local = hashlib.sha256(data).hexdigest()
        remote = hashlib.sha256(stored).hexdigest() if status == 200 else None
        checks["bytes_preserved"] = local == remote
        receipt["sha256"] = {"local": local, "stored": remote}
        # Informational: documentation promises no deduplication.
        receipt["identical_bytes_deduplicated"] = upload_ready()[0] == first_id

    # Rollback: an unfinished upload (no bytes sent) can be terminated.
    status, headers, _ = client.upload("pcp-sandbox-partial.png", b"", declared_length=len(data))
    location = {k.lower(): v for k, v in headers.items()}.get("location")
    receipt["unfinished_upload"] = {"create_status": status}
    checks["unfinished_upload_terminable"] = False
    if status == 201 and location:
        deleted = client.terminate(location)
        receipt["unfinished_upload"]["delete_status"] = deleted
        checks["unfinished_upload_terminable"] = deleted in (200, 204)

    # Permission and input boundaries: all of these must be refused.
    checks["bad_key_refused"] = client.upload(filename, data, key="invalid")[0] == 401
    checks["foreign_organization_refused"] = \
        client.upload(filename, data, organization="0" * 24)[0] in (400, 403, 404)
    checks["unsupported_format_refused"] = \
        client.upload("pcp-sandbox.txt", b"not media")[0] in (400, 415, 422)
    checks["unknown_asset_not_returned"] = client.asset("0" * 24) is None


def load_key():
    key = os.environ.get("BUFFER_API_KEY")
    if not key:
        path = Path.home() / ".config" / "buffer" / "config.json"
        try:
            key = json.loads(path.read_text())["apiKey"]
        except (OSError, ValueError, KeyError, TypeError):
            raise SandboxError("No usable API key in BUFFER_API_KEY or the Buffer config") from None
    return key


def write_receipt(path, receipt, key):
    text = json.dumps(receipt, indent=2) + "\n"
    if key in text:
        raise SandboxError("Receipt would contain the API key; not written")
    # Owner-only, and never overwrite earlier evidence.
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
        handle.write(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--organization", required=True)
    parser.add_argument("--receipt", required=True, help="new file; must not already exist")
    args = parser.parse_args(argv)
    try:
        if os.path.exists(args.receipt):
            raise SandboxError("Receipt file already exists")
        key = load_key()
        receipt = run(Buffer(key, args.organization))
        write_receipt(args.receipt, receipt, key)
    except SandboxError as error:
        print(f"BLOCKED: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"BLOCKED: cannot write receipt ({type(error).__name__})", file=sys.stderr)
        return 2
    print(json.dumps({"checks": receipt["checks"], "errors": receipt["errors"]}, indent=2))
    return 0 if all(receipt["checks"].values()) and not receipt["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
