"""Authenticated exact-order delivery. No checkout or provider operation lives here."""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from psycopg.errors import SerializationFailure
from psycopg.rows import dict_row

from ..repositories import membership_support, memberships, orders, payments
from . import special_offer_acquisition_checkout_service as acquisition
from . import stripe_webhook_special_offer_service as delivery
from .checkout_commercial_semantics import interpret_terminal_checkout_evidence

SUPPORTED = frozenset({"M02", "M04", "C01", "C02", "C03", "S01", "S02", "S03", "S04"})


class ResultNotFound(Exception):
    pass


def _owned(order, user_id):
    if order is None or str(order["user_id"]) != user_id:
        raise ResultNotFound("Paketköpet kunde inte hittas.")
    metadata = order.get("metadata") or {}
    if "special_offer_composition" not in metadata and 'education_package_terms' not in metadata:
        raise ResultNotFound("Paketköpet använder inte denna resultatvy.")


def _view(order, *, state="blocked", receipt=None, recheckable=False, reason=None):
    from .special_offer_purchase_quote_service import public_price_quote, validate_purchase_quote
    quote = None
    if reason != "evidence_unavailable":
        try:
            composition = delivery._fixed_composition(order)
            candidate = composition.get("price_quote")
            if candidate is not None:
                validate_purchase_quote(candidate)
                quote = candidate
        except (ValueError, KeyError, TypeError, AttributeError, delivery.SpecialOfferCheckoutValidationError):
            pass
    messages = {
        "pending": "Vi väntar på bekräftad betalning och leverans av paketet.",
        "blocked": "Betalningen är registrerad. Leveransen kan inte slutföras ännu.",
        "fulfilled": "Betalningen och leveransen av paketet är klara.",
        "refunded": "Köpet är återbetalat. Ingen ny leverans görs.",
    }
    return {
        "order_id": str(order["id"]),
        "special_offer_id": str(order["special_offer_id"]),
        "status": state,
        "payment_status": "refunded"
        if order["status"] == "refunded"
        else "settled"
        if receipt
        else "unknown"
        if order["status"] != "pending"
        else "pending",
        "revision": receipt["revision"] if receipt else None,
        "can_recheck": recheckable,
        "reason_code": reason,
        "message": messages[state]
        if reason != "evidence_unavailable"
        else "Köpets status kan inte verifieras säkert. Kontakta support.",
        "membership_start": receipt.get("membership_start") if receipt else None,
        "membership_end": receipt.get("membership_end") if receipt else None,
        "price_quote": public_price_quote(quote) if quote else None,
    }


async def purchased_course_targets(order, authority, *, conn, teacher_id, course_count, ordered_course_ids=None):
    """Return only the signed, ordered snapshot of this purchase, including previously owned courses."""
    from .special_offer_checkout_service import _special_offer_snapshot_signature

    rows = await orders.list_special_offer_order_courses(order["id"], conn=conn)
    if not rows or len(rows) != course_count or authority.get("teacher_id") != teacher_id:
        return []
    signature = authority.get("snapshot_signature")
    try:
        if _special_offer_snapshot_signature(rows) != signature:
            return []
        targets = []
        seen = set()
        for position, row in enumerate(rows, start=1):
            course_id = str(row["course_id"])
            title = row["course_title"]
            if (
                str(UUID(course_id)) != course_id or course_id in seen
                or not isinstance(title, str) or not title.strip()
                or row["position"] != position or str(row["order_id"]) != str(order["id"])
                or str(row["special_offer_id"]) != str(order["special_offer_id"])
                or str(row["teacher_id"]) != teacher_id or row["snapshot_signature"] != signature
                or row["special_offer_state_hash"] != authority.get("state_hash")
            ):
                return []
            seen.add(course_id)
            targets.append({"course_id": course_id, "title": title})
        if ordered_course_ids is not None and [c["course_id"] for c in targets] != ordered_course_ids:
            return []
        return targets
    except (ValueError, KeyError, TypeError):
        return []


