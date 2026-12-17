
from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
import logging
from typing import Any

from .. import schemas
from ..config import settings
from ..repositories import gathering_replay_publication_persistence as publication_repository
from ..repositories import teacher_replay_publication_read as read_adapter
from . import classroom_replay_service
from . import gathering_replay_publication_service as publication_service

logger = logging.getLogger(__name__)


ENTITY_STATE_TO_TEACHER_STATUS: dict[str, str] = {
    "hidden": "hidden",
    "published": "published",
    "archived": "archived",
    "removed": "removed",
    "reconciliation_required": "reconciliation_required",
    "deleted": "deleted",
}

EMPTY_SURFACE_STATE = "unavailable"
EMPTY_SURFACE_REASON = "classroom.replay.unavailable"
PUBLISHED_SURFACE_REASON = "classroom.replay.published"
HIDDEN_SURFACE_REASON = "classroom.replay.hidden"

# This phase's own refusals, distinct from CG.11.3's.  A gate rejection is
# translated to teacher-facing text, never re-coded: the authority that refused
# owns its reason.
SURFACE_DISABLED_REASON = "teacher_replay_publication_surface_disabled"
REPLAY_NOT_IN_CLASSROOM_REASON = "teacher_replay_publication_replay_not_in_classroom"
ACTION_WITHDRAWN_MESSAGE = "Åtgärden finns inte längre"


class TeacherReplayPublicationError(RuntimeError):
    pass


class TeacherReplaySurfaceDisabledError(TeacherReplayPublicationError):
    """The surface's own flag is `False`.  Nothing was read and nothing asked."""


class TeacherReplayNotInClassroomError(TeacherReplayPublicationError):
    """No Replay with that id originates in this Classroom."""


class TeacherReplayDecisionRefusedError(TeacherReplayPublicationError):

    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


class TeacherReplayActionWithdrawnError(TeacherReplayPublicationError):

    def __init__(self) -> None:
        super().__init__(ACTION_WITHDRAWN_MESSAGE)


async def _require_teacher_access(origin_classroom_id: str, teacher_subject_id: str) -> None:

    await classroom_replay_service._require_teacher_replay_access(
        origin_classroom_id, teacher_subject_id
    )


def _surface_enabled() -> bool:
    return bool(settings.teacher_replay_publication_surface_enabled)


def _require_enabled() -> None:
    if not _surface_enabled():
        raise TeacherReplaySurfaceDisabledError(SURFACE_DISABLED_REASON)


def _empty_projection() -> schemas.StudioReplayTeacherProjection:
    return schemas.StudioReplayTeacherProjection(
        state=EMPTY_SURFACE_STATE,
        reason_code=EMPTY_SURFACE_REASON,
        items=[],
    )


def _text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _title(row: Any) -> str:

    metadata = row.get("replay_display_metadata") or {}
    if not isinstance(metadata, dict):
        metadata = {}
    return _text(metadata.get("title")) or str(row["gathering_title"])


def _description(row: Any) -> str | None:
    metadata = row.get("replay_display_metadata") or {}
    if not isinstance(metadata, dict):
        metadata = {}
    return _text(metadata.get("description"))


def _rights(entity_state: str) -> dict[str, bool]:

    permitted = publication_repository.PERMITTED_SOURCE_STATES
    return {
        "can_publish": entity_state in permitted["publish"],
        "can_remove": entity_state in permitted["remove"]
        or entity_state in permitted["hide"],
    }


def _guard_held(row: Any, minimum_duration_ms: int) -> bool:
    """Is this Replay `hidden` only because REPRIS2's guard held it?

    Three facts together, and all three are required.  ``published_at`` null is
    what makes "nobody has published this" different from "somebody published
    it and it is not published now"; the read's own predicate already carries
    that, and asserting it again here keeps the meaning where it is read.
    """

    if str(row["entity_state"]) != "hidden":
        return False
    if row.get("first_published_at") is not None:
        return False
    duration = row.get("accepted_source_duration_ms")
    if duration is None:
        return False
    return int(duration) < int(minimum_duration_ms)


def _item(row: Any, minimum_duration_ms: int) -> schemas.StudioReplayTeacherItem:
    entity_state = str(row["entity_state"])
    published_at = row.get("published_at")
    return schemas.StudioReplayTeacherItem(
        replay_id=row["replay_id"],
        recording_artifact_id=row["recording_artifact_id"],
        title=_title(row),
        description=_description(row),
        display_order=0,
        publication_status=ENTITY_STATE_TO_TEACHER_STATUS[entity_state],
        media_type=None,
        published_at=published_at if isinstance(published_at, datetime) else None,
        awaiting_teacher_publish=_guard_held(row, minimum_duration_ms),
        **_rights(entity_state),
    )


