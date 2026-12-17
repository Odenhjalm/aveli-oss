
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import capability_route_registry, schemas
from app.services import classroom_live_conversation_authoring_service as authoring
from app.services import classroom_projection_service


pytestmark = pytest.mark.anyio("asyncio")

AUTHORING_SOURCE_PATH = Path(authoring.__file__)
CAPABILITY_REGISTRY_PATH = Path(capability_route_registry.__file__)
CLASSROOM_ROUTES_SOURCE_PATH = (
    AUTHORING_SOURCE_PATH.parent.parent / "routes" / "classrooms.py"
)
LIVEKIT_TOKEN_SOURCE_PATH = (
    AUTHORING_SOURCE_PATH.parent / "classroom_provider_token_service.py"
)

# The one approved backend-authored string for the read-only state.
HONEST_MESSAGE = (
    "Du följer lektionen live. Just nu kan du läsa samtalet men inte skriva."
)


def _executable_source(path: Path) -> str:
    """The module's code, with its docstrings removed.

    A boundary this slice *states* in prose must not read as the boundary being
    crossed. What the module executes is asserted here; the prose is asserted
    separately.
    """
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if not isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            continue
        body = node.body
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree)


def _acting_source(path: Path) -> str:
    """The code that acts, with the observability emitter excluded.

    That event names the acts this slice does not perform only to record, as
    data, that none of them happened.
    """
    stripped = ast.parse(_executable_source(path))
    stripped.body = [
        node
        for node in stripped.body
        if not (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "_emit_authoring_event"
        )
    ]
    return ast.unparse(stripped)


def _access(
    *,
    allowed: bool = True,
    role: str | None = "learner",
) -> schemas.ClassroomAccessDecision:
    return schemas.ClassroomAccessDecision(
        allowed=allowed,
        role=role,
        reason_code="learner_authorized_course" if allowed else "not_authorized",
        authority_source="course_access",
    )


def _compose(
    *,
    runtime_segment: str | None,
    access: schemas.ClassroomAccessDecision | None = None,
) -> schemas.ClassroomLiveConversationAuthoringProjection:
    return authoring.compose_authoring_availability_for_entry_view(
        classroom_id="11111111-1111-1111-1111-111111111111",
        subject_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        access=access if access is not None else _access(),
        runtime_segment=runtime_segment,
    )


# --- The acceptance property ------------------------------------------------


def test_the_denied_segment_reads_the_register_and_is_told_why_by_the_backend() -> None:
    """C1 §7, named verbatim: the `ios_external_beta_readonly` segment.

    Denied Classroom mutation by `capability_route_registry.py`, so authoring is
    not offered — and the state is not silent: the honest message travels with
    the denial, authored here, in the projection the surface renders.
    """
    projection = _compose(runtime_segment="ios_external_beta_readonly")

    assert projection.state == "read_only"
    assert projection.message == HONEST_MESSAGE
    assert projection.reason_code == "deny_beta_classroom_mutation"
    assert projection.authority_source == "capability_route_registry"


def test_no_reachable_denied_state_can_be_silent() -> None:
    for message in (None, "", "   "):
        with pytest.raises(ValidationError):
            schemas.ClassroomLiveConversationAuthoringProjection(
                state="read_only",
                reason_code="deny_beta_classroom_mutation",
                authority_source="capability_route_registry",
                message=message,
            )


def test_an_available_state_carries_no_message() -> None:
    """The honest message describes the denied state. An offered composer needs
    no explanation, and a message beside one would be copy without a state."""
    with pytest.raises(ValidationError):
        schemas.ClassroomLiveConversationAuthoringProjection(
            state="available",
            reason_code="authoring_available",
            authority_source="classroom_access_authority",
            message=HONEST_MESSAGE,
        )


def test_every_denial_this_composition_can_produce_carries_the_message() -> None:
    """Walked over every reachable denial, not only the named one."""
    denied = [
        _compose(runtime_segment="ios_external_beta_readonly"),
        _compose(runtime_segment="untrusted"),
        _compose(runtime_segment=None),
        _compose(runtime_segment="   "),
        _compose(runtime_segment="a_segment_no_posture_classifies"),
        _compose(
            runtime_segment="canonical_production_web",
            access=_access(allowed=False, role=None),
        ),
        _compose(
            runtime_segment="canonical_production_web",
            access=_access(allowed=True, role=None),
        ),
    ]

    for projection in denied:
        assert projection.state == "read_only", projection.reason_code
        assert projection.message == HONEST_MESSAGE, projection.reason_code


# --- Composed, not re-decided -----------------------------------------------


