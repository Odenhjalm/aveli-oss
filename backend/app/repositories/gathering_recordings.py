from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
import hashlib
import json
from typing import Any
from uuid import uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..config import settings
from ..db import pool


Row = dict[str, Any]


class RecordingEvidenceCorrelationError(RuntimeError):
    reason_code = "recording_provider_evidence_correlation_ambiguous"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _text(value: Any) -> str:
    return str(value or "").strip()


def _safe_reason(value: Any, default: str) -> str:
    candidate = _text(value).lower()
    if candidate and all(character.isalnum() or character in "_.:-" for character in candidate):
        return candidate
    return default


_RECORDING_SELECT = """
    select
        recording.id::text as recording_id,
        recording.id::text as id,
        recording.gathering_id::text as gathering_id,
        recording.lifecycle_state,
        recording.lifecycle_state as state,
        recording.authority_version,
        recording.current_attempt_id::text as current_attempt_id,
        case
          when attempt.attempt_state <> 'open' then attempt.attempt_state
          when recording.accepted_segment_id is not null then 'active'
          when command.command_state = 'pending' then 'created'
          when command.command_state = 'claimed' then 'dispatching'
          when command.command_state in ('acknowledged', 'awaiting_evidence') then 'acknowledged'
          when command.command_state = 'unknown' then 'unknown'
          else attempt.attempt_state
        end as current_attempt_state,
        command.id::text as current_command_id,
        command.command_kind as current_command_kind,
        attempt.provider_egress_reference as current_provider_reference_id,
        recording.accepted_segment_id::text as accepted_segment_id,
        closure.id::text as closure_obligation_id,
        recording.accepted_output_descriptor_id::text as output_descriptor_id,
        case when recording.lifecycle_state = 'completed'
          then recording.authority_version else null end as completed_version,
        recording.artifact_handoff_id::text as handoff_obligation_id,
        recording.reason_code,
        recording.created_at,
        recording.updated_at
      from app.gathering_recordings as recording
      left join app.gathering_recording_attempts as attempt
        on attempt.id = recording.current_attempt_id
      left join lateral (
        select provider_command.*
          from app.recording_provider_commands as provider_command
         where provider_command.recording_id = recording.id
           and provider_command.attempt_id = recording.current_attempt_id
         order by
           case when provider_command.command_kind = 'stop' then 0 else 1 end,
           provider_command.created_at desc,
           provider_command.id
         limit 1
      ) as command on true
      left join app.gathering_recording_closure_obligations as closure
        on closure.recording_id = recording.id
       and closure.attempt_id = recording.current_attempt_id
"""


async def _fetchone(conn: Any, query: str, params: Sequence[Any] = ()) -> Row | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, tuple(params))
        row = await cur.fetchone()
    return dict(row) if row is not None else None


async def _fetchall(conn: Any, query: str, params: Sequence[Any] = ()) -> list[Row]:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, tuple(params))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def _recording_by_id(recording_id: str, conn: Any, *, for_update: bool = False) -> Row | None:
    suffix = " for update of recording" if for_update else ""
    return await _fetchone(
        conn,
        f"{_RECORDING_SELECT} where recording.id = %s::uuid{suffix}",
        (recording_id,),
    )


async def get_recording_by_gathering(
    *, gathering_id: str, conn: Any | None = None
) -> Row | None:
    if conn is not None:
        return await _fetchone(
            conn,
            f"{_RECORDING_SELECT} where recording.gathering_id = %s::uuid",
            (gathering_id,),
        )
    async with pool.connection() as owned_conn:  # type: ignore[attr-defined]
        return await get_recording_by_gathering(
            gathering_id=gathering_id,
            conn=owned_conn,
        )


async def get_recording_by_gathering_for_update(*, gathering_id: str, conn: Any) -> Row | None:
    return await _fetchone(
        conn,
        f"{_RECORDING_SELECT} where recording.gathering_id = %s::uuid for update of recording",
        (gathering_id,),
    )


async def read_start_availability_basis(
    *, gathering_id: str, actor_subject_id: str | None = None,
    teacher_subject_id: str | None = None, provider_name: str = "livekit", conn: Any
) -> Row:
    actor_id = actor_subject_id or teacher_subject_id
    row = await _fetchone(
        conn,
        """
        select
          exists(select 1 from app.auth_subjects where user_id = %s::uuid)
            as app_entry_accepted,
          exists(select 1 from app.auth_subjects where user_id = %s::uuid)
            as teacher_rights_accepted,
          exists(
            select 1
              from app.gatherings gathering
              join app.classroom_schedules schedule on schedule.id = gathering.id
              join app.classrooms classroom on classroom.id = schedule.classroom_id
              join app.course_families family on family.id = classroom.course_group_id
             where gathering.id = %s::uuid
               and family.teacher_id = %s::uuid
          ) as gathering_control_accepted,
          exists(
            select 1 from app.classroom_sessions session
             where session.schedule_id = %s::uuid
               and session.lifecycle_status = 'live'
          ) as live_running,
          not exists(
            select 1 from app.gathering_recordings recording
             where recording.gathering_id = %s::uuid
          ) as recording_absent,
          true as provider_capability_supported,
          mapping.id is not null as room_mapping_current,
          mapping.id::text as room_mapping_id,
          %s::text as provider_name
        from (select 1) seed
        left join lateral (
          select provider_mapping.id
            from app.provider_room_mappings provider_mapping
           where provider_mapping.provider_name = %s
             and provider_mapping.mapping_status = 'active'
             and provider_mapping.backend_live_activity_key like
                 ('%%gathering:' || %s::text)
           order by provider_mapping.accepted_at desc, provider_mapping.id
           limit 1
        ) mapping on true
        """,
        (
            actor_id, actor_id, gathering_id, actor_id, gathering_id,
            gathering_id, provider_name, provider_name, gathering_id,
        ),
    )
    basis = row or {}
    basis["provider_config_valid"] = bool(
        _text(settings.livekit_api_key)
        and _text(settings.livekit_api_secret)
        and _text(settings.livekit_api_url).startswith("https://")
    )
    basis["environment_enabled"] = bool(settings.recording_provider_runtime_enabled)
    return basis


async def _append_lifecycle_event(
    *, recording_id: str, gathering_id: str, observed_version: int,
    resulting_version: int | None, event_type: str, previous_state: str | None,
    next_state: str | None, reason_code: str, conn: Any,
    actor_class: str = "system", actor_subject_id: str | None = None,
    request_id: str | None = None, request_fingerprint: str | None = None,
    attempt_id: str | None = None, command_id: str | None = None,
    closure_obligation_id: str | None = None,
    evidence_decision_id: str | None = None, handoff_id: str | None = None,
) -> Row:
    return (await _fetchone(
        conn,
        """
        insert into app.gathering_recording_lifecycle_events (
          recording_id, gathering_id, recording_event_sequence,
          observed_recording_version, resulting_recording_version,
          event_type, previous_state, next_state, actor_class, actor_subject_id,
          request_id, request_fingerprint, attempt_id, command_id,
          closure_obligation_id, evidence_decision_id, handoff_id,
          reason_code, safe_metadata
        ) values (
          %s::uuid, %s::uuid,
          (select coalesce(max(recording_event_sequence), 0) + 1
             from app.gathering_recording_lifecycle_events where recording_id = %s::uuid),
          %s, %s, %s, %s, %s, %s, %s::uuid, %s, %s,
          %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s, '{}'::jsonb
        ) returning id::text as id
        """,
        (
            recording_id, gathering_id, recording_id, observed_version,
            resulting_version, event_type, previous_state, next_state,
            actor_class, actor_subject_id, request_id, request_fingerprint,
            attempt_id, command_id, closure_obligation_id,
            evidence_decision_id, handoff_id,
            _safe_reason(reason_code, "recording_event_recorded"),
        ),
    )) or {}


