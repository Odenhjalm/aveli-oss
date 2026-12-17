from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app.repositories import gathering_recording_artifacts as artifact_repository
from app.services import gathering_recording_artifact_service as artifact_service
from app.services import (
    gathering_recording_artifact_validation_service as artifact_validation,
)
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


pytestmark = pytest.mark.anyio("asyncio")

ROOT = Path(__file__).resolve().parents[2]
SLOTS = ROOT / "backend" / "supabase" / "baseline_v2_slots"
RP3_FINAL_SLOT = 131


@dataclass(frozen=True, slots=True)
class RecordingLineage:
    gathering_id: str
    recording_id: str
    attempt_id: str
    segment_id: str
    handoff_id: str
    descriptor_id: str


def _admin_conninfo() -> str:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is required for isolated RP3-I schema tests")
    values = conninfo_to_dict(database_url)
    values["dbname"] = "postgres"
    return make_conninfo(**values)


def _database_conninfo(database_name: str) -> str:
    values = conninfo_to_dict(os.environ["DATABASE_URL"])
    values["dbname"] = database_name
    return make_conninfo(**values)


def _slot_number(path: Path) -> int:
    return int(path.name.split("_", 2)[1])


def _apply_slots_through_rp3(conn: psycopg.Connection[dict[str, object]]) -> None:
    baseline_v2._ensure_local_substrate(conn)
    for path in sorted(SLOTS.glob("V2_*.sql")):
        if _slot_number(path) > RP3_FINAL_SLOT:
            continue
        conn.execute(path.read_text(encoding="utf-8"))


@contextmanager
def _isolated_rp3_database():
    database_name = f"aveli_rp3_real_{uuid4().hex[:12]}"
    admin_conninfo = _admin_conninfo()
    database_conninfo = _database_conninfo(database_name)
    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
        )
    try:
        with psycopg.connect(
            database_conninfo,
            autocommit=True,
            row_factory=dict_row,
        ) as conn:
            _apply_slots_through_rp3(conn)
        yield database_conninfo
    finally:
        drop_scratch_database(admin_conninfo, database_name)


# Sentinel for `_seed_recording_lineage(active_at=...)`: omitting the argument
# means "now()", while passing `None` means a Recording that never went active.
_UNSET = object()


def _seed_product_home(
    conn: psycopg.Connection[dict[str, object]],
) -> tuple[str, str]:
    teacher_id = str(uuid4())
    course_id = str(uuid4())
    course_group_id = str(uuid4())
    classroom_id = str(uuid4())
    conn.execute(
        """
        insert into app.auth_subjects (user_id, email, role, onboarding_state)
        values (%s::uuid, %s, 'teacher', 'completed')
        """,
        (teacher_id, f"rp3-{teacher_id}@example.test"),
    )
    conn.execute(
        """
        insert into app.courses (
          id, teacher_id, title, slug, course_group_id, group_position,
          visibility, content_ready, sellable, drip_enabled
        ) values (
          %s::uuid, %s::uuid, 'RP3 isolated authority fixture', %s,
          %s::uuid, 0, 'draft', false, false, false
        )
        """,
        (course_id, teacher_id, f"rp3-real-{course_id}", course_group_id),
    )
    conn.execute(
        """
        insert into app.classrooms (
          id, course_id, course_group_id, owner_subject_id, created_by_subject_id,
          lifecycle_status
        ) values (
          %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid, 'active'
        )
        """,
        (classroom_id, course_id, course_group_id, teacher_id, teacher_id),
    )
    return teacher_id, classroom_id


