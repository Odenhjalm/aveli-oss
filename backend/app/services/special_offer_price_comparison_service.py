from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final
import re

from .checkout_commercial_semantics import ordinary_membership_amount_minor
from .special_offer_readiness_projection_service import education_offer_facts


MEMBERSHIP_VALUE_PER_INCLUDED_MONTH_MINOR: Final[int] = ordinary_membership_amount_minor("month")
MEMBERSHIP_VALUATION_LABEL: Final[str] = "Medlemskap månadsvis"

#: The stored offer columns that decide whether membership is included.
OFFER_TERMS_KEYS: Final[tuple[str, ...]] = (
    "terms_version",
    "education_duration_months",
    "included_membership_months",
)


@dataclass(frozen=True)
class OfferPriceFacts:
    """Current price facts for one offer. Immutable; build with `offer_price_facts`."""

    currency: str
    offer_amount_cents: int
    price_text: str
    includes_membership: bool
    membership_months: int | None
    course_amount_cents: int | None
    membership_amount_cents: int | None
    separate_amount_cents: int | None
    saving_amount_cents: int | None
    calculation_text: str | None
    saving_text: str | None

    @property
    def comparison_text(self) -> str | None:
        """Calculation and saving as one sentence pair, or None without a comparison."""
        return " ".join(part for part in (self.calculation_text, self.saving_text) if part) or None

    @property
    def gift_trio_saving_text(self) -> str | None:
        if self.separate_amount_cents is None:
            return None
        saving = 3 * self.separate_amount_cents - 2 * self.offer_amount_cents
        if saving <= 0:
            return None
        return (f"Med tre för två sparar du {format_amount(saving, self.currency)} "
                "jämfört med att köpa kurser och medlemskap styckvis för tre personer.")

    @property
    def has_value_summary(self) -> bool:
        """The open membership calculation exists (education package with verified prices)."""
        return self.includes_membership and self.calculation_text is not None


def format_amount(amount: int, currency: str) -> str:
    whole, fraction = divmod(amount, 100)
    number = f"{whole:,}".replace(",", " ")
    if fraction:
        number += f",{fraction:02d}"
    return f"{number} {'kr' if currency.lower() == 'sek' else currency.upper()}"


def offer_terms(source: Mapping[str, Any]) -> dict[str, Any]:
    """The three terms columns of an offer row; refuses a row that lacks them."""
    missing = [key for key in OFFER_TERMS_KEYS if key not in source]
    if missing:
        raise ValueError("offer_terms_required")
    return {key: source[key] for key in OFFER_TERMS_KEYS}


def offer_price_facts(
    *,
    offer_amount: int,
    currency: str,
    courses: Sequence[Mapping[str, Any]],
    terms: Mapping[str, Any],
) -> OfferPriceFacts:
    if type(offer_amount) is not int or offer_amount <= 0:
        raise ValueError("A positive offer price is required")
    currency = str(currency or "").strip().lower()
    if len(currency) != 3 or not currency.isalpha():
        raise ValueError("A currency is required")
    education = education_offer_facts(offer_terms(terms))
    months = education.get("included_membership_months") if education else None
    facts = dict(
        currency=currency,
        offer_amount_cents=offer_amount,
        price_text=f"Paketpris: {format_amount(offer_amount, currency)}.",
        includes_membership=bool(education),
        membership_months=months,
        course_amount_cents=None,
        membership_amount_cents=None,
        separate_amount_cents=None,
        saving_amount_cents=None,
        calculation_text=None,
        saving_text=None,
    )
    course_total = _verified_course_total(courses, currency)
    if course_total is None:
        return OfferPriceFacts(**facts)
    if months is None:
        saving = max(0, course_total - offer_amount)
        facts.update(course_amount_cents=course_total, separate_amount_cents=course_total,
                     saving_amount_cents=saving)
        if saving > 0:
            facts.update(
                calculation_text=f"Kurserna kostar {format_amount(course_total, currency)} vid separata köp.",
                saving_text=_saving_sentence(saving, currency),
            )
        return OfferPriceFacts(**facts)
    if currency != "sek":
        # The membership valuation exists only in SEK. A course-only saving
        # for an education package would be a different, smaller claim.
        return OfferPriceFacts(**facts)
    monthly = MEMBERSHIP_VALUE_PER_INCLUDED_MONTH_MINOR
    membership_total = months * monthly
    separate_total = course_total + membership_total
    saving = max(0, separate_total - offer_amount)
    facts.update(
        course_amount_cents=course_total,
        membership_amount_cents=membership_total,
        separate_amount_cents=separate_total,
        saving_amount_cents=saving,
        calculation_text=(
            f"Separat kursköp: {format_amount(course_total, 'sek')}. "
            f"{MEMBERSHIP_VALUATION_LABEL}: {months} × {format_amount(monthly, 'sek')} = "
            f"{format_amount(membership_total, 'sek')}. "
            f"Totalt separat: {format_amount(separate_total, 'sek')}."
        ),
        saving_text=_saving_sentence(saving, "sek") if saving else None,
    )
    return OfferPriceFacts(**facts)


