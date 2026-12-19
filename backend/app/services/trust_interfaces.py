"""Vendor-neutral contracts for trust and audit infrastructure.

These interfaces are contracts only. They are not production providers or a
database implementation, and their local fakes do not establish production
security guarantees.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Protocol
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.trust_protocol import TrustBundle


@dataclass(frozen=True)
class TrustBundleEnvelope:
    payload: dict[str, object]
    signer_key_id: str
    signature_base64url: str


class TrustBundleProvider(Protocol):
    """Retrieve an authenticated envelope; verification happens locally."""

    async def get_trust_bundle(self) -> TrustBundleEnvelope | None:
        """Return an envelope or None when unavailable; never synthesize trust."""


class RevisionFloorDecision(str, Enum):
    ADVANCED = "advanced"
    UNCHANGED = "unchanged"  # same revision and same canonical digest
    ROLLBACK = "rollback"
    EQUIVOCATION = "equivocation"  # same revision, different digest


@dataclass(frozen=True)
class RevisionFloorRequest:
    issuer: str
    audience: str
    revision: int
    payload_digest: str


@dataclass(frozen=True)
class RevisionFloorResult:
    decision: RevisionFloorDecision
    accepted_revision: int
    accepted_payload_digest: str


class RevisionFloorRepository(Protocol):
    """PostgreSQL-backed repository contract; implementation is not provided.

    ``compare_and_advance`` must serialize by issuer/audience and atomically
    enforce monotonic revision semantics. The caller owns the AsyncSession
    transaction. This method must not commit, roll back, start another
    transaction, or grant application roles the ability to lower/delete floors.
    A higher revision advances only after the caller has completed all
    signature, audience, time, keyring, and inventory validations.
    """

    async def compare_and_advance(
        self,
        session: AsyncSession,
        request: RevisionFloorRequest,
    ) -> RevisionFloorResult:
        """Atomically apply the approved CAS rules within the caller transaction."""
        ...


@dataclass(frozen=True)
class LegacyInventoryScope:
    environment: str
    database_identity: str
    schema_fingerprint: str
    snapshot_id: str
    policy_revision: str


@dataclass(frozen=True)
class LegacyInventoryReport:
    scope: LegacyInventoryScope
    snapshot_complete: bool
    examined_users: int
    resolved_users: int
    unresolved_provenance: int
    inaccessible_encrypted_emails: int
    ownership_conflicts: int
    ambiguous_ownership: int
    incomplete_or_failed: int

    @property
    def certifiable(self) -> bool:
        return (
            self.snapshot_complete
            and self.examined_users == self.resolved_users
            and min(
                self.examined_users,
                self.resolved_users,
                self.unresolved_provenance,
                self.inaccessible_encrypted_emails,
                self.ownership_conflicts,
                self.ambiguous_ownership,
                self.incomplete_or_failed,
            ) >= 0
            and self.unresolved_provenance == 0
            and self.inaccessible_encrypted_emails == 0
            and self.ownership_conflicts == 0
            and self.ambiguous_ownership == 0
            and self.incomplete_or_failed == 0
        )


class ReadOnlyLegacyIdentityAuditor(Protocol):
    """Read-only audit contract; output must contain aggregate counts only."""

    async def audit(
        self,
        session: AsyncSession,
        scope: LegacyInventoryScope,
    ) -> LegacyInventoryReport:
        """Inspect a caller-established consistent snapshot without writing."""
        ...


@dataclass(frozen=True)
class InventoryAttestationEnvelope:
    """Signed, privacy-preserving inventory certification from its authority."""

    payload: dict[str, object]
    signer_key_id: str
    signature_base64url: str


class InventoryAttestationProvider(Protocol):
    """Fetch attestations by opaque ID from an independently authenticated source."""

    async def get_attestation(self, attestation_id: uuid.UUID) -> InventoryAttestationEnvelope | None:
        """Return the signed aggregate attestation, never a user-level export."""
        ...


@dataclass(frozen=True)
class InventoryAttestationReference:
    attestation_id: uuid.UUID
    payload_digest: str
    expires_at: str


class InventoryAttestationVerifier(Protocol):
    """Verify certification before it can participate in any authorization.

    Implementations must verify the attestation signature with an independently
    authenticated inventory-authority trust root, require its canonical protocol
    and signer key to be valid and unrevoked, match the manifest digest and the
    complete environment/database/schema/snapshot/policy scope, reject expired
    or future-issued attestations, and require a completed fresh snapshot with
    zero unresolved provenance, inaccessible ciphertexts, ownership conflicts,
    ambiguous owners, and audit failures. The payload must contain aggregate
    counts only. No production implementation exists yet; absence or failure
    must deny identity authorization.
    """

    async def verify_and_validate(
        self,
        envelope: InventoryAttestationEnvelope,
        *,
        expected_scope: LegacyInventoryScope,
        manifest_reference: InventoryAttestationReference,
        now: datetime,
    ) -> InventoryAttestationReference:
        """Return a checked reference only after every requirement succeeds."""
        ...


class ValidatedTrustSnapshot(Protocol):
    """Read-only structural interface for already-verified trust snapshots."""

    @property
    def trust_bundle(self) -> TrustBundle: ...

    @property
    def inventory_attestation(self) -> InventoryAttestationReference: ...
