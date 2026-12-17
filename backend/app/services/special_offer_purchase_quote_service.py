
from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping, Sequence, TypedDict
from uuid import UUID

from psycopg.rows import dict_row

from ..db import pool

QUOTE_VERSION = "special_offer_purchase_quote_v1"
COURSE_PAYMENT_ALLOCATIONS_KEY = "course_payment_allocations"
SEK_MINIMUM_CHARGE_CENTS = 300


class _PurchaseQuoteInputs(TypedDict):
    user_id: str | None
    special_offer_id: str
    package_amount_cents: int
    currency: str
    courses: Sequence[Mapping[str, Any]]
    included_membership_days: int | None
    provider_environment: str | None


def _amount(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("A nonnegative integer amount is required")
    return value


def _currency(value: Any) -> str:
    value = str(value or "").strip().lower()
    if len(value) != 3 or not value.isascii() or not value.isalpha():
        raise ValueError("A three-letter currency is required")
    return value


def _uuid(value: Any) -> str:
    return str(UUID(str(value)))


def _format_price(amount: int, currency: str) -> str:
    whole, fraction = divmod(amount, 100)
    number = f"{whole:,}".replace(",", " ")
    if fraction:
        number += f",{fraction:02d}"
    return f"{number} {'kr' if currency == 'sek' else currency.upper()}"


def _paid_evidence(
    order: Mapping[str, Any],
    *,
    user_id: str,
    currency: str,
    provider_environment: str | None,
) -> dict[str, Any] | None:
    """Select one economic payment, never add duplicate webhook ledger rows."""
    if (
        str(order.get("user_id")) != user_id
        or order.get("status") != "paid"
        or order.get("currency") != currency
        or type(order.get("amount_cents")) is not int
        or order["amount_cents"] <= 0
    ):
        return None
    payments = order.get("payments") or []
    if not isinstance(payments, list):
        return None
    # A partial refund is not an unrefunded course price. Current refund
    # authority marks the entire order refunded; also reject ledger evidence.
    for payment in payments:
        payload = payment.get("raw_payload") or {}
        if payment.get("status") == "refunded" or (
            isinstance(payload, Mapping)
            and (payload.get("refunded") is True or payload.get("amount_refunded", 0))
        ):
            return None
    candidates: dict[tuple[str, str | None, str], dict[str, Any]] = {}
    for payment in sorted(payments, key=lambda row: str(row.get("id"))):
        provider = payment.get("provider")
        reference = payment.get("provider_reference")
        environment = payment.get("provider_environment")
        payload = payment.get("raw_payload") or {}
        if environment is None and isinstance(payload, Mapping):
            if type(payload.get("livemode")) is bool:
                environment = "live" if payload["livemode"] else "test"
        order_reference = order.get("provider_payment_reference") or order.get(
            "stripe_payment_intent"
        )
        if (
            payment.get("status") != "paid"
            or str(payment.get("order_id")) != str(order.get("id"))
            or not provider
            or not reference
            or (order.get("provider") is not None and order["provider"] != provider)
            or (order_reference is not None and order_reference != reference)
            or payment.get("currency") != currency
            or type(payment.get("amount_cents")) is not int
            or payment["amount_cents"] != order["amount_cents"]
            or (
                provider_environment is not None and environment != provider_environment
            )
            or (
                order.get("provider_environment") is not None
                and order["provider_environment"] != environment
            )
        ):
            continue
        key = (str(provider), environment, str(reference))
        candidates.setdefault(
            key,
            {
                "order_id": str(order["id"]),
                "payment_id": str(payment["id"]),
                "provider": str(provider),
                "provider_environment": environment,
                "provider_reference": str(reference),
            },
        )
    if len(candidates) != 1:
        return None
    return next(iter(candidates.values()))


def _course_amounts(order: Mapping[str, Any]) -> dict[str, int]:
    if order.get("order_type") == "one_off" and order.get("course_id"):
        return {str(order["course_id"]): order["amount_cents"]}
    if order.get("order_type") not in {"bundle", "special_offer"}:
        return {}
    metadata = order.get("metadata") or {}
    if not isinstance(metadata, Mapping):
        return {}
    composition = metadata.get("special_offer_composition") or {}
    allocations = metadata.get(COURSE_PAYMENT_ALLOCATIONS_KEY)
    if 'education_package_terms' in metadata:
        marker=metadata['education_package_terms']
        terms=order.get('education_package_terms_row')
        if not isinstance(marker,Mapping) or not isinstance(terms,Mapping) or (
            marker.get('terms_version')!='education_package_v3'
            or str(terms.get('order_id'))!=str(order.get('id'))
            or str(terms.get('user_id'))!=str(order.get('user_id'))
            or str(terms.get('special_offer_id'))!=str(order.get('special_offer_id'))
            or terms.get('payable_amount_cents')!=order.get('amount_cents')
            or terms.get('currency')!=order.get('currency')
            or marker.get('commerce_terms_hash')!=terms.get('commerce_terms_hash')
            or marker.get('order_terms_id')!=str(order.get('id'))
        ): return {}
        frozen=terms.get('frozen_terms')
        if not isinstance(frozen,Mapping): return {}
        allocations=frozen.get(COURSE_PAYMENT_ALLOCATIONS_KEY)
        if (not isinstance(allocations,list)
            or any(not isinstance(a,Mapping) or type(a.get('paid_amount_cents')) is not int or a['paid_amount_cents']<0 for a in allocations)
            or sum(a['paid_amount_cents'] for a in allocations)!=terms.get('content_component_amount_cents')):
            return {}
    if allocations is None and isinstance(composition, Mapping):
        allocations = composition.get(COURSE_PAYMENT_ALLOCATIONS_KEY)
    purchased = {str(value) for value in order.get("purchased_course_ids", [])}
    if allocations is None:
        return _historical_content_allocation(order)[0]
    if not isinstance(allocations, list) or not allocations or not purchased:
        return {}
    result: dict[str, int] = {}
    for allocation in allocations:
        if not isinstance(allocation, Mapping):
            return {}
        course_id = str(allocation.get("course_id"))
        amount = allocation.get("paid_amount_cents")
        if (
            course_id not in purchased
            or course_id in result
            or allocation.get("currency") != order["currency"]
            or type(amount) is not int
            or amount < 0
        ):
            return {}
        result[course_id] = amount
    if sum(result.values()) > order["amount_cents"]:
        return {}
    return result


def _historical_content_allocation(
    order: Mapping[str, Any],
) -> tuple[dict[str, int], str | None]:
    rows = order.get("purchase_snapshot")
    if not isinstance(rows, list) or not rows:
        return {}, None
    try:
        rows = sorted(rows, key=lambda row: row["position"])
        course_ids = [_uuid(row["course_id"]) for row in rows]
        if len(set(course_ids)) != len(rows) or [r["position"] for r in rows] != list(
            range(1, len(rows) + 1)
        ):
            return {}, None
        if order.get("order_type") == "bundle":
            content = _amount(order["amount_cents"])
            basis = "historical_bundle_equal_v1"
        elif order.get("order_type") == "special_offer":
            from ..repositories.orders import validate_special_offer_composition
            from .special_offer_checkout_service import (
                _special_offer_snapshot_signature,
            )

            composition = (order.get("metadata") or {}).get("special_offer_composition")
            if (
                not isinstance(composition, dict)
                or composition.get("format_version") != 1
            ):
                return {}, None
            validate_special_offer_composition(composition)
            if (
                composition["buyer_user_id"] != str(order["user_id"])
                or composition["special_offer_id"] != str(order.get("special_offer_id"))
                or composition["total_amount_minor"] != order["amount_cents"]
                or composition["currency"] != order["currency"]
                or composition["course_count"] != len(rows)
                or composition["snapshot_signature"]
                != _special_offer_snapshot_signature(rows)
                or any(
                    row.get("snapshot_signature") != composition["snapshot_signature"]
                    for row in rows
                )
            ):
                return {}, None
            content = composition["content_component_minor"]
            basis = "historical_fixed_content_equal_v1"
        else:
            return {}, None
        share, remainder = divmod(content, len(rows))
        return {
            cid: share + (1 if i < remainder else 0) for i, cid in enumerate(course_ids)
        }, basis
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}, None


