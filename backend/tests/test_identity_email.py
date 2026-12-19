"""Unit tests for the versioned email identity HMAC keyring."""

import hashlib
import hmac
import json
import logging

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.identity_email import (
    EmailHmacKeyringConfigurationError,
    EmailHmacKeyringManifest,
    build_email_hmac_keyring,
    normalize_email,
    validate_email_hmac_keyring_consistency,
    validate_email_hmac_keyring_startup,
)
from app.core.security import email_hmac


KEY_A = "synthetic-test-key-a-not-for-production"
KEY_B = "synthetic-test-key-b-not-for-production"
VERSION_REFS = {
    "key-a": "identity/email-hmac@101",
    "key-b": "identity/email-hmac@202",
}


class SyntheticManifestProvider:
    def __init__(self, manifest: EmailHmacKeyringManifest | None = None) -> None:
        self.manifest = manifest or EmailHmacKeyringManifest(
            revision="test-keyring-r1",
            active_key_id="key-b",
            accepted_key_ids=("key-a", "key-b"),
            version_references=VERSION_REFS,
        )

    def get_manifest(self) -> EmailHmacKeyringManifest | None:
        return self.manifest


class SyntheticSecretVersionProvider:
    """Synthetic test secrets resolved by immutable version reference."""

    def __init__(self, values: dict[str, str] | None = None) -> None:
        configured = values or {
            VERSION_REFS["key-a"]: KEY_A,
            VERSION_REFS["key-b"]: KEY_B,
        }
        self._values = {
            reference: SecretStr(value)
            for reference, value in configured.items()
        }

    def resolve(self, immutable_reference: str) -> SecretStr | None:
        return self._values.get(immutable_reference)


def make_settings(
    *,
    active_id: str | None = "key-b",
    accepted_ids: str | None = "key-a,key-b",
    revision: str | None = "test-keyring-r1",
    version_references: str | None = None,
    merchant_secret: str | None = KEY_B,
) -> Settings:
    return Settings(
        _env_file=None,
        email_hmac_key_id=active_id,
        email_hmac_accepted_key_ids=accepted_ids,
        email_hmac_keyring_revision=revision,
        email_hmac_keyring_version_refs=(
            json.dumps(VERSION_REFS)
            if version_references is None
            else version_references
        ),
        email_hmac_secret=(
            SecretStr(merchant_secret) if merchant_secret is not None else None
        ),
    )


def build_keyring(
    settings: Settings | None = None,
    provider: SyntheticSecretVersionProvider | None = None,
):
    return build_email_hmac_keyring(
        settings or make_settings(), provider or SyntheticSecretVersionProvider()
    )


def test_email_normalization_preserves_existing_behavior() -> None:
    assert normalize_email(
        "  Mixed.Case+tag@Example.COM  "
    ) == "mixed.case+tag@example.com"


def test_same_email_and_key_produce_same_digest() -> None:
    keyring = build_keyring()
    first = keyring.candidates(" Person@Example.com ")
    second = keyring.candidates("person@example.com")

    assert first == second


def test_candidates_match_independent_hmacs_for_all_accepted_ids() -> None:
    keyring = build_keyring()
    candidates = {
        candidate.key_id: candidate.digest
        for candidate in keyring.candidates(" USER@example.com ")
    }

    assert set(candidates) == {"key-a", "key-b"}
    assert candidates["key-a"] == hmac.new(
        KEY_A.encode(), b"user@example.com", hashlib.sha256
    ).hexdigest()
    assert candidates["key-b"] == hmac.new(
        KEY_B.encode(), b"user@example.com", hashlib.sha256
    ).hexdigest()
    assert candidates["key-a"] != candidates["key-b"]


def test_missing_key_material_fails_closed_without_echoing_secret(caplog) -> None:
    secret = "synthetic-secret-must-not-appear"
    settings = make_settings()
    provider = SyntheticSecretVersionProvider(
        {VERSION_REFS["key-a"]: KEY_A, VERSION_REFS["key-b"]: "   "}
    )

    with caplog.at_level(logging.DEBUG), pytest.raises(
        EmailHmacKeyringConfigurationError
    ) as error:
        build_email_hmac_keyring(settings, provider)

    assert secret not in str(error.value)
    assert KEY_A not in str(error.value)
    assert KEY_B not in str(error.value)
    assert KEY_A not in caplog.text
    assert KEY_B not in caplog.text


