from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from markupsafe import Markup, escape

from .email_templates import render_template


@dataclass(frozen=True)
class RenderedEmail:
    subject: str
    text_body: str
    html_body: str


@dataclass(frozen=True)
class EmailTheme:
    body_background: str = "#f8f9f7"
    body_text: str = "#2f3e34"
    body_text_muted: str = "#47564c"
    body_text_subtle: str = "#6b776e"
    footer_text: str = "#7a857d"
    footer_signature: str = "#9aa39c"
    footer_border: str = "#e7ece4"
    footer_background: str = "#f8f9f7"
    link: str = "#5f4ee8"
    card_background: str = "#ffffff"
    card_shadow: str = "0 18px 42px rgba(47,62,52,0.12)"
    primary: str = "#2EC4B6"
    accent: str = "#7B61FF"
    cta_text: str = "#ffffff"
    eyebrow: str = "#55715f"
    font_family: str = "Arial,Helvetica,sans-serif"
    outer_padding: str = "36px 16px"
    container_max_width: str = "600px"
    logo_margin_bottom: str = "22px"
    logo_height: str = "40"
    card_radius: str = "16px"
    top_bar_height: str = "6px"
    card_body_padding: str = "38px 34px 34px"
    footer_padding: str = "24px 34px 30px"
    cta_radius: str = "999px"
    cta_padding: str = "14px 28px"
    cta_vml_height: str = "48px"
    eyebrow_letter_spacing: str = "0.08em"
    # Subtract the padding on both sides from the card width.
    hero_image_width: str = "532"
    hero_image_radius: str = "12px"
    # Show the package link beneath the cropped campaign image.
    hero_facts_background: str = "#FFF9EA"
    hero_facts_text: str = "#332214"


@dataclass(frozen=True)
class EmailButton:
    label_text: str
    label_html: Markup
    url: str
    width: str = "190px"


@dataclass(frozen=True)
class FallbackLinkBlock:
    intro_text: str
    intro_html: Markup
    url: str


@dataclass(frozen=True)
class EmailFooter:
    note_text: str
    note_html: Markup
    signature_text: str
    signature_html: Markup


@dataclass(frozen=True)
class TextEmailContent:
    heading: str
    paragraph: str
    action_intro: str
    action_url: str
    footer_note: str
    signature: str
    # Optional blocks, absent for every email that had none before them: the
    # plain-text template renders nothing at all when they are `None`, which
    # is what keeps the invitation and password-reset bodies byte-identical.
    title: str | None = None
    description: str | None = None
    # Indicate the image in the plain text version of the email.
    hero_image_note: str | None = None
    paragraph_after_action: str | None = None


@dataclass(frozen=True)
class BrandedEmailContent:
    document_title: str
    subject: str
    logo_url: str
    logo_alt: str
    heading_html: Markup
    paragraph_primary_html: Markup
    paragraph_secondary_html: Markup
    cta: EmailButton
    fallback: FallbackLinkBlock
    footer: EmailFooter
    text: TextEmailContent
    # Three optional card blocks. Each renders only when it carries a value,
    # so an email that states none of them produces exactly the markup it
    # produced before they existed — the invitation and the password reset
    # still send `eyebrow_html` and nothing else, and are unchanged to the
    # byte. The live-lesson email is the inverse: a title where the eyebrow
    # was, and the Gathering's description as a block of its own.
    eyebrow_html: Markup | None = None
    title_html: Markup | None = None
    description_html: Markup | None = None
    hero_image_url: str | None = None
    hero_image_alt: str | None = None
    hero_facts_lines: tuple[str, ...] | None = None
    # Set the image height in pixels for the specified hero image width.
    hero_image_height: str | None = None
    # Long-form letters supply their own semantic paragraphs, headings and
    # lists. The default keeps every existing email's layout byte-identical.
    card_body_html: Markup | None = None
    explicit_language: bool = False
    hide_footer: bool = False
    price_html: Markup | None = None
    paragraph_after_cta_html: Markup | None = None
    repeat_cta: bool = False


CANONICAL_EMAIL_THEME = EmailTheme()


def email_eyebrow(value_html: str) -> Markup:
    return Markup(value_html)


def email_heading(value_html: str) -> Markup:
    return Markup(value_html)


def paragraph_stack(primary_html: str, secondary_html: str) -> tuple[Markup, Markup]:
    return Markup(primary_html), Markup(secondary_html)


def cta_button(
    *,
    label_text: str,
    url: str,
    label_html: str | None = None,
    width: str = "190px",
) -> EmailButton:
    return EmailButton(
        label_text=label_text,
        label_html=Markup(label_html or label_text),
        url=url,
        width=width,
    )


def fallback_link_block(
    *,
    intro_text: str,
    intro_html: str,
    url: str,
) -> FallbackLinkBlock:
    return FallbackLinkBlock(
        intro_text=intro_text,
        intro_html=Markup(intro_html),
        url=url,
    )


def email_footer(
    *,
    note_text: str,
    note_html: str,
    signature_text: str = "Aveli",
    signature_html: str | None = None,
) -> EmailFooter:
    return EmailFooter(
        note_text=note_text,
        note_html=Markup(note_html),
        signature_text=signature_text,
        signature_html=Markup(signature_html or signature_text),
    )


