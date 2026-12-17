"""Pure M11 identity and boundary validation; no mocked business database."""
from uuid import uuid4
from app.services.practice_report_retention import operation_id, admitted_clock


def test_operation_identity_is_stable_order_independent_and_scope_bound():
    target=uuid4()
    scope={"kind":"erasure","revision_id":uuid4(),"field_id":"approved-field","cutoff":"2026-10-30T10:00:00Z"}
    other={**scope,"field_id":"another-field"}
    assert operation_id("A12",target,"approved-policy",[scope,other])==operation_id("A12",target,"approved-policy",[other,scope])
    assert operation_id("A12",target,"approved-policy",[scope])!=operation_id("A12",target,"approved-policy",[other])


def test_no_implicit_duration_or_cross_category_policy():
    assert not admitted_clock({"category":"A13","retention_months":None,"anchor_code":None},"A13")
    assert not admitted_clock({"category":"A12","retention_months":12,"anchor_code":"first_saved_at"},"A13")
    assert not admitted_clock({"category":"A13","retention_months":12,"anchor_code":"last_saved_at"},"A13")


def test_operation_identity_is_timezone_independent():
    from datetime import datetime, timezone, timedelta
    target=uuid4()
    utc=datetime(2026,10,30,10,0,0,tzinfo=timezone.utc)
    stockholm=utc.astimezone(timezone(timedelta(hours=1)))
    assert str(utc)!=str(stockholm)
    assert operation_id("A12",target,"p",[{"kind":"whole","cutoff":utc}])==operation_id("A12",target,"p",[{"kind":"whole","cutoff":stockholm}])
    assert operation_id("A12",target,"p",[{"kind":"whole","cutoff":utc}])!=operation_id("A12",target,"p",[{"kind":"whole","cutoff":utc+timedelta(microseconds=1)}])