def _seed_recording_lineage(
    conn: psycopg.Connection[dict[str, object]],
    *,
    teacher_id: str,
    classroom_id: str,
    completed: bool = True,
    active_at: datetime | None | object = _UNSET,
    scheduled_start_at: datetime | None = None,
) -> RecordingLineage:
    ids = {name: str(uuid4()) for name in (
        "gathering",
        "room_mapping",
        "recording",
        "attempt",
        "segment",
        "closure",
        "start_command",
        "stop_command",
        "output_slot",
        "start_event_identity",
        "terminal_event_identity",
        "start_receipt",
        "terminal_receipt",
        "start_evidence",
        "terminal_evidence",
        "output_evidence",
        "start_decision",
        "terminal_decision",
        "descriptor",
        "handoff",
    )}
    fingerprint = "a" * 64
    egress_reference = f"egress-{ids['attempt']}"
    egress_fingerprint = hashlib.sha256(egress_reference.encode()).hexdigest()
    room_reference = f"room-{ids['gathering']}"
    lifecycle_state = "completed" if completed else "finalizing"
    authority_version = 5 if completed else 4
    completed_at = datetime.now(timezone.utc) if completed else None
    recording_active_at = (
        datetime.now(timezone.utc) if active_at is _UNSET else active_at
    )

    with conn.transaction():
        conn.execute("set constraints all deferred")
        conn.execute(
            """
            insert into app.gatherings (
              id, teacher_subject_id, title, scheduled_start_at,
              scheduled_end_at, lifecycle_status, visibility_status,
              request_id, request_fingerprint, created_by_subject_id
            ) values (
              %s::uuid, %s::uuid, 'RP3 real-schema Gathering',
              coalesce(%s, now()),
              coalesce(%s, now()) + interval '1 hour', 'scheduled', 'visible',
              %s, %s, %s::uuid
            )
            """,
            (
                ids["gathering"],
                teacher_id,
                scheduled_start_at,
                scheduled_start_at,
                f"gathering-{ids['gathering']}",
                egress_fingerprint,
                teacher_id,
            ),
        )
        conn.execute(
            """
            insert into app.provider_room_mappings (
              id, provider_name, classroom_id, backend_live_activity_key,
              provider_room_id, mapping_status, idempotency_key, ended_at
            ) values (
              %s::uuid, 'livekit', %s::uuid, %s, %s, 'ended', %s, now()
            )
            """,
            (
                ids["room_mapping"],
                classroom_id,
                f"gathering:{ids['gathering']}",
                room_reference,
                f"mapping:{ids['gathering']}",
            ),
        )
        conn.execute(
            """
            insert into app.gathering_recordings (
              id, gathering_id, lifecycle_state, authority_version,
              current_attempt_id, accepted_segment_id,
              accepted_start_evidence_decision_id,
              accepted_terminal_evidence_decision_id,
              accepted_output_descriptor_id, artifact_handoff_id,
              started_by_subject_id, start_request_id,
              start_request_fingerprint, active_at, stop_requested_at,
              finalizing_at, completed_at
            ) values (
              %s::uuid, %s::uuid, %s, %s, %s::uuid, %s::uuid,
              %s::uuid, %s::uuid, %s::uuid, %s::uuid,
              %s::uuid, %s, %s, %s, now(), now(), %s
            )
            """,
            (
                ids["recording"],
                ids["gathering"],
                lifecycle_state,
                authority_version,
                ids["attempt"],
                ids["segment"],
                ids["start_decision"],
                ids["terminal_decision"],
                ids["descriptor"],
                ids["handoff"],
                teacher_id,
                f"recording-start-{ids['recording']}",
                egress_fingerprint,
                recording_active_at,
                completed_at,
            ),
        )
        conn.execute(
            """
            insert into app.gathering_recording_attempts (
              id, recording_id, gathering_id, attempt_number, attempt_state,
              provider_name, provider_room_mapping_id,
              provider_egress_reference, provider_egress_reference_hash,
              request_id, request_fingerprint, requested_by_subject_id,
              accepted_active_at, closed_at
            ) values (
              %s::uuid, %s::uuid, %s::uuid, 1, 'closed_terminal_success',
              'livekit', %s::uuid, %s, %s, %s, %s, %s::uuid, now(), now()
            )
            """,
            (
                ids["attempt"],
                ids["recording"],
                ids["gathering"],
                ids["room_mapping"],
                egress_reference,
                egress_fingerprint,
                f"attempt-{ids['attempt']}",
                fingerprint,
                teacher_id,
            ),
        )
        conn.execute(
            """
            insert into app.gathering_recording_segments (
              id, recording_id, gathering_id, attempt_id,
              accepted_start_evidence_decision_id
            ) values (%s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid)
            """,
            (
                ids["segment"],
                ids["recording"],
                ids["gathering"],
                ids["attempt"],
                ids["start_decision"],
            ),
        )
        conn.execute(
            """
            insert into app.gathering_recording_closure_obligations (
              id, recording_id, gathering_id, attempt_id, obligation_kind,
              target_state, obligation_state, request_id, request_fingerprint,
              requested_by_subject_id, accepted_recording_version,
              satisfied_at, reason_code
            ) values (
              %s::uuid, %s::uuid, %s::uuid, %s::uuid, 'teacher_stop',
              'stop_requested', 'satisfied', %s, %s, %s::uuid, 2, now(),
              'recording_stop_satisfied'
            )
            """,
            (
                ids["closure"],
                ids["recording"],
                ids["gathering"],
                ids["attempt"],
                f"stop-{ids['recording']}",
                fingerprint,
                teacher_id,
            ),
        )
        conn.execute(
            """
            insert into app.recording_provider_commands (
              id, recording_id, gathering_id, attempt_id, command_kind,
              command_state, provider_name, provider_room_mapping_id,
              output_slot_id, accepted_recording_version, request_id,
              request_fingerprint, provider_reference_id, closed_at
            ) values (
              %s::uuid, %s::uuid, %s::uuid, %s::uuid, 'start', 'closed',
              'livekit', %s::uuid, %s::uuid, 1, %s, %s, %s, now()
            )
            """,
            (
                ids["start_command"],
                ids["recording"],
                ids["gathering"],
                ids["attempt"],
                ids["room_mapping"],
                ids["output_slot"],
                f"start-command-{ids['recording']}",
                fingerprint,
                f"provider-start-{ids['attempt']}",
            ),
        )
        conn.execute(
            """
            insert into app.recording_provider_commands (
              id, recording_id, gathering_id, attempt_id,
              closure_obligation_id, command_kind, command_state,
              provider_name, provider_room_mapping_id,
              accepted_recording_version, request_id, request_fingerprint,
              provider_reference_id, closed_at
            ) values (
              %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid,
              'stop', 'closed', 'livekit', %s::uuid, 3, %s, %s, %s, now()
            )
            """,
            (
                ids["stop_command"],
                ids["recording"],
                ids["gathering"],
                ids["attempt"],
                ids["closure"],
                ids["room_mapping"],
                f"stop-command-{ids['recording']}",
                fingerprint,
                f"provider-stop-{ids['attempt']}",
            ),
        )
        for event_identity, event_name in (
            (ids["start_event_identity"], "started"),
            (ids["terminal_event_identity"], "ended"),
        ):
            conn.execute(
                """
                insert into app.recording_provider_event_identities (
                  id, provider_name, provider_scope_hash, provider_event_id
                ) values (%s::uuid, 'livekit', %s, %s)
                """,
                (event_identity, fingerprint, f"{event_name}-{event_identity}"),
            )
        conn.execute(
            """
            insert into app.recording_provider_evidence_receipts (
              id, event_identity_id, payload_hash, event_class,
              signature_status, receipt_disposition
            ) values
              (%s::uuid, %s::uuid, %s, 'egress_started', 'verified', 'accepted'),
              (%s::uuid, %s::uuid, %s, 'egress_ended', 'verified', 'accepted')
            """,
            (
                ids["start_receipt"],
                ids["start_event_identity"],
                "b" * 64,
                ids["terminal_receipt"],
                ids["terminal_event_identity"],
                "c" * 64,
            ),
        )
        conn.execute(
            """
            insert into app.recording_provider_evidence_queue (
              id, event_identity_id, receipt_id, provider_name,
              evidence_schema_version, classifier_profile,
              normalized_status, terminal_outcome_class,
              provider_room_mapping_id, provider_egress_reference,
              provider_egress_reference_hash, command_output_slot_id,
              gathering_id, recording_id, attempt_id, command_id, segment_id,
              correlation_status, queue_status, processed_at
            ) values (
              %s::uuid, %s::uuid, %s::uuid, 'livekit', 'v1',
              'recording_livekit_egress_evidence_profile_v1',
              'egress_active', 'nonterminal', %s::uuid, %s, %s, %s::uuid,
              %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid,
              'exact', 'succeeded', now()
            )
            """,
            (
                ids["start_evidence"],
                ids["start_event_identity"],
                ids["start_receipt"],
                ids["room_mapping"],
                egress_reference,
                egress_fingerprint,
                ids["output_slot"],
                ids["gathering"],
                ids["recording"],
                ids["attempt"],
                ids["start_command"],
                ids["segment"],
            ),
        )
        conn.execute(
            """
            insert into app.recording_provider_evidence_queue (
              id, event_identity_id, receipt_id, provider_name,
              evidence_schema_version, classifier_profile,
              normalized_status, terminal_outcome_class,
              provider_room_mapping_id, provider_egress_reference,
              provider_egress_reference_hash, command_output_slot_id,
              gathering_id, recording_id, attempt_id, command_id, segment_id,
              correlation_status, queue_status, processed_at
            ) values (
              %s::uuid, %s::uuid, %s::uuid, 'livekit', 'v1',
              'recording_livekit_egress_evidence_profile_v1',
              'egress_complete', 'success', %s::uuid, %s, %s, %s::uuid,
              %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid,
              'exact', 'succeeded', now()
            )
            """,
            (
                ids["terminal_evidence"],
                ids["terminal_event_identity"],
                ids["terminal_receipt"],
                ids["room_mapping"],
                egress_reference,
                egress_fingerprint,
                ids["output_slot"],
                ids["gathering"],
                ids["recording"],
                ids["attempt"],
                ids["stop_command"],
                ids["segment"],
            ),
        )
        conn.execute(
            """
            insert into app.recording_provider_output_evidence (
              id, evidence_id, output_ordinal, output_slot_id,
              provider_object_identity, storage_namespace, storage_object_key,
              storage_object_version, container_hint, size_hint_bytes,
              duration_hint_ms
            ) values (
              %s::uuid, %s::uuid, 1, %s::uuid, %s, 'recordings', %s,
              'version-1', 'matroska', 1024, 60000
            )
            """,
            (
                ids["output_evidence"],
                ids["terminal_evidence"],
                ids["output_slot"],
                f"provider-object-{ids['recording']}",
                f"objects/{ids['recording']}.mkv",
            ),
        )
        conn.execute(
            """
            insert into app.gathering_recording_evidence_decisions (
              id, evidence_id, recording_id, gathering_id, attempt_id,
              segment_id, decision_version, decision_status,
              observed_recording_version, resulting_recording_version,
              reason_code
            ) values
              (%s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid,
               1, 'accepted_start', 1, 2, 'recording_start_evidence_accepted'),
              (%s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid,
               1, 'accepted_terminal_success', 3, 4,
               'recording_terminal_evidence_accepted')
            """,
            (
                ids["start_decision"],
                ids["start_evidence"],
                ids["recording"],
                ids["gathering"],
                ids["attempt"],
                ids["segment"],
                ids["terminal_decision"],
                ids["terminal_evidence"],
                ids["recording"],
                ids["gathering"],
                ids["attempt"],
                ids["segment"],
            ),
        )
        conn.execute(
            """
            insert into app.recording_output_descriptors (
              id, resolution_version, resolution_policy_version,
              provider_name, gathering_id, recording_id,
              precompletion_recording_version, attempt_id, segment_id,
              start_evidence_decision_id, terminal_evidence_decision_id,
              output_evidence_id, evidence_id, output_slot_id,
              provider_room_mapping_id, provider_egress_reference,
              provider_object_identity, storage_namespace, storage_object_key,
              storage_object_version, container_hint, size_hint_bytes,
              duration_hint_ms, source_evidence_status
            ) values (
              %s::uuid, 1, 'recording_output_descriptor_resolution_v1',
              -- precompletion is two versions behind the handoff's
              -- `completed_recording_version` of 5, because completion bumps
              -- `authority_version` twice: once accepting the descriptor and
              -- once completing. Seeding 4 here encoded a delta of one, which
              -- no completion can produce -- see `_opaque_descriptor`.
              'livekit', %s::uuid, %s::uuid, 3, %s::uuid, %s::uuid,
              %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid,
              %s::uuid, %s, %s, 'recordings', %s, 'version-1',
              'matroska', 1024, 60000, 'present'
            )
            """,
            (
                ids["descriptor"],
                ids["gathering"],
                ids["recording"],
                ids["attempt"],
                ids["segment"],
                ids["start_decision"],
                ids["terminal_decision"],
                ids["output_evidence"],
                ids["terminal_evidence"],
                ids["output_slot"],
                ids["room_mapping"],
                egress_reference,
                f"provider-object-{ids['recording']}",
                f"objects/{ids['recording']}.mkv",
            ),
        )
        conn.execute(
            """
            insert into app.gathering_recording_artifact_handoffs (
              id, recording_id, gathering_id, completed_recording_version,
              attempt_id, segment_id, start_evidence_decision_id,
              terminal_evidence_decision_id, output_descriptor_id,
              payload_fingerprint, delivery_state
            ) values (
              %s::uuid, %s::uuid, %s::uuid, 5, %s::uuid, %s::uuid,
              %s::uuid, %s::uuid, %s::uuid, %s, 'pending'
            )
            """,
            (
                ids["handoff"],
                ids["recording"],
                ids["gathering"],
                ids["attempt"],
                ids["segment"],
                ids["start_decision"],
                ids["terminal_decision"],
                ids["descriptor"],
                fingerprint,
            ),
        )
        conn.execute(
            """
            insert into app.gathering_recording_artifact_handoff_events (
              handoff_id, recording_id, gathering_id, delivery_sequence,
              event_type, reason_code
            ) values (
              %s::uuid, %s::uuid, %s::uuid, 1, 'created',
              'recording_artifact_handoff_created'
            )
            """,
            (ids["handoff"], ids["recording"], ids["gathering"]),
        )
    return RecordingLineage(
        gathering_id=ids["gathering"],
        recording_id=ids["recording"],
        attempt_id=ids["attempt"],
        segment_id=ids["segment"],
        handoff_id=ids["handoff"],
        descriptor_id=ids["descriptor"],
    )


