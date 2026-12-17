from __future__ import annotations

from typing import Any, Sequence

from psycopg.rows import dict_row

from ..db import pool

_ASSET_WITH_MEDIA_SQL = """
    tpa.id::text as presence_asset_id,
    tpa.teacher_id::text as teacher_id,
    tpa.media_asset_id::text as media_asset_id,
    tpa.asset_version,
    tpa.display_name,
    tpa.library_status::text as library_status,
    tpa.visibility::text as visibility,
    tpa.sort_order,
    tpa.created_at,
    tpa.updated_at,
    tpa.removed_at,
    ma.media_type::text as media_type,
    ma.purpose::text as media_purpose,
    ma.owner_user_id::text as media_owner_user_id,
    ma.state::text as media_state,
    ma.playback_object_path,
    ma.playback_format,
    ma.original_filename
"""


def _row(row: Any | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


async def ensure_library(teacher_id: str) -> dict[str, Any]:
    query = """
        with inserted as (
          insert into app.teacher_presence_asset_libraries (teacher_id)
          values (%s::uuid)
          on conflict (teacher_id) do nothing
          returning
            teacher_id::text as teacher_id,
            max_assets,
            created_at,
            updated_at
        )
        select *
        from inserted
        union all
        select
          teacher_id::text as teacher_id,
          max_assets,
          created_at,
          updated_at
        from app.teacher_presence_asset_libraries
        where teacher_id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, (teacher_id, teacher_id))
            row = await cur.fetchone()
            await conn.commit()
    if row is None:
        raise RuntimeError("teacher presence asset library was not returned")
    return dict(row)


async def get_library(teacher_id: str) -> dict[str, Any] | None:
    query = """
        select
          teacher_id::text as teacher_id,
          max_assets,
          created_at,
          updated_at
        from app.teacher_presence_asset_libraries
        where teacher_id = %s::uuid
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, (teacher_id,))
            return _row(await cur.fetchone())


async def count_library_assets(teacher_id: str) -> int:
    query = """
        select count(*)::int as asset_count
        from app.teacher_presence_assets
        where teacher_id = %s::uuid
          and library_status <> 'removed'::app.teacher_presence_asset_status
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, (teacher_id,))
            row = await cur.fetchone()
    return int(row["asset_count"] if row else 0)


async def refresh_available_assets(teacher_id: str) -> list[dict[str, Any]]:
    query = """
        update app.teacher_presence_assets as tpa
           set library_status = 'available'::app.teacher_presence_asset_status,
               visibility = 'visible'::app.teacher_presence_asset_visibility
          from app.media_assets as ma
         where tpa.media_asset_id = ma.id
           and tpa.teacher_id = %s::uuid
           and tpa.library_status = 'pending_media'::app.teacher_presence_asset_status
           and ma.state = 'ready'::app.media_state
           and ma.purpose::text = 'teacher_presence_asset'
           and ma.media_type = 'image'::app.media_type
        returning
          tpa.id::text as presence_asset_id,
          tpa.teacher_id::text as teacher_id,
          tpa.media_asset_id::text as media_asset_id,
          tpa.asset_version,
          tpa.display_name,
          tpa.library_status::text as library_status,
          tpa.visibility::text as visibility,
          tpa.sort_order,
          tpa.created_at,
          tpa.updated_at,
          tpa.removed_at
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, (teacher_id,))
            rows = await cur.fetchall()
            await conn.commit()
    return [dict(row) for row in rows]