def build_special_offer_purchase_quote(
    *,
    user_id: str | None,
    special_offer_id: str,
    package_amount_cents: int,
    currency: str,
    courses: Sequence[Mapping[str, Any]],
    included_membership_days: int | None = 0,
    provider_environment: str | None = None,
    owned_course_ids: Sequence[str] = (),
    purchase_rows: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    user_id = _uuid(user_id) if user_id is not None else None
    special_offer_id = _uuid(special_offer_id)
    currency = _currency(currency)
    total = _amount(package_amount_cents)
    membership_days = _amount(
        0 if included_membership_days is None else included_membership_days
    )
    if provider_environment not in {None, "test", "live"}:
        raise ValueError("Unknown provider environment")
    course_ids = [_uuid(row["course_id"]) for row in courses]
    if not course_ids or len(course_ids) != len(set(course_ids)):
        raise ValueError("Distinct included courses are required")
    owned = (
        {str(value) for value in owned_course_ids} & set(course_ids)
        if user_id
        else set()
    )
    paid: dict[str, tuple[int, dict[str, Any]]] = {}
    verified = []
    reference_orders: dict[tuple[str, str | None, str], set[str]] = {}
    for order in sorted(purchase_rows, key=lambda row: str(row.get("id"))):
        if user_id is None:
            break
        evidence = _paid_evidence(
            order,
            user_id=user_id,
            currency=currency,
            provider_environment=provider_environment,
        )
        if evidence is None:
            continue
        reference_key = (
            evidence["provider"],
            evidence["provider_environment"],
            evidence["provider_reference"],
        )
        reference_orders.setdefault(reference_key, set()).add(evidence["order_id"])
        verified.append((order, evidence, reference_key))
    for order, evidence, reference_key in verified:
        if len(reference_orders[reference_key]) != 1:
            continue
        metadata = order.get("metadata") or {}
        composition = metadata.get("special_offer_composition") or {}
        if (
            order.get("order_type") in {"bundle", "special_offer"}
            and metadata.get(COURSE_PAYMENT_ALLOCATIONS_KEY) is None
            and composition.get(COURSE_PAYMENT_ALLOCATIONS_KEY) is None
        ):
            _, basis = _historical_content_allocation(order)
            if basis:
                evidence = {**evidence, "allocation_basis": basis}
        for course_id, amount in _course_amounts(order).items():
            if course_id in owned and amount > paid.get(course_id, (0, {}))[0]:
                paid[course_id] = (amount, evidence)
    remaining = total
    owned_courses = []
    payment_evidence = []
    for row, course_id in zip(courses, course_ids):
        if course_id not in owned:
            continue
        amount, evidence = paid.get(course_id, (0, {}))
        deduction = min(amount, remaining)
        remaining -= deduction
        owned_courses.append(
            {
                "course_id": course_id,
                "course_title": str(row.get("course_title") or row.get("title") or ""),
                "paid_amount_cents": amount,
                "deduction_amount_cents": deduction,
            }
        )
        if evidence:
            payment_evidence.append({"course_id": course_id, **evidence})
    historical_deduction = total - remaining
    small_balance_credit = (
        remaining
        if currency == "sek" and 0 < remaining < SEK_MINIMUM_CHARGE_CENTS
        else 0
    )
    payable = remaining - small_balance_credit
    quote = {
        "format_version": QUOTE_VERSION,
        "buyer_user_id": user_id,
        "special_offer_id": special_offer_id,
        "currency": currency,
        "package_amount_cents": total,
        "deduction_amount_cents": historical_deduction,
        "small_balance_credit_amount_cents": small_balance_credit,
        "provider_minimum_charge_amount_cents": SEK_MINIMUM_CHARGE_CENTS
        if currency == "sek"
        else 0,
        "payable_amount_cents": payable,
        "owned_course_count": len(owned),
        "all_courses_owned": len(owned) == len(course_ids),
        "included_membership_days": membership_days,
        "ordered_course_ids": course_ids,
        "owned_courses": owned_courses,
        "payment_evidence": payment_evidence,
    }
    quote["quote_id"] = _quote_digest(quote)
    quote.update(
        {
            "formatted_package_price": _format_price(total, currency),
            "formatted_deduction": _format_price(historical_deduction, currency),
            "formatted_small_balance_credit": _format_price(
                small_balance_credit, currency
            ),
            "formatted_payable_price": _format_price(payable, currency),
        }
    )
    return quote


def _quote_digest(quote: Mapping[str, Any]) -> str:
    economic = {
        key: value
        for key, value in quote.items()
        if key
        not in {
            "quote_id",
            "formatted_package_price",
            "formatted_deduction",
            "formatted_payable_price",
            "formatted_small_balance_credit",
        }
    }
    economic["owned_courses"] = [
        {key: value for key, value in row.items() if key != "course_title"}
        for row in quote["owned_courses"]
    ]
    return hashlib.sha256(
        json.dumps(
            economic,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()


def matches_seen_quote(quote: Mapping[str, Any], seen_quote_id: str) -> bool:
    """Is this the deal the buyer saw, signed in or before signing in?

    A visitor's quote has no account, so its id never equals the buyer's own.
    With the account taken out the two agree exactly when price, membership and
    courses are unchanged; any other difference still needs the buyer's acceptance.
    """
    return seen_quote_id in (
        quote["quote_id"],
        _quote_digest({**quote, "buyer_user_id": None}),
    )


def validate_purchase_quote(quote: Any) -> None:
    fields = {
        "format_version",
        "buyer_user_id",
        "special_offer_id",
        "currency",
        "package_amount_cents",
        "deduction_amount_cents",
        "payable_amount_cents",
        "small_balance_credit_amount_cents",
        "provider_minimum_charge_amount_cents",
        "formatted_small_balance_credit",
        "owned_course_count",
        "all_courses_owned",
        "included_membership_days",
        "ordered_course_ids",
        "owned_courses",
        "payment_evidence",
        "quote_id",
        "formatted_package_price",
        "formatted_deduction",
        "formatted_payable_price",
    }
    if not isinstance(quote, dict) or set(quote) != fields:
        raise ValueError("Invalid immutable purchase quote fields")
    if quote["format_version"] != QUOTE_VERSION:
        raise ValueError("Unknown purchase quote format")
    if quote["buyer_user_id"] is not None:
        _uuid(quote["buyer_user_id"])
    _uuid(quote["special_offer_id"])
    if _currency(quote["currency"]) != quote["currency"]:
        raise ValueError("Invalid quote currency")
    total = _amount(quote["package_amount_cents"])
    deduction = _amount(quote["deduction_amount_cents"])
    payable = _amount(quote["payable_amount_cents"])
    small_balance_credit = _amount(quote["small_balance_credit_amount_cents"])
    minimum_charge = _amount(quote["provider_minimum_charge_amount_cents"])
    _amount(quote["included_membership_days"])
    expected_waiver = (
        total - deduction
        if quote["currency"] == "sek" and 0 < total - deduction < minimum_charge
        else 0
    )
    if (
        total != deduction + small_balance_credit + payable
        or small_balance_credit != expected_waiver
    ):
        raise ValueError("Contradictory purchase quote amounts")
    courses = quote["ordered_course_ids"]
    owned = quote["owned_courses"]
    if (
        not isinstance(courses, list)
        or not courses
        or len(courses) != len(set(courses))
        or not isinstance(owned, list)
        or not isinstance(quote["payment_evidence"], list)
    ):
        raise ValueError("Invalid purchase quote courses")
    for course_id in courses:
        _uuid(course_id)
    owned_ids = []
    applied = 0
    for course in owned:
        if not isinstance(course, dict) or set(course) != {
            "course_id",
            "course_title",
            "paid_amount_cents",
            "deduction_amount_cents",
        }:
            raise ValueError("Invalid owned course quote")
        if course["course_id"] not in courses:
            raise ValueError("Owned course outside purchase quote")
        owned_ids.append(course["course_id"])
        credit = _amount(course["deduction_amount_cents"])
        if credit > _amount(course["paid_amount_cents"]):
            raise ValueError("Deduction exceeds historical payment")
        applied += credit
    if (
        len(owned_ids) != len(set(owned_ids))
        or _amount(quote["owned_course_count"]) != len(owned_ids)
        or type(quote["all_courses_owned"]) is not bool
        or quote["all_courses_owned"] != (len(owned_ids) == len(courses))
        or applied != deduction
        or quote["quote_id"] != _quote_digest(quote)
    ):
        raise ValueError("Contradictory immutable purchase quote")


def public_price_quote(quote: Mapping[str, Any]) -> dict[str, Any]:
    """Expose display economics without the buyer or payment ledger identity."""
    private = {
        "format_version",
        "buyer_user_id",
        "special_offer_id",
        "payment_evidence",
        "ordered_course_ids",
        "provider_minimum_charge_amount_cents",
    }
    public = {key: value for key, value in quote.items() if key not in private}
    allocation_notes = {
        "historical_fixed_content_equal_v1": (
            "Beräknat från kursdelen i ditt tidigare paketköp, "
            "jämnt fördelad mellan paketets kurser."
        ),
        "historical_bundle_equal_v1": (
            "Beräknat från ditt tidigare paketköp, "
            "jämnt fördelat mellan paketets kurser."
        ),
    }
    basis_by_course = {
        evidence["course_id"]: evidence.get("allocation_basis")
        for evidence in quote["payment_evidence"]
    }

    def allocation_note(course: Mapping[str, Any]) -> str | None:
        basis = basis_by_course.get(course["course_id"])
        if basis is None:
            return None
        return allocation_notes.get(basis)

    public["owned_courses"] = [
        {
            **course,
            "formatted_paid_amount": _format_price(
                course["paid_amount_cents"], quote["currency"]
            ),
            "formatted_deduction": _format_price(
                course["deduction_amount_cents"], quote["currency"]
            ),
            "allocation_note": allocation_note(course),
        }
        for course in quote["owned_courses"]
    ]
    return public


async def read_special_offer_purchase_quote(
    *,
    user_id: str | None,
    special_offer_id: str,
    package_amount_cents: int,
    currency: str,
    courses: Sequence[Mapping[str, Any]],
    included_membership_days: int | None = 0,
    provider_environment: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    args: _PurchaseQuoteInputs = dict(
        user_id=user_id,
        special_offer_id=special_offer_id,
        package_amount_cents=package_amount_cents,
        currency=currency,
        courses=courses,
        included_membership_days=included_membership_days,
        provider_environment=provider_environment,
    )
    # Validate all caller inputs before opening a connection. Anonymous display
    # cannot infer ownership, and needs no private database access.
    empty_quote = build_special_offer_purchase_quote(**args)
    if user_id is None:
        return empty_quote

    async def read(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """SELECT course_id FROM app.course_enrollments
                    WHERE user_id = %s::uuid AND course_id = ANY(%s::uuid[])""",
                (user_id, empty_quote["ordered_course_ids"]),
            )
            owned = [str(row["course_id"]) for row in await cur.fetchall()]
            if not owned:
                return empty_quote
            await cur.execute(
                """SELECT o.*,
                          (SELECT to_jsonb(et) FROM app.education_package_order_terms et WHERE et.order_id=o.id) AS education_package_terms_row,
                          COALESCE((SELECT jsonb_agg(to_jsonb(p) ORDER BY p.id)
                                    FROM app.payments p WHERE p.order_id = o.id),
                                   '[]'::jsonb) AS payments,
                          CASE WHEN o.order_type::text = 'bundle' THEN
                            COALESCE((SELECT jsonb_agg(to_jsonb(b) ORDER BY b.position)
                                      FROM app.bundle_order_courses b WHERE b.order_id=o.id), '[]'::jsonb)
                          ELSE
                            COALESCE((SELECT jsonb_agg(to_jsonb(s) ORDER BY s.position)
                                      FROM app.special_offer_order_courses s WHERE s.order_id=o.id), '[]'::jsonb)
                          END AS purchase_snapshot,
                          ARRAY(SELECT boc.course_id FROM app.bundle_order_courses boc
                                WHERE boc.order_id = o.id
                                UNION
                                SELECT soc.course_id FROM app.special_offer_order_courses soc
                                WHERE soc.order_id = o.id) AS purchased_course_ids
                   FROM app.orders o
                   WHERE o.user_id = %s::uuid
                     AND o.status = 'paid'::app.order_status
                     AND (o.course_id = ANY(%s::uuid[])
                          OR EXISTS (SELECT 1 FROM app.bundle_order_courses boc
                                     WHERE boc.order_id = o.id
                                       AND boc.course_id = ANY(%s::uuid[]))
                          OR EXISTS (SELECT 1 FROM app.special_offer_order_courses soc
                                     WHERE soc.order_id = o.id
                                       AND soc.course_id = ANY(%s::uuid[])))
                   ORDER BY o.id""",
                (user_id, owned, owned, owned),
            )
            orders = await cur.fetchall()
        return build_special_offer_purchase_quote(
            **args,
            owned_course_ids=owned,
            purchase_rows=orders,
        )

    if conn is not None:
        return await read(conn)
    async with pool.connection() as active_conn:
        return await read(active_conn)
