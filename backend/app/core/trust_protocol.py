"""Pure local primitives for the signed identity trust protocol.

This module deliberately contains no provider integration, persistence, startup
wiring, or identity-creation authorization. Production trust roots must be
provided independently by deployment infrastructure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import base64
import binascii
import json
import re
from typing import Any, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import rfc8785


MANIFEST_DOMAIN = b"KhaaliNahi identity manifest v1\x00"
TRUST_BUNDLE_DOMAIN = b"KhaaliNahi identity trust bundle v1\x00"
MANIFEST_PROTOCOL = "khaalinahi.identity-creation-manifest.v1"
TRUST_BUNDLE_PROTOCOL = "khaalinahi.identity-trust-bundle.v1"
MAX_TRUST_BUNDLE_LIFETIME_SECONDS = 86_400
MAX_MANIFEST_LIFETIME_SECONDS = 86_400
MAX_CLOCK_SKEW_SECONDS = 300
_VERIFIED_BUNDLE_TOKEN = object()
_KEY_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$", re.ASCII)
_HEX_SHA256 = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
_VERSION_REF = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}@(?!latest$|current$)"
    r"(?:[0-9]+|[0-9a-fA-F]{32}|[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})$",
    re.ASCII | re.IGNORECASE,
)


class TrustProtocolError(ValueError):
    """Sanitized protocol validation failure with a stable machine code."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def validate_key_id(key_id: object) -> str:
    """Validate a case-sensitive ASCII key ID without normalization."""
    if not isinstance(key_id, str) or _KEY_ID.fullmatch(key_id) is None:
        raise TrustProtocolError("INVALID_KEY_ID")
    return key_id


def canonical_json(value: Mapping[str, Any]) -> bytes:
    """Return RFC 8785 JCS bytes; never fall back to approximate JSON rules."""
    if not isinstance(value, Mapping):
        raise TrustProtocolError("INVALID_PAYLOAD")
    try:
        rendered = rfc8785.dumps(dict(value))
    except (rfc8785.CanonicalizationError, TypeError, ValueError, OverflowError):
        raise TrustProtocolError("NON_CANONICAL_PAYLOAD") from None
    if not isinstance(rendered, bytes):
        raise TrustProtocolError("NON_CANONICAL_PAYLOAD")
    return rendered


def parse_json_object(raw: bytes) -> dict[str, Any]:
    """Parse UTF-8 JSON while rejecting duplicate keys and nonstandard numbers."""
    if not isinstance(raw, bytes):
        raise TrustProtocolError("INVALID_ENCODING")

    def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise TrustProtocolError("DUPLICATE_JSON_KEY")
            result[key] = value
        return result

    def reject_constant(_value: str) -> None:
        raise TrustProtocolError("INVALID_JSON_NUMBER")

    try:
        decoded = raw.decode("utf-8", errors="strict")
        value = json.loads(
            decoded,
            object_pairs_hook=unique_pairs,
            parse_constant=reject_constant,
        )
    except TrustProtocolError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        raise TrustProtocolError("INVALID_ENCODING") from None
    if not isinstance(value, dict):
        raise TrustProtocolError("INVALID_PAYLOAD")
    if canonical_json(value) != raw:
        raise TrustProtocolError("NON_CANONICAL_PAYLOAD")
    return value


def _decode_canonical_base64url(value: object, expected_length: int, code: str) -> bytes:
    if not isinstance(value, str) or not value or "=" in value:
        raise TrustProtocolError(code)
    if re.fullmatch(r"[A-Za-z0-9_-]+", value, re.ASCII) is None:
        raise TrustProtocolError(code)
    try:
        decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, ValueError):
        raise TrustProtocolError(code) from None
    canonical = base64.urlsafe_b64encode(decoded).rstrip(b"=").decode("ascii")
    if canonical != value or len(decoded) != expected_length:
        raise TrustProtocolError(code)
    return decoded


def encode_base64url(value: bytes) -> str:
    """Encode bytes in the protocol's unpadded canonical base64url form."""
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def manifest_signature_message(signing_key_id: str, payload: Mapping[str, Any]) -> bytes:
    """Build the exact approved Ed25519 signature message."""
    key_id = validate_key_id(signing_key_id)
    try:
        key_bytes = key_id.encode("ascii", errors="strict")
    except UnicodeEncodeError:
        raise TrustProtocolError("INVALID_KEY_ID") from None
    return MANIFEST_DOMAIN + key_bytes + b"\x00" + canonical_json(payload)


