"""Independent teacher questions across authoring, readiness and learner reads.

No database or provider is contacted: database boundaries are narrow mocks while
the real validators, repository orchestration and projections remain in use.
"""

from __future__ import annotations

import copy
import json
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from pydantic import ValidationError

from app import schemas
from app.repositories import assessments as repo
from app.services import assessment_attempt_service as attempts
from app.services import assessment_diploma_comparison_service as comparison
from app.services import assessment_generation_service as generation
from app.services import assessment_integrity_triage as triage
from app.services import assessment_question_generation_provider as provider
from app.services import assessment_review_service as review
from app.services import assessment_surface_service as surface
from app.services import studio_assessment_presentation_service as studio
from app.services.assessment_review_readiness import ReviewReadiness, ReviewStepShortfalls
from app.services.assessment_question_validation import AssessmentQuestionValidationError, validate_question


def uid(n):
    return str(UUID(int=n))


ASSESSMENT = {
    "id": uid(1), "scope": "family", "course_family_id": uid(2),
    "served_question_count": 20, "status": "draft",
}
DRAFT = {"id": uid(3), "assessment_id": uid(1), "version": 1}
LESSONS = [{"id": uid(10), "course_id": uid(20)}, {"id": uid(11), "course_id": uid(21)}]
STEPS = [{"id": uid(20), "title": "Steg 1"}, {"id": uid(21), "title": "Steg 2"}]


def connection():
    conn = MagicMock()
    conn.execute = AsyncMock()
    return conn


def question(n=1, *, source=None, approved=True, **changes):
    return {
        "id": uid(100 + n), "version_id": DRAFT["id"], "position": n,
        "kind": "single", "prompt": f"Egen fråga {n}?", "options": ["a", "b", "c", "d"],
        "explanation": "Lärarens egen förklaring.", "source_block_ref": {} if source is None else source,
        "authored_by_authority": "teacher", "source": {"authored_by": uid(90)},
        "approved_at": "2026-11-16" if approved else None,
        "approved_by": uid(90) if approved else None, **changes,
    }


def api_question(**changes):
    item = question(**changes)
    return {key: item[key] for key in (
        "position", "kind", "prompt", "options", "explanation", "source_block_ref",
    )} | {"correct": [0]}


