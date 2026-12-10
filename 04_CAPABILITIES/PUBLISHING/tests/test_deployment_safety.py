"""
Independent review remediation for PR #20: history integrity, write intent,
crash recovery, verification, reconciliation, locking, receipt contract 1.1 and
payload binding. No network; synthetic data only.
"""

import copy
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from control_plane.adapters import wordpress_v1
from control_plane.adapters.wordpress_v1 import WordPressAdapter
from control_plane.errors import (
    ConcurrentExecutionError,
    DuplicateDeploymentError,
    HashMismatchError,
    AssetHashMismatchError,
    PayloadBindingError,
    ReceiptHistoryError,
    UncertainWriteError,
)
from control_plane.orchestrator import DryRunAdapter
from control_plane.receipts import (
    History,
    create_receipt,
    execution_lock,
    read_receipts,
    record_reconciliation,
    write_receipt,
)
from tests.packages import DESTINATION_ID as DEST, FIXTURES, orchestrator_for, write_package

PAYLOAD = {"title": "T", "content": "Body", "slug": "approved-slug", "status": "draft"}
PUB = "pkg_001"
HASH = "sha256:" + "a" * 64


class Adapter(DryRunAdapter):
    """Records what it is given. Behaviour is set per test."""

    def __init__(self, status="PUBLISHED", passed=True, on_publish=None):
        super().__init__()
        self.status, self.passed, self.on_publish = status, passed, on_publish
        self.received = []

    def publish(self, payload, destination, schedule_at=None):
        self.received.append(copy.deepcopy(payload))
        if self.on_publish:
            self.on_publish()
        return {"status": self.status, "remote_id": "7", "public_url": "https://x.invalid/p"}

    def verify(self, destination, remote_id=None, public_url=None):
        return {"passed": self.passed, "details": "readback"}


def setup(tmp_path, adapter, payload=PAYLOAD, **kwargs):
    manifest = write_package(tmp_path, payload, **kwargs)
    orchestrator = orchestrator_for(tmp_path, adapter)
    return lambda **kw: orchestrator.deploy_to_destination(manifest, DEST, **kw), manifest


def receipts_dir(tmp_path):
    return tmp_path / "receipts"