def test_missing_accepted_key_material_fails_closed() -> None:
    settings = make_settings()
    provider = SyntheticSecretVersionProvider({VERSION_REFS["key-a"]: KEY_A})
    with pytest.raises(EmailHmacKeyringConfigurationError, match="unavailable"):
        build_email_hmac_keyring(settings, provider)


def test_missing_version_references_fail_closed() -> None:
    settings = make_settings(version_references="")
    with pytest.raises(EmailHmacKeyringConfigurationError, match="version references"):
        build_email_hmac_keyring(settings, SyntheticSecretVersionProvider())


def test_missing_version_reference_for_an_accepted_id_fails_closed() -> None:
    settings = make_settings(version_references=json.dumps({"key-a": VERSION_REFS["key-a"]}))
    with pytest.raises(EmailHmacKeyringConfigurationError, match="one version reference"):
        build_email_hmac_keyring(settings, SyntheticSecretVersionProvider())


def test_version_references_must_be_unique() -> None:
    duplicate_refs = {"key-a": "identity/email-hmac@101", "key-b": "identity/email-hmac@101"}
    settings = make_settings(version_references=json.dumps(duplicate_refs))
    with pytest.raises(EmailHmacKeyringConfigurationError, match="must be unique"):
        build_email_hmac_keyring(settings, SyntheticSecretVersionProvider())


@pytest.mark.parametrize(
    "reference",
    ["identity/email-hmac@latest", "identity/email-hmac@current", "identity/email-hmac"],
)
def test_mutable_or_unversioned_references_fail_closed(reference: str) -> None:
    refs = {**VERSION_REFS, "key-a": reference}
    settings = make_settings(version_references=json.dumps(refs))
    with pytest.raises(EmailHmacKeyringConfigurationError, match="mutable or invalid"):
        build_email_hmac_keyring(settings, SyntheticSecretVersionProvider())


def test_unknown_active_key_id_fails_closed() -> None:
    settings = make_settings(active_id="unknown")
    with pytest.raises(EmailHmacKeyringConfigurationError, match="not accepted"):
        build_email_hmac_keyring(settings, SyntheticSecretVersionProvider())


@pytest.mark.parametrize(
    "accepted_ids",
    ["key-a,key-a", "key-a,", "Bad,key-a", "x" * 33],
)
def test_duplicate_or_invalid_key_ids_are_rejected(accepted_ids: str) -> None:
    settings = make_settings(active_id="key-a", accepted_ids=accepted_ids)
    with pytest.raises(EmailHmacKeyringConfigurationError):
        build_email_hmac_keyring(settings, SyntheticSecretVersionProvider())


def test_configuration_revision_mismatch_is_detected() -> None:
    keyring = build_keyring()
    with pytest.raises(EmailHmacKeyringConfigurationError, match="deployment manifest"):
        validate_email_hmac_keyring_consistency(
            keyring,
            expected_revision="test-keyring-r2",
            expected_active_key_id="key-b",
            expected_accepted_key_ids=("key-a", "key-b"),
            expected_version_references=VERSION_REFS,
        )


def test_accepted_key_set_mismatch_is_detected() -> None:
    keyring = build_keyring()
    with pytest.raises(EmailHmacKeyringConfigurationError, match="deployment manifest"):
        validate_email_hmac_keyring_consistency(
            keyring,
            expected_revision="test-keyring-r1",
            expected_active_key_id="key-b",
            expected_accepted_key_ids=("key-b",),
            expected_version_references=VERSION_REFS,
        )


def test_active_key_mismatch_is_detected() -> None:
    keyring = build_keyring()
    with pytest.raises(EmailHmacKeyringConfigurationError, match="deployment manifest"):
        validate_email_hmac_keyring_consistency(
            keyring,
            expected_revision="test-keyring-r1",
            expected_active_key_id="key-a",
            expected_accepted_key_ids=("key-a", "key-b"),
            expected_version_references=VERSION_REFS,
        )


