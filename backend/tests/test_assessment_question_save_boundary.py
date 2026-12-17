"""Question writes report deferred database refusal only after rollback.

These tests keep the real question repository and route error mapping, replacing
the database transport. Real PostgreSQL deferred checks have a separate helper.
"""

from contextlib import ExitStack
from types import SimpleNamespace
import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from psycopg.errors import CheckViolation, OperationalError
from pydantic import ValidationError

from app import schemas
from app.repositories import assessments as repo
from app.routes import studio_assessments as routes
from app.services import assessment_diploma_comparison_service as comparison
from app.services.text_catalog_service import TextCatalogError
from tests.test_assessment_manual_questions import ASSESSMENT, DRAFT, api_question, connection, question, uid


class DeferredViolation(CheckViolation):
    def __init__(self, primary, constraint=None):
        super().__init__(primary)
        self._diagnostic = SimpleNamespace(message_primary=primary, constraint_name=constraint)

    @property
    def diag(self):
        return self._diagnostic


class OwnedConnection:
    def __init__(self, conn):
        self.conn = conn
        self.rolled_back = False

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, exc_type, exc, traceback):
        self.rolled_back = exc is not None
        return False


class QuestionSaveBoundaryTests(unittest.IsolatedAsyncioTestCase):
    def arrange(self, stack, failure):
        conn = connection()
        conn.commit = AsyncMock(side_effect=failure)
        cursor = AsyncMock()
        cursor.fetchone.return_value = question(approved=False)
        conn.cursor.return_value.__aenter__.return_value = cursor
        owned = OwnedConnection(conn)
        pool = MagicMock()
        pool.connection.return_value = owned
        stack.enter_context(patch.object(repo, "pool", pool))
        stack.enter_context(patch.object(repo, "lock_draft_authoring", new=AsyncMock(return_value=(ASSESSMENT, DRAFT))))
        stack.enter_context(patch.object(repo, "_invalidate_draft_approval", new=AsyncMock()))
        stack.enter_context(patch.object(comparison, "validate_bank", new=AsyncMock(return_value={})))
        return conn, owned

    async def write(self, bulk):
        data = {**api_question(), "authored_by_authority": "teacher", "source": {}}
        if bulk:
            return await repo.upsert_draft_questions(version_id=DRAFT["id"], questions=[data])
        return await repo.upsert_draft_question(version_id=DRAFT["id"], **data)

    async def test_source_and_integrity_commit_refusals_are_mapped_after_rollback(self):
        for bulk in (False, True):
            for primary in ("assessment_source_invalid", "assessment_integrity_invalid"):
                with self.subTest(bulk=bulk, primary=primary), ExitStack() as stack:
                    conn, owned = self.arrange(stack, DeferredViolation(primary))
                    with self.assertRaises(repo.AssessmentQuestionSaveUnavailableError):
                        await self.write(bulk)
                    self.assertTrue(owned.rolled_back)
                    conn.commit.assert_awaited_once()

    async def test_deferred_position_conflict_keeps_its_structured_reason(self):
        with ExitStack() as stack:
            _, owned = self.arrange(stack, DeferredViolation("duplicate position", "assessment_questions_version_position_key"))
            with self.assertRaises(repo.AssessmentQuestionPositionConflictError):
                await self.write(True)
            self.assertTrue(owned.rolled_back)

    async def test_unrecognized_commit_failure_stays_uncertain(self):
        failure = OperationalError("connection lost during commit")
        with ExitStack() as stack:
            _, owned = self.arrange(stack, failure)
            with self.assertRaises(OperationalError) as caught:
                await self.write(False)
            self.assertIs(caught.exception, failure)
            self.assertTrue(owned.rolled_back)

    async def test_route_returns_known_refusal_and_does_not_read_success_projection(self):
        with ExitStack() as stack:
            _, owned = self.arrange(stack, DeferredViolation("assessment_source_invalid"))
            stack.enter_context(patch.object(routes.assessment_lighting, "ASSESSMENT_SURFACES_LIT", True))
            stack.enter_context(patch.object(routes, "_assessment_for_teacher_or_404", new=AsyncMock(return_value=ASSESSMENT)))
            stack.enter_context(patch.object(routes, "_draft_or_409", new=AsyncMock(return_value=DRAFT)))
            projection = stack.enter_context(patch.object(routes.presentation, "draft_payload", new=AsyncMock()))
            with self.assertRaises(HTTPException) as caught:
                await routes.put_draft_questions(ASSESSMENT["id"], schemas.StudioDraftQuestionsPut(questions=[api_question()]), {"id": uid(90)})
            self.assertEqual(caught.exception.status_code, 409)
            self.assertEqual(caught.exception.detail["code"], "question_save_unavailable")
            self.assertNotIn("field", caught.exception.detail.get("facts", {}))
            self.assertTrue(owned.rolled_back)
            projection.assert_not_awaited()


