"""Opt-in, coarse-area push delivery for newly published nearby offers."""

import logging
from datetime import datetime, time, timedelta, timezone

import httpx
from geoalchemy2 import Geography
from sqlalchemy import cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consumer import Consumer, ConsumerConsent
from app.models.identity import Store
from app.models.offer import FlashOffer
from app.models.push_device import ConsumerPushDevice

logger = logging.getLogger(__name__)
CONSENT_POLICY_VERSION = "dpdpa-2026-v1"
NEARBY_RADIUS_METERS = 5_000
QUIET_START_IST = time(22, 30)
QUIET_END_IST = time(7, 30)
IST = timezone(timedelta(hours=5, minutes=30))


def _inside_quiet_hours(now: datetime) -> bool:
    local_time = now.astimezone(IST).time()
    return local_time >= QUIET_START_IST or local_time < QUIET_END_IST


async def notify_opted_in_nearby_customers(
    db: AsyncSession,
    offer: FlashOffer,
    store: Store,
) -> int:
    """Send an offer announcement to active, consented devices within 5 km.

    Customer coordinates are not collected here. PostGIS measures distance from
    the centroid of each customer's stored six-character neighbourhood geohash.
    """
    now = datetime.now(IST)
    consent_time = (
        select(func.max(ConsumerConsent.granted_at))
        .where(
            ConsumerConsent.consumer_id == Consumer.id,
            ConsumerConsent.policy_version == CONSENT_POLICY_VERSION,
            ConsumerConsent.revoked_at.is_(None),
        )
        .correlate(Consumer)
        .scalar_subquery()
    )
    coarse_area_center = cast(
        func.ST_Centroid(func.ST_GeomFromGeoHash(Consumer.home_geohash_6)),
        Geography(geometry_type="POINT", srid=4326),
    )
    result = await db.execute(
        select(ConsumerPushDevice.expo_push_token, ConsumerConsent.quiet_hours_enabled)
        .join(Consumer, ConsumerPushDevice.consumer_id == Consumer.id)
        .join(ConsumerConsent, ConsumerConsent.consumer_id == Consumer.id)
        .join(Store, Store.id == offer.store_id)
        .where(
            Consumer.status == "active",
            Consumer.home_geohash_6.is_not(None),
            ConsumerPushDevice.is_active.is_(True),
            ConsumerConsent.policy_version == CONSENT_POLICY_VERSION,
            ConsumerConsent.revoked_at.is_(None),
            ConsumerConsent.granted_at == consent_time,
            ConsumerConsent.geo_opt_in.is_(True),
            ConsumerConsent.push_opt_in.is_(True),
            Store.id == store.id,
            func.ST_DWithin(Store.location, coarse_area_center, NEARBY_RADIUS_METERS),
        )
    )
    recipients = [
        token
        for token, quiet_hours_enabled in result.all()
        if not (quiet_hours_enabled and _inside_quiet_hours(now))
    ]
    if not recipients:
        return 0

    offer_start = offer.starts_at
    if offer_start.tzinfo is None:
        offer_start = offer_start.replace(tzinfo=timezone.utc)
    start_label = offer_start.astimezone(IST).strftime("%d %b, %I:%M %p")
    messages = [
        {
            "to": token,
            "title": "A nearby offer is coming",
            "body": f"{offer.title} at {store.display_name} · ₹{offer.offer_price} · starts {start_label}",
            "channelId": "nearby-offers",
            "sound": "default",
            "data": {"offer_id": str(offer.id), "route": f"/dining/{offer.id}"},
        }
        for token in recipients
    ]

    accepted = 0
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            for offset in range(0, len(messages), 100):
                response = await client.post(
                    "https://exp.host/--/api/v2/push/send",
                    json=messages[offset : offset + 100],
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                )
                response.raise_for_status()
                tickets = response.json().get("data", [])
                accepted += sum(ticket.get("status") == "ok" for ticket in tickets)
    except (httpx.HTTPError, ValueError, TypeError):
        logger.exception("Expo Push Service rejected a nearby offer notification batch.")
        return accepted
    return accepted
