"""The closed P10A boundary precedes parsing and every extended domain read."""

import pytest

from app.routes import practice_reports
from app.services import practice_access
from app.services.practice_booking_service import PracticeError
from app.services.practice_report_service import PracticeReportService


class NoDomainAccess:
    def __getattr__(self, name):
        raise AssertionError("closed practice access reached database: " + name)


@pytest.mark.anyio
async def test_default_closed_direct_services_do_not_touch_the_database():
    assert practice_access.EXTENDED_PRACTICE_ACCESS_LIT is False
    service = PracticeReportService(
        NoDomainAccess(),
        signing_key="synthetic-closed-practice-test-key-12345",
        frontend_url="https://synthetic.example.test",
    )
    for call in (
        lambda: service.session_outcome({}),
        lambda: service.failed_sessions("synthetic-actor"),
        lambda: service.approve_practice("actor", "family", "round", "command"),
    ):
        with pytest.raises(PracticeError) as failure:
            await call()
        assert failure.value.code == "practice_extended_access_not_lit"
        assert failure.value.status_code == 410


@pytest.mark.anyio
@pytest.mark.parametrize("operation", ["teacher_approve", "teacher_failed_sessions"])
async def test_handler_refuses_before_target_body_or_domain_connection(
    operation, monkeypatch
):
    def forbidden(*args, **kwargs):
        raise AssertionError(
            "closed handler parsed request or opened domain connection"
        )

    monkeypatch.setattr(practice_reports, "query", forbidden)
    monkeypatch.setattr(practice_reports, "body", forbidden)
    monkeypatch.setattr(practice_reports.pool, "connection", forbidden)
    result = await practice_reports.perform(
        object(), {}, operation, family="malformed", round_ref="malformed"
    )
    assert result.status_code == 410
    assert b"practice_extended_access_not_lit" in result.body
    assert result.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("value", [False, None, 0, 1, "true"])
def test_only_exact_synthetic_true_opens_the_artifact_owned_boundary(
    value, monkeypatch
):
    monkeypatch.setattr(practice_access, "EXTENDED_PRACTICE_ACCESS_LIT", value)
    assert practice_access.is_open() is False
    with pytest.raises(PracticeError):
        practice_access.require_open()
