from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

CANONICAL_DESKTOP_ENGINE_FAMILIES = frozenset({"chromium", "firefox", "webkit"})

CANONICAL_BROWSER_ENGINE_FAMILIES = frozenset(
    {
        "chromium",
        "firefox",
        "webkit",
        "future_mobile_browser_engine",
        "experimental_browser_engine",
        "unsupported_browser_engine",
    }
)

CANONICAL_BROWSER_CLASSES = frozenset(
    {
        "required_desktop_engine",
        "future_mobile_browser_engine",
        "experimental_browser_engine",
        "unsupported_browser_engine",
    }
)

BROWSER_MATRIX_ADMISSION_STATUSES = frozenset(
    {
        "admitted",
        "future",
        "blocked",
    }
)

BROWSER_MATRIX_EXECUTION_CAPABILITIES = frozenset(
    {
        "browser_engine_execution_available",
        "future_execution_not_admitted",
        "experimental_execution_not_admitted",
        "unsupported_execution_not_admitted",
    }
)

BROWSER_MATRIX_SUPPORT_POLICIES = frozenset(
    {
        "required_validation",
        "future_validation",
        "experimental_not_admitted",
        "unsupported_not_admitted",
    }
)

BROWSER_MATRIX_EXPERIMENTAL_STATUSES = frozenset(
    {
        "stable",
        "future",
        "experimental",
        "unsupported",
    }
)

BRANDED_BROWSER_IDENTIFIERS = frozenset(
    {
        "brave",
        "chrome",
        "edge",
        "google_chrome",
        "microsoft_edge",
        "opera",
        "safari",
        "vivaldi",
    }
)

FORBIDDEN_BROWSER_METADATA_KEYS = frozenset(
    {
        "access_token",
        "authorization",
        "brand",
        "browser_brand",
        "credential",
        "credentials",
        "evidence",
        "password",
        "raw_secret",
        "secret",
        "token",
    }
)

