from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID, uuid4

from psycopg.rows import dict_row

from ..db import get_conn, pool


PUBLIC_IDENTITY_REFUSAL_AUTH_SUBJECT_MISSING = "auth_subject_missing"
PUBLIC_IDENTITY_REFUSAL_ROLE_NOT_TEACHER = "role_not_teacher"
PUBLIC_IDENTITY_REFUSAL_PROFILE_MISSING = "profile_missing"
PUBLIC_IDENTITY_REFUSAL_DISPLAY_NAME_BLANK = "display_name_blank"
PUBLIC_IDENTITY_REFUSAL_IDENTITY_MISSING = "teacher_identity_missing"
PUBLIC_IDENTITY_REFUSAL_IDENTITY_UNPUBLISHED = "teacher_identity_unpublished"

_IDENTITY_SELECT = """
    select
        ti.teacher_id,
        ti.short_bio,
        ti.published,
        ti.created_at,
        ti.updated_at,
        p.display_name,
        p.bio as profile_bio,
        p.avatar_media_id
    from app.teacher_identities as ti
    join app.auth_subjects as subject
      on subject.user_id = ti.teacher_id
     and subject.role = 'teacher'::app.auth_subject_role
    join app.profiles as p
      on p.user_id = ti.teacher_id
"""


def _normalized_text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _public_display_name(row: Mapping[str, Any]) -> str | None:
    return _normalized_text(row.get("display_name"))


def public_identity_refusal_reasons(row: Mapping[str, Any]) -> list[str]:
    reasons: list[str] = []
    if row.get("auth_subject_exists") is False:
        reasons.append(PUBLIC_IDENTITY_REFUSAL_AUTH_SUBJECT_MISSING)

    role = str(row.get("role") or "").strip().lower()
    if role != "teacher":
        reasons.append(PUBLIC_IDENTITY_REFUSAL_ROLE_NOT_TEACHER)

    if row.get("profile_exists") is False:
        reasons.append(PUBLIC_IDENTITY_REFUSAL_PROFILE_MISSING)

    if _public_display_name(row) is None:
        reasons.append(PUBLIC_IDENTITY_REFUSAL_DISPLAY_NAME_BLANK)

    if row.get("teacher_identity_exists") is False:
        reasons.append(PUBLIC_IDENTITY_REFUSAL_IDENTITY_MISSING)

    if row.get("teacher_identity_published") is not True:
        reasons.append(PUBLIC_IDENTITY_REFUSAL_IDENTITY_UNPUBLISHED)

    return reasons


def public_identity_is_eligible(row: Mapping[str, Any]) -> bool:
    return not public_identity_refusal_reasons(row)