async def record_audit_event(
    *,
    teacher_id: str,
    actor_subject_id: str,
    event_type: str,
    presence_asset_id: str | None = None,
    activation_history_id: str | None = None,
    audit_detail: str | None = None,
) -> dict[str, Any]:
    query = """
        insert into app.teacher_presence_asset_audit_events (
          teacher_id,
          presence_asset_id,
          activation_history_id,
          event_type,
          actor_subject_id,
          audit_detail
        )
        values (
          %s::uuid,
          %s::uuid,
          %s::uuid,
          %s,
          %s::uuid,
          %s
        )
        returning
          id::text as id,
          teacher_id::text as teacher_id,
          presence_asset_id::text as presence_asset_id,
          activation_history_id::text as activation_history_id,
          event_type,
          event_at,
          actor_subject_id::text as actor_subject_id,
          audit_detail
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                query,
                (
                    teacher_id,
                    presence_asset_id,
                    activation_history_id,
                    event_type,
                    actor_subject_id,
                    audit_detail,
                ),
            )
            row = await cur.fetchone()
            await conn.commit()
    if row is None:
        raise RuntimeError("teacher presence asset audit event was not returned")
    return dict(row)


async def create_asset(
    *,
    teacher_id: str,
    media_asset_id: str,
    display_name: str | None = None,
) -> dict[str, Any]:
    query = """
        insert into app.teacher_presence_assets (
          teacher_id,
          media_asset_id,
          display_name,
          sort_order
        )
        values (
          %s::uuid,
          %s::uuid,
          %s,
          coalesce(
            (
              select max(sort_order) + 1
              from app.teacher_presence_assets
              where teacher_id = %s::uuid
            ),
            1
          )
        )
        returning
          id::text as presence_asset_id,
          teacher_id::text as teacher_id,
          media_asset_id::text as media_asset_id,
          asset_version,
          display_name,
          library_status::text as library_status,
          visibility::text as visibility,
          sort_order,
          created_at,
          updated_at,
          removed_at,
          null::text as media_type,
          null::text as media_purpose,
          null::text as media_owner_user_id,
          null::text as media_state,
          null::text as playback_object_path,
          null::text as playback_format,
          null::text as original_filename
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                query,
                (teacher_id, media_asset_id, display_name, teacher_id),
            )
            row = await cur.fetchone()
            await conn.commit()
    if row is None:
        raise RuntimeError("teacher presence asset was not returned")
    return dict(row)


async def list_assets(
    teacher_id: str,
    *,
    include_removed: bool = False,
) -> list[dict[str, Any]]:
    where_removed = "" if include_removed else (
        "and tpa.library_status <> 'removed'::app.teacher_presence_asset_status"
    )
    query = f"""
        select
          {_ASSET_WITH_MEDIA_SQL}
        from app.teacher_presence_assets as tpa
        join app.media_assets as ma
          on ma.id = tpa.media_asset_id
        where tpa.teacher_id = %s::uuid
          {where_removed}
        order by
          tpa.library_status = 'removed'::app.teacher_presence_asset_status,
          tpa.sort_order,
          tpa.created_at,
          tpa.id
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, (teacher_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_asset(
    *,
    teacher_id: str,
    presence_asset_id: str,
    include_removed: bool = False,
) -> dict[str, Any] | None:
    where_removed = "" if include_removed else (
        "and tpa.library_status <> 'removed'::app.teacher_presence_asset_status"
    )
    query = f"""
        select
          {_ASSET_WITH_MEDIA_SQL}
        from app.teacher_presence_assets as tpa
        join app.media_assets as ma
          on ma.id = tpa.media_asset_id
        where tpa.teacher_id = %s::uuid
          and tpa.id = %s::uuid
          {where_removed}
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, (teacher_id, presence_asset_id))
            return _row(await cur.fetchone())


async def get_asset_by_id(presence_asset_id: str) -> dict[str, Any] | None:
    query = f"""
        select
          {_ASSET_WITH_MEDIA_SQL}
        from app.teacher_presence_assets as tpa
        join app.media_assets as ma
          on ma.id = tpa.media_asset_id
        where tpa.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, (presence_asset_id,))
            return _row(await cur.fetchone())


async def get_selection(teacher_id: str) -> dict[str, Any] | None:
    query = """
        select
          teacher_id::text as teacher_id,
          presence_asset_id::text as presence_asset_id,
          selected_at,
          selected_by_subject_id::text as selected_by_subject_id,
          updated_at
        from app.teacher_presence_asset_selections
        where teacher_id = %s::uuid
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, (teacher_id,))
            return _row(await cur.fetchone())


