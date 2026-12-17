from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import logging
from typing import Any, Protocol
from uuid import UUID

from ..db import pool
from ..repositories import communication_delivery as delivery_repo
from ..repositories import communication_provider_adapters as adapter_repo
from ..schemas.communication_provider_adapters import (
    CommunicationProviderAdapterCapabilityClassification,
    CommunicationProviderAdapterHandoffPreparationRequest,
    CommunicationProviderAdapterHandoffResponse,
    CommunicationProviderAdapterHandoffSummary,
    CommunicationProviderAdapterRegistrationRequest,
    CommunicationProviderAdapterRegistrationResponse,
    CommunicationProviderAdapterSummary,
)
from . import communication_governance_service


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.9"
AUTHORITY_OWNER = "backend_provider_adapter_boundary"


class CommunicationProviderAdapterError(RuntimeError):
    pass


class CommunicationProviderAdapterConflictError(CommunicationProviderAdapterError):
    pass


class CommunicationProviderAdapterNotFoundError(CommunicationProviderAdapterError):
    pass


class CommunicationProviderAdapterValidationError(
    CommunicationProviderAdapterError,
    ValueError,
):
    pass


@dataclass(frozen=True)
class ProviderAdapterPreparedCall:
    provider_adapter_ref: str
    channel_ref: str
    transport_instruction_ref: str
    transport_send: bool
    adapter_context: Mapping[str, Any]


@dataclass(frozen=True)
class ProviderAdapterCapability:
    provider_adapter_ref: str
    channel_ref: str
    adapter_kind: str
    transport_family: str
    transport_send: bool = False
    provider_truth: bool = False
    delivery_evidence: bool = False


class CommunicationProviderAdapter(Protocol):
    provider_adapter_ref: str
    channel_ref: str
    adapter_kind: str
    transport_family: str

    def capability(self) -> ProviderAdapterCapability:
        ...

    def prepare_call(
        self,
        delivery_request: Mapping[str, Any],
    ) -> ProviderAdapterPreparedCall:
        ...


@dataclass(frozen=True)
class InertCommunicationProviderAdapter:
    provider_adapter_ref: str
    channel_ref: str
    adapter_kind: str
    transport_family: str

    def capability(self) -> ProviderAdapterCapability:
        return ProviderAdapterCapability(
            provider_adapter_ref=self.provider_adapter_ref,
            channel_ref=self.channel_ref,
            adapter_kind=self.adapter_kind,
            transport_family=self.transport_family,
        )

    def prepare_call(
        self,
        delivery_request: Mapping[str, Any],
    ) -> ProviderAdapterPreparedCall:
        return ProviderAdapterPreparedCall(
            provider_adapter_ref=self.provider_adapter_ref,
            channel_ref=self.channel_ref,
            transport_instruction_ref=(
                f"adapter:{self.provider_adapter_ref}:"
                f"{delivery_request['communication_delivery_request_id']}"
            ),
            transport_send=False,
            adapter_context={
                "authority_phase": AUTHORITY_PHASE,
                "delivery_request_consumed": True,
                "provider_adapter_ref": self.provider_adapter_ref,
                "channel_ref": self.channel_ref,
                "transport_send": False,
                "provider_communication_authority": False,
                "delivery_evidence_authority": False,
                "history_authority": False,
                "recovery_authority": False,
                "frontend_authority": False,
            },
        )


class CommunicationProviderAdapterRegistry:
    def __init__(self) -> None:
        self._by_ref: dict[str, CommunicationProviderAdapter] = {}

    def register(self, adapter: CommunicationProviderAdapter) -> None:
        if adapter.provider_adapter_ref in self._by_ref:
            raise CommunicationProviderAdapterValidationError(
                "duplicate_provider_adapter_ref"
            )
        self._by_ref[adapter.provider_adapter_ref] = adapter

    def lookup(self, provider_adapter_ref: str) -> CommunicationProviderAdapter | None:
        return self._by_ref.get(provider_adapter_ref)

    def lookup_for_channel(self, channel_ref: str) -> CommunicationProviderAdapter | None:
        matches = [
            adapter
            for adapter in self._by_ref.values()
            if adapter.channel_ref == channel_ref
        ]
        if not matches:
            return None
        return sorted(matches, key=lambda item: item.provider_adapter_ref)[0]

    def capabilities(self) -> tuple[ProviderAdapterCapability, ...]:
        return tuple(
            adapter.capability()
            for adapter in sorted(
                self._by_ref.values(),
                key=lambda item: item.provider_adapter_ref,
            )
        )


