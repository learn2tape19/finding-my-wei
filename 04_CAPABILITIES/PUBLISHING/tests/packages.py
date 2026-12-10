"""Build self-consistent approved packages whose payload is a hashed asset."""

import hashlib
import json
import shutil
from pathlib import Path

from control_plane.hasher import compute_package_hash
from control_plane.orchestrator import DeploymentOrchestrator

FIXTURES = Path(__file__).parent / "fixtures"
DESTINATION_ID = "tao.wordpress.production"


def write_package(folder, payload, publish_at=None, publication_id="pkg_001"):
    """Write manifest, approval, registry and payload asset into folder."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    content = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    (folder / "payload.json").write_bytes(content)
    destination = {"destination_id": DESTINATION_ID, "payload_ref": "payload"}
    if publish_at:
        destination["publish_at"] = publish_at
    manifest = {
        "schema_version": "1.0",
        "publication_id": publication_id,
        "domain": "test",
        "canonical_commit": "abcdef1",
        "status": "FOUNDER_APPROVED_FOR_LAUNCH",
        "assets": [{"id": "payload", "path": "payload.json",
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "media_type": "application/json"}],
        "destinations": [destination],
    }
    manifest["package_hash"] = compute_package_hash(manifest, folder)
    approval = json.loads((FIXTURES / "approval_valid.json").read_text())
    approval.update(publication_id=publication_id, package_hash=manifest["package_hash"],
                    destinations=[DESTINATION_ID])
    (folder / "manifest.json").write_text(json.dumps(manifest))
    (folder / "approval.json").write_text(json.dumps(approval))
    shutil.copy(FIXTURES / "destination_registry.yaml", folder / "registry.yaml")
    return manifest


def orchestrator_for(folder, adapter):
    folder = Path(folder)
    return DeploymentOrchestrator(
        str(folder / "manifest.json"),
        str(folder / "approval.json"),
        str(folder / "registry.yaml"),
        str(folder / "receipts"),
        adapter_factory=lambda destination_id: adapter,
    )