async def select_asset(
    *,
    teacher_id: str,
    presence_asset_id: str,
    selected_by_subject_id: str,
) -> dict[str, Any]:
    query = """
        insert into app.teacher_presence_asset_selections (
          teacher_id,
          presence_asset_id,
          selected_by_subject_id
        )
        values (%s::uuid, %s::uuid, %s::uuid)
        on conflict (teacher_id) do update
          set presence_asset_id = excluded.presence_asset_id,
              selected_at = now(),
              selected_by_subject_id = excluded.selected_by_subject_id
        returning
          teacher_id::text as teacher_id,
          presence_asset_id::text as presence_asset_id,
          selected_at,
          selected_by_subject_id::text as selected_by_subject_id,
          updated_at
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                query,
                (teacher_id, presence_asset_id, selected_by_subject_id),
            )
            row = await cur.fetchone()
            await conn.commit()
    if row is None:
        raise RuntimeError("teacher presence asset selection was not returned")
    return dict(row)


async def update_library_order(
    *,
    teacher_id: str,
    ordered_presence_asset_ids: Sequence[str],
) -> list[dict[str, Any]]:
    ids = [
        str(value).strip()
        for value in ordered_presence_asset_ids
        if str(value).strip()
    ]
    if not ids:
        return await list_assets(teacher_id)
    query = """
        with ordered(asset_id, position) as (
          select *
          from unnest(%s::uuid[]) with ordinality
        )
        update app.teacher_presence_assets as tpa
           set sort_order = ordered.position
          from ordered
         where tpa.teacher_id = %s::uuid
           and tpa.id = ordered.asset_id
           and tpa.library_status <> 'removed'::app.teacher_presence_asset_status
        returning
          tpa.id::text as presence_asset_id
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, (ids, teacher_id))
            await cur.fetchall()
            await conn.commit()
    return await list_assets(teacher_id)


async def get_active_state(teacher_id: str) -> dict[str, Any] | None:
    query = """
        select
          tas.teacher_id::text as teacher_id,
          tas.current_presence_mode::text as current_presence_mode,
          tas.current_presence_asset_id::text as current_presence_asset_id,
          tas.activation_version,
          tas.activation_history_id::text as activation_history_id,
          tas.activated_at,
          tas.updated_at
        from app.teacher_presence_active_states as tas
        where tas.teacher_id = %s::uuid
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, (teacher_id,))
            return _row(await cur.fetchone())


async def list_activation_history(
    teacher_id: str,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    bounded_limit = max(1, min(int(limit), 100))
    query = """
        select
          id::text as activation_history_id,
          teacher_id::text as teacher_id,
          activation_version,
          presence_mode::text as presence_mode,
          presence_asset_id::text as presence_asset_id,
          presence_asset_version,
          activated_at,
          activated_by_subject_id::text as activated_by_subject_id,
          audit_reason,
          created_at
        from app.teacher_presence_asset_activation_history
        where teacher_id = %s::uuid
        order by activation_version desc
        limit %s
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, (teacher_id, bounded_limit))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def activate(
    *,
    teacher_id: str,
    presence_mode: str,
    presence_asset_id: str | None,
    presence_asset_version: int | None,
    actor_subject_id: str,
) -> dict[str, Any]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    """
                    insert into app.teacher_presence_asset_libraries (teacher_id)
                    values (%s::uuid)
                    on conflict (teacher_id) do nothing
                    """,
                    (teacher_id,),
                )
                await cur.execute(
                    """
                    select teacher_id
                    from app.teacher_presence_asset_libraries
                    where teacher_id = %s::uuid
                    for update
                    """,
                    (teacher_id,),
                )
                await cur.fetchone()
                await cur.execute(
                    """
                    select coalesce(max(activation_version), 0) + 1 as next_activation_version
                    from app.teacher_presence_asset_activation_history
                    where teacher_id = %s::uuid
                    """,
                    (teacher_id,),
                )
                version_row = await cur.fetchone()
                activation_version = int(
                    version_row["next_activation_version"] if version_row else 1
                )
                await cur.execute(
                    """
                    insert into app.teacher_presence_asset_activation_history (
                      teacher_id,
                      activation_version,
                      presence_mode,
                      presence_asset_id,
                      presence_asset_version,
                      activated_by_subject_id
                    )
                    values (
                      %s::uuid,
                      %s,
                      %s::app.teacher_presence_mode,
                      %s::uuid,
                      %s,
                      %s::uuid
                    )
                    returning
                      id::text as activation_history_id,
                      teacher_id::text as teacher_id,
                      activation_version,
                      presence_mode::text as presence_mode,
                      presence_asset_id::text as presence_asset_id,
                      presence_asset_version,
                      activated_at,
                      activated_by_subject_id::text as activated_by_subject_id,
                      audit_reason,
                      created_at
                    """,
                    (
                        teacher_id,
                        activation_version,
                        presence_mode,
                        presence_asset_id,
                        presence_asset_version,
                        actor_subject_id,
                    ),
                )
                history = await cur.fetchone()
                if history is None:
                    raise RuntimeError("teacher presence activation history was not returned")
                await cur.execute(
                    """
                    insert into app.teacher_presence_active_states (
                      teacher_id,
                      current_presence_mode,
                      current_presence_asset_id,
                      activation_version,
                      activation_history_id,
                      activated_at
                    )
                    values (
                      %s::uuid,
                      %s::app.teacher_presence_mode,
                      %s::uuid,
                      %s,
                      %s::uuid,
                      %s
                    )
                    on conflict (teacher_id) do update
                      set current_presence_mode = excluded.current_presence_mode,
                          current_presence_asset_id = excluded.current_presence_asset_id,
                          activation_version = excluded.activation_version,
                          activation_history_id = excluded.activation_history_id,
                          activated_at = excluded.activated_at
                    returning
                      teacher_id::text as teacher_id,
                      current_presence_mode::text as current_presence_mode,
                      current_presence_asset_id::text as current_presence_asset_id,
                      activation_version,
                      activation_history_id::text as activation_history_id,
                      activated_at,
                      updated_at
                    """,
                    (
                        teacher_id,
                        presence_mode,
                        presence_asset_id,
                        history["activation_version"],
                        history["activation_history_id"],
                        history["activated_at"],
                    ),
                )
                active = await cur.fetchone()
                await cur.execute(
                    """
                    insert into app.teacher_presence_asset_audit_events (
                      teacher_id,
                      presence_asset_id,
                      activation_history_id,
                      event_type,
                      actor_subject_id,
                      audit_detail
                    )
                    values (
                      %s::uuid,
                      %s::uuid,
                      %s::uuid,
                      'activation_committed',
                      %s::uuid,
                      'explicit_teacher_activation'
                    )
                    """,
                    (
                        teacher_id,
                        presence_asset_id,
                        history["activation_history_id"],
                        actor_subject_id,
                    ),
                )
        await conn.commit()
    return {"history": dict(history), "active": dict(active) if active else None}


