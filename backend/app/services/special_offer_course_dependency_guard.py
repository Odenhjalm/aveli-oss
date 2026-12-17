from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence
from uuid import UUID

from psycopg import Error as PsycopgError
from psycopg.rows import dict_row

from ..db import pool
from .special_offer_package_description_input_service import (
    build_special_offer_package_description_input,
)
from .special_offers_service import SpecialOfferDomainError


ERROR_CODE = "special_offer_course_dependency_confirmation_required"
REASON_CODE = "course_dependency_changed"
PLAN_SCHEMA_VERSION = "special_offer_course_dependency_confirmation_v1"
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_PROTECTED_OFFER_PREDICATE_SQL = """
    lower(coalesce(so.lifecycle_status, '')) <> 'archived'
    and (
      lower(coalesce(so.lifecycle_status, '')) in ('active', 'prepared')
      or coalesce(so.sellable, false)
      or so.prepared_state_hash is not null
    )
"""


class SpecialOfferCourseDependencyError(Exception):
    def __init__(self, detail: dict[str, Any]) -> None:
        super().__init__(ERROR_CODE)
        self.detail = detail


@dataclass(frozen=True, slots=True)
class SpecialOfferCourseDependencyPlan:
    affected_course_ids: tuple[str, ...]
    mutation_kind: str
    affected_offers: tuple[dict[str, Any], ...]
    confirmation_plan_hash: str
    confirmed: bool
    changed_input_surfaces: tuple[str, ...] = ()

    @property
    def requires_invalidation(self) -> bool:
        return self.confirmed and bool(self.affected_offers)


def normalize_confirmation_hash(value: Any) -> str | None:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    return normalized


async def require_course_dependency_confirmation(
    *,
    course_id: str,
    mutation_kind: str,
    confirmation_hash: str | None,
    mutation_fingerprint: Mapping[str, Any] | None = None,
) -> SpecialOfferCourseDependencyPlan:
    return await require_courses_dependency_confirmation(
        course_ids=[course_id],
        mutation_kind=mutation_kind,
        confirmation_hash=confirmation_hash,
        mutation_fingerprint=mutation_fingerprint,
        changed_input_surfaces=("selected_course_dependency",),
    )


async def require_courses_dependency_confirmation(
    *,
    course_ids: Sequence[str],
    mutation_kind: str,
    confirmation_hash: str | None,
    mutation_fingerprint: Mapping[str, Any] | None = None,
    changed_input_surfaces: Sequence[str] | None = None,
) -> SpecialOfferCourseDependencyPlan:
    normalized_course_ids = tuple(
        dict.fromkeys(
            _normalize_uuid(course_id, code="invalid_course_id")
            for course_id in course_ids
            if str(course_id or "").strip()
        )
    )
    normalized_mutation_kind = _normalize_token(mutation_kind, "mutation_kind")
    normalized_surfaces = _normalize_changed_input_surfaces(
        changed_input_surfaces or ("selected_course_dependency",)
    )
    if not normalized_course_ids:
        raise SpecialOfferDomainError("invalid_course_id", status_code=400)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        enriched_offers = await _enriched_affected_offers(
            conn,
            await _affected_offer_rows(conn, normalized_course_ids),
        )

    return _require_confirmation_from_enriched_offers(
        affected_course_ids=normalized_course_ids,
        mutation_kind=normalized_mutation_kind,
        mutation_fingerprint=mutation_fingerprint or {},
        changed_input_surfaces=normalized_surfaces,
        enriched_offers=enriched_offers,
        confirmation_hash=confirmation_hash,
    )


async def require_special_offer_dependency_confirmation(
    *,
    special_offer_id: str,
    mutation_kind: str,
    confirmation_hash: str | None,
    mutation_fingerprint: Mapping[str, Any] | None = None,
    changed_input_surfaces: Sequence[str] | None = None,
) -> SpecialOfferCourseDependencyPlan:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="invalid_special_offer_id",
    )
    normalized_mutation_kind = _normalize_token(mutation_kind, "mutation_kind")
    normalized_surfaces = _normalize_changed_input_surfaces(changed_input_surfaces)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        enriched_offers = await _enriched_affected_offers(
            conn,
            await _affected_offer_rows_for_special_offer(
                conn,
                normalized_special_offer_id,
            ),
        )

    return _require_confirmation_from_enriched_offers(
        affected_course_ids=(),
        mutation_kind=normalized_mutation_kind,
        mutation_fingerprint=mutation_fingerprint or {},
        changed_input_surfaces=normalized_surfaces,
        enriched_offers=enriched_offers,
        confirmation_hash=confirmation_hash,
    )


