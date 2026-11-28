"""Validated incident data models."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Category = Literal[
    "road_accident",
    "possible_visible_injury",
    "fire_smoke",
    "other_hazard",
    "no_clear_emergency",
    "uncertain",
]

IncidentStatus = Literal["new", "reviewing", "resolved", "closed"]

WitnessAnswers = dict[str, Any]


class IncidentCreate(BaseModel):
    """Fields accepted when a citizen submits a report."""

    model_config = ConfigDict(extra="forbid")

    category: Category
    ai_summary: str = Field(min_length=1, max_length=1000)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    needs_human_review: bool = True
    latitude: float | None = Field(ge=-90.0, le=90.0)
    longitude: float | None = Field(ge=-180.0, le=180.0)
    address: str | None = Field(default=None, max_length=500)
    witness_answers: WitnessAnswers = Field(default_factory=dict)
    image_reference: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def coordinates_must_be_a_pair(self) -> "IncidentCreate":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError(
                "latitude and longitude must both be numbers or both be null"
            )
        return self


class IncidentStatusUpdate(BaseModel):
    """Status change requested by an operator."""

    model_config = ConfigDict(extra="forbid")

    status: IncidentStatus


class NotificationStatusUpdate(BaseModel):
    """Allowed status changes from the browser call interface."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["answered", "declined", "ended", "completed", "failed"]


    