async def create_or_reuse_first_start(
    *, gathering_id: str, actor_subject_id: str, request_id: str,
    request_fingerprint: str, provider_name: str,
    room_mapping_id: str | None = None, provider_room_mapping_id: str | None = None,
    output_slot_id: str, conn: Any
) -> Row:
    existing = await get_recording_by_gathering_for_update(
        gathering_id=gathering_id, conn=conn
    )
    if existing is not None:
        return {"recording": existing, "inserted": False,
                "command": {"id": existing.get("current_command_id")}}
    mapping_id = room_mapping_id or provider_room_mapping_id
    if not mapping_id:
        raise RuntimeError("recording_provider_room_mapping_missing")
    recording_id, attempt_id, command_id = str(uuid4()), str(uuid4()), str(uuid4())
    await _fetchone(
        conn,
        """
        insert into app.gathering_recordings (
          id, gathering_id, lifecycle_state, authority_version,
          current_attempt_id, started_by_subject_id, start_request_id,
          start_request_fingerprint, reason_code
        ) values (%s::uuid, %s::uuid, 'start_requested', 1, %s::uuid,
          %s::uuid, %s, %s, 'recording_start_requested')
        returning id
        """,
        (recording_id, gathering_id, attempt_id, actor_subject_id,
         request_id, request_fingerprint),
    )
    await _fetchone(
        conn,
        """
        insert into app.gathering_recording_attempts (
          id, recording_id, gathering_id, attempt_number, attempt_state,
          provider_name, provider_room_mapping_id, request_id,
          request_fingerprint, requested_by_subject_id
        ) values (%s::uuid, %s::uuid, %s::uuid, 1, 'open', %s, %s::uuid,
          %s, %s, %s::uuid) returning id
        """,
        (attempt_id, recording_id, gathering_id, provider_name, mapping_id,
         request_id, request_fingerprint, actor_subject_id),
    )
    await _fetchone(
        conn,
        """
        insert into app.recording_provider_commands (
          id, recording_id, gathering_id, attempt_id, command_kind,
          command_state, provider_name, provider_room_mapping_id,
          output_slot_id, accepted_recording_version, request_id,
          request_fingerprint
        ) values (%s::uuid, %s::uuid, %s::uuid, %s::uuid, 'start', 'pending',
          %s, %s::uuid, %s::uuid, 1, %s, %s) returning id
        """,
        (command_id, recording_id, gathering_id, attempt_id, provider_name,
         mapping_id, output_slot_id, request_id, request_fingerprint),
    )
    await _append_lifecycle_event(
        recording_id=recording_id, gathering_id=gathering_id,
        observed_version=1, resulting_version=1, event_type="recording_created",
        previous_state=None, next_state="start_requested",
        actor_class="teacher", actor_subject_id=actor_subject_id,
        request_id=request_id, request_fingerprint=request_fingerprint,
        attempt_id=attempt_id, command_id=command_id,
        reason_code="recording_start_requested", conn=conn,
    )
    recording = await _recording_by_id(recording_id, conn)
    return {"recording": recording, "attempt": {"id": attempt_id},
            "command": {"id": command_id}, "inserted": True}


async def create_retry_attempt_and_command(
    *, recording_id: str, expected_version: int, actor_subject_id: str,
    request_id: str, request_fingerprint: str, provider_name: str,
    room_mapping_id: str | None = None, provider_room_mapping_id: str | None = None,
    output_slot_id: str, conn: Any
) -> Row:
    recording = await _recording_by_id(recording_id, conn, for_update=True)
    if recording is None or int(recording["authority_version"]) != expected_version:
        raise RuntimeError("recording_version_conflict")
    existing = await _fetchone(
        conn,
        """select command.id::text as id from app.recording_provider_commands command
             where command.recording_id = %s::uuid and command.request_id = %s
             limit 1""",
        (recording_id, request_id),
    )
    if existing:
        return {"recording": recording, "command": existing, "inserted": False}
    mapping_id = room_mapping_id or provider_room_mapping_id
    if not mapping_id:
        raise RuntimeError("recording_provider_room_mapping_missing")
    attempt_id, command_id = str(uuid4()), str(uuid4())
    next_number_row = await _fetchone(
        conn,
        "select coalesce(max(attempt_number), 0) + 1 as number from app.gathering_recording_attempts where recording_id"
        " = %s::uuid",
        (recording_id,),
    )
    next_number = int((next_number_row or {}).get("number") or 1)
    await _fetchone(
        conn,
        """insert into app.gathering_recording_attempts (
          id, recording_id, gathering_id, attempt_number, attempt_state,
          provider_name, provider_room_mapping_id, request_id,
          request_fingerprint, requested_by_subject_id
        ) values (%s::uuid, %s::uuid, %s::uuid, %s, 'open', %s, %s::uuid,
          %s, %s, %s::uuid) returning id""",
        (attempt_id, recording_id, recording["gathering_id"], next_number,
         provider_name, mapping_id, request_id, request_fingerprint,
         actor_subject_id),
    )
    await _fetchone(
        conn,
        """insert into app.recording_provider_commands (
          id, recording_id, gathering_id, attempt_id, command_kind,
          command_state, provider_name, provider_room_mapping_id,
          output_slot_id, accepted_recording_version, request_id,
          request_fingerprint
        ) values (%s::uuid, %s::uuid, %s::uuid, %s::uuid, 'start', 'pending',
          %s, %s::uuid, %s::uuid, %s, %s, %s) returning id""",
        (command_id, recording_id, recording["gathering_id"], attempt_id,
         provider_name, mapping_id, output_slot_id, expected_version + 1,
         request_id, request_fingerprint),
    )
    await _fetchone(
        conn,
        """update app.gathering_recordings set current_attempt_id = %s::uuid,
          authority_version = authority_version + 1,
          reason_code = 'recording_retry_requested'
          where id = %s::uuid and authority_version = %s returning id""",
        (attempt_id, recording_id, expected_version),
    )
    await _append_lifecycle_event(
        recording_id=recording_id, gathering_id=recording["gathering_id"],
        observed_version=expected_version, resulting_version=expected_version + 1,
        event_type="retry_attempt_created", previous_state="start_requested",
        next_state="start_requested", actor_class="teacher",
        actor_subject_id=actor_subject_id, request_id=request_id,
        request_fingerprint=request_fingerprint, attempt_id=attempt_id,
        command_id=command_id, reason_code="recording_retry_requested", conn=conn,
    )
    return {"recording": await _recording_by_id(recording_id, conn),
            "attempt": {"id": attempt_id}, "command": {"id": command_id},
            "inserted": True}