def _require_confirmation_from_enriched_offers(
    *,
    affected_course_ids: Sequence[str],
    mutation_kind: str,
    mutation_fingerprint: Mapping[str, Any],
    changed_input_surfaces: Sequence[str],
    enriched_offers: Sequence[Mapping[str, Any]],
    confirmation_hash: str | None,
) -> SpecialOfferCourseDependencyPlan:
    if not enriched_offers:
        return SpecialOfferCourseDependencyPlan(
            affected_course_ids=tuple(affected_course_ids),
            mutation_kind=mutation_kind,
            affected_offers=(),
            confirmation_plan_hash="",
            confirmed=True,
            changed_input_surfaces=tuple(changed_input_surfaces),
        )
    plan_hash = _confirmation_plan_hash(
        course_ids=affected_course_ids,
        mutation_kind=mutation_kind,
        mutation_fingerprint=mutation_fingerprint,
        changed_input_surfaces=changed_input_surfaces,
        affected_offers=enriched_offers,
    )
    provided_hash = normalize_confirmation_hash(confirmation_hash)
    confirmed = provided_hash == plan_hash
    plan = SpecialOfferCourseDependencyPlan(
        affected_course_ids=tuple(affected_course_ids),
        mutation_kind=mutation_kind,
        affected_offers=tuple(enriched_offers),
        confirmation_plan_hash=plan_hash,
        confirmed=confirmed,
        changed_input_surfaces=tuple(changed_input_surfaces),
    )
    if not confirmed:
        raise SpecialOfferCourseDependencyError(
            _confirmation_required_detail(
                plan,
                confirmation_status=(
                    "missing" if provided_hash is None else "mismatch"
                ),
            )
        )
    return plan


async def course_ids_for_family(
    *,
    course_family_id: str,
    teacher_id: str,
) -> tuple[str, ...]:
    normalized_course_family_id = _normalize_uuid(
        course_family_id,
        code="invalid_course_family_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="invalid_teacher_id",
    )
    query = """
        select c.id::text as course_id
         from app.courses as c
         where c.course_group_id = %s::uuid
           and c.teacher_id = %s::uuid
         order by c.id::text asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query, (normalized_course_family_id, normalized_teacher_id)
            )
            rows = await cur.fetchall()
    return tuple(str(row["course_id"]) for row in rows or [])


async def append_course_dependency_invalidation_events(
    plan: SpecialOfferCourseDependencyPlan | None,
    *,
    actor_subject_id: str,
) -> list[dict[str, Any]]:
    if plan is None or not plan.requires_invalidation:
        return []
    normalized_actor_subject_id = _normalize_uuid(
        actor_subject_id,
        code="invalid_actor_subject_id",
    )
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            inserted = await append_course_dependency_invalidation_events_to_connection(
                conn,
                plan,
                actor_subject_id=normalized_actor_subject_id,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    return inserted


async def append_course_dependency_invalidation_events_to_connection(
    conn: Any,
    plan: SpecialOfferCourseDependencyPlan | None,
    *,
    actor_subject_id: str,
) -> list[dict[str, Any]]:
    if plan is None or not plan.requires_invalidation:
        return []
    normalized_actor_subject_id = _normalize_uuid(
        actor_subject_id,
        code="invalid_actor_subject_id",
    )
    inserted: list[dict[str, Any]] = []
    for offer in plan.affected_offers:
        generation_id = str(offer.get("current_binding_generation_id") or "").strip()
        if not generation_id:
            continue
        row = await _insert_unbind_event(
            conn,
            special_offer_id=str(offer["special_offer_id"]),
            generation_id=generation_id,
            actor_subject_id=normalized_actor_subject_id,
            plan=plan,
        )
        if row is not None:
            inserted.append(row)
    return inserted


async def _affected_offer_rows(
    conn: Any,
    course_ids: Sequence[str],
) -> list[dict[str, Any]]:
    query = """
        select distinct
               soc.course_id::text as course_id,
               so.id::text as special_offer_id,
               nullif(btrim(coalesce(so.product_title, '')), '') as title,
               so.lifecycle_status,
               coalesce(so.sellable, false) as sellable,
               so.prepared_state_hash is not null as prepared
          from app.special_offer_courses as soc
          join app.special_offers as so
            on so.id = soc.special_offer_id
         where soc.course_id = any(%s::uuid[])
           and (""" + _PROTECTED_OFFER_PREDICATE_SQL + """)
         order by so.id::text asc, soc.course_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(course_ids),))
        rows = await cur.fetchall()
    return [dict(row) for row in rows or []]