async def _validated_view(order, *, conn):
    if order["status"] == "refunded":
        return _view(order, state="refunded"), None
    try:
        composition = delivery._fixed_composition(order)
        if order.get("order_type") != "special_offer":
            raise ValueError("Wrong product class")
        receipt = (order.get("metadata") or {}).get("special_offer_fulfillment")
        if order["status"] == "pending" and receipt is None:
            return _view(order, state="pending"), None
        orders.validate_special_offer_fulfillment(receipt, order=order)
        provenance = receipt.get("conflict_provenance")
        if provenance and any(
            c["conflict_class"] in SUPPORTED - {"C03"}
            and not (
                c["source_entity_id"]
                == c["facts"].get("membership_id")
                == provenance["membership_id"]
            )
            for c in provenance["conflicts"]
        ):
            raise ValueError("Original source identity contradicts frozen facts")
        if order["status"] != "paid":
            raise ValueError("Missing payment")
        payment = await payments.get_exact_special_offer_payment(
            order_id=str(order["id"]),
            reference=receipt["payment_reference"],
            amount_cents=order["amount_cents"],
            currency=order["currency"],
            environment=order["metadata"]["stripe_mode"],
            buyer_user_id=str(order["user_id"]),
            conn=conn,
        )
        if payment is None or str(payment["id"]) != receipt["payment_id"]:
            raise ValueError("Missing exact payment")
        await delivery._validate_fixed_settlement(
            order, payment["raw_payload"], conn=conn
        )
        can_recheck = (
            receipt["status"] == "blocked"
            and composition["membership_grant"]
            and all(
                c["conflict_class"] in SUPPORTED
                for c in receipt["conflict_provenance"]["conflicts"]
            )
        )
        view = _view(
            order,
            state=receipt["status"],
            receipt=receipt,
            recheckable=can_recheck,
            reason="source_recheck"
            if can_recheck
            else "support_required"
            if receipt["status"] == "blocked"
            else None,
        )
        if receipt["status"] == "fulfilled":
            view["purchased_courses"] = await purchased_course_targets(
                order, composition, conn=conn, teacher_id=composition["teacher_id"], course_count=composition["course_count"],
            )
        return view, receipt
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        delivery.SpecialOfferCheckoutValidationError,
    ):
        return _view(order, reason="evidence_unavailable"), None


async def read_result(order_id: str, user_id: str):
    # No mutable bootstrap/projection or provider resolution is invoked by GET.
    async with membership_support.membership_subject_session(user_id) as conn:
        await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT * FROM app.orders WHERE id=%s AND user_id=%s",
                (order_id, user_id),
            )
            order = await cur.fetchone()
        _owned(order, user_id)
        if 'education_package_terms' in (order.get('metadata') or {}):
            from .education_package_result_service import view
            result=await view(dict(order),conn=conn)
            await conn.rollback()
            return result
        result, _ = await _validated_view(order, conn=conn)
        await conn.rollback()
        return result


