"""
Deployment orchestrator.

Executes the complete deployment pipeline:
1. Load and validate manifest
2. Compute package hash
3. Validate founder approval
4. Resolve destinations
5. Check for duplicates
6. Route to adapters
7. Collect receipts

Implements the control flow but only with a dry-run adapter (no live platforms).
"""

import copy
import hashlib
import json
from pathlib import Path
from typing import Dict, Any, List, Optional, Callable, Tuple

from .manifest import load_manifest, validate_manifest
from .hasher import compute_package_hash, validate_hash_format
from .approval import check_approval_gate, load_approval
from .destinations import resolve_destination
from .receipts import (
    History,
    create_receipt,
    execution_lock,
    write_intent,
    write_receipt,
)
from .errors import (
    DuplicateDeploymentError,
    DestinationNotFoundError,
    ManifestValidationError,
    PayloadBindingError,
    UncertainWriteError,
)

# Import base adapter classes
import importlib.util
from pathlib import Path as _Path
_adapters_path = _Path(__file__).parent / "adapters.py"
_spec = importlib.util.spec_from_file_location("_control_plane_adapters_base", _adapters_path)
_adapters_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_adapters_module)
DryRunAdapter = _adapters_module.DryRunAdapter
DestinationAdapter = _adapters_module.DestinationAdapter

# Adapter state -> receipt status. Anything else fails closed.
PUBLICATION_STATUS = {
    "draft": "DRAFT",
    "future": "SCHEDULED",
    "publish": "PUBLISHED",
    "DRAFT": "DRAFT",
    "SCHEDULED": "SCHEDULED",
    "PUBLISHED": "PUBLISHED",
}