def _projection(
    rows: list[Any], minimum_duration_ms: int
) -> schemas.StudioReplayTeacherProjection:

    if not rows:
        return _empty_projection()
    items = [_item(row, minimum_duration_ms) for row in rows]
    statuses = {item.publication_status for item in items}
    if "published" in statuses:
        state, reason = "published", PUBLISHED_SURFACE_REASON
    else:
        state, reason = "hidden", HIDDEN_SURFACE_REASON
    return schemas.StudioReplayTeacherProjection(
        state=state, reason_code=reason, items=items
    )


async def _resolve_gathering_id(
    *,
    replay_id: str,
    origin_classroom_id: str,
    read: Any,
    conn: Any | None,
) -> str:
    """Requirement 7's translation, through the identity row and nothing else."""

    row = await read.load_gathering_id_for_replay(
        replay_id=replay_id, origin_classroom_id=origin_classroom_id, conn=conn
    )
    if not row:
        raise TeacherReplayNotInClassroomError(REPLAY_NOT_IN_CLASSROOM_REASON)
    return str(row["gathering_id"])


async def _decide(
    *,
    decision: str,
    replay_id: str,
    origin_classroom_id: str,
    teacher_subject_id: str,
    read: Any,
    repository: Any,
    conn: Any | None,
) -> schemas.StudioReplayTeacherProjectionResponse:
    """Translate the key, ask Replay Authority, then re-read the surface."""

    gathering_id = await _resolve_gathering_id(
        replay_id=replay_id,
        origin_classroom_id=origin_classroom_id,
        read=read,
        conn=conn,
    )
    port = repository or publication_repository.PostgresGatheringReplayPublicationRepository()
    action = getattr(publication_service, f"{decision}_replay")
    try:
        await action(gathering_id=gathering_id, repository=port, conn=conn)
    except publication_service.GatheringReplayPublicationError as refusal:
        # CG.11.3-T prices its polarity in one refusal with a typed reason,
        # and until now that reason lived exactly once, in the 409 body: no
        # log line, so a refusal the client discarded was unrecoverable.
        # One structured line in the exemplar's form
        # (`live_lesson_closure_service._emit_closure_event`); the request
        # middleware already stamps `request_id` on every record.
        logger.info(
            "teacher_replay_decision_refused",
            extra={
                "teacher_replay_publication": {
                    "decision": decision,
                    "reason_code": str(refusal),
                    "replay_id": replay_id,
                    "gathering_id": gathering_id,
                    "origin_classroom_id": origin_classroom_id,
                }
            },
        )
        raise TeacherReplayDecisionRefusedError(str(refusal)) from refusal
    return await _read_surface(
        origin_classroom_id=origin_classroom_id,
        teacher_subject_id=teacher_subject_id,
        read=read,
        conn=conn,
    )


def _minimum_auto_publish_duration_ms() -> int:
    """REPRIS2's guard, read once here and passed down.

    The repository takes it as an argument; this module is where ``settings``
    is already read, so this is where it is read.
    """

    return int(settings.minimum_auto_publish_seconds) * 1000


async def _read_surface(
    *,
    origin_classroom_id: str,
    teacher_subject_id: str,
    read: Any,
    conn: Any | None,
) -> schemas.StudioReplayTeacherProjectionResponse:
    minimum_duration_ms = _minimum_auto_publish_duration_ms()
    rows = await read.list_teacher_replays(
        origin_classroom_id=origin_classroom_id,
        teacher_subject_id=teacher_subject_id,
        minimum_auto_publish_duration_ms=minimum_duration_ms,
        conn=conn,
    )
    return schemas.StudioReplayTeacherProjectionResponse(
        replay=_projection(rows, minimum_duration_ms)
    )


# --------------------------------------------------------------------------
# The four public entry points.  Requirement 14 counts them and requires that
# each consults the flag before it reads or asks anything.
# --------------------------------------------------------------------------


async def read_teacher_replay_surface(
    *,
    origin_classroom_id: str,
    teacher_subject_id: str,
    read: Any | None = None,
    conn: Any | None = None,
) -> schemas.StudioReplayTeacherProjectionResponse:
    """The teacher's Replay list for one origin Classroom."""

    await _require_teacher_access(origin_classroom_id, teacher_subject_id)
    if not _surface_enabled():
        return schemas.StudioReplayTeacherProjectionResponse(
            replay=_empty_projection()
        )
    return await _read_surface(
        origin_classroom_id=origin_classroom_id,
        teacher_subject_id=teacher_subject_id,
        read=read or read_adapter,
        conn=conn,
    )


