
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable

from .. import schemas
from ..gathering_replay_entry import CANONICAL_GATHERING_REPLAY_ENTRY
from ..repositories import learner_replay_read
from .membership_access import read_current_membership_tier
from ..repositories.replay_eligible_classroom_read import (
    PostgresReplayEligibleClassroomReadRepository,
)
from . import (
    gathering_replay_eligible_classroom_projection_service as projection_service,
)

logger = logging.getLogger(__name__)

REASON_PROJECTION_DISABLED = "learner_replay_projection_disabled"
REASON_DELIVERY_DISABLED = "learner_replay_delivery_disabled"
REASON_NO_PUBLISHED_REPLAY = "learner_replay_no_published_replay"
REASON_AUDIENCE_EMPTY = "learner_replay_audience_empty"
REASON_MEDIA_NOT_READY = "learner_replay_media_not_ready"
REASON_PROJECTED = "learner_replay_projected"

# Operator-facing only, never a surface answer code: the stable warning the
# unwired seam emits so that "this deployment has no delivery wired" can never
# be mistaken for "this learner may not see this" (CG.11.6-D §4.5). The line
# that carries it names no subject, no classroom and no replay.
REASON_DELIVERY_UNWIRED = "learner_replay_delivery_unwired"

# The empty truth is not a refusal: gate row 12's distinction, held as data.
REFUSAL_REASONS = frozenset(
    {
        REASON_PROJECTION_DISABLED,
        REASON_DELIVERY_DISABLED,
        REASON_MEDIA_NOT_READY,
    }
)
EMPTY_TRUTH_REASONS = frozenset({REASON_AUDIENCE_EMPTY, REASON_NO_PUBLISHED_REPLAY})


@dataclass(frozen=True, slots=True)
class LearnerReplaySurfaceAnswer:
    """The list projection plus compatibility IDs for its newest item."""

    reason_code: str
    projection: schemas.ClassroomReplayProjection
    replay_id: str | None = None
    media_asset_id: str | None = None


@dataclass(frozen=True, slots=True)
class LearnerReplayMediaDelivery:
    body: bytes
    content_type: str


_HLS_MANIFEST_CONTENT_TYPE = "application/vnd.apple.mpegurl"
_MEMBER_URI_MARKER = "media?member="


def _ride_member_tokens(
    body: bytes, *, replay_id: str, user_id: str, expires_at: datetime
) -> bytes:

    from . import hls_playback_tokens

    def mint(reference: str) -> str:
        return hls_playback_tokens.create_replay_member_token(
            replay_id=replay_id,
            user_id=user_id,
            member_reference=reference,
            expires_at=expires_at,
        )

    text = body.decode("utf-8")
    rewritten: list[str] = []
    for line in text.split("\n"):
        if _MEMBER_URI_MARKER not in line:
            rewritten.append(line)
        elif line.startswith("#"):
            rewritten.append(_ride_uri_attribute(line, mint))
        else:
            reference = line[len(_MEMBER_URI_MARKER) :]
            rewritten.append(line + "&replay_token=" + mint(reference))
    return "\n".join(rewritten).encode("utf-8")


def _ride_uri_attribute(line: str, mint: Callable[[str], str]) -> str:
    """`URI="media?member=x"` becomes `URI="media?member=x&replay_token=…"`."""

    marker = 'URI="'
    start = line.find(marker)
    if start < 0:
        return line
    value_start = start + len(marker)
    end = line.find('"', value_start)
    if end < 0:
        return line
    value = line[value_start:end]
    if not value.startswith(_MEMBER_URI_MARKER):
        return line
    reference = value[len(_MEMBER_URI_MARKER) :]
    return line[:end] + "&replay_token=" + mint(reference) + line[end:]


def _projection_enabled() -> bool:
    return bool(CANONICAL_GATHERING_REPLAY_ENTRY.projection_enabled)


def _delivery_enabled() -> bool:
    return bool(CANONICAL_GATHERING_REPLAY_ENTRY.delivery_enabled)


def _unavailable(reason_code: str) -> LearnerReplaySurfaceAnswer:
    return LearnerReplaySurfaceAnswer(
        reason_code=reason_code,
        projection=schemas.ClassroomReplayProjection(
            state="unavailable",
            visibility="visible",
            reason_code="classroom.replay.unavailable",
            items=[],
            pending_count=0,
        ),
    )


@dataclass(frozen=True, slots=True)
class _CandidateEvaluation:
    """One candidate's typed result through the single learner gate chain."""

    item: schemas.ClassroomReplayItem | None = None
    pending: bool = False
    saw_empty_audience: bool = False
    refusal_reason: str | None = None