async def create_or_reuse_closure_obligation(
    *, recording_id: str, expected_version: int, attempt_id: str | None,
    obligation_kind: str, target_state: str, create_stop_command: bool,
    request_id: str, request_fingerprint: str, actor_subject_id: str,
    conn: Any
) -> Row:
    if not attempt_id:
        raise RuntimeError("recording_attempt_missing")
    recording = await _recording_by_id(recording_id, conn, for_update=True)
    if recording is None:
        raise RuntimeError("recording_not_found")
    existing = await _fetchone(
        conn,
        """select id::text as id from app.gathering_recording_closure_obligations
             where attempt_id = %s::uuid""",
        (attempt_id,),
    )
    if existing:
        command = await _fetchone(
            conn,
            "select id::text as id from app.recording_provider_commands where closure_obligation_id = %s::uuid",
            (existing["id"],),
        )
        return {"recording": recording, "obligation": existing,
                "command": command, "inserted": False}
    if int(recording["authority_version"]) != expected_version:
        raise RuntimeError("recording_version_conflict")
    obligation_id = str(uuid4())
    command_id = str(uuid4()) if create_stop_command else None
    obligation_state = (
        "satisfied" if target_state == "cancelled"
        else "reconciliation_required" if target_state == "reconciliation_required"
        else "open"
    )
    await _fetchone(
        conn,
        """insert into app.gathering_recording_closure_obligations (
          id, recording_id, gathering_id, attempt_id, obligation_kind,
          target_state, obligation_state, request_id, request_fingerprint,
          requested_by_subject_id, accepted_recording_version, satisfied_at,
          reason_code
        ) values (%s::uuid, %s::uuid, %s::uuid, %s::uuid, %s, %s, %s,
          %s, %s, %s::uuid, %s, case when %s = 'satisfied' then now() end,
          'recording_closure_obligation_accepted') returning id""",
        (obligation_id, recording_id, recording["gathering_id"], attempt_id,
         obligation_kind, target_state, obligation_state, request_id,
         request_fingerprint, actor_subject_id, expected_version + 1,
         obligation_state),
    )
    if command_id:
        attempt = (
            await _fetchone(
                conn,
                "select provider_name, provider_room_mapping_id::text as mapping_id from"
                " app.gathering_recording_attempts where id = %s::uuid",
                (attempt_id,),
            )
            or {}
        )
        await _fetchone(
            conn,
            """insert into app.recording_provider_commands (
              id, recording_id, gathering_id, attempt_id, closure_obligation_id,
              command_kind, command_state, provider_name,
              provider_room_mapping_id, accepted_recording_version,
              request_id, request_fingerprint
            ) values (%s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid,
              'stop', 'pending', %s, %s::uuid, %s, %s, %s) returning id""",
            (command_id, recording_id, recording["gathering_id"], attempt_id,
             obligation_id, attempt.get("provider_name"), attempt.get("mapping_id"),
             expected_version + 1, request_id, request_fingerprint),
        )
    if target_state == "cancelled":
        await _fetchone(
            conn,
            """update app.gathering_recording_attempts
                  set attempt_state = 'closed_never_active', closed_at = now()
                where id = %s::uuid and attempt_state = 'open' returning id""",
            (attempt_id,),
        )
        await _fetchone(
            conn,
            """update app.recording_provider_commands set command_state = 'stale',
                  reason_code = 'recording_pending_start_cancelled', closed_at = now()
                where attempt_id = %s::uuid and command_kind = 'start'
                  and command_state = 'pending' returning id""",
            (attempt_id,),
        )
    elif target_state == "reconciliation_required":
        await _fetchone(
            conn,
            """update app.gathering_recording_attempts
                  set attempt_state = 'reconciliation_required'
                where id = %s::uuid and attempt_state = 'open' returning id""",
            (attempt_id,),
        )
    updated = await _fetchone(
        conn,
        """update app.gathering_recordings set lifecycle_state = %s,
          authority_version = authority_version + 1,
          reason_code = 'recording_closure_obligation_accepted'
          where id = %s::uuid and authority_version = %s returning id""",
        (target_state, recording_id, expected_version),
    )
    if updated is None:
        raise RuntimeError("recording_version_conflict")
    event_type = "recording_cancelled" if target_state == "cancelled" else (
        "reconciliation_required" if target_state == "reconciliation_required"
        else "closure_obligation_accepted"
    )
    await _append_lifecycle_event(
        recording_id=recording_id, gathering_id=recording["gathering_id"],
        observed_version=expected_version, resulting_version=expected_version + 1,
        event_type=event_type, previous_state=recording["state"],
        next_state=target_state, actor_class="teacher",
        actor_subject_id=actor_subject_id, request_id=request_id,
        request_fingerprint=request_fingerprint, attempt_id=attempt_id,
        command_id=command_id, closure_obligation_id=obligation_id,
        reason_code="recording_closure_obligation_accepted", conn=conn,
    )
    return {"recording": await _recording_by_id(recording_id, conn),
            "obligation": {"id": obligation_id},
            "command": {"id": command_id} if command_id else None,
            "inserted": True}


async def claim_provider_command(
    *, command_id: str, conn: Any,
    expected_recording_version: int | None = None,
    live_running: bool | None = None
) -> Row | None:
    command = await _fetchone(
        conn,
        """select command.*, recording.lifecycle_state,
          recording.authority_version, recording.gathering_id::text as gathering_id_text,
          closure.id::text as closure_id,
          attempt.provider_egress_reference,
          mapping.provider_room_name, mapping.provider_room_id
        from app.recording_provider_commands command
        join app.gathering_recordings recording on recording.id = command.recording_id
        join app.gathering_recording_attempts attempt on attempt.id = command.attempt_id
        left join app.gathering_recording_closure_obligations closure
          on closure.id = command.closure_obligation_id
        join app.provider_room_mappings mapping on mapping.id = command.provider_room_mapping_id
        where command.id = %s::uuid for update of command, recording""",
        (command_id,),
    )
    if command is None or command["command_state"] not in {"pending", "retryable"}:
        return None
    version = int(command["authority_version"])
    if expected_recording_version is not None and version != expected_recording_version:
        return None
    kind = command["command_kind"]
    if kind == "start":
        effective_live = live_running
        if effective_live is None:
            live_row = await _fetchone(
                conn,
                "select exists(select 1 from app.classroom_sessions where schedule_id = %s::uuid and lifecycle_status ="
                " 'live') as running",
                (command["gathering_id_text"],),
            )
            effective_live = bool((live_row or {}).get("running"))
        if not effective_live or command["lifecycle_state"] != "start_requested" or command.get("closure_id"):
            return None
    elif command["lifecycle_state"] != "stop_requested":
        return None
    claim_token, dispatch_id = str(uuid4()), str(uuid4())
    updated = await _fetchone(
        conn,
        """update app.recording_provider_commands set command_state = 'claimed',
          claim_token = %s::uuid, claimed_at = now(),
          claimed_recording_version = %s
          where id = %s::uuid and command_state in ('pending', 'retryable')
          returning id::text as id""",
        (claim_token, version, command_id),
    )
    if updated is None:
        return None
    await append_provider_command_dispatch_event(
        command_id=command_id, dispatch_attempt_id=dispatch_id,
        event_type="claimed", result_status="claimed",
        reason_code="recording_provider_command_claimed",
        provider_reference_id=None, provider_status=None, conn=conn,
    )
    room_name = command.get("provider_room_name") or command.get("provider_room_id")
    output_slot_id = str(command["output_slot_id"]) if command.get("output_slot_id") else None
    output_locator = None
    if output_slot_id:
        output_locator = (
            f"live-recordings/recordings/{command['recording_id']}/"
            f"attempts/{command['attempt_id']}/{output_slot_id}.mp4"
        )
    return {
        "id": command_id,
        "command_id": command_id,
        "command_kind": kind,
        "recording_id": str(command["recording_id"]),
        "gathering_id": command["gathering_id_text"],
        "attempt_id": str(command["attempt_id"]),
        "authority_version": version,
        "dispatch_attempt_id": dispatch_id,
        "provider_room_name": str(room_name),
        "provider_egress_reference": command.get("provider_egress_reference"),
        "output_slot_id": output_slot_id,
        "declared_output_locator": output_locator,
        "recording": await _recording_by_id(str(command["recording_id"]), conn),
    }


async def append_provider_command_dispatch_event(
    *, command_id: str, conn: Any, dispatch_attempt_id: str | None = None,
    event_type: str | None = None, result_status: str | None = None,
    dispatch_result: str | None = None, reason_code: str | None = None,
    provider_reference_id: str | None = None, provider_status: str | None = None,
    **_: Any
) -> Row:
    del dispatch_attempt_id
    command = await _fetchone(
        conn,
        "select attempt_id::text as attempt_id, recording_id::text as recording_id from app.recording_provider_commands"
        " where id = %s::uuid",
        (command_id,),
    )
    if command is None:
        raise RuntimeError("recording_provider_command_missing")
    raw = _text(dispatch_result or result_status or event_type)
    mapping = {
        "dispatching": "dispatched", "dispatch_started": "dispatched",
        "dispatch_rejected": "rejected", "outcome_unknown": "unknown",
        "dispatch_outcome_unknown": "unknown", "acknowledged": "acknowledged",
        "rejected": "rejected", "unknown": "unknown", "claimed": "claimed",
        "timeout": "timeout", "transport_error": "transport_error",
        "stale": "stale_not_dispatched",
    }
    normalized = mapping.get(raw, raw)
    if normalized not in {
        "claimed", "stale_not_dispatched", "dispatched", "acknowledged",
        "rejected", "timeout", "transport_error", "unknown",
    }:
        normalized = "unknown"
    return (await _fetchone(
        conn,
        """insert into app.recording_provider_command_dispatch_events (
          command_id, attempt_id, recording_id, dispatch_sequence,
          dispatch_result, provider_reference_id, reason_code, safe_metadata
        ) values (%s::uuid, %s::uuid, %s::uuid,
          (select coalesce(max(dispatch_sequence), 0) + 1
             from app.recording_provider_command_dispatch_events where command_id = %s::uuid),
          %s, %s, %s, %s::jsonb)
        returning id::text as id, dispatch_sequence, dispatch_result""",
        (command_id, command["attempt_id"], command["recording_id"], command_id,
         normalized, provider_reference_id,
         _safe_reason(reason_code, "recording_provider_command_evidence"),
         Jsonb({"provider_status_present": bool(provider_status)})),
    )) or {}


