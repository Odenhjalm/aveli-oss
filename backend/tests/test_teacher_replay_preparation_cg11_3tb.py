"""CG.11.3-T-b — the teacher's preparation truth.

The charter's §6 verification conditions, plus the ninth APPENDIX P279C added
(the failure row answers with a word, never silence), plus P279N §4's proof:
the shape the seven lost recordings actually have must answer
`preparation_failed` and must never answer `processing`.
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest

from backend.app.services import gathering_recording_artifact_service as artifact_service
from backend.app.services import gathering_recording_media_service as media_service
from backend.app.services import teacher_replay_preparation_service as service
from backend.app.repositories import teacher_replay_preparation_read as read_module


# The nine relations §4.1 names, as APPENDIX P279N grew it.
CHARTER_RELATIONS = {
    "app.gathering_recordings",
    "app.gathering_recording_artifacts",
    "app.gathering_recording_media_source_registrations",
    "app.media_assets",
    "app.gathering_replays",
    "app.gatherings",
    "app.classroom_schedules",
    "app.classrooms",
    "app.course_families",
}


def _basis(**kwargs: object) -> dict[str, object]:
    base: dict[str, object] = {
        "recording_state": "completed",
        "artifact_state": None,
        "media_state": None,
        "replay_exists": False,
    }
    base.update(kwargs)
    return base


# ---------------------------------------------------------------------------
# VC1 — the hole is covered, step by step, and the mapping is total
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("artifact_state", sorted(service.ARTIFACT_PENDING_STATES))
def test_vc1_step_two_answers_processing(artifact_state: str) -> None:
    assert service.project_preparation(
        _basis(artifact_state=artifact_state)
    ).state == "processing"


def test_vc1_step_two_covers_an_absent_artifact() -> None:
    assert service.project_preparation(_basis()).state == "processing"


@pytest.mark.parametrize("media_state", sorted(service.MEDIA_WORKING_STATES))
def test_vc1_step_three_answers_processing(media_state: str) -> None:
    assert service.project_preparation(
        _basis(artifact_state="promotion_ready", media_state=media_state)
    ).state == "processing"


def test_vc1_step_four_answers_pending() -> None:
    assert service.project_preparation(
        _basis(artifact_state="promotion_ready", media_state="ready")
    ).state == "pending"


def test_vc1_the_mapping_is_total_over_every_state_the_chain_can_hold() -> None:
    """Every legal combination gets an answer, and none reaches the fallback."""

    artifact_states = [None, *sorted(artifact_service.LEGAL_ARTIFACT_STATES)]
    media_states = [None, *sorted(media_service.LEGAL_MEDIA_STATES)]
    for artifact_state in artifact_states:
        for media_state in media_states:
            projection = service.project_preparation(
                _basis(artifact_state=artifact_state, media_state=media_state)
            )
            assert projection.state in {"processing", "pending", "preparation_failed"}
            assert projection.reason_code != (
                "classroom.replay.preparation.failed_unknown_state"
            ), (
                "the fallback is unreachable over the real enumerations: "
                f"artifact={artifact_state!r} media={media_state!r}"
            )


def test_the_phase_state_sets_have_not_drifted_from_their_owners() -> None:
    """The two authorities own these enumerations; this phase only reads them."""

    assert (
        service.ARTIFACT_PENDING_STATES
        | service.ARTIFACT_DEAD_END_STATES
        | {"promotion_ready"}
    ) == artifact_service.LEGAL_ARTIFACT_STATES
    assert (
        service.MEDIA_WORKING_STATES | service.MEDIA_DEAD_END_STATES | {"ready"}
    ) == media_service.LEGAL_MEDIA_STATES


# ---------------------------------------------------------------------------
# P279N §4 — the shape the seven lost recordings actually have
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("media_state", ["failed", "reconciliation_required"])
def test_p279n_the_seven_lost_recordings_get_a_word_and_never_processing(
    media_state: str,
) -> None:
    """Artifact `promotion_ready`, Media broken — seven of the nine.

    The eight-relation build that was refused would have answered `processing`
    here: "it is working on it", in exactly the cases where nothing was working.
    This is the only regression that matters.
    """

    projection = service.project_preparation(
        _basis(artifact_state="promotion_ready", media_state=media_state)
    )
    assert projection.state == "preparation_failed"
    assert projection.state != "processing"
    assert projection.label
    assert projection.detail
    # The two sentences are one story: the recording did finish.
    assert "Inspelningen blev klar" in projection.detail


def test_step_three_and_step_four_are_distinguishable() -> None:
    """The second thing Media was needed for.

    Both are "artifact promotion_ready, no Replay". Only Media's state tells
    them apart, and without the ninth relation both would have read alike.
    """

    working = service.project_preparation(
        _basis(artifact_state="promotion_ready", media_state="processing")
    )
    ready = service.project_preparation(
        _basis(artifact_state="promotion_ready", media_state="ready")
    )
    assert working.state == "processing"
    assert ready.state == "pending"
    assert working.state != ready.state
    assert working.label != ready.label


# ---------------------------------------------------------------------------
# The ninth condition APPENDIX P279C added — the failure row never falls silent
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "artifact_state", sorted(service.ARTIFACT_DEAD_END_STATES)
)
def test_vc9_every_artifact_dead_end_answers_with_the_word(
    artifact_state: str,
) -> None:
    projection = service.project_preparation(_basis(artifact_state=artifact_state))
    assert projection.state == "preparation_failed"
    assert projection.state != "silent"


@pytest.mark.parametrize("media_state", sorted(service.MEDIA_DEAD_END_STATES))
def test_vc9_every_media_dead_end_answers_with_the_word(media_state: str) -> None:
    projection = service.project_preparation(
        _basis(artifact_state="promotion_ready", media_state=media_state)
    )
    assert projection.state == "preparation_failed"
    assert projection.state != "silent"


# ---------------------------------------------------------------------------
# Steps 1 and 5 stay silent, and silence carries no word
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "recording_state",
    ["start_requested", "active", "stop_requested", "finalizing",
     "reconciliation_required", "failed", "cancelled"],
)
def test_step_one_is_silent_because_the_recording_panel_speaks(
    recording_state: str,
) -> None:
    projection = service.project_preparation(_basis(recording_state=recording_state))
    assert projection.state == "silent"
    assert projection.label is None
    assert projection.detail is None


def test_step_five_is_silent_because_cg11_3t_owns_the_surface() -> None:
    projection = service.project_preparation(
        _basis(artifact_state="promotion_ready", media_state="ready", replay_exists=True)
    )
    assert projection.state == "silent"
    assert projection.label is None


def test_a_replay_outranks_a_broken_media() -> None:
    """Step 5 is decided before the failure row, on purpose."""

    assert service.project_preparation(
        _basis(artifact_state="promotion_ready", media_state="failed", replay_exists=True)
    ).state == "silent"


def test_no_row_at_all_is_silence_not_a_claim() -> None:
    assert service.project_preparation(None).state == "silent"


# ---------------------------------------------------------------------------
# VC2 — no proportion is computed
# ---------------------------------------------------------------------------


def test_vc2_no_proportion_anywhere_in_the_phase() -> None:

    sources = [inspect.getsource(service), inspect.getsource(read_module)]
    for source in sources:
        for forbidden in ("percent", "ratio", "fraction", "eta", "pct",
                          "completed_bytes", "bytes_done", "estimated"):
            assert not re.search(rf"\b{forbidden}\b", source, re.IGNORECASE), (
                f"{forbidden} appears as a word in the phase"
            )
        # The chain quantities that could serve as a denominator are never read.
        assert "byte_count" not in source
        assert "duration_ms" not in source
        # And no division of any kind is computed anywhere in the phase.
        code = "\n".join(
            line for line in source.splitlines()
            if not line.lstrip().startswith("#")
        )
        assert "/ 100" not in code
        assert not re.search(r"[A-Za-z0-9_\)\]]\s*/\s*[A-Za-z0-9_\(]", code), (
            "a division appears in the phase"
        )


# ---------------------------------------------------------------------------
# VC3 — the frozen modules are untouched by construction
# ---------------------------------------------------------------------------


def test_vc3_the_phase_does_not_import_cg11_3t_frozen_modules() -> None:

    sources = [inspect.getsource(service), inspect.getsource(read_module)]
    for source in sources:
        for line in source.splitlines():
            stripped = line.strip()
            if not (stripped.startswith("import ") or stripped.startswith("from ")):
                continue
            assert "teacher_replay_publication" not in stripped, (
                f"the phase imports a frozen module: {stripped}"
            )


# ---------------------------------------------------------------------------
# VC4 — nothing is written
# ---------------------------------------------------------------------------


def test_vc4_the_phase_writes_nothing() -> None:
    source = inspect.getsource(read_module).lower()
    for verb in ("insert into", "update ", "delete from", "upsert", "for update"):
        assert verb not in source, f"{verb} appears in the read"


# ---------------------------------------------------------------------------
# VC5 — the read is scoped, and VC6 — exactly §4.1's nine
# ---------------------------------------------------------------------------


def test_vc5_the_scoping_predicate_binds_the_teacher() -> None:
    sql = read_module._PREPARATION_SELECT
    assert "family.teacher_id = %s::uuid" in sql
    assert "schedule.classroom_id = %s::uuid" in sql
    # The ninth relation is reached only after the scoping chain, never as an
    # entry point — it appears after `app.course_families` in the source order.
    assert sql.index("app.course_families") < sql.index(
        "app.gathering_recording_media_source_registrations"
    )


def test_vc6_the_relations_are_exactly_the_charters_nine() -> None:
    found = set(
        re.findall(r"\bapp\.[a-z_]+", read_module._PREPARATION_SELECT)
    )
    assert found - CHARTER_RELATIONS == set(), "the phase reads a tenth relation"
    assert CHARTER_RELATIONS - found == set(), "the phase leaves a relation unread"
    assert len(CHARTER_RELATIONS) == 9


# ---------------------------------------------------------------------------
# The Swedish is born in backend, and the client is never asked to invent it
# ---------------------------------------------------------------------------


def test_every_speaking_state_carries_backend_owned_swedish() -> None:
    for basis in (
        _basis(artifact_state="validation_pending"),
        _basis(artifact_state="promotion_ready", media_state="ready"),
        _basis(artifact_state="promotion_ready", media_state="failed"),
    ):
        projection = service.project_preparation(basis)
        assert projection.label and projection.label.strip()
        assert projection.detail and projection.detail.strip()
        assert projection.reason_code.startswith("classroom.replay.preparation.")


def test_the_client_holds_no_local_status_string_for_this_phase() -> None:
    """`backend_status_text`: "Frontend role: Render only"."""

    page = Path(
        "frontend/lib/features/studio/presentation/teacher_classroom_page.dart"
    ).read_text(encoding="utf-8")
    for swedish in (
        "Återblicken förbereds",
        "Återblicken är strax klar",
        "Återblicken kunde inte bli klar",
    ):
        assert swedish not in page, (
            f"{swedish!r} is a backend-owned status string and may not be "
            "hardcoded in the client"
        )
