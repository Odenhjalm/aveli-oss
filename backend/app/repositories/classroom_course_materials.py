from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from ..db import pool


CourseMaterialRow = dict[str, Any]
CourseMaterialVersionRow = dict[str, Any]
CourseMaterialReadStateRow = dict[str, Any]


async def list_current_materials_for_classroom(
    *,
    classroom_id: str,
    subject_id: str,
) -> list[CourseMaterialVersionRow]:
    query = """
        with current_versions as (
            select distinct on (material.id)
                material.id::text as material_id,
                version.id::text as version_id,
                material.classroom_id::text as classroom_id,
                version.material_version,
                version.title,
                version.description,
                version.group_label,
                version.display_order,
                version.visibility::text as visibility,
                version.publication_status::text as publication_status,
                version.media_asset_id::text as media_asset_id,
                version.published_by_subject_id::text as published_by_subject_id,
                version.published_at,
                media.media_type::text as media_type,
                media.purpose::text as media_purpose,
                media.state::text as media_state,
                media.original_filename,
                media.original_object_path,
                read_state.opened_at
            from app.classroom_course_materials as material
            join app.classroom_course_material_versions as version
              on version.material_id = material.id
            join app.media_assets as media
              on media.id = version.media_asset_id
            left join app.classroom_course_material_read_states as read_state
              on read_state.version_id = version.id
             and read_state.subject_id = %s::uuid
            where material.classroom_id = %s::uuid
              and material.material_status = 'active'
              and version.publication_status = 'published'
              and media.purpose::text = 'classroom_course_material'
              and media.state::text in ('uploaded', 'ready')
              and length(btrim(coalesce(media.original_object_path, ''))) >= 1
            order by
                material.id,
                version.material_version desc,
                version.published_at desc,
                version.id desc
        )
        select *
        from current_versions
        where visibility = 'visible'
        order by
            display_order asc,
            lower(coalesce(group_label, '')) asc,
            lower(title) asc,
            material_id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (subject_id, classroom_id))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_teacher_materials_for_classroom(
    *,
    classroom_id: str,
) -> list[CourseMaterialVersionRow]:
    query = """
        with current_versions as (
            select distinct on (material.id)
                material.id::text as material_id,
                material.material_status::text as material_status,
                version.id::text as version_id,
                material.classroom_id::text as classroom_id,
                version.material_version,
                version.title,
                version.description,
                version.group_label,
                version.display_order,
                version.visibility::text as visibility,
                version.publication_status::text as publication_status,
                version.media_asset_id::text as media_asset_id,
                version.published_by_subject_id::text as published_by_subject_id,
                version.published_at,
                media.media_type::text as media_type,
                media.purpose::text as media_purpose,
                media.state::text as media_state,
                media.original_filename
            from app.classroom_course_materials as material
            join app.classroom_course_material_versions as version
              on version.material_id = material.id
            join app.media_assets as media
              on media.id = version.media_asset_id
            where material.classroom_id = %s::uuid
              and material.material_status in ('active', 'archived')
              and version.publication_status = 'published'
              and media.purpose::text = 'classroom_course_material'
              and media.state::text in ('uploaded', 'ready')
              and length(btrim(coalesce(media.original_object_path, ''))) >= 1
            order by
                material.id,
                version.material_version desc,
                version.published_at desc,
                version.id desc
        )
        select *
        from current_versions
        order by
            case material_status when 'active' then 0 else 1 end,
            display_order asc,
            lower(coalesce(group_label, '')) asc,
            lower(title) asc,
            material_id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_current_material_for_download(
    *,
    classroom_id: str,
    material_id: str,
) -> CourseMaterialVersionRow | None:
    query = """
        with current_version as (
            select
                material.id::text as material_id,
                version.id::text as version_id,
                material.classroom_id::text as classroom_id,
                version.material_version,
                version.title,
                version.description,
                version.group_label,
                version.display_order,
                version.visibility::text as visibility,
                version.publication_status::text as publication_status,
                version.media_asset_id::text as media_asset_id,
                version.published_by_subject_id::text as published_by_subject_id,
                version.published_at,
                media.media_type::text as media_type,
                media.purpose::text as media_purpose,
                media.state::text as media_state,
                media.owner_user_id::text as owner_user_id,
                media.original_filename,
                media.original_object_path,
                media.playback_object_path,
                media.playback_format
            from app.classroom_course_materials as material
            join app.classroom_course_material_versions as version
              on version.material_id = material.id
            join app.media_assets as media
              on media.id = version.media_asset_id
            where material.classroom_id = %s::uuid
              and material.id = %s::uuid
              and material.material_status = 'active'
              and version.publication_status = 'published'
              and media.purpose::text = 'classroom_course_material'
              and media.state::text in ('uploaded', 'ready')
              and length(btrim(coalesce(media.original_object_path, ''))) >= 1
            order by
                version.material_version desc,
                version.published_at desc,
                version.id desc
            limit 1
        )
        select *
        from current_version
        where visibility = 'visible'
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id, material_id))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_current_material_for_teacher_update(
    *,
    classroom_id: str,
    material_id: str,
    conn: Any,
) -> CourseMaterialVersionRow | None:
    query = """
        select
            material.id::text as material_id,
            material.material_status::text as material_status,
            version.id::text as version_id,
            material.classroom_id::text as classroom_id,
            version.material_version,
            version.title,
            version.description,
            version.group_label,
            version.display_order,
            version.visibility::text as visibility,
            version.publication_status::text as publication_status,
            version.media_asset_id::text as media_asset_id,
            version.published_by_subject_id::text as published_by_subject_id,
            version.published_at,
            media.media_type::text as media_type,
            media.purpose::text as media_purpose,
            media.state::text as media_state,
            media.original_filename,
            media.original_object_path
        from app.classroom_course_materials as material
        join app.classroom_course_material_versions as version
          on version.material_id = material.id
        join app.media_assets as media
          on media.id = version.media_asset_id
        where material.classroom_id = %s::uuid
          and material.id = %s::uuid
          and material.material_status = 'active'
          and version.publication_status = 'published'
          and media.purpose::text = 'classroom_course_material'
          and media.state::text in ('uploaded', 'ready')
          and length(btrim(coalesce(media.original_object_path, ''))) >= 1
        order by
            version.material_version desc,
            version.published_at desc,
            version.id desc
        limit 1
        for update of material
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (classroom_id, material_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def append_material_version(
    *,
    classroom_id: str,
    material_id: str | None,
    title: str,
    description: str | None,
    group_label: str | None,
    display_order: int,
    visibility: str,
    media_asset_id: str,
    published_by_subject_id: str,
    conn: Any,
) -> CourseMaterialVersionRow | None:
    resolved_material_id = material_id
    if resolved_material_id is None:
        insert_material = """
            insert into app.classroom_course_materials (
                classroom_id,
                created_by_subject_id
            )
            values (%s::uuid, %s::uuid)
            returning id::text as material_id
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(insert_material, (classroom_id, published_by_subject_id))
            row = await cur.fetchone()
        if row is None:  # pragma: no cover - insert returning invariant
            raise RuntimeError("Course Material create did not return a row")
        resolved_material_id = str(row["material_id"])
    else:
        lock_material = """
            select id::text as material_id
              from app.classroom_course_materials
             where id = %s::uuid
               and classroom_id = %s::uuid
               and material_status = 'active'
             for update
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(lock_material, (resolved_material_id, classroom_id))
            row = await cur.fetchone()
        if row is None:
            return None

    insert_version = """
        with next_version as (
            select coalesce(max(existing.material_version), 0) + 1 as material_version
              from app.classroom_course_material_versions as existing
             where existing.material_id = %s::uuid
        )
        insert into app.classroom_course_material_versions (
            material_id,
            classroom_id,
            material_version,
            title,
            description,
            group_label,
            display_order,
            visibility,
            publication_status,
            material_source,
            media_asset_id,
            published_by_subject_id
        )
        select
            %s::uuid,
            %s::uuid,
            next_version.material_version,
            %s,
            %s,
            %s,
            %s,
            %s,
            'published',
            'teacher_media_asset',
            %s::uuid,
            %s::uuid
        from next_version
        returning
            id::text as version_id,
            material_id::text as material_id,
            classroom_id::text as classroom_id,
            material_version,
            title,
            description,
            group_label,
            display_order,
            visibility::text as visibility,
            publication_status::text as publication_status,
            media_asset_id::text as media_asset_id,
            published_by_subject_id::text as published_by_subject_id,
            published_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            insert_version,
            (
                resolved_material_id,
                resolved_material_id,
                classroom_id,
                title,
                description,
                group_label,
                display_order,
                visibility,
                media_asset_id,
                published_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("Course Material publish did not return a row")
    return dict(row)


async def archive_material(
    *,
    classroom_id: str,
    material_id: str,
    conn: Any,
) -> CourseMaterialRow | None:
    query = """
        update app.classroom_course_materials
           set material_status = 'archived',
               updated_at = clock_timestamp()
         where classroom_id = %s::uuid
           and id = %s::uuid
           and material_status = 'active'
        returning
            id::text as material_id,
            classroom_id::text as classroom_id,
            material_status::text as material_status,
            updated_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (classroom_id, material_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def mark_material_version_opened(
    *,
    material_id: str,
    version_id: str,
    subject_id: str,
    conn: Any,
) -> CourseMaterialReadStateRow:
    query = """
        insert into app.classroom_course_material_read_states (
            material_id,
            version_id,
            subject_id
        )
        values (%s::uuid, %s::uuid, %s::uuid)
        on conflict (version_id, subject_id) do update
           set updated_at = clock_timestamp()
        returning
            material_id::text as material_id,
            version_id::text as version_id,
            subject_id::text as subject_id,
            opened_at,
            updated_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (material_id, version_id, subject_id))
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - upsert returning invariant
        raise RuntimeError("Course Material read state did not return a row")
    return dict(row)