async def remove_asset(
    *,
    teacher_id: str,
    presence_asset_id: str,
    actor_subject_id: str,
) -> dict[str, Any] | None:
    removed: dict[str, Any] | None = None
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    """
                    select current_presence_asset_id::text
                    from app.teacher_presence_active_states
                    where teacher_id = %s::uuid
                    for update
                    """,
                    (teacher_id,),
                )
                active = await cur.fetchone()
                if active and str(active["current_presence_asset_id"] or "") == presence_asset_id:
                    raise RuntimeError("active_presence_asset_removal_blocked")
                await cur.execute(
                    """
                    update app.teacher_presence_assets
                       set library_status = 'removed'::app.teacher_presence_asset_status,
                           visibility = 'removed'::app.teacher_presence_asset_visibility,
                           removed_at = now(),
                           removed_by_subject_id = %s::uuid
                     where teacher_id = %s::uuid
                       and id = %s::uuid
                       and library_status <> 'removed'::app.teacher_presence_asset_status
                    returning
                      id::text as presence_asset_id,
                      teacher_id::text as teacher_id,
                      media_asset_id::text as media_asset_id,
                      asset_version,
                      display_name,
                      library_status::text as library_status,
                      visibility::text as visibility,
                      sort_order,
                      created_at,
                      updated_at,
                      removed_at
                    """,
                    (actor_subject_id, teacher_id, presence_asset_id),
                )
                removed_row = await cur.fetchone()
                if removed_row is None:
                    removed = None
                    return removed
                removed = dict(removed_row)
                await cur.execute(
                    """
                    delete from app.teacher_presence_asset_selections
                    where teacher_id = %s::uuid
                      and presence_asset_id = %s::uuid
                    """,
                    (teacher_id, presence_asset_id),
                )
                await cur.execute(
                    """
                    insert into app.teacher_presence_asset_audit_events (
                      teacher_id,
                      presence_asset_id,
                      event_type,
                      actor_subject_id,
                      audit_detail
                    )
                    values (
                      %s::uuid,
                      %s::uuid,
                      'asset_removed',
                      %s::uuid,
                      'library_removal_only_media_deletion_delegated'
                    )
                    """,
                    (teacher_id, presence_asset_id, actor_subject_id),
                )
        await conn.commit()
    return removed
