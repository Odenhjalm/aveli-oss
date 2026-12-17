from __future__ import annotations

import copy
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from backend.bootstrap import baseline_v2, baseline_v2_cutover


ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = ROOT / "backend" / "supabase" / "baseline_v2_slots.lock.json"
HISTORICAL_ACCOUNT_DELETION_ROLLOUT_HARDENING_SQL = """
alter type app.account_deletion_event_type
  add value if not exists 'provider_auth_verified';

alter type app.account_deletion_event_type
  add value if not exists 'provider_auth_verification_failed';

alter type app.account_deletion_event_type
  add value if not exists 'device_invalidation_completed';

alter type app.account_deletion_event_type
  add value if not exists 'notification_delivery_suppressed';

alter type app.account_deletion_event_type
  add value if not exists 'operator_recovery_started';

alter type app.account_deletion_event_type
  add value if not exists 'operator_recovery_completed';

alter type app.account_deletion_event_type
  add value if not exists 'request_status_synchronized';

alter table app.notification_deliveries
  drop constraint if exists notification_deliveries_status_check;

alter table app.notification_deliveries
  add constraint notification_deliveries_status_check
    check (status in ('pending', 'sent', 'failed', 'suppressed'));

alter table app.notification_push_device_deliveries
  drop constraint if exists notification_push_device_deliveries_status_check;

alter table app.notification_push_device_deliveries
  add constraint notification_push_device_deliveries_status_check
    check (status in ('pending', 'sent', 'failed', 'suppressed'));

create or replace view app.account_deletion_lifecycle_state as
select
  r.id as request_id,
  r.subject_user_id,
  r.requested_by_user_id,
  r.request_status::text as request_status,
  r.requested_at,
  count(e.id)::bigint as event_count,
  coalesce(bool_or(e.event_type::text = 'dry_run_completed'), false) as dry_run_completed,
  coalesce(bool_or(e.event_type::text = 'execution_started'), false) as execution_started,
  coalesce(bool_or(e.event_type::text = 'refresh_tokens_revoked'), false) as refresh_tokens_revoked,
  coalesce(bool_or(e.event_type::text = 'profile_media_detached'), false) as profile_media_detached,
  coalesce(bool_or(e.event_type::text = 'profile_anonymized'), false) as profile_anonymized,
  coalesce(bool_or(e.event_type::text = 'app_subject_tombstoned'), false) as app_subject_tombstoned,
  coalesce(bool_or(e.event_type::text = 'provider_auth_disabled'), false) as provider_auth_disabled,
  coalesce(bool_or(e.event_type::text = 'provider_auth_missing_tolerated'), false) as provider_auth_missing_tolerated,
  coalesce(
    bool_or(e.event_type::text = 'media_lifecycle_cleanup_requested'), false
  ) as media_lifecycle_cleanup_requested,
  coalesce(bool_or(e.event_type::text = 'storage_cleanup_deferred'), false) as storage_cleanup_deferred,
  coalesce(bool_or(e.event_type::text = 'verification_completed'), false) as verification_completed,
  coalesce(bool_or(e.event_type::text = 'execution_completed'), false) as execution_completed,
  coalesce(bool_or(e.event_type::text = 'execution_failed'), false) as execution_failed,
  coalesce(
    bool_or(e.event_type::text = 'post_execution_verification_failed'), false
  ) as post_execution_verification_failed,
  max(e.created_at) filter (where e.event_type::text = 'execution_started') as execution_started_at,
  max(e.created_at) filter (where e.event_type::text = 'verification_completed') as verification_completed_at,
  max(e.created_at) filter (where e.event_type::text = 'execution_completed') as execution_completed_at,
  max(e.created_at) filter (
    where e.event_type::text in (
      'execution_failed',
      'post_execution_verification_failed',
      'provider_auth_verification_failed'
    )
  ) as failure_recorded_at,
  coalesce(bool_or(e.event_type::text = 'device_invalidation_completed'), false) as device_invalidation_completed,
  coalesce(bool_or(e.event_type::text = 'provider_auth_verified'), false) as provider_auth_verified,
  coalesce(
    bool_or(e.event_type::text = 'provider_auth_verification_failed'), false
  ) as provider_auth_verification_failed,
  coalesce(bool_or(e.event_type::text = 'notification_delivery_suppressed'), false) as notification_delivery_suppressed,
  coalesce(bool_or(e.event_type::text = 'operator_recovery_started'), false) as operator_recovery_started,
  coalesce(bool_or(e.event_type::text = 'operator_recovery_completed'), false) as operator_recovery_completed,
  coalesce(bool_or(e.event_type::text = 'request_status_synchronized'), false) as request_status_synchronized,
  max(e.created_at) as last_event_at,
  max(e.created_at) filter (where e.event_type::text = 'operator_recovery_completed') as operator_recovery_completed_at
from app.account_deletion_requests r
left join app.account_deletion_events e
  on e.request_id = r.id
group by
  r.id,
  r.subject_user_id,
  r.requested_by_user_id,
  r.request_status,
  r.requested_at;

comment on view app.account_deletion_lifecycle_state is
  'Read-only event-derived lifecycle summary for governed account deletion '
  'execution, replay, and operator recovery diagnostics.';

revoke all on app.account_deletion_lifecycle_state from anon, authenticated;
grant select on app.account_deletion_lifecycle_state to service_role;
"""


