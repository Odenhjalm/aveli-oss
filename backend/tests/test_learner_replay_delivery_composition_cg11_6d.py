
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

from app.routes import classrooms as classroom_routes
from app.repositories import gathering_recording_media as media_repository
from app.services import learner_replay_delivery_composition as composition
from app.services import learner_replay_surface_service as surface
from app.services.gathering_recording_media_delivery import (
    DeliveryPurpose,
    RecordingMediaDeliveryAdapterFailure,
    RecordingMediaDeliveryRequest,
)
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database
from .test_canonical_gathering_replay_real_schema_cg11_2 import seed_ready_media
from .test_canonical_recording_media_delivery_rp4i import (
    _Resolver,
    _StorageGateway,
    _family,
)
from .test_learner_replay_delivery_seam_cg11_6d import (
    _allowed_access,
    _surface_answer,
)

pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture(autouse=True)
def _paid_membership_authority(monkeypatch):
    async def read_tier(_subject_id):
        return "paid"

    monkeypatch.setattr(surface, "read_current_membership_tier", read_tier, raising=False)


REPO_ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = REPO_ROOT / "backend" / "supabase" / "baseline_v2_slots.lock.json"
ADMIN = "postgresql://postgres:postgres@127.0.0.1:5432/postgres"


@contextmanager
def _full_lock_database():
    lock = json.loads(LOCK_PATH.read_text())
    name = f"aveli_cgd_{uuid4().hex[:10]}"
    conninfo = f"postgresql://postgres:postgres@127.0.0.1:5432/{name}"
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with psycopg.connect(conninfo, autocommit=True) as conn:
            baseline_v2._ensure_local_substrate(conn)
            for entry in lock["slots"]:
                conn.execute((REPO_ROOT / entry["path"]).read_text(encoding="utf-8"))
        yield conninfo
    finally:
        drop_scratch_database(ADMIN, name)


@pytest.fixture(scope="module")
def composition_database():
    with _full_lock_database() as conninfo:
        yield conninfo


@pytest.fixture
async def conn(composition_database):
    connection = await psycopg.AsyncConnection.connect(
        composition_database, row_factory=dict_row
    )
    try:
        yield connection
    finally:
        await connection.close()


@pytest.fixture(autouse=True)
def _seam_left_unwired():
    yield
    surface.reset_delivery_provider()


# --- Steg 3 ---
async def test_the_current_family_read_answers_only_for_ready_current_media(
    composition_database, conn
) -> None:
    lineage = await seed_ready_media(composition_database, conn)

    pair = await media_repository.load_current_delivery_family_ids(
        media_id=lineage.media_id, conn=conn
    )
    assert pair is not None
    family = await media_repository.load_delivery_family(
        media_id=lineage.media_id,
        processing_attempt_id=pair["processing_attempt_id"],
        output_family_id=pair["output_family_id"],
        conn=conn,
    )
    assert family is not None
    assert family["is_current"] is True
    assert family["entry_member_reference"]

    unknown = await media_repository.load_current_delivery_family_ids(
        media_id=str(uuid4()), conn=conn
    )
    assert unknown is None

    # Off `ready` the read answers nothing; restored, it answers the same
    # pair — the discipline is never relaxed for delivery's convenience.
    playback = await (
        await conn.execute(
            "select playback_object_path, playback_format"
            " from app.media_assets where id = %s::uuid",
            (lineage.media_id,),
        )
    ).fetchone()
    await conn.execute(
        "select set_config('app.canonical_worker_function_context', 'on', false)"
    )
    await conn.execute(
        "update app.media_assets set state = 'reconciliation_required'::app.media_state,"
        " playback_object_path = null, playback_format = null,"
        " recording_media_authority_version ="
        " recording_media_authority_version + 1,"
        " updated_at = now() where id = %s::uuid",
        (lineage.media_id,),
    )
    await conn.commit()
    parked = await media_repository.load_current_delivery_family_ids(
        media_id=lineage.media_id, conn=conn
    )
    assert parked is None

    await conn.execute(
        "select set_config('app.canonical_worker_function_context', 'on', false)"
    )
    await conn.execute(
        "update app.media_assets set state = 'ready'::app.media_state,"
        " playback_object_path = %s, playback_format = %s,"
        " recording_media_authority_version ="
        " recording_media_authority_version + 1,"
        " updated_at = now() where id = %s::uuid",
        (
            playback["playback_object_path"],
            playback["playback_format"],
            lineage.media_id,
        ),
    )
    await conn.commit()
    restored = await media_repository.load_current_delivery_family_ids(
        media_id=lineage.media_id, conn=conn
    )
    assert restored == pair


