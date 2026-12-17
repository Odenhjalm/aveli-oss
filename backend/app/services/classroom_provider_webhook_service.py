from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import logging
from typing import Any, Mapping

from jose import JWTError, jwt

from ..config import settings
from ..db import pool
from ..repositories import provider_webhooks as provider_webhook_repo
from . import gathering_recording_provider_service


logger = logging.getLogger(__name__)

PROVIDER_NAME = "livekit"
_EGRESS_EVENT_TYPES = frozenset(
    {
        "egress_started",
        "egress_updated",
        "egress_ended",
    }
)
_ROOM_OBSERVATION_EVENT_TYPES = frozenset({"room_started", "room_finished"})
_PARTICIPANT_OBSERVATION_EVENT_TYPES = frozenset(
    {"participant_joined", "participant_left"}
)
_OBSERVATION_EVENT_TYPES = (
    _ROOM_OBSERVATION_EVENT_TYPES | _PARTICIPANT_OBSERVATION_EVENT_TYPES
)
_SUPPORTED_EVENT_TYPES = _EGRESS_EVENT_TYPES | _OBSERVATION_EVENT_TYPES
_AUTHORITY_SOURCES = (
    "provider_webhook_authority",
    "provider_evidence_substrate",
    "provider_signature_verification",
    "provider_webhook_idempotency_authority",
)


class ProviderWebhookError(RuntimeError):
    status_code: int = 400
    reason_code: str = "provider_webhook_error"


class ProviderWebhookSignatureError(ProviderWebhookError):
    status_code = 401
    reason_code = "provider_webhook_signature_invalid"


class ProviderWebhookConfigError(ProviderWebhookError):
    status_code = 503
    reason_code = "provider_webhook_config_missing"


class ProviderWebhookPayloadError(ProviderWebhookError):
    status_code = 400
    reason_code = "provider_webhook_payload_invalid"


class ProviderWebhookConflictError(ProviderWebhookError):
    status_code = 409
    reason_code = "provider_webhook_conflicting_replay"


@dataclass(frozen=True, slots=True)
class ProviderWebhookDecision:
    status: str
    queued: bool
    reason_code: str
    event_type: str | None = None
    provider_event_id: str | None = None
    webhook_event_evidence_id: str | None = None
    queue_id: str | None = None


@dataclass(frozen=True, slots=True)
class _NormalizedWebhookEvent:
    provider_event_id: str | None
    event_type: str
    created_at: int | None
    payload_hash: str
    idempotency_key: str
    event_body: Mapping[str, Any]


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _payload_hash(raw_body: bytes) -> str:
    return hashlib.sha256(raw_body).hexdigest()


def _signed_body_digest(raw_body: bytes) -> str:
    """The digest form LiveKit puts in the auth token's `sha256` claim.

    Base64 of the raw digest bytes, over the body exactly as received. Both
    halves matter: the claim is base64 (44 chars) and was previously compared
    against a hexdigest (64 chars), which can never match for any payload; and
    the body was newline-normalised before hashing, which invalidates a
    signature that covers the bytes as sent.
    """
    return base64.b64encode(hashlib.sha256(raw_body).digest()).decode("ascii")


def _signature_token(authorization_header: str | None) -> str:
    value = _normalize_text(authorization_header)
    if not value:
        raise ProviderWebhookSignatureError("provider_webhook_signature_missing")
    prefix = "Bearer "
    if value.lower().startswith(prefix.lower()):
        value = value[len(prefix) :].strip()
    if not value:
        raise ProviderWebhookSignatureError("provider_webhook_signature_missing")
    return value