class CreationReplayTests(unittest.IsolatedAsyncioTestCase):
    def arrange(self, stack, row):
        conn = connection()
        stack.enter_context(patch.object(repo, "lock_draft_authoring", new=AsyncMock(return_value=(ASSESSMENT, DRAFT))))
        stack.enter_context(patch.object(repo, "get_question", new=AsyncMock(return_value=row)))
        keys = stack.enter_context(patch.object(repo, "get_answer_keys", new=AsyncMock(return_value={row["id"]: [0]})))
        invalidate = stack.enter_context(patch.object(repo, "_invalidate_draft_approval", new=AsyncMock()))
        compare = stack.enter_context(patch.object(comparison, "validate_bank", new=AsyncMock(return_value={})))
        return conn, keys, invalidate, compare

    def data(self):
        return {**api_question(), "creation_id": question()["id"], "authored_by_authority": "teacher",
                "source": {"authored_by": uid(90)}}

    async def test_identical_replay_preserves_existing_approval_and_does_not_write(self):
        for bulk in (False, True):
            with self.subTest(bulk=bulk), ExitStack() as stack:
                row = question()
                conn, _, invalidate, _ = self.arrange(stack, row)
                if bulk:
                    saved = (await repo.upsert_draft_questions(version_id=DRAFT["id"], questions=[self.data()], conn=conn))[0]
                else:
                    saved = await repo.upsert_draft_question(version_id=DRAFT["id"], **self.data(), conn=conn)
                self.assertEqual(saved["id"], row["id"])
                self.assertEqual(saved["approved_at"], row["approved_at"])
                self.assertEqual(saved["approved_by"], row["approved_by"])
                self.assertNotIn("correct", saved)
                conn.cursor.assert_not_called()
                invalidate.assert_not_awaited()

    async def test_changed_content_key_or_version_cannot_reuse_creation_identity(self):
        for change in ({"prompt": "Changed"}, {"correct": [1]}, {"position": 2}, {"version_id": uid(44)}):
            with self.subTest(change=change), ExitStack() as stack:
                conn, _, invalidate, compare = self.arrange(stack, question())
                request = {"version_id": DRAFT["id"], **self.data(), **change}
                with self.assertRaises(repo.AssessmentQuestionCreationConflictError):
                    await repo.upsert_draft_question(**request, conn=conn)
                conn.cursor.assert_not_called()
                invalidate.assert_not_awaited()
                compare.assert_not_awaited()

    async def test_first_write_uses_client_creation_identity(self):
        with ExitStack() as stack:
            conn, _, invalidate, _ = self.arrange(stack, question(approved=False))
            stack.enter_context(patch.object(repo, "get_question", new=AsyncMock(return_value=None)))
            cursor = AsyncMock()
            cursor.fetchone.return_value = question(approved=False)
            conn.cursor.return_value.__aenter__.return_value = cursor
            saved = await repo.upsert_draft_question(version_id=DRAFT["id"], **self.data(), conn=conn)
            self.assertEqual(cursor.execute.await_args_list[0].args[1][0], self.data()["creation_id"])
            self.assertEqual(saved["id"], self.data()["creation_id"])
            invalidate.assert_awaited_once()

    def test_create_and_edit_identities_are_mutually_exclusive_in_schema(self):
        with self.assertRaises(ValidationError):
            schemas.StudioDraftQuestionItem.model_validate({**api_question(), "id": uid(1), "creation_id": uid(2)})


