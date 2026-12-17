from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from app.repositories import courses as courses_repo


ROOT = Path(__file__).resolve().parents[2]
COURSE_EDITOR_PAGE = (
    ROOT
    / "frontend"
    / "lib"
    / "features"
    / "studio"
    / "presentation"
    / "course_editor_page.dart"
)

# The gates that must still refuse, in the order the function consults them.
# A gate deleted from the implementation without being deleted here fails
# `test_every_remaining_gate_still_blocks`; a gate added without being added
# here fails `test_the_surviving_gate_set_is_exactly_this`.
SURVIVING_GATES = (
    ("already_retired", "already_retired"),
    ("not_retired", "not_retired"),
    ("has_completion", "completion_exists"),
    ("has_parent_completion", "parent_lesson_completion_exists"),
    ("has_active_learner_on_target", "learner_on_target_exists"),
    ("has_active_learner_not_past_target", "active_learner_not_past_target"),
    ("has_certification_dependency", "certification_dependency_exists"),
    ("has_entitlement_dependency", "entitlement_dependency_exists"),
    ("has_classroom_dependency", "classroom_dependency_exists"),
)

RAZED_FLAGS = ("has_active_later_item", "has_later_item")

# Every function that builds a flag set and asks for a blocker.
REMOVAL_SOURCES = (
    courses_repo.mark_lesson_retired,
    courses_repo.mark_exercise_retired,
    courses_repo.correction_remove_lesson_immediately,
    courses_repo.correction_remove_exercise_immediately,
    courses_repo.hard_delete_retired_lesson,
    courses_repo.hard_delete_retired_exercise,
)


@pytest.mark.parametrize("flag", RAZED_FLAGS)
def test_tail_flags_no_longer_block(flag):
    """A lesson in the middle of a course is not refused for being in the middle."""
    assert courses_repo._first_safe_removal_blocker({flag: True}) is None


def test_both_tail_flags_together_still_do_not_block():
    assert (
        courses_repo._first_safe_removal_blocker(
            {flag: True for flag in RAZED_FLAGS}
        )
        is None
    )


@pytest.mark.parametrize("column,reason_code", SURVIVING_GATES)
def test_every_remaining_gate_still_blocks(column, reason_code):
    """The important half.

    Each surviving gate, alone, still refuses and still names itself. This is
    what separates "we removed a curriculum rule" from "we removed the guards".
    """
    assert courses_repo._first_safe_removal_blocker({column: True}) == reason_code


@pytest.mark.parametrize("column,reason_code", SURVIVING_GATES)
def test_a_raised_tail_flag_never_masks_a_surviving_gate(column, reason_code):
    """Before the change the tail rule outranked six of these and answered first.

    A lesson that is both mid-course and completed used to be refused for its
    position. It must now be refused for the completion, or the removal of the
    tail rule would have quietly changed which refusal a teacher sees.
    """
    flags = {column: True}
    flags.update({flag: True for flag in RAZED_FLAGS})
    assert courses_repo._first_safe_removal_blocker(flags) == reason_code


def test_no_flags_means_no_blocker():
    assert courses_repo._first_safe_removal_blocker({}) is None


def test_precedence_among_the_survivors_is_unchanged():
    """All of them true at once: the earliest surviving gate answers."""
    flags = {column: True for column, _ in SURVIVING_GATES}
    assert courses_repo._first_safe_removal_blocker(flags) == SURVIVING_GATES[0][1]

    without_first = {column: True for column, _ in SURVIVING_GATES[1:]}
    assert (
        courses_repo._first_safe_removal_blocker(without_first)
        == SURVIVING_GATES[1][1]
    )


def test_the_surviving_gate_set_is_exactly_this():
    """The list above is an assertion about the implementation, not a copy of it.

    Reading the source rather than the behaviour is deliberate: a gate could be
    added to the tuple and never fire in any test that only probes known keys.
    """
    source = inspect.getsource(courses_repo._first_safe_removal_blocker)
    body = source.split("for column, reason_code in (", 1)[1].split("):", 1)[0]

    for column, reason_code in SURVIVING_GATES:
        assert f'"{column}"' in body, column
        assert f'"{reason_code}"' in body, reason_code

    for flag in RAZED_FLAGS:
        assert f'"{flag}"' not in body, flag
    assert '"target_not_active_tail"' not in body
    assert '"target_not_tail"' not in body

    # Nine pairs and no more.
    assert body.count("(") == len(SURVIVING_GATES)


@pytest.mark.parametrize(
    "removal_function", REMOVAL_SOURCES, ids=lambda fn: fn.__name__
)
def test_tail_flags_are_still_computed_for_the_audit(removal_function):
    """Razing the gate must not cost the record.

    Every removal writes its whole flag set to the audit's `guard_snapshot`, so
    the audit still answers "was this the tail of its course when it went". The
    flags stay computed; only the refusal is gone.
    """
    source = inspect.getsource(removal_function)
    assert any(flag in source for flag in RAZED_FLAGS), removal_function.__name__
    assert "_insert_course_content_removal_audit" in source
    assert "guard_snapshot" in source


def test_not_retired_has_a_message_that_says_what_it_means():
    source = COURSE_EDITOR_PAGE.read_text(encoding="utf-8")

    assert "'not_retired':" in source

    fallback = "Backenden blockerade borttagningen för att skydda deltagarhistorik."
    assert fallback in source, "the fallback itself must stay for unmapped codes"

    message_block = source.split("'not_retired':", 1)[1].split("'target_not_active_tail'", 1)[0]
    assert "tas bort från kursen" in message_block
    assert "deltagarhistorik" not in message_block


def test_the_two_tail_messages_stay_mapped():
    """They no longer fire. They are not deleted.

    A message map is not the record of which codes exist, and the deletion
    authority may reintroduce one of them in another form.
    """
    source = COURSE_EDITOR_PAGE.read_text(encoding="utf-8")
    assert "'target_not_active_tail':" in source
    assert "'target_not_tail':" in source