def _load_lock() -> dict:
    return json.loads(LOCK_PATH.read_text(encoding="utf-8"))


def _admin_conninfo() -> str:
    if not os.getenv("DATABASE_URL"):
        pytest.skip(
            "DATABASE_URL is required for isolated Baseline V2 cutover replay tests"
        )
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = "postgres"
    return make_conninfo(**conninfo)


def _db_conninfo(db_name: str) -> str:
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = db_name
    return make_conninfo(**conninfo)


def _drop_isolated_database(admin_conn, db_name: str) -> None:
    drop_sql = sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(db_name))
    force_drop_sql = sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
        sql.Identifier(db_name)
    )
    last_error: BaseException | None = None
    for _ in range(5):
        try:
            admin_conn.execute(drop_sql)
            return
        except psycopg.errors.ObjectInUse as exc:
            last_error = exc
            time.sleep(0.1)

    try:
        admin_conn.execute(force_drop_sql)
        return
    except psycopg.errors.InsufficientPrivilege as force_error:
        last_error = force_error

    for _ in range(10):
        try:
            admin_conn.execute(drop_sql)
            return
        except psycopg.errors.ObjectInUse as exc:
            last_error = exc
            time.sleep(0.2)

    if last_error is not None:
        raise last_error


@contextmanager
def _isolated_database():
    db_name = f"aveli_cutover_replay_{uuid4().hex[:12]}"
    admin_conninfo = _admin_conninfo()
    database_conninfo = _db_conninfo(db_name)

    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name))
        )

    try:
        with psycopg.connect(database_conninfo, autocommit=True) as conn:
            yield conn
    finally:
        with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
            _drop_isolated_database(admin_conn, db_name)


@contextmanager
def _isolated_database_conninfo():
    db_name = f"aveli_cutover_replay_{uuid4().hex[:12]}"
    admin_conninfo = _admin_conninfo()
    database_conninfo = _db_conninfo(db_name)

    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name))
        )

    try:
        yield database_conninfo
    finally:
        with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
            _drop_isolated_database(admin_conn, db_name)


def _replay_to_slot(slot_number: int) -> dict[str, object]:
    slot_paths = list(baseline_v2._slot_paths())
    with _isolated_database() as conn:
        with conn.transaction():
            baseline_v2._ensure_local_substrate(conn)
            for path in slot_paths[:slot_number]:
                conn.execute(path.read_text(encoding="utf-8"))
        cutover_state = baseline_v2_cutover._read_schema_state(conn)
        return {
            "cutover_hash": cutover_state["state_hash"],
            "counts": cutover_state["counts"],
            "runtime_hash": baseline_v2._schema_fingerprint(conn),
        }