async def update_provider_command_state(
    *, command_id: str, command_status: str, conn: Any,
    provider_reference_id: str | None = None,
    provider_egress_reference: str | None = None,
    provider_egress_reference_hash: str | None = None,
    reason_code: str | None = None, last_error_code: str | None = None,
    **_: Any
) -> Row:
    command = await _fetchone(
        conn,
        "select command_kind, attempt_id::text as attempt_id, recording_id::text as recording_id from"
        " app.recording_provider_commands where id = %s::uuid for update",
        (command_id,),
    )
    if command is None:
        raise RuntimeError("recording_provider_command_missing")
    status = "unknown" if command_status == "outcome_unknown" else command_status
    if status not in {"acknowledged", "rejected", "unknown", "retryable", "stale", "closed"}:
        raise RuntimeError("recording_provider_command_status_invalid")
    reference = provider_reference_id or provider_egress_reference
    stored_status = "retryable" if status == "rejected" and command["command_kind"] == "stop" else status
    await _fetchone(
        conn,
        """update app.recording_provider_commands set command_state = %s,
          provider_reference_id = coalesce(provider_reference_id, %s),
          reason_code = %s,
          closed_at = case when %s in ('rejected','unknown','stale','closed') then now() else closed_at end
          where id = %s::uuid returning id""",
        (stored_status, reference,
         _safe_reason(reason_code or last_error_code, "recording_provider_command_result"),
         status, command_id),
    )
    if reference:
        reference_hash = provider_egress_reference_hash or _hash(reference)
        current_attempt = await _fetchone(
            conn,
            "select provider_egress_reference from app.gathering_recording_attempts where id = %s::uuid for update",
            (command["attempt_id"],),
        ) or {}
        current_reference = current_attempt.get("provider_egress_reference")
        if current_reference and current_reference != reference:
            raise RuntimeError("recording_provider_egress_reference_conflict")
        await _fetchone(
            conn,
            """update app.gathering_recording_attempts
                  set provider_egress_reference = coalesce(provider_egress_reference, %s),
                      provider_egress_reference_hash = coalesce(provider_egress_reference_hash, %s)
                where id = %s::uuid returning id""",
            (reference, reference_hash, command["attempt_id"]),
        )
    if status == "rejected" and command["command_kind"] == "start":
        await _fetchone(
            conn,
            """update app.gathering_recording_attempts
                  set attempt_state = 'closed_never_active', closed_at = now()
                where id = %s::uuid and attempt_state = 'open' returning id""",
            (command["attempt_id"],),
        )
    return {"recording": await _recording_by_id(command["recording_id"], conn),
            "command": {"id": command_id, "command_status": stored_status}}


async def resolve_recording_evidence_correlation(
    *, provider_name: str, provider_egress_reference: str,
    provider_egress_reference_hash: str, conn: Any,
    provider_room_mapping_id: str | None = None
) -> Row | None:
    rows = await _fetchall(
        conn,
        """select attempt.provider_room_mapping_id::text as provider_room_mapping_id,
          attempt.gathering_id::text as gathering_id,
          attempt.recording_id::text as recording_id,
          attempt.id::text as attempt_id,
          command.id::text as command_id,
          command.output_slot_id::text as command_output_slot_id,
          recording.accepted_segment_id::text as segment_id
        from app.gathering_recording_attempts attempt
        join app.gathering_recordings recording on recording.id = attempt.recording_id
        join app.recording_provider_commands command
          on command.attempt_id = attempt.id and command.command_kind = 'start'
        where attempt.provider_name = %s
          and attempt.provider_egress_reference_hash = %s
          and attempt.provider_egress_reference = %s
          and (%s::uuid is null or attempt.provider_room_mapping_id = %s::uuid)
        order by attempt.created_at desc limit 2""",
        (provider_name, provider_egress_reference_hash,
         provider_egress_reference, provider_room_mapping_id,
         provider_room_mapping_id),
    )
    if len(rows) > 1:
        raise RecordingEvidenceCorrelationError()
    if not rows:
        return None
    return {**rows[0], "correlation_status": "exact"}


async def persist_and_enqueue_normalized_evidence(
    *, provider_name: str, provider_scope_hash: str, provider_event_id: str,
    payload_hash: str, event_class: str, signature_status: str,
    receipt_disposition: str, classifier_profile: str,
    normalized_status: str, terminal_outcome_class: str,
    provider_reported_at: datetime | None,
    provider_room_mapping_id: str | None,
    provider_egress_reference: str, provider_egress_reference_hash: str,
    command_output_slot_id: str | None, gathering_id: str | None,
    recording_id: str | None, attempt_id: str | None, command_id: str | None,
    segment_id: str | None, correlation_status: str,
    output_evidence: Sequence[Mapping[str, Any]], conn: Any
) -> Row:
    identity = await _fetchone(
        conn,
        """insert into app.recording_provider_event_identities (
          provider_name, provider_scope_hash, provider_event_id
        ) values (%s, %s, %s)
        on conflict (provider_name, provider_scope_hash, provider_event_id)
        do nothing returning id::text as id""",
        (provider_name, provider_scope_hash, provider_event_id),
    )
    inserted_identity = identity is not None
    if identity is None:
        identity = await _fetchone(
            conn,
            """select id::text as id from app.recording_provider_event_identities
                 where provider_name = %s and provider_scope_hash = %s
                   and provider_event_id = %s""",
            (provider_name, provider_scope_hash, provider_event_id),
        )
    if identity is None:
        raise RuntimeError("recording_provider_event_identity_persistence_failed")
    existing_receipt = await _fetchone(
        conn,
        """select receipt.id::text as id, queue.id::text as queue_id
          from app.recording_provider_evidence_receipts receipt
          left join app.recording_provider_evidence_queue queue on queue.receipt_id = receipt.id
          where receipt.event_identity_id = %s::uuid and receipt.payload_hash = %s""",
        (identity["id"], payload_hash),
    )
    if existing_receipt:
        return {"inserted": False, "receipt": existing_receipt,
                "queue": {"id": existing_receipt.get("queue_id")} if existing_receipt.get("queue_id") else None}
    prior = await _fetchone(
        conn,
        "select exists(select 1 from app.recording_provider_evidence_receipts where event_identity_id = %s::uuid) as"
        " present",
        (identity["id"],),
    )
    conflicting = bool((prior or {}).get("present")) and not inserted_identity
    receipt = await _fetchone(
        conn,
        """insert into app.recording_provider_evidence_receipts (
          event_identity_id, payload_hash, event_class, signature_status,
          receipt_disposition
        ) values (%s::uuid, %s, %s, %s, %s)
        returning id::text as id""",
        (identity["id"], payload_hash, event_class, signature_status,
         "conflicting_replay" if conflicting else receipt_disposition),
    )
    if receipt is None:
        raise RuntimeError("recording_provider_receipt_persistence_failed")
    normalized_correlation = "conflicting" if conflicting else correlation_status
    queue = await _fetchone(
        conn,
        """insert into app.recording_provider_evidence_queue (
          event_identity_id, receipt_id, provider_name,
          evidence_schema_version, classifier_profile, normalized_status,
          terminal_outcome_class, provider_reported_at,
          provider_room_mapping_id, provider_egress_reference,
          provider_egress_reference_hash, command_output_slot_id,
          gathering_id, recording_id, attempt_id, command_id, segment_id,
          correlation_status, queue_status
        ) values (%s::uuid, %s::uuid, %s, 'recording_provider_evidence_v1',
          %s, %s, %s, %s, %s::uuid, %s, %s, %s::uuid, %s::uuid,
          %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s, 'queued')
        returning id::text as id, queue_status, attempts, max_attempts""",
        (identity["id"], receipt["id"], provider_name, classifier_profile,
         normalized_status, terminal_outcome_class, provider_reported_at,
         provider_room_mapping_id, provider_egress_reference,
         provider_egress_reference_hash, command_output_slot_id,
         gathering_id, recording_id, attempt_id, command_id, segment_id,
         normalized_correlation),
    )
    if queue is None:
        raise RuntimeError("recording_provider_queue_persistence_failed")
    for ordinal, output in enumerate(output_evidence, start=1):
        reference = _text(output.get("provider_object_reference"))
        if not reference:
            continue
        checksum = _text(output.get("provider_reported_checksum")) or None
        await _fetchone(
            conn,
            """insert into app.recording_provider_output_evidence (
              evidence_id, output_ordinal, output_slot_id,
              provider_object_identity, storage_namespace, storage_object_key,
              container_hint, size_hint_bytes, checksum_algorithm_hint,
              checksum_value_hint, duration_hint_ms
            ) values (%s::uuid, %s, %s::uuid, %s, %s, %s, %s, %s,
              %s, %s, %s) returning id""",
            (queue["id"], ordinal,
             output.get("command_output_slot_id") or command_output_slot_id,
             reference, _text(output.get("storage_namespace")) or None,
             reference, output.get("container_hint"),
             output.get("provider_reported_size_bytes"),
             "sha256" if checksum and len(checksum) == 64 else None,
             checksum, output.get("provider_reported_duration_units")),
        )
    await _fetchone(
        conn,
        """insert into app.recording_provider_evidence_queue_events (
          evidence_id, queue_event_sequence, previous_status, next_status,
          attempt_number, reason_code
        ) values (%s::uuid, 1, null, 'queued', 0,
          'recording_provider_evidence_queued') returning id""",
        (queue["id"],),
    )
    return {"inserted": True, "receipt": receipt, "queue": queue}


