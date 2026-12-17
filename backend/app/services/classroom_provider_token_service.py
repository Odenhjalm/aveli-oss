from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
import hashlib
import logging
from typing import Any, Mapping, NoReturn
from uuid import UUID

from ..repositories import audience_resolutions as audience_repo
from .. import schemas
from ..db import pool
from ..repositories import classrooms as classrooms_repo
from ..repositories import courses as courses_repo
from ..repositories import provider_tokens as provider_token_repo
from . import classroom_live_projection_service, classroom_projection_service
from . import classroom_provider_room_mapping_service as room_mapping_service
from . import livekit as livekit_service
from . import livekit_tokens
from . import membership_access
from . import shared_gathering_broadcast_service


logger = logging.getLogger(__name__)

PROVIDER_NAME = "livekit"
PROVIDER_TOKEN_TTL_SECONDS = 10 * 60
_TOKEN_PERMITTED_LIVE_STATES = frozenset({"opening", "live"})
_TOKEN_PERMITTED_OVERRUN_LIVE_STATES = frozenset({"ending"})
_OVERTIME_CLOSURE_PENDING_REASON = "live_overtime_closure_pending"
# The provider room is created inside the go-live transaction, so during
# `opening` a missing mapping is the expected state of a lesson about to start.
# Anywhere else its absence is an integrity failure.
_TOKEN_TRANSIENT_ROOM_MAPPING_LIVE_STATES = frozenset({"opening"})
# A refused token carries two incompatible truths. A session that has not
# reached a token-eligible state yet self-heals within seconds and must be
# retried; a session that is over never will, and retrying it strands the
# caller behind a "please wait" that can never come true. Only genuinely
# finished sessions belong here — an overrun session is still being taught.
_TOKEN_TERMINAL_LIVE_STATES = frozenset({"ended", "cancelled"})
_TOKEN_AUTHORITY_SOURCES = (
    "app_entry_authority",
    "classroom_access_authority",
    "classroom_live_projection_authority",
    "provider_room_mapping_evidence",
    "provider_token_authority",
    "provider_configuration",
)
# `cross_classroom_live_gathering_authority_contract` :1114 — "Access ownership:
# Audience Resolution owns who is eligible." A learner's token is about the
# Gathering, so the authority that says which Gathering, and whether this
# learner is in it, is Audience Resolution as consumed by the shared broadcast
# projection — the same authority the learner's own live state is read from. A
# teacher's token is about hosting their Classroom's own lifecycle, so it stays
# on the Classroom lifecycle authority.
_LEARNER_LIVE_AUTHORITY_SOURCE = "gathering_audience_resolution_authority"
_TEACHER_LIVE_AUTHORITY_SOURCE = "classroom_live_projection_authority"
_AUDIENCE_INELIGIBLE_REASON = "gathering_audience_not_eligible"


class ProviderTokenNotFoundError(LookupError):
    pass


class ProviderTokenDeniedError(PermissionError):
    pass


class ProviderTokenUnavailableError(RuntimeError):
    pass


class ProviderTokenConfigurationError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class _TokenDecisionContext:
    classroom_id: str
    subject_id: str
    access_role: str | None
    access_authority_source: str | None
    live_state: str | None = None
    live_reason_code: str | None = None
    live_authority_source: str | None = None
    gathering_id: str | None = None
    gathering_hosting_classroom_id: str | None = None
    room_mapping_id: str | None = None
    role_claim: str | None = None


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _expires_at() -> datetime:
    return _utc_now() + timedelta(seconds=PROVIDER_TOKEN_TTL_SECONDS)


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def provider_participant_identity(subject_id: str) -> str:
    """The provider identity for a subject — one definition, publicly named.

    Every identity LiveKit ever sees is minted here. It was private while this
    service was its only reader; the room-occupancy count needs the same format
    to tell the teacher's own connection from a learner's, and a second copy of
    the f-string would be a second place to change when the format moves.
    """
    return f"aveli-subject:{subject_id}"


