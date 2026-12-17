from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest

from app.repositories import gathering_recording_media as repository


ROOT = Path(__file__).resolve().parents[1]
SLOT = (
    ROOT
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0132_canonical_recording_artifact_media_promotion_runtime.sql"
)


def _sql() -> str:
    return SLOT.read_text(encoding="utf-8").lower()


def test_rp4_schema_preserves_media_assets_as_the_only_media_identity() -> None:
    sql = _sql()

    assert "alter type app.media_state add value if not exists 'ingesting'" in sql
    assert "alter type app.media_state add value if not exists 'validating'" in sql
    assert "alter type app.media_state add value if not exists 'deleted'" in sql
    assert "create table if not exists app.gathering_recording_media_intakes" in sql
    assert (
        "create table if not exists "
        "app.gathering_recording_media_source_registrations" in sql
    )
    assert (
        "create table if not exists app.gathering_recording_media_processing_attempts"
        in sql
    )
    assert (
        "create table if not exists "
        "app.gathering_recording_media_postprocessing_obligations" in sql
    )
    assert (
        "create table if not exists app.gathering_recording_media_ingest_evidence"
        in sql
    )
    assert (
        "create table if not exists app.gathering_recording_media_hls_output_members"
        in sql
    )
    assert (
        "create table if not exists app.gathering_recording_media_validation_evidence"
        in sql
    )
    assert (
        "create table if not exists app.gathering_recording_media_delivery_evidence"
        in sql
    )
    assert "create table if not exists app.gathering_recording_media_decisions" in sql
    assert "create table if not exists app.gathering_recording_media_events" in sql
    assert "create table if not exists app.media_assets" not in sql
    assert (
        "gathering_recording_media_lifecycle_idx\n"
        "  on app.media_assets (purpose, state, updated_at, id)" in sql
    )
    assert "'classroom_recording_artifact'::app.media_purpose" not in sql

    acceptance = inspect.getsource(repository.accept_or_reuse_claimed_intake)
    assert "insert into app.media_assets" in acceptance
    assert (
        "insert into app.gathering_recording_media_source_registrations" in acceptance
    )
    assert "insert into app.gathering_recording_media_processing_attempts" in acceptance
    assert "await conn.commit" not in acceptance


def test_intake_has_exact_pre_media_states_and_stable_terminal_result() -> None:
    sql = _sql()
    intake = sql.split(
        "create table if not exists app.gathering_recording_media_intakes (", 1
    )[1].split("create table", 1)[0]

    assert "'intake_requested'" in intake
    assert "'intake_rejected'" in intake
    assert "'reconciliation_required'" in intake
    assert "intake_accepted" not in intake
    assert "unique (promotion_request_id)" in intake
    assert "unique (artifact_id)" in intake
    assert "unique (request_fingerprint)" in intake
    assert "intake_result = 'accepted'" in intake
    assert "media_asset_id is not null" in intake
    assert "terminal media intake result is immutable" in sql


def test_intake_fences_use_an_unambiguous_intake_authority_version() -> None:
    select = repository._INTAKE_SELECT.lower()

    assert "intake.authority_version as intake_authority_version" in select
    assert "media.recording_media_authority_version" in select
    assert "coalesce(" in select
    assert select.count(" as authority_version") == 1

    intake_mutations = (
        repository.claim_next_promotion_intake,
        repository.reject_claimed_intake,
        repository._require_intake_reconciliation_locked,
        repository.resolve_intake_reconciliation,
        repository.accept_or_reuse_claimed_intake,
        repository.release_stale_promotion_intakes,
    )
    for mutation in intake_mutations:
        source = inspect.getsource(mutation).lower()
        assert '["intake_authority_version"]' in source
        assert 'intake["authority_version"]' not in source


def test_source_registration_exposes_complete_protected_lineage_shape() -> None:
    source = inspect.getsource(repository.load_media_source_registration)
    for field in (
        "artifact_attempt_id",
        "segment_id",
        "start_evidence_decision_id",
        "terminal_evidence_decision_id",
        "descriptor_id",
        "resolution_version",
        "resolution_policy_version",
        "source_evidence_status",
        "accepted_source_identity_fingerprint",
        "accepted_source_version_fingerprint",
        "accepted_source_sha256_digest",
        "accepted_source_byte_count",
        "accepted_source_duration_ms",
        "provider_name",
        "provider_object_identity",
        "storage_namespace",
        "storage_object_key",
        "storage_object_version",
        "size_hint_bytes",
    ):
        assert field in source


