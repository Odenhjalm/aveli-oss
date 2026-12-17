"""Inert CG11-ENTRY registration for canonical Gathering Replay runtime.

This module records the boundary that the separately executable CG.11.1 phase
must enter.  It deliberately has no startup registration, route, repository,
worker, persistence, identity allocation, lifecycle execution, or delivery
behavior.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class GatheringReplayImplementationEntry:
    entry_id: str
    authority_owner: str
    implementation_task: str
    implementation_status: str
    future_identity_enforcement_path: str
    cardinality_key: str
    cardinality_requirement: str
    immutable_lineage_requirements: tuple[str, ...]
    entity_state_vocabulary: tuple[str, ...]
    pre_identity_envelope_meaning: str
    immutable_creation_event_meaning: str
    lifecycle_history_requirement: str
    observability_requirement: str
    product_home_owner: str
    eligibility_owner: str
    delivery_owner: str
    provider_role: str
    route_templates: tuple[str, ...]
    worker_names: tuple[str, ...]
    canonical_relations: tuple[str, ...]
    identity_creation_enabled: bool
    lifecycle_execution_enabled: bool
    projection_enabled: bool
    delivery_enabled: bool


CANONICAL_GATHERING_REPLAY_ENTRY = GatheringReplayImplementationEntry(
    entry_id="canonical_gathering_replay",
    authority_owner="backend_gathering_replay_authority",
    implementation_task="CG11-ENTRY",
    # CG.11.2 created the canonical relation this entry was registered to
    # anticipate.  The substrate exists; nothing routes to, schedules, or
    # otherwise invokes it, which is what §8.1's answer (A) chose and what the
    # four `*_enabled` flags below still record.
    implementation_status="canonical_relation_created",
    future_identity_enforcement_path=(
        "backend_gathering_replay_authority.atomic_creation_transaction"
    ),
    cardinality_key="gathering_id",
    cardinality_requirement=(
        "zero_before_acceptance_exactly_one_after_including_deleted_tombstone"
    ),
    immutable_lineage_requirements=(
        "gathering_id",
        "recording_id",
        "completed_recording_version",
        "recording_artifact_id",
        "media_id",
    ),
    entity_state_vocabulary=(
        "hidden",
        "published",
        "archived",
        "removed",
        "reconciliation_required",
        "deleted",
    ),
    pre_identity_envelope_meaning="creation_requested_not_entity_state",
    immutable_creation_event_meaning="created_not_entity_state",
    lifecycle_history_requirement=(
        "append_only_versioned_replay_authority_decisions"
    ),
    observability_requirement=(
        "privacy_safe_non_authoritative_owner_correlated_evidence"
    ),
    product_home_owner="classroom_product_authority_projection_only",
    eligibility_owner="backend_audience_resolution_authority",
    delivery_owner="canonical_media_authority",
    provider_role="subordinate_evidence_only",
    route_templates=(),
    # CG.11.3 registers the single polling loop that asks Replay Authority to
    # create the first identity.  It ships disabled; the name is registered
    # because the loop exists, not because it runs.
    worker_names=("gathering_replay_creation_trigger",),
    # Created by V2_0150_canonical_gathering_replay_runtime.sql: the identity,
    # the pre-identity envelope, and the six append-only histories §4.6 requires.
    canonical_relations=(
        "app.gathering_replays",
        "app.gathering_replay_creation_envelopes",
        "app.gathering_replay_creation_events",
        "app.gathering_replay_source_binding_events",
        "app.gathering_replay_lifecycle_events",
        "app.gathering_replay_publication_events",
        "app.gathering_replay_metadata_events",
        "app.gathering_replay_ordering_events",
    ),
    identity_creation_enabled=False,
    lifecycle_execution_enabled=False,
    projection_enabled=True,
    delivery_enabled=True,
)
