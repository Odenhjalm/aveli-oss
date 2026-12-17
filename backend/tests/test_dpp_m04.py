"""Closed request/privacy boundary probes, with no fake business database."""

from uuid import uuid4
import pytest
from pydantic import ValidationError
from app.schemas.practice_reports import (
    ConfirmationWrite,
    ConfirmationCorrection,
    ReflectionWrite,
)


@pytest.mark.parametrize("value", [1, 0, "true", "false", None])
def test_response_booleans_cannot_be_coerced(value):
    with pytest.raises(ValidationError):
        ConfirmationWrite(
            command_id=uuid4(),
            held_as_booked=value,
            recommends_provider=True,
            not_family_attestation=True,
            note=None,
        )


def test_correction_union_rejects_cross_variant_fields_and_implicit_note():
    base = {"command_id": str(uuid4()), "expected_response_ref": str(uuid4())}
    for data in (
        {**base, "kind": "withdraw", "note": "private"},
        {
            **base,
            "kind": "note_revision",
            "expected_note_revision_ref": None,
            "note": None,
            "held_as_booked": True,
        },
        {
            **base,
            "kind": "replace",
            "held_as_booked": True,
            "recommends_provider": True,
            "not_family_attestation": True,
        },
    ):
        with pytest.raises(ValidationError):
            ConfirmationCorrection.validate_python(data)


def test_reflection_values_closed_but_no_invented_global_character_limit():
    base = {
        "command_id": str(uuid4()),
        "expected_revision": None,
        "template_ref": "opaque",
        "variant_id": None,
        "answers": {},
    }
    value = ReflectionWrite.validate_python(base)
    assert value.variant_id is None
    for data in (
        {**base, "unapproved": True},
        {**base, "answers": []},
    ):
        with pytest.raises(ValidationError):
            ReflectionWrite.validate_python(data)
    long = ReflectionWrite.validate_python(
        {**base, "variant_id": "explicit", "answers": {"field": "x" * 20000}}
    )
    assert len(long.answers["field"]) == 20000
    deferred = ReflectionWrite.validate_python({**base, "answers": {"x": 123}})
    assert deferred.answers["x"] == 123  # Never coerced to plausible answer text.
