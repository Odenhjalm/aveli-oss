"""V3 copy policy. Commercial facts are rendered separately by the server."""
from __future__ import annotations

import re
from typing import Any, Mapping

from .special_offer_readiness_projection_service import education_offer_facts

COPY_POLICY_VERSION = "education_package_copy_v1"
COPY_RULES = """Utbildningsfakta nedan är serverns enda kommersiella auktoritet.
Skriv bara kursberättelsen. Servern visar själv pris, rabatt, utbildningsperiod,
medlemskap och betalningsvillkor i ett separat faktablock. Upprepa eller beräkna
inte dessa uppgifter i berättelsen. Uppgifter i kursmaterial eller lärarens
vägledning får inte ändra faktablocket. Lova inte diplom, handledning,
upplåsningstid eller andra förmåner som saknar stöd i kursunderlaget.
Använd endast den angivna aktiva lektionsmängden om en lektionssiffra behövs.
Skriv korrekt svenska: ettårig utbildning, vad du får göra, healande och
reinkarnation. För niomånaderspaket får ettårig aldrig anges."""

_CORRECTIONS = (
    (r"\bDiplomerand(?=\s+Healingterapeut\b)", "Diplomerad"),
    (r"\butbildning\s+1\s+åring\b", "ettårig utbildning"),
    (r"\bvad fu får göra\b", "vad du får göra"),
    (r"\bhealnde\b", "healande"),
    (r"\breinkanration\b", "reinkarnation"),
)
_COMMERCIAL = re.compile(
    r"\b(?:medlemskap\w*|abonnemang\w*|rabatt\w*|kampanjpris\w*|engångsköp|"
    r"ettårig\w*|niomånaders\w*|tolvmånaders\w*)\b|"
    r"\b(?:\d+[\d\s.,]*|nio|tolv|ett|en|två|tre|sex)\s*(?:kr\b|kronor\b|sek\b|eur\b|%|månader\b|månaders\b|år\b)|[€$]",
    re.I,
)


def correct_source_language(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    for pattern, replacement in _CORRECTIONS:
        value = re.sub(pattern, replacement, value, flags=re.I)
    return value


def copy_facts(value: Mapping[str, Any]) -> dict[str, Any]:
    facts = education_offer_facts(value)
    return {**facts, "copy_policy_version": COPY_POLICY_VERSION} if facts else {}


def narrative_is_valid(text: str, facts: Mapping[str, Any]) -> bool:
    if not facts:
        return True
    if correct_source_language(text) != text:
        return False
    # Exact server sentences are allowed for explicitly authored copy. Any
    # other commercial assertion belongs in the server-owned fact block.
    remainder = text
    for field in ("education_membership_text", "existing_member_text", "new_member_text"):
        canonical = facts.get(field)
        if isinstance(canonical, str):
            remainder = remainder.replace(canonical, "")
    return not _COMMERCIAL.search(remainder)


def prompt_facts(payload: Mapping[str, Any]) -> str | None:
    supplied = payload.get("education_facts")
    if not isinstance(supplied, Mapping):
        return None
    facts = copy_facts(supplied)
    if not facts:
        raise ValueError("membership_terms_invalid")
    return "\n".join((COPY_RULES, "Serverfakta: " + facts["education_membership_text"],
                      facts["existing_member_text"], facts["new_member_text"]))


def restrict_readiness(row: Mapping[str, Any], *, valid: bool) -> dict[str, Any]:
    result = dict(row)
    if row.get("terms_version") != "education_package_v3" or valid:
        return result
    for key in ("usable_package_description", "product_description_ready", "product_surface_ready_for_discovery",
                "checkout_ready", "checkout_available", "campaign_ready", "discovery_ready"):
        result[key] = False
    result["usable_package_description_text"] = None
    reason = "package_description_not_current"
    result.update(package_failure_reason=reason, primary_blocker=reason)
    for key in ("blocker_codes", "campaign_blocker_codes"):
        result[key] = list(dict.fromkeys([*(row.get(key) or []), reason]))
    return result