def _paid_source_closed(conflict, facts, *, user_id, now, environment):
    frozen = conflict["facts"]
    start = acquisition._decision_time(frozen.get("effective_at"))
    end = acquisition._decision_time(frozen.get("expires_at"))
    customer = frozen.get("provider_customer_id")
    subscription = frozen.get("provider_subscription_id")
    if (
        start is None
        or end is None
        or not start < end <= now
        or frozen.get("membership_user_id") != user_id
        or frozen.get("source") != "purchase"
        or frozen.get("provider") != "stripe"
        or frozen.get("status") not in {"active", "canceled", "expired"}
        or frozen.get("ended_at") is not None
        or not customer
        or not subscription
    ):
        return False
    if any(
        str(c.get("user_id")) != user_id or c.get("customer_id") != customer
        for c in facts.get("customers", [])
    ):
        return False
    for current in facts["orders"]:
        related = (
            current.get("stripe_customer_id") == customer
            or current.get("provider_customer_id") == customer
            or current.get("stripe_subscription_id") == subscription
            or current.get("provider_subscription_id") == subscription
        )
        if not related:
            continue
        if str(current["user_id"]) != user_id:
            return False
        if current.get("stripe_subscription_id") == subscription:
            aliases = {
                "provider": "stripe",
                "provider_customer_id": customer,
                "provider_subscription_id": subscription,
                "provider_payment_reference": current.get("stripe_payment_intent"),
                "provider_environment": environment,
            }
            if current.get("stripe_customer_id") != customer or any(
                current.get(k) is not None and current[k] != v
                for k, v in aliases.items()
            ):
                return False
    matches = []
    for old in frozen.get("commercial_orders") or []:
        current = next(
            (o for o in facts["orders"] if str(o["id"]) == old["order_id"]), None
        )
        if current is None:
            continue
        if (
            current["status"] != "paid"
            or old.get("status") != "paid"
            or current["order_type"] != "subscription"
            or len(current["payments"]) != 1
            or len(old["payments"]) != 1
            or current.get("stripe_subscription_id") != subscription
            or current.get("stripe_customer_id") != customer
            or type(current.get("amount_cents")) is not int
            or type(old.get("amount_cents")) is not int
            or current["amount_cents"] <= 0
            or any(
                old.get(k) != (str(current[k]) if k == "user_id" else current.get(k))
                for k in (
                    "user_id",
                    "order_type",
                    "amount_cents",
                    "currency",
                    "stripe_customer_id",
                    "stripe_subscription_id",
                    "stripe_payment_intent",
                )
            )
        ):
            return False
        for recorded in old["payments"]:
            payment = next(
                (
                    p
                    for p in current["payments"]
                    if str(p["id"]) == recorded["payment_id"]
                ),
                None,
            )
            if payment is None:
                continue
            payload = payment.get("raw_payload")
            if not isinstance(payload, dict):
                return False
            expected = {
                "provider": "stripe",
                "provider_environment": environment,
                "provider_reference": current.get("stripe_payment_intent"),
                "status": "paid",
                "amount_cents": current["amount_cents"],
                "currency": current["currency"],
            }
            invoice = {
                "object": "invoice",
                "customer": customer,
                "subscription": subscription,
                "period_start": int(start.timestamp()),
                "period_end": int(end.timestamp()),
                "paid": True,
                "status": "paid",
            }
            if (
                str(payment["order_id"]) != str(current["id"])
                or type(recorded.get("amount_cents")) is not int
                or not expected["provider_reference"]
                or not payload.get("id")
                or any(
                    payment.get(k) != v or recorded.get(k) != v
                    for k, v in expected.items()
                )
                or recorded.get("invoice_id") != payload["id"]
                or type(payload.get("period_start")) is not int
                or type(payload.get("period_end")) is not int
                or type(recorded.get("invoice_period_start")) is not int
                or type(recorded.get("invoice_period_end")) is not int
                or recorded.get("invoice_paid") is not True
                or payload.get("paid") is not True
                or any(
                    payload.get(k) != v or recorded.get("invoice_" + k) != v
                    for k, v in invoice.items()
                )
            ):
                return False
            matches.append(str(payment["id"]))
    return len(matches) == 1


def _grant_source_closed(conflict, sources, *, user_id, now):
    frozen = conflict["facts"]
    start = acquisition._decision_time(frozen.get("effective_at"))
    end = acquisition._decision_time(frozen.get("expires_at"))
    if (
        start is None
        or end is None
        or not start < end <= now
        or frozen.get("membership_user_id") != user_id
        or frozen.get("missing_source_binding") is not False
    ):
        return False
    key = (frozen.get("membership_id"), frozen.get("source"))
    current = sources["grants"].get(key, {}).get("grants", [])
    if current != frozen.get("grant_references", []):
        return False
    for grant in frozen.get("grant_references", []):
        if grant not in current or grant.get("membership_id") != key[0]:
            continue
        # The actual applied grant interval must corroborate the frozen right.
        # Expiry/revocation of an invitation alone cannot close membership.
        if grant["source_entity_type"] == "teacher_student_import_recipient":
            if (
                grant.get("applied_user_id") == user_id
                and grant.get("source") == key[1]
                and grant.get("result") == "granted"
                and acquisition._decision_time(grant.get("expires_at")) == end
            ):
                return True
        elif grant["source_entity_type"] == "billing_grant_observation":
            if (
                grant.get("source") == key[1]
                and acquisition._decision_time(grant.get("effective_at")) == start
                and acquisition._decision_time(grant.get("granted_expires_at")) == end
                and (
                    conflict["conflict_class"] != "S02"
                    or grant.get("redeemed_by_user_id") == user_id
                )
            ):
                return True
    return False


