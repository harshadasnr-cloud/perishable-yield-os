"""Focused isolated tests for the Phase 1C.3.2 identity resolver."""

import hashlib
import base64
from datetime import datetime, timedelta, timezone
from types import MappingProxyType, SimpleNamespace
import uuid

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.config import Settings
from app.core.identity_email import EmailHmacKeyring
from app.models import User, UserEmailAlias
from app.services import identity_resolver as resolver


KEYS = {
    "key-a": b"synthetic-key-material-a-32-bytes!!",
    "key-b": b"synthetic-key-material-b-32-bytes!!",
}
EMAIL_ENCRYPTION_KEY = "ab" * 32


def make_creation_gate() -> resolver.IdentityCreationGate:
    """Construct a test-only capability without exposing a production issuer."""
    capability = object.__new__(resolver.IdentityCreationCapability)
    object.__setattr__(capability, "manifest_revision", 1)
    object.__setattr__(capability, "expires_at", datetime.now(timezone.utc) + timedelta(seconds=30))
    object.__setattr__(capability, "_issuer_token", resolver._VALIDATED_AUTHORIZATION_TOKEN)
    return resolver.IdentityCreationGate(capability=capability)


def make_settings(*, with_encryption_key: bool = True) -> Settings:
    return Settings(
        _env_file=None,
        email_encryption_key=(
            SecretStr(EMAIL_ENCRYPTION_KEY) if with_encryption_key else None
        ),
    )


def make_keyring() -> EmailHmacKeyring:
    return EmailHmacKeyring(
        revision="resolver-test-r1",
        active_key_id="key-b",
        accepted_key_ids=("key-a", "key-b"),
        secret_version_references=MappingProxyType({
            "key-a": "resolver/key@1",
            "key-b": "resolver/key@2",
        }),
        _keys=MappingProxyType(KEYS),
    )


class FakeStatement:
    def __init__(self, entities: tuple[object, ...]) -> None:
        self.entities = entities

    def where(self, *_args: object) -> "FakeStatement":
        return self

    def outerjoin(self, *_args: object) -> "FakeStatement":
        return self


class FakeText:
    def __init__(self, value: str) -> None:
        self.value = value


class FakeResult:
    def __init__(
        self,
        rows: list[object],
        *,
        scalar_error: Exception | None = None,
        all_error: Exception | None = None,
    ) -> None:
        self.rows = rows
        self.scalar_error = scalar_error
        self.all_error = all_error

    def scalars(self) -> "FakeResult":
        return self

    def all(self) -> list[object]:
        if self.scalar_error is not None:
            raise self.scalar_error
        if self.all_error is not None:
            raise self.all_error
        return self.rows


class FakeSession:
    def __init__(
        self,
        *,
        canonical: list[object] | None = None,
        aliases: list[tuple[object, object | None]] | None = None,
        active: bool = True,
        fail_flush_at: int | None = None,
        query_error: Exception | None = None,
        canonical_fetch_error: Exception | None = None,
        alias_fetch_error: Exception | None = None,
    ) -> None:
        self.canonical = canonical or []
        self.aliases = aliases or []
        self.active = active
        self.fail_flush_at = fail_flush_at
        self.query_error = query_error
        self.canonical_fetch_error = canonical_fetch_error
        self.alias_fetch_error = alias_fetch_error
        self.executed: list[tuple[object, object]] = []
        self.added: list[object] = []
        self.flushes: list[list[object] | None] = []
        self.commit_calls = 0
        self.rollback_calls = 0
        self._user_id = uuid.uuid4()

    def in_transaction(self) -> bool:
        return self.active

    async def execute(self, statement: object, params: object = None) -> FakeResult:
        self.executed.append((statement, params))
        if self.query_error is not None:
            raise self.query_error
        if isinstance(statement, FakeText):
            return FakeResult([])
        assert isinstance(statement, FakeStatement)
        if statement.entities == (User,):
            return FakeResult(self.canonical, scalar_error=self.canonical_fetch_error)
        assert statement.entities == (UserEmailAlias, User)
        return FakeResult(self.aliases, all_error=self.alias_fetch_error)

    def add(self, item: object) -> None:
        self.added.append(item)

    def add_all(self, items: list[object]) -> None:
        self.added.extend(items)

    async def flush(self, items: list[object] | None = None) -> None:
        self.flushes.append(items)
        if self.fail_flush_at == len(self.flushes):
            raise IntegrityError("synthetic", {}, Exception("constraint detail"))
        for item in items or []:
            if isinstance(item, User) and item.id is None:
                item.id = self._user_id

    async def commit(self) -> None:
        self.commit_calls += 1

    async def rollback(self) -> None:
        self.rollback_calls += 1
        self.added.clear()


