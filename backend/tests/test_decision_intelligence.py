from app.services.decision_intelligence import (
    classify_apple_failure_cluster,
    replay_flow_from_events,
)


def test_classify_apple_failure_cluster_is_deterministic() -> None:
    assert (
        classify_apple_failure_cluster(
            stage="FAILED",
            reason_class="jws_missing",
            http_status_code=422,
            environment="sandbox",
            has_jws=False,
            has_transaction_id=True,
        )
        == "JWS_MISSING"
    )
    assert (
        classify_apple_failure_cluster(
            stage="FAILED",
            reason_class="apple_response_failed",
            http_status_code=422,
            environment="sandbox",
            has_jws=True,
            has_transaction_id=True,
        )
        == "APPLE_REJECTED"
    )
    assert (
        classify_apple_failure_cluster(
            stage="FAILED",
            reason_class="mapping_missing",
            http_status_code=409,
            environment="sandbox",
            has_jws=True,
            has_transaction_id=True,
        )
        == "VALIDATION_MISMATCH"
    )
    assert (
        classify_apple_failure_cluster(
            stage="FAILED",
            reason_class="provider_disabled",
            http_status_code=503,
            environment="sandbox",
            has_jws=False,
            has_transaction_id=False,
        )
        == "NETWORK_FAILURE"
    )


def test_replay_flow_reconstructs_ordered_lifecycle_without_secrets() -> None:
    flow_id = "00b1b970-242c-5ade-9cbd-a3eb83cecc4b"
    replay = replay_flow_from_events(
        flow_id,
        [
            {
                "event_name": "payment.storekit.verify_request_started",
                "category": "PAYMENT",
                "data": {
                    "flow_id": flow_id,
                    "source": "frontend",
                    "stage": "STOREKIT2_VERIFY_CALL",
                    "event_type": "verify_request_started",
                    "timestamp": "2026-06-14T10:00:03+00:00",
                    "has_jws": True,
                    "has_transaction_id": True,
                    "signed_transaction_jws": "header.payload.signature",
                },
            },
            {
                "timestamp": "2026-06-14T10:00:04Z",
                "level": "INFO",
                "logger": "app.apple_iap_verification",
                "event": "apple_iap_verify_stage",
                "message": "APPLE_IAP_VERIFY_STAGE",
                "fields": {
                    "flow_id": flow_id,
                    "source": "backend",
                    "stage": "FAILED",
                    "event_type": "apple_iap_verify_stage",
                    "timestamp": "2026-06-14T10:00:04+00:00",
                    "failure_reason_class": "jws_missing",
                    "http_status_code": 422,
                    "has_jws": False,
                    "has_transaction_id": True,
                },
            },
            {
                "event_name": "routing.route_decision_trace",
                "category": "ROUTING",
                "data": {
                    "flow_id": flow_id,
                    "source": "frontend",
                    "event_type": "route_decision_trace",
                    "timestamp": "2026-06-14T10:00:01+00:00",
                    "final_route": "/checkout/membership",
                    "decision_reason_class": "needs_payment_checkout",
                },
            },
            {
                "event_name": "payment.storekit.purchase_started",
                "category": "PAYMENT",
                "data": {
                    "flow_id": "other-flow",
                    "source": "frontend",
                    "stage": "RECEIVED",
                    "event_type": "purchase_started",
                    "timestamp": "2026-06-14T10:00:00+00:00",
                },
            },
        ],
    )

    assert replay["authority_note"] == "observability_not_authority"
    assert replay["flow_id"] == flow_id
    assert replay["event_count"] == 3
    assert [
        event["event_type"] for event in replay["ordered_events"]
    ] == [
        "route_decision_trace",
        "verify_request_started",
        "apple_iap_verify_stage",
    ]
    assert replay["ordered_events"][-1]["cluster_type"] == "JWS_MISSING"
    assert replay["reconstructed_timeline"]["routing_decision"]
    assert replay["reconstructed_timeline"]["storekit_lifecycle"]
    assert replay["reconstructed_timeline"]["apple_verify_stages"]
    assert "signed_transaction_jws" not in str(replay)
