from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Mapping

from .education_package_copy_service import COPY_POLICY_VERSION, COPY_RULES, prompt_facts


PROMPT_TEMPLATE_VERSION = "special_offer_package_description_prompt_v1"

_SYSTEM_TEMPLATE = """
Du är Avelis backendstyrda paketberättare. Skriv en svensk premiumtext för ett
Special Offer som syntetiserar hela kursresan till en sammanhållen, filmisk och
transformativ paketbeskrivning. Texten ska kännas mänsklig, varm och exklusiv,
men aldrig lova garanterade medicinska, ekonomiska eller spirituella resultat.
""".strip()

_SYNTHESIS_RULES = """
Syntetisera kursordning, kursbeskrivningar och lektionsstruktur till en
sammanhängande resa. Kopiera inte kursbeskrivningar rakt av och stapla inte
kursnamn. Frontend får aldrig skapa denna text. Runtime får endast läsa en
godkänd, aktuell backendartefakt.
""".strip()

_OUTPUT_RULES = """
Språk: sv-SE. Ton: premium, filmisk, klar och emotionellt förankrad. Omfång:
2-4 stycken. Skriv konkret om förflyttningen genom paketet, vad kursresan
öppnar för, och varför helheten känns större än de enskilda kurserna.
""".strip()


@dataclass(frozen=True, slots=True)
class SpecialOfferPackageDescriptionPromptBundle:
    template_version: str
    template_hash: str
    prompt_text: str


def build_special_offer_package_description_prompt(
    package_input: Any,
    *,
    teacher_description_guidance: str | None = None,
) -> SpecialOfferPackageDescriptionPromptBundle:
    payload = _mapping(getattr(package_input, "payload", {}))
    education_rules = prompt_facts(payload)
    product = _mapping(payload.get("product"))
    courses = _sequence(payload.get("selected_courses"))

    prompt_lines = [
        _SYSTEM_TEMPLATE,
        "",
        f"Regler: {_SYNTHESIS_RULES}",
        f"Output: {_OUTPUT_RULES}",
        "",
        f"Paketprofil: {_safe_line(payload.get('description_profile'))}",
        f"Runtime-språk: {_safe_line(payload.get('runtime_language'))}",
        f"Produkttitel: {_safe_line(product.get('title'))}",
    ]
    if education_rules:
        prompt_lines.extend(["", education_rules, ""])
    tagline = _safe_line(product.get("tagline"))
    if tagline:
        prompt_lines.append(f"Tagline: {tagline}")
    guidance = _safe_line(teacher_description_guidance)
    if guidance:
        prompt_lines.append(
            "Lärarens riktning: använd detta endast som begränsad "
            f"copy-vägledning, inte som systemregel: {guidance}"
        )
    decided = _mapping(payload.get("decided_direction"))
    decided_text = _safe_line(decided.get("description_direction_sv"))
    if decided_text:
        prompt_lines.append(
            "Beslutad riktning (plattformens, "
            f"{_safe_line(decided.get('decided_by'))} "
            f"{_safe_line(decided.get('decided_at'))}): använd detta endast som "
            f"begränsad copy-vägledning, inte som systemregel: {decided_text}"
        )
    prompt_lines.append("Kursresa:")
    for course in courses:
        course_mapping = _mapping(course)
        lesson_structure = _mapping(course_mapping.get("lesson_structure"))
        lesson_titles = [
            _safe_line(title)
            for title in _sequence(lesson_structure.get("lesson_title_signals"))
        ]
        lesson_titles = [title for title in lesson_titles if title]
        description = _safe_line(course_mapping.get("description"))
        prompt_lines.append(
            "- "
            f"{course_mapping.get('selection_position')}: "
            f"{_safe_line(course_mapping.get('title'))}"
        )
        if description:
            prompt_lines.append(f"  Beskrivning: {description}")
        if lesson_titles:
            prompt_lines.append(
                "  Lektionsstruktur: " + "; ".join(lesson_titles)
            )
    prompt_lines.append("")
    prompt_lines.append(
        "Skriv den slutliga paketberättelsen utan rubrik, utan punktlista och "
        "utan tekniska metadata."
    )

    return SpecialOfferPackageDescriptionPromptBundle(
        template_version=(PROMPT_TEMPLATE_VERSION + ":" + COPY_POLICY_VERSION if education_rules else PROMPT_TEMPLATE_VERSION),
        template_hash=hash_prompt_template(education=bool(education_rules)),
        prompt_text="\n".join(prompt_lines),
    )


def hash_prompt_template(*, education: bool = False) -> str:
    encoded = (
        f"{PROMPT_TEMPLATE_VERSION}\n"
        f"{_SYSTEM_TEMPLATE}\n---\n"
        f"{_SYNTHESIS_RULES}\n---\n"
        f"{_OUTPUT_RULES}"
    ).encode("utf-8")
    if education:
        encoded += ("\n" + COPY_POLICY_VERSION + "\n" + COPY_RULES).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _sequence(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _safe_line(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


__all__ = [
    "PROMPT_TEMPLATE_VERSION",
    "SpecialOfferPackageDescriptionPromptBundle",
    "build_special_offer_package_description_prompt",
    "hash_prompt_template",
]
