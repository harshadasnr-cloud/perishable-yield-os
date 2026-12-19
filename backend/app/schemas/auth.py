
"""Request and response schemas for authentication."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MerchantVertical = Literal[
    "restaurant",
    "hotel",
    "cinema",
    "event",
    "salon",
    "multi",
]

class MerchantRegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=255)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=12, max_length=128)
    legal_name: str = Field(min_length=2, max_length=255)
    brand_name: str = Field(min_length=2, max_length=255)
    vertical: MerchantVertical = "restaurant"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()
        if (
            value.count("@") != 1
            or " " in value
            or "." not in value.rsplit("@", 1)[-1]
        ):
            raise ValueError("Enter a valid email address.")
        return value

    @field_validator("full_name", "legal_name", "brand_name")
    @classmethod
    def clean_text(cls, value: str) -> str:
        return value.strip()

class MerchantLoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()

class CustomerDemoLoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()

class MerchantMembershipResponse(BaseModel):
    merchant_id: str
    brand_name: str
    merchant_status: str
    role: str
    membership_active: bool

class AuthUserResponse(BaseModel):
    id: str
    email: str
    full_name: str | None
    is_ops_admin: bool
    memberships: list[MerchantMembershipResponse] = []

class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: AuthUserResponse
