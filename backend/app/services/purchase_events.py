from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..schemas.purchase_event import CanonicalPurchaseEvent


class PurchaseEventReplayStatus(str, Enum):
    new = "new"
    replay = "replay"
    collision = "collision"


@dataclass(frozen=True)
class PurchaseEventIdempotencyRecord:
    key: str
    fingerprint: tuple[object, ...]


def purchase_event_idempotency_key(event: CanonicalPurchaseEvent) -> str:
    return f"{event.provider.value}:{event.provider_event_id}"


def purchase_event_raw_provider_event_id(event: CanonicalPurchaseEvent) -> str:
    return event.provider_event_id


def purchase_event_fingerprint(event: CanonicalPurchaseEvent) -> tuple[object, ...]:
    return (
        event.provider.value,
        event.provider_event_id,
        event.provider_transaction_id,
        event.provider_original_transaction_id,
        event.product_key,
        str(event.user_id),
        event.platform.value,
        event.event_type.value,
        event.event_timestamp.isoformat(),
        event.raw_payload_reference,
    )


def purchase_event_idempotency_record(
    event: CanonicalPurchaseEvent,
) -> PurchaseEventIdempotencyRecord:
    return PurchaseEventIdempotencyRecord(
        key=purchase_event_idempotency_key(event),
        fingerprint=purchase_event_fingerprint(event),
    )


def classify_purchase_event_replay(
    existing: PurchaseEventIdempotencyRecord | None,
    incoming: CanonicalPurchaseEvent,
) -> PurchaseEventReplayStatus:
    if existing is None:
        return PurchaseEventReplayStatus.new

    incoming_record = purchase_event_idempotency_record(incoming)
    if existing.key != incoming_record.key:
        return PurchaseEventReplayStatus.new
    if existing.fingerprint == incoming_record.fingerprint:
        return PurchaseEventReplayStatus.replay
    return PurchaseEventReplayStatus.collision


__all__ = [
    "PurchaseEventIdempotencyRecord",
    "PurchaseEventReplayStatus",
    "classify_purchase_event_replay",
    "purchase_event_fingerprint",
    "purchase_event_idempotency_key",
    "purchase_event_idempotency_record",
    "purchase_event_raw_provider_event_id",
]
