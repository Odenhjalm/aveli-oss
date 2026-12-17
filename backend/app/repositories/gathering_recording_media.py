from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
import hashlib
import json
import re
from typing import Any
from uuid import uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


Row = dict[str, Any]
ARTIFACT_POLICY_VERSION = "recording_artifact_operational_policy_v1"
MEDIA_POLICY_VERSION = "recording_media_operational_policy_v1"
PLAYBACK_PROFILE_VERSION = "recording_replay_hls_v1"
MEDIA_PURPOSE = "classroom_recording_artifact"
MEDIA_TYPE = "video"
# The final check may fail three times.  One counter covers its two stages, and
# the claim whose validation is accepted is no failure, so it gets a place too.
FINAL_CHECK_CLAIMS = 4
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_REASON = re.compile(r"^[a-z0-9_.:-]+$")
_PROTECTED_METADATA_KEY = re.compile(
    r"(^|_)(raw_payload|manifest|playlist|segment|member_name|signed_url|url|"
    r"storage|object|locator|coordinate|checksum|sha256|digest|codec|content|"
    r"bytes?|probe_output|provider|source_descriptor|token|range|subject_id)($|_)"
)


_INTAKE_SELECT = """
    select
      intake.id::text as intake_id,
      intake.promotion_request_id::text as promotion_request_id,
      intake.artifact_id::text as artifact_id,
      intake.gathering_id::text as gathering_id,
      intake.recording_id::text as recording_id,
      intake.promotion_ready_version,
      intake.request_fingerprint,
      intake.intake_state,
      intake.intake_result,
      intake.media_asset_id::text as media_asset_id,
      intake.authority_version as intake_authority_version,
      intake.claim_token::text as claim_token,
      intake.claimed_at,
      intake.attempts,
      intake.max_attempts,
      intake.next_attempt_at,
      intake.unresolved_conflict,
      intake.last_reason_code,
      intake.received_at,
      intake.decided_at,
      request.request_state as promotion_request_state,
      request.request_state as request_state,
      request.authority_version as promotion_request_authority_version,
      request.output_descriptor_id::text as output_descriptor_id,
      request.validation_evidence_id::text as artifact_validation_evidence_id,
      request.validation_evidence_id::text as validation_evidence_id,
      request.validation_evidence_outcome,
      request.validation_decision_outcome,
      request.review_decision_outcome,
      request.moderation_decision_outcome,
      request.retention_decision_outcome,
      request.promotion_readiness_decision_id::text
        as promotion_readiness_decision_id,
      request.promotion_readiness_decision_outcome,
      artifact.completed_recording_version,
      artifact.promotion_ready_version as artifact_promotion_ready_version,
      artifact.lifecycle_state as artifact_state,
      artifact.unresolved_conflict as artifact_unresolved_conflict,
      artifact.policy_version as artifact_policy_version,
      artifact.deleted_at as artifact_deleted_at,
      validation.source_identity_fingerprint,
      validation.source_identity_fingerprint
        as accepted_source_identity_fingerprint,
      validation.source_version_fingerprint,
      validation.source_version_fingerprint
        as accepted_source_version_fingerprint,
      validation.capability_result as source_capability_result,
      validation.container_name as source_container_name,
      validation.sha256_digest as accepted_source_sha256_digest,
      validation.byte_count as accepted_source_byte_count,
      validation.duration_ms as accepted_source_duration_ms,
      descriptor.resolution_version as descriptor_resolution_version,
      descriptor.resolution_version as resolution_version,
      descriptor.resolution_policy_version as descriptor_resolution_policy_version,
      descriptor.resolution_policy_version as resolution_policy_version,
      descriptor.provider_name as protected_provider_name,
      descriptor.provider_name as provider_name,
      descriptor.provider_egress_reference as protected_provider_egress_reference,
      descriptor.provider_object_identity as protected_provider_object_identity,
      descriptor.provider_object_identity as provider_object_identity,
      descriptor.storage_namespace as protected_storage_namespace,
      descriptor.storage_object_key as protected_storage_object_key,
      descriptor.storage_object_version as protected_storage_object_version,
      descriptor.attempt_id::text as artifact_attempt_id,
      descriptor.segment_id::text as segment_id,
      descriptor.start_evidence_decision_id::text as start_evidence_decision_id,
      descriptor.terminal_evidence_decision_id::text
        as terminal_evidence_decision_id,
      descriptor.source_evidence_status,
      descriptor.size_hint_bytes,
      registration.id::text as source_registration_id,
      media.id::text as media_id,
      media.state::text as media_state,
      media.state::text as state,
      media.recording_media_authority_version as media_authority_version,
      coalesce(
        media.recording_media_authority_version,
        intake.authority_version
      ) as authority_version,
      current_attempt.id::text as processing_attempt_id,
      current_attempt.output_family_id::text as output_family_id,
      current_attempt.attempt_state,
      current_attempt.claim_token::text as media_claim_token
    from app.gathering_recording_media_intakes intake
    join app.gathering_recording_artifact_media_promotion_requests request
      on request.id=intake.promotion_request_id
     and request.artifact_id=intake.artifact_id
     and request.gathering_id=intake.gathering_id
     and request.recording_id=intake.recording_id
     and request.promotion_ready_version=intake.promotion_ready_version
    join app.gathering_recording_artifacts artifact
      on artifact.id=intake.artifact_id
     and artifact.gathering_id=intake.gathering_id
     and artifact.recording_id=intake.recording_id
    join app.gathering_recording_artifact_validation_evidence validation
      on validation.id=request.validation_evidence_id
     and validation.artifact_id=request.artifact_id
     and validation.gathering_id=request.gathering_id
     and validation.recording_id=request.recording_id
     and validation.validation_outcome='accepted'
    join app.recording_output_descriptors descriptor
      on descriptor.id=request.output_descriptor_id
     and descriptor.recording_id=request.recording_id
     and descriptor.gathering_id=request.gathering_id
    left join app.gathering_recording_media_source_registrations registration
      on registration.intake_id=intake.id
    left join app.media_assets media on media.id=intake.media_asset_id
    left join lateral (
      select attempt.id, attempt.output_family_id, attempt.attempt_state,
        attempt.claim_token, attempt.attempt_number
      from app.gathering_recording_media_processing_attempts attempt
      where attempt.media_asset_id=media.id
      order by attempt.attempt_number desc limit 1
    ) current_attempt on true
"""


_MEDIA_SELECT = """
    select
      media.id::text as media_asset_id,
      media.id::text as media_id,
      media.state::text as media_state,
      media.state::text as state,
      media.recording_media_authority_version as media_authority_version,
      media.recording_media_authority_version as authority_version,
      media.recording_media_deleted_at as media_deleted_at,
      media.original_object_path,
      media.playback_object_path,
      media.playback_format,
      registration.id::text as source_registration_id,
      registration.intake_id::text as intake_id,
      registration.promotion_request_id::text as promotion_request_id,
      registration.artifact_id::text as artifact_id,
      registration.gathering_id::text as gathering_id,
      registration.recording_id::text as recording_id,
      registration.completed_recording_version,
      registration.promotion_ready_version,
      registration.output_descriptor_id::text as output_descriptor_id,
      registration.artifact_validation_evidence_id::text
        as artifact_validation_evidence_id,
      registration.source_identity_fingerprint,
      registration.source_version_fingerprint,
      registration.source_policy_version,
      registration.processing_policy_version,
      registration.source_registration_fingerprint,
      registration.descriptor_resolution_version,
      registration.descriptor_resolution_policy_version,
      registration.source_container_name,
      registration.source_capability_result,
      registration.accepted_source_sha256_digest,
      registration.accepted_source_byte_count,
      registration.accepted_source_duration_ms,
      intake.request_fingerprint
      , intake.unresolved_conflict
      , (
          select attempt.id::text
          from app.gathering_recording_media_processing_attempts attempt
          where attempt.media_asset_id=media.id
            and attempt.attempt_state in (
              'pending','claimed','reconciliation_required'
            )
          order by attempt.attempt_number desc limit 1
        ) as active_attempt_id
      , (
          select attempt.id::text
          from app.gathering_recording_media_processing_attempts attempt
          where attempt.media_asset_id=media.id
            and attempt.attempt_state='succeeded'
          order by attempt.output_version desc limit 1
        ) as ready_attempt_id
    from app.media_assets media
    join app.gathering_recording_media_source_registrations registration
      on registration.media_asset_id=media.id
    join app.gathering_recording_media_intakes intake
      on intake.id=registration.intake_id
     and intake.media_asset_id=media.id
    where media.purpose::text='classroom_recording_artifact'
"""


_ATTEMPT_RETURNING = """
    id::text as processing_attempt_id,
    media_asset_id::text as media_asset_id,
    source_registration_id::text as source_registration_id,
    attempt_number,
    output_version,
    output_family_id::text as output_family_id,
    attempt_state,
    execution_kind,
    authority_version,
    claim_token::text as claim_token,
    max_attempts,
    next_attempt_at,
    claimed_at,
    completed_at,
    output_family_fingerprint,
    last_reason_code
"""


_POSTPROCESSING_RETURNING = """
    id::text as postprocessing_obligation_id,
    media_asset_id::text as media_asset_id,
    source_registration_id::text as source_registration_id,
    processing_attempt_id::text as processing_attempt_id,
    output_version,
    output_family_id::text as output_family_id,
    work_stage,
    work_state,
    authority_version,
    claim_token::text as validation_claim_token,
    claimed_at,
    attempts,
    max_attempts,
    next_attempt_at,
    validation_evidence_id::text as validation_evidence_id,
    delivery_evidence_id::text as delivery_evidence_id,
    last_evidence_fingerprint,
    last_reason_code,
    completed_at
"""


_POSTPROCESSING_SELECT = """
    obligation.id::text as postprocessing_obligation_id,
    obligation.media_asset_id::text as media_asset_id,
    obligation.source_registration_id::text as source_registration_id,
    obligation.processing_attempt_id::text as processing_attempt_id,
    obligation.output_version,
    obligation.output_family_id::text as output_family_id,
    obligation.work_stage,
    obligation.work_state,
    obligation.authority_version,
    obligation.claim_token::text as validation_claim_token,
    obligation.claimed_at,
    obligation.attempts,
    obligation.max_attempts,
    obligation.next_attempt_at,
    obligation.validation_evidence_id::text as validation_evidence_id,
    obligation.delivery_evidence_id::text as delivery_evidence_id,
    obligation.last_evidence_fingerprint,
    obligation.last_reason_code,
    obligation.completed_at
"""


async def _fetchone(conn: Any, query: str, params: Sequence[Any] = ()) -> Row | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, tuple(params))
        row = await cur.fetchone()
    return dict(row) if row is not None else None


async def _fetchall(conn: Any, query: str, params: Sequence[Any] = ()) -> list[Row]:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, tuple(params))
        return [dict(row) for row in await cur.fetchall()]


@asynccontextmanager
async def transaction() -> AsyncIterator[Any]:
    """Own one commit/rollback boundary when a caller does not already have one."""

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            yield conn
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise


def _safe_reason(value: str, fallback: str) -> str:
    normalized = str(value or "").strip().lower()
    return normalized if _REASON.fullmatch(normalized) else fallback


def _require_sha256(value: Any, field_name: str) -> str:
    normalized = str(value or "").strip().lower()
    if not _SHA256.fullmatch(normalized):
        raise ValueError(f"{field_name}_must_be_lowercase_sha256")
    return normalized


def _fingerprint(value: Mapping[str, Any] | Sequence[Any]) -> str:
    encoded = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _sanitize_safe_metadata(value: Any) -> Any:
    """Recursively remove protected coordinates before durable observability."""

    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for key, child in value.items():
            normalized_key = str(key).strip().lower()
            if not normalized_key or _PROTECTED_METADATA_KEY.search(normalized_key):
                continue
            sanitized[normalized_key] = _sanitize_safe_metadata(child)
        return sanitized
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_sanitize_safe_metadata(child) for child in value]
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "redacted"
    return value


def _canonical_source_path(media_asset_id: str) -> str:
    return f"media/{media_asset_id}/source"


def _canonical_hls_path(media_asset_id: str) -> str:
    return f"media/{media_asset_id}/playback/hls/index.m3u8"


# One token, never a list -- and this is not the place to relax it. Besides
# `gathering_recording_media_source_regs_container_check`, which enforces this
# exact shape, `source_container_name` is one column of the composite
# `gathering_recording_media_source_regs_validation_fkey`, whose counterpart is
# `gathering_recording_artifact_validation_evidence.container_name`. The two
# must be byte-identical, so canonicalising a probe's candidate list here would
# only trade a ValueError for a foreign-key violation. The reduction from
# ffprobe's comma-separated `format_name` to one canonical name happens where
# the evidence is written, in gathering_recording_artifact_validation_service.
def _bounded_container(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.+-]{0,31}", normalized):
        raise ValueError("source_container_name_invalid")
    return normalized


def _bounded_private_locator(value: Any, field_name: str) -> str:
    normalized = str(value or "").strip()
    if (
        not normalized
        or len(normalized) > 2048
        or re.match(r"^https?://", normalized, re.IGNORECASE)
    ):
        raise ValueError(f"{field_name}_invalid")
    return normalized


def _bounded_storage_version(value: Any) -> str:
    normalized = str(value or "").strip()
    if not normalized or len(normalized) > 256:
        raise ValueError("storage_version_invalid")
    return normalized


def _safe_logical_uri(value: Any, *, entry: bool) -> str:
    normalized = str(value or "").strip()
    if (
        not normalized
        or normalized.startswith("/")
        or re.match(r"^https?://", normalized, re.IGNORECASE)
        or any(character in normalized for character in ("\\", "?", "#", "%"))
        or any(part in {".", ".."} for part in normalized.split("/"))
    ):
        raise ValueError("hls_member_logical_uri_invalid")
    if entry and normalized != "index.m3u8":
        raise ValueError("hls_entry_logical_uri_invalid")
    return normalized


async def _set_worker_context(conn: Any) -> None:
    await _fetchone(
        conn,
        "select pg_catalog.set_config("
        "'app.canonical_worker_function_context','on',true) as configured",
    )


async def _get_intake(
    *, intake_id: str, conn: Any, for_update: bool = False
) -> Row | None:
    suffix = " for update of intake, request, artifact" if for_update else ""
    return await _fetchone(
        conn,
        f"{_INTAKE_SELECT} where intake.id=%s::uuid{suffix}",
        (intake_id,),
    )


async def _get_media(
    *, media_asset_id: str, conn: Any, for_update: bool = False
) -> Row | None:
    suffix = " for update of media" if for_update else ""
    return await _fetchone(
        conn,
        f"{_MEDIA_SELECT} and media.id=%s::uuid{suffix}",
        (media_asset_id,),
    )


async def _append_event(
    *,
    intake_id: str,
    media_asset_id: str | None,
    processing_attempt_id: str | None,
    event_type: str,
    reason_code: str,
    conn: Any,
    safe_metadata: Mapping[str, Any] | None = None,
) -> Row:
    event = await _fetchone(
        conn,
        """
        insert into app.gathering_recording_media_events (
          intake_id, media_asset_id, processing_attempt_id, event_sequence,
          event_type, reason_code, safe_metadata
        ) values (
          %s::uuid, %s::uuid, %s::uuid,
          (select coalesce(max(event_sequence),0)+1
           from app.gathering_recording_media_events
           where intake_id=%s::uuid),
          %s, %s, %s
        ) returning id::text as event_id, event_sequence
        """,
        (
            intake_id,
            media_asset_id,
            processing_attempt_id,
            intake_id,
            event_type,
            _safe_reason(reason_code, "media_runtime_event"),
            Jsonb(_sanitize_safe_metadata(dict(safe_metadata or {}))),
        ),
    )
    if event is None:
        raise RuntimeError("media_event_insert_failed")
    return event


async def _append_decision(
    *,
    intake_id: str,
    media_asset_id: str | None,
    decision_scope: str,
    decision_stage: str,
    decision_outcome: str,
    observed_version: int,
    resulting_version: int | None,
    previous_state: str | None,
    resulting_state: str | None,
    request_fingerprint: str,
    evidence_fingerprint: str,
    reason_code: str,
    conn: Any,
    processing_attempt_id: str | None = None,
    validation_evidence_id: str | None = None,
    delivery_evidence_id: str | None = None,
    safe_metadata: Mapping[str, Any] | None = None,
) -> Row:
    decision = await _fetchone(
        conn,
        """
        insert into app.gathering_recording_media_decisions (
          intake_id, media_asset_id, decision_sequence, decision_scope,
          decision_stage, decision_outcome, observed_authority_version,
          resulting_authority_version, previous_lifecycle_state,
          resulting_lifecycle_state, processing_attempt_id,
          validation_evidence_id, delivery_evidence_id, request_fingerprint,
          authority_evidence_fingerprint, reason_code, safe_metadata
        ) values (
          %s::uuid, %s::uuid,
          (select coalesce(max(decision_sequence),0)+1
           from app.gathering_recording_media_decisions
           where intake_id=%s::uuid),
          %s, %s, %s, %s, %s, %s, %s, %s::uuid, %s::uuid, %s::uuid,
          %s, %s, %s, %s
        ) returning id::text as decision_id, decision_sequence
        """,
        (
            intake_id,
            media_asset_id,
            intake_id,
            decision_scope,
            decision_stage,
            decision_outcome,
            int(observed_version),
            resulting_version,
            previous_state,
            resulting_state,
            processing_attempt_id,
            validation_evidence_id,
            delivery_evidence_id,
            _require_sha256(request_fingerprint, "request_fingerprint"),
            _require_sha256(evidence_fingerprint, "evidence_fingerprint"),
            _safe_reason(reason_code, "media_authority_decision"),
            Jsonb(_sanitize_safe_metadata(dict(safe_metadata or {}))),
        ),
    )
    if decision is None:
        raise RuntimeError("media_decision_insert_failed")
    return decision


