"""Synthetic-only tests for canonical signing and trust-bundle primitives."""

from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from app.core.trust_protocol import (
    TrustProtocolError,
    TrustRoot,
    canonical_json,
    encode_base64url,
    manifest_signature_message,
    parse_json_object,
    validate_manifest_claims,
    verify_manifest_signature,
    verify_root_authenticated_trust_bundle,
)
from app.core.trust_protocol import TrustBundle, TrustedSigningKey


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def raw_public_key(private_key: Ed25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def signed_payload(private_key: Ed25519PrivateKey, key_id: str, payload: dict) -> str:
    return encode_base64url(private_key.sign(manifest_signature_message(key_id, payload)))


def make_verified_bundle(entries: list[TrustedSigningKey], revision: int = 1) -> TrustBundle:
    root_private = Ed25519PrivateKey.generate()
    root = TrustRoot(
        "test-root",
        raw_public_key(root_private),
        "test-domain",
        NOW - timedelta(days=2),
        NOW + timedelta(days=2),
    )
    payload = {
        "protocol": "khaalinahi.identity-trust-bundle.v1",
        "trust_domain": "test-domain",
        "revision": revision,
        "issued_at": "2025-12-31T23:00:00Z",
        "not_before": "2025-12-31T23:00:00Z",
        "expires_at": "2026-01-01T23:00:00Z",
        "keys": [
            {
                "key_id": entry.key_id,
                "public_key": encode_base64url(entry.public_key),
                "not_before": entry.not_before.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "not_after": entry.not_after.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "revoked_at": (
                    None
                    if entry.revoked_at is None
                    else entry.revoked_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
                ),
            }
            for entry in entries
        ],
    }
    signature = encode_base64url(
        root_private.sign(
            b"KhaaliNahi identity trust bundle v1\x00test-root\x00" + canonical_json(payload)
        )
    )
    return verify_root_authenticated_trust_bundle(
        payload=payload,
        signer_key_id="test-root",
        signature_base64url=signature,
        pinned_root=root,
        now=NOW,
    )


def test_jcs_uses_rfc8785_bytes() -> None:
    assert canonical_json({"numbers": [333333333.33333329], "a": 1}) == (
        b'{"a":1,"numbers":[333333333.3333333]}'
    )


def test_manifest_signature_binds_signing_key_id() -> None:
    private = Ed25519PrivateKey.generate()
    public = raw_public_key(private)
    payload = {"protocol": "khaalinahi.identity-creation-manifest.v1", "revision": 7}
    bundle = make_verified_bundle(
        [TrustedSigningKey("signer-a", public, NOW - timedelta(days=1), NOW + timedelta(days=1))]
    )
    signature = signed_payload(private, "signer-a", payload)
    verify_manifest_signature(
        payload=payload,
        signing_key_id="signer-a",
        signature_base64url=signature,
        trust_bundle=bundle,
        expected_trust_domain="test-domain",
        now=NOW,
    )
    with pytest.raises(TrustProtocolError, match="SIGNATURE_INVALID"):
        verify_manifest_signature(
            payload=payload,
            signing_key_id="signer-b",
            signature_base64url=signature,
            trust_bundle=make_verified_bundle(
                [TrustedSigningKey("signer-b", public, NOW - timedelta(days=1), NOW + timedelta(days=1))]
            ),
            expected_trust_domain="test-domain",
            now=NOW,
        )


def test_manifest_verification_rejects_expired_bundle_and_wrong_domain() -> None:
    private = Ed25519PrivateKey.generate()
    payload = {"protocol": "test"}
    bundle = make_verified_bundle(
        [TrustedSigningKey("signer", raw_public_key(private), NOW - timedelta(days=1), NOW + timedelta(days=2))]
    )
    signature = signed_payload(private, "signer", payload)
    with pytest.raises(TrustProtocolError, match="TRUST_BUNDLE_STALE"):
        verify_manifest_signature(
            payload=payload,
            signing_key_id="signer",
            signature_base64url=signature,
            trust_bundle=bundle,
            expected_trust_domain="test-domain",
            now=NOW + timedelta(days=1),
        )
    with pytest.raises(TrustProtocolError, match="TRUST_DOMAIN_MISMATCH"):
        verify_manifest_signature(
            payload=payload,
            signing_key_id="signer",
            signature_base64url=signature,
            trust_bundle=bundle,
            expected_trust_domain="another-domain",
            now=NOW,
        )


@pytest.mark.parametrize("key_id", ["", "Upper", "non ascii-é", "bad/id", "a" * 65])
def test_invalid_key_ids_rejected(key_id: str) -> None:
    with pytest.raises(TrustProtocolError, match="INVALID_KEY_ID"):
        manifest_signature_message(key_id, {"x": 1})


@pytest.mark.parametrize("signature", ["%%%", "AQ", "AA==", "A" * 86])
def test_malformed_or_noncanonical_signature_rejected(signature: str) -> None:
    private = Ed25519PrivateKey.generate()
    key = TrustedSigningKey("signer", raw_public_key(private), NOW - timedelta(days=1), NOW + timedelta(days=1))
    with pytest.raises(TrustProtocolError):
        verify_manifest_signature(
            payload={"revision": 1},
            signing_key_id="signer",
            signature_base64url=signature,
            trust_bundle=make_verified_bundle([key]),
            expected_trust_domain="test-domain",
            now=NOW,
        )


def test_wrong_signature_and_wrong_public_key_fail_closed() -> None:
    signing = Ed25519PrivateKey.generate()
    other = Ed25519PrivateKey.generate()
    payload = {"revision": 1}
    signature = signed_payload(signing, "signer", payload)
    key = TrustedSigningKey("signer", raw_public_key(other), NOW - timedelta(days=1), NOW + timedelta(days=1))
    with pytest.raises(TrustProtocolError, match="SIGNATURE_INVALID"):
        verify_manifest_signature(
            payload=payload,
            signing_key_id="signer",
            signature_base64url=signature,
            trust_bundle=make_verified_bundle([key]),
            expected_trust_domain="test-domain",
            now=NOW,
        )


def test_unknown_expired_and_revoked_signers_rejected() -> None:
    private = Ed25519PrivateKey.generate()
    payload = {"revision": 1}
    signature = signed_payload(private, "signer", payload)
    for key in (
        TrustedSigningKey("signer", raw_public_key(private), NOW - timedelta(days=2), NOW - timedelta(days=1)),
        TrustedSigningKey("signer", raw_public_key(private), NOW - timedelta(days=2), NOW + timedelta(days=1), NOW),
    ):
        with pytest.raises(TrustProtocolError):
            verify_manifest_signature(
                payload=payload,
                signing_key_id="signer",
                signature_base64url=signature,
                trust_bundle=make_verified_bundle([key]),
                expected_trust_domain="test-domain",
                now=NOW,
            )
    with pytest.raises(TrustProtocolError, match="SIGNING_KEY_UNKNOWN"):
        verify_manifest_signature(
            payload=payload,
            signing_key_id="signer",
            signature_base64url=signature,
            trust_bundle=make_verified_bundle(
                [TrustedSigningKey("other", raw_public_key(private), NOW - timedelta(days=1), NOW + timedelta(days=1))]
            ),
            expected_trust_domain="test-domain",
            now=NOW,
        )


def test_root_authenticated_bundle_and_duplicate_public_key_rejection() -> None:
    root_private = Ed25519PrivateKey.generate()
    signer = Ed25519PrivateKey.generate()
    root = TrustRoot(
        "root-1",
        raw_public_key(root_private),
        "local-test",
        NOW - timedelta(days=1),
        NOW + timedelta(days=10),
    )
    entry = {
        "key_id": "manifest-1",
        "public_key": encode_base64url(raw_public_key(signer)),
        "not_before": "2025-12-01T00:00:00Z",
        "not_after": "2026-02-01T00:00:00Z",
        "revoked_at": None,
    }
    payload = {
        "protocol": "khaalinahi.identity-trust-bundle.v1",
        "trust_domain": "local-test",
        "revision": 2,
        "issued_at": "2025-12-31T23:00:00Z",
        "not_before": "2025-12-31T23:00:00Z",
        "expires_at": "2026-01-01T23:00:00Z",
        "keys": [entry],
    }
    message = b"KhaaliNahi identity trust bundle v1\x00root-1\x00" + canonical_json(payload)
    signature = encode_base64url(root_private.sign(message))
    result = verify_root_authenticated_trust_bundle(
        payload=payload,
        signer_key_id="root-1",
        signature_base64url=signature,
        pinned_root=root,
        now=NOW,
    )
    assert result.revision == 2
    assert result.key_by_id("manifest-1") is not None

    # A root-signed bundle can publish revocation state while retaining the
    # revoked key entry; that key must not verify a manifest after revocation.
    revoked_private = Ed25519PrivateKey.generate()
    revoked_entry = {
        **entry,
        "key_id": "revoked",
        "public_key": encode_base64url(raw_public_key(revoked_private)),
        "revoked_at": "2025-12-31T00:00:00Z",
    }
    revoked_payload = {**payload, "keys": [entry, revoked_entry]}
    revoked_signature = encode_base64url(root_private.sign(
        b"KhaaliNahi identity trust bundle v1\x00root-1\x00" + canonical_json(revoked_payload)
    ))
    revoked_bundle = verify_root_authenticated_trust_bundle(
        payload=revoked_payload,
        signer_key_id="root-1",
        signature_base64url=revoked_signature,
        pinned_root=root,
        now=NOW,
    )
    revoked_manifest_signature = signed_payload(revoked_private, "revoked", {"revision": 1})
    with pytest.raises(TrustProtocolError, match="KEY_REVOKED"):
        verify_manifest_signature(
            payload={"revision": 1},
            signing_key_id="revoked",
            signature_base64url=revoked_manifest_signature,
            trust_bundle=revoked_bundle,
            expected_trust_domain="local-test",
            now=NOW,
        )

    duplicate_payload = {**payload, "keys": [entry, {**entry, "key_id": "manifest-2"}]}
    duplicate_signature = encode_base64url(root_private.sign(
        b"KhaaliNahi identity trust bundle v1\x00root-1\x00" + canonical_json(duplicate_payload)
    ))
    with pytest.raises(TrustProtocolError, match="TRUST_BUNDLE_DUPLICATE_KEY"):
        verify_root_authenticated_trust_bundle(
            payload=duplicate_payload,
            signer_key_id="root-1",
            signature_base64url=duplicate_signature,
            pinned_root=root,
            now=NOW,
        )


def test_invalid_root_signature_and_root_id_fail() -> None:
    root_private = Ed25519PrivateKey.generate()
    root = TrustRoot("root", raw_public_key(root_private), "domain", NOW - timedelta(1), NOW + timedelta(1))
    payload = {"protocol": "khaalinahi.identity-trust-bundle.v1", "trust_domain": "domain", "revision": 1, "keys": []}
    signature = encode_base64url(root_private.sign(b"wrong"))
    with pytest.raises(TrustProtocolError, match="SIGNATURE_INVALID"):
        verify_root_authenticated_trust_bundle(
            payload=payload,
            signer_key_id="root",
            signature_base64url=signature,
            pinned_root=root,
            now=NOW,
        )


def test_trust_bundle_rejects_bad_key_length_and_stale_bundle() -> None:
    root_private = Ed25519PrivateKey.generate()
    root = TrustRoot("root", raw_public_key(root_private), "domain", NOW - timedelta(days=1), NOW + timedelta(days=1))
    malformed_entry = {
        "key_id": "signer",
        "public_key": encode_base64url(b"short"),
        "not_before": "2025-12-31T00:00:00Z",
        "not_after": "2026-01-02T00:00:00Z",
        "revoked_at": None,
    }
    payload = {
        "protocol": "khaalinahi.identity-trust-bundle.v1",
        "trust_domain": "domain",
        "revision": 1,
        "issued_at": "2025-12-31T23:00:00Z",
        "not_before": "2025-12-31T23:00:00Z",
        "expires_at": "2026-01-01T23:00:00Z",
        "keys": [malformed_entry],
    }
    signature = encode_base64url(
        root_private.sign(b"KhaaliNahi identity trust bundle v1\x00root\x00" + canonical_json(payload))
    )
    with pytest.raises(TrustProtocolError, match="INVALID_PUBLIC_KEY_ENCODING"):
        verify_root_authenticated_trust_bundle(
            payload=payload,
            signer_key_id="root",
            signature_base64url=signature,
            pinned_root=root,
            now=NOW,
        )

    stale = {**payload, "keys": [], "expires_at": "2025-12-31T12:00:00Z"}
    stale_signature = encode_base64url(
        root_private.sign(b"KhaaliNahi identity trust bundle v1\x00root\x00" + canonical_json(stale))
    )
    with pytest.raises(TrustProtocolError, match="TRUST_BUNDLE_STALE"):
        verify_root_authenticated_trust_bundle(
            payload=stale,
            signer_key_id="root",
            signature_base64url=stale_signature,
            pinned_root=root,
            now=NOW,
        )
    with pytest.raises(TrustProtocolError, match="TRUST_ROOT_ID_MISMATCH"):
        verify_root_authenticated_trust_bundle(
            payload=payload,
            signer_key_id="other",
            signature_base64url=signature,
            pinned_root=root,
            now=NOW,
        )

    with pytest.raises(TrustProtocolError, match="TRUST_BUNDLE_POLICY_INVALID"):
        verify_root_authenticated_trust_bundle(
            payload=payload,
            signer_key_id="root",
            signature_base64url=signature,
            pinned_root=root,
            now=NOW,
            max_bundle_lifetime_seconds=True,
        )

    long_lived = {**payload, "expires_at": "2026-01-02T01:00:00Z"}
    long_signature = encode_base64url(
        root_private.sign(b"KhaaliNahi identity trust bundle v1\x00root\x00" + canonical_json(long_lived))
    )
    with pytest.raises(TrustProtocolError, match="TRUST_BUNDLE_LIFETIME_EXCEEDED"):
        verify_root_authenticated_trust_bundle(
            payload=long_lived,
            signer_key_id="root",
            signature_base64url=long_signature,
            pinned_root=root,
            now=NOW,
        )


def test_trust_bundle_duplicate_json_keys_rejected() -> None:
    with pytest.raises(TrustProtocolError, match="DUPLICATE_JSON_KEY"):
        parse_json_object(b'{"protocol":"one","protocol":"two"}')
    with pytest.raises(TrustProtocolError, match="NON_CANONICAL_PAYLOAD"):
        parse_json_object(b'{ "protocol" : "one" }')


def test_manifest_claims_audience_and_time_validation() -> None:
    payload = {
        "protocol": "khaalinahi.identity-creation-manifest.v1",
        "issuer": "release-authority",
        "audience": "test",
        "trust_domain": "test-domain",
        "revision": 1,
        "issued_at": "2025-12-31T23:59:00Z",
        "not_before": "2025-12-31T23:59:00Z",
        "expires_at": "2026-01-01T00:30:00Z",
        "keyring": {
            "configuration_revision": "keyring-r1",
            "active_key_id": "hmac-v1",
            "accepted_key_ids": ["hmac-v1"],
            "secret_versions": {"hmac-v1": "secret/key@7"},
        },
        "identity_creation_enabled": False,
        "inventory_attestation": {"attestation_id": "audit-r1", "digest": "a" * 64},
    }
    validate_manifest_claims(payload, expected_audience="test", expected_issuer="release-authority", expected_trust_domain="test-domain", now=NOW)
    with pytest.raises(TrustProtocolError, match="MANIFEST_AUDIENCE_MISMATCH"):
        validate_manifest_claims({**payload, "audience": "other"}, expected_audience="test", expected_issuer="release-authority", expected_trust_domain="test-domain", now=NOW)
    with pytest.raises(TrustProtocolError, match="MANIFEST_ISSUER_MISMATCH"):
        validate_manifest_claims({**payload, "issuer": "other-authority"}, expected_audience="test", expected_issuer="release-authority", expected_trust_domain="test-domain", now=NOW)
    with pytest.raises(TrustProtocolError, match="TRUST_DOMAIN_MISMATCH"):
        validate_manifest_claims({**payload, "trust_domain": "other-domain"}, expected_audience="test", expected_issuer="release-authority", expected_trust_domain="test-domain", now=NOW)
    with pytest.raises(TrustProtocolError, match="MANIFEST_EXPIRED"):
        validate_manifest_claims({**payload, "expires_at": "2025-12-31T23:59:30Z"}, expected_audience="test", expected_issuer="release-authority", expected_trust_domain="test-domain", now=NOW)
    with pytest.raises(TrustProtocolError, match="MANIFEST_TIME_INVALID"):
        validate_manifest_claims({**payload, "issued_at": "2026-01-01T00:01:00Z"}, expected_audience="test", expected_issuer="release-authority", expected_trust_domain="test-domain", now=NOW)
    for invalid_skew in (True, -1, 301, 1.5):
        with pytest.raises(TrustProtocolError, match="MANIFEST_CLAIMS_INVALID"):
            validate_manifest_claims(payload, expected_audience="test", expected_issuer="release-authority", expected_trust_domain="test-domain", now=NOW, clock_skew_seconds=invalid_skew)
