"""Private company-session projections and the optional checkout preparation text."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictStr


def normalize_preparation_answer(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Svaret måste vara text.")
    value = value.strip()
    if len(value) > 1000:
        raise ValueError("Svaret får innehålla högst 1000 tecken.")
    return value or None


OptionalPreparationAnswer = Annotated[
    StrictStr | None, BeforeValidator(normalize_preparation_answer)
]


class PerformerDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    order_id: UUID
    buyer_display_name: str | None
    telephone: str | None = Field(repr=False)
    question: str | None = Field(repr=False)
    answer: str | None = Field(repr=False)
    preparation_state: Literal[
        "not_configured", "unanswered", "answered", "unavailable"
    ]
    contact_available: bool
