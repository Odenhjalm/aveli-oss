"""Check the commercial claims in a teacher's letter against this offer's current facts."""
from __future__ import annotations

import re
from typing import Any, Mapping

from .special_offer_price_comparison_service import OfferPriceFacts, describes_monetary_saving, format_amount

LETTER_FIELDS = ("subject", "heading", "body", "paragraph_secondary", "cta_label")


class CampaignCopyConflict(ValueError):
    code = "education_campaign_copy_conflict"
    message = "Ändra de markerade formuleringarna i brevet och skicka ett nytt prov till dig själv."

    def __init__(self, issues: list[dict[str, str]]) -> None:
        super().__init__(self.code)
        self.issues = issues


_NUMBER = r"\d+(?:[ \u00a0\u202f]\d{3}|[,.]\d+)*"
_CURRENCY = r"sek|kr(?:onor)?|eur|usd|gbp|€|\$|£"
_MONEY = re.compile(
    rf"(?<![\w.,])(?:(?P<number>{_NUMBER})\s*(?P<unit>{_CURRENCY})(?![a-zåäö])|"
    rf"(?P<prefix>{_CURRENCY})\s*(?P<prefixed_number>{_NUMBER})(?!\w))", re.I,
)
_PERCENT = re.compile(rf"(?<![\w\d.,]){_NUMBER}\s*(?:%|procent\b)", re.I)
_HISTORICAL = re.compile(r"(?:ord\.?\s*pris(?:et)?|ordinarie\s+pris(?:et)?|tidigare\s+pris(?:et)?|förr|förut)\s*[:=]?\s*$", re.I)
_CURRENT_PRICE = re.compile(r"(?:paketpris(?:et)?|erbjudandepris(?:et)?|kampanjpris(?:et)?|priset|pris|kostar|endast|bara)\s*(?:är\s*)?[:=]?\s*$", re.I)
_DISCOUNT = re.compile(r"\b(?:[a-zåäö]*rabatt\w*|kampanjpris\w*)\b", re.I)
_MEMBERSHIP = re.compile(r"\b(?:[\w-]*medlemskap\w*|abonnemang\w*|engångsköp)\b", re.I)
_INCLUDED_MEMBERSHIP = re.compile(
    r"(?:^|(?<=[.!?\n]))\s*(?:medlemskap(?:et)?(?: i Aveli)? ingår|"
    r"i (?:paketet|utbildningen) ingår medlemskap(?: i Aveli)?)"
    r"(?: under hela utbildningen| i (?P<months>\d+) månader)?(?=[.!?\n]|$)", re.I,
)
_DURATION = re.compile(
    r"\b(?:(?P<compound>ettårig|ettårs|niomånaders|tolvmånaders)\w*|"
    r"(?P<count>\d+|ett|en|ett\s+helt|två|tre|fyra|fem|sex|sju|åtta|nio|tio|elva|tolv|arton|tjugofyra)"
    r"[\s-]*(?P<unit>år(?:ig[at]?|s)?|månad(?:er|ers|s)?))\b", re.I,
)
_COUNTS = {"en": 1, "ett": 1, "ett helt": 1, "två": 2, "tre": 3, "sex": 6,
           "fyra": 4, "fem": 5, "sju": 7, "åtta": 8, "nio": 9, "tio": 10, "elva": 11,
           "tolv": 12, "arton": 18, "tjugofyra": 24}
_ACCESS_LIMIT = re.compile(
    r"(?:tillgång|åtkomst)\w*[^.!?\n]{0,80}(?:upphör|försvinner|stängs|avslutas|begräns\w*|gäller\s+(?:bara|endast))"
    r"|(?:bara|endast|enbart)\s+(?:har\s+)?(?:tillgång|åtkomst)"
    r"|(?:tillgång|åtkomst)\w*[^.!?\n]{0,60}\b(?:bara|endast|enbart|som längst|maximalt)\b"
    r"|(?:förlorar|mister)\s+(?:du\s+)?(?:din\s+)?(?:tillgång|åtkomst)", re.I,
)
_OTHER_PRICE = re.compile(r"\b(?:medlemskap\w*|abonnemang\w*|frakt\w*|avgift\w*|delbetalning\w*|månadspris\w*|lektion\w*)\s+(?:kostar|för)\s*$", re.I)
_RECURRING_PRICE = re.compile(r"\s*(?:/\s*|per\s+|i\s+)(?:mån(?:ad)?|år|vecka|dag)\b", re.I)
_UNVERIFIED_TERM = re.compile(
    r"\b(?:gratis|kostnadsfri\w*|garant\w*|provtid\w*|bindningstid\w*|"
    r"betalningstid\w*|avbetalning\w*|återbetalning\w*|ångerrätt\w*|returrätt\w*|"
    r"livstid\w*|pengarna\s+tillbaka)\b", re.I,
)
_FUTURE_REFLECTION = re.compile(
    r"\b(?:tänk\s+om|föreställ\s+dig|tänk\s+dig|(?:vem|vart?|vad|hur|vilka)\b|"
    r"(?:kan|skulle|vill)\s+(?:du\s+)?(?:ha|vara|kunna|göra|nå|utvecklas))", re.I,
)