class EditRevisionTests(unittest.IsolatedAsyncioTestCase):
    def arrange(self, stack, row):
        conn = connection()
        stack.enter_context(patch.object(repo, "lock_draft_authoring", new=AsyncMock(return_value=(ASSESSMENT, DRAFT))))
        stack.enter_context(patch.object(repo, "get_question", new=AsyncMock(return_value=row)))
        stack.enter_context(patch.object(repo, "get_answer_keys", new=AsyncMock(return_value={row["id"]: [0]})))
        invalidate = stack.enter_context(patch.object(repo, "_invalidate_draft_approval", new=AsyncMock()))
        compare = stack.enter_context(patch.object(comparison, "validate_bank", new=AsyncMock(return_value={})))
        return conn, invalidate, compare

    def data(self, **changes):
        return {**api_question(), "question_id": question()["id"], "authored_by_authority": "teacher",
                "source": {"authored_by": uid(90)}, **changes}

    def test_revision_binds_identity_content_and_key_but_not_approval(self):
        original = question()
        revision = repo.question_editor_revision(original, [0])
        self.assertRegex(revision, r"^[0-9a-f]{64}$")
        self.assertEqual(revision, repo.question_editor_revision(question(approved=False), [0]))
        for change in ({"id": uid(999)}, {"version_id": uid(999)}, {"prompt": "Other"}, {"source": {}}):
            with self.subTest(change=change):
                self.assertNotEqual(revision, repo.question_editor_revision({**original, **change}, [0]))
        self.assertNotEqual(revision, repo.question_editor_revision(original, [1]))

    async def test_delayed_old_edit_cannot_overwrite_a_later_edit(self):
        initial = question()
        revision = repo.question_editor_revision(initial, [0])
        later = question(prompt="Later edit B", approved=False)
        with ExitStack() as stack:
            conn, invalidate, compare = self.arrange(stack, later)
            with self.assertRaises(repo.AssessmentQuestionChangedError):
                await repo.upsert_draft_question(version_id=DRAFT["id"],
                    **self.data(prompt="Delayed edit A", expected_revision=revision), conn=conn)
            conn.cursor.assert_not_called()
            invalidate.assert_not_awaited()
            compare.assert_not_awaited()
            self.assertEqual(later["prompt"], "Later edit B")

    async def test_stale_same_payload_replay_preserves_approval_without_writing(self):
        revision = repo.question_editor_revision(question(), [0])
        stored = question(prompt="Saved edit B")
        with ExitStack() as stack:
            conn, invalidate, compare = self.arrange(stack, stored)
            saved = await repo.upsert_draft_question(version_id=DRAFT["id"],
                **self.data(prompt=stored["prompt"], expected_revision=revision), conn=conn)
            self.assertEqual(saved["approved_at"], stored["approved_at"])
            self.assertEqual(saved["approved_by"], stored["approved_by"])
            conn.cursor.assert_not_called()
            invalidate.assert_not_awaited()
            compare.assert_not_awaited()

    async def test_matching_revision_permits_write_and_invalidates_approval(self):
        original = question()
        changed = question(prompt="New edit", approved=False)
        with ExitStack() as stack:
            conn, invalidate, compare = self.arrange(stack, original)
            cursor = AsyncMock()
            cursor.fetchone.return_value = changed
            conn.cursor.return_value.__aenter__.return_value = cursor
            saved = await repo.upsert_draft_question(version_id=DRAFT["id"],
                **self.data(prompt=changed["prompt"], expected_revision=repo.question_editor_revision(original, [0])), conn=conn)
            self.assertEqual(saved["prompt"], changed["prompt"])
            self.assertIsNone(saved["approved_at"])
            self.assertIn("update app.assessment_questions", cursor.execute.await_args_list[0].args[0])
            invalidate.assert_awaited_once()
            compare.assert_awaited_once()

    def test_schema_accepts_only_lowercase_sha256_revision(self):
        for value in ("", "r0", "A" * 64, "0" * 63, 123):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                schemas.StudioQuestionEdit(**api_question(), expected_revision=value)
        self.assertEqual(schemas.StudioQuestionEdit(**api_question(), expected_revision="a" * 64).expected_revision, "a" * 64)