def _parse_utc(value: object, code: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise TrustProtocolError(code)
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        raise TrustProtocolError(code) from None
    if parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise TrustProtocolError(code)
    return parsed.astimezone(timezone.utc)


def _now_utc(now: datetime | None) -> datetime:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise TrustProtocolError("INVALID_VALIDATION_TIME")
    return current.astimezone(timezone.utc)


@dataclass(frozen=True)
class TrustedSigningKey:
    key_id: str
    public_key: bytes = field(repr=False)
    not_before: datetime
    not_after: datetime
    revoked_at: datetime | None = None


@dataclass(frozen=True)
class TrustRoot:
    """Out-of-band pinned root; callers must obtain it independently."""

    key_id: str
    public_key: bytes = field(repr=False)
    trust_domain: str
    not_before: datetime
    not_after: datetime
    revoked_at: datetime | None = None


@dataclass(frozen=True, init=False)
class TrustBundle:
    trust_domain: str
    revision: int
    keys: tuple[TrustedSigningKey, ...]
    issued_at: datetime
    expires_at: datetime
    _verified_token: object = field(repr=False, compare=False)

    def __init__(
        self,
        trust_domain: str,
        revision: int,
        keys: tuple[TrustedSigningKey, ...],
        issued_at: datetime,
        expires_at: datetime,
        *,
        _verified_token: object,
    ) -> None:
        if _verified_token is not _VERIFIED_BUNDLE_TOKEN:
            raise TrustProtocolError("TRUST_BUNDLE_NOT_VERIFIED")
        object.__setattr__(self, "trust_domain", trust_domain)
        object.__setattr__(self, "revision", revision)
        object.__setattr__(self, "keys", keys)
        object.__setattr__(self, "issued_at", issued_at)
        object.__setattr__(self, "expires_at", expires_at)
        object.__setattr__(self, "_verified_token", _verified_token)

    def key_by_id(self, key_id: str) -> TrustedSigningKey | None:
        return next((key for key in self.keys if key.key_id == key_id), None)


def _check_key_window(
    *, not_before: datetime, not_after: datetime, revoked_at: datetime | None, now: datetime
) -> None:
    if (
        not isinstance(not_before, datetime)
        or not isinstance(not_after, datetime)
        or not isinstance(now, datetime)
        or (revoked_at is not None and not isinstance(revoked_at, datetime))
    ):
        raise TrustProtocolError("INVALID_KEY_WINDOW")
    if not_before.tzinfo is None or not_after.tzinfo is None:
        raise TrustProtocolError("INVALID_KEY_WINDOW")
    if not_before >= not_after:
        raise TrustProtocolError("INVALID_KEY_WINDOW")
    if now < not_before.astimezone(timezone.utc):
        raise TrustProtocolError("KEY_NOT_YET_VALID")
    if now >= not_after.astimezone(timezone.utc):
        raise TrustProtocolError("KEY_EXPIRED")
    if revoked_at is not None:
        if revoked_at.tzinfo is None:
            raise TrustProtocolError("INVALID_KEY_WINDOW")
        if now >= revoked_at.astimezone(timezone.utc):
            raise TrustProtocolError("KEY_REVOKED")


def verify_ed25519_signature(
    *,
    public_key: bytes,
    signature_base64url: str,
    message: bytes,
) -> None:
    """Verify a canonical 64-byte Ed25519 signature using a raw 32-byte key."""
    if not isinstance(public_key, bytes) or len(public_key) != 32:
        raise TrustProtocolError("INVALID_PUBLIC_KEY")
    signature = _decode_canonical_base64url(
        signature_base64url, 64, "INVALID_SIGNATURE_ENCODING"
    )
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, message)
    except (InvalidSignature, ValueError):
        raise TrustProtocolError("SIGNATURE_INVALID") from None


