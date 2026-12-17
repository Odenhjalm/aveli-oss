from __future__ import annotations

import hashlib
import inspect
from pathlib import Path

import pytest

from app.services import email_renderer, email_service


INVITATION_URL = "https://example.invalid/invite/token%20with%20spaces"
RESET_URL = "https://example.invalid/#/reset-password?token=reset-token"
LOGO_URL = "https://example.invalid/assets/loggo_clean.png"
INVITATION_HTML_SHA256 = (
    "e231bb8512188772853c9b6aade30613ea4547fe88d083c2474992def3f3dc5a"
)
INVITATION_TEXT_SHA256 = (
    "fc27c70579141d5bffa79e5896238d36a766bc7f1ef16bb559876f32b6ea9f0e"
)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _render_invitation() -> email_renderer.RenderedEmail:
    return email_renderer.render_invitation_email(
        invitation_url=INVITATION_URL,
        logo_url=LOGO_URL,
    )


def test_invitation_html_snapshot_preserves_existing_output() -> None:
    rendered = _render_invitation()

    assert rendered.subject == "Din Aveli-inbjudan"
    assert len(rendered.html_body) == 5115
    assert _sha256(rendered.html_body) == INVITATION_HTML_SHA256


def test_invitation_text_snapshot_preserves_existing_output() -> None:
    rendered = _render_invitation()

    assert len(rendered.text_body) == 342
    assert _sha256(rendered.text_body) == INVITATION_TEXT_SHA256


def test_invitation_render_contains_required_semantic_markers() -> None:
    rendered = _render_invitation()

    assert f'<img src="{LOGO_URL}" alt="Aveli"' in rendered.html_body
    assert 'href="https://example.invalid/invite/token%20with%20spaces"' in (
        rendered.html_body
    )
    assert "Skapa ditt konto" in rendered.html_body
    assert "Om du inte f&ouml;rv&auml;ntade dig detta mail" in rendered.html_body
    assert rendered.html_body.count(INVITATION_URL) >= 4
    assert INVITATION_URL in rendered.text_body
    assert "/create-profile" not in rendered.html_body
    assert "/create-profile" not in rendered.text_body
    assert "invitation_code" not in rendered.html_body
    assert "invitation_code" not in rendered.text_body


def test_hero_image_block_leaves_every_earlier_email_byte_identical() -> None:
    rendered = {
        "invitation": _render_invitation(),
        "password_reset": email_renderer.render_password_reset_email(
            reset_url=RESET_URL,
            logo_url=LOGO_URL,
        ),
        "live_lesson": _render_live_lesson(),
        "live_lesson_with_description": _render_live_lesson(
            description=LIVE_LESSON_DESCRIPTION
        ),
        "intro_offer": email_renderer.render_intro_offer_email(
            subject="Ditt erbjudande är öppet",
            offer_title="Tarotresan",
            course_titles=["Steg 1", "Steg 2"],
            price_line="3 900 kr",
            heading="Hej Example",
            paragraph_primary="Du har gått klart introduktionen.",
            paragraph_secondary="Erbjudandet gäller i sju dagar.",
            cta_label="Visa erbjudandet",
            footer_note="Du får det här för att du gick introduktionen.",
            footer_signature="Aveli",
            offer_url="https://example.invalid/erbjudande/abc",
            logo_url=LOGO_URL,
        ),
    }

    for name, email in rendered.items():
        assert email.html_body.count("<img") == 1, name
        assert f'<img src="{LOGO_URL}" alt="Aveli"' in email.html_body, name
        # Omit the optional block from both HTML and plain text.
        assert "border-radius:12px" not in email.html_body, name
        assert "Bilden på paketet visas i mailet." not in email.text_body, name

    # Check the exact invitation bytes here as well.
    assert len(rendered["invitation"].html_body) == 5115
    assert _sha256(rendered["invitation"].html_body) == INVITATION_HTML_SHA256
    assert _sha256(rendered["invitation"].text_body) == INVITATION_TEXT_SHA256


