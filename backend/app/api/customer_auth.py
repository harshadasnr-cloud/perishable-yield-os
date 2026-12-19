"""Customer-only local demo session support.

This deliberately does not create or resolve Users, modify Consumers, or accept
merchant access tokens. Production OTP authentication remains gated on the
approved external identity/trust infrastructure.
"""

import uuid
import hashlib
import hmac
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_app_settings, get_db_session
from app.core.config import Settings
from app.core.security import _required_secret
from app.models.consumer import Consumer

customer_bearer = HTTPBearer(auto_error=False)


def demo_session_enabled(settings: Settings) -> bool:
    return (
        settings.app_env == "development"
        and {"app_env", "customer_demo_auth_enabled", "customer_demo_consumer_id"}
        <= settings.model_fields_set
        and settings.customer_demo_auth_enabled
        and settings.customer_demo_consumer_id is not None
    )


def is_local_demo_consumer(consumer: Consumer) -> bool:
    """Accept only the exact synthetic, unlinked fixture record."""
    expected_hmac = hashlib.sha256(b"khaalinahi-local-demo-only").hexdigest()
    return (
        consumer.status == "active"
        and consumer.user_id is None
        and consumer.pseudo_id == "synthetic-local-demo-customer"
        and hmac.compare_digest(consumer.phone_hmac, expected_hmac)
    )


def create_demo_customer_token(consumer_id: uuid.UUID, settings: Settings) -> tuple[str, int]:
    """Issue a short-lived, audience- and type-isolated local demo token."""
    if not demo_session_enabled(settings):
        raise HTTPException(status_code=404, detail="Local demo sign-in is unavailable.")
    now = datetime.now(timezone.utc)
    expires_in = min(settings.jwt_access_token_expire_minutes, 60) * 60
    token = jwt.encode(
        {
            "sub": str(consumer_id),
            "type": "customer_demo",
            "aud": "khaalinahi-customer-demo",
            "iat": now,
            "exp": now + timedelta(seconds=expires_in),
        },
        _required_secret(settings.jwt_secret, "JWT_SECRET"),
        algorithm=settings.jwt_algorithm,
    )
    return token, expires_in


async def get_current_customer(
    credentials: HTTPAuthorizationCredentials | None = Depends(customer_bearer),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> Consumer:
    """Load a Consumer only from a valid local demo token."""
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Customer authentication required.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or not demo_session_enabled(settings):
        raise unauthorized
    try:
        payload = jwt.decode(
            credentials.credentials,
            _required_secret(settings.jwt_secret, "JWT_SECRET"),
            algorithms=[settings.jwt_algorithm],
            audience="khaalinahi-customer-demo",
            options={"require": ["sub", "iat", "exp", "aud"]},
        )
        if payload.get("type") != "customer_demo":
            raise ValueError
        consumer_id = uuid.UUID(payload["sub"])
        configured_id = uuid.UUID(settings.customer_demo_consumer_id or "")
        if consumer_id != configured_id:
            raise ValueError
    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
        raise unauthorized from None

    consumer = await db.get(Consumer, consumer_id)
    if consumer is None or not is_local_demo_consumer(consumer):
        raise unauthorized
    return consumer
