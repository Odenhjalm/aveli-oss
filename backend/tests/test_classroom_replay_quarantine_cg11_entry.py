from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from fastapi.routing import APIRoute
import pytest

from app import schemas
from app.config import settings
from app.auth import require_app_entry
from app.routes import classrooms as classroom_routes
from app.capability_policy import (
    DENY,
    PASS_THROUGH_NO_DECISION,
    CapabilityPolicyEvaluationInput,
    evaluate_capability_policy,
)
from app.capability_policy_asgi import (
    capability_policy_record_view_from_registry_record,
)
from app.capability_route_registry import lookup_capability_route_classification
from app.permissions import require_teacher
from app.services import classroom_projection_service, classroom_replay_service


pytestmark = pytest.mark.anyio("asyncio")

BACKEND_ROOT = Path(__file__).resolve().parents[1]

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
REPLAY_ID = "33333333-3333-3333-3333-333333333333"
LEARNER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"

CAPABILITY_POLICY_POSTURES = (
    "canonical_production_web",
    "ios_external_beta_readonly",
    "untrusted",
    "local",
    "test",
    "",
    "unknown_environment",
)


@dataclass(frozen=True)
class PreservedReplayRouteExpectation:

    method: str
    template: str
    include_in_schema: bool
    route_group: str
    capabilities: tuple[str, ...]
    risk_categories: tuple[str, ...]
    record_semantic: str
    middleware_consumption_status: str
    enforcement_scope: str
    pre_body_hard_deny: bool
    deny_categories: tuple[str, ...]
    denied_postures: Mapping[str, str]
    quarantined: bool