def verify_manifest_signature(
    *,
    payload: Mapping[str, Any],
    signing_key_id: str,
    signature_base64url: str,
    trust_bundle: TrustBundle,
    expected_trust_domain: str,
    now: datetime | None = None,
) -> None:
    """Validate signer status/window and verify the exact manifest message."""
    current = _now_utc(now)
    _validate_trust_bundle_current(trust_bundle, current)
    if not isinstance(expected_trust_domain, str) or not expected_trust_domain:
        raise TrustProtocolError("EXPECTED_TRUST_CONTEXT_INVALID")
    if trust_bundle.trust_domain != expected_trust_domain:
        raise TrustProtocolError("TRUST_DOMAIN_MISMATCH")
    key_id = validate_key_id(signing_key_id)
    key = trust_bundle.key_by_id(key_id)
    if key is None:
        raise TrustProtocolError("SIGNING_KEY_UNKNOWN")
    _check_key_window(
        not_before=key.not_before,
        not_after=key.not_after,
        revoked_at=key.revoked_at,
        now=current,
    )
    verify_ed25519_signature(
        public_key=key.public_key,
        signature_base64url=signature_base64url,
        message=manifest_signature_message(key_id, payload),
    )


def _validate_trust_bundle_current(bundle: TrustBundle, now: datetime) -> None:
    """Recheck bundle expiry on every use, not only when it was retrieved."""
    if not isinstance(bundle, TrustBundle) or bundle._verified_token is not _VERIFIED_BUNDLE_TOKEN:
        raise TrustProtocolError("TRUST_BUNDLE_NOT_VERIFIED")
    if now >= bundle.expires_at:
        raise TrustProtocolError("TRUST_BUNDLE_STALE")


def _trust_bundle_message(signer_key_id: str, payload: Mapping[str, Any]) -> bytes:
    key_id = validate_key_id(signer_key_id)
    return TRUST_BUNDLE_DOMAIN + key_id.encode("ascii") + b"\x00" + canonical_json(payload)


