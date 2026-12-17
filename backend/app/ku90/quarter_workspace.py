"""Read-only finance workspace for the isolated KU90 exercise."""

from base64 import b64encode
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Annotated
from uuid import UUID
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, ConfigDict, Field, model_validator

TEMPLATES = Environment(
    loader=FileSystemLoader(Path(__file__).parent), autoescape=select_autoescape()
)
Reference = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]*-[0-9]{2,6}$")]


class Kind(str, Enum):
    paid = "Köparbetalning"
    credited = "Tillgodoräknad säljarersättning"
    fee = "Uttagen provision"
    payout = "Bankutbetalning"
    refund = "Verifierad full retur till köparen"
    reversal = "Säljarens hela ersättningsrätt upphör"
    fee_credit = "Hela provisionen krediteras"
    debt = "Misslyckat återtag, öppen fordran"
    recovery = "Verifierad återvinning av fordran"


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: Reference
    datum: date
    typ: Kind
    belopp: Annotated[int, Field(strict=True, ge=0)]
    ursprung: Reference | None = None
    antal: Annotated[int, Field(strict=True, ge=0)] | None = None
    innehallen_skatt: Annotated[int, Field(strict=True, ge=0)] | None = None


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Amount, number of services, fee and withheld tax, in that order.
    before: list[tuple[int, int, int, int]] = Field(min_length=4, max_length=4)
    corrected: list[tuple[int, int, int, int]] = Field(min_length=4, max_length=4)


class Booking(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bokning: Reference
    kopare: Reference | None = None
    tjanst: str | None = Field(default=None, max_length=80)
    saljare: Reference
    rapport: Report | None = None
    handelser: list[Event] = Field(min_length=1)

    @model_validator(mode="after")
    def event_sources(self):
        seen = {}
        parent = {
            Kind.paid: None,
            Kind.credited: Kind.paid,
            Kind.fee: Kind.paid,
            Kind.payout: Kind.credited,
            Kind.refund: Kind.paid,
            Kind.reversal: Kind.credited,
            Kind.fee_credit: Kind.fee,
            Kind.debt: Kind.reversal,
            Kind.recovery: Kind.debt,
        }
        for event in sorted(self.handelser, key=lambda e: e.datum):
            if (
                event.ref in seen
                or ((event.ursprung is None) != (event.typ == Kind.paid))
                or seen.get(event.ursprung) != parent[event.typ]
            ):
                raise ValueError("invalid evidence reference")
            if (event.antal is None) != (event.typ != Kind.credited) or (
                event.innehallen_skatt is None
            ) != (event.typ != Kind.credited):
                raise ValueError("invalid earnings record")
            seen[event.ref] = event.typ
        return self


class ExerciseAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: Reference
    user_id: UUID
    name: str = Field(min_length=1, max_length=80)
    bio: str = Field(max_length=240)
    portrait: str = Field(
        min_length=4, max_length=150000, pattern=r"^[A-Za-z0-9+/]+={0,2}$"
    )


def render_exercise(year, records, profiles=()):
    bookings = [Booking.model_validate(record) for record in records]
    if any(e.datum.year != year for b in bookings for e in b.handelser):
        raise ValueError("wrong exercise year")
    if len({b.bokning for b in bookings}) != len(bookings):
        raise ValueError("ambiguous booking reference")
    accounts = [ExerciseAccount.model_validate(profile) for profile in profiles]
    by_ref = {a.ref: a for a in accounts}
    if len(by_ref) != len(accounts) or len({a.user_id for a in accounts}) != len(
        accounts
    ):
        raise ValueError("ambiguous exercise account")
    parties = {ref for b in bookings if b.kopare for ref in (b.kopare, b.saljare)}
    if parties - by_ref.keys() or any(b.kopare == b.saljare for b in bookings):
        raise ValueError("invalid booking parties")
    rows = [
        b.model_dump(mode="json", exclude_none=True)
        for b in sorted(bookings, key=lambda b: b.bokning)
    ]
    return TEMPLATES.get_template("quarter_workspace.html").render(
        year=year,
        bookings=rows,
        accounts={ref: by_ref[ref].model_dump(mode="json") for ref in sorted(parties)},
        mark=b64encode(Path(__file__).with_name("aveli-mark.png").read_bytes()).decode(
            "ascii"
        ),
    )
