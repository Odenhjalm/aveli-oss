from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services import intro_email_unsubscribe as unsubscribe
from app.services.email_renderer import render_teacher_offer_campaign_email
from app.services.special_offer_price_comparison_service import OFFER_TERMS_KEYS, email_price_text, offer_price_facts
from app.services.special_offer_price_comparison_service import campaign_fields_with_current_prices

LEGACY_TERMS = dict.fromkeys(OFFER_TERMS_KEYS)


def legacy_facts(**kwargs):
    """Legacy offers (no education terms) through the one price-facts authority."""
    return offer_price_facts(terms=LEGACY_TERMS, **kwargs)


def course(amount, currency="sek", course_id=None):
    return {"course_id": course_id or str(uuid4()), "price_amount_cents": amount, "price_currency": currency}


def test_actual_campaign_prices_and_text_only_rendering():
    comparison = legacy_facts(offer_amount=399000, currency="sek", courses=[course(98000), course(149900), course(249900)])
    assert comparison.separate_amount_cents == 497800
    assert comparison.saving_amount_cents == 98800
    url = "https://app.example/api/communication/email-unsubscribe?t=signed-token"
    rendered = render_teacher_offer_campaign_email(
        subject="Utbildningen", heading="Bli healingterapeut", body="Tre delar.",
        paragraph_secondary="Se utbildningen", cta_label="Se erbjudandet",
        footer_note="Erbjudande från läraren.", footer_signature="Aveli",
        offer_url="https://app.example/#/offers/example", logo_url="https://app.example/logo.png",
        price_text=email_price_text(comparison), unsubscribe_url=url,
    )
    for body in (rendered.text_body, rendered.html_body):
        assert "3 990 kr" in body
        assert "4 978 kr" in body
        assert "988 kr" in body
        assert "999 kr" not in body
        assert url in body
        assert "Avregistrera mig från erbjudandemejl" in body


@pytest.mark.parametrize("details", ["", "\n\nFördjupning & övningar.\n\nSista delen."])
def test_campaign_offer_action_follows_intro_and_price_before_remaining_copy(details):
    rendered = render_teacher_offer_campaign_email(
        subject="Utbildningen", heading="Bli healingterapeut",
        body="Ett år, tre delar och praktiska övningar." + details,
        paragraph_secondary="P.S. Du kan delbetala via Klarna",
        cta_label="Se utbildningen och erbjudandet", footer_note="Från läraren.",
        footer_signature="Aveli", offer_url="https://app.example/#/offers/example",
        logo_url="https://app.example/logo.png", price_text="Paketpris: 3 990 kr. Du sparar 988 kr.",
    )
    for body in (rendered.html_body, rendered.text_body):
        intro = body.index("Ett år, tre delar och praktiska övningar.")
        price = body.index("Paketpris: 3 990 kr.")
        cta = body.index("Se utbildningen och erbjudandet")
        closing = body.index("P.S. Du kan delbetala via Klarna")
        assert intro < price < cta < closing
        if details:
            assert cta < body.index("Fördjupning") < body.index("Sista delen.") < closing
        assert body.count("Paketpris:") == 1
    assert rendered.html_body.count('<v:roundrect ') == 2
    assert rendered.text_body.count("https://app.example/#/offers/example") == 2
    assert rendered.text_body.index("https://app.example/#/offers/example") < rendered.text_body.index("P.S.")


def test_campaign_split_preserves_escaping_and_safe_links_in_both_sections():
    rendered = render_teacher_offer_campaign_email(
        subject="Utbildningen", heading="Paketet",
        body='<script>intro</script> https://example.org/intro\n\n<script>rest</script> https://example.org/details',
        paragraph_secondary='<img src=x onerror=alert(1)>', cta_label='Visa <paketet>',
        footer_note="Från läraren.", footer_signature="Aveli",
        offer_url="https://app.example/#/offers/example", logo_url="https://app.example/logo.png",
        price_text="Paketpris: <3990> kr.",
    )
    assert "<script>" not in rendered.html_body
    assert "<img src=x" not in rendered.html_body
    assert "&lt;script&gt;intro&lt;/script&gt;" in rendered.html_body
    assert "&lt;script&gt;rest&lt;/script&gt;" in rendered.html_body
    assert 'href="https://example.org/intro"' in rendered.html_body
    assert 'href="https://example.org/details"' in rendered.html_body
    assert "Paketpris: &lt;3990&gt; kr." in rendered.html_body