async def _append_promotion_request_event(
    *, request: Mapping[str, Any], event_type: str, reason_code: str, conn: Any
) -> None:
    await _fetchone(
        conn,
        """
        insert into app.gathering_recording_artifact_media_promotion_request_events (
          request_id, artifact_id, gathering_id, recording_id,
          promotion_ready_version, event_sequence, event_type, reason_code,
          safe_metadata
        ) values (
          %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s,
          (select coalesce(max(event_sequence),0)+1
           from app.gathering_recording_artifact_media_promotion_request_events
           where request_id=%s::uuid),
          %s, %s, '{}'::jsonb
        ) returning id
        """,
        (
            request["promotion_request_id"],
            request["artifact_id"],
            request["gathering_id"],
            request["recording_id"],
            request["promotion_ready_version"],
            request["promotion_request_id"],
            event_type,
            _safe_reason(reason_code, "media_receiver_result"),
        ),
    )


async def _update_promotion_request_state(
    *, request: Mapping[str, Any], target_state: str, reason_code: str, conn: Any
) -> Row:
    current = str(request["promotion_request_state"])
    if current in {"receiver_accepted", "receiver_rejected"}:
        if current != target_state:
            raise RuntimeError("promotion_request_terminal_conflict")
        return dict(request)

    updated = await _fetchone(
        conn,
        """
        update app.gathering_recording_artifact_media_promotion_requests
        set request_state=%s,
            authority_version=authority_version+1,
            delivery_attempts=case when %s='processing'
              then delivery_attempts+1 else delivery_attempts end,
            next_attempt_at=null,
            locked_at=case when %s='processing' then now() else null end,
            last_reason_code=%s
        where id=%s::uuid and authority_version=%s
        returning id::text as promotion_request_id,
          artifact_id::text as artifact_id,
          gathering_id::text as gathering_id,
          recording_id::text as recording_id,
          promotion_ready_version, request_state as promotion_request_state,
          authority_version as promotion_request_authority_version
        """,
        (
            target_state,
            target_state,
            target_state,
            _safe_reason(reason_code, "media_receiver_result"),
            request["promotion_request_id"],
            request["promotion_request_authority_version"],
        ),
    )
    if updated is None:
        raise RuntimeError("promotion_request_version_conflict")
    await _append_promotion_request_event(
        request={**request, **updated},
        event_type={
            "pending": "retry_scheduled",
            "processing": "claimed",
            "receiver_accepted": "receiver_accepted",
            "receiver_rejected": "receiver_rejected",
            "reconciliation_required": "reconciliation_required",
        }[target_state],
        reason_code=reason_code,
        conn=conn,
    )
    return {**request, **updated}


async def claim_next_promotion_intake(*, conn: Any) -> Row | None:
    """Receive and fence one Artifact-owned request without creating Media."""

    candidate = await _fetchone(
        conn,
        """
        select
          request.id::text as promotion_request_id,
          request.artifact_id::text as artifact_id,
          request.gathering_id::text as gathering_id,
          request.recording_id::text as recording_id,
          request.promotion_ready_version,
          request.request_fingerprint,
          request.request_state as promotion_request_state,
          request.authority_version as promotion_request_authority_version
        from app.gathering_recording_artifact_media_promotion_requests request
        where request.request_state in (
          'pending', 'processing', 'retry_wait', 'delivered'
        )
          and (request.next_attempt_at is null or request.next_attempt_at <= now())
          and not exists (
            select 1 from app.gathering_recording_media_intakes intake
            where intake.promotion_request_id=request.id
              and (
                intake.intake_result in ('accepted','rejected')
                or intake.intake_result='reconciliation_required'
                or intake.claim_token is not null
                or intake.attempts >= intake.max_attempts
                or (intake.next_attempt_at is not null
                  and intake.next_attempt_at > now())
              )
          )
        order by request.created_at, request.id
        limit 1
        for update of request skip locked
        """,
    )
    if candidate is None:
        return None

    created_id = str(uuid4())
    inserted = await _fetchone(
        conn,
        """
        insert into app.gathering_recording_media_intakes (
          id, promotion_request_id, artifact_id, gathering_id, recording_id,
          promotion_ready_version, request_fingerprint
        ) values (%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s)
        on conflict (promotion_request_id) do nothing
        returning id::text as intake_id
        """,
        (
            created_id,
            candidate["promotion_request_id"],
            candidate["artifact_id"],
            candidate["gathering_id"],
            candidate["recording_id"],
            candidate["promotion_ready_version"],
            candidate["request_fingerprint"],
        ),
    )
    intake_id = str(inserted["intake_id"]) if inserted else created_id
    intake = await _get_intake(intake_id=intake_id, conn=conn, for_update=True)
    if intake is None:
        intake = await _fetchone(
            conn,
            f"{_INTAKE_SELECT} "
            "where intake.promotion_request_id=%s::uuid "
            "for update of intake, request, artifact",
            (candidate["promotion_request_id"],),
        )
    if intake is None:
        raise RuntimeError("media_intake_create_or_reuse_failed")
    if intake["request_fingerprint"] != candidate["request_fingerprint"]:
        return await _require_intake_reconciliation_locked(
            intake=intake,
            reason_code="media_intake_fingerprint_conflict",
            evidence_fingerprint=_fingerprint(
                {
                    "expected": intake["request_fingerprint"],
                    "observed": candidate["request_fingerprint"],
                }
            ),
            conn=conn,
        )
    if intake["intake_result"] != "pending" or intake["claim_token"] is not None:
        return None

    claim_token = str(uuid4())
    claimed = await _fetchone(
        conn,
        """
        update app.gathering_recording_media_intakes
        set authority_version=authority_version+1,
            claim_token=%s::uuid, claimed_at=now(), attempts=attempts+1,
            next_attempt_at=null, last_reason_code='media_intake_claimed'
        where id=%s::uuid and authority_version=%s
          and intake_result='pending' and claim_token is null
          and attempts < max_attempts
        returning id::text as intake_id, claim_token::text as claim_token,
          authority_version as intake_authority_version,
          authority_version, attempts, max_attempts
        """,
        (claim_token, intake["intake_id"], intake["intake_authority_version"]),
    )
    if claimed is None:
        return None

    if intake["promotion_request_state"] == "delivered":
        request = dict(intake)
    else:
        request = await _update_promotion_request_state(
            request=intake,
            target_state="processing",
            reason_code="media_intake_claimed",
            conn=conn,
        )
    await _append_event(
        intake_id=str(intake["intake_id"]),
        media_asset_id=None,
        processing_attempt_id=None,
        event_type="intake_received" if inserted else "intake_replayed",
        reason_code="media_intake_claimed",
        conn=conn,
    )
    return {**intake, **request, **claimed}


async def assert_intake_claim(
    *, intake_id: str, claim_token: str, conn: Any
) -> Row | None:
    intake = await _get_intake(intake_id=intake_id, conn=conn, for_update=True)
    if (
        intake is None
        or intake.get("claim_token") != claim_token
        or intake.get("intake_result") != "pending"
    ):
        return None
    return intake


async def load_promotion_intake_basis_for_update(
    *, promotion_request_id: str, claim_token: str, conn: Any
) -> Row | None:
    intake = await _fetchone(
        conn,
        f"{_INTAKE_SELECT} "
        "where intake.promotion_request_id=%s::uuid "
        "and intake.claim_token=%s::uuid and intake.intake_result='pending' "
        "for update of intake, request, artifact",
        (promotion_request_id, claim_token),
    )
    return intake


async def require_intake_reconciliation(
    *,
    promotion_request_id: str,
    claim_token: str,
    reason_code: str,
    conn: Any,
    evidence_fingerprint: str | None = None,
    **_: Any,
) -> Row | None:
    intake = await load_promotion_intake_basis_for_update(
        promotion_request_id=promotion_request_id,
        claim_token=claim_token,
        conn=conn,
    )
    if intake is None:
        return None
    return await _require_intake_reconciliation_locked(
        intake=intake,
        reason_code=reason_code,
        evidence_fingerprint=_require_sha256(
            evidence_fingerprint or _fingerprint(dict(intake)),
            "evidence_fingerprint",
        ),
        conn=conn,
    )


async def reject_claimed_intake(
    *,
    intake_id: str,
    claim_token: str,
    reason_code: str,
    evidence_fingerprint: str | None = None,
    conn: Any,
    **_: Any,
) -> Row | None:
    intake = await assert_intake_claim(
        intake_id=intake_id, claim_token=claim_token, conn=conn
    )
    if intake is None:
        existing = await _get_intake(intake_id=intake_id, conn=conn)
        return (
            existing if existing and existing["intake_result"] == "rejected" else None
        )
    evidence = _require_sha256(
        evidence_fingerprint or intake["request_fingerprint"],
        "evidence_fingerprint",
    )
    reason = _safe_reason(reason_code, "media_intake_rejected")
    updated = await _fetchone(
        conn,
        """
        update app.gathering_recording_media_intakes
        set intake_state='intake_rejected', intake_result='rejected',
            authority_version=authority_version+1, claim_token=null,
            claimed_at=null, next_attempt_at=null, decided_at=now(),
            unresolved_conflict=false, last_reason_code=%s
        where id=%s::uuid and authority_version=%s
          and claim_token=%s::uuid and intake_result='pending'
        returning id::text as intake_id, intake_state, intake_result,
          authority_version as intake_authority_version,
          authority_version, decided_at
        """,
        (reason, intake_id, intake["intake_authority_version"], claim_token),
    )
    if updated is None:
        return None
    await _update_promotion_request_state(
        request=intake,
        target_state="receiver_rejected",
        reason_code=reason,
        conn=conn,
    )
    await _append_decision(
        intake_id=intake_id,
        media_asset_id=None,
        decision_scope="intake",
        decision_stage="intake",
        decision_outcome="rejected",
        observed_version=int(intake["intake_authority_version"]),
        resulting_version=int(updated["intake_authority_version"]),
        previous_state="intake_requested",
        resulting_state="intake_rejected",
        request_fingerprint=str(intake["request_fingerprint"]),
        evidence_fingerprint=evidence,
        reason_code=reason,
        conn=conn,
    )
    await _append_event(
        intake_id=intake_id,
        media_asset_id=None,
        processing_attempt_id=None,
        event_type="intake_rejected",
        reason_code=reason,
        conn=conn,
    )
    return await _get_intake(intake_id=intake_id, conn=conn)


async def _require_intake_reconciliation_locked(
    *,
    intake: Mapping[str, Any],
    reason_code: str,
    evidence_fingerprint: str,
    conn: Any,
) -> Row:
    reason = _safe_reason(reason_code, "media_intake_reconciliation_required")
    if intake["intake_result"] == "reconciliation_required":
        return dict(intake)
    if intake["intake_result"] in {"accepted", "rejected"}:
        raise RuntimeError("terminal_media_intake_conflict")
    updated = await _fetchone(
        conn,
        """
        update app.gathering_recording_media_intakes
        set intake_state='reconciliation_required',
            intake_result='reconciliation_required',
            authority_version=authority_version+1,
            claim_token=null, claimed_at=null, next_attempt_at=null,
            unresolved_conflict=true, decided_at=now(), last_reason_code=%s
        where id=%s::uuid and authority_version=%s
        returning id::text as intake_id, intake_state, intake_result,
          authority_version as intake_authority_version,
          authority_version, decided_at
        """,
        (reason, intake["intake_id"], intake["intake_authority_version"]),
    )
    if updated is None:
        raise RuntimeError("media_intake_reconciliation_version_conflict")
    await _update_promotion_request_state(
        request=intake,
        target_state="reconciliation_required",
        reason_code=reason,
        conn=conn,
    )
    await _append_decision(
        intake_id=str(intake["intake_id"]),
        media_asset_id=None,
        decision_scope="intake",
        decision_stage="reconciliation",
        decision_outcome="reconciliation_required",
        observed_version=int(intake["intake_authority_version"]),
        resulting_version=int(updated["intake_authority_version"]),
        previous_state="intake_requested",
        resulting_state="reconciliation_required",
        request_fingerprint=str(intake["request_fingerprint"]),
        evidence_fingerprint=evidence_fingerprint,
        reason_code=reason,
        conn=conn,
    )
    await _append_event(
        intake_id=str(intake["intake_id"]),
        media_asset_id=None,
        processing_attempt_id=None,
        event_type="intake_conflict",
        reason_code=reason,
        conn=conn,
    )
    return {**intake, **updated}


async def record_intake_reconciliation(
    *,
    intake_id: str,
    reason_code: str,
    evidence_fingerprint: str,
    conn: Any,
) -> Row | None:
    intake = await _get_intake(intake_id=intake_id, conn=conn, for_update=True)
    if intake is None:
        return None
    return await _require_intake_reconciliation_locked(
        intake=intake,
        reason_code=reason_code,
        evidence_fingerprint=_require_sha256(
            evidence_fingerprint, "evidence_fingerprint"
        ),
        conn=conn,
    )


async def resolve_intake_reconciliation(
    *,
    intake_id: str,
    evidence_fingerprint: str,
    reason_code: str = "media_intake_reconciliation_resolved",
    conn: Any,
) -> Row | None:
    """Evidence-based resolution returns a pre-Media intake to evaluation."""

    intake = await _get_intake(intake_id=intake_id, conn=conn, for_update=True)
    if (
        intake is None
        or intake["intake_result"] != "reconciliation_required"
        or intake.get("media_asset_id") is not None
    ):
        return None
    evidence = _require_sha256(evidence_fingerprint, "evidence_fingerprint")
    reason = _safe_reason(reason_code, "media_intake_reconciliation_resolved")
    updated = await _fetchone(
        conn,
        """
        update app.gathering_recording_media_intakes
        set intake_state='intake_requested', intake_result='pending',
            authority_version=authority_version+1, attempts=0,
            claim_token=null, claimed_at=null, next_attempt_at=null,
            unresolved_conflict=false, decided_at=null, last_reason_code=%s
        where id=%s::uuid and authority_version=%s
          and intake_result='reconciliation_required'
          and media_asset_id is null
        returning id::text as intake_id, intake_state, intake_result,
          authority_version as intake_authority_version,
          authority_version, unresolved_conflict
        """,
        (reason, intake_id, intake["intake_authority_version"]),
    )
    if updated is None:
        return None
    await _update_promotion_request_state(
        request=intake, target_state="pending", reason_code=reason, conn=conn
    )
    await _append_decision(
        intake_id=intake_id,
        media_asset_id=None,
        decision_scope="intake",
        decision_stage="reconciliation",
        decision_outcome="accepted",
        observed_version=int(intake["intake_authority_version"]),
        resulting_version=int(updated["intake_authority_version"]),
        previous_state="reconciliation_required",
        resulting_state="intake_requested",
        request_fingerprint=str(intake["request_fingerprint"]),
        evidence_fingerprint=evidence,
        reason_code=reason,
        conn=conn,
    )
    await _append_event(
        intake_id=intake_id,
        media_asset_id=None,
        processing_attempt_id=None,
        event_type="reconciliation_resolved",
        reason_code=reason,
        conn=conn,
    )
    return {**intake, **updated}