def test_ingest_and_output_evidence_are_versioned_and_immutable() -> None:
    sql = _sql()

    assert "gathering_recording_media_ingest_evidence_append_only" in sql
    assert "storage_locator text not null" in sql
    assert "storage_version text not null" in sql
    assert "sha256_digest text not null" in sql
    assert "byte_count bigint not null" in sql
    assert "output_family_id uuid not null" in sql
    assert "logical_uri text not null" in sql
    assert "gathering_recording_media_hls_members_storage_key" in sql
    assert "recording_replay_hls_v1" in sql
    assert "verified_member_count = (playlist_count + segment_count)" in sql


def test_hls_family_allows_entry_manifest_as_the_only_playlist() -> None:
    members, fingerprint = repository._normalize_output_members(
        (
            {
                "member_kind": "entry_manifest",
                "member_ordinal": 0,
                "logical_uri": "index.m3u8",
                "storage_locator": "private/attempt-1/index.m3u8",
                "storage_version": "version-1",
                "content_type": "application/vnd.apple.mpegurl",
                "sha256_digest": "a" * 64,
                "byte_count": 64,
            },
            {
                "member_kind": "segment",
                "member_ordinal": 0,
                "logical_uri": "segment_000.ts",
                "storage_locator": "private/attempt-1/segment_000.ts",
                "storage_version": "version-1",
                "content_type": "video/mp2t",
                "sha256_digest": "b" * 64,
                "byte_count": 128,
            },
        )
    )

    assert len(members) == 2
    assert len(fingerprint) == 64
    assert {member["member_kind"] for member in members} == {
        "entry_manifest",
        "segment",
    }


def test_output_family_fingerprint_excludes_generated_member_references() -> None:
    family = (
        {
            "member_kind": "entry_manifest",
            "member_ordinal": 0,
            "logical_uri": "index.m3u8",
            "storage_locator": "private/attempt-1/index.m3u8",
            "storage_version": "version-1",
            "content_type": "application/vnd.apple.mpegurl",
            "sha256_digest": "a" * 64,
            "byte_count": 64,
        },
        {
            "member_kind": "segment",
            "member_ordinal": 0,
            "logical_uri": "segment.ts",
            "storage_locator": "private/attempt-1/segment.ts",
            "storage_version": "version-1",
            "content_type": "video/mp2t",
            "sha256_digest": "b" * 64,
            "byte_count": 128,
        },
    )
    first, first_fingerprint = repository._normalize_output_members(family)
    second, second_fingerprint = repository._normalize_output_members(family)

    assert first_fingerprint == second_fingerprint
    assert [row["member_reference"] for row in first] != [
        row["member_reference"] for row in second
    ]


def test_schema_executes_exact_request_family_and_delivery_lineage() -> None:
    sql = _sql()

    assert "gra_media_promotion_requests_exact_source_key" in sql
    assert "recording_output_descriptors_exact_resolution_key" in sql
    assert "gathering_recording_artifacts_exact_media_source_key" in sql
    assert "gathering_recording_artifact_validation_exact_source_key" in sql
    assert "artifact_validation_evidence_outcome text not null" in sql
    assert "output_family_id uuid not null" in sql
    assert "gathering_recording_media_validation_attempt_fkey" in sql
    assert "gathering_recording_media_delivery_validation_fkey" in sql
    assert "gathering_recording_media_hls_members_guard_insert" in sql
    assert "gathering_recording_media_validation_guard_insert" in sql
    assert "gathering_recording_media_delivery_guard_insert" in sql
    for field in (
        "source_identity_fingerprint",
        "source_version_fingerprint",
        "container_name",
        "capability_result",
        "sha256_digest",
        "byte_count",
        "duration_ms",
    ):
        assert (
            field
            in sql.split("gathering_recording_artifact_validation_exact_source_key", 1)[
                1
            ].split(");", 1)[0]
        )


