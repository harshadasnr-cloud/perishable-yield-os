"""Caller-transaction shared User identity resolution.

This service is not integrated into registration routes and has no production
authorization validator. Identity creation is therefore unavailable in
application wiring. The gate accepts only a short-lived opaque capability; a
caller-supplied boolean cannot enable it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import re
import uuid

from sqlalchemy import select, text, tuple_
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identity_email import EmailHmacCandidate, EmailHmacKeyring, normalize_email
from app.core.config import Settings
from app.core.security import encrypt_email
from app.models import User, UserEmailAlias


_KEY_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_LOCK_DOMAIN = b"khaalinahi:identity-email-lock:v1\x00"


class IdentityResolverError(RuntimeError):
    """Base class for sanitized identity resolution failures."""


class IdentityCreationDisabled(IdentityResolverError):
    def __init__(self) -> None:
        super().__init__("Identity registration is temporarily unavailable.")


class IdentityLegacyUnresolved(IdentityResolverError):
    def __init__(self) -> None:
        super().__init__("Identity requires manual review.")


class IdentityConflict(IdentityResolverError):
    def __init__(self) -> None:
        super().__init__("Unable to resolve identity safely.")


class IdentityNotFound(IdentityResolverError):
    def __init__(self) -> None:
        super().__init__("Identity was not found.")


class IdentityTransactionRequired(IdentityResolverError):
    def __init__(self) -> None:
        super().__init__("An active caller-owned transaction is required.")


class IdentityResolverUnavailable(IdentityResolverError):
    def __init__(self) -> None:
        super().__init__("Identity resolution is temporarily unavailable.")


class IdentityInvalidInput(IdentityResolverError):
    def __init__(self) -> None:
        super().__init__("Identity input is invalid.")


class IdentityEncryptionUnavailable(IdentityResolverError):
    def __init__(self) -> None:
        super().__init__("Identity encryption is temporarily unavailable.")


class IdentityResolutionMode(str, Enum):
    LOOKUP = "lookup"
    CREATE = "create"


class IdentityMatchKind(str, Enum):
    CANONICAL = "canonical"
    ALIAS = "alias"
    CANONICAL_AND_ALIAS = "canonical_and_alias"
    CREATED = "created"


_VALIDATED_AUTHORIZATION_TOKEN = object()


@dataclass(frozen=True, init=False)
class IdentityCreationCapability:
    """Opaque, short-lived authorization minted only by a trusted validator.

    This in-process object is not a security boundary against arbitrary Python
    code. No production validator currently issues it, so production creation
    remains unavailable. The maximum lifetime implements the approved 60-second
    revocation bound; failed refresh means no new capability is issued.
    """

    manifest_revision: int
    expires_at: datetime
    _issuer_token: object = field(repr=False, compare=False)

    def __init__(
        self,
        manifest_revision: int,
        expires_at: datetime,
        *,
        _issuer_token: object,
    ) -> None:
        if _issuer_token is not _VALIDATED_AUTHORIZATION_TOKEN:
            raise TypeError("Identity creation capability must be issued by the trusted validator.")
        if type(manifest_revision) is not int or manifest_revision < 1:
            raise TypeError("Identity creation capability is invalid.")
        if expires_at.tzinfo is None or expires_at.utcoffset() is None:
            raise TypeError("Identity creation capability is invalid.")
        lifetime = (expires_at - datetime.now(timezone.utc)).total_seconds()
        if not 0 < lifetime <= 60:
            raise TypeError("Identity creation capability lifetime is invalid.")
        object.__setattr__(self, "manifest_revision", manifest_revision)
        object.__setattr__(self, "expires_at", expires_at.astimezone(timezone.utc))
        object.__setattr__(self, "_issuer_token", _issuer_token)

    def is_current(self, now: datetime | None = None) -> bool:
        current = now or datetime.now(timezone.utc)
        return (
            self._issuer_token is _VALIDATED_AUTHORIZATION_TOKEN
            and current.tzinfo is not None
            and current.utcoffset() is not None
            and current.astimezone(timezone.utc) < self.expires_at
        )


@dataclass(frozen=True, init=False)
class IdentityCreationGate:
    """Fail-closed gate requiring a validator-issued short-lived capability."""

    _capability: IdentityCreationCapability | None = field(repr=False)

    def __init__(self, capability: IdentityCreationCapability | None = None) -> None:
        if capability is not None and not isinstance(capability, IdentityCreationCapability):
            raise TypeError("Identity creation requires validator authorization.")
        object.__setattr__(self, "_capability", capability)

    @property
    def enabled(self) -> bool:
        return self._capability is not None and self._capability.is_current()


@dataclass(frozen=True)
class IdentityResolution:
    """Non-secret result. The User ID is hidden from accidental repr logging."""

    user_id: uuid.UUID = field(repr=False)
    created: bool
    match_kind: IdentityMatchKind
    aliases_created: int = 0


def identity_advisory_lock_key(key_id: str, digest: str) -> int:
    """Derive the approved signed PostgreSQL advisory lock key.

    Preimage: ASCII("khaalinahi:identity-email-lock:v1") + NUL + uint16_be of
    key-ID byte length + ASCII key ID + the 32 raw bytes represented by the
    lowercase 64-character HMAC hex digest. SHA-256's first eight bytes are
    interpreted as a signed big-endian integer. A collision only serializes
    unrelated requests; it never implies identity equality.
    """
    if not isinstance(key_id, str) or _KEY_ID_PATTERN.fullmatch(key_id) is None:
        raise IdentityConflict()
    if not isinstance(digest, str) or _DIGEST_PATTERN.fullmatch(digest) is None:
        raise IdentityConflict()

    key_id_bytes = key_id.encode("ascii")
    preimage = (
        _LOCK_DOMAIN
        + len(key_id_bytes).to_bytes(2, byteorder="big", signed=False)
        + key_id_bytes
        + bytes.fromhex(digest)
    )
    return int.from_bytes(
        hashlib.sha256(preimage).digest()[:8], byteorder="big", signed=True
    )


def identity_advisory_lock_keys(
    candidates: tuple[EmailHmacCandidate, ...],
) -> tuple[int, ...]:
    """Return deduplicated lock keys in globally deterministic order."""
    return tuple(
        sorted(
            {
                identity_advisory_lock_key(candidate.key_id, candidate.digest)
                for candidate in candidates
            }
        )
    )


def _has_active_transaction(session: AsyncSession) -> bool:
    transaction = session.in_transaction()
    return transaction is not None and transaction is not False


async def _acquire_candidate_locks(
    session: AsyncSession,
    candidates: tuple[EmailHmacCandidate, ...],
) -> None:
    for lock_key in identity_advisory_lock_keys(candidates):
        try:
            await session.execute(
                text("SELECT pg_advisory_xact_lock(:lock_key)"),
                {"lock_key": lock_key},
            )
        except DBAPIError:
            raise IdentityResolverUnavailable() from None


def _validate_user_provenance(
    user: User,
    candidates_by_key_id: dict[str, EmailHmacCandidate],
) -> None:
    key_id = user.email_hmac_key_id
    if key_id is None:
        raise IdentityLegacyUnresolved()
    canonical_candidate = candidates_by_key_id.get(key_id)
    if canonical_candidate is None or canonical_candidate.digest != user.email_hmac:
        raise IdentityConflict()


async def resolve_email_identity(
    session: AsyncSession,
    email: str,
    keyring: EmailHmacKeyring,
    *,
    mode: IdentityResolutionMode | str = IdentityResolutionMode.LOOKUP,
    creation_gate: IdentityCreationGate = IdentityCreationGate(),
    settings: Settings | None = None,
) -> IdentityResolution:
    """Resolve or create a User inside the caller's active transaction.

    Lookup mode is strictly read-only. Create mode checks the default-OFF gate
    before performing identity lookups. Neither mode commits or rolls back the
    caller's transaction. On an IntegrityError, the caller must roll back.
    """
    if not _has_active_transaction(session):
        raise IdentityTransactionRequired()

    try:
        resolved_mode = IdentityResolutionMode(mode)
    except (TypeError, ValueError):
        raise IdentityConflict() from None

    if resolved_mode is IdentityResolutionMode.CREATE and not creation_gate.enabled:
        raise IdentityCreationDisabled()

    if type(email) is not str:
        raise IdentityInvalidInput()
    try:
        normalized_email = normalize_email(email)
        normalized_email.encode("utf-8")
    except UnicodeError:
        raise IdentityInvalidInput() from None
    if not normalized_email:
        raise IdentityInvalidInput()

    try:
        candidates = keyring.candidates(normalized_email)
    except UnicodeError:
        raise IdentityInvalidInput() from None
    if not candidates:
        raise IdentityConflict()
    candidates_by_key_id = {candidate.key_id: candidate for candidate in candidates}

    await _acquire_candidate_locks(session, candidates)

    candidate_digests = tuple(dict.fromkeys(c.digest for c in candidates))
    try:
        canonical_result = await session.execute(
            select(User).where(User.email_hmac.in_(candidate_digests))
        )
    except DBAPIError:
        raise IdentityResolverUnavailable() from None
    try:
        canonical_users = list(canonical_result.scalars().all())
    except DBAPIError:
        raise IdentityResolverUnavailable() from None

    candidate_pairs = tuple((c.key_id, c.digest) for c in candidates)
    try:
        alias_result = await session.execute(
            select(UserEmailAlias, User)
            .outerjoin(User, User.id == UserEmailAlias.user_id)
            .where(tuple_(UserEmailAlias.key_id, UserEmailAlias.email_hmac).in_(candidate_pairs))
        )
    except DBAPIError:
        raise IdentityResolverUnavailable() from None
    try:
        alias_rows: list[tuple[UserEmailAlias, User | None]] = list(alias_result.all())
    except DBAPIError:
        raise IdentityResolverUnavailable() from None

    if any(owner is None for _, owner in alias_rows):
        raise IdentityConflict()

    canonical_ids = {user.id for user in canonical_users}
    alias_ids = {owner.id for _, owner in alias_rows if owner is not None}
    all_user_ids = canonical_ids | alias_ids
    if len(all_user_ids) > 1:
        raise IdentityConflict()

    users_by_id = {user.id: user for user in canonical_users}
    users_by_id.update(
        {owner.id: owner for _, owner in alias_rows if owner is not None}
    )
    if not users_by_id:
        if resolved_mode is IdentityResolutionMode.LOOKUP:
            raise IdentityNotFound()
        if not creation_gate.enabled:
            raise IdentityCreationDisabled()
        if settings is None:
            raise IdentityEncryptionUnavailable()
        return await _create_user_and_aliases(
            session,
            keyring,
            candidates,
            normalized_email,
            settings,
            creation_gate,
        )

    user = next(iter(users_by_id.values()))
    _validate_user_provenance(user, candidates_by_key_id)

    canonical_match = user.id in canonical_ids
    alias_match = user.id in alias_ids
    match_kind = (
        IdentityMatchKind.CANONICAL_AND_ALIAS
        if canonical_match and alias_match
        else IdentityMatchKind.CANONICAL
        if canonical_match
        else IdentityMatchKind.ALIAS
    )

    if resolved_mode is IdentityResolutionMode.LOOKUP:
        return IdentityResolution(user.id, False, match_kind)

    present_pairs = {
        (alias.key_id, alias.email_hmac) for alias, _ in alias_rows
    }
    missing_candidates = [
        candidate
        for candidate in candidates
        if (candidate.key_id, candidate.digest) not in present_pairs
    ]
    aliases = [
        UserEmailAlias(
            key_id=candidate.key_id,
            email_hmac=candidate.digest,
            user_id=user.id,
        )
        for candidate in missing_candidates
    ]
    if aliases:
        if not creation_gate.enabled:
            raise IdentityCreationDisabled()
        session.add_all(aliases)
        try:
            await session.flush(aliases)
        except IntegrityError:
            raise IdentityConflict() from None
        except DBAPIError:
            raise IdentityResolverUnavailable() from None

    return IdentityResolution(
        user.id,
        False,
        match_kind,
        aliases_created=len(aliases),
    )


async def _create_user_and_aliases(
    session: AsyncSession,
    keyring: EmailHmacKeyring,
    candidates: tuple[EmailHmacCandidate, ...],
    normalized_email: str,
    settings: Settings,
    creation_gate: IdentityCreationGate,
) -> IdentityResolution:
    active_candidate = next(
        (candidate for candidate in candidates if candidate.key_id == keyring.active_key_id),
        None,
    )
    if active_candidate is None:
        raise IdentityConflict()

    try:
        encrypted_email = encrypt_email(normalized_email, settings)
    except (RuntimeError, ValueError, UnicodeError, TypeError, OSError):
        raise IdentityEncryptionUnavailable() from None

    user = User(
        id=uuid.uuid4(),
        email_hmac=active_candidate.digest,
        email_hmac_key_id=active_candidate.key_id,
        email_encrypted=encrypted_email,
        is_active=True,
        is_ops_admin=False,
    )
    aliases = [
        UserEmailAlias(
            key_id=candidate.key_id,
            email_hmac=candidate.digest,
            user_id=user.id,
        )
        for candidate in candidates
    ]
    try:
        if not creation_gate.enabled:
            raise IdentityCreationDisabled()
        session.add_all([user, *aliases])
        await session.flush([user, *aliases])
    except IntegrityError:
        raise IdentityConflict() from None
    except DBAPIError:
        raise IdentityResolverUnavailable() from None

    return IdentityResolution(
        user.id,
        True,
        IdentityMatchKind.CREATED,
        aliases_created=len(candidates),
    )
