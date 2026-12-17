from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from psycopg.rows import dict_row

from ..db import pool
from . import course_achievements


async def prepare_order_enrollment_mutation(
    *, conn: Any, user_id: str, order_id: str, order_type: str,
) -> None:
    tables = {
        "bundle": "app.bundle_order_courses",
        "special_offer": "app.special_offer_order_courses",
    }
    table = tables[order_type]
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"select course_id from {table} where order_id=%s::uuid order by course_id",
            (order_id,),
        )
        course_ids = [str(row["course_id"]) for row in await cur.fetchall()]
    await course_achievements.prepare_mutation(
        conn=conn, subject_ids=[user_id], course_ids=course_ids,
    )


async def revoke_exclusive_education_enrollments(conn,*,order,receipt):
    """Only enrollment IDs actually created by this order can be removed."""
    removed=[]
    async with conn.cursor(row_factory=dict_row) as cur:
        for enrollment_id in receipt['created_enrollment_ids']:
            await cur.execute("""SELECT * FROM app.course_enrollments
                WHERE id=%s AND user_id=%s AND source='purchase' FOR UPDATE""",(enrollment_id,order['user_id']))
            enrollment=await cur.fetchone()
            if not enrollment:continue
            course_id=str(enrollment['course_id'])
            if course_id not in receipt['course_ids']:raise ValueError('Refund enrollment not owned by order')
            # Frozen snapshots survive catalogue edits. An already-owned
            # course credited off a later order is not a new grant from it.
            await cur.execute("""SELECT 1 FROM app.orders o
                LEFT JOIN app.education_package_order_terms t ON t.order_id=o.id
                WHERE o.user_id=%s AND o.id<>%s AND o.status='paid' AND (
                    o.course_id=%s OR
                    EXISTS(SELECT 1 FROM app.bundle_order_courses b WHERE b.order_id=o.id AND b.course_id=%s) OR
                    (EXISTS(SELECT 1 FROM app.special_offer_order_courses s WHERE s.order_id=o.id AND s.course_id=%s)
                     AND (t.order_id IS NULL OR t.frozen_terms->'remaining_course_ids' ? %s))) LIMIT 1""",
                (order['user_id'],order['id'],course_id,course_id,course_id,course_id))
            if await cur.fetchone():continue
            await cur.execute("DELETE FROM app.course_enrollments WHERE id=%s AND user_id=%s AND source='purchase'",
                (enrollment_id,order['user_id']))
            if cur.rowcount:removed.append(enrollment_id)
    return removed


class BundleEnrollmentFulfillmentError(RuntimeError):
    """Raised when bundle snapshot fulfillment violates canonical contracts."""


class SpecialOfferEnrollmentFulfillmentError(RuntimeError):
    """Raised when Special Offer snapshot fulfillment violates canonical contracts."""


class IntroCurriculumProvisioningError(RuntimeError):
    """Raised when canonical intro curriculum access cannot be provisioned."""