async def accept_or_reuse_claimed_intake(
    *,
    intake_id: str,
    claim_token: str,
    conn: Any,
    max_attempts: int = 3,
    **_: Any,
) -> Row | None:
    intake = await _get_intake(intake_id=intake_id, conn=conn, for_update=True)
    if intake is None:
        return None
    if intake["intake_result"] == "accepted":
        return intake
    if intake["intake_result"] != "pending" or intake["claim_token"] != claim_token:
        return None
    if (
        intake["artifact_state"] != "promotion_ready"
        or intake["artifact_deleted_at"] is not None
        or intake["artifact_policy_version"] != ARTIFACT_POLICY_VERSION
        or intake["source_capability_result"]
        not in {"supported_direct", "supported_transcode"}
    ):
        return None
    bounded_max_attempts = int(max_attempts)
    if not 1 <= bounded_max_attempts <= 10:
        raise ValueError("media_processing_max_attempts_invalid")

    source_identity = _require_sha256(
        intake["source_identity_fingerprint"], "source_identity_fingerprint"
    )
    source_version = _require_sha256(
        intake["source_version_fingerprint"], "source_version_fingerprint"
    )
    source_container = _bounded_container(intake["source_container_name"])
    accepted_source_sha256 = _require_sha256(
        intake["accepted_source_sha256_digest"],
        "accepted_source_sha256_digest",
    )
    accepted_source_bytes = int(intake["accepted_source_byte_count"] or 0)
    accepted_source_duration_ms = int(intake["accepted_source_duration_ms"] or 0)
    if accepted_source_bytes <= 0 or accepted_source_duration_ms <= 0:
        raise ValueError("accepted_source_integrity_shape_invalid")
    media_asset_id = str(uuid4())
    registration_id = str(uuid4())
    registration_fingerprint = _fingerprint(
        {
            "intake_id": intake_id,
            "promotion_request_id": intake["promotion_request_id"],
            "artifact_id": intake["artifact_id"],
            "gathering_id": intake["gathering_id"],
            "recording_id": intake["recording_id"],
            "completed_recording_version": intake["completed_recording_version"],
            "promotion_ready_version": intake["promotion_ready_version"],
            "request_fingerprint": intake["request_fingerprint"],
            "output_descriptor_id": intake["output_descriptor_id"],
            "validation_evidence_id": intake["artifact_validation_evidence_id"],
            "validation_evidence_outcome": intake["validation_evidence_outcome"],
            "descriptor_resolution_version": intake["descriptor_resolution_version"],
            "descriptor_resolution_policy_version": intake[
                "descriptor_resolution_policy_version"
            ],
            "source_identity_fingerprint": source_identity,
            "source_version_fingerprint": source_version,
            "source_container_name": source_container,
            "source_capability_result": intake["source_capability_result"],
            "accepted_source_sha256_digest": accepted_source_sha256,
            "accepted_source_byte_count": accepted_source_bytes,
            "accepted_source_duration_ms": accepted_source_duration_ms,
            "source_policy_version": ARTIFACT_POLICY_VERSION,
            "processing_policy_version": MEDIA_POLICY_VERSION,
        }
    )

    media = await _fetchone(
        conn,
        """
        insert into app.media_assets (
          id, media_type, purpose, original_object_path, ingest_format, state,
          recording_media_authority_version
        ) values (
          %s::uuid, %s::app.media_type, %s::app.media_purpose, %s, %s,
          %s::app.media_state, 1
        ) returning id::text as media_asset_id, state::text as media_state,
          recording_media_authority_version as media_authority_version
        """,
        (
            media_asset_id,
            MEDIA_TYPE,
            MEDIA_PURPOSE,
            _canonical_source_path(media_asset_id),
            source_container,
            "ingesting",
        ),
    )
    if media is None:
        raise RuntimeError("canonical_media_identity_insert_failed")

    accepted = await _fetchone(
        conn,
        """
        update app.gathering_recording_media_intakes
        set intake_result='accepted', intake_state='intake_requested',
            media_asset_id=%s::uuid, authority_version=authority_version+1,
            claim_token=null, claimed_at=null, next_attempt_at=null,
            unresolved_conflict=false, decided_at=now(),
            last_reason_code='media_intake_accepted'
        where id=%s::uuid and authority_version=%s
          and claim_token=%s::uuid and intake_result='pending'
        returning id::text as intake_id, media_asset_id::text as media_asset_id,
          authority_version as intake_authority_version,
          authority_version, intake_result, intake_state, decided_at
        """,
        (
            media_asset_id,
            intake_id,
            intake["intake_authority_version"],
            claim_token,
        ),
    )
    if accepted is None:
        raise RuntimeError("media_intake_acceptance_version_conflict")

    registration = await _fetchone(
        conn,
        """
        insert into app.gathering_recording_media_source_registrations (
          id, intake_id, promotion_request_id, media_asset_id, artifact_id,
          gathering_id, recording_id, completed_recording_version,
          promotion_ready_version, request_fingerprint, output_descriptor_id,
          artifact_validation_evidence_id,
          artifact_validation_evidence_outcome, descriptor_resolution_version,
          descriptor_resolution_policy_version, source_identity_fingerprint,
          source_version_fingerprint, source_container_name,
          source_capability_result, accepted_source_sha256_digest,
          accepted_source_byte_count, accepted_source_duration_ms,
          source_policy_version,
          processing_policy_version, source_registration_fingerprint
        ) values (
          %s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,
          %s,%s,%s,%s::uuid,%s::uuid,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s
        ) returning id::text as source_registration_id
        """,
        (
            registration_id,
            intake_id,
            intake["promotion_request_id"],
            media_asset_id,
            intake["artifact_id"],
            intake["gathering_id"],
            intake["recording_id"],
            intake["completed_recording_version"],
            intake["promotion_ready_version"],
            intake["request_fingerprint"],
            intake["output_descriptor_id"],
            intake["artifact_validation_evidence_id"],
            intake["validation_evidence_outcome"],
            intake["descriptor_resolution_version"],
            intake["descriptor_resolution_policy_version"],
            source_identity,
            source_version,
            source_container,
            intake["source_capability_result"],
            accepted_source_sha256,
            accepted_source_bytes,
            accepted_source_duration_ms,
            ARTIFACT_POLICY_VERSION,
            MEDIA_POLICY_VERSION,
            registration_fingerprint,
        ),
    )
    if registration is None:
        raise RuntimeError("media_source_registration_insert_failed")

    attempt = await _fetchone(
        conn,
        f"""
        insert into app.gathering_recording_media_processing_attempts (
          media_asset_id, source_registration_id, attempt_number, output_version,
          max_attempts
        ) values (%s::uuid,%s::uuid,1,1,%s)
        returning {_ATTEMPT_RETURNING}
        """,
        (media_asset_id, registration_id, bounded_max_attempts),
    )
    if attempt is None:
        raise RuntimeError("media_initial_attempt_insert_failed")

    await _update_promotion_request_state(
        request=intake,
        target_state="receiver_accepted",
        reason_code="media_intake_accepted",
        conn=conn,
    )
    await _append_decision(
        intake_id=intake_id,
        media_asset_id=media_asset_id,
        decision_scope="intake",
        decision_stage="intake",
        decision_outcome="accepted",
        observed_version=int(intake["intake_authority_version"]),
        resulting_version=int(accepted["intake_authority_version"]),
        previous_state="intake_requested",
        resulting_state="ingesting",
        request_fingerprint=str(intake["request_fingerprint"]),
        evidence_fingerprint=registration_fingerprint,
        reason_code="media_intake_accepted",
        conn=conn,
    )
    await _append_event(
        intake_id=intake_id,
        media_asset_id=media_asset_id,
        processing_attempt_id=None,
        event_type="intake_accepted",
        reason_code="media_intake_accepted",
        conn=conn,
    )
    await _append_event(
        intake_id=intake_id,
        media_asset_id=media_asset_id,
        processing_attempt_id=str(attempt["processing_attempt_id"]),
        event_type="attempt_scheduled",
        reason_code="media_initial_attempt_scheduled",
        conn=conn,
    )
    return {
        **intake,
        **accepted,
        **media,
        **registration,
        **attempt,
        "source_registration_fingerprint": registration_fingerprint,
    }


async def load_media_source_registration(
    *,
    media_asset_id: str | None = None,
    intake_id: str | None = None,
    conn: Any,
) -> Row | None:
    if media_asset_id is None and intake_id is None:
        raise ValueError("media_asset_id_or_intake_id_required")
    predicate = (
        "registration.media_asset_id=%s::uuid"
        if media_asset_id is not None
        else "registration.intake_id=%s::uuid"
    )
    return await _fetchone(
        conn,
        """
        select registration.id::text as source_registration_id,
          registration.intake_id::text as intake_id,
          registration.media_asset_id::text as media_asset_id,
          registration.media_asset_id::text as media_id,
          registration.promotion_request_id::text as promotion_request_id,
          registration.artifact_id::text as artifact_id,
          registration.gathering_id::text as gathering_id,
          registration.recording_id::text as recording_id,
          registration.completed_recording_version,
          registration.promotion_ready_version,
          registration.output_descriptor_id::text as output_descriptor_id,
          registration.artifact_validation_evidence_id::text
            as artifact_validation_evidence_id,
          registration.descriptor_resolution_version,
          registration.descriptor_resolution_policy_version,
          registration.source_identity_fingerprint,
          registration.source_version_fingerprint,
          registration.source_container_name,
          registration.source_capability_result,
          registration.accepted_source_sha256_digest,
          registration.accepted_source_byte_count,
          registration.accepted_source_duration_ms,
          registration.source_policy_version,
          registration.processing_policy_version,
          registration.source_registration_fingerprint,
          descriptor.provider_name as protected_provider_name,
          descriptor.provider_name as provider_name,
          descriptor.provider_egress_reference as protected_provider_egress_reference,
          descriptor.provider_object_identity as protected_provider_object_identity,
          descriptor.provider_object_identity as provider_object_identity,
          descriptor.storage_namespace as protected_storage_namespace,
          descriptor.storage_object_key as protected_storage_object_key,
          descriptor.storage_object_version as protected_storage_object_version,
          descriptor.storage_namespace,
          descriptor.storage_object_key,
          descriptor.storage_object_version,
          descriptor.attempt_id::text as artifact_attempt_id,
          descriptor.segment_id::text as segment_id,
          descriptor.start_evidence_decision_id::text
            as start_evidence_decision_id,
          descriptor.terminal_evidence_decision_id::text
            as terminal_evidence_decision_id,
          descriptor.source_evidence_status,
          descriptor.size_hint_bytes,
          registration.output_descriptor_id::text as descriptor_id,
          registration.descriptor_resolution_version as resolution_version,
          registration.descriptor_resolution_policy_version
            as resolution_policy_version,
          registration.source_identity_fingerprint
            as accepted_source_identity_fingerprint,
          registration.source_version_fingerprint
            as accepted_source_version_fingerprint,
          registration.accepted_source_sha256_digest
            as accepted_sha256_digest,
          registration.accepted_source_byte_count as accepted_byte_count,
          registration.accepted_source_duration_ms as accepted_duration_ms
        from app.gathering_recording_media_source_registrations registration
        join app.recording_output_descriptors descriptor
          on descriptor.id=registration.output_descriptor_id
         and descriptor.recording_id=registration.recording_id
         and descriptor.gathering_id=registration.gathering_id
        where """
        + predicate,
        (media_asset_id or intake_id,),
    )


async def get_media_for_update(
    *,
    media_id: str | None = None,
    media_asset_id: str | None = None,
    conn: Any,
) -> Row | None:
    resolved = media_id or media_asset_id
    if resolved is None:
        raise ValueError("media_id_required")
    return await _get_media(media_asset_id=resolved, conn=conn, for_update=True)


async def record_ingest_completed(
    *,
    processing_attempt_id: str,
    claim_token: str,
    execution_kind: str,
    storage_locator: str,
    storage_version: str,
    sha256_digest: str,
    byte_count: int,
    stability_result: str = "accepted",
    integrity_result: str = "accepted",
    ingest_outcome: str = "accepted",
    evidence_fingerprint: str | None = None,
    reason_code: str = "media_ingest_completed",
    conn: Any,
) -> Row | None:
    if execution_kind not in {"copy_remux", "encode_transcode"}:
        raise ValueError("media_execution_kind_invalid")
    if (
        stability_result != "accepted"
        or integrity_result != "accepted"
        or ingest_outcome != "accepted"
    ):
        raise ValueError("media_ingest_not_accepted")
    private_locator = _bounded_private_locator(storage_locator, "storage_locator")
    private_version = _bounded_storage_version(storage_version)
    digest = _require_sha256(sha256_digest, "sha256_digest")
    size = int(byte_count)
    if size <= 0:
        raise ValueError("byte_count_must_be_positive")
    attempt = await assert_media_work_claim(
        processing_attempt_id=processing_attempt_id,
        claim_token=claim_token,
        conn=conn,
    )
    if attempt is None:
        return None
    media_asset_id = str(attempt["media_asset_id"])
    media = await _get_media(media_asset_id=media_asset_id, conn=conn, for_update=True)
    if media is None or media["media_state"] not in {"ingesting", "processing"}:
        return None
    if digest != media["accepted_source_sha256_digest"] or size != int(
        media["accepted_source_byte_count"]
    ):
        raise ValueError("media_ingest_source_integrity_mismatch")
    existing_evidence = await _fetchone(
        conn,
        """
        select id::text as ingest_evidence_id,
          evidence_fingerprint as ingest_evidence_fingerprint,
          storage_locator, storage_version, sha256_digest, byte_count,
          stability_result, integrity_result, ingest_outcome
        from app.gathering_recording_media_ingest_evidence
        where processing_attempt_id=%s::uuid
        order by evidence_sequence desc limit 1
        """,
        (processing_attempt_id,),
    )
    ingest_fingerprint = _require_sha256(
        evidence_fingerprint
        or _fingerprint(
            {
                "media_asset_id": media_asset_id,
                "source_registration_id": media["source_registration_id"],
                "processing_attempt_id": processing_attempt_id,
                "storage_locator": private_locator,
                "storage_version": private_version,
                "sha256_digest": digest,
                "byte_count": size,
                "stability_result": stability_result,
                "integrity_result": integrity_result,
                "ingest_outcome": ingest_outcome,
            }
        ),
        "ingest_evidence_fingerprint",
    )
    if existing_evidence is not None:
        if existing_evidence["ingest_evidence_fingerprint"] != ingest_fingerprint:
            raise RuntimeError("media_ingest_evidence_conflict")
        return {**media, **attempt, **existing_evidence}
    updated_attempt = await _fetchone(
        conn,
        f"""
        update app.gathering_recording_media_processing_attempts
        set execution_kind=%s, authority_version=authority_version+1,
            last_reason_code='media_ingest_completed'
        where id=%s::uuid and authority_version=%s
          and claim_token=%s::uuid and attempt_state='claimed'
          and execution_kind='undetermined'
        returning {_ATTEMPT_RETURNING}
        """,
        (
            execution_kind,
            processing_attempt_id,
            attempt["authority_version"],
            claim_token,
        ),
    )
    if updated_attempt is None:
        return None
    ingest_evidence = await _fetchone(
        conn,
        """
        insert into app.gathering_recording_media_ingest_evidence (
          media_asset_id, source_registration_id, processing_attempt_id,
          evidence_sequence, storage_locator, storage_version, sha256_digest,
          byte_count, stability_result, integrity_result, ingest_outcome,
          evidence_fingerprint, reason_code
        ) values (
          %s::uuid,%s::uuid,%s::uuid,1,%s,%s,%s,%s,%s,%s,%s,%s,%s
        ) returning id::text as ingest_evidence_id,
          evidence_fingerprint as ingest_evidence_fingerprint
        """,
        (
            media_asset_id,
            media["source_registration_id"],
            processing_attempt_id,
            private_locator,
            private_version,
            digest,
            size,
            stability_result,
            integrity_result,
            ingest_outcome,
            ingest_fingerprint,
            _safe_reason(reason_code, "media_ingest_completed"),
        ),
    )
    if ingest_evidence is None:
        raise RuntimeError("media_ingest_evidence_insert_failed")
    transitioned: Row
    if media["media_state"] == "ingesting":
        transitioned = await _transition_media(
            media=media,
            target_state="processing",
            reason_code=reason_code,
            conn=conn,
        )
        resulting_version: int | None = int(transitioned["media_authority_version"])
    else:
        transitioned = dict(media)
        resulting_version = None
    await _append_decision(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        decision_scope="media",
        decision_stage="ingest",
        decision_outcome="accepted",
        observed_version=int(media["media_authority_version"]),
        resulting_version=resulting_version,
        previous_state=str(media["media_state"]),
        resulting_state="processing",
        request_fingerprint=str(media["request_fingerprint"]),
        evidence_fingerprint=ingest_fingerprint,
        reason_code=reason_code,
        processing_attempt_id=processing_attempt_id,
        conn=conn,
    )
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        processing_attempt_id=processing_attempt_id,
        event_type="ingest_completed",
        reason_code=reason_code,
        conn=conn,
    )
    return {**media, **transitioned, **updated_attempt, **ingest_evidence}


async def claim_next_media_work(*, conn: Any) -> Row | None:
    candidate = await _fetchone(
        conn,
        f"""
        select {_ATTEMPT_RETURNING}
        from app.gathering_recording_media_processing_attempts attempt
        where attempt.attempt_state='pending'
          and (attempt.next_attempt_at is null or attempt.next_attempt_at <= now())
          and exists (
            select 1 from app.media_assets media
            where media.id=attempt.media_asset_id
              and media.purpose::text='classroom_recording_artifact'
              and media.state::text in ('ingesting','processing')
          )
        order by attempt.created_at, attempt.id
        limit 1
        for update skip locked
        """,
    )
    if candidate is None:
        return None
    claim_token = str(uuid4())
    claimed = await _fetchone(
        conn,
        f"""
        update app.gathering_recording_media_processing_attempts
        set attempt_state='claimed', authority_version=authority_version+1,
            claim_token=%s::uuid, claimed_at=now(), next_attempt_at=null,
            last_reason_code='media_processing_claimed'
        where id=%s::uuid and authority_version=%s and attempt_state='pending'
        returning {_ATTEMPT_RETURNING}
        """,
        (
            claim_token,
            candidate["processing_attempt_id"],
            candidate["authority_version"],
        ),
    )
    if claimed is None:
        return None
    media = await _get_media(media_asset_id=str(claimed["media_asset_id"]), conn=conn)
    if media is None:
        raise RuntimeError("claimed_media_lineage_missing")
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=str(claimed["media_asset_id"]),
        processing_attempt_id=str(claimed["processing_attempt_id"]),
        event_type="attempt_claimed",
        reason_code="media_processing_claimed",
        conn=conn,
    )
    return {**media, **claimed}