def build_default_provider_adapter_registry() -> CommunicationProviderAdapterRegistry:
    registry = CommunicationProviderAdapterRegistry()
    catalog = communication_governance_service.read_governance_catalog()
    for channel in catalog.channels:
        registry.register(
            InertCommunicationProviderAdapter(
                provider_adapter_ref=f"inert.{channel.id}",
                channel_ref=str(channel.id),
                adapter_kind=str(channel.id)
                if str(channel.id) in {"push", "email", "in_app"}
                else "future_channel",
                transport_family=str(channel.id)
                if str(channel.id) in {"push", "email", "in_app"}
                else "future_channel",
            )
        )
    return registry


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _jsonable(value[key]) for key in sorted(value)}
    if isinstance(value, list | tuple):
        return [_jsonable(item) for item in value]
    return value


def _sha256_canonical(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        _jsonable(dict(value)),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _registration_fingerprint(
    payload: CommunicationProviderAdapterRegistrationRequest,
) -> str:
    return _sha256_canonical(
        {
            "action": "register_communication_provider_adapter",
            "provider_adapter_ref": payload.provider_adapter_ref,
            "channel_ref": payload.channel_ref,
            "adapter_kind": payload.adapter_kind,
            "transport_family": payload.transport_family,
            "lifecycle_status": payload.lifecycle_status,
            "capability_refs": payload.capability_refs,
            "adapter_metadata": payload.adapter_metadata,
        }
    )


def _handoff_fingerprint(
    payload: CommunicationProviderAdapterHandoffPreparationRequest,
) -> str:
    return _sha256_canonical(
        {
            "action": "prepare_communication_provider_adapter_handoffs",
            "communication_intent_id": payload.communication_intent_id,
            "communication_delivery_id": payload.communication_delivery_id,
            "requested_adapter_refs": payload.requested_adapter_refs,
            "adapter_policy_ref": payload.adapter_policy_ref,
            "handoff_metadata": payload.handoff_metadata,
        }
    )


def _adapter_audit_metadata() -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "provider_adapter_layer": True,
        "adapter_registration": True,
        "transport_send": False,
        "provider_communication_authority": False,
        "delivery_truth": False,
        "delivery_evidence_authority": False,
        "history_authority": False,
        "recovery_authority": False,
        "template_rendering": False,
        "frontend_authority": False,
    }


def _handoff_audit_metadata() -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "provider_adapter_layer": True,
        "delivery_request_consumption": True,
        "transport_send": False,
        "provider_communication_authority": False,
        "delivery_truth": False,
        "delivery_evidence_authority": False,
        "history_authority": False,
        "recovery_authority": False,
        "template_rendering": False,
        "frontend_authority": False,
    }


