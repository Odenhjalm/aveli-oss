
from __future__ import annotations

import ast
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from app.repositories import gathering_conversations as conversation_repo
from app.schemas import gathering_conversations as schemas
from app.services import gathering_conversation_service as service
from app.services import live_conversation_delivery_service as delivery_service

from tests.test_gathering_conversation_identity_l4s1 import (  # noqa: E402
    OPEN_BROADCAST_WINDOW,
    _isolated_gathering_conversation_database,
    _open,
    _pinned_pools,
    _seed_shared_gathering,
)

# A boundary a module *states* must not read as the boundary being crossed, so
# source-level assertions below are made against executable code only.
from tests.test_live_conversation_fan_out_delivery_l4s3 import (  # noqa: E402
    _executable_source,
)


pytestmark = pytest.mark.anyio("asyncio")

ROOT_DIR = Path(__file__).resolve().parents[2]
DELIVERY_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_delivery_service.py"
)
REPO_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "repositories" / "gathering_conversations.py"
)

RESOLVED_AVATAR_URL = "https://media.aveli.test/profile/rut.jpg"


@pytest.fixture(scope="module")
def isolated_database():
    with _isolated_gathering_conversation_database() as database_conninfo:
        yield database_conninfo


# --- Seeding the shipped profile projection ---------------------------------


def _seed_profile(
    database_conninfo: str,
    *,
    subject_id: str,
    display_name: str | None,
    with_avatar: bool = False,
) -> str | None:
    """A profile row exactly as the app already writes one.

    When an avatar is asked for, the published placement the shipped
    `profiles_avatar_projection_contract` trigger requires is seeded too, so the
    avatar under test is one the app itself would accept — not a value forced
    past its own constraint.
    """
    media_asset_id: str | None = None
    with psycopg.connect(database_conninfo, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "insert into app.profiles (user_id, display_name) values "
                "(%s::uuid, %s)",
                (subject_id, display_name),
            )
            if not with_avatar:
                return None

            media_asset_id = str(uuid4())
            cur.execute(
                """
                insert into app.media_assets (
                  id, media_type, purpose, original_object_path, ingest_format,
                  playback_object_path, playback_format, state
                ) values (
                  %s::uuid, 'image'::app.media_type,
                  'profile_media'::app.media_purpose,
                  %s, 'jpg', %s, 'jpg', 'ready'::app.media_state
                )
                """,
                (
                    media_asset_id,
                    f"profile/{media_asset_id}/original.jpg",
                    f"profile/{media_asset_id}/playback.jpg",
                ),
            )
            cur.execute(
                """
                insert into app.profile_media_placements (
                  subject_user_id, media_asset_id, visibility
                ) values (
                  %s::uuid, %s::uuid,
                  'published'::app.profile_media_visibility
                )
                """,
                (subject_id, media_asset_id),
            )
            cur.execute(
                "update app.profiles set avatar_media_id = %s::uuid "
                "where user_id = %s::uuid",
                (media_asset_id, subject_id),
            )
    return media_asset_id