async def assert_media_work_claim(
    *, processing_attempt_id: str, claim_token: str, conn: Any
) -> Row | None:
    return await _fetchone(
        conn,
        f"""
        select {_ATTEMPT_RETURNING}
        from app.gathering_recording_media_processing_attempts
        where id=%s::uuid and claim_token=%s::uuid and attempt_state='claimed'
        for update
        """,
        (processing_attempt_id, claim_token),
    )


async def record_processing_started(
    *, processing_attempt_id: str, claim_token: str, conn: Any
) -> Row | None:
    """Verify the serial execution fence; claiming already records work start."""

    return await assert_media_work_claim(
        processing_attempt_id=processing_attempt_id,
        claim_token=claim_token,
        conn=conn,
    )


def _normalize_output_members(
    members: Sequence[Mapping[str, Any]],
) -> tuple[list[Row], str]:
    normalized: list[Row] = []
    kinds: list[str] = []
    for item in members:
        kind = str(item.get("member_kind") or item.get("kind") or "").strip()
        if kind not in {"entry_manifest", "media_playlist", "segment"}:
            raise ValueError("hls_member_kind_invalid")
        ordinal = int(item.get("member_ordinal", -1))
        logical_uri = _safe_logical_uri(
            item.get("logical_uri") or item.get("logical_name"),
            entry=kind == "entry_manifest",
        )
        storage_locator = _bounded_private_locator(
            item.get("storage_locator"), "storage_locator"
        )
        storage_version = _bounded_storage_version(item.get("storage_version"))
        content_type = str(item.get("content_type") or "").strip().lower()
        digest = _require_sha256(
            item.get("sha256_digest") or item.get("sha256"), "sha256_digest"
        )
        byte_count = int(item.get("byte_count", 0))
        if ordinal < 0 or byte_count <= 0:
            raise ValueError("hls_member_shape_invalid")
        normalized.append(
            {
                "member_kind": kind,
                "member_ordinal": ordinal,
                "logical_uri": logical_uri,
                "storage_locator": storage_locator,
                "storage_version": storage_version,
                "content_type": content_type,
                "sha256_digest": digest,
                "byte_count": byte_count,
            }
        )
        kinds.append(kind)
    if kinds.count("entry_manifest") != 1 or "segment" not in kinds:
        raise ValueError("hls_output_family_incomplete")
    normalized.sort(key=lambda item: (item["member_kind"], item["member_ordinal"]))
    family_fingerprint = _fingerprint(normalized)
    materialized = [
        {"member_reference": str(uuid4()), **member} for member in normalized
    ]
    return materialized, family_fingerprint


async def record_output_family_and_begin_validation(
    *,
    processing_attempt_id: str,
    claim_token: str,
    members: Sequence[Mapping[str, Any]],
    reason_code: str = "media_output_family_accepted",
    conn: Any,
) -> Row | None:
    attempt = await assert_media_work_claim(
        processing_attempt_id=processing_attempt_id,
        claim_token=claim_token,
        conn=conn,
    )
    if attempt is None:
        return None
    media = await _get_media(
        media_asset_id=str(attempt["media_asset_id"]), conn=conn, for_update=True
    )
    if media is None or media["media_state"] != "processing":
        return None
    normalized, family_fingerprint = _normalize_output_members(members)
    for item in normalized:
        await _fetchone(
            conn,
            """
            insert into app.gathering_recording_media_hls_output_members (
              id, media_asset_id, source_registration_id, processing_attempt_id,
              output_version, output_family_id, member_kind, member_ordinal,
              logical_uri, storage_locator, storage_version, content_type,
              sha256_digest, byte_count
            ) values (
              %s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s,%s,
              %s,%s,%s,%s,%s,%s
            ) returning id
            """,
            (
                item["member_reference"],
                attempt["media_asset_id"],
                attempt["source_registration_id"],
                processing_attempt_id,
                attempt["output_version"],
                attempt["output_family_id"],
                item["member_kind"],
                item["member_ordinal"],
                item["logical_uri"],
                item["storage_locator"],
                item["storage_version"],
                item["content_type"],
                item["sha256_digest"],
                item["byte_count"],
            ),
        )
    succeeded = await _fetchone(
        conn,
        f"""
        update app.gathering_recording_media_processing_attempts
        set attempt_state='succeeded', authority_version=authority_version+1,
            claim_token=null, claimed_at=null, completed_at=now(),
            output_family_fingerprint=%s,
            last_reason_code='media_output_family_accepted'
        where id=%s::uuid and authority_version=%s
          and claim_token=%s::uuid and attempt_state='claimed'
        returning {_ATTEMPT_RETURNING}
        """,
        (
            family_fingerprint,
            processing_attempt_id,
            attempt["authority_version"],
            claim_token,
        ),
    )
    if succeeded is None:
        raise RuntimeError("media_attempt_fence_lost")
    postprocessing = await _fetchone(
        conn,
        f"""
        insert into app.gathering_recording_media_postprocessing_obligations (
          media_asset_id, source_registration_id, processing_attempt_id,
          output_version, output_family_id, max_attempts
        ) values (%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s)
        returning {_POSTPROCESSING_RETURNING}
        """,
        (
            succeeded["media_asset_id"],
            succeeded["source_registration_id"],
            succeeded["processing_attempt_id"],
            succeeded["output_version"],
            succeeded["output_family_id"],
            FINAL_CHECK_CLAIMS,
        ),
    )
    if postprocessing is None:
        raise RuntimeError("media_postprocessing_obligation_insert_failed")
    transitioned = await _transition_media(
        media=media,
        target_state="validating",
        reason_code=reason_code,
        conn=conn,
    )
    await _append_decision(
        intake_id=str(media["intake_id"]),
        media_asset_id=str(media["media_asset_id"]),
        decision_scope="media",
        decision_stage="processing",
        decision_outcome="accepted",
        observed_version=int(media["media_authority_version"]),
        resulting_version=int(transitioned["media_authority_version"]),
        previous_state="processing",
        resulting_state="validating",
        request_fingerprint=str(media["request_fingerprint"]),
        evidence_fingerprint=family_fingerprint,
        reason_code=reason_code,
        processing_attempt_id=processing_attempt_id,
        conn=conn,
    )
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=str(media["media_asset_id"]),
        processing_attempt_id=processing_attempt_id,
        event_type="attempt_succeeded",
        reason_code=reason_code,
        conn=conn,
    )
    return {
        **media,
        **transitioned,
        **succeeded,
        **postprocessing,
        "output_family_fingerprint": family_fingerprint,
        "member_count": len(normalized),
    }


async def _transition_media(
    *,
    media: Mapping[str, Any],
    target_state: str,
    reason_code: str,
    conn: Any,
) -> Row:
    await _set_worker_context(conn)
    ready = target_state == "ready"
    failed = target_state == "failed"
    deleted = target_state == "deleted"
    updated = await _fetchone(
        conn,
        """
        update app.media_assets
        set state=%s::app.media_state,
            playback_object_path=case when %s then %s else null end,
            playback_format=case when %s then 'hls' else null end,
            error_message=case when %s then %s else null end,
            failure_reason=case when %s then %s else null end,
            failure_timestamp=case when %s then now() else null end,
            processing_locked_at=null, next_retry_at=null,
            recording_media_authority_version=
              recording_media_authority_version+1,
            recording_media_deleted_at=case when %s then now() else null end,
            updated_at=now()
        where id=%s::uuid and purpose::text='classroom_recording_artifact'
          and state::text=%s and recording_media_authority_version=%s
        returning id::text as media_asset_id, state::text as media_state,
          state::text as state,
          recording_media_authority_version as media_authority_version,
          recording_media_deleted_at as media_deleted_at,
          playback_object_path, playback_format
        """,
        (
            target_state,
            ready,
            _canonical_hls_path(str(media["media_asset_id"])),
            ready,
            failed,
            _safe_reason(reason_code, "media_processing_failed"),
            failed,
            _safe_reason(reason_code, "media_processing_failed"),
            failed,
            deleted,
            media["media_asset_id"],
            media["media_state"],
            media["media_authority_version"],
        ),
    )
    if updated is None:
        raise RuntimeError("media_lifecycle_version_conflict")
    return updated


async def claim_next_postprocessing(*, conn: Any) -> Row | None:
    """Fence worker-private validation/delivery work with exact ingest coordinates."""

    candidate = await _fetchone(
        conn,
        """
        select obligation.id::text as postprocessing_obligation_id,
          obligation.media_asset_id::text as media_asset_id,
          obligation.source_registration_id::text as source_registration_id,
          obligation.processing_attempt_id::text as processing_attempt_id,
          obligation.output_version,
          obligation.output_family_id::text as output_family_id,
          obligation.work_stage, obligation.work_state,
          obligation.authority_version, obligation.attempts,
          obligation.max_attempts,
          obligation.validation_evidence_id::text as validation_evidence_id,
          registration.accepted_source_sha256_digest,
          registration.accepted_source_byte_count,
          registration.accepted_source_duration_ms,
          registration.source_identity_fingerprint,
          registration.source_version_fingerprint,
          registration.source_container_name,
          registration.source_capability_result,
          ingest.id::text as accepted_ingest_evidence_id,
          ingest.storage_locator as accepted_ingest_storage_locator,
          ingest.storage_version as accepted_ingest_storage_version,
          ingest.sha256_digest as accepted_ingest_sha256_digest,
          ingest.byte_count as accepted_ingest_byte_count,
          ingest.evidence_fingerprint as accepted_ingest_evidence_fingerprint,
          intake.id::text as intake_id,
          intake.request_fingerprint,
          attempt.output_family_fingerprint,
          attempt.execution_kind
        from app.gathering_recording_media_postprocessing_obligations obligation
        join app.gathering_recording_media_processing_attempts attempt
          on attempt.id=obligation.processing_attempt_id
         and attempt.media_asset_id=obligation.media_asset_id
         and attempt.source_registration_id=obligation.source_registration_id
         and attempt.output_version=obligation.output_version
         and attempt.output_family_id=obligation.output_family_id
        join app.media_assets media on media.id=obligation.media_asset_id
        join app.gathering_recording_media_source_registrations registration
          on registration.id=obligation.source_registration_id
         and registration.media_asset_id=obligation.media_asset_id
        join app.gathering_recording_media_intakes intake
          on intake.id=registration.intake_id
         and intake.media_asset_id=obligation.media_asset_id
        join app.gathering_recording_media_ingest_evidence ingest
          on ingest.media_asset_id=obligation.media_asset_id
         and ingest.source_registration_id=obligation.source_registration_id
         and ingest.processing_attempt_id=obligation.processing_attempt_id
         and ingest.evidence_sequence=1
         and ingest.stability_result='accepted'
         and ingest.integrity_result='accepted'
         and ingest.ingest_outcome='accepted'
         and ingest.sha256_digest=registration.accepted_source_sha256_digest
         and ingest.byte_count=registration.accepted_source_byte_count
        where obligation.work_state='pending'
          and obligation.attempts < obligation.max_attempts
          and (
            obligation.next_attempt_at is null
            or obligation.next_attempt_at <= now()
          )
          and media.state::text='validating'
          and attempt.attempt_state='succeeded'
          and intake.intake_result='accepted'
          and not intake.unresolved_conflict
          and not exists (
            select 1
            from app.gathering_recording_media_processing_attempts newer
            where newer.media_asset_id=attempt.media_asset_id
              and newer.attempt_number > attempt.attempt_number
          )
          and not exists (
            select 1
            from app.gathering_recording_media_processing_attempts open_attempt
            where open_attempt.media_asset_id=attempt.media_asset_id
              and open_attempt.attempt_state in (
                'pending','claimed','reconciliation_required'
              )
          )
        order by obligation.created_at, obligation.id
        limit 1 for update of obligation skip locked
        """,
    )
    if candidate is None:
        return None
    claim_token = str(uuid4())
    claimed = await _fetchone(
        conn,
        f"""
        update app.gathering_recording_media_postprocessing_obligations
        set work_state='claimed', authority_version=authority_version+1,
            claim_token=%s::uuid, claimed_at=now(), attempts=attempts+1,
            next_attempt_at=null, last_reason_code=case
              when work_stage='validation' then 'media_validation_claimed'
              else 'media_delivery_claimed' end
        where id=%s::uuid and authority_version=%s
          and work_state='pending' and attempts < max_attempts
        returning {_POSTPROCESSING_RETURNING}
        """,
        (
            claim_token,
            candidate["postprocessing_obligation_id"],
            candidate["authority_version"],
        ),
    )
    return {**candidate, **claimed} if claimed is not None else None


async def assert_postprocessing_claim(
    *,
    processing_attempt_id: str,
    validation_claim_token: str,
    expected_stage: str,
    conn: Any,
) -> Row | None:
    if expected_stage not in {"validation", "delivery"}:
        raise ValueError("media_postprocessing_stage_invalid")
    return await _fetchone(
        conn,
        f"""
        select {_POSTPROCESSING_SELECT},
          registration.accepted_source_sha256_digest,
          registration.accepted_source_byte_count,
          registration.accepted_source_duration_ms,
          registration.source_identity_fingerprint,
          registration.source_version_fingerprint,
          registration.source_container_name,
          registration.source_capability_result,
          ingest.id::text as accepted_ingest_evidence_id,
          ingest.storage_locator as accepted_ingest_storage_locator,
          ingest.storage_version as accepted_ingest_storage_version,
          ingest.sha256_digest as accepted_ingest_sha256_digest,
          ingest.byte_count as accepted_ingest_byte_count,
          ingest.evidence_fingerprint as accepted_ingest_evidence_fingerprint,
          attempt.execution_kind,
          attempt.output_family_fingerprint
        from app.gathering_recording_media_postprocessing_obligations obligation
        join app.gathering_recording_media_source_registrations registration
          on registration.id=obligation.source_registration_id
         and registration.media_asset_id=obligation.media_asset_id
        join app.gathering_recording_media_processing_attempts attempt
          on attempt.id=obligation.processing_attempt_id
         and attempt.media_asset_id=obligation.media_asset_id
         and attempt.source_registration_id=obligation.source_registration_id
         and attempt.output_version=obligation.output_version
         and attempt.output_family_id=obligation.output_family_id
        join app.gathering_recording_media_ingest_evidence ingest
          on ingest.media_asset_id=obligation.media_asset_id
         and ingest.source_registration_id=obligation.source_registration_id
         and ingest.processing_attempt_id=obligation.processing_attempt_id
         and ingest.evidence_sequence=1
         and ingest.stability_result='accepted'
         and ingest.integrity_result='accepted'
         and ingest.ingest_outcome='accepted'
         and ingest.sha256_digest=registration.accepted_source_sha256_digest
         and ingest.byte_count=registration.accepted_source_byte_count
        join app.media_assets media on media.id=obligation.media_asset_id
        where obligation.processing_attempt_id=%s::uuid
          and obligation.claim_token=%s::uuid
          and obligation.work_stage=%s
          and obligation.work_state='claimed'
          and attempt.attempt_state='succeeded'
          and media.state::text='validating'
        for update of obligation
        """,
        (processing_attempt_id, validation_claim_token, expected_stage),
    )


def postprocessing_claims_exhausted(obligation: Mapping[str, Any]) -> bool:
    """Whether the claim that just ended was the last this stage may use.

    Validation must leave one claim for the delivery that follows it.  Without
    that, a validation accepted on the last claim leaves a delivery that is due
    and can never be claimed, and Media waits in `validating` unseen.
    """

    still_needed = 2 if obligation["work_stage"] == "validation" else 1
    return int(obligation["attempts"]) + still_needed > int(obligation["max_attempts"])


