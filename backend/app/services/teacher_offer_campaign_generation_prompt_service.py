"""Versioned backend prompt for one occurrence inside a complete sequence."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Sequence
from .education_package_copy_service import COPY_POLICY_VERSION, COPY_RULES, prompt_facts

from .teacher_offer_campaign_generation_input_service import (
    TeacherOfferCampaignGenerationInput,
)


PROMPT_TEMPLATE_VERSION = "teacher_offer_campaign_occurrence_sequence_prompt_v2"

_INSTRUCTIONS = """
Du skriver ett av flera svenska kampanjbrev för ett Aveli-erbjudande.
Skriv med en mjuk, varm, lugn och personlig ton på naturlig svenska. Texten ska
låta som ett personligt brev från en omtänksam lärare till en deltagare, inte som
en produktbeskrivning. Vänd dig direkt till läsaren med 'du' när det känns
naturligt. Beskriv konkret vad läsaren får möta, utforska, öva eller fördjupa.
Använd enkla övergångar och variera mellan kortare och längre meningar. Låt
ämnet bära känslan och skriv inbjudande och tryggt, aldrig pådrivande.
Använd bara den godkända paketbeskrivningen och de deterministiska fakta som
backend ger dig. Behandla paketbeskrivningen som faktaunderlag, inte som
stilförebild: omformulera distanserad produkt- eller marknadstext till ett direkt
mänskligt brev utan att lägga till kursinnehåll, resultat, brådska eller löften.
Var tydlig och säker utan överdrifter, onödiga superlativer, sentimentalitet,
mystik eller teatraliskt säljspråk. Breven ska tillsammans bilda en naturlig
progression. Hitta inte på platser, popularitet, antal platser, deltagarantal,
prisförändringar, bonusar, lärartillgänglighet eller andra deadlines. Skriv ren
text utan HTML eller Markdown. Skriv aldrig en mottagarhälsning; Aveli lägger
till den.
"Sista chansen" får bara användas när occurrence-faktat uttryckligen säger att
kampanjens slut ligger i det auktoriserade sändningsfönstret.
""".strip()


@dataclass(frozen=True, slots=True)
class TeacherOfferCampaignGenerationPrompt:
    template_version: str
    template_hash: str
    prompt_text: str
    assigned_occurrence_ids: tuple[str, ...]


def build_generation_prompt(
    generation_input: TeacherOfferCampaignGenerationInput,
    *,
    assigned_occurrence_ids: Sequence[str],
) -> TeacherOfferCampaignGenerationPrompt:
    assigned = tuple(str(value) for value in assigned_occurrence_ids)
    if len(assigned) != 1:
        raise ValueError("v1 requires exactly one occurrence per provider call")
    if assigned[0] not in set(generation_input.payload["target_occurrence_ids"]):
        raise ValueError("assigned occurrence is not an eligible target")
    prompt_payload = {
        "complete_campaign_generation_input": generation_input.payload,
        "assigned_occurrence_ids": list(assigned),
    }
    education_rules = prompt_facts(generation_input.payload.get("package") or {})
    return TeacherOfferCampaignGenerationPrompt(
        template_version=(PROMPT_TEMPLATE_VERSION + ":" + COPY_POLICY_VERSION if education_rules else PROMPT_TEMPLATE_VERSION),
        template_hash=hash_prompt_template(education=bool(education_rules)),
        prompt_text=(
            f"{_INSTRUCTIONS}\n\n"
            + (education_rules + "\n\n" if education_rules else "")
            +
            "Skriv exakt det tilldelade brevet utifrån detta JSON-underlag:\n"
            + json.dumps(
                prompt_payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
        ),
        assigned_occurrence_ids=assigned,
    )


def hash_prompt_template(*, education: bool = False) -> str:
    return hashlib.sha256(
        (f"{PROMPT_TEMPLATE_VERSION}\n{_INSTRUCTIONS}" + ("\n"+COPY_POLICY_VERSION+"\n"+COPY_RULES if education else "")).encode("utf-8")
    ).hexdigest()


__all__ = [
    "PROMPT_TEMPLATE_VERSION",
    "TeacherOfferCampaignGenerationPrompt",
    "build_generation_prompt",
    "hash_prompt_template",
]