def _accepted_validation(seed: str) -> dict[str, object]:
    return {
        "evidence_fingerprint": seed * 64,
        "source_identity_hash": "1" * 64,
        "source_version_hash": "2" * 64,
        "resolution_policy_version": "recording_output_descriptor_resolution_v1",
        "capability_profile": "recording_replay_video_source_capability_v1",
        "resolution": "resolved",
        "object_exists": True,
        "readable": True,
        "byte_count": 1024,
        "source_stable": True,
        "checksum_algorithm": "sha256",
        "checksum_digest": "3" * 64,
        "integrity_method": "second_complete_read_match",
        "checksum_status": "verified",
        "tool_build_fingerprint": "4" * 64,
        "container_status": "detected",
        # ffprobe reports "matroska,webm" for this source. The column can only
        # hold the one canonical name the validation service reduces that list
        # to, because Media's composite foreign key requires the two rows to
        # match byte for byte -- so the fixture is derived from the real probe
        # output instead of hard-coding a token the pipeline never emits.
        "container_name": artifact_validation._canonical_container_name(
            ("matroska", "webm")
        ),
        "primary_video_stream_count": 1,
        "primary_video_codec": "vp8",
        "audio_codecs": ["opus"],
        "audio_stream_count": 1,
        "streams_decodable": True,
        "duration_status": "valid",
        "container_duration_ms": 60000,
        "primary_video_duration_ms": 60000,
        "capability": "supported_transcode",
        "decode_complete": True,
        "decode_eof_result": "accepted",
        "execution_status": "complete",
    }