def _replay_clean_lineage_from_66_to_final() -> dict[str, object]:
    slot_paths = list(baseline_v2._slot_paths())
    with _isolated_database() as conn:
        with conn.transaction():
            baseline_v2._ensure_local_substrate(conn)
            for path in slot_paths:
                conn.execute(path.read_text(encoding="utf-8"))
        cutover_state = baseline_v2_cutover._read_schema_state(conn)
        projection_exists = bool(
            conn.execute(
                """
                select exists (
                  select 1 from pg_views
                  where schemaname = 'app'
                    and viewname = 'account_deletion_lifecycle_projection'
                )
                """
            ).fetchone()[0]
        )
        return {
            "cutover_hash": cutover_state["state_hash"],
            "counts": cutover_state["counts"],
            "runtime_hash": baseline_v2._schema_fingerprint(conn),
            "projection_exists": projection_exists,
        }


def _replay_production_shaped_lineage_to_final() -> dict[str, object]:
    slot_paths = list(baseline_v2._slot_paths())
    with _isolated_database() as conn:
        with conn.transaction():
            baseline_v2._ensure_local_substrate(conn)
            for path in slot_paths[:66]:
                conn.execute(path.read_text(encoding="utf-8"))
            conn.execute(HISTORICAL_ACCOUNT_DELETION_ROLLOUT_HARDENING_SQL)
            predecessor_state = baseline_v2_cutover._read_schema_state(conn)
            predecessor_runtime_hash = baseline_v2._schema_fingerprint(conn)
            for path in slot_paths[66:]:
                conn.execute(path.read_text(encoding="utf-8"))
        cutover_state = baseline_v2_cutover._read_schema_state(conn)
        projection_exists = bool(
            conn.execute(
                """
                select exists (
                  select 1 from pg_views
                  where schemaname = 'app'
                    and viewname = 'account_deletion_lifecycle_projection'
                )
                """
            ).fetchone()[0]
        )
        return {
            "predecessor_state": predecessor_state,
            "predecessor_runtime_hash": predecessor_runtime_hash,
            "cutover_hash": cutover_state["state_hash"],
            "counts": cutover_state["counts"],
            "runtime_hash": baseline_v2._schema_fingerprint(conn),
            "projection_exists": projection_exists,
        }


@pytest.mark.parametrize(
    ("slot_number", "expected_cutover_hash", "expected_runtime_hash"),
    (
        (
            25,
            "e36c9b2cbb3e963401ee061807607d162c948b8f101507f65ddcf10b7b276307",
            "fc0c1b6caaf7bebbdea905a4745d7af62cdeac615d10ffad5fb93ffe600d4e28",
        ),
        (
            26,
            "e3799c21f12637d84174a638b741e9ce947e0b9b4df9800f1aa94ce3b5ab6f87",
            "aa3b2cfe71b124ae990a69c5f9541ff08841a55f65291f7558709dcc5f3eec6c",
        ),
        (
            27,
            "3cfe178bba82e151dc462b9c1de0c6785ab7cfd7743abb0e43c4cd351df79b8d",
            "a9eb67c5bcaeff49547d8e9fb065d7f6be6a8231b43b19d48c938a06521b7040",
        ),
        (
            28,
            "048bcd82cc93141413bdec1337114e35cd4254a6af8fa38e4d66baf5084f330a",
            "be4df29d0ac6c6036e933acbe1005179d8e68081923918c2b9a4a4aa6bf04711",
        ),
        (
            29,
            "2b46e1197f4228d845736eaa6561a61b5364043236a25a16855809e770e6cc64",
            "61ecf976b5e8bf124685c06cbc3394d6461a1ae16e22ce25ea157cd76c30fdfb",
        ),
    ),
)
def test_cutover_post_state_hashes_match_clean_replay(
    slot_number: int,
    expected_cutover_hash: str,
    expected_runtime_hash: str,
) -> None:
    lock = _load_lock()
    observed = _replay_to_slot(slot_number)
    slot_entry = lock["slots"][slot_number - 1]

    assert observed["cutover_hash"] == expected_cutover_hash
    assert slot_entry["post_state_hash"] == expected_cutover_hash
    assert observed["runtime_hash"] == expected_runtime_hash
    assert observed["runtime_hash"] != slot_entry["post_state_hash"]
    assert observed["counts"] == slot_entry["post_counts"]


def test_slot_25_cutover_hash_is_stable_across_clean_replays() -> None:
    first = _replay_to_slot(25)
    second = _replay_to_slot(25)

    assert first == second