class ManualValidationTests(unittest.TestCase):
    def test_manual_question_accepts_explicit_empty_source_for_every_teacher_scope(self):
        for scope in ("lesson", "course", "family"):
            with self.subTest(scope=scope):
                validate_question(scope=scope, bank_authority="teacher", question=question(), correct=[0])

    def test_ai_validation_requires_a_source_even_with_teacher_authority(self):
        with self.assertRaises(AssessmentQuestionValidationError) as caught:
            validate_question(scope="family", bank_authority="teacher", question=question(),
                              correct=[0], require_source=True)
        self.assertEqual(caught.exception.field, "source_block_ref")

    def test_partial_malformed_sources_and_invalid_answers_are_still_rejected(self):
        for source in (None, [], "", {"block": 0}, {"lesson_id": uid(10)},
                       {"lesson_id": uid(10), "block": False}, {"anything": "value"}):
            with self.subTest(source=source), self.assertRaises(AssessmentQuestionValidationError):
                validate_question(scope="family", bank_authority="teacher",
                                  question=question(source_block_ref=source), correct=[0])
        for correct in ([], [True], [4], [0, 1]):
            with self.subTest(correct=correct), self.assertRaises(AssessmentQuestionValidationError):
                validate_question(scope="family", bank_authority="teacher", question=question(), correct=correct)
        with self.assertRaises(AssessmentQuestionValidationError):
            validate_question(scope="course", bank_authority="teacher", question=question(explanation=""), correct=[0])

    def test_manual_http_schemas_default_omitted_source_but_reject_null(self):
        for schema in (schemas.StudioDraftQuestionItem, schemas.StudioQuestionEdit):
            item = api_question()
            item.pop("source_block_ref")
            self.assertEqual(schema.model_validate(item).source_block_ref, {})
            with self.assertRaises((ValidationError, AssessmentQuestionValidationError)):
                schema.model_validate({**item, "source_block_ref": None})

    def test_generated_provider_and_service_reject_missing_or_unknown_blocks(self):
        lesson = provider.extract_lesson_text(
            lesson_id=uid(10), lesson_title="Lektionen",
            content_document={"blocks": [{"type": "paragraph", "children": [{"text": "Källtext. " * 50}]}]},
        )
        valid = {"prompt": "Fråga?", "options": ["a", "b", "c", "d"], "correct_index": 0,
                 "explanation": "Från texten.", "source_block_index": 0}
        for index in (None, False, 99):
            with self.subTest(index=index):
                malformed = {**valid, "source_block_index": index}
                parsed = provider._parse_question_set(
                    {"output_text": json.dumps({"questions": [malformed, valid]})}, lesson=lesson)
                self.assertEqual(len(parsed), 1)
                with self.assertRaises(AssessmentQuestionValidationError):
                    generation._validated_generated_question(
                        scope="family", lesson=lesson, question=SimpleNamespace(**malformed))
        post = generation._validated_generated_question(
            scope="family", lesson=lesson, question=SimpleNamespace(**valid))
        self.assertEqual(post["source_block_ref"], {"lesson_id": uid(10), "block": 0})

    def test_integrity_inventory_distinguishes_empty_from_malformed_source(self):
        self.assertTrue(triage._source_structure(question(), []))
        self.assertFalse(triage._source_structure(question(source={"lesson_id": uid(10)}), [uid(10)]))

    def test_quota_guidance_allows_independent_teacher_questions(self):
        rows = studio.review_readiness_refusals(ReviewReadiness((ReviewStepShortfalls(((2, 20, 30),)),)))
        self.assertEqual(rows[0]["message"],
                         "Steg 2: 20 av 30 godkända frågor täcks. Lägg till och godkänn egna frågor eller generera fler från dessa kurssteg.")
        details = studio.publication_details(
            assessment=ASSESSMENT, questions=[], reasons=[repo.PUBLICATION_REFUSAL_FAMILY_SHARE_INCOMPLETE],
            lessons={}, empty_lesson_ids=[], family_allocation={"shares": [{
                "course_id": uid(21), "course_title": "Steg 2", "step_index": 2,
                "approved": 20, "quota": 30, "missing": 10,
            }]},
        )
        self.assertIn("Lägg till och godkänn egna frågor eller generera fler från steget.", details[0]["message"])



class ManualRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_ai_still_refuses_lessons_without_text(self):
        lesson = provider.extract_lesson_text(lesson_id=uid(10), lesson_title="Tom lektion",
                                              content_document={"blocks": []})
        with self.assertRaises(provider.AssessmentGenerationError) as caught:
            await provider.FakeAssessmentQuestionGenerationProvider().generate(lesson=lesson, count=1)
        self.assertEqual(caught.exception.code, "assessment_generation_no_text")

    async def test_empty_source_needs_no_lesson_read_but_foreign_source_is_refused(self):
        conn = connection()
        with patch.object(repo, "compute_lesson_set", new=AsyncMock(return_value=[])) as lessons:
            await repo.validate_teacher_question_source(assessment=ASSESSMENT, source_block_ref={}, conn=conn)
            lessons.assert_not_awaited()
            conn.cursor.assert_not_called()
            with self.assertRaises(repo.AssessmentQuestionInvalidError):
                await repo.validate_teacher_question_source(
                    assessment=ASSESSMENT, source_block_ref={"lesson_id": uid(10), "block": 0}, conn=conn)
            conn.cursor.assert_not_called()

    async def test_insert_and_edit_persist_empty_source_and_invalidate_approval(self):
        for existing in (False, True):
            with self.subTest(existing=existing), ExitStack() as stack:
                row = question(approved=False)
                conn = connection()
                cursor = AsyncMock()
                cursor.fetchone.return_value = row
                conn.cursor.return_value.__aenter__.return_value = cursor
                lock = stack.enter_context(patch.object(repo, "lock_draft_authoring", new=AsyncMock(return_value=(ASSESSMENT, DRAFT))))
                invalidate = stack.enter_context(patch.object(repo, "_invalidate_draft_approval", new=AsyncMock()))
                stack.enter_context(patch.object(comparison, "validate_bank", new=AsyncMock(return_value={})))
                result = await repo.upsert_draft_question(
                    version_id=DRAFT["id"], **api_question(), source={"authored_by": uid(90)},
                    authored_by_authority="teacher", question_id=row["id"] if existing else None, conn=conn,
                )
                self.assertEqual(result["source_block_ref"], {})
                self.assertIsNone(result["approved_at"])
                self.assertNotIn("correct", result)
                lock.assert_awaited_once()
                invalidate.assert_awaited_once_with(assessment_id=ASSESSMENT["id"], conn=conn)
                write = cursor.execute.await_args_list[0]
                self.assertIn("update app.assessment_questions" if existing else "insert into app.assessment_questions", write.args[0])
                self.assertEqual(write.args[1][5 if existing else 7].obj, {})
                self.assertIn("assessment_answer_keys", cursor.execute.await_args_list[1].args[0])

    async def test_review_lock_still_prevents_manual_write(self):
        conn = connection()
        with patch.object(repo, "lock_draft_authoring", new=AsyncMock(side_effect=repo.AssessmentVersionFrozenError())):
            with self.assertRaises(repo.AssessmentVersionFrozenError):
                await repo.upsert_draft_question(version_id=DRAFT["id"], **api_question(),
                    source={}, authored_by_authority="teacher", conn=conn)
        conn.cursor.assert_not_called()

    async def test_manual_bulk_validates_every_pair_before_first_write(self):
        conn = connection()
        valid = {**api_question(), "authored_by_authority": "teacher", "source": {}}
        invalid = {**valid, "position": 2, "correct": [4]}
        with patch.object(repo, "lock_draft_authoring", new=AsyncMock(return_value=(ASSESSMENT, DRAFT))), patch.object(
            repo, "upsert_draft_question", new=AsyncMock(),
        ) as write:
            with self.assertRaises(repo.AssessmentQuestionInvalidError):
                await repo.upsert_draft_questions(version_id=DRAFT["id"], questions=[valid, invalid], conn=conn)
        write.assert_not_awaited()
        conn.cursor.assert_not_called()

    async def test_course_filter_includes_shared_manual_pool_without_foreign_sources(self):
        bank = [question(1), question(2, source={"lesson_id": uid(10), "block": 0}),
                question(3, source={"lesson_id": uid(11), "block": 0})]
        with patch.object(repo, "list_version_questions", new=AsyncMock(return_value=bank)), patch.object(
            repo, "list_lessons_by_ids", new=AsyncMock(return_value=LESSONS),
        ):
            rows = await repo.list_draft_questions_for_course(version_id=DRAFT["id"], course_id=uid(20), conn=connection())
        self.assertEqual([row["id"] for row in rows], [bank[0]["id"], bank[1]["id"]])