def test_the_denial_reason_is_the_registrys_own_deny_category() -> None:
    """Read from the shipped record rather than restated: the reason the
    projection gives is the reason the registry gives."""
    record = capability_route_registry.lookup_capability_route_classification(
        "POST",
        "/classrooms/{classroom_id}/conversation/messages",
    )
    assert record is not None
    decisions = dict(record.runtime_posture_decisions)

    for segment, decision in decisions.items():
        projection = _compose(runtime_segment=segment)
        if decision.startswith("deny_"):
            assert projection.state == "read_only"
            assert projection.reason_code == decision
        else:
            assert projection.state == "available"


def test_the_segment_policy_is_read_and_not_touched() -> None:
    """The posture stays exactly as shipped: no segment added, no denial
    reopened, widened or narrowed."""
    assert capability_route_registry.CLASSROOM_POSTURE == (
        ("canonical_production_web", "no_reduction"),
        ("ios_external_beta_readonly", "deny_beta_classroom_mutation"),
        ("untrusted", "deny_untrusted_segment"),
    )

    record = capability_route_registry.lookup_capability_route_classification(
        "POST",
        "/classrooms/{classroom_id}/conversation/messages",
    )
    assert record is not None
    assert record.route_group == "classroom_conversation_mutation"
    assert record.runtime_posture_decisions == (
        capability_route_registry.CLASSROOM_POSTURE
    )

    # And nothing in this slice writes to the registry at all.
    code = _acting_source(AUTHORING_SOURCE_PATH)
    assert "lookup_capability_route_classification" in code
    for forbidden in (
        "CLASSROOM_POSTURE =",
        "_records(",
        "APPROVED_DENY_CATEGORIES",
        "deny_beta_classroom_mutation",
    ):
        assert forbidden not in code, forbidden


def test_the_canonical_web_runtime_is_offered_authoring() -> None:
    projection = _compose(runtime_segment="canonical_production_web")

    assert projection.state == "available"
    assert projection.message is None
    assert projection.reason_code == "authoring_available"
    assert projection.authority_source == "classroom_access_authority"


def test_an_unresolved_or_unclassified_segment_fails_closed() -> None:
    assert _compose(runtime_segment=None).reason_code == "runtime_segment_unresolved"
    assert (
        _compose(runtime_segment="a_segment_no_posture_classifies").reason_code
        == "capability_posture_unreadable"
    )


def test_the_access_authoritys_answer_is_consumed_not_recomputed() -> None:
    for role in ("learner", "teacher"):
        projection = _compose(
            runtime_segment="canonical_production_web",
            access=_access(role=role),
        )
        assert projection.state == "available", role

    for access in (
        _access(allowed=False, role="learner"),
        _access(allowed=True, role=None),
    ):
        projection = _compose(
            runtime_segment="canonical_production_web",
            access=access,
        )
        assert projection.state == "read_only"
        assert projection.reason_code == "classroom_access_without_authoring"
        assert projection.authority_source == "classroom_access_authority"

    code = _acting_source(AUTHORING_SOURCE_PATH).lower()
    for forbidden in (
        "audience",
        "resolution",
        "eligib",
        "deletion",
        "participant",
        "repo",
        "conn",
        "select ",
    ):
        assert forbidden not in code, forbidden


def test_this_composition_decides_no_acceptance_and_grants_nothing() -> None:
    code = _acting_source(AUTHORING_SOURCE_PATH).lower()
    for forbidden in (
        "accept",
        "append_message",
        "message_body",
        "message_sequence",
        "submit",
        "moderat",
        "pin",
        "grant",
    ):
        assert forbidden not in code, forbidden


def test_text_is_not_media_and_the_provider_grants_are_untouched() -> None:
    code = _acting_source(AUTHORING_SOURCE_PATH).lower()
    for forbidden in (
        "can_publish",
        "can_subscribe",
        "livekit",
        "room_name",
        "provider_token",
        "vp.6",
        "media",
    ):
        assert forbidden not in code, forbidden

    grants = LIVEKIT_TOKEN_SOURCE_PATH.read_text()
    assert 'can_publish=mapped_context.role_claim == "host"' in grants
    assert "can_publish_data=False" in grants


def test_the_honest_message_is_backend_owned_product_text() -> None:
    assert authoring.READ_ONLY_MESSAGE == HONEST_MESSAGE
    assert AUTHORING_SOURCE_PATH.read_text().count(HONEST_MESSAGE) == 1

    # It offers no action the learner cannot take, and no technical state.
    for forbidden in ("Försök igen", "Uppdatera", "Kontakta", "beta", "segment"):
        assert forbidden not in HONEST_MESSAGE


# --- Composed onto the entry projection -------------------------------------


