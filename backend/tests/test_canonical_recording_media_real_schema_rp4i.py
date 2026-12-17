from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app.repositories import gathering_recording_artifacts as artifact_repository
from app.repositories import gathering_recording_media as media_repository
from app.services import gathering_recording_artifact_service as artifact_service
from app.services import gathering_recording_media_service as media_service
from backend.bootstrap import baseline_v2
from tests.test_canonical_recording_artifact_real_schema_rp3i import (
    _accepted_validation,
    _seed_product_home,
    _seed_recording_lineage,
)

from ._scratch_database import drop_scratch_database


pytestmark = pytest.mark.anyio("asyncio")

ROOT = Path(__file__).resolve().parents[2]
SLOTS = ROOT / "backend" / "supabase" / "baseline_v2_slots"
RP4_FINAL_SLOT = 132


def _database_urls(database_name: str) -> tuple[str, str]:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is required for isolated RP4-I schema tests")
    values = conninfo_to_dict(database_url)
    host = str(values.get("host") or "")
    if (
        host
        and host not in {"localhost", "127.0.0.1", "::1"}
        and not host.startswith("/")
    ):
        pytest.skip("RP4-I real-schema tests require a local PostgreSQL server")
    admin_values = {**values, "dbname": "postgres"}
    database_values = {**values, "dbname": database_name}
    return make_conninfo(**admin_values), make_conninfo(**database_values)


def _slot_number(path: Path) -> int:
    return int(path.name.split("_", 2)[1])


def _apply_slots_through_rp4(conn: psycopg.Connection[dict[str, object]]) -> None:
    baseline_v2._ensure_local_substrate(conn)
    for path in sorted(SLOTS.glob("V2_*.sql")):
        if _slot_number(path) > RP4_FINAL_SLOT:
            continue
        conn.execute(path.read_text(encoding="utf-8"))


@contextmanager
def _isolated_rp4_database():
    database_name = f"aveli_rp4_real_{uuid4().hex[:12]}"
    admin_conninfo, database_conninfo = _database_urls(database_name)
    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
        )
    try:
        with psycopg.connect(
            database_conninfo,
            autocommit=True,
            row_factory=dict_row,
        ) as conn:
            _apply_slots_through_rp4(conn)
        yield database_conninfo
    finally:
        drop_scratch_database(admin_conninfo, database_name)


def _output_members() -> tuple[dict[str, object], ...]:
    return (
        {
            "member_kind": "entry_manifest",
            "member_ordinal": 0,
            "logical_uri": "index.m3u8",
            "storage_locator": "private/rp4/attempt/index.m3u8",
            "storage_version": "version-1",
            "content_type": "application/vnd.apple.mpegurl",
            "sha256_digest": "4" * 64,
            "byte_count": 128,
        },
        {
            "member_kind": "segment",
            "member_ordinal": 0,
            "logical_uri": "segment_00000.ts",
            "storage_locator": "private/rp4/attempt/segment_00000.ts",
            "storage_version": "version-1",
            "content_type": "video/mp2t",
            "sha256_digest": "5" * 64,
            "byte_count": 1024,
        },
    )


def _readiness(media_id: str, attempt_id: str) -> dict[str, object]:
    return {
        "media_id": media_id,
        "attempt_id": attempt_id,
        "intake_accepted": True,
        "immutable_lineage_registered": True,
        "ingest_succeeded": True,
        "attempt_closed_and_quiescent": True,
        "entry_manifest_present": True,
        "media_playlist_count": 1,
        "segment_count": 1,
        "all_members_non_empty": True,
        "membership_complete": True,
        "hls_syntax_valid": True,
        "terminal_vod": True,
        "video_stream_count": 1,
        "video_codec": "h264",
        "pixel_format": "yuv420p",
        "audio_stream_count": 1,
        "audio_codec": "aac",
        "segment_container": "mpegts",
        "orientation_coherent": True,
        "duration_coherent": True,
        "timeline_coherent": True,
        "integrity_complete": True,
        "full_terminal_decode": True,
        "delivery_resolver_ready": True,
        "authorization_abstraction_ready": True,
        "storage_hidden": True,
        "controlled_manifest_delivered": True,
        "controlled_segment_delivered": True,
        "fail_closed_delivery": True,
        "download_applicability": "not_required",
        "byte_range_playlist_applicability": "not_required",
        "ready_range_validation_applicability": "not_required",
        "unresolved_conflict": False,
    }


