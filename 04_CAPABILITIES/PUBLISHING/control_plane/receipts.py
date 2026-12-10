"""
Deployment records: write intents, receipts and reconciliations.

All three are append-only. Contract: SCHEMAS/RECEIPT_CONTRACT_AMENDMENT_1_1.md.
Reading fails closed: one record that cannot be read or validated makes the whole
history untrusted.

    <receipt_dir>/*.json                  deployment receipts
    <receipt_dir>/intents/*.json          written before any remote mutation
    <receipt_dir>/reconciliations/*.json  a person's finding about an unresolved intent
    <receipt_dir>/.execution.lock         one execution at a time
"""

import fcntl
import hashlib
import json
import os
import re
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple
from pathlib import Path
from .errors import ControlPlaneError, ConcurrentExecutionError, ReceiptHistoryError


STATUSES_1_0 = {
    "QUEUED",
    "SCHEDULED",
    "PUBLISHED",
    "VERIFIED",
    "FAILED_TRANSIENT",
    "BLOCKED_AUTH",
    "BLOCKED_PLATFORM",
    "FAILED_REQUIRES_FOUNDER",
}
STATUSES_1_1 = STATUSES_1_0 | {"DRAFT"}
SUCCESS_STATUSES = {"DRAFT", "SCHEDULED", "PUBLISHED", "VERIFIED"}
WRITE_OUTCOMES = {"applied", "not_applied", "unknown"}
DECISIONS = {"CONFIRMED_APPLIED", "CONFIRMED_NOT_APPLIED"}
UNCERTAIN = "WRITE_OUTCOME_UNCERTAIN"

_HASH = re.compile(r"sha256:[0-9a-f]{64}")


