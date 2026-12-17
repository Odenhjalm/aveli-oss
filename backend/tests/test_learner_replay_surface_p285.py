
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.repositories import learner_replay_read
from app.services import classroom_projection_service
from app.services import gathering_replay_eligible_classroom_projection_service
from app.services import hls_playback_tokens
from app.services import learner_replay_surface_service as surface


pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture(autouse=True)
def _leave_delivery_unwired():
    yield
    surface.reset_delivery_provider()


def _candidate(*, published_at: datetime) -> dict:
    return {
        "replay_id": str(uuid4()),
        "gathering_id": str(uuid4()),
        "recording_artifact_id": str(uuid4()),
        "media_id": str(uuid4()),
        "gathering_title": "Klassrummets återblick",
        "published_at": published_at,
    }


def _enable_surface(monkeypatch) -> None:
    monkeypatch.setattr(surface, "_projection_enabled", lambda: True)
    monkeypatch.setattr(surface, "_delivery_enabled", lambda: True)


def _allow_classroom_access(monkeypatch) -> None:
    async def allowed(*_args, **_kwargs):
        return SimpleNamespace(access=SimpleNamespace(allowed=True))

    monkeypatch.setattr(classroom_projection_service, "read_classroom_access", allowed)


def _wire_public_ready_chain(
    monkeypatch,
    *,
    media_states: dict[str, str] | None = None,
    compose_calls: list[str] | None = None,
    media_calls: list[str] | None = None,
) -> None:
    states = media_states or {}

    async def compose(*, replay_id, read, conn=None):
        if compose_calls is not None:
            compose_calls.append(replay_id)
        return SimpleNamespace(projected=True, eligible_learners=["learner"])

    async def load_media(*, media_id, conn=None):
        if media_calls is not None:
            media_calls.append(media_id)
        return {
            "media_state": states.get(media_id, "ready"),
            "media_type": "video",
        }

    monkeypatch.setattr(
        gathering_replay_eligible_classroom_projection_service,
        "compose_replay_eligible_classroom_projection",
        compose,
    )
    monkeypatch.setattr(learner_replay_read, "load_replay_media", load_media)


async def test_requesting_an_older_replay_delivers_that_replays_own_media(
    monkeypatch,
) -> None:
    newest = _candidate(published_at=datetime(2026, 9, 2, tzinfo=timezone.utc))
    older = _candidate(published_at=datetime(2026, 9, 1, tzinfo=timezone.utc))
    candidate_reads: list[str | None] = []
    provider_calls: list[dict] = []
    compose_calls: list[str] = []
    media_calls: list[str] = []

    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        candidate_reads.append(replay_id)
        if replay_id == older["replay_id"]:
            return [older]
        return [newest, older]

    async def provider(**kwargs):
        provider_calls.append(kwargs)
        return surface.LearnerReplayMediaDelivery(
            body=b"older-replay", content_type="video/mp4"
        )

    def projection_mint_must_not_run(**_kwargs):
        raise AssertionError("exact delivery must not mint a list projection proof")

    _enable_surface(monkeypatch)
    _allow_classroom_access(monkeypatch)
    _wire_public_ready_chain(
        monkeypatch, compose_calls=compose_calls, media_calls=media_calls
    )
    monkeypatch.setattr(
        learner_replay_read, "list_published_replays_for_classroom", list_candidates
    )
    monkeypatch.setattr(
        hls_playback_tokens,
        "create_replay_playback_token",
        projection_mint_must_not_run,
    )
    surface.install_delivery_provider(provider)

    delivered = await surface.read_media_delivery_for_subject(
        classroom_id=str(uuid4()),
        replay_id=older["replay_id"],
        user_id=str(uuid4()),
        subject_role="learner",
    )

    assert delivered is not None
    assert delivered.body == b"older-replay"
    assert candidate_reads == [older["replay_id"]]
    assert compose_calls == [older["replay_id"]]
    assert media_calls == [older["media_id"]]
    assert len(provider_calls) == 1
    assert provider_calls[0]["replay_id"] == older["replay_id"]
    assert provider_calls[0]["media_asset_id"] == older["media_id"]
    assert provider_calls[0]["media_asset_id"] != newest["media_id"]


