
from __future__ import annotations

import ast
import asyncio
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from pydantic import ValidationError

from app.capability_route_registry import (
    LIVE_CLASSROOM_REDESIGN_POSTURE,
    iter_capability_route_classifications,
    lookup_capability_route_classification,
)
from app.repositories import gathering_conversations as conversation_repo
from app.schemas import classrooms as classroom_schemas
from app.schemas import gathering_conversations as schemas
from app.services import classroom_live_conversation_moderation_service as availability
from app.services import gathering_conversation_moderation_service as moderation
from app.services import gathering_conversation_service as conversation_service

from tests.test_gathering_conversation_identity_l4s1 import (  # noqa: E402
    _isolated_gathering_conversation_database,
    _open,
    _pinned_pools,
    _seed_shared_gathering,
    _seed_subject,
)


pytestmark = pytest.mark.anyio("asyncio")

ROOT_DIR = Path(__file__).resolve().parents[2]
MODERATION_SERVICE_PATH = (
    ROOT_DIR
    / "backend"
    / "app"
    / "services"
    / "gathering_conversation_moderation_service.py"
)
AVAILABILITY_SERVICE_PATH = (
    ROOT_DIR
    / "backend"
    / "app"
    / "services"
    / "classroom_live_conversation_moderation_service.py"
)
DELIVERY_SERVICE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_delivery_service.py"
)
RECONNECT_SERVICE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_reconnect_service.py"
)
SOCKET_ROUTE_PATH = (
    ROOT_DIR / "backend" / "app" / "routes" / "live_conversation_socket.py"
)
CLASSROOM_ROUTES_PATH = ROOT_DIR / "backend" / "app" / "routes" / "classrooms.py"
SUBSTRATE_PATH = (
    ROOT_DIR
    / "backend"
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0134_gathering_conversation_substrate.sql"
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
MODERATION_CLIENT_PATH = (
    ROOT_DIR
    / "frontend"
    / "lib"
    / "features"
    / "classrooms"
    / "data"
    / "gathering_conversation_moderation_repository.dart"
)


MODERATION_ROUTE_TEMPLATES = {
    "hide": (
        "/studio/gatherings/{gathering_id}/conversation/messages/{message_id}/hide"
    ),
    "restore": (
        "/studio/gatherings/{gathering_id}/conversation/messages/{message_id}/restore"
    ),
    "redact": (
        "/studio/gatherings/{gathering_id}/conversation/messages/{message_id}/redact"
    ),
    "delete": (
        "/studio/gatherings/{gathering_id}/conversation/messages/{message_id}/delete"
    ),
}


CONTRACT_MODERATION_TRANSITIONS = {
    ("accepted", "hide"): "hidden",
    ("restored", "hide"): "hidden",
    ("hidden", "restore"): "restored",
    ("accepted", "redact"): "redacted",
    ("hidden", "redact"): "redacted",
    ("accepted", "delete"): "deleted",
    ("hidden", "delete"): "deleted",
}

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


async def _accept(conn, *, gathering_id: str, subject_id: str, body: str):
    return await conversation_service.accept_message(
        gathering_id=gathering_id,
        subject_id=subject_id,
        payload=schemas.GatheringConversationAcceptMessageRequest(message_body=body),
        broadcast_window=OPEN_BROADCAST_WINDOW,
        conn=conn,
    )


async def _visibility_of(conn, message_id: str) -> str:
    row = await (
        await conn.execute(
            "select visibility_state, message_body "
            "  from app.gathering_conversation_messages where id = %s::uuid",
            (message_id,),
        )
    ).fetchone()
    return row


async def _app_table_checksums(conn) -> dict[str, str]:
    """A content fingerprint of every `app` table, for a bounded-effect proof.

    Row counts alone would prove nothing about an `update`, so each table's
    whole content is hashed. The isolated fixture is small, which is what makes
    this affordable and what makes it exact.
    """
    tables = await (
        await conn.execute(
            "select table_name from information_schema.tables "
            " where table_schema = 'app' and table_type = 'BASE TABLE' "
            " order by table_name"
        )
    ).fetchall()
    checksums: dict[str, str] = {}
    for table in tables:
        name = table["table_name"]
        row = await (
            await conn.execute(
                "select coalesce("
                "  md5(string_agg(t::text, '|' order by t::text)), 'empty'"
                ") as fingerprint "
                f'  from app."{name}" as t'
            )
        ).fetchone()
        checksums[name] = row["fingerprint"]
    return checksums


# --- The closed transition set ----------------------------------------------


def test_the_transition_set_is_exactly_gca01_6_1s() -> None:
    assert moderation._AUTHORIZED_TRANSITIONS == CONTRACT_MODERATION_TRANSITIONS

    assert set(moderation._BODY_BEARING_STATES) == {
        conversation_repo.VISIBILITY_HIDDEN,
        conversation_repo.VISIBILITY_RESTORED,
    }


def test_transitions_outside_the_closed_set_are_refused() -> None:
    states = (
        "submitted",
        "accepted",
        "rejected",
        "hidden",
        "redacted",
        "deleted",
        "restored",
    )
    for state in states:
        for action in moderation.MODERATION_ACTIONS:
            if (state, action) in CONTRACT_MODERATION_TRANSITIONS:
                resolved = moderation.require_transition(
                    current_visibility_state=state,
                    action=action,
                    current_message_body="body",
                )
                assert (
                    resolved.next_visibility_state
                    == CONTRACT_MODERATION_TRANSITIONS[(state, action)]
                )
                continue
            with pytest.raises(moderation.GatheringModerationConflictError):
                moderation.require_transition(
                    current_visibility_state=state,
                    action=action,
                    current_message_body="body",
                )

    # Named explicitly, because it is the one place this guard is deliberately
    # narrower than the shipped Classroom-keyed one.
    for action in ("redact", "delete"):
        with pytest.raises(moderation.GatheringModerationConflictError):
            moderation.require_transition(
                current_visibility_state="restored",
                action=action,
                current_message_body="body",
            )

    # And no action outside the four exists at all.
    with pytest.raises(moderation.GatheringModerationConflictError):
        moderation.require_transition(
            current_visibility_state="accepted",
            action="pin",
            current_message_body="body",
        )


def test_the_body_follows_the_resulting_state_the_contract_defines() -> None:
    """`hidden`/`restored` keep the body; `redacted`/`deleted` do not (§6.1)."""
    kept = moderation.require_transition(
        current_visibility_state="accepted",
        action="hide",
        current_message_body="En reflektion.",
    )
    assert kept.message_body == "En reflektion."

    for action in ("redact", "delete"):
        removed = moderation.require_transition(
            current_visibility_state="accepted",
            action=action,
            current_message_body="En reflektion.",
        )
        assert removed.message_body is None


# --- The acceptance property, over the real substrate ------------------------


async def test_the_owning_teacher_moderates_and_everyone_reads_the_projection(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database, classroom_count=2)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion mitt i lektionen.",
            )
            message_id = str(accepted.message.message_id)

            # Before: both read it.
            learner_before = await conversation_service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                conn=conn,
            )
            assert [str(m.message_id) for m in learner_before.messages] == [message_id]

            hidden = await moderation.hide_message(
                fixture.gathering_id,
                message_id,
                NO_REASON,
                teacher_id=fixture.teacher_id,
                conn=conn,
            )

            # The acting teacher's own view: the item is there, hidden, with its
            # body — the projection's teacher-only visibility, not a grant this
            # act made.
            assert hidden.message.visibility_state == "hidden"
            assert hidden.message.message_body == "En reflektion mitt i lektionen."
            assert [str(m.message_id) for m in hidden.conversation.messages] == [
                message_id
            ]

            teacher_view = await conversation_service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
                conn=conn,
            )
            assert [m.visibility_state for m in teacher_view.messages] == ["hidden"]

            learner_after = await conversation_service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                conn=conn,
            )
            assert learner_after.messages == []
            assert learner_after.summary.state == "empty"

            # Restored, and the learner reads it again — through the projection,
            # not through anything the client kept.
            restored = await moderation.restore_message(
                fixture.gathering_id,
                message_id,
                NO_REASON,
                teacher_id=fixture.teacher_id,
                conn=conn,
            )
            assert restored.message.visibility_state == "restored"
            learner_restored = await conversation_service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                conn=conn,
            )
            assert [m.visibility_state for m in learner_restored.messages] == [
                "restored"
            ]
            await conn.commit()

        row = await _visibility_of(conn, message_id)
        assert row["visibility_state"] == "restored"
        assert row["message_body"] == "En reflektion mitt i lektionen."
    finally:
        await conn.close()