def render_branded_email(
    content: BrandedEmailContent,
    *,
    theme: EmailTheme = CANONICAL_EMAIL_THEME,
) -> RenderedEmail:
    html_body = render_template(
        "canonical_email.html",
        theme=theme,
        document_title=content.document_title,
        logo_url=content.logo_url,
        logo_alt=content.logo_alt,
        eyebrow_html=content.eyebrow_html,
        title_html=content.title_html,
        description_html=content.description_html,
        hero_image_url=content.hero_image_url,
        hero_image_alt=content.hero_image_alt,
        hero_facts_lines=content.hero_facts_lines,
        hero_image_height=content.hero_image_height,
        heading_html=content.heading_html,
        card_body_html=content.card_body_html,
        explicit_language=content.explicit_language,
        hide_footer=content.hide_footer,
        paragraph_primary_html=content.paragraph_primary_html,
        paragraph_secondary_html=content.paragraph_secondary_html,
        price_html=content.price_html,
        paragraph_after_cta_html=content.paragraph_after_cta_html,
        repeat_cta=content.repeat_cta,
        cta=content.cta,
        fallback=content.fallback,
        footer=content.footer,
    )
    text_body = render_template(
        "canonical_email.txt",
        text=content.text,
    )
    return RenderedEmail(
        subject=content.subject,
        text_body=text_body,
        html_body=html_body,
    )


def render_invitation_email(*, invitation_url: str, logo_url: str) -> RenderedEmail:
    normalized_url = str(invitation_url or "").strip()
    normalized_logo_url = str(logo_url or "").strip()
    if not normalized_url or not normalized_logo_url:
        raise ValueError("Invitation email requires an invitation URL and logo URL")

    paragraph_primary_html, paragraph_secondary_html = paragraph_stack(
        "En l&auml;rare har bjudit in dig till Aveli. H&auml;r kan du skapa ditt konto och komma vidare till den"
        " &aring;tkomst som har delats med dig.",
        "Ta det i din takt. L&auml;nken tar dig direkt till kontoskapandet.",
    )
    footer = email_footer(
        note_text="Om du inte förväntade dig detta mail kan du ignorera det.",
        note_html="Om du inte f&ouml;rv&auml;ntade dig detta mail kan du ignorera det.",
    )
    cta = cta_button(
        label_text="Skapa ditt konto",
        url=normalized_url,
    )
    fallback = fallback_link_block(
        intro_text=(
            "Om knappen inte fungerar kan du kopiera och klistra in länken "
            "i din webbläsare:"
        ),
        intro_html=(
            "Om knappen inte fungerar kan du kopiera och klistra in l&auml;nken "
            "i din webbl&auml;sare:"
        ),
        url=normalized_url,
    )
    text = TextEmailContent(
        heading="Du har blivit inbjuden till Aveli",
        paragraph=(
            "En lärare har bjudit in dig till Aveli. Här kan du skapa ditt "
            "konto och komma vidare till den åtkomst som har delats med dig."
        ),
        action_intro=(
            "Ta det i din takt. Öppna länken nedan för att skapa ditt konto:"
        ),
        action_url=normalized_url,
        footer_note=footer.note_text,
        signature=footer.signature_text,
    )

    return render_branded_email(
        BrandedEmailContent(
            document_title="Din Aveli-inbjudan",
            subject="Din Aveli-inbjudan",
            logo_url=normalized_logo_url,
            logo_alt="Aveli",
            eyebrow_html=email_eyebrow("Aveli"),
            heading_html=email_heading("Du har blivit inbjuden till Aveli"),
            paragraph_primary_html=paragraph_primary_html,
            paragraph_secondary_html=paragraph_secondary_html,
            cta=cta,
            fallback=fallback,
            footer=footer,
            text=text,
        )
    )


def render_password_reset_email(*, reset_url: str, logo_url: str) -> RenderedEmail:
    normalized_url = str(reset_url or "").strip()
    normalized_logo_url = str(logo_url or "").strip()
    if not normalized_url or not normalized_logo_url:
        raise ValueError("Password reset email requires a reset URL and logo URL")

    paragraph_primary_html, paragraph_secondary_html = paragraph_stack(
        "Vi fick en beg&auml;ran om att &aring;terst&auml;lla l&ouml;senordet till ditt Aveli-konto.",
        "Anv&auml;nd l&auml;nken nedan f&ouml;r att v&auml;lja ett nytt l&ouml;senord. L&auml;nken g&auml;ller i 10"
        " minuter.",
    )
    footer = email_footer(
        note_text="Om du inte begärde detta kan du ignorera det här mailet.",
        note_html="Om du inte beg&auml;rde detta kan du ignorera det h&auml;r mailet.",
    )
    cta = cta_button(
        label_text="Återställ lösenord",
        label_html="&Aring;terst&auml;ll l&ouml;senord",
        url=normalized_url,
    )
    fallback = fallback_link_block(
        intro_text=(
            "Om knappen inte fungerar kan du kopiera och klistra in länken "
            "i din webbläsare:"
        ),
        intro_html=(
            "Om knappen inte fungerar kan du kopiera och klistra in l&auml;nken "
            "i din webbl&auml;sare:"
        ),
        url=normalized_url,
    )
    text = TextEmailContent(
        heading="Återställ ditt lösenord",
        paragraph=(
            "Vi fick en begäran om att återställa lösenordet till ditt "
            "Aveli-konto."
        ),
        action_intro=(
            "Använd länken nedan för att välja ett nytt lösenord. Länken "
            "gäller i 10 minuter:"
        ),
        action_url=normalized_url,
        footer_note=footer.note_text,
        signature=footer.signature_text,
    )

    return render_branded_email(
        BrandedEmailContent(
            document_title="Återställ ditt Aveli-lösenord",
            subject="Återställ ditt Aveli-lösenord",
            logo_url=normalized_logo_url,
            logo_alt="Aveli",
            eyebrow_html=email_eyebrow("Aveli"),
            heading_html=email_heading("&Aring;terst&auml;ll ditt l&ouml;senord"),
            paragraph_primary_html=paragraph_primary_html,
            paragraph_secondary_html=paragraph_secondary_html,
            cta=cta,
            fallback=fallback,
            footer=footer,
            text=text,
        )
    )


