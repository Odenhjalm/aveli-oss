from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import json
from typing import Any, AsyncIterator, Mapping, Sequence

from ..repositories import automated_family_offer_draft_candidates as repo


SOURCE_AUTHORITY = "family_premium_progression"
DRAFT_STATUS_CANDIDATE_ONLY = "candidate_only"
DRAFT_STATUS_BLOCKED = "blocked"

CANDIDATE_STATE_ELIGIBLE = "eligible_draft_candidate"
CANDIDATE_STATE_BLOCKED_EXISTING_ACTIVE_OFFER = "blocked_existing_active_offer"
CANDIDATE_STATE_BLOCKED_ARCHIVED_OFFER_MANUAL_REVIEW = (
    "blocked_archived_offer_manual_review"
)
CANDIDATE_STATE_BLOCKED_NO_PREMIUM_PATH = "blocked_no_premium_path"
CANDIDATE_STATE_BLOCKED_ONE_PREMIUM_CONTINUATION = (
    "blocked_one_premium_continuation"
)
CANDIDATE_STATE_BLOCKED_PROBE_OR_TEST = "blocked_probe_or_test"
CANDIDATE_STATE_BLOCKED_AMBIGUOUS_PROGRESSION = "blocked_ambiguous_progression"

PROGRESSION_CLASS_NO_PREMIUM_PATH = "no_premium_path"
PROGRESSION_CLASS_ONE_PREMIUM_CONTINUATION = "one_premium_continuation"
PROGRESSION_CLASS_TWO_STEP_PREMIUM_PATH = "two_step_premium_path"
PROGRESSION_CLASS_MULTI_STEP_PREMIUM_PATH = "multi_step_premium_path"
PROGRESSION_CLASS_AMBIGUOUS_MANUAL_REVIEW = "ambiguous_manual_review"
PROGRESSION_CLASS_EXCLUDED_PROBE_OR_TEST = "excluded_probe_or_test"

_NON_ARCHIVED_BLOCKING_STATUSES = frozenset({"draft", "prepared", "active"})
_PROBE_OR_TEST_TOKENS = frozenset(
    {
        "debug",
        "demo",
        "draft",
        "fixture",
        "playground",
        "probe",
        "sandbox",
        "test",
        "testing",
    }
)


async def list_automated_family_offer_draft_candidates(db: Any) -> list[dict[str, Any]]:
    async with _connection_scope(db) as conn:
        family_rows = await repo.list_family_course_progression_rows(conn)
        offer_rows = await repo.list_special_offer_package_rows(conn)

    return build_automated_family_offer_draft_candidates(
        family_course_rows=family_rows,
        special_offer_package_rows=offer_rows,
    )