# --- Steg 4 ---
def _issue(authorizer: composition.LearnerReplayAudienceAuthorizer) -> object:
    return authorizer.issue(
        learner_subject_id="learner-a",
        classroom_id="classroom-a",
        replay_id="replay-a",
        media_id="media-1",
        processing_attempt_id="attempt-1",
        output_family_id="family-1",
    )


def _delivery_request(
    context: object,
    *,
    purpose: DeliveryPurpose = "governed_delivery",
    processing_attempt_id: str = "attempt-1",
) -> RecordingMediaDeliveryRequest:
    return RecordingMediaDeliveryRequest(
        media_id="media-1",
        processing_attempt_id=processing_attempt_id,
        output_family_id="family-1",
        purpose=purpose,
        authorization_context=context,
    )


async def test_the_audience_authorizer_refuses_wrong_purpose_foreign_context_and_replay() -> None:
    authorizer = composition.LearnerReplayAudienceAuthorizer()

    # The accept path returns None, the protocol's only yes.
    accepted = await authorizer.authorize(_delivery_request(_issue(authorizer)))
    assert accepted is None

    with pytest.raises(RecordingMediaDeliveryAdapterFailure) as wrong_purpose:
        await authorizer.authorize(
            _delivery_request(_issue(authorizer), purpose="readiness_probe")
        )
    assert wrong_purpose.value.outcome == "rejected"
    assert wrong_purpose.value.reason_code == (
        "recording_media_delivery_audience_capability_required"
    )

    with pytest.raises(RecordingMediaDeliveryAdapterFailure) as foreign:
        await authorizer.authorize(_delivery_request(object()))
    assert foreign.value.outcome == "rejected"
    assert foreign.value.reason_code == (
        "recording_media_delivery_audience_capability_required"
    )

    with pytest.raises(RecordingMediaDeliveryAdapterFailure) as lineage:
        await authorizer.authorize(
            _delivery_request(_issue(authorizer), processing_attempt_id="attempt-2")
        )
    assert lineage.value.outcome == "rejected"
    assert lineage.value.reason_code == (
        "recording_media_delivery_audience_capability_invalid"
    )

    # A capability minted by another authorizer instance is foreign here.
    stranger = composition.LearnerReplayAudienceAuthorizer()
    with pytest.raises(RecordingMediaDeliveryAdapterFailure) as unissued:
        await authorizer.authorize(_delivery_request(_issue(stranger)))
    assert unissued.value.reason_code == (
        "recording_media_delivery_audience_capability_invalid"
    )


async def test_an_audience_capability_is_single_use() -> None:
    authorizer = composition.LearnerReplayAudienceAuthorizer()
    capability = _issue(authorizer)

    assert await authorizer.authorize(_delivery_request(capability)) is None
    with pytest.raises(RecordingMediaDeliveryAdapterFailure) as replayed:
        await authorizer.authorize(_delivery_request(capability))
    assert replayed.value.outcome == "rejected"
    assert replayed.value.reason_code == (
        "recording_media_delivery_audience_capability_invalid"
    )


# --- Steg 6 ---
async def _fixture_family_ids(media_id: str):
    if media_id != "media-1":
        return None
    return {"processing_attempt_id": "attempt-1", "output_family_id": "family-1"}


def _fixture_provider(*, family=None):
    events: list[str] = []
    return composition.build_learner_replay_delivery_provider(
        family_ids_read=_fixture_family_ids,
        resolver=_Resolver(events, family if family is not None else _family()),
        storage_gateway=_StorageGateway(events),
    )


async def test_the_provider_delivers_relative_manifest_bytes_through_the_seam(
    monkeypatch, caplog
) -> None:
    _allowed_access(monkeypatch)
    _surface_answer(
        monkeypatch,
        reason_code=surface.REASON_PROJECTED,
        replay_id="replay-a",
        media_asset_id="media-1",
    )
    surface.install_delivery_provider(_fixture_provider())

    with caplog.at_level(logging.WARNING):
        delivered = await surface.read_media_delivery_for_subject(
            classroom_id="classroom-a",
            replay_id="replay-a",
            user_id="learner-a",
            subject_role="learner",
        )
    assert delivered is not None
    assert delivered.content_type == "application/vnd.apple.mpegurl"
    assert b"media?member=playlist-ref" in delivered.body
    assert b"aveli-media-member:" not in delivered.body
    assert all(
        record.getMessage() != surface.REASON_DELIVERY_UNWIRED
        for record in caplog.records
    )