def test_exact_25_slot_artifact_would_allow_24_to_25_but_current_final_artifact_blocks() -> (
    None
):
    lock = _load_lock()
    current_entries = baseline_v2_cutover._lock_slot_entries(lock)
    slot_24_state = {
        "state_hash": current_entries[23]["post_state_hash"],
        "counts": current_entries[23]["post_counts"],
    }

    with pytest.raises(
        baseline_v2_cutover.BaselineV2CutoverError,
        match="more than one unapplied slot",
    ):
        baseline_v2_cutover._build_cutover_plan(current_entries, slot_24_state)

    slot_25_artifact = copy.deepcopy(lock)
    slot_25_artifact["slots"] = slot_25_artifact["slots"][:25]
    slot_25_artifact["schema_verification"]["expected_schema_hash"] = (
        "fc0c1b6caaf7bebbdea905a4745d7af62cdeac615d10ffad5fb93ffe600d4e28"
    )
    slot_25_artifact["schema_verification"]["expected_counts"] = dict(
        slot_25_artifact["slots"][-1]["post_counts"]
    )

    slot_25_entries = baseline_v2_cutover._lock_slot_entries(slot_25_artifact)
    plan = baseline_v2_cutover._build_cutover_plan(slot_25_entries, slot_24_state)

    assert plan["action"] == "apply"
    assert plan["current_slot"]["slot"] == 24
    assert plan["target_slot"]["slot"] == 25
    assert plan["artifact_slot"]["slot"] == 25
    assert plan["applied_slot"]["filename"] == "V2_0025_custom_drip_substrate.sql"


def test_clean_and_production_shaped_lineages_converge_to_final_slot() -> None:
    lock = _load_lock()
    final_slot = lock["slots"][-1]
    assert final_slot["slot"] == len(lock["slots"])

    clean = _replay_clean_lineage_from_66_to_final()
    production_shaped = _replay_production_shaped_lineage_to_final()

    assert clean["cutover_hash"] == final_slot["post_state_hash"]
    assert production_shaped["cutover_hash"] == final_slot["post_state_hash"]
    assert clean["runtime_hash"] == lock["schema_verification"]["expected_schema_hash"]
    assert (
        production_shaped["runtime_hash"]
        == lock["schema_verification"]["expected_schema_hash"]
    )
    assert clean["counts"] == final_slot["post_counts"]
    assert production_shaped["counts"] == final_slot["post_counts"]
    assert clean["projection_exists"] is True
    assert production_shaped["projection_exists"] is True
    assert clean == {
        "cutover_hash": production_shaped["cutover_hash"],
        "counts": production_shaped["counts"],
        "runtime_hash": production_shaped["runtime_hash"],
        "projection_exists": True,
    }


def test_production_rollout_hardening_predecessor_is_named_alternate_not_clean_slot_66() -> (
    None
):
    lock = _load_lock()
    entries = baseline_v2_cutover._lock_slot_entries(lock)
    lineages = baseline_v2_cutover._branch_lineage_entries(lock, entries)
    production_shaped = _replay_production_shaped_lineage_to_final()
    predecessor_state = production_shaped["predecessor_state"]

    assert predecessor_state != {
        "state_hash": entries[65]["post_state_hash"],
        "counts": entries[65]["post_counts"],
    }
    with pytest.raises(
        baseline_v2_cutover.BaselineV2CutoverError,
        match="does not match any accepted lock slot state",
    ):
        baseline_v2_cutover._determine_current_slot(entries, predecessor_state)

    current_index, current_entry, active_entries, lineage_name = (
        baseline_v2_cutover._determine_current_lineage(
            entries,
            predecessor_state,
            alternate_lineages=lineages,
        )
    )

    assert current_index == 65
    assert current_entry["slot"] == 66
    assert current_entry["alternate_predecessor"] is True
    assert lineage_name == "production_0066_rollout_hardening_preapplied"
    assert active_entries[-1]["post_state_hash"] == entries[-1]["post_state_hash"]


