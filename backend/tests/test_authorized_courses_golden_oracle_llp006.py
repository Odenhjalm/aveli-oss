from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

import pytest

from app.services import classroom_projection_service as projection_service
from app.services import courses_service


pytestmark = pytest.mark.anyio("asyncio")

USER_ID = "11111111-1111-1111-1111-111111111111"
GROUP_ID = "22222222-2222-2222-2222-222222222222"


# --- The eight facts, as fixtures --------------------------------------------


@dataclass
class CourseFacts:
    """Everything the path can learn about one course, per Step 0's table."""

    course_id: str
    slug: str
    title: str
    group_position: int
    required_enrollment_source: str = "purchase"
    visibility: str = "public"
    content_ready: bool = True
    course_group_id: str = GROUP_ID
    # Fact 2 / 6: the same enrollment, in the two shapes the two readers want.
    enrollment: dict[str, Any] | None = None
    entry_enrollment: dict[str, Any] | None = None
    # Fact 8: the intro end-state derivation (V2_0146), conditional.
    intro_end_state: dict[str, Any] | None = None
    lessons: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class UserFacts:
    """The two facts that are per user and were being read per course."""

    selection_locked: bool = False
    intro_drip_state: dict[str, Any] = field(
        default_factory=lambda: {
            "is_in_any_intro_drip": False,
            "active_course_id": None,
        }
    )


