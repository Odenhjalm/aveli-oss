from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Token = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
MetaId = Annotated[str, Field(pattern=r"^[0-9]{5,25}$")]


A5ConsentVersion = Literal[3, 4]


class AttributionVisit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: Token
    campaign_id: MetaId
    adset_id: MetaId
    ad_id: MetaId
    consent_version: A5ConsentVersion


class AttributionRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: Token
    consent_version: A5ConsentVersion


class AttributionRevocation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: Token | None = None


class AttributionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["recorded", "ignored", "revoked"]


class AttributionDay(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arrival_day: str
    campaign_id: str
    adset_id: str
    ad_id: str
    visits: int
    registrations: int
    meta_receipts: int


class AttributionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    since: str
    until: str
    population: Literal["consented_tagged_visit_cohorts_utc"] = "consented_tagged_visit_cohorts_utc"
    note: str = (
        "Samtyckta märkta landningsflöden, grupperade efter ankomstdygn i UTC. "
        "Omladdning i samma flik återanvänder flödet i högst sju dagar. "
        "Flöden är varken unika personer eller Metas landningssidvisningar. "
        "Registrering är ett nytt konto inom "
        "sju dagar efter besöket, eller skapat högst 30 minuter före besöket "
        "(sent samtycke); kvitto betyder events_received=1. "
        "Länkparametrar bevisar inte betald visning eller Metas attribution. "
        "Återkallade, raderade och äldre än 30 dagar ingår inte. "
        "registration_days använder Avelis kontoskapandedatum; days använder "
        "ankomstdatum. Kontrollera tidszon och rapporteringsdatum i Meta före jämförelse."
    )
    days: list[AttributionDay]
    registration_days: list["AttributionRegistrationDay"]


class AttributionRegistrationDay(BaseModel):
    model_config = ConfigDict(extra="forbid")
    registration_day: str
    campaign_id: str
    adset_id: str
    ad_id: str
    registrations: int
    meta_receipts: int