def _verify_livekit_signature(
    *,
    raw_body: bytes,
    authorization_header: str | None,
) -> Mapping[str, Any]:
    api_key = _normalize_text(settings.livekit_api_key)
    api_secret = _normalize_text(settings.livekit_api_secret)
    if not api_key or not api_secret:
        raise ProviderWebhookConfigError("provider_webhook_config_missing")

    token = _signature_token(authorization_header)
    try:
        claims = jwt.decode(
            token,
            api_secret,
            algorithms=["HS256"],
            issuer=api_key,
            options={"verify_aud": False},
        )
    except JWTError as exc:
        raise ProviderWebhookSignatureError(
            "provider_webhook_signature_invalid"
        ) from exc

    body_hash_claim = _normalize_text(claims.get("sha256"))
    expected_hash = _signed_body_digest(raw_body)
    if not body_hash_claim:
        raise ProviderWebhookSignatureError("provider_webhook_signature_missing_hash")
    if not hmac.compare_digest(body_hash_claim, expected_hash):
        raise ProviderWebhookSignatureError("provider_webhook_signature_hash_mismatch")
    return claims


def _parse_json_body(raw_body: bytes) -> Mapping[str, Any]:
    try:
        parsed = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderWebhookPayloadError("provider_webhook_invalid_json") from exc
    if not isinstance(parsed, Mapping):
        raise ProviderWebhookPayloadError("provider_webhook_payload_not_object")
    return parsed


def _normalized_event_type(payload: Mapping[str, Any]) -> str:
    event_type = _normalize_text(payload.get("event"))
    if not event_type:
        return "unknown"
    return event_type


def _normalized_event_id(payload: Mapping[str, Any]) -> str | None:
    event_id = _normalize_text(payload.get("id"))
    return event_id or None


def _normalized_created_at(payload: Mapping[str, Any]) -> int | None:
    created_at = payload.get("createdAt")
    if isinstance(created_at, bool):
        return None
    if isinstance(created_at, int):
        return created_at
    return None