async def test_all_authorized_published_replays_are_shown_newest_first(
    monkeypatch,
) -> None:
    newest = datetime(2026, 9, 2, 12, tzinfo=timezone.utc)
    candidates = [
        _candidate(published_at=newest),
        _candidate(published_at=newest - timedelta(hours=1)),
        _candidate(published_at=newest - timedelta(days=1)),
    ]
    minted: list[str] = []

    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        return candidates

    def mint(**kwargs):
        minted.append(kwargs["replay_id"])
        return f"proof-{len(minted)}"

    _enable_surface(monkeypatch)
    _wire_public_ready_chain(monkeypatch)
    monkeypatch.setattr(
        learner_replay_read, "list_published_replays_for_classroom", list_candidates
    )
    monkeypatch.setattr(hls_playback_tokens, "create_replay_playback_token", mint)

    answer = await surface.read_for_subject(
        classroom_id=str(uuid4()), learner_subject_id=str(uuid4())
    )

    assert answer.reason_code == surface.REASON_PROJECTED
    assert [str(item.replay_id) for item in answer.projection.items] == [
        candidate["replay_id"] for candidate in candidates
    ]
    assert [item.display_order for item in answer.projection.items] == [0, 1, 2]
    assert [item.published_at for item in answer.projection.items] == [
        candidate["published_at"] for candidate in candidates
    ]
    assert answer.projection.pending_count == 0
    assert minted == [candidate["replay_id"] for candidate in candidates]
    assert answer.replay_id == candidates[0]["replay_id"]
    assert answer.media_asset_id == candidates[0]["media_id"]


async def test_an_older_pending_candidate_does_not_silence_a_newer_valid_one(
    monkeypatch,
) -> None:
    newer = _candidate(published_at=datetime(2026, 9, 2, tzinfo=timezone.utc))
    older = _candidate(published_at=datetime(2026, 9, 1, tzinfo=timezone.utc))

    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        return [newer, older]

    _enable_surface(monkeypatch)
    _wire_public_ready_chain(
        monkeypatch, media_states={older["media_id"]: "processing"}
    )
    monkeypatch.setattr(
        learner_replay_read, "list_published_replays_for_classroom", list_candidates
    )

    answer = await surface.read_for_subject(
        classroom_id=str(uuid4()), learner_subject_id=str(uuid4())
    )

    assert answer.reason_code == surface.REASON_PROJECTED
    assert [str(item.replay_id) for item in answer.projection.items] == [
        newer["replay_id"]
    ]
    assert answer.projection.pending_count == 1
    assert answer.projection.items[0].display_order == 0


async def test_media_not_ready_zero_item_keeps_its_certified_reason(
    monkeypatch,
) -> None:
    pending = _candidate(published_at=datetime(2026, 9, 2, tzinfo=timezone.utc))

    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        return [pending]

    _enable_surface(monkeypatch)
    _wire_public_ready_chain(
        monkeypatch, media_states={pending["media_id"]: "processing"}
    )
    monkeypatch.setattr(
        learner_replay_read, "list_published_replays_for_classroom", list_candidates
    )

    answer = await surface.read_for_subject(
        classroom_id=str(uuid4()), learner_subject_id=str(uuid4())
    )

    assert answer.reason_code == surface.REASON_MEDIA_NOT_READY
    assert answer.projection.items == []


async def test_audience_empty_zero_item_keeps_its_certified_reason(
    monkeypatch,
) -> None:
    candidate = _candidate(published_at=datetime(2026, 9, 2, tzinfo=timezone.utc))

    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        return [candidate]

    async def compose(*, replay_id, read, conn=None):
        return SimpleNamespace(projected=True, eligible_learners=[])

    _enable_surface(monkeypatch)
    monkeypatch.setattr(
        learner_replay_read, "list_published_replays_for_classroom", list_candidates
    )
    monkeypatch.setattr(
        gathering_replay_eligible_classroom_projection_service,
        "compose_replay_eligible_classroom_projection",
        compose,
    )

    answer = await surface.read_for_subject(
        classroom_id=str(uuid4()), learner_subject_id=str(uuid4())
    )

    assert answer.reason_code == surface.REASON_AUDIENCE_EMPTY
    assert answer.projection.items == []


async def test_no_published_zero_item_keeps_its_certified_reason(monkeypatch) -> None:
    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        return []

    _enable_surface(monkeypatch)
    monkeypatch.setattr(
        learner_replay_read, "list_published_replays_for_classroom", list_candidates
    )

    answer = await surface.read_for_subject(
        classroom_id=str(uuid4()), learner_subject_id=str(uuid4())
    )

    assert answer.reason_code == surface.REASON_NO_PUBLISHED_REPLAY
    assert answer.projection.items == []


