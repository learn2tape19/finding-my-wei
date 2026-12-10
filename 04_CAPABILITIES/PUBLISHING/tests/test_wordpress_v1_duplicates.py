"""
Duplicate detection fails closed (issue #18).

A fake transport records every HTTP request, so "nothing was written" means no
request other than the lookup ever left the client. Synthetic credentials only.
"""

import io
import json
import socket
import sys
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from control_plane.adapters import wordpress_v1
from control_plane.adapters.wordpress_v1 import (
    DuplicateCheckError,
    WordPressAdapter,
    WordPressHTTPError,
    WordPressUncertainWriteError,
)
from control_plane.errors import UncertainWriteError
from control_plane.orchestrator import DeploymentOrchestrator
from tests.test_control_plane import _write_package

PAYLOAD = {
    "title": "T", "content": "C", "slug": "approved-slug", "status": "draft",
    "categories": ["News"], "tags": ["a"],
}
CREATED = {"id": 7, "slug": "approved-slug", "status": "draft", "link": "https://x.invalid/p"}
DESTINATION = {"destination_id": "tao.wordpress.production"}


def http_error(code):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b"{}"))


class Response:
    def __init__(self, status, body):
        self.status = status
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class Site:
    """Answers lookups with `lookup` and post writes with `write`."""

    def __init__(self, lookup=(200, []), write=(201, CREATED)):
        self.lookup, self.write, self.requests = lookup, write, []

    def open(self, req):
        path = req.full_url.split("/wp-json/wp/v2")[1]
        self.requests.append((req.get_method(), path))
        if path.startswith("/posts?"):
            answer = self.lookup
        elif path.startswith("/categories"):
            answer = (200, [{"id": 1, "name": "News", "slug": "news"}])
        elif path.startswith("/tags"):
            answer = (200, [{"id": 2, "name": "a", "slug": "a"}])
        else:
            answer = self.write
        if isinstance(answer, Exception):
            raise answer
        return Response(*answer)

    @property
    def writes(self):
        return [r for r in self.requests if r[0] != "GET"]


def adapter_for(monkeypatch, site):
    monkeypatch.setattr(wordpress_v1._OPENER, "open", site.open)
    adapter = WordPressAdapter()
    adapter.authenticate(
        {"base_url": "https://x.invalid", "username": "synthetic", "app_password": "synthetic"}
    )
    adapter.preflight_passed = True
    return adapter


BAD_LOOKUPS = {
    "connection": urllib.error.URLError("refused"),
    "timeout": socket.timeout("timed out"),
    "401": http_error(401),
    "429": http_error(429),
    "500": http_error(500),
    "redirect": http_error(302),
    "not_json": (200, b"<html>challenge</html>"),
    "not_a_list": (200, {"id": 1}),
    "wrong_status": (202, []),
    "two_matches": (200, [CREATED, {**CREATED, "id": 8}]),
    "other_slug": (200, [{**CREATED, "slug": "something-else"}]),
    "no_id": (200, [{"slug": "approved-slug"}]),
}


@pytest.mark.parametrize("lookup", BAD_LOOKUPS.values(), ids=BAD_LOOKUPS)
def test_failed_lookup_sends_nothing_else(monkeypatch, lookup):
    site = Site(lookup=lookup)

    with pytest.raises((WordPressHTTPError, DuplicateCheckError)):
        adapter_for(monkeypatch, site).publish(PAYLOAD, DESTINATION)

    # One lookup and nothing more: no post, no media upload, not even taxonomy.
    assert len(site.requests) == 1 and site.writes == []


def test_lookup_covers_unpublished_posts(monkeypatch):
    site = Site()
    adapter_for(monkeypatch, site).publish(PAYLOAD, DESTINATION)

    query = urllib.parse.parse_qs(site.requests[0][1].split("?")[1])
    assert query["status"] == ["publish,future,draft,pending,private"]
    assert query["slug"] == ["approved-slug"]


def test_existing_post_is_updated_not_duplicated(monkeypatch):
    site = Site(lookup=(200, [CREATED]), write=(200, CREATED))
    adapter_for(monkeypatch, site).publish(PAYLOAD, DESTINATION)
    assert site.writes == [("POST", "/posts/7")]


