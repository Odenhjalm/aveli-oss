from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
from uuid import UUID, uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import get_conn, pool
from . import course_checkout_rights

SPECIAL_OFFER_COMPOSITION_KEY = "special_offer_composition"
SPECIAL_OFFER_COMPOSITION_GENERATION = (
    "teacher_special_offer_fixed_model_nyfiken_reconciliation_v1"
)
SPECIAL_OFFER_PURCHASE_GENERATION = "teacher_special_offer_all_members_owned_course_credit_v2"
SPECIAL_OFFER_PURCHASE_AUTHORITY = (
    "TEACHER-SPECIAL-OFFER-ALL-MEMBERS-OWNED-COURSE-CREDIT-AMENDMENT-2026-09-12-v1"
)


# Versioned descriptive vocabulary; never an authorization to reopen fulfillment.
SPECIAL_OFFER_CONFLICT_GENERATION = "special_offer_bounded_local_v1"
SPECIAL_OFFER_CONFLICT_CLASSES = {
    "I01": (
        "TIER_4_OPERATOR_REVIEW_ONLY",
        "Identitetskontinuitet §§1–6,9; auth-subjekt",
        "auth-subjekt/auth-identitet",
    ),
    "I02": ("TIER_4_OPERATOR_REVIEW_ONLY", "Kontoradering §8", "raderingsbegäran"),
    "I03": ("TIER_4_OPERATOR_REVIEW_ONLY", "Kontoradering §8", "tombstonat subjekt"),
    "I04": ("TIER_4_OPERATOR_REVIEW_ONLY", "Kontoradering §8", "anonymiserat subjekt"),
    "I05": (
        "TIER_4_OPERATOR_REVIEW_ONLY",
        "Kontoradering; identitetskontinuitet",
        "raderingsgranskningskonflikt",
    ),
    "M01": (
        "TIER_5_UNRECOVERABLE_WITH_CURRENT_EVIDENCE",
        "Commerce medlemskap; provenienstillägget §§3–4,9",
        "saknad medlemsauktoritet",
    ),
    "M02": (
        "TIER_2_DETERMINISTIC_LOCAL_RESOLUTION_WITH_CONDITIONS",
        "Commerce medlemskap §§9–11A",
        "framtida tidsbegränsad rätt",
    ),
    "M03": (
        "TIER_4_OPERATOR_REVIEW_ONLY",
        "Commerce medlemskap; provenienstillägget §4",
        "inaktiv rätt/oklar inaktivering",
    ),
    "M04": (
        "TIER_2_DETERMINISTIC_LOCAL_RESOLUTION_WITH_CONDITIONS",
        "Commerce medlemskap §§9–11A; provenienstillägget §11",
        "förfallen rätt",
    ),
    "M05": (
        "TIER_4_OPERATOR_REVIEW_ONLY",
        "Commerce medlemslivscykel; provenienstillägget §§4,12",
        "förfallen betalnings-/medlemslivscykel",
    ),
    "M06": (
        "TIER_4_OPERATOR_REVIEW_ONLY",
        "Commerce medlemslivscykel och dataintegritet",
        "motsägande tids-/avslutsuppgifter",
    ),
    "M07": (
        "TIER_4_OPERATOR_REVIEW_ONLY",
        "Free-tier entry; provenienstillägget §§2–3,9",
        "saknad uttrycklig valproveniens",
    ),
    "M08": (
        "TIER_4_OPERATOR_REVIEW_ONLY",
        "Free-tier entry; GM5-registergräns",
        "motsägande nivåval",
    ),
    "M09": (
        "TIER_4_OPERATOR_REVIEW_ONLY",
        "Free-tier entry; commerce",
        "fri rätt med uppsägningsmarkör",
    ),
    "C01": (
        "TIER_2_DETERMINISTIC_LOCAL_RESOLUTION_WITH_CONDITIONS",
        "Commerce medlemskap; provenienstillägget §§5,7,9,11",
        "styrkt paid-rätt",
    ),
    "C02": (
        "TIER_2_DETERMINISTIC_LOCAL_RESOLUTION_WITH_CONDITIONS",
        "Commerce medlemskap; provenienstillägget §§5,11",
        "uppsagd paid-through-rätt",
    ),
    "C03": (
        "TIER_2_DETERMINISTIC_LOCAL_RESOLUTION_WITH_CONDITIONS",
        "Ordinarie köps ägarskap; GM7-gräns; provenienstillägget §9",
        "pågående konkurrerande köp",
    ),
    "C04": (
        "TIER_4_OPERATOR_REVIEW_ONLY",
        "Commerce betalning/medlemskap",
        "betalningsunderlag som motsäger fri rad",
    ),
    "S01": (
        "TIER_2_DETERMINISTIC_LOCAL_RESOLUTION_WITH_CONDITIONS",
        "Commerce medlemskap; grant_non_purchase_membership; provenienstillägget §12",
        "coupon-grant",
    ),
    "S02": (
        "TIER_2_DETERMINISTIC_LOCAL_RESOLUTION_WITH_CONDITIONS",
        "referral_membership_grant_contract §§7–8; commerce",
        "referral-grant",
    ),
    "S03": (
        "TIER_2_DETERMINISTIC_LOCAL_RESOLUTION_WITH_CONDITIONS",
        "Invitation v2 med teacher_onboarding_recovery-tillägget; commerce",
        "invitation-grant",
    ),
    "S04": (
        "TIER_2_DETERMINISTIC_LOCAL_RESOLUTION_WITH_CONDITIONS",
        "Direct Access Grant; tillämplig Teacher Onboarding Recovery; commerce",
        "teacher_manual_grant",
    ),
    "P01": (
        "TIER_3_PROVIDER_EVIDENCE_REQUIRED",
        "Respektive betalnings-/medlemsauktoritet; provenienstillägget §4",
        "purchase med otillräcklig/annan providerbas",
    ),
    "P02": (
        "TIER_4_OPERATOR_REVIEW_ONLY",
        "Commerce providerägarskap; identitetskontinuitet",
        "motsägande subjekt/providerägare",
    ),
    "P03": (
        "TIER_4_OPERATOR_REVIEW_ONLY",
        "Commerce order/provider",
        "motsägande order-/providerbindning",
    ),
    "P04": (
        "TIER_4_OPERATOR_REVIEW_ONLY",
        "Commerce betalning/provider",
        "motsägande betalningskorrelation",
    ),
    "P05": (
        "TIER_5_UNRECOVERABLE_WITH_CURRENT_EVIDENCE",
        "Commerce positiv betalningsproveniens",
        "saknad/flertydig rättskorrelation",
    ),
}


SPECIAL_OFFER_GRANT_CONFLICT_CLASSES = {
    "coupon": "S01",
    "referral": "S02",
    "invitation": "S03",
    "teacher_manual_grant": "S04",
}


