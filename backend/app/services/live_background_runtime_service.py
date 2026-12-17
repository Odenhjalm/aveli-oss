
from __future__ import annotations

import json
import logging
import time
from collections import OrderedDict, deque
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import text_catalog_service

logger = logging.getLogger(__name__)
SURFACE_ID = "media_system.live_background.controls.v1"
_recent: OrderedDict[str, deque[float]] = OrderedDict()


class LiveBackgroundTextBundle(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    bundle_id: Literal["media_system.live_background.v1"]
    locale: Literal["sv-SE"]
    version: Literal["catalog_v1"]
    hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    texts: dict[str, str]


class LiveBackgroundAction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action_id: Literal["retry_effect", "retry_surface", "refresh_library"]
    label_text_id: Literal[
        "media_system.live_background.action.retry",
        "media_system.live_background.action.refresh_library",
    ]


class LiveBackgroundSurface(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    surface_id: Literal["media_system.live_background.controls.v1"]
    bundle_id: Literal["media_system.live_background.v1"]
    text_bundles: list[LiveBackgroundTextBundle]
    actions: list[LiveBackgroundAction]


def read_surface() -> LiveBackgroundSurface:
    """No library read: a failed image request cannot withhold its recovery copy."""
    payload = text_catalog_service.attach_text_bundles(
        {
            "surface_id": SURFACE_ID,
            "bundle_id": text_catalog_service.LIVE_BACKGROUND_BUNDLE_ID,
            "actions": [
                {"action_id": action, "label_text_id": label}
                for action, label in (
                    ("retry_effect", "media_system.live_background.action.retry"),
                    ("retry_surface", "media_system.live_background.action.retry"),
                    ("refresh_library", "media_system.live_background.action.refresh_library"),
                )
            ],
        },
        [text_catalog_service.LIVE_BACKGROUND_BUNDLE_ID],
        text_catalog_service.DEFAULT_LOCALE,
    )
    return LiveBackgroundSurface.model_validate(payload)


class LiveBackgroundPreflightTextBundle(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    bundle_id: Literal["media_system.live_background.preflight.v1"]
    locale: Literal["sv-SE"]
    version: Literal["catalog_v1"]
    hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    texts: dict[str, str]


class LiveBackgroundPreflightAction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action_id: Literal["check_version", "update_app", "retry_preflight_surface"]
    label_text_id: Literal[
        "media_system.live_background.preflight.action.check_version",
        "media_system.live_background.preflight.action.update_app",
        "media_system.live_background.preflight.action.retry_surface",
    ]


class LiveBackgroundPreflightSurface(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    surface_id: Literal["media_system.live_background.preflight.v1"]
    bundle_id: Literal["media_system.live_background.preflight.v1"]
    text_bundles: list[LiveBackgroundPreflightTextBundle] = Field(min_length=1, max_length=1)
    diagnostics_schema: Literal["live_background_diagnostics_v2"]
    actions: list[LiveBackgroundPreflightAction] = Field(min_length=3, max_length=3)


def read_preflight_surface() -> LiveBackgroundPreflightSurface:
    """Separate optional extension; never change the original controls contract."""
    bundle_id = text_catalog_service.LIVE_BACKGROUND_PREFLIGHT_BUNDLE_ID
    payload = text_catalog_service.attach_text_bundles(
        {
            "surface_id": bundle_id,
            "bundle_id": bundle_id,
            "diagnostics_schema": "live_background_diagnostics_v2",
            "actions": [
                {"action_id": action, "label_text_id": label}
                for action, label in (
                    ("check_version", "media_system.live_background.preflight.action.check_version"),
                    ("update_app", "media_system.live_background.preflight.action.update_app"),
                    ("retry_preflight_surface", "media_system.live_background.preflight.action.retry_surface"),
                )
            ],
        },
        [bundle_id],
        text_catalog_service.DEFAULT_LOCALE,
    )
    return LiveBackgroundPreflightSurface.model_validate(payload)


class LiveBackgroundFallbackWarningTextBundle(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    bundle_id: Literal["media_system.live_background.fallback_warning.v1"]
    locale: Literal["sv-SE"]
    version: Literal["catalog_v1"]
    hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    texts: dict[str, str]


class LiveBackgroundFallbackWarningSurface(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    surface_id: Literal["media_system.live_background.fallback_warning.v1"]
    bundle_id: Literal["media_system.live_background.fallback_warning.v1"]
    text_bundles: list[LiveBackgroundFallbackWarningTextBundle] = Field(
        min_length=1, max_length=1
    )


def read_fallback_warning_surface() -> LiveBackgroundFallbackWarningSurface:
    bundle_id = text_catalog_service.LIVE_BACKGROUND_FALLBACK_WARNING_BUNDLE_ID
    payload = text_catalog_service.attach_text_bundles(
        {"surface_id": bundle_id, "bundle_id": bundle_id},
        [bundle_id],
        text_catalog_service.DEFAULT_LOCALE,
    )
    return LiveBackgroundFallbackWarningSurface.model_validate(payload)


class LiveBackgroundDiagnostic(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    attempt_id: str = Field(pattern=r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$")
    sequence: int = Field(ge=1, le=100)
    elapsed_ms: int = Field(ge=0, le=86_400_000)
    stage: Literal["surface", "library", "image", "processor", "publish", "effect", "preparation"]
    event: Literal["started", "succeeded", "failed", "retry", "prepared", "superseded", "view_left"]
    mode: Literal["none", "blur", "image"]
    failure: Literal[
        "network", "timeout", "unauthorized", "validation", "server",
        "unavailable", "image_load", "processor_init", "publish_sync", "unexpected",
        "module_reload_required",
    ] | None = None

    @model_validator(mode="after")
    def _failure_belongs_to_failed_event(self) -> Self:
        if (self.event == "failed") != (self.failure is not None):
            raise ValueError("failure is required exactly for failed events")
        return self


LiveBackgroundV2Stage = Literal[
    "surface", "library", "image", "processor", "publish", "effect", "preparation",
    "version", "support", "module", "wasm", "model", "segmentation", "composition",
    "output", "sender", "cleanup", "fallback",
]
LiveBackgroundV2Failure = Literal[
    "network", "timeout", "unauthorized", "validation", "server", "unavailable",
    "image_load", "processor_init", "publish_sync", "unexpected", "module_reload_required",
    "processor_transform", "frame_stalled", "track_ended", "cleanup_failed",
]


class LiveBackgroundRuntimeMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    build_commit: str | None = Field(pattern=r"^[0-9a-f]{40}$")
    build_number: str | None = Field(pattern=r"^[0-9]{1,32}$")
    browser_family: Literal["chrome", "edge", "firefox", "safari", "other", "unknown"]
    browser_major: int | None = Field(ge=1, le=999)
    os_family: Literal["windows", "macos", "linux", "android", "ios", "other", "unknown"]
    os_major: int | None = Field(ge=1, le=999)


class LiveBackgroundFirstFailure(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    stage: LiveBackgroundV2Stage
    failure: LiveBackgroundV2Failure
    sequence: int = Field(ge=1, le=100)
    elapsed_ms: int = Field(ge=0, le=86_400_000)


class LiveBackgroundDiagnosticV2(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["live_background_diagnostics_v2"]
    attempt_id: str = Field(pattern=r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$")
    sequence: int = Field(ge=1, le=100)
    elapsed_ms: int = Field(ge=0, le=86_400_000)
    stage: LiveBackgroundV2Stage
    event: Literal["started", "succeeded", "failed", "retry", "prepared", "superseded", "view_left", "deferred"]
    mode: Literal["none", "blur", "image"]
    runtime: LiveBackgroundRuntimeMetadata
    failure: LiveBackgroundV2Failure | None = None
    first_failure: LiveBackgroundFirstFailure | None = None

    @model_validator(mode="after")
    def _first_failure_belongs_to_this_attempt(self) -> Self:
        if (self.event == "failed") != (self.failure is not None):
            raise ValueError("failure is required exactly for failed events")
        first = self.first_failure
        if self.event == "failed" and first is None:
            raise ValueError("failed events require first_failure")
        if first is not None:
            if first.sequence > self.sequence or first.elapsed_ms > self.elapsed_ms:
                raise ValueError("first_failure cannot be later than its carrying event")
            if self.event == "failed" and first.sequence == self.sequence:
                if (first.stage, first.failure, first.elapsed_ms) != (
                    self.stage, self.failure, self.elapsed_ms,
                ):
                    raise ValueError("same-sequence first_failure must match the failed event")
        return self


def allow(subject_id: str) -> bool:
    """Same bounded log-ingest pattern as onboarding, without durable identity."""
    now = time.monotonic()
    stamps = _recent.setdefault(subject_id, deque())
    _recent.move_to_end(subject_id)
    while len(_recent) > 4096:
        _recent.popitem(last=False)
    while stamps and now - stamps[0] >= 60:
        stamps.popleft()
    if len(stamps) >= 60:
        return False
    stamps.append(now)
    return True


def record(event: LiveBackgroundDiagnostic) -> None:
    """Logging failure must never interrupt media or disclose raw exceptions."""
    try:
        payload = {
            "schema_version": "live_background_diagnostics_v1",
            "client_reported": True,
            **event.model_dump(exclude_none=True),
        }
        logger.info(
            "LIVE_BACKGROUND_DIAGNOSTIC %s",
            json.dumps(payload, sort_keys=True),
            # Existing filter opt-out prevents implicit user/request identifiers.
            extra={"_aveli_safe_fields_only": True},
        )
    except Exception:
        pass


def record_v2(event: LiveBackgroundDiagnosticV2) -> None:
    """Closed client observations only; nullable runtime fields remain explicit."""
    try:
        payload = {"client_reported": True, **event.model_dump()}
        logger.info(
            "LIVE_BACKGROUND_DIAGNOSTIC %s",
            json.dumps(payload, sort_keys=True),
            extra={"_aveli_safe_fields_only": True},
        )
    except Exception:
        pass