def _classification(row: Mapping[str, Any]) -> str:
    if row.get("correlation_status") in {"conflicting", "ambiguous"}:
        return "contradictory"
    status = row.get("normalized_status")
    if status == "egress_active":
        return "active"
    if status == "egress_complete":
        return "terminal_success"
    if status in {"egress_failed", "egress_aborted", "egress_limit_reached"}:
        return "terminal_failure"
    if status in {"egress_starting", "egress_ending"}:
        return "nonterminal"
    return "indeterminate"


async def _whose_report(row: Row, conn: Any) -> Row:
    """The Recording a report belongs to, if that has been learned since it came.

    LiveKit can report about an egress before its answer to the start call has
    been stored.  The row keeps what was known when it came, and cannot be
    changed, so this is found out again each time the report is taken.
    """

    if row.get("recording_id") is not None or not row.get("provider_egress_reference"):
        return {}
    try:
        found = await resolve_recording_evidence_correlation(
            provider_name=row["provider_name"],
            provider_egress_reference=row["provider_egress_reference"],
            provider_egress_reference_hash=row["provider_egress_reference_hash"],
            conn=conn,
        )
    except RecordingEvidenceCorrelationError:
        return {}
    if found is None:
        return {}
    known = ["gathering_id", "recording_id", "attempt_id", "command_id", "segment_id"]
    if row["correlation_status"] == "unresolved":
        # Any other mark says that something is wrong with the report itself.
        known.append("correlation_status")
    return {name: found[name] for name in known}


async def claim_next_recording_evidence(
    *, conn: Any, provider_name: str | None = None,
    evidence_id: str | None = None
) -> Row | None:
    params: list[Any] = []
    # Evidence whose tries are spent cannot be claimed, and as the oldest row it
    # would hide everything behind it.
    filters = [
        "(queue.queue_status='processing' or (queue.queue_status in"
        " ('queued','retry_wait') and queue.attempts < queue.max_attempts))"
    ]
    if provider_name:
        filters.append("queue.provider_name = %s")
        params.append(provider_name)
    if evidence_id:
        filters.append("(queue.id = %s::uuid or queue.receipt_id = %s::uuid)")
        params.extend([evidence_id, evidence_id])
    else:
        filters.append("(queue.next_attempt_at is null or queue.next_attempt_at <= now())")
    query = f"""
      select queue.* from app.recording_provider_evidence_queue queue
       where {' and '.join(filters)}
       order by queue.created_at, queue.id
       limit 1 for update skip locked
    """
    row = await _fetchone(conn, query, params)
    if row is None:
        return None
    if row["queue_status"] != "processing":
        previous = row["queue_status"]
        updated = await _fetchone(
            conn,
            """update app.recording_provider_evidence_queue
                  set queue_status = 'processing', attempts = attempts + 1,
                      locked_at = now(), next_attempt_at = null
                where id = %s::uuid and attempts < max_attempts
                returning *""",
            (str(row["id"]),),
        )
        if updated is None:
            return None
        row = updated
        await _fetchone(
            conn,
            """insert into app.recording_provider_evidence_queue_events (
              evidence_id, queue_event_sequence, previous_status, next_status,
              attempt_number, reason_code
            ) values (%s::uuid,
              (select coalesce(max(queue_event_sequence),0)+1
                 from app.recording_provider_evidence_queue_events
                where evidence_id=%s::uuid),
              %s, 'processing', %s, 'recording_provider_evidence_claimed') returning id""",
            (str(row["id"]), str(row["id"]), previous, row["attempts"]),
        )
    row = {**row, **await _whose_report(row, conn)}
    outputs = await _fetchall(
        conn,
        "select * from app.recording_provider_output_evidence where evidence_id = %s::uuid order by output_ordinal",
        (str(row["id"]),),
    )
    descriptor = None
    if row["normalized_status"] == "egress_complete" and len(outputs) == 1:
        output = outputs[0]
        descriptor = {
            "output_evidence_id": str(output["id"]),
            "output_slot_id": str(output["output_slot_id"]),
            "provider_object_identity": output["provider_object_identity"],
            "storage_namespace": output.get("storage_namespace"),
            "storage_object_key": output.get("storage_object_key"),
            "storage_object_version": output.get("storage_object_version"),
            "container_hint": output.get("container_hint"),
            "size_hint_bytes": output.get("size_hint_bytes"),
            "checksum_algorithm_hint": output.get("checksum_algorithm_hint"),
            "checksum_value_hint": output.get("checksum_value_hint"),
            "duration_hint_ms": output.get("duration_hint_ms"),
        }
    return {
        **row,
        "id": str(row["id"]),
        "evidence_id": str(row["id"]),
        "gathering_id": str(row["gathering_id"]) if row.get("gathering_id") else None,
        "recording_id": str(row["recording_id"]) if row.get("recording_id") else None,
        "attempt_id": str(row["attempt_id"]) if row.get("attempt_id") else None,
        "classification": _classification(row),
        "descriptor_candidate": descriptor,
    }