async def release_stale_postprocessing(
    *,
    stale_before: datetime,
    next_attempt_at: datetime,
    limit: int,
    conn: Any,
) -> list[Row]:
    stale = await _fetchall(
        conn,
        f"""
        select {_POSTPROCESSING_SELECT},
          registration.intake_id::text as intake_id
        from app.gathering_recording_media_postprocessing_obligations obligation
        join app.gathering_recording_media_source_registrations registration
          on registration.id=obligation.source_registration_id
         and registration.media_asset_id=obligation.media_asset_id
        where obligation.work_state='claimed'
          and obligation.claimed_at < %s
        order by obligation.claimed_at, obligation.id limit %s
        for update of obligation skip locked
        """,
        (stale_before, max(1, int(limit))),
    )
    recovered: list[Row] = []
    for obligation in stale:
        exhausted = postprocessing_claims_exhausted(obligation)
        target_state = "reconciliation_required" if exhausted else "pending"
        evidence = _fingerprint(
            {
                "postprocessing_obligation_id": obligation[
                    "postprocessing_obligation_id"
                ],
                "claim_token": obligation["validation_claim_token"],
                "stage": obligation["work_stage"],
                "claimed_at": obligation["claimed_at"],
                "stale_before": stale_before,
            }
        )
        media: Row | None = None
        if exhausted:
            media = await _get_media(
                media_asset_id=str(obligation["media_asset_id"]),
                conn=conn,
                for_update=True,
            )
            if media is None or media["media_state"] not in {
                "validating",
                "reconciliation_required",
            }:
                raise RuntimeError("media_postprocessing_stale_lifecycle_conflict")
        changed = await _fetchone(
            conn,
            f"""
            update app.gathering_recording_media_postprocessing_obligations
            set work_state=%s, authority_version=authority_version+1,
                claim_token=null, claimed_at=null,
                next_attempt_at=case when %s then null else %s end,
                last_evidence_fingerprint=%s,
                last_reason_code=case when %s
                  then 'media_postprocessing_stale_claim_exhausted'
                  else 'media_postprocessing_stale_claim_recovered' end
            where id=%s::uuid and authority_version=%s
              and claim_token=%s::uuid and work_state='claimed'
            returning {_POSTPROCESSING_RETURNING}
            """,
            (
                target_state,
                exhausted,
                next_attempt_at,
                evidence,
                exhausted,
                obligation["postprocessing_obligation_id"],
                obligation["authority_version"],
                obligation["validation_claim_token"],
            ),
        )
        if changed is None:
            continue
        transitioned: Row = {}
        if exhausted and media is not None and media["media_state"] == "validating":
            transitioned = await _transition_media(
                media=media,
                target_state="reconciliation_required",
                reason_code=str(changed["last_reason_code"]),
                conn=conn,
            )
            await _append_decision(
                intake_id=str(media["intake_id"]),
                media_asset_id=str(media["media_asset_id"]),
                decision_scope="media",
                decision_stage="reconciliation",
                decision_outcome="reconciliation_required",
                observed_version=int(media["media_authority_version"]),
                resulting_version=int(transitioned["media_authority_version"]),
                previous_state="validating",
                resulting_state="reconciliation_required",
                request_fingerprint=str(media["request_fingerprint"]),
                evidence_fingerprint=evidence,
                reason_code=str(changed["last_reason_code"]),
                processing_attempt_id=str(obligation["processing_attempt_id"]),
                conn=conn,
            )
        await _append_event(
            intake_id=str(obligation["intake_id"]),
            media_asset_id=str(obligation["media_asset_id"]),
            processing_attempt_id=str(obligation["processing_attempt_id"]),
            event_type=(
                "reconciliation_required" if exhausted else "stale_claim_recovered"
            ),
            reason_code=str(changed["last_reason_code"]),
            conn=conn,
        )
        recovered.append({**obligation, **changed, **transitioned})
    return recovered


async def schedule_postprocessing_retry(
    *,
    processing_attempt_id: str,
    validation_claim_token: str,
    expected_stage: str,
    reason_code: str,
    evidence_fingerprint: str,
    next_attempt_at: datetime,
    conn: Any,
) -> Row | None:
    """Hand one transiently interrupted final check back, unfinished.

    Nothing was accepted and nothing was refused, so Media stays `validating`
    and the same obligation, output family and accepted evidence are claimed
    again when the wait is over.
    """

    obligation = await assert_postprocessing_claim(
        processing_attempt_id=processing_attempt_id,
        validation_claim_token=validation_claim_token,
        expected_stage=expected_stage,
        conn=conn,
    )
    if obligation is None or postprocessing_claims_exhausted(obligation):
        return None
    media = await _get_media(
        media_asset_id=str(obligation["media_asset_id"]),
        conn=conn,
        for_update=True,
    )
    if media is None or media["media_state"] != "validating":
        return None
    evidence = _require_sha256(evidence_fingerprint, "evidence_fingerprint")
    reason = _safe_reason(reason_code, "media_postprocessing_retry_scheduled")
    changed = await _fetchone(
        conn,
        f"""
        update app.gathering_recording_media_postprocessing_obligations
        set work_state='pending', authority_version=authority_version+1,
            claim_token=null, claimed_at=null, next_attempt_at=%s,
            last_evidence_fingerprint=%s, last_reason_code=%s
        where id=%s::uuid and authority_version=%s
          and claim_token=%s::uuid and work_stage=%s and work_state='claimed'
        returning {_POSTPROCESSING_RETURNING}
        """,
        (
            next_attempt_at,
            evidence,
            reason,
            obligation["postprocessing_obligation_id"],
            obligation["authority_version"],
            validation_claim_token,
            expected_stage,
        ),
    )
    if changed is None:
        return None
    await _append_decision(
        intake_id=str(media["intake_id"]),
        media_asset_id=str(media["media_asset_id"]),
        decision_scope="media",
        decision_stage="retry",
        decision_outcome="retry_scheduled",
        observed_version=int(media["media_authority_version"]),
        resulting_version=None,
        previous_state="validating",
        resulting_state="validating",
        request_fingerprint=str(media["request_fingerprint"]),
        evidence_fingerprint=evidence,
        reason_code=reason,
        processing_attempt_id=processing_attempt_id,
        conn=conn,
    )
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=str(media["media_asset_id"]),
        processing_attempt_id=processing_attempt_id,
        event_type="retry_scheduled",
        reason_code=reason,
        conn=conn,
    )
    return {**media, **obligation, **changed}


async def retry_postprocessing(
    *,
    postprocessing_obligation_id: str,
    evidence_fingerprint: str,
    next_attempt_at: datetime | None,
    reason_code: str = "media_postprocessing_retry_scheduled",
    conn: Any,
) -> Row | None:
    obligation = await _fetchone(
        conn,
        f"""
        select {_POSTPROCESSING_SELECT}
        from app.gathering_recording_media_postprocessing_obligations obligation
        where obligation.id=%s::uuid
          and obligation.work_state='reconciliation_required'
          and obligation.attempts < obligation.max_attempts
        for update of obligation
        """,
        (postprocessing_obligation_id,),
    )
    if obligation is None or postprocessing_claims_exhausted(obligation):
        return None
    media = await _get_media(
        media_asset_id=str(obligation["media_asset_id"]),
        conn=conn,
        for_update=True,
    )
    if media is None or media["media_state"] != "reconciliation_required":
        return None
    evidence = _require_sha256(evidence_fingerprint, "evidence_fingerprint")
    reason = _safe_reason(reason_code, "media_postprocessing_retry_scheduled")
    changed = await _fetchone(
        conn,
        f"""
        update app.gathering_recording_media_postprocessing_obligations
        set work_state='pending', authority_version=authority_version+1,
            claim_token=null, claimed_at=null, next_attempt_at=%s,
            last_evidence_fingerprint=%s, last_reason_code=%s
        where id=%s::uuid and authority_version=%s
          and work_state='reconciliation_required' and attempts < max_attempts
        returning {_POSTPROCESSING_RETURNING}
        """,
        (
            next_attempt_at,
            evidence,
            reason,
            postprocessing_obligation_id,
            obligation["authority_version"],
        ),
    )
    if changed is None:
        return None
    transitioned = await _transition_media(
        media=media,
        target_state="validating",
        reason_code=reason,
        conn=conn,
    )
    await _append_decision(
        intake_id=str(media["intake_id"]),
        media_asset_id=str(media["media_asset_id"]),
        decision_scope="media",
        decision_stage="retry",
        decision_outcome="retry_scheduled",
        observed_version=int(media["media_authority_version"]),
        resulting_version=int(transitioned["media_authority_version"]),
        previous_state="reconciliation_required",
        resulting_state="validating",
        request_fingerprint=str(media["request_fingerprint"]),
        evidence_fingerprint=evidence,
        reason_code=reason,
        processing_attempt_id=str(obligation["processing_attempt_id"]),
        conn=conn,
    )
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=str(media["media_asset_id"]),
        processing_attempt_id=str(obligation["processing_attempt_id"]),
        event_type="retry_scheduled",
        reason_code=reason,
        conn=conn,
    )
    return {**media, **obligation, **changed, **transitioned}


async def record_validation_accepted(
    *,
    media_asset_id: str,
    processing_attempt_id: str,
    validation_claim_token: str,
    validation: Mapping[str, Any],
    reason_code: str = "media_validation_accepted",
    conn: Any,
) -> Row | None:
    postprocessing = await assert_postprocessing_claim(
        processing_attempt_id=processing_attempt_id,
        validation_claim_token=validation_claim_token,
        expected_stage="validation",
        conn=conn,
    )
    if postprocessing is None or postprocessing["media_asset_id"] != media_asset_id:
        return None
    media = await _get_media(media_asset_id=media_asset_id, conn=conn, for_update=True)
    if media is None or media["media_state"] != "validating":
        return None
    attempt = await _fetchone(
        conn,
        f"""
        select {_ATTEMPT_RETURNING}
        from app.gathering_recording_media_processing_attempts attempt
        where attempt.id=%s::uuid and attempt.media_asset_id=%s::uuid
          and attempt.attempt_state='succeeded'
          and not exists (
            select 1
            from app.gathering_recording_media_processing_attempts newer
            where newer.media_asset_id=attempt.media_asset_id
              and newer.attempt_number > attempt.attempt_number
          )
          and not exists (
            select 1
            from app.gathering_recording_media_processing_attempts open_attempt
            where open_attempt.media_asset_id=attempt.media_asset_id
              and open_attempt.attempt_state in (
                'pending','claimed','reconciliation_required'
              )
          )
        for update
        """,
        (processing_attempt_id, media_asset_id),
    )
    if attempt is None:
        return None
    counts = await _fetchone(
        conn,
        """
        select
          count(*) filter (where member_kind='entry_manifest')::int
            as entry_manifest_count,
          count(*) filter (
            where member_kind in ('entry_manifest','media_playlist')
          )::int as playlist_count,
          count(*) filter (where member_kind='segment')::int as segment_count,
          count(*)::int as verified_member_count
        from app.gathering_recording_media_hls_output_members
        where processing_attempt_id=%s::uuid and output_family_id=%s::uuid
        """,
        (processing_attempt_id, attempt["output_family_id"]),
    )
    if counts is None:
        return None
    validation_fields = (
        "output_family_result",
        "manifest_coherence_result",
        "member_integrity_result",
        "exact_profile_result",
        "timeline_result",
        "terminal_decode_result",
        "playback_representation_result",
    )
    if any(validation.get(field) != "accepted" for field in validation_fields):
        raise ValueError("media_validation_not_accepted")
    if validation.get("profile_version") != PLAYBACK_PROFILE_VERSION:
        raise ValueError("media_playback_profile_version_invalid")
    if (
        int(counts["entry_manifest_count"]) != 1
        or int(counts["playlist_count"]) < 1
        or int(counts["segment_count"]) < 1
        or int(counts["verified_member_count"])
        != int(counts["playlist_count"]) + int(counts["segment_count"])
    ):
        raise ValueError("media_output_family_incomplete")
    validation_fingerprint = _require_sha256(
        validation.get("evidence_fingerprint")
        or _fingerprint({**dict(validation), **counts}),
        "validation_evidence_fingerprint",
    )
    existing = await _fetchone(
        conn,
        """
        select id::text as validation_evidence_id, evidence_fingerprint
          as validation_evidence_fingerprint, validation_outcome
        from app.gathering_recording_media_validation_evidence
        where processing_attempt_id=%s::uuid and output_version=%s
          and output_family_id=%s::uuid and validation_outcome='accepted'
        order by evidence_sequence desc limit 1
        """,
        (
            processing_attempt_id,
            attempt["output_version"],
            attempt["output_family_id"],
        ),
    )
    if existing is not None:
        if existing["validation_evidence_fingerprint"] == validation_fingerprint:
            return {**media, **attempt, **existing}
        conflict_reason = "media_validation_evidence_conflict"
        reconciled_obligation = await _fetchone(
            conn,
            f"""
            update app.gathering_recording_media_postprocessing_obligations
            set work_state='reconciliation_required',
                authority_version=authority_version+1,
                claim_token=null, claimed_at=null,
                last_evidence_fingerprint=%s, last_reason_code=%s
            where id=%s::uuid and authority_version=%s
              and claim_token=%s::uuid and work_stage='validation'
              and work_state='claimed'
            returning {_POSTPROCESSING_RETURNING}
            """,
            (
                validation_fingerprint,
                conflict_reason,
                postprocessing["postprocessing_obligation_id"],
                postprocessing["authority_version"],
                validation_claim_token,
            ),
        )
        if reconciled_obligation is None:
            raise RuntimeError("media_postprocessing_claim_fence_lost")
        transitioned = await _transition_media(
            media=media,
            target_state="reconciliation_required",
            reason_code=conflict_reason,
            conn=conn,
        )
        conflict_fingerprint = _fingerprint(
            {
                "accepted": existing["validation_evidence_fingerprint"],
                "observed": validation_fingerprint,
                "processing_attempt_id": processing_attempt_id,
                "output_family_id": attempt["output_family_id"],
            }
        )
        await _append_decision(
            intake_id=str(media["intake_id"]),
            media_asset_id=media_asset_id,
            decision_scope="media",
            decision_stage="reconciliation",
            decision_outcome="reconciliation_required",
            observed_version=int(media["media_authority_version"]),
            resulting_version=int(transitioned["media_authority_version"]),
            previous_state="validating",
            resulting_state="reconciliation_required",
            request_fingerprint=str(media["request_fingerprint"]),
            evidence_fingerprint=conflict_fingerprint,
            reason_code=conflict_reason,
            processing_attempt_id=processing_attempt_id,
            validation_evidence_id=str(existing["validation_evidence_id"]),
            conn=conn,
        )
        await _append_event(
            intake_id=str(media["intake_id"]),
            media_asset_id=media_asset_id,
            processing_attempt_id=processing_attempt_id,
            event_type="reconciliation_required",
            reason_code=conflict_reason,
            conn=conn,
        )
        return {
            **media,
            **attempt,
            **existing,
            **reconciled_obligation,
            **transitioned,
            "validation_replay_conflict": True,
        }
    validation_row = await _fetchone(
        conn,
        """
        insert into app.gathering_recording_media_validation_evidence (
          postprocessing_obligation_id, work_claim_token,
          media_asset_id, source_registration_id, processing_attempt_id,
          output_version, output_family_id, evidence_sequence, profile_version,
          toolchain_version, output_family_result, manifest_coherence_result,
          member_integrity_result, exact_profile_result, timeline_result,
          terminal_decode_result, playback_representation_result,
          entry_manifest_count, playlist_count, segment_count,
          verified_member_count, validation_outcome, evidence_fingerprint,
          reason_code
        ) values (
          %s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,
          (select coalesce(max(evidence_sequence),0)+1
           from app.gathering_recording_media_validation_evidence
           where processing_attempt_id=%s::uuid),
          %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
          'accepted',%s,%s
        ) returning id::text as validation_evidence_id,
          evidence_fingerprint as validation_evidence_fingerprint
        """,
        (
            postprocessing["postprocessing_obligation_id"],
            validation_claim_token,
            media_asset_id,
            media["source_registration_id"],
            processing_attempt_id,
            attempt["output_version"],
            attempt["output_family_id"],
            processing_attempt_id,
            validation["profile_version"],
            validation["toolchain_version"],
            *(validation[field] for field in validation_fields),
            counts["entry_manifest_count"],
            counts["playlist_count"],
            counts["segment_count"],
            counts["verified_member_count"],
            validation_fingerprint,
            _safe_reason(reason_code, "media_validation_accepted"),
        ),
    )
    if validation_row is None:
        raise RuntimeError("media_validation_evidence_insert_failed")
    advanced = await _fetchone(
        conn,
        f"""
        update app.gathering_recording_media_postprocessing_obligations
        set work_stage='delivery', work_state='pending',
            authority_version=authority_version+1,
            claim_token=null, claimed_at=null, next_attempt_at=null,
            validation_evidence_id=%s::uuid,
            validation_evidence_outcome='accepted',
            last_evidence_fingerprint=%s,
            last_reason_code='media_delivery_pending'
        where id=%s::uuid and authority_version=%s
          and claim_token=%s::uuid and work_stage='validation'
          and work_state='claimed'
        returning {_POSTPROCESSING_RETURNING}
        """,
        (
            validation_row["validation_evidence_id"],
            validation_fingerprint,
            postprocessing["postprocessing_obligation_id"],
            postprocessing["authority_version"],
            validation_claim_token,
        ),
    )
    if advanced is None:
        raise RuntimeError("media_postprocessing_claim_fence_lost")
    await _append_decision(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        decision_scope="media",
        decision_stage="validation",
        decision_outcome="accepted",
        observed_version=int(media["media_authority_version"]),
        resulting_version=None,
        previous_state="validating",
        resulting_state="validating",
        request_fingerprint=str(media["request_fingerprint"]),
        evidence_fingerprint=validation_fingerprint,
        reason_code=reason_code,
        processing_attempt_id=processing_attempt_id,
        validation_evidence_id=str(validation_row["validation_evidence_id"]),
        conn=conn,
    )
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        processing_attempt_id=processing_attempt_id,
        event_type="validation_recorded",
        reason_code=reason_code,
        conn=conn,
    )
    return {**media, **attempt, **validation_row, **advanced}