# The old private name, kept as an alias so nothing inside this module had to
# move in the same change that renamed it.
_provider_participant_identity = provider_participant_identity


def _is_token_eligible_live_state(
    *,
    live_state: str | None,
    live_reason_code: str | None,
) -> bool:
    """Whether the live lifecycle currently admits a provider token.

    Keyed on the D-GRACE reason code rather than on the raw state set: `ending`
    means "past the scheduled end", which on its own says nothing about whether
    the lesson is still being taught. Only the overtime-closure reason marks the
    point where the closure sweep takes ownership and no new token may follow.
    """
    if live_state in _TOKEN_PERMITTED_LIVE_STATES:
        return True
    return (
        live_state in _TOKEN_PERMITTED_OVERRUN_LIVE_STATES
        and live_reason_code != _OVERTIME_CLOSURE_PENDING_REASON
    )


def _ineligible_live_state_reason_code(
    *,
    live_state: str | None,
    live_reason_code: str | None,
) -> str:
    """The reason code for a live lifecycle that admits no token.

    Three outcomes, deliberately distinct rather than collapsed: a session that
    is over, one the closure sweep is already closing, and one that has simply
    not started yet. Only the last self-heals, so only the last may be retried.
    """
    if live_state in _TOKEN_TERMINAL_LIVE_STATES:
        return "live_lifecycle_terminal_not_token_eligible"
    if live_reason_code == _OVERTIME_CLOSURE_PENDING_REASON:
        return "live_lifecycle_closing_not_token_eligible"
    return "live_lifecycle_not_token_eligible"


async def _read_live_projection_for_role(
    *,
    classroom_id: str,
    subject_id: str,
    role_claim: str | None,
) -> schemas.ClassroomLiveProjection:
    if role_claim == "participant":
        return await (
            shared_gathering_broadcast_service.read_learner_projection_for_classroom(
                classroom_id,
                learner_subject_id=subject_id,
            )
        )
    return await classroom_live_projection_service.read_live_projection(classroom_id)


async def _gathering_host_subject_id(
    *,
    hosting_classroom_id: str,
    called_classroom: Any,
) -> str:
    """The teacher whose transport the admission gate must find in the room.

    The host is the teacher of the Classroom the Gathering is broadcast from,
    which is not necessarily the Classroom the learner arrived through. Reading
    the called Classroom's teacher would ask the wrong person's question in
    every cross-Classroom case, and would silently pass whenever the two
    Classrooms happen to share a teacher.
    """
    called_classroom_id = _normalize_text((called_classroom or {}).get("id"))
    if hosting_classroom_id and hosting_classroom_id == called_classroom_id:
        course_group_id = _normalize_text(
            (called_classroom or {}).get("course_group_id")
        )
    else:
        hosting_classroom = await classrooms_repo.get_classroom_by_id(
            hosting_classroom_id
        )
        course_group_id = _normalize_text(
            (hosting_classroom or {}).get("course_group_id")
        )
    if not course_group_id:
        return ""
    family = await courses_repo.get_course_family(course_group_id)
    return _normalize_text((family or {}).get("teacher_id"))


def _role_claim(access_role: str | None) -> str | None:
    if access_role == "teacher":
        return "host"
    if access_role == "learner":
        return "participant"
    return None


def _authority_sources(
    *,
    context: _TokenDecisionContext,
    result: str,
    failure_reason_code: str | None = None,
) -> list[str]:
    sources = list(_TOKEN_AUTHORITY_SOURCES)
    if context.access_authority_source:
        sources.append(f"classroom_access:{context.access_authority_source}")
    if context.live_authority_source:
        sources.append(f"live_authority:{context.live_authority_source}")
    if context.live_state:
        sources.append(f"live_projection:{context.live_state}")
    if context.room_mapping_id:
        sources.append("provider_room_mapping:accepted")
    if failure_reason_code:
        sources.append(f"failure:{failure_reason_code}")
    sources.append(f"result:{result}")
    return sources