def verify_root_authenticated_trust_bundle(
    *,
    payload: Mapping[str, Any],
    signer_key_id: str,
    signature_base64url: str,
    pinned_root: TrustRoot,
    now: datetime | None = None,
    max_bundle_lifetime_seconds: int = MAX_TRUST_BUNDLE_LIFETIME_SECONDS,
) -> TrustBundle:
    """Verify a root-signed bundle and reject duplicate key material/IDs."""
    current = _now_utc(now)
    if (
        type(max_bundle_lifetime_seconds) is not int
        or not 1 <= max_bundle_lifetime_seconds <= MAX_TRUST_BUNDLE_LIFETIME_SECONDS
    ):
        raise TrustProtocolError("TRUST_BUNDLE_POLICY_INVALID")
    if validate_key_id(signer_key_id) != validate_key_id(pinned_root.key_id):
        raise TrustProtocolError("TRUST_ROOT_ID_MISMATCH")
    _check_key_window(
        not_before=pinned_root.not_before,
        not_after=pinned_root.not_after,
        revoked_at=pinned_root.revoked_at,
        now=current,
    )
    verify_ed25519_signature(
        public_key=pinned_root.public_key,
        signature_base64url=signature_base64url,
        message=_trust_bundle_message(signer_key_id, payload),
    )

    required_bundle_fields = {
        "protocol", "trust_domain", "revision", "issued_at", "not_before", "expires_at", "keys"
    }
    if set(payload) != required_bundle_fields:
        raise TrustProtocolError("TRUST_BUNDLE_SCHEMA_INVALID")
    domain = payload.get("trust_domain")
    revision = payload.get("revision")
    entries = payload.get("keys")
    if (
        payload.get("protocol") != TRUST_BUNDLE_PROTOCOL
        or not isinstance(domain, str)
        or not domain
        or domain != pinned_root.trust_domain
        or isinstance(revision, bool)
        or not isinstance(revision, int)
        or revision < 1
        or not isinstance(entries, list)
    ):
        raise TrustProtocolError("TRUST_BUNDLE_SCHEMA_INVALID")
    issued_at = _parse_utc(payload["issued_at"], "TRUST_BUNDLE_TIME_INVALID")
    not_before_bundle = _parse_utc(payload["not_before"], "TRUST_BUNDLE_TIME_INVALID")
    expires_at = _parse_utc(payload["expires_at"], "TRUST_BUNDLE_TIME_INVALID")
    if issued_at > current or not_before_bundle > current or current >= expires_at:
        raise TrustProtocolError("TRUST_BUNDLE_STALE")
    if not (issued_at <= not_before_bundle < expires_at):
        raise TrustProtocolError("TRUST_BUNDLE_TIME_INVALID")
    if (expires_at - issued_at).total_seconds() > max_bundle_lifetime_seconds:
        raise TrustProtocolError("TRUST_BUNDLE_LIFETIME_EXCEEDED")

    keys: list[TrustedSigningKey] = []
    seen_ids: set[str] = set()
    seen_public: set[bytes] = {pinned_root.public_key}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {
            "key_id", "public_key", "not_before", "not_after", "revoked_at"
        }:
            raise TrustProtocolError("TRUST_BUNDLE_SCHEMA_INVALID")
        key_id = validate_key_id(entry["key_id"])
        public_key = _decode_canonical_base64url(
            entry["public_key"], 32, "INVALID_PUBLIC_KEY_ENCODING"
        )
        if key_id in seen_ids or public_key in seen_public:
            raise TrustProtocolError("TRUST_BUNDLE_DUPLICATE_KEY")
        seen_ids.add(key_id)
        seen_public.add(public_key)
        not_before = _parse_utc(entry["not_before"], "INVALID_KEY_WINDOW")
        not_after = _parse_utc(entry["not_after"], "INVALID_KEY_WINDOW")
        revoked_at = (
            None
            if entry["revoked_at"] is None
            else _parse_utc(entry["revoked_at"], "INVALID_KEY_WINDOW")
        )
        # Bundles must retain expired/revoked entries long enough to communicate
        # their status. Enforce structural window validity here; enforce current
        # validity/revocation when a specific key is selected for verification.
        if not_before >= not_after:
            raise TrustProtocolError("INVALID_KEY_WINDOW")
        if revoked_at is not None and revoked_at < not_before:
            raise TrustProtocolError("INVALID_KEY_WINDOW")
        keys.append(
            TrustedSigningKey(
                key_id=key_id,
                public_key=public_key,
                not_before=not_before,
                not_after=not_after,
                revoked_at=revoked_at,
            )
        )
    if not keys:
        raise TrustProtocolError("TRUST_BUNDLE_EMPTY")
    return TrustBundle(
        domain,
        revision,
        tuple(sorted(keys, key=lambda item: item.key_id)),
        issued_at,
        expires_at,
        _verified_token=_VERIFIED_BUNDLE_TOKEN,
    )