async def record_delivery_and_mark_ready(
    *,
    media_asset_id: str,
    processing_attempt_id: str,
    validation_evidence_id: str,
    validation_claim_token: str,
    delivery: Mapping[str, Any],
    reason_code: str = "media_ready_gates_accepted",
    conn: Any,
) -> Row | None:
    postprocessing = await assert_postprocessing_claim(
        processing_attempt_id=processing_attempt_id,
        validation_claim_token=validation_claim_token,
        expected_stage="delivery",
        conn=conn,
    )
    if (
        postprocessing is None
        or postprocessing["media_asset_id"] != media_asset_id
        or postprocessing["validation_evidence_id"] != validation_evidence_id
    ):
        return None
    media = await _get_media(media_asset_id=media_asset_id, conn=conn, for_update=True)
    if media is None or media["media_state"] != "validating":
        return None
    attempt = await _fetchone(
        conn,
        f"""
        select {_ATTEMPT_RETURNING}
        from app.gathering_recording_media_processing_attempts attempt
        where attempt.id=%s::uuid and attempt.media_asset_id=%s::uuid
          and attempt.attempt_state='succeeded'
          and not exists (
            select 1
            from app.gathering_recording_media_processing_attempts newer
            where newer.media_asset_id=attempt.media_asset_id
              and newer.attempt_number > attempt.attempt_number
          )
          and not exists (
            select 1
            from app.gathering_recording_media_processing_attempts open_attempt
            where open_attempt.media_asset_id=attempt.media_asset_id
              and open_attempt.attempt_state in (
                'pending','claimed','reconciliation_required'
              )
          )
        for update
        """,
        (processing_attempt_id, media_asset_id),
    )
    validation_row = await _fetchone(
        conn,
        """
        select id::text as validation_evidence_id,
          evidence_fingerprint as validation_evidence_fingerprint
        from app.gathering_recording_media_validation_evidence
        where id=%s::uuid and media_asset_id=%s::uuid
          and source_registration_id=%s::uuid
          and processing_attempt_id=%s::uuid
          and output_version=%s and output_family_id=%s::uuid
          and validation_outcome='accepted'
        """,
        (
            validation_evidence_id,
            media_asset_id,
            media["source_registration_id"],
            processing_attempt_id,
            attempt["output_version"] if attempt else 0,
            attempt["output_family_id"] if attempt else None,
        ),
    )
    if attempt is None or validation_row is None:
        return None
    legacy_delivery_fields = (
        "resolver_result",
        "gateway_result",
        "manifest_delivery_result",
        "segment_traversal_result",
        "delivered_byte_integrity_result",
        "storage_coordinate_hidden_result",
        "source_fallback_absent_result",
    )
    if any(delivery.get(field) != "accepted" for field in legacy_delivery_fields):
        raise ValueError("media_delivery_not_accepted")
    normalized_delivery = {
        "authorization_result": delivery.get(
            "authorization_result", delivery.get("gateway_result")
        ),
        "manifest_delivery_result": delivery.get("manifest_delivery_result"),
        "segment_delivery_traversal_result": delivery.get(
            "segment_delivery_traversal_result",
            delivery.get("segment_traversal_result"),
        ),
        "family_membership_result": delivery.get(
            "family_membership_result", delivery.get("resolver_result")
        ),
        "storage_resolution_result": delivery.get(
            "storage_resolution_result", delivery.get("resolver_result")
        ),
        "byte_integrity_result": delivery.get(
            "byte_integrity_result",
            delivery.get("delivered_byte_integrity_result"),
        ),
        "storage_coordinates_hidden_result": delivery.get(
            "storage_coordinates_hidden_result",
            delivery.get("storage_coordinate_hidden_result"),
        ),
        "fail_closed_result": delivery.get("fail_closed_result", "enforced"),
        "download_readiness_applicability": delivery.get(
            "download_readiness_applicability",
            delivery.get("download_applicability", "not_required"),
        ),
        "range_readiness_applicability": delivery.get(
            "range_readiness_applicability",
            delivery.get("range_applicability", "not_required"),
        ),
    }
    exact_accepted_fields = (
        "authorization_result",
        "manifest_delivery_result",
        "segment_delivery_traversal_result",
        "family_membership_result",
        "storage_resolution_result",
        "byte_integrity_result",
        "storage_coordinates_hidden_result",
    )
    exact_persisted_fields = (
        "authorization_result",
        "family_membership_result",
        "storage_resolution_result",
        "byte_integrity_result",
        "storage_coordinates_hidden_result",
    )
    if any(normalized_delivery[field] != "accepted" for field in exact_accepted_fields):
        raise ValueError("media_delivery_exact_gate_not_accepted")
    if normalized_delivery["fail_closed_result"] != "enforced":
        raise ValueError("media_delivery_fail_closed_not_enforced")
    if (
        normalized_delivery["download_readiness_applicability"] != "not_required"
        or delivery.get("download_applicability", "not_required") != "not_required"
    ):
        raise ValueError("media_download_applicability_invalid")
    if (
        normalized_delivery["range_readiness_applicability"] != "not_required"
        or delivery.get("range_applicability", "not_required") != "not_required"
    ):
        raise ValueError("media_range_applicability_invalid")
    delivery_fingerprint = _require_sha256(
        delivery.get("evidence_fingerprint") or _fingerprint(dict(delivery)),
        "delivery_evidence_fingerprint",
    )
    delivery_row = await _fetchone(
        conn,
        """
        insert into app.gathering_recording_media_delivery_evidence (
          postprocessing_obligation_id, work_claim_token,
          media_asset_id, source_registration_id, processing_attempt_id,
          output_version, output_family_id, validation_evidence_id,
          validation_evidence_outcome, evidence_sequence,
          authorization_result, family_membership_result,
          storage_resolution_result, byte_integrity_result,
          storage_coordinates_hidden_result, fail_closed_result,
          segment_delivery_traversal_result,
          download_readiness_applicability, range_readiness_applicability,
          resolver_result,
          gateway_result, manifest_delivery_result, segment_traversal_result,
          delivered_byte_integrity_result, storage_coordinate_hidden_result,
          source_fallback_absent_result, download_applicability,
          range_applicability, delivery_outcome, evidence_fingerprint,
          reason_code
        ) values (
          %s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,
          %s::uuid,'accepted',
          (select coalesce(max(evidence_sequence),0)+1
           from app.gathering_recording_media_delivery_evidence
           where processing_attempt_id=%s::uuid),
          %s,%s,%s,%s,%s,%s,%s,'not_required','not_required',
          %s,%s,%s,%s,%s,%s,%s,'not_required','not_required',
          'accepted',%s,%s
        ) returning id::text as delivery_evidence_id,
          evidence_fingerprint as delivery_evidence_fingerprint
        """,
        (
            postprocessing["postprocessing_obligation_id"],
            validation_claim_token,
            media_asset_id,
            media["source_registration_id"],
            processing_attempt_id,
            attempt["output_version"],
            attempt["output_family_id"],
            validation_evidence_id,
            processing_attempt_id,
            *(normalized_delivery[field] for field in exact_persisted_fields),
            normalized_delivery["fail_closed_result"],
            normalized_delivery["segment_delivery_traversal_result"],
            *(delivery[field] for field in legacy_delivery_fields),
            delivery_fingerprint,
            _safe_reason(reason_code, "media_delivery_accepted"),
        ),
    )
    if delivery_row is None:
        raise RuntimeError("media_delivery_evidence_insert_failed")
    completed = await _fetchone(
        conn,
        f"""
        update app.gathering_recording_media_postprocessing_obligations
        set work_state='succeeded', authority_version=authority_version+1,
            claim_token=null, claimed_at=null, next_attempt_at=null,
            delivery_evidence_id=%s::uuid,
            delivery_evidence_outcome='accepted', completed_at=now(),
            last_evidence_fingerprint=%s,
            last_reason_code='media_delivery_accepted'
        where id=%s::uuid and authority_version=%s
          and claim_token=%s::uuid and work_stage='delivery'
          and work_state='claimed'
          and validation_evidence_id=%s::uuid
        returning {_POSTPROCESSING_RETURNING}
        """,
        (
            delivery_row["delivery_evidence_id"],
            delivery_fingerprint,
            postprocessing["postprocessing_obligation_id"],
            postprocessing["authority_version"],
            validation_claim_token,
            validation_evidence_id,
        ),
    )
    if completed is None:
        raise RuntimeError("media_postprocessing_claim_fence_lost")
    transitioned = await _transition_media(
        media=media, target_state="ready", reason_code=reason_code, conn=conn
    )
    readiness_fingerprint = _fingerprint(
        {
            "validation": validation_row["validation_evidence_fingerprint"],
            "delivery": delivery_fingerprint,
            "output_family": attempt["output_family_fingerprint"],
        }
    )
    await _append_decision(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        decision_scope="media",
        decision_stage="readiness",
        decision_outcome="ready",
        observed_version=int(media["media_authority_version"]),
        resulting_version=int(transitioned["media_authority_version"]),
        previous_state="validating",
        resulting_state="ready",
        request_fingerprint=str(media["request_fingerprint"]),
        evidence_fingerprint=readiness_fingerprint,
        reason_code=reason_code,
        processing_attempt_id=processing_attempt_id,
        validation_evidence_id=validation_evidence_id,
        delivery_evidence_id=str(delivery_row["delivery_evidence_id"]),
        conn=conn,
    )
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        processing_attempt_id=processing_attempt_id,
        event_type="delivery_recorded",
        reason_code="media_delivery_accepted",
        conn=conn,
    )
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        processing_attempt_id=processing_attempt_id,
        event_type="media_ready",
        reason_code=reason_code,
        conn=conn,
    )
    return {
        **media,
        **transitioned,
        **attempt,
        **validation_row,
        **delivery_row,
        **completed,
    }


async def record_media_failure(
    *,
    processing_attempt_id: str,
    claim_token: str | None,
    reason_code: str,
    evidence_fingerprint: str,
    conn: Any,
    failure_stage: str = "processing",
    validation_claim_token: str | None = None,
) -> Row | None:
    if failure_stage not in {"ingest", "processing", "validation", "delivery"}:
        raise ValueError("media_failure_stage_invalid")
    postprocessing: Row | None = None
    if failure_stage in {"validation", "delivery"}:
        if validation_claim_token is None or claim_token is not None:
            raise ValueError("media_postprocessing_claim_required")
        postprocessing = await assert_postprocessing_claim(
            processing_attempt_id=processing_attempt_id,
            validation_claim_token=validation_claim_token,
            expected_stage=failure_stage,
            conn=conn,
        )
        if postprocessing is None:
            return None
    if claim_token is not None:
        attempt = await assert_media_work_claim(
            processing_attempt_id=processing_attempt_id,
            claim_token=claim_token,
            conn=conn,
        )
    else:
        attempt = await _fetchone(
            conn,
            f"""
            select {_ATTEMPT_RETURNING}
            from app.gathering_recording_media_processing_attempts attempt
            where attempt.id=%s::uuid and attempt.attempt_state='succeeded'
              and not exists (
                select 1
                from app.gathering_recording_media_processing_attempts newer
                where newer.media_asset_id=attempt.media_asset_id
                  and newer.output_version > attempt.output_version
              )
            for update
            """,
            (processing_attempt_id,),
        )
    if attempt is None:
        return None
    media = await _get_media(
        media_asset_id=str(attempt["media_asset_id"]), conn=conn, for_update=True
    )
    if media is None:
        return None
    reason = _safe_reason(reason_code, "media_processing_failed")
    if claim_token is not None:
        failed_attempt = await _fetchone(
            conn,
            f"""
            update app.gathering_recording_media_processing_attempts
            set attempt_state='failed', authority_version=authority_version+1,
                claim_token=null, claimed_at=null, completed_at=now(),
                last_reason_code=%s
            where id=%s::uuid and authority_version=%s
              and claim_token=%s::uuid and attempt_state='claimed'
            returning {_ATTEMPT_RETURNING}
            """,
            (
                reason,
                processing_attempt_id,
                attempt["authority_version"],
                claim_token,
            ),
        )
        if failed_attempt is None:
            return None
    else:
        if media["media_state"] != "validating":
            return None
        failed_attempt = attempt
    failed_postprocessing: Row = {}
    if postprocessing is not None:
        changed = await _fetchone(
            conn,
            f"""
            update app.gathering_recording_media_postprocessing_obligations
            set work_state='failed', authority_version=authority_version+1,
                claim_token=null, claimed_at=null, completed_at=now(),
                last_evidence_fingerprint=%s, last_reason_code=%s
            where id=%s::uuid and authority_version=%s
              and claim_token=%s::uuid and work_stage=%s
              and work_state='claimed'
            returning {_POSTPROCESSING_RETURNING}
            """,
            (
                _require_sha256(evidence_fingerprint, "evidence_fingerprint"),
                reason,
                postprocessing["postprocessing_obligation_id"],
                postprocessing["authority_version"],
                validation_claim_token,
                failure_stage,
            ),
        )
        if changed is None:
            raise RuntimeError("media_postprocessing_claim_fence_lost")
        failed_postprocessing = changed
    transitioned = await _transition_media(
        media=media, target_state="failed", reason_code=reason, conn=conn
    )
    await _append_decision(
        intake_id=str(media["intake_id"]),
        media_asset_id=str(media["media_asset_id"]),
        decision_scope="media",
        decision_stage=failure_stage,
        decision_outcome="failed",
        observed_version=int(media["media_authority_version"]),
        resulting_version=int(transitioned["media_authority_version"]),
        previous_state=str(media["media_state"]),
        resulting_state="failed",
        request_fingerprint=str(media["request_fingerprint"]),
        evidence_fingerprint=_require_sha256(
            evidence_fingerprint, "evidence_fingerprint"
        ),
        reason_code=reason,
        processing_attempt_id=processing_attempt_id,
        conn=conn,
    )
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=str(media["media_asset_id"]),
        processing_attempt_id=processing_attempt_id,
        event_type="attempt_failed",
        reason_code=reason,
        conn=conn,
    )
    return {**media, **transitioned, **failed_attempt, **failed_postprocessing}


async def record_media_reconciliation(
    *,
    media_asset_id: str,
    reason_code: str,
    evidence_fingerprint: str,
    conn: Any,
    processing_attempt_id: str | None = None,
    claim_token: str | None = None,
    validation_claim_token: str | None = None,
) -> Row | None:
    if claim_token is not None and validation_claim_token is not None:
        raise ValueError("media_reconciliation_claim_scope_conflict")
    postprocessing: Row | None = None
    if validation_claim_token is not None:
        if processing_attempt_id is None:
            raise ValueError("media_postprocessing_attempt_required")
        postprocessing = await _fetchone(
            conn,
            f"""
            select {_POSTPROCESSING_SELECT}
            from app.gathering_recording_media_postprocessing_obligations obligation
            where obligation.processing_attempt_id=%s::uuid
              and obligation.claim_token=%s::uuid
              and obligation.work_state='claimed'
            for update of obligation
            """,
            (processing_attempt_id, validation_claim_token),
        )
        if postprocessing is None:
            return None
    media = await _get_media(media_asset_id=media_asset_id, conn=conn, for_update=True)
    if media is None or media["media_state"] in {"deleted", "reconciliation_required"}:
        return media
    attempt: Row | None = None
    if processing_attempt_id is not None:
        if claim_token is not None:
            attempt = await assert_media_work_claim(
                processing_attempt_id=processing_attempt_id,
                claim_token=claim_token,
                conn=conn,
            )
        else:
            attempt = await _fetchone(
                conn,
                f"""
                select {_ATTEMPT_RETURNING}
                from app.gathering_recording_media_processing_attempts attempt
                where attempt.id=%s::uuid
                  and attempt.media_asset_id=%s::uuid
                  and attempt.attempt_state='succeeded'
                  and not exists (
                    select 1
                    from app.gathering_recording_media_processing_attempts newer
                    where newer.media_asset_id=attempt.media_asset_id
                      and newer.output_version > attempt.output_version
                  )
                for update
                """,
                (processing_attempt_id, media_asset_id),
            )
        if attempt is None:
            return None
        if validation_claim_token is None and claim_token is None:
            active_postprocessing = await _fetchone(
                conn,
                """
                select id
                from app.gathering_recording_media_postprocessing_obligations
                where processing_attempt_id=%s::uuid
                  and work_state in (
                    'pending','claimed','reconciliation_required'
                  )
                limit 1 for update
                """,
                (processing_attempt_id,),
            )
            if active_postprocessing is not None:
                return None
        if claim_token is not None:
            reconciled_attempt = await _fetchone(
                conn,
                f"""
                update app.gathering_recording_media_processing_attempts
                set attempt_state='reconciliation_required',
                    authority_version=authority_version+1,
                    claim_token=null, claimed_at=null, last_reason_code=%s
                where id=%s::uuid and authority_version=%s
                  and claim_token=%s::uuid and attempt_state='claimed'
                returning {_ATTEMPT_RETURNING}
                """,
                (
                    _safe_reason(reason_code, "media_reconciliation_required"),
                    processing_attempt_id,
                    attempt["authority_version"],
                    claim_token,
                ),
            )
            if reconciled_attempt is None:
                return None
            attempt = reconciled_attempt
    reconciled_postprocessing: Row = {}
    if postprocessing is not None:
        changed = await _fetchone(
            conn,
            f"""
            update app.gathering_recording_media_postprocessing_obligations
            set work_state='reconciliation_required',
                authority_version=authority_version+1,
                claim_token=null, claimed_at=null, next_attempt_at=null,
                last_evidence_fingerprint=%s, last_reason_code=%s
            where id=%s::uuid and authority_version=%s
              and claim_token=%s::uuid and work_state='claimed'
            returning {_POSTPROCESSING_RETURNING}
            """,
            (
                _require_sha256(evidence_fingerprint, "evidence_fingerprint"),
                _safe_reason(reason_code, "media_reconciliation_required"),
                postprocessing["postprocessing_obligation_id"],
                postprocessing["authority_version"],
                validation_claim_token,
            ),
        )
        if changed is None:
            raise RuntimeError("media_postprocessing_claim_fence_lost")
        reconciled_postprocessing = changed
    transitioned = await _transition_media(
        media=media,
        target_state="reconciliation_required",
        reason_code=reason_code,
        conn=conn,
    )
    await _append_decision(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        decision_scope="media",
        decision_stage="reconciliation",
        decision_outcome="reconciliation_required",
        observed_version=int(media["media_authority_version"]),
        resulting_version=int(transitioned["media_authority_version"]),
        previous_state=str(media["media_state"]),
        resulting_state="reconciliation_required",
        request_fingerprint=str(media["request_fingerprint"]),
        evidence_fingerprint=_require_sha256(
            evidence_fingerprint, "evidence_fingerprint"
        ),
        reason_code=reason_code,
        processing_attempt_id=processing_attempt_id,
        conn=conn,
    )
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        processing_attempt_id=processing_attempt_id,
        event_type="reconciliation_required",
        reason_code=reason_code,
        conn=conn,
    )
    return {
        **media,
        **transitioned,
        **(attempt or {}),
        **reconciled_postprocessing,
    }