def test_postprocessing_is_durable_staged_and_claim_fenced() -> None:
    sql = _sql()
    output = inspect.getsource(
        repository.record_output_family_and_begin_validation
    ).lower()
    claim = inspect.getsource(repository.claim_next_postprocessing).lower()
    claim_assert = inspect.getsource(repository.assert_postprocessing_claim).lower()
    validation = inspect.getsource(repository.record_validation_accepted).lower()
    delivery = inspect.getsource(repository.record_delivery_and_mark_ready).lower()

    assert "gathering_recording_media_postprocessing_obligations" in output
    assert "claim_next_postprocessing" in dir(repository)
    assert "assert_postprocessing_claim" in dir(repository)
    assert "release_stale_postprocessing" in dir(repository)
    assert "retry_postprocessing" in dir(repository)
    assert "validation_claim_token" in validation
    assert "work_stage='delivery', work_state='pending'" in validation
    assert "validation_evidence_id=%s::uuid" in validation
    assert "validation_claim_token" in delivery
    assert "work_state='succeeded'" in delivery
    assert "delivery_evidence_id=%s::uuid" in delivery
    assert "work_claim_token uuid not null" in sql
    assert "gathering_recording_media_postprocessing_guard_update" in sql
    for source in (claim, claim_assert):
        assert "gathering_recording_media_ingest_evidence ingest" in source
        assert "ingest.evidence_sequence=1" in source
        assert "ingest.stability_result='accepted'" in source
        assert "ingest.integrity_result='accepted'" in source
        assert "ingest.ingest_outcome='accepted'" in source
        assert (
            "ingest.sha256_digest=registration.accepted_source_sha256_digest" in source
        )
        assert "ingest.byte_count=registration.accepted_source_byte_count" in source
        for field in (
            "accepted_ingest_evidence_id",
            "accepted_ingest_storage_locator",
            "accepted_ingest_storage_version",
            "accepted_ingest_sha256_digest",
            "accepted_ingest_byte_count",
            "accepted_ingest_evidence_fingerprint",
        ):
            assert field in source


@pytest.mark.parametrize(
    ("sha256_digest", "byte_count"),
    (("b" * 64, 8), ("a" * 64, 7)),
)
@pytest.mark.anyio("asyncio")
async def test_ingest_acceptance_requires_exact_registered_source_integrity(
    monkeypatch: pytest.MonkeyPatch,
    sha256_digest: str,
    byte_count: int,
) -> None:
    async def _claimed_attempt(**_: object) -> dict[str, object]:
        return {
            "media_asset_id": "11111111-1111-1111-1111-111111111111",
            "source_registration_id": "22222222-2222-2222-2222-222222222222",
        }

    async def _media(**_: object) -> dict[str, object]:
        return {
            "media_state": "ingesting",
            "source_registration_id": "22222222-2222-2222-2222-222222222222",
            "accepted_source_sha256_digest": "a" * 64,
            "accepted_source_byte_count": 8,
        }

    monkeypatch.setattr(repository, "assert_media_work_claim", _claimed_attempt)
    monkeypatch.setattr(repository, "_get_media", _media)

    with pytest.raises(ValueError, match="media_ingest_source_integrity_mismatch"):
        await repository.record_ingest_completed(
            processing_attempt_id="33333333-3333-3333-3333-333333333333",
            claim_token="44444444-4444-4444-4444-444444444444",
            execution_kind="copy_remux",
            storage_locator="private/source/original",
            storage_version="version-1",
            sha256_digest=sha256_digest,
            byte_count=byte_count,
            conn=object(),
        )


def test_delivery_evidence_persists_exact_mp1_gates() -> None:
    sql = _sql()
    source = inspect.getsource(repository.record_delivery_and_mark_ready).lower()
    for field in (
        "authorization_result",
        "manifest_delivery_result",
        "segment_delivery_traversal_result",
        "family_membership_result",
        "storage_resolution_result",
        "byte_integrity_result",
        "storage_coordinates_hidden_result",
        "fail_closed_result",
        "range_readiness_applicability",
        "download_readiness_applicability",
    ):
        assert field in sql
        assert field in source


def test_safe_metadata_is_sanitized_recursively() -> None:
    sanitized = repository._sanitize_safe_metadata(
        {
            "stage": "validation",
            "nested": {
                "storage_locator": "private/secret",
                "safe_result": "accepted",
            },
            "items": [{"signed_url": "secret", "reason": "known"}],
        }
    )

    assert sanitized == {
        "stage": "validation",
        "nested": {"safe_result": "accepted"},
        "items": [{"reason": "known"}],
    }
    sql = _sql()
    assert "gathering_recording_media_safe_jsonb(payload jsonb)" in sql
    assert "select entry.object_key, entry.child_value" in sql
    assert "as entry(object_key, child_value)" in sql
    assert "jsonb_each(value)" not in sql


@pytest.mark.parametrize(
    "logical_uri",
    (
        "../segment.ts",
        "/segment.ts",
        "https://example.invalid/segment.ts",
        "segment.ts?token=secret",
        "segment%2fts",
        r"nested\segment.ts",
    ),
)
def test_hls_family_rejects_non_relative_or_ambiguous_uri(logical_uri: str) -> None:
    with pytest.raises(ValueError, match="hls_member_logical_uri_invalid"):
        repository._safe_logical_uri(logical_uri, entry=False)


