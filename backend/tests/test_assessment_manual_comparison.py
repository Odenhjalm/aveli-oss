
from __future__ import annotations

import json
import unittest
from contextlib import asynccontextmanager

from app.repositories import assessments as repo
from app.services import assessment_diploma_comparison_service as comparison
from app.services import studio_assessment_presentation_service as studio


FAMILY = "10000000-0000-0000-0000-000000000001"
COURSE = "000000-0000-0000-0000-000000000001"
OTHER_COURSE = "000000-0000-0000-0000-000000000002"
LESSON = "30000000-0000-0000-0000-000000000001"
OTHER_LESSON = "30000000-0000-0000-0000-000000000002"
ASSESSMENT = {"scope": "family", "course_family_id": FAMILY}


def row(question_id="subtest-question", *, source=None, **extra):
    return {
        "assessment_id": "subtest", "scope": "course", "course_id": COURSE,
        "lesson_id": None, "status": "draft", "version_id": "subtest-version", "version": 1,
        "published": False, "retired": False, "question_id": question_id, "position": 1,
        "prompt": "Vad är rätt?", "source_block_ref": source if source is not None else {},
        **extra,
    }


def candidate(*, source=None, **extra):
    return {"id": "diploma-question", "prompt": "  VAD\tär rätt? ",
            "source_block_ref": source if source is not None else {}, **extra}


class Connection:
    """Rows at the query boundary; no database or external configuration is used."""

    def __init__(self, rows=(), *, lesson_exists=True):
        self.rows = list(rows)
        self.lesson_exists = lesson_exists
        self.calls = []

    @asynccontextmanager
    async def cursor(self, **kwargs):
        yield self

    async def execute(self, query, params):
        self.calls.append((query, params))

    async def fetchone(self):
        return {"course_id": COURSE} if self.lesson_exists else None

    async def fetchall(self):
        return self.rows


