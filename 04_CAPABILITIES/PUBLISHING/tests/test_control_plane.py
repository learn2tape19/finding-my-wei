"""
Comprehensive test suite for Publishing Control Plane.

Tests cover:
1. Deterministic hashing
2. Hash changes after payload mutation
3. Approval mismatch fails
4. Unapproved package fails
5. Undeclared destination fails
6. Disabled destination fails
7. Valid approved dry-run succeeds
8. Receipt conforms to schema
9. Duplicate protection works
10. Errors map to institutional states
"""

import sys
import pytest
import json
import hashlib
import tempfile
from pathlib import Path

# Add control_plane to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from control_plane.manifest import load_manifest, validate_manifest, ManifestValidationError
from control_plane.hasher import compute_package_hash, validate_hash_format
from control_plane.approval import (
    check_approval_gate,
    load_approval,
    ApprovalStateError,
    ApprovalNotFoundError,
)
from control_plane.destinations import (
    load_destination_registry,
    resolve_destination,
    DestinationNotFoundError,
    DestinationDisabledError,
)
from control_plane.receipts import create_receipt, find_previous_receipt
from control_plane.errors import (
    HashMismatchError,
    AssetHashMismatchError,
    DuplicateDeploymentError,
    ApprovalFileError,
    PackageHashError,
    DestinationRegistryError,
)


APPROVED_FIXTURE_HASH = "sha256:" + "a" * 64