def test_campaign_email_carries_the_raw_key_art_on_top_and_escapes_its_alt() -> None:
    args = dict(
        subject="Nu öppnar jag paketet",
        recipient_greeting="Hej Anna",
        campaign_title="Pensionerad brevtitel",
        heading="Hej!",
        body="Här kommer det.",
        paragraph_secondary="Du hittar erbjudandet i appen.",
        cta_label="Visa erbjudandet",
        footer_note="Du får det här för att du är medlem.",
        footer_signature="Aveli",
        offer_url="https://example.invalid/erbjudande/abc",
        logo_url=LOGO_URL,
    )
    hero_url = "https://cdn.test/storage/v1/object/public/public-media/a/b.jpg"

    with_image = email_renderer.render_teacher_offer_campaign_email(
        **args,
        hero_image_url=hero_url,
        hero_image_alt='Paketet "Tarot" & co',
    )
    assert with_image.html_body.count("<img") == 2
    assert f'<img src="{hero_url}"' in with_image.html_body
    assert 'alt="Paketet &#34;Tarot&#34; &amp; co"' in with_image.html_body
    assert "Bilden på paketet visas i mailet." in with_image.text_body

    hero_at = with_image.html_body.index(hero_url)
    for later in ("Hej Anna", "Hej!", "Här kommer det."):
        assert hero_at < with_image.html_body.index(later), later
    assert "Pensionerad brevtitel" not in with_image.html_body
    # The card must start below the logo.
    assert with_image.html_body.index(LOGO_URL) < hero_at

    without_image = email_renderer.render_teacher_offer_campaign_email(**args)
    assert without_image.html_body.count("<img") == 1
    assert "Bilden på paketet visas i mailet." not in without_image.text_body
    # Only the image should change between these emails.
    assert without_image.subject == with_image.subject


def test_email_renderer_is_render_only_and_not_transport_or_frontend_authority() -> None:
    source = inspect.getsource(email_renderer)

    assert "resend" not in source.lower()
    assert "frontend_base_url" not in source
    assert "send_email" not in source


def test_email_templates_have_single_canonical_layout() -> None:
    template_dir = Path(email_renderer.__file__).resolve().parents[1] / "email_templates"

    assert (template_dir / "canonical_email.html").is_file()
    assert (template_dir / "canonical_email.txt").is_file()
    assert not (template_dir / "invitation_email.html").exists()
    assert not (template_dir / "invitation_email.txt").exists()
    assert not (template_dir / "reset_password.html").exists()


def test_password_reset_email_uses_canonical_branded_layout() -> None:
    rendered = email_renderer.render_password_reset_email(
        reset_url=RESET_URL,
        logo_url=LOGO_URL,
    )

    assert rendered.subject == "Återställ ditt Aveli-lösenord"
    assert rendered.text_body
    assert rendered.html_body
    assert RESET_URL in rendered.text_body
    assert rendered.html_body.count(RESET_URL) >= 4
    assert f'<img src="{LOGO_URL}" alt="Aveli"' in rendered.html_body
    assert "&Aring;terst&auml;ll ditt l&ouml;senord" in rendered.html_body
    assert "&Aring;terst&auml;ll l&ouml;senord" in rendered.html_body
    assert "Om du inte beg&auml;rde detta" in rendered.html_body


@pytest.mark.anyio("asyncio")
async def test_invitation_dispatch_uses_canonical_render_before_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent_payload: dict[str, object] = {}

    async def fake_send_email(**kwargs: object) -> email_service.EmailDeliveryResult:
        sent_payload.update(kwargs)
        return email_service.EmailDeliveryResult(mode="sent")

    monkeypatch.setattr(email_service, "send_email", fake_send_email)
    monkeypatch.setattr(email_service, "resolve_email_logo_url", lambda: LOGO_URL)
    monkeypatch.setattr(
        email_service.settings,
        "frontend_base_url",
        "https://example.invalid",
    )

    result = await email_service.send_invitation_email(
        to_email="student@example.com",
        token=" token with spaces ",
        required=True,
    )
    expected = _render_invitation()

    assert result.mode == "sent"
    assert sent_payload == {
        "to_email": "student@example.com",
        "subject": expected.subject,
        "text_body": expected.text_body,
        "html_body": expected.html_body,
        "required": True,
    }