def _safe_audit_metadata(
    *,
    context: _TokenDecisionContext,
    result: str,
    failure_reason_code: str | None = None,
) -> dict[str, Any]:
    return {
        "classroom_id": context.classroom_id,
        "subject_id": context.subject_id,
        "access_role": context.access_role,
        "access_authority_source": context.access_authority_source,
        "live_state": context.live_state,
        "live_reason_code": context.live_reason_code,
        "live_authority_source": context.live_authority_source,
        "gathering_id": context.gathering_id,
        "gathering_hosting_classroom_id": context.gathering_hosting_classroom_id,
        "role_claim": context.role_claim,
        "result": result,
        "failure_reason_code": failure_reason_code,
        "raw_token_persisted": False,
        "provider_secret_persisted": False,
        "provider_authority": False,
    }


def _emit_provider_token_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    subject_id: str | None = None,
    live_state: str | None = None,
    access_authority_source: str | None = None,
    room_mapping_id: str | None = None,
    failure_reason_code: str | None = None,
) -> None:
    logger.info(
        "classroom_provider_token_%s",
        event_type,
        extra={
            "classroom_provider_token": {
                "event_type": event_type,
                "result": result,
                "provider_name": PROVIDER_NAME,
                "classroom_id": classroom_id,
                "subject_id": subject_id,
                "live_state": live_state,
                "access_authority_source": access_authority_source,
                "room_mapping_id": room_mapping_id,
                "failure_reason_code": failure_reason_code,
                "raw_token_logged": False,
                "provider_secret_logged": False,
                "provider_authority": False,
                "frontend_authority": False,
                "room_creation": False,
                "webhook_mutation": False,
                "worker_mutation": False,
                "replay_mutation": False,
                "attendance_mutation": False,
                "presence_mutation": False,
            }
        },
    )


@asynccontextmanager
async def _evidence_connection(existing: Any | None):
    if existing is not None:
        yield existing
    else:
        async with pool.connection() as conn:
            yield conn


async def _record_token_evidence(
    *,
    context: _TokenDecisionContext,
    token_event_type: str,
    token_result: str,
    token_expires_at: datetime | None = None,
    token_fingerprint_hash: str | None = None,
    failure_reason_code: str | None = None,
    record_failure: bool = False,
    evidence_conn: Any | None = None,
) -> provider_token_repo.ProviderTokenEvidenceRow:
    async with _evidence_connection(evidence_conn) as conn:
        try:
            token_evidence = await provider_token_repo.append_token_evidence(
                provider_name=PROVIDER_NAME,
                classroom_id=context.classroom_id,
                subject_id=context.subject_id,
                token_event_type=token_event_type,
                token_result=token_result,
                room_mapping_id=context.room_mapping_id,
                role_claim=context.role_claim,
                token_expires_at=token_expires_at,
                token_fingerprint_hash=token_fingerprint_hash,
                authority_sources=_authority_sources(
                    context=context,
                    result=token_result,
                    failure_reason_code=failure_reason_code,
                ),
                failure_reason_code=failure_reason_code,
                conn=conn,
            )
            await provider_token_repo.append_audit_event(
                provider_name=PROVIDER_NAME,
                audit_event_type="token_evidence_recorded",
                room_mapping_id=context.room_mapping_id,
                token_evidence_id=str(token_evidence["id"]),
                audit_metadata=_safe_audit_metadata(
                    context=context,
                    result=token_result,
                    failure_reason_code=failure_reason_code,
                ),
                conn=conn,
            )
            if record_failure:
                failure = await provider_token_repo.append_failure_evidence(
                    provider_name=PROVIDER_NAME,
                    room_mapping_id=context.room_mapping_id,
                    failure_code=failure_reason_code or "provider_token_failed_closed",
                    evidence_metadata=_safe_audit_metadata(
                        context=context,
                        result=token_result,
                        failure_reason_code=failure_reason_code,
                    ),
                    conn=conn,
                )
                await provider_token_repo.append_audit_event(
                    provider_name=PROVIDER_NAME,
                    audit_event_type="failure_state_changed",
                    room_mapping_id=context.room_mapping_id,
                    failure_evidence_id=str(failure["id"]),
                    audit_metadata=_safe_audit_metadata(
                        context=context,
                        result=token_result,
                        failure_reason_code=failure_reason_code,
                    ),
                    conn=conn,
                )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    _emit_provider_token_event(
        event_type="evidence_persisted",
        result=token_result,
        classroom_id=context.classroom_id,
        subject_id=context.subject_id,
        live_state=context.live_state,
        access_authority_source=context.access_authority_source,
        room_mapping_id=context.room_mapping_id,
        failure_reason_code=failure_reason_code,
    )
    return token_evidence