def validate_manifest_claims(
    payload: Mapping[str, Any],
    *,
    expected_audience: str,
    expected_issuer: str,
    expected_trust_domain: str,
    now: datetime | None = None,
    max_lifetime_seconds: int = MAX_MANIFEST_LIFETIME_SECONDS,
    clock_skew_seconds: int = 30,
) -> None:
    """Validate required manifest claims without authorizing identity creation."""
    required = {
        "protocol", "issuer", "audience", "trust_domain", "revision", "issued_at", "not_before",
        "expires_at", "keyring", "identity_creation_enabled", "inventory_attestation",
    }
    if set(payload) != required:
        raise TrustProtocolError("MANIFEST_SCHEMA_INVALID")
    if (
        payload.get("protocol") != MANIFEST_PROTOCOL
        or not isinstance(payload.get("issuer"), str)
        or not payload["issuer"]
        or isinstance(payload.get("revision"), bool)
        or not isinstance(payload.get("revision"), int)
        or payload["revision"] < 1
        or not isinstance(payload.get("identity_creation_enabled"), bool)
        or not isinstance(payload.get("keyring"), dict)
        or not isinstance(payload.get("inventory_attestation"), dict)
        or type(max_lifetime_seconds) is not int
        or not 1 <= max_lifetime_seconds <= MAX_MANIFEST_LIFETIME_SECONDS
        or type(clock_skew_seconds) is not int
        or not 0 <= clock_skew_seconds <= MAX_CLOCK_SKEW_SECONDS
    ):
        raise TrustProtocolError("MANIFEST_CLAIMS_INVALID")
    if (
        not isinstance(expected_audience, str) or not expected_audience
        or not isinstance(expected_issuer, str) or not expected_issuer
        or not isinstance(expected_trust_domain, str) or not expected_trust_domain
    ):
        raise TrustProtocolError("EXPECTED_TRUST_CONTEXT_INVALID")
    if payload.get("audience") != expected_audience:
        raise TrustProtocolError("MANIFEST_AUDIENCE_MISMATCH")
    if payload.get("issuer") != expected_issuer:
        raise TrustProtocolError("MANIFEST_ISSUER_MISMATCH")
    if payload.get("trust_domain") != expected_trust_domain:
        raise TrustProtocolError("TRUST_DOMAIN_MISMATCH")

    keyring = payload["keyring"]
    if set(keyring) != {
        "configuration_revision", "active_key_id", "accepted_key_ids", "secret_versions"
    }:
        raise TrustProtocolError("MANIFEST_KEYRING_INVALID")
    revision = keyring["configuration_revision"]
    active_id = keyring["active_key_id"]
    accepted = keyring["accepted_key_ids"]
    references = keyring["secret_versions"]
    if (
        not isinstance(revision, str)
        or not revision
        or not isinstance(accepted, list)
        or not accepted
        or not isinstance(references, dict)
        or not isinstance(active_id, str)
    ):
        raise TrustProtocolError("MANIFEST_KEYRING_INVALID")
    accepted_ids = [validate_key_id(item) for item in accepted]
    if len(set(accepted_ids)) != len(accepted_ids) or active_id not in accepted_ids:
        raise TrustProtocolError("MANIFEST_KEYRING_INVALID")
    if set(references) != set(accepted_ids):
        raise TrustProtocolError("MANIFEST_KEYRING_INVALID")
    for reference in references.values():
        if not isinstance(reference, str) or _VERSION_REF.fullmatch(reference) is None:
            raise TrustProtocolError("MANIFEST_KEYRING_INVALID")
    if len(set(references.values())) != len(references):
        raise TrustProtocolError("MANIFEST_KEYRING_INVALID")
    attestation = payload["inventory_attestation"]
    if set(attestation) != {"attestation_id", "digest"}:
        raise TrustProtocolError("MANIFEST_INVENTORY_REFERENCE_INVALID")
    if (
        not isinstance(attestation["attestation_id"], str)
        or not attestation["attestation_id"]
        or not isinstance(attestation["digest"], str)
        or _HEX_SHA256.fullmatch(attestation["digest"]) is None
    ):
        raise TrustProtocolError("MANIFEST_INVENTORY_REFERENCE_INVALID")
    current = _now_utc(now)
    issued = _parse_utc(payload["issued_at"], "MANIFEST_TIME_INVALID")
    not_before = _parse_utc(payload["not_before"], "MANIFEST_TIME_INVALID")
    expires = _parse_utc(payload["expires_at"], "MANIFEST_TIME_INVALID")
    if not (issued <= not_before < expires):
        raise TrustProtocolError("MANIFEST_TIME_INVALID")
    skew = clock_skew_seconds
    if issued.timestamp() > current.timestamp() + skew:
        raise TrustProtocolError("MANIFEST_NOT_YET_VALID")
    if not_before.timestamp() > current.timestamp() + skew:
        raise TrustProtocolError("MANIFEST_NOT_YET_VALID")
    if current >= expires:
        raise TrustProtocolError("MANIFEST_EXPIRED")
    if not_before > expires or expires <= issued:
        raise TrustProtocolError("MANIFEST_TIME_INVALID")
    if (expires - issued).total_seconds() > max_lifetime_seconds:
        raise TrustProtocolError("MANIFEST_LIFETIME_EXCEEDED")


def canonical_payload_digest(payload: Mapping[str, Any]) -> str:
    """Return the lower-case SHA-256 digest used by revision-floor contracts."""
    import hashlib

    return hashlib.sha256(canonical_json(payload)).hexdigest()


def validate_payload_digest(digest: object) -> str:
    if not isinstance(digest, str) or _HEX_SHA256.fullmatch(digest) is None:
        raise TrustProtocolError("INVALID_PAYLOAD_DIGEST")
    return digest
