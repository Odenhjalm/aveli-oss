
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.services import assessment_presentation_service as presentation
from app.utils import lesson_document_validator


def _module(name: str, **values: object) -> ModuleType:
    module = ModuleType(name)
    module.__dict__.update(values)
    return module


def _load_subject():
    prefix = "_dipl_surface_pure"
    repositories = _module(f"{prefix}.repositories", __path__=[])
    services = _module(f"{prefix}.services", __path__=[])
    attempts = _module("attempts", list_attempts_for_assessment=AsyncMock(return_value=[]))
    assessments = _module(
        "assessments",
        list_lessons_by_ids=AsyncMock(return_value=[]),
        list_published_aveli_conduct_questions=AsyncMock(return_value=[]),
        get_version=AsyncMock(return_value=None),
        family_facts=AsyncMock(return_value=_family_facts()),
        latest_published_version=AsyncMock(return_value=None),
        list_operator_source_lessons=AsyncMock(return_value=[]),
    )
    credentials = _module(
        "credentials",
        get_definition=AsyncMock(return_value=None),
        get_credential_by_attempt=AsyncMock(return_value=None),
    )
    for name, dependency in {
        "assessment_attempts": attempts,
        "assessments": assessments,
        "credentials": credentials,
        "courses": _module("courses"),
    }.items():
        setattr(repositories, name, dependency)
    gates = _module(
        "gates",
        project_course_assessments=AsyncMock(return_value=[]),
        project_diploma_gate=AsyncMock(return_value=None),
    )
    for name, dependency in {
        "assessment_presentation_service": presentation,
        "assessment_gate_service": gates,
        "assessment_attempt_service": _module(
            "attempt_service", DIPLOMA_COOLDOWN=timedelta(hours=24), read_result=AsyncMock(return_value=None),
        ),
        "badge_projection_service": _module("badges", SURFACE_LIT=False),
        "credential_conduct_service": _module("conduct", current_approved_version=lambda: None),
    }.items():
        setattr(services, name, dependency)
    modules = {
        prefix: _module(prefix, __path__=[]),
        f"{prefix}.repositories": repositories,
        f"{prefix}.services": services,
        f"{prefix}.utils": _module(f"{prefix}.utils", __path__=[]),
        f"{prefix}.utils.lesson_document_validator": lesson_document_validator,
    }
    for package in (repositories, services):
        modules.update(
            {
                f"{package.__name__}.{name}": dependency
                for name, dependency in vars(package).items()
                if isinstance(dependency, ModuleType)
            }
        )
    source = Path(__file__).resolve().parents[1] / "app/services"
    with patch.dict(sys.modules, modules):
        for name in ("assessment_readiness_service", "credential_service", "assessment_surface_service"):
            spec = importlib.util.spec_from_file_location(f"{prefix}.services.{name}", source / f"{name}.py")
            assert spec is not None and spec.loader is not None
            subject = importlib.util.module_from_spec(spec)
            setattr(services, name, subject)
            sys.modules[spec.name] = subject
            spec.loader.exec_module(subject)
    return services.assessment_surface_service


def _assessment(identity="sub-a", *, scope="lesson", course_id="course-a", lesson_id="lesson-a"):
    return {
        "id": identity,
        "scope": scope,
        "course_id": course_id,
        "lesson_id": lesson_id,
        "course_family_id": "family-a",
        "title": "Förslag som inte får läcka",
        "served_question_count": 3,
        "status": "active",
        "author_user_id": "private-author",
    }


def _version(number=2, *, reviewed=True, lessons=None):
    return {
        "id": f"version-{number}",
        "version": number,
        "lesson_ids": lessons if lessons is not None else ["lesson-a", "lesson-b"],
        "published_at": datetime(2026, 9, 20, tzinfo=timezone.utc),
        "operator_approved_by": "private-reviewer" if reviewed else None,
        "operator_approved_at": datetime(2026, 9, 19, tzinfo=timezone.utc) if reviewed else None,
        "question_bank_hash": "candidate-hash",
    }


def _lesson(identity="lesson-a", *, position=3, title="Kroppens gränser", course_id="course-a"):
    return {"id": identity, "course_id": course_id, "position": position, "lesson_title": title}


def _definition(*, approved=True):
    return {
        "title": "Samtalsledare",
        "title_status": "approved" if approved else "pending",
        "title_approved_by": "private-title-reviewer" if approved else None,
        "title_approved_at": datetime(2026, 9, 20, tzinfo=timezone.utc) if approved else None,
        "examiner_signature_name": "Examinator Frida",
    }


