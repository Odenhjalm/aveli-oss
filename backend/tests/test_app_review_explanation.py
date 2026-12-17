from app.services.app_review_explanation import AppReviewExplanationEngine
from app.services.decision_intelligence import replay_flow_from_events


def _route_trace_event(flow_id: str) -> dict:
    return {
        "event_name": "routing.route_decision_trace",
        "category": "ROUTING",
        "data": {
            "flow_id": flow_id,
            "source": "frontend",
            "event_type": "route_decision_trace",
            "timestamp": "2026-06-14T10:00:01+00:00",
            "input_state": {
                "onboarding_completed": True,
                "membership_active": False,
                "needs_payment": True,
                "can_enter_app": False,
            },
            "evaluated_conditions": [
                {"condition": "onboarding_completed", "result": True},
                {"condition": "membership_active", "result": False},
                {"condition": "needs_payment", "result": True},
            ],
            "decision_path": [
                "onboarding_completed=true",
                "membership_active=false",
                "needs_payment=true",
                "route=/checkout/membership",
            ],
            "final_route": "/checkout/membership",
            "decision_reason_class": "needs_payment_checkout",
        },
    }


def _storekit_events(flow_id: str) -> list[dict]:
    return [
        {
            "event_name": "payment.storekit.purchase_started",
            "category": "PAYMENT",
            "data": {
                "flow_id": flow_id,
                "source": "frontend",
                "stage": "RECEIVED",
                "event_type": "purchase_started",
                "timestamp": "2026-06-14T10:00:02+00:00",
                "product_id": "org.example.membership.monthly",
            },
        },
        {
            "event_name": "payment.storekit.purchase_completed",
            "category": "PAYMENT",
            "data": {
                "flow_id": flow_id,
                "source": "frontend",
                "stage": "JWS_PRESENT_CHECK",
                "event_type": "purchase_completed",
                "timestamp": "2026-06-14T10:00:03+00:00",
                "product_id": "org.example.membership.monthly",
                "has_jws": True,
                "has_transaction_id": True,
                "signed_transaction_jws": "header.payload.signature",
            },
        },
        {
            "event_name": "payment.storekit.verify_request_started",
            "category": "PAYMENT",
            "data": {
                "flow_id": flow_id,
                "source": "frontend",
                "stage": "STOREKIT2_VERIFY_CALL",
                "event_type": "verify_request_started",
                "timestamp": "2026-06-14T10:00:04+00:00",
                "product_id": "org.example.membership.monthly",
                "has_jws": True,
                "has_transaction_id": True,
            },
        },
    ]


def test_app_review_explanation_is_deterministic_and_safe() -> None:
    flow_id = "flow-explanation-1"
    replay = replay_flow_from_events(
        flow_id,
        [
            *_storekit_events(flow_id),
            {
                "timestamp": "2026-06-14T10:00:06Z",
                "level": "INFO",
                "logger": "app.apple_iap_verification",
                "event": "apple_iap_verify_stage",
                "message": "APPLE_IAP_VERIFY_STAGE",
                "fields": {
                    "flow_id": flow_id,
                    "source": "backend",
                    "stage": "FAILED",
                    "event_type": "apple_iap_verify_stage",
                    "timestamp": "2026-06-14T10:00:06+00:00",
                    "environment": "sandbox",
                    "failure_reason_class": "apple_response_failed",
                    "http_status_code": 422,
                    "has_jws": True,
                    "has_transaction_id": True,
                    "raw_apple_payload": {"transactionInfo": "secret"},
                },
            },
            _route_trace_event(flow_id),
        ],
    )

    engine = AppReviewExplanationEngine()
    first = engine.build_from_replay(replay).model_dump(mode="json")
    second = engine.build_from_replay(replay).model_dump(mode="json")

    assert first == second
    assert first["schema_version"] == "app_review_explanation_v1"
    assert first["authority_note"] == "observability_not_authority"
    assert first["identity"] == {
        "flow_id": flow_id,
        "created_at": "2026-06-14T10:00:01+00:00",
        "environment": "sandbox",
    }
    assert first["entry_state_summary"] == {
        "onboarding_completed": True,
        "membership_active": False,
        "needs_payment": True,
        "resolved_initial_route": "/checkout/membership",
    }
    assert first["final_route"] == "/checkout/membership"
    assert first["decision_reason_class"] == "needs_payment_checkout"
    assert first["router_decision_chain"][0]["decision_path"][-1] == (
        "route=/checkout/membership"
    )
    assert first["storekit_lifecycle_summary"] == {
        "product_id": "org.example.membership.monthly",
        "purchase_started": True,
        "purchase_completed": True,
        "verify_requested": True,
    }
    apple = first["apple_verification_breakdown"]
    assert apple["final_verification_status"] == "FAILED"
    assert apple["failure_cluster"] == "APPLE_REJECTED"
    assert apple["failure_reason_class"] == "apple_response_failed"
    assert apple["stage_timeline"][0]["stage"] == "FAILED"
    assert first["settlement_outcome"] == {
        "settled": False,
        "membership_activated": False,
        "settlement_event_id": None,
    }
    assert "header.payload.signature" not in str(first)
    assert "raw_apple_payload" not in str(first)


def test_app_review_explanation_reflects_observed_settlement_only() -> None:
    flow_id = "flow-explanation-settled"
    replay = replay_flow_from_events(
        flow_id,
        [
            _route_trace_event(flow_id),
            *_storekit_events(flow_id),
            {
                "timestamp": "2026-06-14T10:00:05Z",
                "level": "INFO",
                "logger": "app.apple_iap_verification",
                "event": "apple_iap_verify_stage",
                "message": "APPLE_IAP_VERIFY_STAGE",
                "fields": {
                    "flow_id": flow_id,
                    "source": "backend",
                    "stage": "VALIDATION_RESULT",
                    "event_type": "apple_iap_verify_stage",
                    "timestamp": "2026-06-14T10:00:05+00:00",
                    "environment": "sandbox",
                    "success": True,
                },
            },
            {
                "timestamp": "2026-06-14T10:00:06Z",
                "level": "INFO",
                "logger": "app.apple_iap_verification",
                "event": "apple_iap_verify_stage",
                "message": "APPLE_IAP_VERIFY_STAGE",
                "fields": {
                    "flow_id": flow_id,
                    "source": "backend",
                    "stage": "SETTLEMENT_HANDOFF",
                    "event_type": "apple_iap_verify_stage",
                    "timestamp": "2026-06-14T10:00:06+00:00",
                    "response_status": "settled",
                    "membership_active": True,
                    "settlement_event_id": "settlement-event-1",
                },
            },
        ],
    )

    explanation = (
        AppReviewExplanationEngine().build_from_replay(replay).model_dump(mode="json")
    )

    assert explanation["apple_verification_breakdown"]["final_verification_status"] == (
        "SUCCESS"
    )
    assert explanation["apple_verification_breakdown"]["failure_cluster"] is None
    assert explanation["settlement_outcome"] == {
        "settled": True,
        "membership_activated": True,
        "settlement_event_id": "settlement-event-1",
    }