async def test_redact_and_delete_remove_the_content_and_keep_the_position(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§6.1 — the item stays in the one canonical order; its content does not.

    §4.3 guarantee 1 also holds through it: the surviving items keep their
    relative order, because moderation changes visibility and never position.
    """
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            first = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Första.",
            )
            second = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Andra.",
            )
            third = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Tredje.",
            )

            redacted = await moderation.redact_message(
                fixture.gathering_id,
                str(first.message.message_id),
                NO_REASON,
                teacher_id=fixture.teacher_id,
                conn=conn,
            )
            deleted = await moderation.delete_message(
                fixture.gathering_id,
                str(third.message.message_id),
                NO_REASON,
                teacher_id=fixture.teacher_id,
                conn=conn,
            )
            await conn.commit()

            assert redacted.message.visibility_state == "redacted"
            assert redacted.message.message_body is None
            assert deleted.message.visibility_state == "deleted"
            assert deleted.message.message_body is None

            learner_view = await conversation_service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                conn=conn,
            )
            # Positions unchanged, order unchanged, nothing silently gone.
            assert [m.message_sequence for m in learner_view.messages] == [1, 2, 3]
            assert [m.visibility_state for m in learner_view.messages] == [
                "redacted",
                "accepted",
                "deleted",
            ]
            assert [m.message_body for m in learner_view.messages] == [
                None,
                "Andra.",
                None,
            ]
            assert str(second.message.message_id) == str(
                learner_view.messages[1].message_id
            )
    finally:
        await conn.close()


async def test_a_teacher_who_did_not_create_the_gathering_never_moderates(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    with psycopg.connect(isolated_database, autocommit=True) as seed_conn:
        # A teacher of another eligible Classroom. §6.2 does not consult the
        # Classroom at all, which is exactly why this subject is refused.
        other_teacher_id = _seed_subject(seed_conn, "teacher")

    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Något som står kvar.",
            )
            message_id = str(accepted.message.message_id)
            await conn.commit()

            for actor in (other_teacher_id, learner_id, ""):
                for action in (
                    moderation.hide_message,
                    moderation.restore_message,
                    moderation.redact_message,
                    moderation.delete_message,
                ):
                    with pytest.raises(moderation.GatheringModerationForbiddenError):
                        await action(
                            fixture.gathering_id,
                            message_id,
                            NO_REASON,
                            teacher_id=actor,
                            conn=conn,
                        )

            # §6.2's own resolution says the same thing, for the same reason.
            for actor in (other_teacher_id, learner_id):
                authority = await conversation_service.resolve_moderation_authority(
                    gathering_id=fixture.gathering_id,
                    subject_id=actor,
                )
                assert authority.is_owning_teacher is False
                assert authority.reason_code == (
                    conversation_service.REASON_NOT_GATHERING_OWNER
                )
                assert authority.authority_source == "gathering_teacher_ownership"

            owner = await conversation_service.resolve_moderation_authority(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
            assert owner.is_owning_teacher is True

        row = await _visibility_of(conn, message_id)
        assert row["visibility_state"] == "accepted"
        assert row["message_body"] == "Något som står kvar."
    finally:
        await conn.close()


async def test_a_hide_changes_no_account_classroom_course_or_billing_state(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
            )
            await conn.commit()
            before = await _app_table_checksums(conn)

            await moderation.hide_message(
                fixture.gathering_id,
                str(accepted.message.message_id),
                NO_REASON,
                teacher_id=fixture.teacher_id,
                conn=conn,
            )
            await conn.commit()
            after = await _app_table_checksums(conn)

        changed = {
            name
            for name in before
            if before[name] != after.get(name)
        }
        assert changed == {
            "gathering_conversation_messages",
            "gathering_conversation_message_events",
        }, changed
    finally:
        await conn.close()


async def test_the_transition_is_computed_from_the_locked_row_not_from_a_caller(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No caller names a next state; the backend reads the current one.

    The request schema carries a `reason_code` and forbids everything else, so
    there is no field on which a client could propose a visibility. The second
    limb is that the transition is applied to the state actually stored: hiding
    an already-hidden message is a conflict, not a silent success.
    """
    assert set(
        schemas.GatheringConversationModerationRequest.model_fields
    ) == {"reason_code"}
    with pytest.raises(ValidationError):
        schemas.GatheringConversationModerationRequest(  # type: ignore[call-arg]
            reason_code="teacher_moderation_hide",
            visibility_state="deleted",
        )

    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
            )
            message_id = str(accepted.message.message_id)
            await moderation.hide_message(
                fixture.gathering_id,
                message_id,
                NO_REASON,
                teacher_id=fixture.teacher_id,
                conn=conn,
            )
            with pytest.raises(moderation.GatheringModerationConflictError):
                await moderation.hide_message(
                    fixture.gathering_id,
                    message_id,
                    NO_REASON,
                    teacher_id=fixture.teacher_id,
                    conn=conn,
                )
            # And a message that is not in this conversation is not found, so a
            # message id cannot reach across conversations.
            with pytest.raises(moderation.GatheringModerationNotFoundError):
                await moderation.hide_message(
                    fixture.gathering_id,
                    "00000000-0000-4000-8000-000000000000",
                    NO_REASON,
                    teacher_id=fixture.teacher_id,
                    conn=conn,
                )
            await conn.commit()
    finally:
        await conn.close()