# Three or more newlines in a row collapse to two. A description pasted out of
# a document arrives with whatever spacing the document had, and a run of blank
# lines pushes the button below the fold without saying anything.
_BLANK_LINE_RUN = re.compile(r"\n{3,}")


def live_lesson_description_html(description: str) -> Markup:
    """The teacher's own text, as markup.

    Escaped first — this is the one value in the email that neither the text
    catalog nor this module wrote, so it is treated as text and never as
    markup. Newlines become `<br>` because the teacher typed them and they are
    the only formatting the field carries.
    """
    collapsed = _BLANK_LINE_RUN.sub("\n\n", description)
    return Markup("<br>").join(escape(line) for line in collapsed.split("\n"))


def live_lesson_description_text(description: str) -> str:
    """The same text for the plain-text body: the teacher's own line breaks,
    with the same run-of-blank-lines collapse so both bodies say one thing."""
    return _BLANK_LINE_RUN.sub("\n\n", description)


def render_live_lesson_email(
    *,
    subject: str,
    title: str,
    heading: str,
    paragraph_primary: str,
    paragraph_secondary: str,
    cta_label: str,
    footer_note: str,
    footer_signature: str,
    classroom_url: str,
    logo_url: str,
    description: str | None = None,
) -> RenderedEmail:
    normalized_url = str(classroom_url or "").strip()
    normalized_logo_url = str(logo_url or "").strip()
    if not normalized_url or not normalized_logo_url:
        raise ValueError("Live lesson email requires a classroom URL and logo URL")

    required_texts = {
        "subject": subject,
        "title": title,
        "heading": heading,
        "paragraph_primary": paragraph_primary,
        "paragraph_secondary": paragraph_secondary,
        "cta_label": cta_label,
        "footer_note": footer_note,
        "footer_signature": footer_signature,
    }
    for field_name, value in required_texts.items():
        if not str(value or "").strip():
            raise ValueError(f"Live lesson email requires {field_name} text")

    normalized_description = str(description or "").strip() or None

    signature_html = Markup("<br>").join(
        escape(line) for line in footer_signature.split("\n")
    )
    paragraph_primary_html, paragraph_secondary_html = paragraph_stack(
        escape(paragraph_primary),
        escape(paragraph_secondary),
    )
    # The unsubscribe line (`live_lesson_email.footer_note`): why the reader
    # got the email, and where it is turned off.
    footer = email_footer(
        note_text=footer_note,
        note_html=str(escape(footer_note)),
        signature_text=footer_signature,
        signature_html=signature_html,
    )
    cta = cta_button(
        label_text=cta_label,
        label_html=str(escape(cta_label)),
        url=normalized_url,
    )
    fallback = fallback_link_block(
        intro_text=(
            "Om knappen inte fungerar kan du kopiera och klistra in länken "
            "i din webbläsare:"
        ),
        intro_html=(
            "Om knappen inte fungerar kan du kopiera och klistra in l&auml;nken "
            "i din webbl&auml;sare:"
        ),
        url=normalized_url,
    )
    text = TextEmailContent(
        heading=heading,
        paragraph=paragraph_primary,
        action_intro=paragraph_secondary,
        action_url=normalized_url,
        footer_note=footer_note,
        signature=footer_signature,
        title=title,
        description=(
            live_lesson_description_text(normalized_description)
            if normalized_description
            else None
        ),
    )

    return render_branded_email(
        BrandedEmailContent(
            document_title=subject,
            subject=subject,
            logo_url=normalized_logo_url,
            logo_alt="Aveli",
            title_html=Markup(escape(title)),
            description_html=(
                live_lesson_description_html(normalized_description)
                if normalized_description
                else None
            ),
            heading_html=email_heading(str(escape(heading))),
            paragraph_primary_html=paragraph_primary_html,
            paragraph_secondary_html=paragraph_secondary_html,
            cta=cta,
            fallback=fallback,
            footer=footer,
            text=text,
        )
    )


_CAMPAIGN_LINK = re.compile(r"(?i)\bhttps?://[^\s<>\"']+")
_LINK_TRAILING_PUNCTUATION = ".,;:!?)"