def _adapter_summary(row: Mapping[str, Any]) -> CommunicationProviderAdapterSummary:
    return CommunicationProviderAdapterSummary(
        communication_provider_adapter_id=str(row["communication_provider_adapter_id"]),
        provider_adapter_ref=str(row["provider_adapter_ref"]),
        channel_ref=str(row["channel_ref"]),
        adapter_kind=str(row["adapter_kind"]),
        transport_family=str(row["transport_family"]),
        lifecycle_status=str(row["lifecycle_status"]),
        capability_refs=dict(row.get("capability_refs") or {}),
        adapter_metadata=dict(row.get("adapter_metadata") or {}),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        registered_by_subject_id=row.get("registered_by_subject_id"),
        registered_at=row["registered_at"],
        activated_at=row.get("activated_at"),
        disabled_at=row.get("disabled_at"),
        deprecated_at=row.get("deprecated_at"),
        retired_at=row.get("retired_at"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _handoff_summary(
    row: Mapping[str, Any],
) -> CommunicationProviderAdapterHandoffSummary:
    return CommunicationProviderAdapterHandoffSummary(
        communication_provider_adapter_handoff_id=str(
            row["communication_provider_adapter_handoff_id"]
        ),
        communication_provider_adapter_id=row.get("communication_provider_adapter_id"),
        provider_adapter_ref=str(row["provider_adapter_ref"]),
        communication_delivery_id=str(row["communication_delivery_id"]),
        communication_delivery_request_id=str(row["communication_delivery_request_id"]),
        communication_intent_id=str(row["communication_intent_id"]),
        channel_ref=str(row["channel_ref"]),
        handoff_state=str(row["handoff_state"]),
        handoff_reason=str(row["handoff_reason"]),
        transport_instruction_ref=str(row["transport_instruction_ref"]),
        adapter_policy_ref=str(row["adapter_policy_ref"]),
        adapter_context=dict(row.get("adapter_context") or {}),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        prepared_by_subject_id=row.get("prepared_by_subject_id"),
        prepared_at=row["prepared_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _emit_provider_adapter_event(
    *,
    event_type: str,
    result: str,
    provider_adapter_ref: str | None = None,
    communication_intent_id: str | None = None,
    communication_delivery_id: str | None = None,
) -> None:
    logger.info(
        "communication_provider_adapter_%s",
        event_type,
        extra={
            "communication_provider_adapter": {
                "event_type": event_type,
                "result": result,
                "provider_adapter_ref": provider_adapter_ref,
                "communication_intent_id": communication_intent_id,
                "communication_delivery_id": communication_delivery_id,
                "authority_phase": AUTHORITY_PHASE,
                "transport_send": False,
                "provider_communication_authority": False,
                "delivery_evidence_authority": False,
                "history_authority": False,
                "recovery_authority": False,
                "frontend_authority": False,
            }
        },
    )


def _validate_governed_channel(channel_ref: str) -> None:
    catalog = communication_governance_service.read_governance_catalog()
    governed_channels = {str(channel.id) for channel in catalog.channels}
    if channel_ref not in governed_channels:
        raise CommunicationProviderAdapterValidationError(
            "communication_channel_not_governed"
        )


async def register_provider_adapter_in_transaction(
    payload: CommunicationProviderAdapterRegistrationRequest,
    *,
    conn: Any,
) -> CommunicationProviderAdapterRegistrationResponse:
    _validate_governed_channel(payload.channel_ref)
    request_fingerprint = _registration_fingerprint(payload)
    existing = await adapter_repo.get_adapter_by_ref_for_update(
        provider_adapter_ref=payload.provider_adapter_ref,
        conn=conn,
    )
    existing_event = await adapter_repo.get_adapter_event_by_request_id(
        provider_adapter_ref=payload.provider_adapter_ref,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_event is not None:
        if str(existing_event["request_fingerprint"]) != request_fingerprint:
            raise CommunicationProviderAdapterConflictError(
                "communication_provider_adapter_registration_conflict"
            )
        if existing is not None:
            return CommunicationProviderAdapterRegistrationResponse(
                adapter=_adapter_summary(existing)
            )
    if existing is not None and str(existing["request_fingerprint"]) == request_fingerprint:
        return CommunicationProviderAdapterRegistrationResponse(
            adapter=_adapter_summary(existing)
        )

    adapter = await adapter_repo.upsert_provider_adapter(
        provider_adapter_ref=payload.provider_adapter_ref,
        channel_ref=payload.channel_ref,
        adapter_kind=payload.adapter_kind,
        transport_family=payload.transport_family,
        lifecycle_status=payload.lifecycle_status,
        capability_refs=_jsonable(payload.capability_refs),
        adapter_metadata={
            **_jsonable(payload.adapter_metadata),
            "authority_phase": AUTHORITY_PHASE,
            "transport_send": False,
            "provider_communication_authority": False,
            "delivery_evidence_authority": False,
            "history_authority": False,
            "recovery_authority": False,
            "template_rendering": False,
            "frontend_authority": False,
        },
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        registered_by_subject_id=payload.registered_by_subject_id,
        conn=conn,
    )
    await adapter_repo.append_provider_adapter_event(
        communication_provider_adapter_id=str(adapter["communication_provider_adapter_id"]),
        provider_adapter_ref=str(adapter["provider_adapter_ref"]),
        communication_provider_adapter_handoff_id=None,
        communication_delivery_id=None,
        communication_intent_id=None,
        event_type="adapter_registered",
        previous_lifecycle_status=(
            str(existing["lifecycle_status"]) if existing is not None else None
        ),
        next_lifecycle_status=str(adapter["lifecycle_status"]),
        actor_subject_id=payload.registered_by_subject_id,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_adapter_audit_metadata(),
        conn=conn,
    )
    return CommunicationProviderAdapterRegistrationResponse(
        adapter=_adapter_summary(adapter)
    )


async def register_provider_adapter(
    payload: CommunicationProviderAdapterRegistrationRequest,
) -> CommunicationProviderAdapterRegistrationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await register_provider_adapter_in_transaction(
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_provider_adapter_event(
        event_type="registered",
        result="accepted",
        provider_adapter_ref=response.adapter.provider_adapter_ref,
    )
    return response


def _adapter_index(
    rows: Sequence[Mapping[str, Any]],
    *,
    requested_adapter_refs: tuple[str, ...],
) -> dict[str, Mapping[str, Any]]:
    requested = set(requested_adapter_refs)
    indexed: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        if requested and str(row["provider_adapter_ref"]) not in requested:
            continue
        channel_ref = str(row["channel_ref"])
        if channel_ref not in indexed:
            indexed[channel_ref] = row
            continue
        current = indexed[channel_ref]
        if str(current["lifecycle_status"]) != "active" and str(
            row["lifecycle_status"]
        ) == "active":
            indexed[channel_ref] = row
    return indexed


def _handoff_state_and_reason(
    delivery_request: Mapping[str, Any],
    adapter: Mapping[str, Any] | None,
) -> tuple[str, str]:
    delivery_request_state = str(delivery_request["delivery_request_state"])
    if delivery_request_state == "deferred":
        return "deferred", "delivery_request_deferred"
    if delivery_request_state == "blocked":
        return "blocked", "delivery_request_blocked"
    if adapter is None:
        return "unsupported", "provider_adapter_not_registered"
    if str(adapter["lifecycle_status"]) != "active":
        return "adapter_inactive", "provider_adapter_not_active"
    return "prepared", "delivery_request_prepared_for_adapter"


def _transport_instruction_ref(
    *,
    adapter: Mapping[str, Any] | None,
    delivery_request: Mapping[str, Any],
) -> str:
    adapter_ref = (
        str(adapter["provider_adapter_ref"])
        if adapter is not None
        else f"unresolved.{delivery_request['channel_ref']}"
    )
    return f"adapter:{adapter_ref}:{delivery_request['communication_delivery_request_id']}"


def _build_handoffs(
    *,
    payload: CommunicationProviderAdapterHandoffPreparationRequest,
    delivery: Mapping[str, Any],
    delivery_requests: Sequence[Mapping[str, Any]],
    adapter_rows: Sequence[Mapping[str, Any]],
    request_fingerprint: str,
) -> tuple[dict[str, Any], ...]:
    adapters_by_channel = _adapter_index(
        adapter_rows,
        requested_adapter_refs=payload.requested_adapter_refs,
    )
    handoffs: list[dict[str, Any]] = []
    for delivery_request in delivery_requests:
        channel_ref = str(delivery_request["channel_ref"])
        adapter = adapters_by_channel.get(channel_ref)
        handoff_state, handoff_reason = _handoff_state_and_reason(
            delivery_request,
            adapter,
        )
        provider_adapter_ref = (
            str(adapter["provider_adapter_ref"])
            if adapter is not None
            else f"unresolved.{channel_ref}"
        )
        handoffs.append(
            {
                "communication_provider_adapter_id": (
                    str(adapter["communication_provider_adapter_id"])
                    if adapter is not None
                    else None
                ),
                "provider_adapter_ref": provider_adapter_ref,
                "communication_delivery_request_id": str(
                    delivery_request["communication_delivery_request_id"]
                ),
                "channel_ref": channel_ref,
                "handoff_state": handoff_state,
                "handoff_reason": handoff_reason,
                "transport_instruction_ref": _transport_instruction_ref(
                    adapter=adapter,
                    delivery_request=delivery_request,
                ),
                "adapter_policy_ref": payload.adapter_policy_ref,
                "adapter_context": {
                    **_jsonable(payload.handoff_metadata),
                    "authority_phase": AUTHORITY_PHASE,
                    "communication_delivery_id": str(
                        delivery["communication_delivery_id"]
                    ),
                    "communication_delivery_request_id": str(
                        delivery_request["communication_delivery_request_id"]
                    ),
                    "delivery_request_consumed": True,
                    "delivery_request_state": str(
                        delivery_request["delivery_request_state"]
                    ),
                    "provider_adapter_ref": provider_adapter_ref,
                    "transport_send": False,
                    "provider_communication_authority": False,
                    "delivery_truth": False,
                    "delivery_evidence_authority": False,
                    "history_authority": False,
                    "recovery_authority": False,
                    "template_rendering": False,
                    "frontend_authority": False,
                },
                "request_id": payload.request_id,
                "request_fingerprint": request_fingerprint,
                "prepared_by_subject_id": payload.prepared_by_subject_id,
            }
        )
    return tuple(handoffs)


async def prepare_provider_adapter_handoffs_in_transaction(
    payload: CommunicationProviderAdapterHandoffPreparationRequest,
    *,
    conn: Any,
) -> CommunicationProviderAdapterHandoffResponse:
    request_fingerprint = _handoff_fingerprint(payload)
    delivery = await delivery_repo.get_delivery_by_intent_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    if delivery is None:
        raise CommunicationProviderAdapterValidationError("communication_delivery_not_found")
    if (
        payload.communication_delivery_id is not None
        and str(delivery["communication_delivery_id"]) != payload.communication_delivery_id
    ):
        raise CommunicationProviderAdapterValidationError("communication_delivery_mismatch")

    existing_event = await adapter_repo.get_handoff_event_by_request_id(
        communication_intent_id=payload.communication_intent_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_event is not None:
        if str(existing_event["request_fingerprint"]) != request_fingerprint:
            raise CommunicationProviderAdapterConflictError(
                "communication_provider_adapter_handoff_conflict"
            )
        rows = await adapter_repo.list_adapter_handoffs_for_delivery(
            communication_delivery_id=str(delivery["communication_delivery_id"]),
            conn=conn,
        )
        return _handoff_response(delivery=delivery, rows=rows)

    delivery_requests = await delivery_repo.list_delivery_requests_for_delivery(
        communication_delivery_id=str(delivery["communication_delivery_id"]),
        conn=conn,
    )
    channel_refs = tuple(
        sorted({str(request["channel_ref"]) for request in delivery_requests})
    )
    adapter_rows = await adapter_repo.list_provider_adapters_for_channels(
        channel_refs=channel_refs,
        conn=conn,
    )
    handoffs = _build_handoffs(
        payload=payload,
        delivery=delivery,
        delivery_requests=delivery_requests,
        adapter_rows=adapter_rows,
        request_fingerprint=request_fingerprint,
    )
    rows = await adapter_repo.replace_adapter_handoffs(
        communication_delivery_id=str(delivery["communication_delivery_id"]),
        communication_intent_id=payload.communication_intent_id,
        handoffs=handoffs,
        conn=conn,
    )
    prepared_count = sum(1 for row in rows if str(row["handoff_state"]) == "prepared")
    await adapter_repo.append_provider_adapter_event(
        communication_provider_adapter_id=None,
        provider_adapter_ref=None,
        communication_provider_adapter_handoff_id=None,
        communication_delivery_id=str(delivery["communication_delivery_id"]),
        communication_intent_id=payload.communication_intent_id,
        event_type=(
            "adapter_handoffs_prepared"
            if prepared_count > 0
            else "adapter_handoffs_blocked"
        ),
        previous_lifecycle_status=None,
        next_lifecycle_status=None,
        actor_subject_id=payload.prepared_by_subject_id,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_handoff_audit_metadata(),
        conn=conn,
    )
    return _handoff_response(delivery=delivery, rows=rows)


async def prepare_provider_adapter_handoffs(
    payload: CommunicationProviderAdapterHandoffPreparationRequest,
) -> CommunicationProviderAdapterHandoffResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await prepare_provider_adapter_handoffs_in_transaction(
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_provider_adapter_event(
        event_type="handoffs_prepared",
        result="accepted",
        communication_intent_id=response.communication_intent_id,
        communication_delivery_id=response.communication_delivery_id,
    )
    return response


def _handoff_response(
    *,
    delivery: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]],
) -> CommunicationProviderAdapterHandoffResponse:
    prepared_count = sum(1 for row in rows if str(row["handoff_state"]) == "prepared")
    deferred_count = sum(1 for row in rows if str(row["handoff_state"]) == "deferred")
    unsupported_count = sum(
        1 for row in rows if str(row["handoff_state"]) == "unsupported"
    )
    blocked_count = len(rows) - prepared_count - deferred_count - unsupported_count
    return CommunicationProviderAdapterHandoffResponse(
        communication_delivery_id=str(delivery["communication_delivery_id"]),
        communication_intent_id=str(delivery["communication_intent_id"]),
        prepared_handoff_count=prepared_count,
        deferred_handoff_count=deferred_count,
        blocked_handoff_count=blocked_count,
        unsupported_handoff_count=unsupported_count,
        handoffs=tuple(_handoff_summary(row) for row in rows),
    )


def read_communication_provider_adapter_capabilities() -> (
    CommunicationProviderAdapterCapabilityClassification
):
    return CommunicationProviderAdapterCapabilityClassification()


__all__ = [
    "CommunicationProviderAdapter",
    "CommunicationProviderAdapterConflictError",
    "CommunicationProviderAdapterError",
    "CommunicationProviderAdapterNotFoundError",
    "CommunicationProviderAdapterRegistry",
    "CommunicationProviderAdapterValidationError",
    "InertCommunicationProviderAdapter",
    "ProviderAdapterCapability",
    "ProviderAdapterPreparedCall",
    "build_default_provider_adapter_registry",
    "prepare_provider_adapter_handoffs",
    "prepare_provider_adapter_handoffs_in_transaction",
    "read_communication_provider_adapter_capabilities",
    "register_provider_adapter",
    "register_provider_adapter_in_transaction",
]