@pytest.fixture(autouse=True)
def fake_sqlalchemy_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(resolver, "select", lambda *entities: FakeStatement(entities))
    monkeypatch.setattr(resolver, "text", FakeText)


def user_record(
    keyring: EmailHmacKeyring,
    *,
    email: str = "person@example.com",
    key_id: str | None = "key-b",
    digest: str | None = None,
    user_id: uuid.UUID | None = None,
) -> SimpleNamespace:
    active = keyring.active_digest(email)
    return SimpleNamespace(
        id=user_id or uuid.uuid4(),
        email_hmac=digest if digest is not None else active,
        email_hmac_key_id=key_id,
    )


def alias_record(key_id: str, digest: str, user_id: uuid.UUID) -> SimpleNamespace:
    return SimpleNamespace(key_id=key_id, email_hmac=digest, user_id=user_id)


def lock_params(session: FakeSession) -> list[int]:
    return [
        params["lock_key"]
        for statement, params in session.executed
        if isinstance(statement, FakeText)
    ]


def test_lock_derivation_matches_approved_byte_contract() -> None:
    digest = "0123456789abcdef" * 4
    key_id_bytes = b"key-a"
    preimage = (
        b"khaalinahi:identity-email-lock:v1\x00"
        + len(key_id_bytes).to_bytes(2, "big")
        + key_id_bytes
        + bytes.fromhex(digest)
    )
    expected = int.from_bytes(hashlib.sha256(preimage).digest()[:8], "big", signed=True)
    assert resolver.identity_advisory_lock_key("key-a", digest) == expected


def test_lock_keys_are_deduplicated_and_sorted() -> None:
    candidates = make_keyring().candidates(" Person@example.com ")
    keys = resolver.identity_advisory_lock_keys(candidates + candidates)
    expected = tuple(sorted({
        resolver.identity_advisory_lock_key(candidate.key_id, candidate.digest)
        for candidate in candidates
    }))
    assert keys == expected
    assert len(keys) == len(candidates)


@pytest.mark.asyncio
async def test_lock_collision_only_serializes_and_does_not_equate_identities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    keyring = make_keyring()
    session = FakeSession()
    monkeypatch.setattr(resolver, "identity_advisory_lock_key", lambda *_args: 17)

    with pytest.raises(resolver.IdentityNotFound):
        await resolver.resolve_email_identity(session, "person@example.com", keyring)

    assert lock_params(session) == [17]
    assert session.added == []


@pytest.mark.parametrize(
    "key_id,digest",
    [("Bad", "0" * 64), ("key-a", "not-a-digest"), ("key-a", "A" * 64)],
)
def test_lock_derivation_rejects_noncanonical_inputs(key_id: str, digest: str) -> None:
    with pytest.raises(resolver.IdentityConflict):
        resolver.identity_advisory_lock_key(key_id, digest)