async def _promote_artifact(
    conn: psycopg.AsyncConnection[dict[str, object]], *, handoff_id: str
) -> tuple[str, str]:
    accepted = await artifact_service.accept_recording_handoff(
        handoff_id=handoff_id,
        request_id=f"rp4-artifact-intake-{handoff_id}",
        repository=artifact_repository,
        conn=conn,
    )
    assert accepted.artifact is not None
    artifact_id = accepted.artifact.artifact_id
    await conn.commit()

    validation_claim = await artifact_repository.claim_next_artifact_work(
        conn=conn,
        work_kind="source_validation",
    )
    assert validation_claim is not None
    assert validation_claim["artifact_id"] == artifact_id
    await conn.commit()
    validated = await artifact_service.record_source_validation(
        artifact_id=artifact_id,
        work_obligation_id=str(validation_claim["obligation_id"]),
        work_claim_token=str(validation_claim["claim_token"]),
        evidence=_accepted_validation("a"),
        repository=artifact_repository,
        conn=conn,
    )
    assert validated.artifact is not None
    assert validated.artifact.state == "review_pending"
    await conn.commit()

    reviewed = await artifact_service.decide_review(
        artifact_id=artifact_id,
        repository=artifact_repository,
        conn=conn,
    )
    assert reviewed.artifact is not None
    assert reviewed.artifact.state == "moderation_pending"
    await conn.commit()
    moderated = await artifact_service.decide_moderation(
        artifact_id=artifact_id,
        repository=artifact_repository,
        conn=conn,
    )
    assert moderated.artifact is not None
    assert moderated.artifact.state == "retention_pending"
    await conn.commit()
    promoted = await artifact_service.decide_retention(
        artifact_id=artifact_id,
        source_preservation_confirmed=True,
        repository=artifact_repository,
        conn=conn,
    )
    assert promoted.artifact is not None
    assert promoted.artifact.state == "promotion_ready"
    assert promoted.promotion_request_id is not None
    await conn.commit()
    return artifact_id, promoted.promotion_request_id


async def _count(
    conn: psycopg.AsyncConnection[dict[str, object]],
    query: str,
    params: tuple[object, ...] = (),
) -> int:
    row = await (await conn.execute(query, params)).fetchone()
    assert row is not None
    return int(next(iter(row.values())))


