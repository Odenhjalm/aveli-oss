import pytest

from app.routes import app_review_diagnostics
from app.services import app_review_diagnostic_report
from app.services.app_review_diagnostic_report import render_report
from app.services.app_review_explanation import AppReviewExplanationEngine
from app.services.apple_storekit2_verification import emit_apple_verify_stage
from app.services.decision_intelligence import replay_flow_from_events


pytestmark = pytest.mark.anyio("asyncio")


def _explanation(flow_id: str):
    replay = replay_flow_from_events(
        flow_id,
        [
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
            {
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
            },
        ],
    )
    return AppReviewExplanationEngine().build_from_replay(replay)


async def test_explain_endpoint_returns_canonical_explanation(
    async_client,
    monkeypatch,
) -> None:
    flow_id = "flow-diagnostic-api"
    expected = _explanation(flow_id)

    class FakeEngine:
        def build_explanation(self, requested_flow_id: str):
            assert requested_flow_id == flow_id
            return expected

    monkeypatch.setattr(
        app_review_diagnostics,
        "AppReviewExplanationEngine",
        FakeEngine,
    )

    first = await async_client.get(f"/flow/{flow_id}/explain")
    second = await async_client.get(f"/flow/{flow_id}/explain")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()
    assert first.json() == expected.model_dump(mode="json")
    assert first.json()["entry_state_summary"]["needs_payment"] is True
    assert first.json()["router_decision_chain"][0]["decision_path"][-1] == (
        "route=/checkout/membership"
    )
    assert (
        first.json()["apple_verification_breakdown"]["failure_cluster"]
        == "APPLE_REJECTED"
    )
    assert "header.payload.signature" not in first.text
    assert "raw_apple_payload" not in first.text


async def test_report_endpoint_returns_deterministic_markdown(
    async_client,
    monkeypatch,
) -> None:
    flow_id = "flow-diagnostic-report"
    expected = _explanation(flow_id)

    class FakeEngine:
        def build_explanation(self, requested_flow_id: str):
            assert requested_flow_id == flow_id
            return expected

    monkeypatch.setattr(
        app_review_diagnostics,
        "AppReviewExplanationEngine",
        FakeEngine,
    )

    first = await async_client.get(f"/flow/{flow_id}/report")
    second = await async_client.get(f"/flow/{flow_id}/report")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.text == second.text
    assert first.headers["content-type"].startswith("text/markdown")
    assert "# App Review Diagnostic Report" in first.text
    assert "- Source of truth: AppReviewExplanation" in first.text
    assert "- Renderer shape: explain_to_report" in first.text
    assert f"- Flow ID: {flow_id}" in first.text
    assert "- Environment: sandbox" in first.text
    assert "- onboarding_completed: true" in first.text
    assert '"route=/checkout/membership"' in first.text
    assert "- final_route: /checkout/membership" in first.text
    assert "- decision_reason_class: needs_payment_checkout" in first.text
    assert "- purchase_started: true" in first.text
    assert "- purchase_completed: true" in first.text
    assert "- verify_requested: true" in first.text
    assert "- final_verification_status: FAILED" in first.text
    assert "- stage_1.stage: FAILED" in first.text
    assert "- failure_cluster: APPLE_REJECTED" in first.text
    assert "- failure_reason_class: apple_response_failed" in first.text
    assert "- settled: false" in first.text
    assert "- membership_activated: false" in first.text
    assert "- evidence_source: observability_only" in first.text
    assert "header.payload.signature" not in first.text
    assert "raw_apple_payload" not in first.text


def test_report_renderer_is_deterministic_projection() -> None:
    explanation = _explanation("flow-renderer-deterministic")

    first = render_report(explanation)
    second = render_report(explanation)

    assert first == second
    assert "- final_verification_status: FAILED" in first
    assert "- failure_cluster: APPLE_REJECTED" in first


def test_report_renderer_does_not_change_when_external_logs_change(monkeypatch) -> None:
    explanation = _explanation("flow-renderer-projection")
    first = render_report(explanation)

    from app.observability import log_buffer

    monkeypatch.setattr(
        log_buffer,
        "list_events",
        lambda *args, **kwargs: [
            {
                "fields": {
                    "flow_id": "different-flow",
                    "stage": "FAILED",
                    "failure_reason_class": "jws_missing",
                }
            }
        ],
    )

    assert render_report(explanation) == first


def test_report_renderer_has_no_forbidden_data_source_calls(monkeypatch) -> None:
    from app.routes import logs_mcp, native_payments
    from app.services import decision_intelligence

    def _forbidden(*args, **kwargs):
        raise AssertionError("report renderer accessed a forbidden source")

    monkeypatch.setattr(decision_intelligence, "replay_flow", _forbidden)
    monkeypatch.setattr(logs_mcp, "_call_tool", _forbidden)
    monkeypatch.setattr(native_payments, "verify_apple_iap_purchase", _forbidden)

    source = app_review_diagnostic_report.__dict__
    assert "decision_intelligence" not in source
    assert "logs_mcp" not in source
    assert "native_payments" not in source
    assert render_report(_explanation("flow-renderer-forbidden"))


async def test_flow_diagnostics_rejects_invalid_flow_id(async_client) -> None:
    response = await async_client.get(f"/flow/{'x' * 129}/explain")

    assert response.status_code == 422
    assert response.json()["detail"] == "flow_id must be 128 characters or fewer"


async def test_explain_endpoint_reads_failed_apple_verify_flow(async_client) -> None:
    flow_id = "flow-diagnostic-failed-apple-verify"
    emit_apple_verify_stage(
        flow_id,
        "RECEIVED",
        {
            "request_id": "req-diagnostic-failed-apple-verify",
            "status_class": "received",
        },
    )
    emit_apple_verify_stage(
        flow_id,
        "FAILED",
        {
            "detail": "apple_jws_invalid_signature",
            "error_code": "apple_jws_invalid_signature",
            "failure_reason_class": "jws_parse_failed",
            "has_jws": True,
            "has_transaction_id": True,
            "http_status_code": 422,
            "product_id": "org.example.membership.monthly",
            "request_id": "req-diagnostic-failed-apple-verify",
            "status_class": "failure",
            "success": False,
            "signed_transaction_jws": "header.payload.signature",
        },
    )

    response = await async_client.get(f"/flow/{flow_id}/explain")

    assert response.status_code == 200
    body = response.json()
    assert body["identity"]["flow_id"] == flow_id
    assert body["apple_verification_breakdown"]["final_verification_status"] == "FAILED"
    assert body["apple_verification_breakdown"]["failure_cluster"] == "APPLE_REJECTED"
    assert body["apple_verification_breakdown"]["failure_reason_class"] == (
        "jws_parse_failed"
    )
    assert body["settlement_outcome"]["settled"] is False
    assert "header.payload.signature" not in response.text