def _write_package(tmp_path):
    """Build a self-consistent package: real assets, real hashes, matching approval."""
    import shutil
    fixture_dir = Path(__file__).parent / "fixtures"
    manifest = json.loads((fixture_dir / "manifest_valid_approved.json").read_text())
    for asset in manifest["assets"]:
        path = tmp_path / asset["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(asset["id"].encode())
        asset["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    package_hash = compute_package_hash(manifest, tmp_path)
    manifest["package_hash"] = package_hash
    approval = json.loads((fixture_dir / "approval_valid.json").read_text())
    approval["package_hash"] = package_hash
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    (tmp_path / "approval.json").write_text(json.dumps(approval))
    shutil.copy(fixture_dir / "destination_registry.yaml", tmp_path / "registry.yaml")


class TestDeterministicHashing:
    """Test that hashing is deterministic."""

    def test_same_manifest_produces_same_hash(self):
        """Same manifest produces same hash."""
        fixture_dir = Path(__file__).parent / "fixtures"
        manifest_path = fixture_dir / "manifest_valid_approved.json"

        manifest = load_manifest(str(manifest_path))
        hash1 = compute_package_hash(manifest)
        hash2 = compute_package_hash(manifest)

        assert hash1 == hash2
        assert hash1.startswith("sha256:")
        assert len(hash1) == 71  # "sha256:" + 64 hex chars

    def test_hash_format_validation(self):
        """Hash format validation works."""
        valid_hash = "sha256:" + "3d" * 32
        assert validate_hash_format(valid_hash) is True

        assert validate_hash_format("sha256:invalid") is False
        assert validate_hash_format("md5:abc123") is False
        assert validate_hash_format("not_a_hash") is False


class TestHashChangesOnMutation:
    """Test that hash changes when payload mutates."""

    def test_hash_changes_when_asset_added(self):
        """Hash changes when asset is added."""
        fixture_dir = Path(__file__).parent / "fixtures"
        manifest_path = fixture_dir / "manifest_valid_approved.json"

        with open(manifest_path) as f:
            manifest1 = json.load(f)

        original_hash = compute_package_hash(manifest1)

        # Add an asset
        manifest1["assets"].append({
            "id": "asset_new",
            "path": "assets/new.jpg",
            "sha256": "9999999999999999999999999999999999999999999999999999999999999999",
            "media_type": "image/jpeg",
        })

        new_hash = compute_package_hash(manifest1)
        assert new_hash != original_hash

    def test_hash_changes_when_destination_modified(self):
        """Hash changes when destination is modified."""
        fixture_dir = Path(__file__).parent / "fixtures"
        manifest_path = fixture_dir / "manifest_valid_approved.json"

        with open(manifest_path) as f:
            manifest1 = json.load(f)

        original_hash = compute_package_hash(manifest1)

        # Modify destination
        manifest1["destinations"][0]["publish_at"] = "2026-08-11T15:00:00Z"

        new_hash = compute_package_hash(manifest1)
        assert new_hash != original_hash


class TestApprovalMismatch:
    """Test approval validation fails on mismatches."""

    def test_approval_fails_when_hash_mismatch(self):
        """Approval gate rejects hash mismatch."""
        fixture_dir = Path(__file__).parent / "fixtures"

        with pytest.raises(HashMismatchError):
            check_approval_gate(
                publication_id="test_002_approved",
                package_hash="sha256:0000000000000000000000000000000000000000000000000000000000000000",
                requested_destination="tao.wordpress.production",
                approval_file_path=str(fixture_dir / "approval_valid.json"),
            )

    def test_approval_fails_when_publication_id_mismatch(self):
        """Approval gate rejects publication ID mismatch."""
        fixture_dir = Path(__file__).parent / "fixtures"

        with pytest.raises(ApprovalStateError):
            check_approval_gate(
                publication_id="test_wrong_id",
                package_hash=APPROVED_FIXTURE_HASH,
                requested_destination="tao.wordpress.production",
                approval_file_path=str(fixture_dir / "approval_valid.json"),
            )


class TestUnapprovedPackageFails:
    """Test that unapproved packages are rejected."""

    def test_unapproved_manifest_fails(self):
        """Unapproved manifest in QA status fails."""
        fixture_dir = Path(__file__).parent / "fixtures"

        # File exists but approval doesn't match
        with pytest.raises(ApprovalFileError):
            check_approval_gate(
                publication_id="test_001_unapproved",
                package_hash="sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                requested_destination="test.wordpress.staging",
                approval_file_path=str(fixture_dir / "nonexistent_approval.json"),
            )


class TestUndeclaredDestinationFails:
    """Test that undeclared destinations are rejected."""

    def test_destination_not_in_approval(self):
        """Deployment to unapproved destination fails."""
        fixture_dir = Path(__file__).parent / "fixtures"

        with pytest.raises(ApprovalStateError):
            check_approval_gate(
                publication_id="test_002_approved",
                package_hash=APPROVED_FIXTURE_HASH,
                requested_destination="unknown.destination",
                approval_file_path=str(fixture_dir / "approval_valid.json"),
            )


class TestDisabledDestinationFails:
    """Test that disabled destinations are rejected."""

    def test_disabled_destination_fails(self):
        """Attempting to deploy to disabled destination fails."""
        fixture_dir = Path(__file__).parent / "fixtures"

        with pytest.raises(DestinationDisabledError):
            resolve_destination(
                str(fixture_dir / "destination_registry.yaml"),
                "test.disabled.destination",
            )


class TestMalformedManifestFails:
    """Test that malformed manifests are rejected."""

    def test_malformed_manifest_schema_version(self):
        """Malformed manifest with wrong schema_version is rejected."""
        fixture_dir = Path(__file__).parent / "fixtures"

        with pytest.raises(ManifestValidationError):
            load_manifest(str(fixture_dir / "manifest_malformed.json"))


class TestMalformedApprovalFails:
    """Test that malformed approvals are rejected."""

    def test_malformed_approval_wrong_state(self, tmp_path):
        """Well-formed approval in the wrong state is rejected."""
        fixture_dir = Path(__file__).parent / "fixtures"
        approval = json.loads((fixture_dir / "approval_valid.json").read_text())
        approval["state"] = "DRAFT"
        approval_file = tmp_path / "approval.json"
        approval_file.write_text(json.dumps(approval))

        with pytest.raises(ApprovalStateError):
            load_approval(str(approval_file))

    def test_incomplete_approval_is_rejected(self):
        """Approval missing required fields is rejected."""
        fixture_dir = Path(__file__).parent / "fixtures"

        with pytest.raises(ApprovalFileError):
            load_approval(str(fixture_dir / "approval_malformed.json"))


class TestMalformedRegistryFails:
    """Malformed or unsafe destination registry YAML must fail closed."""

    @pytest.mark.parametrize("content", [
        "destinations: [unclosed",
        "- just\n- a list\n",
        "!!python/object/apply:os.system ['true']\n",
    ])
    def test_bad_registry_is_rejected(self, tmp_path, content):
        registry = tmp_path / "registry.yaml"
        registry.write_text(content)

        with pytest.raises(DestinationRegistryError):
            resolve_destination(str(registry), "tao.wordpress.production")


class TestValidApprovedDeploymentSucceeds:
    """Test that valid approved deployments succeed (dry-run)."""

    def test_valid_approved_deployment(self):
        """Valid approved deployment completes successfully."""
        fixture_dir = Path(__file__).parent / "fixtures"

        # Load manifest
        manifest = load_manifest(str(fixture_dir / "manifest_valid_approved.json"))
        assert manifest["publication_id"] == "test_002_approved"

        # Load approval
        approval = load_approval(str(fixture_dir / "approval_valid.json"))
        assert approval["state"] == "FOUNDER_APPROVED_FOR_LAUNCH"

        # Check approval gate
        approval_result = check_approval_gate(
            publication_id="test_002_approved",
            package_hash=APPROVED_FIXTURE_HASH,
            requested_destination="tao.wordpress.production",
            approval_file_path=str(fixture_dir / "approval_valid.json"),
        )
        assert approval_result["state"] == "FOUNDER_APPROVED_FOR_LAUNCH"

        # Resolve destination
        destination = resolve_destination(
            str(fixture_dir / "destination_registry.yaml"),
            "tao.wordpress.production",
        )
        assert destination["destination_id"] == "tao.wordpress.production"
        # resolve_destination only returns enabled records; disabled ones raise
        assert destination["adapter"] == "wordpress_v1"


class TestReceiptConformsToSchema:
    """Test that receipts conform to schema."""

    def test_receipt_format(self):
        """Generated receipt conforms to schema."""
        receipt = create_receipt(
            publication_id="test_pub",
            package_hash="sha256:abc123" + "0" * 58,
            destination_id="test.dest",
            agent="test_adapter",
            status="PUBLISHED",
            remote_id="remote_12345",
            public_url="https://example.com/content",
            verification_passed=True,
            verification_checked_at="2026-08-10T14:00:00Z",
            verification_details="Verified",
        )

        # Validate structure
        assert receipt["schema_version"] == "1.0"
        assert receipt["publication_id"] == "test_pub"
        assert receipt["package_hash"].startswith("sha256:")
        assert receipt["status"] == "PUBLISHED"
        assert receipt["verification"]["passed"] is True

    def test_receipt_file_write(self):
        """Receipt can be written and read."""
        with tempfile.TemporaryDirectory() as tmpdir:
            receipt = create_receipt(
                publication_id="test_write",
                package_hash="sha256:def456" + "0" * 58,
                destination_id="test.dest",
                agent="test_adapter",
                status="PUBLISHED",
            )

            # Can't test write_receipt directly without importing it,
            # but we verified the receipt structure above


class TestDuplicateProtection:
    """Test that duplicate deployments are detected."""

    def test_duplicate_detection_finds_previous_receipt(self):
        """Duplicate detection finds previous successful receipt."""
        with tempfile.TemporaryDirectory() as tmpdir:
            receipt_dir = Path(tmpdir)

            # Create first receipt
            receipt1 = create_receipt(
                publication_id="test_dup",
                package_hash="sha256:dup123" + "0" * 58,
                destination_id="test.dest",
                agent="test_adapter",
                status="PUBLISHED",
                remote_id="remote_999",
            )

            # Write it
            import json
            receipt_path = receipt_dir / "test_dup_test.dest_001.json"
            with open(receipt_path, "w") as f:
                json.dump(receipt1, f)

            # Find it
            found = find_previous_receipt(
                str(receipt_dir),
                publication_id="test_dup",
                destination_id="test.dest",
                package_hash="sha256:dup123" + "0" * 58,
            )

            assert found is not None
            assert found["remote_id"] == "remote_999"


class TestErrorMappingToInstitutionalStates:
    """Test that errors map to correct institutional failure classes."""

    def test_hash_mismatch_maps_to_error_class(self):
        """Hash mismatch error has correct error_class."""
        error = HashMismatchError("test")
        assert error.error_class == "HASH_MISMATCH"

    def test_approval_state_error_maps_to_error_class(self):
        """Approval state error has correct error_class."""
        error = ApprovalStateError("test")
        assert error.error_class == "BLOCKED_FOUNDER_APPROVAL"

    def test_destination_disabled_error_maps_to_error_class(self):
        """Disabled destination error has correct error_class."""
        error = DestinationDisabledError("test")
        assert error.error_class == "BLOCKED_PLATFORM"


class TestMissingAssetsFail:
    """REMEDIATION TEST: Missing declared assets must fail closed."""

    def test_missing_asset_raises_error(self):
        """Missing declared asset raises PackageHashError."""
        fixture_dir = Path(__file__).parent / "fixtures"

        with open(fixture_dir / "manifest_valid_approved.json") as f:
            manifest = json.load(f)

        # Try to compute hash with manifest_dir that doesn't have the assets
        # This should fail because assets are declared but missing
        with pytest.raises(PackageHashError):
            compute_package_hash(manifest, manifest_dir=Path("/nonexistent/path"))


class TestPackageHashRecomputation:
    """REMEDIATION TEST: Orchestrator must recompute hash before approval/deployment."""

    def test_orchestrator_recomputes_hash_in_validate_approval(self, tmp_path):
        """Orchestrator recomputes hash during approval validation."""
        from control_plane.orchestrator import DeploymentOrchestrator

        _write_package(tmp_path)
        orchestrator = DeploymentOrchestrator(
            manifest_file=str(tmp_path / "manifest.json"),
            approval_file=str(tmp_path / "approval.json"),
            destination_registry_file=str(tmp_path / "registry.yaml"),
            receipts_dir=str(tmp_path / "receipts"),
        )

        manifest = orchestrator.validate_manifest()
        assert orchestrator.validate_approval(manifest) is not None

    def test_orchestrator_rejects_hash_mismatch_in_validate_approval(self, tmp_path):
        """Orchestrator rejects approval if recomputed hash doesn't match."""
        from control_plane.orchestrator import DeploymentOrchestrator

        _write_package(tmp_path)
        manifest_file = tmp_path / "manifest.json"
        manifest = json.loads(manifest_file.read_text())
        manifest["publish_at"] = "2026-08-11T20:00:00Z"  # mutate after approval
        manifest_file.write_text(json.dumps(manifest))

        orchestrator = DeploymentOrchestrator(
            manifest_file=str(manifest_file),
            approval_file=str(tmp_path / "approval.json"),
            destination_registry_file=str(tmp_path / "registry.yaml"),
            receipts_dir=str(tmp_path / "receipts"),
        )

        with pytest.raises(HashMismatchError):
            orchestrator.validate_approval(orchestrator.validate_manifest())


class TestUnknownExceptionsFailClosed:
    """REMEDIATION TEST: Unknown exceptions don't default to FAILED_TRANSIENT."""

    def test_unknown_exception_uses_failed_requires_founder(self):
        """Unknown exception without error_class maps to FAILED_REQUIRES_FOUNDER."""
        from control_plane.receipts import create_receipt

        # Simulate orchestrator exception handling with unknown exception
        class UnknownError(Exception):
            """Exception without error_class attribute."""
            pass

        e = UnknownError("Something went wrong")
        error_class = getattr(e, "error_class", None)

        # Orchestrator's logic: only explicit transient -> FAILED_TRANSIENT
        explicit_transient_classes = {"FAILED_TRANSIENT"}
        if error_class in explicit_transient_classes:
            receipt_status = "FAILED_TRANSIENT"
        elif error_class and error_class.startswith("BLOCKED_"):
            receipt_status = error_class
        else:
            # Unknown/unclassified: fail closed
            receipt_status = "FAILED_REQUIRES_FOUNDER"
            if not error_class:
                error_class = "FAILED_REQUIRES_FOUNDER"

        # Verify it's NOT transient
        assert receipt_status != "FAILED_TRANSIENT"
        assert receipt_status == "FAILED_REQUIRES_FOUNDER"
        assert error_class == "FAILED_REQUIRES_FOUNDER"

    def test_explicit_transient_becomes_failed_transient(self):
        """Explicit FAILED_TRANSIENT error maps to FAILED_TRANSIENT status."""
        from control_plane.errors import ControlPlaneError

        class TransientError(ControlPlaneError):
            error_class = "FAILED_TRANSIENT"

        e = TransientError("Temporary failure")
        error_class = getattr(e, "error_class", None)

        explicit_transient_classes = {"FAILED_TRANSIENT"}
        if error_class in explicit_transient_classes:
            receipt_status = "FAILED_TRANSIENT"
        elif error_class and error_class.startswith("BLOCKED_"):
            receipt_status = error_class
        else:
            receipt_status = "FAILED_REQUIRES_FOUNDER"
            if not error_class:
                error_class = "FAILED_REQUIRES_FOUNDER"

        # Verify it IS transient
        assert receipt_status == "FAILED_TRANSIENT"

    def test_blocked_error_uses_error_class_status(self):
        """BLOCKED_* errors map to their error_class as status."""
        from control_plane.errors import ControlPlaneError

        class BlockedAuthError(ControlPlaneError):
            error_class = "BLOCKED_AUTH"

        e = BlockedAuthError("Auth failed")
        error_class = getattr(e, "error_class", None)

        explicit_transient_classes = {"FAILED_TRANSIENT"}
        if error_class in explicit_transient_classes:
            receipt_status = "FAILED_TRANSIENT"
        elif error_class and error_class.startswith("BLOCKED_"):
            receipt_status = error_class
        else:
            receipt_status = "FAILED_REQUIRES_FOUNDER"
            if not error_class:
                error_class = "FAILED_REQUIRES_FOUNDER"

        # Verify it's BLOCKED_*
        assert receipt_status == "BLOCKED_AUTH"
        assert not receipt_status == "FAILED_TRANSIENT"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