@pytest.mark.parametrize("slug", [None, "", "Not Canonical", "UPPER"])
def test_publication_without_a_checkable_slug_is_refused(monkeypatch, slug):
    site = Site()
    with pytest.raises(DuplicateCheckError):
        adapter_for(monkeypatch, site).publish({**PAYLOAD, "slug": slug}, DESTINATION)
    assert site.requests == []


UNCERTAIN_WRITES = {
    "connection": urllib.error.URLError("reset"),
    "timeout": socket.timeout("timed out"),
    "408": http_error(408),
    "500": http_error(500),
    "503": http_error(503),
    "redirect": http_error(303),
    "not_json": (201, b"<html>"),
    "no_id": (201, {}),
    "accepted_only": (202, CREATED),
    "renamed_slug": (201, {**CREATED, "slug": "approved-slug-2"}),
}


@pytest.mark.parametrize("write", UNCERTAIN_WRITES.values(), ids=UNCERTAIN_WRITES)
def test_uncertain_write_is_reported_and_not_retried(monkeypatch, write):
    site = Site(write=write)

    with pytest.raises(WordPressUncertainWriteError):
        adapter_for(monkeypatch, site).publish(PAYLOAD, DESTINATION)

    assert site.writes == [("POST", "/posts")]


@pytest.mark.parametrize("code", [400, 401, 403, 404, 429])
def test_definite_rejection_is_not_marked_uncertain(monkeypatch, code):
    site = Site(write=http_error(code))

    with pytest.raises(WordPressHTTPError) as caught:
        adapter_for(monkeypatch, site).publish(PAYLOAD, DESTINATION)

    assert not isinstance(caught.value, WordPressUncertainWriteError)


def test_uncertain_media_upload_is_reported(monkeypatch):
    site = Site(write=socket.timeout("timed out"))
    client = adapter_for(monkeypatch, site).client

    with pytest.raises(WordPressUncertainWriteError):
        client.upload_media("x.png", b"synthetic", mime_type="image/png")


def orchestrate(tmp_path, adapter):
    _write_package(tmp_path)
    orchestrator = DeploymentOrchestrator(
        str(tmp_path / "manifest.json"),
        str(tmp_path / "approval.json"),
        str(tmp_path / "registry.yaml"),
        str(tmp_path / "receipts"),
        adapter_factory=lambda destination_id: adapter,
    )
    manifest = orchestrator.validate_manifest()
    return lambda: orchestrator.deploy_to_destination(
        manifest, DESTINATION["destination_id"], PAYLOAD
    )


@pytest.mark.parametrize("write", [socket.timeout("timed out"), (201, CREATED)],
                         ids=["no_response", "written_then_receipt_step_fails"])
def test_uncertain_outcome_blocks_redeployment(monkeypatch, tmp_path, write):
    """
    The second case: WordPress says "draft", which the receipt schema rejects
    after the post already exists (tracked separately).
    """
    site = Site(write=write)
    adapter = adapter_for(monkeypatch, site)
    monkeypatch.setattr(adapter, "authenticate", lambda credentials: None)
    deploy = orchestrate(tmp_path, adapter)

    first = deploy()
    assert first["error_class"] == "WRITE_OUTCOME_UNCERTAIN"
    assert first["receipt"]["status"] == "FAILED_REQUIRES_FOUNDER"

    sent = len(site.requests)
    with pytest.raises(UncertainWriteError):
        deploy()
    assert len(site.requests) == sent

    # Reconciliation keeps the receipt but moves it out of the active folder.
    done = tmp_path / "receipts" / "reconciled"
    done.mkdir()
    for receipt in (tmp_path / "receipts").glob("*.json"):
        receipt.rename(done / receipt.name)
    deploy()
    assert len(site.requests) > sent


def test_failed_lookup_does_not_block_a_later_attempt(monkeypatch, tmp_path):
    """Nothing was written, so there is nothing to reconcile."""
    site = Site(lookup=http_error(500))
    adapter = adapter_for(monkeypatch, site)
    monkeypatch.setattr(adapter, "authenticate", lambda credentials: None)
    deploy = orchestrate(tmp_path, adapter)

    assert deploy()["error_class"] == "FAILED_REQUIRES_FOUNDER"
    assert deploy()["error_class"] == "FAILED_REQUIRES_FOUNDER"
    assert site.writes == []