def test_secret_version_reference_mismatch_is_detected() -> None:
    keyring = build_keyring()
    mismatched = {**VERSION_REFS, "key-b": "identity/email-hmac@203"}
    with pytest.raises(EmailHmacKeyringConfigurationError, match="deployment manifest"):
        validate_email_hmac_keyring_consistency(
            keyring,
            expected_revision="test-keyring-r1",
            expected_active_key_id="key-b",
            expected_accepted_key_ids=("key-a", "key-b"),
            expected_version_references=mismatched,
        )


def test_startup_validation_fails_before_readiness_on_manifest_mismatch() -> None:
    class WrongManifestProvider:
        def get_manifest(self) -> EmailHmacKeyringManifest:
            return EmailHmacKeyringManifest(
                revision="wrong-revision",
                active_key_id="key-b",
                accepted_key_ids=("key-a", "key-b"),
                version_references=VERSION_REFS,
            )

    with pytest.raises(EmailHmacKeyringConfigurationError, match="deployment manifest"):
        validate_email_hmac_keyring_startup(
            make_settings(),
            SyntheticSecretVersionProvider(),
            WrongManifestProvider(),
        )


def test_startup_validation_accepts_matching_deployment_manifest() -> None:
    keyring = validate_email_hmac_keyring_startup(
        make_settings(),
        SyntheticSecretVersionProvider(),
        SyntheticManifestProvider(),
    )
    assert keyring.revision == "test-keyring-r1"


def test_key_material_is_not_in_object_repr_or_errors(caplog) -> None:
    settings = make_settings()
    keyring = build_keyring(settings)
    rendered = repr(keyring) + repr(keyring.candidates("private@example.com"))

    assert KEY_A not in rendered
    assert KEY_B not in rendered
    assert KEY_A not in repr(settings)
    assert KEY_B not in repr(settings)
    assert KEY_A not in caplog.text
    assert KEY_B not in caplog.text


def test_merchant_secret_mismatch_fails_without_leaking_either_secret(caplog) -> None:
    merchant_secret = "synthetic-merchant-key-never-log-this-value"
    settings = make_settings(merchant_secret=merchant_secret)

    with caplog.at_level(logging.DEBUG), pytest.raises(
        EmailHmacKeyringConfigurationError
    ) as error:
        build_email_hmac_keyring(settings, SyntheticSecretVersionProvider())

    assert merchant_secret not in str(error.value)
    assert KEY_B not in str(error.value)
    assert merchant_secret not in caplog.text
    assert KEY_B not in caplog.text


def test_secret_provider_exception_is_sanitized(caplog) -> None:
    leaked_if_unhandled = "synthetic-provider-error-secret"

    class FailingProvider:
        def resolve(self, immutable_reference: str) -> SecretStr | None:
            raise RuntimeError(leaked_if_unhandled)

    with caplog.at_level(logging.DEBUG), pytest.raises(
        EmailHmacKeyringConfigurationError
    ) as error:
        build_email_hmac_keyring(make_settings(), FailingProvider())

    assert leaked_if_unhandled not in str(error.value)
    assert leaked_if_unhandled not in caplog.text


def test_minimum_32_byte_keys_are_accepted() -> None:
    active_key = "b" * 32
    settings = make_settings(
        merchant_secret=active_key,
    )

    provider = SyntheticSecretVersionProvider(
        {VERSION_REFS["key-a"]: "a" * 32, VERSION_REFS["key-b"]: active_key}
    )
    keyring = build_email_hmac_keyring(settings, provider)
    assert keyring.active_digest("user@example.com")


def test_key_shorter_than_32_bytes_is_rejected() -> None:
    settings = make_settings()
    provider = SyntheticSecretVersionProvider(
        {VERSION_REFS["key-a"]: "a" * 31, VERSION_REFS["key-b"]: KEY_B}
    )
    with pytest.raises(EmailHmacKeyringConfigurationError, match="minimum strength"):
        build_email_hmac_keyring(settings, provider)


def test_existing_merchant_hmac_helper_remains_compatible() -> None:
    settings = Settings(_env_file=None, email_hmac_secret=SecretStr(KEY_B))
    expected = hmac.new(
        KEY_B.encode(), b"user@example.com", hashlib.sha256
    ).hexdigest()

    assert email_hmac(" USER@example.com ", settings) == expected
    assert build_keyring().active_digest(
        " USER@example.com "
    ) == hmac.new(KEY_B.encode(), b"user@example.com", hashlib.sha256).hexdigest()