def test_legacy_healing_teaser_leaves_the_description_as_first_paragraph():
    intro = "Känner du att healing är mer än en metod?\nI vår ettåriga utbildning får du tre delar."
    row = {
        "letter_subject": "Nu 999 kr i rabatt", "letter_heading": "Healingterapeut",
        "letter_body": "Nu 999 kr i rabatt under oktober månad\nBli diplomerad healingterapeut på ett år\n\n" + intro + "\n\nUnder utbildningen arbetar vi praktiskt.",
        "letter_paragraph_secondary": "P.S. Klarna", "letter_cta_label": "Se utbildningen",
    }
    comparison = legacy_facts(offer_amount=399000, currency="sek", courses=[course(98000), course(149900), course(249900)])
    current = campaign_fields_with_current_prices(row, claim_facts=comparison)
    assert current["letter_body"].partition("\n\n")[0] == intro
    assert current["letter_body"].endswith("Under utbildningen arbetar vi praktiskt.")
    assert row["letter_body"].startswith("Nu 999 kr")
    assert "988 kr" in current["letter_subject"]


@pytest.mark.parametrize("courses", [[], [course(None)], [course(10000, "eur")], [course(10000, course_id="same"), course(10000, course_id="same")]])
def test_incomplete_or_incomparable_prices_never_claim_a_discount(courses):
    result = legacy_facts(offer_amount=1000, currency="sek", courses=courses)
    assert result.comparison_text is None
    assert result.saving_amount_cents is None
    assert result.price_text == "Paketpris: 10 kr."


@pytest.mark.parametrize("offer", [10000, 12000])
def test_equal_or_more_expensive_package_has_no_discount_claim(offer):
    result = legacy_facts(offer_amount=offer, currency="sek", courses=[course(10000)])
    assert result.saving_amount_cents == 0
    assert result.comparison_text is None


def test_changed_course_price_recalculates_without_rounding_loss():
    result = legacy_facts(offer_amount=399000, currency="sek", courses=[course(98001), course(149900), course(249900)])
    assert result.saving_amount_cents == 98801
    assert "988,01 kr" in result.comparison_text


def test_frozen_authored_claims_render_current_prices_without_changing_the_source():
    row = {
        "letter_subject": "Hela dig - Healingterapeut - Nu 999 kr i rabatt",
        "letter_heading": "Nu 999 kr rabatt - Healingterapeututbildning",
        "letter_body": "Nu 999 kr i rabatt under oktober månad\nJust nu får du alla tre delarna till priset av två.",
        "letter_paragraph_secondary": "Du kan delbetala via klarna",
        "letter_cta_label": "Din rabatterade länk till utb.",
        "price_currency": "sek",
    }
    comparison = legacy_facts(offer_amount=399000, currency="sek", courses=[course(98000), course(149900), course(249900)])
    current = campaign_fields_with_current_prices(row, claim_facts=comparison)
    assert "999" in row["letter_subject"]
    assert all("999" not in value for value in current.values())
    assert "988 kr" in current["letter_subject"]
    assert "priset av två" not in current["letter_body"]
    assert current["letter_cta_label"] == "Se utbildningen och erbjudandet"
    comparison = legacy_facts(offer_amount=399000, currency="sek", courses=[course(98000), course(149900), course(259900)])
    assert "1 088 kr" in campaign_fields_with_current_prices(row, claim_facts=comparison)["letter_heading"]


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("kind,expected", [("teacher_offer_campaign", "offers"), ("intro_offer_email", "offers"), ("intro_lesson_email", "lesson_drip")])
async def test_unsubscribe_updates_only_the_server_resolved_email_category(monkeypatch, kind, expected):
    writes = []
    user_id, notification_id = str(uuid4()), str(uuid4())

    class Cursor:
        async def execute(self, query, args):
            assert args == (notification_id,)

        async def fetchone(self):
            return {"user_id": user_id, "type": kind, "deletion_state": "active"}

    @asynccontextmanager
    async def cursor(**kwargs):
        yield Cursor()

    async def commit():
        pass

    conn = SimpleNamespace(cursor=cursor, commit=commit)

    @asynccontextmanager
    async def connection():
        yield conn

    async def record(**kwargs):
        writes.append(kwargs)

    monkeypatch.setattr(unsubscribe, "pool", SimpleNamespace(connection=connection))
    monkeypatch.setattr(unsubscribe.notification_service, "set_notification_preference", record)
    assert await unsubscribe.apply_unsubscribe(notification_id)
    assert writes == [{"user_id": user_id, "type": expected, "email_enabled": False, "conn": conn}]
