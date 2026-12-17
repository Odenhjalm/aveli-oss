from __future__ import annotations

from hashlib import sha256
import json
from threading import Lock
from typing import Any, NoReturn

from pydantic import BaseModel, ConfigDict


DEFAULT_POLICY_VERSION_ID = "app_review_policy_v1"
DEFAULT_POLICY_CREATED_AT = "2026-06-14T00:00:00+00:00"
DEFAULT_POLICY_DESCRIPTION = "Initial App Review pre-flight policy rules."
DEFAULT_POLICY_RULE_IDS: tuple[str, ...] = (
    "counterfactual_no_difference",
    "failed_stage_without_cluster",
    "invalid_payment_routing",
    "missing_apple_verification_breakdown",
    "missing_entry_state_summary",
    "missing_router_decision_chain",
    "missing_verification_step",
    "settlement_without_successful_verification",
    "unauthorized_home_access",
    "unclassified_apple_failure",
)


class PolicyVersion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    policy_version_id: str
    created_at: str
    active: bool
    ruleset_hash: str
    description: str


class PolicyVersionRegistry:
    def __init__(self, versions: list[PolicyVersion] | None = None) -> None:
        self._lock = Lock()
        self._versions: dict[str, PolicyVersion] = {}
        self._active_policy_version_id: str | None = None
        for version in versions or [default_policy_version()]:
            self.register(version)

    def register(self, version: PolicyVersion) -> PolicyVersion:
        normalized_id = _normalized_text(version.policy_version_id)
        if not normalized_id:
            raise ValueError("policy_version_id must be non-empty")
        should_invalidate_cache = False
        with self._lock:
            if normalized_id in self._versions:
                raise ValueError(f"Policy version already exists: {normalized_id}")
            previous_active = self._active_policy_version_id
            stored = version.model_copy(
                update={
                    "policy_version_id": normalized_id,
                    "active": False,
                }
            )
            self._versions[normalized_id] = stored
            if version.active or self._active_policy_version_id is None:
                self._active_policy_version_id = normalized_id
                should_invalidate_cache = previous_active != normalized_id
        if should_invalidate_cache:
            _invalidate_policy_caches()
        return self.get(normalized_id)

    def activate(self, policy_version_id: str) -> PolicyVersion:
        normalized_id = _normalized_text(policy_version_id)
        should_invalidate_cache = False
        with self._lock:
            if normalized_id not in self._versions:
                raise KeyError(f"Unknown policy version: {normalized_id}")
            previous_active = self._active_policy_version_id
            self._active_policy_version_id = normalized_id
            should_invalidate_cache = previous_active != normalized_id
        if should_invalidate_cache:
            _invalidate_policy_caches()
        return self.get(normalized_id)

    def get(self, policy_version_id: str) -> PolicyVersion:
        normalized_id = _normalized_text(policy_version_id)
        version = self._versions[normalized_id]
        return version.model_copy(
            update={"active": normalized_id == self._active_policy_version_id}
        )

    def active(self) -> PolicyVersion:
        if self._active_policy_version_id is None:
            raise RuntimeError("No active policy version is registered")
        return self.get(self._active_policy_version_id)

    def list_versions(self) -> list[PolicyVersion]:
        return [self.get(policy_version_id) for policy_version_id in self._versions]

    def replace(self, version: PolicyVersion) -> NoReturn:
        del version
        raise RuntimeError("Policy versions are immutable and cannot be replaced")


def default_policy_version() -> PolicyVersion:
    return PolicyVersion(
        policy_version_id=DEFAULT_POLICY_VERSION_ID,
        created_at=DEFAULT_POLICY_CREATED_AT,
        active=True,
        ruleset_hash=ruleset_hash(DEFAULT_POLICY_RULE_IDS),
        description=DEFAULT_POLICY_DESCRIPTION,
    )


def ruleset_hash(rule_ids: tuple[str, ...] | list[str]) -> str:
    payload = {
        "rule_ids": sorted(str(rule_id).strip() for rule_id in rule_ids),
    }
    return sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def _normalized_text(value: Any) -> str:
    return str(value or "").strip()


def _invalidate_policy_caches() -> None:
    from .app_review_cache import get_default_explanation_cache

    get_default_explanation_cache().invalidate_all()


_DEFAULT_REGISTRY = PolicyVersionRegistry()


def get_default_policy_registry() -> PolicyVersionRegistry:
    return _DEFAULT_REGISTRY


def get_active_policy_version() -> PolicyVersion:
    return _DEFAULT_REGISTRY.active()


__all__ = [
    "DEFAULT_POLICY_RULE_IDS",
    "DEFAULT_POLICY_VERSION_ID",
    "PolicyVersion",
    "PolicyVersionRegistry",
    "default_policy_version",
    "get_active_policy_version",
    "get_default_policy_registry",
    "ruleset_hash",
]
