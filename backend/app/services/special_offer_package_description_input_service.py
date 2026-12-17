from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence
from uuid import UUID

from psycopg import Error as PsycopgError
from psycopg import errors as psycopg_errors
from psycopg.rows import dict_row

from .education_package_copy_service import copy_facts, correct_source_language
from .special_offer_decided_family_direction import (
    DecidedFamilyDirection,
    resolve_decided_family_direction,
)
from .special_offers_service import SpecialOfferDomainError, get_offer


PACKAGE_DESCRIPTION_PROFILE = "special_offer_package_description_v1"
PACKAGE_DESCRIPTION_INPUT_SCHEMA_VERSION = "special_offer_package_description_input_v1"
PACKAGE_DESCRIPTION_COURSE_STRUCTURE_VERSION = (
    "special_offer_package_course_structure_summary_v2"
)
RUNTIME_LANGUAGE = "sv-SE"

_TEXT_LIMITS = {
    "product_title": 120,
    "product_tagline": 180,
    "course_title": 140,
    "course_description": 700,
    "family_name": 120,
    "lesson_title": 120,
}
_MAX_LESSON_TITLE_SIGNALS = 12
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class SpecialOfferPackageDescriptionInput:
    payload: dict[str, Any]
    input_hash: str


async def build_special_offer_package_description_input(
    db: Any,
    *,
    special_offer_id: UUID | str,
) -> SpecialOfferPackageDescriptionInput:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    offer = await get_offer(db, normalized_special_offer_id)
    course_rows = await _fetch_course_journey_rows(
        db,
        special_offer_id=normalized_special_offer_id,
    )
    decided_direction = resolve_decided_family_direction(
        offer_class=getattr(offer, "offer_class", None),
        course_group_ids=[row.get("course_group_id") for row in course_rows],
    )
    return build_special_offer_package_description_input_from_rows(
        special_offer_id=normalized_special_offer_id,
        teacher_id=str(offer.teacher_id),
        product_title=getattr(offer, "product_title", None),
        product_tagline=getattr(offer, "product_tagline", None),
        course_rows=course_rows,
        decided_direction=decided_direction,
        education_terms={key: getattr(offer, key, None) for key in (
            "terms_version", "education_duration_months", "included_membership_months")},
    )


def build_special_offer_package_description_input_from_rows(
    *,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    product_title: Any,
    product_tagline: Any,
    course_rows: Sequence[Mapping[str, Any]],
    education_terms: Mapping[str, Any] | None = None,
    teacher_context: Mapping[str, Any] | None = None,
    decided_direction: DecidedFamilyDirection | None = None,
) -> SpecialOfferPackageDescriptionInput:
    del teacher_context
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    facts = copy_facts(education_terms or {})
    if facts:
        product_title = correct_source_language(product_title)
        product_tagline = correct_source_language(product_tagline)
        course_rows = [{**row, **{key: correct_source_language(row.get(key)) for key in
                       ("title", "description", "course_description", "family_name")}} for row in course_rows]
    normalized_title = _normalize_required_text(
        product_title,
        code="package_description_product_title_required",
        limit=_TEXT_LIMITS["product_title"],
    )
    normalized_tagline = _normalize_optional_text(
        product_tagline,
        limit=_TEXT_LIMITS["product_tagline"],
    )

    selected_courses = _normalized_selected_courses(course_rows)
    if not selected_courses:
        raise SpecialOfferDomainError(
            "package_description_courses_required",
            status_code=409,
        )

    payload = {
        "schema_version": PACKAGE_DESCRIPTION_INPUT_SCHEMA_VERSION,
        "description_profile": PACKAGE_DESCRIPTION_PROFILE,
        "special_offer_id": normalized_special_offer_id,
        "teacher_id": normalized_teacher_id,
        "runtime_language": RUNTIME_LANGUAGE,
        "product": {
            "title": normalized_title,
            "tagline": normalized_tagline,
        },
        "selected_courses": selected_courses,
        **({"education_facts": facts} if facts else {}),
        # Only when a direction exists: an undirected input keeps the hash it
        # always had, so no bound description anywhere becomes "not current".
        **(
            {"decided_direction": decided_direction.payload()}
            if decided_direction is not None
            else {}
        ),
        "generation_policy": {
            "tone": "premium_cinematic",
            "language": RUNTIME_LANGUAGE,
            "synthesis": "coherent_transformational_journey",
            "must_not_be_simple_concatenation": True,
            "frontend_synthesis_allowed": False,
            "live_runtime_generation_allowed": False,
        },
    }
    return SpecialOfferPackageDescriptionInput(
        payload=payload,
        input_hash=hash_package_description_input_payload(payload),
    )


def canonical_package_description_input_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def hash_package_description_input_payload(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        canonical_package_description_input_json(payload).encode("utf-8")
    ).hexdigest()


