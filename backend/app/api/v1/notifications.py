"""Customer push-device registration, protected by the local customer session."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.customer_auth import get_current_customer
from app.api.dependencies import get_db_session
from app.models.consumer import Consumer, ConsumerConsent
from app.models.push_device import ConsumerPushDevice
from app.schemas.notifications import (
    NearbyAlertPreferenceUpdate,
    PushDeviceRegistration,
    PushDeviceRemoval,
)

router = APIRouter(prefix="/notifications", tags=["Customer Notifications"])
CONSENT_POLICY_VERSION = "dpdpa-2026-v1"


def _now() -> datetime:
    # ``consumer_consents.granted_at`` is a PostgreSQL TIMESTAMP WITHOUT TIME
    # ZONE. Store UTC wall time as a naive datetime to match that existing schema.
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def _append_push_consent(db: AsyncSession, consumer_id, enabled: bool) -> None:
    current_result = await db.execute(
        select(ConsumerConsent)
        .where(
            ConsumerConsent.consumer_id == consumer_id,
            ConsumerConsent.policy_version == CONSENT_POLICY_VERSION,
            ConsumerConsent.revoked_at.is_(None),
        )
        .order_by(ConsumerConsent.granted_at.desc())
        .limit(1)
    )
    current = current_result.scalar_one_or_none()
    if current is not None and current.push_opt_in == enabled:
        return
    db.add(
        ConsumerConsent(
            consumer_id=consumer_id,
            policy_version=CONSENT_POLICY_VERSION,
            geo_opt_in=current.geo_opt_in if current else False,
            push_opt_in=enabled,
            whatsapp_opt_in=current.whatsapp_opt_in if current else False,
            quiet_hours_enabled=current.quiet_hours_enabled if current else True,
            late_night_opt_in=current.late_night_opt_in if current else False,
            granted_at=_now(),
        )
    )


async def _append_nearby_consent(
    db: AsyncSession,
    consumer_id,
    *,
    geo_opt_in: bool,
    push_opt_in: bool,
) -> None:
    current = await db.scalar(
        select(ConsumerConsent)
        .where(
            ConsumerConsent.consumer_id == consumer_id,
            ConsumerConsent.policy_version == CONSENT_POLICY_VERSION,
            ConsumerConsent.revoked_at.is_(None),
        )
        .order_by(ConsumerConsent.granted_at.desc())
        .limit(1)
    )
    if current and current.geo_opt_in == geo_opt_in and current.push_opt_in == push_opt_in:
        return
    db.add(
        ConsumerConsent(
            consumer_id=consumer_id,
            policy_version=CONSENT_POLICY_VERSION,
            geo_opt_in=geo_opt_in,
            push_opt_in=push_opt_in,
            whatsapp_opt_in=current.whatsapp_opt_in if current else False,
            quiet_hours_enabled=current.quiet_hours_enabled if current else True,
            late_night_opt_in=current.late_night_opt_in if current else False,
            granted_at=_now(),
        )
    )


@router.post("/devices", status_code=201)
async def register_push_device(
    data: PushDeviceRegistration,
    consumer: Consumer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db_session),
):
    """Associate the caller's Expo token with their own demo customer account."""
    result = await db.execute(
        select(ConsumerPushDevice)
        .where(ConsumerPushDevice.expo_push_token == data.expo_push_token)
        .with_for_update()
    )
    device = result.scalar_one_or_none()
    if device is not None and device.consumer_id != consumer.id:
        raise HTTPException(status_code=409, detail="This device token is already registered.")
    if device is None:
        device = ConsumerPushDevice(
            consumer_id=consumer.id,
            expo_push_token=data.expo_push_token,
            platform=data.platform,
            is_active=True,
        )
        db.add(device)
    else:
        device.platform = data.platform
        device.is_active = True
    await _append_push_consent(db, consumer.id, True)
    await db.commit()
    return {"registered": True, "platform": device.platform}