async def update_evidence_queue_state(
    *, conn: Any, queue_status: str,
    evidence_id: str | None = None, queue_id: str | None = None,
    reason_code: str | None = None, last_error_code: str | None = None,
    next_attempt_at: datetime | None = None, **_: Any
) -> Row:
    identifier = evidence_id or queue_id
    if not identifier:
        raise RuntimeError("recording_provider_evidence_identity_missing")
    status = "reconciliation_required" if queue_status == "unresolved" else queue_status
    current = await _fetchone(
        conn,
        "select id::text as id, queue_status, attempts from app.recording_provider_evidence_queue where id = %s::uuid"
        " for update",
        (identifier,),
    )
    if current is None:
        raise RuntimeError("recording_provider_evidence_missing")
    if current["queue_status"] == status:
        return current
    updated = await _fetchone(
        conn,
        """update app.recording_provider_evidence_queue set queue_status=%s,
          next_attempt_at=%s, last_error_code=%s,
          processed_at=case when %s='succeeded' then coalesce(processed_at,now()) else processed_at end,
          locked_at=case when %s in ('processing') then locked_at else null end
          where id=%s::uuid returning id::text as id, queue_status, attempts""",
        (status, next_attempt_at,
         _safe_reason(last_error_code or reason_code, "recording_provider_evidence_processed")
         if (last_error_code or reason_code) else None,
         status, status, identifier),
    )
    await _fetchone(
        conn,
        """insert into app.recording_provider_evidence_queue_events (
          evidence_id, queue_event_sequence, previous_status, next_status,
          attempt_number, reason_code
        ) values (%s::uuid,
          (select coalesce(max(queue_event_sequence),0)+1
             from app.recording_provider_evidence_queue_events
            where evidence_id=%s::uuid),
          %s, %s, %s, %s) returning id""",
        (
            identifier,
            identifier,
            current["queue_status"],
            status,
            current["attempts"],
            _safe_reason(reason_code or last_error_code, "recording_provider_evidence_processed"),
        ),
    )
    return updated or current


async def reopen_given_up_evidence(*, evidence_id: str, conn: Any) -> Row | None:
    """Put evidence that nobody works on any more back in the queue."""

    given_up = await _fetchone(
        conn,
        """update app.recording_provider_evidence_queue set attempts=0
            where id=%s::uuid
              and queue_status in ('dead_lettered','reconciliation_required')
            returning id""",
        (evidence_id,),
    )
    if given_up is None:
        return None
    return await update_evidence_queue_state(
        evidence_id=evidence_id,
        queue_status="queued",
        reason_code="recording_provider_evidence_reopened",
        conn=conn,
    )


async def recording_evidence_is_contradicted(
    *, recording_id: str, evidence_id: str, conn: Any
) -> bool:
    """Whether another report says something else and nobody has settled it.

    A report that came before the Recording was known names only its egress.
    """

    row = await _fetchone(
        conn,
        """select exists(
             select 1 from app.recording_provider_evidence_queue
              where (recording_id=%s::uuid
                     or (recording_id is null and provider_egress_reference in (
                           select attempt.provider_egress_reference
                             from app.gathering_recording_attempts attempt
                            where attempt.recording_id=%s::uuid)))
                and id<>%s::uuid
                and queue_status<>'succeeded'
                and (terminal_outcome_class in ('failure','indeterminate')
                     or correlation_status in ('conflicting','ambiguous'))
           ) as contradicted""",
        (recording_id, recording_id, evidence_id),
    )
    return bool((row or {}).get("contradicted"))


async def _existing_accepted_decision(evidence_id: str, conn: Any) -> Row | None:
    return await _fetchone(
        conn,
        """select id::text as id, decision_status from app.gathering_recording_evidence_decisions
          where evidence_id=%s::uuid and decision_status in
          ('accepted_start','accepted_terminal_success','accepted_terminal_failure')
          limit 1""",
        (evidence_id,),
    )


async def append_evidence_decision(
    *, evidence_id: str, recording_id: str, attempt_id: str,
    decision_status: str, reason_code: str, conn: Any,
    recording_version: int | None = None,
    attempt_next_state: str | None = None, segment_id: str | None = None,
    resulting_recording_version: int | None = None, **_: Any
) -> Row:
    # The Gathering is the Recording's.  A report that came before its Recording was
    # known names none itself.
    evidence = await _fetchone(
        conn,
        "select normalized_status, (select gathering_id::text from app.gathering_recordings"
        " where id=%s::uuid) as gathering_id"
        " from app.recording_provider_evidence_queue where id=%s::uuid",
        (recording_id, evidence_id),
    )
    if evidence is None:
        raise RuntimeError("recording_provider_evidence_missing")
    status = decision_status
    if status == "accepted":
        status = (
            "accepted_start" if evidence["normalized_status"] == "egress_active"
            else "accepted_terminal_success" if evidence["normalized_status"] == "egress_complete"
            else "accepted_terminal_failure"
        )
    if status.startswith("accepted_"):
        existing = await _existing_accepted_decision(evidence_id, conn)
        if existing:
            return existing
    version_row = await _fetchone(
        conn,
        "select authority_version, accepted_segment_id::text as segment_id from app.gathering_recordings where"
        " id=%s::uuid",
        (recording_id,),
    ) or {"authority_version": 1}
    observed = int(recording_version or version_row["authority_version"])
    next_row = await _fetchone(
        conn,
        "select coalesce(max(decision_version),0)+1 as version from app.gathering_recording_evidence_decisions where"
        " evidence_id=%s::uuid",
        (evidence_id,),
    )
    decision = await _fetchone(
        conn,
        """insert into app.gathering_recording_evidence_decisions (
          evidence_id, recording_id, gathering_id, attempt_id, segment_id,
          decision_version, decision_status, observed_recording_version,
          resulting_recording_version, reason_code
        ) values (%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,%s,%s)
        returning id::text as id, decision_status""",
        (evidence_id, recording_id, evidence["gathering_id"], attempt_id,
         segment_id or version_row.get("segment_id"),
         int((next_row or {}).get("version") or 1), status, observed,
         resulting_recording_version,
         _safe_reason(reason_code, "recording_evidence_decided")),
    )
    if attempt_next_state:
        await _fetchone(
            conn,
            """update app.gathering_recording_attempts set attempt_state=%s,
              closed_at=case when %s='closed_never_active' then now() else closed_at end
              where id=%s::uuid returning id""",
            (attempt_next_state, attempt_next_state, attempt_id),
        )
    return decision or {}


async def reserve_segment_and_activate(
    *, recording_id: str, expected_version: int, attempt_id: str,
    evidence_id: str, next_state: str, conn: Any
) -> Row:
    recording = await _recording_by_id(recording_id, conn, for_update=True)
    if recording is None or int(recording["authority_version"]) != expected_version:
        raise RuntimeError("recording_version_conflict")
    decision = await append_evidence_decision(
        evidence_id=evidence_id, recording_id=recording_id,
        attempt_id=attempt_id, decision_status="accepted_start",
        reason_code="recording_active_evidence_accepted",
        recording_version=expected_version,
        resulting_recording_version=expected_version + 1, conn=conn,
    )
    segment_id = str(uuid4())
    await _fetchone(
        conn,
        """insert into app.gathering_recording_segments (
          id, recording_id, gathering_id, attempt_id,
          accepted_start_evidence_decision_id
        ) values (%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid)
        on conflict (recording_id) do nothing returning id""",
        (segment_id, recording_id, recording["gathering_id"], attempt_id,
         decision["id"]),
    )
    segment = await _fetchone(
        conn,
        "select id::text as id from app.gathering_recording_segments where recording_id=%s::uuid",
        (recording_id,),
    ) or {"id": segment_id}
    await _fetchone(
        conn,
        "update app.gathering_recording_attempts set accepted_active_at=coalesce(accepted_active_at,now()) where"
        " id=%s::uuid returning id",
        (attempt_id,),
    )
    updated = await _fetchone(
        conn,
        """update app.gathering_recordings set lifecycle_state=%s,
          authority_version=authority_version+1, accepted_segment_id=%s::uuid,
          accepted_start_evidence_decision_id=%s::uuid,
          reason_code='recording_active_evidence_accepted'
          where id=%s::uuid and authority_version=%s returning id""",
        (next_state, segment["id"], decision["id"], recording_id,
         expected_version),
    )
    if updated is None:
        raise RuntimeError("recording_version_conflict")
    await _append_lifecycle_event(
        recording_id=recording_id, gathering_id=recording["gathering_id"],
        observed_version=expected_version, resulting_version=expected_version + 1,
        event_type="provider_evidence_accepted_start",
        previous_state=recording["state"], next_state=next_state,
        actor_class="recording_evidence_consumer", attempt_id=attempt_id,
        evidence_decision_id=decision["id"],
        reason_code="recording_active_evidence_accepted", conn=conn,
    )
    return {"recording": await _recording_by_id(recording_id, conn),
            "decision": decision, "segment": segment}