def campaign_body_html(body: str, *, link_color: str) -> Markup:
    collapsed = _BLANK_LINE_RUN.sub("\n\n", body)
    rendered_lines: list[Markup] = []
    for line in collapsed.split("\n"):
        cursor = 0
        parts: list[Markup] = []
        for match in _CAMPAIGN_LINK.finditer(line):
            url = match.group(0)
            trailing = ""
            while url and url[-1] in _LINK_TRAILING_PUNCTUATION:
                trailing = url[-1] + trailing
                url = url[:-1]
            if not url:
                continue
            parts.append(escape(line[cursor:match.start()]))
            safe_url = escape(url)
            parts.append(
                Markup('<a href="{url}" style="color:{color};text-decoration:underline;">{url}</a>').format(
                    url=safe_url,
                    color=link_color,
                )
            )
            if trailing:
                parts.append(escape(trailing))
            cursor = match.end()
        parts.append(escape(line[cursor:]))
        rendered_lines.append(Markup("").join(parts))
    return Markup("<br>").join(rendered_lines)


def campaign_body_text(body: str) -> str:
    """The same body for the plain-text part, with the same blank-line
    collapse so the two bodies say one thing. Links need no treatment here:
    a text body has no markup to be confused with."""
    return _BLANK_LINE_RUN.sub("\n\n", body)


def _displayed_height(size: Sequence[int] | None, display_width: str) -> str | None:
    """The image's height in pixels at `display_width`, or `None` if unknown.

    Rounded to whole pixels: 1600 x 912 at 532 px wide gives "303".
    """
    try:
        if size is None:
            return None
        width, height = (int(value) for value in size)
        target = int(str(display_width).strip())
        if width <= 0 or height <= 0 or target <= 0:
            return None
        return str(round(target * height / width))
    except (TypeError, ValueError):
        return None


def render_teacher_offer_campaign_email(
    *,
    subject: str,
    recipient_greeting: str | None = None,
    campaign_title: str | None = None,
    heading: str,
    body: str,
    paragraph_secondary: str,
    cta_label: str,
    footer_note: str,
    footer_signature: str,
    offer_url: str,
    logo_url: str,
    hero_image_url: str | None = None,
    hero_image_alt: str | None = None,
    price_text: str | None = None,
    education_text: str | None = None,
    price_breakdown: dict[str, str | None] | None = None,
    unsubscribe_url: str | None = None,
    hero_facts_lines: Sequence[str] | None = None,
    hero_image_size: tuple[int, int] | None = None,
    theme: EmailTheme = CANONICAL_EMAIL_THEME,
) -> RenderedEmail:
    normalized_url = str(offer_url or "").strip()
    normalized_hero_url = str(hero_image_url or "").strip() or None
    normalized_logo_url = str(logo_url or "").strip()
    if not normalized_url or not normalized_logo_url:
        raise ValueError("Campaign email requires an offer URL and logo URL")
    if isinstance(hero_facts_lines, str):
        hero_facts_lines = (hero_facts_lines,)
    normalized_facts_lines = tuple(
        line for line in (str(item or "").strip() for item in (hero_facts_lines or ())) if line
    ) or None
    hero_image_height = _displayed_height(hero_image_size, theme.hero_image_width)

    required_texts = {
        "subject": subject,
        "recipient_greeting": recipient_greeting or "Hej",
        "heading": heading,
        "body": body,
        "paragraph_secondary": paragraph_secondary,
        "cta_label": cta_label,
        "footer_note": footer_note,
        "footer_signature": footer_signature,
    }
    for field_name, value in required_texts.items():
        if not str(value or "").strip():
            raise ValueError(f"Campaign email requires {field_name} text")

    signature_html = Markup("<br>").join(
        escape(line) for line in footer_signature.split("\n")
    )
    note_text = footer_note
    note_html = escape(footer_note)
    if unsubscribe_url:
        note_text += f"\nAvregistrera mig från erbjudandemejl: {unsubscribe_url}"
        note_html += Markup('<br><a href="{}">Avregistrera mig från erbjudandemejl</a>').format(unsubscribe_url)
    footer = email_footer(
        note_text=note_text,
        note_html=str(note_html),
        signature_text=footer_signature,
        signature_html=signature_html,
    )
    cta = cta_button(
        label_text=cta_label,
        label_html=str(escape(cta_label)),
        url=normalized_url,
        width="320px",
    )
    fallback = fallback_link_block(
        intro_text=(
            "Om knappen inte fungerar kan du kopiera och klistra in länken "
            "i din webbläsare:"
        ),
        intro_html=(
            "Om knappen inte fungerar kan du kopiera och klistra in l&auml;nken "
            "i din webbl&auml;sare:"
        ),
        url=normalized_url,
    )
    greeting = str(recipient_greeting or "Hej").strip() or "Hej"
    intro, _, remaining_body = campaign_body_text(body).strip().partition("\n\n")
    membership_highlight = (
        "Nu ingår medlemskap under hela utbildningen i paketet."
        if education_text else None
    )
    text = TextEmailContent(
        heading=heading,
        paragraph=intro,
        action_intro="\n\n".join(part for part in (price_text, membership_highlight, cta_label) if part),
        action_url=normalized_url,
        paragraph_after_action="\n\n".join(
            part for part in (remaining_body, education_text, paragraph_secondary,
                              f"{cta_label}\n{normalized_url}") if part
        ),
        footer_note=note_text,
        signature=footer_signature,
        title=greeting,
        hero_image_note=(
            "Bilden på paketet visas i mailet." if normalized_hero_url else None
        ),
    )

    if price_breakdown:
        price_html = Markup('<strong style="font-size:20px;line-height:28px;">{}</strong>').format(price_breakdown['headline'])
        price_html += Markup('<br><span style="font-size:13px;line-height:20px;"><em>{}</em></span>').format(price_breakdown['calculation'])
        if price_breakdown.get('saving'):
            price_html += Markup('<br><strong style="font-size:18px;line-height:26px;">{}</strong>').format(price_breakdown['saving'])
        if membership_highlight:
            price_html += Markup('<br><br><strong>{}</strong>').format(membership_highlight)
    else:
        price_html = (Markup("<br><br>").join(
            Markup("<strong>{}</strong>").format(part)
            for part in (price_text, membership_highlight) if part
        ) if price_text or membership_highlight else None)

    return render_branded_email(
        BrandedEmailContent(
            document_title=subject,
            subject=subject,
            logo_url=normalized_logo_url,
            logo_alt="Aveli",
            title_html=Markup(escape(greeting)),
            hero_image_url=normalized_hero_url,
            hero_facts_lines=normalized_facts_lines if normalized_hero_url else None,
            hero_image_height=(
                hero_image_height if normalized_hero_url and normalized_facts_lines else None
            ),
            # Escape the teacher's title before using it as alt text.
            hero_image_alt=(
                str(hero_image_alt or "").strip() or "Erbjudandets bild"
                if normalized_hero_url
                else None
            ),
            heading_html=email_heading(str(escape(heading))),
            paragraph_primary_html=campaign_body_html(
                intro,
                link_color=theme.link,
            ),
            price_html=price_html,
            repeat_cta=True,
            explicit_language=bool(education_text),
            paragraph_after_cta_html=campaign_body_html(
                "\n\n".join(part for part in (remaining_body, education_text) if part),
                link_color=theme.link,
            ),
            paragraph_secondary_html=Markup(escape(paragraph_secondary)),
            cta=cta,
            fallback=fallback,
            footer=footer,
            text=text,
        ),
        theme=theme,
    )