async def test_delivery_disabled_remains_a_whole_surface_refusal(
    monkeypatch,
) -> None:
    candidates = [
        _candidate(published_at=datetime(2026, 9, 2, tzinfo=timezone.utc)),
        _candidate(published_at=datetime(2026, 9, 1, tzinfo=timezone.utc)),
    ]

    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        return candidates

    async def compose(*, replay_id, read, conn=None):
        return SimpleNamespace(projected=True, eligible_learners=["learner"])

    async def media_must_not_be_read(**_kwargs):
        raise AssertionError("delivery-disabled must refuse the whole surface")

    monkeypatch.setattr(surface, "_projection_enabled", lambda: True)
    monkeypatch.setattr(surface, "_delivery_enabled", lambda: False)
    monkeypatch.setattr(
        learner_replay_read, "list_published_replays_for_classroom", list_candidates
    )
    monkeypatch.setattr(
        learner_replay_read, "load_replay_media", media_must_not_be_read
    )
    monkeypatch.setattr(
        gathering_replay_eligible_classroom_projection_service,
        "compose_replay_eligible_classroom_projection",
        compose,
    )

    answer = await surface.read_for_subject(
        classroom_id=str(uuid4()), learner_subject_id=str(uuid4())
    )

    assert answer.reason_code == surface.REASON_DELIVERY_DISABLED
    assert answer.projection.items == []
    assert answer.projection.pending_count == 0


async def test_a_hidden_or_foreign_requested_replay_is_refused_as_not_found(
    monkeypatch,
) -> None:
    requested = str(uuid4())
    candidate_reads: list[str | None] = []

    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        candidate_reads.append(replay_id)
        return []

    async def provider_must_not_run(**_kwargs):
        raise AssertionError("an inadmissible Replay must not reach delivery")

    _enable_surface(monkeypatch)
    _allow_classroom_access(monkeypatch)
    monkeypatch.setattr(
        learner_replay_read, "list_published_replays_for_classroom", list_candidates
    )
    surface.install_delivery_provider(provider_must_not_run)

    delivered = await surface.read_media_delivery_for_subject(
        classroom_id=str(uuid4()),
        replay_id=requested,
        user_id=str(uuid4()),
        subject_role="learner",
    )

    assert delivered is None
    assert candidate_reads == [requested]


async def test_delivery_work_is_independent_of_the_total_replay_list(
    monkeypatch,
) -> None:
    requested = _candidate(published_at=datetime(2026, 9, 1, tzinfo=timezone.utc))
    full_list = [
        _candidate(published_at=datetime(2026, 9, 2, tzinfo=timezone.utc))
        for _ in range(40)
    ] + [requested]
    candidate_reads: list[str | None] = []
    compose_calls: list[str] = []
    media_calls: list[str] = []

    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        candidate_reads.append(replay_id)
        if replay_id is None:
            return full_list
        return [requested]

    async def provider(**_kwargs):
        return surface.LearnerReplayMediaDelivery(body=b"one", content_type="video/mp4")

    _enable_surface(monkeypatch)
    _allow_classroom_access(monkeypatch)
    _wire_public_ready_chain(
        monkeypatch, compose_calls=compose_calls, media_calls=media_calls
    )
    monkeypatch.setattr(
        learner_replay_read, "list_published_replays_for_classroom", list_candidates
    )
    surface.install_delivery_provider(provider)

    delivered = await surface.read_media_delivery_for_subject(
        classroom_id=str(uuid4()),
        replay_id=requested["replay_id"],
        user_id=str(uuid4()),
        subject_role="learner",
    )

    assert delivered is not None
    assert candidate_reads == [requested["replay_id"]]
    assert compose_calls == [requested["replay_id"]]
    assert media_calls == [requested["media_id"]]


class _Cursor:
    async def fetchall(self):
        return []


class _Connection:
    def __init__(self):
        self.calls: list[tuple[str, tuple]] = []

    async def execute(self, query, params):
        self.calls.append((query, params))
        return _Cursor()


async def test_candidate_read_uses_one_immutable_total_order_and_exact_filter() -> None:
    classroom_id = str(uuid4())
    replay_id = str(uuid4())
    connection = _Connection()

    rows = await learner_replay_read.list_published_replays_for_classroom(
        classroom_id=classroom_id, replay_id=replay_id, conn=connection
    )

    recording_date = (
        "coalesce(\n"
        "             recording.active_at,\n"
        "             recording.completed_at,\n"
        "             gathering.scheduled_start_at\n"
        "           ) as published_at"
    )
    recording_order = (
        "order by coalesce(\n"
        "                recording.active_at,\n"
        "                recording.completed_at,\n"
        "                gathering.scheduled_start_at\n"
        "              ) desc,\n"
        "              replay.id desc"
    )

    assert rows == []
    assert len(connection.calls) == 1
    query, params = connection.calls[0]
    assert recording_date in query
    assert recording_order in query
    assert "replay.created_at" not in query
    assert "and replay.id = %s::uuid" in query
    assert params == (classroom_id, replay_id)

    unfiltered = _Connection()
    await learner_replay_read.list_published_replays_for_classroom(
        classroom_id=classroom_id, conn=unfiltered
    )
    list_query, list_params = unfiltered.calls[0]
    assert recording_order in list_query
    assert "and replay.id = %s::uuid" not in list_query
    assert list_params == (classroom_id,)
