from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Mapping

from .education_package_copy_service import COPY_POLICY_VERSION, COPY_RULES, prompt_facts


PROMPT_TEMPLATE_VERSION = "special_offer_product_summary_prompt_v1"
MAX_PRODUCT_SUMMARY_CHARACTERS = 600

_SYSTEM_TEMPLATE = """
Du är Avelis backendstyrda commerce-copywriter. Skriv en kort svensk
produktsammanfattning för ett Special Offer som kan visas i checkout,
produktkort och discoveryytor.
""".strip()

_SUMMARY_RULES = """
Sammanfattningen ska vara saklig, varm och premiumkänslig. Den ska beskriva
värdet i att fortsätta in i hela paketet, men inte låta som en lång
paketberättelse. Skriv inte rabatter, garantier, medicinska löften,
ekonomiska löften eller absoluta spirituella resultat.
""".strip()

_OUTPUT_RULES = f"""
Språk: sv-SE. Omfång: högst {MAX_PRODUCT_SUMMARY_CHARACTERS} tecken.
Skriv en sammanhängande text utan rubrik, punktlista, Markdown eller HTML.
""".strip()


@dataclass(frozen=True, slots=True)
class SpecialOfferProductSummaryPromptBundle:
    template_version: str
    template_hash: str
    prompt_text: str


def build_special_offer_product_summary_prompt(
    package_input: Any,
    *,
    source_package_description_generation_id: str,
    source_package_description_text: str,
    source_generated_text_hash: str,
) -> SpecialOfferProductSummaryPromptBundle:
    payload = _mapping(getattr(package_input, "payload", {}))
    education_rules = prompt_facts(payload)
    product = _mapping(payload.get("product"))
    courses = [_mapping(course) for course in _sequence(payload.get("selected_courses"))]

    prompt_lines = [
        _SYSTEM_TEMPLATE,
        "",
        f"Regler: {_SUMMARY_RULES}",
        f"Output: {_OUTPUT_RULES}",
        "",
        f"Runtime-språk: {_safe_line(payload.get('runtime_language'))}",
        f"Produkttitel: {_safe_line(product.get('title'))}",
    ]
    if education_rules:
        prompt_lines.extend(["", education_rules, ""])
    tagline = _safe_line(product.get("tagline"))
    if tagline:
        prompt_lines.append(f"Tagline: {tagline}")
    prompt_lines.extend(
        [
            f"Källgeneration: {_safe_line(source_package_description_generation_id)}",
            f"Källhash: {_safe_line(source_generated_text_hash)}",
            "Paketkurser:",
        ]
    )
    for course in courses:
        prompt_lines.append(
            "- "
            f"{course.get('selection_position')}: "
            f"{_safe_line(course.get('title'))}"
        )
    prompt_lines.extend(
        [
            "",
            "Godkänd lång paketberättelse som sammanfattningen får bygga på:",
            _safe_line(source_package_description_text),
            "",
            "Skriv endast den korta produktsammanfattningen.",
        ]
    )
    return SpecialOfferProductSummaryPromptBundle(
        template_version=(PROMPT_TEMPLATE_VERSION + ":" + COPY_POLICY_VERSION if education_rules else PROMPT_TEMPLATE_VERSION),
        template_hash=hash_prompt_template(education=bool(education_rules)),
        prompt_text="\n".join(prompt_lines),
    )


def hash_prompt_template(*, education: bool = False) -> str:
    encoded = (
        f"{PROMPT_TEMPLATE_VERSION}\n"
        f"{_SYSTEM_TEMPLATE}\n---\n"
        f"{_SUMMARY_RULES}\n---\n"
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
    "MAX_PRODUCT_SUMMARY_CHARACTERS",
    "PROMPT_TEMPLATE_VERSION",
    "SpecialOfferProductSummaryPromptBundle",
    "build_special_offer_product_summary_prompt",
    "hash_prompt_template",
]