async def test_the_entry_projection_carries_the_composed_field(
    entry_view_sub_authorities,
    monkeypatch,
) -> None:
    """The Classroom Entry View Authority owns the projection and composes this
    field into it; nothing downstream has to ask a second question."""
    composed: list[str | None] = []

    def fake_compose(*, classroom_id, subject_id, access, runtime_segment):
        composed.append(runtime_segment)
        return schemas.ClassroomLiveConversationAuthoringProjection(
            state="read_only",
            reason_code="deny_beta_classroom_mutation",
            authority_source="capability_route_registry",
            message=HONEST_MESSAGE,
        )

    monkeypatch.setattr(
        classroom_projection_service.classroom_live_conversation_authoring_service,
        "compose_authoring_availability_for_entry_view",
        fake_compose,
    )

    view = await _entry_view(runtime_segment="ios_external_beta_readonly")

    assert view is not None
    assert composed == ["ios_external_beta_readonly"]
    payload = view.model_dump(mode="json")
    assert payload["live_conversation_authoring"] == {
        "state": "read_only",
        "reason_code": "deny_beta_classroom_mutation",
        "authority_source": "capability_route_registry",
        "message": HONEST_MESSAGE,
    }


async def test_an_entry_view_composed_without_a_segment_is_read_only(
    entry_view_sub_authorities,
) -> None:
    """The internal caller that resolves no segment gets the fail-closed answer,
    carrying the message like any other denial."""
    view = await _entry_view(runtime_segment=None)

    assert view is not None
    assert view.live_conversation_authoring.state == "read_only"
    assert view.live_conversation_authoring.message == HONEST_MESSAGE


async def test_a_beta_segment_entry_view_composes_read_only_end_to_end(
    entry_view_sub_authorities,
) -> None:
    """No stub over the composer: the real posture read, from the real record."""
    view = await _entry_view(runtime_segment="ios_external_beta_readonly")

    assert view is not None
    assert view.live_conversation_authoring.state == "read_only"
    assert view.live_conversation_authoring.reason_code == (
        "deny_beta_classroom_mutation"
    )
    assert view.live_conversation_authoring.message == HONEST_MESSAGE
    # The register is still readable: nothing about the conversation projection
    # changed with the denial.
    assert view.conversation is not None


async def test_the_canonical_web_entry_view_offers_authoring_end_to_end(
    entry_view_sub_authorities,
) -> None:
    view = await _entry_view(runtime_segment="canonical_production_web")

    assert view is not None
    assert view.live_conversation_authoring.state == "available"
    assert view.live_conversation_authoring.message is None


def test_the_route_hands_on_the_segment_it_already_resolved() -> None:
    """The route reads the request's segment through the existing resolution and
    classifies none of its own."""
    routes = CLASSROOM_ROUTES_SOURCE_PATH.read_text()

    assert "runtime_segment_from_observation(" in routes
    assert "build_beta_request_observation(request)" in routes
    assert "runtime_segment=runtime_segment," in routes
    for forbidden in (
        "ios_external_beta_readonly",
        "testflight_beta",
        "X-Aveli-Build-Channel",
        "BetaRuntimeSegment(",
    ):
        assert forbidden not in routes, forbidden


CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
USER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


