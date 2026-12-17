from __future__ import annotations

from contextlib import asynccontextmanager
import re
from typing import Any, AsyncIterator, Mapping, Sequence
from uuid import UUID

from psycopg import Error as PsycopgError
from psycopg import errors as psycopg_errors
from psycopg.rows import dict_row

from ..repositories import special_offers as special_offers_repo
from ..schemas.special_offers import (
    SpecialOfferCourse,
    SpecialOfferRead,
)

_REASON_CODE_RE = re.compile(r"^[a-z0-9_.:-]+$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_WHITESPACE_RE = re.compile(r"\s+")
_PRODUCT_SURFACE_LIMITS = {
    "product_title": 96,
    "product_description": 600,
    "product_tagline": 140,
}


class SpecialOfferDomainError(Exception):
    status_code = 400

    def __init__(
        self,
        code: str,
        *,
        status_code: int | None = None,
        context: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(code)
        if status_code is not None:
            self.status_code = status_code
        self.code = code
        self.context = dict(context or {})


async def create_offer(
    db: Any,
    teacher_id: UUID | str,
    course_ids: list[UUID | str],
    price_amount_cents: int,
    price_currency: str = "sek",
    product_title: str | None = None,
    product_description: str | None = None,
    product_tagline: str | None = None,
) -> SpecialOfferRead:
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    normalized_course_ids = _normalize_ordered_course_ids(course_ids)
    normalized_price_amount = _validate_price_amount(price_amount_cents)
    normalized_price_currency = _validate_price_currency(price_currency)
    normalized_product_title = normalize_product_surface_field(
        "product_title",
        product_title,
    )
    normalized_product_description = normalize_product_surface_field(
        "product_description",
        product_description,
    )
    normalized_product_tagline = normalize_product_surface_field(
        "product_tagline",
        product_tagline,
    )

    async with _write_transaction(db) as conn:
        await _validate_selected_courses(
            conn,
            teacher_id=normalized_teacher_id,
            course_ids=normalized_course_ids,
        )
        try:
            created_row = await special_offers_repo.create_special_offer(
                conn,
                teacher_id=normalized_teacher_id,
                price_amount_cents=normalized_price_amount,
                price_currency=normalized_price_currency,
                product_title=normalized_product_title,
                product_description=normalized_product_description,
                product_tagline=normalized_product_tagline,
            )
            special_offer_id = str(created_row["id"])
            # IMPORTANT:
            # Course replacement relies on a DEFERRABLE constraint trigger in the database.
            # The intermediate state (0 rows) is allowed inside the transaction only.
            # Final commit enforces 1..5 rows and contiguous ordering.
            await special_offers_repo.replace_special_offer_courses(
                conn,
                special_offer_id=special_offer_id,
                ordered_course_ids=normalized_course_ids,
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc

    return await get_offer(db, special_offer_id)


async def update_offer_courses(
    db: Any,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    course_ids: list[UUID | str],
) -> SpecialOfferRead:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    normalized_course_ids = _normalize_ordered_course_ids(course_ids)
    current_offer = await get_offer(db, normalized_special_offer_id)
    _ensure_offer_owner(current_offer, normalized_teacher_id)
    _ensure_offer_not_archived(current_offer)

    async with _write_transaction(db) as conn:
        await _require_owned_special_offer(
            conn,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
        )
        await _validate_selected_courses(
            conn,
            teacher_id=normalized_teacher_id,
            course_ids=normalized_course_ids,
        )
        try:
            # IMPORTANT:
            # Course replacement relies on a DEFERRABLE constraint trigger in the database.
            # The intermediate state (0 rows) is allowed inside the transaction only.
            # Final commit enforces 1..5 rows and contiguous ordering.
            await special_offers_repo.replace_special_offer_courses(
                conn,
                special_offer_id=normalized_special_offer_id,
                ordered_course_ids=normalized_course_ids,
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc

    return await get_offer(db, normalized_special_offer_id)


async def update_offer_price(
    db: Any,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    price_amount_cents: int,
    price_currency: str | None = None,
) -> SpecialOfferRead:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    normalized_price_amount = _validate_price_amount(price_amount_cents)
    current_offer = await get_offer(db, normalized_special_offer_id)
    _ensure_offer_owner(current_offer, normalized_teacher_id)
    _ensure_offer_not_archived(current_offer)
    normalized_price_currency = (
        _validate_price_currency(price_currency)
        if price_currency is not None
        else str(current_offer.price_currency)
    )

    async with _write_transaction(db) as conn:
        await _require_owned_special_offer(
            conn,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
        )
        try:
            await special_offers_repo.update_special_offer_price(
                conn,
                special_offer_id=normalized_special_offer_id,
                price_amount_cents=normalized_price_amount,
                price_currency=normalized_price_currency,
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc

    return await get_offer(db, normalized_special_offer_id)


async def update_offer_product_surface(
    db: Any,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    *,
    product_title: str | None,
    product_description: str | None,
    product_tagline: str | None,
) -> SpecialOfferRead:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    normalized_product_title = normalize_product_surface_field(
        "product_title",
        product_title,
    )
    normalized_product_description = normalize_product_surface_field(
        "product_description",
        product_description,
    )
    normalized_product_tagline = normalize_product_surface_field(
        "product_tagline",
        product_tagline,
    )
    current_offer = await get_offer(db, normalized_special_offer_id)
    _ensure_offer_owner(current_offer, normalized_teacher_id)
    _ensure_offer_not_archived(current_offer)

    async with _write_transaction(db) as conn:
        await _require_owned_special_offer(
            conn,
            special_offer_id=normalized_special_offer_id,
            teacher_id=normalized_teacher_id,
        )
        try:
            await special_offers_repo.update_special_offer_product_surface(
                conn,
                normalized_special_offer_id,
                product_title=normalized_product_title,
                product_description=normalized_product_description,
                product_tagline=normalized_product_tagline,
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc

    return await get_offer(db, normalized_special_offer_id)


async def archive_offer(
    db: Any,
    special_offer_id: UUID | str,
    teacher_id: UUID | str,
    *,
    actor_subject_id: UUID | str | None,
    reason_code: str | None = None,
    request_id: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> SpecialOfferRead:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    normalized_teacher_id = _normalize_uuid(
        teacher_id,
        code="special_offer_invalid_teacher_id",
    )
    if actor_subject_id is None:
        normalized_actor_subject_id = None
        if not str(reason_code or "").strip():
            raise SpecialOfferDomainError(
                "special_offer_system_archive_requires_reason_code",
                status_code=400,
            )
    else:
        normalized_actor_subject_id = _normalize_uuid(
            actor_subject_id,
            code="special_offer_invalid_actor_subject_id",
        )
    normalized_reason_code = _normalize_reason_code(reason_code)
    normalized_request_id = _normalize_request_id(request_id)
    normalized_metadata = _normalize_metadata(metadata)

    async with _write_transaction(db) as conn:
        try:
            current_row = await special_offers_repo.get_special_offer_for_update(
                conn,
                normalized_special_offer_id,
            )
            if current_row is None:
                raise SpecialOfferDomainError("offer_not_found", status_code=404)
            if (
                str(current_row.get("offer_class") or "").strip()
                != "teacher_authored"
            ):
                raise SpecialOfferDomainError(
                    "special_offer_not_found", status_code=404
                )
            if (
                str(current_row.get("teacher_id") or "").strip()
                != normalized_teacher_id
            ):
                raise SpecialOfferDomainError("offer_not_owned", status_code=403)

            previous_lifecycle_status = (
                str(current_row.get("lifecycle_status") or "active").strip().lower()
            )
            if previous_lifecycle_status == "archived":
                pass
            elif previous_lifecycle_status in {"draft", "prepared", "active"}:
                await special_offers_repo.update_special_offer_lifecycle_state(
                    conn,
                    normalized_special_offer_id,
                    expected_previous_lifecycle_status=previous_lifecycle_status,
                    next_lifecycle_status="archived",
                    sellable=False,
                )
                await special_offers_repo.insert_special_offer_lifecycle_event(
                    conn,
                    special_offer_id=normalized_special_offer_id,
                    previous_lifecycle_status=previous_lifecycle_status,
                    next_lifecycle_status="archived",
                    actor_subject_id=normalized_actor_subject_id,
                    reason_code=normalized_reason_code,
                    request_id=normalized_request_id,
                    metadata=normalized_metadata,
                )
            else:
                raise SpecialOfferDomainError(
                    "invalid_lifecycle_transition",
                    status_code=409,
                )
        except SpecialOfferDomainError:
            raise
        except LookupError as exc:
            raise SpecialOfferDomainError(
                "invalid_lifecycle_transition",
                status_code=409,
            ) from exc
        except PsycopgError as exc:
            raise SpecialOfferDomainError(
                "lifecycle_event_write_failed",
                status_code=503,
            ) from exc

    return await get_offer(db, normalized_special_offer_id)


async def get_offer(
    db: Any,
    special_offer_id: UUID | str,
) -> SpecialOfferRead:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    async with _connection_scope(db) as conn:
        try:
            aggregate = await special_offers_repo.get_special_offer_with_courses(
                conn,
                special_offer_id=normalized_special_offer_id,
            )
        except LookupError as exc:
            raise SpecialOfferDomainError(
                "special_offer_not_found",
                status_code=404,
            ) from exc
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc
    return _build_read_model(aggregate)


@asynccontextmanager
async def _connection_scope(db: Any) -> AsyncIterator[Any]:
    if hasattr(db, "cursor") and hasattr(db, "commit") and hasattr(db, "rollback"):
        yield db
        return
    if hasattr(db, "connection"):
        async with db.connection() as conn:  # type: ignore[attr-defined]
            yield conn
        return
    raise SpecialOfferDomainError(
        "special_offer_invalid_db_handle",
        status_code=500,
    )


@asynccontextmanager
async def _write_transaction(db: Any) -> AsyncIterator[Any]:
    async with _connection_scope(db) as conn:
        try:
            yield conn
        except Exception:
            await conn.rollback()
            raise
        else:
            await conn.commit()


async def _require_owned_special_offer(
    conn: Any,
    *,
    special_offer_id: str,
    teacher_id: str,
) -> None:
    query = """
        SELECT so.teacher_id, so.offer_class
          FROM app.special_offers AS so
         WHERE so.id = %s::uuid
         LIMIT 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (special_offer_id,))
        row = await cur.fetchone()

    if row is None:
        raise SpecialOfferDomainError(
            "special_offer_not_found",
            status_code=404,
        )
    if str(row.get("offer_class") or "").strip() != "teacher_authored":
        raise SpecialOfferDomainError(
            "special_offer_not_found",
            status_code=404,
        )
    if str(row.get("teacher_id") or "").strip() != teacher_id:
        raise SpecialOfferDomainError(
            "special_offer_forbidden",
            status_code=403,
        )


def _ensure_offer_owner(offer: SpecialOfferRead, teacher_id: str) -> None:
    # Exclude platform offers before resolving the teacher's permissions.
    if str(getattr(offer, "offer_class", "") or "") != "teacher_authored":
        raise SpecialOfferDomainError("special_offer_not_found", status_code=404)
    if str(offer.teacher_id) != teacher_id:
        raise SpecialOfferDomainError("offer_not_owned", status_code=403)


def _ensure_offer_not_archived(offer: SpecialOfferRead) -> None:
    if str(offer.lifecycle_status or "").strip().lower() == "archived":
        raise SpecialOfferDomainError("offer_not_active", status_code=409)


async def _validate_selected_courses(
    conn: Any,
    *,
    teacher_id: str,
    course_ids: Sequence[str],
) -> None:
    query = """
        SELECT c.id,
               c.teacher_id
          FROM app.courses AS c
         WHERE c.id = ANY(%s::uuid[])
         ORDER BY c.id ASC
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(course_ids),))
        rows = await cur.fetchall()

    if len(rows or []) != len(course_ids):
        raise SpecialOfferDomainError(
            "special_offer_course_not_found",
            status_code=404,
        )

    for row in rows or []:
        if str(row.get("teacher_id") or "").strip() != teacher_id:
            raise SpecialOfferDomainError(
                "special_offer_course_teacher_mismatch",
                status_code=403,
            )


def _normalize_ordered_course_ids(course_ids: Sequence[UUID | str]) -> list[str]:
    if isinstance(course_ids, (str, bytes)):
        raise SpecialOfferDomainError(
            "special_offer_invalid_course_ids",
            status_code=400,
        )
    normalized_course_ids = [
        _normalize_uuid(course_id, code="special_offer_invalid_course_id")
        for course_id in course_ids
    ]
    if len(normalized_course_ids) < 1 or len(normalized_course_ids) > 5:
        raise SpecialOfferDomainError(
            "special_offer_invalid_course_count",
            status_code=400,
        )
    if len(normalized_course_ids) != len(set(normalized_course_ids)):
        raise SpecialOfferDomainError(
            "special_offer_duplicate_courses",
            status_code=400,
        )
    return normalized_course_ids


def _validate_price_amount(price_amount_cents: Any) -> int:
    if isinstance(price_amount_cents, bool) or not isinstance(price_amount_cents, int):
        raise SpecialOfferDomainError(
            "special_offer_invalid_price_amount",
            status_code=400,
        )
    if price_amount_cents <= 0:
        raise SpecialOfferDomainError(
            "special_offer_invalid_price_amount",
            status_code=400,
        )
    return price_amount_cents


def _validate_price_currency(price_currency: Any) -> str:
    normalized = str(price_currency or "").strip().lower()
    if len(normalized) != 3 or not normalized.isalpha():
        raise SpecialOfferDomainError(
            "special_offer_invalid_price_currency",
            status_code=400,
        )
    return normalized


def normalize_product_surface_field(field_name: str, value: Any) -> str | None:
    max_length = _PRODUCT_SURFACE_LIMITS.get(field_name)
    if max_length is None:
        raise SpecialOfferDomainError(
            "special_offer_invalid_product_surface_field",
            status_code=500,
        )
    if value is None:
        return None
    if not isinstance(value, str):
        raise SpecialOfferDomainError(
            f"special_offer_invalid_{field_name}",
            status_code=400,
        )
    if _CONTROL_CHAR_RE.search(value):
        raise SpecialOfferDomainError(
            f"special_offer_invalid_{field_name}",
            status_code=400,
        )
    normalized = _WHITESPACE_RE.sub(" ", value.strip())
    if not normalized:
        return None
    if len(normalized) > max_length:
        raise SpecialOfferDomainError(
            f"special_offer_invalid_{field_name}",
            status_code=400,
        )
    return normalized


def require_prepare_product_title(value: Any) -> str:
    normalized = normalize_product_surface_field("product_title", value)
    if normalized is None:
        raise SpecialOfferDomainError(
            "product_title_required",
            status_code=409,
        )
    return normalized


def _normalize_reason_code(reason_code: Any) -> str | None:
    if reason_code is None:
        return None
    normalized = str(reason_code or "").strip().lower()
    if not normalized:
        return None
    if len(normalized) > 64 or not _REASON_CODE_RE.match(normalized):
        raise SpecialOfferDomainError(
            "invalid_lifecycle_reason_code",
            status_code=400,
        )
    return normalized


def _normalize_request_id(request_id: Any) -> str | None:
    if request_id is None:
        return None
    normalized = str(request_id or "").strip()
    if not normalized:
        return None
    if len(normalized) > 128:
        raise SpecialOfferDomainError(
            "invalid_lifecycle_request_id",
            status_code=400,
        )
    return normalized


def _normalize_metadata(metadata: Mapping[str, Any] | None) -> dict[str, Any]:
    if metadata is None:
        return {}
    if not isinstance(metadata, Mapping):
        raise SpecialOfferDomainError(
            "invalid_lifecycle_metadata",
            status_code=400,
        )
    return dict(metadata)


def _normalize_uuid(value: UUID | str, *, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError) as exc:
        raise SpecialOfferDomainError(code, status_code=400) from exc


def _build_read_model(aggregate: Mapping[str, Any]) -> SpecialOfferRead:
    return SpecialOfferRead(
        id=aggregate["id"],
        teacher_id=aggregate["teacher_id"],
        terms_version=aggregate.get('terms_version'),
        education_duration_months=aggregate.get('education_duration_months'),
        included_membership_months=aggregate.get('included_membership_months'),
        course_group_id=aggregate.get('course_group_id'),
        generation_ordinal=aggregate.get('generation_ordinal'),
        price_amount_cents=int(aggregate["price_amount_cents"]),
        price_currency=str(aggregate.get("price_currency") or "sek").strip().lower(),
        product_title=(
            str(aggregate["product_title"])
            if aggregate.get("product_title") is not None
            else None
        ),
        product_description=(
            str(aggregate["product_description"])
            if aggregate.get("product_description") is not None
            else None
        ),
        product_tagline=(
            str(aggregate["product_tagline"])
            if aggregate.get("product_tagline") is not None
            else None
        ),
        state_hash=str(aggregate["state_hash"]),
        prepared_state_hash=(
            str(aggregate["prepared_state_hash"])
            if aggregate.get("prepared_state_hash") is not None
            else None
        ),
        prepared_at=aggregate.get("prepared_at"),
        prepared_commerce_terms_hash=(
            str(aggregate["prepared_commerce_terms_hash"])
            if aggregate.get("prepared_commerce_terms_hash") is not None
            else None
        ),
        commerce_prepared_at=aggregate.get("commerce_prepared_at"),
        offer_class=str(aggregate.get("offer_class") or "teacher_authored"),
        stripe_product_id=(
            str(aggregate["stripe_product_id"])
            if aggregate.get("stripe_product_id") is not None
            else None
        ),
        active_stripe_price_id=(
            str(aggregate["active_stripe_price_id"])
            if aggregate.get("active_stripe_price_id") is not None
            else None
        ),
        sellable=bool(aggregate.get("sellable")),
        lifecycle_status=str(aggregate.get("lifecycle_status") or "active"),
        courses=[
            SpecialOfferCourse(
                course_id=course_row["course_id"],
                position=int(course_row["position"]),
            )
            for course_row in aggregate.get("courses", [])
        ],
    )


def _map_database_error(exc: PsycopgError) -> SpecialOfferDomainError:
    if isinstance(exc, (psycopg_errors.UndefinedTable, psycopg_errors.UndefinedColumn)):
        return SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        )
    if isinstance(
        exc,
        (
            psycopg_errors.CheckViolation,
            psycopg_errors.ForeignKeyViolation,
            psycopg_errors.NotNullViolation,
            psycopg_errors.UniqueViolation,
        ),
    ):
        return SpecialOfferDomainError(
            "special_offer_domain_constraint_violation",
            status_code=400,
        )
    return SpecialOfferDomainError(
        "special_offer_domain_persistence_failed",
        status_code=503,
    )


__all__ = [
    "SpecialOfferDomainError",
    "archive_offer",
    "create_offer",
    "get_offer",
    "normalize_product_surface_field",
    "require_prepare_product_title",
    "update_offer_courses",
    "update_offer_price",
    "update_offer_product_surface",
]