async def _affected_offer_rows_for_special_offer(
    conn: Any,
    special_offer_id: str,
) -> list[dict[str, Any]]:
    query = """
        select
               null::text as course_id,
               so.id::text as special_offer_id,
               nullif(btrim(coalesce(so.product_title, '')), '') as title,
               so.lifecycle_status,
               coalesce(so.sellable, false) as sellable,
               so.prepared_state_hash is not null as prepared
          from app.special_offers as so
         where so.id = %s::uuid
           and (""" + _PROTECTED_OFFER_PREDICATE_SQL + """)
         order by so.id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (special_offer_id,))
        rows = await cur.fetchall()
    return [dict(row) for row in rows or []]


async def _enriched_affected_offers(
    conn: Any,
    affected_offers: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    enriched_offers = []
    for offer in affected_offers:
        enriched_offers.append(
            await _enrich_offer_with_package_description_state(conn, offer)
        )
    return enriched_offers


async def _enrich_offer_with_package_description_state(
    conn: Any,
    offer: Mapping[str, Any],
) -> dict[str, Any]:
    result = {
        "special_offer_id": str(offer["special_offer_id"]),
        "title": str(offer.get("title") or "").strip() or None,
        "course_id": str(offer.get("course_id") or "").strip() or None,
        "lifecycle_status": offer.get("lifecycle_status"),
        "sellable": bool(offer.get("sellable")),
        "prepared": bool(offer.get("prepared")),
        "current_package_description_input_hash": None,
        "current_binding_generation_id": None,
        "current_binding_input_hash": None,
    }
    try:
        package_input = await build_special_offer_package_description_input(
            conn,
            special_offer_id=result["special_offer_id"],
        )
        result["current_package_description_input_hash"] = package_input.input_hash
    except SpecialOfferDomainError as exc:
        result["package_description_input_error_code"] = exc.code

    row = await _current_binding_row(conn, result["special_offer_id"])
    if row is not None:
        result["current_binding_generation_id"] = str(row["generation_id"])
        result["current_binding_input_hash"] = row.get("input_hash")
    return result


async def _current_binding_row(
    conn: Any,
    special_offer_id: str,
) -> dict[str, Any] | None:
    query = """
        select generation_id::text as generation_id,
               input_hash
          from app.special_offer_package_description_current_binding
         where special_offer_id = %s::uuid
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (special_offer_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def _insert_unbind_event(
    conn: Any,
    *,
    special_offer_id: str,
    generation_id: str,
    actor_subject_id: str,
    plan: SpecialOfferCourseDependencyPlan,
) -> dict[str, Any] | None:
    request_id = f"course-dependency:{plan.confirmation_plan_hash}:{special_offer_id}"
    metadata = {
        "runtime": "studio_course_dependency_guard",
        "reason": REASON_CODE,
        "mutation_kind": plan.mutation_kind,
        "affected_course_ids": list(plan.affected_course_ids),
        "changed_input_surfaces": list(plan.changed_input_surfaces),
        "confirmation_plan_hash": plan.confirmation_plan_hash,
    }
    query = """
        insert into app.special_offer_package_description_binding_events (
            special_offer_id,
            generation_id,
            binding_status,
            actor_subject_id,
            reason_code,
            request_id,
            metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            'unbound',
            %s::uuid,
            %s,
            %s,
            %s::jsonb
        )
        on conflict (special_offer_id, request_id) where request_id is not null
        do nothing
        returning id::text as id,
                  special_offer_id::text as special_offer_id,
                  generation_id::text as generation_id,
                  binding_status,
                  reason_code,
                  request_id,
                  event_sequence
    """
    try:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    special_offer_id,
                    generation_id,
                    actor_subject_id,
                    REASON_CODE,
                    request_id,
                    json.dumps(metadata, ensure_ascii=False, sort_keys=True),
                ),
            )
            row = await cur.fetchone()
    except PsycopgError:
        raise
    return dict(row) if row else None