async def test_every_media_refusal_collapses_to_none_through_the_seam(
    monkeypatch, caplog
) -> None:
    _allowed_access(monkeypatch)
    _surface_answer(
        monkeypatch,
        reason_code=surface.REASON_PROJECTED,
        replay_id="replay-a",
        media_asset_id="media-1",
    )

    # A family off `ready` is refused inside Media; the seam answers None and
    # the unwired warning stays silent — an installed provider that refuses
    # is a different state from an empty seam.
    surface.install_delivery_provider(
        _fixture_provider(family=_family(lifecycle_state="validating"))
    )
    with caplog.at_level(logging.WARNING):
        off_ready = await surface.read_media_delivery_for_subject(
            classroom_id="classroom-a",
            replay_id="replay-a",
            user_id="learner-a",
            subject_role="learner",
        )
    assert off_ready is None
    assert all(
        record.getMessage() != surface.REASON_DELIVERY_UNWIRED
        for record in caplog.records
    )

    # A media with no current pair has no delivery.
    _surface_answer(
        monkeypatch,
        reason_code=surface.REASON_PROJECTED,
        replay_id="replay-a",
        media_asset_id="media-2",
    )
    surface.install_delivery_provider(_fixture_provider())
    no_pair = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-a",
        replay_id="replay-a",
        user_id="learner-a",
        subject_role="learner",
    )
    assert no_pair is None

    # And without a proven subject the provider itself fails closed.
    provider = _fixture_provider()
    empty_subject = await provider(
        classroom_id="classroom-a",
        replay_id="replay-a",
        media_asset_id="media-1",
        learner_subject_id="",
    )
    assert empty_subject is None


async def test_no_forbidden_string_appears_in_delivered_bytes(monkeypatch) -> None:
    _allowed_access(monkeypatch)
    _surface_answer(
        monkeypatch,
        reason_code=surface.REASON_PROJECTED,
        replay_id="replay-a",
        media_asset_id="media-1",
    )
    provider = _fixture_provider()
    surface.install_delivery_provider(provider)

    manifest = await surface.read_media_delivery_for_subject(
        classroom_id="classroom-a",
        replay_id="replay-a",
        user_id="learner-a",
        subject_role="learner",
    )
    playlist = await provider(
        classroom_id="classroom-a",
        replay_id="replay-a",
        media_asset_id="media-1",
        learner_subject_id="learner-a",
        member_reference="playlist-ref",
    )
    segment = await provider(
        classroom_id="classroom-a",
        replay_id="replay-a",
        media_asset_id="media-1",
        learner_subject_id="learner-a",
        member_reference="segment-ref",
    )
    assert manifest is not None and playlist is not None and segment is not None
    captured = b"\n".join(
        (
            manifest.body,
            manifest.content_type.encode("utf-8"),
            playlist.body,
            playlist.content_type.encode("utf-8"),
            segment.body,
            segment.content_type.encode("utf-8"),
        )
    ).lower()
    # Gate row 2's string list, repeated in test form on everything the
    # composition emits (the fixture carries no bucket name and no endpoint
    # host to leak; the gate itself measures captured live bytes).
    for forbidden in (
        b"storage",
        b"supabase",
        b"livekit",
        b"x-amz-signature",
        b"http",
        b"token",
    ):
        assert forbidden not in captured, forbidden


# --- Steg 7 ---
async def test_an_eligible_learner_fetches_manifest_and_members_through_the_route(
    monkeypatch,
) -> None:
    from app.main import app
    from httpx import ASGITransport, AsyncClient

    from .test_canonical_recording_media_delivery_rp4i import _SEGMENT_BODY

    classroom_id = uuid4()
    replay_id = uuid4()
    _allowed_access(monkeypatch)
    _surface_answer(
        monkeypatch,
        reason_code=surface.REASON_PROJECTED,
        replay_id=str(replay_id),
        media_asset_id="media-1",
    )
    surface.install_delivery_provider(_fixture_provider())

    async def _entry_user():
        return {"id": "learner-a", "email": "l@example.com", "role": "learner"}

    app.dependency_overrides[
        classroom_routes.require_app_entry_or_replay_playback_token
    ] = _entry_user
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            base = f"/classrooms/{classroom_id}/replay/{replay_id}/media"

            manifest = await client.get(base)
            assert manifest.status_code == 200
            assert manifest.headers["content-type"].startswith(
                "application/vnd.apple.mpegurl"
            )
            assert b"media?member=playlist-ref" in manifest.content
            assert b"aveli-media-member:" not in manifest.content

            playlist = await client.get(base, params={"member": "playlist-ref"})
            assert playlist.status_code == 200
            assert playlist.headers["content-type"].startswith(
                "application/vnd.apple.mpegurl"
            )
            assert b"media?member=segment-ref" in playlist.content

            segment = await client.get(base, params={"member": "segment-ref"})
            assert segment.status_code == 200
            assert segment.headers["content-type"].startswith("video/mp2t")
            assert segment.content == _SEGMENT_BODY
    finally:
        app.dependency_overrides.clear()