# Supersedes `LEGACY_REPLAY_ROUTES`, which held the same six routes but bound
# one uniform expectation to all of them.  Five of the six are live under a
# signed act; only their classifications differ, so the table differs per row.
# The route count does not change: dropping a row would drop the guard that a
# live route has not silently been pushed back to `legacy_fail_closed`.
PRESERVED_REPLAY_ROUTE_EXPECTATIONS: tuple[PreservedReplayRouteExpectation, ...] = (
    # CG.11.6 -- learner projection (§6 Part B, gate rows 10-12).
    PreservedReplayRouteExpectation(
        method="GET",
        template="/classrooms/{classroom_id}/replay",
        include_in_schema=False,
        route_group="classroom_replay_read",
        capabilities=("classroom_read_projection", "app_entry_read"),
        risk_categories=(
            "classroom_runtime",
            "app_entry_read",
            "protected_content_read",
        ),
        record_semantic="ratified_live_route",
        middleware_consumption_status="future_deny_only_candidate",
        enforcement_scope="future_pre_body_deny_only",
        pre_body_hard_deny=True,
        deny_categories=("deny_untrusted_segment",),
        denied_postures={"untrusted": "deny_untrusted_segment"},
        quarantined=False,
    ),
    PreservedReplayRouteExpectation(
        method="GET",
        template="/classrooms/{classroom_id}/replay/{replay_id}/media",
        include_in_schema=False,
        route_group="classroom_replay_media_delivery",
        capabilities=(
            "classroom_read_projection",
            "app_entry_read",
            "app_entry_protected_byte_delivery",
        ),
        risk_categories=(
            "classroom_runtime",
            "app_entry_read",
            "protected_content_read",
            "media_delivery",
        ),
        record_semantic="ratified_live_route",
        middleware_consumption_status="future_deny_only_candidate",
        enforcement_scope="future_pre_body_deny_only",
        pre_body_hard_deny=True,
        deny_categories=("deny_untrusted_segment",),
        denied_postures={"untrusted": "deny_untrusted_segment"},
        quarantined=False,
    ),
    # CG.11.3-T -- teacher publication surface (§4.8, as §4.9 corrects it).
    PreservedReplayRouteExpectation(
        method="GET",
        template="/studio/classrooms/{classroom_id}/replays",
        include_in_schema=False,
        route_group="classroom_replay_teacher_read",
        capabilities=("teacher_studio_read", "teacher_content_read"),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "protected_content_read",
        ),
        record_semantic="ratified_live_route",
        middleware_consumption_status="future_deny_only_candidate",
        enforcement_scope="future_pre_body_deny_only",
        pre_body_hard_deny=True,
        deny_categories=("deny_beta_teacher_tools", "deny_untrusted_segment"),
        denied_postures={
            "ios_external_beta_readonly": "deny_beta_teacher_tools",
            "untrusted": "deny_untrusted_segment",
        },
        quarantined=False,
    ),
    # CG11-ENTRY -- the one row the amendment leaves standing.  §4.9's
    # Correction 2 kept this route retired: CG.11.3-T §4.8 asked it to publish,
    # and it cannot answer successfully in the response model it carries.
    PreservedReplayRouteExpectation(
        method="POST",
        template="/studio/classrooms/{classroom_id}/replays",
        include_in_schema=False,
        route_group="classroom_replay_publication",
        capabilities=("legacy_fail_closed",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        record_semantic="quarantined_legacy_surface",
        middleware_consumption_status="future_deny_only_candidate",
        enforcement_scope="future_pre_body_deny_only",
        pre_body_hard_deny=True,
        deny_categories=("deny_legacy_surface",),
        denied_postures={
            "canonical_production_web": "deny_legacy_surface",
            "ios_external_beta_readonly": "deny_legacy_surface",
            "untrusted": "deny_legacy_surface",
            "local": "deny_legacy_surface",
            "test": "deny_legacy_surface",
            "": "deny_legacy_surface",
            "unknown_environment": "deny_legacy_surface",
        },
        quarantined=True,
    ),
    PreservedReplayRouteExpectation(
        method="POST",
        template="/studio/classrooms/{classroom_id}/replays/{replay_id}/hide",
        include_in_schema=False,
        route_group="classroom_replay_teacher_decision",
        capabilities=("classroom_teacher_mutation", "teacher_studio_mutation"),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "write_capable",
        ),
        record_semantic="ratified_live_route",
        middleware_consumption_status="future_deny_only_candidate",
        enforcement_scope="future_pre_body_deny_only",
        pre_body_hard_deny=True,
        deny_categories=("deny_beta_teacher_tools", "deny_untrusted_segment"),
        denied_postures={
            "ios_external_beta_readonly": "deny_beta_teacher_tools",
            "untrusted": "deny_untrusted_segment",
        },
        quarantined=False,
    ),
    PreservedReplayRouteExpectation(
        method="POST",
        template="/studio/classrooms/{classroom_id}/replays/{replay_id}/archive",
        include_in_schema=False,
        route_group="classroom_replay_teacher_decision",
        capabilities=("classroom_teacher_mutation", "teacher_studio_mutation"),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "write_capable",
        ),
        record_semantic="ratified_live_route",
        middleware_consumption_status="future_deny_only_candidate",
        enforcement_scope="future_pre_body_deny_only",
        pre_body_hard_deny=True,
        deny_categories=("deny_beta_teacher_tools", "deny_untrusted_segment"),
        denied_postures={
            "ios_external_beta_readonly": "deny_beta_teacher_tools",
            "untrusted": "deny_untrusted_segment",
        },
        quarantined=False,
    ),
)


@pytest.fixture(autouse=True)
def _authenticated_entry_overrides() -> Iterable[None]:
    from app.main import app

    app.dependency_overrides[require_app_entry] = lambda: {
        "id": LEARNER_ID,
        "role": "learner",
    }
    app.dependency_overrides[
        classroom_routes.require_app_entry_or_replay_playback_token
    ] = lambda: {
        "id": LEARNER_ID,
        "role": "learner",
    }
    app.dependency_overrides[require_teacher] = lambda: {
        "id": TEACHER_ID,
        "role": "teacher",
    }
    try:
        yield
    finally:
        app.dependency_overrides.pop(require_app_entry, None)
        app.dependency_overrides.pop(
            classroom_routes.require_app_entry_or_replay_playback_token, None
        )
        app.dependency_overrides.pop(require_teacher, None)


def _learner_empty_projection() -> schemas.ClassroomReplayProjection:
    return schemas.ClassroomReplayProjection(
        state="unavailable",
        visibility="visible",
        reason_code="classroom.replay.unavailable",
        items=[],
        pending_count=0,
    )


