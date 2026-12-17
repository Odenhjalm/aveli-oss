from __future__ import annotations

from dataclasses import dataclass
import logging
import time

from .. import schemas
from . import classroom_provider_room_mapping_service as room_mapping_service
from . import livekit as livekit_service


def _provider_participant_identity(subject_id: str) -> str:
    from .classroom_provider_token_service import provider_participant_identity

    return provider_participant_identity(subject_id)


logger = logging.getLogger(__name__)

# The session is live in both: `ending` is a live room past its scheduled
# window, and a teacher running over still wants to see who is with her.
_LIVE_STATES = frozenset({"live", "ending"})

# The provider is asked at most once per room per window, however often this
# read path is hit. The teacher surface refreshes every 15 s while live, so a
# ten second window gives every refresh a fresh answer while collapsing bursts —
# a second device, or an action-triggered reload landing in the same breath.
OCCUPANCY_TTL_SECONDS = 10.0

# Process-local and deliberately not shared. It holds a number the provider
# already published to everyone in the room, it is rebuilt in one request after
# a restart, and giving it a real cache would add an authority this fact does
# not deserve. Two app machines mean at most two asks per window instead of one.
_cache: dict[str, "_CachedIdentities"] = {}


@dataclass(frozen=True, slots=True)
class _CachedIdentities:
    read_at: float
    identities: tuple[str, ...]


def _now() -> float:
    return time.monotonic()


def reset_cache_for_tests() -> None:
    _cache.clear()


def _absent() -> schemas.ClassroomRoomOccupancyProjection:
    return schemas.ClassroomRoomOccupancyProjection(
        state="absent",
        reason_code="room_occupancy_no_live_session",
        label="Ingen livelektion pågår",
    )


def _unknown(reason_code: str) -> schemas.ClassroomRoomOccupancyProjection:
    return schemas.ClassroomRoomOccupancyProjection(
        state="unknown",
        reason_code=reason_code,  # type: ignore[arg-type]
        label="Antalet i rummet kunde inte läsas",
    )


def _counted(learner_count: int) -> schemas.ClassroomRoomOccupancyProjection:
    if learner_count == 1:
        label = "1 elev är i rummet"
    else:
        label = f"{learner_count} elever är i rummet"
    return schemas.ClassroomRoomOccupancyProjection(
        state="counted",
        reason_code="room_occupancy_counted",
        label=label,
        learner_count=learner_count,
    )


def _emit_occupancy_event(
    *,
    result: str,
    classroom_id: str,
    reason_code: str,
    provider_called: bool,
    learner_count: int | None,
) -> None:
    logger.info(
        "classroom_room_occupancy_read",
        extra={
            "classroom_room_occupancy": {
                "result": result,
                "classroom_id": classroom_id,
                "reason_code": reason_code,
                "provider_called": provider_called,
                "learner_count": learner_count,
                "teacher_only_surface": True,
                "participant_identities_exposed": False,
                "attendance_authority": False,
                "presence_storage": False,
                "token_evidence_consumed": False,
                "product_truth_mutation": False,
            }
        },
    )


async def _identities_for_room(room: str) -> tuple[str, ...] | None:
    """Cached provider read. `None` means the provider could not be asked."""
    cached = _cache.get(room)
    now = _now()
    if cached is not None and (now - cached.read_at) < OCCUPANCY_TTL_SECONDS:
        return cached.identities
    try:
        identities = await livekit_service.list_participant_identities(room)
    except livekit_service.LiveKitRESTError:
        # Fail to unknown, never to zero. A stale answer is not served past its
        # window either: the teacher would read a number that stopped being
        # true without anything on screen saying so.
        return None
    stored = tuple(identities)
    _cache[room] = _CachedIdentities(read_at=now, identities=stored)
    return stored


async def read_room_occupancy_for_teacher(
    *,
    classroom_id: str,
    teacher_subject_id: str,
    live_state: schemas.ClassroomLiveProjection,
) -> schemas.ClassroomRoomOccupancyProjection:
    """The teacher's count, or an honest statement that there is none."""
    gathering_id = live_state.gathering_id
    if live_state.state not in _LIVE_STATES or gathering_id is None:
        projection = _absent()
        _emit_occupancy_event(
            result="absent",
            classroom_id=classroom_id,
            reason_code=projection.reason_code,
            provider_called=False,
            learner_count=None,
        )
        return projection

    # The room belongs to the Gathering, not to whichever eligible Classroom the
    # teacher arrived through — one Gathering, one Live Broadcast. The resolver
    # refuses ambiguity rather than picking, and a refusal here reads as unknown
    # rather than as an empty room.
    try:
        mapping = await room_mapping_service.resolve_provider_room_mapping_for_gathering(
            gathering_id=str(gathering_id),
        )
    except room_mapping_service.ProviderRoomMappingError:
        mapping = None
    room = mapping.provider_room_for_token if mapping is not None else ""
    if not room:
        projection = _unknown("room_occupancy_room_unmapped")
        _emit_occupancy_event(
            result="unknown",
            classroom_id=classroom_id,
            reason_code=projection.reason_code,
            provider_called=False,
            learner_count=None,
        )
        return projection

    before = _cache.get(room)
    identities = await _identities_for_room(room)
    if identities is None:
        projection = _unknown("room_occupancy_provider_unreachable")
        _emit_occupancy_event(
            result="unknown",
            classroom_id=classroom_id,
            reason_code=projection.reason_code,
            provider_called=True,
            learner_count=None,
        )
        return projection

    # Distinct identities, minus the teacher's own connection. The teacher on a
    # second device still counts once and still is not a learner, because the
    # identity is the subject and both her devices carry the same one — the
    # provider would show two connections, this shows the truth she asked for.
    teacher_identity = _provider_participant_identity(teacher_subject_id)
    learner_count = len({
        identity for identity in identities if identity and identity != teacher_identity
    })
    projection = _counted(learner_count)
    _emit_occupancy_event(
        result="counted",
        classroom_id=classroom_id,
        reason_code=projection.reason_code,
        provider_called=before is not _cache.get(room) or before is None,
        learner_count=learner_count,
    )
    return projection