async def _attempt_closed(conflict, facts, sources, *, user_id, environment, conn):
    frozen = conflict["facts"]
    oid = conflict["source_entity_id"]
    candidates = [o for o in facts["orders"] if str(o["id"]) == oid]
    if len(candidates) != 1:
        return False
    order = candidates[0]
    if (
        order["status"] not in {"pending", "cancelled", "canceled", "expired"}
        or order.get("payments")
        or order.get("stripe_subscription_id")
        or order.get("stripe_payment_intent")
        or order.get("provider_subscription_id")
        or order.get("provider_payment_reference")
    ):
        return False
    frozen_attempts = frozen.get("attempts", [])
    exact_attempts = [a for a in sources["attempts"] if str(a.get("order_id")) == oid]
    if {str(a["id"]) for a in exact_attempts} != {
        a["attempt_id"] for a in frozen_attempts
    }:
        return False
    email = (facts.get("identity") or {}).get("auth_user_email")
    if not isinstance(email, str) or not email:
        return False
    for attempt in sources["attempts"]:
        old = next(
            (a for a in frozen_attempts if a.get("attempt_id") == str(attempt["id"])),
            None,
        )
        if (
            old is None
            or old.get("order_id") != oid
            or old.get("provider_environment") != environment
            or acquisition._decision_time(old.get("provider_created_at"))
            != attempt.get("provider_created_at")
        ):
            continue
        if any(
            old.get(k) != attempt.get(field)
            for k, field in (
                ("customer_id", "stripe_customer_id"),
                ("session_id", "stripe_checkout_id"),
                ("provider", "provider"),
                ("product_key", "product_key"),
                ("runtime_channel", "runtime_channel"),
            )
        ):
            continue
        events = await membership_support.list_payment_event_evidence(
            event_ids=[],
            checkout_ids=[attempt["stripe_checkout_id"]],
            order_ids=[oid],
            subscription_ids=[],
            payment_intent_ids=[],
            attempt_ids=[str(attempt["id"])],
            conn=conn,
        )
        if not events:
            continue
        proofs = [
            interpret_terminal_checkout_evidence(
                attempt,
                order,
                event,
                subject_id=user_id,
                email=email,
                customer_id=attempt["stripe_customer_id"],
                provider_mode=environment,
            )
            for event in events
        ]
        if all(proofs):
            return True
    return False


