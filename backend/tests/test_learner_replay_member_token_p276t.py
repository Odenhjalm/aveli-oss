"""P276T — the per-member proof that must last a whole playback, and the edge.

A Replay is VOD: its playlist is fetched once and its segments pulled from that
one fetch for the whole playback, and Safari's native HLS can refresh nothing
mid-play. So the member proof is minted per member — replay, subject *and*
member reference — with the Replay's own lifetime, measured before chosen.

No token value ever reaches an assertion message or a log line.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import uuid

import httpx
import pytest

from app import db
from app.auth import create_access_token
from app.main import app
from app.repositories import learner_replay_read
from app.routes import classrooms as classroom_routes
from app.services import hls_playback_tokens
from app.services import learner_replay_surface_service as surface


pytestmark = pytest.mark.anyio("asyncio")

_MANIFEST = (
    "#EXTM3U\n"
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
    from app.services import classroom_projection_service

    async def read_classroom_access(classroom_id, **kwargs):
        return _Access(True)

    async def list_candidates(*, classroom_id, replay_id=None, conn=None):
        return [{"replay_id": replay_id}]

    async def evaluate_candidate(**_kwargs):
        return surface._CandidateEvaluation(
            item=type("Item", (), {"media_asset_id": "media-fixture"})()
        )

    async def provider(**kwargs):
        return surface.LearnerReplayMediaDelivery(
            body=_MANIFEST.encode("utf-8"), content_type=delivered_type
        )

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


def _member_token(
    member="member-a", replay="replay-fixture", user="subject-fixture", **kw
):
    return hls_playback_tokens.create_replay_member_token(
        replay_id=replay,
        user_id=user,
        member_reference=member,
        expires_at=kw.get("expires_at")
        or hls_playback_tokens.replay_member_token_expires_at(),
    )


def _entry_token():
    return hls_playback_tokens.create_replay_playback_token(
        replay_id="replay-fixture",
        user_id="subject-fixture",
        expires_at=hls_playback_tokens.hls_token_expires_at(),
    )


def test_the_ttl_is_the_replays_own_and_measured():
    assert hls_playback_tokens.REPLAY_MEMBER_TOKEN_TTL_SECONDS == 180 * 60
    assert hls_playback_tokens.HLS_PLAYBACK_TOKEN_TTL_SECONDS == 5 * 60


def test_the_expiry_boundary_with_an_injected_clock():
    minted_at = datetime(2026, 9, 1, 12, 0, tzinfo=timezone.utc)
    expires_at = hls_playback_tokens.replay_member_token_expires_at(now=minted_at)
    token = _member_token(expires_at=expires_at)

    before = hls_playback_tokens.validate_replay_member_token(
        replay_id="replay-fixture",
        member_reference="member-a",
        token=token,
        now=expires_at - timedelta(seconds=1),
    )
    assert before.member_reference == "member-a"
    with pytest.raises(hls_playback_tokens.HlsPlaybackTokenError):
        hls_playback_tokens.validate_replay_member_token(
            replay_id="replay-fixture",
            member_reference="member-a",
            token=token,
            now=expires_at + timedelta(seconds=1),
        )


async def test_the_manifest_carries_one_token_per_member(monkeypatch):
    _wire(monkeypatch)
    delivery = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        member_reference=None,
        replay_token=_entry_token(),
    )
    assert delivery is not None
    lines = delivery.body.decode("utf-8").split("\n")
    attribute = next(line for line in lines if line.startswith("#EXT-X-MEDIA"))
    bare = next(line for line in lines if line.startswith("media?member=member-b"))
    token_a = attribute.split("&replay_token=", 1)[1].rstrip('"')
    token_b = bare.split("&replay_token=", 1)[1]
    grant_a = hls_playback_tokens.validate_replay_member_token(
        replay_id="replay-fixture", member_reference="member-a", token=token_a
    )
    grant_b = hls_playback_tokens.validate_replay_member_token(
        replay_id="replay-fixture", member_reference="member-b", token=token_b
    )
    assert grant_a.user_id == grant_b.user_id == "subject-fixture"
    assert token_a != token_b


async def test_a_token_for_member_a_is_refused_for_member_b(monkeypatch):
    _wire(monkeypatch, delivered_type="video/mp2t")
    refused = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        member_reference="member-b",
        replay_token=_member_token(member="member-a"),
    )
    assert refused is None
    granted = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        member_reference="member-a",
        replay_token=_member_token(member="member-a"),
    )
    assert granted is not None


async def test_member_tokens_for_the_wrong_replay_subject_or_type_are_refused(
    monkeypatch,
):
    _wire(monkeypatch, delivered_type="video/mp2t")

    wrong_replay = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        member_reference="member-a",
        replay_token=_member_token(replay="another-replay"),
    )
    assert wrong_replay is None

    from app.services import classroom_projection_service

    async def refuse_outsider(classroom_id, **kwargs):
        return _Access(kwargs.get("user_id") != "outsider-fixture")

    monkeypatch.setattr(
        classroom_projection_service, "read_classroom_access", refuse_outsider
    )
    wrong_subject = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        member_reference="member-a",
        replay_token=_member_token(user="outsider-fixture"),
    )
    assert wrong_subject is None

    # The replay-scoped entry token is a foreign type on a member fetch.
    foreign = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-fixture",
        replay_id="replay-fixture",
        user_id=None,
        member_reference="member-a",
        replay_token=_entry_token(),
    )
    assert foreign is None


async def test_no_log_line_carries_a_member_token_value(monkeypatch, caplog):
    _wire(monkeypatch, delivered_type="video/mp2t")
    caplog.set_level(logging.DEBUG)
    good = _member_token()
    bad = _member_token(member="member-b")
    assert (
        await surface.read_media_delivery_for_subject(
            classroom_id="classroom-fixture",
            replay_id="replay-fixture",
            user_id=None,
            member_reference="member-a",
            replay_token=good,
        )
        is not None
    )
    assert (
        await surface.read_media_delivery_for_subject(
            classroom_id="classroom-fixture",
            replay_id="replay-fixture",
            user_id=None,
            member_reference="member-a",
            replay_token=bad,
        )
        is None
    )
    joined = "\n".join(record.getMessage() for record in caplog.records)
    assert good not in joined
    assert bad not in joined


async def _register_entry_user() -> tuple[str, str]:
    """A real user who passes app entry: onboarding completed, membership active."""

    user_id = str(uuid.uuid4())
    async with db.pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO auth.users (id, email, encrypted_password, created_at, updated_at)
                VALUES (%s::uuid, %s, %s, now(), now())
                """,
                (user_id, f"p276t-{user_id[:8]}@example.test", "test-hash"),
            )
            await cur.execute(
                """
                INSERT INTO app.auth_subjects (user_id, onboarding_state, role)
                VALUES (%s::uuid, 'completed', 'learner')
                """,
                (user_id,),
            )
            await cur.execute(
                """
                INSERT INTO app.profiles (user_id, display_name, bio, avatar_media_id, created_at, updated_at)
                VALUES (%s::uuid, %s, null, null, now(), now())
                """,
                (user_id, "P276T learner"),
            )
            await cur.execute(
                (
                    '\n'
                    '                INSERT INTO app.memberships (membership_id, user_id, status, effective_at, source,'
                    ' created_at, updated_at)\n'
                    "                VALUES (%s::uuid, %s::uuid, 'active', now(), 'purchase', now(), now())\n"
                    '                '
                ),
                (str(uuid.uuid4()), user_id),
            )
            await conn.commit()
    return user_id, create_access_token(user_id)


