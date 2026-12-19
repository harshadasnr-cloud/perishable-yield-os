"""MVP marketplace endpoints with merchant RBAC and tenant isolation."""

import secrets
import uuid
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException
from geoalchemy2.elements import WKTElement
from geoalchemy2 import Geography
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db_session
from app.api.rbac import require_merchant_access
from app.api.v1.auth import get_current_user
from app.api.customer_auth import get_current_customer
from app.services.booking_maintenance import expire_due_bookings, release_dining_inventory
from app.services.nearby_offer_notifications import notify_opted_in_nearby_customers
from app.models.capacity import CapacityAllocation, CapacityResource, CapacityWindow
from app.models.consumer import Consumer
from app.models.identity import Merchant, Store, User
from app.models.offer import FlashOffer
from app.models.payment import PaymentRefund, PaymentTransaction
from app.models.reservation import Reservation
from app.schemas.marketplace import (
    StoreCreate,
    ConsumerCreate,
    CapacityCreate,
    CapacityWindowCreate,
    OfferCreate,
    ReservationCreate,
    RedeemRequest,
)

router = APIRouter(prefix="/marketplace", tags=["Marketplace"])
logger = logging.getLogger(__name__)


def parse_uuid(value: str, field_name: str) -> uuid.UUID:
    """Convert an incoming string to UUID with a clear API error."""
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {field_name}",
        )


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------
# MERCHANTS
# ---------------------------------------------------------------------

@router.post("/merchants", status_code=403)
async def create_merchant():
    """
    Merchant creation must go through authenticated registration:
    POST /api/v1/auth/merchant/register
    """
    raise HTTPException(
        status_code=403,
        detail="Use the authenticated merchant registration endpoint.",
    )


# ---------------------------------------------------------------------
# STORES
# ---------------------------------------------------------------------

