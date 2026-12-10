"""
Offline tests for the Buffer asset sandbox, against a local fake that follows
Buffer's published upload guide. These verify the harness, NOT Buffer's behaviour.
"""

import base64
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "ENGINEERING"))

import buffer_media_sandbox as sandbox

ORG = "a" * 24


class Fake(BaseHTTPRequestHandler):
    assets = {}
    mutate_queue = False
    snapshots = 0

    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", headers=()):
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def do_GET(self):
        self.reply(200, self.assets[self.path.rsplit("/", 1)[1]])

    def do_DELETE(self):
        self.reply(204)

    def do_POST(self):
        data = self.body()
        if self.headers.get("Authorization") != "Bearer good":
            return self.reply(401)
        if self.path == "/graphql":
            return self.graphql(json.loads(data))
        meta = {k: base64.b64decode(v).decode() for k, v in
                (pair.split(" ") for pair in self.headers["Upload-Metadata"].split(","))}
        if meta["organizationId"] != ORG:
            return self.reply(403)
        if not meta["filename"].endswith(".png"):
            return self.reply(415)
        if not data:
            return self.reply(201, headers=[("Location", "/uploads/partial")])
        asset_id = f"{len(self.assets) + 1:024d}"
        self.assets[asset_id] = data
        self.reply(201, json.dumps({"id": asset_id}).encode())

    def graphql(self, request):
        if "posts(" in request["query"]:
            type(self).snapshots += 1
            text = "changed" if self.mutate_queue and self.snapshots > 1 else "same"
            data = {"posts": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                              "edges": [{"node": {"id": "p1", "text": text}}]}}
        else:
            asset_id = request["variables"]["input"]["ids"][0]
            source = f"http://127.0.0.1:{self.server.server_port}/files/{asset_id}"
            edges = [{"node": {"id": asset_id, "status": "ready", "type": "image",
                               "mimeType": "image/png", "source": source}}]
            data = {"assets": {"edges": edges if asset_id in self.assets else []}}
        self.reply(200, json.dumps({"data": data}).encode())


@pytest.fixture
def base():
    Fake.assets, Fake.mutate_queue, Fake.snapshots = {}, False, 0
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def client(base, key="good"):
    return sandbox.Buffer(key, ORG, api=base + "/graphql", uploads=base)


def test_harness_records_all_checks(base):
    checks = sandbox.run(client(base), poll_seconds=0)["checks"]
    # The fake issues a new ID per upload, as a non-deduplicating service would.
    assert checks.pop("identical_bytes_deduplicated") is False
    assert all(checks.values()), checks


def test_harness_detects_queue_change(base):
    Fake.mutate_queue = True
    assert sandbox.run(client(base), poll_seconds=0)["checks"]["queue_unchanged"] is False


def test_rejected_key_stops_before_any_upload(base):
    with pytest.raises(sandbox.SandboxError):
        sandbox.run(client(base, key="revoked"), poll_seconds=0)
    assert Fake.assets == {}


def test_mutations_and_foreign_endpoints_are_refused(base):
    with pytest.raises(sandbox.SandboxError):
        client(base).query("mutation { createPost }")
    with pytest.raises(sandbox.SandboxError):
        sandbox.Buffer("good", ORG, uploads="https://example.com")