async def accept_terminal_and_finalize(
    *, recording_id: str, expected_version: int, attempt_id: str,
    segment_id: str, evidence_id: str, terminal_success: bool, conn: Any
) -> Row:
    recording = await _recording_by_id(recording_id, conn, for_update=True)
    if recording is None or int(recording["authority_version"]) != expected_version:
        raise RuntimeError("recording_version_conflict")
    decision_status = "accepted_terminal_success" if terminal_success else "accepted_terminal_failure"
    decision = await append_evidence_decision(
        evidence_id=evidence_id, recording_id=recording_id,
        attempt_id=attempt_id, segment_id=segment_id,
        decision_status=decision_status,
        reason_code="recording_terminal_evidence_accepted",
        recording_version=expected_version,
        resulting_recording_version=expected_version + 1, conn=conn,
    )
    attempt_state = "closed_terminal_success" if terminal_success else "closed_terminal_failure"
    await _fetchone(
        conn,
        "update app.gathering_recording_attempts set attempt_state=%s, closed_at=now() where id=%s::uuid returning id",
        (attempt_state, attempt_id),
    )
    updated = await _fetchone(
        conn,
        """update app.gathering_recordings set lifecycle_state='finalizing',
          authority_version=authority_version+1,
          accepted_terminal_evidence_decision_id=%s::uuid,
          reason_code='recording_terminal_evidence_accepted'
          where id=%s::uuid and authority_version=%s returning id""",
        (decision["id"], recording_id, expected_version),
    )
    if updated is None:
        raise RuntimeError("recording_version_conflict")
    await _append_lifecycle_event(
        recording_id=recording_id, gathering_id=recording["gathering_id"],
        observed_version=expected_version, resulting_version=expected_version + 1,
        event_type="provider_evidence_accepted_terminal",
        previous_state=recording["state"], next_state="finalizing",
        actor_class="recording_evidence_consumer", attempt_id=attempt_id,
        evidence_decision_id=decision["id"],
        reason_code="recording_terminal_evidence_accepted", conn=conn,
    )
    return {"recording": await _recording_by_id(recording_id, conn),
            "decision": decision}


async def create_or_reuse_output_descriptor(
    *, recording_id: str, expected_version: int, attempt_id: str,
    segment_id: str, terminal_evidence_id: str,
    descriptor_candidate: Mapping[str, Any], conn: Any
) -> Row:
    existing = await _fetchone(
        conn,
        "select id::text as id from app.recording_output_descriptors where recording_id=%s::uuid",
        (recording_id,),
    )
    if existing:
        return {"recording": await _recording_by_id(recording_id, conn),
                "descriptor": existing, "inserted": False}
    recording = await _recording_by_id(recording_id, conn, for_update=True)
    if recording is None or int(recording["authority_version"]) != expected_version:
        raise RuntimeError("recording_version_conflict")
    lineage = await _fetchone(
        conn,
        """select attempt.provider_name, attempt.provider_room_mapping_id::text as mapping_id,
          attempt.provider_egress_reference,
          recording.accepted_start_evidence_decision_id::text as start_decision_id,
          recording.accepted_terminal_evidence_decision_id::text as terminal_decision_id
        from app.gathering_recording_attempts attempt
        join app.gathering_recordings recording on recording.id=attempt.recording_id
        where attempt.id=%s::uuid""",
        (attempt_id,),
    ) or {}
    descriptor_id = str(uuid4())
    await _fetchone(
        conn,
        """insert into app.recording_output_descriptors (
          id, resolution_version, resolution_policy_version, provider_name,
          gathering_id, recording_id, precompletion_recording_version,
          attempt_id, segment_id, start_evidence_decision_id,
          terminal_evidence_decision_id, output_evidence_id, evidence_id,
          output_slot_id, provider_room_mapping_id, provider_egress_reference,
          provider_object_identity, storage_namespace, storage_object_key,
          storage_object_version, container_hint, size_hint_bytes,
          checksum_algorithm_hint, checksum_value_hint, duration_hint_ms,
          source_evidence_status
        ) values (%s::uuid,1,'recording_output_descriptor_resolution_v1',%s,
          %s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,%s::uuid,%s::uuid,
          %s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'present')
        returning id""",
        (descriptor_id, lineage.get("provider_name"), recording["gathering_id"],
         recording_id, expected_version, attempt_id, segment_id,
         lineage.get("start_decision_id"), lineage.get("terminal_decision_id"),
         descriptor_candidate.get("output_evidence_id"), terminal_evidence_id,
         descriptor_candidate.get("output_slot_id"), lineage.get("mapping_id"),
         lineage.get("provider_egress_reference"),
         descriptor_candidate.get("provider_object_identity"),
         descriptor_candidate.get("storage_namespace"),
         descriptor_candidate.get("storage_object_key"),
         descriptor_candidate.get("storage_object_version"),
         descriptor_candidate.get("container_hint"),
         descriptor_candidate.get("size_hint_bytes"),
         descriptor_candidate.get("checksum_algorithm_hint"),
         descriptor_candidate.get("checksum_value_hint"),
         descriptor_candidate.get("duration_hint_ms")),
    )
    updated = await _fetchone(
        conn,
        """update app.gathering_recordings
              set accepted_output_descriptor_id=%s::uuid,
                  authority_version=authority_version+1,
                  reason_code='recording_output_descriptor_accepted'
            where id=%s::uuid and authority_version=%s returning id""",
        (descriptor_id, recording_id, expected_version),
    )
    if updated is None:
        raise RuntimeError("recording_version_conflict")
    await _append_lifecycle_event(
        recording_id=recording_id, gathering_id=recording["gathering_id"],
        observed_version=expected_version, resulting_version=expected_version + 1,
        event_type="provider_evidence_accepted_terminal",
        previous_state="finalizing", next_state="finalizing",
        actor_class="recording_evidence_consumer", attempt_id=attempt_id,
        evidence_decision_id=lineage.get("terminal_decision_id"),
        reason_code="recording_output_descriptor_accepted", conn=conn,
    )
    return {"recording": await _recording_by_id(recording_id, conn),
            "descriptor": {"id": descriptor_id}, "inserted": True}