# --- The availability field ---------------------------------------------------


async def test_availability_is_composed_from_gathering_ownership(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The entry projection reports §6.2's answer, and composes nothing new."""
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    live_state = classroom_schemas.ClassroomLiveProjection(
        state="live",
        reason_code="live_active",
        gathering_id=fixture.gathering_id,
        starts_at="2026-08-05T10:00:00+00:00",
        ends_at="2026-08-05T11:00:00+00:00",
    )
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            owner = await availability.compose_moderation_availability_for_entry_view(
                classroom_id=fixture.classroom_ids[0],
                subject_id=fixture.teacher_id,
                live_state=live_state,
            )
            assert owner.state == "available"
            assert owner.authority_source == "gathering_teacher_ownership"
            assert owner.reason_code == "gathering_owner_moderation_available"

            # The same subject, through the *other* eligible Classroom: the same
            # answer, because no Classroom takes part (§3.2, §6.2).
            through_other = (
                await availability.compose_moderation_availability_for_entry_view(
                    classroom_id=fixture.classroom_ids[1],
                    subject_id=fixture.teacher_id,
                    live_state=live_state,
                )
            )
            assert through_other == owner

            denied = await availability.compose_moderation_availability_for_entry_view(
                classroom_id=fixture.classroom_ids[0],
                subject_id=learner_id,
                live_state=live_state,
            )
            assert denied.state == "unavailable"
            assert denied.reason_code == (
                conversation_service.REASON_NOT_GATHERING_OWNER
            )

            # No live Gathering to moderate: unavailable on that ground, and no
            # ownership question is asked at all.
            no_gathering = (
                await availability.compose_moderation_availability_for_entry_view(
                    classroom_id=fixture.classroom_ids[0],
                    subject_id=fixture.teacher_id,
                    live_state=classroom_schemas.ClassroomLiveProjection(
                        state="unavailable",
                        reason_code="live_unavailable",
                    ),
                )
            )
            assert no_gathering.state == "unavailable"
            assert no_gathering.reason_code == "no_live_gathering_for_classroom"
    finally:
        await conn.close()


def test_the_availability_field_carries_no_message_and_grants_nothing() -> None:
    projection = classroom_schemas.ClassroomLiveConversationModerationProjection(
        state="unavailable",
        reason_code="subject_does_not_own_parent_gathering",
        authority_source="gathering_teacher_ownership",
    )
    assert set(projection.model_fields) == {
        "state",
        "reason_code",
        "authority_source",
    }
    with pytest.raises(ValidationError):
        classroom_schemas.ClassroomLiveConversationModerationProjection(  # type: ignore[call-arg]
            state="unavailable",
            reason_code="subject_does_not_own_parent_gathering",
            authority_source="gathering_teacher_ownership",
            message="Du kan inte moderera.",
        )

    source = AVAILABILITY_SERVICE_PATH.read_text(encoding="utf-8")
    # The composition performs no transition and reaches no moderation act.
    for forbidden in (
        "hide_message",
        "restore_message",
        "redact_message",
        "delete_message",
        "update_message_visibility",
    ):
        assert forbidden not in source, forbidden


# --- The channel ---------------------------------------------------------------


def test_the_routes_mirror_the_shipped_form_and_are_classified_behind_beta() -> None:
    """Four routes, Gathering-keyed, `TeacherEntryUser`, beta-classified."""
    records = {}
    for action, template in MODERATION_ROUTE_TEMPLATES.items():
        record = lookup_capability_route_classification("POST", template)
        assert record is not None, template
        records[action] = record

    for action, record in records.items():
        assert record.route_group == "gathering_conversation_moderation"
        assert record.auth_boundary == "teacher_entry"
        assert "gathering_conversation_moderation" in record.capabilities
        assert "write_capable" in record.risk_categories
        # Behind the beta cohort, on the same denial the conversation socket
        # carries. No Production activation follows from this act.
        assert record.runtime_posture_decisions == LIVE_CLASSROOM_REDESIGN_POSTURE
        assert dict(record.runtime_posture_decisions)["ios_external_beta_readonly"] == (
            "deny_beta_live_classroom_redesign"
        )
        # Content-bounded: no commerce, entitlement, or account-lifecycle risk
        # category is claimed by a moderation transition.
        for forbidden in (
            "commerce",
            "entitlement",
            "billing",
            "account_lifecycle",
            "platform_enforcement",
        ):
            assert not any(
                forbidden in risk for risk in record.risk_categories
            ), (action, forbidden)

    # Keyed by Gathering, never by Classroom: §3.2/§6.2 admit one moderation
    # surface for one conversation and no per-Classroom one.
    for template in MODERATION_ROUTE_TEMPLATES.values():
        assert "{classroom_id}" not in template
        assert template.startswith("/studio/gatherings/{gathering_id}/")

    routes_source = CLASSROOM_ROUTES_PATH.read_text(encoding="utf-8")
    for template in MODERATION_ROUTE_TEMPLATES.values():
        suffix = template.split("{gathering_id}", 1)[1]
        assert suffix in routes_source, suffix
    assert routes_source.count("gathering_conversation_moderation_service.") >= 4


def test_the_four_routes_are_in_the_mounted_route_order_snapshot() -> None:
    from app.capability_policy_asgi import FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS
    from app.main import app

    mounted: list[tuple[str, str]] = []
    for route in app.routes:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None) or []
        if not path or "{" not in path:
            continue
        for method in sorted(methods):
            if method in {"HEAD", "OPTIONS"}:
                continue
            mounted.append((method, path))

    snapshot = list(FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS)
    for template in MODERATION_ROUTE_TEMPLATES.values():
        assert ("POST", template) in mounted, template
        assert ("POST", template) in snapshot, template

    assert mounted == snapshot
    assert [key for key in mounted if key not in snapshot] == []