def snapshot(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*.json")}


def reconcile(tmp_path, decision, **kwargs):
    folder = str(receipts_dir(tmp_path))
    (item,) = History(folder).unresolved(PUB, DEST)
    applied = decision == "CONFIRMED_APPLIED"
    arguments = {
        "intent_id": item["intent"] and item["intent"]["intent_id"],
        "receipt_file": item["receipt_file"],
        "operator": "synthetic-operator",
        "post_exists": applied,
        "remote_id": "7" if applied else None,
        "observation": "checked the destination",
        **kwargs,
    }
    return record_reconciliation(folder, PUB, DEST, decision, **arguments)


def interrupt():
    raise KeyboardInterrupt


# ---------------- 1. history fails closed

GOOD = create_receipt(publication_id=PUB, package_hash=HASH, destination_id=DEST,
                      agent="a", status="PUBLISHED")
CORRUPT = {
    "truncated": b'{"schema_version": "1.1",',
    "empty": b"",
    "binary": b"\xff\xfe\x00",
    "list": b"[]",
    "unknown_status": json.dumps({**GOOD, "status": "WHATEVER"}).encode(),
    "unknown_version": json.dumps({**GOOD, "schema_version": "9.0"}).encode(),
    "unknown_field": json.dumps({**GOOD, "extra": 1}).encode(),
    "missing_field": json.dumps({k: v for k, v in GOOD.items() if k != "package_hash"}).encode(),
    "draft_under_1_0": json.dumps({
        **{k: v for k, v in GOOD.items()
           if k not in ("intent_id", "payload_sha256", "write_outcome")},
        "schema_version": "1.0", "status": "DRAFT"}).encode(),
}


@pytest.mark.parametrize("folder", ["", "intents", "reconciliations"])
@pytest.mark.parametrize("content", CORRUPT.values(), ids=CORRUPT)
def test_one_bad_record_blocks_everything(tmp_path, folder, content):
    adapter = Adapter()
    deploy, _ = setup(tmp_path, adapter)
    (receipts_dir(tmp_path) / folder).mkdir(parents=True, exist_ok=True)
    (receipts_dir(tmp_path) / folder / "bad.json").write_bytes(content)

    with pytest.raises(ReceiptHistoryError):
        deploy()
    assert adapter.received == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file permissions")
@pytest.mark.parametrize("target", ["record", "directory"])
def test_unreadable_history_blocks(tmp_path, target):
    adapter = Adapter()
    deploy, _ = setup(tmp_path, adapter)
    folder = receipts_dir(tmp_path) / "intents"
    folder.mkdir(parents=True)
    (folder / "x.json").write_text("{}")
    locked = folder / "x.json" if target == "record" else folder
    locked.chmod(0)
    try:
        with pytest.raises(ReceiptHistoryError):
            deploy()
    finally:
        locked.chmod(0o700)
    assert adapter.received == []


# ---------------- 3. intent and crash recovery


def test_intent_is_on_disk_before_the_write_is_dispatched(tmp_path):
    seen = []
    adapter = Adapter(on_publish=lambda: seen.extend((receipts_dir(tmp_path) / "intents").glob("*.json")))
    deploy, _ = setup(tmp_path, adapter)

    result = deploy()

    intent = json.loads(seen[0].read_text())
    assert intent["intent_id"] == result["receipt"]["intent_id"]
    assert intent["payload_sha256"] == result["receipt"]["payload_sha256"]


def test_interrupted_execution_stays_blocked(tmp_path):
    deploy, _ = setup(tmp_path, Adapter(on_publish=interrupt))
    with pytest.raises(KeyboardInterrupt):
        deploy()

    retry = Adapter()
    with pytest.raises(UncertainWriteError):
        setup(tmp_path, retry)[0]()
    assert retry.received == []


def test_killed_process_stays_blocked_and_releases_the_lock(tmp_path):
    write_package(tmp_path, PAYLOAD)
    child = (
        "import json,os,sys; sys.path.insert(0, sys.argv[1])\n"
        "from tests.test_deployment_safety import Adapter, DEST, orchestrator_for\n"
        "o = orchestrator_for(sys.argv[2], Adapter(on_publish=lambda: os._exit(9)))\n"
        "o.deploy_to_destination(o.validate_manifest(), DEST)\n"
    )
    done = subprocess.run([sys.executable, "-c", child, str(ROOT), str(tmp_path)],
                          capture_output=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode == 9, done.stderr.decode()

    orchestrator = orchestrator_for(tmp_path, Adapter())
    with pytest.raises(UncertainWriteError):  # not ConcurrentExecutionError
        orchestrator.deploy_to_destination(orchestrator.validate_manifest(), DEST)


def test_failure_to_save_the_receipt_stays_blocked(tmp_path, monkeypatch):
    from control_plane import orchestrator

    def full_disk(*args):
        raise OSError("disk full")

    deploy, _ = setup(tmp_path, Adapter())
    monkeypatch.setattr(orchestrator, "write_receipt", full_disk)
    with pytest.raises(OSError):
        deploy()
    monkeypatch.undo()

    with pytest.raises(UncertainWriteError):
        deploy()


def test_new_package_is_blocked_too(tmp_path):
    deploy, _ = setup(tmp_path, Adapter(on_publish=interrupt))
    with pytest.raises(KeyboardInterrupt):
        deploy()
    with pytest.raises(UncertainWriteError):
        setup(tmp_path, Adapter(), payload={**PAYLOAD, "content": "Revised"})[0]()


# ---------------- 4. verification


@pytest.mark.parametrize("passed", [False, None, "yes"])
def test_failed_verification_is_not_success(tmp_path, passed):
    deploy, _ = setup(tmp_path, Adapter(passed=passed))

    result = deploy()

    assert result["success"] is False
    assert result["error_class"] == "VERIFICATION_FAILED"
    assert result["receipt"]["status"] == "FAILED_REQUIRES_FOUNDER"
    assert result["receipt"]["verification"]["passed"] is False
    assert result["receipt"]["write_outcome"] == "applied"
    with pytest.raises(UncertainWriteError):
        deploy()


class Site:
    """A fake WordPress that stores what it is sent, then may distort it."""

    def __init__(self, distort=None):
        self.post, self.distort = None, distort or {}

    def request(self, method, endpoint, data=None, files=None):
        if method == "GET" and endpoint.startswith("/posts?"):
            return 200, []
        if method == "POST":
            self.post = {"id": 7, "link": "https://x.invalid/p", **data}
            return 201, {"id": 7, "slug": data["slug"], "status": data["status"],
                         "link": "https://x.invalid/p"}
        stored = dict(self.post)
        for key in ("title", "content"):
            stored[key] = {"raw": stored[key], "rendered": f"<p>{stored[key]}</p>"}
        if "date" in stored:
            stored["date_gmt"] = stored["date"].rstrip("Z")
        return 200, {**stored, **self.distort}


def wordpress(monkeypatch, site):
    adapter = WordPressAdapter()
    monkeypatch.setattr(adapter, "authenticate", lambda credentials: None)
    adapter.client = wordpress_v1.WordPressClient("https://x.invalid", "synthetic", "synthetic")
    monkeypatch.setattr(adapter.client, "_make_json_request",
                        lambda method, url, auth, data=None:
                        site.request(method, url.split("/wp-json/wp/v2")[1], data))
    adapter.preflight_passed = True
    return adapter


@pytest.mark.parametrize("payload,publish_at,expected", [
    (PAYLOAD, None, "DRAFT"),
    ({**PAYLOAD, "status": "publish"}, None, "PUBLISHED"),
    (PAYLOAD, "2027-01-02T14:00:00Z", "SCHEDULED"),
])
def test_wordpress_states_map_to_contract_states(monkeypatch, tmp_path, payload, publish_at, expected):
    deploy, _ = setup(tmp_path, wordpress(monkeypatch, Site()), payload, publish_at=publish_at)

    result = deploy()

    assert result["success"], result
    assert result["receipt"]["status"] == expected
    assert result["receipt"]["verification"]["passed"] is True
    with pytest.raises(DuplicateDeploymentError):
        deploy()


@pytest.mark.parametrize("distort", [
    {"title": {"raw": "Other"}},
    {"content": {"raw": "Body<script></script>"}},
    {"content": {"rendered": "Body"}},
    {"slug": "other"},
    {"status": "publish"},
], ids=["title", "content", "no_raw_content", "slug", "status"])
def test_readback_mismatch_fails_verification(monkeypatch, tmp_path, distort):
    deploy, _ = setup(tmp_path, wordpress(monkeypatch, Site(distort)))
    assert deploy()["error_class"] == "VERIFICATION_FAILED"


def test_wrong_scheduled_time_fails_verification(monkeypatch, tmp_path):
    site = Site({"date_gmt": "2027-01-02T09:00:00"})
    deploy, _ = setup(tmp_path, wordpress(monkeypatch, site), publish_at="2027-01-02T14:00:00Z")
    assert deploy()["error_class"] == "VERIFICATION_FAILED"


@pytest.mark.parametrize("status", ["pending", "private", "DUPLICATE", "VERIFIED", None, ""])
def test_unknown_publication_state_fails_closed(tmp_path, status):
    deploy, _ = setup(tmp_path, Adapter(status=status))

    result = deploy()

    assert not result["success"]
    assert result["error_class"] == "WRITE_OUTCOME_UNCERTAIN"


# ---------------- 2. reconciliation


def test_reconciliation_appends_and_changes_nothing(tmp_path):
    deploy, _ = setup(tmp_path, Adapter(passed=False))
    first = deploy()
    before = snapshot(receipts_dir(tmp_path))

    path = reconcile(tmp_path, "CONFIRMED_NOT_APPLIED")

    after = snapshot(receipts_dir(tmp_path))
    assert {k: after[k] for k in before} == before
    assert len(after) == len(before) + 1
    record = json.loads(Path(path).read_text())
    assert record["original_receipt"]["file"] == Path(first["receipt_path"]).name
    assert record["intent_id"] == first["receipt"]["intent_id"]
    for key in ("remote_state", "operator", "reconciled_at", "decision"):
        assert record[key]
    assert setup(tmp_path, Adapter())[0]()["success"]


def test_confirmed_applied_prevents_republishing_that_package(tmp_path):
    deploy, _ = setup(tmp_path, Adapter(on_publish=interrupt))
    with pytest.raises(KeyboardInterrupt):
        deploy()
    reconcile(tmp_path, "CONFIRMED_APPLIED")  # a crash leaves no receipt to name

    with pytest.raises(DuplicateDeploymentError):
        deploy()
    assert setup(tmp_path, Adapter(), payload={**PAYLOAD, "content": "Revised"})[0]()["success"]


@pytest.mark.parametrize("changes", [
    {"operator": ""},
    {"observation": " "},
    {"intent_id": "nope", "receipt_file": "nope.json"},
    {"decision": "IGNORE"},
])
def test_incomplete_reconciliation_is_refused(tmp_path, changes):
    setup(tmp_path, Adapter(passed=False))[0]()
    decision = changes.pop("decision", "CONFIRMED_NOT_APPLIED")
    with pytest.raises(ValueError):
        reconcile(tmp_path, decision, **changes)
    assert History(str(receipts_dir(tmp_path))).unresolved(PUB, DEST)


@pytest.mark.parametrize("damage", ["edit", "delete"])
def test_changed_original_receipt_invalidates_history(tmp_path, damage):
    deploy, _ = setup(tmp_path, Adapter(passed=False))
    original = Path(deploy()["receipt_path"])
    reconcile(tmp_path, "CONFIRMED_NOT_APPLIED")
    if damage == "edit":
        original.write_text(original.read_text().replace("readback", "edited"))
    else:
        original.unlink()

    with pytest.raises(ReceiptHistoryError):
        deploy()


def test_legacy_uncertain_receipt_still_blocks(tmp_path):
    deploy, manifest = setup(tmp_path, Adapter())
    write_receipt(create_receipt(
        publication_id=PUB, package_hash=manifest["package_hash"], destination_id=DEST,
        agent="a", status="FAILED_REQUIRES_FOUNDER", error_class="WRITE_OUTCOME_UNCERTAIN",
    ), str(receipts_dir(tmp_path)))

    with pytest.raises(UncertainWriteError):
        deploy()
    reconcile(tmp_path, "CONFIRMED_NOT_APPLIED")
    assert deploy()["success"]


# ---------------- 5. one execution at a time


def test_second_execution_is_refused_while_one_runs(tmp_path):
    started, release = threading.Event(), threading.Event()
    first, _ = setup(tmp_path, Adapter(on_publish=lambda: (started.set(), release.wait(10))))
    second_adapter = Adapter()
    second = orchestrator_for(tmp_path, second_adapter)
    outcome = []
    thread = threading.Thread(target=lambda: outcome.append(first()))
    thread.start()
    try:
        assert started.wait(10)
        with pytest.raises(ConcurrentExecutionError):
            second.deploy_to_destination(second.validate_manifest(), DEST)
        with pytest.raises(ConcurrentExecutionError):
            record_reconciliation(str(receipts_dir(tmp_path)), PUB, DEST, "CONFIRMED_NOT_APPLIED",
                                  operator="o", post_exists=False, observation="x")
    finally:
        release.set()
        thread.join()
    assert outcome[0]["success"] and second_adapter.received == []
    with execution_lock(str(receipts_dir(tmp_path))):
        pass


# ---------------- 6. contract compatibility


def test_contract_1_0_receipts_are_still_honoured(tmp_path):
    for name in ("receipt_success.json", "receipt_transient_failure.json"):
        (tmp_path / name).write_text((FIXTURES / name).read_text())
    assert [r["schema_version"] for r in read_receipts(str(tmp_path))] == ["1.0", "1.0"]
    success = json.loads((FIXTURES / "receipt_success.json").read_text())
    assert History(str(tmp_path)).deployed(
        success["publication_id"], success["destination_id"], success["package_hash"])


def test_invalid_receipt_is_never_written(tmp_path):
    with pytest.raises(ValueError):
        write_receipt({**GOOD, "status": "draft"}, str(tmp_path))
    assert list(tmp_path.iterdir()) == []


# ---------------- 8. payload binding


def test_adapter_receives_exactly_the_approved_payload(tmp_path):
    adapter = Adapter()
    deploy, manifest = setup(tmp_path, adapter)

    result = deploy(payload=dict(PAYLOAD))

    assert adapter.received == [PAYLOAD]
    assert result["receipt"]["payload_sha256"] == manifest["assets"][0]["sha256"]


def refused(deploy, adapter, error, **kwargs):
    with pytest.raises(error):
        deploy(**kwargs)
    assert adapter.received == []


def test_different_supplied_payload_is_refused(tmp_path):
    adapter = Adapter()
    deploy, _ = setup(tmp_path, adapter)
    refused(deploy, adapter, PayloadBindingError, payload={**PAYLOAD, "content": "Unapproved"})


def test_payload_changed_after_approval_is_refused(tmp_path):
    adapter = Adapter()
    deploy, _ = setup(tmp_path, adapter)
    (tmp_path / "payload.json").write_text(json.dumps({**PAYLOAD, "content": "Swapped"}))
    refused(deploy, adapter, AssetHashMismatchError)


def test_redirected_payload_ref_is_refused(tmp_path):
    adapter = Adapter()
    deploy, manifest = setup(tmp_path, adapter)
    manifest["destinations"][0]["payload_ref"] = "something-else"
    refused(deploy, adapter, HashMismatchError)


@pytest.mark.parametrize("content", [b"not json", b"[1]", b'"text"'])
def test_payload_must_be_a_json_object(tmp_path, content):
    adapter = Adapter()
    deploy, _ = setup(tmp_path, adapter, payload=content)
    refused(deploy, adapter, PayloadBindingError)


def test_payload_outside_the_package_is_refused(tmp_path):
    package = tmp_path / "package"
    manifest = write_package(package, PAYLOAD)
    (tmp_path / "outside.json").write_text(json.dumps(PAYLOAD))
    (package / "payload.json").unlink()
    (package / "payload.json").symlink_to(tmp_path / "outside.json")
    adapter = Adapter()
    orchestrator = orchestrator_for(package, adapter)
    refused(lambda: orchestrator.deploy_to_destination(manifest, DEST), adapter, PayloadBindingError)


def test_adapter_may_not_alter_the_payload(tmp_path):
    class Rewriting(Adapter):
        def prepare(self, payload):
            return {**payload, "title": "Improved"}

    adapter = Rewriting()
    deploy, _ = setup(tmp_path, adapter)

    result = deploy()

    assert result["error_class"] == "HASH_MISMATCH" and adapter.received == []
    assert result["receipt"]["write_outcome"] == "not_applied"


def test_operator_command_lists_and_records(tmp_path, capsys):
    from control_plane.reconcile import main

    result = setup(tmp_path, Adapter(passed=False))[0]()
    base = [str(receipts_dir(tmp_path)), PUB, DEST]

    assert main(base) == 0
    assert result["receipt"]["intent_id"] in capsys.readouterr().out
    main(base + ["--decision", "CONFIRMED_NOT_APPLIED", "--operator", "synthetic-operator",
                 "--observation", "no post", "--intent-id", result["receipt"]["intent_id"]])
    assert History(str(receipts_dir(tmp_path))).unresolved(PUB, DEST) == []


def test_unsaved_intent_means_nothing_is_dispatched(tmp_path, monkeypatch):
    from control_plane import receipts

    def failing(descriptor):
        raise OSError("flush failed")

    adapter = Adapter()
    deploy, _ = setup(tmp_path, adapter)
    monkeypatch.setattr(receipts, "_flush", failing)
    with pytest.raises(OSError):
        deploy()  # the failure receipt cannot be saved either
    assert adapter.received == []


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
def test_records_use_a_full_flush_on_macos(tmp_path, monkeypatch):
    from control_plane import receipts

    calls, real = [], receipts.fcntl.fcntl
    monkeypatch.setattr(receipts.fcntl, "fcntl",
                        lambda fd, op, *a: calls.append(op) or real(fd, op, *a))
    write_receipt(GOOD, str(tmp_path))
    assert calls.count(receipts.fcntl.F_FULLFSYNC) == 2