def _teacher_empty_projection() -> schemas.StudioReplayTeacherProjectionResponse:
    return schemas.StudioReplayTeacherProjectionResponse(
        replay=schemas.StudioReplayTeacherProjection(
            state="unavailable",
            reason_code="classroom.replay.unavailable",
            items=[],
        )
    )


async def test_service_projection_boundaries_return_empty_without_legacy_reads(
    monkeypatch,
) -> None:
    async def teacher_access(classroom_id: str, **kwargs):  # noqa: ANN003
        return classroom_projection_service.ClassroomAccessEvaluation(
            classroom={
                "id": classroom_id,
                "course_group_id": "99999999-9999-9999-9999-999999999999",
                "course_id": "22222222-2222-2222-2222-222222222222",
                "lesson_id": None,
                "lifecycle_status": "active",
            },
            access=schemas.ClassroomAccessDecision(
                allowed=True,
                role="teacher",
                reason_code="teacher_course_family_owner",
                authority_source="teacher_rights_course_family_ownership",
            ),
            authorized_courses=[],
        )

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        teacher_access,
    )

    direct = await classroom_replay_service.read_replay_projection(
        CLASSROOM_ID,
        user_id=LEARNER_ID,
    )
    entry = await classroom_replay_service.read_replay_summary_for_entry_view(
        classroom_id=CLASSROOM_ID,
        user_id=LEARNER_ID,
        subject_role="learner",
    )
    teacher = await classroom_replay_service.read_teacher_replay_projection(
        CLASSROOM_ID,
        teacher_id=TEACHER_ID,
    )

    assert direct == _learner_empty_projection()
    assert entry == _learner_empty_projection()
    assert teacher == _teacher_empty_projection()

    source = (BACKEND_ROOT / "app/services/classroom_replay_service.py").read_text()
    assert "audience_resolution" not in source
    assert "repositories" not in source
    assert "replay_repo" not in source


class _FakeTeacherRead:

    def __init__(self, rows: tuple = ()) -> None:
        self.rows = list(rows)
        self.listed = 0
        self.translated = 0

    async def list_teacher_replays(self, **_kwargs):
        self.listed += 1
        return self.rows

    async def load_gathering_id_for_replay(self, **_kwargs):
        self.translated += 1
        return None