def _saving_sentence(saving: int, currency: str) -> str:
    return f"Du sparar {format_amount(saving, currency)} med paketet."


def _verified_course_total(courses: Sequence[Mapping[str, Any]], currency: str) -> int | None:
    ids = [str(course.get("course_id") or "") for course in courses]
    if not courses or not all(ids) or len(set(ids)) != len(ids):
        return None
    if any(
        type(course.get("price_amount_cents")) is not int
        or course["price_amount_cents"] < 0
        or str(course.get("price_currency") or "").lower() != currency
        for course in courses
    ):
        return None
    return sum(course["price_amount_cents"] for course in courses)


async def read_offer_price_facts(cur: Any, special_offer_id: str) -> OfferPriceFacts:
    """One statement reads the offer price, its terms and its current course prices."""
    await cur.execute(
        """
        select o.price_amount_cents as offer_amount, o.price_currency as currency,
               o.terms_version, o.education_duration_months, o.included_membership_months,
               c.id::text as course_id, c.price_amount_cents, c.price_currency
          from app.special_offers o
          left join app.special_offer_courses oc on oc.special_offer_id = o.id
          left join app.courses c on c.id = oc.course_id
         where o.id = %s::uuid
         order by oc.position, c.id
        """,
        (special_offer_id,),
    )
    rows = await cur.fetchall()
    if not rows:
        raise ValueError("Offer price is unavailable")
    return offer_price_facts(
        offer_amount=rows[0]["offer_amount"], currency=rows[0]["currency"],
        courses=rows, terms=rows[0],
    )


def email_price_text(facts: OfferPriceFacts) -> str:
    return " ".join(text for text in (facts.price_text, facts.comparison_text) if text)


_SAVING_PREFIX = re.compile(
    r"(?:spara(?:r)?(?:\s+du)?|besparing(?:en)?|rabatt(?:en)?)(?:\s+(?:är|på|med))?\s*[:=]?\s*$",
    re.IGNORECASE,
)
_SAVING_SUFFIX = re.compile(r"\s+(?:i\s+)?(?:rabatt\w*|billigare)\b", re.IGNORECASE)


def describes_monetary_saving(before_amount: str, after_amount: str) -> bool:
    """Distinguish a written discount from the price paid for the offer."""
    return bool(_SAVING_PREFIX.search(before_amount) or _SAVING_SUFFIX.match(after_amount))


def campaign_fields_with_current_prices(
    row: Mapping[str, Any], *, claim_facts: OfferPriceFacts | None
) -> dict[str, str]:
    saving = claim_facts.saving_amount_cents if claim_facts is not None else None
    claim = (
        f"Spara {format_amount(saving, claim_facts.currency)}"
        if claim_facts is not None and saving is not None and saving > 0
        else "Se aktuellt paketpris nedan"
    )
    fields = {}
    for field in ("letter_subject", "letter_heading", "letter_body", "letter_paragraph_secondary", "letter_cta_label"):
        value = str(row[field])
        value = re.sub(
            r"(?:nu\s+)?\d[\d \u00a0]*(?:[.,]\d{1,2})?\s*(?:kr|kronor)\s+(?:i\s+)?rabatt\b",
            claim, value, flags=re.IGNORECASE,
        )
        value = value.replace(
            "Diplomerande Healingterapeututbildning 1 åring",
            "Ettårig utbildning till diplomerad healingterapeut",
        ).replace("klarna", "Klarna")
        value = value.replace("Just nu får du alla tre delarna till priset av två", "Du får alla tre delarna i ett paket")
        value = value.replace(
            "Det betyder att du får tillgång till hela Healingterapeututbildningen – tre utbildningsdelar – men betalar endast för två.",
            "Du får tillgång till hela healingterapeututbildningen – tre utbildningsdelar till paketpris.",
        )
        if field == "letter_body":
            # The current price block now follows the first description. This
            # legacy teaser repeats both that price and the following intro.
            teaser = f"{claim} under oktober månad\nBli diplomerad healingterapeut på ett år\n\n"
            value = value.removeprefix(teaser)
        if field == "letter_cta_label" and value in {
            "Din rabatterade länk till utb.", "Din rabatterande länk till utb.",
            "Din rabatterande länk till utbildningen", "Länken Till Din RABATT",
            "Rin rabatterade utbildningslänk",
        }:
            value = "Se utbildningen och erbjudandet"
        fields[field] = value
    return fields