def intro_offer_card_html(course_titles: list[str], price_line: str) -> Markup:
    """The offer card's body: the included courses, one per line, then the
    price line. Course titles are the teacher's own data — escaped, never
    markup. The price line arrives resolved from the text catalog."""
    lines = [escape(title) for title in course_titles]
    lines.append(escape(price_line))
    return Markup("<br>").join(lines)


def intro_offer_card_text(course_titles: list[str], price_line: str) -> str:
    """The same card for the plain-text body, so both bodies say one thing."""
    return "\n".join([*course_titles, price_line])


def render_intro_offer_email(
    *,
    subject: str,
    offer_title: str,
    course_titles: list[str],
    price_line: str,
    heading: str,
    paragraph_primary: str,
    paragraph_secondary: str,
    cta_label: str,
    footer_note: str,
    footer_signature: str,
    offer_url: str,
    logo_url: str,
    education_text: str | None = None,
    unsubscribe_url: str | None = None,
) -> RenderedEmail:
    normalized_url = str(offer_url or "").strip()
    normalized_logo_url = str(logo_url or "").strip()
    if not normalized_url or not normalized_logo_url:
        raise ValueError("Intro offer email requires an offer URL and logo URL")

    required_texts = {
        "subject": subject,
        "offer_title": offer_title,
        "price_line": price_line,
        "heading": heading,
        "paragraph_primary": paragraph_primary,
        "paragraph_secondary": paragraph_secondary,
        "cta_label": cta_label,
        "footer_note": footer_note,
        "footer_signature": footer_signature,
    }
    for field_name, value in required_texts.items():
        if not str(value or "").strip():
            raise ValueError(f"Intro offer email requires {field_name} text")
    normalized_courses = [
        str(title).strip() for title in course_titles if str(title or "").strip()
    ]
    if not normalized_courses:
        raise ValueError("Intro offer email requires at least one course title")

    signature_html = Markup("<br>").join(
        escape(line) for line in footer_signature.split("\n")
    )
    paragraph_primary_html, paragraph_secondary_html = paragraph_stack(
        escape(paragraph_primary),
        escape(paragraph_secondary),
    )
    note_text = footer_note
    note_html = escape(footer_note)
    if unsubscribe_url:
        note_text += f"\nAvregistrera mig från erbjudandemejl: {unsubscribe_url}"
        note_html += Markup('<br><a href="{}">Avregistrera mig från erbjudandemejl</a>').format(unsubscribe_url)
    footer = email_footer(
        note_text=note_text,
        note_html=str(note_html),
        signature_text=footer_signature,
        signature_html=signature_html,
    )
    cta = cta_button(
        label_text=cta_label,
        label_html=str(escape(cta_label)),
        url=normalized_url,
    )
    fallback = fallback_link_block(
        intro_text=(
            "Om knappen inte fungerar kan du kopiera och klistra in länken "
            "i din webbläsare:"
        ),
        intro_html=(
            "Om knappen inte fungerar kan du kopiera och klistra in l&auml;nken "
            "i din webbl&auml;sare:"
        ),
        url=normalized_url,
    )
    text = TextEmailContent(
        heading=heading,
        paragraph=paragraph_primary,
        action_intro=paragraph_secondary,
        action_url=normalized_url,
        footer_note=note_text,
        signature=footer_signature,
        title=offer_title,
        description=intro_offer_card_text(normalized_courses, price_line) + ("\n"+education_text if education_text else ""),
    )

    return render_branded_email(
        BrandedEmailContent(
            document_title=subject,
            subject=subject,
            logo_url=normalized_logo_url,
            logo_alt="Aveli",
            title_html=Markup(escape(offer_title)),
            description_html=intro_offer_card_html(normalized_courses, price_line) + (Markup("<br><br>{}").format(Markup("<br>").join(escape(line) for line in education_text.splitlines())) if education_text else Markup("")),
            explicit_language=bool(education_text),
            heading_html=email_heading(str(escape(heading))),
            paragraph_primary_html=paragraph_primary_html,
            paragraph_secondary_html=paragraph_secondary_html,
            cta=cta,
            fallback=fallback,
            footer=footer,
            text=text,
        )
    )