def _as_uuid_text(value: str | UUID | Any, label: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise BundleEnrollmentFulfillmentError(f"{label} is required")
    try:
        return str(UUID(normalized))
    except ValueError as exc:
        raise BundleEnrollmentFulfillmentError(f"{label} must be a UUID") from exc


def _as_special_offer_uuid_text(value: str | UUID | Any, label: str) -> str:
    try:
        return _as_uuid_text(value, label)
    except BundleEnrollmentFulfillmentError as exc:
        raise SpecialOfferEnrollmentFulfillmentError(str(exc)) from exc


def _validate_snapshot_rows(
    rows: list[dict[str, Any]],
    *,
    order_id: str,
    bundle_id: str,
) -> None:
    if not rows:
        raise BundleEnrollmentFulfillmentError(
            "bundle fulfillment requires an immutable order snapshot"
        )

    positions: list[int] = []
    course_ids: set[str] = set()
    for row in rows:
        if _as_uuid_text(row.get("order_id"), "snapshot order_id") != order_id:
            raise BundleEnrollmentFulfillmentError(
                "bundle snapshot row belongs to a different order"
            )
        if _as_uuid_text(row.get("bundle_id"), "snapshot bundle_id") != bundle_id:
            raise BundleEnrollmentFulfillmentError(
                "bundle snapshot row belongs to a different bundle"
            )
        course_id = _as_uuid_text(row.get("course_id"), "snapshot course_id")
        if course_id in course_ids:
            raise BundleEnrollmentFulfillmentError(
                "bundle snapshot contains duplicate courses"
            )
        course_ids.add(course_id)
        try:
            positions.append(int(row.get("position")))
        except (TypeError, ValueError) as exc:
            raise BundleEnrollmentFulfillmentError(
                "bundle snapshot position is invalid"
            ) from exc

    expected = list(range(1, len(rows) + 1))
    if sorted(positions) != expected:
        raise BundleEnrollmentFulfillmentError(
            "bundle snapshot positions must be contiguous from 1"
        )


def _validate_special_offer_snapshot_rows(
    rows: list[dict[str, Any]],
    *,
    order_id: str,
    special_offer_id: str,
) -> None:
    if not rows:
        raise SpecialOfferEnrollmentFulfillmentError(
            "special offer fulfillment requires an immutable order snapshot"
        )

    positions: list[int] = []
    course_ids: set[str] = set()
    for row in rows:
        if (
            _as_special_offer_uuid_text(row.get("order_id"), "snapshot order_id")
            != order_id
        ):
            raise SpecialOfferEnrollmentFulfillmentError(
                "special offer snapshot row belongs to a different order"
            )
        if (
            _as_special_offer_uuid_text(
                row.get("special_offer_id"),
                "snapshot special_offer_id",
            )
            != special_offer_id
        ):
            raise SpecialOfferEnrollmentFulfillmentError(
                "special offer snapshot row belongs to a different offer"
            )
        course_id = _as_special_offer_uuid_text(
            row.get("course_id"),
            "snapshot course_id",
        )
        if course_id in course_ids:
            raise SpecialOfferEnrollmentFulfillmentError(
                "special offer snapshot contains duplicate courses"
            )
        course_ids.add(course_id)
        try:
            positions.append(int(row.get("position")))
        except (TypeError, ValueError) as exc:
            raise SpecialOfferEnrollmentFulfillmentError(
                "special offer snapshot position is invalid"
            ) from exc

    expected = list(range(1, len(rows) + 1))
    if sorted(positions) != expected:
        raise SpecialOfferEnrollmentFulfillmentError(
            "special offer snapshot positions must be contiguous from 1"
        )


async def fulfill_bundle_order_snapshot(
    *,
    order_id: str | UUID,
    user_id: str | UUID,
    bundle_id: str | UUID,
) -> list[dict[str, Any]]:
    """Create purchase enrollments from app.bundle_order_courses in one transaction."""

    normalized_order_id = _as_uuid_text(order_id, "order_id")
    normalized_user_id = _as_uuid_text(user_id, "user_id")
    normalized_bundle_id = _as_uuid_text(bundle_id, "bundle_id")

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            await prepare_order_enrollment_mutation(
                conn=conn, user_id=normalized_user_id,
                order_id=normalized_order_id, order_type="bundle",
            )
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    SELECT id, user_id, bundle_id, order_type, status
                      FROM app.orders
                     WHERE id = %s::uuid
                     FOR UPDATE
                    """,
                    (normalized_order_id,),
                )
                order = await cur.fetchone()
                if order is None:
                    raise BundleEnrollmentFulfillmentError(
                        "bundle fulfillment order was not found"
                    )
                if str(order.get("order_type") or "").strip().lower() != "bundle":
                    raise BundleEnrollmentFulfillmentError(
                        "bundle fulfillment requires a bundle order"
                    )
                if order.get("bundle_id") is None:
                    raise BundleEnrollmentFulfillmentError(
                        "bundle fulfillment order is missing bundle_id"
                    )
                if (
                    _as_uuid_text(order.get("user_id"), "order user_id")
                    != normalized_user_id
                ):
                    raise BundleEnrollmentFulfillmentError(
                        "bundle fulfillment user does not match order"
                    )
                if (
                    _as_uuid_text(order.get("bundle_id"), "order bundle_id")
                    != normalized_bundle_id
                ):
                    raise BundleEnrollmentFulfillmentError(
                        "bundle fulfillment bundle does not match order"
                    )

                await cur.execute(
                    """
                    SELECT id, order_id, bundle_id, course_id, position, created_at
                      FROM app.bundle_order_courses
                     WHERE order_id = %s::uuid
                     ORDER BY position
                     FOR SHARE
                    """,
                    (normalized_order_id,),
                )
                snapshot_rows = [dict(row) for row in await cur.fetchall()]
                _validate_snapshot_rows(
                    snapshot_rows,
                    order_id=normalized_order_id,
                    bundle_id=normalized_bundle_id,
                )

                enrollments: list[dict[str, Any]] = []
                for snapshot_row in snapshot_rows:
                    await cur.execute(
                        """
                        SELECT
                            ce.id,
                            ce.user_id,
                            ce.course_id,
                            ce.source::text AS source,
                            ce.granted_at,
                            ce.drip_started_at,
                            ce.current_unlock_position
                          FROM app.canonical_create_course_enrollment(
                            %s::uuid,
                            %s::uuid,
                            %s::uuid,
                            'purchase'::app.course_enrollment_source,
                            clock_timestamp()
                          ) AS ce
                        """,
                        (
                            str(uuid4()),
                            normalized_user_id,
                            snapshot_row["course_id"],
                        ),
                    )
                    enrollment = await cur.fetchone()
                    if enrollment is None:
                        raise BundleEnrollmentFulfillmentError(
                            "canonical course enrollment was not returned"
                        )
                    enrollments.append(dict(enrollment))

            from ..services import welcome_email_service

            await welcome_email_service.queue_welcome_email(
                user_id=normalized_user_id,
                variant="course",
                order_id=normalized_order_id,
                course_ids=tuple(str(row["course_id"]) for row in enrollments),
                conn=conn,
            )
            await conn.commit()
            return enrollments
        except Exception:
            await conn.rollback()
            raise


async def fulfill_special_offer_order_snapshot(
    *,
    order_id: str | UUID,
    user_id: str | UUID,
    special_offer_id: str | UUID,
    conn: Any | None = None,
) -> dict[str, Any]:
    """Create purchase enrollments from app.special_offer_order_courses."""

    normalized_order_id = _as_special_offer_uuid_text(order_id, "order_id")
    normalized_user_id = _as_special_offer_uuid_text(user_id, "user_id")
    normalized_special_offer_id = _as_special_offer_uuid_text(
        special_offer_id,
        "special_offer_id",
    )

    async def _execute(active_conn: Any) -> dict[str, Any]:
        await prepare_order_enrollment_mutation(
            conn=active_conn, user_id=normalized_user_id,
            order_id=normalized_order_id, order_type="special_offer",
        )
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT *
                  FROM app.orders
                 WHERE id = %s::uuid
                 FOR UPDATE
                """,
                (normalized_order_id,),
            )
            order = await cur.fetchone()
            if order is None:
                raise SpecialOfferEnrollmentFulfillmentError(
                    "special offer fulfillment order was not found"
                )
            if str(order.get("order_type") or "").strip().lower() != "special_offer":
                raise SpecialOfferEnrollmentFulfillmentError(
                    "special offer fulfillment requires a special_offer order"
                )
            if order.get("special_offer_id") is None:
                raise SpecialOfferEnrollmentFulfillmentError(
                    "special offer fulfillment order is missing special_offer_id"
                )
            if str(order.get("status") or "").strip().lower() != "paid":
                raise SpecialOfferEnrollmentFulfillmentError(
                    "special offer fulfillment requires a paid order"
                )
            if (
                _as_special_offer_uuid_text(order.get("user_id"), "order user_id")
                != normalized_user_id
            ):
                raise SpecialOfferEnrollmentFulfillmentError(
                    "special offer fulfillment user does not match order"
                )
            if (
                _as_special_offer_uuid_text(
                    order.get("special_offer_id"),
                    "order special_offer_id",
                )
                != normalized_special_offer_id
            ):
                raise SpecialOfferEnrollmentFulfillmentError(
                    "special offer fulfillment offer does not match order"
                )

            await cur.execute(
                """
                SELECT id,
                       order_id,
                       special_offer_id,
                       course_id,
                       teacher_id,
                       course_title,
                       position,
                       special_offer_state_hash,
                       snapshot_signature,
                       created_at
                  FROM app.special_offer_order_courses
                 WHERE order_id = %s::uuid
                 ORDER BY position
                 FOR SHARE
                """,
                (normalized_order_id,),
            )
            snapshot_rows = [dict(row) for row in await cur.fetchall()]
            _validate_special_offer_snapshot_rows(
                snapshot_rows,
                order_id=normalized_order_id,
                special_offer_id=normalized_special_offer_id,
            )
            composition = (order.get("metadata") or {}).get("special_offer_composition")
            education_terms = None
            if 'education_package_terms' in (order.get('metadata') or {}):
                from .orders import get_education_order_terms
                education_terms = await get_education_order_terms(dict(order),conn=active_conn)
                remaining=set(education_terms['frozen_terms']['remaining_course_ids'])
                snapshot_rows=[row for row in snapshot_rows if str(row['course_id']) in remaining]
                if {str(row['course_id']) for row in snapshot_rows}!=remaining:
                    raise SpecialOfferEnrollmentFulfillmentError('remaining courses do not match education terms')
            if isinstance(composition, dict) and composition.get("format_version") == 2:
                from .orders import validate_special_offer_composition
                validate_special_offer_composition(composition)
                remaining = {row["course_id"] for row in composition["course_payment_allocations"]}
                snapshot_rows = [row for row in snapshot_rows if str(row["course_id"]) in remaining]
                if {str(row["course_id"]) for row in snapshot_rows} != remaining:
                    raise SpecialOfferEnrollmentFulfillmentError("remaining courses do not match frozen purchase")

            enrollments: list[dict[str, Any]] = []
            created_count = 0
            existing_count = 0
            created_enrollment_ids = []
            for snapshot_row in snapshot_rows:
                course_id = _as_special_offer_uuid_text(
                    snapshot_row.get("course_id"),
                    "course_id",
                )
                await cur.execute(
                    """
                    SELECT
                        ce.id,
                        ce.user_id,
                        ce.course_id,
                        ce.source::text AS source,
                        ce.granted_at,
                        ce.drip_started_at,
                        ce.current_unlock_position
                      FROM app.course_enrollments AS ce
                     WHERE ce.user_id = %s::uuid
                       AND ce.course_id = %s::uuid
                     LIMIT 1
                    """,
                    (normalized_user_id, course_id),
                )
                existing = await cur.fetchone()
                already_existed = existing is not None

                await cur.execute(
                    """
                    SELECT
                        ce.id,
                        ce.user_id,
                        ce.course_id,
                        ce.source::text AS source,
                        ce.granted_at,
                        ce.drip_started_at,
                        ce.current_unlock_position
                      FROM app.canonical_create_course_enrollment(
                        %s::uuid,
                        %s::uuid,
                        %s::uuid,
                        'purchase'::app.course_enrollment_source,
                        clock_timestamp()
                      ) AS ce
                    """,
                    (
                        str(uuid4()),
                        normalized_user_id,
                        course_id,
                    ),
                )
                enrollment = await cur.fetchone()
                if enrollment is None:
                    raise SpecialOfferEnrollmentFulfillmentError(
                        "canonical course enrollment was not returned"
                    )
                enrollment_dict = dict(enrollment)
                if str(enrollment_dict.get("source") or "").strip().lower() != "purchase":
                    raise SpecialOfferEnrollmentFulfillmentError(
                        "special offer fulfillment created non-purchase enrollment"
                    )
                enrollments.append(enrollment_dict)
                if already_existed:
                    existing_count += 1
                else:
                    created_count += 1
                    created_enrollment_ids.append(str(enrollment_dict['id']))

            return {
                "enrollments": enrollments,
                "created_count": created_count,
                "existing_count": existing_count,
                **({'created_enrollment_ids':created_enrollment_ids} if education_terms is not None else {}),
            }

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        try:
            result = await _execute(active_conn)
            await active_conn.commit()
            return result
        except Exception:
            await active_conn.rollback()
            raise


