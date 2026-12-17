from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


from app.services.onboarding_checkout_residue_classifier import (
    CLASSIFICATION_CATEGORIES,
    classify_onboarding_checkout_residue,
)


UID = "11111111-1111-4111-8111-111111111111"
EMAIL = "learner@example.test"


def _snapshot(**overrides):
    payload = {
        "auth_user": {"id": UID, "email": EMAIL},
        "auth_subject": {
            "user_id": UID,
            "email": EMAIL,
            "onboarding_state": "incomplete",
            "deletion_state": "active",
        },
        "profile": None,
        "memberships": [],
        "orders": [],
        "payments": [],
        "billing_logs": [],
        "stripe_customers": [],
        "checkout_attempts": [],
        "media": {
            "profile_media_placement_count": 0,
            "media_upload_session_count": 0,
            "course_enrollment_count": 0,
        },
        "provider_available": True,
    }
    payload.update(overrides)
    return payload


def _order(**overrides):
    payload = {
        "id": "order_1",
        "user_id": UID,
        "order_type": "subscription",
        "status": "pending",
        "stripe_checkout_id": None,
        "stripe_payment_intent": None,
        "stripe_subscription_id": None,
        "stripe_customer_id": "cus_1",
    }
    payload.update(overrides)
    return payload


def _attempt(**overrides):
    payload = {
        "id": "attempt_1",
        "user_id": UID,
        "email": EMAIL,
        "order_id": "order_1",
        "state": "open",
        "stripe_checkout_id": "cs_1",
        "stripe_customer_id": "cus_1",
    }
    payload.update(overrides)
    return payload


def _classify(snapshot):
    return classify_onboarding_checkout_residue(
        snapshot,
        expected_uid=UID,
        expected_email=EMAIL,
    )


def test_all_required_categories_are_declared() -> None:
    assert set(CLASSIFICATION_CATEGORIES) == {
        "no_residue",
        "pending_order_without_session",
        "pending_open_checkout",
        "pending_expired_checkout",
        "duplicate_pending_orders",
        "completed_provider_unsettled_local",
        "paid_or_refunded_retention_required",
        "customer_mapping_only",
        "owner_or_customer_mismatch",
        "provider_unavailable",
        "operator_review_required",
    }


def test_no_residue_for_matching_incomplete_identity_without_commerce() -> None:
    result = _classify(_snapshot())

    assert result.category == "no_residue"
    assert result.stop_reasons == ()
    assert result.can_backfill_checkout_attempt is False
    assert result.read_only is True


def test_uid_email_mismatch_stops_before_classification_cleanup() -> None:
    result = _classify(
        _snapshot(auth_subject={"user_id": UID, "email": "other@example.com"})
    )

    assert result.category == "owner_or_customer_mismatch"
    assert "uid_email_mismatch:auth_subject" in result.stop_reasons
    assert result.can_backfill_checkout_attempt is False


def test_pending_order_without_session_is_recoverable_but_not_backfillable_yet() -> (
    None
):
    result = _classify(_snapshot(orders=[_order(stripe_customer_id=None)]))

    assert result.category == "pending_order_without_session"
    assert result.stop_reasons == ()
    assert result.can_backfill_checkout_attempt is False
    assert result.backfill_reason == "pending_order_has_no_local_checkout_session"


def test_single_pending_order_with_session_is_backfill_candidate() -> None:
    result = _classify(
        _snapshot(
            orders=[_order(stripe_checkout_id="cs_1")],
            stripe_customers=[{"user_id": UID, "customer_id": "cus_1"}],
        )
    )

    assert result.category == "pending_open_checkout"
    assert result.stop_reasons == ()
    assert result.can_backfill_checkout_attempt is True
    assert result.backfill_reason == "single_pending_order_with_local_checkout_session"
    assert any(
        "phase5b_create_checkout_attempt_for_order:order_1" == step
        for step in result.future_mutation_plan
    )


def test_existing_open_attempt_is_not_backfilled_again() -> None:
    result = _classify(
        _snapshot(
            orders=[_order(stripe_checkout_id="cs_1")],
            stripe_customers=[{"user_id": UID, "customer_id": "cus_1"}],
            checkout_attempts=[_attempt()],
        )
    )

    assert result.category == "pending_open_checkout"
    assert result.stop_reasons == ()
    assert result.can_backfill_checkout_attempt is False
    assert result.backfill_reason == "checkout_attempt_already_exists"


def test_pending_expired_checkout_is_classified_without_cleanup_command() -> None:
    result = _classify(
        _snapshot(
            orders=[_order(stripe_checkout_id="cs_1", status="canceled")],
            stripe_customers=[{"user_id": UID, "customer_id": "cus_1"}],
            checkout_attempts=[_attempt(state="expired")],
        )
    )

    assert result.category == "pending_expired_checkout"
    assert result.stop_reasons == ()
    assert result.can_backfill_checkout_attempt is False


