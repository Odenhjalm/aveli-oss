
from __future__ import annotations

from datetime import timedelta
import logging

import pytest

from app.repositories import learner_replay_read
from app.services import hls_playback_tokens
from app.services import learner_replay_surface_service as surface


pytestmark = pytest.mark.anyio("asyncio")

_MANIFEST = (
    "#EXTM3U\n"
    "#EXT-X-PLAYLIST-TYPE:VOD\n"
    '#EXT-X-MEDIA:TYPE=AUDIO,URI="media?member=member-a"\n'
    "#EXTINF:1,\n"
    "media?member=member-b\n"
    "#EXT-X-ENDLIST\n"
)


class _Access:
    def __init__(self, allowed: bool = True):
        self.access = type("A", (), {"allowed": allowed})()


def _wire(monkeypatch, *, delivered_type="application/vnd.apple.mpegurl"):
    async def paid_membership(_subject_id):
        return "paid"

    monkeypatch.setattr(surface, "read_current_membership_tier", paid_membership)
    calls = {}

    async def read_classroom_access(classroom_id, **kwargs):
        calls["access_user"] = kwargs.get("user_id")
        return _Access(True)

    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        return [{"replay_id": replay_id}]

    async def evaluate_candidate(**kwargs):
        calls["subject"] = kwargs["learner_subject_id"]
        return surface._CandidateEvaluation(
            item=type("Item", (), {"media_asset_id": "media-fixture"})()
        )

    async def provider(**kwargs):
        calls["provider"] = kwargs
        return surface.LearnerReplayMediaDelivery(
            body=_MANIFEST.encode("utf-8"), content_type=delivered_type
        )

    from app.services import classroom_projection_service

    monkeypatch.setattr(
        classroom_projection_service, "read_classroom_access", read_classroom_access
    )
    monkeypatch.setattr(
        learner_replay_read,
        "list_published_replays_for_classroom",
        list_candidates,
    )
    monkeypatch.setattr(surface, "_projection_enabled", lambda: True)
    monkeypatch.setattr(surface, "_evaluate_candidate", evaluate_candidate)
    monkeypatch.setattr(surface, "_delivery_provider", provider)
    return calls


def _token(replay_id="replay-fixture", user_id="subject-fixture", **kw):
    return hls_playback_tokens.create_replay_playback_token(
        replay_id=replay_id,
        user_id=user_id,
        expires_at=kw.get("expires_at") or hls_playback_tokens.hls_token_expires_at(),
    )


async def test_without_the_parameter_the_body_is_byte_identical(monkeypatch):

    _wire(monkeypatch)
    delivery = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id="subject-fixture",
        member_reference=None,
    )
    assert delivery is not None
    assert delivery.body == _MANIFEST.encode("utf-8")
    assert delivery.content_type == "application/vnd.apple.mpegurl"

    _wire(monkeypatch, delivered_type="video/mp2t")
    member = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id="subject-fixture",
        member_reference="member-b",
    )
    assert member is not None
    assert member.body == _MANIFEST.encode("utf-8")
    assert member.content_type == "video/mp2t"


async def test_bearer_entry_read_returns_the_delivery_untouched(monkeypatch):
    """P276K (AMENDMENT VI): the header channel is withdrawn — the bearer entry
    read hands back exactly what the provider delivered, and nothing else."""

    calls = _wire(monkeypatch)
    delivery = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id="subject-fixture",
        member_reference=None,
    )
    assert delivery is not None
    assert delivery.body == _MANIFEST.encode("utf-8")
    assert calls["access_user"] == "subject-fixture"


async def test_the_token_path_runs_the_same_chain_and_rides_the_manifest(monkeypatch):
    calls = _wire(monkeypatch)
    delivery = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        member_reference=None,
        replay_token=_token(),
    )
    assert delivery is not None
    body = delivery.body.decode("utf-8")
    assert "media?member=member-b&replay_token=" in body
    assert 'URI="media?member=member-a&replay_token=' in body
    assert calls["access_user"] == "subject-fixture"
    assert calls["provider"]["learner_subject_id"] == "subject-fixture"

    # P276T: a member is opened with a token scoped to that member.
    _wire(monkeypatch, delivered_type="video/mp2t")
    segment = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        member_reference="member-b",
        replay_token=hls_playback_tokens.create_replay_member_token(
            replay_id="replay-fixture",
            user_id="subject-fixture",
            member_reference="member-b",
            expires_at=hls_playback_tokens.replay_member_token_expires_at(),
        ),
    )
    assert segment is not None
    assert segment.body == _MANIFEST.encode("utf-8")


async def test_refusals_are_none_and_carry_no_reason(monkeypatch):
    _wire(monkeypatch)

    wrong_replay = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        replay_token=_token(replay_id="another-replay"),
    )
    assert wrong_replay is None

    expired = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        replay_token=_token(
            expires_at=hls_playback_tokens.hls_token_expires_at()
            - timedelta(minutes=10)
        ),
    )
    assert expired is None

    foreign_type = hls_playback_tokens.create_hls_segment_token(
        media_asset_id="media-fixture",
        user_id="subject-fixture",
        lesson_id="lesson-fixture",
        session_id="session-fixture",
        segment_name="segment-fixture",
        expires_at=hls_playback_tokens.hls_token_expires_at(),
    )
    refused = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        replay_token=foreign_type,
    )
    assert refused is None


async def test_a_token_for_a_subject_outside_the_audience_is_refused(monkeypatch):
    _wire(monkeypatch)

    from app.services import classroom_projection_service

    async def refuse_that_subject(classroom_id, **kwargs):
        return _Access(kwargs.get("user_id") != "outsider-fixture")

    monkeypatch.setattr(
        classroom_projection_service, "read_classroom_access", refuse_that_subject
    )
    refused = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        replay_token=_token(user_id="outsider-fixture"),
    )
    assert refused is None


async def test_no_log_line_carries_the_token_value(monkeypatch, caplog):
    _wire(monkeypatch)
    caplog.set_level(logging.DEBUG)

    granted = _token()
    ok = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        replay_token=granted,
    )
    assert ok is not None

    denied_token = _token(replay_id="another-replay")
    denied = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        replay_token=denied_token,
    )
    assert denied is None

    joined = "\n".join(record.getMessage() for record in caplog.records)
    assert granted not in joined
    assert denied_token not in joined


def test_the_two_lesson_types_are_unchanged():
    expires = hls_playback_tokens.hls_token_expires_at()
    playlist = hls_playback_tokens.create_hls_playlist_token(
        media_asset_id="media-fixture",
        user_id="subject-fixture",
        lesson_id="lesson-fixture",
        session_id="session-fixture",
        expires_at=expires,
    )
    grant = hls_playback_tokens.validate_hls_playlist_token(
        media_asset_id="media-fixture", token=playlist
    )
    assert grant.lesson_id == "lesson-fixture"
    with pytest.raises(hls_playback_tokens.HlsPlaybackTokenError):
        hls_playback_tokens.validate_replay_playback_token(
            replay_id="replay-fixture", token=playlist
        )
