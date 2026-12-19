
"""Merchant registration, login and authenticated identity endpoints."""

import base64
import hmac
import uuid
from datetime import datetime, timezone

from argon2.exceptions import InvalidHashError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_app_settings, get_db_session
from app.api.customer_auth import (
    create_demo_customer_token,
    demo_session_enabled,
    get_current_customer,
    is_local_demo_consumer,
)
from app.core.config import Settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    email_hmac,
    encrypt_email,
    hash_password,
    verify_password,
)
from app.models.identity import Merchant, MerchantMembership, User
from app.models.consumer import Consumer
from app.schemas.auth import (
    AuthResponse,
    AuthUserResponse,
    MerchantLoginRequest,
    MerchantMembershipResponse,
    MerchantRegisterRequest,
    CustomerDemoLoginRequest,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])
bearer_scheme = HTTPBearer(auto_error=False)


@router.post("/customer/demo-session")
async def create_customer_demo_session(
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
):
    """Create a local-only session for the explicitly configured demo Consumer."""
    if not demo_session_enabled(settings):
        raise HTTPException(status_code=404, detail="Local demo sign-in is unavailable.")
    try:
        consumer_id = uuid.UUID(settings.customer_demo_consumer_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=503, detail="Local demo sign-in is not configured.") from None

    consumer = await db.get(Consumer, consumer_id)
    if consumer is None or not is_local_demo_consumer(consumer):
        raise HTTPException(status_code=503, detail="The configured demo profile is unavailable.")
    token, expires_in = create_demo_customer_token(consumer.id, settings)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "mode": "local_demo_only",
        "customer": {"id": str(consumer.id), "status": consumer.status},
    }


@router.post("/customer/demo-login")
async def login_customer_demo(
    data: CustomerDemoLoginRequest,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
):
    """Authenticate the single seeded synthetic customer with local demo credentials."""
    invalid = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid demo email or password.")
    password_hash = settings.customer_demo_login_password_hash
    expected_email = settings.customer_demo_login_email
    if not demo_session_enabled(settings) or not expected_email or password_hash is None:
        raise HTTPException(status_code=404, detail="Demo email/password login is not configured.")
    if not hmac.compare_digest(data.email, expected_email.strip().lower()):
        raise invalid
    try:
        valid = verify_password(data.password, password_hash.get_secret_value())
    except InvalidHashError:
        valid = False
    if not valid:
        raise invalid
    try:
        consumer_id = uuid.UUID(settings.customer_demo_consumer_id or "")
    except (ValueError, TypeError):
        raise invalid from None
    consumer = await db.get(Consumer, consumer_id)
    if consumer is None or not is_local_demo_consumer(consumer):
        raise invalid
    token, expires_in = create_demo_customer_token(consumer.id, settings)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "mode": "local_demo_only",
        "customer": {"id": str(consumer.id), "status": consumer.status},
    }


@router.get("/customer/me")
async def get_customer_demo_identity(
    consumer: Consumer = Depends(get_current_customer),
):
    """Return minimal profile fields for the local demo Consumer."""
    return {"id": str(consumer.id), "status": consumer.status, "mode": "local_demo_only"}