async def test_the_six_preserved_routes_answer_as_the_quarantine_amendment_binds(
    async_client,
    monkeypatch,
    caplog,
) -> None:

    async def learner_answer(**_kwargs):
        from app.services import learner_replay_surface_service as surface

        return surface.LearnerReplaySurfaceAnswer(
            reason_code=surface.REASON_AUDIENCE_EMPTY,
            projection=_learner_empty_projection(),
        )

    async def forbidden(*_args, **_kwargs):
        raise AssertionError("retired Replay execution boundary was reached")

    # `:39` is measured through the route and its delegation, not through a
    # patch of the service the route calls.  Only the composition's own body is
    # stubbed -- `read_quarantined_replay_for_subject` runs for real -- so the
    # chain route -> access gate -> canonical composition is what answers.
    from app.services import learner_replay_surface_service as app_surface

    monkeypatch.setattr(app_surface, "read_for_subject", learner_answer)
    # The three retired stubs no route calls any more.  Reaching one is a
    # regression, not a pass.
    for retired in ("read_replay_projection", "publish_replay", "hide_replay"):
        monkeypatch.setattr(classroom_replay_service, retired, forbidden)

    async def teacher_access(classroom_id: str, **_kwargs):
        return classroom_projection_service.ClassroomAccessEvaluation(
            classroom={
                "id": classroom_id,
                "course_group_id": "99999999-9999-9999-9999-999999999999",
                "course_id": "22222222-2222-2222-2222-222222222222",
                "lesson_id": None,
                "lifecycle_status": "active",
            },
            access=schemas.ClassroomAccessDecision(
                allowed=True,
                role="teacher",
                reason_code="teacher_course_family_owner",
                authority_source="teacher_rights_course_family_ownership",
            ),
            authorized_courses=[],
        )

    monkeypatch.setattr(
        classroom_projection_service, "read_classroom_access", teacher_access
    )
    caplog.set_level("INFO", logger=classroom_replay_service.logger.name)

    # ---------------------------------------------------------------- gate off
    # The teacher gate's state is asserted, never assumed: this half is only
    # meaningful because the gate is measured closed before it runs.
    monkeypatch.setattr(
        settings, "teacher_replay_publication_surface_enabled", False
    )
    assert settings.teacher_replay_publication_surface_enabled is False

    from app.services import teacher_replay_publication_service as teacher_service

    learner = await async_client.get(f"/classrooms/{CLASSROOM_ID}/replay")
    media = await async_client.get(
        f"/classrooms/{CLASSROOM_ID}/replay/{REPLAY_ID}/media"
    )
    teacher_off = await async_client.get(
        f"/studio/classrooms/{CLASSROOM_ID}/replays"
    )
    publish = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/replays",
        json={"malformed": "body must not bypass the pre-body denial"},
    )
    hide_off = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/replays/{REPLAY_ID}/hide"
    )
    archive_off = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/replays/{REPLAY_ID}/archive"
    )

    # `:39` -- the canonical composition answers, through the real delegation.
    assert learner.status_code == 200
    assert learner.json() == _learner_empty_projection().model_dump(mode="json")

    # `:40` -- lifted by CG.11.6 §4.8. `404`, and the quarantine's reason is
    # gone from the body: the row's old `410` is not merely unreached, it is
    # unreachable, which is what the amendment binds.
    assert media.status_code == 404
    assert (
        media.json()["detail"]
        != classroom_replay_service.LEGACY_REPLAY_SURFACE_RETIRED_REASON
    )

    # `:42` -- the one row that holds, and the only one whose original
    # assertion is still true for its original reason.
    assert publish.status_code == 410
    assert publish.json() == {
        "detail": classroom_replay_service.LEGACY_REPLAY_SURFACE_RETIRED_REASON
    }

    # `:41`, `:43`, `:44` with the gate closed -- CG.11.3-T requirement 15's
    # parity, and nothing more. These three assertions say what the *gate* does,
    # not what the boundary does; the gate-open half below says the rest.
    assert teacher_off.status_code == 200
    assert teacher_off.json() == _teacher_empty_projection().model_dump(
        mode="json"
    )
    for response in (hide_off, archive_off):
        assert response.status_code == 410
        assert response.json() == {
            "detail": teacher_service.ACTION_WITHDRAWN_MESSAGE
        }
        assert (
            response.json()["detail"]
            != classroom_replay_service.LEGACY_REPLAY_SURFACE_RETIRED_REASON
        )

    # ----------------------------------------------------------------- gate on
    # Production's state since CG.11.3-T's runtime activation
    # (`fly.toml:53`, `RUN_TEACHER_REPLAY_PUBLICATION_SURFACE = "true"`).
    fake_read = _FakeTeacherRead()
    monkeypatch.setattr(teacher_service, "read_adapter", fake_read)
    monkeypatch.setattr(
        settings, "teacher_replay_publication_surface_enabled", True
    )
    assert settings.teacher_replay_publication_surface_enabled is True

    teacher_on = await async_client.get(
        f"/studio/classrooms/{CLASSROOM_ID}/replays"
    )
    hide_on = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/replays/{REPLAY_ID}/hide"
    )
    archive_on = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/replays/{REPLAY_ID}/archive"
    )

    # `:41` -- the live surface read runs. The route no longer answers from the
    # quarantine's stub; it answers from `_read_surface`, which consulted the
    # seam above.
    assert teacher_on.status_code == 200
    assert fake_read.listed == 1

    assert fake_read.translated == 0
    for response in (hide_on, archive_on):
        assert response.status_code == 410
        assert response.json() == {
            "detail": teacher_service.ACTION_WITHDRAWN_MESSAGE
        }
        assert (
            response.json()["detail"]
            != classroom_replay_service.LEGACY_REPLAY_SURFACE_RETIRED_REASON
        )

    remove_on = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/replays/{REPLAY_ID}/remove"
    )
    assert remove_on.status_code == 404
    assert remove_on.json() == {
        "detail": teacher_service.REPLAY_NOT_IN_CLASSROOM_REASON
    }
    assert fake_read.translated == 1

    # ------------------------------------------------------------ the log line
    events = [
        record.classroom_replay_legacy_surface
        for record in caplog.records
        if hasattr(record, "classroom_replay_legacy_surface")
    ]
    # One route still carries a CG11-ENTRY dependency, so one route still emits
    # the boundary line. The media route dropped out of this set when CG.11.6
    # lifted it; the teacher GET dropped out when CG.11.3-T repointed it; and
    # `hide` and `archive` never emitted it, because their `410` comes from
    # CG.11.3-T's disabled surface -- the same status and body, a different code
    # path. §11.1 of that phase binds requirement 15 to "the status and body the
    # quarantine answered with" and says why the logging is deliberately outside
    # it: the line belongs to the quarantine, not to a surface merely switched
    # off.
    assert {event["route_template"] for event in events} == {
        "/studio/classrooms/{classroom_id}/replays",
    }
    assert all(event["result"] == "failed_closed" for event in events)
    assert all(event["entity_identifier_logged"] is False for event in events)
    assert all(event["subject_identifier_logged"] is False for event in events)
    assert all(event["legacy_replay_mutation"] is False for event in events)