async def get_public_identity_candidate(teacher_id: str) -> dict[str, Any] | None:
    query = """
        with candidate as (
            select %s::uuid as teacher_id
        )
        select
            candidate.teacher_id,
            subject.user_id is not null as auth_subject_exists,
            subject.role::text as role,
            p.user_id is not null as profile_exists,
            p.display_name,
            ti.teacher_id is not null as teacher_identity_exists,
            coalesce(ti.published, false) as teacher_identity_published,
            count(c.id) filter (
                where c.visibility::text = 'public'
            ) as public_course_count
        from candidate
        left join app.auth_subjects as subject
          on subject.user_id = candidate.teacher_id
        left join app.profiles as p
          on p.user_id = candidate.teacher_id
        left join app.teacher_identities as ti
          on ti.teacher_id = candidate.teacher_id
        left join app.courses as c
          on c.teacher_id = candidate.teacher_id
        group by
            candidate.teacher_id,
            subject.user_id,
            subject.role,
            p.user_id,
            p.display_name,
            ti.teacher_id,
            ti.published
        limit 1
    """
    async with get_conn() as cur:
        await cur.execute(query, (teacher_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_public_identity(teacher_id: str) -> dict[str, Any] | None:
    query = (
        _IDENTITY_SELECT
        + """
        where ti.teacher_id = %s::uuid
          and ti.published is true
          and nullif(btrim(p.display_name), '') is not null
        limit 1
        """
    )
    async with get_conn() as cur:
        await cur.execute(query, (teacher_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_compact_public_identity(teacher_id: str) -> dict[str, Any] | None:
    return await get_public_identity(teacher_id)


async def list_public_identities(
    *, limit: int = 20, excluded_teacher_id: UUID | None = None
) -> list[dict[str, Any]]:
    capped_limit = max(1, min(int(limit or 20), 100))
    query = (
        _IDENTITY_SELECT
        + """
        where ti.published is true
          and nullif(btrim(p.display_name), '') is not null
          and ti.teacher_id is distinct from %s::uuid
        order by lower(p.display_name) asc, ti.teacher_id asc
        limit %s
        """
    )
    async with get_conn() as cur:
        await cur.execute(query, (excluded_teacher_id, capped_limit))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_first_ready_image_block_media(
    teacher_ids: Sequence[str],
) -> dict[str, dict[str, Any]]:
    normalized_teacher_ids = [
        teacher_id.strip()
        for teacher_id in (str(value or "") for value in teacher_ids)
        if teacher_id.strip()
    ]
    if not normalized_teacher_ids:
        return {}
    query = """
        select distinct on (tib.teacher_id)
            tib.teacher_id::text as teacher_id,
            rm.playback_object_path,
            rm.playback_format
        from app.teacher_identity_blocks as tib
        join app.teacher_identities as ti
          on ti.teacher_id = tib.teacher_id
         and ti.published is true
        join app.runtime_media as rm
          on rm.media_asset_id = tib.media_asset_id
         and rm.lesson_media_id is null
         and rm.lesson_id is null
         and rm.course_id is null
        where tib.teacher_id = any(%s::uuid[])
          and tib.block_type = 'image'
          and rm.media_type::text = 'image'
          and rm.state::text = 'ready'
          and nullif(btrim(rm.playback_object_path), '') is not null
        order by tib.teacher_id, tib.position asc, tib.id asc
    """
    async with get_conn() as cur:
        await cur.execute(query, (normalized_teacher_ids,))
        rows = await cur.fetchall()
    return {str(row["teacher_id"]): dict(row) for row in rows}


async def get_first_ready_image_block_media(
    teacher_id: str,
) -> dict[str, Any] | None:
    rows_by_teacher = await list_first_ready_image_block_media([teacher_id])
    return rows_by_teacher.get(str(teacher_id).strip())


async def ensure_identity(teacher_id: str) -> dict[str, Any]:
    query = """
        insert into app.teacher_identities (teacher_id)
        values (%s::uuid)
        on conflict (teacher_id) do nothing
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (teacher_id,))
            await conn.commit()
    identity = await get_editor_identity(teacher_id)
    if identity is None:
        raise RuntimeError("teacher identity could not be initialized")
    return identity


async def get_editor_identity(teacher_id: str) -> dict[str, Any] | None:
    query = (
        _IDENTITY_SELECT
        + """
        where ti.teacher_id = %s::uuid
        limit 1
        """
    )
    async with get_conn() as cur:
        await cur.execute(query, (teacher_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def update_identity(
    *,
    teacher_id: str,
    fields: Mapping[str, Any],
) -> dict[str, Any] | None:
    assignments: list[str] = []
    params: list[Any] = []
    if "short_bio" in fields:
        assignments.append("short_bio = %s")
        params.append(str(fields["short_bio"] or "").strip())
    if "published" in fields:
        assignments.append("published = %s")
        params.append(bool(fields["published"]))
    if not assignments:
        return await get_editor_identity(teacher_id)

    params.append(teacher_id)
    query = f"""
        update app.teacher_identities
           set {", ".join(assignments)}
         where teacher_id = %s::uuid
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            await conn.commit()
    return await get_editor_identity(teacher_id)


async def list_blocks(teacher_id: str) -> list[dict[str, Any]]:
    query = """
        select
            tib.id,
            tib.teacher_id,
            tib.position,
            tib.block_type,
            tib.title,
            tib.body,
            tib.caption,
            tib.media_asset_id,
            ma.media_type::text as asset_media_type,
            ma.state::text as asset_state,
            rm.media_type::text as runtime_media_type,
            rm.state::text as runtime_state,
            rm.playback_object_path,
            rm.playback_format
        from app.teacher_identity_blocks as tib
        left join app.media_assets as ma
          on ma.id = tib.media_asset_id
        left join app.runtime_media as rm
          on rm.media_asset_id = tib.media_asset_id
         and rm.lesson_media_id is null
         and rm.lesson_id is null
         and rm.course_id is null
        where tib.teacher_id = %s::uuid
        order by tib.position asc, tib.id asc
    """
    async with get_conn() as cur:
        await cur.execute(query, (teacher_id,))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_block(*, teacher_id: str, block_id: str) -> dict[str, Any] | None:
    query = """
        select
            tib.id,
            tib.teacher_id,
            tib.position,
            tib.block_type,
            tib.title,
            tib.body,
            tib.caption,
            tib.media_asset_id
        from app.teacher_identity_blocks as tib
        where tib.teacher_id = %s::uuid
          and tib.id = %s::uuid
        limit 1
    """
    async with get_conn() as cur:
        await cur.execute(query, (teacher_id, block_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_teacher_identity_media_asset(
    *,
    teacher_id: str,
    media_asset_id: str,
) -> dict[str, Any] | None:
    query = """
        select
            ma.id,
            ma.media_type::text as media_type,
            ma.purpose::text as purpose,
            ma.owner_user_id::text as owner_user_id,
            ma.state::text as state
        from app.media_assets as ma
        where ma.id = %s::uuid
          and ma.owner_user_id = %s::uuid
          and ma.purpose::text = 'teacher_identity_media'
        limit 1
    """
    async with get_conn() as cur:
        await cur.execute(query, (media_asset_id, teacher_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def create_block(
    *,
    teacher_id: str,
    block_type: str,
    title: str | None = None,
    body: str | None = None,
    caption: str | None = None,
    media_asset_id: str | None = None,
) -> dict[str, Any]:
    block_id = str(uuid4())
    query = """
        with next_position as (
            select coalesce(max(position), 0) + 1 as position
              from app.teacher_identity_blocks
             where teacher_id = %(teacher_id)s::uuid
        )
        insert into app.teacher_identity_blocks (
            id,
            teacher_id,
            position,
            block_type,
            title,
            body,
            caption,
            media_asset_id
        )
        select
            %(block_id)s::uuid,
            %(teacher_id)s::uuid,
            next_position.position,
            %(block_type)s,
            %(title)s,
            %(body)s,
            %(caption)s,
            %(media_asset_id)s::uuid
          from next_position
        returning id
    """
    params = {
        "block_id": block_id,
        "teacher_id": teacher_id,
        "block_type": block_type,
        "title": _normalized_text(title),
        "body": str(body or "").strip() if block_type == "text" else None,
        "caption": _normalized_text(caption),
        "media_asset_id": media_asset_id,
    }
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            await conn.commit()
    block = await get_block(teacher_id=teacher_id, block_id=block_id)
    if block is None:
        raise RuntimeError("created teacher identity block was not returned")
    return block


async def update_block(
    *,
    teacher_id: str,
    block_id: str,
    fields: Mapping[str, Any],
) -> dict[str, Any] | None:
    assignments: list[str] = []
    params: list[Any] = []
    for field in ("title", "body", "caption"):
        if field in fields:
            assignments.append(f"{field} = %s")
            params.append(_normalized_text(fields[field]))
    if "media_asset_id" in fields:
        assignments.append("media_asset_id = %s::uuid")
        params.append(fields["media_asset_id"])
    if not assignments:
        return await get_block(teacher_id=teacher_id, block_id=block_id)

    params.extend([teacher_id, block_id])
    query = f"""
        update app.teacher_identity_blocks
           set {", ".join(assignments)}
         where teacher_id = %s::uuid
           and id = %s::uuid
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            await conn.commit()
    return await get_block(teacher_id=teacher_id, block_id=block_id)


async def delete_block(*, teacher_id: str, block_id: str) -> bool:
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                delete from app.teacher_identity_blocks
                 where teacher_id = %s::uuid
                   and id = %s::uuid
                returning position
                """,
                (teacher_id, block_id),
            )
            row = await cur.fetchone()
            if row is None:
                await conn.commit()
                return False
            deleted_position = int(row["position"])
            await cur.execute(
                """
                update app.teacher_identity_blocks
                   set position = position - 1
                 where teacher_id = %s::uuid
                   and position > %s
                """,
                (teacher_id, deleted_position),
            )
            await conn.commit()
    return True


async def reorder_blocks(
    *,
    teacher_id: str,
    block_ids: Sequence[str],
) -> bool:
    ordered_ids = [str(block_id) for block_id in block_ids]
    if not ordered_ids:
        return False

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select id::text as id
                  from app.teacher_identity_blocks
                 where teacher_id = %s::uuid
                 order by position asc, id asc
                """,
                (teacher_id,),
            )
            rows = await cur.fetchall()
            existing = [str(row["id"]) for row in rows]
            if set(existing) != set(ordered_ids) or len(existing) != len(ordered_ids):
                await conn.rollback()
                return False

            for index, block_id in enumerate(ordered_ids, start=1):
                await cur.execute(
                    """
                    update app.teacher_identity_blocks
                       set position = %s
                     where teacher_id = %s::uuid
                       and id = %s::uuid
                    """,
                    (-index, teacher_id, block_id),
                )
            for index, block_id in enumerate(ordered_ids, start=1):
                await cur.execute(
                    """
                    update app.teacher_identity_blocks
                       set position = %s
                     where teacher_id = %s::uuid
                       and id = %s::uuid
                    """,
                    (index, teacher_id, block_id),
                )
            await conn.commit()
    return True