class ManualComparisonTests(unittest.IsolatedAsyncioTestCase):
    async def test_source_free_diploma_rejects_copied_sourced_or_source_free_subtests(self):
        for source in ({}, {"lesson_id": LESSON, "block": 0},
                       {"lesson_id": OTHER_LESSON, "block": 0}):
            with self.subTest(source=source):
                conn = Connection([row(source=source, course_id=OTHER_COURSE)])
                with self.assertRaises(comparison.DiplomaDuplicateSubtestError) as refused:
                    await comparison.validate_bank(assessment=ASSESSMENT, questions=[candidate()], conn=conn)
                self.assertEqual(refused.exception.question_ids, ("diploma-question",))
                self.assertEqual(refused.exception.comparison_question_ids, ("subtest-question",))
                self.assertEqual(str(refused.exception), "diploma_duplicate_subtest")
                self.assertEqual(conn.calls[0][1], (FAMILY, None, None))

    async def test_sourced_diploma_also_rejects_source_free_subtests_in_its_step(self):
        conn = Connection([row(scope="lesson", lesson_id=OTHER_LESSON)])
        with self.assertRaises(comparison.DiplomaDuplicateSubtestError):
            await comparison.validate_bank(
                assessment=ASSESSMENT,
                questions=[candidate(source={"lesson_id": LESSON, "block": 0})], conn=conn,
            )
        self.assertEqual(conn.calls[0][1], (LESSON, FAMILY))
        self.assertEqual(conn.calls[1][1], (FAMILY, COURSE, COURSE))

    async def test_sourced_comparison_keeps_lesson_boundary_for_sourced_questions(self):
        conn = Connection([
            row("same-lesson", source={"lesson_id": LESSON, "block": 0}),
            row("other-lesson", source={"lesson_id": OTHER_LESSON, "block": 0}),
            row("source-free"),
        ])
        found = await comparison.context_for_lesson(assessment=ASSESSMENT, lesson_id=LESSON, conn=conn)
        self.assertEqual([q.question_id for q in found.questions], ["same-lesson", "source-free"])
        self.assertEqual([q.source_lesson_id for q in found.questions], [LESSON, None])

    async def test_family_query_keeps_family_eligibility_and_latest_publication_boundaries(self):
        conn = Connection()
        await comparison.context_for_family(assessment=ASSESSMENT, conn=conn)
        sql, params = conn.calls[0]
        self.assertEqual(params, (FAMILY, None, None))
        self.assertIn("a.course_family_id=%s::uuid", sql)
        self.assertIn("c.course_group_id=a.course_family_id", sql)
        self.assertIn("c.visibility='public'", sql)
        self.assertIn("c.required_enrollment_source='purchase'", sql)
        self.assertIn("a.status<>'retired'", sql)
        self.assertIn("not l.retired", sql)
        self.assertIn("order by p.version desc,p.id desc limit 1", sql)
        self.assertNotIn("assessment_answer_keys", sql)

    async def test_source_free_context_has_no_fabricated_source_and_leaks_no_keys(self):
        found = await comparison.context_for_family(
            assessment=ASSESSMENT,
            conn=Connection([row(correct=[2], options=["a", "b", "c", "d"], explanation="Privat förklaring")]),
        )
        self.assertIsNone(found.lesson_id)
        self.assertIsNone(found.course_id)
        self.assertIsNone(found.questions[0].source_lesson_id)
        payload = found.provider_payload()
        self.assertEqual(set(payload["questions"][0]), {
            "assessment_id", "version_id", "version", "question_id", "source_lesson_id", "prompt",
        })
        self.assertNotIn("correct", json.dumps(payload))
        self.assertNotIn("Privat förklaring", json.dumps(payload))
        self.assertNotIn("Vad är rätt?", json.dumps(found.provenance()))

    async def test_invalid_ref_cannot_borrow_common_context_in_presentation(self):
        valid = candidate()
        malformed = candidate(id="malformed", source={"lesson_id": "not-a-lesson"})
        contexts = await comparison.contexts_for_questions(
            assessment=ASSESSMENT, questions=[valid, malformed], conn=Connection([row()]),
        )
        self.assertIsNotNone(comparison.question_context(valid, contexts))
        for source in (None, {"lesson_id": "not-a-lesson"}, {"block": 0}):
            with self.subTest(source=source):
                self.assertIsNone(comparison.question_context({"source_block_ref": source}, contexts))
        self.assertEqual(studio.duplicate_targets([valid, malformed], contexts), ["diploma-question"])

    async def test_malformed_ref_still_refuses_strict_validation_alongside_empty_ref(self):
        for source in (None, {"lesson_id": "bad"}, {"block": 0}):
            with self.subTest(source=source):
                with self.assertRaises(repo.AssessmentQuestionInvalidError):
                    await comparison.validate_bank(
                        assessment=ASSESSMENT,
                        questions=[candidate(), {**candidate(), "source_block_ref": source}],
                        conn=Connection([row()]),
                    )

    async def test_common_context_read_is_shared_and_real_lesson_alias_is_canonical(self):
        alias = "urn:uuid:" + LESSON
        conn = Connection([])
        contexts = await comparison.contexts_for_questions(
            assessment=ASSESSMENT,
            questions=[candidate(), candidate(id="second"), candidate(source={"lesson_id": alias, "block": 0})],
            conn=conn, strict=True,
        )
        self.assertEqual(set(contexts), {None, LESSON})
        self.assertEqual(len(conn.calls), 3)
        self.assertIs(comparison.question_context(candidate(source={"lesson_id": alias}), contexts), contexts[LESSON])

    async def test_empty_versions_and_retirement_are_bound_without_reviving_old_questions(self):
        empty = await comparison.context_for_family(assessment=ASSESSMENT, conn=Connection())
        draft = await comparison.context_for_family(
            assessment=ASSESSMENT, conn=Connection([row(question_id=None)]),
        )
        retired = await comparison.context_for_family(
            assessment=ASSESSMENT, conn=Connection([row(published=True, retired=True, version=2)]),
        )
        self.assertFalse(draft.has_comparisons)
        self.assertFalse(retired.has_comparisons)
        self.assertEqual(len(draft.versions), 1)
        self.assertTrue(retired.versions[0].retired)
        self.assertEqual(retired.versions[0].version, 2)
        self.assertNotEqual(empty.revision, draft.revision)
        self.assertNotEqual(draft.revision, retired.revision)

    async def test_prompt_source_and_version_changes_invalidate_common_revision(self):
        initial = await comparison.context_for_family(assessment=ASSESSMENT, conn=Connection([row()]))
        for change in ({"prompt": "Ändrad formulering?"},
                       {"source_block_ref": {"lesson_id": LESSON, "block": 0}},
                       {"version_id": "next-version", "version": 2},
                       {"published": True}):
            with self.subTest(change=change):
                current = await comparison.context_for_family(assessment=ASSESSMENT, conn=Connection([row(**change)]))
                with self.assertRaises(comparison.ComparisonChangedError):
                    comparison.assert_revision(current, initial.revision)
        keys_only = await comparison.context_for_family(
            assessment=ASSESSMENT, conn=Connection([row(correct=[3], approved_by="teacher", approved_at="now")]),
        )
        comparison.assert_revision(keys_only, initial.revision)

    async def test_source_free_comparison_changes_invalidate_lesson_generation_revision(self):
        initial = await comparison.context_for_lesson(
            assessment=ASSESSMENT, lesson_id=LESSON, conn=Connection([row()]),
        )
        changed = await comparison.context_for_lesson(
            assessment=ASSESSMENT, lesson_id=LESSON, conn=Connection([row(prompt="Ändrat manuellt delprov?")]),
        )
        with self.assertRaises(comparison.ComparisonChangedError):
            comparison.assert_revision(changed, initial.revision)

    async def test_unknown_lesson_still_refuses_before_reading_comparisons(self):
        conn = Connection([row()], lesson_exists=False)
        with self.assertRaises(repo.AssessmentQuestionInvalidError):
            await comparison.context_for_lesson(assessment=ASSESSMENT, lesson_id=LESSON, conn=conn)
        self.assertEqual(len(conn.calls), 1)


if __name__ == "__main__":
    unittest.main()