class SaveReceiptTests(unittest.IsolatedAsyncioTestCase):
    def arrange(self, stack):
        stack.enter_context(patch.object(routes.assessment_lighting, "ASSESSMENT_SURFACES_LIT", True))
        stack.enter_context(patch.object(routes, "_assessment_for_teacher_or_404", new=AsyncMock(return_value=ASSESSMENT)))
        stack.enter_context(patch.object(routes, "_draft_or_409", new=AsyncMock(return_value=DRAFT)))
        write = stack.enter_context(patch.object(repo, "upsert_draft_questions", new=AsyncMock(return_value=[question(approved=False)])))
        bank = stack.enter_context(patch.object(routes, "_bank_with_keys", new=AsyncMock(side_effect=AssertionError("post-commit bank read"))))
        projection = stack.enter_context(patch.object(routes.presentation, "draft_payload", new=AsyncMock(side_effect=TextCatalogError("post-commit projection failure"))))
        return write, bank, projection

    async def test_saved_questions_receipt_survives_unavailable_bank_projection(self):
        with ExitStack() as stack:
            write, bank, projection = self.arrange(stack)
            payload = schemas.StudioDraftQuestionsPut(questions=[{**api_question(), "creation_id": question()["id"]}], expected_version_id=DRAFT["id"])
            response = await routes.put_draft_questions(ASSESSMENT["id"], payload, {"id": uid(90)}, response_mode="saved_questions")
            body = json.loads(response.body)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(body["version"]["id"], DRAFT["id"])
            self.assertEqual(body["questions"][0]["id"], question()["id"])
            self.assertEqual(body["questions"][0]["correct"], [0])
            self.assertEqual(body["questions"][0]["editor_revision"], repo.question_editor_revision(question(approved=False), [0]))
            self.assertEqual(body["presentation"]["status"], "Frågan är sparad.")
            self.assertNotIn("publication_refusals", body)
            self.assertNotIn("review", body)
            write.assert_awaited_once()
            bank.assert_not_awaited()
            projection.assert_not_awaited()

    async def test_expected_version_refuses_before_write_when_draft_was_replaced(self):
        with ExitStack() as stack:
            write, bank, projection = self.arrange(stack)
            payload = schemas.StudioDraftQuestionsPut(questions=[api_question()], expected_version_id=uid(44))
            with self.assertRaises(HTTPException) as caught:
                await routes.put_draft_questions(ASSESSMENT["id"], payload, {"id": uid(90)}, response_mode="saved_questions")
            self.assertEqual(caught.exception.detail["code"], "draft_changed")
            write.assert_not_awaited()
            bank.assert_not_awaited()
            projection.assert_not_awaited()

    async def test_edit_ack_uses_validated_write_without_postcommit_database_reads(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(routes.assessment_lighting, "ASSESSMENT_SURFACES_LIT", True))
            stack.enter_context(patch.object(routes, "_question_for_teacher_or_404", new=AsyncMock(return_value=(question(), DRAFT))))
            write = stack.enter_context(patch.object(repo, "upsert_draft_question", new=AsyncMock(return_value=question(approved=False))))
            keys = stack.enter_context(patch.object(repo, "get_answer_keys", new=AsyncMock(side_effect=AssertionError("postcommit keys"))))
            projection = stack.enter_context(patch.object(routes.presentation, "question_with_comparison", new=AsyncMock(side_effect=TextCatalogError("postcommit projection"))))
            expected = repo.question_editor_revision(question(), [0])
            response = await routes.edit_draft_question(ASSESSMENT["id"], question()["id"],
                schemas.StudioQuestionEdit(**api_question(), expected_revision=expected), {"id": uid(90)})
            body = json.loads(response.body)
            self.assertEqual(body["correct"], [0])
            self.assertEqual(body["editor_revision"], repo.question_editor_revision(question(approved=False), [0]))
            self.assertEqual(body["presentation"]["status"], "Frågan är sparad.")
            self.assertEqual(write.await_args.kwargs["expected_revision"], expected)
            keys.assert_not_awaited()
            projection.assert_not_awaited()


class AuthoringReadTests(unittest.IsolatedAsyncioTestCase):
    def arrange(self, stack, *, owner=None, head=None):
        conn = connection()
        pool = MagicMock()
        pool.connection.return_value.__aenter__.return_value = conn
        stack.enter_context(patch.object(routes, "pool", pool))
        stack.enter_context(patch.object(routes.assessment_lighting, "ASSESSMENT_SURFACES_LIT", True))
        stack.enter_context(patch.object(repo, "get_assessment", new=AsyncMock(return_value=ASSESSMENT)))
        stack.enter_context(patch.object(repo, "get_course_family", new=AsyncMock(return_value={"teacher_id": owner or uid(90)})))
        stack.enter_context(patch.object(repo, "get_draft_version", new=AsyncMock(return_value=DRAFT)))
        rows = stack.enter_context(patch.object(repo, "list_version_questions", new=AsyncMock(return_value=[question()])))
        stack.enter_context(patch.object(repo, "get_answer_keys", new=AsyncMock(return_value={question()["id"]: [0]})))
        stack.enter_context(patch("app.repositories.assessment_reviews.head", new=AsyncMock(return_value=head)))
        projection = stack.enter_context(patch.object(routes.presentation, "draft_payload", new=AsyncMock(side_effect=AssertionError("full projection must not run"))))
        return conn, rows, projection

    async def test_authoring_read_is_a_consistent_whole_bank_without_full_projection(self):
        with ExitStack() as stack:
            conn, rows, projection = self.arrange(stack)
            response = await routes.read_draft_questions(ASSESSMENT["id"], {"id": uid(90)}, response_mode="authoring")
            body = json.loads(response.body)
            self.assertEqual(body["version"]["id"], DRAFT["id"])
            self.assertEqual(body["questions"][0]["correct"], [0])
            self.assertEqual(body["questions"][0]["editor_revision"], repo.question_editor_revision(question(), [0]))
            self.assertTrue(body["editable"])
            self.assertNotIn("presentation", body)
            conn.execute.assert_awaited_once_with("set transaction isolation level repeatable read, read only")
            rows.assert_awaited_once_with(version_id=DRAFT["id"], conn=conn)
            projection.assert_not_awaited()

    async def test_authoring_read_exposes_actual_review_lock(self):
        for state in ("requested", "approved", "published"):
            with self.subTest(state=state), ExitStack() as stack:
                self.arrange(stack, head={"state": state})
                response = await routes.read_draft_questions(ASSESSMENT["id"], {"id": uid(90)}, response_mode="authoring")
                self.assertFalse(json.loads(response.body)["editable"])

    async def test_authoring_read_checks_owner_before_reading_private_bank(self):
        with ExitStack() as stack:
            _, rows, projection = self.arrange(stack, owner=uid(91))
            with self.assertRaises(HTTPException) as caught:
                await routes.read_draft_questions(ASSESSMENT["id"], {"id": uid(90)}, response_mode="authoring")
            self.assertEqual(caught.exception.status_code, 403)
            rows.assert_not_awaited()
            projection.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