FORBIDDEN_BROWSER_METADATA_MARKERS = (
    "backend/.env",
    "service_role",
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _normalize_nonblank(value: str, *, field_name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{field_name} must not be blank")
    return normalized


def _normalize_token(value: str, *, field_name: str) -> str:
    return _normalize_nonblank(value, field_name=field_name).lower()


def _reject_branded_identifier(value: str, *, field_name: str) -> None:
    normalized = value.lower().replace("-", "_").replace(" ", "_")
    if normalized in BRANDED_BROWSER_IDENTIFIERS:
        raise ValueError(f"{field_name} must not be a branded browser identifier")


def normalize_browser_metadata(metadata: Mapping[str, Any]) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("browser metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_BROWSER_METADATA_KEYS:
            raise ValueError(f"browser metadata key is forbidden: {key}")
        value_text = str(raw_value).lower()
        if any(marker in lowered for marker in FORBIDDEN_BROWSER_METADATA_MARKERS):
            raise ValueError(f"browser metadata contains forbidden marker: {key}")
        if any(marker in value_text for marker in FORBIDDEN_BROWSER_METADATA_MARKERS):
            raise ValueError(f"browser metadata contains forbidden marker: {key}")
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_browser_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


def browser_class_for_engine_family(engine_family: str) -> str:
    normalized = _normalize_token(engine_family, field_name="engine_family")
    if normalized in CANONICAL_DESKTOP_ENGINE_FAMILIES:
        return "required_desktop_engine"
    if normalized == "future_mobile_browser_engine":
        return "future_mobile_browser_engine"
    if normalized == "experimental_browser_engine":
        return "experimental_browser_engine"
    if normalized == "unsupported_browser_engine":
        return "unsupported_browser_engine"
    raise ValueError("unknown browser engine family")


@dataclass(frozen=True, slots=True)
class BrowserMatrixOwners:
    matrix_owner: str
    authority_owner: str
    lifecycle_owner: str
    registry_owner: str
    admission_owner: str
    metadata_owner: str
    acceptance_platform_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "matrix_owner",
            "authority_owner",
            "lifecycle_owner",
            "registry_owner",
            "admission_owner",
            "metadata_owner",
            "acceptance_platform_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


@dataclass(frozen=True, slots=True)
class BrowserMatrixAdmissionRequest:
    browser_id: str
    engine_family: str
    execution_capability: str
    support_policy: str
    experimental_status: str
    version_metadata: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        browser_id = _normalize_token(self.browser_id, field_name="browser_id")
        engine_family = _normalize_token(self.engine_family, field_name="engine_family")
        _reject_branded_identifier(browser_id, field_name="browser_id")
        _reject_branded_identifier(engine_family, field_name="engine_family")
        object.__setattr__(self, "browser_id", browser_id)
        object.__setattr__(self, "engine_family", engine_family)
        object.__setattr__(
            self,
            "execution_capability",
            _normalize_token(
                self.execution_capability,
                field_name="execution_capability",
            ),
        )
        object.__setattr__(
            self,
            "support_policy",
            _normalize_token(self.support_policy, field_name="support_policy"),
        )
        object.__setattr__(
            self,
            "experimental_status",
            _normalize_token(
                self.experimental_status,
                field_name="experimental_status",
            ),
        )
        object.__setattr__(
            self,
            "version_metadata",
            normalize_browser_metadata(self.version_metadata),
        )
        object.__setattr__(self, "metadata", normalize_browser_metadata(self.metadata))
        validate_browser_admission_request(self)


@dataclass(frozen=True, slots=True)
class BrowserMatrixEntry:
    browser_id: str
    engine_family: str
    browser_class: str
    admission_status: str
    execution_capability: str
    support_policy: str
    experimental_status: str
    lifecycle_state: str
    owners: BrowserMatrixOwners
    created_at: datetime
    updated_at: datetime
    version_metadata: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        browser_id = _normalize_token(self.browser_id, field_name="browser_id")
        engine_family = _normalize_token(self.engine_family, field_name="engine_family")
        browser_class = _normalize_token(self.browser_class, field_name="browser_class")
        _reject_branded_identifier(browser_id, field_name="browser_id")
        _reject_branded_identifier(engine_family, field_name="engine_family")
        object.__setattr__(self, "browser_id", browser_id)
        object.__setattr__(self, "engine_family", engine_family)
        object.__setattr__(self, "browser_class", browser_class)
        object.__setattr__(
            self,
            "admission_status",
            _normalize_token(
                self.admission_status,
                field_name="admission_status",
            ),
        )
        object.__setattr__(
            self,
            "execution_capability",
            _normalize_token(
                self.execution_capability,
                field_name="execution_capability",
            ),
        )
        object.__setattr__(
            self,
            "support_policy",
            _normalize_token(self.support_policy, field_name="support_policy"),
        )
        object.__setattr__(
            self,
            "experimental_status",
            _normalize_token(
                self.experimental_status,
                field_name="experimental_status",
            ),
        )
        object.__setattr__(
            self,
            "lifecycle_state",
            _normalize_token(self.lifecycle_state, field_name="lifecycle_state"),
        )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        object.__setattr__(
            self,
            "version_metadata",
            normalize_browser_metadata(self.version_metadata),
        )
        object.__setattr__(self, "metadata", normalize_browser_metadata(self.metadata))
        validate_browser_matrix_entry(self)


def validate_browser_admission_request(
    request: BrowserMatrixAdmissionRequest,
) -> None:
    if request.engine_family not in CANONICAL_BROWSER_ENGINE_FAMILIES:
        raise ValueError("browser engine family is not canonical")
    if request.execution_capability not in BROWSER_MATRIX_EXECUTION_CAPABILITIES:
        raise ValueError("browser execution capability is not canonical")
    if request.support_policy not in BROWSER_MATRIX_SUPPORT_POLICIES:
        raise ValueError("browser support policy is not canonical")
    if request.experimental_status not in BROWSER_MATRIX_EXPERIMENTAL_STATUSES:
        raise ValueError("browser experimental status is not canonical")


def validate_browser_matrix_entry(entry: BrowserMatrixEntry) -> None:
    if entry.engine_family not in CANONICAL_BROWSER_ENGINE_FAMILIES:
        raise ValueError("browser matrix entry has non-canonical engine family")
    if entry.browser_class not in CANONICAL_BROWSER_CLASSES:
        raise ValueError("browser matrix entry has non-canonical browser class")
    expected_browser_class = browser_class_for_engine_family(entry.engine_family)
    if entry.browser_class != expected_browser_class:
        raise ValueError("browser class does not match engine family")
    if entry.admission_status not in BROWSER_MATRIX_ADMISSION_STATUSES:
        raise ValueError("browser matrix entry has non-canonical admission status")
    if entry.execution_capability not in BROWSER_MATRIX_EXECUTION_CAPABILITIES:
        raise ValueError("browser matrix entry has non-canonical execution capability")
    if entry.support_policy not in BROWSER_MATRIX_SUPPORT_POLICIES:
        raise ValueError("browser matrix entry has non-canonical support policy")
    if entry.experimental_status not in BROWSER_MATRIX_EXPERIMENTAL_STATUSES:
        raise ValueError("browser matrix entry has non-canonical experimental status")
    if entry.updated_at < entry.created_at:
        raise ValueError("browser matrix update time cannot precede creation time")