async def test_the_production_branch_runs_the_real_bearer_chain(monkeypatch):
    """No override anywhere: a real bearer through `get_current_user` and
    `require_app_entry`, then the surface service with that subject."""

    user_id, bearer = await _register_entry_user()
    seen: dict[str, object] = {}

    async def echo_subject(**kwargs):
        seen.update(kwargs)
        return surface.LearnerReplayMediaDelivery(
            body=b"#EXTM3U\n", content_type="application/vnd.apple.mpegurl"
        )

    monkeypatch.setattr(surface, "read_media_delivery_for_subject", echo_subject)
    assert (
        classroom_routes.require_app_entry_or_replay_playback_token
        not in app.dependency_overrides
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        path = f"/classrooms/{uuid.uuid4()}/replay/{uuid.uuid4()}/media"
        granted = await client.get(path, headers={"Authorization": f"Bearer {bearer}"})
        assert granted.status_code == 200
        assert granted.content == b"#EXTM3U\n"
        assert seen["user_id"] == user_id
        assert seen["replay_token"] is None

        # The framework's own refusal when no bearer and no token is present.
        unauthenticated = await client.get(path)
        assert unauthenticated.status_code == 401
        assert unauthenticated.json() == {"detail": "Not authenticated"}
        assert unauthenticated.headers["www-authenticate"] == "Bearer"

        # `get_current_user`'s own refusal when the bearer resolves to nobody.
        garbage = await client.get(
            path, headers={"Authorization": "Bearer not-a-token"}
        )
        assert garbage.status_code == 401
        assert garbage.json() == {"detail": "unauthenticated"}


def test_the_route_reads_no_dependency_overrides_in_production_code():
    from pathlib import Path

    source = Path(classroom_routes.__file__).read_text(encoding="utf-8")
    assert "request.app.dependency_overrides" not in source