def special_offer_provenance_digest(document: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(
            {k: v for k, v in document.items() if k != "provenance_digest"},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def validate_special_offer_conflict_provenance(document: Any, *, order: Mapping[str, Any]) -> None:
    """Validate frozen evidence without reading or normalizing today's membership."""
    core = {
        "conflict_class",
        "resolution_tier",
        "authority_owner",
        "source_entity_type",
        "source_entity_id",
    }
    fields = core | {
        "format_version",
        "resolver_generation",
        "observed_at",
        "composition_digest",
        "buyer_user_id",
        "order_id",
        "provenance_digest",
        "conflicts",
        "membership_id",
        "recheckable",
    }
    if not isinstance(document, dict) or set(document) != fields:
        raise ValueError("Invalid immutable conflict provenance")
    d = document
    composition = (order.get("metadata") or {}).get(SPECIAL_OFFER_COMPOSITION_KEY) or {}
    if (
        type(d["format_version"]) is not int
        or d["format_version"] != 1
        or d["resolver_generation"] != SPECIAL_OFFER_CONFLICT_GENERATION
        or d["order_id"] != str(order["id"])
        or d["buyer_user_id"] != str(order["user_id"])
        or d["composition_digest"] != composition.get("composition_digest")
        or type(d["recheckable"]) is not bool
    ):
        raise ValueError("Contradictory conflict binding")
    if not isinstance(d["observed_at"], str) or datetime.fromisoformat(d["observed_at"]).tzinfo is None:
        raise ValueError("Invalid conflict observation time")
    if d["membership_id"] is not None:
        UUID(d["membership_id"])
    if not isinstance(d["conflicts"], list) or not d["conflicts"]:
        raise ValueError("Missing original conflicts")
    keys = []
    for conflict in d["conflicts"]:
        if not isinstance(conflict, dict) or set(conflict) != core | {"facts"}:
            raise ValueError("Invalid conflict entry")
        code = conflict["conflict_class"]
        expected = SPECIAL_OFFER_CONFLICT_CLASSES.get(code)
        if expected is None:
            if code != "UNKNOWN_UNSUPPORTED":
                raise ValueError("Unknown conflict class")
            expected = (
                "TIER_5_UNRECOVERABLE_WITH_CURRENT_EVIDENCE",
                "Special Offer fail-closed boundary",
                "unresolved_source",
            )
        if tuple(conflict[k] for k in ("resolution_tier", "authority_owner", "source_entity_type")) != expected:
            raise ValueError("Contradictory conflict classification")
        if conflict["source_entity_id"] is not None and (
            not isinstance(conflict["source_entity_id"], str) or not conflict["source_entity_id"]
        ):
            raise ValueError("Invalid source identity")
        facts = conflict["facts"]
        if not isinstance(facts, dict) or not facts:
            raise ValueError("Missing conflict facts")
        # Only minimized, typed evidence is admissible; no arbitrary payload bags.
        allowed = {
            "subject_user_id",
            "identity_user_id",
            "membership_user_id",
            "auth_user_id",
            "deletion_state",
            "deletion_review_required",
            "deletion_requested_at",
            "tombstoned_at",
            "anonymized_at",
            "updated_at",
            "membership_id",
            "source",
            "status",
            "effective_at",
            "expires_at",
            "canceled_at",
            "ended_at",
            "provider",
            "provider_customer_id",
            "provider_subscription_id",
            "elected_tier",
            "elected_at",
            "election_user_id",
            "paid_rights",
            "commercial_orders",
            "customer_bindings",
            "attempts",
            "grant_references",
            "missing_source_binding",
        }
        if set(facts) - allowed or facts.get("subject_user_id") != d["buyer_user_id"]:
            raise ValueError("Invalid conflict facts binding")
        scalar_keys = allowed - {
            "paid_rights",
            "commercial_orders",
            "customer_bindings",
            "attempts",
            "grant_references",
        }
        if any(
            value is not None and type(value) not in (str, int, bool)
            for name, value in facts.items()
            if name in scalar_keys
        ):
            raise ValueError("Invalid scalar evidence")
        nested_fields = {
            "paid_rights": {
                "subject_user_id",
                "membership_id",
                "source",
                "status",
                "effective_at",
                "expires_at",
                "order_id",
                "payment_id",
                "provider",
                "provider_customer_id",
                "provider_subscription_id",
                "provider_reference",
                "invoice_id",
                "provider_environment",
            },
            "customer_bindings": {"user_id", "customer_id"},
            "attempts": {
                "attempt_id",
                "order_id",
                "product_key",
                "runtime_channel",
                "provider",
                "customer_id",
                "session_id",
                "state",
                "provider_environment",
                "provider_created_at",
                "terminal_evidence",
            },
            "grant_references": {
                "source_entity_type",
                "source_entity_id",
                "step",
                "created_at",
                "source",
                "membership_id",
                "referral_id",
                "redeemed_by_user_id",
                "effective_at",
                "granted_expires_at",
                "previous_expires_at",
                "invitation_id",
                "applied_user_id",
                "applied_at",
                "result",
                "expires_at",
                "evidence_id",
                "result_source",
            },
        }
        for name, permitted in nested_fields.items():
            entries = facts.get(name, [])
            if not isinstance(entries, list):
                raise ValueError("Invalid evidence collection")
            for entry in entries:
                if (
                    not isinstance(entry, dict)
                    or not entry
                    or set(entry) - permitted
                    or any(v is not None and type(v) not in (str, int, bool) for v in entry.values())
                ):
                    raise ValueError("Unexpected source evidence fields")
                if name == "attempts":
                    if set(entry) != permitted or entry["terminal_evidence"] is not None:
                        raise ValueError("Attempt references cannot assert terminal resolution")
                    UUID(entry["attempt_id"])
                    if entry["order_id"] is not None:
                        UUID(entry["order_id"])
        order_fields = {
            "order_id",
            "user_id",
            "order_type",
            "status",
            "stripe_customer_id",
            "stripe_subscription_id",
            "stripe_checkout_id",
            "stripe_payment_intent",
            "provider",
            "provider_customer_id",
            "provider_subscription_id",
            "provider_payment_reference",
            "provider_environment",
            "amount_cents",
            "currency",
            "updated_at",
            "payments",
        }
        payment_fields = {
            "payment_id",
            "order_id",
            "provider",
            "provider_reference",
            "provider_environment",
            "status",
            "amount_cents",
            "currency",
        }
        payment_fields |= {
            "invoice_" + k
            for k in (
                "id",
                "object",
                "customer",
                "subscription",
                "period_start",
                "period_end",
                "paid",
                "status",
            )
        }
        if not isinstance(facts.get("commercial_orders", []), list):
            raise ValueError("Invalid commercial evidence collection")
        for candidate in facts.get("commercial_orders", []):
            if (
                not isinstance(candidate, dict)
                or set(candidate) != order_fields
                or not isinstance(candidate["payments"], list)
            ):
                raise ValueError("Invalid commercial evidence")
            UUID(candidate["order_id"])
            if any(v is not None and type(v) not in (str, int, bool) for k, v in candidate.items() if k != "payments"):
                raise ValueError("Invalid commercial scalar")
            for payment in candidate["payments"]:
                if (
                    not isinstance(payment, dict)
                    or set(payment) - payment_fields
                    or any(v is not None and type(v) not in (str, int, bool) for v in payment.values())
                ):
                    raise ValueError("Invalid minimized payment evidence")
                UUID(payment["payment_id"])

        def parsed_time(value):
            try:
                result = datetime.fromisoformat(value)
                return result if result.tzinfo is not None else None
            except (TypeError, ValueError):
                return None

        observed = datetime.fromisoformat(d["observed_at"])
        start, end = (
            parsed_time(facts.get("effective_at")),
            parsed_time(facts.get("expires_at")),
        )
        witnesses = {
            "I01": facts.get("auth_user_id") != d["buyer_user_id"]
            or facts.get("identity_user_id") != d["buyer_user_id"],
            "I02": facts.get("deletion_state") == "deletion_requested"
            or facts.get("deletion_requested_at") is not None,
            "I03": facts.get("deletion_state") == "tombstoned" or facts.get("tombstoned_at") is not None,
            "I04": facts.get("deletion_state") == "anonymized" or facts.get("anonymized_at") is not None,
            "I05": facts.get("deletion_review_required") is True,
            "M01": facts.get("membership_id") is None,
            "M02": start is not None and start > observed,
            "M03": facts.get("status") == "inactive",
            "M04": facts.get("status") == "expired" or end is not None and end <= observed,
            "M05": facts.get("status") == "past_due",
            "M09": facts.get("source") == "free" and facts.get("canceled_at") is not None,
        }
        witnesses.update(
            {
                class_id: facts.get("source") == source
                for source, class_id in SPECIAL_OFFER_GRANT_CONFLICT_CLASSES.items()
            }
        )
        if code in witnesses and not witnesses[code]:
            raise ValueError("Conflict class lacks its block-time witness")
        if code == "C03" and any(a["order_id"] != conflict["source_entity_id"] for a in facts.get("attempts", [])):
            raise ValueError("Attempt belongs to a different original conflict")
        if code == "C03" and conflict["source_entity_id"] not in {
            o.get("order_id")
            for o in facts.get("commercial_orders", [])
            if o.get("order_type") == "subscription" and o.get("status") == "pending"
        }:
            raise ValueError("Competing order is not preserved")
        if code in {"C01", "C02"}:
            rights = facts.get("paid_rights")
            if not isinstance(rights, list) or len(rights) != 1:
                raise ValueError("Paid right lacks exact correlation")
            right = rights[0]
            for field in (
                "membership_id",
                "source",
                "status",
                "effective_at",
                "expires_at",
                "provider",
                "provider_customer_id",
                "provider_subscription_id",
            ):
                equal = (
                    (parsed_time(right.get(field)) == parsed_time(facts.get(field)))
                    if field in {"effective_at", "expires_at"}
                    else right.get(field) == facts.get(field)
                )
                if not equal:
                    raise ValueError(f"Paid provenance differs from original right: {field}")
            if (
                right.get("subject_user_id") != d["buyer_user_id"]
                or right.get("provider") != "stripe"
                or facts.get("membership_user_id") != d["buyer_user_id"]
                or start is None
                or end is None
                or not start <= observed < end
                or facts.get("ended_at") is not None
                or (code == "C02") != (facts.get("status") == "canceled" or facts.get("canceled_at") is not None)
            ):
                raise ValueError("Paid conflict lacks current exact entitlement")
            if (
                right.get("membership_id") != facts.get("membership_id")
                or right.get("provider_customer_id") != facts.get("provider_customer_id")
                or right.get("provider_subscription_id") != facts.get("provider_subscription_id")
            ):
                raise ValueError("Paid right contradicts original source")
        keys.append((code, conflict["source_entity_id"] or ""))
    if keys != sorted(set(keys)):
        raise ValueError("Noncanonical conflict set")
    primary = d["conflicts"][0]
    if any(d[k] != primary[k] for k in core):
        raise ValueError("Primary conflict contradicts conflict set")
    # No STEP 4 resolver exists. This generation records evidence, not admission.
    if d["recheckable"] is not False:
        raise ValueError("Recheck is not implemented for this provenance generation")
    if d["provenance_digest"] != special_offer_provenance_digest(d):
        raise ValueError("Conflict provenance digest mismatch")


async def reserve_education_package_order(
    conn: Any, *, frozen_terms: Mapping[str, Any], snapshot_courses: Sequence[Mapping[str, Any]],
    special_offer_state_hash: str, snapshot_signature: str,
    channel: str = "web_stripe", stripe_customer_id: str | None = None,
) -> dict[str, Any]:
    """Freeze order, full course snapshot and v3 authority in one caller transaction.

    Network operations belong after commit. The caller reserves its Checkout
    attempt in this transaction, so another request cannot pass an uncertain one.
    """
    from psycopg.pq import TransactionStatus
    from .membership_support import lock_membership_subject
    from ..services.education_package_purchase_service import (
        EducationPurchaseError, EducationPurchaseRecovery, validate_frozen_terms, same_purchase_quote,
    )
    if conn.info.transaction_status != TransactionStatus.INTRANS:
        raise ValueError("Education reservation requires a caller-owned transaction")
    if channel != "web_stripe":
        raise EducationPurchaseError("native_purchase_not_eligible", status_code=403)
    quote = frozen_terms["accepted_quote"]
    validate_frozen_terms(frozen_terms)
    if not quote["user_id"] or frozen_terms["schema_version"] != "education_frozen_terms_v1":
        raise ValueError("Authenticated frozen education authority required")
    if quote["all_courses_owned"]:
        raise EducationPurchaseError("all_courses_owned")
    context = frozen_terms["authorized_acquisition_context"]
    if (context.get("user_id") != quote["user_id"]
        or context.get("special_offer_id") != quote["special_offer_id"]
        or context.get("teacher_id") != frozen_terms["teacher_id"]
        or context.get("state_hash") != special_offer_state_hash
        or context.get("snapshot_signature") != snapshot_signature
        or not context.get("acquisition_intent_id")):
        raise ValueError("Frozen acquisition context mismatch")
    if ([str(c["course_id"]) for c in snapshot_courses] != quote["ordered_course_ids"]
        or [c["position"] for c in snapshot_courses] != list(range(1, len(snapshot_courses)+1))
        or any(not str(c.get("course_title") or "").strip() for c in snapshot_courses)):
        raise ValueError("Frozen course snapshot mismatch")
    await lock_membership_subject(quote["user_id"], conn=conn)
    await course_checkout_rights.lock_course_rights(conn, quote["user_id"], quote["remaining_course_ids"])
    if await course_checkout_rights.has_unresolved_single_course(conn, quote["user_id"], quote["remaining_course_ids"]):
        raise course_checkout_rights.PendingSingleCourse(quote["user_id"], quote["remaining_course_ids"])
    async with conn.cursor(row_factory=dict_row) as cur:
        # Older recurring billing is not admission authority for a new payment.
        # Keep the user lock for course-credit/order races, but scope recovery
        # to this product instead of blocking every purchase on the account.
        await cur.execute("""SELECT o.*, t.quote_id AS education_quote_id,
                t.frozen_terms AS education_pending_terms
            FROM app.orders o LEFT JOIN app.education_package_order_terms t ON t.order_id=o.id
            WHERE o.user_id=%s AND o.order_type='special_offer' AND o.status IN ('pending','paid')
              AND (o.special_offer_id=%s OR EXISTS (
                  SELECT 1 FROM app.special_offer_order_courses oc
                  WHERE oc.order_id=o.id AND oc.course_id=ANY(%s::uuid[])
                    AND (t.order_id IS NULL OR t.frozen_terms->'remaining_course_ids' ? oc.course_id::text)))
            ORDER BY o.created_at, o.id FOR UPDATE OF o""",
            (quote["user_id"],quote['special_offer_id'],quote['remaining_course_ids']))
        candidates = await cur.fetchall()
        if candidates:
            if len(candidates) != 1 or candidates[0]['status']!='pending' or not same_purchase_quote(
                (candidates[0]['education_pending_terms'] or {}).get('accepted_quote'),quote):
                raise EducationPurchaseRecovery(candidates[0]['id'])
            existing = dict(candidates[0])
            existing.pop("education_quote_id")
            existing.pop("education_pending_terms")
            return existing
        order_id = uuid4()
        marker = {"terms_version": "education_package_v3", "order_terms_id": str(order_id),
                  "commerce_terms_hash": quote["commerce_terms_hash"]}
        await cur.execute("""INSERT INTO app.orders
            (id,user_id,special_offer_id,order_type,amount_cents,currency,status,
             stripe_customer_id,provider,provider_environment,metadata)
            VALUES (%s,%s,%s,'special_offer',%s,%s,'pending',%s,'stripe',%s,%s) RETURNING *""",
            (order_id, quote["user_id"], quote["special_offer_id"], quote["payable_amount_cents"],
             quote["currency"], stripe_customer_id, frozen_terms["provider_environment"],
             Jsonb({**context, "education_package_terms": marker})))
        order = dict(await cur.fetchone())
        await cur.executemany("""INSERT INTO app.special_offer_order_courses
            (order_id,special_offer_id,course_id,teacher_id,course_title,position,special_offer_state_hash,snapshot_signature)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            [(order_id, quote["special_offer_id"], c["course_id"], frozen_terms["teacher_id"],
              c["course_title"], c["position"], special_offer_state_hash, snapshot_signature) for c in snapshot_courses])
        fields = ("terms_version", "quote_id", "commerce_terms_hash", "education_duration_months",
                  "included_membership_months", "calendar_policy", "membership_extension_policy",
                  "course_access_policy", "currency", "package_amount_cents", "deduction_amount_cents",
                  "small_balance_credit_amount_cents", "payable_amount_cents")
        membership = min(13000, quote["payable_amount_cents"])
        await cur.execute(f"""INSERT INTO app.education_package_order_terms
            (order_id,user_id,special_offer_id,channel,{','.join(fields)},membership_component_amount_cents,
             content_component_amount_cents,frozen_terms,accepted_at)
            VALUES (%s,%s,%s,%s,{','.join(['%s']*len(fields))},%s,%s,%s,now())""",
            (order_id, quote["user_id"], quote["special_offer_id"], channel, *(quote[k] for k in fields),
             membership, quote["payable_amount_cents"]-membership, Jsonb(dict(frozen_terms))))
    return order


async def get_education_order_terms(order: Mapping[str, Any], *, conn: Any) -> dict:
    from ..services.education_package_purchase_service import validate_frozen_terms
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('SELECT * FROM app.education_package_order_terms WHERE order_id=%s',(order['id'],))
        terms=await cur.fetchone()
    marker=(order.get('metadata') or {}).get('education_package_terms')
    if not terms or not isinstance(marker,Mapping): raise ValueError('Education order authority missing')
    terms=dict(terms);frozen=terms['frozen_terms'];validate_frozen_terms(frozen)
    quote=frozen['accepted_quote']
    if (marker!={'terms_version':'education_package_v3','order_terms_id':str(order['id']),'commerce_terms_hash':quote['commerce_terms_hash']}
        or str(order['user_id'])!=str(terms['user_id']) or str(terms['user_id'])!=quote['user_id']
        or str(order['special_offer_id'])!=str(terms['special_offer_id']) or str(terms['special_offer_id'])!=quote['special_offer_id']
        or order['order_type']!='special_offer' or order['amount_cents']!=terms['payable_amount_cents']
        or order['currency']!=terms['currency'] or terms['channel']!='web_stripe'):
        raise ValueError('Education order binding mismatch')
    for key in ('terms_version','quote_id','commerce_terms_hash','education_duration_months','included_membership_months',
                'calendar_policy','membership_extension_policy','course_access_policy','currency','package_amount_cents',
                'deduction_amount_cents','small_balance_credit_amount_cents','payable_amount_cents'):
        if terms[key]!=quote[key]: raise ValueError('Education normalized terms mismatch')
    if (terms['membership_component_amount_cents']!=min(13000,order['amount_cents'])
        or terms['content_component_amount_cents']!=sum(a['paid_amount_cents'] for a in frozen['course_payment_allocations'])):
        raise ValueError('Education component allocation mismatch')
    return terms


async def write_education_fulfillment(order_id: str, receipt: Mapping[str,Any], *, conn: Any) -> None:
    if receipt.get('schema_version')!='education_fulfillment_v1' or receipt.get('order_id')!=order_id:
        raise ValueError('Invalid education fulfillment receipt')
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""UPDATE app.orders SET metadata=metadata || %s,updated_at=now()
            WHERE id=%s AND status='paid' AND NOT (metadata ? 'education_fulfillment') RETURNING id""",
            (Jsonb({'education_fulfillment':dict(receipt)}),order_id))
        if await cur.fetchone() is None: raise ValueError('Education fulfillment already recorded or order unpaid')


def _generic_metadata(metadata: Mapping[str, Any] | None) -> Jsonb:
    if metadata is not None and {SPECIAL_OFFER_COMPOSITION_KEY, "special_offer_fulfillment", "education_package_terms", "education_fulfillment", "education_refund", "education_billing_followup"}.intersection(metadata):
        raise ValueError("Special Offer composition requires canonical reservation")
    return Jsonb(dict(metadata or {}))


def special_offer_composition_digest(composition: Mapping[str, Any]) -> str:
    semantic = {key: value for key, value in composition.items() if key not in {"composition_digest", "frozen_at"}}
    return hashlib.sha256(
        json.dumps(
            semantic,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def validate_special_offer_composition(composition: Any) -> dict[str, Any]:
    if not isinstance(composition, dict):
        raise ValueError("Missing Special Offer composition")
    c = composition
    current_purchase = c.get("format_version") == 2
    fields = {
        "format_version",
        "authority_generation",
        "fixed_model_authority",
        "provenance_authority",
        "offer_class",
        "special_offer_id",
        "teacher_id",
        "buyer_user_id",
        "acquisition_intent_id",
        "authorized_acquisition_context",
        "state_hash",
        "prepared_state_hash",
        "provider_price_id",
        "total_amount_minor",
        "currency",
        "buyer_class",
        "membership_component_minor",
        "content_component_minor",
        "membership_grant",
        "membership_period_days",
        "membership_start_rule",
        "classification_provenance",
        "snapshot_signature",
        "course_count",
        "frozen_at",
        "amount_cents",
        "membership_component_amount_cents",
        "content_component_amount_cents",
        "duration_days",
        "start_rule",
        "composition_digest",
    }
    if current_purchase:
        fields |= {"purchase_authority", "price_quote", "course_payment_allocations"}
    if set(c) != fields:
        raise ValueError("Unknown or incomplete Special Offer composition fields")
    if (
        type(c.get("format_version")) is not int
        or c["format_version"] not in {1, 2}
        or c.get("authority_generation")
        != (SPECIAL_OFFER_PURCHASE_GENERATION if current_purchase else SPECIAL_OFFER_COMPOSITION_GENERATION)
        or c.get("offer_class") != "teacher_authored"
    ):
        raise ValueError("Unsupported Special Offer composition")
    for key in (
        "special_offer_id",
        "teacher_id",
        "buyer_user_id",
        "acquisition_intent_id",
    ):
        UUID(c[key])
    for key in (
        "fixed_model_authority",
        "provenance_authority",
        "state_hash",
        "prepared_state_hash",
        "provider_price_id",
        "snapshot_signature",
        "currency",
    ):
        if not isinstance(c.get(key), str) or not c[key]:
            raise ValueError("Incomplete Special Offer composition")
    if (
        c["fixed_model_authority"] != "TEACHER-SPECIAL-OFFER-FIXED-MODEL-AMENDMENT-2026-09-10-v1"
        or c["provenance_authority"] != "TEACHER-SPECIAL-OFFER-PROVENANCE-RECONCILIATION-AMENDMENT-2026-09-11-v1"
        or not isinstance(c.get("classification_provenance"), dict)
        or not c["classification_provenance"]
        or not isinstance(c.get("authorized_acquisition_context"), dict)
    ):
        raise ValueError("Invalid Special Offer authority binding")
    for key in (
        "total_amount_minor",
        "membership_component_minor",
        "content_component_minor",
        "course_count",
    ):
        if type(c.get(key)) is not int or c[key] < 0:
            raise ValueError("Invalid Special Offer arithmetic")
    if (
        c["course_count"] < 1
        or (not current_purchase and c["total_amount_minor"] <= 0)
        or c["membership_component_minor"] + c["content_component_minor"] != c["total_amount_minor"]
    ):
        raise ValueError("Contradictory Special Offer arithmetic")
    if c.get("buyer_class") == "FREE_NYFIKEN" or (current_purchase and c.get("buyer_class") == "NEW_MEMBER"):
        valid = (
            c["currency"] == "sek"
            and (current_purchase or c["total_amount_minor"] >= 13000)
            and c["membership_component_minor"] == (min(13000, c["total_amount_minor"]) if current_purchase else 13000)
            and c.get("membership_grant") is True
            and type(c.get("membership_period_days")) is int
            and c["membership_period_days"] == 30
            and c.get("membership_start_rule") == "POST_SETTLEMENT_AUTHORIZED_FULFILLMENT"
        )
    elif c.get("buyer_class") in {
        "CURRENT_PAID",
        "CURRENT_PAID_CANCELLED_THROUGH_FUTURE_DATE",
    } or (current_purchase and c.get("buyer_class") == "CURRENT_MEMBER"):
        valid = (
            c["membership_component_minor"] == 0
            and c.get("membership_grant") is False
            and c.get("membership_period_days") is None
            and c.get("membership_start_rule") is None
        )
    else:
        valid = False
    if not valid:
        raise ValueError("Invalid Special Offer buyer composition")
    provenance = c["classification_provenance"]
    context = c["authorized_acquisition_context"]
    if (
        provenance.get("subject_user_id") != c["buyer_user_id"]
        or context.get("acquisition_intent_id") != c["acquisition_intent_id"]
        or context.get("special_offer_id") != c["special_offer_id"]
        or context.get("user_id") != c["buyer_user_id"]
        or context.get("price_id") != c["provider_price_id"]
        or context.get("state_hash") != c["state_hash"]
        or context.get("snapshot_signature") != c["snapshot_signature"]
    ):
        raise ValueError("Contradictory Special Offer provenance or context")
    if provenance.get("membership_id") is not None:
        UUID(provenance["membership_id"])
        if datetime.fromisoformat(provenance["effective_at"]).tzinfo is None:
            raise ValueError("Invalid membership evidence timestamp")
    elif not (current_purchase and c["buyer_class"] == "NEW_MEMBER"):
        raise ValueError("Missing membership evidence")
    if c["buyer_class"] == "FREE_NYFIKEN":
        if provenance.get("source") != "free" or provenance.get("elected_tier") != "free":
            raise ValueError("Missing free election provenance")
        if datetime.fromisoformat(provenance["elected_at"]).tzinfo is None:
            raise ValueError("Invalid election evidence timestamp")
    elif c["buyer_class"] in {"CURRENT_PAID", "CURRENT_PAID_CANCELLED_THROUGH_FUTURE_DATE"}:
        for key in ("order_id", "payment_id"):
            UUID(provenance[key])
        if (
            provenance.get("source") != "purchase"
            or provenance.get("provider") != "stripe"
            or not provenance.get("provider_reference")
            or not provenance.get("invoice_id")
            or not provenance.get("provider_customer_id")
            or not provenance.get("provider_subscription_id")
            or provenance.get("provider_environment") != context.get("stripe_mode")
        ):
            raise ValueError("Incomplete paid-right evidence")
    elif c["buyer_class"] == "CURRENT_MEMBER":
        if provenance.get("entitlement_state") not in {"active", "billing"} or not provenance.get("source"):
            raise ValueError("Missing current membership authority")
    elif c["buyer_class"] == "NEW_MEMBER":
        if provenance.get("entitlement_state") not in {"none", "expired", "inactive", "free"}:
            raise ValueError("Missing nonmember authority")
    if current_purchase:
        q = c.get("price_quote")
        from ..services.special_offer_purchase_quote_service import validate_purchase_quote

        validate_purchase_quote(q)
        if (
            c.get("purchase_authority") != SPECIAL_OFFER_PURCHASE_AUTHORITY
            or not isinstance(q, dict)
            or not isinstance(q.get("quote_id"), str)
            or not q["quote_id"]
            or q.get("currency") != c["currency"]
            or q.get("buyer_user_id") != c["buyer_user_id"]
            or q.get("special_offer_id") != c["special_offer_id"]
            or q.get("payable_amount_cents") != c["total_amount_minor"]
            or q.get("included_membership_days") != (30 if c["membership_grant"] else 0)
            or q.get("all_courses_owned") is not False
            or any(
                type(q.get(k)) is not int or q[k] < 0
                for k in (
                    "package_amount_cents",
                    "deduction_amount_cents",
                    "payable_amount_cents",
                )
            )
            or q["package_amount_cents"] - q["deduction_amount_cents"] - q.get("small_balance_credit_amount_cents", 0)
            != q["payable_amount_cents"]
        ):
            raise ValueError("Invalid frozen purchase quote")
        allocations = c.get("course_payment_allocations")
        if not isinstance(allocations, list) or not allocations:
            raise ValueError("Missing course payment allocation")
        seen = set()
        for row in allocations:
            course_id = str(UUID(row["course_id"]))
            if (
                course_id in seen
                or row.get("currency") != c["currency"]
                or type(row.get("paid_amount_cents")) is not int
                or row["paid_amount_cents"] < 0
            ):
                raise ValueError("Invalid course payment allocation")
            seen.add(course_id)
        if sum(row["paid_amount_cents"] for row in allocations) != c["content_component_minor"]:
            raise ValueError("Course allocations do not match content payment")
        owned_ids = {row["course_id"] for row in q["owned_courses"]}
        if seen != set(q["ordered_course_ids"]) - owned_ids:
            raise ValueError("Course allocations must cover exactly the new courses")
    # Preserve the names frozen by the STEP 1 evidence as checked aliases.
    for alias, canonical in (
        ("amount_cents", "total_amount_minor"),
        ("membership_component_amount_cents", "membership_component_minor"),
        ("content_component_amount_cents", "content_component_minor"),
        ("duration_days", "membership_period_days"),
    ):
        if c.get(alias) != c[canonical]:
            raise ValueError("Contradictory Special Offer composition alias")
    if c.get("start_rule") != (
        "post_settlement_fulfillment" if c["membership_grant"] else None
    ):
        raise ValueError("Contradictory Special Offer start rule")
    if datetime.fromisoformat(c["frozen_at"]).tzinfo is None:
        raise ValueError("Special Offer freeze requires an aware timestamp")
    if c.get("composition_digest") != special_offer_composition_digest(c):
        raise ValueError("Invalid Special Offer composition digest")
    return composition


_ORDER_SELECT = """
    SELECT id,
           user_id,
           course_id,
           bundle_id,
           special_offer_id,
           order_type,
           amount_cents,
           currency,
           status,
           stripe_checkout_id,
           stripe_payment_intent,
           stripe_subscription_id,
           stripe_customer_id,
           metadata,
           created_at,
           updated_at
      FROM app.orders
"""


async def _acquire_checkout_order_lock(
    active_conn: Any,
    *,
    scope: str,
    key: str,
) -> None:
    async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            "select pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"app.orders.checkout.{scope}:{key}",),
        )


async def get_or_create_pending_course_checkout_order(
    *,
    user_id: str | UUID,
    course_id: str | UUID,
    amount_cents: int,
    currency: str,
    price_id: str,
    metadata: dict[str, Any] | None = None,
    stripe_customer_id: str | None = None,
) -> dict[str, Any]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            existing = await course_checkout_rights.read_pending_course_order(
                conn, user_id=user_id, course_id=course_id,
            )
            if existing is not None:
                stored = existing.get("metadata") or {}
                existing["previous_course_terms"] = not (
                    stored.get("checkout_type") == "course" and stored.get("price_id") == price_id
                    and existing["amount_cents"] == amount_cents and existing["currency"] == currency
                )
                await conn.commit()
                return existing

            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    INSERT INTO app.orders (
                        user_id,
                        course_id,
                        bundle_id,
                        special_offer_id,
                        order_type,
                        amount_cents,
                        currency,
                        status,
                        stripe_checkout_id,
                        stripe_payment_intent,
                        stripe_subscription_id,
                        stripe_customer_id,
                        metadata
                    )
                    VALUES (%s, %s, NULL, NULL, 'one_off', %s, %s, 'pending', NULL, NULL, NULL, %s, %s)
                    RETURNING id,
                              user_id,
                              course_id,
                              bundle_id,
                              special_offer_id,
                              order_type,
                              amount_cents,
                              currency,
                              status,
                              stripe_checkout_id,
                              stripe_payment_intent,
                              stripe_subscription_id,
                              stripe_customer_id,
                              metadata,
                              created_at,
                              updated_at
                    """,
                    (
                        user_id,
                        course_id,
                        amount_cents,
                        currency,
                        stripe_customer_id,
                        _generic_metadata(metadata),
                    ),
                )
                row = await cur.fetchone()
            if row is None:
                raise RuntimeError("course checkout order insert returned no row")
            await conn.commit()
            return dict(row)
        except Exception:
            await conn.rollback()
            raise


async def close_expired_course_order(*, user_id, course_id, order_id, session_id):
    async with pool.connection() as conn:
        await course_checkout_rights.lock_course_rights(conn, user_id, [course_id])
        result = await conn.execute(
            """UPDATE app.orders AS o SET status='canceled', updated_at=now(),
                   metadata=coalesce(metadata,'{}') || jsonb_build_object(
                       'closed_course_checkout_session',%s::text)
               WHERE id=%s AND user_id=%s AND course_id=%s AND order_type='one_off'
                 AND status='pending' AND COALESCE(stripe_checkout_id,metadata->>'stripe_checkout_id')=%s
                 AND NOT EXISTS(SELECT 1 FROM app.payments p WHERE p.order_id=o.id AND p.status='paid')""",
            (session_id, order_id, user_id, course_id, session_id),
        )
        await conn.commit()
        return result.rowcount == 1


async def _find_pending_bundle_checkout_order(
    active_conn: Any,
    *,
    user_id: str | UUID,
    bundle_id: str | UUID,
    amount_cents: int,
    currency: str,
    price_id: str,
    snapshot_signature: str,
) -> dict[str, Any] | None:
    async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            f"""
            {_ORDER_SELECT}
             WHERE user_id = %s
               AND bundle_id = %s
               AND course_id IS NULL
               AND order_type = 'bundle'::app.order_type
               AND status = 'pending'::app.order_status
               AND amount_cents = %s
               AND currency = %s
               AND COALESCE(metadata, '{{}}'::jsonb) ->> 'checkout_type' = 'bundle'
               AND COALESCE(metadata, '{{}}'::jsonb) ->> 'price_id' = %s
               AND COALESCE(metadata, '{{}}'::jsonb) ->> 'bundle_snapshot_signature' = %s
             ORDER BY (stripe_checkout_id IS NOT NULL) DESC,
                      updated_at DESC,
                      created_at DESC,
                      id DESC
             LIMIT 1
            """,
            (
                user_id,
                bundle_id,
                amount_cents,
                currency,
                price_id,
                snapshot_signature,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_or_create_pending_bundle_checkout_order(
    *,
    user_id: str | UUID,
    bundle_id: str | UUID,
    amount_cents: int,
    currency: str,
    price_id: str,
    snapshot_signature: str,
    snapshot_courses: Sequence[Mapping[str, Any]],
    metadata: dict[str, Any] | None = None,
    stripe_customer_id: str | None = None,
) -> dict[str, Any]:
    snapshot_rows = [
        (bundle_id, row["course_id"], int(row["position"])) for row in snapshot_courses
    ]
    if not snapshot_rows:
        raise ValueError("bundle orders require a non-empty course snapshot")

    lock_key = "|".join(
        [
            str(user_id),
            str(bundle_id),
            str(amount_cents),
            str(currency).lower(),
            str(price_id),
            str(snapshot_signature),
        ]
    )
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            course_ids = [row["course_id"] for row in snapshot_courses]
            await course_checkout_rights.lock_course_rights(conn, user_id, course_ids)
            if await course_checkout_rights.has_unresolved_single_course(conn, user_id, course_ids):
                raise course_checkout_rights.PendingSingleCourse(user_id, course_ids)
            await _acquire_checkout_order_lock(conn, scope="bundle", key=lock_key)
            existing = await _find_pending_bundle_checkout_order(
                conn,
                user_id=user_id,
                bundle_id=bundle_id,
                amount_cents=amount_cents,
                currency=currency,
                price_id=price_id,
                snapshot_signature=snapshot_signature,
            )
            if existing is not None:
                await conn.commit()
                return existing

            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    INSERT INTO app.orders (
                        user_id,
                        course_id,
                        bundle_id,
                        special_offer_id,
                        order_type,
                        amount_cents,
                        currency,
                        status,
                        stripe_checkout_id,
                        stripe_payment_intent,
                        stripe_subscription_id,
                        stripe_customer_id,
                        metadata
                    )
                    VALUES (%s, NULL, %s, NULL, 'bundle', %s, %s, 'pending', NULL, NULL, NULL, %s, %s)
                    RETURNING id,
                              user_id,
                              course_id,
                              bundle_id,
                              special_offer_id,
                              order_type,
                              amount_cents,
                              currency,
                              status,
                              stripe_checkout_id,
                              stripe_payment_intent,
                              stripe_subscription_id,
                              stripe_customer_id,
                              metadata,
                              created_at,
                              updated_at
                    """,
                    (
                        user_id,
                        bundle_id,
                        amount_cents,
                        currency,
                        stripe_customer_id,
                        _generic_metadata(metadata),
                    ),
                )
                order = await cur.fetchone()
                if order is None:
                    raise RuntimeError("bundle order insert returned no row")

                await cur.executemany(
                    """
                    INSERT INTO app.bundle_order_courses (
                        order_id,
                        bundle_id,
                        course_id,
                        position
                    )
                    VALUES (%s, %s, %s, %s)
                    """,
                    [
                        (order["id"], row_bundle_id, course_id, position)
                        for row_bundle_id, course_id, position in snapshot_rows
                    ],
                )
            await conn.commit()
            return dict(order)
        except Exception:
            await conn.rollback()
            raise


async def _find_pending_special_offer_checkout_order(
    active_conn: Any,
    *,
    user_id: str | UUID,
    special_offer_id: str | UUID,
    amount_cents: int,
    currency: str,
    price_id: str,
    state_hash: str,
    snapshot_signature: str,
    checkout_type: str = "special_offer",
    skip_closed_checkout_attempts: bool = False,
) -> dict[str, Any] | None:
    async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            f"""
            {_ORDER_SELECT}
             WHERE user_id = %s
               AND special_offer_id = %s
               AND course_id IS NULL
               AND bundle_id IS NULL
               AND order_type = 'special_offer'::app.order_type
               AND status = 'pending'::app.order_status
               AND amount_cents = %s
               AND currency = %s
               AND COALESCE(metadata, '{{}}'::jsonb) ->> 'checkout_type' = %s
               AND COALESCE(metadata, '{{}}'::jsonb) ->> 'price_id' = %s
               AND COALESCE(metadata, '{{}}'::jsonb) ->> 'state_hash' = %s
               AND COALESCE(metadata, '{{}}'::jsonb) ->> 'snapshot_signature' = %s
               -- An order whose checkout attempt was closed (its Stripe session
               -- can no longer be paid) keeps its frozen terms for a late
               -- settlement, but a new purchase never reuses it.
               AND (NOT %s OR NOT EXISTS (
                     SELECT 1
                       FROM app.checkout_attempts AS closed
                      WHERE closed.order_id = orders.id
                        AND closed.state IN (
                          'expired'::app.checkout_attempt_state,
                          'canceled'::app.checkout_attempt_state,
                          'superseded'::app.checkout_attempt_state,
                          'create_failed'::app.checkout_attempt_state)))
             ORDER BY (stripe_checkout_id IS NOT NULL) DESC,
                      updated_at DESC,
                      created_at DESC,
                      id DESC
             LIMIT 1
            """,
            (
                user_id,
                special_offer_id,
                amount_cents,
                currency,
                checkout_type,
                price_id,
                state_hash,
                snapshot_signature,
                skip_closed_checkout_attempts,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def find_pending_special_offer_checkout_order(
    conn: Any,
    *,
    user_id: str | UUID,
    special_offer_id: str | UUID,
    amount_cents: int,
    currency: str,
    price_id: str,
    state_hash: str,
    snapshot_signature: str,
    checkout_type: str = "special_offer",
    skip_closed_checkout_attempts: bool = False,
) -> dict[str, Any] | None:
    return await _find_pending_special_offer_checkout_order(
        conn,
        user_id=user_id,
        special_offer_id=special_offer_id,
        amount_cents=amount_cents,
        currency=currency,
        price_id=price_id,
        state_hash=state_hash,
        snapshot_signature=snapshot_signature,
        checkout_type=checkout_type,
        skip_closed_checkout_attempts=skip_closed_checkout_attempts,
    )


async def get_or_create_pending_special_offer_checkout_order(
    *,
    user_id: str | UUID,
    special_offer_id: str | UUID,
    teacher_id: str | UUID,
    amount_cents: int,
    currency: str,
    price_id: str,
    special_offer_state_hash: str,
    snapshot_signature: str,
    snapshot_courses: Sequence[Mapping[str, Any]],
    metadata: dict[str, Any] | None = None,
    stripe_customer_id: str | None = None,
    checkout_type: str = "special_offer",
    composition: dict[str, Any] | None = None,
    conn: Any | None = None,
    skip_closed_checkout_attempts: bool = False,
) -> dict[str, Any]:
    _generic_metadata(metadata)
    if composition is not None:
        if conn is None:
            raise ValueError("Composition freeze requires a caller-owned transaction")
        composition = validate_special_offer_composition(composition)
        bindings = {
            "buyer_user_id": str(user_id),
            "special_offer_id": str(special_offer_id),
            "teacher_id": str(teacher_id),
            "total_amount_minor": amount_cents,
            "currency": currency,
            "provider_price_id": price_id,
            "state_hash": special_offer_state_hash,
            "snapshot_signature": snapshot_signature,
            "course_count": len(snapshot_courses),
            "acquisition_intent_id": (metadata or {}).get("acquisition_intent_id"),
        }
        if any(composition.get(key) != value for key, value in bindings.items()):
            raise ValueError("Composition does not describe the reserved order")
    snapshot_rows = []
    for row in snapshot_courses:
        course_title = str(row.get("course_title") or "").strip()
        if not course_title:
            raise ValueError("special_offer orders require course_title snapshots")
        snapshot_rows.append(
            (
                special_offer_id,
                row["course_id"],
                teacher_id,
                course_title,
                int(row["position"]),
                special_offer_state_hash,
                snapshot_signature,
            )
        )
    if not snapshot_rows:
        raise ValueError("special_offer orders require a non-empty course snapshot")

    lock_key = "|".join(
        [
            str(user_id),
            str(special_offer_id),
            str(amount_cents),
            str(currency).lower(),
            str(price_id),
            str(special_offer_state_hash),
            str(snapshot_signature),
        ]
    )

    async def execute(conn: Any) -> dict[str, Any]:
        # Share the catalogue lock with the operator's version switch. Even a
        # request admitted just before the freeze cannot reserve old terms later.
        async with conn.cursor(row_factory=dict_row) as offer_cur:
            await offer_cur.execute("SELECT sellable,lifecycle_status,state_hash,terms_version FROM app.special_offers WHERE id=%s FOR SHARE",(special_offer_id,))
            current_offer=await offer_cur.fetchone()
            await offer_cur.execute("SELECT 1 FROM app.billing_logs WHERE step='education_catalog_cutover_v1' AND info->>'offer_id'=%s AND info->>'phase' IN ('freeze','stop') LIMIT 1",(str(special_offer_id),))
            catalogue_frozen=await offer_cur.fetchone() is not None
        if (not current_offer or catalogue_frozen or current_offer['state_hash']!=special_offer_state_hash
            or current_offer['terms_version'] is not None):
            raise ValueError('Special Offer changed before reservation')
        course_ids = [row["course_id"] for row in snapshot_courses]
        await course_checkout_rights.lock_course_rights(conn, user_id, course_ids)
        if await course_checkout_rights.has_unresolved_single_course(conn, user_id, course_ids):
            raise course_checkout_rights.PendingSingleCourse(user_id, course_ids)
        await _acquire_checkout_order_lock(
            conn,
            scope="special_offer",
            key=lock_key,
        )
        existing = await _find_pending_special_offer_checkout_order(
            conn,
            user_id=user_id,
            special_offer_id=special_offer_id,
            amount_cents=amount_cents,
            currency=currency,
            price_id=price_id,
            state_hash=special_offer_state_hash,
            snapshot_signature=snapshot_signature,
            checkout_type=checkout_type,
            skip_closed_checkout_attempts=skip_closed_checkout_attempts,
        )
        if existing is not None:
            stored_metadata = existing.get("metadata") or {}
            if SPECIAL_OFFER_COMPOSITION_KEY in stored_metadata and composition is None:
                raise ValueError(
                    "Frozen composition requires composition-aware admission"
                )
            if composition is not None:
                frozen = stored_metadata.get(SPECIAL_OFFER_COMPOSITION_KEY)
                frozen = validate_special_offer_composition(frozen)
                if frozen["composition_digest"] != composition["composition_digest"]:
                    raise ValueError("Incompatible frozen Special Offer composition")
                courses = await list_special_offer_order_courses(
                    existing["id"], conn=conn
                )
                actual = [
                    (str(row["course_id"]), row["position"], row["course_title"])
                    for row in courses
                ]
                intended = [
                    (str(row["course_id"]), row["position"], row["course_title"])
                    for row in snapshot_courses
                ]
                if actual != intended or any(
                    str(row["special_offer_id"]) != str(special_offer_id)
                    or str(row["teacher_id"]) != str(teacher_id)
                    or row["snapshot_signature"] != snapshot_signature
                    for row in courses
                ):
                    raise ValueError("Frozen composition course snapshot mismatch")
            return existing

        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                INSERT INTO app.orders (
                    user_id,
                    course_id,
                    bundle_id,
                    special_offer_id,
                    order_type,
                    amount_cents,
                    currency,
                    status,
                    stripe_checkout_id,
                    stripe_payment_intent,
                    stripe_subscription_id,
                    stripe_customer_id,
                    metadata
                )
                VALUES (%s, NULL, NULL, %s, 'special_offer', %s, %s, 'pending', NULL, NULL, NULL, %s, %s)
                RETURNING id,
                          user_id,
                          course_id,
                          bundle_id,
                          special_offer_id,
                          order_type,
                          amount_cents,
                          currency,
                          status,
                          stripe_checkout_id,
                          stripe_payment_intent,
                          stripe_subscription_id,
                          stripe_customer_id,
                          metadata,
                          created_at,
                          updated_at
                """,
                (
                    user_id,
                    special_offer_id,
                    amount_cents,
                    currency,
                    stripe_customer_id,
                    Jsonb(
                        {
                            **(metadata or {}),
                            **(
                                {SPECIAL_OFFER_COMPOSITION_KEY: composition}
                                if composition is not None
                                else {}
                            ),
                        }
                    ),
                ),
            )
            order = await cur.fetchone()
            if order is None:
                raise RuntimeError("special_offer order insert returned no row")

            await cur.executemany(
                """
                INSERT INTO app.special_offer_order_courses (
                    order_id,
                    special_offer_id,
                    course_id,
                    teacher_id,
                    course_title,
                    position,
                    special_offer_state_hash,
                    snapshot_signature
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        order["id"],
                        row_special_offer_id,
                        course_id,
                        row_teacher_id,
                        course_title,
                        position,
                        row_state_hash,
                        row_snapshot_signature,
                    )
                    for (
                        row_special_offer_id,
                        course_id,
                        row_teacher_id,
                        course_title,
                        position,
                        row_state_hash,
                        row_snapshot_signature,
                    ) in snapshot_rows
                ],
            )
        return dict(order)

    if conn is not None:
        return await execute(conn)
    async with pool.connection() as owned:
        result = await execute(owned)
        await owned.commit()
        return result


async def _find_pending_membership_reactivation_order(
    active_conn: Any,
    *,
    user_id: str | UUID,
    amount_cents: int,
    currency: str,
    price_id: str,
    previous_subscription_id: str,
    original_access_ends_at: str,
    reactivation_access_ends_at: str,
) -> dict[str, Any] | None:
    async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            f"""
            {_ORDER_SELECT}
             WHERE user_id = %s
               AND course_id IS NULL
               AND bundle_id IS NULL
               AND order_type = 'subscription'::app.order_type
               AND status = 'pending'::app.order_status
               AND amount_cents = %s
               AND currency = %s
               AND COALESCE(metadata, '{{}}'::jsonb) ->> 'checkout_type' = 'membership_reactivation'
               AND COALESCE(metadata, '{{}}'::jsonb) ->> 'price_id' = %s
               AND COALESCE(metadata, '{{}}'::jsonb) ->> 'reactivation_previous_subscription_id' = %s
               AND COALESCE(metadata, '{{}}'::jsonb) ->> 'reactivation_original_access_ends_at' = %s
               AND COALESCE(metadata, '{{}}'::jsonb) ->> 'reactivation_access_ends_at' = %s
             ORDER BY (stripe_checkout_id IS NOT NULL) DESC,
                      updated_at DESC,
                      created_at DESC,
                      id DESC
             LIMIT 1
            """,
            (
                user_id,
                amount_cents,
                currency,
                price_id,
                previous_subscription_id,
                original_access_ends_at,
                reactivation_access_ends_at,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_or_create_pending_membership_reactivation_order(
    *,
    user_id: str | UUID,
    amount_cents: int,
    currency: str,
    price_id: str,
    previous_subscription_id: str,
    original_access_ends_at: str,
    reactivation_access_ends_at: str,
    metadata: dict[str, Any] | None = None,
    stripe_customer_id: str | None = None,
) -> dict[str, Any]:
    lock_key = "|".join(
        [
            str(user_id),
            str(amount_cents),
            str(currency).lower(),
            str(price_id),
            str(previous_subscription_id),
            str(original_access_ends_at),
            str(reactivation_access_ends_at),
        ]
    )
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            await _acquire_checkout_order_lock(
                conn,
                scope="membership_reactivation",
                key=lock_key,
            )
            existing = await _find_pending_membership_reactivation_order(
                conn,
                user_id=user_id,
                amount_cents=amount_cents,
                currency=currency,
                price_id=price_id,
                previous_subscription_id=previous_subscription_id,
                original_access_ends_at=original_access_ends_at,
                reactivation_access_ends_at=reactivation_access_ends_at,
            )
            if existing is not None:
                await conn.commit()
                return existing

            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    INSERT INTO app.orders (
                        user_id,
                        course_id,
                        bundle_id,
                        special_offer_id,
                        order_type,
                        amount_cents,
                        currency,
                        status,
                        stripe_checkout_id,
                        stripe_payment_intent,
                        stripe_subscription_id,
                        stripe_customer_id,
                        metadata
                    )
                    VALUES (%s, NULL, NULL, NULL, 'subscription', %s, %s, 'pending', NULL, NULL, NULL, %s, %s)
                    RETURNING id,
                              user_id,
                              course_id,
                              bundle_id,
                              special_offer_id,
                              order_type,
                              amount_cents,
                              currency,
                              status,
                              stripe_checkout_id,
                              stripe_payment_intent,
                              stripe_subscription_id,
                              stripe_customer_id,
                              metadata,
                              created_at,
                              updated_at
                    """,
                    (
                        user_id,
                        amount_cents,
                        currency,
                        stripe_customer_id,
                        _generic_metadata(metadata),
                    ),
                )
                row = await cur.fetchone()
            if row is None:
                raise RuntimeError(
                    "membership reactivation order insert returned no row"
                )
            await conn.commit()
            return dict(row)
        except Exception:
            await conn.rollback()
            raise


async def create_order(
    *,
    user_id: str | UUID,
    course_id: str | UUID | None,
    bundle_id: str | UUID | None = None,
    special_offer_id: str | UUID | None = None,
    amount_cents: int,
    currency: str,
    metadata: dict[str, Any] | None = None,
    order_type: str | None = None,
    stripe_subscription_id: str | None = None,
    stripe_customer_id: str | None = None,
    provider: str | None = None,
    provider_checkout_id: str | None = None,
    provider_payment_reference: str | None = None,
    provider_subscription_id: str | None = None,
    provider_customer_id: str | None = None,
    provider_environment: str | None = None,
    product_key: str | None = None,
    provider_mapping_id: str | UUID | None = None,
    purchase_context_id: str | UUID | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_order_type = (order_type or "one_off").lower()
    if normalized_order_type == "one_off":
        if course_id is None or bundle_id is not None or special_offer_id is not None:
            raise ValueError("one_off orders require exactly one course target")
    elif normalized_order_type == "bundle":
        if bundle_id is None or course_id is not None or special_offer_id is not None:
            raise ValueError("bundle orders require exactly one bundle target")
    elif normalized_order_type == "special_offer":
        if special_offer_id is None or course_id is not None or bundle_id is not None:
            raise ValueError(
                "special_offer orders require exactly one special offer target"
            )
    elif normalized_order_type == "subscription":
        if (
            course_id is not None
            or bundle_id is not None
            or special_offer_id is not None
        ):
            raise ValueError("subscription orders cannot target product targets")
    else:
        raise ValueError("unsupported order_type")

    has_provider_aliases = any(
        value is not None
        for value in (
            provider,
            provider_checkout_id,
            provider_payment_reference,
            provider_subscription_id,
            provider_customer_id,
            provider_environment,
            product_key,
            provider_mapping_id,
            purchase_context_id,
        )
    )

    async def _execute(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            if not has_provider_aliases:
                await cur.execute(
                    """
                    INSERT INTO app.orders (
                        user_id,
                        course_id,
                        bundle_id,
                        special_offer_id,
                        order_type,
                        amount_cents,
                        currency,
                        status,
                        stripe_checkout_id,
                        stripe_payment_intent,
                        stripe_subscription_id,
                        stripe_customer_id,
                        metadata
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 'pending', NULL, NULL, %s, %s, %s)
                    RETURNING id,
                              user_id,
                              course_id,
                              bundle_id,
                              special_offer_id,
                              order_type,
                              amount_cents,
                              currency,
                              status,
                              stripe_checkout_id,
                              stripe_payment_intent,
                              stripe_subscription_id,
                              stripe_customer_id,
                              metadata,
                              created_at,
                              updated_at
                    """,
                    (
                        user_id,
                        course_id,
                        bundle_id,
                        special_offer_id,
                        normalized_order_type,
                        amount_cents,
                        currency,
                        stripe_subscription_id,
                        stripe_customer_id,
                        _generic_metadata(metadata),
                    ),
                )
            else:
                await cur.execute(
                    """
                    INSERT INTO app.orders (
                        user_id,
                        course_id,
                        bundle_id,
                        special_offer_id,
                        order_type,
                        amount_cents,
                        currency,
                        status,
                        stripe_checkout_id,
                        stripe_payment_intent,
                        stripe_subscription_id,
                        stripe_customer_id,
                        provider,
                        provider_checkout_id,
                        provider_payment_reference,
                        provider_subscription_id,
                        provider_customer_id,
                        provider_environment,
                        product_key,
                        provider_mapping_id,
                        purchase_context_id,
                        metadata
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, 'pending', NULL, NULL, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    RETURNING id,
                              user_id,
                              course_id,
                              bundle_id,
                              special_offer_id,
                              order_type,
                              amount_cents,
                              currency,
                              status,
                              stripe_checkout_id,
                              stripe_payment_intent,
                              stripe_subscription_id,
                              stripe_customer_id,
                              provider,
                              provider_checkout_id,
                              provider_payment_reference,
                              provider_subscription_id,
                              provider_customer_id,
                              provider_environment,
                              product_key,
                              provider_mapping_id,
                              purchase_context_id,
                              metadata,
                              created_at,
                              updated_at
                    """,
                    (
                        user_id,
                        course_id,
                        bundle_id,
                        special_offer_id,
                        normalized_order_type,
                        amount_cents,
                        currency,
                        stripe_subscription_id,
                        stripe_customer_id,
                        provider,
                        provider_checkout_id,
                        provider_payment_reference,
                        provider_subscription_id,
                        provider_customer_id,
                        provider_environment,
                        product_key,
                        provider_mapping_id,
                        purchase_context_id,
                        _generic_metadata(metadata),
                    ),
                )
            row = await cur.fetchone()
        return dict(row)

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        row = await _execute(active_conn)
        await active_conn.commit()
        return row


async def create_bundle_order_with_snapshot(
    *,
    user_id: str | UUID,
    bundle_id: str | UUID,
    amount_cents: int,
    currency: str,
    snapshot_courses: Sequence[Mapping[str, Any]],
    metadata: dict[str, Any] | None = None,
    stripe_customer_id: str | None = None,
) -> dict[str, Any]:
    snapshot_rows = [
        (bundle_id, row["course_id"], int(row["position"])) for row in snapshot_courses
    ]
    if not snapshot_rows:
        raise ValueError("bundle orders require a non-empty course snapshot")

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    INSERT INTO app.orders (
                        user_id,
                        course_id,
                        bundle_id,
                        special_offer_id,
                        order_type,
                        amount_cents,
                        currency,
                        status,
                        stripe_checkout_id,
                        stripe_payment_intent,
                        stripe_subscription_id,
                        stripe_customer_id,
                        metadata
                    )
                    VALUES (%s, NULL, %s, NULL, 'bundle', %s, %s, 'pending', NULL, NULL, NULL, %s, %s)
                    RETURNING id,
                              user_id,
                              course_id,
                              bundle_id,
                              special_offer_id,
                              order_type,
                              amount_cents,
                              currency,
                              status,
                              stripe_checkout_id,
                              stripe_payment_intent,
                              stripe_subscription_id,
                              stripe_customer_id,
                              metadata,
                              created_at,
                              updated_at
                    """,
                    (
                        user_id,
                        bundle_id,
                        amount_cents,
                        currency,
                        stripe_customer_id,
                        _generic_metadata(metadata),
                    ),
                )
                order = await cur.fetchone()
                if order is None:
                    raise RuntimeError("bundle order insert returned no row")

                await cur.executemany(
                    """
                    INSERT INTO app.bundle_order_courses (
                        order_id,
                        bundle_id,
                        course_id,
                        position
                    )
                    VALUES (%s, %s, %s, %s)
                    """,
                    [
                        (order["id"], row_bundle_id, course_id, position)
                        for row_bundle_id, course_id, position in snapshot_rows
                    ],
                )
            await conn.commit()
            return dict(order)
        except Exception:
            await conn.rollback()
            raise


async def create_special_offer_order_with_snapshot(
    *,
    user_id: str | UUID,
    special_offer_id: str | UUID,
    teacher_id: str | UUID,
    amount_cents: int,
    currency: str,
    special_offer_state_hash: str,
    snapshot_signature: str,
    snapshot_courses: Sequence[Mapping[str, Any]],
    metadata: dict[str, Any] | None = None,
    stripe_customer_id: str | None = None,
) -> dict[str, Any]:
    snapshot_rows = []
    for row in snapshot_courses:
        course_title = str(row.get("course_title") or "").strip()
        if not course_title:
            raise ValueError("special_offer orders require course_title snapshots")
        snapshot_rows.append(
            (
                special_offer_id,
                row["course_id"],
                teacher_id,
                course_title,
                int(row["position"]),
                special_offer_state_hash,
                snapshot_signature,
            )
        )
    if not snapshot_rows:
        raise ValueError("special_offer orders require a non-empty course snapshot")

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    INSERT INTO app.orders (
                        user_id,
                        course_id,
                        bundle_id,
                        special_offer_id,
                        order_type,
                        amount_cents,
                        currency,
                        status,
                        stripe_checkout_id,
                        stripe_payment_intent,
                        stripe_subscription_id,
                        stripe_customer_id,
                        metadata
                    )
                    VALUES (%s, NULL, NULL, %s, 'special_offer', %s, %s, 'pending', NULL, NULL, NULL, %s, %s)
                    RETURNING id,
                              user_id,
                              course_id,
                              bundle_id,
                              special_offer_id,
                              order_type,
                              amount_cents,
                              currency,
                              status,
                              stripe_checkout_id,
                              stripe_payment_intent,
                              stripe_subscription_id,
                              stripe_customer_id,
                              metadata,
                              created_at,
                              updated_at
                    """,
                    (
                        user_id,
                        special_offer_id,
                        amount_cents,
                        currency,
                        stripe_customer_id,
                        _generic_metadata(metadata),
                    ),
                )
                order = await cur.fetchone()
                if order is None:
                    raise RuntimeError("special_offer order insert returned no row")

                await cur.executemany(
                    """
                    INSERT INTO app.special_offer_order_courses (
                        order_id,
                        special_offer_id,
                        course_id,
                        teacher_id,
                        course_title,
                        position,
                        special_offer_state_hash,
                        snapshot_signature
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            order["id"],
                            row_special_offer_id,
                            course_id,
                            row_teacher_id,
                            course_title,
                            position,
                            row_state_hash,
                            row_snapshot_signature,
                        )
                        for (
                            row_special_offer_id,
                            course_id,
                            row_teacher_id,
                            course_title,
                            position,
                            row_state_hash,
                            row_snapshot_signature,
                        ) in snapshot_rows
                    ],
                )
            await conn.commit()
            return dict(order)
        except Exception:
            await conn.rollback()
            raise