async def _deny(
    *,
    context: _TokenDecisionContext,
    reason_code: str,
    failed_closed: bool = False,
    evidence_conn: Any | None = None,
) -> NoReturn:
    token_result = "failed_closed" if failed_closed else "denied"
    await _record_token_evidence(
        context=context,
        token_event_type="failed_closed" if failed_closed else "denied",
        token_result=token_result,
        failure_reason_code=reason_code,
        record_failure=failed_closed,
        evidence_conn=evidence_conn,
    )
    _emit_provider_token_event(
        event_type="eligibility_denied" if not failed_closed else "token_failed_closed",
        result=token_result,
        classroom_id=context.classroom_id,
        subject_id=context.subject_id,
        live_state=context.live_state,
        access_authority_source=context.access_authority_source,
        room_mapping_id=context.room_mapping_id,
        failure_reason_code=reason_code,
    )
    if failed_closed:
        raise ProviderTokenConfigurationError(reason_code)
    raise ProviderTokenDeniedError(reason_code)


async def issue_provider_token_for_subject(
    classroom_id: str,
    *,
    user_id: str,
    subject_role: str | None = None,
) -> schemas.ClassroomProviderTokenResponse:
    normalized_classroom_id = _normalize_text(classroom_id)
    normalized_user_id = _normalize_text(user_id)
    _emit_provider_token_event(
        event_type="token_request_evaluated",
        result="started",
        classroom_id=normalized_classroom_id,
        subject_id=normalized_user_id,
    )
    _emit_provider_token_event(
        event_type="authority_source_selected",
        result="classroom_access_authority",
        classroom_id=normalized_classroom_id,
        subject_id=normalized_user_id,
    )

    evaluation = await classroom_projection_service.read_classroom_access(
        normalized_classroom_id,
        user_id=normalized_user_id,
        subject_role=subject_role,
        app_entry_allowed=True,
    )
    if evaluation is None:
        _emit_provider_token_event(
            event_type="eligibility_denied",
            result="not_found",
            classroom_id=normalized_classroom_id,
            subject_id=normalized_user_id,
            failure_reason_code="classroom_not_found",
        )
        raise ProviderTokenNotFoundError("classroom_not_found")

    classroom_id_value = str(evaluation.classroom["id"])
    base_context = _TokenDecisionContext(
        classroom_id=classroom_id_value,
        subject_id=normalized_user_id,
        access_role=evaluation.access.role,
        access_authority_source=evaluation.access.authority_source,
        role_claim=_role_claim(evaluation.access.role),
    )
    if not evaluation.access.allowed or base_context.role_claim is None:
        await _deny(
            context=base_context,
            reason_code=evaluation.access.reason_code or "classroom_access_denied",
        )

    _emit_provider_token_event(
        event_type="eligibility_allowed",
        result="classroom_access_allowed",
        classroom_id=classroom_id_value,
        subject_id=normalized_user_id,
        access_authority_source=evaluation.access.authority_source,
    )

    live_authority_source = (
        _LEARNER_LIVE_AUTHORITY_SOURCE
        if base_context.role_claim == "participant"
        else _TEACHER_LIVE_AUTHORITY_SOURCE
    )
    live_context = _TokenDecisionContext(
        classroom_id=classroom_id_value,
        subject_id=normalized_user_id,
        access_role=evaluation.access.role,
        access_authority_source=evaluation.access.authority_source,
        live_authority_source=live_authority_source,
        role_claim=base_context.role_claim,
    )
    try:
        live_projection = await _read_live_projection_for_role(
            classroom_id=classroom_id_value,
            subject_id=normalized_user_id,
            role_claim=base_context.role_claim,
        )
    except (
        shared_gathering_broadcast_service.SharedGatheringBroadcastProjectionError
    ) as exc:
        # Audience Resolution answered with more than one Live Broadcast, which
        # `cross_classroom_live_gathering_authority_contract` :1243 says cannot
        # exist. The Gathering is therefore not established unambiguously, and
        # an unestablished Gathering issues nothing.
        await _deny(
            context=live_context,
            reason_code=str(exc) or "live_gathering_ambiguous",
            failed_closed=True,
        )
    context = _TokenDecisionContext(
        classroom_id=classroom_id_value,
        subject_id=normalized_user_id,
        access_role=evaluation.access.role,
        access_authority_source=evaluation.access.authority_source,
        live_state=live_projection.state,
        live_reason_code=live_projection.reason_code,
        live_authority_source=live_authority_source,
        gathering_id=str(live_projection.gathering_id)
        if live_projection.gathering_id
        else None,
        role_claim=base_context.role_claim,
    )
    # Two refusals that used to wear one another's clothes. Audience Resolution
    # resolving no Gathering for this learner here is not "no lesson is running
    # in this room" — it is "you are not in the audience of any Gathering
    # reachable through this Classroom", and it never self-heals by waiting.
    if context.role_claim == "participant" and live_projection.state == "unavailable":
        await _deny(context=context, reason_code=_AUDIENCE_INELIGIBLE_REASON)
    if not _is_token_eligible_live_state(
        live_state=live_projection.state,
        live_reason_code=live_projection.reason_code,
    ):
        await _deny(
            context=context,
            reason_code=_ineligible_live_state_reason_code(
                live_state=live_projection.state,
                live_reason_code=live_projection.reason_code,
            ),
        )
    if context.gathering_id is None:
        await _deny(
            context=context,
            reason_code="live_gathering_missing",
            failed_closed=True,
        )

    return await _issue_for_live_context(context, evaluation.classroom)


