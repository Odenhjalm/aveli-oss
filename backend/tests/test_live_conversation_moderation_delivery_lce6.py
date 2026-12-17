
from __future__ import annotations

import ast
import asyncio
from contextlib import contextmanager
from pathlib import Path

import pytest

from app.capability_route_registry import (
    LIVE_CLASSROOM_REDESIGN_POSTURE,
    iter_capability_route_classifications,
)
from app.schemas import gathering_conversations as schemas
from app.services import gathering_conversation_moderation_service as moderation
from app.services import gathering_conversation_service as conversation_service
from app.services import live_conversation_delivery_service as delivery_service
from app.services import live_conversation_moderation_delivery_service as subject_scoped
from app.services import live_conversation_socket_service as socket_service

from tests.test_gathering_conversation_identity_l4s1 import (  # noqa: E402
    _isolated_gathering_conversation_database,
    _open,
    _pinned_pools,
    _seed_shared_gathering,
)
from tests.test_live_conversation_write_intake_l4s4 import (  # noqa: E402
    CLASSROOM_ID,
    OTHER_CLASSROOM_ID,
    OTHER_GATHERING_ID,
    _FakeTransport,
    _gathering_per_classroom,
    _hold_socket,
    _release,
    _stub_live_state,
)


pytestmark = pytest.mark.anyio("asyncio")

ROOT_DIR = Path(__file__).resolve().parents[2]
SUCCESSOR_SERVICE_PATH = (
    ROOT_DIR
    / "backend"
    / "app"
    / "services"
    / "live_conversation_moderation_delivery_service.py"
)
MODERATION_SERVICE_PATH = (
    ROOT_DIR
    / "backend"
    / "app"
    / "services"
    / "gathering_conversation_moderation_service.py"
)
FAN_OUT_SERVICE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_delivery_service.py"
)
CLASSROOM_ROUTES_PATH = ROOT_DIR / "backend" / "app" / "routes" / "classrooms.py"
SUBSTRATE_PATH = (
    ROOT_DIR
    / "backend"
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0134_gathering_conversation_substrate.sql"
)
CLIENT_MODERATION_PATH = (
    ROOT_DIR
    / "frontend"
    / "lib"
    / "features"
    / "classrooms"
    / "data"
    / "live_conversation_moderated_message.dart"
)
CLIENT_CONTROLLER_PATH = (
    ROOT_DIR
    / "frontend"
    / "lib"
    / "features"
    / "classrooms"
    / "application"
    / "live_conversation_socket_controller.dart"
)
REGISTER_SURFACE_PATH = (
    ROOT_DIR
    / "frontend"
    / "lib"
    / "features"
    / "classrooms"
    / "presentation"
    / "live_conversation_register.dart"
)

OPEN_BROADCAST_WINDOW = conversation_service.BroadcastAuthoringWindow(
    is_open=True,
    authority_source="classroom_live_broadcast_authority",
)

NO_REASON = schemas.GatheringConversationModerationRequest()


@pytest.fixture(scope="module")
def isolated_database():
    with _isolated_gathering_conversation_database() as database_conninfo:
        yield database_conninfo


@contextmanager
def _pinned(monkeypatch, conn):
    with _pinned_pools(monkeypatch, conn) as pinned:
        monkeypatch.setattr(moderation, "pool", pinned)
        yield pinned


def _moderation_frames(transport: _FakeTransport) -> list[dict]:
    return [
        frame
        for frame in transport.received
        if frame.get("type") == subject_scoped.CONVERSATION_MODERATION_FRAME_TYPE
    ]


def _delivery_frames(transport: _FakeTransport) -> list[dict]:
    return [
        frame
        for frame in transport.received
        if frame.get("type") == delivery_service.CONVERSATION_DELIVERY_FRAME_TYPE
    ]


async def _accept_and_fan_out(*, gathering_id: str, subject_id: str, body: str, registry):
    return await delivery_service.accept_and_deliver_message(
        gathering_id=gathering_id,
        subject_id=subject_id,
        payload=schemas.GatheringConversationAcceptMessageRequest(message_body=body),
        broadcast_window=OPEN_BROADCAST_WINDOW,
        registry=registry,
    )


