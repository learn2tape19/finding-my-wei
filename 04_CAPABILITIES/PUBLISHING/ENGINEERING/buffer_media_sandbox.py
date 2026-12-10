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
import json
import os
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


class SandboxError(Exception):
    pass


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


def http(method, url, key=None, headers=None, body=None):
    headers = dict(headers or {}, **{"User-Agent": "pcp-sandbox"})
    if key:
        headers["Authorization"] = "Bearer " + key
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=60) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


class Buffer:
    def __init__(self, key, organization, api=API, uploads=UPLOADS):
        for url, default in ((api, API), (uploads, UPLOADS)):
            if url != default and urllib.parse.urlparse(url).hostname != "127.0.0.1":
                raise SandboxError("Endpoint overrides are allowed for 127.0.0.1 only")
        self.key, self.organization, self.api, self.uploads = key, organization, api, uploads

    def query(self, query, variables=None):
        if query.lstrip().startswith("mutation"):
            raise SandboxError("Mutations are not permitted in this sandbox")
        status, _, body = http(
            "POST", self.api, self.key, {"Content-Type": "application/json"},
            json.dumps({"query": query, "variables": variables or {}}).encode(),
        )
        payload = json.loads(body or b"{}")
        if status != 200 or payload.get("errors"):
            message = (payload.get("errors") or [{}])[0].get("message", "")
            raise SandboxError(f"GraphQL query failed: HTTP {status} {message}")
        return payload["data"]

    def queue_snapshot(self):
        """Digest of every scheduled, draft and pending-approval post, all pages."""
        posts, after = [], None
        while True:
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
        canonical = json.dumps(sorted(posts, key=lambda p: p["id"]), sort_keys=True)
        return {"count": len(posts), "sha256": hashlib.sha256(canonical.encode()).hexdigest()}

    def asset(self, asset_id):
        edges = self.query(
            "query($input: AssetsInput!) { assets(input: $input) { edges { node"
            " { id status type mimeType source } } } }",
            {"input": {"organizationId": self.organization, "ids": [asset_id]}},
        )["assets"]["edges"]
        return edges[0]["node"] if edges else None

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
        return http("POST", self.uploads + "/uploads", key or self.key, headers, data)

    def terminate(self, location):
        url = urllib.parse.urljoin(self.uploads + "/", location)
        if urllib.parse.urlparse(url).netloc != urllib.parse.urlparse(self.uploads).netloc:
            raise SandboxError("Upload location is on an unexpected host")
        return http("DELETE", url, self.key, {"Tus-Resumable": "1.0.0"})[0]


def run(client, nonce=None, poll_seconds=5, download=lambda url: http("GET", url)):
    """Execute the checks. `download` fetches anonymously (no key)."""
    nonce = nonce or uuid.uuid4().hex
    receipt = {"started_at": datetime.now(timezone.utc).isoformat(), "nonce": nonce,
               "checks": {}, "assets": []}
    checks = receipt["checks"]
    receipt["queue_before"] = client.queue_snapshot()  # also proves the key works

    data = synthetic_png(nonce)
    filename = f"pcp-sandbox-{nonce[:12]}.png"

    def upload_ready():
        status, _, body = client.upload(filename, data)
        if status not in (200, 201):
            raise SandboxError(f"Upload failed: HTTP {status} {body[:200]!r}")
        asset_id = json.loads(body)["id"]
        for attempt in range(6):
            node = client.asset(asset_id)
            if node and node["status"] != "processing":
                break
            time.sleep(poll_seconds * min(2 ** attempt, 12))
        receipt["assets"].append(node or {"id": asset_id, "status": "not_found"})
        return node

    first = upload_ready()
    checks["readback_ready"] = bool(first) and first["status"] == "ready"
    if first:
        status, _, stored = download(first["source"])
        checks["anonymous_source_readable"] = status == 200
        checks["bytes_preserved"] = status == 200 and \
            hashlib.sha256(stored).hexdigest() == hashlib.sha256(data).hexdigest()
        receipt["sha256"] = {"local": hashlib.sha256(data).hexdigest(),
                             "stored": hashlib.sha256(stored).hexdigest() if status == 200 else None}
        second = upload_ready()
        checks["identical_bytes_deduplicated"] = bool(second) and second["id"] == first["id"]
    else:
        checks["bytes_preserved"] = False

    # Rollback: an unfinished upload (no bytes sent) can be terminated.
    status, headers, _ = client.upload("pcp-sandbox-partial.png", b"", declared_length=len(data))
    location = headers.get("Location") or headers.get("location")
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

    receipt["queue_after"] = client.queue_snapshot()
    checks["queue_unchanged"] = receipt["queue_before"] == receipt["queue_after"]
    return receipt


def load_key():
    key = os.environ.get("BUFFER_API_KEY")
    if not key:
        path = Path.home() / ".config" / "buffer" / "config.json"
        key = json.loads(path.read_text())["apiKey"]
    return key


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--organization", required=True)
    parser.add_argument("--receipt", required=True)
    args = parser.parse_args()
    try:
        receipt = run(Buffer(load_key(), args.organization))
    except SandboxError as error:
        print(f"BLOCKED: {error}", file=sys.stderr)
        return 2
    Path(args.receipt).write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt["checks"], indent=2))
    return 0 if receipt["checks"]["queue_unchanged"] else 1


if __name__ == "__main__":
    sys.exit(main())
