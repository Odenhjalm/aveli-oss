from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool
from ..services.family_offer_display_resolution import (
    DISPLAYED_FAMILY_OFFER_LATERAL_SQL,
)

_ELIGIBILITY_SELECT_COLUMNS = """
    id::text,
    user_id::text,
    intro_enrollment_id::text,
    intro_course_id::text,
    special_offer_id::text,
    package_id::text,
    offer_config_id,
    campaign_id,
    completion_basis,
    completion_basis_hash,
    idempotency_key_hash,
    eligibility_started_at,
    eligibility_ends_at,
    state::text,
    action_status::text,
    action_block_reason,
    consumed_at,
    consumed_order_id::text,
    expired_at,
    revoked_at,
    revoked_reason,
    created_at,
    updated_at
"""


async def get_eligibility_by_idempotency_hash(
    *,
    idempotency_key_hash: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        select
            """ + _ELIGIBILITY_SELECT_COLUMNS + """
        from app.intro_completion_special_offer_eligibilities
        where idempotency_key_hash = %s
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (idempotency_key_hash,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def get_eligibility_by_replay_identity(
    *,
    idempotency_key_hash: str,
    user_id: str,
    intro_enrollment_id: str,
    offer_config_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        select
            """ + _ELIGIBILITY_SELECT_COLUMNS + """
        from app.intro_completion_special_offer_eligibilities
        where idempotency_key_hash = %s
           or (
                user_id = %s::uuid
            and intro_enrollment_id = %s::uuid
            and offer_config_id = %s
           )
        order by
            case when idempotency_key_hash = %s then 0 else 1 end,
            created_at asc,
            id asc
        limit 1
    """
    params = (
        idempotency_key_hash,
        user_id,
        intro_enrollment_id,
        offer_config_id,
        idempotency_key_hash,
    )

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def get_eligibility_by_id(
    *,
    eligibility_id: str,
    conn: Any | None = None,
    for_update: bool = False,
) -> dict[str, Any] | None:
    lock_clause = " for update" if for_update else ""
    query = (
        """
        select
            """
        + _ELIGIBILITY_SELECT_COLUMNS
        + """
        from app.intro_completion_special_offer_eligibilities
        where id = %s::uuid
        limit 1
        """
        + lock_clause
    )

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (eligibility_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def list_home_entry_active_intro_completion_special_offer_eligibilities(
    *,
    user_id: str,
    generated_at: Any,
    special_offer_id: str,
    offer_config_id: str,
    package_id: str | None = None,
    campaign_id: str | None = None,
    limit: int = 1,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    capped_limit = max(1, min(int(limit or 1), 5))
    query = """
        select
            """ + _ELIGIBILITY_SELECT_COLUMNS + """
        from app.intro_completion_special_offer_eligibilities
        where user_id = %s::uuid
          and state = 'active'::app.intro_completion_special_offer_eligibility_state
          and action_status <> 'blocked'::app.intro_completion_special_offer_action_status
          and eligibility_started_at <= %s::timestamptz
          and eligibility_ends_at > %s::timestamptz
          and consumed_at is null
          and revoked_at is null
          and special_offer_id = %s::uuid
          and offer_config_id = %s
          and (
                (%s::uuid is null and package_id is null)
             or package_id = %s::uuid
          )
          and (
                (%s is null and campaign_id is null)
             or campaign_id = %s
          )
        order by
            eligibility_ends_at asc,
            eligibility_started_at asc,
            id asc
        limit %s
    """
    params = (
        user_id,
        generated_at,
        generated_at,
        special_offer_id,
        offer_config_id,
        package_id,
        package_id,
        campaign_id,
        campaign_id,
        capped_limit,
    )

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows or []]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        rows = await _execute(active_conn)
        await active_conn.commit()
        return rows


async def list_home_entry_active_milestone_family_special_offer_eligibilities(
    *,
    user_id: str,
    generated_at: Any,
    limit: int = 1,
    displayed_special_offer_id: str | None = None,
    apply_ownership_suppression: bool = True,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    capped_limit = max(1, min(int(limit or 1), 5))
    uuid_pattern = (
        "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        "[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
    )
    query = """
        with candidates as (
            select
                icsoe.id::text as id,
                icsoe.user_id::text as user_id,
                icsoe.intro_enrollment_id::text as intro_enrollment_id,
                icsoe.intro_course_id::text as intro_course_id,
                icsoe.special_offer_id::text as special_offer_id,
                icsoe.package_id::text as package_id,
                icsoe.offer_config_id,
                icsoe.campaign_id,
                icsoe.completion_basis,
                icsoe.completion_basis_hash,
                icsoe.idempotency_key_hash,
                icsoe.eligibility_started_at,
                icsoe.eligibility_ends_at,
                icsoe.state::text as state,
                icsoe.action_status::text as action_status,
                icsoe.action_block_reason,
                icsoe.consumed_at,
                icsoe.consumed_order_id::text as consumed_order_id,
                icsoe.expired_at,
                icsoe.revoked_at,
                icsoe.revoked_reason,
                icsoe.created_at,
                icsoe.updated_at,
                icsoe.completion_basis ->> 'source_authority'
                    as eligibility_source_authority,
                icsoe.completion_basis ->> 'milestone_id'
                    as milestone_id,
                icsoe.completion_basis #>> '{premium_offer_family_binding,binding_id}'
                    as premium_offer_family_binding_id,
                icsoe.completion_basis #>> '{premium_offer_family_binding,course_group_id}'
                    as course_group_id
            from app.intro_completion_special_offer_eligibilities as icsoe
            where icsoe.user_id = %s::uuid
              and icsoe.state = 'active'::app.intro_completion_special_offer_eligibility_state
              and icsoe.action_status <> 'blocked'::app.intro_completion_special_offer_action_status
              and icsoe.eligibility_started_at <= %s::timestamptz
              and icsoe.eligibility_ends_at > %s::timestamptz
              and icsoe.consumed_at is null
              and icsoe.revoked_at is null
              and icsoe.completion_basis ->> 'source_authority' = 'intro_transition_milestone'
        )
        select
            c.*,
            displayed.special_offer_id as displayed_special_offer_id,
            displayed.package_id as displayed_package_id,
            displayed.source as displayed_offer_source,
            pofb.id::text as active_binding_id,
            pofb.rollout_state::text as binding_rollout_state
        from candidates as c

        -- Resolve the family's current offer on each read. A milestone stores only a historical snapshot.
        join app.premium_offer_family_bindings as pofb
          on pofb.course_group_id = case
                when c.course_group_id ~ %s then c.course_group_id::uuid
                else null
             end
         and (
              (pofb.campaign_id is null and c.campaign_id is null)
           or pofb.campaign_id = c.campaign_id
         )
         and pofb.binding_state = 'active'::app.premium_offer_family_binding_state

         -- offer is not shown to a learner who already owns any of the family's
         -- paid courses, and it is not shown when ownership cannot be
         -- determined. THE derivation lives in one place —
         -- app.intro_offer_ownership_suppression — so that this surface and the
         -- mail chain cannot drift apart; neither recomputes it. Fail-closed is
         -- inside the function, not an accident of this query's shape.


         -- Checkout validates ownership separately. Preserve the exclusion for Home and teacher measurements.
         and (
             not %s::boolean
             or not (
                 select s.suppressed
                   from app.intro_offer_ownership_suppression(
                       %s::uuid,
                       pofb.course_group_id
                   ) as s
             )
         )
        cross join lateral (
{DISPLAYED_SQL}
        ) as displayed

        -- Match the current family offer and include only open windows.
        where (%s::text is null or displayed.special_offer_id = %s::text)
        order by
            c.eligibility_ends_at asc,
            c.eligibility_started_at asc,
            c.id asc
        limit %s
    """
    params = (
        user_id,
        generated_at,
        generated_at,
        uuid_pattern,
        bool(apply_ownership_suppression),
        user_id,
        displayed_special_offer_id,
        displayed_special_offer_id,
        capped_limit,
    )

    query = query.replace("{DISPLAYED_SQL}", DISPLAYED_FAMILY_OFFER_LATERAL_SQL)

    def _resolve_row(row: dict[str, Any]) -> dict[str, Any]:
        # Preserve the milestone's original ID for auditing. Use the resolved offer for display and purchase.
        resolved = dict(row)
        resolved["milestone_special_offer_id"] = resolved.get("special_offer_id")
        resolved["milestone_package_id"] = resolved.get("package_id")
        resolved["special_offer_id"] = resolved.pop("displayed_special_offer_id")
        resolved["package_id"] = resolved.pop("displayed_package_id")
        resolved["milestone_premium_offer_family_binding_id"] = resolved.get(
            "premium_offer_family_binding_id"
        )
        resolved["premium_offer_family_binding_id"] = resolved.get(
            "active_binding_id"
        )
        return resolved

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [_resolve_row(dict(row)) for row in rows or []]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        rows = await _execute(active_conn)
        await active_conn.commit()
        return rows


MILESTONE_CANDIDATE_PAGE_MAX = 500


def milestone_candidate_page_size(limit: int | None) -> int:
    return max(1, min(int(limit or 100), MILESTONE_CANDIDATE_PAGE_MAX))


async def list_intro_transition_milestone_eligibility_candidates(
    *,
    limit: int = 100,
    open_at: datetime | None = None,
    after: tuple[datetime, str] | None = None,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    capped_limit = milestone_candidate_page_size(limit)
    after_created_at, after_milestone_id = after if after is not None else (None, None)
    query = """
        select
            itm.id::text as milestone_id,
            itm.user_id::text as user_id,
            itm.intro_enrollment_id::text as intro_enrollment_id,
            itm.intro_course_id::text as intro_course_id,
            itm.final_lesson_id::text as final_lesson_id,
            itm.final_lesson_position,
            itm.final_lesson_identity_snapshot,
            itm.enrollment_time_required_lesson_snapshot,
            itm.source_authority_version,
            itm.grant_source,
            itm.source_quality::text as source_quality,
            itm.observed_at,
            itm.transition_window_started_at,
            itm.transition_window_ends_at,
            itm.idempotency_key_hash as milestone_idempotency_key_hash,
            itm.source_evidence_snapshot,
            itm.created_at as milestone_created_at,
            itm.updated_at as milestone_updated_at,
            ce.user_id::text as enrollment_user_id,
            ce.course_id::text as enrollment_course_id,
            ce.source::text as enrollment_source,
            c.required_enrollment_source::text as required_enrollment_source
        from app.intro_transition_milestones as itm
        left join app.course_enrollments as ce
          on ce.id = itm.intro_enrollment_id
        left join app.courses as c
          on c.id = itm.intro_course_id
        where not exists (
                select 1
                  from app.intro_completion_special_offer_eligibilities as e
                 where e.user_id = itm.user_id
                   and e.intro_enrollment_id = itm.intro_enrollment_id
                   and e.state <> 'revoked'::app.intro_completion_special_offer_eligibility_state
              )
          and (
                %s::timestamptz is null
                or itm.transition_window_ends_at > %s::timestamptz
              )
          and (
                %s::timestamptz is null
                or (itm.created_at, itm.id) > (%s::timestamptz, %s::uuid)
              )
        order by itm.created_at asc, itm.id asc
        limit %s
    """
    params = (
        open_at,
        open_at,
        after_created_at,
        after_created_at,
        after_milestone_id,
        capped_limit,
    )

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows or []]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        rows = await _execute(active_conn)
        await active_conn.commit()
        return rows


async def resolve_intro_course_family(
    *,
    intro_course_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        select
            c.id::text as intro_course_id,
            c.course_group_id::text as course_group_id,
            c.teacher_id::text as teacher_id,
            c.required_enrollment_source::text as required_enrollment_source
        from app.courses as c
        where c.id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (intro_course_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def load_active_premium_offer_family_binding(
    *,
    course_group_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        select
            pofb.id::text as id,
            pofb.course_group_id::text as course_group_id,
            pofb.special_offer_id::text as special_offer_id,
            pofb.package_id::text as package_id,
            pofb.campaign_id,
            pofb.binding_state::text as binding_state,
            pofb.rollout_state::text as rollout_state,
            pofb.source_evidence,
            pofb.readiness_snapshot,
            pofb.family_snapshot_hash,
            pofb.offer_snapshot_hash,
            pofb.idempotency_key_hash,
            pofb.created_at,
            pofb.updated_at
        from app.premium_offer_family_bindings as pofb
        where pofb.course_group_id = %s::uuid
          and pofb.binding_state = 'active'::app.premium_offer_family_binding_state
        order by pofb.updated_at desc, pofb.id asc
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_group_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


PREMIUM_OFFER_FAMILY_BINDING_ROLLOUT_STATES = ("disabled", "dry_run", "write")

_PREMIUM_OFFER_FAMILY_BINDING_ROLLOUT_SELECT = """
    id::text as id,
    course_group_id::text as course_group_id,
    special_offer_id::text as special_offer_id,
    package_id::text as package_id,
    campaign_id,
    binding_state::text as binding_state,
    rollout_state::text as rollout_state,
    updated_at
"""


async def load_premium_offer_family_binding_by_id(
    *,
    binding_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = f"""
        select {_PREMIUM_OFFER_FAMILY_BINDING_ROLLOUT_SELECT}
        from app.premium_offer_family_bindings
        where id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (binding_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def set_premium_offer_family_binding_rollout_state(
    *,
    binding_id: str,
    next_rollout_state: str,
    actor_subject_id: str,
    expected_special_offer_id: str | None = None,
    event_metadata: dict[str, Any] | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:

    if next_rollout_state not in PREMIUM_OFFER_FAMILY_BINDING_ROLLOUT_STATES:
        raise ValueError(f"unsupported rollout_state: {next_rollout_state}")

    offer_predicate = (
        "and special_offer_id = %s::uuid"
        if expected_special_offer_id is not None
        else ""
    )
    offer_params: tuple[Any, ...] = (
        (expected_special_offer_id,) if expected_special_offer_id is not None else ()
    )
    lock_query = f"""
        select {_PREMIUM_OFFER_FAMILY_BINDING_ROLLOUT_SELECT}
        from app.premium_offer_family_bindings
        where id = %s::uuid
          and binding_state = 'active'::app.premium_offer_family_binding_state
          {offer_predicate}
        for update
    """
    update_query = f"""
        update app.premium_offer_family_bindings
           set rollout_state = %s::app.premium_offer_family_binding_rollout_state,
               updated_by_subject_id = %s::uuid
         where id = %s::uuid
           and binding_state = 'active'::app.premium_offer_family_binding_state
           {offer_predicate}
        returning {_PREMIUM_OFFER_FAMILY_BINDING_ROLLOUT_SELECT}
    """
    event_query = """
        insert into app.premium_offer_family_binding_events (
            binding_id,
            event_type,
            previous_binding_state,
            next_binding_state,
            previous_rollout_state,
            next_rollout_state,
            actor_subject_id,
            event_metadata
        )
        values (
            %s::uuid,
            'rollout_changed'::app.premium_offer_family_binding_event_type,
            %s::app.premium_offer_family_binding_state,
            %s::app.premium_offer_family_binding_state,
            %s::app.premium_offer_family_binding_rollout_state,
            %s::app.premium_offer_family_binding_rollout_state,
            %s::uuid,
            %s
        )
        returning event_id::text as event_id
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(lock_query, (binding_id, *offer_params))
            existing = await cur.fetchone()
            if existing is None:
                return None
            previous_rollout_state = str(existing["rollout_state"])
            if previous_rollout_state == next_rollout_state:
                result = dict(existing)
                result["previous_rollout_state"] = previous_rollout_state
                result["changed"] = False
                result["event_id"] = None
                return result

            await cur.execute(
                update_query,
                (next_rollout_state, actor_subject_id, binding_id, *offer_params),
            )
            updated = await cur.fetchone()
            if updated is None:  # pragma: no cover - locked row cannot vanish
                return None

            binding_state = str(updated["binding_state"])
            await cur.execute(
                event_query,
                (
                    binding_id,
                    binding_state,
                    binding_state,
                    previous_rollout_state,
                    next_rollout_state,
                    actor_subject_id,
                    Jsonb(dict(event_metadata or {})),
                ),
            )
            event_row = await cur.fetchone()

        result = dict(updated)
        result["previous_rollout_state"] = previous_rollout_state
        result["changed"] = True
        result["event_id"] = (
            str(event_row["event_id"]) if event_row is not None else None
        )
        return result

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def load_family_binding_special_offer_readiness(
    *,
    special_offer_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        select
            r.special_offer_id::text as special_offer_id,
            r.teacher_id::text as teacher_id,
            r.price_amount_cents,
            r.price_currency,
            r.state_hash,
            r.prepared_state_hash,
            r.prepared_at,
            r.stripe_product_id,
            r.active_stripe_price_id,
            r.sellable,
            r.lifecycle_status,
            r.checkout_ready,
            r.checkout_available,
            exists (
                select 1
                from app.special_offer_stripe_price_mappings as mapping
                where mapping.special_offer_id = r.special_offer_id
                  and mapping.stripe_product_id = r.stripe_product_id
                  and mapping.stripe_price_id = r.active_stripe_price_id
                  and mapping.price_amount_cents = r.price_amount_cents
                  and mapping.price_currency = r.price_currency
                  and mapping.commerce_terms_hash = r.commerce_terms_hash
            ) as provider_price_mapping_exists
        from app.special_offer_prepare_readiness_surface as r
        where r.special_offer_id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (special_offer_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def list_family_binding_package_courses(
    *,
    special_offer_id: str,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    query = """
        select
            soc.special_offer_id::text as special_offer_id,
            soc.course_id::text as course_id,
            soc.position,
            c.course_group_id::text as course_group_id,
            c.required_enrollment_source::text as required_enrollment_source,
            c.teacher_id::text as teacher_id
        from app.special_offer_courses as soc
        join app.courses as c
          on c.id = soc.course_id
        where soc.special_offer_id = %s::uuid
        order by soc.position asc, soc.course_id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (special_offer_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows or []]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        rows = await _execute(active_conn)
        await active_conn.commit()
        return rows


async def read_intro_offer_ownership_suppression(
    *,
    user_id: str,
    course_group_id: str,
    conn: Any | None = None,
) -> bool:
    query = """
        select s.suppressed
          from app.intro_offer_ownership_suppression(%s::uuid, %s::uuid) as s
    """

    async def _execute(active_conn: Any) -> bool:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, course_group_id))
            row = await cur.fetchone()
        return bool(row["suppressed"]) if row is not None else True

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def get_revoked_eligibility_for_intro_enrollment(
    *,
    user_id: str,
    intro_enrollment_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        select id::text, revoked_at, revoked_reason, offer_config_id
          from app.intro_completion_special_offer_eligibilities
         where user_id = %s::uuid
           and intro_enrollment_id = %s::uuid
           and (state = 'revoked'::app.intro_completion_special_offer_eligibility_state
                or revoked_at is not null)
         order by revoked_at desc nulls last
         limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, intro_enrollment_id))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def create_eligibility_if_absent(
    *,
    eligibility_id: str,
    user_id: str,
    intro_enrollment_id: str,
    intro_course_id: str,
    special_offer_id: str,
    package_id: str | None,
    offer_config_id: str,
    campaign_id: str | None,
    completion_basis: dict[str, Any],
    completion_basis_hash: str,
    idempotency_key_hash: str,
    eligibility_started_at: Any,
    eligibility_ends_at: Any,
    event_metadata: dict[str, Any],
    conn: Any | None = None,
) -> tuple[dict[str, Any], bool]:
    insert_query = """
        insert into app.intro_completion_special_offer_eligibilities (
            id,
            user_id,
            intro_enrollment_id,
            intro_course_id,
            special_offer_id,
            package_id,
            offer_config_id,
            campaign_id,
            completion_basis,
            completion_basis_hash,
            idempotency_key_hash,
            eligibility_started_at,
            eligibility_ends_at,
            state,
            action_status
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s::jsonb,
            %s,
            %s,
            %s,
            %s,
            'active',
            'unavailable'
        )
        on conflict do nothing
        returning
            """ + _ELIGIBILITY_SELECT_COLUMNS + """
    """
    params = (
        eligibility_id,
        user_id,
        intro_enrollment_id,
        intro_course_id,
        special_offer_id,
        package_id,
        offer_config_id,
        campaign_id,
        Jsonb(completion_basis),
        completion_basis_hash,
        idempotency_key_hash,
        eligibility_started_at,
        eligibility_ends_at,
    )

    async def _execute(active_conn: Any) -> tuple[dict[str, Any], bool]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(insert_query, params)
            row = await cur.fetchone()
        if row is not None:
            created = dict(row)
            await record_eligibility_event(
                eligibility_id=str(created["id"]),
                event_type="created",
                previous_state=None,
                next_state=str(created["state"]),
                idempotency_key_hash=idempotency_key_hash,
                event_metadata=event_metadata,
                conn=active_conn,
            )
            return created, True

        existing = await get_eligibility_by_replay_identity(
            idempotency_key_hash=idempotency_key_hash,
            user_id=user_id,
            intro_enrollment_id=intro_enrollment_id,
            offer_config_id=offer_config_id,
            conn=active_conn,
        )
        if existing is None:
            raise RuntimeError("eligibility_insert_conflict_without_row")

        await record_eligibility_event(
            eligibility_id=str(existing["id"]),
            event_type="generation_replayed",
            previous_state=str(existing["state"]),
            next_state=str(existing["state"]),
            idempotency_key_hash=idempotency_key_hash,
            event_metadata=event_metadata,
            conn=active_conn,
        )
        return existing, False

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def record_eligibility_event(
    *,
    eligibility_id: str,
    event_type: str,
    previous_state: str | None,
    next_state: str | None,
    idempotency_key_hash: str | None,
    event_metadata: dict[str, Any],
    actor_subject_id: str | None = None,
    order_id: str | None = None,
    conn: Any | None = None,
) -> None:
    query = """
        insert into app.intro_completion_special_offer_eligibility_events (
            eligibility_id,
            event_type,
            previous_state,
            next_state,
            actor_subject_id,
            order_id,
            idempotency_key_hash,
            event_metadata
        )
        values (
            %s::uuid,
            %s::app.intro_completion_special_offer_event_type,
            %s::app.intro_completion_special_offer_eligibility_state,
            %s::app.intro_completion_special_offer_eligibility_state,
            %s::uuid,
            %s::uuid,
            %s,
            %s::jsonb
        )
    """
    params = (
        eligibility_id,
        event_type,
        previous_state,
        next_state,
        actor_subject_id,
        order_id,
        idempotency_key_hash,
        Jsonb(event_metadata),
    )

    async def _execute(active_conn: Any) -> None:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)

    if conn is not None:
        await _execute(conn)
        return

    async with pool.connection() as active_conn:  # type: ignore
        await _execute(active_conn)
        await active_conn.commit()


async def consume_eligibility_for_order(
    *,
    eligibility_id: str,
    user_id: str,
    special_offer_id: str,
    offer_config_id: str,
    package_id: str | None,
    order_id: str,
    consumed_at: Any,
    event_metadata: dict[str, Any],
    conn: Any,
) -> tuple[dict[str, Any] | None, bool]:
    current = await get_eligibility_by_id(
        eligibility_id=eligibility_id,
        conn=conn,
        for_update=True,
    )
    if current is None:
        return None, False

    current_state = str(current.get("state") or "").strip().lower()
    if (
        current_state == "consumed"
        and str(current.get("consumed_order_id") or "").strip() == order_id
    ):
        return current, False

    if (
        current_state != "active"
        or str(current.get("user_id") or "").strip() != user_id
        or str(current.get("special_offer_id") or "").strip() != special_offer_id
        or str(current.get("offer_config_id") or "").strip() != offer_config_id
        or str(current.get("package_id") or "").strip() != str(package_id or "")
    ):
        return current, False

    query = """
        update app.intro_completion_special_offer_eligibilities
           set state = 'consumed'::app.intro_completion_special_offer_eligibility_state,
               action_status = 'unavailable'::app.intro_completion_special_offer_action_status,
               consumed_at = %s,
               consumed_order_id = %s::uuid,
               updated_at = now()
         where id = %s::uuid
           and state = 'active'::app.intro_completion_special_offer_eligibility_state
        returning
            """ + _ELIGIBILITY_SELECT_COLUMNS + """
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (consumed_at, order_id, eligibility_id))
        row = await cur.fetchone()
    if row is None:
        refreshed = await get_eligibility_by_id(
            eligibility_id=eligibility_id,
            conn=conn,
            for_update=True,
        )
        return refreshed, False

    consumed = dict(row)
    await record_eligibility_event(
        eligibility_id=str(consumed["id"]),
        event_type="consumed",
        previous_state="active",
        next_state="consumed",
        idempotency_key_hash=(
            str(consumed.get("idempotency_key_hash"))
            if consumed.get("idempotency_key_hash") is not None
            else None
        ),
        event_metadata=event_metadata,
        actor_subject_id=user_id,
        order_id=order_id,
        conn=conn,
    )
    return consumed, True


async def special_offer_exists(
    *,
    special_offer_id: str,
    conn: Any | None = None,
) -> bool:
    query = """
        select exists (
            select 1
            from app.special_offers
            where id = %s::uuid
        ) as exists
    """

    async def _execute(active_conn: Any) -> bool:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (special_offer_id,))
            row = await cur.fetchone()
        return bool(row and row["exists"])

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def load_intro_completion_basis_candidate(
    *,
    user_id: str,
    course_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = """
        with enrollment as (
            select
                ce.id,
                ce.user_id,
                ce.course_id,
                ce.source::text as enrollment_source,
                ce.granted_at,
                ce.drip_started_at,
                ce.current_unlock_position,
                c.required_enrollment_source::text as required_enrollment_source,
                app.resolve_course_drip_mode(ce.course_id) as drip_mode
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            where ce.user_id = %s::uuid
              and ce.course_id = %s::uuid
            order by ce.granted_at desc, ce.id desc
            limit 1
        ),
        required_lessons as (
            select
                l.id as lesson_id,
                l.position
            from enrollment as e
            join app.lessons as l
              on l.course_id = e.course_id
             and l.created_at <= e.granted_at
             and l.retired = false
            order by l.position asc, l.id asc
        ),
        final_lesson as (
            select
                rl.lesson_id,
                rl.position
            from required_lessons as rl
            where rl.position = (
                select max(position)
                from required_lessons
            )
            order by rl.lesson_id asc
            limit 1
        ),
        final_access as (
            select
                ela.lesson_id,
                ela.granted_at,
                ela.grant_source
            from final_lesson as fl
            left join enrollment as e
              on true
            left join app.enrollment_lesson_access as ela
              on ela.user_id = e.user_id
             and ela.course_id = e.course_id
             and ela.lesson_id = fl.lesson_id
            limit 1
        ),
        required_completion_rows as (
            select
                rl.lesson_id,
                rl.position,
                lc.id as completion_id,
                lc.completed_at,
                lc.completion_source
            from required_lessons as rl
            left join enrollment as e
              on true
            left join app.lesson_completions as lc
              on lc.user_id = e.user_id
             and lc.course_id = e.course_id
             and lc.lesson_id = rl.lesson_id
        )
        select
            e.id::text as intro_enrollment_id,
            e.user_id::text as user_id,
            e.course_id::text as intro_course_id,
            e.enrollment_source,
            e.required_enrollment_source,
            e.granted_at,
            e.drip_started_at,
            e.current_unlock_position,
            e.drip_mode,
            coalesce(
                (
                    select jsonb_agg(
                        jsonb_build_object(
                            'lesson_id',
                            rl.lesson_id::text,
                            'position',
                            rl.position
                        )
                        order by rl.position asc, rl.lesson_id asc
                    )
                    from required_lessons as rl
                ),
                '[]'::jsonb
            ) as required_lessons,
            coalesce(
                (
                    select jsonb_agg(
                        jsonb_build_object(
                            'lesson_id',
                            rcr.lesson_id::text,
                            'position',
                            rcr.position,
                            'completion_id',
                            rcr.completion_id::text,
                            'completed_at',
                            rcr.completed_at,
                            'completion_source',
                            rcr.completion_source
                        )
                        order by rcr.position asc, rcr.lesson_id asc
                    )
                    from required_completion_rows as rcr
                    where rcr.completion_id is not null
                ),
                '[]'::jsonb
            ) as completion_evidence,
            (
                select count(*)::integer
                from required_lessons
            ) as required_lesson_count,
            (
                select count(*)::integer
                from required_completion_rows
                where completion_id is not null
            ) as completed_required_lesson_count,
            (
                select fl.lesson_id::text
                from final_lesson as fl
            ) as final_lesson_id,
            (
                select fl.position
                from final_lesson as fl
            ) as final_lesson_position,
            fa.lesson_id is not null as final_lesson_unlocked,
            fa.granted_at as final_unlock_granted_at,
            fa.grant_source as final_unlock_grant_source
        from enrollment as e
        left join final_access as fa
          on true
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, course_id))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


__all__ = [
    "MILESTONE_CANDIDATE_PAGE_MAX",
    "PREMIUM_OFFER_FAMILY_BINDING_ROLLOUT_STATES",
    "consume_eligibility_for_order",
    "create_eligibility_if_absent",
    "get_eligibility_by_id",
    "get_eligibility_by_idempotency_hash",
    "get_eligibility_by_replay_identity",
    "list_home_entry_active_milestone_family_special_offer_eligibilities",
    "list_intro_transition_milestone_eligibility_candidates",
    "list_family_binding_package_courses",
    "load_active_premium_offer_family_binding",
    "load_premium_offer_family_binding_by_id",
    "load_family_binding_special_offer_readiness",
    "load_intro_completion_basis_candidate",
    "milestone_candidate_page_size",
    "record_eligibility_event",
    "resolve_intro_course_family",
    "set_premium_offer_family_binding_rollout_state",
    "special_offer_exists",
]
