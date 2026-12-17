from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings, settings
from app.schemas.account_deletion import AccountDeletionSelfServiceExecuteRequest
from app.services import account_deletion_service

pytestmark = pytest.mark.anyio("asyncio")

ROOT = Path(__file__).resolve().parents[2]


def _defaults_without_local_env(monkeypatch, *aliases: str) -> Settings:
    for alias in aliases:
        monkeypatch.delenv(alias, raising=False)
    monkeypatch.setenv("SUPABASE_URL", "https://sample-bde39a.example.invalid")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_API_KEY", "sb_publishable_dummy")
    monkeypatch.setenv("SUPABASE_SECRET_API_KEY", "sb_secret_dummy")
    return Settings(_env_file=None)


def test_self_service_execution_flags_default_fail_closed(monkeypatch) -> None:
    defaults = _defaults_without_local_env(
        monkeypatch,
        "ACCOUNT_DELETION_SELF_SERVICE_EXECUTOR_ENABLED",
        "ACCOUNT_DELETION_SELF_SERVICE_EXECUTE_ENABLED",
        "ACCOUNT_DELETION_SELF_SERVICE_INTERNAL_ONLY",
    )

    assert defaults.account_deletion_self_service_executor_enabled is False
    assert defaults.account_deletion_self_service_execute_enabled is False
    assert defaults.account_deletion_self_service_internal_only is True


async def test_disabled_current_executor_fails_before_dry_run_or_mutation(monkeypatch) -> None:
    async def fail_dry_run(*args, **kwargs):
        raise AssertionError("disabled execution must fail before the dry run")

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", False)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fail_dry_run,
    )

    with pytest.raises(account_deletion_service.AccountDeletionExecutionDisabled) as exc:
        await account_deletion_service.execute_self_service_deletion_saga(
            {"id": "11111111-1111-4111-8111-111111111111"},
            preflight_digest="a" * 64,
            premium_access_relinquish_acknowledged=True,
        )

    assert exc.value.code == "account_deletion_self_service_executor_disabled"


def test_retired_phase4a_token_runtime_remains_quarantined() -> None:
    retired_symbols = (
        "create_or_reuse_self_service_idempotency_record",
        "issue_account_deletion_replay_token",
        "validate_account_deletion_replay_token",
        "build_account_deletion_replay_projection",
        "_replay_token_hash",
    )
    for symbol in retired_symbols:
        assert not hasattr(account_deletion_service, symbol)

    assert set(AccountDeletionSelfServiceExecuteRequest.model_fields) == {
        "preflight_digest",
        "premium_access_relinquish_acknowledged",
        "password",  # Public release proof; never a persisted replay token.
    }


def test_phase4a_tables_remain_service_role_only_locked_substrate() -> None:
    source = (
        ROOT
        / "backend"
        / "supabase"
        / "baseline_v2_slots"
        / "V2_0069_account_deletion_self_service_execution_replay.sql"
    ).read_text(encoding="utf-8")

    for table in (
        "account_deletion_self_service_idempotency",
        "account_deletion_replay_tokens",
        "account_deletion_saga_checkpoints",
    ):
        assert f"create table app.{table}" in source
        assert f"revoke all on app.{table} from anon, authenticated" in source
    assert "grant select, insert, update on app.account_deletion_replay_tokens to service_role" in source