@pytest.mark.asyncio
async def test_lookup_resolves_canonical_user_without_writes() -> None:
    keyring = make_keyring()
    user = user_record(keyring)
    session = FakeSession(canonical=[user])

    result = await resolver.resolve_email_identity(session, " PERSON@example.com ", keyring)

    assert result.user_id == user.id
    assert result.match_kind is resolver.IdentityMatchKind.CANONICAL
    assert result.created is False
    assert session.added == []
    assert session.flushes == []
    assert session.commit_calls == session.rollback_calls == 0
    assert lock_params(session) == sorted(lock_params(session))


@pytest.mark.asyncio
async def test_lookup_resolves_alias_owner_by_user_id() -> None:
    keyring = make_keyring()
    user = user_record(keyring)
    old_candidate = keyring.candidates("person@example.com")[0]
    alias = alias_record(old_candidate.key_id, old_candidate.digest, user.id)
    session = FakeSession(aliases=[(alias, user)])

    result = await resolver.resolve_email_identity(session, "person@example.com", keyring)

    assert result.user_id == user.id
    assert result.match_kind is resolver.IdentityMatchKind.ALIAS
    assert session.added == []


@pytest.mark.asyncio
async def test_lookup_reports_canonical_and_alias_match_for_same_user() -> None:
    keyring = make_keyring()
    user = user_record(keyring)
    candidate = keyring.candidates("person@example.com")[0]
    session = FakeSession(
        canonical=[user], aliases=[(alias_record(candidate.key_id, candidate.digest, user.id), user)]
    )

    result = await resolver.resolve_email_identity(session, "person@example.com", keyring)

    assert result.match_kind is resolver.IdentityMatchKind.CANONICAL_AND_ALIAS


@pytest.mark.asyncio
async def test_lookup_not_found_is_read_only() -> None:
    session = FakeSession()
    with pytest.raises(resolver.IdentityNotFound):
        await resolver.resolve_email_identity(session, "missing@example.com", make_keyring())
    assert session.added == []
    assert session.flushes == []


@pytest.mark.asyncio
async def test_lookup_never_creates_even_when_gate_is_enabled() -> None:
    session = FakeSession()
    with pytest.raises(resolver.IdentityNotFound):
        await resolver.resolve_email_identity(
            session,
            "missing@example.com",
            make_keyring(),
            mode="lookup",
            creation_gate=make_creation_gate(),
        )
    assert session.added == []


@pytest.mark.asyncio
async def test_creation_gate_defaults_off_and_is_checked_before_database_lookup() -> None:
    session = FakeSession()
    with pytest.raises(resolver.IdentityCreationDisabled):
        await resolver.resolve_email_identity(
            session,
            "person@example.com",
            make_keyring(),
            mode="create",
        )
    assert session.executed == []
    assert session.added == []


def test_creation_gate_rejects_caller_supplied_boolean() -> None:
    with pytest.raises(TypeError):
        resolver.IdentityCreationGate(enabled=True)
    with pytest.raises(TypeError):
        resolver.IdentityCreationCapability(
            1,
            datetime.now(timezone.utc) + timedelta(seconds=30),
            _issuer_token=object(),
        )


def test_creation_capability_expires_closed() -> None:
    expired = object.__new__(resolver.IdentityCreationCapability)
    object.__setattr__(expired, "manifest_revision", 1)
    object.__setattr__(expired, "expires_at", datetime.now(timezone.utc) - timedelta(seconds=1))
    object.__setattr__(expired, "_issuer_token", resolver._VALIDATED_AUTHORIZATION_TOKEN)
    assert resolver.IdentityCreationGate(capability=expired).enabled is False