async def complete_recording_with_handoff(
    *, recording_id: str, expected_version: int, attempt_id: str,
    segment_id: str, terminal_evidence_id: str,
    output_descriptor_id: str, conn: Any
) -> Row:
    del terminal_evidence_id
    existing = await _fetchone(
        conn,
        "select id::text as id from app.gathering_recording_artifact_handoffs where recording_id=%s::uuid",
        (recording_id,),
    )
    recording = await _recording_by_id(recording_id, conn, for_update=True)
    if recording is None:
        raise RuntimeError("recording_not_found")
    if existing:
        return {"recording": recording, "handoff": existing, "inserted": False}
    if int(recording["authority_version"]) != expected_version:
        raise RuntimeError("recording_version_conflict")
    lineage = await _fetchone(
        conn,
        """select accepted_start_evidence_decision_id::text as start_id,
          accepted_terminal_evidence_decision_id::text as terminal_id
          from app.gathering_recordings where id=%s::uuid""",
        (recording_id,),
    ) or {}
    handoff_id = str(uuid4())
    completed_version = expected_version + 1
    fingerprint = _hash(json.dumps({
        "recording_id": recording_id,
        "completed_version": completed_version,
        "attempt_id": attempt_id,
        "segment_id": segment_id,
        "descriptor_id": output_descriptor_id,
    }, sort_keys=True, separators=(",", ":")))
    await _fetchone(
        conn,
        """insert into app.gathering_recording_artifact_handoffs (
          id, recording_id, gathering_id, completed_recording_version,
          attempt_id, segment_id, start_evidence_decision_id,
          terminal_evidence_decision_id, output_descriptor_id,
          payload_fingerprint, delivery_state
        ) values (%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,
          %s::uuid,%s::uuid,%s::uuid,%s,'pending') returning id""",
        (handoff_id, recording_id, recording["gathering_id"], completed_version,
         attempt_id, segment_id, lineage.get("start_id"),
         lineage.get("terminal_id"), output_descriptor_id, fingerprint),
    )
    await _fetchone(
        conn,
        """insert into app.gathering_recording_artifact_handoff_events (
          handoff_id, recording_id, gathering_id, delivery_sequence,
          event_type, reason_code, safe_metadata
        ) values (%s::uuid,%s::uuid,%s::uuid,1,'created',
          'recording_artifact_handoff_created','{}'::jsonb) returning id""",
        (handoff_id, recording_id, recording["gathering_id"]),
    )
    updated = await _fetchone(
        conn,
        """update app.gathering_recordings set lifecycle_state='completed',
          authority_version=authority_version+1, artifact_handoff_id=%s::uuid,
          reason_code='recording_completed'
          where id=%s::uuid and authority_version=%s returning id""",
        (handoff_id, recording_id, expected_version),
    )
    if updated is None:
        raise RuntimeError("recording_version_conflict")
    await _append_lifecycle_event(
        recording_id=recording_id, gathering_id=recording["gathering_id"],
        observed_version=expected_version, resulting_version=completed_version,
        event_type="recording_completed", previous_state="finalizing",
        next_state="completed", actor_class="recording_evidence_consumer",
        attempt_id=attempt_id, handoff_id=handoff_id,
        reason_code="recording_completed", conn=conn,
    )
    return {"recording": await _recording_by_id(recording_id, conn),
            "handoff": {"id": handoff_id}, "inserted": True}


async def transition_recording(
    *, recording_id: str, expected_version: int, next_state: str,
    reason_code: str, conn: Any
) -> Row:
    recording = await _recording_by_id(recording_id, conn, for_update=True)
    if recording is None or int(recording["authority_version"]) != expected_version:
        raise RuntimeError("recording_version_conflict")
    updated = await _fetchone(
        conn,
        """update app.gathering_recordings set lifecycle_state=%s,
          authority_version=authority_version+1, reason_code=%s
          where id=%s::uuid and authority_version=%s returning id""",
        (next_state, _safe_reason(reason_code, "recording_transitioned"),
         recording_id, expected_version),
    )
    if updated is None:
        raise RuntimeError("recording_version_conflict")
    if next_state in {"failed", "cancelled"} and not recording.get("accepted_segment_id"):
        await _fetchone(
            conn,
            """update app.gathering_recording_attempts set
              attempt_state='closed_never_active', closed_at=coalesce(closed_at,now())
              where id=%s::uuid and attempt_state in ('open','reconciliation_required')
              returning id""",
            (recording.get("current_attempt_id"),),
        )
    event_type = {
        "reconciliation_required": "reconciliation_required",
        "failed": "recording_failed", "cancelled": "recording_cancelled",
    }.get(next_state, "reconciliation_resolved")
    await _append_lifecycle_event(
        recording_id=recording_id, gathering_id=recording["gathering_id"],
        observed_version=expected_version, resulting_version=expected_version + 1,
        event_type=event_type, previous_state=recording["state"],
        next_state=next_state, actor_class="system",
        attempt_id=recording.get("current_attempt_id"),
        reason_code=reason_code, conn=conn,
    )
    return {"recording": await _recording_by_id(recording_id, conn)}


async def claim_artifact_handoff(*, conn: Any, handoff_id: str | None = None) -> Row | None:
    params: list[Any] = []
    identity_filter = ""
    if handoff_id:
        identity_filter = "and handoff.id = %s::uuid"
        params.append(handoff_id)
    row = await _fetchone(
        conn,
        f"""select handoff.* from app.gathering_recording_artifact_handoffs handoff
          where handoff.delivery_state in ('pending','retry_wait')
            and (handoff.next_attempt_at is null or handoff.next_attempt_at <= now())
            {identity_filter}
          order by handoff.created_at, handoff.id limit 1 for update skip locked""",
        params,
    )
    if row is None:
        return None
    claimed = await _fetchone(
        conn,
        """update app.gathering_recording_artifact_handoffs
          set delivery_state='processing', delivery_attempts=delivery_attempts+1,
              locked_at=now(), next_attempt_at=null
          where id=%s::uuid returning *""",
        (str(row["id"]),),
    )
    resolved = claimed or row
    await append_artifact_handoff_event(
        handoff_id=str(resolved["id"]),
        event_type="claimed",
        reason_code="recording_artifact_handoff_claimed",
        conn=conn,
    )
    return {**resolved, "id": str(resolved["id"]),
            "recording_id": str(resolved["recording_id"]),
            "gathering_id": str(resolved["gathering_id"]),
            "attempt_id": str(resolved["attempt_id"]),
            "segment_id": str(resolved["segment_id"]),
            "output_descriptor_id": str(resolved["output_descriptor_id"])}


async def release_stale_artifact_handoffs(
    *,
    stale_before: datetime,
    limit: int,
    conn: Any,
) -> int:
    stale = await _fetchall(
        conn,
        """select id::text as id
             from app.gathering_recording_artifact_handoffs
            where delivery_state = 'processing'
              and locked_at is not null
              and locked_at < %s
            order by locked_at, id
            limit %s
            for update skip locked""",
        (stale_before, max(1, int(limit))),
    )
    released = 0
    for item in stale:
        await append_artifact_handoff_event(
            handoff_id=str(item["id"]),
            event_type="retry_scheduled",
            reason_code="recording_artifact_handoff_stale_lease_recovered",
            delivery_state="retry_wait",
            conn=conn,
        )
        released += 1
    return released


async def append_artifact_handoff_event(
    *, handoff_id: str, event_type: str, reason_code: str,
    delivery_state: str | None = None, conn: Any,
    safe_metadata: Mapping[str, Any] | None = None,
    next_attempt_at: datetime | None = None,
) -> Row:
    handoff = await _fetchone(
        conn,
        "select recording_id::text as recording_id, gathering_id::text as gathering_id from"
        " app.gathering_recording_artifact_handoffs where id=%s::uuid for update",
        (handoff_id,),
    )
    if handoff is None:
        raise RuntimeError("recording_artifact_handoff_missing")
    event = await _fetchone(
        conn,
        """insert into app.gathering_recording_artifact_handoff_events (
          handoff_id, recording_id, gathering_id, delivery_sequence,
          event_type, reason_code, safe_metadata
        ) values (%s::uuid,%s::uuid,%s::uuid,
          (select coalesce(max(delivery_sequence),0)+1
             from app.gathering_recording_artifact_handoff_events
            where handoff_id=%s::uuid),
          %s,%s,%s::jsonb) returning id::text as id""",
        (
            handoff_id,
            handoff["recording_id"],
            handoff["gathering_id"],
            handoff_id,
            event_type,
            _safe_reason(reason_code, "recording_artifact_handoff_event"),
            Jsonb(dict(safe_metadata or {})),
        ),
    )
    if delivery_state:
        await _fetchone(
            conn,
            """update app.gathering_recording_artifact_handoffs
              set delivery_state=%s, locked_at=null,
                  next_attempt_at=case when %s = 'retry_wait'
                    then %s::timestamptz else null end,
                  last_error_code=case when %s in (
                    'retry_wait','receiver_rejected','reconciliation_required'
                  ) then %s else null end
              where id=%s::uuid returning id""",
            (delivery_state, delivery_state, next_attempt_at, delivery_state,
             _safe_reason(reason_code, "recording_artifact_handoff_event"),
             handoff_id),
        )
    return event or {}