async def test_every_refusal_on_the_member_step_is_a_plain_404(
    monkeypatch,
) -> None:
    from app.main import app
    from httpx import ASGITransport, AsyncClient

    classroom_id = uuid4()
    replay_id = uuid4()
    _allowed_access(monkeypatch)
    _surface_answer(
        monkeypatch,
        reason_code=surface.REASON_PROJECTED,
        replay_id=str(replay_id),
        media_asset_id="media-1",
    )
    surface.install_delivery_provider(_fixture_provider())

    async def _entry_user():
        return {"id": "learner-a", "email": "l@example.com", "role": "learner"}

    app.dependency_overrides[
        classroom_routes.require_app_entry_or_replay_playback_token
    ] = _entry_user
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            base = f"/classrooms/{classroom_id}/replay/{replay_id}/media"

            unknown_member = await client.get(base, params={"member": "missing-ref"})
            assert unknown_member.status_code == 404
            assert unknown_member.json()["detail"] == "classroom_not_found"

            # A composition refusal answers the same plain 404, member or not.
            _surface_answer(
                monkeypatch,
                reason_code=surface.REASON_MEDIA_NOT_READY,
                replay_id=None,
            )
            refused = await client.get(base, params={"member": "playlist-ref"})
            assert refused.status_code == 404
            assert refused.json()["detail"] == "classroom_not_found"

            # And so does the unwired seam: byte-identical answers for the
            # learner, in every state.
            surface.reset_delivery_provider()
            unwired = await client.get(base, params={"member": "playlist-ref"})
            assert unwired.status_code == 404
            assert unwired.json()["detail"] == "classroom_not_found"
            assert unwired.content == refused.content == unknown_member.content
    finally:
        app.dependency_overrides.clear()


# --- Steg 8 ---
async def test_an_unconfigured_storage_installs_a_refusing_provider_with_its_own_code(
    monkeypatch, caplog
) -> None:
    """Measured by the activation act: `RecordingSourceS3Settings` refuses to
    exist while the `RECORDING_SOURCE_S3_*` / `RECORDING_MEDIA_S3_BUCKET`
    settings are empty, which is every local process. The unconditional
    activation call must not take such a process down, and its seam must
    read as neither unwired nor as an audience refusal: a third state, with
    its own subject-free line."""

    from app.services.recording_source_object_storage import (
        RecordingSourceObjectStorageError,
    )

    def _no_container():
        raise RecordingSourceObjectStorageError(
            "reconciliation_required",
            "artifact_source_object_storage_not_configured",
        )

    monkeypatch.setattr(composition, "_protected_media_storage", _no_container)
    _allowed_access(monkeypatch)
    _surface_answer(
        monkeypatch,
        reason_code=surface.REASON_PROJECTED,
        replay_id="replay-a",
        media_asset_id="media-1",
    )

    with caplog.at_level(logging.WARNING):
        provider = composition.build_learner_replay_delivery_provider()
        surface.install_delivery_provider(provider)
        assert surface.delivery_provider_installed() is True
        delivered = await surface.read_media_delivery_for_subject(
            classroom_id="classroom-a",
            replay_id="replay-a",
            user_id="learner-a",
            subject_role="learner",
        )
    assert delivered is None
    messages = [record.getMessage() for record in caplog.records]
    # Once at build, once per refused delivery — and never the unwired code.
    assert messages.count(composition.REASON_DELIVERY_STORAGE_UNCONFIGURED) == 2
    assert surface.REASON_DELIVERY_UNWIRED not in messages
    storage_lines = [
        record
        for record in caplog.records
        if record.getMessage() == composition.REASON_DELIVERY_STORAGE_UNCONFIGURED
    ]
    for record in storage_lines:
        assert "learner-a" not in record.getMessage()
        assert "classroom-a" not in record.getMessage()
        assert "replay-a" not in record.getMessage()


def test_the_startup_composition_installs_the_provider_exactly_once() -> None:

    main_source = (REPO_ROOT / "backend" / "app" / "main.py").read_text(
        encoding="utf-8"
    )
    lifespan = main_source.partition("async def lifespan(")[2].partition(
        "\ndef _origin_is_allowed("
    )[0]
    assert lifespan.count("install_delivery_provider(") == 1
    assert lifespan.count("build_learner_replay_delivery_provider(") == 1
    outside = main_source.replace(lifespan, "")
    assert "install_delivery_provider(" not in outside
    assert "_delivery_provider =" not in main_source
    # Before the first request is served: the call precedes the bootstrap
    # task, which is what readiness waits on.
    assert lifespan.index("install_delivery_provider(") < lifespan.index(
        "_BOOTSTRAP_TASK = asyncio.create_task("
    )
