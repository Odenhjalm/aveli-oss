from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.services import onboarding_checkout_attempt_backfill as backfill


pytestmark = pytest.mark.anyio("asyncio")

UID = "11111111-1111-4111-8111-111111111111"
EMAIL = "learner@example.test"


def _snapshot(**overrides: Any) -> dict[str, Any]:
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


def _order(**overrides: Any) -> dict[str, Any]:
    payload = {
        "id": "order_1",
        "user_id": UID,
        "order_type": "subscription",
        "status": "pending",
        "amount_cents": 9900,
        "currency": "sek",
        "stripe_checkout_id": "cs_open_1",
        "stripe_payment_intent": None,
        "stripe_subscription_id": None,
        "stripe_customer_id": "cus_1",
        "metadata": {
            "interval": "month",
            "product_key": "ordinary_membership",
            "runtime_channel": "ordinary_self_signup",
        },
    }
    payload.update(overrides)
    return payload


def _attempt(**overrides: Any) -> dict[str, Any]:
    payload = {
        "id": "attempt_1",
        "user_id": UID,
        "email": EMAIL,
        "order_id": "order_1",
        "state": "open",
        "stripe_checkout_id": "cs_open_1",
        "stripe_customer_id": "cus_1",
    }
    payload.update(overrides)
    return payload


def _eligible_snapshot() -> dict[str, Any]:
    return _snapshot(
        orders=[_order()],
        stripe_customers=[{"user_id": UID, "customer_id": "cus_1"}],
        billing_logs=[
            {
                "user_id": UID,
                "related_order_id": "order_1",
                "step": "create_subscription_session",
                "info": {
                    "order_id": "order_1",
                    "session_id": "cs_open_1",
                    "interval": "month",
                },
            }
        ],
    )


async def _snapshot_reader(payload: dict[str, Any]) -> dict[str, Any]:
    return payload


class _Verifier:
    def __init__(self, result: backfill.ProviderCheckoutVerification) -> None:
        self.result = result
        self.calls: list[dict[str, str]] = []

    async def verify(self, **kwargs: str) -> backfill.ProviderCheckoutVerification:
        self.calls.append(dict(kwargs))
        return self.result


def _provider_passed(**overrides: Any) -> backfill.ProviderCheckoutVerification:
    payload = {
        "session_id": "cs_open_1",
        "customer_id": "cus_1",
        "provider_status": "open",
        "payment_status": "unpaid",
        "subscription_id": None,
        "expires_at": datetime.now(UTC) + timedelta(hours=1),
        "provider_created_at": datetime.now(UTC) - timedelta(minutes=5),
    }
    payload.update(overrides)
    return backfill.ProviderCheckoutVerification.passed(**payload)


async def test_dry_run_eligible_single_pending_open_checkout() -> None:
    report = await backfill.dry_run_checkout_attempt_backfill(
        uid=UID,
        email=EMAIL,
        snapshot_reader=lambda _: _snapshot_reader(_eligible_snapshot()),
    )

    assert report["mode"] == "dry_run"
    assert report["eligible"] is True
    assert report["classifier_category"] == "pending_open_checkout"
    assert report["can_backfill_checkout_attempt"] is True
    assert report["planned_mutations"] == [
        {
            "table": "app.checkout_attempts",
            "action": "insert",
            "order_id": "order_1",
            "stripe_checkout_id": "cs_open_1",
            "state": "open",
        }
    ]
    assert report["provider_verification"]["required"] is True
    assert report["provider_verification"]["status"] == "not_run"
    assert report["mutation_performed"] is False


async def test_execute_inserts_exactly_one_checkout_attempt() -> None:
    verifier = _Verifier(_provider_passed())
    inserted: list[backfill.BackfillCandidate] = []

    async def locked_executor(
        uid: str,
        email: str,
        candidate: backfill.BackfillCandidate,
        provider_verification: backfill.ProviderCheckoutVerification,
    ) -> dict[str, Any]:
        inserted.append(candidate)
        return {
            "mode": "execute",
            "subject": {"uid": uid, "email": email},
            "eligible": True,
            "mutation_performed": True,
            "inserted_checkout_attempt_id": "attempt_backfilled",
            "bound_order_id": candidate.order_id,
            "stripe_checkout_id": candidate.stripe_checkout_id,
            "post_verification": {"passed": True, "checks": []},
            "retained_evidence_unchanged": True,
            "provider_verification": provider_verification.to_safe_payload(),
        }

    report = await backfill.execute_checkout_attempt_backfill(
        uid=UID,
        email=EMAIL,
        provider_verifier=verifier,
        snapshot_reader=lambda _: _snapshot_reader(_eligible_snapshot()),
        locked_executor=locked_executor,
    )

    assert report["mutation_performed"] is True
    assert report["inserted_checkout_attempt_id"] == "attempt_backfilled"
    assert [candidate.order_id for candidate in inserted] == ["order_1"]
    assert verifier.calls[0]["session_id"] == "cs_open_1"


