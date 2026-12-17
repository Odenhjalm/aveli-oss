
from typing import Literal
from uuid import UUID
from pydantic import (
    BaseModel,
    ConfigDict,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
)


class CommandWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    command_id: UUID


class ContactWrite(CommandWrite):
    expected_revision: UUID | None
    provider_given_name: StrictStr
    phone_number: StrictStr

    @field_validator("provider_given_name")
    @classmethod
    def given_name(cls, value):
        value = " ".join(value.split())
        if not value or len(value) > 120 or any(ord(c) < 32 for c in value):
            raise ValueError("invalid")
        return value

    @field_validator("phone_number")
    @classmethod
    def phone(cls, value):
        return normalize_telephone(value)


def normalize_telephone(value: str) -> str:
    import re

    # International form is explicit; no guessed Swedish country prefix.
    value = re.sub(r"[ ()-]", "", value.strip())
    if not re.fullmatch(r"\+[1-9][0-9]{6,14}", value):
        raise ValueError("invalid")
    return value


class LinkWrite(CommandWrite):
    expected_link_ref: UUID | None
    mode: Literal["issue_new", "rotate_current"]


class SlotWrite(CommandWrite):
    starts_at: StrictStr
    duration_minutes: StrictInt


class BookingTermsAcceptance(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    accepted: StrictBool
    version_id: StrictStr
    sha256: StrictStr


class BookingAccept(CommandWrite):
    slot_ref: UUID
    rebooks_booking_ref: UUID | None = None
    terms_acceptance: BookingTermsAcceptance | None = None