class FactSource:
    """Serves the eight facts and counts every read, by fact number."""

    def __init__(self, courses: list[CourseFacts], user: UserFacts) -> None:
        self._by_id = {course.course_id: course for course in courses}
        self._user = user
        self.reads: dict[str, int] = {
            "1_course_row": 0,
            "2_enrollment": 0,
            "3_intro_selection_lock": 0,
            "4_entry_view_base": 0,
            "5_lessons": 0,
            "6_entry_enrollment": 0,
            "7_intro_drip_state": 0,
            "8_intro_end_state": 0,
        }

    @property
    def total_reads(self) -> int:
        return sum(self.reads.values())

    def _course(self, course_id_or_slug: str) -> CourseFacts | None:
        by_id = self._by_id.get(str(course_id_or_slug).strip())
        if by_id is not None:
            return by_id
        for course in self._by_id.values():
            if course.slug == str(course_id_or_slug).strip():
                return course
        return None

    def _course_row(self, course: CourseFacts) -> dict[str, Any]:
        return {
            "id": course.course_id,
            "slug": course.slug,
            "title": course.title,
            "group_position": course.group_position,
            "course_group_id": course.course_group_id,
            "required_enrollment_source": course.required_enrollment_source,
            "visibility": course.visibility,
            "content_ready": course.content_ready,
            "sellable": course.required_enrollment_source == "purchase",
            "price_amount_cents": (
                1000 if course.required_enrollment_source == "purchase" else None
            ),
            "price_currency": "SEK",
            "active_stripe_price_id": None,
            "cover_media_id": None,
            "description": "Backend-authored description.",
        }

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        source = self

        async def fake_fetch_course(*, course_id=None, slug=None, conn=None):
            del conn
            source.reads["1_course_row"] += 1
            course = source._course(course_id or slug or "")
            if course is None:
                return None
            row = source._course_row(course)
            courses_service.attach_course_access_model(row)
            return row

        async def fake_get_course_enrollment(user_id, course_id, *, conn=None):
            del user_id, conn
            source.reads["2_enrollment"] += 1
            course = source._course(course_id)
            return None if course is None else course.enrollment

        async def fake_read_intro_selection_lock(*, user_id, teacher_id=None, conn=None):
            del user_id, teacher_id, conn
            source.reads["3_intro_selection_lock"] += 1
            return {
                "selection_locked": source._user.selection_locked,
                "selection_lock_reason": None,
                "eligible_courses": [],
            }

        async def fake_get_course_entry_view_base(course_id_or_slug):
            source.reads["4_entry_view_base"] += 1
            course = source._course(course_id_or_slug)
            return None if course is None else source._course_row(course)

        async def fake_list_course_entry_lessons(course_id, *, user_id=None):
            del user_id
            source.reads["5_lessons"] += 1
            course = source._course(course_id)
            return [] if course is None else list(course.lessons)

        async def fake_get_course_entry_enrollment(user_id, course_id, *, conn=None):
            del user_id, conn
            source.reads["6_entry_enrollment"] += 1
            course = source._course(course_id)
            return None if course is None else course.entry_enrollment

        async def fake_get_active_intro_drip_state(user_id, *, conn=None):
            del user_id, conn
            source.reads["7_intro_drip_state"] += 1
            return dict(source._user.intro_drip_state)

        async def fake_get_intro_enrollment_end_state(*, user_id, course_id, conn=None):
            del user_id, conn
            source.reads["8_intro_end_state"] += 1
            course = source._course(course_id)
            return None if course is None else course.intro_end_state

        async def fake_resolve_course_cover(**kwargs):
            del kwargs
            return None

        async def fake_fetch_courses_by_ids(course_ids, *, conn=None):
            del conn
            source.reads["1_course_row"] += 1
            found = {}
            for course_id in course_ids:
                course = source._course(course_id)
                if course is None:
                    continue
                row = source._course_row(course)
                courses_service.attach_course_access_model(row)
                found[str(course.course_id)] = row
            return found

        async def fake_get_course_enrollments_for_courses(
            user_id, course_ids, *, conn=None
        ):
            del user_id, conn
            source.reads["2_enrollment"] += 1
            found = {}
            for course_id in course_ids:
                course = source._course(course_id)
                if course is None or course.enrollment is None:
                    continue
                found[str(course.course_id)] = course.enrollment
            return found

        async def fake_list_course_entry_view_bases(course_ids, *, conn=None):
            del conn
            source.reads["4_entry_view_base"] += 1
            bases = []
            for course_id in course_ids:
                course = source._course(course_id)
                if course is None:
                    continue
                bases.append(source._course_row(course))
            return bases

        async def fake_list_course_entry_lessons_for_courses(
            course_ids, *, user_id=None, conn=None
        ):
            del user_id, conn
            source.reads["5_lessons"] += 1
            grouped = {}
            for course_id in course_ids:
                course = source._course(course_id)
                grouped[str(course_id)] = (
                    [] if course is None else list(course.lessons)
                )
            return grouped

        async def fake_list_course_entry_enrollments(
            user_id, course_ids, *, conn=None
        ):
            del user_id, conn
            source.reads["6_entry_enrollment"] += 1
            found = {}
            for course_id in course_ids:
                course = source._course(course_id)
                if course is None or course.entry_enrollment is None:
                    continue
                found[str(course.course_id)] = course.entry_enrollment
            return found

        async def fake_list_intro_enrollment_end_states(
            *, user_id, course_ids, conn=None
        ):
            del user_id, conn
            source.reads["8_intro_end_state"] += 1
            found = {}
            for course_id in course_ids:
                course = source._course(course_id)
                if course is None or course.intro_end_state is None:
                    continue
                found[str(course.course_id)] = course.intro_end_state
            return found

        monkeypatch.setattr(
            courses_service, "fetch_course", fake_fetch_course, raising=True
        )
        for name, fake in (
            ("fetch_courses_by_ids", fake_fetch_courses_by_ids),
            (
                "get_course_enrollments_for_courses",
                fake_get_course_enrollments_for_courses,
            ),
        ):
            if hasattr(courses_service, name):
                monkeypatch.setattr(courses_service, name, fake, raising=True)
        monkeypatch.setattr(
            courses_service,
            "get_course_enrollment",
            fake_get_course_enrollment,
            raising=True,
        )
        monkeypatch.setattr(
            courses_service.intro_selection_state,
            "read_intro_selection_lock",
            fake_read_intro_selection_lock,
            raising=True,
        )
        for name, fake in (
            ("get_course_entry_view_base", fake_get_course_entry_view_base),
            ("list_course_entry_lessons", fake_list_course_entry_lessons),
            ("get_course_entry_enrollment", fake_get_course_entry_enrollment),
            ("get_active_intro_drip_state", fake_get_active_intro_drip_state),
            ("get_intro_enrollment_end_state", fake_get_intro_enrollment_end_state),
        ):
            monkeypatch.setattr(
                courses_service.courses_repo, name, fake, raising=True
            )
        # The batch shapes are patched **if the implementation under test has
        # them**. That is not laxity, it is the harness's job: a golden is
        # harvested from the implementation as it stood *before* a change and
        # judged against it after, so this file is routinely run against a tree
        # that predates the batch reads. A fake for a function that does not
        # exist there is not an error. Nor can it hide a rename: an
        # un-intercepted batch read reaches the real repository, finds none of
        # these synthetic ids, and fails the comparison loudly.
        for name, fake in (
            ("list_course_entry_view_bases", fake_list_course_entry_view_bases),
            (
                "list_course_entry_lessons_for_courses",
                fake_list_course_entry_lessons_for_courses,
            ),
            ("list_course_entry_enrollments", fake_list_course_entry_enrollments),
            (
                "list_intro_enrollment_end_states",
                fake_list_intro_enrollment_end_states,
            ),
        ):
            if hasattr(courses_service.courses_repo, name):
                monkeypatch.setattr(
                    courses_service.courses_repo, name, fake, raising=True
                )
        monkeypatch.setattr(
            courses_service,
            "resolve_course_cover",
            fake_resolve_course_cover,
            raising=True,
        )


