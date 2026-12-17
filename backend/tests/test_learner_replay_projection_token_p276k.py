
from __future__ import annotations

from dataclasses import fields
from datetime import datetime, timezone
import logging
from types import SimpleNamespace
import uuid

import httpx
import pytest

from app.main import app
from app.repositories import learner_replay_read
from app.routes import classrooms as classroom_routes
from app.services import (
    gathering_replay_eligible_classroom_projection_service as projection_service,
)
from app.services import classroom_replay_service
from app.services import hls_playback_tokens
from app.services import learner_replay_surface_service as surface


pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture(autouse=True)
def _paid_membership_authority(monkeypatch):
    async def read_tier(_subject_id):
        return "paid"

    monkeypatch.setattr(surface, "read_current_membership_tier", read_tier, raising=False)


LEARNER = "learner-fixture"


def _wire_projection(monkeypatch, *, eligible: list[str] | None = None) -> dict:
    ids = {
        "replay_id": str(uuid.uuid4()),
        "media_id": str(uuid.uuid4()),
        "recording_artifact_id": str(uuid.uuid4()),
    }
    candidate = {
        **ids,
        "gathering_title": "Practice gathering",
        "published_at": datetime(2026, 9, 1, 9, 0, tzinfo=timezone.utc),
    }

    async def list_published(*, classroom_id, conn=None):
        return [candidate]

    async def compose(*, replay_id, read, conn=None):
        return SimpleNamespace(
            projected=True,
            eligible_learners=[LEARNER] if eligible is None else eligible,
        )

    async def load_media(*, media_id, conn=None):
        return {"media_state": "ready", "media_type": "video"}

    monkeypatch.setattr(surface, "_projection_enabled", lambda: True)
    monkeypatch.setattr(surface, "_delivery_enabled", lambda: True)
    monkeypatch.setattr(
        learner_replay_read, "list_published_replays_for_classroom", list_published
    )
    monkeypatch.setattr(learner_replay_read, "load_replay_media", load_media)
    monkeypatch.setattr(
        projection_service, "compose_replay_eligible_classroom_projection", compose
    )
    return ids


async def test_the_projection_carries_the_proof_after_the_chain(monkeypatch):
    ids = _wire_projection(monkeypatch)
    answer = await surface.read_for_subject(
        classroom_id=str(uuid.uuid4()), learner_subject_id=LEARNER
    )
    assert answer.reason_code == surface.REASON_PROJECTED
    item = answer.projection.items[0]
    assert item.playback_token is not None
    grant = hls_playback_tokens.validate_replay_playback_token(
        replay_id=ids["replay_id"], token=item.playback_token
    )
    assert grant.user_id == LEARNER
    assert item.playback_endpoint.endswith(f"/replay/{ids['replay_id']}/media")


async def test_an_empty_audience_yields_no_item_and_no_proof(monkeypatch):
    _wire_projection(monkeypatch, eligible=[])
    answer = await surface.read_for_subject(
        classroom_id=str(uuid.uuid4()), learner_subject_id=LEARNER
    )
    assert answer.reason_code == surface.REASON_AUDIENCE_EMPTY
    assert answer.projection.items == []


async def test_a_reader_outside_the_classroom_gets_nothing(monkeypatch):
    _wire_projection(monkeypatch)
    from app.services import classroom_projection_service

    async def refused(classroom_id, **kwargs):
        return SimpleNamespace(access=SimpleNamespace(allowed=False))

    monkeypatch.setattr(classroom_projection_service, "read_classroom_access", refused)
    projection = await classroom_replay_service.read_quarantined_replay_for_subject(
        str(uuid.uuid4()), user_id="outsider-fixture", subject_role="learner"
    )
    assert projection is None


async def test_the_bearer_path_returns_the_providers_delivery_itself(monkeypatch):
    from app.services import classroom_projection_service

    sentinel = surface.LearnerReplayMediaDelivery(
        body=b"#EXTM3U\n", content_type="application/vnd.apple.mpegurl"
    )

    async def allowed(classroom_id, **kwargs):
        return SimpleNamespace(access=SimpleNamespace(allowed=True))

    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        return [{"replay_id": replay_id}]

    async def evaluate_candidate(**_kwargs):
        return surface._CandidateEvaluation(
            item=SimpleNamespace(media_asset_id="media-fixture")
        )

    async def provider(**kwargs):
        return sentinel

    monkeypatch.setattr(classroom_projection_service, "read_classroom_access", allowed)
    monkeypatch.setattr(
        learner_replay_read,
        "list_published_replays_for_classroom",
        list_candidates,
    )
    monkeypatch.setattr(surface, "_projection_enabled", lambda: True)
    monkeypatch.setattr(surface, "_evaluate_candidate", evaluate_candidate)
    monkeypatch.setattr(surface, "_delivery_provider", provider)

    delivered = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=LEARNER,
        member_reference=None,
    )
    assert delivered is sentinel
    assert {f.name for f in fields(surface.LearnerReplayMediaDelivery)} == {
        "body",
        "content_type",
    }


async def test_the_route_sets_no_token_header(monkeypatch):
    async def echo(**kwargs):
        return surface.LearnerReplayMediaDelivery(
            body=b"#EXTM3U\n", content_type="application/vnd.apple.mpegurl"
        )

    monkeypatch.setattr(surface, "read_media_delivery_for_subject", echo)
    app.dependency_overrides[
        classroom_routes.require_app_entry_or_replay_playback_token
    ] = lambda: {"id": LEARNER, "role": "learner"}
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            response = await client.get(
                f"/classrooms/{uuid.uuid4()}/replay/{uuid.uuid4()}/media"
            )
        assert response.status_code == 200
        assert "x-replay-playback-token" not in {k.lower() for k in response.headers}
    finally:
        app.dependency_overrides.pop(
            classroom_routes.require_app_entry_or_replay_playback_token, None
        )


async def test_no_log_line_carries_the_projections_proof(monkeypatch, caplog):
    ids = _wire_projection(monkeypatch)
    caplog.set_level(logging.DEBUG)
    answer = await surface.read_for_subject(
        classroom_id=str(uuid.uuid4()), learner_subject_id=LEARNER
    )
    token = answer.projection.items[0].playback_token
    assert token is not None
    joined = "\n".join(record.getMessage() for record in caplog.records)
    assert token not in joined
    assert ids["replay_id"] in item_id_holder(
        answer
    )  # the id is fine to appear in data, never in logs


def item_id_holder(answer) -> set[str]:
    return {str(item.replay_id) for item in answer.projection.items}
