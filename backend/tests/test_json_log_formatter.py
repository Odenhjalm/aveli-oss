
from __future__ import annotations

import io
import json
import logging
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from app import logging_utils
from app.services.intro_completion_special_offer_eligibility_service import (
    EligibilityGenerationResult,
)

_ELIGIBILITY_ID = UUID("00000000-0000-4000-8000-0000000000e1")
_STARTED_AT = datetime(2026, 9, 27, 8, 15, tzinfo=timezone.utc)
_ENDS_AT = datetime(2026, 10, 4, 8, 15, tzinfo=timezone.utc)


def _record(**extra) -> logging.LogRecord:
    record = logging.LogRecord(
        "synthetic.json", logging.INFO, __file__, 1, "SYNTHETIC_EVENT", (), None,
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_a_datetime_and_a_uuid_in_extra_are_written_as_text():
    record = _record(
        eligibility_ends_at=_ENDS_AT,
        eligibility_id=_ELIGIBILITY_ID,
        nested={"day": date(2026, 9, 27), "amount": Decimal("39.00"), "ids": {_ELIGIBILITY_ID}},
    )

    payload = json.loads(logging_utils.JSONFormatter().format(record))

    assert payload["message"] == "SYNTHETIC_EVENT"
    assert payload["context"]["eligibility_ends_at"] == "2026-10-04T08:15:00+00:00"
    assert payload["context"]["eligibility_id"] == str(_ELIGIBILITY_ID)
    assert payload["context"]["nested"] == {
        "day": "2026-09-27",
        "amount": "39.00",
        "ids": [str(_ELIGIBILITY_ID)],
    }


def test_the_production_eligibility_line_is_no_longer_lost():
    """The exact extras `_log_result` passes, through a real handler."""
    result = EligibilityGenerationResult(
        outcome="eligibility_created",
        mode="milestone_write",
        trigger_source="intro_transition_milestone_reconciliation",
        user_id="00000000-0000-4000-8000-0000000000a1",
        course_id="00000000-0000-4000-8000-0000000000c1",
        eligibility_id=str(_ELIGIBILITY_ID),
        eligibility_started_at=_STARTED_AT,
        eligibility_ends_at=_ENDS_AT,
    )
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging_utils.JSONFormatter())
    errors: list[logging.LogRecord] = []
    handler.handleError = errors.append  # type: ignore[method-assign]
    logger = logging.getLogger("synthetic.json.eligibility")
    logger.addHandler(handler)
    logger.propagate = False
    try:
        logger.info(
            "INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_GENERATION",
            extra=result.log_extra(),
        )
    finally:
        logger.removeHandler(handler)
        logger.propagate = True

    assert errors == []
    lines = stream.getvalue().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["context"]["eligibility_started_at"] == _STARTED_AT.isoformat()
    assert payload["context"]["eligibility_ends_at"] == _ENDS_AT.isoformat()
    assert payload["context"]["eligibility_id"] == str(_ELIGIBILITY_ID)


def test_a_non_string_key_or_a_cycle_still_writes_the_record():
    cyclic: dict = {"name": "cycle"}
    cyclic["self"] = cyclic
    record = _record(by_id={_ELIGIBILITY_ID: _ENDS_AT}, cyclic=cyclic)

    payload = json.loads(logging_utils.JSONFormatter().format(record))

    assert payload["context"]["by_id"] == {str(_ELIGIBILITY_ID): _ENDS_AT.isoformat()}
    assert payload["context"]["cyclic"]["name"] == "cycle"


def test_text_from_an_unserializable_value_is_redacted_like_any_text():
    class _Carrier:
        def __str__(self) -> str:
            return "/invite/synthetic-carrier-code"

    output = logging_utils.JSONFormatter().format(_record(carrier=_Carrier()))

    assert "synthetic-carrier-code" not in output
    assert json.loads(output)["context"]["carrier"] == "/invite/[REDACTED]"


def test_an_invitation_code_inside_a_set_is_redacted():
    output = logging_utils.JSONFormatter().format(
        _record(paths={"/invite/synthetic-set-code"})
    )

    assert "synthetic-set-code" not in output
    assert json.loads(output)["context"]["paths"] == ["/invite/[REDACTED]"]


def test_the_fallback_redacts_what_the_first_pass_left_alone():
    """A non-string key sends the whole record through `_json_safe`; the set
    and the mapping that is not a dict must come out redacted there too."""
    from types import MappingProxyType

    record = _record(
        by_id={_ELIGIBILITY_ID: "x"},
        paths=frozenset({"/invite/synthetic-fallback-set"}),
        proxy=MappingProxyType({"path": "/invite/synthetic-fallback-proxy"}),
    )

    output = logging_utils.JSONFormatter().format(record)

    assert "synthetic-fallback" not in output
    context = json.loads(output)["context"]
    assert context["by_id"] == {str(_ELIGIBILITY_ID): "x"}
    assert context["paths"] == ["/invite/[REDACTED]"]
    assert context["proxy"] == {"path": "/invite/[REDACTED]"}