def _auth_user_response(
    user: User,
    email: str,
    memberships: list[MerchantMembershipResponse],
) -> AuthUserResponse:
    return AuthUserResponse(
        id=str(user.id),
        email=email,
        full_name=user.full_name,
        is_ops_admin=user.is_ops_admin,
        memberships=memberships,
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> User:
    """Validate bearer token and load the active user."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = decode_access_token(credentials.credentials, settings)
    user = await db.get(User, user_id)

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is unavailable.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


async def _load_memberships(
    user_id: uuid.UUID,
    db: AsyncSession,
) -> list[MerchantMembershipResponse]:
    result = await db.execute(
        select(MerchantMembership, Merchant)
        .join(Merchant, Merchant.id == MerchantMembership.merchant_id)
        .where(
            MerchantMembership.user_id == user_id,
            MerchantMembership.is_active.is_(True),
        )
        .order_by(Merchant.brand_name)
    )

    return [
        MerchantMembershipResponse(
            merchant_id=str(membership.merchant_id),
            brand_name=merchant.brand_name,
            merchant_status=merchant.status,
            role=membership.role,
            membership_active=membership.is_active,
        )
        for membership, merchant in result.all()
    ]


def _decrypt_email(encrypted_email: str | None, settings: Settings) -> str:
    """Decrypt an email address stored using AES-256-GCM."""
    if not encrypted_email:
        return ""

    secret = settings.email_encryption_key
    if secret is None:
        raise RuntimeError("EMAIL_ENCRYPTION_KEY is not configured.")

    key = bytes.fromhex(secret.get_secret_value())
    raw = base64.urlsafe_b64decode(encrypted_email.encode("ascii"))

    nonce = raw[:12]
    ciphertext = raw[12:]

    return AESGCM(key).decrypt(nonce, ciphertext, None).decode("utf-8")


@router.post(
    "/merchant/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_merchant(
    data: MerchantRegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
):
    """Create a merchant owner account and its merchant in one transaction."""
    if not getattr(request.app.state, "identity_creation_enabled", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Merchant registration is disabled in this local demo. Sign in to the existing test account.",
        )
    email_digest = email_hmac(data.email, settings)

    existing = await db.execute(
        select(User.id).where(User.email_hmac == email_digest)
    )

    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email_hmac=email_digest,
        email_encrypted=encrypt_email(data.email, settings),
        password_hash=hash_password(data.password),
        full_name=data.full_name,
        is_active=True,
        is_ops_admin=False,
    )

    merchant = Merchant(
        legal_name=data.legal_name,
        brand_name=data.brand_name,
        vertical=data.vertical,
        kyb_status="pending",
        kyb_mode="simulated",
        status="onboarding",
    )

    try:
        db.add(user)
        db.add(merchant)

        await db.flush()

        membership = MerchantMembership(
            user_id=user.id,
            merchant_id=merchant.id,
            role="owner",
            is_active=True,
        )

        db.add(membership)

        await db.commit()
        await db.refresh(user)

    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    token = create_access_token(user.id, settings)
    memberships = await _load_memberships(user.id, db)

    return AuthResponse(
        access_token=token,
        expires_in=settings.jwt_access_token_expire_minutes * 60,
        user=_auth_user_response(user, data.email, memberships),
    )


@router.post("/merchant/login", response_model=AuthResponse)
async def login_merchant(
    data: MerchantLoginRequest,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
):
    """Authenticate a merchant user using email and password."""
    email_digest = email_hmac(data.email, settings)

    result = await db.execute(
        select(User).where(User.email_hmac == email_digest)
    )

    user = result.scalar_one_or_none()

    # Use one generic error so account existence is not disclosed.
    invalid_credentials = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid email or password.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if (
        user is None
        or not user.is_active
        or not user.password_hash
    ):
        raise invalid_credentials

    try:
        password_valid = verify_password(
            data.password,
            user.password_hash,
        )
    except InvalidHashError:
        password_valid = False

    if not password_valid:
        raise invalid_credentials

    # Database column is TIMESTAMP WITHOUT TIME ZONE.
    # Store UTC as a naive datetime to match the column type.
    user.last_login_at = datetime.now(timezone.utc).replace(tzinfo=None)

    await db.commit()
    await db.refresh(user)

    memberships = await _load_memberships(user.id, db)
    token = create_access_token(user.id, settings)

    return AuthResponse(
        access_token=token,
        expires_in=settings.jwt_access_token_expire_minutes * 60,
        user=_auth_user_response(user, data.email, memberships),
    )


@router.get("/me", response_model=AuthUserResponse)
async def get_my_identity(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
):
    """Return the authenticated user and active merchant memberships."""
    memberships = await _load_memberships(user.id, db)

    return _auth_user_response(
        user,
        _decrypt_email(user.email_encrypted, settings),
        memberships,
    )