async def get_order(
    order_id: str | UUID,
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                {_ORDER_SELECT}
                 WHERE id = %s
                 LIMIT 1
                """,
                (order_id,),
            )
            row = await cur.fetchone()
            return dict(row) if row else None

    async with get_conn() as cur:
        await cur.execute(
            f"""
            {_ORDER_SELECT}
             WHERE id = %s
             LIMIT 1
            """,
            (order_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_education_order_for_update(order_id,*,conn):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('SELECT * FROM app.orders WHERE id=%s FOR UPDATE',(order_id,))
        row=await cur.fetchone()
        return dict(row) if row else None


async def get_order_for_update(
    order_id: str | UUID,
    *,
    conn: Any,
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            f"""
            {_ORDER_SELECT}
             WHERE id = %s
             FOR UPDATE
            """,
            (order_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def list_bundle_order_courses(order_id: str | UUID) -> list[dict[str, Any]]:
    async with get_conn() as cur:
        await cur.execute(
            """
            SELECT id,
                   order_id,
                   bundle_id,
                   course_id,
                   position,
                   created_at
              FROM app.bundle_order_courses
             WHERE order_id = %s
             ORDER BY position
            """,
            (order_id,),
        )
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_special_offer_order_courses(
    order_id: str | UUID,
    *,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    query = """
        SELECT id,
               order_id,
               special_offer_id,
               course_id,
               teacher_id,
               course_title,
               position,
               special_offer_state_hash,
               snapshot_signature,
               created_at
          FROM app.special_offer_order_courses
         WHERE order_id = %s
         ORDER BY position
    """

    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (order_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    async with get_conn() as cur:
        await cur.execute(
            query,
            (order_id,),
        )
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_user_order(
    order_id: str | UUID,
    user_id: str | UUID,
) -> dict[str, Any] | None:
    async with get_conn() as cur:
        await cur.execute(
            f"""
            {_ORDER_SELECT}
             WHERE id = %s AND user_id = %s
             LIMIT 1
            """,
            (order_id, user_id),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def list_user_orders(
    user_id: str | UUID,
    *,
    status: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    clauses = ["user_id = %s"]
    params: list[Any] = [user_id]
    if status:
        clauses.append("status = %s")
        params.append(status.lower())
    if limit <= 0 or limit > 200:
        limit = 50
    query = f"""
        {_ORDER_SELECT}
         WHERE {' AND '.join(clauses)}
         ORDER BY created_at DESC
         LIMIT %s
    """
    params.append(limit)
    async with get_conn() as cur:
        await cur.execute(query, params)
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_latest_order_for_course(
    user_id: str | UUID,
    course_id: str | UUID,
) -> dict[str, Any] | None:
    async with get_conn() as cur:
        await cur.execute(
            f"""
            {_ORDER_SELECT}
             WHERE user_id = %s AND course_id = %s
             ORDER BY created_at DESC
             LIMIT 1
            """,
            (user_id, course_id),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def list_paid_bundle_orders(
    user_id: str | UUID,
    bundle_id: str | UUID,
) -> list[dict[str, Any]]:
    """All paid versions, including legacy orders with a metadata-only bundle id."""
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                {_ORDER_SELECT}
                 WHERE user_id = %s
                   AND order_type = 'bundle'::app.order_type
                   AND status = 'paid'::app.order_status
                   AND (bundle_id = %s OR metadata ->> 'bundle_id' = %s)
                 ORDER BY updated_at DESC, id
                """,
                (str(user_id), str(bundle_id), str(bundle_id)),
            )
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_paid_bundle_order(
    user_id: str | UUID,
    bundle_id: str | UUID,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                {_ORDER_SELECT}
                 WHERE user_id = %s
                   AND order_type = 'bundle'::app.order_type
                   AND status = 'paid'::app.order_status
                   AND (bundle_id = %s OR metadata ->> 'bundle_id' = %s)
                 ORDER BY updated_at DESC
                 LIMIT 1
                """,
                (str(user_id), str(bundle_id), str(bundle_id)),
            )
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_order_by_checkout_id(
    checkout_id: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                {_ORDER_SELECT}
                 WHERE stripe_checkout_id = %s
                 ORDER BY updated_at DESC
                 LIMIT 1
                """,
                (checkout_id,),
            )
            row = await cur.fetchone()
        return dict(row) if row else None

    async with get_conn() as cur:
        await cur.execute(
            f"""
            {_ORDER_SELECT}
             WHERE stripe_checkout_id = %s
             ORDER BY updated_at DESC
             LIMIT 1
            """,
            (checkout_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_order_by_payment_intent(
    payment_intent: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = f"""
        {_ORDER_SELECT}
         WHERE stripe_payment_intent = %s
         ORDER BY updated_at DESC
         LIMIT 1
        """
    params = (payment_intent,)

    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row else None

    async with get_conn() as cur:
        await cur.execute(query, params)
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_order_by_subscription_id(subscription_id: str) -> dict[str, Any] | None:
    async with get_conn() as cur:
        await cur.execute(
            f"""
            {_ORDER_SELECT}
             WHERE stripe_subscription_id = %s
             ORDER BY updated_at DESC
             LIMIT 1
            """,
            (subscription_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def set_order_checkout_reference(
    *,
    order_id: str | UUID,
    checkout_id: str | None,
    payment_intent: str | None,
    subscription_id: str | None = None,
    customer_id: str | None = None,
    metadata_patch: dict[str, Any] | None = None,
    replace_payment_intent: bool = False,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    """Point the order at its provider references. Each reference keeps its
    old value when the new one is None, except that ``replace_payment_intent``
    writes the payment intent as given (also None): a checkout session that
    replaces a dead one must not leave the dead session's intent on the order,
    or a late ``payment_intent.canceled`` for it would resolve this order."""
    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.orders
                   SET stripe_checkout_id = COALESCE(%s, stripe_checkout_id),
                       stripe_payment_intent = CASE
                           WHEN %s::boolean THEN %s
                           ELSE COALESCE(%s, stripe_payment_intent)
                       END,
                       stripe_subscription_id = COALESCE(%s, stripe_subscription_id),
                       stripe_customer_id = COALESCE(%s, stripe_customer_id),
                       metadata = COALESCE(metadata, '{}'::jsonb) || %s,
                       updated_at = now()
                 WHERE id = %s
                 RETURNING id,
                               user_id,
                               course_id,
                               bundle_id,
                               special_offer_id,
                               order_type,
                           amount_cents,
                           currency,
                           status,
                           stripe_checkout_id,
                           stripe_payment_intent,
                           stripe_subscription_id,
                           stripe_customer_id,
                           metadata,
                           created_at,
                           updated_at
                """,
                (
                    checkout_id,
                    bool(replace_payment_intent),
                    payment_intent,
                    payment_intent,
                    subscription_id,
                    customer_id,
                    _generic_metadata(metadata_patch),
                    order_id,
                ),
            )
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        row = await _execute(conn)
        await conn.commit()
        return row


COURSE_CHECKOUT_SESSION_FAILED_KEY = "checkout_session_failed"


async def record_checkout_session_failure(
    *,
    order_id: str | UUID,
    stripe_checkout_id: str,
    event_type: str,
    stripe_event_id: str | None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    stamp = Jsonb(
        {
            COURSE_CHECKOUT_SESSION_FAILED_KEY: {
                "version": 1,
                "source": "stripe_webhook",
                "session_id": stripe_checkout_id,
                "event_type": event_type,
                "event_id": stripe_event_id,
                "observed_at": datetime.now(timezone.utc).isoformat(),
            }
        }
    )

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                UPDATE app.orders
                   SET metadata = COALESCE(metadata, '{{}}'::jsonb) || %s,
                       updated_at = now()
                 WHERE id = %s
                   AND (
                        course_id IS NOT NULL
                        OR (order_type = 'bundle'::app.order_type AND bundle_id IS NOT NULL)
                   )
                   AND status = 'pending'::app.order_status
                   AND stripe_checkout_id = %s
                 RETURNING {_ORDER_SELECT.split("SELECT", 1)[1].split("FROM", 1)[0]}
                """,
                (stamp, order_id, stripe_checkout_id),
            )
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        row = await _execute(conn)
        await conn.commit()
        return row


def course_checkout_session_failed(order: Mapping[str, Any], session_id: str) -> bool:
    """True when Stripe's own `async_payment_failed` for this session is on the order."""
    metadata = order.get("metadata")
    record = (
        metadata.get(COURSE_CHECKOUT_SESSION_FAILED_KEY)
        if isinstance(metadata, Mapping)
        else None
    )
    return isinstance(record, Mapping) and str(record.get("session_id") or "") == session_id


async def mark_membership_order_canceled(
    order_id: str | UUID,
    *,
    checkout_id: str | None = None,
    subscription_id: str | None = None,
    customer_id: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.orders
                   SET status = 'canceled',
                       stripe_checkout_id = COALESCE(%s, stripe_checkout_id),
                       stripe_subscription_id = COALESCE(%s, stripe_subscription_id),
                       stripe_customer_id = COALESCE(%s, stripe_customer_id),
                       updated_at = now()
                 WHERE id = %s
                   AND order_type = 'subscription'::app.order_type
                   AND course_id IS NULL
                   AND bundle_id IS NULL
                   AND status <> 'paid'::app.order_status
                 RETURNING id,
                               user_id,
                               course_id,
                               bundle_id,
                               special_offer_id,
                               order_type,
                           amount_cents,
                           currency,
                           status,
                           stripe_checkout_id,
                           stripe_payment_intent,
                           stripe_subscription_id,
                           stripe_customer_id,
                           metadata,
                           created_at,
                           updated_at
                """,
                (checkout_id, subscription_id, customer_id, order_id),
            )
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        row = await _execute(conn)
        await conn.commit()
        return row


async def mark_order_refunded(
    order_id: str | UUID,
    *,
    payment_intent: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                WITH existing AS (
                    SELECT status
                      FROM app.orders
                     WHERE id = %s
                     FOR UPDATE
                ),
                updated AS (
                    UPDATE app.orders
                       SET status = 'refunded',
                           stripe_payment_intent = COALESCE(%s, stripe_payment_intent),
                           updated_at = now()
                     WHERE id = %s
                 RETURNING id,
                               user_id,
                               course_id,
                               bundle_id,
                               special_offer_id,
                               order_type,
                           amount_cents,
                           currency,
                           status,
                           stripe_checkout_id,
                           stripe_payment_intent,
                           stripe_subscription_id,
                           stripe_customer_id,
                           metadata,
                           created_at,
                           updated_at
                )
                SELECT updated.*,
                       existing.status AS previous_status
                  FROM updated
             LEFT JOIN existing ON true
                """,
                (order_id, payment_intent, order_id),
            )
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        row = await _execute(active_conn)
        await active_conn.commit()
        return row


def validate_special_offer_fulfillment(
    document: Any, *, order: Mapping[str, Any]
) -> dict[str, Any]:
    """Validate the exact order-owned delivery receipt, never infer delivery."""
    from datetime import timedelta

    composition = (order.get("metadata") or {}).get(SPECIAL_OFFER_COMPOSITION_KEY)
    composition = validate_special_offer_composition(composition)
    fields = {
        "format_version",
        "revision",
        "order_id",
        "buyer_user_id",
        "composition_digest",
        "status",
        "payment_id",
        "payment_reference",
        "pending_since",
        "blocked_at",
        "reason_code",
        "conflict_provenance",
        "membership_delivered",
        "membership_id",
        "membership_start",
        "membership_end",
        "courses_complete",
        "fulfilled_at",
    }
    if not isinstance(document, dict) or set(document) != fields:
        raise ValueError("Invalid Special Offer fulfillment document")
    d = document
    blocked_at = d["blocked_at"]
    fulfilled_at = d["fulfilled_at"]
    if (
        type(d["format_version"]) is not int
        or d["format_version"] not in {1, 2}
        or type(d["revision"]) is not int
        or d["revision"] < 1
        or d["order_id"] != str(order["id"])
        or d["buyer_user_id"] != str(order["user_id"])
        or d["composition_digest"] != composition["composition_digest"]
        or d["status"] not in {"pending", "blocked", "fulfilled"}
        or type(d["membership_delivered"]) is not bool
        or type(d["courses_complete"]) is not bool
    ):
        raise ValueError("Contradictory Special Offer fulfillment identity")
    if d["format_version"] == 2 and d["status"] != "fulfilled":
        raise ValueError("Rechecked receipt must record completed delivery")
    UUID(d["payment_id"])
    if not isinstance(d["payment_reference"], str) or not d["payment_reference"]:
        raise ValueError("Missing fulfillment payment reference")
    for name in (
        "pending_since",
        "blocked_at",
        "membership_start",
        "membership_end",
        "fulfilled_at",
    ):
        if d[name] is not None and datetime.fromisoformat(d[name]).tzinfo is None:
            raise ValueError("Invalid fulfillment timestamp")
    if not d["pending_since"]:
        raise ValueError("Missing payment boundary")
    if d["status"] == "fulfilled":
        if not d["courses_complete"] or not d["fulfilled_at"]:
            raise ValueError("Incomplete fulfilled receipt")
        if d["format_version"] == 1 and (
            d["blocked_at"] is not None
            or d["reason_code"] is not None
            or d["conflict_provenance"] is not None
        ):
            raise ValueError("Contradictory fulfilled receipt")
        if d["membership_delivered"] != composition["membership_grant"]:
            raise ValueError("Membership delivery contradicts composition")
    elif (
        d["courses_complete"]
        or d["membership_delivered"]
        or d["fulfilled_at"] is not None
    ):
        raise ValueError("Undelivered receipt contains delivery")
    if d["status"] == "blocked" or d["format_version"] == 2:
        if (
            not d["blocked_at"]
            or not isinstance(d["reason_code"], str)
            or not d["reason_code"]
            or not isinstance(d["conflict_provenance"], dict)
            or not d["conflict_provenance"]
        ):
            raise ValueError("Blocked receipt lacks conflict evidence")
        validate_special_offer_conflict_provenance(d["conflict_provenance"], order=order)
        if d["conflict_provenance"]["observed_at"] != d["blocked_at"]:
            raise ValueError("Conflict observation differs from first block")
    elif (
        d["blocked_at"] is not None
        or d["reason_code"] is not None
        or d["conflict_provenance"] is not None
    ):
        raise ValueError("Unexpected conflict evidence")
    if d["membership_delivered"]:
        UUID(d["membership_id"])
        start, end = (
            datetime.fromisoformat(d["membership_start"]),
            datetime.fromisoformat(d["membership_end"]),
        )
        if end - start != timedelta(days=30) or start < datetime.fromisoformat(
            d["pending_since"]
        ):
            raise ValueError("Invalid purchased membership period")
        if d["format_version"] == 2 and (
            d["revision"] < 3
            or start < datetime.fromisoformat(blocked_at)
            or start != datetime.fromisoformat(fulfilled_at)
        ):
            raise ValueError("Invalid explicit recheck delivery boundary")
    elif any(
        d[name] is not None
        for name in ("membership_id", "membership_start", "membership_end")
    ):
        raise ValueError("Undelivered membership contains period")
    return document


async def write_special_offer_fulfillment(
    order_id: str,
    *,
    document: dict[str, Any],
    expected_revision: int | None,
    expected_composition_digest: str,
    conn: Any,
) -> dict[str, Any]:
    """Caller-owned locked compare-and-set; terminal receipts cannot be rewritten."""
    order = await get_order_for_update(order_id, conn=conn)
    if order is None or order["status"] != "paid":
        raise ValueError("Fulfillment requires exact paid order")
    metadata = order.get("metadata") or {}
    composition = metadata.get(SPECIAL_OFFER_COMPOSITION_KEY)
    composition = validate_special_offer_composition(composition)
    if composition["composition_digest"] != expected_composition_digest:
        raise ValueError("Fulfillment composition changed")
    validate_special_offer_fulfillment(document, order=order)
    if "special_offer_fulfillment" in metadata:
        previous = metadata["special_offer_fulfillment"]
        previous = validate_special_offer_fulfillment(previous, order=order)
        if previous["revision"] != expected_revision:
            raise ValueError("Fulfillment revision changed")
        if previous["status"] in {"blocked", "fulfilled"}:
            if previous != document:
                raise ValueError("Terminal fulfillment cannot be rewritten by replay")
            return dict(order)
        if document == previous:
            return dict(order)
        if document["format_version"] != previous["format_version"]:
            raise ValueError("Replay cannot introduce recheck authority")
        if document["revision"] != previous["revision"] + 1:
            raise ValueError("Invalid fulfillment revision")
        for key in (
            "payment_id",
            "payment_reference",
            "pending_since",
            "order_id",
            "buyer_user_id",
            "composition_digest",
        ):
            if document[key] != previous[key]:
                raise ValueError("Fulfillment economic identity is immutable")
    elif (
        expected_revision is not None
        or document["revision"] != 1
        or document["status"] != "pending"
    ):
        raise ValueError("Fulfillment must start pending")
    async with conn.cursor() as cur:
        await cur.execute(
            "UPDATE app.orders SET metadata = metadata || %s, updated_at = now() WHERE id = %s",
            (Jsonb({"special_offer_fulfillment": document}), order_id),
        )
    return {**order, "metadata": {**metadata, "special_offer_fulfillment": document}}


async def get_fixed_special_offer_order_for_update(
    order_id: str, *, conn: Any
) -> dict[str, Any] | None:
    """Include provider aliases for strict new-generation correlation only."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT * FROM app.orders WHERE id=%s FOR UPDATE", (order_id,)
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def write_rechecked_special_offer_fulfillment(
    order_id: str, *, document: dict[str, Any], expected_revision: int, conn: Any
) -> None:
    """Explicit resolver boundary; replay's terminal writer remains unchanged."""
    order = await get_fixed_special_offer_order_for_update(order_id, conn=conn)
    if order is None or order["status"] != "paid":
        raise ValueError("Recheck requires an exact paid order")
    previous = (order.get("metadata") or {}).get("special_offer_fulfillment")
    previous = validate_special_offer_fulfillment(previous, order=order)
    validate_special_offer_fulfillment(document, order=order)
    if (previous["status"] != "blocked" or previous["revision"] != expected_revision
            or document["format_version"] != 2 or document["status"] != "fulfilled"
            or document["revision"] != expected_revision + 1):
        raise ValueError("Recheck revision or transition differs")
    for key in (
        "payment_id", "payment_reference", "pending_since", "order_id",
        "buyer_user_id", "composition_digest", "blocked_at", "reason_code",
        "conflict_provenance",
    ):
        if document[key] != previous[key]:
            raise ValueError("Recheck cannot rewrite economic or conflict evidence")
    await conn.execute(
        "UPDATE app.orders SET metadata=metadata || %s, updated_at=now() WHERE id=%s",
        (Jsonb({"special_offer_fulfillment": document}), order_id),
    )


async def merge_order_metadata(
    order_id: str | UUID,
    patch: Mapping[str, Any],
    *,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    """Shallow jsonb merge into `metadata`. A top-level key in `patch` replaces
    the stored key wholesale — callers that keep a namespaced record (such as
    `meta_capi`) pass the whole record, never a fragment."""
    if not patch:
        return await get_order(order_id, conn=conn)

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.orders
                   SET metadata = COALESCE(metadata, '{}'::jsonb) || %s,
                       updated_at = now()
                 WHERE id = %s
                 RETURNING id, user_id, order_type, amount_cents, currency, status,
                           metadata, created_at, updated_at
                """,
                (_generic_metadata(dict(patch)), order_id),
            )
            row = await cur.fetchone()
            return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as connection:
        result = await _execute(connection)
        await connection.commit()
        return result


async def list_paid_orders_with_pending_meta_capi(
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    async with get_conn() as cur:
        await cur.execute(
            """
            SELECT id, user_id, order_type, amount_cents, currency, status,
                   metadata, created_at, updated_at
              FROM app.orders
             WHERE status = 'paid'
               AND COALESCE(metadata, '{}'::jsonb) -> 'meta_capi' ->> 'status'
                   IN ('pending', 'failed', 'sending')
             ORDER BY updated_at ASC, id ASC
             LIMIT %s
            """,
            (max(1, min(int(limit), 500)),),
        )
        rows = await cur.fetchall()
        return [dict(row) for row in rows]


async def merge_order_metadata_if_status(
    order_id: str | UUID,
    patch: Mapping[str, Any],
    *,
    allowed_statuses: Sequence[str],
    conn: Any | None = None,
) -> dict[str, Any] | None:
    """`merge_order_metadata`, but only while `metadata.meta_capi.status` is
    one of `allowed_statuses` — the compare-and-set the Conversions API
    sender uses to claim a record. None means someone else got there first
    (or the record is terminal), and the caller must not send."""
    if not patch or not allowed_statuses:
        return None

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.orders
                   SET metadata = COALESCE(metadata, '{}'::jsonb) || %s,
                       updated_at = now()
                 WHERE id = %s
                   AND COALESCE(metadata, '{}'::jsonb) -> 'meta_capi' ->> 'status' = ANY(%s)
                 RETURNING id, user_id, order_type, amount_cents, currency, status,
                           metadata, created_at, updated_at
                """,
                (_generic_metadata(dict(patch)), order_id, list(allowed_statuses)),
            )
            row = await cur.fetchone()
            return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as connection:
        result = await _execute(connection)
        await connection.commit()
        return result


async def list_orders_with_stale_meta_capi(
    *,
    older_than: datetime,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Unsent Conversions API records captured before `older_than`, whatever
    the order's status — abandoned and refunded checkouts included. The
    sweep nulls their keys; Meta would not accept them anyway."""
    async with get_conn() as cur:
        await cur.execute(
            """
            SELECT id, user_id, order_type, amount_cents, currency, status,
                   metadata, created_at, updated_at
              FROM app.orders
             WHERE COALESCE(metadata, '{}'::jsonb) -> 'meta_capi' ->> 'status'
                   IN ('pending', 'failed', 'sending')
               AND COALESCE(
                       (COALESCE(metadata, '{}'::jsonb) -> 'meta_capi' ->> 'captured_at')::timestamptz,
                       created_at
                   ) < %s
             ORDER BY created_at ASC, id ASC
             LIMIT %s
            """,
            (older_than, max(1, min(int(limit), 1000))),
        )
        rows = await cur.fetchall()
        return [dict(row) for row in rows]


async def list_orders_with_unsent_meta_capi_for_user(
    user_id: str | UUID,
    *,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """The learner's own orders whose Conversions API record has not been
    sent — what a withdrawn consent must silence."""
    async with get_conn() as cur:
        await cur.execute(
            """
            SELECT id, user_id, order_type, amount_cents, currency, status,
                   metadata, created_at, updated_at
              FROM app.orders
             WHERE user_id = %s
               AND COALESCE(metadata, '{}'::jsonb) -> 'meta_capi' ->> 'status'
                   IN ('pending', 'failed', 'sending')
             ORDER BY created_at ASC, id ASC
             LIMIT %s
            """,
            (user_id, max(1, min(int(limit), 1000))),
        )
        rows = await cur.fetchall()
        return [dict(row) for row in rows]