def test_unknown_cutover_drift_is_rejected_even_with_alternate_lineage_support() -> (
    None
):
    lock = _load_lock()
    entries = baseline_v2_cutover._lock_slot_entries(lock)
    lineages = baseline_v2_cutover._branch_lineage_entries(lock, entries)
    slot_paths = list(baseline_v2._slot_paths())

    with _isolated_database() as conn:
        with conn.transaction():
            baseline_v2._ensure_local_substrate(conn)
            for path in slot_paths[:66]:
                conn.execute(path.read_text(encoding="utf-8"))
            conn.execute(
                "comment on table app.auth_subjects is "
                "'unknown drift must not be accepted as a cutover predecessor'"
            )
        drift_state = baseline_v2_cutover._read_schema_state(conn)

    with pytest.raises(
        baseline_v2_cutover.BaselineV2CutoverError,
        match="does not match any accepted lock slot state",
    ):
        baseline_v2_cutover._build_stepwise_cutover_windows(
            entries,
            drift_state,
            alternate_lineages=lineages,
        )


def test_converged_final_state_is_accepted_as_clean_noop() -> None:
    lock = _load_lock()
    entries = baseline_v2_cutover._lock_slot_entries(lock)
    lineages = baseline_v2_cutover._branch_lineage_entries(lock, entries)
    final_state = {
        "state_hash": entries[-1]["post_state_hash"],
        "counts": entries[-1]["post_counts"],
    }

    current_index, current_entry, active_entries, lineage_name = (
        baseline_v2_cutover._determine_current_lineage(
            entries,
            final_state,
            alternate_lineages=lineages,
        )
    )
    plan = baseline_v2_cutover._build_cutover_plan(
        entries,
        final_state,
        alternate_lineages=lineages,
    )

    assert current_index == len(entries) - 1
    assert current_entry["slot"] == entries[-1]["slot"]
    assert active_entries == entries
    assert lineage_name == "clean"
    assert plan["action"] == "noop"
    assert plan["lineage_name"] == "clean"


def test_production_shaped_lineage_uses_branch_specific_stepwise_windows() -> None:
    lock = _load_lock()
    entries = baseline_v2_cutover._lock_slot_entries(lock)
    lineages = baseline_v2_cutover._branch_lineage_entries(lock, entries)
    production_shaped = _replay_production_shaped_lineage_to_final()

    windows = baseline_v2_cutover._build_stepwise_cutover_windows(
        entries,
        production_shaped["predecessor_state"],
        alternate_lineages=lineages,
    )

    assert [window[-1]["slot"] for window in windows] == list(
        range(67, entries[-1]["slot"] + 1)
    )
    assert (
        windows[0][-1]["post_state_hash"]
        == lineages[0]["entries"][66]["post_state_hash"]
    )
    assert windows[-1][-1]["post_state_hash"] == entries[-1]["post_state_hash"]


def test_branch_aware_stepwise_cutover_applies_production_shaped_lineage_to_final() -> (
    None
):
    lock = _load_lock()
    entries = baseline_v2_cutover._lock_slot_entries(lock)
    lineages = baseline_v2_cutover._branch_lineage_entries(lock, entries)
    final_slot = entries[-1]
    slot_paths = list(baseline_v2._slot_paths())

    with _isolated_database_conninfo() as database_conninfo:
        with psycopg.connect(database_conninfo, autocommit=True) as conn:
            with conn.transaction():
                baseline_v2._ensure_local_substrate(conn)
                for path in slot_paths[:66]:
                    conn.execute(path.read_text(encoding="utf-8"))
                conn.execute(HISTORICAL_ACCOUNT_DELETION_ROLLOUT_HARDENING_SQL)
            predecessor_state = baseline_v2_cutover._read_schema_state(conn)

        result = baseline_v2_cutover._run_stepwise_db_cutover_phase(
            database_conninfo,
            entries,
            database_label="production-shaped local DB",
            alternate_lineages=lineages,
        )

    assert (
        predecessor_state["state_hash"] == lineages[0]["entries"][65]["post_state_hash"]
    )
    assert (
        result["plan"]["lineage_name"] == "production_0066_rollout_hardening_preapplied"
    )
    assert [slot["slot"] for slot in result["applied_slots"]] == list(
        range(67, final_slot["slot"] + 1)
    )
    assert result["post_state"]["state_hash"] == final_slot["post_state_hash"]
    assert result["post_state"]["counts"] == final_slot["post_counts"]
    assert result["changed_existing_tables"] == {}
    assert result["dropped_existing_tables"] == {
        "app.communication_delivery_failures": 0
    }
