"""Manual question sources: real authorized document blocks, no database required."""

from __future__ import annotations

import copy
import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app.repositories import assessments as repo
from app.routes import studio_assessments as routes
from app.services import studio_assessment_presentation_service as studio
from app.services import text_catalog_service as catalog


def lesson(*blocks, **extra):
    return {
        "id": "lesson-a", "lesson_title": "Trygg beröring", "position": 1,
        "content_document": {"schema_version": "lesson_document_v1", "blocks": list(blocks)},
        **extra,
    }


def paragraph(text, **extra):
    return {"type": "paragraph", "children": [{"text": text}], **extra}


class SourceBlockOptionsTests(unittest.TestCase):
    def test_short_text_keeps_real_indexes_ids_and_literal_braces(self):
        source = lesson(
            {"type": "media", "media_type": "image", "id": "cover"},
            {"type": "unsupported", "children": [{"text": "Inte valbar"}]},
            paragraph("  Svar med {tecken}\n och   mellanrum. ", id="real-source"),
            {"type": "heading", "children": [{"text": "Rubrik"}], "level": 2},
            {"type": "bullet_list", "items": [
                {"children": [{"text": "Första punkten"}]},
                {"children": [{"text": "Andra punkten"}]},
            ]},
        )
        before = copy.deepcopy(source)
        options = studio.source_block_options(source)
        self.assertEqual([option["block"] for option in options], [0, 2, 3, 4])
        self.assertEqual(options[1], {
            "block": 2, "block_id": "real-source",
            "presentation": {"label": "Svar med {tecken} och mellanrum."},
        })
        self.assertEqual(options[2]["presentation"]["label"], "Rubrik")
        self.assertEqual(options[3]["presentation"]["label"], "Första punkten Andra punkten")
        self.assertEqual(source, before)
        for option in options:
            repo.validate_source_block(
                {key: value for key, value in option.items() if key != "presentation"},
                source["content_document"],
            )

    def test_media_cta_and_empty_blocks_remain_valid_manual_sources(self):
        source = lesson(
            {"type": "media", "media_type": "image"},
            {"type": "media", "media_type": "audio"},
            {"type": "media", "media_type": "video"},
            {"type": "media", "media_type": "document"},
            {"type": "cta", "label": "Läs vidare", "target_url": "https://example.test/private"},
            paragraph(""),
            {"type": "ordered_list", "items": [{"children": [{"text": ""}]}]},
        )
        options = studio.source_block_options(source)
        self.assertEqual([option["presentation"]["label"] for option in options], [
            "Bild · avsnitt 1", "Ljud · avsnitt 2", "Video · avsnitt 3", "Dokument · avsnitt 4",
            "Länk · avsnitt 5", "Textavsnitt 6", "Numrerad lista · avsnitt 7",
        ])
        self.assertNotIn("https://", str(options))
        for option in options:
            repo.validate_source_block({"block": option["block"]}, source["content_document"])

    def test_duplicate_or_invalid_optional_ids_keep_valid_index_only_sources(self):
        source = lesson(
            paragraph("Första", id="duplicate"), paragraph("Andra", id="duplicate"),
            paragraph("Tredje", id=123), paragraph("Fjärde", id="stable"),
        )
        options = studio.source_block_options(source)
        self.assertEqual([option["block"] for option in options], [0, 1, 2, 3])
        self.assertTrue(all("block_id" not in option for option in options[:3]))
        self.assertEqual(options[3]["block_id"], "stable")

    def test_missing_or_legacy_content_never_fabricates_a_block(self):
        for document in (None, {}, {"blocks": []}, {"blocks": "not an array"}):
            with self.subTest(document=document):
                self.assertEqual(studio.source_block_options(lesson(
                    content_document=document, content_markdown="Legacy content with no canonical block",
                )), [])

    def test_preview_is_bounded_and_does_not_change_source_identity(self):
        text = "Ett långt avsnitt " * 30
        option = studio.source_block_options(lesson(paragraph(text, id="long")))[0]
        self.assertEqual(option["block"], 0)
        self.assertEqual(option["block_id"], "long")
        self.assertLessEqual(len(option["presentation"]["label"]), 180)
        self.assertTrue(option["presentation"]["label"].endswith("…"))

    def test_non_draft_lesson_options_keep_their_lightweight_contract(self):
        options = studio.lesson_options([lesson(paragraph("Källtext"))])
        self.assertEqual(options[0]["presentation"]["label"], "Lektion 1: Trygg beröring")
        self.assertNotIn("source_blocks", options[0])
        self.assertNotIn("content_document", options[0])

    def test_source_help_and_legacy_label_are_in_the_studio_bundle(self):
        texts = catalog.get_bundle(catalog.ASSESSMENT_STUDIO_BUNDLE_ID, "sv-SE")["texts"]
        expected = {
            "source.block.label": "Avsnitt i lektionen",
            "source.block.legacy_label": "Källblock",
            "source.block.help": "Välj avsnittet som frågans svar bygger på.",
            "source.block.empty": "Lektionen saknar avsnitt att välja. Välj en annan lektion.",
            "missing_prompt": "Skriv en fråga.",
            "invalid_source": "Välj en källlektion och ett avsnitt som frågans svar bygger på.",
        }
        for suffix, value in expected.items():
            self.assertEqual(texts["assessment.studio.question." + suffix], value)


