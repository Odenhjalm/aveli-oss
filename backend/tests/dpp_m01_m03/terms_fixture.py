"""Consent supplied by synthetic recipients in positive booking cases."""

from app.services import practice_booking_terms as terms


def accepted_practice_terms():
    return {"accepted": True, "version_id": terms.VERSION_ID, "sha256": terms.SHA256}