def render_intro_course_email(
    *,
    subject: str,
    title: str,
    card_lines: list[str],
    heading: str,
    paragraph_primary: str,
    paragraph_secondary: str,
    cta_label: str,
    cta_url: str,
    footer_note: str,
    unsubscribe_label: str,
    unsubscribe_url: str,
    footer_signature: str,
    logo_url: str,
    card_links: Sequence[tuple[str, str]] = (),
) -> RenderedEmail:
    normalized_cta_url = str(cta_url or "").strip()
    normalized_unsubscribe_url = str(unsubscribe_url or "").strip()
    normalized_logo_url = str(logo_url or "").strip()
    if not (
        normalized_cta_url and normalized_unsubscribe_url and normalized_logo_url
    ):
        raise ValueError(
            "Intro course email requires a link, an unsubscribe URL and a logo URL"
        )

    required_texts = {
        "subject": subject,
        "title": title,
        "heading": heading,
        "paragraph_primary": paragraph_primary,
        "paragraph_secondary": paragraph_secondary,
        "cta_label": cta_label,
        "footer_note": footer_note,
        "unsubscribe_label": unsubscribe_label,
        "footer_signature": footer_signature,
    }
    for field_name, value in required_texts.items():
        if not str(value or "").strip():
            raise ValueError(f"Intro course email requires {field_name} text")
    normalized_card_lines = [
        str(line).strip() for line in card_lines if str(line or "").strip()
    ]
    normalized_card_links = [
        (str(line or "").strip(), str(url or "").strip()) for line, url in card_links
    ]
    for line, url in normalized_card_links:
        if not line or not url:
            raise ValueError("Intro course email card link requires a line and a URL")

    signature_html = Markup("<br>").join(
        escape(line) for line in footer_signature.split("\n")
    )
    note_html = escape(footer_note) + Markup(
        '<br><a href="{}" style="color:{};text-decoration:underline;">{}</a>'
    ).format(
        normalized_unsubscribe_url,
        CANONICAL_EMAIL_THEME.link,
        unsubscribe_label,
    )
    paragraph_primary_html, paragraph_secondary_html = paragraph_stack(
        escape(paragraph_primary),
        escape(paragraph_secondary),
    )
    footer = email_footer(
        note_text=footer_note,
        note_html=str(note_html),
        signature_text=footer_signature,
        signature_html=signature_html,
    )
    cta = cta_button(
        label_text=cta_label,
        label_html=str(escape(cta_label)),
        url=normalized_cta_url,
    )
    fallback = fallback_link_block(
        intro_text=(
            "Om knappen inte fungerar kan du kopiera och klistra in länken "
            "i din webbläsare:"
        ),
        intro_html=(
            "Om knappen inte fungerar kan du kopiera och klistra in l&auml;nken "
            "i din webbl&auml;sare:"
        ),
        url=normalized_cta_url,
    )
    text = TextEmailContent(
        heading=heading,
        paragraph=paragraph_primary,
        action_intro=paragraph_secondary,
        action_url=normalized_cta_url,
        footer_note=(
            f"{footer_note}\n{unsubscribe_label}: {normalized_unsubscribe_url}"
        ),
        signature=footer_signature,
        title=title,
        description=(
            "\n\n".join(
                [f"{line}\n{url}" for line, url in normalized_card_links]
                + normalized_card_lines
            )
            if normalized_card_links
            else "\n".join(normalized_card_lines) or None
        ),
    )
    card_html = [
        Markup('<a href="{}" style="color:{};text-decoration:underline;">{}</a>').format(
            url,
            CANONICAL_EMAIL_THEME.link,
            line,
        )
        for line, url in normalized_card_links
    ] + [escape(line) for line in normalized_card_lines]
    # Link lines stand a blank line apart, as in the plain text, so each is a
    # tap target of its own on a phone. Without links the card is unchanged.
    card_separator = Markup("<br><br>") if normalized_card_links else Markup("<br>")

    return render_branded_email(
        BrandedEmailContent(
            document_title=subject,
            subject=subject,
            logo_url=normalized_logo_url,
            logo_alt="Aveli",
            title_html=Markup(escape(title)),
            description_html=card_separator.join(card_html) if card_html else None,
            heading_html=email_heading(str(escape(heading))),
            paragraph_primary_html=paragraph_primary_html,
            paragraph_secondary_html=paragraph_secondary_html,
            cta=cta,
            fallback=fallback,
            footer=footer,
            text=text,
        )
    )