async def _evaluate_candidate(
    *,
    candidate: dict[str, Any],
    classroom_id: str,
    learner_subject_id: str,
    display_order: int,
    mint_playback_token: bool,
    read_port: Any,
    conn: Any | None,
) -> _CandidateEvaluation:

    projected = await projection_service.compose_replay_eligible_classroom_projection(
        replay_id=str(candidate["replay_id"]), read=read_port, conn=conn
    )
    if not projected.projected:
        return _CandidateEvaluation()
    if not projected.eligible_learners:
        return _CandidateEvaluation(saw_empty_audience=True)

    if not _delivery_enabled():
        return _CandidateEvaluation(refusal_reason=REASON_DELIVERY_DISABLED)
    media = await learner_replay_read.load_replay_media(
        media_id=str(candidate["media_id"]), conn=conn
    )
    if media is None or str(media["media_state"]) != "ready":
        # Gate row 13: this candidate carries no delivery field off `ready`.
        return _CandidateEvaluation(pending=True)

    playback_token = None
    if mint_playback_token:
        # CG.11.6-D AMENDMENT VI: every returned list item receives its own
        # proof here, after the same candidate chain. Exact byte delivery is
        # not a projection read and deliberately requests no unused proof.
        from . import hls_playback_tokens

        playback_token = hls_playback_tokens.create_replay_playback_token(
            replay_id=str(candidate["replay_id"]),
            user_id=str(learner_subject_id or "").strip(),
            expires_at=hls_playback_tokens.hls_token_expires_at(),
        )

    return _CandidateEvaluation(
        item=schemas.ClassroomReplayItem(
            replay_id=candidate["replay_id"],
            recording_artifact_id=candidate["recording_artifact_id"],
            title=str(candidate["gathering_title"] or "").strip() or "Replay",
            description=None,
            display_order=display_order,
            media_asset_id=candidate["media_id"],
            media_type=str(media["media_type"]),
            playback_endpoint=f"/classrooms/{classroom_id}/replay/{candidate['replay_id']}/media",
            playback_token=playback_token,
            published_at=candidate["published_at"],
        )
    )


async def read_for_subject(
    *,
    classroom_id: str,
    learner_subject_id: str,
    conn: Any | None = None,
    projection_read: Any | None = None,
) -> LearnerReplaySurfaceAnswer:
    """One classroom, one learner, every admitted Replay, one honest answer."""

    if not _projection_enabled():
        return _unavailable(REASON_PROJECTION_DISABLED)

    candidates = await learner_replay_read.list_published_replays_for_classroom(
        classroom_id=classroom_id, conn=conn
    )
    if not candidates:
        return _unavailable(REASON_NO_PUBLISHED_REPLAY)

    read_port = projection_read or PostgresReplayEligibleClassroomReadRepository()
    saw_empty_audience = False
    pending_count = 0
    items: list[schemas.ClassroomReplayItem] = []
    for candidate in candidates:
        evaluation = await _evaluate_candidate(
            candidate=candidate,
            classroom_id=classroom_id,
            learner_subject_id=learner_subject_id,
            display_order=len(items),
            mint_playback_token=True,
            read_port=read_port,
            conn=conn,
        )
        if evaluation.refusal_reason is not None:
            return _unavailable(evaluation.refusal_reason)
        if evaluation.saw_empty_audience:
            saw_empty_audience = True
        if evaluation.pending:
            pending_count += 1
        if evaluation.item is not None:
            items.append(evaluation.item)

    if items:
        newest = items[0]
        return LearnerReplaySurfaceAnswer(
            reason_code=REASON_PROJECTED,
            projection=schemas.ClassroomReplayProjection(
                state="published",
                visibility="visible",
                reason_code="classroom.replay.published",
                items=items,
                pending_count=pending_count,
            ),
            replay_id=str(newest.replay_id),
            media_asset_id=str(newest.media_asset_id),
        )

    if pending_count > 0:
        return _unavailable(REASON_MEDIA_NOT_READY)
    if saw_empty_audience:
        return _unavailable(REASON_AUDIENCE_EMPTY)
    return _unavailable(REASON_NO_PUBLISHED_REPLAY)


_delivery_provider: (
    Callable[..., Awaitable[LearnerReplayMediaDelivery | None]] | None
) = None


def install_delivery_provider(
    provider: Callable[..., Awaitable[LearnerReplayMediaDelivery | None]],
) -> None:
    """The activation act's entry point: fills the seam, never at import."""

    global _delivery_provider
    _delivery_provider = provider


def reset_delivery_provider() -> None:
    """Returns the seam to the unwired state; the route answers `404` again."""

    global _delivery_provider
    _delivery_provider = None


def delivery_provider_installed() -> bool:
    """Readable installation state, so a test can tell the states apart
    without reading logs."""

    return _delivery_provider is not None