def _normalized_selected_courses(
    course_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    courses: list[dict[str, Any]] = []
    sorted_rows = sorted(
        course_rows,
        key=lambda row: (
            int(row.get("selection_position") or row.get("position") or 0),
            str(row.get("course_id") or ""),
        ),
    )
    for row in sorted_rows:
        course_id = _normalize_uuid(
            row.get("course_id"),
            code="package_description_invalid_course_id",
        )
        position = int(row.get("selection_position") or row.get("position") or 0)
        if position <= 0:
            raise SpecialOfferDomainError(
                "package_description_invalid_course_ordering",
                status_code=409,
            )
        lesson_rows = _lesson_rows(row.get("lesson_title_signals"))
        lesson_titles = _normalize_lesson_title_signals(lesson_rows)
        courses.append(
            {
                "course_id": course_id,
                "selection_position": position,
                "title": _normalize_required_text(
                    row.get("title"),
                    code="package_description_course_title_required",
                    limit=_TEXT_LIMITS["course_title"],
                ),
                "family_name": _normalize_optional_text(
                    row.get("family_name"),
                    limit=_TEXT_LIMITS["family_name"],
                ),
                "description": _normalize_optional_text(
                    row.get("course_description") or row.get("description"),
                    limit=_TEXT_LIMITS["course_description"],
                ),
                "lesson_structure": {
                    "version": PACKAGE_DESCRIPTION_COURSE_STRUCTURE_VERSION,
                    "lesson_count": len(lesson_rows),
                    "lesson_title_signals": lesson_titles,
                },
            }
        )
    positions = [course["selection_position"] for course in courses]
    if positions != list(range(1, len(positions) + 1)):
        raise SpecialOfferDomainError(
            "package_description_invalid_course_ordering",
            status_code=409,
        )
    return courses


async def _fetch_course_journey_rows(
    db: Any,
    *,
    special_offer_id: str,
) -> list[dict[str, Any]]:
    query = """
        select
            soc.course_id,
            soc.position as selection_position,
            c.title,
            c.course_group_id::text as course_group_id,
            cf.name as family_name,
            cpc.description as course_description,
            coalesce(
                jsonb_agg(
                    jsonb_build_object(
                        'lesson_title', l.lesson_title,
                        'position', l.position
                    )
                    order by l.position asc, l.id asc
                ) filter (where l.id is not null),
                '[]'::jsonb
            ) as lesson_title_signals
        from app.special_offer_courses as soc
        join app.courses as c
          on c.id = soc.course_id
        left join app.course_families as cf
          on cf.id = c.course_group_id
        left join app.course_public_content as cpc
          on cpc.course_id = c.id
        left join app.lessons as l
          on l.course_id = c.id
         and l.retired = false
        where soc.special_offer_id = %s::uuid
        group by
            soc.course_id,
            soc.position,
            c.title,
            c.course_group_id,
            cf.name,
            cpc.description
        order by soc.position asc, soc.course_id asc
    """
    try:
        async with _connection_scope(db) as conn:
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query, (special_offer_id,))
                rows = await cur.fetchall()
    except PsycopgError as exc:
        raise _map_database_error(exc) from exc
    return [dict(row) for row in (rows or [])]


@asynccontextmanager
async def _connection_scope(db: Any):
    if hasattr(db, "cursor") and hasattr(db, "commit") and hasattr(db, "rollback"):
        yield db
        return
    if hasattr(db, "connection"):
        async with db.connection() as conn:  # type: ignore[attr-defined]
            yield conn
        return
    raise SpecialOfferDomainError(
        "special_offer_domain_unavailable",
        status_code=503,
    )


def _normalize_uuid(value: Any, *, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError) as exc:
        raise SpecialOfferDomainError(code, status_code=400) from exc


def _normalize_optional_text(
    value: Any,
    *,
    limit: int | None = None,
) -> str | None:
    normalized = _CONTROL_CHAR_RE.sub(" ", str(value or ""))
    normalized = _WHITESPACE_RE.sub(" ", normalized).strip()
    if limit is not None and len(normalized) > limit:
        normalized = normalized[:limit].rstrip()
    return normalized or None


def _normalize_required_text(
    value: Any,
    *,
    code: str,
    limit: int | None = None,
) -> str:
    normalized = _normalize_optional_text(value, limit=limit)
    if normalized is None:
        raise SpecialOfferDomainError(code, status_code=400)
    return normalized


def _lesson_rows(value: Any) -> list[Any]:
    """One entry per lesson of the course, as the journey query aggregates it."""
    raw_items: Any = value
    if isinstance(value, str):
        try:
            raw_items = json.loads(value)
        except ValueError:
            raw_items = []
    if not isinstance(raw_items, list):
        return []
    return [item for item in raw_items if item is not None]


def _normalize_lesson_title_signals(value: Any) -> list[str]:
    titles: list[str] = []
    for item in _lesson_rows(value):
        raw_title = item.get("lesson_title") if isinstance(item, Mapping) else item
        title = _normalize_optional_text(raw_title, limit=_TEXT_LIMITS["lesson_title"])
        if title and title not in titles:
            titles.append(title)
        if len(titles) >= _MAX_LESSON_TITLE_SIGNALS:
            break
    return titles


def _map_database_error(exc: PsycopgError) -> SpecialOfferDomainError:
    if isinstance(exc, (psycopg_errors.UndefinedTable, psycopg_errors.UndefinedColumn)):
        return SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        )
    return SpecialOfferDomainError(
        "package_description_input_unavailable",
        status_code=503,
    )


__all__ = [
    "PACKAGE_DESCRIPTION_INPUT_SCHEMA_VERSION",
    "PACKAGE_DESCRIPTION_PROFILE",
    "RUNTIME_LANGUAGE",
    "SpecialOfferPackageDescriptionInput",
    "build_special_offer_package_description_input",
    "build_special_offer_package_description_input_from_rows",
    "canonical_package_description_input_json",
    "hash_package_description_input_payload",
]
