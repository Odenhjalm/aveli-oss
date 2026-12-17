"""Campaign-specific claim gate for generated occurrence letters."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping
from .education_package_copy_service import narrative_is_valid


_UNSUPPORTED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("unsupported_capacity", re.compile(r"\b(?:plats(?:er)? kvar|begränsat antal platser|fullbok)\b", re.I)),
    ("unsupported_popularity", re.compile(r"\b(?:populärast|många (?:har|andra)|alla pratar om)\b", re.I)),
    ("unsupported_enrollment", re.compile(r"\b\d+\s+(?:deltagare|anmälningar|köpare)\b", re.I)),
    (
        "unsupported_price_change",
        re.compile(r"\b(?:priset (?:höjs|stiger|ändras)|prisökning|rabatten försvinner)\b", re.I),
    ),
    ("unsupported_bonus", re.compile(r"\b(?:bonus|extramaterial på köpet|kostnadsfri gåva)\b", re.I)),
    (
        "unsupported_teacher_availability",
        re.compile(r"\b(?:personlig återkoppling|jag svarar dig|direkt tillgång till mig)\b", re.I),
    ),
    (
        "unsupported_external_deadline",
        re.compile(r"\b(?:bara idag|slutar i kväll|innan midnatt|imorgon försvinner)\b", re.I),
    ),
    (
        "unsupported_outcome_claim",
        re.compile(
            r"\b(?:garantera(?:r|d|t|de)?|garanterat resultat|bota(?:r|d|de|t)?"
            r"|diagnos(?:er|era|erar|erade|ticera)?|veterinär(?:en|er|besök)?"
            r"|frisk(?:are)? igen|blir (?:du|ditt djur|din häst|din hund|din katt) frisk"
            r"|sjukdom(?:ar|en)?|magsår|dräktig|smärtfri"
            r"|hjälpa (?:ditt|din) (?:djur|häst|hund|katt)"
            r"|tala med djuren|prata med djuren"
            r"|få svar från (?:din|ditt) |veta (?:vad|hur) (?:ditt djur|din häst|din hund|din katt) (?:känner|mår))\b",
            re.I,
        ),
    ),
)


@dataclass(frozen=True, slots=True)
class CampaignGenerationSafetyResult:
    approved: bool
    reason_code: str


def assess_generated_letter(
    letter: Mapping[str, str], *, occurrence_fact: Mapping[str, object]
) -> CampaignGenerationSafetyResult:
    text = " ".join(str(letter.get(field) or "") for field in (
        "subject", "heading", "body", "paragraph_secondary", "cta_label"
    ))
    facts = occurrence_fact.get("education_facts")
    if isinstance(facts, Mapping) and not narrative_is_valid(text, facts):
        return CampaignGenerationSafetyResult(False, "education_campaign_copy_conflict")
    for reason, pattern in _UNSUPPORTED_PATTERNS:
        if pattern.search(text):
            return CampaignGenerationSafetyResult(False, reason)
    if "sista chansen" in text.lower() and not bool(
        occurrence_fact.get("campaign_end_inside_authorized_send_window")
    ):
        return CampaignGenerationSafetyResult(False, "unsupported_final_urgency")
    return CampaignGenerationSafetyResult(True, "campaign_generation_claims_passed")


__all__ = ["CampaignGenerationSafetyResult", "assess_generated_letter"]
