
from __future__ import annotations

import json
import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app.routes import studio_assessments as routes
from app.services import studio_assessment_presentation_service as presentation


LESSONS = {
    "lesson-a": {"id": "lesson-a", "lesson_title": "Trygg beröring", "position": 2},
    "lesson-b": {"id": "lesson-b", "lesson_title": "Etiska gränser", "position": 3},
}
ASSESSMENT = {
    "id": "assessment-a",
    "scope": "lesson",
    "lesson_id": "lesson-a",
    "course_id": "course-a",
    "course_family_id": "family-a",
    "title": "Kunskapsprov",
    "served_question_count": 5,
}
QUESTIONS = [
    {
        "id": "q-a",
        "approved_at": None,
        "authored_by_authority": "teacher",
        "source_block_ref": {"lesson_id": "lesson-a", "block": 4},
    },
    {"id": "q-b", "approved_at": "2026-09-23T08:00:00Z", "authored_by_authority": "teacher", "source_block_ref": None},
    {"id": "q-c", "approved_at": None, "authored_by_authority": "teacher", "source_block_ref": {}},
]


class StudioPurePresentationTests(unittest.TestCase):
    def test_concurrent_source_change_keeps_its_code_and_neutral_catalog_text(self):
        result = presentation.refusal("review_changed")
        self.assertEqual(result["code"], "review_changed")
        self.assertEqual(result["facts"], {})
        self.assertEqual(result["message"], presentation.render_text("assessment.studio.save_failed"))
        self.assertNotIn("godkännande", result["message"])

    def test_lesson_options_use_canonical_position_and_name(self):
        options = presentation.lesson_options(list(LESSONS.values()))
        self.assertEqual(options[0]["lesson_id"], "lesson-a")
        self.assertEqual(options[0]["presentation"]["label"], "Lektion 2: Trygg beröring")

    def test_source_names_authorized_lesson_without_modifying_authored_question(self):
        question = {**QUESTIONS[0], "prompt": "Vad betyder {beröring}?"}
        result = presentation.question_presentation(question, LESSONS)
        self.assertEqual(result["presentation"]["source"], "Källa: Trygg beröring, 4")
        self.assertEqual(result["prompt"], question["prompt"])
        self.assertNotIn("presentation", question)

    def test_unavailable_or_foreign_source_is_omitted_without_guess(self):
        for source in (
            None,
            {},
            {"lesson_id": "foreign", "block": 1},
            {"lesson_id": "lesson-a"},
            {"lesson_id": "lesson-a", "block": True},
        ):
            with self.subTest(source=source):
                self.assertNotIn(
                    "presentation", presentation.question_presentation({"source_block_ref": source}, LESSONS)
                )

    def test_refusal_counts_and_each_named_empty_lesson_are_complete(self):
        result = presentation.publication_details(
            assessment=ASSESSMENT,
            questions=QUESTIONS,
            reasons=["bank_too_small", "unapproved", "no_source", "empty_lesson"],
            lessons=LESSONS,
            empty_lesson_ids=list(LESSONS),
        )
        self.assertEqual(len(result), 5)
        self.assertEqual(result[0]["facts"], {"required": 25, "draw": 5, "bank": 3})
        self.assertIn("minst 25 frågor", result[0]["message"])
        self.assertEqual(result[1]["facts"], {"count": 2})
        self.assertEqual(result[2]["facts"], {"count": 1})
        self.assertIn("Trygg beröring", result[3]["message"])
        self.assertIn("Etiska gränser", result[4]["message"])
        self.assertEqual(result[3]["facts"]["lesson_id"], "lesson-a")
        self.assertTrue(all("{" not in item["message"] for item in result))

    def test_diploma_bank_threshold_is_own_threefold_rule(self):
        result = presentation.publication_details(
            assessment={**ASSESSMENT, "scope": "family", "served_question_count": 20},
            questions=QUESTIONS,
            reasons=["bank_too_small"],
            lessons={},
            empty_lesson_ids=[],
        )
        self.assertEqual(result[0]["facts"]["required"], 60)

    def test_missing_named_empty_lesson_fails_catalog_boundary(self):
        with self.assertRaises(presentation.TextCatalogError):
            presentation.publication_details(
                assessment=ASSESSMENT,
                questions=QUESTIONS,
                reasons=["empty_lesson"],
                lessons={},
                empty_lesson_ids=["foreign"],
            )

    def test_aliases_keep_machine_code_and_use_exact_domain_text(self):
        for code, text in (
            ("quality_assurance_missing", "Bekräfta att kursen"),
            ("version_not_approved", "Slutprovet väntar"),
        ):
            result = presentation.refusal(code)
            self.assertEqual(result["code"], code)
            self.assertTrue(result["message"].startswith(text))
        self.assertEqual(
            presentation.refusal("no_draft", operator=True)["message"],
            "Lägg till frågor innan du publicerar Avelis bank.",
        )

    def test_unknown_reason_is_separate_from_neutral_message(self):
        result = presentation.refusal("internal-provider-diagnostic", facts={"version": 3})
        self.assertEqual(result["code"], "internal-provider-diagnostic")
        self.assertEqual(result["facts"], {"version": 3})
        self.assertNotIn("internal-provider", result["message"])
        self.assertEqual(result["message"], presentation.render_text("assessment.studio.save_failed"))

    def test_generation_never_exposes_provider_diagnostics_and_counts_no_text(self):
        # ACA02 §5.4: a failed run's sentence is chosen from the derived count too, so the
        # failed row carries its count here; none left is the plain failure sentence.
        for state, suffix in (
            ("requested", "running"),
            ("running", "running"),
            ("failed", "failed"),
            ("unknown", "unavailable"),
        ):
            result = presentation.generation_presentation(
                {
                    "id": "run-a",
                    "status": state,
                    "error_code": "provider supplied secret",
                    "provider_response": "sensitive",
                    "unapproved_draft_count": 0,
                    "no_text_lessons": [{"lesson_id": "lesson-a"}],
                }
            )
            self.assertNotIn("error_code", result)
            self.assertNotIn("provider_response", result)
            self.assertEqual(
                result["presentation"]["status"], presentation.render_text("assessment.studio.generate." + suffix)
            )
            self.assertIn("frågeunderlag: 1.", result["presentation"]["no_text"])

    def test_a_released_run_with_drafts_left_says_what_remains_and_progress_is_rendered(self):
        # ACA02 §5.4 / DCTA02 §2 (Law 19b): failed or released with drafts left says what
        # remains; running renders the progress; skipped lessons are named beside the status; a
        # reused answer says a run is already going; a failed row without the count fails closed.
        aborted = presentation.generation_presentation(
            {
                "id": "run-a",
                "status": "failed",
                "error_code": "released_stale",
                "release_reason": "released_stale",
                "course_title": "Steg 1",
                "unapproved_draft_count": 13,
                "output_question_count": 13,
                "progress": {"lessons_done": 1, "lessons_total": 2, "lessons_skipped": 0, "drafts_so_far": 13},
            }
        )
        self.assertEqual(
            aborted["presentation"]["status"],
            (
                "Genereringen avbröts efter 13 förslag från Steg 1. De väntar på din granskning. Tryck "
                "igen för att fylla resten."
            ),
        )
        self.assertEqual(aborted["release_reason"], "released_stale")
        self.assertNotIn("error_code", aborted)
        self.assertNotIn("progress", aborted["presentation"])  # progress is the running sentence
        running = presentation.generation_presentation(
            {
                "id": "run-a",
                "status": "running",
                "course_title": "Steg 1",
                "progress": {"lessons_done": 2, "lessons_total": 5, "lessons_skipped": 1, "drafts_so_far": 9},
            }
        )
        self.assertEqual(running["presentation"]["status"], "Frågeförslagen skapas.")
        self.assertEqual(running["presentation"]["progress"], "Lektioner klara: 2 av 5 · Förslag hittills: 9")
        self.assertEqual(
            running["presentation"]["skipped"],
            "Lektioner som inte gav några förslag: 1. Frågorna till dem skriver du själv.",
        )
        reused = presentation.generation_presentation(
            {"id": "run-a", "status": "requested", "course_title": "Steg 2", "reused": True}
        )
        self.assertEqual(
            reused["presentation"]["reused"], "En generering pågår redan i Steg 2. Vänta tills den är klar."
        )
        self.assertTrue(reused["reused"])
        with self.assertRaises(presentation.TextCatalogError):
            presentation.generation_presentation({"id": "run-a", "status": "failed"})
        gate = presentation.generation_gate_presentation(
            {"can_generate": False, "active_run": {"course_title": "Steg 2"}}
        )
        self.assertEqual(gate["blocked"], "En generering pågår redan i Steg 2. Vänta tills den är klar.")
        self.assertEqual(gate["cta"], "Skapa frågeförslag från kursmaterialet")
        full = presentation.generation_gate_presentation({"can_generate": False, "active_run": None})
        self.assertEqual(
            full["blocked"],
            (
                "Frågebankerna uppfyller sina minimiantal. Det finns inget att fylla på. Generera om "
                "en fråga om du vill ersätta den."
            ),
        )
        self.assertNotIn(
            "blocked", presentation.generation_gate_presentation({"can_generate": True, "active_run": None})
        )

    def test_completed_run_counts_its_remaining_unapproved_drafts_never_the_stored_total(self):
        # Derive the completion count from the generated drafts.
        run = {
            "id": "run-a",
            "status": "completed",
            "output_question_count": 60,
            "course_title": "Steg 2",
            "unapproved_draft_count": 7,
            "error_code": "provider supplied secret",
            "no_text_lessons": [],
        }
        result = presentation.generation_presentation(run)
        self.assertEqual(result["presentation"]["status"], "7 nya frågeförslag från Steg 2 väntar på din granskning.")
        self.assertNotIn("60", result["presentation"]["status"])
        self.assertNotIn("error_code", result)
        none_left = presentation.generation_presentation({**run, "unapproved_draft_count": 0})
        self.assertEqual(none_left["presentation"]["status"], "Inga frågeförslag skapades.")
        with self.assertRaises(presentation.TextCatalogError):
            presentation.generation_presentation({"id": "run-a", "status": "completed"})

    def test_amendment_refusal_codes_have_their_own_sentences(self):
        # ACA02 §5.6–§5.9 / DCTA02 §2: no amendment code reaches a widget as `save_failed`.
        neutral = presentation.render_text("assessment.studio.save_failed")
        for code, start in (
            ("family_not_diploma_eligible", "Utbildningen behöver minst två"),
            ("course_not_diploma_step", "Delprov kan bara skapas"),
            ("placement_invalid", "Lektionen hör inte till kursen."),
            ("assessment_published", "Ett prov med en publicerad version"),
            ("assessment_has_attempts", "Provet har försök"),
            ("family_assessment_missing", "Skapa slutprovet under Slutprov och diplom först."),
            ("nothing_to_fill", "Frågebankerna uppfyller sina minimiantal."),
            ("no_published_version", "Det finns ingen publicerad version"),
            ("draft_exists", "Det finns redan ett utkast."),
            ("signature_locked", "Signaturen kan inte ändras"),
        ):
            with self.subTest(code=code):
                result = presentation.refusal(code)
                self.assertEqual(result["code"], code)
                self.assertTrue(result["message"].startswith(start), result["message"])
                self.assertNotEqual(result["message"], neutral)
        locked = presentation.refusal("draw_locked", facts={"reason": "published"})
        self.assertEqual(locked["message"], "Antalet frågor kan inte ändras efter att provet har publicerats.")
        approved = presentation.refusal("draw_locked", facts={"reason": "operator_approved"})
        self.assertEqual(approved["message"], "Antalet frågor är låst sedan Aveli godkände versionen.")
        with self.assertRaises(presentation.TextCatalogError):
            presentation.refusal("draw_locked", facts={"reason": "guess"})
        busy = presentation.refusal("generation_in_progress", facts={"run_id": "run-a", "kurs": "Steg 1"})
        self.assertEqual(busy["message"], "En generering pågår redan i Steg 1. Vänta tills den är klar.")
        self.assertEqual(busy["facts"], {"run_id": "run-a", "kurs": "Steg 1"})
        missing = presentation.refusal(
            "subtest_missing", facts={"courses": [{"id": "a", "title": "Steg 1"}, {"id": "b", "title": "Steg 3"}]}
        )
        self.assertTrue(missing["message"].endswith("Steg utan: Steg 1, Steg 3."))

    def test_operator_approval_state_renders_its_sentence_or_nothing(self):
        # ACA02 §5.2, DCSA01 §3.2 as amended (§7.1): standing approval, or lost with the reason
        # the kept record gives; a missing approval shows nothing; no guess reaches a widget.
        self.assertEqual(
            presentation.operator_approval_presentation({"state": "approved", "reason": None}),
            {"operator_approval": "Godkänt av Aveli"},
        )
        for reason, text in (
            ("questions_changed", "eftersom frågorna ändrades."),
            ("lessons_changed", "eftersom lektionerna i utbildningen ändrades."),
            ("settings_changed", "eftersom provets inställningar ändrades."),
        ):
            with self.subTest(reason=reason):
                rendered = presentation.operator_approval_presentation({"state": "invalidated", "reason": reason})
                self.assertEqual(rendered["operator_approval"], "Avelis godkännande gäller inte längre, " + text)
        self.assertEqual(presentation.operator_approval_presentation({"state": "missing", "reason": None}), {})
        with self.assertRaises(presentation.TextCatalogError):
            presentation.operator_approval_presentation({"state": "invalidated", "reason": "guess"})
        with self.assertRaises(presentation.TextCatalogError):
            presentation.operator_approval_presentation({"state": "pending"})

    def test_subtest_missing_detail_names_the_courses_and_fails_closed_without_them(self):
        # ASMT01 Law 11a (ACA02 §5.7): the refusal names the steps without a published sub-test.
        [detail] = presentation.publication_details(
            assessment={**ASSESSMENT, "scope": "family", "served_question_count": 20},
            questions=QUESTIONS,
            reasons=["subtest_missing"],
            lessons={},
            empty_lesson_ids=[],
            missing_subtest_courses=[{"id": "course-a", "title": "Steg 1"}, {"id": "course-b", "title": "Steg 2"}],
        )
        self.assertEqual(detail["code"], "subtest_missing")
        self.assertEqual(
            detail["facts"], {"courses": [{"id": "course-a", "title": "Steg 1"}, {"id": "course-b", "title": "Steg 2"}]}
        )
        self.assertTrue(detail["message"].endswith("Steg utan: Steg 1, Steg 2."))
        with self.assertRaises(presentation.TextCatalogError):
            presentation.publication_details(
                assessment=ASSESSMENT, questions=QUESTIONS, reasons=["subtest_missing"], lessons={}, empty_lesson_ids=[]
            )

    def test_family_facts_render_the_windows_sentences_from_facts_alone(self):
        # ACA02 §5.2: hint to the last course in a step that is not last, the order to create
        # the diploma test first, ineligibility, and the step button's confirmation with the
        # step's share (Law 19a: 3 × 20 / 3 steps = 20 each).
        diploma = {"id": "diploma-a", "title": "Diplomprov", "served_question_count": 20}
        base = {
            "is_intro_course": False,
            "is_step": True,
            "is_last_course": False,
            "diploma_eligible": True,
            "premium_step": {"index": 1, "total": 3},
            "last_course": {"id": "course-c", "title": "Steg 3"},
            "diploma_assessment": diploma,
        }
        step = presentation.family_presentation(base, generation_share={"quota": 20, "need": 15})
        self.assertEqual(
            step["presentation"]["home_hint"],
            "Slutprovet, signaturen och titeln finns under Slutprov och diplom.",
        )
        self.assertTrue(
            step["presentation"]["create_confirm"].endswith("stegets underskott i slutprovet: 15 frågor.")
        )
        for target in (None, {"quota": 20, "need": 0}):
            self.assertEqual(
                presentation.family_presentation(base, generation_share=target)["presentation"]["create_confirm"],
                presentation.render_text("assessment.studio.step.create_confirm.no_diploma"),
            )
        self.assertEqual(step["diploma_assessment"], {"id": "diploma-a", "title": "Diplomprov"})
        self.assertNotIn("served_question_count", step["diploma_assessment"])
        without = presentation.family_presentation({**base, "diploma_assessment": None})
        self.assertEqual(
            without["presentation"]["diploma_first"],
            "Skapa slutprovet under Slutprov och diplom först. Antalet frågor per försök bestäms där.",
        )
        self.assertNotIn("create_confirm", without["presentation"])
        ineligible = presentation.family_presentation(
            {
                **base,
                "diploma_eligible": False,
                "diploma_assessment": None,
                "premium_step": {"index": 1, "total": 1},
                "is_last_course": True,
            }
        )
        self.assertEqual(
            ineligible["presentation"]["ineligible"],
            "Utbildningen behöver minst två publika premiumkurser för att få ett slutprov.",
        )
        self.assertTrue(ineligible["presentation"]["create_confirm"].endswith("Frågeförslag skapas för delprovet."))
        intro = presentation.family_presentation(
            {**base, "is_intro_course": True, "is_step": False, "premium_step": None}
        )
        self.assertEqual(intro["presentation"], {})
        share = presentation.family_share_presentation({"drafted": 12, "approved": 5, "need": 8}, quota=20)
        self.assertEqual(
            share["presentation"]["share"],
            "Stegets andel av slutprovet: 5 av minst 20 frågor godkända · 12 frågor i banken · 8 frågor saknas.",
        )
        self.assertFalse(share["published"])  # an absent key reads false: the draft rules
        published = presentation.family_share_presentation(
            {"drafted": 20, "approved": 20, "published": True, "need": 0}, quota=20
        )
        self.assertTrue(published["published"])
        self.assertEqual(
            published["presentation"]["share"],
            "Stegets andel av slutprovet: 20 av minst 20 frågor godkända · 20 frågor i banken · 0 frågor saknas.",
        )
        options = presentation.diploma_draw_options()
        self.assertEqual([o["draw"] for o in options], [20, 21, 22, 23, 24, 25])
        self.assertEqual([o["draw"] for o in options if o["default"]], [20])
        self.assertIn("25 frågor per försök ur en bank på minst 75.", options[-1]["presentation"]["create_confirm"])

    def test_definition_preview_and_overview_are_finished_strings(self):
        definition = presentation.definition_presentation({"title": "Massör", "title_status": "proposed"})
        self.assertEqual(definition["presentation"]["title"], "Diplomerad Massör")
        self.assertEqual(definition["title_status"], "proposed")
        operator = presentation.definition_presentation({"title": "Massör"}, operator=True)
        self.assertEqual(operator["presentation"]["proposed_title"], "Föreslagen titel: Diplomerad Massör")
        result = presentation.course_presentation(
            [{"bank_size": 25, "published_version": {"version": 1}}, {"bank_size": 60, "published_version": None}]
        )
        self.assertEqual(result["bank_status"], "Frågor i banken: 85 · Publicerade prov: 1 av 2")

    def test_operator_bank_has_actual_version_and_count(self):
        result = presentation.operator_bank_presentation(7, 4)
        self.assertEqual(result["status"], "Utkastversion 7 · Frågor: 4")
        self.assertEqual(result["publish_title"], "Publicera Avelis bank, version 7")
        self.assertIn("versionen: 4.", result["publish_body"])


