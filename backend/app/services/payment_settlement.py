from __future__ import annotations

from dataclasses import dataclass
from typing import NoReturn, Protocol

from ..schemas.purchase_event import CanonicalPurchaseEvent
from ..repositories.purchase_settlement_events import (
    PurchaseSettlementEventIdentity,
    settlement_event_identity,
    settlement_event_idempotency_key,
)
from .purchase_events import purchase_event_idempotency_key


class PaymentSettlementNotImplementedError(NotImplementedError):
    pass


class EntitlementMutationBeforePaymentError(RuntimeError):
    pass


class DirectProviderEntitlementMutationError(RuntimeError):
    pass


class ProviderVerificationAdapter(Protocol):
    def to_canonical_purchase_event(  # noqa: E704
        self,
        *,
        raw_payload_reference: str,
    ) -> CanonicalPurchaseEvent: ...  # noqa: E704


@dataclass(frozen=True)
class CanonicalSettlementRequest:
    event: CanonicalPurchaseEvent
    order_id: str | None = None

    @property
    def provider(self) -> str:
        return self.event.provider.value

    @property
    def product_key(self) -> str:
        return self.event.product_key

    @property
    def provider_event_id(self) -> str:
        return self.event.provider_event_id


@dataclass(frozen=True)
class PaidPaymentRecordingResult:
    order_id: str
    provider: str
    provider_reference: str
    status: str = "paid"
    order_marked_paid: bool = False
    payment_recorded: bool = False
    existing_paid_payment: bool = False

    @property
    def paid_payment_proven(self) -> bool:
        return self.status == "paid" and (
            self.payment_recorded or self.existing_paid_payment
        )


@dataclass(frozen=True)
class CourseEntitlementResult:
    user_id: str
    course_id: str
    source: str = "purchase"
    entitlement_mutated: bool = False
    enrollment_id: str | None = None

    @property
    def is_purchase_source(self) -> bool:
        return self.source == "purchase"


@dataclass(frozen=True)
class MembershipEntitlementResult:
    user_id: str
    status: str
    source: str = "purchase"
    entitlement_mutated: bool = False
    membership_id: str | None = None

    @property
    def is_purchase_source(self) -> bool:
        return self.source == "purchase"


@dataclass(frozen=True)
class CanonicalSettlementResult:
    request: CanonicalSettlementRequest
    idempotency_key: str
    payment: PaidPaymentRecordingResult | None = None
    course_entitlement: CourseEntitlementResult | None = None
    membership_entitlement: MembershipEntitlementResult | None = None
    replayed: bool = False

    @property
    def entitlement_mutated(self) -> bool:
        return bool(
            (
                self.course_entitlement
                and self.course_entitlement.entitlement_mutated
            )
            or (
                self.membership_entitlement
                and self.membership_entitlement.entitlement_mutated
            )
        )


_FORBIDDEN_PROVIDER_ENTITLEMENT_METHODS = frozenset(
    {
        "create_course_enrollment",
        "grant_access",
        "grant_course_access",
        "grant_membership_access",
        "mutate_entitlement",
        "revoke_course_enrollment",
        "settle_entitlement",
        "upsert_membership_record",
    }
)


def _optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    return normalized or None


def assert_payment_recorded_before_entitlement(*, payment_recorded: bool) -> None:
    if not payment_recorded:
        raise EntitlementMutationBeforePaymentError(
            "entitlement mutation requires a recorded payment"
        )


def assert_paid_payment_result_before_entitlement(
    payment: PaidPaymentRecordingResult | None,
) -> None:
    assert_payment_recorded_before_entitlement(
        payment_recorded=bool(payment and payment.paid_payment_proven)
    )


def assert_provider_adapter_has_no_entitlement_authority(adapter: object) -> None:
    forbidden = [
        name
        for name in _FORBIDDEN_PROVIDER_ENTITLEMENT_METHODS
        if hasattr(adapter, name)
    ]
    if forbidden:
        joined = ", ".join(sorted(forbidden))
        raise DirectProviderEntitlementMutationError(
            f"provider adapter exposes entitlement authority: {joined}"
        )


def build_settlement_request(
    event: CanonicalPurchaseEvent,
    *,
    order_id: str | None = None,
) -> CanonicalSettlementRequest:
    return CanonicalSettlementRequest(
        event=event,
        order_id=_optional_text(order_id),
    )


def build_environment_scoped_settlement_idempotency_key(
    event: CanonicalPurchaseEvent,
    *,
    provider_environment: str,
) -> str:
    return settlement_event_idempotency_key(
        event,
        provider_environment=provider_environment,
    )


def build_environment_scoped_settlement_identity(
    event: CanonicalPurchaseEvent,
    *,
    provider_environment: str,
) -> PurchaseSettlementEventIdentity:
    return settlement_event_identity(
        event,
        provider_environment=provider_environment,
    )


def build_settlement_result(
    request: CanonicalSettlementRequest,
    *,
    payment: PaidPaymentRecordingResult | None = None,
    course_entitlement: CourseEntitlementResult | None = None,
    membership_entitlement: MembershipEntitlementResult | None = None,
    replayed: bool = False,
) -> CanonicalSettlementResult:
    if course_entitlement is not None or membership_entitlement is not None:
        assert_paid_payment_result_before_entitlement(payment)

    return CanonicalSettlementResult(
        request=request,
        idempotency_key=purchase_event_idempotency_key(request.event),
        payment=payment,
        course_entitlement=course_entitlement,
        membership_entitlement=membership_entitlement,
        replayed=replayed,
    )


async def settle_purchase_event(
    event: CanonicalPurchaseEvent,
) -> NoReturn:
    raise PaymentSettlementNotImplementedError(
        "provider-neutral purchase settlement is a Phase 3A boundary skeleton"
    )


async def settle_verified_education_checkout(**kwargs):
    """Versioned boundary; the v3 service revalidates all frozen payment facts."""
    from .education_package_settlement_service import settle_education_checkout
    return await settle_education_checkout(**kwargs)


__all__ = [
    "CanonicalSettlementRequest",
    "CanonicalSettlementResult",
    "CourseEntitlementResult",
    "DirectProviderEntitlementMutationError",
    "EntitlementMutationBeforePaymentError",
    "MembershipEntitlementResult",
    "PaidPaymentRecordingResult",
    "PaymentSettlementNotImplementedError",
    "ProviderVerificationAdapter",
    "assert_paid_payment_result_before_entitlement",
    "assert_payment_recorded_before_entitlement",
    "assert_provider_adapter_has_no_entitlement_authority",
    "build_environment_scoped_settlement_identity",
    "build_environment_scoped_settlement_idempotency_key",
    "build_settlement_request",
    "build_settlement_result",
    "settle_purchase_event",
]