def _gate(*, state="ready", learner_state=None, readiness="ready", reviewed=True, checklist=None):
    return {
        "assessment": _assessment("diploma-a", scope="family", course_id=None, lesson_id=None),
        "version": _version(reviewed=reviewed),
        "state": state,
        "learner_state": learner_state or state,
        "issuance_readiness": {"state": readiness, "refusals": []},
        "checklist": checklist or [],
        "passed_attempt": None,
        "family_eligible": True,
        "family_step_count": 2,
    }


def _family_facts(*, step=1, steps=2, last="course-b", diploma=True, is_last=None):
    """The family facts the route hands the surface (ACA02 §3, §5.1): course-a is step 1 of
    two by default, course-b the last course, and the family has a diploma test."""
    names = ["course-a", "course-b", "course-c"][:steps]
    return {
        "course_family_id": "family-a",
        "is_intro_course": False,
        "is_step": step is not None,
        "is_last_course": (last == names[step - 1]) if is_last is None and step is not None else bool(is_last),
        "diploma_eligible": steps >= 2,
        "premium_step": {"index": step, "total": steps} if step is not None else None,
        "step_count": steps,
        "last_course": {"id": last, "title": f"Kurs {last[-1].upper()}"} if last else None,
        "diploma_assessment": _assessment("diploma-a", scope="family", course_id=None, lesson_id=None)
        if diploma
        else None,
        "steps": [{"id": name, "title": f"Kurs {name[-1].upper()}"} for name in names],
    }


def _issued_summary():
    return {
        "credential_id": "issued-a",
        "credential_number": "AV-2026-000123",
        "title": "Samtalsledare",
        "examiner_signature_name": "Examinator Frida",
        "issued_at": datetime(2026, 9, 22, 22, 30, tzinfo=timezone.utc),
        "assessment_version": 1,
        "status": "active",
        "issued_by_authority": "aveli",
    }


class AssessmentSurfacePresentationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.service = _load_subject()
        self.lessons = [_lesson(), _lesson("lesson-b", position=7, title="Det svåra samtalet")]
        self.service.assessments_repo.list_lessons_by_ids.side_effect = lambda *, lesson_ids: [
            row for row in self.lessons if row["id"] in lesson_ids
        ]
        self.service.assessments_repo.list_operator_source_lessons.side_effect = lambda *, lesson_ids: [
            row for row in self.lessons if row["id"] in lesson_ids
        ]
        self.service.credentials_repo.get_definition.return_value = _definition()
        self.service.assessments_repo.list_published_aveli_conduct_questions.return_value = [
            {"id": "aveli-1"},
            {"id": "aveli-2"},
        ]

    def test_served_projection_maps_boolean_order_and_never_copies_private_fields(self):
        for kind, options, displayed in (
            ("single", ["a", "b", "c", "d"], ["a", "b", "c", "d"]),
            ("multi", ["a", "b", "c", "d"], ["a", "b", "c", "d"]),
            ("boolean", [False, True], ["Falskt", "Sant"]),
            ("boolean", [True, False], ["Sant", "Falskt"]),
        ):
            with self.subTest(kind=kind, options=options):
                question = {
                    "id": "question",
                    "n": 3,
                    "kind": kind,
                    "prompt": "Vilket?",
                    "options": options,
                    "authority": "teacher",
                    "correct": [1],
                    "explanation": "Private explanation",
                    "source_block_ref": {"block": 0},
                }
                before = deepcopy(question)
                actual = self.service.question_payload(question)
                self.assertEqual(actual["options"], displayed)
                self.assertEqual(actual["kind"], kind)
                self.assertEqual(actual["n"], 3)
                self.assertEqual(
                    actual["presentation"]["help"],
                    "Markera alla alternativ som stämmer." if kind == "multi" else "Välj ett alternativ.",
                )
                self.assertFalse({"correct", "explanation", "source_block_ref"} & actual.keys())
                self.assertEqual(question, before)

    async def test_course_order_uses_gate_ordinal_and_version_set_placement(self):
        self.lessons.append(_lesson("later-added", position=40, title="Senare lektion"))
        rows = [
            {
                "assessment": _assessment("course-test", scope="course", lesson_id=None),
                "version": _version(),
                "state": "ready",
                "items": [],
                "passed_attempt": None,
            },
            {
                "assessment": _assessment(),
                "version": _version(),
                "state": "locked",
                "items": [{"kind": "lesson", "id": "lesson-b", "state": "not_completed", "title": None}],
                "passed_attempt": None,
            },
        ]
        self.service.gate.project_course_assessments.return_value = rows
        original = deepcopy(rows)
        result = await self.service.course_rows(user_id="learner-a", course_id="course-a")
        self.assertEqual([row["assessment"]["id"] for row in result], ["course-test", "sub-a"])
        # Include the step number in the assessment row and introduction.
        self.assertEqual(result[0]["presentation"]["title"], "Delprov för steg 1 · 3 frågor")
        self.assertEqual(result[0]["presentation"]["intro_title"], "Delprov för steg 1")
        self.assertEqual(
            result[0]["presentation"]["purpose"],
            (
                "Delprovet visar att du har tagit till dig steget. Aktiva publicerade delprov ska vara "
                "godkända före slutprovet."
            ),
        )
        self.assertEqual(result[0]["after_lesson_position"], 7)
        self.assertEqual(result[0]["step_number"], 1)
        self.assertNotIn("purpose", result[1]["presentation"])
        self.assertIsNone(result[1]["step_number"])
        self.assertEqual(result[1]["presentation"]["title"], "Delprov 2 · efter lektion 3 · 3 frågor")
        self.assertEqual(result[1]["presentation"]["status"], "Låst · markera lektion 7 som klar först")
        self.assertEqual(result[1]["items"][0]["title"], "Det svåra samtalet")
        self.assertEqual(result[1]["items"][0]["presentation"]["status"], "Inte klar")
        self.assertEqual(rows, original)
        self.assertNotIn("operator_approved_by", result[0]["version"])
        self.assertNotIn("author_user_id", result[0]["assessment"])

    async def test_course_subtest_lock_counts_the_lessons_left_in_the_step(self):
        # Law 11 as amended (ACA02 §4.4): the course sub-test's own lesson set; `kvar` is
        # the lesson items without completion evidence, not a lesson position (DCTA02 §3).
        items = [
            {"kind": "lesson", "id": "lesson-a", "state": "not_completed", "title": None},
            {"kind": "lesson", "id": "lesson-b", "state": "locked", "title": None},
        ]
        self.service.gate.project_course_assessments.return_value = [
            {
                "assessment": _assessment("course-test", scope="course", lesson_id=None),
                "version": _version(),
                "state": "locked",
                "items": items,
                "passed_attempt": None,
            },
        ]
        self.service.assessments_repo.family_facts.return_value = _family_facts(step=2, steps=3, last="course-c")
        [row] = await self.service.course_rows(user_id="learner-a", course_id="course-a")
        self.assertEqual(row["presentation"]["title"], "Delprov för steg 2 · 3 frågor")
        self.assertEqual(row["presentation"]["status"], "Låst · lektioner kvar i steget: 2")
        self.assertEqual(row["step_number"], 2)
        self.service.assessments_repo.family_facts.assert_awaited_once_with(course_id="course-a")
        # Facts handed in by the route are used as they stand, without a second read.
        self.service.assessments_repo.family_facts.reset_mock()
        [row] = await self.service.course_rows(
            user_id="learner-a",
            course_id="course-a",
            family=_family_facts(step=3, steps=3, last="course-c"),
        )
        self.assertEqual(row["presentation"]["status"], "Låst · lektioner kvar i steget: 2")
        self.assertEqual(row["presentation"]["intro_title"], "Delprov för steg 3")
        self.service.assessments_repo.family_facts.assert_not_awaited()
        # A course that is no step (hidden, or outside a family) keeps today's words.
        for facts in (_family_facts(step=None, steps=2), {"course_family_id": None, "premium_step": None}):
            with self.subTest(facts=facts):
                [row] = await self.service.course_rows(user_id="learner-a", course_id="course-a", family=facts)
                self.assertEqual(row["presentation"]["title"], "Delprov 1 · efter lektion 7 · 3 frågor")
                self.assertEqual(row["presentation"]["status"], "Låst · markera lektion 3 som klar först")
                self.assertNotIn("purpose", row["presentation"])
                self.assertIsNone(row["step_number"])

    def _rows(self, *states):
        return [
            {"assessment": {"id": f"test-{n}", "scope": scope}, "state": state}
            for n, (scope, state) in enumerate(states, start=1)
        ]

    async def test_pointer_is_hidden_while_the_diploma_test_is_unpublished(self):
        rows = self._rows(("course", "locked"), ("lesson", "locked"))
        pointer = await self.service.diploma_pointer(facts=_family_facts(), rows=rows)
        self.assertEqual(pointer["exists"], True)
        self.assertEqual(pointer["published"], False)
        self.assertEqual(pointer["subtests_remaining_in_course"], 2)
        self.assertEqual(pointer["step_end_target"], {"kind": "none", "assessment_id": None})
        self.assertEqual(pointer["presentation"], {})
        self.assertEqual(
            (pointer["last_step_index"], pointer["last_course_id"], pointer["last_course_title"]),
            (2, "course-b", "Kurs B"),
        )
        self.assertEqual(pointer["this_step_index"], 1)
        self.service.assessments_repo.latest_published_version.assert_awaited_once_with(assessment_id="diploma-a")
        # No diploma test at all, and a course outside a family.
        none = await self.service.diploma_pointer(facts=_family_facts(diploma=False), rows=rows)
        self.assertEqual((none["exists"], none["published"], none["presentation"]), (False, False, {}))
        self.assertIsNone(await self.service.diploma_pointer(facts={"course_family_id": None}, rows=rows))
        self.assertNotIn("Förslag som inte får läcka", json.dumps(pointer, default=str))

    async def test_pointer_row_and_step_end_follow_the_published_test_and_the_subtests(self):
        self.service.assessments_repo.latest_published_version.return_value = _version()
        # Count both outstanding course and lesson assessments on the first step.
        pointer = await self.service.diploma_pointer(
            facts=_family_facts(),
            rows=self._rows(("lesson", "locked"), ("course", "ready")),
        )
        self.assertEqual(pointer["published"], True)
        self.assertEqual(pointer["step_end_target"], {"kind": "subtest", "assessment_id": "test-2"})
        self.assertEqual(
            pointer["presentation"],
            {
                "row": "Slutprov efter steg 2 · Delprov kvar i det här steget: 2",
                "step_end": "Gör delprovet för steg 1",
            },
        )
        # Every sub-test passed in a step that is not last: the row stays, the reference goes.
        done = await self.service.diploma_pointer(
            facts=_family_facts(),
            rows=self._rows(("lesson", "passed"), ("course", "passed")),
        )
        self.assertEqual(done["subtests_remaining_in_course"], 0)
        self.assertEqual(done["step_end_target"]["kind"], "none")
        self.assertEqual(done["presentation"], {"row": "Slutprov efter steg 2 · Delprov kvar i det här steget: 0"})
        # The last course: its own sub-test first, then the diploma test; no pointer row.
        last = _family_facts(step=2, steps=2, last="course-b")
        first = await self.service.diploma_pointer(facts=last, rows=self._rows(("course", "locked")))
        self.assertEqual(first["step_end_target"], {"kind": "subtest", "assessment_id": "test-1"})
        self.assertEqual(first["presentation"], {"step_end": "Gör delprovet för steg 2"})
        then = await self.service.diploma_pointer(facts=last, rows=self._rows(("course", "passed")))
        self.assertEqual(then["step_end_target"], {"kind": "diploma", "assessment_id": "diploma-a"})
        self.assertEqual(then["presentation"], {"step_end": "Nu väntar slutprovet"})
        self.assertEqual(then["this_step_index"], 2)
        # The intro course or a hidden course is no step: facts, but no row and no reference.
        intro = await self.service.diploma_pointer(facts=_family_facts(step=None), rows=[])
        self.assertEqual(
            (intro["published"], intro["this_step_index"], intro["step_end_target"]["kind"]), (True, None, "none")
        )
        self.assertEqual(intro["presentation"], {})

    async def test_passed_row_uses_attempt_score_count_and_swedish_date_even_after_retirement(self):
        passed = {
            "id": "passed-old",
            "correct_count": 8,
            "question_count": 8,
            "submitted_at": datetime(2026, 9, 22, 22, 30, tzinfo=timezone.utc),
        }
        self.service.gate.project_course_assessments.return_value = [
            {
                "assessment": _assessment(),
                "version": {**_version(), "retired_at": datetime.now(timezone.utc)},
                "state": "passed",
                "items": [],
                "passed_attempt": passed,
            }
        ]
        result = (await self.service.course_rows(user_id="learner-a", course_id="course-a"))[0]
        self.assertEqual(result["presentation"]["status"], "Klart · 8 av 8 rätt · 23 september 2026")
        self.assertEqual(result["correct_count"], 8)
        self.assertEqual(result["passed_at"], passed["submitted_at"])

    async def test_retired_row_is_explicit_without_fabricated_locked_lesson(self):
        self.service.gate.project_course_assessments.return_value = [
            {
                "assessment": _assessment(),
                "version": _version(),
                "state": "locked",
                "passed_attempt": None,
                "items": [{"kind": "subtest", "id": "sub-a", "state": "must_republish", "title": "Lärarens delprov"}],
            }
        ]
        row = (await self.service.course_rows(user_id="learner-a", course_id="course-a"))[0]
        self.assertEqual(row["presentation"]["status"], "Stängt · läraren publicerar en ny version")

    async def test_missing_wrong_course_or_zero_position_never_becomes_fallback_placement(self):
        row = {
            "assessment": _assessment(),
            "version": _version(lessons=["lesson-a"]),
            "state": "ready",
            "items": [],
            "passed_attempt": None,
        }
        self.service.gate.project_course_assessments.return_value = [row]
        for lessons in ([], [_lesson(course_id="unrelated-course")], [_lesson(position=0)], [_lesson(position=None)]):
            with self.subTest(lessons=lessons):
                self.lessons = lessons
                with self.assertRaises(presentation.TextCatalogError):
                    await self.service.course_rows(user_id="learner-a", course_id="course-a")

    async def test_absent_family_has_no_diploma_payload(self):
        self.assertIsNone(await self.service.diploma_gate_payload(user_id="learner-a", course_family_id="family-a"))
        self.service.credentials_repo.get_definition.assert_not_awaited()

    async def test_title_requires_both_approval_and_recorded_candidate_reading(self):
        for approved, reviewed in ((False, False), (False, True), (True, False), (True, True)):
            with self.subTest(approved=approved, reviewed=reviewed):
                self.service.credentials_repo.get_definition.return_value = _definition(approved=approved)
                self.service.gate.project_diploma_gate.return_value = _gate(
                    state="ready" if approved and reviewed else "locked",
                    learner_state="ready",
                    readiness="ready" if approved and reviewed else "blocked",
                    reviewed=reviewed,
                )
                result = await self.service.diploma_gate_payload(user_id="learner-a", course_family_id="family-a")
                encoded = json.dumps(result, ensure_ascii=False, default=str)
                self.assertNotIn("Förslag som inte får läcka", encoded)
                self.assertNotIn("private-reviewer", encoded)
                self.assertNotIn("private-title-reviewer", encoded)
                if approved and reviewed:
                    self.assertEqual(result["presentation"]["title"], "Slutprov")
                    self.assertEqual(result["assessment"]["title"], "Samtalsledare")
                else:
                    self.assertNotIn("Samtalsledare", encoded)
                    self.assertEqual(result["presentation"]["title"], "Slutprov")
                    self.assertEqual(result["assessment"]["title"], "Slutprov")
                    self.assertIsNone(result["credential_title"])
                    self.assertEqual(result["learner_state"], "ready")
                    self.assertEqual(result["checklist"], [])
                    self.assertEqual(result["presentation"]["status"], "Slutprovet är inte redo ännu")

    async def test_complete_draw_and_intro_come_from_teacher_and_published_aveli_parts(self):
        self.service.gate.project_diploma_gate.return_value = _gate()
        result = await self.service.diploma_gate_payload(user_id="learner-a", course_family_id="family-a")
        self.assertEqual(result["draw_size"], 5)
        self.assertEqual(result["presentation"]["status"], "Redo · 5 frågor · alla rätt krävs")
        # ACA02 §5.10 (DCTA02 §3): the teacher's questions and Aveli's are two facts.
        self.assertIn("3 frågor från hela utbildningen och 2 frågor från Aveli", result["presentation"]["intro_body"])
        self.assertIn("24 timmar", result["presentation"]["intro_body"])
        self.assertEqual(result["presentation"]["examiner"], "Examinator: Examinator Frida")
        self.assertNotIn("conduct_text_version", result)

    async def test_checklist_counts_and_states_are_separate_from_administration(self):
        checklist = [
            {
                "course_id": "course-a",
                "title": "Lärarens kurs",
                "items": [
                    {"kind": "lesson", "id": "lesson-a", "state": "cannot_complete", "title": None},
                    {"kind": "lesson", "id": "lesson-b", "state": "locked", "title": None},
                    {"kind": "subtest", "id": "sub-a", "state": "not_completed", "title": "Prov A"},
                ],
            }
        ]
        projected = _gate(state="locked", checklist=checklist)
        self.service.gate.project_diploma_gate.return_value = projected
        result = await self.service.diploma_gate_payload(user_id="learner-a", course_family_id="family-a")
        self.assertEqual(result["missing_counts"], {"lessons": 2, "subtests": 1})
        self.assertEqual(result["presentation"]["status"], "Låst · Lektioner kvar: 2 · Delprov kvar: 1")
        self.assertEqual(
            result["checklist"][0]["items"][0]["presentation"]["status"], "Lektionsinnehåll saknas. Kontakta läraren."
        )
        projected["issuance_readiness"] = {
            "state": "blocked",
            "refusals": [{"code": "signature_missing", "facts": {}, "message": "Examinatorns signatur saknas."}],
        }
        blocked = await self.service.diploma_gate_payload(user_id="learner-a", course_family_id="family-a")
        self.assertEqual(blocked["checklist"], result["checklist"])
        self.assertEqual(blocked["missing_counts"], result["missing_counts"])
        self.assertEqual(blocked["presentation"]["status"], "Slutprovet är inte redo ännu")

    async def test_ineligible_family_has_a_status_without_new_learner_obligations(self):
        for count in (0, 1):
            with self.subTest(current_premium_courses=count):
                projected = {
                    **_gate(state="locked"),
                    "family_eligible": False,
                    "family_step_count": count,
                }
                self.service.gate.project_diploma_gate.return_value = projected
                result = await self.service.diploma_gate_payload(user_id="learner-a", course_family_id="family-a")
                self.assertEqual(result["state"], "locked")
                self.assertFalse(result["family_eligible"])
                self.assertEqual(result["family_step_count"], count)
                self.assertEqual(result["issuance_readiness"], {"state": "ready", "refusals": []})
                self.assertEqual(result["checklist"], [])
                self.assertEqual(result["missing_counts"], {"lessons": 0, "subtests": 0})
                self.assertEqual(result["presentation"]["status"], "Slutprovet är inte redo ännu")

        self.service.gate.project_diploma_gate.return_value = _gate()
        ready = await self.service.diploma_gate_payload(user_id="learner-a", course_family_id="family-a")
        self.assertEqual(ready["state"], "ready")
        self.assertTrue(ready["family_eligible"])
        self.assertEqual(ready["family_step_count"], 2)

    async def test_passed_diploma_uses_issued_snapshot_version_and_title(self):
        projected = _gate(state="passed", readiness="blocked", reviewed=False)
        projected.update(family_eligible=False, family_step_count=0)
        projected["version"] = _version(9, reviewed=False)
        projected["passed_attempt"] = {
            "id": "original-attempt",
            "version_id": "version-1",
            "submitted_at": datetime(2026, 9, 22, 22, 29, tzinfo=timezone.utc),
        }
        self.service.gate.project_diploma_gate.return_value = projected
        self.service.credentials_repo.get_definition.return_value = {
            **_definition(approved=False),
            "title": "Hemligt nytt förslag",
        }
        issued = _issued_summary()
        self.service.assessment_attempt_service.read_result.return_value = {
            "scope": "family", "attempt_id": "original-attempt", "passed": True,
            "credential": issued,
            "diploma_progress": {"state": "issued", "qualification_round_ref": None, "requirements_version_ref": None},
            "diploma_actions": [],
        }
        self.service.credentials_repo.get_credential_by_attempt.return_value = {
            **issued,
            "id": "issued-a",
            "assessment_version_id": "version-1",
            "user_id": "learner-a",
            "assessment_attempt_id": "original-attempt",
            "course_family_id": "family-a",
        }
        self.service.assessments_repo.get_version.return_value = {**_version(1), "assessment_id": "diploma-a"}
        result = await self.service.diploma_gate_payload(user_id="learner-a", course_family_id="family-a")
        self.service.assessment_attempt_service.read_result.assert_awaited_once_with(
            user_id="learner-a", attempt_id="original-attempt"
        )
        self.service.credentials_repo.get_credential_by_attempt.assert_awaited_once_with(attempt_id="original-attempt")
        self.service.assessments_repo.get_version.assert_awaited_once_with(version_id="version-1")
        self.assertEqual(result["version"]["version"], 9)
        self.assertEqual(result["credential"]["assessment_version"], 1)
        self.assertEqual(
            result["credential"]["presentation"]["issued_by"], "Utfärdat av Aveli den 23 september 2026, provversion 1"
        )
        label = (
            "Diplomerad Samtalsledare. Diplom utfärdat av Aveli 23 september 2026, provversion 1. "
            "Diplomnummer AV-2026-000123."
        )
        self.assertEqual(result["presentation"]["status"], label)
        self.assertEqual(result["presentation"]["title"], label)
        self.assertEqual(result["credential_title"], "Samtalsledare")
        self.assertEqual(result["examiner_signature_name"], "Examinator Frida")
        self.assertEqual(result["state"], "passed")
        self.assertFalse(result["family_eligible"])
        self.assertNotIn("Hemligt nytt förslag", json.dumps(result, default=str))
        self.assertNotIn("learner-a", json.dumps(result, default=str))
        self.service.credentials_repo.get_definition.assert_not_awaited()
        for definition in (None, {**_definition(), "title": "", "examiner_signature_name": ""}):
            with self.subTest(definition=definition):
                self.service.credentials_repo.get_definition.return_value = definition
                reread = await self.service.diploma_gate_payload(user_id="learner-a", course_family_id="family-a")
                self.assertEqual(reread, result)
        self.service.credentials_repo.get_definition.assert_not_awaited()

    async def test_passed_gate_preserves_canonical_pending_pin_without_issuance(self):
        projected = _gate(state="passed", readiness="blocked", reviewed=False)
        projected["version"] = _version(9, reviewed=False)
        projected["passed_attempt"] = {
            "id": "original-attempt", "version_id": "version-1",
            "submitted_at": datetime(2026, 9, 22, 22, 29, tzinfo=timezone.utc),
        }
        original = {
            "scope": "family", "attempt_id": "original-attempt", "passed": True, "credential": None,
            "diploma_progress": {
                "state": "pending_practice", "qualification_round_ref": "original-round",
                "requirements_version_ref": "original-requirements-version",
            },
            "diploma_actions": [{
                "kind": "view_requirements",
                "target": {
                    "course_family_id": "family-a", "qualification_round_ref": "original-round",
                    "requirements_version_ref": "original-requirements-version",
                },
                "presentation": {"label": "Visa diplomeringskraven"},
            }],
        }
        preserved = deepcopy(original)
        self.service.gate.project_diploma_gate.return_value = projected
        self.service.assessment_attempt_service.read_result.return_value = original
        result = await self.service.diploma_gate_payload(user_id="learner-a", course_family_id="family-a")
        self.service.assessment_attempt_service.read_result.assert_awaited_once_with(
            user_id="learner-a", attempt_id="original-attempt"
        )
        self.assertEqual(result["version"]["version"], 9)
        self.assertEqual(result["diploma_progress"], original["diploma_progress"])
        self.assertEqual(result["diploma_actions"], original["diploma_actions"])
        self.assertIsNone(result["credential"])
        self.assertIsNone(result["credential_title"])
        self.assertEqual(result["passed_at"], projected["passed_attempt"]["submitted_at"])
        self.assertEqual(
            result["presentation"]["status"],
            presentation.render_text("assessment.learner.gate.row.passed_pending"),
        )
        self.assertNotIn("examiner_signature_name", result)
        self.assertEqual(original, preserved)
        self.service.credentials_repo.get_definition.assert_not_awaited()
        self.service.credentials_repo.get_credential_by_attempt.assert_not_awaited()
        self.service.assessments_repo.get_version.assert_not_awaited()

    async def test_cooldown_uses_latest_failure_across_versions(self):
        self.service.gate.project_diploma_gate.return_value = _gate()
        last = datetime(2099, 9, 23, 11, 5, tzinfo=timezone.utc)
        self.service.attempts_repo.list_attempts_for_assessment.return_value = [
            {"passed": False, "submitted_at": last - timedelta(days=2)},
            {"passed": None, "submitted_at": None},
            {"passed": False, "submitted_at": last},
        ]
        result = await self.service.diploma_gate_payload(user_id="learner-a", course_family_id="family-a")
        self.assertEqual(result["next_attempt_at"], last + timedelta(hours=24))
        self.assertEqual(result["presentation"]["cooldown"], "Nästa försök: 24 september 2099 kl. 13.05 (svensk tid)")

    async def test_wrong_item_uses_authorized_lesson_title_without_mutating_machine_facts(self):
        identity = str(uuid4())
        self.lessons.append(
            {
                **_lesson(identity, title="Det svåra samtalet"),
                "content_document": {
                    "blocks": [{"id": "earlier", "type": "paragraph"}, {"id": "block-a", "type": "paragraph"}],
                },
            }
        )
        source = {
            "position": 2,
            "question_id": "question-a",
            "lesson_id": identity,
            "source_block_ref": {"lesson_id": identity, "block_id": "block-a"},
            "explanation": "Lärarens förklaring",
        }
        result = {
            "scope": "subtest",
            "attempt_id": "attempt-a",
            "submitted_at": datetime.now(timezone.utc),
            "passed": False,
            "correct_count": 2,
            "question_count": 3,
            "wrong_positions": [source],
        }
        original = deepcopy(result)
        payload = await self.service.result_payload(result, assessment=_assessment())
        self.assertEqual(payload["presentation"]["title"], "2 av 3 rätt.")
        self.assertEqual(
            payload["wrong_positions"][0]["presentation"]["label"], "Fråga 2 · Det svåra samtalet · block 2"
        )
        for name, value in source.items():
            self.assertEqual(payload["wrong_positions"][0][name], value)
        self.assertEqual(result, original)

    async def test_wrong_item_missing_foreign_or_blank_source_fails_closed(self):
        result = {
            "scope": "subtest",
            "passed": False,
            "correct_count": 0,
            "question_count": 1,
            "wrong_positions": [{"position": 1, "lesson_id": "lesson-a"}],
        }
        for lessons in ([], [_lesson(course_id="foreign")], [_lesson(title=" ")]):
            with self.subTest(lessons=lessons):
                self.lessons = lessons
                with self.assertRaises(presentation.TextCatalogError):
                    await self.service.result_payload(result, assessment=_assessment())

    async def test_diploma_failure_has_backend_percentage_and_swedish_retry_time_only(self):
        result = {
            "scope": "family",
            "attempt_id": "attempt-a",
            "passed": False,
            "percent_correct": 75,
            "next_attempt_at": datetime(2026, 10, 25, 1, 30, tzinfo=timezone.utc),
        }
        payload = await self.service.result_payload(result, assessment=_assessment(scope="family"))
        self.assertEqual(
            payload["presentation"],
            {
                "title": "75 % rätt.",
                "body": "Alla rätt krävs. Du kan göra om provet 25 oktober 2026 kl. 02.30 (svensk tid).",
            },
        )
        self.assertNotIn("wrong_positions", payload)
        self.assertEqual({key: payload[key] for key in result}, result)

    async def test_issued_profile_action_tracks_canonical_lighting(self):
        result = {"scope": "family", "passed": True, "percent_correct": 100, "credential": _issued_summary()}
        for lit in (False, True):
            with self.subTest(lit=lit):
                self.service.badge_projection_service.SURFACE_LIT = lit
                payload = await self.service.result_payload(result, assessment=_assessment(scope="family"))
                self.assertIs(payload["profile_action_available"], lit)
                self.assertIs(payload["credential"]["profile_action_available"], lit)
                self.assertEqual(
                    payload["presentation"]["profile_hint"],
                    (
                        "Märket kan visas på din profil om du vill."
                        if lit
                        else "Du kan välja att visa diplommärket när märken blir tillgängliga i din profil."
                    ),
                )
                self.assertEqual(payload["presentation"]["title"], "Du är nu Diplomerad Samtalsledare.")
                self.assertEqual(payload["credential"]["credential_number"], "AV-2026-000123")

    async def test_passed_diploma_without_issuance_does_not_make_success_copy(self):
        with self.assertRaises(presentation.TextCatalogError):
            await self.service.result_payload(
                {"scope": "family", "passed": True, "credential": None}, assessment=_assessment(scope="family")
            )

    async def test_revoked_diploma_preserves_pass_and_original_without_active_copy(self):
        credential = {**_issued_summary(), "status": "revoked"}
        result = {"scope": "family", "passed": True, "percent_correct": 100, "credential": credential}
        self.service.badge_projection_service.SURFACE_LIT = True
        rendered = await self.service.result_payload(result, assessment=_assessment(scope="family"))
        self.assertTrue(rendered["passed"])
        self.assertEqual(rendered["percent_correct"], 100)
        self.assertFalse(rendered["profile_action_available"])
        self.assertFalse(rendered["credential"]["profile_action_available"])
        self.assertEqual(
            rendered["presentation"],
            {
                "title": "Diplomet är återkallat",
                "body": "Det här diplomet gäller inte längre. Det tidigare provresultatet finns kvar.",
                ("record"): (
                    "Diplomerad Samtalsledare. Diplom utfärdat av Aveli 23 september 2026, provversion 1. "
                    "Diplomnummer AV-2026-000123."
                ),
            },
        )
        self.assertEqual({key: rendered["credential"][key] for key in credential}, credential)

    async def test_incomplete_or_unknown_credential_never_reaches_result_presentation(self):
        for field in _issued_summary():
            for status in ("active", "revoked"):
                credential = {**_issued_summary(), "status": status}
                del credential[field]
                with self.subTest(field=field, status=status), self.assertRaises(presentation.TextCatalogError):
                    await self.service.result_payload(
                        {"scope": "family", "passed": True, "credential": credential},
                        assessment=_assessment(scope="family"),
                    )
        for field, value in (
            ("status", "unknown"),
            ("status", {}),
            ("assessment_version", True),
            ("assessment_version", 0),
            ("issued_by_authority", "other"),
            ("issued_at", "invalid"),
            ("title", " "),
            ("credential_id", ""),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(presentation.TextCatalogError):
                await self.service.result_payload(
                    {"scope": "family", "passed": True, "credential": {**_issued_summary(), field: value}},
                    assessment=_assessment(scope="family"),
                )


if __name__ == "__main__":
    unittest.main()


class StudioGenerationStartTests(unittest.TestCase):
    def test_empty_textless_full_and_active_have_distinct_explanations(self):
        from app.services.studio_assessment_presentation_service import generation_gate_presentation
        def reason(targets, **extra):
            return generation_gate_presentation({"can_generate": False, "targets": targets, **extra})["blocked"]
        self.assertIn("Skapa ett provutkast", reason([]))
        self.assertIn("saknar tillräcklig lektionstext", reason([{"need": 0, "text_lessons": 0}]))
        self.assertIn("uppfyller sina minimiantal", reason([{"need": 0, "text_lessons": 2}]))
        self.assertIn("pågår redan i Healing", reason([], active_run={"course_title": "Healing"}))
        self.assertNotIn("blocked", generation_gate_presentation({"can_generate": True}))
