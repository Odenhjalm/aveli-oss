from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
from uuid import UUID

from app import schemas
from app.services import classroom_projection_service
from app.services import text_catalog_service


ROOT_DIR = Path(__file__).resolve().parents[2]
CLASSROOM_PAGE_PATH = (
    ROOT_DIR
    / "frontend"
    / "lib"
    / "features"
    / "classrooms"
    / "presentation"
    / "classroom_page.dart"
)
END_STATE_MODEL_PATH = (
    ROOT_DIR
    / "frontend"
    / "lib"
    / "features"
    / "classrooms"
    / "data"
    / "classroom_lesson_end_state.dart"
)

BUNDLE_ID = text_catalog_service.LIVE_LESSON_LEARNER_END_STATE_BUNDLE_ID
BODY_TEXT_ID = "live_lesson_closure.learner_end_state.body"

SWEDISH_CHARS = "åäöÅÄÖ"


def _bundle() -> dict:
    return text_catalog_service.get_bundle(
        BUNDLE_ID, text_catalog_service.DEFAULT_LOCALE
    )


def _live_state(state: str, reason_code: str) -> schemas.ClassroomLiveProjection:
    """A valid projection for one state.

    Every state but `unavailable` requires gathering timing, and `unavailable`
    forbids it (`schemas/classrooms.py:709-722`).
    """
    if state == "unavailable":
        return schemas.ClassroomLiveProjection(state=state, reason_code=reason_code)
    return schemas.ClassroomLiveProjection(
        state=state,
        reason_code=reason_code,
        gathering_id=UUID("00000000-0000-4000-8000-000000000001"),
        starts_at=datetime(2026, 8, 7, 10, 0, tzinfo=timezone.utc),
        ends_at=datetime(2026, 8, 7, 11, 0, tzinfo=timezone.utc),
    )


# --- The bundle, and its delivery --------------------------------------------


def test_the_end_state_bundle_composes_with_every_text_the_surface_renders():
    bundle = _bundle()

    assert bundle["bundle_id"] == BUNDLE_ID
    assert bundle["locale"] == text_catalog_service.DEFAULT_LOCALE
    assert set(bundle["texts"]) == {
        "live_lesson_closure.learner_end_state.eyebrow",
        "live_lesson_closure.learner_end_state.title",
        BODY_TEXT_ID,
    }
    assert all(str(value).strip() for value in bundle["texts"].values())


def test_the_entry_view_carries_the_statement_only_once_the_lesson_has_ended():
    """Before closure there is nothing to say, and nothing is said."""
    ended = classroom_projection_service._lesson_end_state_projection(
        _live_state("ended", "live_ended")
    )
    assert ended.state == "ended"
    assert [b["bundle_id"] for b in ended.text_bundles] == [BUNDLE_ID]

    for state, reason_code in (
        ("unavailable", "live_unavailable"),
        ("scheduled", "live_scheduled"),
        ("preparing", "live_preparing"),
        ("opening", "live_opening"),
        ("live", "live_active"),
        ("ending", "live_ending"),
        ("ending", "live_overtime_closure_pending"),
    ):
        projection = classroom_projection_service._lesson_end_state_projection(
            _live_state(state, reason_code)
        )
        assert projection.state == "inactive", state
        assert projection.text_bundles == [], state


def test_the_end_state_fails_closed_when_the_catalog_cannot_compose(monkeypatch):
    """No text rather than a frontend fallback.

    `system_text_authority_contract.md` §1, §8 — the frontend is never a valid
    authority for product text, so a bundle that will not compose must reach the
    surface as nothing at all.
    """

    def raising_get_bundle(bundle_id: str, locale: str):
        raise text_catalog_service.TextCatalogError("composed nothing")

    monkeypatch.setattr(text_catalog_service, "get_bundle", raising_get_bundle)

    projection = classroom_projection_service._lesson_end_state_projection(
        _live_state("ended", "live_ended")
    )

    assert projection.state == "ended"
    assert projection.text_bundles == []


def test_the_end_state_projection_carries_no_field_a_selection_could_hide_in():
    """`C2` §5 / `RPX` — the learner has no view of selection.

    A count, a target, an author, or a "what was kept" field would each be a
    place a teacher's choice could leak into the learner's payload. The
    projection is closed, and holds two fields.
    """
    projection = schemas.ClassroomLessonEndStateProjection
    assert projection.model_config.get("extra") == "forbid"
    assert set(projection.model_fields) == {"state", "text_bundles"}


# --- The copy itself ----------------------------------------------------------


def test_the_statement_names_no_duration():
    body = _bundle()["texts"][BODY_TEXT_ID]

    assert not re.search(r"\d", body), body
    for figure in (
        "timme",
        "timmar",
        "minut",
        "minuter",
        "sekund",
        "dygn",
        "dag",
        "vecka",
    ):
        assert figure not in body.lower(), f"{figure!r} names a duration: {body}"


def test_the_statement_says_the_conversation_goes_and_what_stays():
    body = _bundle()["texts"][BODY_TEXT_ID]

    # The lesson's conversation goes.
    assert "tas bort" in body

    # The room's own conversation and material stay, named unambiguously.
    assert "Klassrummets samtal" in body
    assert "kursmaterial" in body
    assert "finns kvar" in body

    # The bare, ambiguous form is gone.
    assert "Samtal och kursmaterial finns kvar" not in body


def test_the_statement_asks_the_learner_for_nothing():
    body = _bundle()["texts"][BODY_TEXT_ID]

    assert "Du behöver inte göra något" in body
    for solicitation in (
        "spara",
        "sparas",
        "välj",
        "valde",
        "ladda om",
        "försök igen",
        "läraren",
        "valts",
        "sparat",
    ):
        assert solicitation not in body.lower(), (
            f"{solicitation!r} either asks the learner to act or discloses "
            f"selection: {body}"
        )


# --- The frontend originates none of it --------------------------------------


def _ended_branch_source() -> str:
    source = CLASSROOM_PAGE_PATH.read_text(encoding="utf-8")
    start = source.index("      case 'ended':")
    end = source.index("      case 'preparing':", start)
    return source[start:end]


def test_the_ended_branch_authors_no_swedish_literal():
    """The end-state's copy left the widget layer.

    Scoped to the `'ended'` branch rather than the file: `classroom_page.dart`
    renders five other live states whose copy this slice does not own and did
    not move.
    """
    branch = _ended_branch_source()

    assert not any(char in branch for char in SWEDISH_CHARS), branch
    assert "ClassroomLessonEndStateTextIds.eyebrow" in branch
    assert "ClassroomLessonEndStateTextIds.title" in branch
    assert "ClassroomLessonEndStateTextIds.body" in branch


def test_the_ended_branch_renders_nothing_when_no_statement_arrived():
    """Fail closed on the surface too, not only in the payload."""
    branch = _ended_branch_source()
    assert "hasStatement" in branch
    assert "return null;" in branch


def test_the_end_state_render_model_authors_no_swedish():
    """Identifiers, never literals — a copy change touches only the catalog."""
    source = END_STATE_MODEL_PATH.read_text(encoding="utf-8")
    assert not any(char in source for char in SWEDISH_CHARS)


def test_the_ambiguous_sentence_survives_nowhere_in_the_classroom_surface():
    """Check that both cards omit the obsolete conversation text."""
    source = CLASSROOM_PAGE_PATH.read_text(encoding="utf-8")
    assert "Samtal och kursmaterial finns kvar i klassrummet" not in source
