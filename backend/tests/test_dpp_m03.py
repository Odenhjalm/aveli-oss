"""Pure C3 time/request/security proofs, no database or external connection."""

from datetime import datetime, timezone
from uuid import uuid4
import pytest
from pydantic import ValidationError
from app.services.swedish_time import (
    parse_booking_start,
    BookingTimeError,
    booking_local_components,
    format_booking_schedule,
)
from app.schemas.practice_bookings import ContactWrite, SlotWrite, BookingAccept


@pytest.mark.parametrize(
    "value",
    [
        "2027-03-28T02:30:00+01:00",
        "2027-03-28T02:30:00+02:00",
        "2027-10-31T02:30:00",
        "2027-01-08T13:00:00Z",
        "2027-07-08T13:00:00+01:00",
        "2027-01-08T13:00:60+01:00",
        "2027-01-08T25:00:00+01:00",
        "invalid",
    ],
)
def test_ambiguous_naive_gaps_wrong_offset_refused(value):
    with pytest.raises(BookingTimeError, match="practice_time_invalid"):
        parse_booking_start(value)


def test_fall_fold_offset_selects_distinct_instants():
    first = parse_booking_start("2027-10-31T02:30:00+02:00")
    second = parse_booking_start("2027-10-31T02:30:00+01:00")
    assert (second - first).total_seconds() == 3600
    assert booking_local_components(first)[2] == 120
    assert booking_local_components(second)[2] == 60
    assert "UTC+02:00" in format_booking_schedule(first, second)
    assert "UTC+01:00" in format_booking_schedule(first, second)


def test_start_minute_is_not_an_unratified_five_minute_grid():
    assert parse_booking_start("2027-01-08T13:07:00+01:00") == datetime(
        2027, 1, 8, 12, 7, tzinfo=timezone.utc
    )


def test_contact_normalizes_only_explicit_country_code():
    value = ContactWrite(
        command_id=uuid4(),
        expected_revision=None,
        provider_given_name="  Exempel  ",
        phone_number="+46 (70) 174-06-09",
    )
    assert value.provider_given_name == "Exempel"
    assert value.phone_number.startswith("+46")
    with pytest.raises(ValidationError):
        ContactWrite(
            command_id=uuid4(),
            expected_revision=None,
            provider_given_name="Exempel",
            phone_number="0701740607",
        )


def test_requests_are_closed_and_duration_does_not_coerce_boolean():
    with pytest.raises(ValidationError):
        SlotWrite(
            command_id=uuid4(),
            starts_at="2027-01-08T13:00:00+01:00",
            duration_minutes=True,
        )
    with pytest.raises(ValidationError):
        BookingAccept(command_id=uuid4(), slot_ref=uuid4(), price=0)
    with pytest.raises(ValidationError):
        ContactWrite(
            command_id=uuid4(),
            provider_given_name="Exempel",
            phone_number="+46701740607",
        )


def test_invitation_key_change_cannot_reauthorize_historical_link():
    import hashlib
    from app.services.practice_booking_service import PracticeService

    service = PracticeService(
        None,
        signing_key="synthetic-c3-test-signing-key-00000000000000",
        frontend_url="https://example.test",
    )
    replacement = PracticeService(
        None,
        signing_key="synthetic-c3-test-signing-key-11111111111111",
        frontend_url="https://example.test",
    )
    ref = uuid4()
    original = service.token(ref)
    row = {"id": ref, "token_digest": hashlib.sha256(original.encode()).digest()}
    assert service.token_matches(row, original)
    assert replacement.invitation_url(row) is None


def test_signing_keys_reject_placeholder_and_command_hash_is_domain_separated():
    from app.services.practice_booking_service import PracticeService, PracticeError

    with pytest.raises(PracticeError):
        PracticeService(
            None, signing_key="change-me", frontend_url="https://example.test"
        )
    service = PracticeService(
        None,
        signing_key="synthetic-c3-test-signing-key-00000000000000",
        frontend_url="https://example.test",
    )
    separated = service.mac("command", {"id": 1}) != service.mac("link", {"id": 1})
    assert separated


def test_cloud_runtime_cannot_fall_back_to_localhost_invitation_origin(monkeypatch):
    from app import config
    from app.services.practice_booking_service import PracticeService, PracticeError

    monkeypatch.setattr(config, "_is_cloud_runtime", lambda: True)
    monkeypatch.setattr(config.settings, "frontend_base_url", "http://localhost:3000")
    with pytest.raises(PracticeError):
        PracticeService(
            None, signing_key="synthetic-c3-test-signing-key-00000000000000"
        )
