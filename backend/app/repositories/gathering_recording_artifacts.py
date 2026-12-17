from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
import hashlib
import json
from typing import Any
from uuid import uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


Row = dict[str, Any]
POLICY_VERSION = "recording_artifact_operational_policy_v1"


_ARTIFACT_SELECT = """
    select
      artifact.id::text as artifact_id,
      artifact.id::text as id,
      artifact.gathering_id::text as gathering_id,
      artifact.recording_id::text as recording_id,
      artifact.completed_recording_version,
      artifact.handoff_id::text as handoff_id,
      artifact.intake_id::text as intake_id,
      artifact.attempt_id::text as attempt_id,
      artifact.segment_id::text as segment_id,
      artifact.start_evidence_decision_id::text as start_evidence_decision_id,
      artifact.terminal_evidence_decision_id::text as terminal_evidence_decision_id,
      artifact.output_descriptor_id::text as output_descriptor_id,
      artifact.handoff_fingerprint,
      artifact.lifecycle_state,
      artifact.lifecycle_state as state,
      artifact.last_proven_pending_state,
      artifact.authority_version,
      artifact.policy_version,
      artifact.validation_result,
      artifact.validation_result as validation_decision,
      validation_decision.request_fingerprint as validation_decision_fingerprint,
      artifact.review_result,
      artifact.review_result as review_decision,
      review_decision.request_fingerprint as review_decision_fingerprint,
      artifact.moderation_result,
      artifact.moderation_result as moderation_decision,
      moderation_decision.request_fingerprint as moderation_decision_fingerprint,
      artifact.retention_disposition,
      retention_decision.request_fingerprint as retention_decision_fingerprint,
      artifact.validation_decision_id::text as validation_decision_id,
      artifact.review_decision_id::text as review_decision_id,
      artifact.moderation_decision_id::text as moderation_decision_id,
      artifact.retention_decision_id::text as retention_decision_id,
      artifact.promotion_readiness_decision_id::text as promotion_readiness_decision_id,
      artifact.deletion_decision_id::text as deletion_decision_id,
      artifact.accepted_validation_evidence_id::text as accepted_validation_evidence_id,
      artifact.promotion_ready_version,
      artifact.promotion_ready_version as completed_version,
      artifact.media_promotion_request_id::text as media_promotion_request_id,
      artifact.media_promotion_request_id::text as promotion_request_id,
      artifact.unresolved_conflict,
      artifact.validation_accepted_at,
      artifact.review_decided_at,
      artifact.moderation_decided_at,
      artifact.retention_accepted_at,
      artifact.promotion_ready_at,
      artifact.deleted_at,
      deletion_decision.request_fingerprint as deletion_decision_fingerprint,
      reconciliation_decision.decision_outcome as reconciliation_decision_outcome,
      reconciliation_decision.request_fingerprint as reconciliation_request_fingerprint,
      reconciliation_decision.authority_evidence_fingerprint
        as reconciliation_evidence_fingerprint,
      reconciliation_decision.resulting_lifecycle_state
        as reconciliation_resulting_state,
      artifact.created_at,
      artifact.updated_at
    from app.gathering_recording_artifacts artifact
    left join app.gathering_recording_artifact_decisions validation_decision
      on validation_decision.id=artifact.validation_decision_id
    left join app.gathering_recording_artifact_decisions review_decision
      on review_decision.id=artifact.review_decision_id
    left join app.gathering_recording_artifact_decisions moderation_decision
      on moderation_decision.id=artifact.moderation_decision_id
    left join app.gathering_recording_artifact_decisions retention_decision
      on retention_decision.id=artifact.retention_decision_id
    left join app.gathering_recording_artifact_decisions deletion_decision
      on deletion_decision.id=artifact.deletion_decision_id
    left join lateral (
      select decision_outcome, request_fingerprint,
        authority_evidence_fingerprint, resulting_lifecycle_state
      from app.gathering_recording_artifact_decisions decision
      where decision.artifact_id=artifact.id
        and decision.decision_stage='reconciliation'
      order by decision.decision_sequence desc
      limit 1
    ) reconciliation_decision on true
"""


async def _fetchone(conn: Any, query: str, params: Sequence[Any] = ()) -> Row | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, tuple(params))
        row = await cur.fetchone()
    return dict(row) if row is not None else None


async def _artifact_by_id(
    artifact_id: str, conn: Any, *, for_update: bool = False
) -> Row | None:
    suffix = " for update of artifact" if for_update else ""
    return await _fetchone(
        conn,
        f"{_ARTIFACT_SELECT} where artifact.id = %s::uuid{suffix}",
        (artifact_id,),
    )


async def get_artifact_for_update(*, artifact_id: str, conn: Any) -> Row | None:
    return await _artifact_by_id(artifact_id, conn, for_update=True)


async def get_artifact_by_recording(
    *, recording_id: str, conn: Any | None = None
) -> Row | None:
    if conn is not None:
        return await _fetchone(
            conn,
            f"{_ARTIFACT_SELECT} where artifact.recording_id = %s::uuid",
            (recording_id,),
        )
    async with pool.connection() as owned_conn:  # type: ignore[attr-defined]
        return await get_artifact_by_recording(
            recording_id=recording_id, conn=owned_conn
        )


async def load_protected_output_descriptor(
    *, artifact_id: str, conn: Any
) -> Row | None:
    """Load protected resolver coordinates for one immutable Artifact lineage.

    This result is backend-internal and must never be copied to logs, DTOs, or
    frontend projections.
    """

    return await _fetchone(
        conn,
        """
        select
          artifact.id::text as artifact_id,
          artifact.gathering_id::text as gathering_id,
          artifact.recording_id::text as recording_id,
          artifact.completed_recording_version,
          artifact.attempt_id::text as attempt_id,
          artifact.segment_id::text as segment_id,
          artifact.start_evidence_decision_id::text as start_evidence_decision_id,
          artifact.terminal_evidence_decision_id::text as terminal_evidence_decision_id,
          artifact.output_descriptor_id::text as descriptor_id,
          artifact.lifecycle_state as artifact_state,
          descriptor.precompletion_recording_version,
          descriptor.resolution_version,
          descriptor.resolution_policy_version,
          descriptor.provider_name,
          descriptor.provider_egress_reference,
          descriptor.provider_object_identity,
          descriptor.storage_namespace,
          descriptor.storage_object_key,
          descriptor.storage_object_version,
          descriptor.container_hint,
          descriptor.size_hint_bytes,
          descriptor.checksum_algorithm_hint,
          descriptor.checksum_value_hint,
          descriptor.duration_hint_ms,
          descriptor.source_evidence_status,
          descriptor.output_evidence_id::text as output_evidence_id,
          descriptor.evidence_id::text as terminal_output_evidence_id,
          descriptor.output_slot_id::text as output_slot_id,
          validation_evidence.source_identity_fingerprint
            as accepted_source_identity_fingerprint,
          validation_evidence.source_version_fingerprint
            as accepted_source_version_fingerprint
        from app.gathering_recording_artifacts artifact
        join app.recording_output_descriptors descriptor
          on descriptor.id=artifact.output_descriptor_id
         and descriptor.recording_id=artifact.recording_id
         and descriptor.gathering_id=artifact.gathering_id
         and descriptor.attempt_id=artifact.attempt_id
         and descriptor.segment_id=artifact.segment_id
         and descriptor.start_evidence_decision_id=artifact.start_evidence_decision_id
         and descriptor.terminal_evidence_decision_id=artifact.terminal_evidence_decision_id
        left join app.gathering_recording_artifact_validation_evidence
          validation_evidence
          on validation_evidence.id=artifact.accepted_validation_evidence_id
         and validation_evidence.artifact_id=artifact.id
         and validation_evidence.gathering_id=artifact.gathering_id
         and validation_evidence.recording_id=artifact.recording_id
         and validation_evidence.validation_outcome='accepted'
        where artifact.id=%s::uuid
        """,
        (artifact_id,),
    )