# --- The forms ----------------------------------------------------------------


def _lesson_uuid(course_id: str, index: int) -> str:
    """A stable UUID per (course, position) — the schema requires real UUIDs."""
    from uuid import NAMESPACE_URL, uuid5

    return str(uuid5(NAMESPACE_URL, f"llp006/{course_id}/lesson/{index}"))


def _lessons(course_id: str, count: int = 3, unlocked: int = 1):
    return [
        {
            "id": _lesson_uuid(course_id, index),
            "lesson_title": f"Lektion {index}",
            "position": index,
            "identity_access_granted": index <= unlocked,
        }
        for index in range(1, count + 1)
    ]


def _entry_enrollment(unlock_position: int = 1) -> dict[str, Any]:
    return {
        "enrollment_exists": True,
        "enrollment_id": "44444444-4444-4444-4444-444444444444",
        "granted_at": "2026-01-01T00:00:00Z",
        "drip_started_at": "2026-01-01T00:00:00Z",
        "current_unlock_position": unlock_position,
    }


COURSE_PURCHASED = "33333333-3333-3333-3333-333333333331"
COURSE_INTRO = "33333333-3333-3333-3333-333333333332"
COURSE_INTRO_DONE = "33333333-3333-3333-3333-333333333333"
COURSE_GRANT = "33333333-3333-3333-3333-333333333334"
COURSE_LOCKED = "33333333-3333-3333-3333-333333333335"
COURSE_HIDDEN = "33333333-3333-3333-3333-333333333336"
COURSE_TEACHER_PURCHASE = "33333333-3333-3333-3333-333333333337"
COURSE_TEACHER_INTRO = "33333333-3333-3333-3333-333333333338"
COURSE_TEACHER_INTRO_SECOND = "33333333-3333-3333-3333-333333333339"
COURSE_TEACHER_MANUAL_GRANT = "33333333-3333-3333-3333-33333333333a"


def _purchased(course_id: str = COURSE_PURCHASED, position: int = 1) -> CourseFacts:
    return CourseFacts(
        course_id=course_id,
        slug=f"kurs-{course_id[-4:]}",
        title="Köpt kurs",
        group_position=position,
        required_enrollment_source="purchase",
        enrollment={
            "id": "enrollment-purchase",
            "user_id": USER_ID,
            "course_id": course_id,
            "source": "purchase",
            "current_unlock_position": 1,
            "next_unlock_at": None,
        },
        entry_enrollment=_entry_enrollment(),
        lessons=_lessons(course_id),
    )


def _intro_running(course_id: str = COURSE_INTRO, position: int = 2) -> CourseFacts:
    return CourseFacts(
        course_id=course_id,
        slug=f"kurs-{course_id[-4:]}",
        title="Pågående introkurs",
        group_position=position,
        required_enrollment_source="intro",
        enrollment={
            "id": "enrollment-intro",
            "user_id": USER_ID,
            "course_id": course_id,
            "source": "intro",
            "current_unlock_position": 2,
            "next_unlock_at": "2026-09-01T00:00:00Z",
        },
        entry_enrollment=_entry_enrollment(2),
        lessons=_lessons(course_id, unlocked=2),
    )


def _intro_ended(course_id: str = COURSE_INTRO_DONE, position: int = 3) -> CourseFacts:
    course = _intro_running(course_id=course_id, position=position)
    course.title = "Avslutad introkurs"
    course.intro_end_state = {
        "course_ended": True,
        "ended_at": "2026-08-01T00:00:00Z",
        "reason_code": "intro_drip_completed",
    }
    course.entry_enrollment = _entry_enrollment(3)
    course.lessons = _lessons(course_id, unlocked=3)
    return course


def _direct_grant(course_id: str = COURSE_GRANT, position: int = 4) -> CourseFacts:
    course = _purchased(course_id=course_id, position=position)
    course.title = "Direct access grant"
    assert course.enrollment is not None
    course.enrollment["source"] = "direct_access_grant"
    return course


def _teacher_manual_grant(
    course_id: str = COURSE_TEACHER_MANUAL_GRANT, position: int = 1
) -> CourseFacts:
    course = _purchased(course_id=course_id, position=position)
    course.title = "Beviljad grant"
    assert course.enrollment is not None
    course.enrollment["source"] = "teacher_manual_grant"
    return course


