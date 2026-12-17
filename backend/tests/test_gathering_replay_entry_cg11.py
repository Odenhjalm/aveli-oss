from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from app.gathering_replay_entry import CANONICAL_GATHERING_REPLAY_ENTRY


BACKEND_ROOT = Path(__file__).resolve().parents[1]
ENTRY_PATH = BACKEND_ROOT / "app/gathering_replay_entry.py"
SLOT_DIR = BACKEND_ROOT / "supabase/baseline_v2_slots"

# CG.11.1 enters the boundary CG11-ENTRY registered, so exactly one module is
# allowed to read the frozen registration.  The list is explicit rather than a
# pattern: any other file that mentions the entry module still fails the guard
# below, which is the whole point of keeping it.
ALLOWED_ENTRY_CONSUMERS = frozenset(
    {
        "app/services/gathering_replay_service.py",
        # CG.11.2's persistence adapter reads `cardinality_key` and
        # `immutable_lineage_requirements` from the frozen registration so that
        # the substrate's unique constraint and the adapter's lineage arguments
        # cannot drift from it.  The test below holds it to reading rather than
        # restating them.
        "app/repositories/gathering_replay_persistence.py",
        # CG.11.5's gate reads `projection_enabled` from the frozen
        # registration — §4.5's prescribed mechanism ("a gate imports the
        # registration and reads it"), joined here the same way CG.11.2's
        # adapter was.  The test below holds it to reading, not restating.
        "app/services/gathering_replay_eligible_classroom_projection_service.py",
        # CG.11.6's learner surface reads `projection_enabled` and
        # `delivery_enabled` from the frozen registration — the same §4.5
        # mechanism, joined the same way. The test below holds it to reading,
        # not restating.
        "app/services/learner_replay_surface_service.py",
    }
)


def test_canonical_gathering_replay_entry_is_registered_and_uninvoked() -> None:
    entry = CANONICAL_GATHERING_REPLAY_ENTRY

    assert entry.entry_id == "canonical_gathering_replay"
    assert entry.authority_owner == "backend_gathering_replay_authority"
    assert entry.implementation_task == "CG11-ENTRY"
    # CG.11.2 §8.2: the substrate landed, so `canonical_relations` and
    # `implementation_status` move with it -- and nothing else does.  The four
    # flags below stay False because §8.1 chose substrate only: there is still
    # no caller, no route and no worker.
    assert entry.implementation_status == "canonical_relation_created"
    assert entry.route_templates == ()
    # CG.11.3 §4.12 registers one worker: the first creation trigger. It ships
    # disabled, so the name records that the loop exists, not that it runs —
    # `identity_creation_enabled` below stays False either way.
    assert entry.worker_names == ("gathering_replay_creation_trigger",)
    assert entry.canonical_relations == (
        "app.gathering_replays",
        "app.gathering_replay_creation_envelopes",
        "app.gathering_replay_creation_events",
        "app.gathering_replay_source_binding_events",
        "app.gathering_replay_lifecycle_events",
        "app.gathering_replay_publication_events",
        "app.gathering_replay_metadata_events",
        "app.gathering_replay_ordering_events",
    )
    assert entry.identity_creation_enabled is False
    assert entry.lifecycle_execution_enabled is False
    assert entry.projection_enabled is True
    assert entry.delivery_enabled is True

    with pytest.raises(FrozenInstanceError):
        entry.implementation_status = "active"  # type: ignore[misc]


def test_exactly_one_future_one_replay_per_gathering_enforcement_path() -> None:
    entry = CANONICAL_GATHERING_REPLAY_ENTRY

    assert entry.future_identity_enforcement_path == (
        "backend_gathering_replay_authority.atomic_creation_transaction"
    )
    assert entry.cardinality_key == "gathering_id"
    assert entry.cardinality_requirement == (
        "zero_before_acceptance_exactly_one_after_including_deleted_tombstone"
    )