def test_delivery_family_hides_storage_but_private_member_read_retains_it() -> None:
    public_source = inspect.getsource(repository.load_delivery_family)
    private_source = inspect.getsource(repository.load_delivery_member_storage)

    public_member_select = public_source.split(
        "select id::text as member_reference", 1
    )[1]
    public_member_select = public_member_select.split("from app.", 1)[0]
    assert "storage_locator" not in public_member_select
    assert "storage_version" not in public_member_select
    assert "accepted_ingest_storage_locator" not in public_source
    assert "accepted_ingest_storage_version" not in public_source
    assert 'none if member["kind"] == "entry_manifest"' in public_source.lower()

    assert "storage_locator" in private_source
    assert "storage_version" in private_source
    assert 'storage["logical_uri"] = none' not in private_source.lower()


def test_repository_exposes_worker_and_service_transaction_primitives() -> None:
    required = {
        "claim_next_promotion_intake",
        "assert_intake_claim",
        "load_promotion_intake_basis_for_update",
        "reject_claimed_intake",
        "accept_or_reuse_claimed_intake",
        "load_media_source_registration",
        "get_media_for_update",
        "claim_next_media_work",
        "assert_media_work_claim",
        "record_ingest_completed",
        "record_processing_started",
        "record_output_family_and_begin_validation",
        "claim_next_postprocessing",
        "assert_postprocessing_claim",
        "release_stale_postprocessing",
        "retry_postprocessing",
        "record_validation_accepted",
        "record_delivery_and_mark_ready",
        "record_media_failure",
        "record_media_reconciliation",
        "resolve_intake_reconciliation",
        "resolve_media_reconciliation",
        "schedule_media_retry",
        "release_stale_media_work",
        "delete_media_with_cleanup",
        "claim_next_media_cleanup",
        "assert_media_cleanup_claim",
        "retry_media_cleanup",
        "release_stale_media_cleanup",
        "finish_media_cleanup",
        "load_delivery_family",
        "load_delivery_member_storage",
    }
    assert required.issubset(set(dir(repository)))


def test_media_transition_result_overrides_both_state_aliases() -> None:
    source = inspect.getsource(repository._transition_media).lower()

    assert "state::text as media_state" in source
    assert "state::text as state" in source


_SCHEMA_SOURCE_CONTAINER = re.compile(r"^[a-z0-9][a-z0-9_.+-]{0,31}$")


def test_source_container_name_is_bound_to_the_artifact_evidence_row() -> None:
    """Media cannot canonicalise the container name; the schema forbids it.

    `source_container_name` is both shape-checked to a single token and carried
    as one column of the composite foreign key back to the Artifact validation
    evidence row.  Any rewrite on this side would satisfy the CHECK and then
    violate the foreign key, which is why the reduction of ffprobe's
    comma-separated `format_name` happens where the evidence is written.
    """

    sql = _sql()

    assert "source_container_name ~ '^[a-z0-9][a-z0-9_.+-]{0,31}$'" in sql
    assert "constraint gathering_recording_media_source_regs_validation_fkey" in sql
    fkey = sql.split(
        "constraint gathering_recording_media_source_regs_validation_fkey", 1
    )[1].split("on delete restrict", 1)[0]
    assert "source_container_name" in fkey
    assert "container_name" in fkey.split("references", 1)[1]


@pytest.mark.parametrize(
    ("canonical_name", "expected"),
    (
        ("mp4", "mp4"),
        ("matroska", "matroska"),
        ("mpegts", "mpegts"),
        ("  MP4  ", "mp4"),
    ),
)
def test_bounded_container_passes_through_one_canonical_name(
    canonical_name: str, expected: str
) -> None:
    resolved = repository._bounded_container(canonical_name)

    assert resolved == expected
    assert _SCHEMA_SOURCE_CONTAINER.fullmatch(resolved)


@pytest.mark.parametrize(
    "value",
    (
        None,
        "",
        "   ",
        ",",
        ",,,",
        "a" * 33,
        "-mp4",
        "mp4;drop",
        "mp4/mov",
        "media container",
        "/etc/passwd",
        # The real ffprobe `format_name` must never be stored here: the
        # composite foreign key requires this column to equal the Artifact
        # evidence row's already-canonical `container_name`.
        "mov,mp4,m4a,3gp,3g2,mj2",
        "matroska,webm",
    ),
)
def test_bounded_container_rejects_what_the_schema_cannot_store(
    value: object,
) -> None:
    with pytest.raises(ValueError, match="source_container_name_invalid"):
        repository._bounded_container(value)
