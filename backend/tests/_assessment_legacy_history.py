
from __future__ import annotations
from app.repositories import assessments as repo


async def set_operator_approval(
    *,
    version_id: str,
    operator_user_id: str,
    reviewed_bank_hash: str | None = None,
    reviewed_lesson_ids: list[str] | None = None,
    conn: repo.Any | None = None,
    locked_assessment: dict[str, repo.Any] | None = None,
) -> dict[str, repo.Any]:

    async def _execute(active_conn: repo.Any) -> dict[str, repo.Any]:
        assessment, candidate = await repo.lock_draft_authoring(
            version_id=version_id, conn=active_conn, locked_assessment=locked_assessment
        )
        questions = await repo.list_version_questions(version_id=version_id, conn=active_conn)
        keys = await repo.get_answer_keys(question_ids=[str(q["id"]) for q in questions], conn=active_conn)
        await repo._validate_teacher_bank(assessment=assessment, questions=questions, keys=keys, conn=active_conn)
        bank_hash = await repo.draft_question_bank_hash(
            assessment=assessment, questions=questions, keys=keys, conn=active_conn
        )
        lesson_ids = await repo.compute_lesson_set(assessment=assessment, conn=active_conn)
        if (
            reviewed_bank_hash is not None
            and reviewed_bank_hash != bank_hash
            or (reviewed_lesson_ids is not None and reviewed_lesson_ids != lesson_ids)
        ):
            raise repo.AssessmentPublicationRefusedError(["review_changed"])
        if (
            candidate.get("operator_approved_by")
            and candidate.get("operator_approved_at")
            and (candidate.get("question_bank_hash") == bank_hash)
            and ([str(value) for value in candidate.get("lesson_ids", [])] == lesson_ids)
        ):
            return candidate
        try:
            async with active_conn.cursor(row_factory=repo.dict_row) as cur:
                await cur.execute(
                    (
                        "\n"
                        "                    update app.assessment_versions\n"
                        "                       set operator_approved_by = %s::uuid,\n"
                        "                           operator_approved_at = clock_timestamp(),\n"
                        "                           question_bank_hash = %s,\n"
                        "                           lesson_ids = %s::uuid[]\n"
                        "                     where id = %s::uuid\n"
                        "                       and published_at is null\n"
                        "                    returning id\n"
                        "                    "
                    ),
                    (operator_user_id, bank_hash, lesson_ids, version_id),
                )
                row = await cur.fetchone()
        except repo.PsycopgError as exc:
            mapped = repo._map_question_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        if row is None:
            existing = await repo.get_version(version_id=version_id, conn=active_conn)
            if existing is None:
                raise repo.AssessmentVersionNotFoundError()
            raise repo.AssessmentVersionFrozenError()
        version = await repo.get_version(version_id=version_id, conn=active_conn)
        assert version is not None
        return version

    return await repo._run(conn, _execute)


async def publish_version(
    *, assessment_id: str, published_by: str, conn: repo.Any | None = None
) -> dict[str, repo.Any]:
    assessment = await repo.get_assessment(assessment_id=assessment_id, conn=conn)
    if assessment is not None and assessment["scope"] != "family":
        return await repo.publish_version(assessment_id=assessment_id, published_by=published_by, conn=conn)
    (
        "Publishes the draft: freezes the lesson set and the bank hash in one transaction.\n"
        "\n"
        "    Refuses with :class:`AssessmentPublicationRefusedError` when any reason stands. "
        "From\n"
        "    the returned moment on the version is immutable (ASMT01 Law 8).\n"
        "    "
    )

    async def _execute(active_conn: repo.Any) -> dict[str, repo.Any]:
        initial = await repo.get_assessment(assessment_id=assessment_id, conn=active_conn)
        if initial is None:
            raise repo.AssessmentNotFoundError()
        await repo.reserve_assessment_references(
            course_family_id=str(initial["course_family_id"]), subject_ids=[published_by], conn=active_conn
        )
        source_assessment, locked_ids = await repo._lock_publication_sources(
            assessment_id=assessment_id, conn=active_conn
        )
        assessment = await repo.lock_assessment_candidate(assessment_id=assessment_id, conn=active_conn)
        if repo._placement_identity(assessment) != repo._placement_identity(source_assessment) or not set(
            await repo.compute_lesson_set(assessment=assessment, conn=active_conn)
        ).issubset(locked_ids):
            raise repo.AssessmentPublicationRefusedError(["review_changed"])
        candidate = await repo.get_draft_version(assessment_id=assessment_id, conn=active_conn)
        if candidate is not None:
            await repo._lock_version_owner(version_id=str(candidate["id"]), conn=active_conn)
        reasons = await repo.publication_refusals(assessment_id=assessment_id, conn=active_conn, lock_definition=True)
        if reasons:
            raise repo.AssessmentPublicationRefusedError(reasons)
        assessment = await repo.get_assessment(assessment_id=assessment_id, conn=active_conn)
        draft = await repo.get_draft_version(assessment_id=assessment_id, conn=active_conn)
        assert assessment is not None and draft is not None
        questions = await repo.list_version_questions(version_id=str(draft["id"]), conn=active_conn)
        keys = await repo.get_answer_keys(question_ids=[str(q["id"]) for q in questions], conn=active_conn)
        lesson_ids = await repo.compute_lesson_set(assessment=assessment, conn=active_conn)
        if not set(lesson_ids).issubset(locked_ids):
            raise repo.AssessmentPublicationRefusedError(["review_changed"])
        bank_hash = await repo.draft_question_bank_hash(
            assessment=assessment, questions=questions, keys=keys, conn=active_conn
        )
        if str(assessment["scope"]) == "family" and (
            draft.get("question_bank_hash") != bank_hash
            or [str(value) for value in draft.get("lesson_ids", [])] != lesson_ids
        ):
            raise repo.AssessmentPublicationRefusedError([repo.PUBLICATION_REFUSAL_OPERATOR_APPROVAL])
        published_bank_hash = repo._question_bank_hash(questions, keys)
        try:
            async with active_conn.cursor() as cur:
                await cur.execute(
                    (
                        "\n"
                        "                    update app.assessment_versions\n"
                        "                       set published_at = now(),\n"
                        "                           published_by = %s::uuid,\n"
                        "                           question_bank_hash = %s,\n"
                        "                           lesson_ids = %s::uuid[]\n"
                        "                     where id = %s::uuid\n"
                        "                       and published_at is null\n"
                        "                    "
                    ),
                    (published_by, published_bank_hash, lesson_ids, str(draft["id"])),
                )
                if cur.rowcount != 1:
                    raise repo.AssessmentVersionFrozenError()
                await cur.execute(
                    (
                        "\n"
                        "                    update app.assessments\n"
                        "                       set status = 'published'::app.assessment_status,\n"
                        "                           updated_at = now()\n"
                        "                     where id = %s::uuid\n"
                        "                    "
                    ),
                    (assessment_id,),
                )
        except repo.PsycopgError as exc:
            mapped = repo._map_question_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        if str(assessment["scope"]) == "family":
            await repo.credentials_repo.recompute_definition_readiness(
                course_family_id=str(assessment["course_family_id"]), conn=active_conn
            )
        version = await repo.get_version(version_id=str(draft["id"]), conn=active_conn)
        assert version is not None
        return version

    return await repo._run(conn, _execute)