def _tombstone_subject(database_conninfo: str, *, subject_id: str) -> None:
    """Account deletion's own end state, as its executor leaves it.

    The auth subject is tombstoned and the profile anonymized — the exact shape
    `account_deletion` writes: an anonymized display name and no avatar.
    """
    with psycopg.connect(database_conninfo, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                update app.auth_subjects
                   set deletion_state = 'tombstoned'::app.auth_subject_deletion_state,
                       deletion_requested_at = now(),
                       tombstoned_at = now()
                 where user_id = %s::uuid
                """,
                (subject_id,),
            )
            cur.execute(
                """
                update app.profiles
                   set avatar_media_id = null,
                       display_name = 'Borttaget konto',
                       deletion_state = 'anonymized'::app.profile_deletion_state,
                       anonymized_at = now(),
                       anonymized_display_name = 'Borttaget konto'
                 where user_id = %s::uuid
                """,
                (subject_id,),
            )


def _stub_avatar_resolution(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record which media ids reach the shipped avatar resolver, and answer one.

    The resolver itself is the app's one media path and is not under test here;
    what is under test is *what it is asked about* — which must be the media id
    the profile projection carries and nothing else — and that its answer is
    what the projection renders, unaltered.
    """
    asked: list[str] = []

    async def _resolve(media_asset_id):  # noqa: ANN001
        asked.append(str(media_asset_id))
        return RESOLVED_AVATAR_URL

    monkeypatch.setattr(
        service.profile_media,
        "resolve_profile_avatar_photo_url",
        _resolve,
    )
    return asked


async def _accept(conn, *, gathering_id: str, subject_id: str, body: str):  # noqa: ANN001
    return await service.accept_message(
        gathering_id=gathering_id,
        subject_id=subject_id,
        payload=schemas.GatheringConversationAcceptMessageRequest(message_body=body),
        broadcast_window=OPEN_BROADCAST_WINDOW,
    )


# --- The display is projected, never invented -------------------------------


async def test_the_projection_carries_the_authors_name_and_avatar(
    isolated_database, monkeypatch
) -> None:
    """The surface renders identity it was given (C1 §6).

    Before this slice the projection carried `author_subject_id` and nothing a
    reader could be shown, which is why the shipped surface fell back to a
    hardcoded label. The name and avatar are resolved here now, out of the
    shipped `app.profiles` projection and the shipped media path.
    """
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    media_asset_id = _seed_profile(
        isolated_database,
        subject_id=learner_id,
        display_name="Rut Elev",
        with_avatar=True,
    )
    asked = _stub_avatar_resolution(monkeypatch)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Kan du ta det igen?",
            )
            await conn.commit()

        display = accepted.message.author_display
        assert str(accepted.message.author_subject_id) == learner_id
        assert accepted.message.author_state == "active"
        frame = delivery_service.build_delivery_frame(
            gathering_id=fixture.gathering_id, message=accepted.message
        )
        assert frame["message"]["author_subject_id"] == learner_id
        assert frame["message"]["author_state"] == "active"
        assert display.display_name == "Rut Elev"
        assert display.avatar_url == RESOLVED_AVATAR_URL
        # The avatar the projection carries is the one the *profile* points at:
        # the resolver was asked about that media asset and no other.
        assert asked == [media_asset_id]
    finally:
        await conn.close()


async def test_an_unnamed_author_falls_back_to_backend_owned_text(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    _seed_profile(isolated_database, subject_id=learner_id, display_name=None)
    asked = _stub_avatar_resolution(monkeypatch)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Tack.",
            )
            await conn.commit()

        display = accepted.message.author_display
        assert display.display_name == service.AUTHOR_DISPLAY_NAME_FALLBACK
        assert display.display_name == "Deltagare"
        assert display.avatar_url is None
        # No avatar to resolve is not an avatar to invent: nothing was asked.
        assert asked == []
    finally:
        await conn.close()


async def test_an_author_without_a_profile_row_still_reaches_the_surface(
    isolated_database, monkeypatch
) -> None:
    # A subject with no profile projection at all is the same case as an unnamed
    # one, and it must not produce a message with no author to show.
    fixture = _seed_shared_gathering(isolated_database)
    _stub_avatar_resolution(monkeypatch)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
                body="Vi börjar.",
            )
            await conn.commit()

        assert accepted.message.author_display.display_name == "Deltagare"
        assert accepted.message.author_display.avatar_url is None
    finally:
        await conn.close()


# --- A deleted account never comes back -------------------------------------


