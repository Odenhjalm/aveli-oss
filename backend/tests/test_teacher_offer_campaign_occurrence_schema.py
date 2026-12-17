"""Slot 0158 schema contract for explicit Teacher Offer Campaign occurrences."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SLOT = (
    ROOT
    / "backend"
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0158_teacher_offer_campaign_explicit_occurrence_sequence.sql"
)


def _sql() -> str:
    return SLOT.read_text(encoding="utf-8").lower()


def test_slot_0158_exists_with_campaign_source_and_freeze_evidence() -> None:
    sql = _sql()

    for column in (
        "content_source_kind",
        "occurrence_schedule_revision",
        "occurrence_schedule_hash",
        "legacy_content_promoted_at",
        "legacy_seed_occurrence_id",
        "legacy_seed_content_hash",
        "occurrence_content_freeze_hash",
        "recurrence_completed_at",
        "cancellation_source_status",
        "preview_composition_version",
    ):
        assert column in sql

    assert "cadence_days" not in sql
    assert "alter column letter_title drop not null" in sql


def test_slot_0158_has_all_six_backend_owned_relations() -> None:
    sql = _sql()
    tables = (
        "teacher_offer_campaign_occurrences",
        "teacher_offer_campaign_occurrence_contents",
        "teacher_offer_campaign_occurrence_recipients",
        "teacher_offer_campaign_content_generations",
        "teacher_offer_campaign_content_generation_calls",
        "teacher_offer_campaign_content_generation_items",
        "teacher_offer_campaign_delivery_attempts",
    )

    for table in tables:
        assert f"create table if not exists app.{table}" in sql
        assert f"alter table app.{table}\n  enable row level security" in sql
        assert f"revoke all on table app.{table}" in sql


def test_occurrence_schedule_and_lifecycle_constraints_are_explicit() -> None:
    sql = _sql()

    assert "europe/stockholm" in sql
    assert "send_until_at <= due_at + interval '2 hours'" in sql
    assert "send_until_at > due_at" in sql
    for lifecycle in ("planned", "materialized", "completed", "missed", "cancelled"):
        assert f"'{lifecycle}'" in sql
    assert "(campaign_id, ordinal)\n  where draft_removed_at is null" in sql
    assert "(campaign_id, stockholm_local_date)\n  where draft_removed_at is null" in sql
    assert "teacher_offer_campaign_occurrences_due_work_idx" in sql


def test_occurrence_content_is_one_to_one_versioned_and_previewed() -> None:
    sql = _sql()

    assert "occurrence_id uuid not null" in sql
    assert "primary key (occurrence_id)" in sql
    assert "foreign key (campaign_id, occurrence_id)" in sql
    for field in (
        "letter_subject",
        "letter_heading",
        "letter_body",
        "letter_paragraph_secondary",
        "letter_cta_label",
        "content_revision",
        "content_hash",
        "content_updated_at",
        "preview_sent_at",
        "preview_content_revision",
        "preview_composition_version",
        "provenance",
        "current_generation_item_id",
        "seeded_from_legacy_content_hash",
    ):
        assert field in sql
    assert "letter_title" not in sql.split(
        "create table if not exists app.teacher_offer_campaign_occurrence_contents",
        1,
    )[1].split("create table if not exists", 1)[0]


def test_occurrence_recipient_does_not_duplicate_delivery_truth() -> None:
    sql = _sql()
    section = sql.split(
        "create table if not exists app.teacher_offer_campaign_occurrence_recipients",
        1,
    )[1].split("create table if not exists", 1)[0]

    assert "base_recipient_id" in section
    assert "notification_id" in section
    assert "cancellation_reason" in section
    assert "notification_delivery_id" not in section
    assert "unique (occurrence_id, base_recipient_id)" in section


def test_generation_lineage_retains_safe_typed_evidence_only() -> None:
    sql = _sql()

    assert "input_payload jsonb" in sql
    assert "metadata jsonb" in sql
    assert "package_description_generation_id" in sql
    assert "unique (campaign_id, request_id)" in sql
    assert "unique (generation_id, call_ordinal)" in sql
    assert "unique (generation_id, occurrence_id)" in sql
    assert "raw_prompt" not in sql
    assert "chain_of_thought" not in sql
    assert "credential" not in sql


def test_delivery_attempts_encode_the_cancellation_barrier_states() -> None:
    sql = _sql()

    section = sql.split(
        "create table if not exists app.teacher_offer_campaign_delivery_attempts",
        1,
    )[1]
    for status in (
        "claimed",
        "provider_handoff",
        "provider_accepted",
        "failed",
        "cancel_suppressed",
        "indeterminate",
    ):
        assert f"'{status}'" in section
    assert "provider_idempotency_key" in section
    assert "provider_message_id" in section
    assert "provider_accepted_at" in section


def test_active_cancel_reason_is_state_scoped_and_one_live_index_is_not_rebuilt() -> None:
    sql = _sql()

    assert "teacher_discarded_draft" in sql
    assert "teacher_cancelled_campaign" in sql
    assert "cancellation_source_status = 'draft'" in sql
    assert "cancellation_source_status = 'sending'" in sql
    assert "teacher_offer_campaigns_one_live_per_offer_idx" not in sql