class DraftSourceOptionsTests(unittest.IsolatedAsyncioTestCase):
    async def test_draft_reads_sources_once_only_for_authorized_lessons(self):
        assessment = {"id": "assessment-a", "scope": "course", "served_question_count": 5}
        authorized = [lesson(), lesson(id="lesson-b", lesson_title="Nästa lektion", position=2)]
        source_rows = [
            lesson(paragraph("Ett kort riktigt svar.", id="source-a")),
            lesson(paragraph("Främmande hemlig text"), id="foreign-lesson"),
        ]
        with ExitStack() as stack:
            reads = {}
            for name, value in {
                "compute_lesson_set": ["lesson-a", "lesson-b"],
                "list_lessons_by_ids": authorized,
                "list_operator_source_lessons": source_rows,
                "publication_refusals": [],
            }.items():
                reads[name] = stack.enter_context(patch.object(repo, name, new=AsyncMock(return_value=value)))
            stack.enter_context(patch("app.services.assessment_review_service.projection", new=AsyncMock(return_value={})))
            payload = await studio.draft_payload(
                assessment=assessment, draft={"id": "draft-a", "version": 1},
                questions=[{
                    "id": "question-a", "approved_at": None,
                    "source_block_ref": {"lesson_id": "foreign-lesson", "block": 0},
                }],
            )
        reads["list_operator_source_lessons"].assert_awaited_once_with(lesson_ids=["lesson-a", "lesson-b"])
        self.assertEqual([option["lesson_id"] for option in payload["lesson_options"]], ["lesson-a", "lesson-b"])
        self.assertEqual(payload["lesson_options"][0]["source_blocks"], [{
            "block": 0, "block_id": "source-a", "presentation": {"label": "Ett kort riktigt svar."},
        }])
        self.assertEqual(payload["lesson_options"][1]["source_blocks"], [])
        self.assertNotIn("Främmande hemlig text", str(payload))
        self.assertNotIn("content_document", str(payload))

    async def test_denied_draft_read_never_loads_source_content(self):
        with patch.object(routes.assessment_lighting, "ASSESSMENT_SURFACES_LIT", True), patch.object(
            routes, "_assessment_for_teacher_or_404",
            new=AsyncMock(side_effect=HTTPException(status_code=403)),
        ), patch.object(repo, "list_operator_source_lessons", new=AsyncMock()) as read:
            with self.assertRaises(HTTPException):
                await routes.read_draft_questions("assessment-a", {"id": "foreign-teacher"})
        read.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