async def test_uid_email_mismatch_stops_before_backfill() -> None:
    report = await backfill.dry_run_checkout_attempt_backfill(
        uid=UID,
        email=EMAIL,
        snapshot_reader=lambda _: _snapshot_reader(
            _snapshot(auth_subject={"user_id": UID, "email": "other@example.com"})
        ),
    )

    assert report["eligible"] is False
    assert report["classifier_category"] == "owner_or_customer_mismatch"
    assert "uid_email_mismatch:auth_subject" in report["stop_reasons"]


async def test_duplicate_pending_orders_stop() -> None:
    snapshot = _eligible_snapshot()
    snapshot["orders"] = [
        _order(id="order_1", stripe_checkout_id="cs_open_1"),
        _order(id="order_2", stripe_checkout_id="cs_open_2"),
    ]

    report = await backfill.dry_run_checkout_attempt_backfill(
        uid=UID,
        email=EMAIL,
        snapshot_reader=lambda _: _snapshot_reader(snapshot),
    )

    assert report["eligible"] is False
    assert report["classifier_category"] == "duplicate_pending_orders"
    assert "duplicate_pending_subscription_orders" in report["stop_reasons"]


async def test_pending_order_without_session_is_noop() -> None:
    report = await backfill.dry_run_checkout_attempt_backfill(
        uid=UID,
        email=EMAIL,
        snapshot_reader=lambda _: _snapshot_reader(
            _snapshot(orders=[_order(stripe_checkout_id=None, stripe_customer_id=None)])
        ),
    )

    assert report["eligible"] is False
    assert report["classifier_category"] == "pending_order_without_session"
    assert report["planned_mutations"] == []