@pytest.mark.asyncio
async def test_create_writes_user_and_all_aliases_without_committing() -> None:
    keyring = make_keyring()
    session = FakeSession()
    result = await resolver.resolve_email_identity(
        session,
        "person@example.com",
        keyring,
        mode="create",
        creation_gate=make_creation_gate(),
        settings=make_settings(),
    )

    users = [item for item in session.added if isinstance(item, User)]
    aliases = [item for item in session.added if isinstance(item, UserEmailAlias)]
    assert len(users) == 1
    assert len(aliases) == len(keyring.accepted_key_ids)
    assert users[0].email_hmac == keyring.active_digest("person@example.com")
    assert users[0].email_hmac_key_id == keyring.active_key_id
    assert users[0].email_encrypted != "person@example.com"
    envelope = base64.urlsafe_b64decode(users[0].email_encrypted.encode("ascii"))
    decrypted = AESGCM(bytes.fromhex(EMAIL_ENCRYPTION_KEY)).decrypt(
        envelope[:12], envelope[12:], None
    )
    assert decrypted == b"person@example.com"
    assert all(alias.user_id == users[0].id for alias in aliases)
    assert result.created is True
    assert result.aliases_created == len(aliases)
    assert session.commit_calls == session.rollback_calls == 0
    assert len(session.flushes) == 1


@pytest.mark.asyncio
async def test_create_adds_only_missing_aliases_without_canonical_promotion() -> None:
    keyring = make_keyring()
    user = user_record(keyring, key_id="key-a", digest=keyring.candidates("person@example.com")[0].digest)
    first = keyring.candidates("person@example.com")[0]
    session = FakeSession(
        canonical=[user], aliases=[(alias_record(first.key_id, first.digest, user.id), user)]
    )

    result = await resolver.resolve_email_identity(
        session,
        "person@example.com",
        keyring,
        mode="create",
        creation_gate=make_creation_gate(),
    )

    aliases = [item for item in session.added if isinstance(item, UserEmailAlias)]
    assert len(aliases) == 1
    assert aliases[0].key_id == "key-b"
    assert user.email_hmac_key_id == "key-a"
    assert result.created is False
    assert result.aliases_created == 1
    assert session.commit_calls == 0


@pytest.mark.asyncio
async def test_legacy_user_fails_closed_even_when_candidate_digest_matches() -> None:
    keyring = make_keyring()
    user = user_record(keyring, key_id=None)
    session = FakeSession(canonical=[user])
    for mode in ("lookup", "create"):
        with pytest.raises(resolver.IdentityLegacyUnresolved):
            await resolver.resolve_email_identity(
                session,
                "person@example.com",
                keyring,
                mode=mode,
                creation_gate=make_creation_gate(),
            )
    assert user.email_hmac_key_id is None
    assert session.added == []


@pytest.mark.asyncio
async def test_multiple_canonical_owners_fail_closed() -> None:
    keyring = make_keyring()
    candidates = keyring.candidates("person@example.com")
    users = [
        user_record(keyring, key_id=candidate.key_id, digest=candidate.digest)
        for candidate in candidates
    ]
    session = FakeSession(canonical=users)
    with pytest.raises(resolver.IdentityConflict):
        await resolver.resolve_email_identity(session, "person@example.com", keyring)


@pytest.mark.asyncio
async def test_canonical_and_alias_owners_disagree_fails_closed() -> None:
    keyring = make_keyring()
    canonical_user = user_record(keyring)
    candidate = keyring.candidates("person@example.com")[0]
    alias_owner = user_record(keyring, key_id="unknown-key", digest="f" * 64)
    session = FakeSession(
        canonical=[canonical_user],
        aliases=[(alias_record(candidate.key_id, candidate.digest, alias_owner.id), alias_owner)],
    )
    with pytest.raises(resolver.IdentityConflict):
        await resolver.resolve_email_identity(session, "person@example.com", keyring)


@pytest.mark.asyncio
async def test_orphan_alias_fails_closed() -> None:
    keyring = make_keyring()
    candidate = keyring.candidates("person@example.com")[0]
    session = FakeSession(aliases=[(alias_record(candidate.key_id, candidate.digest, uuid.uuid4()), None)])
    with pytest.raises(resolver.IdentityConflict):
        await resolver.resolve_email_identity(session, "person@example.com", keyring)


