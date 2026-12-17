from __future__ import annotations

from copy import deepcopy
from threading import Lock
from typing import Any


class ExplanationCache:
    def __init__(self) -> None:
        self._lock = Lock()
        self._explanations: dict[str, tuple[int, Any]] = {}
        self._preflight_reports: dict[tuple[str, str, int], Any] = {}
        self._policy_results: dict[str, Any] = {}
        self._counterfactual_results: dict[tuple[str, int], Any] = {}

    def get_explanation(self, flow_id: str, *, revision: int) -> Any | None:
        with self._lock:
            cached = self._explanations.get(flow_id)
        if cached is None or cached[0] != revision:
            return None
        return _copy_value(cached[1])

    def set_explanation(self, flow_id: str, *, revision: int, explanation: Any) -> None:
        with self._lock:
            self._explanations[flow_id] = (revision, _copy_value(explanation))

    def get_preflight_report(
        self,
        flow_id: str,
        *,
        policy_version_id: str,
        revision: int,
    ) -> Any | None:
        key = (flow_id, policy_version_id, revision)
        with self._lock:
            cached = self._preflight_reports.get(key)
        return _copy_value(cached) if cached is not None else None

    def set_preflight_report(
        self,
        flow_id: str,
        *,
        policy_version_id: str,
        revision: int,
        report: Any,
    ) -> None:
        key = (flow_id, policy_version_id, revision)
        with self._lock:
            self._preflight_reports[key] = _copy_value(report)

    def get_policy_result(self, evaluation_context_hash: str) -> Any | None:
        with self._lock:
            cached = self._policy_results.get(evaluation_context_hash)
        return _copy_value(cached) if cached is not None else None

    def set_policy_result(self, evaluation_context_hash: str, result: Any) -> None:
        with self._lock:
            self._policy_results[evaluation_context_hash] = _copy_value(result)

    def get_counterfactual_result(
        self,
        scenario_hash: str,
        *,
        revision: int,
    ) -> Any | None:
        with self._lock:
            cached = self._counterfactual_results.get((scenario_hash, revision))
        return _copy_value(cached) if cached is not None else None

    def set_counterfactual_result(
        self,
        scenario_hash: str,
        *,
        revision: int,
        result: Any,
    ) -> None:
        with self._lock:
            self._counterfactual_results[(scenario_hash, revision)] = _copy_value(
                result
            )

    def invalidate_flow(self, flow_id: str) -> None:
        with self._lock:
            self._explanations.pop(flow_id, None)
            self._preflight_reports = {
                key: value
                for key, value in self._preflight_reports.items()
                if key[0] != flow_id
            }
            self._policy_results.clear()
            self._counterfactual_results.clear()

    def invalidate_policy(self, policy_version_id: str) -> None:
        with self._lock:
            self._preflight_reports = {
                key: value
                for key, value in self._preflight_reports.items()
                if key[1] != policy_version_id
            }
            self._policy_results.clear()

    def invalidate_all(self) -> None:
        with self._lock:
            self._explanations.clear()
            self._preflight_reports.clear()
            self._policy_results.clear()
            self._counterfactual_results.clear()


_DEFAULT_CACHE = ExplanationCache()


def get_default_explanation_cache() -> ExplanationCache:
    return _DEFAULT_CACHE


def _copy_value(value: Any) -> Any:
    if hasattr(value, "model_copy"):
        return value.model_copy(deep=True)
    return deepcopy(value)


__all__ = ["ExplanationCache", "get_default_explanation_cache"]