async def test_rp4i_real_schema_artifact_to_ready_media_flow() -> None:
    with _isolated_rp4_database() as database_conninfo:
        with psycopg.connect(
            database_conninfo,
            autocommit=True,
            row_factory=dict_row,
        ) as seed_conn:
            teacher_id, classroom_id = _seed_product_home(seed_conn)
            lineage = _seed_recording_lineage(
                seed_conn,
                teacher_id=teacher_id,
                classroom_id=classroom_id,
            )

        conn = await psycopg.AsyncConnection.connect(
            database_conninfo,
            row_factory=dict_row,
        )
        try:
            artifact_id, promotion_request_id = await _promote_artifact(
                conn,
                handoff_id=lineage.handoff_id,
            )

            intake_claim = await media_repository.claim_next_promotion_intake(conn=conn)
            if intake_claim is None:
                requests = await (
                    await conn.execute(
                        "select id::text as request_id, request_state, "
                        "next_attempt_at from "
                        "app.gathering_recording_artifact_media_promotion_requests"
                    )
                ).fetchall()
                intakes = await (
                    await conn.execute(
                        "select id::text as intake_id, intake_result, attempts, "
                        "max_attempts, claim_token::text as claim_token from "
                        "app.gathering_recording_media_intakes"
                    )
                ).fetchall()
                pytest.fail(
                    "promotion request was not claimable: "
                    f"requests={requests!r}, intakes={intakes!r}"
                )
            assert intake_claim["promotion_request_id"] == promotion_request_id
            assert intake_claim["artifact_id"] == artifact_id
            await conn.commit()
            assert (
                await media_repository.assert_intake_claim(
                    intake_id=str(intake_claim["intake_id"]),
                    claim_token=str(uuid4()),
                    conn=conn,
                )
                is None
            )
            await conn.commit()

            intake = await media_service.accept_claimed_intake(
                promotion_request_id=promotion_request_id,
                claim_token=str(intake_claim["claim_token"]),
                repository=media_repository,
                conn=conn,
            )
            assert intake.media is not None
            assert intake.media.state == "ingesting"
            assert intake.media.artifact_id == artifact_id
            assert intake.media_id != artifact_id
            assert intake.processing_attempt_id is not None
            media_id = str(intake.media_id)
            attempt_id = str(intake.processing_attempt_id)
            await conn.commit()

            # Exact request replay cannot create a second intake or Media identity.
            assert await media_repository.claim_next_promotion_intake(conn=conn) is None
            assert (
                await _count(
                    conn,
                    "select count(*) from app.gathering_recording_media_intakes "
                    "where promotion_request_id=%s::uuid",
                    (promotion_request_id,),
                )
                == 1
            )
            assert (
                await _count(
                    conn,
                    "select count(*) from app.media_assets "
                    "where id=%s::uuid and purpose::text='classroom_recording_artifact'",
                    (media_id,),
                )
                == 1
            )
            assert (
                await _count(
                    conn,
                    "select count(*) from "
                    "app.gathering_recording_media_source_registrations "
                    "where artifact_id=%s::uuid and media_asset_id=%s::uuid",
                    (artifact_id, media_id),
                )
                == 1
            )
            await conn.commit()

            media_claim = await media_repository.claim_next_media_work(conn=conn)
            assert media_claim is not None
            assert media_claim["media_asset_id"] == media_id
            assert media_claim["processing_attempt_id"] == attempt_id
            media_claim_token = str(media_claim["claim_token"])
            await conn.commit()
            assert (
                await media_repository.assert_media_work_claim(
                    processing_attempt_id=attempt_id,
                    claim_token=str(uuid4()),
                    conn=conn,
                )
                is None
            )
            await conn.commit()

            started = await media_service.begin_processing(
                processing_attempt_id=attempt_id,
                claim_token=media_claim_token,
                repository=media_repository,
                conn=conn,
            )
            assert started.processing_attempt_id == attempt_id
            await conn.commit()
            ingested = await media_service.accept_ingest_completion(
                processing_attempt_id=attempt_id,
                claim_token=media_claim_token,
                execution_kind="encode_transcode",
                storage_locator="private/rp4/attempt/source.mkv",
                storage_version="version-1",
                sha256_digest="3" * 64,
                byte_count=1024,
                repository=media_repository,
                conn=conn,
            )
            assert ingested.media is not None
            assert ingested.media.state == "processing"
            await conn.commit()
            output = await media_service.accept_output_family(
                processing_attempt_id=attempt_id,
                claim_token=media_claim_token,
                output_members=_output_members(),
                repository=media_repository,
                conn=conn,
            )
            assert output.media is not None
            assert output.media.state == "validating"
            assert output.output_family_id is not None
            await conn.commit()

            validation_claim = await media_repository.claim_next_postprocessing(
                conn=conn
            )
            assert validation_claim is not None
            assert validation_claim["work_stage"] == "validation"
            assert validation_claim["processing_attempt_id"] == attempt_id
            assert validation_claim["accepted_ingest_storage_locator"] == (
                "private/rp4/attempt/source.mkv"
            )
            assert validation_claim["accepted_ingest_storage_version"] == "version-1"
            assert validation_claim["accepted_ingest_sha256_digest"] == "3" * 64
            assert validation_claim["accepted_ingest_byte_count"] == 1024
            assert (
                await _count(
                    conn,
                    "select count(*) from "
                    "app.gathering_recording_media_postprocessing_obligations "
                    "where media_asset_id=%s::uuid and processing_attempt_id=%s::uuid",
                    (media_id, attempt_id),
                )
                == 1
            )
            validation_claim_token = str(validation_claim["validation_claim_token"])
            await conn.commit()
            assert (
                await media_repository.assert_postprocessing_claim(
                    processing_attempt_id=attempt_id,
                    validation_claim_token=str(uuid4()),
                    expected_stage="validation",
                    conn=conn,
                )
                is None
            )
            await conn.commit()

            readiness = _readiness(media_id, attempt_id)
            validated = await media_service.accept_validation(
                media_id=media_id,
                attempt_id=attempt_id,
                validation_claim_token=validation_claim_token,
                toolchain_version="ffmpeg-test-build-v1",
                evidence=readiness,
                repository=media_repository,
                conn=conn,
            )
            assert validated.media is not None
            assert validated.media.state == "validating"
            assert validated.validation_evidence_id is not None
            validation_evidence_id = str(validated.validation_evidence_id)
            await conn.commit()
            assert (
                await media_repository.assert_postprocessing_claim(
                    processing_attempt_id=attempt_id,
                    validation_claim_token=validation_claim_token,
                    expected_stage="validation",
                    conn=conn,
                )
                is None
            )
            await conn.commit()

            delivery_claim = await media_repository.claim_next_postprocessing(conn=conn)
            assert delivery_claim is not None
            assert delivery_claim["work_stage"] == "delivery"
            assert delivery_claim["validation_evidence_id"] == validation_evidence_id
            assert delivery_claim["accepted_ingest_storage_locator"] == (
                "private/rp4/attempt/source.mkv"
            )
            assert delivery_claim["accepted_ingest_storage_version"] == "version-1"
            assert delivery_claim["accepted_ingest_sha256_digest"] == "3" * 64
            assert delivery_claim["accepted_ingest_byte_count"] == 1024
            delivery_claim_token = str(delivery_claim["validation_claim_token"])
            await conn.commit()
            ready = await media_service.accept_ready(
                media_id=media_id,
                attempt_id=attempt_id,
                validation_evidence_id=validation_evidence_id,
                validation_claim_token=delivery_claim_token,
                evidence=readiness,
                repository=media_repository,
                conn=conn,
            )
            assert ready.media is not None
            assert ready.media.state == "ready"
            assert ready.delivery_evidence_id is not None
            await conn.commit()

            final = await (
                await conn.execute(
                    "select state::text as media_state, playback_format, "
                    "playback_object_path from app.media_assets where id=%s::uuid",
                    (media_id,),
                )
            ).fetchone()
            assert final == {
                "media_state": "ready",
                "playback_format": "hls",
                "playback_object_path": f"media/{media_id}/playback/hls/index.m3u8",
            }
            assert (
                await _count(
                    conn,
                    "select count(*) from "
                    "app.gathering_recording_media_postprocessing_obligations "
                    "where media_asset_id=%s::uuid and work_state='succeeded'",
                    (media_id,),
                )
                == 1
            )
            await conn.commit()
        finally:
            await conn.close()