@pytest.fixture
def entry_view_sub_authorities(monkeypatch):
    """Every sub-authority the entry projection consumes, stubbed.

    Only the authoring field is under test here; the rest is the shipped
    composition, held still.
    """
    s = classroom_projection_service.schemas

    async def fake_get_classroom_by_id(classroom_id: str):
        return {
            "id": classroom_id,
            "course_group_id": COURSE_GROUP_ID,
            "course_id": COURSE_ID,
            "lesson_id": None,
            "lifecycle_status": "active",
        }

    async def fake_get_course_family(course_group_id: str):
        return {
            "id": course_group_id,
            "teacher_id": TEACHER_ID,
            "name": "Meditation",
        }

    async def fake_list_course_family_courses(course_group_id: str):
        return [
            {
                "id": COURSE_ID,
                "slug": "course-a",
                "title": "Course A",
                "course_group_id": course_group_id,
                "group_position": 0,
                "visibility": "public",
                "required_enrollment_source": "intro",
            }
        ]

    async def fake_read_canonical_course_access(
        user_id: str, course_id: str, **_llp006_kwargs
    ):
        return {
            "course": {
                "id": course_id,
                "course_group_id": COURSE_GROUP_ID,
                "group_position": 0,
                "required_enrollment_source": "intro",
            },
            "required_enrollment_source": "intro",
            "is_intro_course": True,
            "can_access": True,
        }

    async def fake_read_course_entry_summary(
        course_id_or_slug: str,
        user_id_or_subject: object | None = None,
        **_llp006_kwargs,
    ):
        return schemas.CourseEntrySummary(
            cover=schemas.CourseEntrySummaryCover(
                url="https://cdn.example/course-cover.jpg",
                alt="Course A cover",
            ),
            lesson_title="Lesson 1",
            lesson_label="Introduktion",
            cta=schemas.CourseEntrySummaryCTA(
                label="Fortsätt",
                action=schemas.CourseEntrySummaryCTAAction(
                    route="/course/course-a",
                    course_id=COURSE_ID,
                    course_slug="course-a",
                ),
            ),
        )

    async def fake_get_participant_by_classroom_subject(*, classroom_id, subject_id):
        return {
            "id": "88888888-8888-8888-8888-888888888888",
            "classroom_id": classroom_id,
            "subject_id": subject_id,
            "participant_role": "learner",
            "participant_status": "active",
        }

    async def fake_read_teacher_board_projection(classroom_id: str):
        return s.ClassroomTeacherBoardProjection(
            state="empty",
            visibility="visible",
            reason_code="teacher_board_empty",
        )

    async def fake_read_learner_gathering_projection(
        classroom_id: str,
        *,
        learner_subject_id: str,
    ):
        return s.ClassroomNextGatheringProjection(
            state="empty",
            visibility="visible",
            reason_code="next_gathering_empty",
        )

    async def fake_read_conversation_summary(**_kwargs):
        return s.ClassroomConversationSummaryProjection(
            state="empty",
            visibility="visible",
            reason_code="conversation_empty",
            conversation_id="66666666-6666-6666-6666-666666666666",
            root_thread_id="77777777-7777-7777-7777-777777777777",
            lifecycle_status="active",
            unread_count=0,
            latest_message_sequence=None,
            pinned_count=0,
        )

    async def fake_read_course_material_summary(**_kwargs):
        return s.ClassroomCourseMaterialProjection(
            state="empty",
            visibility="visible",
            reason_code="course_material_empty",
            items=[],
            unread_count=0,
        )

    async def fake_read_live_state_summary(**_kwargs):
        return s.ClassroomLiveProjection(
            state="unavailable",
            visibility="visible",
            reason_code="live_unavailable",
        )

    async def fake_read_replay_summary(**_kwargs):
        return s.ClassroomReplayProjection(
            state="unavailable",
            visibility="visible",
            reason_code="classroom.replay.unavailable",
            items=[],
            pending_count=0,
        )

    async def fake_read_recording_projection(**_kwargs):
        return s.ClassroomRecordingProjection(
            state="unavailable",
            visibility="visible",
            reason_code="classroom.recording.unavailable",
        )

    async def fake_list_participants_for_classroom(*, classroom_id: str):
        return []

    for target, name, replacement in (
        (
            classroom_projection_service.classrooms_repo,
            "get_classroom_by_id",
            fake_get_classroom_by_id,
        ),
        (
            classroom_projection_service.classrooms_repo,
            "get_participant_by_classroom_subject",
            fake_get_participant_by_classroom_subject,
        ),
        (
            classroom_projection_service.classrooms_repo,
            "list_participants_for_classroom",
            fake_list_participants_for_classroom,
        ),
        (
            classroom_projection_service.courses_repo,
            "get_course_family",
            fake_get_course_family,
        ),
        (
            classroom_projection_service.courses_repo,
            "list_course_family_courses",
            fake_list_course_family_courses,
        ),
        (
            classroom_projection_service.courses_service,
            "read_canonical_course_access",
            fake_read_canonical_course_access,
        ),
        (
            classroom_projection_service.courses_service,
            "read_course_entry_summary",
            fake_read_course_entry_summary,
        ),
        (
            classroom_projection_service.classroom_teacher_board_service,
            "read_teacher_board_projection",
            fake_read_teacher_board_projection,
        ),
        (
            classroom_projection_service.learner_classroom_gathering_projection_service,
            "read_projection_for_entry_view",
            fake_read_learner_gathering_projection,
        ),
        (
            classroom_projection_service.classroom_conversation_service,
            "read_conversation_summary_for_entry_view",
            fake_read_conversation_summary,
        ),
        (
            classroom_projection_service.classroom_course_material_service,
            "read_course_material_summary_for_entry_view",
            fake_read_course_material_summary,
        ),
        (
            classroom_projection_service.classroom_live_projection_service,
            "read_live_state_summary_for_entry_view",
            fake_read_live_state_summary,
        ),
        (
            classroom_projection_service.classroom_replay_service,
            "read_replay_summary_for_entry_view",
            fake_read_replay_summary,
        ),
        (
            classroom_projection_service.gathering_recording_lineage_service,
            "read_projection_for_entry_view",
            fake_read_recording_projection,
        ),
    ):
        monkeypatch.setattr(target, name, replacement)


async def _entry_view(*, runtime_segment: str | None):
    return await classroom_projection_service.read_classroom_entry_view(
        CLASSROOM_ID,
        user_id=USER_ID,
        runtime_segment=runtime_segment,
    )