async def issue_registered_lesson_token(
    gathering_id: str, *, user_id: str
) -> schemas.ClassroomProviderTokenResponse:
    invitations = await audience_repo.registered_lesson_invitations(
        user_id=user_id, gathering_id=gathering_id
    )
    if not invitations:
        raise ProviderTokenNotFoundError("lesson_invitation_not_found")
    invitation = invitations[0]
    classroom_id = invitation["classroom_id"]
    projection = await classroom_live_projection_service.read_live_projection(
        classroom_id
    )
    if str(
        projection.gathering_id
    ) != gathering_id or not _is_token_eligible_live_state(
        live_state=projection.state, live_reason_code=projection.reason_code
    ):
        raise ProviderTokenUnavailableError("invited_lesson_not_live")
    context = _TokenDecisionContext(
        classroom_id=classroom_id,
        subject_id=user_id,
        access_role="learner",
        access_authority_source="registered_lesson_invitation",
        live_authority_source=_LEARNER_LIVE_AUTHORITY_SOURCE,
        live_state=projection.state,
        live_reason_code=projection.reason_code,
        gathering_id=gathering_id,
        role_claim="participant",
    )
    return await _issue_for_live_context(
        context, {"id": classroom_id, "course_group_id": invitation["course_group_id"]}
    )