@router.post("/stores", status_code=201)
async def create_store(
    data: StoreCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    merchant_id = parse_uuid(data.merchant_id, "merchant ID")

    await require_merchant_access(
        merchant_id=merchant_id,
        allowed_roles={"owner", "manager"},
        user=user,
        db=db,
    )

    merchant = await db.get(Merchant, merchant_id)

    if merchant is None:
        raise HTTPException(status_code=404, detail="Merchant not found")

    store = Store(
        merchant_id=merchant.id,
        store_code=data.store_code,
        display_name=data.display_name,
        vertical=merchant.vertical,
        location=WKTElement(
            f"POINT({data.longitude} {data.latitude})",
            srid=4326,
        ),
        address_line=data.address_line,
        city=data.city,
        pincode=data.pincode,
        state_code=data.state_code,
    )

    db.add(store)
    await db.commit()
    await db.refresh(store)

    return {
        "id": str(store.id),
        "display_name": store.display_name,
        "merchant_id": str(store.merchant_id),
        "message": "Store created successfully",
    }


@router.get("/merchant/stores")
async def list_merchant_stores(
    merchant_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """List stores for a merchant after validating the caller's membership."""
    await require_merchant_access(
        merchant_id=merchant_id,
        allowed_roles={"owner", "manager", "staff", "viewer"},
        user=user,
        db=db,
    )
    result = await db.execute(
        select(Store)
        .where(Store.merchant_id == merchant_id, Store.is_active.is_(True))
        .order_by(Store.display_name)
    )
    return [
        {
            "id": str(store.id),
            "display_name": store.display_name,
            "city": store.city,
            "vertical": store.vertical,
        }
        for store in result.scalars().all()
    ]


# ---------------------------------------------------------------------
# CONSUMERS
# ---------------------------------------------------------------------

@router.post("/consumers", status_code=201)
async def create_consumer(
    data: ConsumerCreate,
    db: AsyncSession = Depends(get_db_session),
):
    raise HTTPException(
        status_code=403,
        detail="Consumer profiles are provisioned through the approved onboarding flow.",
    )


# ---------------------------------------------------------------------
# CAPACITY RESOURCES
# ---------------------------------------------------------------------

@router.post("/capacity", status_code=201)
async def create_capacity(
    data: CapacityCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    store_id = parse_uuid(data.store_id, "store ID")

    store = await db.get(Store, store_id)

    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")

    await require_merchant_access(
        merchant_id=store.merchant_id,
        allowed_roles={"owner", "manager"},
        user=user,
        db=db,
    )

    resource = CapacityResource(
        store_id=store.id,
        name=data.name,
        resource_type=data.resource_type,
        unit=data.unit,
    )

    db.add(resource)
    await db.commit()
    await db.refresh(resource)

    return {
        "id": str(resource.id),
        "name": resource.name,
        "store_id": str(resource.store_id),
        "message": "Capacity resource created",
    }


# ---------------------------------------------------------------------
# CAPACITY WINDOWS
# ---------------------------------------------------------------------

@router.post("/capacity/windows", status_code=201)
async def create_capacity_window(
    data: CapacityWindowCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    resource_id = parse_uuid(data.resource_id, "capacity resource ID")

    resource = await db.get(CapacityResource, resource_id)

    if resource is None:
        raise HTTPException(
            status_code=404,
            detail="Capacity resource not found",
        )

    store = await db.get(Store, resource.store_id)

    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")

    await require_merchant_access(
        merchant_id=store.merchant_id,
        allowed_roles={"owner", "manager"},
        user=user,
        db=db,
    )

    if data.ends_at <= data.starts_at:
        raise HTTPException(
            status_code=400,
            detail="End time must be after start time",
        )

    if data.total_capacity <= 0:
        raise HTTPException(
            status_code=400,
            detail="Total capacity must be greater than zero",
        )

    window = CapacityWindow(
        resource_id=resource.id,
        starts_at=data.starts_at,
        ends_at=data.ends_at,
        total_capacity=data.total_capacity,
        available_capacity=data.total_capacity,
    )

    db.add(window)
    await db.commit()
    await db.refresh(window)

    return {
        "id": str(window.id),
        "resource_id": str(window.resource_id),
        "total_capacity": window.total_capacity,
        "available_capacity": window.available_capacity,
        "message": "Capacity window created",
    }


# ---------------------------------------------------------------------
# CLEARANCE PRICING
# ---------------------------------------------------------------------

def calculate_discount(expires_at: datetime) -> Decimal:
    """Calculate a deterministic discount based on remaining offer time."""

    now = utc_now()

    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    hours_remaining = (expires_at - now).total_seconds() / 3600

    if hours_remaining <= 0:
        raise HTTPException(
            status_code=400,
            detail="Offer expiry must be in the future",
        )

    if hours_remaining <= 3:
        return Decimal("30.00")

    if hours_remaining <= 6:
        return Decimal("20.00")

    if hours_remaining <= 12:
        return Decimal("15.00")

    return Decimal("10.00")


# ---------------------------------------------------------------------
# CREATE FLASH OFFER
# ---------------------------------------------------------------------



@router.post("/offers", status_code=201)
async def create_offer(
    data: OfferCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    store_id = parse_uuid(data.store_id, "store ID")

    store = await db.get(Store, store_id)

    if not store:
        raise HTTPException(
            status_code=404,
            detail="Store not found",
        )

    await require_merchant_access(
        store.merchant_id,
        ["owner", "manager"],
        user,
        db,
    )

    now = utc_now()
    starts_at = data.starts_at
    expires_at = data.expires_at

    if starts_at.tzinfo is None:
        starts_at = starts_at.replace(tzinfo=timezone.utc)

    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if starts_at <= now:
        raise HTTPException(
            status_code=400,
            detail="Offer start time must be in the future",
        )

    if expires_at <= starts_at:
        raise HTTPException(
            status_code=400,
            detail="Offer expiry must be after its start time",
        )

    offer_price = (
        data.original_price
        * (Decimal("100") - data.discount_percent)
        / Decimal("100")
    ).quantize(Decimal("0.01"))

    offer = FlashOffer(
        store_id=store.id,
        title=data.title,
        description=data.description,
        original_price=data.original_price,
        offer_price=offer_price,
        discount_percent=data.discount_percent,
        quantity_available=data.quantity_available,
        quantity_reserved=0,
        starts_at=starts_at,
        expires_at=expires_at,
        status="active",
    )

    db.add(offer)
    await db.commit()
    await db.refresh(offer)

    try:
        await notify_opted_in_nearby_customers(db, offer, store)
    except Exception:
        # Offer publishing has already committed. Push delivery must not roll back
        # or make the merchant's successful publish request fail.
        logger.exception("Nearby push delivery failed for published offer %s", offer.id)

    return {
        "id": str(offer.id),
        "title": offer.title,
        "original_price": str(offer.original_price),
        "offer_price": str(offer.offer_price),
        "discount_percent": str(offer.discount_percent),
        "status": offer.status,
        "message": "Flash offer published",
    }


# ---------------------------------------------------------------------
# PUBLIC MARKETPLACE DISCOVERY
# ---------------------------------------------------------------------

@router.get("/offers")
async def list_offers(
    q: str | None = None,
    city: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    radius_meters: int = 25000,
    sort_by: str = "expiry",
    db: AsyncSession = Depends(get_db_session),
):
    now = utc_now()

    statement = (
        select(FlashOffer, Store)
        .join(Store, FlashOffer.store_id == Store.id)
        .where(
            FlashOffer.status == "active",
            FlashOffer.starts_at <= now,
            FlashOffer.expires_at > now,
            FlashOffer.quantity_reserved < FlashOffer.quantity_available,
            Store.is_active.is_(True),
            Store.vertical == "restaurant",
        )
    )
    if q:
        statement = statement.where(
            FlashOffer.title.ilike(f"%{q.strip()}%")
            | Store.display_name.ilike(f"%{q.strip()}%")
        )
    if city:
        statement = statement.where(Store.city.ilike(city.strip()))
    if latitude is not None and longitude is not None:
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise HTTPException(status_code=422, detail="Invalid location coordinates.")
        point = func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326).cast(
            Geography(geometry_type="POINT", srid=4326)
        )
        statement = statement.where(
            func.ST_DWithin(Store.location, point, min(max(radius_meters, 100), 100000))
        )
        statement = statement.order_by(func.ST_Distance(Store.location, point))
    if sort_by == "price":
        statement = statement.order_by(FlashOffer.offer_price.asc())
    elif sort_by == "discount":
        statement = statement.order_by(FlashOffer.discount_percent.desc())
    elif sort_by == "expiry":
        statement = statement.order_by(FlashOffer.expires_at.asc())
    else:
        raise HTTPException(status_code=422, detail="sort_by must be expiry, price or discount.")
    result = await db.execute(statement)

    return [
        {
            "id": str(offer.id),
            "title": offer.title,
            "store_name": store.display_name,
            "city": store.city,
            "original_price": str(offer.original_price),
            "offer_price": str(offer.offer_price),
            "discount_percent": str(offer.discount_percent),
            "remaining_quantity": (
                offer.quantity_available - offer.quantity_reserved
            ),
            "expires_at": offer.expires_at.isoformat(),
            "store_id": str(store.id),
            "vertical": store.vertical,
        }
        for offer, store in result.all()
    ]


@router.get("/stores")
async def list_dining_stores(
    q: str | None = None,
    city: str | None = None,
    db: AsyncSession = Depends(get_db_session),
):
    statement = select(Store).where(Store.is_active.is_(True), Store.vertical == "restaurant")
    if q:
        statement = statement.where(Store.display_name.ilike(f"%{q.strip()}%"))
    if city:
        statement = statement.where(Store.city.ilike(city.strip()))
    result = await db.execute(statement.order_by(Store.display_name))
    return [
        {"id": str(store.id), "name": store.display_name, "city": store.city,
         "address": store.address_line, "vertical": store.vertical}
        for store in result.scalars().all()
    ]


@router.get("/stores/{store_id}")
async def get_dining_store(store_id: uuid.UUID, db: AsyncSession = Depends(get_db_session)):
    store = await db.get(Store, store_id)
    if store is None or not store.is_active or store.vertical != "restaurant":
        raise HTTPException(status_code=404, detail="Restaurant not found.")
    offers = await db.execute(
        select(FlashOffer).where(
            FlashOffer.store_id == store.id, FlashOffer.status == "active",
            FlashOffer.starts_at <= utc_now(), FlashOffer.expires_at > utc_now(),
        ).order_by(FlashOffer.expires_at)
    )
    return {
        "id": str(store.id), "name": store.display_name, "city": store.city,
        "address": store.address_line,
        "offers": [{"id": str(row.id), "title": row.title, "description": row.description,
                    "original_price": str(row.original_price), "offer_price": str(row.offer_price),
                    "discount_percent": str(row.discount_percent), "expires_at": row.expires_at.isoformat()}
                   for row in offers.scalars().all()],
    }


@router.get("/offers/{offer_id}/slots")
async def list_offer_slots(offer_id: uuid.UUID, db: AsyncSession = Depends(get_db_session)):
    offer = await db.get(FlashOffer, offer_id)
    if offer is None:
        raise HTTPException(status_code=404, detail="Offer not found.")
    now = utc_now()
    if (offer.status != "active" or offer.starts_at > now or offer.expires_at <= now
            or offer.quantity_reserved >= offer.quantity_available):
        return []
    result = await db.execute(
        select(CapacityWindow, CapacityResource)
        .join(CapacityResource, CapacityResource.id == CapacityWindow.resource_id)
        .join(Store, Store.id == CapacityResource.store_id)
        .where(CapacityResource.store_id == offer.store_id,
               CapacityResource.is_active.is_(True),
               CapacityResource.resource_type == "table",
               Store.is_active.is_(True),
               Store.vertical == "restaurant",
               CapacityWindow.starts_at > now,
               CapacityWindow.available_capacity > 0,
               CapacityWindow.starts_at >= offer.starts_at,
               CapacityWindow.ends_at <= offer.expires_at)
        .order_by(CapacityWindow.starts_at)
    )
    return [{"id": str(window.id), "resource": resource.name,
             "starts_at": window.starts_at.isoformat(), "ends_at": window.ends_at.isoformat(),
             "available_capacity": window.available_capacity}
            for window, resource in result.all()]


@router.get("/offers/{offer_id}")
async def get_offer(offer_id: uuid.UUID, db: AsyncSession = Depends(get_db_session)):
    result = await db.execute(
        select(FlashOffer, Store)
        .join(Store, Store.id == FlashOffer.store_id)
        .where(FlashOffer.id == offer_id, Store.is_active.is_(True), Store.vertical == "restaurant")
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Offer not found.")
    offer, store = row
    return {"id": str(offer.id), "title": offer.title, "description": offer.description,
            "store_id": str(store.id), "store_name": store.display_name, "city": store.city,
            "address": store.address_line, "original_price": str(offer.original_price),
            "offer_price": str(offer.offer_price), "discount_percent": str(offer.discount_percent),
            "remaining_quantity": max(0, offer.quantity_available - offer.quantity_reserved),
            "starts_at": offer.starts_at.isoformat(), "expires_at": offer.expires_at.isoformat(),
            "terms": "Valid for the selected time slot. Booking is held for up to 15 minutes and payment is simulated."}


# ---------------------------------------------------------------------
# CUSTOMER DINING BOOKINGS (demo-authenticated, PostgreSQL transactions)
# ---------------------------------------------------------------------

async def _release_dining_inventory(db: AsyncSession, reservation: Reservation) -> None:
    """Release one held/confirmed allocation exactly once under row locks."""
    await release_dining_inventory(db, reservation)


async def _expire_due_dining_holds(db: AsyncSession, limit: int = 100) -> None:
    """Bounded opportunistic expiry; never scans booking history."""
    await expire_due_bookings(db, batch_size=limit)


def _dining_booking_response(reservation: Reservation, amount: Decimal | None = None) -> dict:
    return {
        "reservation_id": str(reservation.id),
        "reservation_code": reservation.reservation_code,
        "status": reservation.status,
        "quantity": reservation.quantity,
        "amount_due": str(amount) if amount is not None else None,
        "qr_payload": reservation.reservation_code,
        "simulated_payment_only": True,
    }


@router.post("/offers/{offer_id}/reserve", status_code=201)
async def reserve_offer(
    offer_id: uuid.UUID,
    data: ReservationCreate,
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
    consumer: Consumer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db_session),
):
    await _expire_due_dining_holds(db)
    # Recheck idempotency after taking the inventory lock; concurrent retries
    # with the same key therefore observe the committed first reservation.
    result = await db.execute(select(FlashOffer).where(FlashOffer.id == offer_id).with_for_update())
    offer = result.scalar_one_or_none()
    if offer is None:
        raise HTTPException(status_code=404, detail="Offer not found.")
    duplicate = await db.execute(select(Reservation).where(
        Reservation.consumer_id == consumer.id,
        Reservation.idempotency_key == idempotency_key,
    ))
    existing = duplicate.scalar_one_or_none()
    if existing is not None:
        if existing.offer_id != offer.id or existing.quantity != data.quantity or existing.capacity_window_id != parse_uuid(data.capacity_window_id, "capacity window ID"):
            raise HTTPException(status_code=409, detail="Idempotency key was already used for a different booking.")
        await db.commit()
        return _dining_booking_response(existing, offer.offer_price * existing.quantity)

    now = utc_now()
    if offer.status != "active" or offer.starts_at > now or offer.expires_at <= now:
        raise HTTPException(status_code=400, detail="Offer is not currently available.")
    window_id = parse_uuid(data.capacity_window_id, "capacity window ID")
    window_result = await db.execute(
        select(CapacityWindow, CapacityResource)
        .join(CapacityResource, CapacityResource.id == CapacityWindow.resource_id)
        .where(CapacityWindow.id == window_id)
        .with_for_update(of=CapacityWindow)
    )
    window_row = window_result.one_or_none()
    if window_row is None:
        raise HTTPException(status_code=404, detail="Capacity slot not found.")
    window, resource = window_row
    if (resource.store_id != offer.store_id or not resource.is_active or resource.resource_type != "table"
            or window.starts_at <= now or window.ends_at <= window.starts_at
            or window.starts_at < offer.starts_at or window.ends_at > offer.expires_at):
        raise HTTPException(status_code=409, detail="Capacity slot is unavailable for this offer.")
    if data.quantity > min(window.available_capacity, offer.quantity_available - offer.quantity_reserved):
        raise HTTPException(status_code=409, detail="Not enough capacity remains.")

    reservation = Reservation(
        consumer_id=consumer.id, offer_id=offer.id, capacity_window_id=window.id,
        idempotency_key=idempotency_key, quantity=data.quantity,
        reservation_code=secrets.token_urlsafe(18), status="pending",
        expires_at=min(offer.expires_at, window.starts_at, now + timedelta(minutes=15)),
    )
    offer.quantity_reserved += data.quantity
    window.available_capacity -= data.quantity
    if offer.quantity_reserved >= offer.quantity_available:
        offer.status = "sold_out"
    db.add(reservation)
    await db.flush()
    db.add(CapacityAllocation(window_id=window.id, reservation_id=reservation.id, quantity=data.quantity, status="held"))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Booking request conflicted with another attempt.") from None
    return _dining_booking_response(reservation, offer.offer_price * data.quantity)


@router.post("/reservations/{reservation_id}/pay")
async def simulate_payment(
    reservation_id: uuid.UUID,
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
    consumer: Consumer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db_session),
):
    result = await db.execute(select(Reservation).where(Reservation.id == reservation_id).with_for_update())
    reservation = result.scalar_one_or_none()
    if reservation is None or reservation.consumer_id != consumer.id:
        raise HTTPException(status_code=404, detail="Reservation not found.")
    existing_result = await db.execute(select(PaymentTransaction).where(PaymentTransaction.reservation_id == reservation.id).with_for_update())
    existing = existing_result.scalar_one_or_none()
    if existing is not None:
        if existing.idempotency_key != idempotency_key:
            raise HTTPException(status_code=409, detail="Reservation payment was already processed.")
        return {"payment_id": str(existing.id), "payment_status": existing.status,
                "reservation_status": reservation.status, "reservation_code": reservation.reservation_code,
                "simulated": True}
    if reservation.status != "pending":
        raise HTTPException(status_code=400, detail="Reservation is not awaiting payment.")
    if reservation.expires_at <= utc_now():
        reservation.status = "expired"
        await _release_dining_inventory(db, reservation)
        await db.commit()
        raise HTTPException(status_code=410, detail="Reservation has expired.")
    offer = await db.get(FlashOffer, reservation.offer_id)
    if offer is None:
        raise HTTPException(status_code=404, detail="Offer not found.")
    payment = PaymentTransaction(
        reservation_id=reservation.id, idempotency_key=idempotency_key,
        amount=offer.offer_price * reservation.quantity, currency="INR", provider="mock",
        provider_reference=f"MOCK-{secrets.token_hex(12).upper()}", status="success",
    )
    reservation.status = "confirmed"
    allocation_result = await db.execute(select(CapacityAllocation).where(CapacityAllocation.reservation_id == reservation.id).with_for_update())
    allocation = allocation_result.scalar_one_or_none()
    if allocation is not None:
        allocation.status = "confirmed"
    db.add(payment)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Payment request conflicted with another attempt.") from None
    return {"payment_id": str(payment.id), "payment_status": "success",
            "reservation_status": "confirmed", "reservation_code": reservation.reservation_code,
            "qr_payload": reservation.reservation_code, "simulated": True}


@router.get("/reservations")
async def list_customer_reservations(
    consumer: Consumer = Depends(get_current_customer), db: AsyncSession = Depends(get_db_session)
):
    result = await db.execute(
        select(Reservation, FlashOffer, Store, CapacityWindow)
        .join(FlashOffer, FlashOffer.id == Reservation.offer_id)
        .join(Store, Store.id == FlashOffer.store_id)
        .outerjoin(CapacityWindow, CapacityWindow.id == Reservation.capacity_window_id)
        .where(Reservation.consumer_id == consumer.id)
        .order_by(Reservation.created_at.desc()).limit(100)
    )
    return [
        {
            "id": str(row.id), "code": row.reservation_code, "status": row.status,
            "quantity": row.quantity, "offer_title": offer.title, "store_name": store.display_name,
            "created_at": row.created_at.isoformat(),
            "starts_at": window.starts_at.isoformat() if window else None,
            "ends_at": window.ends_at.isoformat() if window else None,
            "amount": str(offer.offer_price * row.quantity),
            "qr_payload": row.reservation_code,
        }
        for row, offer, store, window in result.all()
    ]


@router.get("/reservations/{reservation_id}")
async def get_customer_reservation(
    reservation_id: uuid.UUID, consumer: Consumer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db_session),
):
    result = await db.execute(
        select(Reservation, FlashOffer, Store, CapacityWindow)
        .join(FlashOffer, FlashOffer.id == Reservation.offer_id)
        .join(Store, Store.id == FlashOffer.store_id)
        .outerjoin(CapacityWindow, CapacityWindow.id == Reservation.capacity_window_id)
        .where(Reservation.id == reservation_id, Reservation.consumer_id == consumer.id)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Reservation not found.")
    booking, offer, store, window = row
    return {"id": str(booking.id), "code": booking.reservation_code, "status": booking.status,
            "quantity": booking.quantity, "offer_title": offer.title, "store_name": store.display_name,
            "starts_at": window.starts_at.isoformat() if window else None,
            "ends_at": window.ends_at.isoformat() if window else None,
            "amount": str(offer.offer_price * booking.quantity), "expires_at": booking.expires_at.isoformat(),
            "qr_payload": booking.reservation_code, "simulated_payment_only": True}


@router.post("/reservations/{reservation_id}/cancel")
async def cancel_customer_reservation(
    reservation_id: uuid.UUID, consumer: Consumer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db_session),
):
    result = await db.execute(select(Reservation).where(Reservation.id == reservation_id).with_for_update())
    reservation = result.scalar_one_or_none()
    if reservation is None or reservation.consumer_id != consumer.id:
        raise HTTPException(status_code=404, detail="Reservation not found.")
    if reservation.status not in {"pending", "confirmed"}:
        raise HTTPException(status_code=409, detail="This reservation can no longer be canceled.")
    if reservation.capacity_window_id is not None:
        window = await db.get(CapacityWindow, reservation.capacity_window_id)
        if window is not None and window.starts_at <= utc_now():
            raise HTTPException(status_code=409, detail="Reservations cannot be canceled after the slot starts.")
    if reservation.status == "confirmed":
        payment_result = await db.execute(select(PaymentTransaction).where(PaymentTransaction.reservation_id == reservation.id).with_for_update())
        payment = payment_result.scalar_one_or_none()
        if payment is not None and payment.status == "success":
            payment.status = "refunded"
            db.add(PaymentRefund(payment_id=payment.id, amount=payment.amount, reason="Customer cancellation", status="success", provider_reference=f"MOCK-REFUND-{secrets.token_hex(10).upper()}"))
    reservation.status = "cancelled"
    await _release_dining_inventory(db, reservation)
    await db.commit()
    return {"id": str(reservation.id), "status": "cancelled", "refund_mode": "simulated_if_paid"}


# ---------------------------------------------------------------------
# MERCHANT RESERVATION REDEMPTION
# ---------------------------------------------------------------------

@router.get("/merchant/reservations")
async def list_merchant_reservations(
    merchant_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """List reservation details for stores belonging to the authenticated merchant."""
    await require_merchant_access(
        merchant_id=merchant_id,
        allowed_roles={"owner", "manager", "staff", "viewer"},
        user=user,
        db=db,
    )
    result = await db.execute(
        select(Reservation, FlashOffer, Store, CapacityWindow)
        .join(FlashOffer, Reservation.offer_id == FlashOffer.id)
        .join(Store, FlashOffer.store_id == Store.id)
        .outerjoin(CapacityWindow, CapacityWindow.id == Reservation.capacity_window_id)
        .where(Store.merchant_id == merchant_id)
        .order_by(Reservation.created_at.desc())
        .limit(200)
    )
    return [
        {
            "id": str(reservation.id),
            "reservation_code": reservation.reservation_code,
            "status": reservation.status,
            "quantity": reservation.quantity,
            "offer_title": offer.title,
            "store_name": store.display_name,
            "starts_at": window.starts_at.isoformat() if window else None,
            "ends_at": window.ends_at.isoformat() if window else None,
            "created_at": reservation.created_at.isoformat(),
            "redeemed_at": reservation.redeemed_at.isoformat() if reservation.redeemed_at else None,
            "amount": str(offer.offer_price * reservation.quantity),
        }
        for reservation, offer, store, window in result.all()
    ]


@router.post("/reservations/redeem")
async def redeem_reservation(
    data: RedeemRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    result = await db.execute(
        select(Reservation, FlashOffer, Store)
        .join(FlashOffer, Reservation.offer_id == FlashOffer.id)
        .join(Store, FlashOffer.store_id == Store.id)
        .where(
            Reservation.reservation_code == data.reservation_code,
        )
        .with_for_update(of=Reservation)
    )

    row = result.one_or_none()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Reservation code not found",
        )

    reservation, offer, store = row

    await require_merchant_access(
        merchant_id=store.merchant_id,
        allowed_roles={"owner", "manager", "staff"},
        user=user,
        db=db,
    )

    if reservation.status != "confirmed":
        raise HTTPException(
            status_code=400,
            detail="Reservation is not confirmed or was already redeemed",
        )

    reservation.status = "redeemed"
    reservation.redeemed_at = utc_now()

    await db.commit()

    return {
        "reservation_code": reservation.reservation_code,
        "status": "redeemed",
        "message": "Redemption successful",
    }


# ---------------------------------------------------------------------
# MERCHANT ANALYTICS
# ---------------------------------------------------------------------

@router.get("/analytics/summary")
async def get_analytics_summary(
    merchant_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Return analytics for one merchant only.
    Owner, manager and viewer roles can access these metrics.
    """

    await require_merchant_access(
        merchant_id=merchant_id,
        allowed_roles={"owner", "manager", "viewer"},
        user=user,
        db=db,
    )

    # Offer and inventory metrics for this merchant.
    offer_result = await db.execute(
        select(
            func.count(FlashOffer.id),
            func.coalesce(func.sum(FlashOffer.quantity_available), 0),
            func.coalesce(func.sum(FlashOffer.quantity_reserved), 0),
            func.coalesce(
                func.sum(
                    case(
                        (FlashOffer.status == "active", 1),
                        else_=0,
                    )
                ),
                0,
            ),
        )
        .join(Store, FlashOffer.store_id == Store.id)
        .where(Store.merchant_id == merchant_id)
    )

    (
        total_offers,
        total_inventory,
        reserved_units,
        active_offers,
    ) = offer_result.one()

    # Reservation metrics for this merchant.
    reservation_result = await db.execute(
        select(
            func.count(Reservation.id),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Reservation.status.in_(("confirmed", "redeemed")),
                            Reservation.quantity,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Reservation.status == "redeemed",
                            Reservation.quantity,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Reservation.status == "pending",
                            Reservation.quantity,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
        )
        .join(FlashOffer, Reservation.offer_id == FlashOffer.id)
        .join(Store, FlashOffer.store_id == Store.id)
        .where(Store.merchant_id == merchant_id)
    )

    (
        total_reservations,
        confirmed_units,
        redeemed_units,
        pending_units,
    ) = reservation_result.one()

    # Successful simulated payment metrics for this merchant.
    payment_result = await db.execute(
        select(
            func.count(PaymentTransaction.id),
            func.coalesce(func.sum(PaymentTransaction.amount), 0),
        )
        .join(
            Reservation,
            PaymentTransaction.reservation_id == Reservation.id,
        )
        .join(FlashOffer, Reservation.offer_id == FlashOffer.id)
        .join(Store, FlashOffer.store_id == Store.id)
        .where(
            Store.merchant_id == merchant_id,
            PaymentTransaction.status == "success",
        )
    )

    successful_payments, simulated_revenue = payment_result.one()

    # Capacity window metrics give merchants a live inventory snapshot alongside
    # offer and booking totals. Only windows belonging to this merchant are read.
    capacity_result = await db.execute(
        select(
            func.coalesce(func.sum(CapacityWindow.total_capacity), 0),
            func.coalesce(func.sum(CapacityWindow.available_capacity), 0),
            func.count(CapacityWindow.id),
        )
        .join(CapacityResource, CapacityWindow.resource_id == CapacityResource.id)
        .join(Store, CapacityResource.store_id == Store.id)
        .where(Store.merchant_id == merchant_id, CapacityWindow.ends_at > utc_now())
    )
    total_capacity, available_capacity, capacity_windows = capacity_result.one()

    return {
        "merchant_id": str(merchant_id),
        "total_offers": int(total_offers),
        "active_offers": int(active_offers),
        "total_inventory_units": int(total_inventory),
        "reserved_units": int(reserved_units),
        "pending_units": int(pending_units),
        "confirmed_units": int(confirmed_units),
        "redeemed_units": int(redeemed_units),
        "total_reservations": int(total_reservations),
        "successful_payments": int(successful_payments),
        "simulated_revenue_inr": str(simulated_revenue),
        "upcoming_capacity_units": int(total_capacity),
        "available_capacity_units": int(available_capacity),
        "upcoming_capacity_windows": int(capacity_windows),
    }


@router.get("/analytics/forecast")
async def get_demand_forecast(
    merchant_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Return a transparent booking-demand baseline from the merchant's own history.

    This intentionally reports a simple recent-vs-prior 28-day trend, not an
    ML-trained prediction. It does not mutate prices or inventory.
    """
    await require_merchant_access(
        merchant_id=merchant_id,
        allowed_roles={"owner", "manager", "viewer"},
        user=user,
        db=db,
    )

    now = utc_now()
    recent_start = now - timedelta(days=7)
    history_start = now - timedelta(days=28)
    result = await db.execute(
        select(
            func.coalesce(
                func.sum(case((Reservation.created_at >= recent_start, Reservation.quantity), else_=0)),
                0,
            ),
            func.coalesce(
                func.sum(case((Reservation.created_at < recent_start, Reservation.quantity), else_=0)),
                0,
            ),
            func.count(Reservation.id),
        )
        .join(FlashOffer, Reservation.offer_id == FlashOffer.id)
        .join(Store, FlashOffer.store_id == Store.id)
        .where(
            Store.merchant_id == merchant_id,
            Reservation.created_at >= history_start,
            Reservation.status.in_(("confirmed", "redeemed")),
        )
    )
    recent_units, prior_21_day_units, observations = result.one()
    recent_daily = float(recent_units) / 7
    prior_daily = float(prior_21_day_units) / 21
    trend = "rising" if recent_daily > prior_daily * 1.1 else (
        "falling" if recent_daily < prior_daily * 0.9 else "steady"
    )
    # Offer-level projections use only this merchant's confirmed/redeemed
    # bookings from the same 28-day window. They are transparent rate
    # estimates, not an ML model, and never update offer prices.
    offer_result = await db.execute(
        select(
            FlashOffer.id,
            FlashOffer.title,
            FlashOffer.offer_price,
            FlashOffer.quantity_available,
            FlashOffer.quantity_reserved,
            FlashOffer.expires_at,
            func.coalesce(func.sum(Reservation.quantity), 0),
            func.count(Reservation.id),
        )
        .join(Store, FlashOffer.store_id == Store.id)
        .outerjoin(
            Reservation,
            (Reservation.offer_id == FlashOffer.id)
            & (Reservation.created_at >= history_start)
            & (Reservation.status.in_(("confirmed", "redeemed"))),
        )
        .where(
            Store.merchant_id == merchant_id,
            FlashOffer.status == "active",
            FlashOffer.expires_at > now,
        )
        .group_by(FlashOffer.id)
        .order_by(FlashOffer.expires_at.asc())
    )

    pricing_recommendations = []
    for (
        offer_id,
        title,
        offer_price,
        quantity_available,
        quantity_reserved,
        expires_at,
        booked_units,
        offer_observations,
    ) in offer_result.all():
        remaining_units = max(0, int(quantity_available) - int(quantity_reserved))
        days_to_expiry = max(0.0, (expires_at - now).total_seconds() / 86400)
        daily_rate = float(booked_units) / 28
        projected_demand = round(daily_rate * days_to_expiry, 2)
        projected_sell_through_pct = (
            round(min(100.0, projected_demand / remaining_units * 100), 1)
            if remaining_units
            else 100.0
        )

        if remaining_units == 0:
            action = "sold_out_or_fully_reserved"
            reason = "No sellable inventory remains."
            markdown_pct = 0
        elif int(offer_observations) < 3:
            action = "collect_more_data"
            reason = "Fewer than 3 completed bookings in the last 28 days; there is not enough offer history for pricing guidance."
            markdown_pct = 0
        elif projected_sell_through_pct >= 80:
            action = "hold_price"
            reason = "Recent booking pace projects strong sell-through before expiry."
            markdown_pct = 0
        elif days_to_expiry <= 1 and projected_sell_through_pct < 50:
            action = "review_small_markdown"
            reason = "Expiry is within 24 hours and recent booking pace projects low sell-through."
            markdown_pct = 5
        elif days_to_expiry <= 3 and projected_sell_through_pct < 30:
            action = "review_small_markdown"
            reason = "Expiry is within 3 days and recent booking pace projects low sell-through."
            markdown_pct = 3
        else:
            action = "hold_and_review"
            reason = "Current demand signal does not justify a markdown recommendation."
            markdown_pct = 0

        pricing_recommendations.append({
            "offer_id": str(offer_id),
            "title": title,
            "current_offer_price_inr": str(offer_price),
            "remaining_units": remaining_units,
            "days_to_expiry": round(days_to_expiry, 2),
            "booked_units_last_28_days": int(booked_units),
            "projected_demand_until_expiry_units": projected_demand,
            "projected_sell_through_pct": projected_sell_through_pct,
            "action": action,
            "suggested_markdown_pct": markdown_pct,
            "reason": reason,
            "cost_and_margin_checked": False,
            "guardrail": "Check product cost and the store margin floor before applying any markdown. This is advisory only; no price was changed.",
        })

    return {
        "merchant_id": str(merchant_id),
        "forecast_window_days": 7,
        "projected_booked_units": round(recent_daily * 7, 2),
        "recent_7_day_booked_units": int(recent_units),
        "prior_21_day_booked_units": int(prior_21_day_units),
        "trend": trend,
        "confidence": "low" if int(observations) < 30 else "moderate",
        "method": "transparent_recent_rate_baseline",
        "observations": int(observations),
        "pricing_method": "rule_based_sell_through_advisory",
        "pricing_recommendations": pricing_recommendations,
        "automated_price_changes": False,
    }