def test_duplicate_pending_orders_stop_automatic_backfill() -> None:
    result = _classify(
        _snapshot(
            orders=[
                _order(id="order_1", stripe_checkout_id="cs_1"),
                _order(id="order_2", stripe_checkout_id="cs_2"),
            ],
            stripe_customers=[{"user_id": UID, "customer_id": "cus_1"}],
        )
    )

    assert result.category == "duplicate_pending_orders"
    assert result.stop_reasons == ("duplicate_pending_subscription_orders",)
    assert result.can_backfill_checkout_attempt is False


def test_completed_provider_unsettled_local_requires_operator_stop() -> None:
    result = _classify(
        _snapshot(
            orders=[_order(stripe_subscription_id="sub_1")],
            stripe_customers=[{"user_id": UID, "customer_id": "cus_1"}],
        )
    )

    assert result.category == "completed_provider_unsettled_local"
    assert result.stop_reasons == (
        "provider_subscription_reference_without_local_settlement",
    )
    assert result.can_backfill_checkout_attempt is False


def test_paid_refunded_or_disputed_evidence_is_retention_required_not_cleanup_safe() -> (
    None
):
    result = _classify(
        _snapshot(
            orders=[_order(status="disputed")],
            payments=[
                {
                    "id": "payment_1",
                    "order_id": "order_1",
                    "order_user_id": UID,
                    "status": "chargeback",
                }
            ],
        )
    )

    assert result.category == "paid_or_refunded_retention_required"
    assert "paid_refunded_or_disputed_order_present" in result.stop_reasons
    assert "paid_refunded_or_disputed_payment_present" in result.stop_reasons


def test_customer_mapping_only_is_distinct_from_purge_eligibility() -> None:
    result = _classify(
        _snapshot(stripe_customers=[{"user_id": UID, "customer_id": "cus_1"}])
    )

    assert result.category == "customer_mapping_only"
    assert result.stop_reasons == ()
    assert result.can_backfill_checkout_attempt is False


def test_customer_mismatch_stops_backfill() -> None:
    result = _classify(
        _snapshot(
            orders=[_order(stripe_checkout_id="cs_1", stripe_customer_id="cus_order")],
            stripe_customers=[{"user_id": UID, "customer_id": "cus_mapping"}],
        )
    )

    assert result.category == "owner_or_customer_mismatch"
    assert "customer_mismatch:multiple_customer_ids" in result.stop_reasons
    assert "customer_mismatch:order_vs_mapping" in result.stop_reasons


def test_provider_unavailable_is_stop_when_local_provider_refs_require_proof() -> None:
    result = _classify(
        _snapshot(
            orders=[_order(stripe_checkout_id="cs_1")],
            stripe_customers=[{"user_id": UID, "customer_id": "cus_1"}],
            provider_available=False,
        )
    )

    assert result.category == "provider_unavailable"
    assert result.stop_reasons == ("provider_unavailable",)
    assert result.can_backfill_checkout_attempt is False


def test_operator_review_attempt_stops_recovery_and_backfill() -> None:
    result = _classify(_snapshot(checkout_attempts=[_attempt(state="operator_review")]))

    assert result.category == "operator_review_required"
    assert result.stop_reasons == ("checkout_attempt_state:operator_review",)
    assert result.can_backfill_checkout_attempt is False


def _require_read_only(source: str) -> None:
    for token in ("insert into", "update app.", "delete from", "stripe."):
        assert token not in source.lower()


def test_repository_and_classifier_are_read_only_static_guardrails() -> None:
    app = Path(__file__).resolve().parents[1] / "app"
    repository = (app / "repositories/onboarding_checkout_residue.py").read_text(
        encoding="utf-8"
    )
    assert "SET LOCAL TRANSACTION READ ONLY" in repository
    _require_read_only(repository)
    _require_read_only(
        (app / "services/onboarding_checkout_residue_classifier.py").read_text(
            encoding="utf-8"
        )
    )


def test_local_cli_remains_read_only() -> None:
    root = Path(__file__).resolve().parents[1]
    path = root / "scripts/review_checkout.py"
    source = path.read_text(encoding="utf-8")
    assert "classify_onboarding_checkout_residue" in source
    _require_read_only(source)
    result = subprocess.run(
        [sys.executable, "-B", "-m", "scripts.review_checkout"],
        input=json.dumps(
            {
                "snapshot": {},
                "expected_uid": "reviewer",
                "expected_email": "reviewer@example.invalid",
            }
        ),
        cwd=root,
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    )
    expected = classify_onboarding_checkout_residue(
        {}, expected_uid="reviewer", expected_email="reviewer@example.invalid"
    )
    assert json.loads(result.stdout) == {
        "category": expected.category,
        "can_backfill_checkout_attempt": expected.can_backfill_checkout_attempt,
    }
