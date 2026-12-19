from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PushDeviceRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expo_push_token: str = Field(
        min_length=20,
        max_length=512,
        pattern=r"^(Expo|Exponent)PushToken\[[A-Za-z0-9_-]+\]$",
    )
    platform: Literal["android", "ios"]


class PushDeviceRemoval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expo_push_token: str = Field(min_length=20, max_length=512)


class NearbyAlertPreferenceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    # A six-character geohash is a coarse neighbourhood cell (~1.2 km).
    # Exact latitude/longitude is intentionally never accepted here.
    neighborhood_geohash: str | None = Field(
        default=None,
        min_length=6,
        max_length=6,
        pattern=r"^[0123456789bcdefghjkmnpqrstuvwxyz]{6}$",
    )