@pytest.mark.asyncio
async def test_alias_owner_with_inconsistent_canonical_provenance_fails_closed() -> None:
    keyring = make_keyring()
    user = user_record(keyring, key_id="key-a", digest="f" * 64)
    candidate = keyring.candidates("person@example.com")[0]
    session = FakeSession(aliases=[(alias_record(candidate.key_id, candidate.digest, user.id), user)])
    with pytest.raises(resolver.IdentityConflict):
        await resolver.resolve_email_identity(session, "person@example.com", keyring)


@pytest.mark.asyncio
async def test_no_active_transaction_is_rejected_without_database_calls() -> None:
    session = FakeSession(active=False)
    with pytest.raises(resolver.IdentityTransactionRequired):
        await resolver.resolve_email_identity(session, "person@example.com", make_keyring())
    assert session.executed == []


@pytest.mark.asyncio
async def test_database_error_is_sanitized() -> None:
    keyring = make_keyring()
    digest = keyring.active_digest("person@example.com")
    session = FakeSession(
        query_error=OperationalError(
            "SELECT with params",
            {"digest": digest},
            RuntimeError(f"driver detail {digest}"),
        )
    )

    with pytest.raises(resolver.IdentityResolverUnavailable) as error:
        await resolver.resolve_email_identity(session, "person@example.com", keyring)

    assert digest not in str(error.value)
    assert session.added == []


@pytest.mark.parametrize("failed_fetch", ["canonical", "alias"])
@pytest.mark.asyncio
async def test_result_materialization_database_errors_are_sanitized(
    failed_fetch: str,
) -> None:
    keyring = make_keyring()
    digest = keyring.active_digest("person@example.com")
    driver_error = OperationalError(
        "SELECT with params",
        {"digest": digest},
        RuntimeError(f"driver detail {digest}"),
    )
    session = FakeSession(
        canonical_fetch_error=driver_error if failed_fetch == "canonical" else None,
        alias_fetch_error=driver_error if failed_fetch == "alias" else None,
    )

    with pytest.raises(resolver.IdentityResolverUnavailable) as error:
        await resolver.resolve_email_identity(session, "person@example.com", keyring)

    assert digest not in str(error.value)
    assert "driver detail" not in str(error.value)
    assert session.added == []


@pytest.mark.parametrize("email", ["\ud800@example.com", None])
@pytest.mark.asyncio
async def test_malformed_email_is_rejected_without_echoing_input(email: object) -> None:
    session = FakeSession()
    with pytest.raises(resolver.IdentityInvalidInput) as error:
        await resolver.resolve_email_identity(session, email, make_keyring())  # type: ignore[arg-type]

    assert "example.com" not in str(error.value)
    assert session.executed == []
    assert session.added == []


@pytest.mark.asyncio
async def test_creation_fails_safely_when_trusted_encryption_is_unavailable() -> None:
    session = FakeSession()
    with pytest.raises(resolver.IdentityEncryptionUnavailable):
        await resolver.resolve_email_identity(
            session,
            "person@example.com",
            make_keyring(),
            mode="create",
            creation_gate=make_creation_gate(),
            settings=make_settings(with_encryption_key=False),
        )
    assert session.added == []


@pytest.mark.asyncio
async def test_integrity_error_is_sanitized_and_left_for_caller_rollback() -> None:
    session = FakeSession(fail_flush_at=1)
    with pytest.raises(resolver.IdentityConflict) as error:
        await resolver.resolve_email_identity(
            session,
            "person@example.com",
            make_keyring(),
            mode="create",
            creation_gate=make_creation_gate(),
            settings=make_settings(),
        )
    assert "constraint detail" not in str(error.value)
    assert session.commit_calls == 0
    assert session.rollback_calls == 0
    assert any(isinstance(item, User) for item in session.added)
    assert any(isinstance(item, UserEmailAlias) for item in session.added)
    await session.rollback()
    assert session.rollback_calls == 1
    assert session.added == []