def build_automated_family_offer_draft_candidates(
    *,
    family_course_rows: Sequence[Mapping[str, Any]],
    special_offer_package_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    families = _group_family_course_rows(family_course_rows)
    offers = _group_special_offer_package_rows(special_offer_package_rows)
    return [
        _build_family_candidate(family, offers)
        for family in sorted(
            families.values(),
            key=lambda item: (
                _text(item.get("family_title")) or "",
                _text(item.get("course_group_id")) or "",
            ),
        )
    ]


def _build_family_candidate(
    family: Mapping[str, Any],
    offers: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    course_group_id = _required_text(family.get("course_group_id"))
    family_title = _text(family.get("family_title")) or "Course Family"
    courses = _sorted_courses(list(family.get("courses") or []))
    active_courses = [
        course
        for course in courses
        if _text(course.get("visibility")) == "public"
        and course.get("content_ready") is True
    ]

    candidate_id = _candidate_id(
        course_group_id=course_group_id,
        intro_course_id=None,
        premium_course_ids=[],
    )
    progression_class = PROGRESSION_CLASS_AMBIGUOUS_MANUAL_REVIEW
    state = CANDIDATE_STATE_BLOCKED_AMBIGUOUS_PROGRESSION
    intro_course: Mapping[str, Any] | None = None
    premium_courses: list[Mapping[str, Any]] = []
    duplicate_evidence = _duplicate_prevention_evidence(
        course_group_id=course_group_id,
        offers=offers,
        premium_course_ids=[],
    )

    if _is_probe_test_or_inactive_family(family_title, courses, active_courses):
        progression_class = PROGRESSION_CLASS_EXCLUDED_PROBE_OR_TEST
        state = CANDIDATE_STATE_BLOCKED_PROBE_OR_TEST
    else:
        intro_courses = [
            course
            for course in active_courses
            if _text(course.get("required_enrollment_source")) == "intro"
        ]
        premium_courses = [
            course
            for course in active_courses
            if _text(course.get("required_enrollment_source")) == "purchase"
        ]
        unclassified_active_courses = [
            course
            for course in active_courses
            if _text(course.get("required_enrollment_source"))
            not in {"intro", "purchase"}
        ]

        if (
            len(intro_courses) != 1
            or unclassified_active_courses
            or _has_ambiguous_positions(active_courses)
        ):
            progression_class = PROGRESSION_CLASS_AMBIGUOUS_MANUAL_REVIEW
            state = CANDIDATE_STATE_BLOCKED_AMBIGUOUS_PROGRESSION
        else:
            intro_course = intro_courses[0]
            premium_courses = _sorted_courses(premium_courses)
            if _premium_order_is_ambiguous(intro_course, premium_courses):
                progression_class = PROGRESSION_CLASS_AMBIGUOUS_MANUAL_REVIEW
                state = CANDIDATE_STATE_BLOCKED_AMBIGUOUS_PROGRESSION
            else:
                premium_course_ids = [_required_text(course.get("course_id")) for course in premium_courses]
                candidate_id = _candidate_id(
                    course_group_id=course_group_id,
                    intro_course_id=_required_text(intro_course.get("course_id")),
                    premium_course_ids=premium_course_ids,
                )
                duplicate_evidence = _duplicate_prevention_evidence(
                    course_group_id=course_group_id,
                    offers=offers,
                    premium_course_ids=premium_course_ids,
                )
                premium_count = len(premium_courses)
                if premium_count == 0:
                    progression_class = PROGRESSION_CLASS_NO_PREMIUM_PATH
                    state = CANDIDATE_STATE_BLOCKED_NO_PREMIUM_PATH
                elif premium_count == 1:
                    progression_class = PROGRESSION_CLASS_ONE_PREMIUM_CONTINUATION
                    state = CANDIDATE_STATE_BLOCKED_ONE_PREMIUM_CONTINUATION
                elif duplicate_evidence["non_archived_blocking_offer_count"] > 0:
                    progression_class = _premium_path_class(premium_count)
                    state = CANDIDATE_STATE_BLOCKED_EXISTING_ACTIVE_OFFER
                elif duplicate_evidence["archived_blocking_offer_count"] > 0:
                    progression_class = _premium_path_class(premium_count)
                    state = CANDIDATE_STATE_BLOCKED_ARCHIVED_OFFER_MANUAL_REVIEW
                else:
                    progression_class = _premium_path_class(premium_count)
                    state = CANDIDATE_STATE_ELIGIBLE

    progression_evidence = _progression_evidence(
        all_courses=courses,
        active_courses=active_courses,
        intro_course=intro_course,
        premium_courses=premium_courses,
    )

    candidate = {
        "source_authority": SOURCE_AUTHORITY,
        "candidate_id": candidate_id,
        "course_group_id": course_group_id,
        "family_title": family_title,
        "intro_course_id": (
            _text(intro_course.get("course_id")) if intro_course is not None else None
        ),
        "included_premium_course_ids": [
            _required_text(course.get("course_id")) for course in premium_courses
        ],
        "progression_class": progression_class,
        "candidate_state": state,
        "progression_evidence": progression_evidence,
        "duplicate_prevention_evidence": duplicate_evidence,
        "price_evidence": _price_evidence(premium_courses),
        "draft_status": (
            DRAFT_STATUS_CANDIDATE_ONLY
            if state == CANDIDATE_STATE_ELIGIBLE
            else DRAFT_STATUS_BLOCKED
        ),
    }
    if state == CANDIDATE_STATE_ELIGIBLE:
        candidate.update(_suggested_product_surface(family_title, premium_courses))
    return candidate


def _group_family_course_rows(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    families: dict[str, dict[str, Any]] = {}
    for row in rows:
        course_group_id = _required_text(row.get("course_group_id"))
        family = families.setdefault(
            course_group_id,
            {
                "course_group_id": course_group_id,
                "family_title": _text(row.get("family_title")) or "Course Family",
                "family_teacher_id": _text(row.get("family_teacher_id")),
                "courses": [],
            },
        )
        course_id = _text(row.get("course_id"))
        if course_id is None:
            continue
        family["courses"].append(
            {
                "course_id": course_id,
                "course_teacher_id": _text(row.get("course_teacher_id")),
                "course_title": _text(row.get("course_title")),
                "course_slug": _text(row.get("course_slug")),
                "group_position": _int_or_none(row.get("group_position")),
                "visibility": _text(row.get("visibility")),
                "content_ready": row.get("content_ready") is True,
                "required_enrollment_source": _text(
                    row.get("required_enrollment_source")
                ),
                "price_amount_cents": _int_or_none(row.get("price_amount_cents")),
                "price_currency": _text(row.get("price_currency")) or "sek",
                "sellable": row.get("sellable") is True,
            }
        )
    return families


def _group_special_offer_package_rows(
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    offers: dict[str, dict[str, Any]] = {}
    for row in rows:
        offer_id = _text(row.get("special_offer_id"))
        if offer_id is None:
            continue
        offer = offers.setdefault(
            offer_id,
            {
                "special_offer_id": offer_id,
                "special_offer_teacher_id": _text(
                    row.get("special_offer_teacher_id")
                ),
                "lifecycle_status": _text(row.get("lifecycle_status")) or "",
                "special_offer_sellable": row.get("special_offer_sellable") is True,
                "prepared_at": row.get("prepared_at"),
                "special_offer_price_amount_cents": _int_or_none(
                    row.get("special_offer_price_amount_cents")
                ),
                "special_offer_price_currency": _text(
                    row.get("special_offer_price_currency")
                )
                or "sek",
                "courses": [],
            },
        )
        course_id = _text(row.get("course_id"))
        if course_id is None:
            continue
        offer["courses"].append(
            {
                "course_id": course_id,
                "package_position": _int_or_none(row.get("package_position")),
                "course_group_id": _text(row.get("course_group_id")),
                "required_enrollment_source": _text(
                    row.get("required_enrollment_source")
                ),
            }
        )
    return list(offers.values())


def _duplicate_prevention_evidence(
    *,
    course_group_id: str,
    offers: Sequence[Mapping[str, Any]],
    premium_course_ids: Sequence[str],
) -> dict[str, Any]:
    premium_course_id_set = set(premium_course_ids)
    matching_offers: list[dict[str, Any]] = []
    non_archived_blocking = 0
    archived_blocking = 0
    for offer in offers:
        courses = list(offer.get("courses") or [])
        offer_course_ids = {
            _text(course.get("course_id"))
            for course in courses
            if _text(course.get("course_id")) is not None
        }
        offer_family_ids = {
            _text(course.get("course_group_id"))
            for course in courses
            if _text(course.get("course_group_id")) is not None
        }
        overlaps_family = course_group_id in offer_family_ids
        overlaps_package = bool(premium_course_id_set & offer_course_ids)
        exact_package_match = bool(premium_course_id_set) and (
            offer_course_ids == premium_course_id_set
        )
        if not overlaps_family and not overlaps_package and not exact_package_match:
            continue

        lifecycle_status = (_text(offer.get("lifecycle_status")) or "").lower()
        if lifecycle_status in _NON_ARCHIVED_BLOCKING_STATUSES:
            non_archived_blocking += 1
        elif lifecycle_status == "archived":
            archived_blocking += 1

        matching_offers.append(
            {
                "special_offer_id": _text(offer.get("special_offer_id")),
                "lifecycle_status": lifecycle_status,
                "overlaps_family": overlaps_family,
                "overlaps_package": overlaps_package,
                "exact_package_match": exact_package_match,
                "package_course_ids": sorted(course_id for course_id in offer_course_ids if course_id),
            }
        )

    return {
        "matching_special_offer_count": len(matching_offers),
        "non_archived_blocking_offer_count": non_archived_blocking,
        "archived_blocking_offer_count": archived_blocking,
        "matching_special_offers": matching_offers,
    }


def _progression_evidence(
    *,
    all_courses: Sequence[Mapping[str, Any]],
    active_courses: Sequence[Mapping[str, Any]],
    intro_course: Mapping[str, Any] | None,
    premium_courses: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    return {
        "all_course_count": len(all_courses),
        "active_course_count": len(active_courses),
        "intro_course_count": (
            1
            if intro_course is not None
            else sum(
                1
                for course in active_courses
                if _text(course.get("required_enrollment_source")) == "intro"
            )
        ),
        "premium_continuation_count": len(premium_courses),
        "ordered_progression": [
            {
                "course_id": _text(course.get("course_id")),
                "group_position": course.get("group_position"),
                "required_enrollment_source": _text(
                    course.get("required_enrollment_source")
                ),
            }
            for course in _sorted_courses(active_courses)
        ],
    }


def _price_evidence(courses: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    individual_prices = [
        {
            "course_id": _text(course.get("course_id")),
            "price_amount_cents": course.get("price_amount_cents"),
            "price_currency": _text(course.get("price_currency")) or "sek",
            "sellable": course.get("sellable") is True,
        }
        for course in courses
    ]
    currencies = sorted(
        {
            str(price["price_currency"])
            for price in individual_prices
            if price["price_currency"]
        }
    )
    all_prices_present = all(
        isinstance(price["price_amount_cents"], int) for price in individual_prices
    )
    single_currency = len(currencies) == 1
    price_sum = (
        sum(int(price["price_amount_cents"]) for price in individual_prices)
        if all_prices_present and single_currency
        else None
    )
    discount_preview = None
    if price_sum is not None:
        discount_preview = {
            "basis": "individual_course_price_sum",
            "discount_percent": 20,
            "preview_amount_cents": int(round(price_sum * 0.8)),
            "authority": "non_authoritative_preview",
        }
    return {
        "individual_course_prices": individual_prices,
        "individual_course_price_sum_cents": price_sum,
        "currency_evidence": currencies,
        "all_prices_present": all_prices_present,
        "discount_preview": discount_preview,
        "final_price_authority": "manual_approval_required",
    }


def _suggested_product_surface(
    family_title: str,
    premium_courses: Sequence[Mapping[str, Any]],
) -> dict[str, str]:
    course_count = len(premium_courses)
    return {
        "suggested_title": f"{family_title} Premium Continuation",
        "suggested_tagline": f"{course_count} premium continuation courses",
        "suggested_description": (
            "Draft suggestion from ordered family premium progression evidence. "
            "Manual approval is required before prepare, activation, or checkout."
        ),
    }


def _premium_path_class(premium_count: int) -> str:
    if premium_count == 2:
        return PROGRESSION_CLASS_TWO_STEP_PREMIUM_PATH
    return PROGRESSION_CLASS_MULTI_STEP_PREMIUM_PATH


def _premium_order_is_ambiguous(
    intro_course: Mapping[str, Any],
    premium_courses: Sequence[Mapping[str, Any]],
) -> bool:
    intro_position = _int_or_none(intro_course.get("group_position"))
    if intro_position is None:
        return True
    for course in premium_courses:
        position = _int_or_none(course.get("group_position"))
        if position is None or position <= intro_position:
            return True
    return False


def _has_ambiguous_positions(courses: Sequence[Mapping[str, Any]]) -> bool:
    positions: list[int] = []
    for course in courses:
        position = _int_or_none(course.get("group_position"))
        if position is None:
            return True
        positions.append(position)
    return len(positions) != len(set(positions))


def _is_probe_test_or_inactive_family(
    family_title: str,
    courses: Sequence[Mapping[str, Any]],
    active_courses: Sequence[Mapping[str, Any]],
) -> bool:
    if not courses or not active_courses:
        return True
    searchable_values = [family_title]
    for course in courses:
        searchable_values.extend(
            [
                _text(course.get("course_title")) or "",
                _text(course.get("course_slug")) or "",
            ]
        )
    tokens = {
        token
        for value in searchable_values
        for token in _tokenize_probe_test_text(value)
    }
    return bool(tokens & _PROBE_OR_TEST_TOKENS)


def _tokenize_probe_test_text(value: str) -> set[str]:
    normalized = "".join(
        character.lower() if character.isalnum() else " " for character in value
    )
    return {token for token in normalized.split() if token}


def _candidate_id(
    *,
    course_group_id: str,
    intro_course_id: str | None,
    premium_course_ids: Sequence[str],
) -> str:
    payload = {
        "source_authority": SOURCE_AUTHORITY,
        "course_group_id": course_group_id,
        "intro_course_id": intro_course_id,
        "included_premium_course_ids": list(premium_course_ids),
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return f"{SOURCE_AUTHORITY}:{digest}"


def _sorted_courses(courses: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return sorted(
        courses,
        key=lambda course: (
            _int_or_none(course.get("group_position")) is None,
            _int_or_none(course.get("group_position")) or 0,
            _text(course.get("course_id")) or "",
        ),
    )


def _text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _required_text(value: Any) -> str:
    normalized = _text(value)
    if normalized is None:
        raise ValueError("automated_family_offer_draft_candidate_missing_text")
    return normalized


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@asynccontextmanager
async def _connection_scope(db: Any) -> AsyncIterator[Any]:
    if hasattr(db, "cursor") and hasattr(db, "commit") and hasattr(db, "rollback"):
        yield db
        return
    if hasattr(db, "connection"):
        async with db.connection() as conn:  # type: ignore[attr-defined]
            yield conn
        return
    raise RuntimeError("automated_family_offer_draft_candidate_invalid_db_handle")


__all__ = [
    "CANDIDATE_STATE_BLOCKED_AMBIGUOUS_PROGRESSION",
    "CANDIDATE_STATE_BLOCKED_ARCHIVED_OFFER_MANUAL_REVIEW",
    "CANDIDATE_STATE_BLOCKED_EXISTING_ACTIVE_OFFER",
    "CANDIDATE_STATE_BLOCKED_NO_PREMIUM_PATH",
    "CANDIDATE_STATE_BLOCKED_ONE_PREMIUM_CONTINUATION",
    "CANDIDATE_STATE_BLOCKED_PROBE_OR_TEST",
    "CANDIDATE_STATE_ELIGIBLE",
    "DRAFT_STATUS_CANDIDATE_ONLY",
    "SOURCE_AUTHORITY",
    "build_automated_family_offer_draft_candidates",
    "list_automated_family_offer_draft_candidates",
]
