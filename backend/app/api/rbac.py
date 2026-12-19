
"""Merchant role-based access control and tenant isolation."""

import uuid

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db_session
from app.api.v1.auth import get_current_user
from app.models.identity import Merchant, MerchantMembership, User


ROLE_PERMISSIONS = {
    "owner": {"read", "create", "update", "delete", "manage_members"},
    "manager": {"read", "create", "update"},
    "staff": {"read", "redeem"},
    "viewer": {"read"},
}


async def get_merchant_membership(
    merchant_id: uuid.UUID,
    user: User,
    db: AsyncSession,
) -> MerchantMembership:
    """Return an active membership or deny access."""

    result = await db.execute(
        select(MerchantMembership).where(
            MerchantMembership.merchant_id == merchant_id,
            MerchantMembership.user_id == user.id,
            MerchantMembership.is_active.is_(True),
        )
    )

    membership = result.scalar_one_or_none()

    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this merchant.",
        )

    return membership


async def require_merchant_access(
    merchant_id: uuid.UUID,
    allowed_roles: set[str],
    user: User,
    db: AsyncSession,
) -> MerchantMembership:
    """Validate merchant membership, merchant status and role."""

    membership = await get_merchant_membership(
        merchant_id=merchant_id,
        user=user,
        db=db,
    )

    merchant = await db.get(Merchant, merchant_id)

    if merchant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Merchant not found.",
        )

    if merchant.status == "suspended":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This merchant account is suspended.",
        )

    if membership.role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your merchant role does not permit this action.",
        )

    return membership


async def require_ops_admin(
    user: User = Depends(get_current_user),
) -> User:
    """Allow access only to platform operations administrators."""

    if not user.is_ops_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform administrator access required.",
        )

    return user