def _no_access(course_id: str = COURSE_LOCKED, position: int = 5) -> CourseFacts:
    return CourseFacts(
        course_id=course_id,
        slug=f"kurs-{course_id[-4:]}",
        title="Utan access",
        group_position=position,
        required_enrollment_source="purchase",
        enrollment=None,
        entry_enrollment=None,
        lessons=_lessons(course_id, unlocked=0),
    )


def _hidden(course_id: str = COURSE_HIDDEN, position: int = 6) -> CourseFacts:
    course = _purchased(course_id=course_id, position=position)
    course.title = "Osynlig kurs"
    course.visibility = "private"
    return course


def _teacher_own_course(course: CourseFacts) -> CourseFacts:
    course.enrollment = None
    course.entry_enrollment = None
    course.intro_end_state = None
    course.lessons = _lessons(course.course_id, unlocked=0)
    return course


FORMS: dict[str, list[CourseFacts]] = {
    "purchased": [_purchased()],
    "intro_running": [_intro_running()],
    "intro_ended": [_intro_ended()],
    "direct_access_grant": [_direct_grant()],
    "teacher_manual_grant": [_teacher_manual_grant()],
    "no_access": [_no_access()],
    "hidden_course": [_hidden()],
    "mixed_four_course_room": [
        _purchased(position=1),
        _intro_running(position=2),
        _intro_ended(position=3),
        _direct_grant(position=4),
    ],
    "teacher_own_family": [
        _teacher_own_course(
            _purchased(course_id=COURSE_TEACHER_PURCHASE, position=1)
        ),
        _teacher_own_course(
            _intro_running(course_id=COURSE_TEACHER_INTRO, position=2)
        ),
        _teacher_own_course(
            _intro_running(course_id=COURSE_TEACHER_INTRO_SECOND, position=3)
        ),
    ],
}


# --- The capture --------------------------------------------------------------


def _serialize(result) -> Any:
    """Everything the path produces, with nothing summarised away."""
    if result is None:
        return None
    captured = []
    for item in result:
        payload = item.model_dump(mode="json")
        captured.append(payload)
    return captured


async def _capture(
    monkeypatch: pytest.MonkeyPatch,
    form_name: str,
) -> tuple[Any, dict[str, int]]:
    courses = FORMS[form_name]
    source = FactSource(courses, UserFacts())
    source.install(monkeypatch)
    rows = [
        {
            "id": course.course_id,
            "slug": course.slug,
            "title": course.title,
            "group_position": course.group_position,
        }
        for course in courses
    ]
    result = await projection_service._authorized_courses_for_subject(
        user_id=USER_ID,
        course_group_id=GROUP_ID,
        course_rows=rows,
    )
    return _serialize(result), dict(source.reads)


# --- The locked golden -------------------------------------------------------

GOLDEN_PATH = Path(__file__).with_name(
    "authorized_courses_golden_oracle_llp006.json"
)


def _load_golden() -> dict[str, Any]:
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


@pytest.mark.parametrize("form_name", sorted(FORMS))
async def test_authorization_outcome_is_bit_identical_to_the_golden(
    monkeypatch,
    form_name: str,
) -> None:
    payload, _ = await _capture(monkeypatch, form_name)
    golden = _load_golden()

    assert form_name in golden["forms"], (
        f"{form_name} has no golden; harvest it before changing the path"
    )
    assert payload == golden["forms"][form_name]["payload"]


@pytest.mark.parametrize("form_name", sorted(FORMS))
async def test_read_counts_are_recorded_per_fact(
    monkeypatch,
    form_name: str,
) -> None:
    """The cost side of the same harness.

    Not a budget — the ceiling belongs to P7c, when the final shape exists, and
    a ceiling set on an intermediate shape is a ceiling somebody has to tear
    down. This records what each form costs so the hoist's effect is measured
    rather than asserted, and it fails loudly if a fact starts being read that
    was not read before.
    """
    _, reads = await _capture(monkeypatch, form_name)
    golden = _load_golden()
    baseline = golden["forms"][form_name]["reads"]

    for fact, count in reads.items():
        assert count <= baseline[fact], (
            f"{form_name}: {fact} rose from {baseline[fact]} to {count} — "
            "a read was added to a path this node exists to shorten"
        )


def test_the_golden_covers_every_form() -> None:
    golden = _load_golden()
    assert sorted(golden["forms"]) == sorted(FORMS)
