"""Slot 0159 schema contract for Special Offer usable-data readiness."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SLOT = (
    ROOT
    / "backend"
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0159_special_offer_usable_data_readiness.sql"
)


def _sql() -> str:
    assert SLOT.is_file(), "admitted Baseline V2 slot 0159 is missing"
    return SLOT.read_text(encoding="utf-8").lower()


def test_direct_description_moderation_evidence_is_hash_bound() -> None:
    sql = _sql()

    assert (
        "create table if not exists "
        "app.special_offer_direct_product_description_moderation_events"
    ) in sql
    for column in (
        "special_offer_id",
        "normalized_text",
        "normalized_text_hash",
        "normalization_version",
        "moderation_policy_version",
        "moderation_status",
        "actor_subject_id",
        "occurred_at",
    ):
        assert column in sql
    assert "normalized_text_hash ~ '^[0-9a-f]{64}$'" in sql
    assert "generated always as identity" in sql
    assert "append-only" in sql


def test_commerce_evidence_is_separate_and_nullable_as_a_pair() -> None:
    sql = _sql()

    assert "prepared_commerce_terms_hash text" in sql
    assert "commerce_prepared_at timestamptz" in sql
    assert "prepared_commerce_terms_hash is null" in sql
    assert "commerce_prepared_at is null" in sql
    assert "prepared_commerce_terms_hash ~ '^[0-9a-f]{64}$'" in sql
    assert "special_offer_commerce_terms_v1" in sql
    commerce_function = sql.split(
        "create or replace function app.compute_special_offer_commerce_terms_hash",
        1,
    )[1].split("comment on function", 1)[0]
    for fact in (
        "p_special_offer_id::text",
        "p_teacher_id::text",
        "p_price_amount_cents",
        "p_price_currency",
        "soc.course_id::text",
        "order by soc.position",
    ):
        assert fact in commerce_function


def test_legacy_commerce_completion_is_one_way_locked_and_idempotent() -> None:
    sql = _sql()
    trigger = sql.split(
        "create or replace function app.reject_special_offer_stripe_price_mapping_mutation()",
        1,
    )[1].split("comment on function", 1)[0]
    reconciliation = (
        sql.split(
            "reconcile_legacy_special_offer_stripe_price_mapping",
            1,
        )[0]
        if "reconcile_legacy_special_offer_stripe_price_mapping" in sql
        else ""
    )

    assert "old.commerce_terms_hash is null" in trigger
    assert "new.commerce_terms_hash ~ '^[0-9a-f]{64}$'" in trigger
    assert (
        "raise exception 'special_offer_stripe_price_mappings rows are append-only'"
        in trigger
    )
    assert "update app.special_offer_stripe_price_mappings" not in reconciliation


def test_composite_uses_separate_versioned_rendered_facts() -> None:
    sql = _sql()

    assert "rendered_facts_hash text" in sql
    assert "rendered_facts_hash_version text" in sql
    assert "special_offer_composite_rendered_facts_v1" in sql
    rendered_function = sql.split(
        "create or replace function app.compute_special_offer_composite_rendered_facts_hash",
        1,
    )[1].split("comment on function", 1)[0]
    for included in (
        "cb.source_media_content_hash",
        "so.product_title",
        "so.product_tagline",
        "so.price_amount_cents",
        "so.price_currency",
        "soc.position",
        "soc.course_id",
        "c.cover_media_id",
        "ma.content_hash",
        "landscape_luxury_hybrid_layout_v1",
        "aveli_logo_clean_v1",
        "noto_sans_bold_v1",
        "aveli_brand_palette_v1",
    ):
        assert included in rendered_function
    for excluded in (
        "product_description",
        "provider_model",
        "lifecycle_status",
        "sellable",
    ):
        assert excluded not in rendered_function


def test_campaign_generation_v2_has_truthful_source_shapes() -> None:
    sql = _sql()

    for column in (
        "package_description_source_kind",
        "package_description_text_snapshot",
        "package_description_binding_event_id",
        "package_description_moderation_event_id",
        "direct_product_description_moderation_event_id",
    ):
        assert column in sql
    assert "teacher_offer_campaign_occurrence_sequence_input_v1" in sql
    assert "teacher_offer_campaign_occurrence_sequence_input_v2" in sql
    assert "alter column package_description_generation_id drop not null" in sql
    assert "alter column package_description_input_hash drop not null" in sql
    assert "package_description_generation_id is null" in sql
    assert "direct_product_description_moderation_event_id is not null" in sql


def test_state_hash_trigger_retains_narrow_evidence_and_provider_ids() -> None:
    sql = _sql()
    trigger_function = sql.split(
        "create or replace function app.apply_special_offer_state_hash()", 1
    )[1].split("comment on function", 1)[0]

    for destructive_assignment in (
        "new.prepared_state_hash := null",
        "new.prepared_at := null",
        "new.active_stripe_price_id := null",
        "new.prepared_commerce_terms_hash := null",
    ):
        assert destructive_assignment not in trigger_function
    assert "if new.lifecycle_status = 'archived'" in trigger_function
    assert trigger_function.count("new.sellable := false") == 1


def test_readiness_projection_is_security_invoker_and_source_neutral() -> None:
    sql = _sql()

    assert "create or replace view app.special_offer_usable_data_readiness" in sql
    assert (
        "alter view app.special_offer_usable_data_readiness\n  set (security_invoker = true)"
        in sql
    )
    assert "revoke all on table app.special_offer_usable_data_readiness" in sql
    assert (
        "grant select on table app.special_offer_usable_data_readiness to service_role"
        in sql
    )
    for fact in (
        "usable_selected_key_art",
        "usable_image_source_kind",
        "usable_customer_composite",
        "usable_package_description",
        "package_description_source_kind",
        "commerce_mapping_current",
        "campaign_ready",
        "discovery_ready",
        "blocker_codes",
        "advisory_codes",
        "image_failure_reason",
        "package_failure_reason",
        "generation_context_stale",
        "composite_current",
        "composite_blocker",
        "stripe_product_valid",
        "active_price_valid",
        "primary_blocker",
    ):
        assert fact in sql

    assert "generation_context_may_be_stale" not in sql


def test_direct_moderation_security_is_backend_only_and_append_only() -> None:
    sql = _sql()

    table = "app.special_offer_direct_product_description_moderation_events"
    assert f"alter table {table}\n  enable row level security" in sql
    assert f"revoke all on table {table}" in sql
    assert "from public, anon, authenticated" in sql
    assert f"on table {table}\n  to service_role" in sql
    assert "before update or delete" in sql
    assert (
        "revoke all on function "
        "app.reject_special_offer_direct_description_moderation_mutation()"
    ) in sql


def test_slot_does_not_backfill_or_mutate_historical_slots() -> None:
    sql = _sql()

    assert "update app.special_offers" not in sql
    assert "insert into app.special_offer_direct_product_description" not in sql
    assert "v2_0158" not in sql