class ManualReadinessTests(unittest.IsolatedAsyncioTestCase):
    def setup_bank(self, stack, bank):
        for name, value in {
            "list_version_questions": bank, "get_answer_keys": {q["id"]: [0] for q in bank},
            "compute_lesson_set": [lesson["id"] for lesson in LESSONS], "list_lessons_by_ids": LESSONS,
            "list_family_premium_courses": STEPS, "family_eligibility": {"eligible": True},
            "list_empty_lessons": [], "active_family_generation_run": None,
            "get_assessment": ASSESSMENT, "get_draft_version": DRAFT,
        }.items():
            stack.enter_context(patch.object(repo, name, new=AsyncMock(return_value=value)))
        stack.enter_context(patch.object(comparison, "validate_bank", new=AsyncMock(return_value={})))

    async def test_manual_pool_covers_every_step_without_inventing_sources(self):
        bank = [question(n) for n in range(1, 61)]
        original = copy.deepcopy(bank)
        with ExitStack() as stack:
            self.setup_bank(stack, bank)
            allocation = await repo.family_bank_allocation(assessment=ASSESSMENT, version=DRAFT, conn=connection())
        self.assertEqual(allocation["invalid_sources"], [])
        self.assertEqual(allocation["manual_pool"], {"drafted": 60, "approved": 60})
        self.assertEqual([s["manual_approved"] for s in allocation["shares"]], [30, 30])
        self.assertEqual([s["missing"] for s in allocation["shares"]], [0, 0])
        self.assertEqual(bank, original)

    async def test_published_manual_pool_uses_review_courses_even_without_lessons(self):
        published = {**DRAFT, "published_at": "2026-11-16", "lesson_ids": []}
        frozen = {"state": "published", "original_version_id": DRAFT["id"], "snapshot": {"courses": [
            {"id": step["id"], "title": step["title"], "position": n}
            for n, step in enumerate(STEPS, start=1)
        ]}}
        with ExitStack() as stack:
            self.setup_bank(stack, [question(n) for n in range(1, 61)])
            stack.enter_context(patch.object(repo, "list_lessons_by_ids", new=AsyncMock(return_value=[])))
            current = stack.enter_context(patch.object(repo, "list_family_premium_courses", new=AsyncMock(side_effect=AssertionError("must use frozen courses"))))
            stack.enter_context(patch("app.repositories.assessment_reviews.head", new=AsyncMock(return_value=frozen)))
            allocation = await repo.family_bank_allocation(assessment=ASSESSMENT, version=published, conn=connection())
            self.assertEqual([share["course_id"] for share in allocation["shares"]], [s["id"] for s in STEPS])
            self.assertEqual([share["approved"] for share in allocation["shares"]], [30, 30])
            current.assert_not_awaited()
            stack.enter_context(patch.object(repo, "get_family_assessment", new=AsyncMock(return_value=ASSESSMENT)))
            stack.enter_context(patch.object(repo, "latest_published_version", new=AsyncMock(return_value=published)))
            last = await repo.resolve_family_last_course(course_family_id=ASSESSMENT["course_family_id"],
                steps=[*STEPS, {"id": uid(22), "title": "Nytt steg"}], conn=connection())
            self.assertEqual(last["id"], STEPS[-1]["id"])

    async def test_legacy_published_steps_keep_pinned_lesson_order(self):
        conn = connection()
        cursor = AsyncMock()
        cursor.fetchall.return_value = STEPS
        conn.cursor.return_value.__aenter__.return_value = cursor
        with patch("app.repositories.assessment_reviews.head", new=AsyncMock(return_value=None)):
            rows = await repo._published_family_steps(
                version={**DRAFT, "lesson_ids": [uid(11), uid(10)]}, lessons=LESSONS, conn=conn)
        self.assertEqual(cursor.execute.await_args.args[1][0], [uid(21), uid(20)])
        self.assertEqual(len(rows), 2)

    async def test_draft_and_approval_pool_coverage_are_independent_and_count_once(self):
        bank = [question(n, source={"lesson_id": uid(10), "block": 0}, approved=False) for n in range(1, 31)]
        bank += [question(n) for n in range(31, 61)]
        with ExitStack() as stack:
            self.setup_bank(stack, bank)
            allocation = await repo.family_bank_allocation(assessment=ASSESSMENT, version=DRAFT, conn=connection())
        self.assertEqual([s["need"] for s in allocation["shares"]], [0, 0])
        self.assertEqual([s["missing"] for s in allocation["shares"]], [0, 30])
        self.assertEqual([s["manual_drafted"] for s in allocation["shares"]], [0, 30])
        self.assertEqual([s["manual_approved"] for s in allocation["shares"]], [30, 0])

    async def test_malformed_sources_are_not_added_to_manual_pool(self):
        bank = [question(1), question(2, source={"lesson_id": uid(99), "block": 0}), question(3, source={"block": 0})]
        with ExitStack() as stack:
            self.setup_bank(stack, bank)
            allocation = await repo.family_bank_allocation(assessment=ASSESSMENT, version=DRAFT, conn=connection())
        self.assertEqual(allocation["manual_pool"]["drafted"], 1)
        self.assertEqual([q["question_id"] for q in allocation["invalid_sources"]], [bank[1]["id"], bank[2]["id"]])

    async def test_review_accepts_complete_approved_manual_bank(self):
        with ExitStack() as stack:
            self.setup_bank(stack, [question(n) for n in range(1, 61)])
            stack.enter_context(patch.object(review.credentials, "get_definition", new=AsyncMock(return_value={"title": "Diplom"})))
            stack.enter_context(patch("app.services.assessment_readiness_service.definition_refusals", return_value=[]))
            result = await review.readiness(assessment=ASSESSMENT, version=DRAFT, conn=connection())
        self.assertEqual(result.codes, [])

    async def test_manual_review_and_subtest_publication_do_not_require_lesson_material(self):
        for lesson_ids in ([], [uid(10)]):
            with self.subTest(lesson_ids=lesson_ids), ExitStack() as stack:
                self.setup_bank(stack, [question(n) for n in range(1, 61)])
                stack.enter_context(patch.object(repo, "compute_lesson_set", new=AsyncMock(return_value=lesson_ids)))
                stack.enter_context(patch.object(repo, "list_lessons_by_ids", new=AsyncMock(return_value=[])))
                empty = stack.enter_context(patch.object(repo, "list_empty_lessons", new=AsyncMock(return_value=lesson_ids)))
                stack.enter_context(patch.object(review.credentials, "get_definition", new=AsyncMock(return_value={"title": "Diplom"})))
                stack.enter_context(patch("app.services.assessment_readiness_service.definition_refusals", return_value=[]))
                readiness = await review.readiness(assessment=ASSESSMENT, version=DRAFT, conn=connection())
                self.assertEqual(readiness.codes, [])
                course = {**ASSESSMENT, "scope": "course", "served_question_count": 5}
                stack.enter_context(patch.object(repo, "get_assessment", new=AsyncMock(return_value=course)))
                self.assertEqual(await repo.publication_refusals(assessment_id=course["id"], conn=connection()), [])
                empty.assert_not_awaited()

    async def test_publication_has_no_manual_source_or_step_refusal(self):
        with ExitStack() as stack:
            self.setup_bank(stack, [question(n) for n in range(1, 61)])
            stack.enter_context(patch("app.services.diploma_requirements.require_published_requirements", new=AsyncMock()))
            stack.enter_context(patch.object(repo.credentials_repo, "get_definition", new=AsyncMock(return_value=None)))
            stack.enter_context(patch("app.services.assessment_readiness_service.definition_refusals", return_value=[]))
            stack.enter_context(patch.object(repo, "list_published_aveli_conduct_questions", new=AsyncMock(return_value=[])))
            stack.enter_context(patch("app.services.credential_conduct_service.current_approved_version", return_value=1))
            with patch.object(repo, "get_draft_version", new=AsyncMock(return_value={**DRAFT, "operator_approved_by": None})):
                reasons = await repo.publication_refusals(assessment_id=ASSESSMENT["id"], conn=connection())
        self.assertEqual(set(reasons), {repo.PUBLICATION_REFUSAL_OPERATOR_APPROVAL, repo.PUBLICATION_REFUSAL_AVELI_PART_MISSING})


class ManualLearnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_submit_and_result_reread_grade_manual_questions_without_source_lookup(self):
        bank = [question(n) for n in range(1, 6)]
        keys = {q["id"]: [0] for q in bank}
        version = {**DRAFT, "published_at": "2026-11-16", "lesson_ids": [],
                   "question_bank_hash": repo._question_bank_hash(bank, keys)}
        assessment = {**ASSESSMENT, "scope": "course", "course_id": uid(20), "served_question_count": 5}
        answers = {q["id"]: [1] for q in bank}
        opened = {"id": uid(70), "user_id": uid(80), "version_id": DRAFT["id"],
                  "served_question_ids": list(keys), "submitted_at": None, "question_count": 5}
        submitted = {**opened, "submitted_at": "2026-11-16", "correct_count": 0,
                     "passed": False, "answers": answers}
        conn = connection()
        with ExitStack() as stack:
            for name, value in {
                "get_version": version, "get_assessment": assessment, "list_version_questions": bank,
                "get_answer_keys": keys, "get_questions_by_ids": bank, "get_aveli_questions_by_ids": [],
            }.items():
                stack.enter_context(patch.object(repo, name, new=AsyncMock(return_value=value)))
            get_attempt = stack.enter_context(patch.object(attempts.attempts_repo, "get_attempt", new=AsyncMock(return_value=opened)))
            save = stack.enter_context(patch.object(attempts.attempts_repo, "submit_attempt", new=AsyncMock(return_value=submitted)))
            stack.enter_context(patch.object(attempts, "_require_active_reader", new=AsyncMock()))
            read_source = stack.enter_context(patch.object(repo, "list_operator_source_lessons", new=AsyncMock()))
            first = await attempts.submit(user_id=uid(80), attempt_id=opened["id"], answers=answers, conn=conn)
            get_attempt.return_value = submitted
            again = await attempts.read_result(user_id=uid(80), attempt_id=opened["id"], conn=conn)
            self.assertEqual(again, first)
            self.assertFalse(again["passed"])
            self.assertEqual(again["correct_count"], 0)
            for result in (first, again):
                payload = await surface.result_payload(result, assessment=assessment)
                self.assertEqual([item["presentation"]["label"] for item in payload["wrong_positions"]],
                                 [f"Fråga {n}" for n in range(1, 6)])
                self.assertEqual(payload["wrong_positions"][0]["explanation"], bank[0]["explanation"])
            read_source.assert_not_awaited()
            save.assert_awaited_once()

    async def test_immutable_manual_bank_snapshot_is_usable_but_hash_and_approval_still_matter(self):
        bank = [question()]
        keys = {bank[0]["id"]: [0]}
        version = {**DRAFT, "published_at": "2026-11-16", "lesson_ids": [],
                   "question_bank_hash": repo._question_bank_hash(bank, keys)}
        with patch.object(repo, "list_version_questions", new=AsyncMock(return_value=bank)), patch.object(
            repo, "get_answer_keys", new=AsyncMock(return_value=keys),
        ):
            rows, actual_keys = await attempts._teacher_snapshot(
                assessment=ASSESSMENT, version=version, conn=connection(), operation="start")
            self.assertEqual(rows[0]["source_block_ref"], {})
            self.assertEqual(actual_keys[bank[0]["id"]], [0])
            for changed in ({**version, "question_bank_hash": "wrong"},):
                with self.assertRaises(attempts.AssessmentAttemptRefusedError):
                    await attempts._teacher_snapshot(assessment=ASSESSMENT, version=changed, conn=connection(), operation="start")
            bank[0]["approved_by"] = None
            with self.assertRaises(attempts.AssessmentAttemptRefusedError):
                await attempts._teacher_snapshot(assessment=ASSESSMENT, version=version, conn=connection(), operation="result")

    async def test_wrong_manual_answer_has_explanation_and_no_lesson_lookup(self):
        item = question()
        attempt = {"id": uid(70), "served_question_ids": [item["id"]], "submitted_at": "2026-11-16",
                   "correct_count": 0, "question_count": 1, "passed": False}
        machine = attempts._subtest_result(attempt=attempt, wrong_ids=[item["id"]], questions={item["id"]: item})
        with patch.object(repo, "list_operator_source_lessons", new=AsyncMock()) as read:
            payload = await surface.result_payload(machine, assessment={"scope": "course", "course_id": uid(20)})
        read.assert_not_awaited()
        wrong = payload["wrong_positions"][0]
        self.assertEqual(wrong["presentation"]["label"], "Fråga 1")
        self.assertEqual(wrong["explanation"], item["explanation"])
        self.assertIsNone(wrong["lesson_id"])
        self.assertEqual(wrong["source_block_ref"], {})
        self.assertNotIn("correct", wrong)


if __name__ == "__main__":
    unittest.main()