class StudioAsyncPresentationTests(unittest.IsolatedAsyncioTestCase):
    def mock_placement(self, *, draft=True, questions=None, reasons=None):
        stack = ExitStack()
        self.addCleanup(stack.close)
        values = {
            "get_draft_version": {"id": "draft-a", "version": 7} if draft else None,
            "get_published_version": {"id": "published-a", "version": 6},
            "list_version_questions": QUESTIONS if questions is None else questions,
            "compute_lesson_set": list(LESSONS),
            "list_lessons_by_ids": list(LESSONS.values()),
            "list_operator_source_lessons": list(LESSONS.values()),
            "publication_refusals": [] if reasons is None else reasons,
            "list_versions": [{"version": 6}, {"version": 7}],
            "list_published_aveli_conduct_questions": [{"id": "aveli-a"}, {"id": "aveli-b"}],
            "list_empty_lessons": [],
            # ACA02 §5.2 / §5.7: the family row's approval state and Law 11a's named steps.
            "operator_approval_state": {"state": "missing", "reason": None},
            "list_steps_without_published_subtest": [],
        }
        mocks = {
            name: stack.enter_context(patch.object(routes.assessments_repo, name, new=AsyncMock(return_value=value)))
            for name, value in values.items()
        }
        mocks["review_projection"] = stack.enter_context(
            patch("app.services.assessment_review_service.projection", new=AsyncMock(return_value={}))
        )
        return mocks

    async def test_subtest_placement_uses_real_candidate_and_no_diploma_counts(self):
        mocks = self.mock_placement()
        row = await presentation.placement_row(ASSESSMENT)
        self.assertEqual(row["presentation"]["title"], "Kunskapsprov · efter lektion Trygg beröring")
        self.assertEqual(row["presentation"]["publish_title"], "Publicera version 7")
        self.assertIn("Delprovet innehåller 5 frågor", row["presentation"]["publish_body"])
        self.assertIn("ändringar blir version 8.", row["presentation"]["publish_body"])
        self.assertNotIn("diplom", row["presentation"]["publish_body"].lower())
        mocks["list_published_aveli_conduct_questions"].assert_not_awaited()

    async def test_diploma_publication_counts_all_served_questions_and_teacher_bank(self):
        self.mock_placement(questions=[*QUESTIONS, {"id": "qa", "authored_by_authority": "aveli"}])
        row = await presentation.placement_row({**ASSESSMENT, "scope": "family", "served_question_count": 20})
        self.assertIn("Slutprovet innehåller 22 frågor", row["presentation"]["publish_body"])
        self.assertIn("lärarens bank: 3.", row["presentation"]["publish_body"])
        self.assertEqual(row["presentation"]["title"], "Kunskapsprov")

    async def test_no_draft_does_not_fabricate_publication_version(self):
        self.mock_placement(draft=False, reasons=["no_draft"])
        row = await presentation.placement_row(ASSESSMENT)
        self.assertNotIn("publish_title", row["presentation"])
        self.assertNotIn("publish_body", row["presentation"])
        self.assertEqual(row["bank_size"], 3)
        self.assertEqual(row["publication_refusals"], ["no_draft"])
        self.assertEqual(row["publication_refusal_details"][0]["code"], "no_draft")

    async def test_row_facts_follow_the_versions_not_the_client(self):
        # ACA02 §5.2: deletable while nothing is published, the draw locked by a published
        # version or the operator's approval, a new version only over a published bank
        # without a draft.
        mocks = self.mock_placement()
        row = await presentation.placement_row(ASSESSMENT)
        self.assertTrue(row["can_delete"])
        self.assertEqual(row["draw_locked"], {"locked": False, "reason": None})
        self.assertFalse(row["can_new_version"])
        mocks["list_versions"].return_value = [{"version": 6, "published_at": "2026-09-20T08:00:00Z"}, {"version": 7}]
        row = await presentation.placement_row(ASSESSMENT)
        self.assertFalse(row["can_delete"])
        self.assertEqual(row["draw_locked"], {"locked": True, "reason": "published"})
        self.assertFalse(row["can_new_version"])  # a draft exists
        mocks["list_versions"].return_value = [{"version": 7, "operator_approved_at": "2026-09-20T08:00:00Z"}]
        row = await presentation.placement_row(ASSESSMENT)
        self.assertEqual(row["draw_locked"], {"locked": True, "reason": "operator_approved"})
        self.assertTrue(row["can_delete"])
        mocks = self.mock_placement(draft=False, reasons=["no_draft"])
        mocks["list_versions"].return_value = [{"version": 6, "published_at": "2026-09-20T08:00:00Z"}]
        row = await presentation.placement_row(ASSESSMENT)
        self.assertTrue(row["can_new_version"])
        self.assertFalse(row["can_delete"])

    async def test_a_deletable_draft_confirms_with_its_own_proposal_count(self):
        # DCTA02 §2 `placement.delete_confirm`, DCTA01 §1.1 (the number arrives rendered):
        # twelve proposals in the draft give the sentence with twelve, only while the placement
        # can be deleted; nothing is published, so no version can be opened either.
        twelve = [
            {"id": f"q-{i}", "approved_at": None, "authored_by_authority": "teacher", "source_block_ref": None}
            for i in range(12)
        ]
        self.mock_placement(questions=twelve)
        row = await presentation.placement_row(ASSESSMENT)
        self.assertTrue(row["can_delete"])
        self.assertEqual(
            row["presentation"]["delete_confirm"], "Provet och dess 12 frågeförslag tas bort. Det går inte att ångra."
        )
        self.assertNotIn("new_version_confirm", row["presentation"])

    async def test_a_published_placement_without_a_draft_confirms_the_version_the_post_would_open(self):
        # DCTA02 §2 `version.new_confirm`: version 1 published and no draft → the copy becomes
        # version 2, the number `copy_published_bank_to_draft` assigns (highest version + 1). A
        # retired latest version still counts, although `published_version` is then null.
        mocks = self.mock_placement(draft=False, reasons=["no_draft"])
        mocks["list_versions"].return_value = [{"version": 1, "published_at": "2026-09-20T08:00:00Z"}]
        mocks["get_published_version"].return_value = {"id": "published-a", "version": 1}
        row = await presentation.placement_row(ASSESSMENT)
        self.assertTrue(row["can_new_version"])
        self.assertEqual(
            row["presentation"]["new_version_confirm"],
            "Den publicerade banken kopieras till version 2. Du godkänner frågorna på nytt. "
            "Aveli godkänner slutprovets version innan den publiceras.",
        )
        self.assertNotIn("delete_confirm", row["presentation"])
        mocks["list_versions"].return_value = [
            {"version": 1, "published_at": "2026-09-20T08:00:00Z", "retired_at": "2026-09-21T08:00:00Z"},
            {"version": 2, "published_at": "2026-09-22T08:00:00Z", "retired_at": "2026-09-23T08:00:00Z"},
        ]
        mocks["get_published_version"].return_value = None
        row = await presentation.placement_row(ASSESSMENT)
        self.assertIsNone(row["published_version"])
        self.assertTrue(row["can_new_version"])
        self.assertTrue(
            row["presentation"]["new_version_confirm"].startswith("Den publicerade banken kopieras till version 3.")
        )

    async def test_a_row_that_can_neither_delete_nor_open_a_version_carries_no_confirmation(self):
        # A published bank with a draft over it: nothing to delete (Law 8), nothing to open
        # (`draft_exists`), and so neither sentence — the fields are additive and optional.
        mocks = self.mock_placement()
        mocks["list_versions"].return_value = [{"version": 6, "published_at": "2026-09-20T08:00:00Z"}, {"version": 7}]
        row = await presentation.placement_row(ASSESSMENT)
        self.assertFalse(row["can_delete"])
        self.assertFalse(row["can_new_version"])
        self.assertNotIn("delete_confirm", row["presentation"])
        self.assertNotIn("new_version_confirm", row["presentation"])

    async def test_family_row_carries_the_operator_approval_state_and_a_sub_test_row_does_not(self):
        # ACA02 §5.2: the operator approval's state and its sentence ride on the family
        # placement alone (Law 17); a lesson placement has no operator.
        mocks = self.mock_placement()
        mocks["operator_approval_state"].return_value = {"state": "invalidated", "reason": "questions_changed"}
        family_assessment = {**ASSESSMENT, "scope": "family", "served_question_count": 20}
        review_projection = {"review": {"state": "invalidated"}, "review_revision": "review-a"}
        mocks["review_projection"].return_value = review_projection
        family = await presentation.placement_row(family_assessment, actor_user_id="teacher-a")
        mocks["review_projection"].assert_awaited_once_with(
            assessment=family_assessment,
            version={"id": "draft-a", "version": 7},
            role="studio",
            actor_user_id="teacher-a",
        )
        for key, value in review_projection.items():
            self.assertEqual(family[key], value)
        self.assertEqual(family["operator_approval"], {"state": "invalidated", "reason": "questions_changed"})
        self.assertEqual(
            family["presentation"]["operator_approval"],
            "Avelis godkännande gäller inte längre, eftersom frågorna ändrades.",
        )
        mocks["operator_approval_state"].return_value = {"state": "approved", "reason": None}
        family = await presentation.placement_row({**ASSESSMENT, "scope": "family", "served_question_count": 20})
        self.assertEqual(family["presentation"]["operator_approval"], "Godkänt av Aveli")
        mocks["operator_approval_state"].return_value = None  # no draft: nothing to approve
        family = await presentation.placement_row({**ASSESSMENT, "scope": "family", "served_question_count": 20})
        self.assertIsNone(family["operator_approval"])
        self.assertNotIn("operator_approval", family["presentation"])
        mocks["review_projection"].reset_mock()
        subtest = await presentation.placement_row(ASSESSMENT)
        mocks["review_projection"].assert_not_awaited()
        self.assertNotIn("review", subtest)
        self.assertNotIn("review_revision", subtest)
        self.assertNotIn("operator_approval", subtest)
        self.assertNotIn("operator_approval", subtest["presentation"])

    async def test_family_row_names_the_steps_without_a_published_sub_test(self):
        # Law 11a (ACA02 §5.2, §5.7): the "reasons that would block publication now" carry the
        # courses, read only when the reason stands.
        mocks = self.mock_placement(reasons=["subtest_missing", "operator_approval"])
        mocks["list_steps_without_published_subtest"].return_value = [{"id": "course-b", "title": "Steg 2"}]
        row = await presentation.placement_row({**ASSESSMENT, "scope": "family", "served_question_count": 20})
        self.assertEqual(
            [d["code"] for d in row["publication_refusal_details"]], ["subtest_missing", "operator_approval"]
        )
        self.assertEqual(
            row["publication_refusal_details"][0]["facts"], {"courses": [{"id": "course-b", "title": "Steg 2"}]}
        )
        self.assertTrue(row["publication_refusal_details"][0]["message"].endswith("Steg utan: Steg 2."))
        mocks["list_steps_without_published_subtest"].reset_mock()
        self.mock_placement(reasons=["operator_approval"])
        await presentation.placement_row({**ASSESSMENT, "scope": "family", "served_question_count": 20})
        mocks["list_steps_without_published_subtest"].assert_not_awaited()

    async def test_draft_header_counts_the_selection_and_refusals_the_whole_bank(self):
        # ACA02 §5.5: with a course selection the review header counts the selection; the
        # publication refusals and their counts stay the whole bank's.
        self.mock_placement(reasons=["unapproved"])
        result = await presentation.draft_payload(
            assessment=ASSESSMENT,
            draft={"id": "draft-a", "version": 7},
            questions=[QUESTIONS[0]],
            bank_questions=QUESTIONS,
        )
        self.assertEqual([q["id"] for q in result["questions"]], ["q-a"])
        self.assertEqual(result["presentation"]["review_header"], "Frågeförslag · 1 st · väntar på din granskning")
        self.assertEqual(result["publication_refusal_details"][0]["facts"], {"count": 2})

    async def test_draft_header_counts_only_unapproved_and_keeps_machine_reasons(self):
        self.mock_placement(reasons=["unapproved", "no_source"])
        result = await presentation.draft_payload(
            assessment=ASSESSMENT, draft={"id": "draft-a", "version": 7}, questions=QUESTIONS
        )
        self.assertEqual(result["presentation"]["review_header"], "Frågeförslag · 2 st · väntar på din granskning")
        self.assertEqual(result["publication_refusals"], ["unapproved", "no_source"])
        self.assertEqual(result["questions"][0]["presentation"]["source"], "Källa: Trygg beröring, 4")
        self.assertEqual(result["lesson_options"][0]["lesson_id"], "lesson-a")
        self.assertEqual(result["lesson_options"][0]["presentation"]["label"], "Lektion 2: Trygg beröring")

    async def test_empty_bank_still_exposes_only_authorized_source_lessons(self):
        self.mock_placement(questions=[], reasons=["bank_too_small"])
        result = await presentation.draft_payload(
            assessment=ASSESSMENT, draft={"id": "draft-a", "version": 7}, questions=[]
        )
        self.assertEqual(result["questions"], [])
        self.assertEqual([row["lesson_id"] for row in result["lesson_options"]], list(LESSONS))

    def test_boolean_question_keeps_values_and_backend_kind_presentation(self):
        result = presentation.question_presentation(
            {
                "id": "q",
                "kind": "boolean",
                "options": [True, False],
                "source_block_ref": {"lesson_id": "lesson-a", "block": 0},
            },
            LESSONS,
        )
        self.assertEqual(result["options"], [True, False])
        self.assertEqual(result["presentation"]["label"], "Sant eller falskt")
        self.assertEqual(result["presentation"]["source"], "Källa: Trygg beröring, 0")

    async def test_course_denial_precedes_lesson_and_presentation_reads(self):
        with patch.object(routes.assessment_lighting, "ASSESSMENT_SURFACES_LIT", True), patch.object(
            routes.studio_authority,
            "get_course_for_teacher_or_404",
            new=AsyncMock(side_effect=HTTPException(status_code=403, detail="Not course owner")),
        ), patch.object(routes.courses_repo, "list_studio_course_lessons", new=AsyncMock()) as lessons, patch.object(
            routes, "_course_assessment_rows", new=AsyncMock()
        ) as rows:
            with self.assertRaises(HTTPException) as caught:
                await routes.list_studio_course_assessments("course-a", {"id": "foreign-teacher"})
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(caught.exception.detail["code"], "Not course owner")
        self.assertTrue(caught.exception.detail["message"])
        lessons.assert_not_awaited()
        rows.assert_not_awaited()

    async def test_dark_boundary_precedes_any_course_read(self):
        with patch.object(routes.assessment_lighting, "ASSESSMENT_SURFACES_LIT", False), patch.object(
            routes.studio_authority, "get_course_for_teacher_or_404", new=AsyncMock()
        ) as authority:
            with self.assertRaises(HTTPException) as caught:
                await routes.list_studio_course_assessments("course-a", {"id": "teacher-a"})
        self.assertEqual(caught.exception.status_code, 410)
        self.assertEqual(caught.exception.detail["code"], "assessment_surface_not_lit")
        authority.assert_not_awaited()

    async def test_publish_ack_uses_existing_status_without_operator_bundle(self):
        with patch.object(routes.assessment_lighting, "ASSESSMENT_SURFACES_LIT", True), patch.object(
            routes, "_assessment_for_teacher_or_404", new=AsyncMock(return_value=ASSESSMENT)
        ), patch.object(routes.assessments_repo, "publish_version", new=AsyncMock(return_value={"version": 7})):
            result = await routes.publish_assessment("assessment-a", {"id": "teacher-a"})
        body = json.loads(result.body)
        self.assertEqual(result.status_code, 201)
        self.assertEqual(body["presentation"]["status"], "Publicerad")
        self.assertNotIn("assessment.operator.v1", json.dumps(body["text_bundles"]))

    async def test_approved_question_ack_keeps_teacher_key_and_named_source(self):
        with patch.object(routes.assessment_lighting, "ASSESSMENT_SURFACES_LIT", True), patch.object(
            routes,
            "_question_for_teacher_or_404",
            new=AsyncMock(return_value=(QUESTIONS[0], {"id": "draft-a", "assessment_id": "assessment-a"})),
        ), patch.object(routes, "_assessment_for_teacher_or_404", new=AsyncMock(return_value=ASSESSMENT)), patch.object(
            presentation, "authorized_lessons", new=AsyncMock(return_value=LESSONS)
        ), patch.object(
            routes.assessments_repo, "approve_question", new=AsyncMock(return_value=QUESTIONS[0])
        ), patch.object(routes.assessments_repo, "get_answer_keys", new=AsyncMock(return_value={"q-a": [2]})) as keys:
            result = await routes.approve_draft_question("assessment-a", "q-a", {"id": "teacher-a"})
        body = json.loads(result.body)
        self.assertEqual(body["correct"], [2])
        self.assertEqual(body["presentation"]["status"], "Godkänd")
        self.assertEqual(body["presentation"]["source"], "Källa: Trygg beröring, 4")
        keys.assert_awaited_once_with(question_ids=["q-a"])

    async def test_publish_refusal_has_individual_messages_and_retains_codes(self):
        self.mock_placement()
        error = routes.assessments_repo.AssessmentPublicationRefusedError(["unapproved", "no_source"])
        with patch.object(routes.assessment_lighting, "ASSESSMENT_SURFACES_LIT", True), patch.object(
            routes, "_assessment_for_teacher_or_404", new=AsyncMock(return_value=ASSESSMENT)
        ), patch.object(routes.assessments_repo, "publish_version", new=AsyncMock(side_effect=error)):
            with self.assertRaises(HTTPException) as caught:
                await routes.publish_assessment("assessment-a", {"id": "teacher-a"})
        detail = caught.exception.detail
        self.assertEqual(detail["code"], "publication_refused")
        self.assertEqual(detail["reasons"], ["unapproved", "no_source"])
        self.assertEqual([d["facts"]["count"] for d in detail["publication_refusal_details"]], [2, 1])


if __name__ == "__main__":
    unittest.main()