class DeploymentOrchestrator:
    """Orchestrates publication deployments."""

    def __init__(
        self,
        manifest_file: str,
        approval_file: str,
        destination_registry_file: str,
        receipts_dir: str,
        adapter_factory: Optional[Callable[[str], DestinationAdapter]] = None,
    ):
        """
        Initialize orchestrator.

        Args:
            manifest_file: Path to publication.manifest.json
            approval_file: Path to founder.approval.json
            destination_registry_file: Path to destination registry YAML
            receipts_dir: Directory to write receipts to
            adapter_factory: Optional function(destination_id) -> DestinationAdapter
                           If None, uses DryRunAdapter for all
        """
        self.manifest_file = manifest_file
        self.approval_file = approval_file
        self.destination_registry_file = destination_registry_file
        self.receipts_dir = receipts_dir
        self.adapter_factory = adapter_factory or self._default_adapter_factory

    @staticmethod
    def _default_adapter_factory(destination_id: str) -> DestinationAdapter:
        """Default factory: return DryRunAdapter for all destinations."""
        return DryRunAdapter()

    def validate_manifest(self) -> Dict[str, Any]:
        """Load and validate manifest."""
        manifest = load_manifest(self.manifest_file)
        return manifest

    def _recompute_and_validate_package_hash(self, manifest: Dict[str, Any]) -> str:
        """
        Independently compute package hash and validate it matches manifest.

        REQUIRED: Recompute package identity before approval/deployment.
        Orchestrator must independently call the canonical hasher against
        the current manifest and require the computed hash to equal
        manifest["package_hash"] before Founder approval is evaluated or
        any adapter executes.

        Args:
            manifest: Publication manifest

        Returns:
            Recomputed package hash

        Raises:
            PackageHashError if computed hash does not match declared hash
        """
        manifest_dir = Path(self.manifest_file).parent
        computed_hash = compute_package_hash(manifest, manifest_dir)
        declared_hash = manifest.get("package_hash")

        if computed_hash != declared_hash:
            from .errors import HashMismatchError
            raise HashMismatchError(
                "Package hash validation failed: computed hash does not match declared hash",
                {
                    "computed": computed_hash,
                    "declared": declared_hash,
                },
            )

        return computed_hash

    def validate_approval(self, manifest: Dict[str, Any]) -> Dict[str, Any]:
        """Validate founder approval against manifest."""
        publication_id = manifest["publication_id"]

        # REQUIRED: Recompute package hash before approval evaluation
        package_hash = self._recompute_and_validate_package_hash(manifest)

        # Load and check structure
        approval = load_approval(self.approval_file)

        # Validate all declared destinations have approvals
        for dest in manifest.get("destinations", []):
            dest_id = dest["destination_id"]
            check_approval_gate(
                publication_id,
                package_hash,
                dest_id,
                self.approval_file,
            )

        return approval

    def _load_bound_payload(
        self, manifest: Dict[str, Any], destination_id: str
    ) -> Tuple[Dict[str, Any], str]:
        """
        Load the payload the Founder approved, and nothing else.

        The destination's payload_ref names one asset. Its sha256 is part of the
        package hash the approval states, and the bytes parsed here are the bytes
        checked against it.

        Returns (payload, sha256).
        """
        refs = [d.get("payload_ref") for d in manifest["destinations"]
                if d["destination_id"] == destination_id]
        if len(refs) != 1:
            raise PayloadBindingError(f"Destination {destination_id} is not declared exactly once")
        assets = [a for a in manifest.get("assets", []) if a.get("id") == refs[0]]
        if len(assets) != 1:
            raise PayloadBindingError(f"payload_ref '{refs[0]}' must name exactly one asset")

        root = Path(self.manifest_file).parent.resolve()
        path = (root / assets[0]["path"]).resolve()
        if root not in path.parents:
            raise PayloadBindingError("Payload asset is outside the package")
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if digest != assets[0]["sha256"]:
            raise PayloadBindingError("Payload bytes differ from the approved asset")
        try:
            payload = json.loads(content.decode("utf-8"))
        except ValueError as e:
            raise PayloadBindingError(f"Payload asset is not valid JSON: {e}")
        if not isinstance(payload, dict):
            raise PayloadBindingError("Payload asset must be a JSON object")
        return payload, digest

    def deploy_to_destination(
        self,
        manifest: Dict[str, Any],
        destination_id: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Deploy approved publication to a single destination.

        The payload is read from the approved package. A caller may pass one only
        as an assertion: it must be identical.

        Returns deployment receipt.
        """
        manifest = copy.deepcopy(manifest)
        publication_id = manifest["publication_id"]

        with execution_lock(self.receipts_dir):
            # REQUIRED: Recompute package hash before deployment
            package_hash = self._recompute_and_validate_package_hash(manifest)

            # Check approval
            check_approval_gate(
                publication_id,
                package_hash,
                destination_id,
                self.approval_file,
            )

            approved, payload_sha256 = self._load_bound_payload(manifest, destination_id)
            if payload is not None and payload != approved:
                raise PayloadBindingError("Supplied payload differs from the approved payload")

            # Resolve destination from registry
            destination = resolve_destination(self.destination_registry_file, destination_id)

            history = History(self.receipts_dir)

            # An attempt with an unestablished effect blocks this publication, for any
            # package hash, until it is reconciled.
            unresolved = history.unresolved(publication_id, destination_id)
            if unresolved:
                raise UncertainWriteError(
                    f"Publication {publication_id} has an unreconciled write on {destination_id}",
                    {"unresolved": unresolved, "destination_id": destination_id},
                )

            previous = history.deployed(publication_id, destination_id, package_hash)
            if previous:
                raise DuplicateDeploymentError(
                    f"Publication {publication_id} already deployed to {destination_id}",
                    {"previous_receipt": previous, "destination_id": destination_id},
                )

            return self._execute(
                manifest, destination, publication_id, destination_id,
                package_hash, approved, payload_sha256,
            )

    def _execute(
        self, manifest, destination, publication_id, destination_id,
        package_hash, approved, payload_sha256,
    ) -> Dict[str, Any]:
        adapter = self.adapter_factory(destination_id)
        identity = {
            "publication_id": publication_id,
            "package_hash": package_hash,
            "destination_id": destination_id,
            "agent": destination["adapter"],
            "payload_sha256": payload_sha256,
        }
        intent = response = verification = None

        try:
            adapter.validate(copy.deepcopy(approved), destination)
            adapter.authenticate({})  # No real credentials in dry-run
            prepared = adapter.prepare(copy.deepcopy(approved))
            if prepared != approved:
                raise PayloadBindingError("Adapter altered the approved payload in prepare()")

            # Durable before dispatch: if this process dies now, the attempt stays blocked.
            intent = write_intent(
                self.receipts_dir, publication_id, destination_id, package_hash, payload_sha256
            )

            response = adapter.publish(
                prepared,
                destination,
                schedule_at=self._get_schedule_time(manifest, destination_id),
            )
            status = PUBLICATION_STATUS.get(response.get("status"))
            if status is None:
                raise UncertainWriteError(f"Unknown publication state {response.get('status')!r}")

            verification = adapter.verify(
                destination,
                remote_id=response.get("remote_id"),
                public_url=response.get("public_url"),
            )
            passed = verification.get("passed") is True

            receipt = create_receipt(
                **identity,
                status=status if passed else "FAILED_REQUIRES_FOUNDER",
                remote_id=response.get("remote_id"),
                public_url=response.get("public_url"),
                verification_passed=passed,
                verification_details=verification.get("details"),
                error_class=None if passed else "VERIFICATION_FAILED",
                error_message=None if passed else verification.get("details"),
                intent_id=intent["intent_id"],
                write_outcome="applied",
            )
        except Exception as e:
            error_class = getattr(e, "error_class", None)

            # Nothing was written only if publish() was never reached, or the
            # adapter says so. Everything else is unknown.
            if intent is None or (response is None and getattr(e, "write_not_applied", False)):
                outcome = "not_applied"
            else:
                outcome = "unknown"

            if outcome == "unknown":
                status, error_class = "FAILED_REQUIRES_FOUNDER", UncertainWriteError.error_class
            elif error_class == "FAILED_TRANSIENT":
                status = "FAILED_TRANSIENT"
            elif error_class and error_class.startswith("BLOCKED_"):
                status = error_class
            else:
                status = "FAILED_REQUIRES_FOUNDER"
                error_class = error_class or "FAILED_REQUIRES_FOUNDER"

            receipt = create_receipt(
                **identity,
                status=status,
                remote_id=(response or {}).get("remote_id"),
                public_url=(response or {}).get("public_url"),
                error_class=error_class,
                error_message=str(e),
                intent_id=(intent or {}).get("intent_id"),
                write_outcome=outcome,
            )

        # If this write fails, the intent stays unresolved and blocks a retry.
        receipt_path = write_receipt(receipt, self.receipts_dir)
        success = receipt["error_class"] is None
        result = {
            "success": success,
            "destination_id": destination_id,
            "remote_id": receipt["remote_id"],
            "receipt": receipt,
            "receipt_path": receipt_path,
        }
        if not success:
            result["error_class"] = receipt["error_class"]
            result["error_message"] = receipt["error_message"]
        return result

    def deploy_all(self, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Deploy to all approved destinations in manifest.

        Returns consolidated report.
        """
        # Validate manifest
        manifest = self.validate_manifest()

        # Validate approval
        self.validate_approval(manifest)

        # Deploy to each destination
        results = []
        for dest in manifest.get("destinations", []):
            destination_id = dest["destination_id"]
            try:
                result = self.deploy_to_destination(manifest, destination_id, payload)
                results.append(result)
            except Exception as e:
                results.append({
                    "success": False,
                    "destination_id": destination_id,
                    "error": str(e),
                })

        return {
            "publication_id": manifest["publication_id"],
            "package_hash": manifest["package_hash"],
            "deployment_results": results,
            "successful_count": sum(1 for r in results if r.get("success")),
            "failed_count": sum(1 for r in results if not r.get("success")),
        }

    @staticmethod
    def _get_schedule_time(manifest: Dict[str, Any], destination_id: str) -> Optional[str]:
        """Extract schedule time for a destination from manifest."""
        for dest in manifest.get("destinations", []):
            if dest["destination_id"] == destination_id:
                return dest.get("publish_at")
        return None
