"""Versioned email HMAC keyring primitives for shared identity resolution.

This module is deliberately separate from the existing merchant HMAC helper.
It validates explicitly configured key IDs and never logs or includes key
material in errors or object representations. Key rotation requires a coordinated
future migration of merchant registration and every shared identity writer; this
component does not enable rotation or change merchant authentication.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import json
import re
from types import MappingProxyType
from typing import Mapping, Protocol, Sequence

from pydantic import SecretStr

from app.core.config import Settings


_KEY_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
# Vendor-neutral immutable-reference format: <secret-name>@<numeric-version>,
# a 32-hex version ID, or a UUID version ID. The secret manager must guarantee
# that a referenced version is immutable; syntax alone cannot prove that fact.
_VERSION_REFERENCE_PATTERN = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._/-]{0,127})@"
    r"(?P<version>[0-9]+|[0-9a-fA-F]{32}|"
    r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})$"
)


class EmailHmacKeyringConfigurationError(RuntimeError):
    """Raised when required email identity keyring configuration is invalid."""


class SecretVersionProvider(Protocol):
    """Vendor-neutral interface for resolving a pinned immutable secret version."""

    def resolve(self, immutable_reference: str) -> SecretStr | None:
        """Return the referenced secret as a SecretStr, or None if unavailable."""


@dataclass(frozen=True)
class EmailHmacKeyringManifest:
    """Deployment-owned expected keyring metadata, separate from local settings."""

    revision: str
    active_key_id: str
    accepted_key_ids: tuple[str, ...]
    version_references: Mapping[str, str]


class EmailHmacKeyringManifestProvider(Protocol):
    """Vendor-neutral source of the independently managed deployment manifest."""

    def get_manifest(self) -> EmailHmacKeyringManifest | None:
        """Return the authoritative deployment manifest, or None if unavailable."""


@dataclass(frozen=True)
class EmailHmacCandidate:
    """A keyed digest candidate; digest is hidden from repr by design."""

    key_id: str
    digest: str = field(repr=False)


@dataclass(frozen=True)
class EmailHmacKeyring:
    """Validated immutable keyring for generating email digest candidates."""

    revision: str
    active_key_id: str
    accepted_key_ids: tuple[str, ...]
    secret_version_references: Mapping[str, str] = field(repr=False, compare=False)
    _keys: Mapping[str, bytes] = field(repr=False, compare=False)

    def candidates(self, email: str) -> tuple[EmailHmacCandidate, ...]:
        """Return one HMAC-SHA256 candidate for every accepted key version."""
        normalized = normalize_email(email).encode("utf-8")
        return tuple(
            EmailHmacCandidate(
                key_id=key_id,
                digest=hmac.new(
                    self._keys[key_id], normalized, hashlib.sha256
                ).hexdigest(),
            )
            for key_id in self.accepted_key_ids
        )

    def active_digest(self, email: str) -> str:
        """Return the digest for the explicitly configured active key."""
        normalized = normalize_email(email).encode("utf-8")
        return hmac.new(
            self._keys[self.active_key_id], normalized, hashlib.sha256
        ).hexdigest()


def normalize_email(email: str) -> str:
    """Preserve the existing identity normalization exactly."""
    return email.strip().lower()


def _parse_key_ids(raw_ids: str | None) -> tuple[str, ...]:
    if raw_ids is None or not raw_ids.strip():
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring accepted key IDs are required."
        )

    parts = raw_ids.split(",")
    key_ids = tuple(part.strip() for part in parts)
    if any(
        not key_id or _KEY_ID_PATTERN.fullmatch(key_id) is None
        for key_id in key_ids
    ):
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring contains an invalid key ID."
        )
    if len(set(key_ids)) != len(key_ids):
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring contains duplicate key IDs."
        )
    return tuple(sorted(key_ids))


def _validate_version_references(
    references: object,
    accepted_key_ids: tuple[str, ...],
) -> Mapping[str, str]:
    if not isinstance(references, dict) or set(references) != set(accepted_key_ids):
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring requires one version reference per accepted key ID."
        )

    normalized: dict[str, str] = {}
    for key_id in accepted_key_ids:
        reference = references[key_id]
        if not isinstance(reference, str):
            raise EmailHmacKeyringConfigurationError(
                "Email identity keyring contains an invalid secret version reference."
            )
        reference = reference.strip()
        if _VERSION_REFERENCE_PATTERN.fullmatch(reference) is None:
            raise EmailHmacKeyringConfigurationError(
                "Email identity keyring contains a mutable or invalid secret version reference."
            )
        normalized[key_id] = reference

    if len(set(normalized.values())) != len(normalized):
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring secret version references must be unique."
        )
    return MappingProxyType(normalized)


def _parse_version_references(
    raw_references: str | None,
    accepted_key_ids: tuple[str, ...],
) -> Mapping[str, str]:
    if raw_references is None or not raw_references.strip():
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring secret version references are required."
        )
    try:
        parsed = json.loads(raw_references)
    except (json.JSONDecodeError, TypeError):
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring secret version references are invalid."
        ) from None
    return _validate_version_references(parsed, accepted_key_ids)


def build_email_hmac_keyring(
    settings: Settings,
    secret_version_provider: SecretVersionProvider,
) -> EmailHmacKeyring:
    """Resolve pinned versions and build a keyring without exposing key material.

    The provider must guarantee that each accepted immutable reference resolves
    to the same secret bytes for its lifetime. This module validates metadata and
    uses those resolved bytes; matching metadata alone does not prove byte equality.
    """
    active_key_id = settings.email_hmac_key_id
    if active_key_id is None or _KEY_ID_PATTERN.fullmatch(active_key_id) is None:
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring active key ID is missing or invalid."
        )

    accepted_key_ids = _parse_key_ids(settings.email_hmac_accepted_key_ids)
    if active_key_id not in accepted_key_ids:
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring active key ID is not accepted."
        )

    revision = settings.email_hmac_keyring_revision
    if revision is None or not revision.strip():
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring configuration revision is required."
        )

    keys: dict[str, bytes] = {}
    version_references = _parse_version_references(
        settings.email_hmac_keyring_version_refs,
        accepted_key_ids,
    )
    for key_id in accepted_key_ids:
        try:
            material = secret_version_provider.resolve(version_references[key_id])
        except Exception:
            raise EmailHmacKeyringConfigurationError(
                "Email identity keyring secret version is unavailable."
            ) from None
        if material is None:
            raise EmailHmacKeyringConfigurationError(
                "Email identity keyring secret version is unavailable."
            )
        try:
            material_value = material.get_secret_value()
            key_bytes = material_value.strip().encode("utf-8")
        except UnicodeEncodeError:
            raise EmailHmacKeyringConfigurationError(
                "Email identity keyring contains invalid key material."
            ) from None
        except Exception:
            raise EmailHmacKeyringConfigurationError(
                "Email identity keyring secret version is invalid."
            ) from None
        if not material_value.strip():
            raise EmailHmacKeyringConfigurationError(
                "Email identity keyring is missing required key material."
            )
        if len(key_bytes) < 32:
            raise EmailHmacKeyringConfigurationError(
                "Email identity keyring key material does not meet minimum strength."
            )
        keys[key_id] = key_bytes

    merchant_secret = settings.email_hmac_secret
    if merchant_secret is None:
        raise EmailHmacKeyringConfigurationError(
            "Merchant HMAC compatibility secret is required."
        )
    try:
        merchant_key = merchant_secret.get_secret_value().strip().encode("utf-8")
    except UnicodeEncodeError:
        raise EmailHmacKeyringConfigurationError(
            "Merchant HMAC compatibility configuration is invalid."
        ) from None
    if not merchant_key or not hmac.compare_digest(
        keys[active_key_id], merchant_key
    ):
        raise EmailHmacKeyringConfigurationError(
            "Active email identity key is incompatible with merchant HMAC configuration."
        )

    return EmailHmacKeyring(
        revision=revision.strip(),
        active_key_id=active_key_id,
        accepted_key_ids=accepted_key_ids,
        secret_version_references=version_references,
        _keys=MappingProxyType(keys),
    )


def validate_email_hmac_keyring_consistency(
    keyring: EmailHmacKeyring,
    *,
    expected_revision: str,
    expected_active_key_id: str,
    expected_accepted_key_ids: Sequence[str],
    expected_version_references: Mapping[str, str],
) -> None:
    """Compare local non-secret identity metadata with the deployment manifest."""
    if (
        not isinstance(expected_revision, str)
        or not expected_revision.strip()
        or not isinstance(expected_active_key_id, str)
    ):
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring deployment manifest is invalid."
        )
    try:
        expected_ids = _parse_key_ids(",".join(expected_accepted_key_ids))
        expected_references = _validate_version_references(
            dict(expected_version_references), expected_ids
        )
    except (TypeError, EmailHmacKeyringConfigurationError):
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring deployment manifest is invalid."
        ) from None

    if (
        not expected_revision.strip()
        or keyring.revision != expected_revision.strip()
        or keyring.active_key_id != expected_active_key_id
        or keyring.accepted_key_ids != expected_ids
        or dict(keyring.secret_version_references) != dict(expected_references)
    ):
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring configuration does not match the deployment manifest."
        )


def validate_email_hmac_keyring_startup(
    settings: Settings,
    secret_version_provider: SecretVersionProvider,
    manifest_provider: EmailHmacKeyringManifestProvider,
) -> EmailHmacKeyring:
    """Resolve the external manifest and validate local settings before readiness.

    The deployment must pin immutable secret-manager versions. Matching reference
    metadata proves matching key bytes only when the secret manager guarantees
    immutability for those references. The manifest is fetched from a provider,
    never synthesized from the settings being validated.
    """
    try:
        manifest = manifest_provider.get_manifest()
    except Exception:
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring deployment manifest is unavailable."
        ) from None
    if not isinstance(manifest, EmailHmacKeyringManifest):
        raise EmailHmacKeyringConfigurationError(
            "Email identity keyring deployment manifest is unavailable."
        )

    keyring = build_email_hmac_keyring(settings, secret_version_provider)
    validate_email_hmac_keyring_consistency(
        keyring,
        expected_revision=manifest.revision,
        expected_active_key_id=manifest.active_key_id,
        expected_accepted_key_ids=manifest.accepted_key_ids,
        expected_version_references=manifest.version_references,
    )
    return keyring