def test_moderation_is_off_the_socket() -> None:
    for path in (SOCKET_ROUTE_PATH, DELIVERY_SERVICE_PATH, RECONNECT_SERVICE_PATH):
        source = path.read_text(encoding="utf-8")
        assert "gathering_conversation_moderation_service" not in source, path.name
        for forbidden in ("hide_message", "restore_message", "redact_message"):
            assert forbidden not in source, (path.name, forbidden)

    # The moderation service builds no transport of its own either.
    moderation_source = MODERATION_SERVICE_PATH.read_text(encoding="utf-8")
    for forbidden in (
        "WebSocket",
        "send_json",
        "APIRouter",
        "live_conversation_socket_service",
        "live_conversation_delivery_service",
    ):
        assert forbidden not in moderation_source, forbidden


def test_no_pin_is_built_anywhere_in_this_slice() -> None:
    """§7.2's pinned truth has no substrate in slot `0134`, so it has no act."""
    assert "pinned" not in SUBSTRATE_PATH.read_text(encoding="utf-8").lower()

    for path in (
        MODERATION_SERVICE_PATH,
        AVAILABILITY_SERVICE_PATH,
        MODERATION_CLIENT_PATH,
    ):
        source = path.read_text(encoding="utf-8")
        for forbidden in ("pin_message", "unpin_message", "/pin", "/unpin"):
            assert forbidden not in source, (path.name, forbidden)

    assert "pin" not in moderation.MODERATION_ACTIONS

    for record in iter_capability_route_classifications():
        if record.route_group != "gathering_conversation_moderation":
            continue
        assert "pin" not in record.route_template
        assert not any("pin" in capability for capability in record.capabilities)

    register = REGISTER_SURFACE_PATH.read_text(encoding="utf-8")
    for forbidden in ("pinMessage", "unpinMessage", "pinTeacherConversation"):
        assert forbidden not in register, forbidden