@router.delete("/devices")
async def unregister_push_device(
    data: PushDeviceRemoval,
    consumer: Consumer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db_session),
):
    """Disable only a push token owned by the authenticated customer."""
    result = await db.execute(
        select(ConsumerPushDevice)
        .where(
            ConsumerPushDevice.consumer_id == consumer.id,
            ConsumerPushDevice.expo_push_token == data.expo_push_token,
        )
        .with_for_update()
    )
    device = result.scalar_one_or_none()
    if device is not None:
        device.is_active = False
    remaining = await db.scalar(
        select(ConsumerPushDevice.id).where(
            ConsumerPushDevice.consumer_id == consumer.id,
            ConsumerPushDevice.is_active.is_(True),
            ConsumerPushDevice.expo_push_token != data.expo_push_token,
        ).limit(1)
    )
    if remaining is None:
        await _append_push_consent(db, consumer.id, False)
    await db.commit()
    return {"registered": False}


@router.post("/test")
async def send_test_push(
    consumer: Consumer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db_session),
):
    """Send one test push only to the authenticated customer's active devices."""
    result = await db.execute(
        select(ConsumerPushDevice.expo_push_token).where(
            ConsumerPushDevice.consumer_id == consumer.id,
            ConsumerPushDevice.is_active.is_(True),
        )
    )
    tokens = list(result.scalars().all())
    if not tokens:
        raise HTTPException(status_code=409, detail="No active push device is registered.")
    messages = [
        {
            "to": token,
            "title": "KhaaliNahi alerts are ready",
            "body": "This is a test notification. Nearby alerts are enabled for new offers matching your saved area.",
            "channelId": "nearby-offers",
            "sound": "default",
        }
        for token in tokens
    ]
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                "https://exp.host/--/api/v2/push/send",
                json=messages,
                headers={"Accept": "application/json", "Content-Type": "application/json"},
            )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(status_code=502, detail="Expo Push Service could not be reached.") from None
    tickets = payload.get("data", [])
    if not tickets or any(ticket.get("status") != "ok" for ticket in tickets):
        raise HTTPException(status_code=502, detail="Expo did not accept the test notification.")
    return {"accepted": len(tickets), "message": "Expo accepted the test notification."}


@router.get("/nearby-preference")
async def get_nearby_alert_preference(
    consumer: Consumer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db_session),
):
    consent = await db.scalar(
        select(ConsumerConsent)
        .where(
            ConsumerConsent.consumer_id == consumer.id,
            ConsumerConsent.policy_version == CONSENT_POLICY_VERSION,
            ConsumerConsent.revoked_at.is_(None),
        )
        .order_by(ConsumerConsent.granted_at.desc())
        .limit(1)
    )
    registered = await db.scalar(
        select(ConsumerPushDevice.id)
        .where(
            ConsumerPushDevice.consumer_id == consumer.id,
            ConsumerPushDevice.is_active.is_(True),
        )
        .limit(1)
    )
    return {
        "enabled": bool(consent and consent.geo_opt_in and consumer.home_geohash_6),
        "push_device_registered": registered is not None,
    }


@router.put("/nearby-preference")
async def update_nearby_alert_preference(
    data: NearbyAlertPreferenceUpdate,
    consumer: Consumer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db_session),
):
    current = await db.scalar(
        select(ConsumerConsent)
        .where(
            ConsumerConsent.consumer_id == consumer.id,
            ConsumerConsent.policy_version == CONSENT_POLICY_VERSION,
            ConsumerConsent.revoked_at.is_(None),
        )
        .order_by(ConsumerConsent.granted_at.desc())
        .limit(1)
    )
    push_device_id = await db.scalar(
        select(ConsumerPushDevice.id)
        .where(
            ConsumerPushDevice.consumer_id == consumer.id,
            ConsumerPushDevice.is_active.is_(True),
        )
        .limit(1)
    )

    if data.enabled:
        if not push_device_id or not current or not current.push_opt_in:
            raise HTTPException(status_code=409, detail="Enable notifications on this device first.")
        if not data.neighborhood_geohash:
            raise HTTPException(status_code=422, detail="A coarse neighborhood area is required.")
        consumer.home_geohash_6 = data.neighborhood_geohash
        await _append_nearby_consent(db, consumer.id, geo_opt_in=True, push_opt_in=True)
        await db.commit()
        return {"enabled": True, "stored_area": "coarse_neighborhood_only"}

    consumer.home_geohash_6 = None
    await _append_nearby_consent(
        db,
        consumer.id,
        geo_opt_in=False,
        push_opt_in=bool(current and current.push_opt_in),
    )
    await db.commit()
    return {"enabled": False, "stored_area": None}