async def publish_replay(
    *,
    replay_id: str,
    origin_classroom_id: str,
    teacher_subject_id: str,
    read: Any | None = None,
    repository: Any | None = None,
    conn: Any | None = None,
) -> schemas.StudioReplayTeacherProjectionResponse:
    # The flag is consulted **before** the gate on the three decisions, and the
    # order is requirement 15's. The quarantine answered `410` for every caller
    # and every Classroom, existent or not, so a disabled surface that ran the
    # gate first would answer `404` where the quarantine answered `410` -- and
    # would tell an authenticated teacher whether a Classroom exists. The read
    # keeps the opposite order because the quarantine's GET ran the gate first.
    _require_enabled()
    await _require_teacher_access(origin_classroom_id, teacher_subject_id)
    return await _decide(
        decision="publish",
        replay_id=replay_id,
        origin_classroom_id=origin_classroom_id,
        teacher_subject_id=teacher_subject_id,
        read=read or read_adapter,
        repository=repository,
        conn=conn,
    )


async def remove_replay(
    *,
    replay_id: str,
    origin_classroom_id: str,
    teacher_subject_id: str,
    read: Any | None = None,
    repository: Any | None = None,
    conn: Any | None = None,
) -> schemas.StudioReplayTeacherProjectionResponse:

    _require_enabled()
    await _require_teacher_access(origin_classroom_id, teacher_subject_id)
    read_port = read or read_adapter
    gathering_id = await _resolve_gathering_id(
        replay_id=replay_id,
        origin_classroom_id=origin_classroom_id,
        read=read_port,
        conn=conn,
    )
    port = repository or publication_repository.PostgresGatheringReplayPublicationRepository()

    async with _removal_scope(port, conn) as active_conn:
        try:
            state = await _current_entity_state(
                port, gathering_id=gathering_id, conn=active_conn
            )
            if state == "published":
                await publication_service.hide_replay(
                    gathering_id=gathering_id,
                    reason_code="teacher_replay_removed_by_teacher",
                    repository=port,
                    conn=active_conn,
                )
            await publication_service.remove_replay(
                gathering_id=gathering_id,
                reason_code="teacher_replay_removed_by_teacher",
                repository=port,
                conn=active_conn,
            )
        except publication_service.GatheringReplayPublicationError as refusal:
            logger.info(
                "teacher_replay_decision_refused",
                extra={
                    "teacher_replay_publication": {
                        "decision": "remove",
                        "reason_code": str(refusal),
                        "replay_id": replay_id,
                        "gathering_id": gathering_id,
                        "origin_classroom_id": origin_classroom_id,
                    }
                },
            )
            raise TeacherReplayDecisionRefusedError(str(refusal)) from refusal

    return await _read_surface(
        origin_classroom_id=origin_classroom_id,
        teacher_subject_id=teacher_subject_id,
        read=read_port,
        conn=conn,
    )


@asynccontextmanager
async def _removal_scope(repository: Any, conn: Any | None) -> AsyncIterator[Any]:

    if conn is not None:
        yield conn
        return
    async with repository.transaction() as owned_conn:
        yield owned_conn


async def _current_entity_state(
    repository: Any, *, gathering_id: str, conn: Any
) -> str:

    basis = await repository.load_publication_basis_for_update(
        gathering_id=gathering_id, conn=conn
    )
    if not isinstance(basis, Mapping):
        raise publication_service.ReplayPublicationRejectedError(
            "replay_publication_basis_not_found"
        )
    return str(basis.get("entity_state") or "")


async def hide_replay(**_kwargs: Any) -> schemas.StudioReplayTeacherProjectionResponse:

    raise TeacherReplayActionWithdrawnError()


async def archive_replay(
    **_kwargs: Any,
) -> schemas.StudioReplayTeacherProjectionResponse:

    raise TeacherReplayActionWithdrawnError()


__all__ = [
    "ACTION_WITHDRAWN_MESSAGE",
    "ENTITY_STATE_TO_TEACHER_STATUS",
    "REPLAY_NOT_IN_CLASSROOM_REASON",
    "SURFACE_DISABLED_REASON",
    "TeacherReplayActionWithdrawnError",
    "TeacherReplayDecisionRefusedError",
    "TeacherReplayNotInClassroomError",
    "TeacherReplayPublicationError",
    "TeacherReplaySurfaceDisabledError",
    "archive_replay",
    "hide_replay",
    "publish_replay",
    "read_teacher_replay_surface",
    "remove_replay",
]
