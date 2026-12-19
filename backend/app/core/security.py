
"""Password hashing, email privacy and JWT utilities."""

import base64
import hashlib
import hmac
import uuid
from datetime import datetime, timedelta, timezone
import os
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException, status

from app.core.config import Settings

_password_hasher = PasswordHasher()

def hash_password(password: str) -> str:
    """Hash a password using Argon2id."""
    return _password_hasher.hash(password)

def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password against its Argon2 hash."""
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError):
        return False

def _required_secret(secret, name: str) -> str:
    if secret is None:
        raise RuntimeError(f"{name} is not configured.")
    value = secret.get_secret_value().strip()
    if not value:
        raise RuntimeError(f"{name} is empty.")
    return value

def email_hmac(email: str, settings: Settings) -> str:
    """Create a deterministic HMAC for normalized email lookup."""
    secret = _required_secret(settings.email_hmac_secret, "EMAIL_HMAC_SECRET")
    normalized = email.strip().lower()
    return hmac.new(
        secret.encode("utf-8"),
        normalized.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

def encrypt_email(email: str, settings: Settings) -> str:
    """Encrypt an email with AES-256-GCM; return URL-safe base64."""
    secret = _required_secret(
        settings.email_encryption_key,
        "EMAIL_ENCRYPTION_KEY",
    )

    try:
        key = bytes.fromhex(secret)
    except ValueError as exc:
        raise RuntimeError(
            "EMAIL_ENCRYPTION_KEY must be a 64-character hex key."
        ) from exc

    if len(key) != 32:
        raise RuntimeError(
            "EMAIL_ENCRYPTION_KEY must decode to exactly 32 bytes."
        )

    # AES-GCM uses a 12-byte random nonce.
    nonce = os.urandom(12)

    ciphertext = AESGCM(key).encrypt(
        nonce,
        email.strip().lower().encode("utf-8"),
        None,
    )

    return base64.urlsafe_b64encode(
        nonce + ciphertext
    ).decode("ascii")
def create_access_token(
    user_id: uuid.UUID,
    settings: Settings,
) -> str:
    """Create a signed JWT access token."""
    secret = _required_secret(settings.jwt_secret, "JWT_SECRET")
    now = datetime.now(timezone.utc)
    expires = now + timedelta(
        minutes=settings.jwt_access_token_expire_minutes
    )

    payload = {
        "sub": str(user_id),
        "type": "access",
        "iat": now,
        "exp": expires,
    }

    return jwt.encode(
        payload,
        secret,
        algorithm=settings.jwt_algorithm,
    )

def decode_access_token(token: str, settings: Settings) -> uuid.UUID:
    """Validate a JWT and return its subject user ID."""
    secret = _required_secret(settings.jwt_secret, "JWT_SECRET")

    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "iat"]},
        )

        if payload.get("type") != "access":
            raise ValueError("Invalid token type.")

        return uuid.UUID(payload["sub"])

    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )