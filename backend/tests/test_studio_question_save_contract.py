"""Actual route responses consumed by the Flutter question-save transport test.

Persistence/ownership are isolated here. Schemas, route acknowledgement,
presentation, text bundles and JSON encoding are the real implementations.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import unittest
from contextlib import ExitStack, asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

from fastapi import HTTPException

from app import schemas
from app.repositories import assessment_reviews, assessments as repo
from app.routes import studio_assessments as routes
from app.services import assessment_review_service as review
from app.services import studio_assessment_presentation_service as presentation


FIXTURE = Path(__file__).resolve().parents[2] / "frontend/test/features/studio/question_save_backend_fixture.json"
ASSESSMENT_ID = "10000000-0000-0000-0000-000000000001"
VERSION_ID = "000000-0000-0000-0000-000000000001"
QUESTION_ID = "30000000-0000-0000-0000-000000000001"
TEACHER_ID = "40000000-0000-0000-0000-000000000001"
FAMILY_ID = "50000000-0000-0000-0000-000000000001"


async def build_fixture():
    assessment = {"id": ASSESSMENT_ID, "course_family_id": FAMILY_ID, "scope": "family",
                  "served_question_count": 20, "status": "draft", "title": "Lärarens slutprov"}
    draft = {"id": VERSION_ID, "assessment_id": ASSESSMENT_ID, "version": 2, "published_at": None}
    current = {"id": TEACHER_ID}
    question_input = {
        "creation_id": QUESTION_ID, "position": 7, "kind": "single",
        "prompt": "  Vad betyder {närvaro}?\n", "options": ["Ett", "Två", "Tre", "Fyra"],
        "explanation": "", "source_block_ref": {}, "correct": [1],
    }
    create_request = {"expected_version_id": VERSION_ID, "questions": [question_input]}
    saved = {}

    def persist(question):
        saved.update({
            "id": UUID(QUESTION_ID), "version_id": UUID(VERSION_ID),
            **{field: question[field] for field in (
                "position", "kind", "prompt", "options", "explanation", "source_block_ref",
                "authored_by_authority", "source",
            )},
            "approved_by": None, "approved_at": None,
            "created_at": datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc),
        })
        saved["correct"] = question["correct"]
        return {key: value for key, value in saved.items() if key != "correct"}

    async def save_many(*, version_id, questions, **kwargs):
        if str(version_id) != VERSION_ID:
            raise AssertionError("Write lost the expected draft identity")
        return [persist(question) for question in questions]

    async def save_one(**question):
        if question.get("expected_revision") != edit_request["expected_revision"]:
            raise AssertionError("Edit lost its expected content revision")
        return persist(question)

    @asynccontextmanager
    async def transaction():
        yield

    conn = SimpleNamespace(execute=AsyncMock(), transaction=transaction)

    @asynccontextmanager
    async def connection():
        yield conn

    with ExitStack() as stack:
        stack.enter_context(patch.object(routes.assessment_lighting, "ASSESSMENT_SURFACES_LIT", True))
        stack.enter_context(patch.object(routes, "_assessment_for_teacher_or_404", new=AsyncMock(return_value=assessment)))
        stack.enter_context(patch.object(routes, "_draft_or_409", new=AsyncMock(return_value=draft)))
        stack.enter_context(patch.object(routes, "_question_for_teacher_or_404", new=AsyncMock(side_effect=lambda *args: (dict(saved), draft))))
        stack.enter_context(patch.object(repo, "upsert_draft_questions", new=save_many))
        stack.enter_context(patch.object(repo, "upsert_draft_question", new=save_one))
        stack.enter_context(patch.object(routes.pool, "connection", new=connection))
        stack.enter_context(patch.object(repo, "get_assessment", new=AsyncMock(return_value=assessment)))
        stack.enter_context(patch.object(repo, "get_draft_version", new=AsyncMock(return_value=draft)))
        stack.enter_context(patch.object(repo, "get_course_family", new=AsyncMock(return_value={"id": FAMILY_ID, "teacher_id": TEACHER_ID})))
        stack.enter_context(patch.object(repo, "list_version_questions", new=AsyncMock(side_effect=lambda **kwargs: [
            {key: value for key, value in saved.items() if key != "correct"},
        ])))
        stack.enter_context(patch.object(repo, "get_answer_keys", new=AsyncMock(side_effect=lambda **kwargs: {QUESTION_ID: saved["correct"]})))
        for target, method in ((repo, "compute_lesson_set"), (repo, "publication_refusals"),
                               (presentation, "comparison_contexts"), (presentation, "draft_payload"),
                               (review, "projection"), (review, "readiness")):
            stack.enter_context(patch.object(target, method, new=AsyncMock(side_effect=AssertionError(
                "Question acknowledgement/recovery must not depend on " + method,
            ))))
        head = stack.enter_context(patch.object(assessment_reviews, "head", new=AsyncMock(return_value=None)))

        created = await routes.put_draft_questions(
            ASSESSMENT_ID, schemas.StudioDraftQuestionsPut.model_validate(create_request), current,
            response_mode="saved_questions",
        )
        create_response = json.loads(created.body)
        read_response = json.loads((await routes.read_draft_questions(
            ASSESSMENT_ID, current, response_mode="authoring",
        )).body)
        head.return_value = {"state": "requested"}
        read_locked_response = json.loads((await routes.read_draft_questions(
            ASSESSMENT_ID, current, response_mode="authoring",
        )).body)
        head.return_value = None
        edit_request = {key: value for key, value in question_input.items() if key != "creation_id"}
        edit_request.update(prompt="  Lärarens första ändring?\n", explanation="  En egen förklaring.  ", correct=[2],
                            expected_revision=read_response["questions"][0]["editor_revision"])
        edited = await routes.edit_draft_question(
            ASSESSMENT_ID, QUESTION_ID, schemas.StudioQuestionEdit.model_validate(edit_request), current,
        )
        edit_response = json.loads(edited.body)
        with patch.object(repo, "upsert_draft_question", new=AsyncMock(side_effect=repo.AssessmentQuestionChangedError())):
            try:
                await routes.edit_draft_question(
                    ASSESSMENT_ID, QUESTION_ID, schemas.StudioQuestionEdit.model_validate(edit_request), current,
                )
            except HTTPException as exc:
                changed_refusal = {"status": exc.status_code, "body": {"detail": exc.detail}}
            else:
                raise AssertionError("A stale edit must not be acknowledged")

    # Shared, unchanged bundle bytes are stored once; the transport test puts
    # them back on each actual route body before exercising the repository.
    bundles = create_response.pop("text_bundles")
    for response in (read_response, read_locked_response, edit_response):
        if response.pop("text_bundles") != bundles:
            raise AssertionError("Question routes disagree on their text bundle")
    refusal = routes._conflict("question_invalid", field="source_block_ref", reason="invalid_reference")
    return {
        "assessment_id": ASSESSMENT_ID, "version_id": VERSION_ID, "question_id": QUESTION_ID,
        "create_request": create_request, "create_response": create_response,
        "read_response": read_response, "read_locked_response": read_locked_response,
        "edit_request": edit_request, "edit_response": edit_response,
        "changed_refusal": changed_refusal,
        "refusal": {"detail": refusal.detail}, "text_bundles": bundles,
    }


class QuestionSaveContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_flutter_fixture_matches_real_route_responses(self):
        current = await build_fixture()
        expected = json.loads(FIXTURE.read_text(encoding="utf-8"))
        # Report concise digests on drift instead of dumping all catalog copy.
        def digest(value):
            return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
        self.assertEqual(digest(current), digest(expected), "Regenerate the backend question-save fixture")
        receipt = current["create_response"]
        self.assertEqual(receipt["questions"][0]["source_block_ref"], {})
        self.assertEqual(receipt["questions"][0]["explanation"], "")
        self.assertNotIn("publication_refusals", receipt)
        self.assertNotIn("review", receipt)
        self.assertTrue(current["read_response"]["editable"])
        self.assertFalse(current["read_locked_response"]["editable"])
        self.assertEqual(current["edit_request"]["expected_revision"], receipt["questions"][0]["editor_revision"])
        self.assertNotEqual(current["edit_response"]["editor_revision"], current["edit_request"]["expected_revision"])
        self.assertEqual(current["changed_refusal"]["status"], 409)
        self.assertEqual(current["changed_refusal"]["body"]["detail"]["code"], "question_changed")


if __name__ == "__main__":
    FIXTURE.write_text(json.dumps(asyncio.run(build_fixture()), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