LIVE_LESSON_TITLE = "Budskapskväll"
LIVE_LESSON_DESCRIPTION = "I kväll har Alex en budskapskväll till alla elever."
CLASSROOM_URL = "https://example.invalid/#/classrooms/8f2b1c4e"


def _render_live_lesson(**overrides: object) -> email_renderer.RenderedEmail:
    kwargs: dict[str, object] = {
        "subject": "Idag: Budskapskväll med Alex kl. 18:00",
        "title": LIVE_LESSON_TITLE,
        "heading": "Hej Example",
        "paragraph_primary": (
            "Idag kommer Alex ha en live lektion i Sångteknik och du är "
            "välkommen, live lektionen startar 18:00."
        ),
        "paragraph_secondary": (
            "Förbered dig innan med ett glas vatten, papper och penna. "
            "Sätt dig gärna på en lugn plats."
        ),
        "cta_label": "Gå till klassrummet",
        "footer_note": (
            "Du får det här mejlet för att du är anmäld till Sångteknik."
        ),
        "footer_signature": "Vi ses på lektionen\nLisa",
        "classroom_url": CLASSROOM_URL,
        "logo_url": LOGO_URL,
    }
    kwargs.update(overrides)
    return email_renderer.render_live_lesson_email(**kwargs)  # type: ignore[arg-type]


def test_live_lesson_title_stands_where_the_eyebrow_stood() -> None:
    rendered = _render_live_lesson()

    assert f">{LIVE_LESSON_TITLE}</p>" in rendered.html_body
    # The eyebrow block is not rendered at all — not emptied, not hidden.
    assert "text-transform:uppercase" not in rendered.html_body
    assert "LIVELEKTION" not in rendered.html_body
    assert rendered.text_body.startswith(f"{LIVE_LESSON_TITLE}\n\nHej Example\n")


def test_live_lesson_description_is_its_own_block_in_both_bodies() -> None:
    rendered = _render_live_lesson(description=LIVE_LESSON_DESCRIPTION)

    assert LIVE_LESSON_DESCRIPTION in rendered.html_body
    # The Outlook-safe marker: a 3px background cell, not a `border-left`.
    assert "width:3px" in rendered.html_body
    assert "padding-left:14px" in rendered.html_body
    # Between the lesson paragraph and the preparation sentence, in both.
    assert rendered.html_body.index(LIVE_LESSON_DESCRIPTION) > (
        rendered.html_body.index("live lektionen startar 18:00.")
    )
    assert rendered.html_body.index(LIVE_LESSON_DESCRIPTION) < (
        rendered.html_body.index("Förbered dig innan")
    )
    assert f"\n\n{LIVE_LESSON_DESCRIPTION}\n\n" in rendered.text_body


def test_live_lesson_without_a_description_renders_no_block_at_all() -> None:
    without = _render_live_lesson()
    with_description = _render_live_lesson(description=LIVE_LESSON_DESCRIPTION)

    assert "padding-left:14px" not in without.html_body
    assert "width:3px" not in without.html_body
    assert len(without.html_body) < len(with_description.html_body)
    # The two paragraphs meet with a single blank line, as they did before the
    # block existed.
    assert (
        "live lektionen startar 18:00.\n\nFörbered dig innan"
    ) in without.text_body