def _normalize_event(
    *,
    raw_body: bytes,
    payload: Mapping[str, Any],
) -> _NormalizedWebhookEvent:
    event_id = _normalized_event_id(payload)
    event_type = _normalized_event_type(payload)
    payload_digest = _payload_hash(raw_body)
    if event_id:
        idempotency_key = f"livekit_event:{event_id}"
    else:
        idempotency_key = f"missing_provider_event_id:{payload_digest}"
    return _NormalizedWebhookEvent(
        provider_event_id=event_id,
        event_type=event_type,
        created_at=_normalized_created_at(payload),
        payload_hash=payload_digest,
        idempotency_key=idempotency_key,
        event_body=payload,
    )


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _normalized_room_observation(
    *,
    event_type: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    room = _mapping(payload.get("room"))
    room_name = _normalize_text(room.get("name"))
    if not room_name:
        raise ProviderWebhookPayloadError("provider_webhook_room_name_missing")

    observation: dict[str, Any] = {
        "provider_room_name": room_name,
        "provider_room_sid": _normalize_text(room.get("sid")) or None,
    }
    if event_type in _PARTICIPANT_OBSERVATION_EVENT_TYPES:
        participant = _mapping(payload.get("participant"))
        participant_identity = _normalize_text(participant.get("identity"))
        if not participant_identity:
            raise ProviderWebhookPayloadError(
                "provider_webhook_participant_identity_missing"
            )
        observation["participant_identity"] = participant_identity
        observation["participant_sid"] = (
            _normalize_text(participant.get("sid")) or None
        )
    return observation


def _safe_metadata(
    *,
    normalized: _NormalizedWebhookEvent,
    signature_status: str,
    acceptance_status: str,
    replay_status: str,
    reason_code: str,
    queued: bool,
    observation: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "normalized_observation": dict(observation) if observation else None,
        "normalized_observation_persisted": observation is not None,
        "provider_name": PROVIDER_NAME,
        "provider_event_id": normalized.provider_event_id,
        "event_type": normalized.event_type,
        "provider_created_at": normalized.created_at,
        "payload_hash": normalized.payload_hash,
        "signature_status": signature_status,
        "acceptance_status": acceptance_status,
        "replay_status": replay_status,
        "reason_code": reason_code,
        "queued": queued,
        "authority_sources": list(_AUTHORITY_SOURCES),
        "raw_payload_persisted": False,
        "raw_payload_logged": False,
        "provider_secret_persisted": False,
        "provider_secret_logged": False,
        "product_truth_mutation": False,
        "live_projection_mutation": False,
        "classroom_mutation": False,
        "replay_mutation": False,
        "attendance_mutation": False,
        "presence_mutation": False,
        "notification_mutation": False,
        "conversation_mutation": False,
        "worker_processing": False,
    }


def _emit_provider_webhook_event(
    *,
    event_type: str,
    result: str,
    provider_event_type: str | None = None,
    provider_event_id: str | None = None,
    acceptance_status: str | None = None,
    replay_status: str | None = None,
    queued: bool = False,
    reason_code: str | None = None,
) -> None:
    provider_event_id_hash = (
        hashlib.sha256(provider_event_id.encode("utf-8")).hexdigest()
        if provider_event_id
        else None
    )
    logger.info(
        "classroom_provider_webhook_%s",
        event_type,
        extra={
            "classroom_provider_webhook": {
                "event_type": event_type,
                "result": result,
                "provider_name": PROVIDER_NAME,
                "provider_event_type": provider_event_type,
                "provider_event_id_hash": provider_event_id_hash,
                "provider_event_id_logged": False,
                "acceptance_status": acceptance_status,
                "replay_status": replay_status,
                "queued": queued,
                "reason_code": reason_code,
                "raw_payload_logged": False,
                "provider_secret_logged": False,
                "product_truth_mutation": False,
                "live_projection_mutation": False,
                "classroom_mutation": False,
                "replay_mutation": False,
                "attendance_mutation": False,
                "presence_mutation": False,
                "notification_mutation": False,
                "conversation_mutation": False,
                "worker_processing": False,
            }
        },
    )


async def _record_webhook_evidence(
    *,
    normalized: _NormalizedWebhookEvent,
    identity_status: str,
    acceptance_status: str,
    replay_status: str,
    reason_code: str,
    queue: bool,
    observation: Mapping[str, Any] | None = None,
) -> ProviderWebhookDecision:
    metadata = _safe_metadata(
        normalized=normalized,
        signature_status="verified",
        acceptance_status=acceptance_status,
        replay_status=replay_status,
        reason_code=reason_code,
        queued=queue,
        observation=observation,
    )
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            identity = await provider_webhook_repo.get_webhook_identity_for_update(
                provider_name=PROVIDER_NAME,
                idempotency_key=normalized.idempotency_key,
                conn=conn,
            )
            is_new_identity = identity is None
            if identity is None:
                identity = await provider_webhook_repo.insert_webhook_identity(
                    provider_name=PROVIDER_NAME,
                    idempotency_key=normalized.idempotency_key,
                    provider_event_id=normalized.provider_event_id,
                    first_payload_hash=normalized.payload_hash,
                    identity_status=identity_status,
                    conn=conn,
                )
                is_new_identity = bool(identity.get("inserted", True))
            if not is_new_identity:
                first_hash = _normalize_text(identity.get("first_payload_hash"))
                if first_hash and first_hash != normalized.payload_hash:
                    identity_status = "conflicting_replay"
                    acceptance_status = "conflicting_replay"
                    replay_status = "conflicting_replay"
                    reason_code = "provider_webhook_conflicting_replay"
                    queue = False
                    metadata = _safe_metadata(
                        normalized=normalized,
                        signature_status="verified",
                        acceptance_status=acceptance_status,
                        replay_status=replay_status,
                        reason_code=reason_code,
                        queued=False,
                        observation=observation,
                    )
                elif acceptance_status == "accepted":
                    identity_status = "duplicate"
                    acceptance_status = "duplicate"
                    replay_status = "duplicate"
                    reason_code = "provider_webhook_duplicate"
                    queue = False
                    metadata = _safe_metadata(
                        normalized=normalized,
                        signature_status="verified",
                        acceptance_status=acceptance_status,
                        replay_status=replay_status,
                        reason_code=reason_code,
                        queued=False,
                        observation=observation,
                    )
                identity = await provider_webhook_repo.update_webhook_identity_status(
                    identity_id=str(identity["id"]),
                    identity_status=identity_status,
                    conn=conn,
                )
            else:
                is_new_identity = True

            evidence = await provider_webhook_repo.append_webhook_event_evidence(
                webhook_identity_id=str(identity["id"]),
                provider_name=PROVIDER_NAME,
                provider_event_id=normalized.provider_event_id,
                event_type=normalized.event_type,
                signature_status="verified",
                acceptance_status=acceptance_status,
                replay_status=replay_status,
                payload_hash=normalized.payload_hash,
                evidence_metadata=metadata,
                conn=conn,
            )
            await provider_webhook_repo.append_audit_event(
                provider_name=PROVIDER_NAME,
                audit_event_type="webhook_evidence_recorded",
                webhook_event_evidence_id=str(evidence["id"]),
                audit_metadata=metadata,
                conn=conn,
            )
            queue_id: str | None = None
            if queue and is_new_identity:
                queue_row = await provider_webhook_repo.enqueue_webhook_evidence(
                    webhook_event_evidence_id=str(evidence["id"]),
                    conn=conn,
                )
                queue_id = str(queue_row["id"])
                await provider_webhook_repo.append_audit_event(
                    provider_name=PROVIDER_NAME,
                    audit_event_type="queue_state_changed",
                    webhook_event_evidence_id=str(evidence["id"]),
                    queue_id=queue_id,
                    audit_metadata=metadata,
                    conn=conn,
                )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    queued = queue_id is not None
    if acceptance_status == "conflicting_replay":
        _emit_provider_webhook_event(
            event_type="conflicting_replay_rejected",
            result="failed_closed",
            provider_event_type=normalized.event_type,
            provider_event_id=normalized.provider_event_id,
            acceptance_status=acceptance_status,
            replay_status=replay_status,
            queued=False,
            reason_code=reason_code,
        )
        raise ProviderWebhookConflictError(reason_code)

    status = {
        "accepted": "accepted",
        "duplicate": "duplicate",
        "unsupported": "ignored",
        "failed_closed": "rejected",
        "rejected": "rejected",
    }.get(acceptance_status, acceptance_status)
    _emit_provider_webhook_event(
        event_type=(
            "event_queued"
            if queued
            else "event_recorded"
            if acceptance_status in {"accepted", "duplicate"}
            else "event_rejected"
        ),
        result=status,
        provider_event_type=normalized.event_type,
        provider_event_id=normalized.provider_event_id,
        acceptance_status=acceptance_status,
        replay_status=replay_status,
        queued=queued,
        reason_code=reason_code,
    )
    return ProviderWebhookDecision(
        status=status,
        queued=queued,
        reason_code=reason_code,
        event_type=normalized.event_type,
        provider_event_id=normalized.provider_event_id,
        webhook_event_evidence_id=str(evidence["id"]),
        queue_id=queue_id,
    )


async def ingest_livekit_webhook(
    *,
    raw_body: bytes,
    authorization_header: str | None,
) -> ProviderWebhookDecision:
    _emit_provider_webhook_event(event_type="webhook_received", result="started")
    _verify_livekit_signature(
        raw_body=raw_body,
        authorization_header=authorization_header,
    )
    _emit_provider_webhook_event(
        event_type="signature_verified",
        result="accepted",
        acceptance_status="accepted",
    )

    payload = _parse_json_body(raw_body)
    normalized = _normalize_event(raw_body=raw_body, payload=payload)
    _emit_provider_webhook_event(
        event_type="event_normalized",
        result="accepted",
        provider_event_type=normalized.event_type,
        provider_event_id=normalized.provider_event_id,
    )

    if normalized.provider_event_id is None:
        await _record_webhook_evidence(
            normalized=normalized,
            identity_status="failed_closed",
            acceptance_status="failed_closed",
            replay_status="not_replay",
            reason_code="provider_webhook_event_id_missing",
            queue=False,
        )
        raise ProviderWebhookPayloadError("provider_webhook_event_id_missing")

    if normalized.event_type not in _SUPPORTED_EVENT_TYPES:
        return await _record_webhook_evidence(
            normalized=normalized,
            identity_status="unsupported",
            acceptance_status="unsupported",
            replay_status="unsupported_event",
            reason_code="provider_webhook_event_type_unsupported",
            queue=False,
        )

    if normalized.event_type in _OBSERVATION_EVENT_TYPES:
        # Recorded, not interpreted. The evidence row is the whole effect: no
        # lifecycle write, no presence derivation, no queue row. Interpretation
        # already has a home — `_EVENT_PROFILES` in
        # `classroom_provider_evidence_interpreter_service.py:21-56` carries a
        # profile for all four types — and its worker is off by default and in
        # production (`RUN_PROVIDER_EVIDENCE_INTERPRETER_WORKER=false`,
        # `fly.toml`). Enqueueing here would grow a queue nothing drains, at a
        # go-live minute that already spends hundreds of events on the tightest
        # pool in the system. Turning that worker on belongs to the first
        # consumer, not to the ingest.
        try:
            observation = _normalized_room_observation(
                event_type=normalized.event_type,
                payload=normalized.event_body,
            )
        except ProviderWebhookPayloadError as exc:
            reason_code = str(exc) or "provider_webhook_observation_malformed"
            await _record_webhook_evidence(
                normalized=normalized,
                identity_status="failed_closed",
                acceptance_status="failed_closed",
                replay_status="not_replay",
                reason_code=reason_code,
                queue=False,
            )
            raise
        return await _record_webhook_evidence(
            normalized=normalized,
            identity_status="accepted",
            acceptance_status="accepted",
            replay_status="not_replay",
            reason_code="provider_webhook_accepted",
            queue=False,
            observation=observation,
        )

    try:
        gathering_recording_provider_service.normalize_verified_livekit_egress_event(
            event_class=normalized.event_type,
            payload=normalized.event_body,
        )
    except gathering_recording_provider_service.RecordingProviderEvidenceRejected as exc:
        reason_code = str(exc) or "recording_provider_evidence_malformed"
        await _record_webhook_evidence(
            normalized=normalized,
            identity_status="failed_closed",
            acceptance_status="failed_closed",
            replay_status="not_replay",
            reason_code=reason_code,
            queue=False,
        )
        raise ProviderWebhookPayloadError(reason_code) from exc

    receipt_decision = await _record_webhook_evidence(
        normalized=normalized,
        identity_status="accepted",
        acceptance_status="accepted",
        replay_status="not_replay",
        reason_code="provider_webhook_accepted",
        queue=False,
    )
    if receipt_decision.status not in {"accepted", "duplicate"}:
        return receipt_decision

    if not settings.recording_provider_runtime_enabled:
        return ProviderWebhookDecision(
            status=receipt_decision.status,
            queued=False,
            reason_code="recording_provider_runtime_disabled",
            event_type=normalized.event_type,
            provider_event_id=normalized.provider_event_id,
            webhook_event_evidence_id=receipt_decision.webhook_event_evidence_id,
        )

    provider_scope_hash = hashlib.sha256(
        _normalize_text(settings.livekit_api_key).encode("utf-8")
    ).hexdigest()
    recording_decision = (
        await gathering_recording_provider_service.persist_verified_livekit_recording_evidence(
            provider_scope_hash=provider_scope_hash,
            provider_event_id=normalized.provider_event_id,
            payload_hash=normalized.payload_hash,
            event_class=normalized.event_type,
            payload=normalized.event_body,
        )
    )
    return ProviderWebhookDecision(
        status=recording_decision.status,
        queued=recording_decision.queued,
        reason_code=recording_decision.reason_code,
        event_type=normalized.event_type,
        provider_event_id=normalized.provider_event_id,
        webhook_event_evidence_id=receipt_decision.webhook_event_evidence_id,
        queue_id=recording_decision.queue_id,
    )


def capture_signature_rejection(reason_code: str) -> None:
    _emit_provider_webhook_event(
        event_type="signature_rejected",
        result="failed_closed",
        reason_code=reason_code,
    )