async def _issue_for_live_context(
    context: _TokenDecisionContext, called_classroom: Mapping[str, Any]
) -> schemas.ClassroomProviderTokenResponse:
    classroom_id_value = context.classroom_id
    normalized_user_id = context.subject_id
    try:
        ws_url = livekit_tokens.configured_ws_url()
    except livekit_tokens.LiveKitTokenConfigError as exc:
        await _deny(
            context=context,
            reason_code=str(exc) or "provider_config_missing",
            failed_closed=True,
        )

    assert context.gathering_id is not None
    try:
        # The room is found on the Gathering, not on the Classroom the call
        # arrived through: `cross_classroom_live_gathering_authority_contract`
        # :1243 (one Gathering, one Live Broadcast) and :369 ("Provider room
        # identity is not product truth"). Exactly one room exists per
        # Gathering, so nothing is created here — only found.
        room_mapping = (
            await room_mapping_service.resolve_provider_room_mapping_for_gathering(
                gathering_id=context.gathering_id,
                provider_name=PROVIDER_NAME,
            )
        )
    except room_mapping_service.ProviderRoomMappingMissingError:
        # During `opening` the room genuinely does not exist yet — it is created
        # inside the go-live transaction. Absence there is the expected state of
        # a lesson about to start, not a server fault, so it is denied as a
        # transient the caller may retry. At `live` the room must exist, and its
        # absence is a real integrity failure that stays fail-closed.
        await _deny(
            context=context,
            reason_code="provider_room_mapping_missing",
            failed_closed=(
                context.live_state not in _TOKEN_TRANSIENT_ROOM_MAPPING_LIVE_STATES
            ),
        )
    except room_mapping_service.ProviderRoomMappingAmbiguousError:
        await _deny(
            context=context,
            reason_code="provider_room_mapping_ambiguous",
            failed_closed=True,
        )
    except room_mapping_service.ProviderRoomMappingInvalidError as exc:
        await _deny(
            context=context,
            reason_code=str(exc) or "provider_room_mapping_invalid",
            failed_closed=True,
        )
    mapped_context = _TokenDecisionContext(
        classroom_id=context.classroom_id,
        subject_id=context.subject_id,
        access_role=context.access_role,
        access_authority_source=context.access_authority_source,
        live_state=context.live_state,
        live_reason_code=context.live_reason_code,
        live_authority_source=context.live_authority_source,
        gathering_id=context.gathering_id,
        gathering_hosting_classroom_id=room_mapping.classroom_id,
        room_mapping_id=room_mapping.id,
        role_claim=context.role_claim,
    )

    provider_room = _normalize_text(room_mapping.provider_room_for_token)
    if not provider_room:
        await _deny(
            context=mapped_context,
            reason_code="provider_room_identity_missing",
            failed_closed=True,
        )

    if mapped_context.role_claim == "participant":
        teacher_id = await _gathering_host_subject_id(
            hosting_classroom_id=room_mapping.classroom_id,
            called_classroom=called_classroom,
        )
        if not teacher_id:
            await _deny(
                context=mapped_context,
                reason_code="live_gathering_host_unresolved",
                failed_closed=True,
            )
        try:
            identities = await livekit_service.list_participant_identities(
                provider_room,
            )
        except livekit_service.LiveKitRESTError as exc:
            await _deny(
                context=mapped_context,
                reason_code=str(exc) or "provider_config_missing",
                failed_closed=True,
            )
        if _provider_participant_identity(teacher_id) not in identities:
            _emit_provider_token_event(
                event_type="admission_ordering_evaluated",
                result="teacher_transport_not_connected",
                classroom_id=mapped_context.classroom_id,
                subject_id=mapped_context.subject_id,
                live_state=mapped_context.live_state,
                access_authority_source=mapped_context.access_authority_source,
                room_mapping_id=mapped_context.room_mapping_id,
            )
            await _deny(
                context=mapped_context,
                reason_code="live_lifecycle_not_token_eligible",
            )
        _emit_provider_token_event(
            event_type="admission_ordering_evaluated",
            result="teacher_transport_connected",
            classroom_id=mapped_context.classroom_id,
            subject_id=mapped_context.subject_id,
            live_state=mapped_context.live_state,
            access_authority_source=mapped_context.access_authority_source,
            room_mapping_id=mapped_context.room_mapping_id,
        )

    # Enforce the one-time live lesson limit here for both states.
    tier_contribution_unreadable = False
    if (
        mapped_context.role_claim == "participant"
        and mapped_context.access_authority_source != "registered_lesson_invitation"
        and mapped_context.live_state in {"live", "ending"}
    ):
        try:
            tier = await membership_access.read_current_membership_tier(normalized_user_id)
        except membership_access.MembershipTierReadError as exc:
            tier = exc.row_tier
            tier_contribution_unreadable = True
    else:
        tier = None
    if tier == "free":
        # Entering an already-owned classroom uses the ordinary classroom URL.
        # Honor the same per-lesson invitation as the email, including when
        # the recipient has already consumed their ordinary free lesson.
        invitations = await audience_repo.registered_lesson_invitations(
            user_id=normalized_user_id, gathering_id=mapped_context.gathering_id
        )
        if any(row["classroom_id"] == classroom_id_value for row in invitations):
            mapped_context = replace(
                mapped_context, access_authority_source="registered_lesson_invitation"
            )
            tier = None
    if tier == "free":
        async with provider_token_repo.live_lesson_admission_lock(normalized_user_id) as conn:
            consumed = await provider_token_repo.read_consumed_live_gatherings(
                subject_id=normalized_user_id, conn=conn
            )
            if consumed and mapped_context.gathering_id not in consumed:
                if tier_contribution_unreadable:
                    await _deny(
                        context=mapped_context,
                        reason_code="membership_tier_unavailable",
                        failed_closed=True,
                        evidence_conn=conn,
                    )
                await _deny(
                    context=mapped_context,
                    reason_code="free_live_lesson_upgrade_required",
                    evidence_conn=conn,
                )
            return await _mint_and_record_token(
                classroom_id_value=classroom_id_value,
                normalized_user_id=normalized_user_id,
                mapped_context=mapped_context,
                ws_url=ws_url,
                provider_room=provider_room,
                evidence_conn=conn,
            )

    return await _mint_and_record_token(
        classroom_id_value=classroom_id_value,
        normalized_user_id=normalized_user_id,
        mapped_context=mapped_context,
        ws_url=ws_url,
        provider_room=provider_room,
    )