async def read_media_delivery_for_subject(
    *,
    classroom_id: str,
    replay_id: str,
    user_id: str | None,
    subject_role: str | None = None,
    member_reference: str | None = None,
    replay_token: str | None = None,
    conn: Any | None = None,
) -> LearnerReplayMediaDelivery | None:
    """Gate row 14: the lifted media read path, learner audience alone.

    Every refusal is None — the route answers 404 and the media path leaks
    nothing about why. The member step (CG11-6D §4.3 as §4.8 corrects it)
    rides the same read: a member reference changes which bytes come back,
    never which gate is traversed — the whole predicate chain runs once per
    member request.
    """

    from . import classroom_projection_service
    from . import hls_playback_tokens

    # CG.11.6-D AMENDMENT V §C.3: the query-parameter proof is verified below
    # the route, before delivery. A token names the subject; the whole
    # audience chain then runs for that subject exactly as it runs for a
    # bearer — the proof replaces the header, never the gate. Every refusal
    # stays None, so the route's plain 404 is unchanged, and no branch below
    # ever logs the token value (AMENDMENT IV condition 4).
    if replay_token is not None:
        # P276T: the entry manifest is opened with the replay-scoped token; every
        # member is opened with a token scoped to that member as well, minted
        # into the manifest when it was rewritten. A token for another member,
        # another Replay, another type, or past its `exp` is refused here.
        try:
            if member_reference is None:
                user_id = hls_playback_tokens.validate_replay_playback_token(
                    replay_id=str(replay_id), token=replay_token
                ).user_id
            else:
                user_id = hls_playback_tokens.validate_replay_member_token(
                    replay_id=str(replay_id),
                    member_reference=member_reference,
                    token=replay_token,
                ).user_id
        except hls_playback_tokens.HlsPlaybackTokenError:
            return None
    if not str(user_id or "").strip():
        return None

    evaluation = await classroom_projection_service.read_classroom_access(
        classroom_id,
        user_id=str(user_id or "").strip(),
        subject_role=subject_role,
        app_entry_allowed=True,
    )
    if evaluation is None or not evaluation.access.allowed:
        return None

    teacher_authority = (
        getattr(evaluation.access, "role", None) == "teacher"
        and getattr(evaluation.access, "authority_source", None)
        == "teacher_rights_course_family_ownership"
    )
    if (
        not teacher_authority
        and await read_current_membership_tier(str(user_id)) == "free"
    ):
        return None

    if not _projection_enabled():
        return None

    candidates = await learner_replay_read.list_published_replays_for_classroom(
        classroom_id=classroom_id,
        replay_id=str(replay_id),
        conn=conn,
    )
    if not candidates:
        return None

    evaluation = await _evaluate_candidate(
        candidate=candidates[0],
        classroom_id=classroom_id,
        learner_subject_id=str(user_id or "").strip(),
        display_order=0,
        mint_playback_token=False,
        read_port=PostgresReplayEligibleClassroomReadRepository(),
        conn=conn,
    )
    if evaluation.item is None:
        return None

    provider = _delivery_provider
    if provider is None:
        # §4.5's distinguishable unwired state: one warning, operator-facing,
        # carrying only the stable code — no subject, no ids.
        logger.warning(REASON_DELIVERY_UNWIRED)
        return None
    delivery = await provider(
        classroom_id=str(classroom_id),
        replay_id=str(replay_id),
        media_asset_id=str(evaluation.item.media_asset_id),
        learner_subject_id=str(user_id or "").strip(),
        member_reference=member_reference,
    )
    if delivery is None:
        return delivery
    if replay_token is not None:
        if delivery.content_type == _HLS_MANIFEST_CONTENT_TYPE:
            return LearnerReplayMediaDelivery(
                body=_ride_member_tokens(
                    delivery.body,
                    replay_id=str(replay_id),
                    user_id=str(user_id or "").strip(),
                    expires_at=hls_playback_tokens.replay_member_token_expires_at(),
                ),
                content_type=delivery.content_type,
            )
        return delivery
    # Without a token the bearer path returns the provider's delivery
    # untouched — byte for byte, and the very object (AMENDMENT VI: the
    # bearer path is a guarantee, not a property; store-lagging native apps
    # depend on it).
    return delivery


__all__ = [
    "EMPTY_TRUTH_REASONS",
    "LearnerReplayMediaDelivery",
    "LearnerReplaySurfaceAnswer",
    "REASON_AUDIENCE_EMPTY",
    "REASON_DELIVERY_DISABLED",
    "REASON_DELIVERY_UNWIRED",
    "REASON_MEDIA_NOT_READY",
    "REASON_NO_PUBLISHED_REPLAY",
    "REASON_PROJECTED",
    "REASON_PROJECTION_DISABLED",
    "REFUSAL_REASONS",
    "delivery_provider_installed",
    "install_delivery_provider",
    "read_for_subject",
    "read_media_delivery_for_subject",
    "reset_delivery_provider",
]