def create_receipt(
    publication_id: str,
    package_hash: str,
    destination_id: str,
    agent: str,
    status: str,
    remote_id: Optional[str] = None,
    public_url: Optional[str] = None,
    verification_passed: bool = False,
    verification_checked_at: Optional[str] = None,
    verification_details: Optional[str] = None,
    error_class: Optional[str] = None,
    error_message: Optional[str] = None,
    intent_id: Optional[str] = None,
    payload_sha256: Optional[str] = None,
    write_outcome: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Create a deployment receipt (contract 1.1).

    status is the publication state or failure class. Verification is recorded
    separately and is never implied by status.
    """
    if status not in STATUSES_1_1:
        raise ValueError(f"status must be one of {sorted(STATUSES_1_1)}")
    if write_outcome is not None and write_outcome not in WRITE_OUTCOMES:
        raise ValueError(f"write_outcome must be one of {sorted(WRITE_OUTCOMES)}")

    return {
        "schema_version": "1.1",
        "publication_id": publication_id,
        "package_hash": package_hash,
        "destination_id": destination_id,
        "agent": agent,
        "attempted_at": _now(),
        "status": status,
        "remote_id": remote_id,
        "public_url": public_url,
        "verification": {
            "passed": verification_passed,
            "checked_at": verification_checked_at,
            "details": verification_details,
        },
        "error_class": error_class,
        "error_message": error_message,
        "intent_id": intent_id,
        "payload_sha256": payload_sha256,
        "write_outcome": write_outcome,
    }


def _now() -> str:
    return datetime.utcnow().isoformat() + "Z"


def _flush(descriptor: int) -> None:
    """
    Push data to stable storage.

    On macOS fsync() can leave data in the drive's cache; F_FULLFSYNC does not.
    Any failure propagates, so nothing is dispatched on an unsaved intent.
    """
    if hasattr(fcntl, "F_FULLFSYNC"):
        fcntl.fcntl(descriptor, fcntl.F_FULLFSYNC)
    else:
        os.fsync(descriptor)


def _append(directory: Path, record: Dict[str, Any]) -> str:
    """
    Durably add one record without ever replacing another.

    The data is flushed to disk before it gets its final name, and the directory
    entry is flushed before returning.
    """
    directory.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", f"{record['publication_id']}_{record['destination_id']}")
    name = f"{safe}_{datetime.utcnow():%Y%m%d_%H%M%S_%f}_{uuid.uuid4().hex[:8]}.json"
    temporary, final = directory / f".{name}.tmp", directory / name
    with open(temporary, "x") as f:
        json.dump(record, f, indent=2)
        f.flush()
        _flush(f.fileno())
    os.link(temporary, final)  # fails rather than overwrite
    os.unlink(temporary)
    for folder in (directory, directory.parent):
        handle = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)
    with open(final, "rb") as f:
        _flush(f.fileno())  # after the link, so the name reaches the drive too
    return str(final)


def write_receipt(receipt: Dict[str, Any], receipt_dir: str) -> str:
    """Validate and append a receipt. Returns its path."""
    _check_receipt(receipt)
    return _append(Path(receipt_dir), receipt)


def write_intent(
    receipt_dir: str,
    publication_id: str,
    destination_id: str,
    package_hash: str,
    payload_sha256: str,
) -> Dict[str, Any]:
    """Record, before dispatch, that a remote mutation is about to be attempted."""
    intent = {
        "record_type": "write_intent",
        "schema_version": "1.0",
        "intent_id": uuid.uuid4().hex,
        "publication_id": publication_id,
        "destination_id": destination_id,
        "package_hash": package_hash,
        "payload_sha256": payload_sha256,
        "created_at": _now(),
    }
    _check_intent(intent)
    _append(Path(receipt_dir) / "intents", intent)
    return intent


def _require(condition: bool, problem: str) -> None:
    if not condition:
        raise ValueError(problem)


def _text(record: Dict[str, Any], *keys: str) -> None:
    for key in keys:
        value = record.get(key)
        _require(isinstance(value, str) and bool(value.strip()), f"{key} must be a non-empty string")


def _optional_text(record: Dict[str, Any], *keys: str) -> None:
    for key in keys:
        _require(record.get(key) is None or isinstance(record[key], str), f"{key} must be a string")


def _check_receipt(record: Dict[str, Any]) -> None:
    version = record.get("schema_version")
    _require(version in ("1.0", "1.1"), f"unknown receipt schema_version {version!r}")
    fields = {
        "schema_version", "publication_id", "package_hash", "destination_id", "agent",
        "attempted_at", "status", "remote_id", "public_url", "verification",
        "error_class", "error_message",
    }
    if version == "1.1":
        fields |= {"intent_id", "payload_sha256", "write_outcome"}
    _require(set(record) <= fields, f"unknown receipt fields {sorted(set(record) - fields)}")
    _text(record, "publication_id", "destination_id", "agent", "attempted_at", "package_hash")
    _require(bool(_HASH.fullmatch(record["package_hash"])), "malformed package_hash")
    statuses = STATUSES_1_1 if version == "1.1" else STATUSES_1_0
    _require(record.get("status") in statuses, f"unknown status {record.get('status')!r}")
    verification = record.get("verification")
    _require(
        isinstance(verification, dict) and isinstance(verification.get("passed"), bool),
        "verification.passed must be a boolean",
    )
    _optional_text(record, "remote_id", "public_url", "error_class", "error_message",
                   "intent_id", "payload_sha256")
    _require(record.get("write_outcome") in WRITE_OUTCOMES | {None}, "unknown write_outcome")


def _check_intent(record: Dict[str, Any]) -> None:
    _require(record.get("record_type") == "write_intent", "not a write intent")
    _require(record.get("schema_version") == "1.0", "unknown intent schema_version")
    _text(record, "intent_id", "publication_id", "destination_id", "package_hash",
          "payload_sha256", "created_at")


def _check_reconciliation(record: Dict[str, Any]) -> None:
    _require(record.get("record_type") == "reconciliation", "not a reconciliation")
    _require(record.get("schema_version") == "1.0", "unknown reconciliation schema_version")
    _text(record, "reconciliation_id", "publication_id", "destination_id", "package_hash",
          "operator", "reconciled_at", "decision")
    _require(record["decision"] in DECISIONS, f"unknown decision {record['decision']!r}")
    _optional_text(record, "intent_id")
    original = record.get("original_receipt")
    if original is not None:
        _require(isinstance(original, dict), "original_receipt must be an object")
        _text(original, "file", "sha256")
    _require(bool(record.get("intent_id")) or original is not None, "references nothing")
    state = record.get("remote_state")
    _require(
        isinstance(state, dict) and isinstance(state.get("post_exists"), bool),
        "remote_state.post_exists must be a boolean",
    )
    _text(state, "observation")
    if record["decision"] == "CONFIRMED_APPLIED":
        _require(state["post_exists"], "CONFIRMED_APPLIED needs an existing post")
        _text(state, "remote_id")


def _load(directory: Path, check) -> List[Tuple[Path, Dict[str, Any]]]:
    """Every record in a directory, or ReceiptHistoryError."""
    if not directory.exists() and not directory.is_symlink():
        return []
    path = directory
    try:
        records = []
        for name in sorted(os.listdir(directory)):  # unlike glob, reports failure
            if not name.endswith(".json"):
                continue
            path = directory / name
            record = json.loads(path.read_text(encoding="utf-8"))
            _require(isinstance(record, dict), "record is not an object")
            check(record)
            records.append((path, record))
        return records
    except (OSError, ValueError, TypeError) as e:
        raise ReceiptHistoryError(
            f"Cannot trust deployment history: {path.name}: {type(e).__name__}: {e}",
            {"path": str(path)},
        )


def read_receipts(receipt_dir: str) -> list:
    """Read all receipts. Fails closed on any unreadable or invalid record."""
    return [record for _, record in _load(Path(receipt_dir), _check_receipt)]


class History:
    """A validated snapshot of every record for one receipt directory."""

    def __init__(self, receipt_dir: str):
        base = Path(receipt_dir)
        self.receipts = _load(base, _check_receipt)
        self.intents = [r for _, r in _load(base / "intents", _check_intent)]
        self.reconciliations = [
            r for _, r in _load(base / "reconciliations", _check_reconciliation)
        ]
        self._check_references()

    def _check_references(self) -> None:
        """A reconciliation must point at records that exist and are unchanged."""
        by_name = {path.name: (path, record) for path, record in self.receipts}
        intents = {i["intent_id"]: i for i in self.intents}
        for item in self.reconciliations:
            targets = []
            if item.get("intent_id"):
                targets.append(intents.get(item["intent_id"]))
            original = item.get("original_receipt")
            if original:
                path, record = by_name.get(original["file"], (None, None))
                if path and file_digest(path) != original["sha256"]:
                    record = None
                targets.append(record)
            for target in targets:
                if not target or any(
                    target[key] != item[key]
                    for key in ("publication_id", "destination_id", "package_hash")
                ):
                    raise ReceiptHistoryError(
                        "Reconciliation does not match the record it references",
                        {"reconciliation_id": item["reconciliation_id"]},
                    )

    def unresolved(self, publication_id: str, destination_id: str) -> List[Dict[str, Any]]:
        """
        Attempts whose effect is not established. Each blocks further deployment.

        An intent is resolved by a reconciliation, by a receipt proving nothing
        was written, or by a verified success. A crash leaves none of these.
        """
        def ours(record):
            return (record["publication_id"] == publication_id
                    and record["destination_id"] == destination_id)

        reconciled_intents = {r.get("intent_id") for r in self.reconciliations}
        reconciled_files = {
            r["original_receipt"]["file"] for r in self.reconciliations if r.get("original_receipt")
        }
        open_items = []
        for intent in filter(ours, self.intents):
            if intent["intent_id"] in reconciled_intents:
                continue
            matching = [(p, r) for p, r in self.receipts if r.get("intent_id") == intent["intent_id"]]
            if any(
                r.get("write_outcome") == "not_applied"
                or (r["status"] in SUCCESS_STATUSES and r["verification"]["passed"])
                for _, r in matching
            ):
                continue
            open_items.append({
                "intent": intent,
                "receipt_file": matching[-1][0].name if matching else None,
            })
        # Uncertain receipts written before intents existed.
        for path, record in self.receipts:
            if (ours(record) and record.get("error_class") == UNCERTAIN
                    and not record.get("intent_id") and path.name not in reconciled_files):
                open_items.append({"intent": None, "receipt_file": path.name})
        return open_items

    def deployed(
        self, publication_id: str, destination_id: str, package_hash: str
    ) -> Optional[Dict[str, Any]]:
        """The record showing this exact package already reached the destination."""
        wanted = (publication_id, destination_id, package_hash)

        def same(record):
            return (record["publication_id"], record["destination_id"],
                    record["package_hash"]) == wanted

        for _, record in reversed(self.receipts):
            if same(record) and record["status"] in SUCCESS_STATUSES:
                return record
        for record in self.reconciliations:
            if same(record) and record["decision"] == "CONFIRMED_APPLIED":
                return record
        return None


def file_digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def find_previous_receipt(
    receipt_dir: str,
    publication_id: str,
    destination_id: str,
    package_hash: str,
) -> Optional[Dict[str, Any]]:
    """Record of a successful deployment of this exact package, if any."""
    return History(receipt_dir).deployed(publication_id, destination_id, package_hash)


@contextmanager
def execution_lock(receipt_dir: str):
    """
    One deployment or reconciliation at a time for a receipt directory.

    The operating system releases the lock if the process dies. It protects one
    machine sharing one directory, not separate hosts or separate checkouts.
    """
    directory = Path(receipt_dir)
    directory.mkdir(parents=True, exist_ok=True)
    with open(directory / ".execution.lock", "a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ConcurrentExecutionError("Another deployment is running; try again later")
        yield


def record_reconciliation(
    receipt_dir: str,
    publication_id: str,
    destination_id: str,
    decision: str,
    operator: str,
    post_exists: bool,
    observation: str,
    intent_id: Optional[str] = None,
    receipt_file: Optional[str] = None,
    remote_id: Optional[str] = None,
    remote_status: Optional[str] = None,
) -> str:
    """
    Append a person's finding about one unresolved attempt. Nothing is edited or moved.

    Name the attempt by intent_id, or by receipt_file for a receipt without one.
    The operator name is recorded as given; it is not authenticated.
    """
    with execution_lock(receipt_dir):
        history = History(receipt_dir)
        matches = [
            item for item in history.unresolved(publication_id, destination_id)
            if (item["intent"] and item["intent"]["intent_id"] == intent_id)
            or (not item["intent"] and item["receipt_file"] == receipt_file)
        ]
        if len(matches) != 1:
            raise ValueError("No such unresolved attempt")
        item = matches[0]
        original, package_hash = None, None
        if item["receipt_file"]:
            path = Path(receipt_dir) / item["receipt_file"]
            original = {"file": path.name, "sha256": file_digest(path)}
            package_hash = json.loads(path.read_text())["package_hash"]
        if item["intent"]:
            package_hash = item["intent"]["package_hash"]
        record = {
            "record_type": "reconciliation",
            "schema_version": "1.0",
            "reconciliation_id": uuid.uuid4().hex,
            "publication_id": publication_id,
            "destination_id": destination_id,
            "package_hash": package_hash,
            "intent_id": intent_id if item["intent"] else None,
            "original_receipt": original,
            "remote_state": {
                "post_exists": post_exists,
                "remote_id": remote_id,
                "status": remote_status,
                "observation": observation,
            },
            "operator": operator,
            "reconciled_at": _now(),
            "decision": decision,
        }
        _check_reconciliation(record)
        return _append(Path(receipt_dir) / "reconciliations", record)
