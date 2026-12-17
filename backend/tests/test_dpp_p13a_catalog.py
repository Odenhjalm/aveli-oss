"""P10A's approved corrections to the staged Swedish member text (C4-V4, C5A-V03)."""

from app.services import connect_text_catalog
from app.services import pro_text_catalog


def test_pro_offer_explains_the_session_share_and_reporting_condition():
    assert pro_text_catalog.MEMBER_TEXTS["pro.offer.info.share"] == (
        "Demoandelar visas i kontovyn."
    )
    assert pro_text_catalog.MEMBER_TEXTS["pro.offer.info.reporting"] == (
        "I exemplet redovisas försäljningen i en översikt."
    )


def test_connect_onboarding_discloses_the_stripe_agreement_before_handoff():
    assert connect_text_catalog.MEMBER_TEXTS["connect.status.onboarding_required.body"] == (
        "Fortsätt till Stripe och lämna de uppgifter som Stripe ber om, bland annat för att "
        "kontrollera din identitet. Hos Stripe godkänner du Stripes avtal för kontot. "
        "Praktik och diplom påverkas inte."
    )
