
from __future__ import annotations

import logging
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.repositories import learner_replay_read
from app.services import classroom_projection_service
from app.services import learner_replay_surface_service as surface

pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture(autouse=True)
def _paid_membership_authority(monkeypatch):
    async def read_tier(_subject_id):
        return "paid"

    monkeypatch.setattr(surface, "read_current_membership_tier", read_tier, raising=False)


_MANIFEST = surface.LearnerReplayMediaDelivery(body=b"#EXTM3U\n", content_type="application/vnd.apple.mpegurl")


@pytest.fixture(autouse=True)
def _seam_left_unwired():
    yield
    surface.reset_delivery_provider()


def _allowed_access(monkeypatch) -> None:
    async def _allowed(*_args, **_kwargs):
        return SimpleNamespace(access=SimpleNamespace(allowed=True))

    monkeypatch.setattr(classroom_projection_service, "read_classroom_access", _allowed)


def _surface_answer(
    monkeypatch,
    *,
    reason_code: str,
    replay_id: str | None,
    media_asset_id: str = "media-a",
) -> None:
    async def _candidates(*, classroom_id, replay_id=None, conn=None):
        return [{"replay_id": replay_id}]

    async def _evaluation(**_kwargs):
        if reason_code != surface.REASON_PROJECTED or replay_id is None:
            return surface._CandidateEvaluation()
        return surface._CandidateEvaluation(
            item=SimpleNamespace(media_asset_id=media_asset_id)
        )

    monkeypatch.setattr(
        learner_replay_read, "list_published_replays_for_classroom", _candidates
    )
    monkeypatch.setattr(surface, "_projection_enabled", lambda: True)
    monkeypatch.setattr(surface, "_evaluate_candidate", _evaluation)


async def test_a_subject_who_cannot_reach_the_classroom_is_refused_the_replay(
    monkeypatch,
) -> None:

    async def _never_reached(**_kwargs):
        raise AssertionError("a subject outside the classroom must not compose")

    monkeypatch.setattr(
        learner_replay_read,
        "list_published_replays_for_classroom",
        _never_reached,
    )
    surface.install_delivery_provider(_never_reached)

    refused = await surface.read_media_delivery_for_subject(
        classroom_id=str(uuid4()),
        replay_id=str(uuid4()),
        user_id=str(uuid4()),
        subject_role="learner",
    )
    assert refused is None


async def test_an_unwired_provider_is_observable_and_never_looks_like_an_empty_audience(
    monkeypatch, caplog
) -> None:
    _allowed_access(monkeypatch)
    _surface_answer(
        monkeypatch, reason_code=surface.REASON_PROJECTED, replay_id="replay-a"
    )
    surface.reset_delivery_provider()
    assert surface.delivery_provider_installed() is False

    with caplog.at_level(logging.WARNING):
        unwired = await surface.read_media_delivery_for_subject(
            classroom_id="classroom-a",
            replay_id="replay-a",
            user_id="learner-a",
            subject_role="learner",
        )
    assert unwired is None
    unwired_lines = [
        record
        for record in caplog.records
        if record.getMessage() == surface.REASON_DELIVERY_UNWIRED
    ]
    assert len(unwired_lines) == 1
    # The line carries only the stable code: no subject, no ids.
    assert "learner-a" not in caplog.text
    assert "classroom-a" not in caplog.text
    assert "replay-a" not in caplog.text

    # The contrast, with a provider wired: a composition refusal answers the
    # same `None` and emits no such line — the states differ where operators
    # look, never where learners do. One code from each set: a refusal
    # (`REFUSAL_REASONS`) and the honest empty (`EMPTY_TRUTH_REASONS`).
    async def _never_reached(**_kwargs):
        raise AssertionError("a refused subject must never reach the provider")

    surface.install_delivery_provider(_never_reached)
    for refusal in (
        surface.REASON_MEDIA_NOT_READY,
        surface.REASON_AUDIENCE_EMPTY,
    ):
        _surface_answer(monkeypatch, reason_code=refusal, replay_id=None)
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            refused = await surface.read_media_delivery_for_subject(
                classroom_id="classroom-a",
                replay_id="replay-a",
                user_id="learner-b",
                subject_role="learner",
            )
        assert refused is None, refusal
        assert all(
            record.getMessage() != surface.REASON_DELIVERY_UNWIRED
            for record in caplog.records
        ), refusal
    assert refused == unwired  # the learner-facing answer is identical


async def test_the_setter_installs_and_the_reset_uninstalls_the_provider(
    monkeypatch, caplog
) -> None:
    _allowed_access(monkeypatch)
    _surface_answer(
        monkeypatch, reason_code=surface.REASON_PROJECTED, replay_id="replay-a"
    )

    seen_calls: list[dict] = []

    async def _provider(**kwargs):
        seen_calls.append(kwargs)
        return _MANIFEST

    surface.install_delivery_provider(_provider)
    assert surface.delivery_provider_installed() is True
    with caplog.at_level(logging.WARNING):
        delivered = await surface.read_media_delivery_for_subject(
            classroom_id="classroom-a",
            replay_id="replay-a",
            user_id="learner-a",
            subject_role="learner",
        )
    assert delivered is _MANIFEST
    assert len(seen_calls) == 1
    assert seen_calls[0]["classroom_id"] == "classroom-a"
    assert seen_calls[0]["replay_id"] == "replay-a"
    assert seen_calls[0]["media_asset_id"] == "media-a"
    assert all(
        record.getMessage() != surface.REASON_DELIVERY_UNWIRED
        for record in caplog.records
    )

    surface.reset_delivery_provider()
    assert surface.delivery_provider_installed() is False
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        unwired = await surface.read_media_delivery_for_subject(
            classroom_id="classroom-a",
            replay_id="replay-a",
            user_id="learner-a",
            subject_role="learner",
        )
    assert unwired is None
    assert any(
        record.getMessage() == surface.REASON_DELIVERY_UNWIRED
        for record in caplog.records
    )