async def _moderate(*, action: str, gathering_id: str, message_id: str, teacher_id: str, registry):
    """Moderate, then wait for the propagation the act deliberately does not.

    `moderate_and_deliver_message` returns once the transition is durable and
    schedules the subject-scoped delivery, so the teacher's own request is not
    held behind one projection read per other holding subject. Tests assert on
    what arrived, so they wait here for what production is free not to.
    """
    outcome = await subject_scoped.moderate_and_deliver_message(
        action=action,
        gathering_id=gathering_id,
        message_id=message_id,
        payload=NO_REASON,
        teacher_id=teacher_id,
        registry=registry,
    )
    await subject_scoped.drain_pending_moderation_deliveries(timeout=30.0)
    return outcome


# --- The acceptance property, over real sockets and the real substrate --------


async def test_a_transition_reaches_already_connected_registers_subject_scoped(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database, classroom_count=2)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    try:
        registry = socket_service.ConversationSocketRegistry()
        learner_transport = _FakeTransport()
        teacher_transport = _FakeTransport()
        learner_task = await _hold_socket(
            registry,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )
        teacher_task = await _hold_socket(
            registry,
            teacher_transport,
            subject_id=fixture.teacher_id,
            classroom_id=CLASSROOM_ID,
            role="teacher",
        )

        with _pinned(monkeypatch, conn):
            first = await _accept_and_fan_out(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
                registry=registry,
            )
            message_id = str(first.accepted.message.message_id)

            assert [
                frame["message"]["visibility_state"]
                for frame in _delivery_frames(learner_transport)
            ] == ["accepted"]
            assert [
                frame["message"]["visibility_state"]
                for frame in _delivery_frames(teacher_transport)
            ] == ["accepted"]

            # --- hide -------------------------------------------------------
            hidden = await _moderate(
                action=moderation.ACTION_HIDE,
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                teacher_id=fixture.teacher_id,
                registry=registry,
            )
            await asyncio.sleep(0)

            learner_hide = _moderation_frames(learner_transport)[-1]
            teacher_hide = _moderation_frames(teacher_transport)[-1]

            # The learner's register stops showing it — realtime, and stated by
            # the backend rather than decided by the client.
            assert learner_hide["message_id"] == message_id
            assert (
                learner_hide["disposition"]
                == subject_scoped.MODERATION_DISPOSITION_WITHDRAWN
            )
            assert learner_hide["message"] is None
            # And it carries no visibility state, reason or actor.
            assert set(learner_hide) == {
                "type",
                "gathering_id",
                "message_id",
                "disposition",
                "message",
            }

            # The owning teacher keeps it, under its new visibility (§5.2).
            assert (
                teacher_hide["disposition"]
                == subject_scoped.MODERATION_DISPOSITION_PROJECTED
            )
            assert teacher_hide["message"]["visibility_state"] == "hidden"
            assert teacher_hide["message"]["message_body"] == "En reflektion."
            assert teacher_hide["message"]["message_sequence"] == int(
                first.accepted.message.message_sequence
            )

            # Subject-scoped, said plainly: one transition, two different frames.
            assert learner_hide != teacher_hide
            # What each subject was sent is asserted on the frames above, which
            # is where it has always actually been proven. The returned outcome
            # now reports what the origin knows when it returns: how many sockets
            # this process holds, and that the propagation was scheduled rather
            # than awaited. The counts it used to carry are the background
            # delivery's, and the frames are the evidence they ever stood for.
            assert hidden.delivery.connections_targeted == 2
            assert hidden.delivery.scheduled is True
            assert hidden.delivery.result == (
                subject_scoped.MODERATION_DELIVERY_RESULT_SCHEDULED
            )

            # --- restore ----------------------------------------------------
            await _moderate(
                action=moderation.ACTION_RESTORE,
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                teacher_id=fixture.teacher_id,
                registry=registry,
            )
            await asyncio.sleep(0)

            learner_restore = _moderation_frames(learner_transport)[-1]
            assert (
                learner_restore["disposition"]
                == subject_scoped.MODERATION_DISPOSITION_PROJECTED
            )
            assert learner_restore["message"]["visibility_state"] == "restored"
            assert learner_restore["message"]["message_body"] == "En reflektion."

            # --- redact -----------------------------------------------------
            second = await _accept_and_fan_out(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En andra reflektion.",
                registry=registry,
            )
            await _moderate(
                action=moderation.ACTION_REDACT,
                gathering_id=fixture.gathering_id,
                message_id=str(second.accepted.message.message_id),
                teacher_id=fixture.teacher_id,
                registry=registry,
            )
            await asyncio.sleep(0)

            learner_redaction = _moderation_frames(learner_transport)[-1]
            assert (
                learner_redaction["disposition"]
                == subject_scoped.MODERATION_DISPOSITION_PROJECTED
            )
            assert learner_redaction["message"]["visibility_state"] == "redacted"
            assert learner_redaction["message"]["message_body"] is None

            # --- delete -----------------------------------------------------
            third = await _accept_and_fan_out(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En tredje reflektion.",
                registry=registry,
            )
            await _moderate(
                action=moderation.ACTION_DELETE,
                gathering_id=fixture.gathering_id,
                message_id=str(third.accepted.message.message_id),
                teacher_id=fixture.teacher_id,
                registry=registry,
            )
            await asyncio.sleep(0)

            learner_deletion = _moderation_frames(learner_transport)[-1]
            assert (
                learner_deletion["disposition"]
                == subject_scoped.MODERATION_DISPOSITION_PROJECTED
            )
            assert learner_deletion["message"]["visibility_state"] == "deleted"
            assert learner_deletion["message"]["message_body"] is None

            # Nothing closed a socket, and nothing was asked of any subject.
            assert learner_transport.close_calls == []
            assert teacher_transport.close_calls == []

        await _release(learner_task, teacher_task)
    finally:
        await conn.close()