def _amount_minor(value: str) -> int | None:
    compact = "".join(value.split())
    major, *groups = re.split(r"[,.]", compact)
    fraction = groups.pop() if groups and len(groups[-1]) <= 2 else ""
    if any(len(group) != 3 for group in groups):
        return None
    digits = major + "".join(groups)
    return int(digits) * 100 + int(fraction.ljust(2, "0")) if len(digits) <= 16 else None


def _duration_months(match: re.Match[str]) -> int:
    compound = match["compound"]
    if compound:
        return 9 if compound.lower() == "niomånaders" else 12
    count = match["count"].lower()
    value = int(count) if count.isdigit() else _COUNTS[" ".join(count.split())]
    return value * 12 if match["unit"].lower().startswith("år") else value


def _duration_issue(text: str, match: re.Match[str], months: int) -> str | None:
    start = max(text.rfind(delimiter, 0, match.start()) for delimiter in ".!?\n") + 1
    end = re.search(r"[.!?\n]", text[match.end():])
    sentence = text[start:match.end() + end.end()] if end else text[start:]
    if _ACCESS_LIMIT.search(sentence):
        return "Ta bort tidsgränsen för kursåtkomsten. Utbildningsperioden anger hur länge utbildningen pågår."
    if _UNVERIFIED_TERM.search(sentence):
        return "Ta bort det obekräftade tidsvillkoret. Faktarutan visar vilka villkor erbjudandet omfattar."
    # A reflection can place the reader in the future independently of the course
    # period. Deadlines for qualifications, payment or access are factual claims.
    if (re.search(r"\bom\s+$", text[start:match.start()], re.I)
            and _FUTURE_REFLECTION.search(sentence)
            and not re.search(r"medlemskap|abonnemang|diplom|examen|tillgång|åtkomst|betal|varar|pågår", sentence, re.I)):
        return None
    if _duration_months(match) != months:
        return f"Beskriv utbildningstiden som {months} månader. Låt faktarutan ange övriga tidsvillkor."
    return None


def _field_issues(text: str, facts: Mapping[str, Any], comparison: OfferPriceFacts) -> list[tuple[str, str]]:
    # Validate canonical declarations as a whole; keep offsets for the remaining text.
    for key in ("education_membership_text", "existing_member_text", "new_member_text"):
        canonical = facts[key]
        text = text.replace(canonical, " " * len(canonical))
    def verified_membership(match: re.Match[str]) -> str:
        value = match["months"]
        if value is None or value.lstrip("0") == str(facts["included_membership_months"]):
            return " " * len(match.group())
        return match.group()

    text = _INCLUDED_MEMBERSHIP.sub(verified_membership, text)
    issues: list[tuple[str, str]] = []
    months = facts["education_duration_months"]
    positive_saving = (comparison.saving_amount_cents or 0) > 0
    for match in _MONEY.finditer(text):
        before, after = text[:match.start()], text[match.end():]
        amount = _amount_minor(match["number"] or match["prefixed_number"])
        unit = (match["unit"] or match["prefix"]).lower()
        currency = {"kr": "sek", "kronor": "sek", "€": "eur", "$": "usd", "£": "gbp"}.get(unit, unit)
        if _HISTORICAL.search(before):
            reason = "Ta bort det tidigare priset eller hänvisa till faktarutan. Erbjudandet styrker inget historiskt pris."
        elif describes_monetary_saving(before, after):
            if currency == comparison.currency and positive_saving and amount == comparison.saving_amount_cents:
                continue
            if comparison.saving_text:
                reason = f'Skriv ”{comparison.saving_text}” eller hänvisa till erbjudandets faktaruta.'
            else:
                reason = "Ta bort rabattbeloppet. Erbjudandets faktaruta visar ingen rabatt."
        elif (_CURRENT_PRICE.search(before) and not _OTHER_PRICE.search(before)
              and not _RECURRING_PRICE.match(after) and currency == comparison.currency
              and amount == comparison.offer_amount_cents):
            continue
        else:
            price = format_amount(comparison.offer_amount_cents, comparison.currency)
            reason = f"Ange tydligt att paketpriset är {price}, eller hänvisa till faktarutan."
        issues.append((match.group(), reason))
    for match in _PERCENT.finditer(text):
        issues.append((match.group(), "Ta bort procentsatsen eller hänvisa till faktarutans jämförelse i kronor."))
    if not positive_saving:
        issues.extend((match.group(), "Ta bort rabattuppgiften. Erbjudandets faktaruta visar ingen rabatt.")
                      for match in _DISCOUNT.finditer(text))
    for match in _DURATION.finditer(text):
        reason = _duration_issue(text, match, months)
        if reason:
            issues.append((match.group(), reason))
    issues.extend((match.group(), "Använd erbjudandets medlems- och betalningsvillkor i faktarutan eller ta bort formuleringen.")
                  for match in _MEMBERSHIP.finditer(text))
    return list(dict.fromkeys(issues))


def letter_issues(row: Mapping[str, Any], facts: Mapping[str, Any], comparison: OfferPriceFacts) -> list[dict[str, str]]:
    result = []
    for field in LETTER_FIELDS:
        text = str(row.get("letter_" + field) or "")
        for phrase, message in _field_issues(text, facts, comparison):
            issue = {"field": field, "phrase": phrase, "message": message}
            if row.get("occurrence_id"):
                issue["occurrence_id"] = str(row["occurrence_id"])
            result.append(issue)
    return result