def render_credential_issued_email(
    *,
    subject: str,
    body: str,
    cta_label: str,
    profile_url: str | None = None,
    action_url: str | None = None,
    logo_url: str,
) -> RenderedEmail:
    normalized_url = str(action_url or profile_url or "").strip()
    normalized_logo_url = str(logo_url or "").strip()
    if not normalized_url or not normalized_logo_url:
        raise ValueError("Credential email requires an action URL and logo URL")
    for field_name, value in {"subject": subject, "body": body, "cta_label": cta_label}.items():
        if not str(value or "").strip():
            raise ValueError(f"Credential email requires {field_name} text")

    blocks = [block for block in str(body).split("\n\n")]
    if len(blocks) != 5:
        raise ValueError("Credential email body must carry its five blocks")
    greeting, passed_sentence, card, badge_sentence, closing = blocks
    card_lines = [line.strip() for line in card.split("\n") if line.strip()]
    if len(card_lines) < 2:
        raise ValueError("Credential email card must carry a title and its facts")
    closing_lines = [line.strip() for line in closing.split("\n") if line.strip()]
    if len(closing_lines) != 2:
        raise ValueError("Credential email closing must carry two lines")
    footer_note, signature = closing_lines

    paragraph_primary_html, paragraph_secondary_html = paragraph_stack(
        escape(passed_sentence.strip()),
        escape(badge_sentence.strip()),
    )
    description_html = Markup("<br>").join(escape(line) for line in card_lines[1:])
    footer = email_footer(
        note_text=footer_note,
        note_html=str(escape(footer_note)),
        signature_text=signature,
        signature_html=str(escape(signature)),
    )
    cta = cta_button(
        label_text=cta_label,
        label_html=str(escape(cta_label)),
        url=normalized_url,
    )
    fallback = fallback_link_block(
        intro_text=(
            "Om knappen inte fungerar kan du kopiera och klistra in länken "
            "i din webbläsare:"
        ),
        intro_html=(
            "Om knappen inte fungerar kan du kopiera och klistra in l&auml;nken "
            "i din webbl&auml;sare:"
        ),
        url=normalized_url,
    )
    text = TextEmailContent(
        heading=greeting.strip(),
        paragraph=passed_sentence.strip(),
        action_intro=badge_sentence.strip(),
        action_url=normalized_url,
        footer_note=footer_note,
        signature=signature,
        title=card_lines[0],
        description="\n".join(card_lines[1:]),
    )
    rendered = render_branded_email(
        BrandedEmailContent(
            document_title=subject,
            subject=subject,
            logo_url=normalized_logo_url,
            logo_alt="Aveli",
            title_html=Markup(escape(card_lines[0])),
            description_html=description_html,
            heading_html=email_heading(str(escape(greeting.strip()))),
            paragraph_primary_html=paragraph_primary_html,
            paragraph_secondary_html=paragraph_secondary_html,
            cta=cta,
            fallback=fallback,
            footer=footer,
            text=text,
        )
    )
    # The text body is the contract's body, not the frame's composition.
    return RenderedEmail(subject=rendered.subject, text_body=str(body), html_body=rendered.html_body)