def test_immutable_source_lineage_and_owner_interfaces_are_frozen() -> None:
    entry = CANONICAL_GATHERING_REPLAY_ENTRY

    assert entry.immutable_lineage_requirements == (
        "gathering_id",
        "recording_id",
        "completed_recording_version",
        "recording_artifact_id",
        "media_id",
    )
    assert entry.product_home_owner == "classroom_product_authority_projection_only"
    assert entry.eligibility_owner == "backend_audience_resolution_authority"
    assert entry.delivery_owner == "canonical_media_authority"
    assert entry.provider_role == "subordinate_evidence_only"


def test_lifecycle_history_and_observability_are_requirements_not_execution() -> None:
    entry = CANONICAL_GATHERING_REPLAY_ENTRY

    assert entry.entity_state_vocabulary == (
        "hidden",
        "published",
        "archived",
        "removed",
        "reconciliation_required",
        "deleted",
    )
    assert entry.pre_identity_envelope_meaning == (
        "creation_requested_not_entity_state"
    )
    assert entry.immutable_creation_event_meaning == "created_not_entity_state"
    assert entry.lifecycle_history_requirement == (
        "append_only_versioned_replay_authority_decisions"
    )
    assert entry.observability_requirement == (
        "privacy_safe_non_authoritative_owner_correlated_evidence"
    )


def test_entry_module_has_no_executable_runtime_or_external_dependency() -> None:
    source = ENTRY_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)

    assert all(
        isinstance(node, ast.ImportFrom)
        and node.module in {"__future__", "dataclasses"}
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
    )
    assert not any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        for node in ast.walk(tree)
    )
    for forbidden in (
        "from .db",
        "from .repositories",
        "from .routes",
        "insert into",
        "update app.",
        "delete from",
        "uuid4",
        "apirouter",
        "backgroundtask",
    ):
        assert forbidden not in source.lower()


def test_entry_module_is_not_wired_into_startup_routes_services_or_workers() -> None:
    runtime_mentions = []
    for path in (BACKEND_ROOT / "app").rglob("*.py"):
        if path == ENTRY_PATH:
            continue
        if path.relative_to(BACKEND_ROOT).as_posix() in ALLOWED_ENTRY_CONSUMERS:
            continue
        if "gathering_replay_entry" in path.read_text(encoding="utf-8"):
            runtime_mentions.append(path)

    assert runtime_mentions == []


def test_allowed_entry_consumers_exist_and_read_the_frozen_registration() -> None:
    for relative in sorted(ALLOWED_ENTRY_CONSUMERS):
        path = BACKEND_ROOT / relative
        assert path.exists(), relative
        source = path.read_text(encoding="utf-8")
        assert "CANONICAL_GATHERING_REPLAY_ENTRY" in source
        # The allowance exists so the consumer can read the frozen values, not
        # so it can restate them: a second source of truth for a value the
        # contract layer freezes is exactly what this guard prevents.
        for restated in (
            "GatheringReplayImplementationEntry(",
            'cardinality_key="gathering_id"',
        ):
            assert restated not in source, (relative, restated)


def test_no_canonical_replay_schema_was_appended_before_cg11_2() -> None:
    slot_names = sorted(path.name for path in SLOT_DIR.glob("V2_*.sql"))

    CG11_2_FIRST_SLOT = 150

    replay_slots = [name for name in slot_names if "gathering_replay" in name]
    assert replay_slots, "CG.11.2 appended the canonical Replay schema"
    for name in replay_slots:
        assert int(name.split("_")[1]) >= CG11_2_FIRST_SLOT, name

    assert not any(
        "gathering_replay" in name
        for name in slot_names
        if int(name.split("_")[1]) < CG11_2_FIRST_SLOT
    )
    assert not any(
        "canonical_gathering_replay" in name
        for name in slot_names
        if int(name.split("_")[1]) < CG11_2_FIRST_SLOT
    )