async def _recheck_locked(order_id: str, user_id: str, *, expected_revision: int):
    async with membership_support.membership_subject_session(user_id) as conn:
        for attempt_number in range(3):
            try:
                await conn.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
                await membership_support.lock_membership_subject(user_id, conn=conn)
                facts = await membership_support.read_special_offer_buyer_facts(
                    user_id, conn=conn
                )
                order = await orders.get_fixed_special_offer_order_for_update(
                    order_id, conn=conn
                )
                _owned(order, user_id)
                view, receipt = await _validated_view(order, conn=conn)
                if not view["can_recheck"] or receipt["revision"] != expected_revision:
                    await conn.rollback()
                    return view
                provenance = receipt["conflict_provenance"]
                sources = await membership_support.read_special_offer_original_sources(
                    user_id,
                    provenance=provenance,
                    conn=conn,
                )
                original_facts = {
                    **facts,
                    "orders": sources["orders"],
                    "customers": sources["customers"],
                }
                now = datetime.now(timezone.utc)
                environment = order["metadata"]["stripe_mode"]
                closed_attempt_orders = set()
                for conflict in provenance["conflicts"]:
                    code = conflict["conflict_class"]
                    if code == "C03":
                        closed = await _attempt_closed(
                            conflict,
                            facts,
                            sources,
                            user_id=user_id,
                            environment=environment,
                            conn=conn,
                        )
                        if closed:
                            closed_attempt_orders.add(conflict["source_entity_id"])
                    elif code in {"C01", "C02", "M02", "M04"}:
                        if conflict["facts"].get("source") == "purchase":
                            closed = _paid_source_closed(
                                conflict,
                                original_facts,
                                user_id=user_id,
                                now=now,
                                environment=environment,
                            )
                        else:
                            grant_conflicts = [
                                c
                                for c in provenance["conflicts"]
                                if c["conflict_class"] in {"S01", "S02", "S03", "S04"}
                                and c["source_entity_id"]
                                == conflict["source_entity_id"]
                            ]
                            closed = bool(grant_conflicts) and all(
                                _grant_source_closed(
                                    c, sources, user_id=user_id, now=now
                                )
                                for c in grant_conflicts
                            )
                    else:
                        closed = _grant_source_closed(
                            conflict, sources, user_id=user_id, now=now
                        )
                    if not closed:
                        await conn.rollback()
                        return view
                decision_facts = {
                    **facts,
                    "orders": [
                        o
                        for o in facts["orders"]
                        if str(o["id"]) not in closed_attempt_orders
                    ],
                }
                composition = delivery._fixed_composition(order)
                classify = (acquisition.classify_special_offer_buyer_for_fulfillment
                            if composition["format_version"] == 2
                            else acquisition.classify_legacy_special_offer_buyer)
                buyer_class, _ = classify(
                    decision_facts,
                    user_id=user_id,
                    now=now,
                    provider_environment=environment,
                )
                allowed = {"FREE_NYFIKEN", "NEW_MEMBER"} if composition["format_version"] == 2 else {"FREE_NYFIKEN"}
                if buyer_class not in allowed:
                    await conn.rollback()
                    return view
                end = now + timedelta(days=30)
                member = await memberships.upsert_membership_record(
                    user_id,
                    status="active",
                    source="purchase",
                    effective_at=now,
                    expires_at=end,
                    canceled_at=None,
                    ended_at=None,
                    provider="stripe",
                    provider_customer_id=order["stripe_customer_id"],
                    provider_subscription_id=None,
                    conn=conn,
                )
                if (
                    member["source"] != "purchase"
                    or member["status"] != "active"
                    or member.get("provider") != "stripe"
                    or member.get("provider_customer_id") != order["stripe_customer_id"]
                    or member["effective_at"] != now
                    or member["expires_at"] != end
                    or member.get("provider_subscription_id") is not None
                ):
                    raise ValueError("Membership owner refused exact purchased period")
                await delivery._fulfill_special_offer_order(order=order, conn=conn)
                completed = {
                    **receipt,
                    "format_version": 2,
                    "revision": receipt["revision"] + 1,
                    "status": "fulfilled",
                    "membership_delivered": True,
                    "membership_id": str(member["membership_id"]),
                    "membership_start": now.isoformat(),
                    "membership_end": end.isoformat(),
                    "courses_complete": True,
                    "fulfilled_at": now.isoformat(),
                }
                await orders.write_rechecked_special_offer_fulfillment(
                    order_id,
                    document=completed,
                    expected_revision=expected_revision,
                    conn=conn,
                )
                view = _view(order, state="fulfilled", receipt=completed)
                view["purchased_courses"] = await purchased_course_targets(
                    order, composition, conn=conn, teacher_id=composition["teacher_id"], course_count=composition["course_count"],
                )
                await conn.commit()
                return view
            except SerializationFailure:
                await conn.rollback()
                if attempt_number == 2:
                    raise
            except BaseException:
                await conn.rollback()
                raise


async def _complete_intent(order, user_id):
    # Existing post-commit continuation is retryable; it never grants another right.
    await delivery.sync_onboarding_state(user_id)
    if order["metadata"]["special_offer_composition"]["membership_grant"]:
        await delivery.acquisition_intent_service.mark_membership_active_by_order(
            order_id=str(order["id"]),
            user_id=user_id,
        )


async def recheck(order_id: str, user_id: str, *, expected_revision: int):
    order = await orders.get_order(order_id)
    _owned(order, user_id)
    if 'education_package_terms' in (order.get('metadata') or {}):
        from .education_package_result_service import recheck as education_recheck
        if expected_revision != 1:
            return await read_result(order_id, user_id)
        return await education_recheck(order_id, user_id)
    result = await _recheck_locked(
        order_id, user_id, expected_revision=expected_revision
    )
    if result["status"] == "fulfilled":
        order = await orders.get_order(order_id)
        if order and order["status"] == "paid":
            await _complete_intent(order, user_id)
    return result