async def test_a_tombstoned_author_is_rendered_anonymized(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    _seed_profile(
        isolated_database,
        subject_id=learner_id,
        display_name="Rut Elev",
        with_avatar=True,
    )

    _stub_avatar_resolution(monkeypatch)
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Jag lämnar snart.",
            )
            await conn.commit()
        assert accepted.message.author_display.display_name == "Rut Elev"

        _tombstone_subject(isolated_database, subject_id=learner_id)
        asked = _stub_avatar_resolution(monkeypatch)

        with _pinned_pools(monkeypatch, conn):
            projection = await service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
            await conn.commit()

        message = projection.messages[0]
        assert message.author_state == "tombstoned"
        assert message.author_subject_id is None
        frame = delivery_service.build_delivery_frame(
            gathering_id=fixture.gathering_id, message=message
        )
        assert frame["message"]["author_subject_id"] is None
        assert frame["message"]["author_state"] == "tombstoned"
        assert message.author_display.display_name == "Borttaget konto"
        assert message.author_display.display_name == (
            service.TOMBSTONED_AUTHOR_DISPLAY_NAME
        )
        assert message.author_display.avatar_url is None
        # The original name is nowhere in what a surface receives.
        assert "Rut Elev" not in projection.model_dump_json()
        # And the deleted account's avatar was never even looked up.
        assert asked == []
        # The message itself is still there, in its own position.
        assert message.message_sequence == 1
        assert message.message_body == "Jag lämnar snart."
    finally:
        await conn.close()


def test_the_projection_shape_refuses_a_tombstoned_author_with_an_identity() -> None:
    # The rule is a shape, not only a query: a projection item that names or
    # pictures a tombstoned author cannot be constructed at all.
    with pytest.raises(Exception):
        schemas.GatheringConversationMessageProjection(
            message_id=str(uuid4()),
            message_sequence=1,
            author_subject_id=None,
            author_state="tombstoned",
            author_display=schemas.GatheringConversationAuthorDisplayProjection(
                display_name="Borttaget konto",
                avatar_url=RESOLVED_AVATAR_URL,
            ),
            visibility_state="accepted",
            message_body="kvar i ordningen",
            created_at="2026-08-04T12:00:00+00:00",
            updated_at="2026-08-04T12:00:00+00:00",
        )

    with pytest.raises(Exception):
        schemas.GatheringConversationMessageProjection(
            message_id=str(uuid4()),
            message_sequence=1,
            author_subject_id=str(uuid4()),
            author_state="tombstoned",
            author_display=schemas.GatheringConversationAuthorDisplayProjection(
                display_name="Borttaget konto",
            ),
            visibility_state="accepted",
            message_body="kvar i ordningen",
            created_at="2026-08-04T12:00:00+00:00",
            updated_at="2026-08-04T12:00:00+00:00",
        )


def test_the_display_projection_refuses_a_blank_name() -> None:
    # A blank name is the one thing that would send a surface looking for a
    # label of its own.
    with pytest.raises(Exception):
        schemas.GatheringConversationAuthorDisplayProjection(display_name="   ")


# --- No per-Classroom divergence, no order or read-state change -------------


async def test_the_display_is_the_same_in_every_eligible_classroom(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(
        isolated_database,
        classroom_count=2,
        learner_count=2,
    )
    author_id = fixture.learner_ids[0]
    other_learner_id = fixture.learner_ids[1]
    _seed_profile(
        isolated_database,
        subject_id=author_id,
        display_name="Rut Elev",
        with_avatar=True,
    )
    _stub_avatar_resolution(monkeypatch)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=author_id,
                body="Hej från ett klassrum.",
            )
            await conn.commit()

            first = await service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=author_id,
            )
            second = await service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=other_learner_id,
            )
            await conn.commit()

        assert [m.author_display for m in first.messages] == [
            m.author_display for m in second.messages
        ]
        assert first.messages[0].author_display.display_name == "Rut Elev"
        assert first.messages[0].author_display.avatar_url == RESOLVED_AVATAR_URL
    finally:
        await conn.close()


async def test_enrichment_changes_no_order_and_no_read_state(
    isolated_database, monkeypatch
) -> None:
    # Enrichment answers "who wrote this". It is asserted here that it answers
    # nothing else: the canonical order and the subject's read position are
    # exactly what they were before an author had a face.
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    _seed_profile(
        isolated_database,
        subject_id=learner_id,
        display_name="Rut Elev",
        with_avatar=True,
    )
    _stub_avatar_resolution(monkeypatch)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            for body in ("Ett", "Två", "Tre"):
                await _accept(
                    conn,
                    gathering_id=fixture.gathering_id,
                    subject_id=learner_id,
                    body=body,
                )
            projection = await service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
            await conn.commit()

        assert [m.message_sequence for m in projection.messages] == [1, 2, 3]
        assert [m.message_body for m in projection.messages] == ["Ett", "Två", "Tre"]
        # The teacher has read nothing, so all three are unread — the same
        # answer the read state gave before the display existed.
        assert projection.summary.unread_count == 3
        assert projection.summary.latest_message_sequence == 3
    finally:
        await conn.close()