def test_live_lesson_description_is_escaped_and_keeps_the_teachers_breaks() -> None:
    rendered = _render_live_lesson(
        description="Ta med <penna>\nOch papper\n\n\n\nVi ses!",
    )

    assert "&lt;penna&gt;" in rendered.html_body
    assert "<penna>" not in rendered.html_body
    assert "Ta med &lt;penna&gt;<br>Och papper<br><br>Vi ses!" in rendered.html_body
    # A run of blank lines collapses to one in both bodies, so a pasted text
    # cannot push the button below the fold.
    assert "Ta med <penna>\nOch papper\n\nVi ses!" in rendered.text_body


def test_live_lesson_requires_a_title() -> None:
    with pytest.raises(ValueError):
        _render_live_lesson(title="   ")


INTRO_COURSE_HTML_SHA256 = (
    "0d072214ed4bcd580619aabc526cb63f95c2d4c71bb51fe77cf4a191a3bd0954"
)
INTRO_COURSE_TEXT_SHA256 = (
    "586797f03ace2f870c38048712b8fc1eea23181795aa4c73edc86ba05be975eb"
)


def _render_intro_course(**overrides: object) -> email_renderer.RenderedEmail:
    kwargs: dict[str, object] = {
        "subject": "Stilla morgnar – nästa lektion är öppen",
        "title": "Andas <lugnt>",
        "card_lines": ["Första steget", "Maria <Exempel>"],
        "heading": "Hej Anna",
        "paragraph_primary": "Nu är nästa lektion med Maria Exempel öppen för dig.",
        "paragraph_secondary": (
            "Lektionen finns i appen, och du tar den när det passar dig."
        ),
        "cta_label": "Öppna lektionen",
        "cta_url": "https://example.invalid/#/lesson/00000000-0000-4000-8000-000000000002",
        "footer_note": (
            "Du får det här mejlet för att du har börjat en introkurs i Aveli."
        ),
        "unsubscribe_label": "Avsluta mejlen om introkurser",
        "unsubscribe_url": "https://example.invalid/api/communication/email-unsubscribe?t=abc",
        "footer_signature": "Vänliga hälsningar\nRobin och Alex Ownerhjälm",
        "logo_url": LOGO_URL,
    }
    kwargs.update(overrides)
    return email_renderer.render_intro_course_email(**kwargs)  # type: ignore[arg-type]


def test_intro_course_email_without_card_links_is_byte_identical() -> None:
    rendered = _render_intro_course()

    assert _sha256(rendered.html_body) == INTRO_COURSE_HTML_SHA256
    assert _sha256(rendered.text_body) == INTRO_COURSE_TEXT_SHA256
    assert _render_intro_course(card_links=()) == rendered


def test_intro_course_card_links_are_escaped_links_before_the_lines() -> None:
    first_url = "https://example.invalid/#/lesson/a?x=1&y=2"
    second_url = "https://example.invalid/#/lesson/b"
    rendered = _render_intro_course(
        card_lines=["Och en kurs till."],
        card_links=[
            ("Kurs <1> med Maria: Lektion", first_url),
            ("Kurs 2 med Karin: Andas", second_url),
        ],
    )

    link = (
        '<a href="https://example.invalid/#/lesson/a?x=1&amp;y=2" style="color:{};'
        'text-decoration:underline;">Kurs &lt;1&gt; med Maria: Lektion</a>'
    ).format(email_renderer.CANONICAL_EMAIL_THEME.link)
    assert link in rendered.html_body
    assert "Kurs <1>" not in rendered.html_body
    html = rendered.html_body
    assert html.index(link) < html.index(second_url) < html.index("Och en kurs till.")
    assert (
        f"Kurs <1> med Maria: Lektion\n{first_url}\n\n"
        f"Kurs 2 med Karin: Andas\n{second_url}\n\n"
        "Och en kurs till."
    ) in rendered.text_body
    for broken in (("", first_url), ("Kurs 2", "  ")):
        with pytest.raises(ValueError):
            _render_intro_course(card_links=[broken])