async def provision_intro_curriculum_enrollments(
    *,
    user_id: str | UUID,
    expected_count: int = 12,
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_user_id = _as_uuid_text(user_id, "user_id")

    async def _execute(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT c.id::text AS course_id
                  FROM app.course_discovery_surface AS cds
                  JOIN app.courses AS c
                    ON c.id = cds.id
                  JOIN app.course_public_content AS cpc
                    ON cpc.course_id = cds.id
                 WHERE c.content_ready IS TRUE
                   AND (
                        c.sellable IS TRUE
                        OR (
                            c.sellable IS FALSE
                            AND COALESCE(c.price_amount_cents, 0) <= 0
                        )
                   )
                   AND cds.required_enrollment_source =
                       'intro'::app.course_enrollment_source
                 ORDER BY cds.slug ASC, cds.id ASC
                """
            )
            course_rows = [dict(row) for row in await cur.fetchall()]
            if len(course_rows) != expected_count:
                raise IntroCurriculumProvisioningError(
                    "canonical intro curriculum must contain exactly "
                    f"{expected_count} learner-visible courses; found {len(course_rows)}"
                )

            await course_achievements.prepare_mutation(
                conn=active_conn, subject_ids=[normalized_user_id],
                course_ids=[str(row["course_id"]) for row in course_rows],
            )

            enrollments: list[dict[str, Any]] = []
            created_count = 0
            existing_count = 0
            for row in course_rows:
                course_id = _as_uuid_text(row.get("course_id"), "course_id")
                await cur.execute(
                    """
                    SELECT ce.id
                      FROM app.course_enrollments AS ce
                     WHERE ce.user_id = %s::uuid
                       AND ce.course_id = %s::uuid
                     LIMIT 1
                    """,
                    (normalized_user_id, course_id),
                )
                already_existed = await cur.fetchone() is not None

                await cur.execute(
                    """
                    SELECT
                        ce.id,
                        ce.user_id,
                        ce.course_id,
                        ce.source::text AS source,
                        ce.granted_at,
                        ce.drip_started_at,
                        ce.current_unlock_position
                      FROM app.canonical_create_course_enrollment(
                        %s::uuid,
                        %s::uuid,
                        %s::uuid,
                        'intro'::app.course_enrollment_source,
                        clock_timestamp(),
                        -- This inactive path uses automatic enrollment if enabled.

                        'reach_only'::app.course_enrollment_origin
                      ) AS ce
                    """,
                    (str(uuid4()), normalized_user_id, course_id),
                )
                enrollment = await cur.fetchone()
                if enrollment is None:
                    raise IntroCurriculumProvisioningError(
                        "canonical intro enrollment was not returned"
                    )
                enrollment_dict = dict(enrollment)
                if str(enrollment_dict.get("source") or "").strip().lower() != "intro":
                    raise IntroCurriculumProvisioningError(
                        "intro provisioning created a non-intro enrollment"
                    )
                if not already_existed:
                    from ..services import intro_enrollment_lesson_basis_service

                    await intro_enrollment_lesson_basis_service.capture_after_intro_enrollment_safely(
                        intro_enrollment_id=str(enrollment_dict["id"]),
                        trigger_source="intro_curriculum_enrollment_created",
                        conn=active_conn,
                    )
                from ..services import intro_transition_milestone_service

                await intro_transition_milestone_service.evaluate_after_initial_enrollment_safely(
                    intro_enrollment_id=str(enrollment_dict["id"]),
                    trigger_source="intro_curriculum_initial_enrollment_access",
                    conn=active_conn,
                )
                enrollments.append(enrollment_dict)
                if already_existed:
                    existing_count += 1
                else:
                    created_count += 1

            return {
                "course_count": len(course_rows),
                "created_count": created_count,
                "existing_count": existing_count,
                "enrollments": enrollments,
            }

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        try:
            result = await _execute(active_conn)
            await active_conn.commit()
            return result
        except Exception:
            await active_conn.rollback()
            raise


async def ensure_first_intro_enrollment(
    *,
    user_id: str | UUID,
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_user_id = _as_uuid_text(user_id, "user_id")

    async def _execute(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT c.id::text AS course_id
                  FROM app.course_discovery_surface AS cds
                  JOIN app.courses AS c
                    ON c.id = cds.id
                  JOIN app.course_public_content AS cpc
                    ON cpc.course_id = cds.id
                 WHERE c.content_ready IS TRUE
                   AND (
                        c.sellable IS TRUE
                        OR (
                            c.sellable IS FALSE
                            AND COALESCE(c.price_amount_cents, 0) <= 0
                        )
                   )
                   AND cds.required_enrollment_source =
                       'intro'::app.course_enrollment_source
                 ORDER BY cds.slug ASC, cds.id ASC
                 LIMIT 1
                """
            )
            course_row = await cur.fetchone()
            if course_row is None:
                raise IntroCurriculumProvisioningError(
                    "canonical intro curriculum must contain at least one "
                    "learner-visible course"
                )
            course_id = _as_uuid_text(course_row.get("course_id"), "course_id")

            await cur.execute(
                """
                SELECT
                    ce.id,
                    ce.user_id,
                    ce.course_id,
                    ce.source::text AS source,
                    ce.granted_at,
                    ce.drip_started_at,
                    ce.current_unlock_position
                  FROM app.course_enrollments AS ce
                 WHERE ce.user_id = %s::uuid
                   AND ce.course_id = %s::uuid
                 LIMIT 1
                """,
                (normalized_user_id, course_id),
            )
            existing = await cur.fetchone()
            already_existed = existing is not None
            if already_existed:
                enrollment_dict = dict(existing)
            else:
                await cur.execute(
                    """
                    SELECT
                        ce.id,
                        ce.user_id,
                        ce.course_id,
                        ce.source::text AS source,
                        ce.granted_at,
                        ce.drip_started_at,
                        ce.current_unlock_position
                      FROM app.canonical_create_course_enrollment(
                        %s::uuid,
                        %s::uuid,
                        %s::uuid,
                        'intro'::app.course_enrollment_source,
                        clock_timestamp(),
                        -- This inactive path uses automatic enrollment if enabled.

                        'reach_only'::app.course_enrollment_origin
                      ) AS ce
                    """,
                    (str(uuid4()), normalized_user_id, course_id),
                )
                enrollment = await cur.fetchone()
                if enrollment is None:
                    raise IntroCurriculumProvisioningError(
                        "canonical first intro enrollment was not returned"
                    )
                enrollment_dict = dict(enrollment)
                if str(enrollment_dict.get("source") or "").strip().lower() != "intro":
                    raise IntroCurriculumProvisioningError(
                        "first intro provisioning created a non-intro enrollment"
                    )

                from ..services import intro_enrollment_lesson_basis_service

                await intro_enrollment_lesson_basis_service.capture_after_intro_enrollment_safely(
                    intro_enrollment_id=str(enrollment_dict["id"]),
                    trigger_source="first_intro_enrollment_created",
                    conn=active_conn,
                )

            from ..services import intro_transition_milestone_service

            await intro_transition_milestone_service.evaluate_after_initial_enrollment_safely(
                intro_enrollment_id=str(enrollment_dict["id"]),
                trigger_source="first_intro_enrollment_access",
                conn=active_conn,
            )
            return {
                "course_count": 1,
                "created_count": 0 if already_existed else 1,
                "existing_count": 1 if already_existed else 0,
                "enrollment": enrollment_dict,
                "enrollments": [enrollment_dict],
            }

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        try:
            result = await _execute(active_conn)
            await active_conn.commit()
            return result
        except Exception:
            await active_conn.rollback()
            raise


__all__ = [
    "BundleEnrollmentFulfillmentError",
    "IntroCurriculumProvisioningError",
    "SpecialOfferEnrollmentFulfillmentError",
    "ensure_first_intro_enrollment",
    "fulfill_bundle_order_snapshot",
    "fulfill_special_offer_order_snapshot",
    "provision_intro_curriculum_enrollments",
]