def test_the_six_preserved_routes_are_hidden_and_each_carries_its_own_classification() -> None:
    from app.main import app

    mounted = {
        (method, route.path): route
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in (route.methods or set()) - {"HEAD", "OPTIONS"}
    }

    assert len(PRESERVED_REPLAY_ROUTE_EXPECTATIONS) == 6
    assert sum(1 for row in PRESERVED_REPLAY_ROUTE_EXPECTATIONS if row.quarantined) == 1

    for expectation in PRESERVED_REPLAY_ROUTE_EXPECTATIONS:
        key = (expectation.method, expectation.template)
        route = mounted[key]
        assert route.include_in_schema is expectation.include_in_schema

        record = lookup_capability_route_classification(*key)
        assert record is not None
        assert record.route_group == expectation.route_group
        assert record.capabilities == expectation.capabilities
        assert record.risk_categories == expectation.risk_categories
        assert record.record_semantic == expectation.record_semantic
        assert (
            record.middleware_consumption_status
            == expectation.middleware_consumption_status
        )
        assert record.enforcement_scope == expectation.enforcement_scope
        assert record.pre_body_hard_deny is expectation.pre_body_hard_deny
        assert record.deny_categories == expectation.deny_categories

        view = capability_policy_record_view_from_registry_record(record)
        observed_deny_categories: set[str] = set()
        for posture in CAPABILITY_POLICY_POSTURES:
            result = evaluate_capability_policy(
                CapabilityPolicyEvaluationInput(
                    method=key[0],
                    path_observed=key[1],
                    route_template=key[1],
                    record_view=view,
                    runtime_posture=posture,
                    registry_version="cg11-entry-test",
                )
            )
            expected_deny_category = expectation.denied_postures.get(posture)
            if expected_deny_category is None:
                assert result.decision == PASS_THROUGH_NO_DECISION
                assert result.deny_category is None
                assert result.pre_body_denied is False
                continue
            assert result.decision == DENY
            assert result.deny_category == expected_deny_category
            assert result.pre_body_denied is True
            observed_deny_categories.add(result.deny_category)

        if expectation.quarantined:
            # The retired row denies every posture, and denies them as legacy.
            assert set(expectation.denied_postures) == set(CAPABILITY_POLICY_POSTURES)
            assert observed_deny_categories == {"deny_legacy_surface"}
            continue

        # The guard the uniform assertion used to carry, kept per live route.
        assert "deny_legacy_surface" not in record.deny_categories
        assert "deny_legacy_surface" not in observed_deny_categories


def test_route_source_has_no_legacy_media_or_mutation_execution() -> None:
    source = (BACKEND_ROOT / "app/routes/classrooms.py").read_text()

    media_block = source[
        source.index("async def classroom_replay_media") : source.index(
            "async def classroom_conversation"
        )
    ]
    studio_block = source[
        source.index("async def studio_publish_replay") : source.index(
            "def _conversation_action_error"
        )
    ]

    for forbidden in (
        "authorize_replay_media",
        "sign_replay_media",
        "classroom_replay_service.publish_replay(",
        "classroom_replay_service.hide_replay(",
        "classroom_replay_service.archive_replay(",
        "httpx.AsyncClient",
        "pool.connection",
    ):
        assert forbidden not in media_block
        assert forbidden not in studio_block