async def _claim_validation(conn: psycopg.AsyncConnection[dict[str, object]]):
    claim = await artifact_repository.claim_next_artifact_work(
        conn=conn, work_kind="source_validation"
    )
    assert claim is not None
    assert claim["work_kind"] == "source_validation"
    assert claim["obligation_state"] == "claimed"
    return claim


async def _accept_handoff(
    conn: psycopg.AsyncConnection[dict[str, object]],
    lineage: RecordingLineage,
):
    result = await artifact_service.accept_recording_handoff(
        handoff_id=lineage.handoff_id,
        request_id=f"artifact-intake-{lineage.handoff_id}",
        repository=artifact_repository,
        conn=conn,
    )
    assert result.artifact is not None
    return result


async def _count(
    conn: psycopg.AsyncConnection[dict[str, object]],
    query: str,
    params: tuple[object, ...] = (),
) -> int:
    row = await (await conn.execute(query, params)).fetchone()
    assert row is not None
    return int(next(iter(row.values())))


async def test_rp3i_real_schema_repository_and_service_flow() -> None:
    with _isolated_rp3_database() as database_conninfo:
        with psycopg.connect(
            database_conninfo, autocommit=True, row_factory=dict_row
        ) as seed_conn:
            teacher_id, classroom_id = _seed_product_home(seed_conn)
            happy = _seed_recording_lineage(
                seed_conn, teacher_id=teacher_id, classroom_id=classroom_id
            )
            invalid = _seed_recording_lineage(
                seed_conn,
                teacher_id=teacher_id,
                classroom_id=classroom_id,
                completed=False,
            )
            retrying = _seed_recording_lineage(
                seed_conn, teacher_id=teacher_id, classroom_id=classroom_id
            )
            reconciling = _seed_recording_lineage(
                seed_conn, teacher_id=teacher_id, classroom_id=classroom_id
            )
            rejected = _seed_recording_lineage(
                seed_conn, teacher_id=teacher_id, classroom_id=classroom_id
            )

        conn = await psycopg.AsyncConnection.connect(
            database_conninfo, row_factory=dict_row
        )
        try:
            # Accepted intake creates one Artifact; exact redelivery reuses it.
            first = await _accept_handoff(conn, happy)
            duplicate = await _accept_handoff(conn, happy)
            assert first.artifact is not None
            assert duplicate.artifact is not None
            assert duplicate.idempotent is True
            assert first.artifact.artifact_id == duplicate.artifact.artifact_id
            assert await _count(
                conn,
                "select count(*) from app.gathering_recording_artifacts "
                "where recording_id=%s::uuid",
                (happy.recording_id,),
            ) == 1

            # The protected validation worker must own a current claim token.
            validation_claim = await _claim_validation(conn)
            assert validation_claim["artifact_id"] == first.artifact.artifact_id
            accepted = await artifact_service.record_source_validation(
                artifact_id=first.artifact.artifact_id,
                work_obligation_id=str(validation_claim["obligation_id"]),
                work_claim_token=str(validation_claim["claim_token"]),
                evidence=_accepted_validation("a"),
                repository=artifact_repository,
                conn=conn,
            )
            assert accepted.artifact is not None
            assert accepted.artifact.state == "review_pending"
            reviewed = await artifact_service.decide_review(
                artifact_id=first.artifact.artifact_id,
                repository=artifact_repository,
                conn=conn,
            )
            assert reviewed.artifact is not None
            assert reviewed.artifact.state == "moderation_pending"
            moderated = await artifact_service.decide_moderation(
                artifact_id=first.artifact.artifact_id,
                repository=artifact_repository,
                conn=conn,
            )
            assert moderated.artifact is not None
            assert moderated.artifact.state == "retention_pending"
            promoted = await artifact_service.decide_retention(
                artifact_id=first.artifact.artifact_id,
                source_preservation_confirmed=True,
                repository=artifact_repository,
                conn=conn,
            )
            assert promoted.artifact is not None
            assert promoted.artifact.state == "promotion_ready"
            assert promoted.promotion_request_id is not None
            assert await _count(
                conn,
                "select count(*) from "
                "app.gathering_recording_artifact_media_promotion_requests "
                "where artifact_id=%s::uuid",
                (first.artifact.artifact_id,),
            ) == 1

            # A present but non-completed Recording handoff is rejected durably
            # and creates no Artifact identity.
            with pytest.raises(
                artifact_service.ArtifactIntakeRejectedError,
                match="artifact_handoff_recording_version_conflict",
            ):
                await artifact_service.accept_recording_handoff(
                    handoff_id=invalid.handoff_id,
                    request_id=f"invalid-intake-{invalid.handoff_id}",
                    repository=artifact_repository,
                    conn=conn,
                )
            assert await _count(
                conn,
                "select count(*) from app.gathering_recording_artifact_intakes "
                "where recording_id=%s::uuid and intake_state='rejected'",
                (invalid.recording_id,),
            ) == 1
            assert await _count(
                conn,
                "select count(*) from app.gathering_recording_artifacts "
                "where recording_id=%s::uuid",
                (invalid.recording_id,),
            ) == 0

            # Retry claims are token-fenced. A stale token cannot close work;
            # bounded retries end in reconciliation_required.
            retry_result = await _accept_handoff(conn, retrying)
            assert retry_result.artifact is not None
            retry_claim = await _claim_validation(conn)
            stale = await artifact_repository.finish_claimed_artifact_work(
                obligation_id=str(retry_claim["obligation_id"]),
                claim_token=str(uuid4()),
                state="retry_wait",
                reason_code="artifact_source_temporarily_unavailable",
                event_type="retry_scheduled",
                next_attempt_at=datetime(2000, 1, 1, tzinfo=timezone.utc),
                conn=conn,
            )
            assert stale is None
            for attempt_number in range(1, 6):
                if attempt_number > 1:
                    retry_claim = await _claim_validation(conn)
                finished = await artifact_repository.finish_claimed_artifact_work(
                    obligation_id=str(retry_claim["obligation_id"]),
                    claim_token=str(retry_claim["claim_token"]),
                    state="retry_wait",
                    reason_code="artifact_source_temporarily_unavailable",
                    event_type="retry_scheduled",
                    next_attempt_at=datetime(2000, 1, 1, tzinfo=timezone.utc),
                    conn=conn,
                )
                assert finished is not None
                expected_state = (
                    "reconciliation_required" if attempt_number == 5 else "retry_wait"
                )
                assert finished["obligation_state"] == expected_state

            # Reconciliation preserves the last proven stage and reopens its
            # exact semantic work obligation without creating another Artifact.
            reconciliation_result = await _accept_handoff(conn, reconciling)
            assert reconciliation_result.artifact is not None
            reconciliation_claim = await _claim_validation(conn)
            ambiguous_evidence = _accepted_validation("b")
            ambiguous_evidence.update(
                {
                    "resolution": "ambiguous",
                    "descriptor_resolution_result": "reconciliation_required",
                }
            )
            unresolved = await artifact_service.record_source_validation(
                artifact_id=reconciliation_result.artifact.artifact_id,
                work_obligation_id=str(reconciliation_claim["obligation_id"]),
                work_claim_token=str(reconciliation_claim["claim_token"]),
                evidence=ambiguous_evidence,
                repository=artifact_repository,
                conn=conn,
            )
            assert unresolved.artifact is not None
            assert unresolved.artifact.state == "reconciliation_required"
            resolved = await artifact_service.resolve_reconciliation(
                artifact_id=reconciliation_result.artifact.artifact_id,
                evidence_fingerprint="f" * 64,
                repository=artifact_repository,
                conn=conn,
            )
            assert resolved.artifact is not None
            assert resolved.artifact.state == "validation_pending"
            reopened_claim = await _claim_validation(conn)
            assert reopened_claim["artifact_id"] == resolved.artifact.artifact_id

            # Definitive validation rejection is retained but never promoted.
            rejected_result = await _accept_handoff(conn, rejected)
            assert rejected_result.artifact is not None
            rejected_claim = await _claim_validation(conn)
            rejected_evidence = _accepted_validation("c")
            rejected_evidence.update(
                {"checksum_status": "mismatch", "integrity_result": "rejected"}
            )
            validation_rejected = await artifact_service.record_source_validation(
                artifact_id=rejected_result.artifact.artifact_id,
                work_obligation_id=str(rejected_claim["obligation_id"]),
                work_claim_token=str(rejected_claim["claim_token"]),
                evidence=rejected_evidence,
                repository=artifact_repository,
                conn=conn,
            )
            assert validation_rejected.artifact is not None
            assert validation_rejected.artifact.state == "validation_rejected"
            retained = await artifact_service.retain_rejected_artifact(
                artifact_id=rejected_result.artifact.artifact_id,
                source_preservation_confirmed=True,
                repository=artifact_repository,
                conn=conn,
            )
            assert retained.artifact is not None
            assert retained.artifact.state == "retained_only"
            assert retained.artifact.promotion_request_id is None

            # Deletion fails closed while an accepted Media dependency may be
            # open. A proved pre-acceptance deletion creates one cleanup duty
            # and leaves Recording completion untouched.
            with pytest.raises(
                artifact_service.ArtifactDeletionBlockedError,
                match="artifact_deletion_media_dependency_open",
            ):
                await artifact_service.delete_artifact(
                    artifact_id=first.artifact.artifact_id,
                    authority_evidence_ref="teacher_deletion_authority_v1",
                    requester_class="teacher",
                    requester_authority_proven=True,
                    hold_status_known=True,
                    active_hold_blocks=False,
                    source_conflict=False,
                    media_dependency_status="accepted_dependency_open",
                    protected_references_resolved=True,
                    cleanup_target_ref="opaque_descriptor_cleanup_v1",
                    repository=artifact_repository,
                    conn=conn,
                )
            deleted = await artifact_service.delete_artifact(
                artifact_id=first.artifact.artifact_id,
                authority_evidence_ref="teacher_deletion_authority_v1",
                requester_class="teacher",
                requester_authority_proven=True,
                hold_status_known=True,
                active_hold_blocks=False,
                source_conflict=False,
                media_dependency_status="not_accepted",
                protected_references_resolved=True,
                cleanup_target_ref="opaque_descriptor_cleanup_v1",
                repository=artifact_repository,
                conn=conn,
            )
            assert deleted.artifact is not None
            assert deleted.artifact.state == "deleted"
            assert deleted.cleanup_obligation_id is not None
            recording_row = await (
                await conn.execute(
                    "select lifecycle_state, authority_version from "
                    "app.gathering_recordings where id=%s::uuid",
                    (happy.recording_id,),
                )
            ).fetchone()
            assert recording_row == {"lifecycle_state": "completed", "authority_version": 5}
            await conn.commit()
        finally:
            await conn.close()
