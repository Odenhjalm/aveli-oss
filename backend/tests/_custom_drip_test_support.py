from app import db


async def ensure_custom_drip_schema() -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select
                  to_regclass('app.course_custom_drip_lesson_offsets') is not null,
                  to_regprocedure('app.resolve_course_drip_mode(uuid)') is not null,
                  to_regprocedure(
                    'app.canonical_create_course_enrollment(uuid,uuid,uuid,app.course_enrollment_source,timestamptz,app.course_enrollment_origin)'
                  ) is not null
                """
            )
            substrate = await cur.fetchone()
    assert substrate == (True, True, True), (
        "Canonical replay must install the custom-drip substrate before tests run "
        "(the enrollment function carries the six-argument signature since "
        "V2_0168; a database behind that slot needs a replay)"
    )
