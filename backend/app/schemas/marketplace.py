
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MerchantCreate(BaseModel):
    legal_name: str
    brand_name: str
    vertical: str = "restaurant"


class StoreCreate(BaseModel):
    merchant_id: str
    store_code: str
    display_name: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    address_line: str | None = None
    city: str | None = None
    pincode: str | None = None
    state_code: str | None = None


class ConsumerCreate(BaseModel):
    pseudo_id: str
    phone_hmac: str


class CapacityCreate(BaseModel):
    store_id: str
    name: str
    resource_type: str = "table"
    unit: str = "table"


class CapacityWindowCreate(BaseModel):
    resource_id: str
    starts_at: datetime
    ends_at: datetime
    total_capacity: int = Field(gt=0)



class OfferCreate(BaseModel):
    store_id: str
    title: str
    description: str | None = None
    original_price: Decimal = Field(gt=0)
    discount_percent: Decimal = Field(gt=0, le=90, decimal_places=2)
    quantity_available: int = Field(gt=0)
    starts_at: datetime
    expires_at: datetime


class ReservationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: int = Field(default=1, gt=0)
    capacity_window_id: str


class MovieBookingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    showtime_id: str
    seat_ids: list[str] = Field(min_length=1, max_length=10)

    @field_validator("seat_ids")
    @classmethod
    def validate_unique_seats(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("Seat selections must be unique.")
        return value


class RedeemRequest(BaseModel):
    reservation_code: str