async def test_the_uniform_fan_out_still_delivers_one_frame_to_everyone(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    try:
        registry = socket_service.ConversationSocketRegistry()
        learner_transport = _FakeTransport()
        teacher_transport = _FakeTransport()
        learner_task = await _hold_socket(
            registry,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )
        teacher_task = await _hold_socket(
            registry,
            teacher_transport,
            subject_id=fixture.teacher_id,
            classroom_id=CLASSROOM_ID,
            role="teacher",
        )

        with _pinned(monkeypatch, conn):
            await _accept_and_fan_out(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
                registry=registry,
            )

        assert _delivery_frames(learner_transport) == _delivery_frames(
            teacher_transport
        )
        assert len(_delivery_frames(learner_transport)) == 1

        await _release(learner_task, teacher_task)
    finally:
        await conn.close()


async def test_delivery_is_process_local_and_reaches_only_this_gathering(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom(
            {
                CLASSROOM_ID: fixture.gathering_id,
                OTHER_CLASSROOM_ID: OTHER_GATHERING_ID,
            }
        ),
    )

    conn = await _open(isolated_database)
    try:
        registry = socket_service.ConversationSocketRegistry()
        elsewhere_transport = _FakeTransport()
        learner_transport = _FakeTransport()
        elsewhere_task = await _hold_socket(
            registry,
            elsewhere_transport,
            subject_id=learner_id,
            classroom_id=OTHER_CLASSROOM_ID,
        )
        learner_task = await _hold_socket(
            registry,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )

        with _pinned(monkeypatch, conn):
            accepted = await _accept_and_fan_out(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
                registry=registry,
            )
            outcome = await _moderate(
                action=moderation.ACTION_HIDE,
                gathering_id=fixture.gathering_id,
                message_id=str(accepted.accepted.message.message_id),
                teacher_id=fixture.teacher_id,
                registry=registry,
            )
            await asyncio.sleep(0)

        assert outcome.delivery.connections_targeted == 1
        assert _moderation_frames(elsewhere_transport) == []
        assert len(_moderation_frames(learner_transport)) == 1

        empty = socket_service.ConversationSocketRegistry()
        nothing = await subject_scoped.deliver_moderated_message(
            gathering_id=fixture.gathering_id,
            message_id=str(accepted.accepted.message.message_id),
            registry=empty,
        )
        assert nothing.connections_targeted == 0
        assert (
            nothing.result == subject_scoped.MODERATION_DELIVERY_RESULT_NO_HELD_SOCKET
        )

        await _release(elsewhere_task, learner_task)
    finally:
        await conn.close()


async def test_a_projection_that_cannot_be_read_delivers_nothing_at_all(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§4.3 guarantee 4 — a withdrawal is a transition's outcome, never a failure's.

    A subject whose own projection cannot be read — refused, or unavailable — is
    sent **nothing**. Turning an unanswered read into a withdrawal would remove a
    visible item on something other than an accepted transition, which is exactly
    what the guarantee forbids. Being behind is permitted; being wrong is not.
    """
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    try:
        registry = socket_service.ConversationSocketRegistry()
        learner_transport = _FakeTransport()
        learner_task = await _hold_socket(
            registry,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )

        with _pinned(monkeypatch, conn):
            accepted = await _accept_and_fan_out(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
                registry=registry,
            )
            message_id = str(accepted.accepted.message.message_id)

            original_read = conversation_service.read_conversation_for_subject
            for failure in (
                conversation_service.GatheringConversationForbiddenError("refused"),
                RuntimeError("substrate unavailable"),
            ):

                def _refuse(*args, _failure=failure, **kwargs):
                    raise _failure

                async def _refusing_read(*args, **kwargs):
                    return _refuse()

                conversation_service.read_conversation_for_subject = _refusing_read
                try:
                    before = list(learner_transport.received)
                    outcome = await subject_scoped.deliver_moderated_message(
                        gathering_id=fixture.gathering_id,
                        message_id=message_id,
                        registry=registry,
                    )
                    await asyncio.sleep(0)
                finally:
                    conversation_service.read_conversation_for_subject = original_read

                # Nothing was put on the wire — and specifically, **no
                # withdrawal**: a read that was refused is not evidence that the
                # item stopped being visible.
                assert learner_transport.received == before
                assert outcome.unresolved == 1
                assert outcome.withdrawn_frames == 0
                assert outcome.projected_frames == 0
                assert outcome.delivered == 0

        await _release(learner_task)
    finally:
        await conn.close()


async def test_a_refused_transition_reaches_no_socket_at_all(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    try:
        registry = socket_service.ConversationSocketRegistry()
        learner_transport = _FakeTransport()
        learner_task = await _hold_socket(
            registry,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )

        with _pinned(monkeypatch, conn):
            accepted = await _accept_and_fan_out(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
                registry=registry,
            )
            before = list(learner_transport.received)

            with pytest.raises(moderation.GatheringModerationForbiddenError):
                await _moderate(
                    action=moderation.ACTION_HIDE,
                    gathering_id=fixture.gathering_id,
                    message_id=str(accepted.accepted.message.message_id),
                    teacher_id=learner_id,
                    registry=registry,
                )
            await asyncio.sleep(0)
            assert learner_transport.received == before

            # And an action outside §6.1's four is refused before anything runs.
            with pytest.raises(moderation.GatheringModerationConflictError):
                await _moderate(
                    action="pin",
                    gathering_id=fixture.gathering_id,
                    message_id=str(accepted.accepted.message.message_id),
                    teacher_id=fixture.teacher_id,
                    registry=registry,
                )
            assert learner_transport.received == before

        await _release(learner_task)
    finally:
        await conn.close()


# --- What this act does not become ------------------------------------------


def test_the_transition_set_is_not_re_enumerated_here() -> None:
    assert set(subject_scoped._MODERATION_ACTS) == set(moderation.MODERATION_ACTIONS)
    assert subject_scoped._MODERATION_ACTS[moderation.ACTION_HIDE] is (
        moderation.hide_message
    )
    assert subject_scoped._MODERATION_ACTS[moderation.ACTION_RESTORE] is (
        moderation.restore_message
    )
    assert subject_scoped._MODERATION_ACTS[moderation.ACTION_REDACT] is (
        moderation.redact_message
    )
    assert subject_scoped._MODERATION_ACTS[moderation.ACTION_DELETE] is (
        moderation.delete_message
    )

    source = SUCCESSOR_SERVICE_PATH.read_text(encoding="utf-8")
    for forbidden in (
        "_AUTHORIZED_TRANSITIONS",
        "update_message_visibility",
        "require_transition",
        "VISIBILITY_HIDDEN",
        "VISIBILITY_REDACTED",
    ):
        assert forbidden not in source, forbidden


def test_this_act_decides_no_visibility_and_tests_none() -> None:
    source = SUCCESSOR_SERVICE_PATH.read_text(encoding="utf-8")
    code = "\n".join(
        line for line in source.split("\n") if not line.strip().startswith("#")
    )
    # The docstring is prose about the contract; the code is what is checked.
    code = code.split('"""', 2)[-1]
    for forbidden in (
        "visibility_state ==",
        '"hidden"',
        "'hidden'",
        '"redacted"',
        '"deleted"',
        '"restored"',
        "include_moderator_visibility",
        "resolve_moderation_authority",
        "resolve_eligibility",
        "subject_role",
        "is_owning_teacher",
    ):
        assert forbidden not in code, forbidden

    # What it does read is the one subject-scoped projection.
    assert "read_conversation_for_subject" in code
    assert "connection.identity.subject_id" in code


def test_the_fan_out_module_is_not_changed_by_this_act() -> None:
    fan_out = FAN_OUT_SERVICE_PATH.read_text(encoding="utf-8")
    assert "which is why this function tests no visibility rather than" in fan_out
    assert "include_moderator_visibility" not in fan_out
    for forbidden in (
        "update_message_visibility",
        "require_transition",
        "gathering_conversation_moderation_service",
        subject_scoped.CONVERSATION_MODERATION_FRAME_TYPE,
    ):
        assert forbidden not in fan_out, forbidden

    successor = SUCCESSOR_SERVICE_PATH.read_text(encoding="utf-8")
    code = "\n".join(
        line for line in successor.split("\n") if not line.strip().startswith("#")
    )
    assert "deliver_accepted_message" not in code.split('"""', 2)[-1]
    for reused in (
        "delivery_service.deliver_frame_to_connection",
        "delivery_service.held_connections_for_gathering",
        "delivery_service.build_delivery_frame",
    ):
        assert reused in successor, reused


def test_the_moderation_authority_module_stays_delivery_blind() -> None:
    source = MODERATION_SERVICE_PATH.read_text(encoding="utf-8")
    for forbidden in (
        "WebSocket",
        "send_json",
        "live_conversation_socket_service",
        "live_conversation_delivery_service",
    ):
        assert forbidden not in source, forbidden

    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    assert not any(name.startswith("live_conversation") for name in imported)


def test_the_routes_reach_the_coupling_and_the_socket_carries_no_intent() -> None:
    routes = CLASSROOM_ROUTES_PATH.read_text(encoding="utf-8")
    assert routes.count("moderate_and_deliver_message(") == 4
    for constant in (
        "ACTION_HIDE",
        "ACTION_RESTORE",
        "ACTION_REDACT",
        "ACTION_DELETE",
    ):
        assert (
            routes.count(
                f"action=gathering_conversation_moderation_service.{constant}"
            )
            == 1
        ), constant

    # And a transition is still the **only** thing that produces a delivery, so
    # a withdrawal can never be produced without one having been accepted first
    # (§4.3 guarantee 4). There are exactly two callers, and both are that:
    #
    # - `classrooms.py` reaches the coupling, which performs the transition and
    #   then delivers to the sockets its own process holds;
    # - `live_conversation_backplane.py` (`LCE.7`) reaches the bare delivery, and
    #   only ever from an event the coupling published **after** its transition
    #   committed. The receiving process performs no transition and creates no
    #   authority: it re-runs this same subject-scoped delivery for the sockets
    #   *it* holds, so that an already-accepted transition reaches the registers
    #   a single process could not. §6.2's authority was resolved at the origin,
    #   before anything was published, and the projection each frame is composed
    #   from is read on the receiving process, per holding subject, here.
    app_dir = ROOT_DIR / "backend" / "app"
    callers: dict[str, list[str]] = {}
    for path in sorted(app_dir.rglob("*.py")):
        if path == SUCCESSOR_SERVICE_PATH:
            continue
        text = path.read_text(encoding="utf-8")
        if "live_conversation_moderation_delivery_service" not in text:
            continue
        entries = [
            entry
            for entry in ("moderate_and_deliver_message", "deliver_moderated_message")
            if entry in text
        ]
        if entries:
            callers[path.name] = entries
    assert callers == {
        "classrooms.py": ["moderate_and_deliver_message"],
        "live_conversation_backplane.py": ["deliver_moderated_message"],
    }
    # The cross-process caller reaches the delivery and never the coupling, so
    # it can neither perform a transition nor re-announce one: no loop, and no
    # second authority.
    backplane_source = (
        ROOT_DIR / "backend" / "app" / "services" / "live_conversation_backplane.py"
    ).read_text(encoding="utf-8")
    assert "moderate_and_deliver_message" not in backplane_source

    # The moderation authority names the successor in prose so a reader finds
    # the realtime path, and reaches it nowhere: it imports nothing of it.
    authority = MODERATION_SERVICE_PATH.read_text(encoding="utf-8")
    assert "live_conversation_moderation_delivery_service" in authority
    assert "import" not in authority.split(
        "live_conversation_moderation_delivery_service"
    )[0].rsplit("\n", 1)[-1]

    source = SUCCESSOR_SERVICE_PATH.read_text(encoding="utf-8")
    for forbidden in (
        "APIRouter",
        "WebSocket",
        "receive_json",
        "receive_text",
        "async def receive",
        "run_conversation_socket",
        ".register(",
        ".release(",
        "CONVERSATION_INTAKE_FRAME_TYPE",
    ):
        assert forbidden not in source, forbidden

    # Outbound only, and it says so where a reader will find it.
    assert '"acknowledgement_expected": False' in source
    assert '"socket_transport_intake": False' in source


def test_no_pin_no_durable_audit_no_substrate_and_no_backplane() -> None:
    source = SUCCESSOR_SERVICE_PATH.read_text(encoding="utf-8")
    for forbidden in (
        "pin_message",
        "unpin",
        "pinned_at",
        "create table",
        "insert into",
        "message_event",
        "redis",
        "Redis",
        "pubsub",
        "publish(",
        "broadcast(",
        "kafka",
        "nats",
        "celery",
    ):
        assert forbidden not in source, forbidden

    assert "pinned" not in SUBSTRATE_PATH.read_text(encoding="utf-8").lower()

    # And the module says what it is not, where a reader will find it.
    assert '"cross_process_delivery": False' in source
    assert '"backplane_topology_selected": False' in source
    assert '"durable_audit_row_written": False' in source
    assert '"substrate_defined": False' in source
    assert '"moderation_authority_created": False' in source
    assert '"uniform_fan_out_changed": False' in source


def test_the_four_routes_stay_behind_the_beta_posture() -> None:
    classified = [
        record
        for record in iter_capability_route_classifications()
        if record.route_group == "gathering_conversation_moderation"
    ]
    assert len(classified) == 4
    for record in classified:
        assert record.runtime_posture_decisions == LIVE_CLASSROOM_REDESIGN_POSTURE
        assert dict(record.runtime_posture_decisions)["ios_external_beta_readonly"] == (
            "deny_beta_live_classroom_redesign"
        )

    source = SUCCESSOR_SERVICE_PATH.read_text(encoding="utf-8")
    for forbidden in ("@router", "@studio_router", "add_api_route", "include_router"):
        assert forbidden not in source, forbidden


# --- The client half ---------------------------------------------------------


def test_the_client_removal_is_backend_driven_and_decides_no_visibility() -> None:
    """§6.1 / `C1` §6 — the client renders the frame; it filters nothing.

    Read off the shipped client sources. The removal happens on the backend's
    stated disposition and on nothing else: the client compares no visibility
    state to arrive at it, and the ordinary delivered-message merge — the only
    other path into the register — still only ever adds or replaces.
    """
    def _dart_code(path: Path) -> str:
        """Dart source with its comment prose stripped out."""
        return "\n".join(
            line
            for line in path.read_text(encoding="utf-8").split("\n")
            if not line.lstrip().startswith("//")
        )

    code = _dart_code(CLIENT_MODERATION_PATH)

    # The one thing the removal is keyed on is the backend's disposition and the
    # backend's message identity.
    assert "liveConversationModerationWithdrawn" in code
    assert "message.messageId != moderated.messageId" in code
    # And no visibility state is read to decide anything, anywhere in the path.
    for forbidden in (
        "visibilityState ==",
        "visibilityState !=",
        "'hidden'",
        "'redacted'",
        "'deleted'",
        "'restored'",
    ):
        assert forbidden not in code, forbidden

    controller_code = _dart_code(CLIENT_CONTROLLER_PATH)
    # The controller holds no removal of its own: it applies the frame.
    for forbidden in ("removeWhere", "deliveredMessages.remove", "clear()"):
        assert forbidden not in controller_code, forbidden
    assert "applyLiveConversationModeratedMessage(" in controller_code

    # The register surface filters nothing and renders the whole list, as before.
    surface = REGISTER_SURFACE_PATH.read_text(encoding="utf-8")
    for forbidden in (
        "messages.where(",
        "deliveredMessages.where(",
        ".removeWhere(",
        "messages.skip(",
        "messages.take(",
    ):
        assert forbidden not in surface, forbidden
    assert "itemCount: messages.length" in surface
