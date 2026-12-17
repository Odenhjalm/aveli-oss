import pytest

from app import db

pytestmark = pytest.mark.anyio("asyncio")


async def test_terminal_access_rls_replaces_legacy_course_entitlements():
    """Keep the retired entitlement-table test bound to terminal V2 authority."""
    if db.pool.closed:  # type: ignore[attr-defined]
        await db.pool.open(wait=True)  # type: ignore[attr-defined]

    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select
                  to_regclass('app.course_entitlements'),
                  to_regclass('app.course_enrollments'),
                  to_regclass('app.enrollment_lesson_access')
                """
            )
            legacy, enrollments, lesson_access = await cur.fetchone()

            await cur.execute(
                """
                select c.relname, c.relrowsecurity
                from pg_class c
                join pg_namespace n on n.oid = c.relnamespace
                where n.nspname = 'app'
                  and c.relname in ('lesson_contents', 'lesson_media', 'media_assets')
                """
            )
            rls = dict(await cur.fetchall())

            await cur.execute(
                """
                select policyname
                from pg_policies
                where schemaname = 'app'
                  and policyname in (
                    'lesson_contents_select_protected',
                    'lesson_media_select_protected',
                    'media_assets_select_protected_lesson_media'
                  )
                """
            )
            policies = {row[0] for row in await cur.fetchall()}

    assert legacy is None, "legacy app.course_entitlements must remain absent"
    assert enrollments == "app.course_enrollments"
    assert lesson_access == "app.enrollment_lesson_access"
    assert rls == {
        "lesson_contents": True,
        "lesson_media": True,
        "media_assets": True,
    }
    assert policies == {
        "lesson_contents_select_protected",
        "lesson_media_select_protected",
        "media_assets_select_protected_lesson_media",
    }