async def claim_next_artifact_work(
    *, conn: Any, work_kind: str | None = None
) -> Row | None:
    params: list[Any] = [POLICY_VERSION]
    kind_filter = ""
    if work_kind is not None:
        kind_filter = "and obligation.work_kind=%s"
        params.append(work_kind)
    row = await _fetchone(
        conn,
        f"""
        select
          obligation.id::text as obligation_id,
          obligation.artifact_id::text as artifact_id,
          obligation.gathering_id::text as gathering_id,
          obligation.recording_id::text as recording_id,
          obligation.work_kind,
          obligation.obligation_state,
          obligation.authority_version,
          obligation.attempts,
          obligation.max_attempts,
          artifact.lifecycle_state as artifact_state
        from app.gathering_recording_artifact_work_obligations obligation
        join app.gathering_recording_artifacts artifact
          on artifact.id=obligation.artifact_id
         and artifact.gathering_id=obligation.gathering_id
         and artifact.recording_id=obligation.recording_id
        where obligation.policy_version=%s
          and obligation.obligation_state in ('pending','retry_wait')
          and obligation.attempts < obligation.max_attempts
          and (obligation.next_attempt_at is null or obligation.next_attempt_at <= now())
          {kind_filter}
          and (
            (obligation.work_kind='source_validation'
              and artifact.lifecycle_state='validation_pending')
            or (obligation.work_kind='review_policy'
              and artifact.lifecycle_state='review_pending')
            or (obligation.work_kind='moderation_policy'
              and artifact.lifecycle_state='moderation_pending')
            or (obligation.work_kind='retention_policy'
              and artifact.lifecycle_state in (
                'retention_pending','validation_rejected',
                'review_rejected','moderation_rejected'
              ))
            or (obligation.work_kind='source_cleanup'
              and artifact.lifecycle_state='deleted')
          )
        order by obligation.created_at, obligation.id
        limit 1
        for update of obligation skip locked
        """,
        params,
    )
    if row is None:
        return None
    claim_token = str(uuid4())
    claimed = await _fetchone(
        conn,
        """
        update app.gathering_recording_artifact_work_obligations
        set obligation_state='claimed', authority_version=authority_version+1,
            claim_token=%s::uuid, claimed_at=now(), next_attempt_at=null,
            last_reason_code='artifact_work_claimed'
        where id=%s::uuid and authority_version=%s
          and obligation_state in ('pending','retry_wait')
        returning id::text as obligation_id, artifact_id::text as artifact_id,
          gathering_id::text as gathering_id, recording_id::text as recording_id,
          work_kind, obligation_state, authority_version, attempts, max_attempts,
          claim_token::text as claim_token
        """,
        (claim_token, row["obligation_id"], row["authority_version"]),
    )
    if claimed is None:
        return None
    await _append_work_event(
        obligation=claimed,
        event_type="claimed",
        reason_code="artifact_work_claimed",
        conn=conn,
    )
    return {
        **row,
        **claimed,
        "attempt_number": int(claimed["attempts"]) + 1,
    }


async def assert_artifact_work_claim(
    *, obligation_id: str, claim_token: str, conn: Any
) -> Row | None:
    return await _fetchone(
        conn,
        """
        select id::text as obligation_id, artifact_id::text as artifact_id,
          gathering_id::text as gathering_id, recording_id::text as recording_id,
          work_kind, obligation_state, authority_version, attempts, max_attempts,
          claim_token::text as claim_token
        from app.gathering_recording_artifact_work_obligations
        where id=%s::uuid and claim_token=%s::uuid and obligation_state='claimed'
        for update
        """,
        (obligation_id, claim_token),
    )


async def finish_claimed_artifact_work(
    *,
    obligation_id: str,
    claim_token: str,
    state: str,
    reason_code: str,
    event_type: str,
    next_attempt_at: datetime | None,
    conn: Any,
    try_spent: bool = True,
) -> Row | None:
    if state not in {
        "retry_wait",
        "succeeded",
        "rejected",
        "reconciliation_required",
        "cancelled",
    }:
        raise RuntimeError("artifact_work_finish_state_invalid")
    obligation = await assert_artifact_work_claim(
        obligation_id=obligation_id,
        claim_token=claim_token,
        conn=conn,
    )
    if obligation is None:
        return None
    if (
        try_spent
        and state == "retry_wait"
        and int(obligation["attempts"]) + 1 >= int(obligation["max_attempts"])
    ):
        state = "reconciliation_required"
        event_type = "reconciliation_required"
        next_attempt_at = None
    completed = state in {"succeeded", "rejected", "cancelled"}
    updated = await _fetchone(
        conn,
        """
        update app.gathering_recording_artifact_work_obligations
        set obligation_state=%s, authority_version=authority_version+1,
            attempts=least(attempts+%s,max_attempts),
            next_attempt_at=case when %s='retry_wait'
              then %s::timestamptz else null end,
            claim_token=null, claimed_at=null,
            completed_at=case when %s then now() else null end,
            last_reason_code=%s
        where id=%s::uuid and authority_version=%s
          and claim_token=%s::uuid and obligation_state='claimed'
        returning id::text as obligation_id, artifact_id::text as artifact_id,
          gathering_id::text as gathering_id, recording_id::text as recording_id,
          work_kind, obligation_state, authority_version, attempts, max_attempts
        """,
        (
            state,
            int(try_spent),
            state,
            next_attempt_at,
            completed,
            _safe_reason(reason_code, "artifact_work_evaluated"),
            obligation_id,
            obligation["authority_version"],
            claim_token,
        ),
    )
    if updated is None:
        return None
    await _append_work_event(
        obligation=updated,
        event_type=event_type,
        reason_code=reason_code,
        conn=conn,
    )
    return updated