def test_the_fan_out_is_untouched_and_this_slice_delivers_nothing() -> None:
    delivery_source = DELIVERY_SERVICE_PATH.read_text(encoding="utf-8")
    # The fan-out still reaches every held connection for the Gathering and
    # applies no per-subject visibility question. Both limbs are read off the
    # shipped source: the sentence that records the posture, and the absence of
    # the subject-scoped switch that would end it.
    assert "which is why this function tests no visibility rather than" in (
        delivery_source
    )
    assert "include_moderator_visibility" not in delivery_source
    # And it performs no transition of its own.
    for forbidden in (
        "update_message_visibility",
        "visibility_state =",
        "require_transition",
    ):
        assert forbidden not in delivery_source, forbidden

    # Nothing in this slice imports, calls, or wraps the fan-out.
    moderation_tree = ast.parse(
        MODERATION_SERVICE_PATH.read_text(encoding="utf-8")
    )
    imported: set[str] = set()
    for node in ast.walk(moderation_tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
    assert "live_conversation_delivery_service" not in imported
    assert "live_conversation_socket_service" not in imported
    assert "live_conversation_reconnect_service" not in imported


async def test_a_held_learner_socket_receives_nothing_from_a_transition(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import live_conversation_delivery_service as delivery_service
    from app.services import live_conversation_socket_service as socket_service
    from tests.test_live_conversation_write_intake_l4s4 import (
        CLASSROOM_ID,
        _FakeTransport,
        _gathering_per_classroom,
        _hold_socket,
        _release,
        _stub_live_state,
    )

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
        task = await _hold_socket(
            registry,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )

        with _pinned(monkeypatch, conn):
            accepted = await delivery_service.accept_and_deliver_message(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                payload=schemas.GatheringConversationAcceptMessageRequest(
                    message_body="En reflektion."
                ),
                broadcast_window=OPEN_BROADCAST_WINDOW,
                registry=registry,
            )
            delivered_before = list(learner_transport.received)
            assert [
                frame["message"]["visibility_state"] for frame in delivered_before
            ] == ["accepted"]

            await moderation.hide_message(
                fixture.gathering_id,
                str(accepted.accepted.message.message_id),
                NO_REASON,
                teacher_id=fixture.teacher_id,
                conn=conn,
            )
            await conn.commit()
            await asyncio.sleep(0)

        # Nothing was put on the wire by the transition. The successor act is
        # what changes this; this act does not pretend it already has.
        assert learner_transport.received == delivered_before
        assert learner_transport.close_calls == []

        await _release(task)
    finally:
        await conn.close()


def test_the_successor_seam_is_documented_where_it_is_load_bearing() -> None:
    def _prose(path: Path) -> str:
        """Docstring/comment prose with line wrapping flattened out."""
        text = path.read_text(encoding="utf-8")
        for marker in ("\n    ", "\n/// ", "\n  /// ", "\n#   ", "\n"):
            text = text.replace(marker, " ")
        while "  " in text:
            text = text.replace("  ", " ")
        return text

    backend = _prose(MODERATION_SERVICE_PATH)
    assert "already-connected learner" in backend
    assert "not updated by this act alone" in backend
    assert "successor" in backend
    # And it names where the realtime path is, without reaching it.
    assert "live_conversation_moderation_delivery_service" in backend

    surface = _prose(REGISTER_SURFACE_PATH)
    assert "already-connected subjects" in surface
    assert "Subject-scoped moderation delivery" in surface
    assert "could not remove an item if it wanted to" in surface

    controller = _prose(
        ROOT_DIR
        / "frontend"
        / "lib"
        / "features"
        / "classrooms"
        / "application"
        / "live_conversation_socket_controller.dart"
    )
    assert "subject-scoped moderation delivery" in controller
    assert "the backend's instruction, never this client's judgement" in controller


def test_the_client_merge_has_no_removal_path(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stated seam, asserted rather than asserted-about.

    The Dart merge keys on message identity and only ever adds or replaces, and
    the reconnect cursor bounds the gap-fill from below. Both are read from the
    shipped sources, so the claim in the docstrings is checked against the code
    it describes.
    """
    merge_source = (
        ROOT_DIR
        / "frontend"
        / "lib"
        / "features"
        / "classrooms"
        / "data"
        / "live_conversation_delivered_message.dart"
    ).read_text(encoding="utf-8")
    assert "byMessageId[delivered.messageId] = delivered;" in merge_source
    for forbidden in (".remove(", ".removeWhere(", "where((message)"):
        assert forbidden not in merge_source.split(
            "List<LiveConversationPendingIntent>"
        )[0], forbidden

    reconnect_source = RECONNECT_SERVICE_PATH.read_text(encoding="utf-8")
    assert "after_message_sequence" in reconnect_source


def test_moderation_records_its_transition_as_evidence() -> None:
    source = MODERATION_SERVICE_PATH.read_text(encoding="utf-8")
    for field in (
        '"previous_visibility_state"',
        '"next_visibility_state"',
        '"actor_subject_id"',
        '"authority_source"',
        '"reason_code"',
    ):
        assert field in source, field
    for asserted_absence in (
        '"account_sanction": False',
        '"classroom_removal": False',
        '"course_access_change": False',
        '"billing_effect": False',
        '"platform_enforcement": False',
        '"per_classroom_moderation_view": False',
        '"pin_transition": False',
        '"frontend_authority": False',
        '"substrate_defined": False',
        '"fan_out_touched": False',
        '"subject_scoped_delivery": False',
    ):
        assert asserted_absence in source, asserted_absence
    assert '"raw_content_logged": False' in source
    # And the durable row is written where it can only exist with the act it is
    # evidence of: in the transition's own transaction, never on its own.
    assert "append_gathering_message_event" in source
    assert "no message-event table" not in source


def test_this_slice_defines_no_substrate() -> None:
    for path in (
        MODERATION_SERVICE_PATH,
        AVAILABILITY_SERVICE_PATH,
        ROOT_DIR / "backend" / "app" / "repositories" / "gathering_conversations.py",
    ):
        source = path.read_text(encoding="utf-8").lower()
        for forbidden in (
            "create table",
            "alter table",
            "create index",
            "add column",
        ):
            assert forbidden not in source, (path.name, forbidden)

    slots_dir = ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots"
    slot_files = sorted(slots_dir.glob("V2_*.sql"))
    assert slot_files
    consumed_slot = "V2_0134_gathering_conversation_substrate"
    for path in (
        MODERATION_SERVICE_PATH,
        AVAILABILITY_SERVICE_PATH,
        ROOT_DIR / "backend" / "app" / "repositories" / "gathering_conversations.py",
    ):
        source = path.read_text(encoding="utf-8").lower()
        for slot_file in slot_files:
            if slot_file.stem == consumed_slot:
                continue
            assert slot_file.stem.lower() not in source, (path.name, slot_file.name)


def test_asyncio_loop_is_not_required_for_the_pure_guards() -> None:
    """A guard that needs no loop is a guard that reaches no substrate."""
    assert asyncio.iscoroutinefunction(moderation.hide_message)
    assert not asyncio.iscoroutinefunction(moderation.require_transition)