async def resolve_media_reconciliation(
    *,
    media_asset_id: str,
    evidence_fingerprint: str,
    processing_attempt_id: str | None = None,
    reason_code: str = "media_reconciliation_resolved_to_failed",
    conn: Any,
) -> Row | None:
    """Resolve owned ambiguity to a closed safe state before any retry."""

    media = await _get_media(media_asset_id=media_asset_id, conn=conn, for_update=True)
    if media is None or media["media_state"] != "reconciliation_required":
        return None
    evidence = _require_sha256(evidence_fingerprint, "evidence_fingerprint")
    reason = _safe_reason(reason_code, "media_reconciliation_resolved_to_failed")
    attempt = await _fetchone(
        conn,
        f"""
        select {_ATTEMPT_RETURNING}
        from app.gathering_recording_media_processing_attempts attempt
        where attempt.media_asset_id=%s::uuid
          and (%s::uuid is null or attempt.id=%s::uuid)
          and attempt.attempt_state in (
            'succeeded','failed','cancelled','reconciliation_required'
          )
          and not exists (
            select 1
            from app.gathering_recording_media_processing_attempts newer
            where newer.media_asset_id=attempt.media_asset_id
              and newer.attempt_number > attempt.attempt_number
          )
        order by attempt.attempt_number desc
        limit 1 for update
        """,
        (media_asset_id, processing_attempt_id, processing_attempt_id),
    )
    if processing_attempt_id is not None and attempt is None:
        return None
    resolved_attempt: Row = dict(attempt or {})
    if attempt is not None and attempt["attempt_state"] == "reconciliation_required":
        changed = await _fetchone(
            conn,
            f"""
            update app.gathering_recording_media_processing_attempts
            set attempt_state='failed', authority_version=authority_version+1,
                claim_token=null, claimed_at=null, completed_at=now(),
                last_reason_code=%s
            where id=%s::uuid and authority_version=%s
              and attempt_state='reconciliation_required'
            returning {_ATTEMPT_RETURNING}
            """,
            (reason, attempt["processing_attempt_id"], attempt["authority_version"]),
        )
        if changed is None:
            return None
        resolved_attempt = changed
    postprocessing = await _fetchone(
        conn,
        f"""
        select {_POSTPROCESSING_SELECT}
        from app.gathering_recording_media_postprocessing_obligations obligation
        where obligation.media_asset_id=%s::uuid
          and (%s::uuid is null or obligation.processing_attempt_id=%s::uuid)
          and obligation.work_state='reconciliation_required'
        order by obligation.created_at desc limit 1
        for update of obligation
        """,
        (media_asset_id, processing_attempt_id, processing_attempt_id),
    )
    resolved_postprocessing: Row = {}
    if postprocessing is not None:
        changed = await _fetchone(
            conn,
            f"""
            update app.gathering_recording_media_postprocessing_obligations
            set work_state='failed', authority_version=authority_version+1,
                claim_token=null, claimed_at=null, completed_at=now(),
                last_evidence_fingerprint=%s, last_reason_code=%s
            where id=%s::uuid and authority_version=%s
              and work_state='reconciliation_required'
            returning {_POSTPROCESSING_RETURNING}
            """,
            (
                evidence,
                reason,
                postprocessing["postprocessing_obligation_id"],
                postprocessing["authority_version"],
            ),
        )
        if changed is None:
            return None
        resolved_postprocessing = changed
    transitioned = await _transition_media(
        media=media, target_state="failed", reason_code=reason, conn=conn
    )
    attempt_id = (
        str(resolved_attempt["processing_attempt_id"]) if resolved_attempt else None
    )
    await _append_decision(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        decision_scope="media",
        decision_stage="reconciliation",
        decision_outcome="failed",
        observed_version=int(media["media_authority_version"]),
        resulting_version=int(transitioned["media_authority_version"]),
        previous_state="reconciliation_required",
        resulting_state="failed",
        request_fingerprint=str(media["request_fingerprint"]),
        evidence_fingerprint=evidence,
        reason_code=reason,
        processing_attempt_id=attempt_id,
        conn=conn,
    )
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        processing_attempt_id=attempt_id,
        event_type="reconciliation_resolved",
        reason_code=reason,
        conn=conn,
    )
    return {
        **media,
        **transitioned,
        **resolved_attempt,
        **resolved_postprocessing,
    }


async def schedule_media_retry(
    *,
    media_asset_id: str,
    previous_attempt_id: str,
    next_attempt_at: datetime | None,
    earliest_proven_safe_state: str = "processing",
    reason_code: str = "media_retry_scheduled",
    conn: Any,
) -> Row | None:
    if earliest_proven_safe_state not in {"ingesting", "processing"}:
        raise ValueError("media_retry_safe_state_invalid")
    media = await _get_media(media_asset_id=media_asset_id, conn=conn, for_update=True)
    if media is None or media["media_state"] != "failed":
        return None
    previous = await _fetchone(
        conn,
        f"""
        select {_ATTEMPT_RETURNING}
        from app.gathering_recording_media_processing_attempts
        where id=%s::uuid and media_asset_id=%s::uuid
          and attempt_state in ('failed','succeeded')
        for update
        """,
        (previous_attempt_id, media_asset_id),
    )
    if previous is None or int(previous["attempt_number"]) >= int(
        previous["max_attempts"]
    ):
        return None
    attempt = await _fetchone(
        conn,
        f"""
        insert into app.gathering_recording_media_processing_attempts (
          media_asset_id, source_registration_id, attempt_number,
          output_version, max_attempts, next_attempt_at,
          last_reason_code
        ) values (%s::uuid,%s::uuid,%s,%s,%s,%s,%s)
        returning {_ATTEMPT_RETURNING}
        """,
        (
            media_asset_id,
            previous["source_registration_id"],
            int(previous["attempt_number"]) + 1,
            int(previous["output_version"]) + 1,
            previous["max_attempts"],
            next_attempt_at,
            _safe_reason(reason_code, "media_retry_scheduled"),
        ),
    )
    if attempt is None:
        raise RuntimeError("media_retry_attempt_insert_failed")
    transitioned = await _transition_media(
        media=media,
        target_state=earliest_proven_safe_state,
        reason_code=reason_code,
        conn=conn,
    )
    retry_fingerprint = _fingerprint(
        {
            "previous_attempt_id": previous_attempt_id,
            "attempt_id": attempt["processing_attempt_id"],
            "attempt_number": attempt["attempt_number"],
            "output_version": attempt["output_version"],
        }
    )
    await _append_decision(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        decision_scope="media",
        decision_stage="retry",
        decision_outcome="retry_scheduled",
        observed_version=int(media["media_authority_version"]),
        resulting_version=int(transitioned["media_authority_version"]),
        previous_state="failed",
        resulting_state=earliest_proven_safe_state,
        request_fingerprint=str(media["request_fingerprint"]),
        evidence_fingerprint=retry_fingerprint,
        reason_code=reason_code,
        processing_attempt_id=str(attempt["processing_attempt_id"]),
        conn=conn,
    )
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        processing_attempt_id=str(attempt["processing_attempt_id"]),
        event_type="retry_scheduled",
        reason_code=reason_code,
        conn=conn,
    )
    return {**media, **transitioned, **attempt}


async def release_stale_media_work(
    *, stale_before: datetime, limit: int, conn: Any
) -> list[Row]:
    stale = await _fetchall(
        conn,
        f"""
        select {_ATTEMPT_RETURNING}
        from app.gathering_recording_media_processing_attempts
        where attempt_state='claimed' and claimed_at < %s
        order by claimed_at, id limit %s
        for update skip locked
        """,
        (stale_before, max(1, int(limit))),
    )
    recovered: list[Row] = []
    for attempt in stale:
        media = await _get_media(
            media_asset_id=str(attempt["media_asset_id"]),
            conn=conn,
            for_update=True,
        )
        if media is None:
            continue
        changed = await _fetchone(
            conn,
            f"""
            update app.gathering_recording_media_processing_attempts
            set attempt_state='reconciliation_required',
                authority_version=authority_version+1,
                claim_token=null, claimed_at=null,
                last_reason_code='media_stale_claim_reconciliation_required'
            where id=%s::uuid and authority_version=%s
              and attempt_state='claimed'
            returning {_ATTEMPT_RETURNING}
            """,
            (attempt["processing_attempt_id"], attempt["authority_version"]),
        )
        if changed is None:
            continue
        transitioned = await _transition_media(
            media=media,
            target_state="reconciliation_required",
            reason_code="media_stale_claim_reconciliation_required",
            conn=conn,
        )
        await _append_event(
            intake_id=str(media["intake_id"]),
            media_asset_id=str(media["media_asset_id"]),
            processing_attempt_id=str(attempt["processing_attempt_id"]),
            event_type="stale_claim_recovered",
            reason_code="media_stale_claim_reconciliation_required",
            conn=conn,
        )
        recovered.append({**media, **transitioned, **changed})
    return recovered


async def release_stale_promotion_intakes(
    *,
    stale_before: datetime,
    next_attempt_at: datetime,
    limit: int,
    conn: Any,
) -> list[Row]:
    stale = await _fetchall(
        conn,
        f"{_INTAKE_SELECT} "
        "where intake.intake_result='pending' "
        "and intake.claim_token is not null and intake.claimed_at < %s "
        "order by intake.claimed_at, intake.id limit %s "
        "for update of intake, request skip locked",
        (stale_before, max(1, int(limit))),
    )
    recovered: list[Row] = []
    for intake in stale:
        exhausted = int(intake["attempts"]) >= int(intake["max_attempts"])
        if exhausted:
            changed = await _require_intake_reconciliation_locked(
                intake=intake,
                reason_code="media_intake_stale_claim_exhausted",
                evidence_fingerprint=_fingerprint(
                    {
                        "intake_id": intake["intake_id"],
                        "attempts": intake["attempts"],
                        "max_attempts": intake["max_attempts"],
                    }
                ),
                conn=conn,
            )
        else:
            changed = await _fetchone(
                conn,
                """
                update app.gathering_recording_media_intakes
                set authority_version=authority_version+1,
                    claim_token=null, claimed_at=null, next_attempt_at=%s,
                    last_reason_code='media_intake_stale_claim_recovered'
                where id=%s::uuid and authority_version=%s
                  and claim_token=%s::uuid and intake_result='pending'
                returning id::text as intake_id,
                  authority_version as intake_authority_version,
                  authority_version,
                  intake_state, intake_result, attempts, max_attempts,
                  next_attempt_at
                """,
                (
                    next_attempt_at,
                    intake["intake_id"],
                    intake["intake_authority_version"],
                    intake["claim_token"],
                ),
            )
            if changed is None:
                continue
        await _append_event(
            intake_id=str(intake["intake_id"]),
            media_asset_id=None,
            processing_attempt_id=None,
            event_type="stale_claim_recovered",
            reason_code="media_intake_stale_claim_recovered",
            conn=conn,
        )
        recovered.append({**intake, **changed})
    return recovered


async def delete_media_with_cleanup(
    *,
    media_asset_id: str,
    reason_code: str,
    evidence_fingerprint: str,
    conn: Any,
) -> Row | None:
    media = await _get_media(media_asset_id=media_asset_id, conn=conn, for_update=True)
    if media is None:
        return None
    existing_cleanup = await _fetchone(
        conn,
        """
        select id::text as cleanup_obligation_id,
          media_asset_id::text as media_asset_id,
          source_registration_id::text as source_registration_id,
          cleanup_state, authority_version,
          claim_token::text as cleanup_claim_token, attempts, max_attempts,
          next_attempt_at, completed_at
        from app.gathering_recording_media_cleanup_obligations
        where media_asset_id=%s::uuid for update
        """,
        (media_asset_id,),
    )
    if media["media_state"] == "deleted":
        return {**media, **(existing_cleanup or {})}
    deletion_basis = await _fetchone(
        conn,
        """
        select artifact.retention_disposition,
          artifact.retention_decision_id::text as retention_decision_id,
          intake.intake_result, intake.unresolved_conflict
        from app.gathering_recording_media_source_registrations registration
        join app.gathering_recording_media_intakes intake
          on intake.id=registration.intake_id
         and intake.media_asset_id=registration.media_asset_id
        join app.gathering_recording_artifacts artifact
          on artifact.id=registration.artifact_id
         and artifact.gathering_id=registration.gathering_id
         and artifact.recording_id=registration.recording_id
         and artifact.completed_recording_version=
           registration.completed_recording_version
         and artifact.promotion_ready_version=registration.promotion_ready_version
         and artifact.output_descriptor_id=registration.output_descriptor_id
         and artifact.accepted_validation_evidence_id=
           registration.artifact_validation_evidence_id
        where registration.media_asset_id=%s::uuid
        for share of registration, intake, artifact
        """,
        (media_asset_id,),
    )
    if (
        deletion_basis is None
        or deletion_basis["intake_result"] != "accepted"
        or bool(deletion_basis["unresolved_conflict"])
        or deletion_basis["retention_disposition"]
        != "retained_until_authorized_deletion"
        or deletion_basis["retention_decision_id"] is None
    ):
        return None
    open_attempt = await _fetchone(
        conn,
        """
        select id from app.gathering_recording_media_processing_attempts
        where media_asset_id=%s::uuid
          and attempt_state in ('pending','claimed','reconciliation_required')
        limit 1 for update
        """,
        (media_asset_id,),
    )
    if open_attempt is not None:
        return None
    open_postprocessing = await _fetchone(
        conn,
        """
        select id
        from app.gathering_recording_media_postprocessing_obligations
        where media_asset_id=%s::uuid
          and work_state in ('pending','claimed','reconciliation_required')
        limit 1 for update
        """,
        (media_asset_id,),
    )
    if open_postprocessing is not None:
        return None
    transitioned = await _transition_media(
        media=media, target_state="deleted", reason_code=reason_code, conn=conn
    )
    cleanup = await _fetchone(
        conn,
        """
        insert into app.gathering_recording_media_cleanup_obligations (
          media_asset_id, source_registration_id, cleanup_state,
          last_reason_code
        ) values (%s::uuid,%s::uuid,'pending',%s)
        returning id::text as cleanup_obligation_id,
          media_asset_id::text as media_asset_id,
          source_registration_id::text as source_registration_id,
          cleanup_state, authority_version,
          claim_token::text as cleanup_claim_token, attempts, max_attempts,
          next_attempt_at, completed_at
        """,
        (
            media_asset_id,
            media["source_registration_id"],
            _safe_reason(reason_code, "media_cleanup_pending"),
        ),
    )
    if cleanup is None:
        raise RuntimeError("media_cleanup_obligation_insert_failed")
    await _append_decision(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        decision_scope="media",
        decision_stage="deletion",
        decision_outcome="deleted",
        observed_version=int(media["media_authority_version"]),
        resulting_version=int(transitioned["media_authority_version"]),
        previous_state=str(media["media_state"]),
        resulting_state="deleted",
        request_fingerprint=str(media["request_fingerprint"]),
        evidence_fingerprint=_require_sha256(
            evidence_fingerprint, "evidence_fingerprint"
        ),
        reason_code=reason_code,
        conn=conn,
    )
    await _append_event(
        intake_id=str(media["intake_id"]),
        media_asset_id=media_asset_id,
        processing_attempt_id=None,
        event_type="media_deleted",
        reason_code=reason_code,
        conn=conn,
    )
    return {**media, **transitioned, **cleanup}