async def test_one_author_is_resolved_once_however_many_messages(
    isolated_database, monkeypatch
) -> None:
    # The enrichment reads per distinct avatar, not per message, so a talkative
    # author costs one resolution and a projection compose stays bounded.
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    media_asset_id = _seed_profile(
        isolated_database,
        subject_id=learner_id,
        display_name="Rut Elev",
        with_avatar=True,
    )
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            _stub_avatar_resolution(monkeypatch)
            for body in ("Ett", "Två", "Tre", "Fyra"):
                await _accept(
                    conn,
                    gathering_id=fixture.gathering_id,
                    subject_id=learner_id,
                    body=body,
                )
            asked = _stub_avatar_resolution(monkeypatch)
            projection = await service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
            await conn.commit()

        assert len(projection.messages) == 4
        assert asked == [media_asset_id]
    finally:
        await conn.close()


# --- What is projected is what is delivered ---------------------------------


async def test_the_delivered_frame_carries_the_display_the_projection_resolved(
    isolated_database, monkeypatch
) -> None:
    """The register is fed by delivery, so the display travels with the message.

    Delivery resolves nothing: the frame reads the projection it was handed, so
    the name and avatar a socket receives are the acceptance point's answer.
    """
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    _seed_profile(
        isolated_database,
        subject_id=learner_id,
        display_name="Rut Elev",
        with_avatar=True,
    )
    _stub_avatar_resolution(monkeypatch)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Hörs jag?",
            )
            await conn.commit()
    finally:
        await conn.close()

    frame = delivery_service.build_delivery_frame(
        gathering_id=fixture.gathering_id,
        message=accepted.message,
    )
    assert frame["message"]["author_display"] == {
        "display_name": "Rut Elev",
        "avatar_url": RESOLVED_AVATAR_URL,
    }


def test_delivery_resolves_no_identity_of_its_own() -> None:
    # The frame builder reads the projection and nothing else. Delivery imports
    # no profile, media, or repository module, so it could not resolve an
    # identity even if a frame were built without one — and CPWM v3 §4's "no
    # database read per delivery" stays true after the enrichment.
    tree = ast.parse(DELIVERY_SOURCE_PATH.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
        elif isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)

    for forbidden in ("profile_media", "repositories", "profiles", "db"):
        assert not any(forbidden in module for module in imported)


def test_the_author_display_read_is_gated_on_the_same_tombstone_condition() -> None:
    # Both display columns are selected under the same active-subject test as
    # the author anchor, so a deleted account's name and avatar are never read
    # in the first place. This is asserted on the SQL because it is the layer
    # that decides what leaves the database.
    columns = conversation_repo._MESSAGE_PROJECTION_COLUMNS
    gate = "coalesce(subject.deletion_state::text, 'active') = 'active'"

    for anchor in (
        "author_subject_id",
        "author_state",
        "author_display_name",
        "author_avatar_media_id",
    ):
        assert f"end as {anchor}" in columns

    # Four gated cases: the anchor, the state, the name and the avatar.
    assert columns.count(gate) == 4
    assert "author_profile.display_name" in columns
    assert "author_profile.avatar_media_id" in columns


def test_no_classroom_takes_part_in_resolving_the_display() -> None:
    joins = conversation_repo._MESSAGE_AUTHOR_JOINS
    columns = conversation_repo._MESSAGE_PROJECTION_COLUMNS

    assert "classroom" not in joins.lower()
    assert "classroom" not in columns.lower()
    assert "app.classroom" not in _executable_source(REPO_SOURCE_PATH)