def render_membership_payment_failed_email(
    *,
    subject: str,
    heading: str,
    paragraph_primary: str,
    paragraph_secondary: str,
    cta_label: str,
    invoice_url: str,
    support_line: str,
    footer_signature: str,
    logo_url: str,
    portal_line: str | None = None,
    portal_link_label: str | None = None,
    portal_url: str | None = None,
) -> RenderedEmail:
    normalized_invoice_url = str(invoice_url or "").strip()
    normalized_logo_url = str(logo_url or "").strip()
    if not normalized_invoice_url or not normalized_logo_url:
        raise ValueError(
            "Membership payment failed email requires an invoice URL and a logo URL"
        )
    required_texts = {
        "subject": subject,
        "heading": heading,
        "paragraph_primary": paragraph_primary,
        "paragraph_secondary": paragraph_secondary,
        "cta_label": cta_label,
        "support_line": support_line,
        "footer_signature": footer_signature,
    }
    for field_name, value in required_texts.items():
        if not str(value or "").strip():
            raise ValueError(f"Membership payment failed email requires {field_name} text")

    normalized_portal_url = str(portal_url or "").strip()
    portal_parts = (
        str(portal_line or "").strip(),
        str(portal_link_label or "").strip(),
        normalized_portal_url,
    )
    with_portal = all(portal_parts)

    if with_portal:
        note_html = (
            escape(portal_parts[0])
            + Markup(
                ' <a href="{}" style="color:{};text-decoration:underline;">{}</a><br>'
            ).format(
                normalized_portal_url,
                CANONICAL_EMAIL_THEME.link,
                portal_parts[1],
            )
            + escape(support_line)
        )
        note_text = f"{portal_parts[0]} {normalized_portal_url}\n{support_line}"
    else:
        note_html = escape(support_line)
        note_text = support_line

    signature_html = Markup("<br>").join(
        escape(line) for line in footer_signature.split("\n")
    )
    paragraph_primary_html, paragraph_secondary_html = paragraph_stack(
        escape(paragraph_primary),
        escape(paragraph_secondary),
    )
    footer = email_footer(
        note_text=note_text,
        note_html=str(note_html),
        signature_text=footer_signature,
        signature_html=signature_html,
    )
    cta = cta_button(
        label_text=cta_label,
        label_html=str(escape(cta_label)),
        url=normalized_invoice_url,
    )
    fallback = fallback_link_block(
        intro_text=(
            "Om knappen inte fungerar kan du kopiera och klistra in länken "
            "i din webbläsare:"
        ),
        intro_html=(
            "Om knappen inte fungerar kan du kopiera och klistra in l&auml;nken "
            "i din webbl&auml;sare:"
        ),
        url=normalized_invoice_url,
    )
    text = TextEmailContent(
        heading=heading,
        paragraph=paragraph_primary,
        action_intro=f"{paragraph_secondary}\n{cta_label}:",
        action_url=normalized_invoice_url,
        footer_note=note_text,
        signature=footer_signature,
    )
    return render_branded_email(
        BrandedEmailContent(
            document_title=subject,
            subject=subject,
            logo_url=normalized_logo_url,
            logo_alt="Aveli",
            eyebrow_html=email_eyebrow("Aveli"),
            heading_html=email_heading(str(escape(heading))),
            paragraph_primary_html=paragraph_primary_html,
            paragraph_secondary_html=paragraph_secondary_html,
            cta=cta,
            fallback=fallback,
            footer=footer,
            text=text,
        )
    )


__all__ = [
    "BrandedEmailContent",
    "CANONICAL_EMAIL_THEME",
    "EmailButton",
    "EmailFooter",
    "EmailTheme",
    "FallbackLinkBlock",
    "RenderedEmail",
    "TextEmailContent",
    "campaign_body_html",
    "campaign_body_text",
    "cta_button",
    "email_eyebrow",
    "email_footer",
    "email_heading",
    "fallback_link_block",
    "live_lesson_description_html",
    "live_lesson_description_text",
    "paragraph_stack",
    "render_branded_email",
    "render_invitation_email",
    "intro_offer_card_html",
    "intro_offer_card_text",
    "render_intro_course_email",
    "render_intro_offer_email",
    "render_credential_issued_email",
    "render_live_lesson_email",
    "render_membership_payment_failed_email",
    "render_password_reset_email",
    "render_teacher_offer_campaign_email",
]


def render_assessment_notice_email(
    *, subject: str, body: str, logo_url: str,
    action_url: str | None = None, cta_label: str | None = None,
    theme: EmailTheme = CANONICAL_EMAIL_THEME,
) -> RenderedEmail:
    """Render the adopted notice verbatim as text and escaped in the existing frame.

    Teacher notices have no adopted CTA. Their body is never rewritten to invent
    one. Review notices carry their own authenticated internal link in the body.
    """
    if not subject.strip() or not body.strip() or not logo_url.strip():
        raise ValueError("assessment_notice_text_missing")
    if "\r" in subject or "\n" in subject:
        raise ValueError("assessment_notice_subject_invalid")
    blocks = body.split("\n\n")
    if len(blocks) < 3:
        raise ValueError("assessment_notice_body_invalid")
    greeting, closing = blocks[0], blocks[-1]
    middle = "\n\n".join(blocks[1:-1])
    footer_lines = closing.split("\n")
    if len(footer_lines) != 2:
        raise ValueError("assessment_notice_closing_invalid")
    # Existing canonical rendering components; all user-controlled values are
    # escaped before Markup is introduced. No arbitrary HTML or remote template.
    safe_body = Markup("<br>").join(escape(line) for line in middle.split("\n"))
    url = action_url or ""
    label = cta_label or ""
    rendered = render_branded_email(
        BrandedEmailContent(
            document_title=subject,
            subject=subject,
            logo_url=logo_url,
            logo_alt="Aveli",
            heading_html=Markup(escape(greeting)),
            paragraph_primary_html=safe_body,
            paragraph_secondary_html=Markup(""),
            cta=cta_button(label_text=label, label_html=str(escape(label)), url=url),
            fallback=fallback_link_block(intro_text="", intro_html="", url=url),
            footer=email_footer(
                note_text=footer_lines[0],
                note_html=str(escape(footer_lines[0])),
                signature_text=footer_lines[1],
                signature_html=str(escape(footer_lines[1])),
            ),
            text=TextEmailContent(
                heading=greeting,
                paragraph=middle,
                action_intro="",
                action_url=url,
                footer_note=footer_lines[0],
                signature=footer_lines[1],
            ),
        ),
        theme=theme,
    )
    return RenderedEmail(subject=rendered.subject, text_body=body, html_body=rendered.html_body)