async def release_stale_artifact_work(
    *,
    stale_before: datetime,
    next_attempt_at: datetime,
    limit: int,
    conn: Any,
) -> list[Row]:
    stale_rows: list[Row] = []
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            select id::text as obligation_id, artifact_id::text as artifact_id,
              gathering_id::text as gathering_id, recording_id::text as recording_id,
              work_kind, obligation_state, authority_version, attempts, max_attempts
            from app.gathering_recording_artifact_work_obligations
            where obligation_state='claimed' and claimed_at < %s
            order by claimed_at, id limit %s
            for update skip locked
            """,
            (stale_before, max(1, int(limit))),
        )
        stale_rows = [dict(item) for item in await cur.fetchall()]
    recovered: list[Row] = []
    for obligation in stale_rows:
        exhausted = int(obligation["attempts"]) + 1 >= int(
            obligation["max_attempts"]
        )
        next_state = "reconciliation_required" if exhausted else "retry_wait"
        updated = await _fetchone(
            conn,
            """
            update app.gathering_recording_artifact_work_obligations
            set obligation_state=%s, authority_version=authority_version+1,
                attempts=least(attempts+1,max_attempts),
                next_attempt_at=case when %s='retry_wait'
                  then %s::timestamptz else null end,
                claim_token=null, claimed_at=null,
                last_reason_code='artifact_work_stale_claim_recovered'
            where id=%s::uuid and authority_version=%s
              and obligation_state='claimed'
            returning id::text as obligation_id, artifact_id::text as artifact_id,
              gathering_id::text as gathering_id, recording_id::text as recording_id,
              work_kind, obligation_state, authority_version, attempts, max_attempts
            """,
            (
                next_state,
                next_state,
                next_attempt_at,
                obligation["obligation_id"],
                obligation["authority_version"],
            ),
        )
        if updated is None:
            continue
        await _append_work_event(
            obligation=updated,
            event_type="stale_claim_recovered",
            reason_code="artifact_work_stale_claim_recovered",
            conn=conn,
        )
        recovered.append(updated)
    return recovered


async def load_handoff_intake_basis_for_update(
    *, handoff_id: str, conn: Any
) -> Row | None:
    return await _fetchone(
        conn,
        """
        select
          handoff.id::text as handoff_id,
          handoff.gathering_id::text as gathering_id,
          handoff.recording_id::text as recording_id,
          handoff.completed_recording_version,
          handoff.attempt_id::text as attempt_id,
          handoff.segment_id::text as segment_id,
          handoff.start_evidence_decision_id::text as start_evidence_decision_id,
          handoff.terminal_evidence_decision_id::text as terminal_evidence_decision_id,
          handoff.output_descriptor_id::text as output_descriptor_id,
          handoff.payload_fingerprint as handoff_payload_fingerprint,
          recording.lifecycle_state as recording_state,
          recording.authority_version as recording_authority_version,
          (
            recording.artifact_handoff_id = handoff.id
            and recording.gathering_id = handoff.gathering_id
          ) as recording_handoff_matches,
          (
            attempt.id is not null
            and attempt.recording_id = handoff.recording_id
            and attempt.gathering_id = handoff.gathering_id
            and attempt.attempt_state = 'closed_terminal_success'
          ) as attempt_matches,
          (
            segment.id is not null
            and segment.recording_id = handoff.recording_id
            and segment.gathering_id = handoff.gathering_id
            and segment.attempt_id = handoff.attempt_id
          ) as segment_matches,
          (
            descriptor.id is not null
            and descriptor.recording_id = handoff.recording_id
            and descriptor.gathering_id = handoff.gathering_id
            and descriptor.attempt_id = handoff.attempt_id
            and descriptor.segment_id = handoff.segment_id
            and descriptor.start_evidence_decision_id = handoff.start_evidence_decision_id
            and descriptor.terminal_evidence_decision_id = handoff.terminal_evidence_decision_id
          ) as descriptor_matches,
          (
            start_decision.id is not null
            and start_decision.decision_status = 'accepted_start'
            and recording.accepted_start_evidence_decision_id = start_decision.id
          ) as start_evidence_matches,
          (
            terminal_decision.id is not null
            and terminal_decision.decision_status = 'accepted_terminal_success'
            and recording.accepted_terminal_evidence_decision_id = terminal_decision.id
          ) as terminal_evidence_matches
        from app.gathering_recording_artifact_handoffs handoff
        join app.gathering_recordings recording
          on recording.id = handoff.recording_id
         and recording.gathering_id = handoff.gathering_id
        left join app.gathering_recording_attempts attempt
          on attempt.id = handoff.attempt_id
         and attempt.recording_id = handoff.recording_id
         and attempt.gathering_id = handoff.gathering_id
        left join app.gathering_recording_segments segment
          on segment.id = handoff.segment_id
         and segment.recording_id = handoff.recording_id
         and segment.gathering_id = handoff.gathering_id
        left join app.recording_output_descriptors descriptor
          on descriptor.id = handoff.output_descriptor_id
         and descriptor.recording_id = handoff.recording_id
         and descriptor.gathering_id = handoff.gathering_id
        left join app.gathering_recording_evidence_decisions start_decision
          on start_decision.id = handoff.start_evidence_decision_id
         and start_decision.recording_id = handoff.recording_id
         and start_decision.gathering_id = handoff.gathering_id
        left join app.gathering_recording_evidence_decisions terminal_decision
          on terminal_decision.id = handoff.terminal_evidence_decision_id
         and terminal_decision.recording_id = handoff.recording_id
         and terminal_decision.gathering_id = handoff.gathering_id
        where handoff.id = %s::uuid
        for update of handoff, recording
        """,
        (handoff_id,),
    )


async def record_rejected_intake(
    *,
    handoff_id: str,
    request_id: str,
    request_fingerprint: str,
    reason_code: str,
    conn: Any,
) -> Row:
    handoff = await _fetchone(
        conn,
        """
        select id::text as handoff_id, recording_id::text as recording_id,
          gathering_id::text as gathering_id, completed_recording_version,
          attempt_id::text as attempt_id, segment_id::text as segment_id,
          start_evidence_decision_id::text as start_evidence_decision_id,
          terminal_evidence_decision_id::text as terminal_evidence_decision_id,
          output_descriptor_id::text as output_descriptor_id,
          payload_fingerprint
        from app.gathering_recording_artifact_handoffs
        where id = %s::uuid for update
        """,
        (handoff_id,),
    )
    if handoff is None:
        return {"rejected": True, "persisted": False}
    existing = await _fetchone(
        conn,
        """select id::text as intake_id, intake_state,
          request_id, request_fingerprint
        from app.gathering_recording_artifact_intakes where handoff_id=%s::uuid""",
        (handoff_id,),
    )
    if existing is not None:
        exact_replay = (
            existing.get("request_id") == _bounded_request_id(request_id)
            and existing.get("request_fingerprint") == request_fingerprint
            and existing.get("intake_state") == "rejected"
        )
        await _append_intake_event(
            intake_id=existing["intake_id"],
            handoff_id=handoff_id,
            recording_id=handoff["recording_id"],
            gathering_id=handoff["gathering_id"],
            event_type="duplicate" if exact_replay else "conflict",
            reason_code=(
                "artifact_rejected_intake_exact_redelivery"
                if exact_replay
                else reason_code
            ),
            conn=conn,
        )
        return {"rejected": True, "persisted": True, "intake": existing}
    intake_id = str(uuid4())
    await _fetchone(
        conn,
        """
        insert into app.gathering_recording_artifact_intakes (
          id, handoff_id, recording_id, gathering_id,
          completed_recording_version, attempt_id, segment_id,
          start_evidence_decision_id, terminal_evidence_decision_id,
          output_descriptor_id, handoff_fingerprint,
          request_id, request_fingerprint, intake_state, authority_version,
          reason_code, decided_at
        ) values (
          %s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,
          %s::uuid,%s::uuid,%s::uuid,%s,%s,%s,'rejected',1,%s,now()
        ) returning id
        """,
        (
            intake_id,
            handoff_id,
            handoff["recording_id"],
            handoff["gathering_id"],
            handoff["completed_recording_version"],
            handoff["attempt_id"],
            handoff["segment_id"],
            handoff["start_evidence_decision_id"],
            handoff["terminal_evidence_decision_id"],
            handoff["output_descriptor_id"],
            handoff["payload_fingerprint"],
            _bounded_request_id(request_id),
            request_fingerprint,
            _safe_reason(reason_code, "artifact_intake_rejected"),
        ),
    )
    await _append_intake_event(
        intake_id=intake_id,
        handoff_id=handoff_id,
        recording_id=handoff["recording_id"],
        gathering_id=handoff["gathering_id"],
        event_type="rejected",
        reason_code=reason_code,
        conn=conn,
    )
    return {
        "rejected": True,
        "persisted": True,
        "intake": {"intake_id": intake_id},
        "request_fingerprint": request_fingerprint,
    }


async def accept_or_reuse_intake(
    *,
    handoff_id: str,
    gathering_id: str,
    recording_id: str,
    completed_recording_version: int,
    attempt_id: str,
    segment_id: str,
    start_evidence_decision_id: str,
    terminal_evidence_decision_id: str,
    output_descriptor_id: str,
    handoff_payload_fingerprint: str,
    request_id: str,
    request_fingerprint: str,
    policy_version: str,
    conn: Any,
) -> Row:
    existing = await _fetchone(
        conn,
        f"""{_ARTIFACT_SELECT}
        where artifact.recording_id=%s::uuid or artifact.handoff_id=%s::uuid
        for update of artifact""",
        (recording_id, handoff_id),
    )
    lineage = {
        "handoff_id": handoff_id,
        "gathering_id": gathering_id,
        "recording_id": recording_id,
        "completed_recording_version": completed_recording_version,
        "attempt_id": attempt_id,
        "segment_id": segment_id,
        "start_evidence_decision_id": start_evidence_decision_id,
        "terminal_evidence_decision_id": terminal_evidence_decision_id,
        "output_descriptor_id": output_descriptor_id,
        "handoff_fingerprint": handoff_payload_fingerprint,
    }
    if existing is not None:
        exact = all(str(existing.get(key)) == str(value) for key, value in lineage.items())
        intake_id = str(existing["intake_id"])
        if exact:
            await _append_intake_event(
                intake_id=intake_id,
                handoff_id=handoff_id,
                recording_id=recording_id,
                gathering_id=gathering_id,
                event_type="duplicate",
                reason_code="artifact_intake_exact_redelivery",
                conn=conn,
            )
            return {
                "artifact": existing,
                "intake": {"intake_id": intake_id},
                "inserted": False,
                "idempotent": True,
            }
        await _record_intake_conflict(
            artifact=existing,
            request_id=request_id,
            request_fingerprint=request_fingerprint,
            conn=conn,
        )
        return {"artifact": await _artifact_by_id(existing["artifact_id"], conn), "conflict": True}

    intake = await _fetchone(
        conn,
        """select id::text as intake_id, intake_state, handoff_fingerprint,
          request_id, request_fingerprint
        from app.gathering_recording_artifact_intakes
        where handoff_id=%s::uuid or recording_id=%s::uuid for update""",
        (handoff_id, recording_id),
    )
    if intake is not None:
        return {"conflict": True, "intake": intake}

    intake_id = str(uuid4())
    artifact_id = str(uuid4())
    await _fetchone(
        conn,
        """
        insert into app.gathering_recording_artifact_intakes (
          id, handoff_id, recording_id, gathering_id,
          completed_recording_version, attempt_id, segment_id,
          start_evidence_decision_id, terminal_evidence_decision_id,
          output_descriptor_id, handoff_fingerprint,
          request_id, request_fingerprint, intake_state, authority_version
        ) values (
          %s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,
          %s::uuid,%s::uuid,%s::uuid,%s,%s,%s,'received',1
        ) returning id
        """,
        (
            intake_id,
            handoff_id,
            recording_id,
            gathering_id,
            completed_recording_version,
            attempt_id,
            segment_id,
            start_evidence_decision_id,
            terminal_evidence_decision_id,
            output_descriptor_id,
            handoff_payload_fingerprint,
            _bounded_request_id(request_id),
            request_fingerprint,
        ),
    )
    await _append_intake_event(
        intake_id=intake_id,
        handoff_id=handoff_id,
        recording_id=recording_id,
        gathering_id=gathering_id,
        event_type="received",
        reason_code="artifact_intake_received",
        conn=conn,
    )
    await _fetchone(
        conn,
        """
        insert into app.gathering_recording_artifacts (
          id, gathering_id, recording_id, completed_recording_version,
          handoff_id, intake_id, accepted_intake_state, attempt_id, segment_id,
          start_evidence_decision_id, terminal_evidence_decision_id,
          output_descriptor_id, handoff_fingerprint, lifecycle_state,
          last_proven_pending_state, authority_version, policy_version
        ) values (
          %s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,'accepted',
          %s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,
          'validation_pending','validation_pending',1,%s
        ) returning id
        """,
        (
            artifact_id,
            gathering_id,
            recording_id,
            completed_recording_version,
            handoff_id,
            intake_id,
            attempt_id,
            segment_id,
            start_evidence_decision_id,
            terminal_evidence_decision_id,
            output_descriptor_id,
            handoff_payload_fingerprint,
            policy_version,
        ),
    )
    await _fetchone(
        conn,
        """
        update app.gathering_recording_artifact_intakes
        set intake_state='accepted', authority_version=authority_version+1,
            accepted_artifact_id=%s::uuid, reason_code='artifact_intake_accepted',
            decided_at=now()
        where id=%s::uuid and intake_state='received'
        returning id
        """,
        (artifact_id, intake_id),
    )
    await _append_intake_event(
        intake_id=intake_id,
        handoff_id=handoff_id,
        recording_id=recording_id,
        gathering_id=gathering_id,
        event_type="accepted",
        reason_code="artifact_intake_accepted",
        conn=conn,
    )
    artifact = await _artifact_by_id(artifact_id, conn)
    assert artifact is not None
    await _insert_decision(
        artifact=artifact,
        observed_version=1,
        resulting_version=None,
        stage="intake",
        outcome="accepted",
        previous_state=None,
        resulting_state="validation_pending",
        actor_class="artifact_authority",
        request_id=_bounded_request_id(f"intake:{request_id}"),
        request_fingerprint=request_fingerprint,
        evidence_fingerprint=handoff_payload_fingerprint,
        reason_code="artifact_intake_accepted",
        validation_evidence_id=None,
        conn=conn,
    )
    await _ensure_work_obligation(
        artifact=artifact, work_kind="source_validation", max_attempts=5, conn=conn
    )
    return {
        "artifact": artifact,
        "intake": {"intake_id": intake_id},
        "inserted": True,
        "idempotent": False,
    }


async def record_validation_result(
    *,
    artifact_id: str,
    work_obligation_id: str,
    work_claim_token: str,
    expected_version: int,
    outcome: str,
    next_state: str,
    policy_version: str,
    evidence_fingerprint: str,
    protected_evidence: Mapping[str, Any],
    reason_code: str,
    retry_at: datetime | None = None,
    conn: Any,
) -> Row:
    artifact = await _locked_artifact(artifact_id, expected_version, conn)
    obligation = await _work_obligation(
        artifact_id=artifact_id, work_kind="source_validation", conn=conn
    )
    if (
        obligation is None
        or str(obligation["obligation_id"]) != work_obligation_id
        or obligation["obligation_state"] != "claimed"
        or str(obligation.get("claim_token") or "") != work_claim_token
    ):
        raise RuntimeError("artifact_validation_claim_stale")
    existing_evidence = await _fetchone(
        conn,
        """select id::text as id, validation_outcome from
        app.gathering_recording_artifact_validation_evidence
        where artifact_id=%s::uuid and evidence_fingerprint=%s""",
        (artifact_id, evidence_fingerprint),
    )
    if existing_evidence is not None:
        if existing_evidence["validation_outcome"] != outcome:
            raise RuntimeError("artifact_validation_evidence_conflict")
        replay_state = {
            "accepted": "succeeded",
            "rejected": "rejected",
            "retryable": "retry_wait",
            "reconciliation_required": "reconciliation_required",
        }[outcome]
        await _set_work_state(
            obligation=obligation,
            state=replay_state,
            reason_code="artifact_validation_exact_evidence_redelivery",
            event_type={
                "accepted": "succeeded",
                "rejected": "rejected",
                "retryable": "retry_scheduled",
                "reconciliation_required": "reconciliation_required",
            }[outcome],
            next_attempt_at=retry_at if outcome == "retryable" else None,
            conn=conn,
        )
        if outcome == "reconciliation_required":
            # The same evidence as before a person resolved it, and no accident:
            # it names what was found and not when.  Closing the work alone would
            # leave an Artifact that says it waits for work nobody can claim.
            return await require_reconciliation(
                artifact_id=artifact_id,
                expected_version=expected_version,
                last_proven_pending_state=str(artifact["state"]),
                evidence_fingerprint=evidence_fingerprint,
                reason_code=reason_code,
                conn=conn,
            )
        return {"artifact": artifact, "idempotent": True}
    evidence_id = str(uuid4())
    sequence_row = await _fetchone(
        conn,
        """select coalesce(max(validation_sequence),0)+1 as sequence
        from app.gathering_recording_artifact_validation_evidence
        where obligation_id=%s::uuid""",
        (obligation["obligation_id"],),
    )
    sequence = int((sequence_row or {}).get("sequence") or 1)
    values = _validation_storage_values(protected_evidence)
    await _fetchone(
        conn,
        """
        insert into app.gathering_recording_artifact_validation_evidence (
          id, obligation_id, artifact_id, gathering_id, recording_id,
          validation_sequence, policy_version, resolution_policy_version,
          capability_profile, toolchain_version, source_identity_fingerprint,
          source_version_fingerprint, descriptor_resolution_result,
          existence_result, readability_result, non_empty_result,
          stability_result, integrity_result, integrity_method,
          checksum_algorithm, sha256_digest, byte_count,
          container_result, container_name, primary_video_codec,
          video_stream_count, audio_stream_count, audio_codecs,
          duration_result, duration_ms, container_duration_ms,
          primary_video_duration_ms, capability_result, decode_eof_result,
          usability_result,
          validation_outcome, evidence_fingerprint, reason_code
        ) values (
          %s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,%s,%s,
          %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
          %s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,
          %s,%s,%s,%s,%s,%s,%s,%s
        ) returning id
        """,
        (
            evidence_id,
            obligation["obligation_id"],
            artifact_id,
            artifact["gathering_id"],
            artifact["recording_id"],
            sequence,
            policy_version,
            values["resolution_policy_version"],
            values["capability_profile"],
            values["toolchain_version"],
            values["source_identity_fingerprint"],
            values["source_version_fingerprint"],
            values["descriptor_resolution_result"],
            values["existence_result"],
            values["readability_result"],
            values["non_empty_result"],
            values["stability_result"],
            values["integrity_result"],
            values["integrity_method"],
            values["checksum_algorithm"],
            values["checksum_digest"],
            values["byte_count"],
            values["container_result"],
            values["container_name"],
            values["primary_video_codec"],
            values["video_stream_count"],
            values["audio_stream_count"],
            Jsonb(values["audio_codecs"]),
            values["duration_result"],
            values["duration_ms"],
            values["container_duration_ms"],
            values["primary_video_duration_ms"],
            values["capability_result"],
            values["decode_eof_result"],
            values["usability_result"],
            outcome,
            evidence_fingerprint,
            _safe_reason(reason_code, "artifact_validation_evaluated"),
        ),
    )
    decision_id = await _insert_decision(
        artifact=artifact,
        observed_version=expected_version,
        resulting_version=expected_version + 1,
        stage="validation",
        outcome=outcome,
        previous_state=artifact["state"],
        resulting_state=next_state,
        actor_class="artifact_authority",
        request_id=_bounded_request_id(f"validation:{evidence_fingerprint}"),
        request_fingerprint=evidence_fingerprint,
        evidence_fingerprint=evidence_fingerprint,
        reason_code=reason_code,
        validation_evidence_id=evidence_id,
        conn=conn,
    )
    validation_result = outcome if outcome != "retryable" else "pending"
    unresolved = outcome == "reconciliation_required"
    updated = await _fetchone(
        conn,
        """
        update app.gathering_recording_artifacts
        set lifecycle_state=%s, authority_version=authority_version+1,
            validation_result=%s,
            validation_decision_id=case when %s <> 'retryable' then %s::uuid
              else validation_decision_id end,
            accepted_validation_evidence_id=case when %s='accepted' then %s::uuid
              else accepted_validation_evidence_id end,
            validation_accepted_at=case when %s='accepted' then now()
              else validation_accepted_at end,
            unresolved_conflict=%s,
            last_proven_pending_state=case when %s='reconciliation_required'
              then last_proven_pending_state else %s end
        where id=%s::uuid and authority_version=%s
        returning id
        """,
        (
            next_state,
            validation_result,
            outcome,
            decision_id,
            outcome,
            evidence_id,
            outcome,
            unresolved,
            outcome,
            (
                next_state
                if next_state in {"validation_pending", "review_pending"}
                else artifact["last_proven_pending_state"]
            ),
            artifact_id,
            expected_version,
        ),
    )
    if updated is None:
        raise RuntimeError("artifact_version_conflict")
    work_state = {
        "accepted": "succeeded",
        "rejected": "rejected",
        "retryable": "retry_wait",
        "reconciliation_required": "reconciliation_required",
    }[outcome]
    await _set_work_state(
        obligation=obligation,
        state=work_state,
        reason_code=reason_code,
        event_type={
            "accepted": "succeeded",
            "rejected": "rejected",
            "retryable": "retry_scheduled",
            "reconciliation_required": "reconciliation_required",
        }[outcome],
        next_attempt_at=retry_at if outcome == "retryable" else None,
        conn=conn,
    )
    result_artifact = await _artifact_by_id(artifact_id, conn)
    assert result_artifact is not None
    if outcome == "accepted":
        await _ensure_work_obligation(
            artifact=result_artifact,
            work_kind="review_policy",
            max_attempts=3,
            conn=conn,
        )
    elif outcome == "rejected":
        await _ensure_work_obligation(
            artifact=result_artifact,
            work_kind="retention_policy",
            max_attempts=3,
            conn=conn,
        )
    return {"artifact": result_artifact, "validation_evidence": {"id": evidence_id}}


async def record_policy_gate_result(
    *,
    artifact_id: str,
    expected_version: int,
    gate: str,
    decision: str,
    next_state: str,
    policy_version: str,
    policy_evidence_ref: str,
    actor_class: str,
    decision_fingerprint: str,
    reason_code: str,
    conn: Any,
) -> Row:
    del policy_evidence_ref
    artifact = await _locked_artifact(artifact_id, expected_version, conn)
    request_id = _bounded_request_id(f"{gate}:{decision_fingerprint}")
    existing = await _decision_by_request(artifact_id, request_id, conn)
    if existing is not None:
        if existing["request_fingerprint"] != decision_fingerprint:
            raise RuntimeError(f"artifact_{gate}_decision_conflict")
        return {"artifact": artifact, "idempotent": True}
    work_kind = f"{gate}_policy"
    obligation = await _work_obligation(
        artifact_id=artifact_id, work_kind=work_kind, conn=conn
    )
    if obligation is None:
        obligation = await _ensure_work_obligation(
            artifact=artifact, work_kind=work_kind, max_attempts=3, conn=conn
        )
    decision_id = await _insert_decision(
        artifact=artifact,
        observed_version=expected_version,
        resulting_version=expected_version + 1,
        stage=gate,
        outcome=decision,
        previous_state=artifact["state"],
        resulting_state=next_state,
        actor_class=_decision_actor(actor_class),
        request_id=request_id,
        request_fingerprint=decision_fingerprint,
        evidence_fingerprint=decision_fingerprint,
        reason_code=reason_code,
        validation_evidence_id=None,
        conn=conn,
    )
    result_column = f"{gate}_result"
    decision_column = f"{gate}_decision_id"
    decided_column = f"{gate}_decided_at"
    unresolved = decision == "reconciliation_required"
    updated = await _fetchone(
        conn,
        f"""
        update app.gathering_recording_artifacts
        set lifecycle_state=%s, authority_version=authority_version+1,
            {result_column}=%s, {decision_column}=%s::uuid,
            {decided_column}=now(),
            unresolved_conflict=%s,
            last_proven_pending_state=case when %s='reconciliation_required'
              then last_proven_pending_state else %s end
        where id=%s::uuid and authority_version=%s returning id
        """,
        (
            next_state,
            decision,
            decision_id,
            unresolved,
            decision,
            (
                next_state
                if next_state in {"moderation_pending", "retention_pending"}
                else artifact["last_proven_pending_state"]
            ),
            artifact_id,
            expected_version,
        ),
    )
    if updated is None:
        raise RuntimeError("artifact_version_conflict")
    await _set_work_state(
        obligation=obligation,
        state=(
            "succeeded"
            if decision in {"accepted", "not_required"}
            else "rejected"
            if decision == "rejected"
            else "reconciliation_required"
        ),
        reason_code=reason_code,
        event_type=(
            "succeeded"
            if decision in {"accepted", "not_required"}
            else "rejected"
            if decision == "rejected"
            else "reconciliation_required"
        ),
        conn=conn,
    )
    result_artifact = await _artifact_by_id(artifact_id, conn)
    assert result_artifact is not None
    if decision in {"accepted", "not_required"}:
        await _ensure_work_obligation(
            artifact=result_artifact,
            work_kind=("moderation_policy" if gate == "review" else "retention_policy"),
            max_attempts=3,
            conn=conn,
        )
    elif decision == "rejected":
        await _ensure_work_obligation(
            artifact=result_artifact,
            work_kind="retention_policy",
            max_attempts=3,
            conn=conn,
        )
    return {"artifact": result_artifact}


async def record_retention_result(
    *,
    artifact_id: str,
    expected_version: int,
    disposition: str,
    next_state: str,
    policy_version: str,
    policy_evidence_ref: str,
    decision_fingerprint: str,
    create_promotion_request: bool,
    reason_code: str,
    conn: Any,
) -> Row:
    del policy_evidence_ref
    artifact = await _locked_artifact(artifact_id, expected_version, conn)
    request_id = _bounded_request_id(f"retention:{decision_fingerprint}")
    existing = await _decision_by_request(artifact_id, request_id, conn)
    if existing is not None:
        if existing["request_fingerprint"] != decision_fingerprint:
            raise RuntimeError("artifact_retention_decision_conflict")
        return {"artifact": artifact, "idempotent": True}
    obligation = await _work_obligation(
        artifact_id=artifact_id, work_kind="retention_policy", conn=conn
    )
    if obligation is None:
        obligation = await _ensure_work_obligation(
            artifact=artifact, work_kind="retention_policy", max_attempts=3, conn=conn
        )
    retention_decision_id = await _insert_decision(
        artifact=artifact,
        observed_version=expected_version,
        resulting_version=None if create_promotion_request else expected_version + 1,
        stage="retention",
        outcome=disposition,
        previous_state=artifact["state"],
        resulting_state=(artifact["state"] if create_promotion_request else next_state),
        actor_class="system_policy",
        request_id=request_id,
        request_fingerprint=decision_fingerprint,
        evidence_fingerprint=decision_fingerprint,
        reason_code=reason_code,
        validation_evidence_id=None,
        conn=conn,
    )
    promotion_request_id: str | None = None
    readiness_decision_id: str | None = None
    completed_version: int | None = None
    if create_promotion_request:
        if disposition != "retained_until_authorized_deletion":
            raise RuntimeError("artifact_promotion_retention_invalid")
        completed_version = expected_version + 1
        readiness_fingerprint = _hash_json(
            {
                "artifact_id": artifact_id,
                "promotion_ready_version": completed_version,
                "validation_decision_id": artifact["validation_decision_id"],
                "review_decision_id": artifact["review_decision_id"],
                "moderation_decision_id": artifact["moderation_decision_id"],
                "retention_decision_id": retention_decision_id,
            }
        )
        readiness_decision_id = await _insert_decision(
            artifact=artifact,
            observed_version=expected_version,
            resulting_version=completed_version,
            stage="promotion_readiness",
            outcome="promotion_ready",
            previous_state=artifact["state"],
            resulting_state="promotion_ready",
            actor_class="artifact_authority",
            request_id=_bounded_request_id(f"readiness:{readiness_fingerprint}"),
            request_fingerprint=readiness_fingerprint,
            evidence_fingerprint=readiness_fingerprint,
            reason_code="artifact_promotion_ready",
            validation_evidence_id=None,
            conn=conn,
        )
        promotion_request_id = str(uuid4())
        request_fingerprint = _hash_json(
            {
                "artifact_id": artifact_id,
                "gathering_id": artifact["gathering_id"],
                "recording_id": artifact["recording_id"],
                "promotion_ready_version": completed_version,
                "output_descriptor_id": artifact["output_descriptor_id"],
                "validation_evidence_id": artifact["accepted_validation_evidence_id"],
                "readiness_decision_id": readiness_decision_id,
            }
        )
        await _fetchone(
            conn,
            """
            insert into app.gathering_recording_artifact_media_promotion_requests (
              id, artifact_id, gathering_id, recording_id, promotion_ready_version,
              output_descriptor_id, validation_evidence_id,
              validation_decision_id, review_decision_id, review_decision_outcome,
              moderation_decision_id, moderation_decision_outcome,
              retention_decision_id, promotion_readiness_decision_id,
              request_fingerprint, request_state, authority_version
            ) values (
              %s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,
              %s::uuid,%s::uuid,%s,%s::uuid,%s,%s::uuid,%s::uuid,%s,'pending',1
            ) returning id
            """,
            (
                promotion_request_id,
                artifact_id,
                artifact["gathering_id"],
                artifact["recording_id"],
                completed_version,
                artifact["output_descriptor_id"],
                artifact["accepted_validation_evidence_id"],
                artifact["validation_decision_id"],
                artifact["review_decision_id"],
                artifact["review_result"],
                artifact["moderation_decision_id"],
                artifact["moderation_result"],
                retention_decision_id,
                readiness_decision_id,
                request_fingerprint,
            ),
        )
        await _append_promotion_event(
            request_id=promotion_request_id,
            artifact=artifact,
            promotion_ready_version=completed_version,
            event_type="created",
            reason_code="artifact_media_promotion_requested",
            conn=conn,
        )
    updated = await _fetchone(
        conn,
        """
        update app.gathering_recording_artifacts
        set lifecycle_state=%s, authority_version=authority_version+1,
            retention_disposition=%s, retention_decision_id=%s::uuid,
            retention_accepted_at=now(), unresolved_conflict=false,
            promotion_readiness_decision_id=%s::uuid,
            promotion_ready_version=%s,
            media_promotion_request_id=%s::uuid,
            promotion_ready_at=case when %s then now() else promotion_ready_at end
        where id=%s::uuid and authority_version=%s returning id
        """,
        (
            next_state,
            disposition,
            retention_decision_id,
            readiness_decision_id,
            completed_version,
            promotion_request_id,
            create_promotion_request,
            artifact_id,
            expected_version,
        ),
    )
    if updated is None:
        raise RuntimeError("artifact_version_conflict")
    await _set_work_state(
        obligation=obligation,
        state="succeeded",
        reason_code=reason_code,
        event_type="succeeded",
        conn=conn,
    )
    result_artifact = await _artifact_by_id(artifact_id, conn)
    assert result_artifact is not None
    return {
        "artifact": result_artifact,
        "promotion_request": (
            {"promotion_request_id": promotion_request_id}
            if promotion_request_id is not None
            else None
        ),
    }


async def require_reconciliation(
    *,
    artifact_id: str,
    expected_version: int,
    last_proven_pending_state: str,
    evidence_fingerprint: str,
    reason_code: str,
    conn: Any,
) -> Row:
    artifact = await _locked_artifact(artifact_id, expected_version, conn)
    # The authority answers an exact redelivery itself, for as long as the
    # Artifact waits in reconciliation.  Evidence that comes again after it was
    # resolved is a new occurrence, so the version it was met at names it too.
    request_id = _bounded_request_id(
        f"reconciliation:{evidence_fingerprint}:{expected_version}"
    )
    await _insert_decision(
        artifact=artifact,
        observed_version=expected_version,
        resulting_version=expected_version + 1,
        stage="reconciliation",
        outcome="reconciliation_required",
        previous_state=artifact["state"],
        resulting_state="reconciliation_required",
        actor_class="artifact_authority",
        request_id=request_id,
        request_fingerprint=evidence_fingerprint,
        evidence_fingerprint=evidence_fingerprint,
        reason_code=reason_code,
        validation_evidence_id=None,
        conn=conn,
    )
    updated = await _fetchone(
        conn,
        """update app.gathering_recording_artifacts
        set lifecycle_state='reconciliation_required',
          last_proven_pending_state=%s, unresolved_conflict=true,
          authority_version=authority_version+1
        where id=%s::uuid and authority_version=%s returning id""",
        (last_proven_pending_state, artifact_id, expected_version),
    )
    if updated is None:
        raise RuntimeError("artifact_version_conflict")
    result_artifact = await _artifact_by_id(artifact_id, conn)
    assert result_artifact is not None
    await _ensure_work_obligation(
        artifact=result_artifact, work_kind="reconciliation", max_attempts=5, conn=conn
    )
    return {"artifact": result_artifact}


async def resolve_reconciliation(
    *,
    artifact_id: str,
    expected_version: int,
    target_state: str,
    evidence_fingerprint: str,
    reason_code: str,
    conn: Any,
) -> Row:
    artifact = await _locked_artifact(artifact_id, expected_version, conn)
    decision_fingerprint = _hash_json(
        {"evidence_fingerprint": evidence_fingerprint, "target_state": target_state}
    )
    request_id = _bounded_request_id(f"reconciliation-resolved:{decision_fingerprint}")
    if await _decision_by_request(artifact_id, request_id, conn) is not None:
        # What was seen before the last restart says nothing about this stop.
        raise RuntimeError("artifact_reconciliation_evidence_already_used")
    await _insert_decision(
        artifact=artifact,
        observed_version=expected_version,
        resulting_version=expected_version + 1,
        stage="reconciliation",
        outcome="accepted",
        previous_state="reconciliation_required",
        resulting_state=target_state,
        actor_class="artifact_authority",
        request_id=request_id,
        request_fingerprint=decision_fingerprint,
        evidence_fingerprint=evidence_fingerprint,
        reason_code=reason_code,
        validation_evidence_id=None,
        conn=conn,
    )
    reset_clause = {
        "validation_pending": (
            "validation_result='pending', validation_decision_id=null, "
            "accepted_validation_evidence_id=null, validation_accepted_at=null"
        ),
        "review_pending": (
            "review_result='pending', review_decision_id=null, review_decided_at=null"
        ),
        "moderation_pending": (
            "moderation_result='pending', moderation_decision_id=null, "
            "moderation_decided_at=null"
        ),
        "retention_pending": (
            "retention_disposition='pending', retention_decision_id=null, "
            "retention_accepted_at=null"
        ),
    }.get(target_state)
    if reset_clause is None:
        raise RuntimeError("artifact_reconciliation_target_invalid")
    updated = await _fetchone(
        conn,
        f"""update app.gathering_recording_artifacts
        set lifecycle_state=%s, unresolved_conflict=false,
          authority_version=authority_version+1, {reset_clause}
        where id=%s::uuid and authority_version=%s returning id""",
        (target_state, artifact_id, expected_version),
    )
    if updated is None:
        raise RuntimeError("artifact_version_conflict")
    obligation = await _work_obligation(
        artifact_id=artifact_id, work_kind="reconciliation", conn=conn
    )
    if obligation is not None and obligation["obligation_state"] not in {
        "succeeded",
        "rejected",
        "cancelled",
    }:
        await _set_work_state(
            obligation=obligation,
            state="succeeded",
            reason_code=reason_code,
            event_type="succeeded",
            conn=conn,
        )
    target_work_kind = {
        "validation_pending": "source_validation",
        "review_pending": "review_policy",
        "moderation_pending": "moderation_policy",
        "retention_pending": "retention_policy",
    }[target_state]
    target_obligation = await _work_obligation(
        artifact_id=artifact_id, work_kind=target_work_kind, conn=conn
    )
    if (
        target_obligation is not None
        and target_obligation["obligation_state"] == "reconciliation_required"
    ):
        reopened = await _fetchone(
            conn,
            """update app.gathering_recording_artifact_work_obligations
            set obligation_state='pending', authority_version=authority_version+1,
              attempts=0, claim_token=null, claimed_at=null, completed_at=null,
              next_attempt_at=now(), last_reason_code='artifact_reconciliation_resolved'
            where id=%s::uuid and authority_version=%s
              and obligation_state='reconciliation_required'
            returning id""",
            (
                target_obligation["obligation_id"],
                target_obligation["authority_version"],
            ),
        )
        if reopened is None:
            raise RuntimeError("artifact_work_version_conflict")
        await _append_work_event(
            obligation=target_obligation,
            event_type="retry_scheduled",
            reason_code="artifact_reconciliation_resolved",
            conn=conn,
        )
    result_artifact = await _artifact_by_id(artifact_id, conn)
    assert result_artifact is not None
    return {"artifact": result_artifact}


async def delete_artifact_with_cleanup(
    *,
    artifact_id: str,
    expected_version: int,
    authority_evidence_ref: str,
    requester_class: str,
    decision_fingerprint: str,
    cleanup_target_ref: str,
    media_dependency_status: str,
    reason_code: str,
    conn: Any,
) -> Row:
    del authority_evidence_ref, cleanup_target_ref
    artifact = await _locked_artifact(artifact_id, expected_version, conn)
    decision_id = await _insert_decision(
        artifact=artifact,
        observed_version=expected_version,
        resulting_version=expected_version + 1,
        stage="deletion",
        outcome="deleted",
        previous_state=artifact["state"],
        resulting_state="deleted",
        actor_class={
            "teacher": "authorized_teacher_intent",
            "operator": "authorized_operator_intent",
            "system": "system_policy",
        }[requester_class],
        request_id=_bounded_request_id(f"deletion:{decision_fingerprint}"),
        request_fingerprint=decision_fingerprint,
        evidence_fingerprint=decision_fingerprint,
        reason_code=reason_code,
        validation_evidence_id=None,
        conn=conn,
    )
    # The cleanup obligation is durable in the same transaction as deletion.
    # It contains only Artifact lineage; the resolver recovers the opaque source
    # through the protected descriptor association.
    cleanup = await _ensure_work_obligation(
        artifact=artifact, work_kind="source_cleanup", max_attempts=5, conn=conn
    )
    updated = await _fetchone(
        conn,
        """update app.gathering_recording_artifacts
        set lifecycle_state='deleted', authority_version=authority_version+1,
          deletion_decision_id=%s::uuid,
          source_cleanup_obligation_id=%s::uuid,
          source_cleanup_work_kind='source_cleanup', deleted_at=now()
        where id=%s::uuid and authority_version=%s returning id""",
        (
            decision_id,
            cleanup["obligation_id"],
            artifact_id,
            expected_version,
        ),
    )
    if updated is None:
        raise RuntimeError("artifact_version_conflict")
    result_artifact = await _artifact_by_id(artifact_id, conn)
    assert result_artifact is not None
    if artifact.get("media_promotion_request_id") is not None and media_dependency_status == "not_accepted":
        await _append_promotion_event(
            request_id=str(artifact["media_promotion_request_id"]),
            artifact=artifact,
            promotion_ready_version=int(artifact["promotion_ready_version"]),
            event_type="artifact_deleted_preacceptance",
            reason_code="artifact_deleted_before_media_acceptance",
            conn=conn,
        )
    await _cancel_open_work_except_cleanup(artifact_id=artifact_id, conn=conn)
    return {"artifact": result_artifact, "cleanup_obligation": cleanup}


async def _locked_artifact(artifact_id: str, expected_version: int, conn: Any) -> Row:
    artifact = await _artifact_by_id(artifact_id, conn, for_update=True)
    if artifact is None:
        raise RuntimeError("artifact_not_found")
    if int(artifact["authority_version"]) != expected_version:
        raise RuntimeError("artifact_version_conflict")
    return artifact


async def _append_intake_event(
    *,
    intake_id: str,
    handoff_id: str,
    recording_id: str,
    gathering_id: str,
    event_type: str,
    reason_code: str,
    conn: Any,
) -> None:
    await _fetchone(
        conn,
        """
        insert into app.gathering_recording_artifact_intake_events (
          intake_id, handoff_id, recording_id, gathering_id, event_sequence,
          event_type, reason_code, safe_metadata
        ) values (
          %s::uuid,%s::uuid,%s::uuid,%s::uuid,
          (select coalesce(max(event_sequence),0)+1
             from app.gathering_recording_artifact_intake_events
             where intake_id=%s::uuid),%s,%s,'{}'::jsonb
        ) returning id
        """,
        (
            intake_id,
            handoff_id,
            recording_id,
            gathering_id,
            intake_id,
            event_type,
            _safe_reason(reason_code, "artifact_intake_event"),
        ),
    )


async def _insert_decision(
    *,
    artifact: Mapping[str, Any],
    observed_version: int,
    resulting_version: int | None,
    stage: str,
    outcome: str,
    previous_state: str | None,
    resulting_state: str | None,
    actor_class: str,
    request_id: str,
    request_fingerprint: str,
    evidence_fingerprint: str,
    reason_code: str,
    validation_evidence_id: str | None,
    conn: Any,
) -> str:
    decision_id = str(uuid4())
    row = await _fetchone(
        conn,
        """
        insert into app.gathering_recording_artifact_decisions (
          id, artifact_id, gathering_id, recording_id, decision_sequence,
          observed_artifact_version, resulting_artifact_version,
          decision_stage, decision_outcome, previous_lifecycle_state,
          resulting_lifecycle_state, actor_class, policy_version,
          validation_evidence_id, request_id, request_fingerprint,
          authority_evidence_fingerprint, reason_code, safe_metadata
        ) values (
          %s::uuid,%s::uuid,%s::uuid,%s::uuid,
          (select coalesce(max(decision_sequence),0)+1
             from app.gathering_recording_artifact_decisions
             where artifact_id=%s::uuid),%s,%s,%s,%s,%s,%s,%s,%s,
          %s::uuid,%s,%s,%s,%s,'{}'::jsonb
        ) returning id::text as id
        """,
        (
            decision_id,
            artifact["artifact_id"],
            artifact["gathering_id"],
            artifact["recording_id"],
            artifact["artifact_id"],
            observed_version,
            resulting_version,
            stage,
            outcome,
            previous_state,
            resulting_state,
            actor_class,
            POLICY_VERSION,
            validation_evidence_id,
            request_id,
            request_fingerprint,
            evidence_fingerprint,
            _safe_reason(reason_code, "artifact_decision_recorded"),
        ),
    )
    if row is None:
        raise RuntimeError("artifact_decision_not_recorded")
    return str(row["id"])


async def _decision_by_request(
    artifact_id: str, request_id: str, conn: Any
) -> Row | None:
    return await _fetchone(
        conn,
        """select id::text as id, request_fingerprint, decision_outcome
        from app.gathering_recording_artifact_decisions
        where artifact_id=%s::uuid and request_id=%s""",
        (artifact_id, request_id),
    )


async def _ensure_work_obligation(
    *,
    artifact: Mapping[str, Any],
    work_kind: str,
    max_attempts: int,
    conn: Any,
) -> Row:
    existing = await _work_obligation(
        artifact_id=str(artifact["artifact_id"]), work_kind=work_kind, conn=conn
    )
    if existing is not None:
        return existing
    obligation_id = str(uuid4())
    row = await _fetchone(
        conn,
        """
        insert into app.gathering_recording_artifact_work_obligations (
          id, artifact_id, gathering_id, recording_id, work_kind,
          policy_version, obligation_state, authority_version, max_attempts
        ) values (%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,'pending',1,%s)
        returning id::text as obligation_id, artifact_id::text as artifact_id,
          gathering_id::text as gathering_id, recording_id::text as recording_id,
          work_kind, obligation_state, authority_version
        """,
        (
            obligation_id,
            artifact["artifact_id"],
            artifact["gathering_id"],
            artifact["recording_id"],
            work_kind,
            POLICY_VERSION,
            max_attempts,
        ),
    )
    assert row is not None
    await _append_work_event(
        obligation=row,
        event_type="created",
        reason_code=f"artifact_{work_kind}_created",
        conn=conn,
    )
    return row


async def _work_obligation(
    *, artifact_id: str, work_kind: str, conn: Any
) -> Row | None:
    return await _fetchone(
        conn,
        """select id::text as obligation_id, artifact_id::text as artifact_id,
          gathering_id::text as gathering_id, recording_id::text as recording_id,
          work_kind, obligation_state, authority_version,
          claim_token::text as claim_token, attempts, max_attempts
        from app.gathering_recording_artifact_work_obligations
        where artifact_id=%s::uuid and work_kind=%s and policy_version=%s
        for update""",
        (artifact_id, work_kind, POLICY_VERSION),
    )


async def _set_work_state(
    *,
    obligation: Mapping[str, Any],
    state: str,
    reason_code: str,
    event_type: str,
    next_attempt_at: datetime | None = None,
    conn: Any,
) -> None:
    completed = state in {"succeeded", "rejected", "cancelled"}
    updated = await _fetchone(
        conn,
        """update app.gathering_recording_artifact_work_obligations
        set obligation_state=%s, authority_version=authority_version+1,
          attempts=least(attempts+1,max_attempts),
          next_attempt_at=case when %s='retry_wait'
            then coalesce(%s::timestamptz, now()) else null end,
          claim_token=null, claimed_at=null,
          completed_at=case when %s then now() else null end,
          last_reason_code=%s
        where id=%s::uuid and authority_version=%s returning id""",
        (
            state,
            state,
            next_attempt_at,
            completed,
            _safe_reason(reason_code, "artifact_work_evaluated"),
            obligation["obligation_id"],
            obligation["authority_version"],
        ),
    )
    if updated is None:
        raise RuntimeError("artifact_work_version_conflict")
    await _append_work_event(
        obligation=obligation,
        event_type=event_type,
        reason_code=reason_code,
        conn=conn,
    )


async def _append_work_event(
    *, obligation: Mapping[str, Any], event_type: str, reason_code: str, conn: Any
) -> None:
    await _fetchone(
        conn,
        """insert into app.gathering_recording_artifact_work_events (
          obligation_id, artifact_id, gathering_id, recording_id, work_kind,
          event_sequence, event_type, reason_code, safe_metadata
        ) values (%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,
          (select coalesce(max(event_sequence),0)+1
           from app.gathering_recording_artifact_work_events
           where obligation_id=%s::uuid),%s,%s,'{}'::jsonb) returning id""",
        (
            obligation["obligation_id"],
            obligation["artifact_id"],
            obligation["gathering_id"],
            obligation["recording_id"],
            obligation["work_kind"],
            obligation["obligation_id"],
            event_type,
            _safe_reason(reason_code, "artifact_work_event"),
        ),
    )


async def _append_promotion_event(
    *,
    request_id: str,
    artifact: Mapping[str, Any],
    promotion_ready_version: int,
    event_type: str,
    reason_code: str,
    conn: Any,
) -> None:
    await _fetchone(
        conn,
        """insert into app.gathering_recording_artifact_media_promotion_request_events (
          request_id, artifact_id, gathering_id, recording_id,
          promotion_ready_version, event_sequence, event_type, reason_code,
          safe_metadata
        ) values (%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,
          (select coalesce(max(event_sequence),0)+1
           from app.gathering_recording_artifact_media_promotion_request_events
           where request_id=%s::uuid),%s,%s,'{}'::jsonb) returning id""",
        (
            request_id,
            artifact["artifact_id"],
            artifact["gathering_id"],
            artifact["recording_id"],
            promotion_ready_version,
            request_id,
            event_type,
            _safe_reason(reason_code, "artifact_promotion_event"),
        ),
    )


async def _record_intake_conflict(
    *,
    artifact: Mapping[str, Any],
    request_id: str,
    request_fingerprint: str,
    conn: Any,
) -> None:
    await _append_intake_event(
        intake_id=str(artifact["intake_id"]),
        handoff_id=str(artifact["handoff_id"]),
        recording_id=str(artifact["recording_id"]),
        gathering_id=str(artifact["gathering_id"]),
        event_type="conflict",
        reason_code="artifact_intake_conflict",
        conn=conn,
    )
    if artifact["state"] not in {
        "validation_pending",
        "review_pending",
        "moderation_pending",
        "retention_pending",
    }:
        return
    expected_version = int(artifact["authority_version"])
    await _insert_decision(
        artifact=artifact,
        observed_version=expected_version,
        resulting_version=expected_version + 1,
        stage="intake",
        outcome="reconciliation_required",
        previous_state=str(artifact["state"]),
        resulting_state="reconciliation_required",
        actor_class="artifact_authority",
        request_id=_bounded_request_id(f"intake-conflict:{request_id}"),
        request_fingerprint=request_fingerprint,
        evidence_fingerprint=request_fingerprint,
        reason_code="artifact_intake_conflict",
        validation_evidence_id=None,
        conn=conn,
    )
    await _fetchone(
        conn,
        """update app.gathering_recording_artifacts
        set lifecycle_state='reconciliation_required',
          last_proven_pending_state=lifecycle_state,
          unresolved_conflict=true, authority_version=authority_version+1
        where id=%s::uuid and authority_version=%s returning id""",
        (artifact["artifact_id"], expected_version),
    )


async def _cancel_open_work_except_cleanup(*, artifact_id: str, conn: Any) -> None:
    while True:
        obligation = await _fetchone(
            conn,
            """select id::text as obligation_id, artifact_id::text as artifact_id,
              gathering_id::text as gathering_id, recording_id::text as recording_id,
              work_kind, obligation_state, authority_version
            from app.gathering_recording_artifact_work_obligations
            where artifact_id=%s::uuid and work_kind<>'source_cleanup'
              and obligation_state not in ('succeeded','rejected','cancelled')
            order by created_at,id limit 1 for update skip locked""",
            (artifact_id,),
        )
        if obligation is None:
            return
        await _set_work_state(
            obligation=obligation,
            state="cancelled",
            reason_code="artifact_deleted",
            event_type="cancelled",
            conn=conn,
        )


def _validation_storage_values(value: Mapping[str, Any]) -> Row:
    result = dict(value)
    required = {
        "resolution_policy_version",
        "capability_profile",
        "toolchain_version",
        "descriptor_resolution_result",
        "existence_result",
        "readability_result",
        "non_empty_result",
        "stability_result",
        "integrity_result",
        "container_result",
        "duration_result",
        "capability_result",
        "decode_eof_result",
        "usability_result",
    }
    if any(not str(result.get(key) or "").strip() for key in required):
        raise RuntimeError("artifact_validation_protected_evidence_incomplete")
    result.setdefault("audio_codecs", [])
    digest = str(result.get("checksum_digest") or "")
    if result.get("checksum_algorithm") != "sha256" or not _is_sha256(digest):
        result["checksum_algorithm"] = None
        result["checksum_digest"] = None
    if result.get("integrity_method") not in {
        "trusted_sha256_match",
        "second_complete_read_match",
    }:
        result["integrity_method"] = None
    for field in (
        "duration_ms",
        "container_duration_ms",
        "primary_video_duration_ms",
    ):
        field_value = result.get(field)
        if field_value is not None and int(field_value) <= 0:
            result[field] = None
    return result


def _decision_actor(value: str) -> str:
    actor = {
        "artifact_policy_evaluator": "system_policy",
        "artifact_authority": "artifact_authority",
        "operator": "authorized_operator_intent",
        "teacher": "authorized_teacher_intent",
    }.get(value)
    if actor is None:
        raise RuntimeError("artifact_decision_actor_invalid")
    return actor


def _bounded_request_id(value: str) -> str:
    candidate = value.strip()
    return candidate if len(candidate) <= 128 else candidate[:63] + ":" + _hash(candidate)


def _safe_reason(value: Any, default: str) -> str:
    candidate = str(value or "").strip().lower()
    if candidate and all(
        character.isalnum() or character in "_.:-" for character in candidate
    ):
        return candidate
    return default


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _hash_json(value: Mapping[str, Any]) -> str:
    return _hash(json.dumps(value, sort_keys=True, separators=(",", ":")))


def _is_sha256(value: str) -> bool:
    return len(value) == 64 and all(
        character in "0123456789abcdef" for character in value
    )