@pytest.mark.parametrize(
    "provider_result",
    [
        backfill.ProviderCheckoutVerification.failed(
            "provider_unavailable",
            session_id="cs_open_1",
        ),
        backfill.ProviderCheckoutVerification.failed(
            "provider_customer_mismatch",
            session_id="cs_open_1",
            customer_id="cus_other",
        ),
        backfill.ProviderCheckoutVerification.failed(
            "provider_session_expired",
            session_id="cs_open_1",
            customer_id="cus_1",
            provider_status="expired",
        ),
        backfill.ProviderCheckoutVerification.failed(
            "provider_session_canceled",
            session_id="cs_open_1",
            customer_id="cus_1",
            provider_status="canceled",
        ),
        backfill.ProviderCheckoutVerification.failed(
            "provider_completed",
            session_id="cs_open_1",
            customer_id="cus_1",
            provider_status="complete",
            payment_status="paid",
            subscription_id="sub_1",
        ),
    ],
)
async def test_provider_stop_conditions_block_execute(
    provider_result: backfill.ProviderCheckoutVerification,
) -> None:
    async def fail_locked_executor(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise AssertionError("provider STOP must block locked mutation")

    report = await backfill.execute_checkout_attempt_backfill(
        uid=UID,
        email=EMAIL,
        provider_verifier=_Verifier(provider_result),
        snapshot_reader=lambda _: _snapshot_reader(_eligible_snapshot()),
        locked_executor=fail_locked_executor,
    )

    assert report["eligible"] is False
    assert report["mutation_performed"] is False
    assert provider_result.reason in report["eligibility_reasons"]


async def test_existing_checkout_attempt_is_noop_already_backfilled() -> None:
    report = await backfill.dry_run_checkout_attempt_backfill(
        uid=UID,
        email=EMAIL,
        snapshot_reader=lambda _: _snapshot_reader(
            _snapshot(
                orders=[_order()],
                stripe_customers=[{"user_id": UID, "customer_id": "cus_1"}],
                checkout_attempts=[_attempt()],
            )
        ),
    )

    assert report["eligible"] is False
    assert report["classifier_category"] == "pending_open_checkout"
    assert report["classifier"]["backfill_reason"] == "checkout_attempt_already_exists"
    assert "classifier_can_backfill_false" in report["eligibility_reasons"]


async def test_uniqueness_conflict_reclassifies_as_already_backfilled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _run_locked_backfill(
        monkeypatch,
        insert_result=None,
        snapshots=[
            _eligible_snapshot(),
            _snapshot(
                orders=[_order()],
                stripe_customers=[{"user_id": UID, "customer_id": "cus_1"}],
                checkout_attempts=[_attempt()],
            ),
        ],
    )


async def test_retained_evidence_not_modified_post_verification() -> None:
    before = _eligible_snapshot()
    after = _eligible_snapshot()
    after["checkout_attempts"] = [_attempt()]
    inserted = {
        "id": "attempt_backfilled",
        "order_id": "order_1",
        "stripe_checkout_id": "cs_open_1",
        "state": "open",
    }

    result = backfill._verify_post_backfill(
        before=before,
        after=after,
        inserted=inserted,
        candidate=backfill.BackfillCandidate(
            order_id="order_1",
            stripe_checkout_id="cs_open_1",
            stripe_customer_id="cus_1",
            interval="month",
            product_key="ordinary_membership",
            runtime_channel="ordinary_self_signup",
            amount_cents=9900,
            currency="sek",
        ),
    )

    assert result["passed"] is True


async def test_post_verification_failure_marks_inserted_attempt_operator_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = await _run_locked_backfill(
        monkeypatch,
        insert_result={
            "id": "attempt_backfilled",
            "order_id": "order_1",
            "stripe_checkout_id": "cs_open_1",
            "state": "open",
        },
        snapshots=[
            _eligible_snapshot(),
            {
                **_eligible_snapshot(),
                "payments": [
                    {
                        "id": "payment_1",
                        "order_id": "order_1",
                        "order_user_id": UID,
                        "status": "pending",
                    }
                ],
                "checkout_attempts": [_attempt()],
            },
        ],
    )

    assert report["mutation_performed"] is True
    assert report["post_verification"]["passed"] is False
    assert report["post_verification"]["compensation"] == "operator_review"


async def test_json_report_shape() -> None:
    report = await backfill.dry_run_checkout_attempt_backfill(
        uid=UID,
        email=EMAIL,
        snapshot_reader=lambda _: _snapshot_reader(_eligible_snapshot()),
    )

    json.dumps(report, default=str)
    for key in (
        "mode",
        "subject",
        "classifier_category",
        "can_backfill_checkout_attempt",
        "stop_reasons",
        "eligible",
        "planned_mutations",
        "provider_verification",
        "tables_explicitly_not_mutated",
    ):
        assert key in report


async def _run_locked_backfill(
    monkeypatch: pytest.MonkeyPatch,
    *,
    insert_result: dict[str, Any] | None,
    snapshots: list[dict[str, Any]],
) -> dict[str, Any]:
    class _AsyncContext:
        def __init__(self, value: Any) -> None:
            self.value = value

        async def __aenter__(self) -> Any:
            return self.value

        async def __aexit__(self, *args: Any) -> None:
            return None

    class _Conn:
        def transaction(self) -> _AsyncContext:
            return _AsyncContext(self)

    class _Pool:
        def connection(self) -> _AsyncContext:
            return _AsyncContext(_Conn())

    reads = iter(snapshots)
    marked_operator_review: list[dict[str, Any]] = []

    async def fake_read_locked(uid: str, *, conn: Any) -> dict[str, Any]:
        return next(reads)

    async def fake_insert(**kwargs: Any) -> dict[str, Any] | None:
        return insert_result

    async def fake_mark_operator_review(**kwargs: Any) -> dict[str, Any]:
        marked_operator_review.append(kwargs)
        return {"id": kwargs["attempt_id"], "state": "operator_review"}

    monkeypatch.setattr(backfill, "pool", _Pool())
    monkeypatch.setattr(
        backfill.residue_repo,
        "read_locked_onboarding_checkout_residue_snapshot",
        fake_read_locked,
    )
    monkeypatch.setattr(
        backfill.backfill_repo,
        "insert_backfilled_checkout_attempt",
        fake_insert,
    )
    monkeypatch.setattr(
        backfill.backfill_repo,
        "mark_backfilled_attempt_operator_review",
        fake_mark_operator_review,
    )

    candidate = backfill.BackfillCandidate(
        order_id="order_1",
        stripe_checkout_id="cs_open_1",
        stripe_customer_id="cus_1",
        interval="month",
        product_key="ordinary_membership",
        runtime_channel="ordinary_self_signup",
        amount_cents=9900,
        currency="sek",
    )
    report = await backfill._execute_locked_backfill(
        UID,
        EMAIL,
        candidate,
        _provider_passed(),
    )
    if insert_result is None:
        assert report["mutation_performed"] is False
        assert report["post_verification"]["passed"] is True
        assert "already_backfilled" in report["eligibility_reasons"]
    else:
        assert marked_operator_review
    return report