async def _mint_and_record_token(
    *,
    classroom_id_value: str,
    normalized_user_id: str,
    mapped_context: _TokenDecisionContext,
    ws_url: str,
    provider_room: str,
    evidence_conn: Any | None = None,
) -> schemas.ClassroomProviderTokenResponse:
    expires_at = _expires_at()
    try:
        token = livekit_tokens.build_token(
            seminar_id=UUID(classroom_id_value),
            session_id=None,
            user_id=UUID(normalized_user_id),
            identity=_provider_participant_identity(normalized_user_id),
            display_name=None,
            avatar_url=None,
            role="host" if mapped_context.role_claim == "host" else "participant",
            room_name=provider_room,
            can_create_room=False,
            can_publish=mapped_context.role_claim == "host",
            can_publish_data=False,
            can_subscribe=True,
            ttl_minutes=PROVIDER_TOKEN_TTL_SECONDS // 60,
            extra_metadata=None,
        )
    except (
        livekit_tokens.LiveKitTokenConfigError,
        livekit_tokens.LiveKitTokenBuildError,
    ) as exc:
        await _deny(
            context=mapped_context,
            reason_code=str(exc) or "provider_token_build_failed",
            failed_closed=True,
            evidence_conn=evidence_conn,
        )

    token_fingerprint_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    await _record_token_evidence(
        context=mapped_context,
        token_event_type="issued",
        token_result="allowed",
        token_expires_at=expires_at,
        token_fingerprint_hash=token_fingerprint_hash,
        evidence_conn=evidence_conn,
    )
    _emit_provider_token_event(
        event_type="token_issued",
        result="allowed",
        classroom_id=classroom_id_value,
        subject_id=normalized_user_id,
        live_state=mapped_context.live_state,
        access_authority_source=mapped_context.access_authority_source,
        room_mapping_id=mapped_context.room_mapping_id,
    )
    return schemas.ClassroomProviderTokenResponse(
        provider=PROVIDER_NAME,
        token=token,
        ws_url=ws_url,
        expires_at=expires_at,
        role=mapped_context.role_claim,
    )
