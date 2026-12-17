"""Exercise postprocessing fences with two real PostgreSQL sessions.

The locked-baseline scratch fixture owns its entire database: the repository's global
SKIP LOCKED scans cannot claim or recover another test's obligations.
"""

from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
from datetime import timedelta
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

from app.repositories import gathering_recording_media as repository
from app.services import gathering_recording_media_service as service
from backend.bootstrap import baseline_v2
from tests._scratch_database import drop_scratch_database
from tests.test_canonical_recording_artifact_real_schema_rp3i import (
    _seed_product_home,
    _seed_recording_lineage,
)
from tests.test_canonical_recording_media_real_schema_rp4i import (
    _database_urls,
    _output_members,
    _promote_artifact,
    _readiness,
)


pytestmark = pytest.mark.anyio("asyncio")


@contextmanager
def _isolated_locked_database():
    database_name = f"aveli_postprocessing_fence_{uuid4().hex[:12]}"
    admin_conninfo, conninfo = _database_urls(database_name)
    locked = baseline_v2.verify_v2_lock()
    with psycopg.connect(admin_conninfo, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
    try:
        with psycopg.connect(conninfo, autocommit=True) as seed:
            baseline_v2._ensure_local_substrate(seed)
            for entry in baseline_v2._lock_slots(locked):
                path = baseline_v2.ROOT_DIR / str(entry["path"])
                seed.execute(path.read_text(encoding="utf-8"))
        yield conninfo
    finally:
        drop_scratch_database(admin_conninfo, database_name)


async def _accept(conn, claim):
    evidence = _readiness(claim["media_asset_id"], claim["processing_attempt_id"])
    common = {
        "media_id": claim["media_asset_id"],
        "attempt_id": claim["processing_attempt_id"],
        "validation_claim_token": claim["validation_claim_token"],
        "evidence": evidence,
        "repository": repository,
        "conn": conn,
    }
    if claim["work_stage"] == "validation":
        return await service.accept_validation(
            toolchain_version="postprocessing-fence-test-v1", **common
        )
    return await service.accept_ready(
        validation_evidence_id=claim["validation_evidence_id"], **common
    )


async def _seed_claim(conn, handoff_id, stage):
    _, request_id = await _promote_artifact(conn, handoff_id=handoff_id)
    intake_claim = await repository.claim_next_promotion_intake(conn=conn)
    assert intake_claim is not None
    assert intake_claim["promotion_request_id"] == request_id
    await conn.commit()
    intake = await service.accept_claimed_intake(
        promotion_request_id=request_id,
        claim_token=intake_claim["claim_token"],
        repository=repository,
        conn=conn,
    )
    assert intake.media is not None
    await conn.commit()
    media_claim = await repository.claim_next_media_work(conn=conn)
    assert media_claim is not None
    assert media_claim["processing_attempt_id"] == intake.processing_attempt_id
    work = {
        "processing_attempt_id": media_claim["processing_attempt_id"],
        "claim_token": media_claim["claim_token"],
        "repository": repository,
        "conn": conn,
    }
    await service.begin_processing(**work)
    await service.accept_ingest_completion(
        execution_kind="encode_transcode",
        storage_locator="private/rp4/attempt/source.mkv",
        storage_version="version-1",
        sha256_digest="3" * 64,
        byte_count=1024,
        **work,
    )
    await service.accept_output_family(output_members=_output_members(), **work)
    await conn.commit()
    claim = await repository.claim_next_postprocessing(conn=conn)
    assert claim is not None
    assert claim["work_stage"] == "validation"
    await conn.commit()
    if stage == "delivery":
        accepted = await _accept(conn, claim)
        assert accepted.validation_evidence_id is not None
        await conn.commit()
        claim = await repository.claim_next_postprocessing(conn=conn)
        assert claim is not None
        assert claim["work_stage"] == "delivery"
        await conn.commit()
    return claim


@asynccontextmanager
async def _two_sessions(stage):
    with _isolated_locked_database() as conninfo:
        with psycopg.connect(conninfo, autocommit=True, row_factory=dict_row) as seed:
            teacher_id, classroom_id = _seed_product_home(seed)
            lineage = _seed_recording_lineage(
                seed, teacher_id=teacher_id, classroom_id=classroom_id
            )
        options = "-c statement_timeout=5000 -c lock_timeout=1500"
        async with await psycopg.AsyncConnection.connect(
            conninfo, row_factory=dict_row, options=options
        ) as old_worker:
            claim = await _seed_claim(old_worker, lineage.handoff_id, stage)
            async with await psycopg.AsyncConnection.connect(
                conninfo, row_factory=dict_row, options=options
            ) as recovery:
                # Separate server processes, not two wrappers around one session.
                assert old_worker.info.backend_pid != recovery.info.backend_pid
                yield old_worker, recovery, claim


async def _state(conn, claim):
    row = await (
        await conn.execute(
            """
            select obligation.work_state, obligation.work_stage,
              obligation.authority_version, obligation.attempts,
              obligation.claim_token::text as claim_token,
              media.state::text as media_state,
              (select count(*)::int
               from app.gathering_recording_media_validation_evidence evidence
               where evidence.processing_attempt_id=obligation.processing_attempt_id
                 and evidence.validation_outcome='accepted') as validations,
              (select count(*)::int
               from app.gathering_recording_media_delivery_evidence evidence
               where evidence.processing_attempt_id=obligation.processing_attempt_id
                 and evidence.delivery_outcome='accepted') as deliveries,
              (select count(*)::int
               from app.gathering_recording_media_events event
               where event.processing_attempt_id=obligation.processing_attempt_id
                 and event.event_type='stale_claim_recovered') as recoveries
            from app.gathering_recording_media_postprocessing_obligations obligation
            join app.media_assets media on media.id=obligation.media_asset_id
            where obligation.id=%s::uuid
            """,
            (claim["postprocessing_obligation_id"],),
        )
    ).fetchone()
    assert row is not None
    return row


async def _stale_cutoff(conn, claim):
    # Move the *recovery threshold*, not the protected row or the machine clock.
    # One microsecond after the committed claim is already in the server's past.
    cutoff = claim["claimed_at"] + timedelta(microseconds=1)
    row = await (
        await conn.execute("select clock_timestamp() > %s as expired", (cutoff,))
    ).fetchone()
    assert row == {"expired": True}
    return cutoff


async def _recover(conn, cutoff):
    return await repository.release_stale_postprocessing(
        stale_before=cutoff,
        next_attempt_at=cutoff,
        limit=10,
        conn=conn,
    )


@pytest.mark.parametrize("stage", ("validation", "delivery"))
async def test_recovery_commit_fences_old_token_before_and_after_reclaim(stage):
    async with _two_sessions(stage) as (old_worker, recovery, old_claim):
        before = await _state(old_worker, old_claim)
        await old_worker.commit()
        cutoff = await _stale_cutoff(recovery, old_claim)
        recovered = await _recover(recovery, cutoff)
        assert len(recovered) == 1
        assert recovered[0]["postprocessing_obligation_id"] == (
            old_claim["postprocessing_obligation_id"]
        )
        await recovery.commit()

        pending = await _state(old_worker, old_claim)
        assert pending == {
            **before,
            "work_state": "pending",
            "claim_token": None,
            "authority_version": before["authority_version"] + 1,
            "recoveries": 1,
        }
        with pytest.raises(
            service.RecordingMediaConflict, match="recording_media_authority_write_failed"
        ):
            await _accept(old_worker, old_claim)
        assert await _state(old_worker, old_claim) == pending
        await old_worker.commit()

        replacement = await repository.claim_next_postprocessing(conn=recovery)
        assert replacement is not None
        assert replacement["postprocessing_obligation_id"] == (
            old_claim["postprocessing_obligation_id"]
        )
        assert replacement["validation_claim_token"] != old_claim["validation_claim_token"]
        await recovery.commit()
        reclaimed = await _state(old_worker, old_claim)
        assert reclaimed == {
            **pending,
            "work_state": "claimed",
            "claim_token": replacement["validation_claim_token"],
            "authority_version": pending["authority_version"] + 1,
            "attempts": before["attempts"] + 1,
        }
        with pytest.raises(
            service.RecordingMediaConflict, match="recording_media_authority_write_failed"
        ):
            await _accept(old_worker, old_claim)
        # A stale worker adds no accepted evidence and cannot make Media ready,
        # even though the obligation is claimed again for the exact same family.
        assert await _state(old_worker, old_claim) == reclaimed
        assert reclaimed["media_state"] == "validating"
        assert reclaimed["validations"] == (1 if stage == "delivery" else 0)
        assert reclaimed["deliveries"] == 0
        await old_worker.commit()

        accepted = await _accept(recovery, replacement)
        assert accepted.media is not None
        await recovery.commit()
        final = await _state(old_worker, old_claim)
        assert final["validations"] == 1
        assert final["deliveries"] == (1 if stage == "delivery" else 0)
        assert final["media_state"] == ("ready" if stage == "delivery" else "validating")


@pytest.mark.parametrize("stage", ("validation", "delivery"))
async def test_authority_row_lock_serializes_completion_before_stale_recovery(stage):
    async with _two_sessions(stage) as (old_worker, recovery, claim):
        before = await _state(old_worker, claim)
        locked = await repository.assert_postprocessing_claim(
            processing_attempt_id=claim["processing_attempt_id"],
            validation_claim_token=claim["validation_claim_token"],
            expected_stage=stage,
            conn=old_worker,
        )
        assert locked is not None
        # Keep this transaction and its real FOR UPDATE obligation lock open.
        # Eligibility by time alone does not revoke an already held authority.
        cutoff = await _stale_cutoff(recovery, claim)
        assert await _recover(recovery, cutoff) == []
        assert await _state(recovery, claim) == before
        await recovery.commit()

        accepted = await _accept(old_worker, claim)
        assert accepted.media is not None
        await old_worker.commit()

        # Recovery scans after the authority commit also cannot resurrect work.
        assert await _recover(recovery, cutoff) == []
        final = await _state(recovery, claim)
        assert final["work_stage"] == "delivery"
        assert final["work_state"] == ("succeeded" if stage == "delivery" else "pending")
        assert final["claim_token"] is None
        assert final["authority_version"] == before["authority_version"] + 1
        assert final["attempts"] == before["attempts"]
        assert final["validations"] == 1
        assert final["deliveries"] == (1 if stage == "delivery" else 0)
        assert final["media_state"] == ("ready" if stage == "delivery" else "validating")
        assert final["recoveries"] == 0