def _confirmation_required_detail(
    plan: SpecialOfferCourseDependencyPlan,
    *,
    confirmation_status: str,
) -> dict[str, Any]:
    return {
        "error_code": ERROR_CODE,
        "message": "Special Offer package-description dependency confirmation is required.",
        "confirmation_status": confirmation_status,
        "affected_offer_ids": [
            offer["special_offer_id"] for offer in plan.affected_offers
        ],
        "affected_offers": [dict(offer) for offer in plan.affected_offers],
        "affected_course_id": (
            plan.affected_course_ids[0] if plan.affected_course_ids else None
        ),
        "affected_course_ids": list(plan.affected_course_ids),
        "mutation_kind": plan.mutation_kind,
        "changed_input_surfaces": list(plan.changed_input_surfaces),
        "confirmation_plan_hash": plan.confirmation_plan_hash,
    }


def _confirmation_plan_hash(
    *,
    course_ids: Sequence[str],
    mutation_kind: str,
    mutation_fingerprint: Mapping[str, Any],
    changed_input_surfaces: Sequence[str],
    affected_offers: Sequence[Mapping[str, Any]],
) -> str:
    payload = {
        "schema_version": PLAN_SCHEMA_VERSION,
        "course_ids": list(course_ids),
        "mutation_kind": mutation_kind,
        "changed_input_surfaces": list(changed_input_surfaces),
        "mutation_fingerprint": _stable_json_value(mutation_fingerprint),
        "affected_offers": [
            {
                "special_offer_id": offer.get("special_offer_id"),
                "course_id": offer.get("course_id"),
                "title": offer.get("title"),
                "lifecycle_status": offer.get("lifecycle_status"),
                "sellable": bool(offer.get("sellable")),
                "prepared": bool(offer.get("prepared")),
                "current_package_description_input_hash": offer.get(
                    "current_package_description_input_hash"
                ),
                "current_binding_generation_id": offer.get(
                    "current_binding_generation_id"
                ),
                "current_binding_input_hash": offer.get("current_binding_input_hash"),
            }
            for offer in affected_offers
        ],
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _stable_json_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _stable_json_value(value[key]) for key in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_stable_json_value(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    return value


def _normalize_changed_input_surfaces(
    surfaces: Sequence[str] | None,
) -> tuple[str, ...]:
    normalized = tuple(
        dict.fromkeys(
            _normalize_token(surface, "changed_input_surface")
            for surface in (surfaces or ())
            if str(surface or "").strip()
        )
    )
    return normalized


def _normalize_uuid(value: Any, *, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError) as exc:
        raise SpecialOfferDomainError(code, status_code=400) from exc


def _normalize_token(value: Any, label: str) -> str:
    normalized = str(value or "").strip().lower()
    if not normalized:
        raise SpecialOfferDomainError(f"invalid_{label}", status_code=400)
    return normalized


def is_confirmation_hash(value: str | None) -> bool:
    return bool(value and _HASH_RE.fullmatch(value))


__all__ = [
    "ERROR_CODE",
    "REASON_CODE",
    "SpecialOfferCourseDependencyError",
    "SpecialOfferCourseDependencyPlan",
    "append_course_dependency_invalidation_events",
    "append_course_dependency_invalidation_events_to_connection",
    "course_ids_for_family",
    "is_confirmation_hash",
    "normalize_confirmation_hash",
    "require_course_dependency_confirmation",
    "require_courses_dependency_confirmation",
    "require_special_offer_dependency_confirmation",
]
