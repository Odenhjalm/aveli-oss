from __future__ import annotations

from uuid import UUID

import pytest

from app.services import special_offer_composite_service
from app.services import special_offer_output_versioning

pytestmark = pytest.mark.anyio("asyncio")

OFFER_ID = UUID("00000000-0000-0000-0000-000000000444")
MEDIA_ID = UUID("00000000-0000-0000-0000-000000000555")
STATE_HASH = "a" * 64


class _InsertOutputCursor:
    rowcount = 1

    def __init__(self, conn: "_InsertOutputConnection") -> None:
        self.conn = conn

    async def __aenter__(self) -> "_InsertOutputCursor":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False

    async def execute(self, query: str, params: tuple[object, ...]) -> None:
        self.conn.query = query
        self.conn.params = params

    async def fetchone(self) -> dict[str, object]:
        return {
            "id": UUID(int=999),
            "special_offer_id": OFFER_ID,
            "media_asset_id": MEDIA_ID,
            "state_hash": STATE_HASH,
            "compositor_version": self.conn.params[3],
            "output_width": self.conn.params[4],
            "output_height": self.conn.params[5],
            "source_art_generation_id": self.conn.params[6],
            "rendered_facts_hash": self.conn.params[7],
            "rendered_facts_hash_version": self.conn.params[8],
        }


class _InsertOutputConnection:
    query: str = ""
    params: tuple[object, ...] = ()

    def cursor(self, *args, **kwargs) -> _InsertOutputCursor:
        return _InsertOutputCursor(self)


async def test_legacy_output_creation_persists_explicit_historical_metadata() -> None:
    conn = _InsertOutputConnection()

    row = await special_offer_composite_service._insert_active_output(
        conn,
        special_offer_id=str(OFFER_ID),
        media_asset_id=str(MEDIA_ID),
        state_hash=STATE_HASH,
        output_spec=special_offer_output_versioning.LANDSCAPE_LUXURY_V1,
    )

    assert "compositor_version" in conn.query
    assert "output_width" in conn.query
    assert "output_height" in conn.query
    assert "source_art_generation_id" in conn.query
    assert conn.params[3:] == (
        "landscape_luxury_v1",
        1600,
        1000,
        None,
        None,
        None,
    )
    assert row["compositor_version"] == "landscape_luxury_v1"
    assert row["output_width"] == 1600
    assert row["output_height"] == 1000
    assert row["source_art_generation_id"] is None


async def test_hybrid_output_creation_persists_source_art_linkage() -> None:
    conn = _InsertOutputConnection()
    source_art_generation_id = UUID("00000000-0000-0000-0000-000000000777")

    row = await special_offer_composite_service._insert_active_output(
        conn,
        special_offer_id=str(OFFER_ID),
        media_asset_id=str(MEDIA_ID),
        state_hash=STATE_HASH,
        output_spec=special_offer_output_versioning.LANDSCAPE_LUXURY_HYBRID_V1,
        source_art_generation_id=str(source_art_generation_id),
    )

    assert conn.params[3:] == (
        "landscape_luxury_hybrid_v1",
        1600,
        1000,
        str(source_art_generation_id),
        None,
        None,
    )
    assert row["compositor_version"] == "landscape_luxury_hybrid_v1"
    assert row["source_art_generation_id"] == str(source_art_generation_id)


async def test_current_hybrid_output_persists_rendered_facts_evidence() -> None:
    conn = _InsertOutputConnection()
    rendered_hash = "b" * 64

    row = await special_offer_composite_service._insert_active_output(
        conn,
        special_offer_id=str(OFFER_ID),
        media_asset_id=str(MEDIA_ID),
        state_hash=STATE_HASH,
        output_spec=special_offer_output_versioning.LANDSCAPE_LUXURY_HYBRID_V1,
        source_art_generation_id=str(UUID(int=777)),
        rendered_facts_hash=rendered_hash,
        rendered_facts_hash_version="special_offer_composite_rendered_facts_v1",
    )

    assert row["rendered_facts_hash"] == rendered_hash
    assert row["rendered_facts_hash_version"] == (
        "special_offer_composite_rendered_facts_v1"
    )


def test_output_version_constants_encode_hybrid_canonical_runtime() -> None:
    assert (
        special_offer_output_versioning.CANONICAL_SPECIAL_OFFER_OUTPUT_SPEC
        == special_offer_output_versioning.LANDSCAPE_LUXURY_HYBRID_V1
    )
    assert (
        special_offer_output_versioning.CURRENT_COMPOSITOR_OUTPUT_SPEC
        == special_offer_output_versioning.LANDSCAPE_LUXURY_HYBRID_V1
    )
    assert (
        special_offer_output_versioning.RUNTIME_REQUIRED_OUTPUT_SPEC
        == special_offer_output_versioning.LANDSCAPE_LUXURY_HYBRID_V1
    )
    assert (
        special_offer_output_versioning.CAMPAIGN_REQUIRED_OUTPUT_SPEC
        == special_offer_output_versioning.LANDSCAPE_LUXURY_HYBRID_V1
    )
    assert special_offer_output_versioning.LANDSCAPE_LUXURY_V1.aspect_ratio == 1.6
    assert (
        special_offer_output_versioning.LANDSCAPE_LUXURY_HYBRID_V1.aspect_ratio
        == 1.6
    )


def test_hybrid_output_is_runtime_current_only_with_current_source_art_binding() -> (
    None
):
    source_art_generation_id = UUID("00000000-0000-0000-0000-000000000777")
    row = {
        "compositor_version": "landscape_luxury_hybrid_v1",
        "output_width": 1600,
        "output_height": 1000,
        "source_art_generation_id": str(source_art_generation_id),
        "active_source_art_generation_id": str(source_art_generation_id),
    }

    assert (
        special_offer_output_versioning.output_matches_runtime_currentness(row) is True
    )

    missing_source = dict(row)
    missing_source["source_art_generation_id"] = None
    assert (
        special_offer_output_versioning.output_matches_runtime_currentness(
            missing_source
        )
        is False
    )

    legacy = dict(row)
    legacy["compositor_version"] = "landscape_luxury_v1"
    legacy["source_art_generation_id"] = None
    assert (
        special_offer_output_versioning.output_matches_runtime_currentness(legacy)
        is False
    )

    row["active_source_art_generation_id"] = str(UUID(int=778))

    assert (
        special_offer_output_versioning.output_matches_runtime_currentness(row) is False
    )


def test_campaign_success_requires_hybrid_spec_and_source_art_linkage() -> None:
    source_art_generation_id = UUID("00000000-0000-0000-0000-000000000777")
    valid = {
        "compositor_version": "landscape_luxury_hybrid_v1",
        "output_width": 1600,
        "output_height": 1000,
        "source_art_generation_id": str(source_art_generation_id),
    }

    assert special_offer_output_versioning.output_matches_campaign_success(valid)

    legacy = dict(valid)
    legacy["compositor_version"] = "landscape_luxury_v1"
    assert not special_offer_output_versioning.output_matches_campaign_success(legacy)

    missing_source = dict(valid)
    missing_source["source_art_generation_id"] = None
    assert not special_offer_output_versioning.output_matches_campaign_success(
        missing_source
    )