async def claim_next_media_cleanup(*, conn: Any) -> Row | None:
    cleanup = await _fetchone(
        conn,
        """
        select cleanup.id::text as cleanup_obligation_id,
          cleanup.media_asset_id::text as media_asset_id,
          cleanup.source_registration_id::text as source_registration_id,
          cleanup.authority_version, cleanup.attempts, cleanup.max_attempts,
          intake.id::text as intake_id
        from app.gathering_recording_media_cleanup_obligations cleanup
        join app.media_assets media on media.id=cleanup.media_asset_id
        join app.gathering_recording_media_source_registrations registration
          on registration.id=cleanup.source_registration_id
         and registration.media_asset_id=cleanup.media_asset_id
        join app.gathering_recording_media_intakes intake
          on intake.id=registration.intake_id
        where cleanup.cleanup_state='pending'
          and media.state::text='deleted'
          and cleanup.attempts < cleanup.max_attempts
          and (cleanup.next_attempt_at is null or cleanup.next_attempt_at <= now())
        order by cleanup.created_at, cleanup.id
        limit 1 for update of cleanup skip locked
        """,
    )
    if cleanup is None:
        return None
    claim_token = str(uuid4())
    claimed = await _fetchone(
        conn,
        """
        update app.gathering_recording_media_cleanup_obligations
        set cleanup_state='claimed', authority_version=authority_version+1,
            claim_token=%s::uuid, claimed_at=now(), attempts=attempts+1,
            next_attempt_at=null, last_reason_code='media_cleanup_claimed'
        where id=%s::uuid and authority_version=%s
          and cleanup_state='pending' and attempts < max_attempts
        returning id::text as cleanup_obligation_id,
          media_asset_id::text as media_asset_id,
          source_registration_id::text as source_registration_id,
          cleanup_state, authority_version,
          claim_token::text as cleanup_claim_token, attempts, max_attempts
        """,
        (
            claim_token,
            cleanup["cleanup_obligation_id"],
            cleanup["authority_version"],
        ),
    )
    return {**cleanup, **claimed} if claimed is not None else None


async def assert_media_cleanup_claim(
    *, cleanup_obligation_id: str, claim_token: str, conn: Any
) -> Row | None:
    return await _fetchone(
        conn,
        """
        select id::text as cleanup_obligation_id,
          media_asset_id::text as media_asset_id,
          source_registration_id::text as source_registration_id,
          cleanup_state, authority_version,
          claim_token::text as cleanup_claim_token, claimed_at,
          attempts, max_attempts
        from app.gathering_recording_media_cleanup_obligations
        where id=%s::uuid and claim_token=%s::uuid and cleanup_state='claimed'
        for update
        """,
        (cleanup_obligation_id, claim_token),
    )


async def retry_media_cleanup(
    *,
    cleanup_obligation_id: str,
    evidence_fingerprint: str,
    next_attempt_at: datetime | None,
    reason_code: str = "media_cleanup_retry_scheduled",
    conn: Any,
) -> Row | None:
    evidence = _require_sha256(evidence_fingerprint, "evidence_fingerprint")
    return await _fetchone(
        conn,
        """
        update app.gathering_recording_media_cleanup_obligations
        set cleanup_state='pending', authority_version=authority_version+1,
            claim_token=null, claimed_at=null, next_attempt_at=%s,
            last_evidence_fingerprint=%s, last_reason_code=%s
        where id=%s::uuid and cleanup_state='reconciliation_required'
          and attempts < max_attempts
        returning id::text as cleanup_obligation_id,
          media_asset_id::text as media_asset_id, cleanup_state,
          authority_version, attempts, max_attempts, next_attempt_at
        """,
        (
            next_attempt_at,
            evidence,
            _safe_reason(reason_code, "media_cleanup_retry_scheduled"),
            cleanup_obligation_id,
        ),
    )


async def release_stale_media_cleanup(
    *, stale_before: datetime, limit: int, conn: Any
) -> list[Row]:
    stale = await _fetchall(
        conn,
        """
        select id::text as cleanup_obligation_id,
          media_asset_id::text as media_asset_id, authority_version,
          claim_token::text as cleanup_claim_token, claimed_at, attempts
        from app.gathering_recording_media_cleanup_obligations
        where cleanup_state='claimed' and claimed_at < %s
        order by claimed_at, id limit %s
        for update skip locked
        """,
        (stale_before, max(1, int(limit))),
    )
    recovered: list[Row] = []
    for cleanup in stale:
        evidence = _fingerprint(
            {
                "cleanup_obligation_id": cleanup["cleanup_obligation_id"],
                "claim_token": cleanup["cleanup_claim_token"],
                "claimed_at": cleanup["claimed_at"],
                "stale_before": stale_before,
            }
        )
        changed = await _fetchone(
            conn,
            """
            update app.gathering_recording_media_cleanup_obligations
            set cleanup_state='reconciliation_required',
                authority_version=authority_version+1,
                claim_token=null, claimed_at=null, next_attempt_at=null,
                last_evidence_fingerprint=%s,
                last_reason_code='media_cleanup_stale_claim_recovered'
            where id=%s::uuid and authority_version=%s
              and cleanup_state='claimed' and claim_token=%s::uuid
            returning id::text as cleanup_obligation_id,
              media_asset_id::text as media_asset_id, cleanup_state,
              authority_version, attempts, max_attempts
            """,
            (
                evidence,
                cleanup["cleanup_obligation_id"],
                cleanup["authority_version"],
                cleanup["cleanup_claim_token"],
            ),
        )
        if changed is not None:
            recovered.append({**cleanup, **changed})
    return recovered


async def finish_media_cleanup(
    *,
    cleanup_obligation_id: str,
    claim_token: str,
    succeeded: bool,
    reason_code: str,
    conn: Any,
) -> Row | None:
    cleanup = await _fetchone(
        conn,
        """
        select cleanup.id::text as cleanup_obligation_id,
          cleanup.media_asset_id::text as media_asset_id,
          cleanup.source_registration_id::text as source_registration_id,
          cleanup.cleanup_state, cleanup.authority_version,
          cleanup.claim_token::text as cleanup_claim_token,
          cleanup.attempts, cleanup.max_attempts,
          intake.id::text as intake_id
        from app.gathering_recording_media_cleanup_obligations cleanup
        join app.gathering_recording_media_source_registrations registration
          on registration.id=cleanup.source_registration_id
         and registration.media_asset_id=cleanup.media_asset_id
        join app.gathering_recording_media_intakes intake
          on intake.id=registration.intake_id
        where cleanup.id=%s::uuid and cleanup.claim_token=%s::uuid
          and cleanup.cleanup_state='claimed'
        for update of cleanup
        """,
        (cleanup_obligation_id, claim_token),
    )
    if cleanup is None:
        return None
    target = "succeeded" if succeeded else "reconciliation_required"
    completion_evidence = _fingerprint(
        {
            "cleanup_obligation_id": cleanup_obligation_id,
            "attempt": cleanup["attempts"],
            "result": target,
            "reason_code": _safe_reason(reason_code, "media_cleanup_evaluated"),
        }
    )
    updated = await _fetchone(
        conn,
        """
        update app.gathering_recording_media_cleanup_obligations
        set cleanup_state=%s, authority_version=authority_version+1,
            claim_token=null, claimed_at=null, next_attempt_at=null,
            completed_at=case when %s then now() else null end,
            last_evidence_fingerprint=%s, last_reason_code=%s
        where id=%s::uuid and authority_version=%s
          and claim_token=%s::uuid and cleanup_state='claimed'
        returning id::text as cleanup_obligation_id,
          media_asset_id::text as media_asset_id, cleanup_state,
          authority_version, completed_at
        """,
        (
            target,
            succeeded,
            completion_evidence,
            _safe_reason(reason_code, "media_cleanup_evaluated"),
            cleanup_obligation_id,
            cleanup["authority_version"],
            claim_token,
        ),
    )
    if updated is None:
        return None
    if not succeeded:
        await _append_event(
            intake_id=str(cleanup["intake_id"]),
            media_asset_id=str(cleanup["media_asset_id"]),
            processing_attempt_id=None,
            event_type="reconciliation_required",
            reason_code=reason_code,
            conn=conn,
        )
    return {**cleanup, **updated}


async def load_delivery_family(
    *,
    media_id: str,
    processing_attempt_id: str,
    output_family_id: str,
    conn: Any,
) -> Row | None:
    """Load the current public family without returning private storage placement."""

    family = await _fetchone(
        conn,
        """
        select media.id::text as media_id,
          media.state::text as state,
          media.state::text as lifecycle_state,
          attempt.id::text as processing_attempt_id,
          attempt.output_family_id::text as output_family_id,
          attempt.output_version,
          attempt.output_family_fingerprint,
          validation.policy_version,
          validation.profile_version,
          validation.profile_version as playback_profile,
          validation.id::text as validation_evidence_id,
          delivery.id::text as delivery_evidence_id,
          case
            when media.state::text='validating' then
              not exists (
                select 1
                from app.gathering_recording_media_processing_attempts newer
                where newer.media_asset_id=media.id
                  and newer.output_version > attempt.output_version
              )
              and not exists (
                select 1
                from app.gathering_recording_media_processing_attempts open_attempt
                where open_attempt.media_asset_id=media.id
                  and open_attempt.attempt_state in (
                    'pending','claimed','reconciliation_required'
                  )
              )
            when media.state::text='ready' then exists (
              select 1 from app.gathering_recording_media_decisions decision
              where decision.media_asset_id=media.id
                and decision.processing_attempt_id=attempt.id
                and decision.validation_evidence_id=validation.id
                and decision.delivery_evidence_id=delivery.id
                and decision.decision_stage='readiness'
                and decision.decision_outcome='ready'
            ) and not exists (
              select 1
              from app.gathering_recording_media_processing_attempts newer
              where newer.media_asset_id=media.id
                and newer.attempt_number > attempt.attempt_number
            ) and not exists (
              select 1
              from app.gathering_recording_media_processing_attempts open_attempt
              where open_attempt.media_asset_id=media.id
                and open_attempt.attempt_state in (
                  'pending','claimed','reconciliation_required'
                )
            )
            else false
          end as is_current
        from app.media_assets media
        join app.gathering_recording_media_processing_attempts attempt
          on attempt.media_asset_id=media.id
        join app.gathering_recording_media_source_registrations registration
          on registration.id=attempt.source_registration_id
         and registration.media_asset_id=media.id
        join app.gathering_recording_media_intakes intake
          on intake.id=registration.intake_id
         and intake.media_asset_id=media.id
        join app.gathering_recording_media_validation_evidence validation
          on validation.processing_attempt_id=attempt.id
         and validation.media_asset_id=media.id
         and validation.source_registration_id=attempt.source_registration_id
         and validation.output_version=attempt.output_version
         and validation.output_family_id=attempt.output_family_id
         and validation.validation_outcome='accepted'
        left join app.gathering_recording_media_delivery_evidence delivery
          on delivery.processing_attempt_id=attempt.id
         and delivery.media_asset_id=media.id
         and delivery.source_registration_id=attempt.source_registration_id
         and delivery.output_version=attempt.output_version
         and delivery.output_family_id=attempt.output_family_id
         and delivery.validation_evidence_id=validation.id
         and delivery.delivery_outcome='accepted'
        where media.id=%s::uuid
          and media.purpose::text='classroom_recording_artifact'
          and media.state::text in ('validating','ready')
          and attempt.id=%s::uuid
          and attempt.output_family_id=%s::uuid
          and attempt.attempt_state='succeeded'
          and intake.intake_result='accepted'
          and not intake.unresolved_conflict
          and validation.profile_version='recording_replay_hls_v1'
        order by validation.evidence_sequence desc,
          delivery.evidence_sequence desc
        limit 1
        """,
        (media_id, processing_attempt_id, output_family_id),
    )
    if family is None or not family["is_current"]:
        return None
    members = await _fetchall(
        conn,
        """
        select id::text as member_reference,
          member_kind as kind, member_kind, logical_uri, content_type,
          byte_count, sha256_digest, sha256_digest as sha256
        from app.gathering_recording_media_hls_output_members
        where media_asset_id=%s::uuid
          and processing_attempt_id=%s::uuid
          and output_family_id=%s::uuid
        order by member_kind, member_ordinal
        """,
        (media_id, processing_attempt_id, output_family_id),
    )
    members = [
        {
            **member,
            "logical_uri": (
                None if member["kind"] == "entry_manifest" else member["logical_uri"]
            ),
        }
        for member in members
    ]
    entry = next(
        (member for member in members if member["kind"] == "entry_manifest"),
        None,
    )
    if entry is None:
        return None
    return {
        **family,
        "entry_member_reference": entry["member_reference"],
        "members": members,
    }


async def load_current_delivery_family_ids(
    *,
    media_id: str,
    conn: Any,
) -> Row | None:

    return await _fetchone(
        conn,
        """
        select attempt.id::text as processing_attempt_id,
          attempt.output_family_id::text as output_family_id
        from app.media_assets media
        join app.gathering_recording_media_processing_attempts attempt
          on attempt.media_asset_id=media.id
        join app.gathering_recording_media_source_registrations registration
          on registration.id=attempt.source_registration_id
         and registration.media_asset_id=media.id
        join app.gathering_recording_media_intakes intake
          on intake.id=registration.intake_id
         and intake.media_asset_id=media.id
        join app.gathering_recording_media_validation_evidence validation
          on validation.processing_attempt_id=attempt.id
         and validation.media_asset_id=media.id
         and validation.source_registration_id=attempt.source_registration_id
         and validation.output_version=attempt.output_version
         and validation.output_family_id=attempt.output_family_id
         and validation.validation_outcome='accepted'
        join app.gathering_recording_media_delivery_evidence delivery
          on delivery.processing_attempt_id=attempt.id
         and delivery.media_asset_id=media.id
         and delivery.source_registration_id=attempt.source_registration_id
         and delivery.output_version=attempt.output_version
         and delivery.output_family_id=attempt.output_family_id
         and delivery.validation_evidence_id=validation.id
         and delivery.delivery_outcome='accepted'
        where media.id=%s::uuid
          and media.purpose::text='classroom_recording_artifact'
          and media.state::text='ready'
          and attempt.attempt_state='succeeded'
          and intake.intake_result='accepted'
          and not intake.unresolved_conflict
          and validation.profile_version='recording_replay_hls_v1'
          and exists (
            select 1 from app.gathering_recording_media_decisions decision
            where decision.media_asset_id=media.id
              and decision.processing_attempt_id=attempt.id
              and decision.validation_evidence_id=validation.id
              and decision.delivery_evidence_id=delivery.id
              and decision.decision_stage='readiness'
              and decision.decision_outcome='ready'
          )
          and not exists (
            select 1
            from app.gathering_recording_media_processing_attempts newer
            where newer.media_asset_id=media.id
              and newer.attempt_number > attempt.attempt_number
          )
          and not exists (
            select 1
            from app.gathering_recording_media_processing_attempts open_attempt
            where open_attempt.media_asset_id=media.id
              and open_attempt.attempt_state in (
                'pending','claimed','reconciliation_required'
              )
          )
        order by validation.evidence_sequence desc,
          delivery.evidence_sequence desc
        limit 1
        """,
        (media_id,),
    )


async def load_delivery_member_storage(
    *,
    media_id: str,
    processing_attempt_id: str,
    output_family_id: str,
    member_reference: str,
    conn: Any,
) -> Row | None:
    family = await load_delivery_family(
        media_id=media_id,
        processing_attempt_id=processing_attempt_id,
        output_family_id=output_family_id,
        conn=conn,
    )
    if family is None or not any(
        member["member_reference"] == member_reference for member in family["members"]
    ):
        return None
    storage = await _fetchone(
        conn,
        """
        select media_asset_id::text as media_id,
          processing_attempt_id::text as processing_attempt_id,
          output_family_id::text as output_family_id,
          id::text as member_reference,
          member_kind as kind, member_kind, logical_uri,
          logical_uri as logical_name, storage_locator, storage_version,
          content_type, byte_count, sha256_digest, sha256_digest as sha256
        from app.gathering_recording_media_hls_output_members
        where id=%s::uuid and media_asset_id=%s::uuid
          and processing_attempt_id=%s::uuid
          and output_family_id=%s::uuid
        """,
        (member_reference, media_id, processing_attempt_id, output_family_id),
    )
    if storage is None:
        return None
    return {**storage, "is_current": bool(family["is_current"])}
