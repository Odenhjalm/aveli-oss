"""Alex's three welcome letters, with one source for HTML and plain text.

Only names, course titles and URLs vary. All text passes through escaping before
it can enter the canonical email frame; formatting belongs to these helpers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Sequence
from urllib.parse import urlsplit

from markupsafe import Markup, escape

from .email_renderer import (
    CANONICAL_EMAIL_THEME,
    BrandedEmailContent,
    RenderedEmail,
    TextEmailContent,
    cta_button,
    email_footer,
    fallback_link_block,
    render_branded_email,
)


WelcomeVariant = Literal["course", "nyfiken", "member"]
_SUPPORT_EMAIL = "support@example.invalid"
_THEME = CANONICAL_EMAIL_THEME


@dataclass(frozen=True)
class _Content:
    html: Markup
    text: str


def _inline(*parts: str | _Content) -> _Content:
    return _Content(
        html=Markup("").join(
            part.html if isinstance(part, _Content) else escape(part) for part in parts
        ),
        text="".join(
            part.text if isinstance(part, _Content) else part for part in parts
        ),
    )


def _strong(*parts: str | _Content) -> _Content:
    content = _inline(*parts)
    return _Content(Markup("<strong>{}</strong>").format(content.html), content.text)


def _link(label: str, url: str) -> _Content:
    return _Content(
        Markup(
            '<a href="{}" style="color:{};text-decoration:underline;">{}</a>'
        ).format(url, _THEME.link, label),
        label if url == f"mailto:{label}" else f"{label} ({url})",
    )


def _paragraph(*parts: str | _Content) -> _Content:
    content = _inline(*parts)
    return _Content(
        Markup(
            '<p style="margin:0 0 18px;font-size:16px;line-height:25px;color:{};">{}</p>'
        ).format(_THEME.body_text_muted, content.html),
        content.text,
    )


def _heading(text: str) -> _Content:
    return _Content(
        Markup(
            '<h2 style="margin:28px 0 14px;font-size:21px;line-height:28px;'
            'font-weight:700;color:{};">{}</h2>'
        ).format(_THEME.body_text, text),
        text,
    )


def _list(*items: str | _Content, ordered: bool = False) -> _Content:
    content = [_inline(item) for item in items]
    # Tag names are fixed here; values are escaped by _inline and Markup.format.
    tag = "ol" if ordered else "ul"
    return _Content(
        Markup(
            f'<{tag} style="margin:0 0 18px;padding-left:24px;font-size:16px;'
            'line-height:25px;color:{};">{}</' + tag + ">"
        ).format(
            _THEME.body_text_muted,
            Markup("").join(
                Markup('<li style="margin:0 0 8px;">{}</li>').format(item.html)
                for item in content
            ),
        ),
        "\n".join(
            f"{index}. {item.text}" if ordered else f"- {item.text}"
            for index, item in enumerate(content, start=1)
        ),
    )


_BREAK = _Content(Markup("<br>"), "\n")
_DIVIDER = _Content(
    Markup('<hr style="margin:24px 0;border:0;border-top:1px solid {};">').format(
        _THEME.footer_border
    ),
    "---",
)


def _course_blocks(app_url: str, titles: Sequence[str], *, has_paid_membership: bool) -> list[_Content]:
    result = [_paragraph("Din kurs finns i biblioteket.")]
    if titles:
        result.append(_list(*titles))
    if has_paid_membership:
        result.append(_paragraph("Du kan se medlemskapet under din profil."))
    return result + [_paragraph(_link("Öppna biblioteket", app_url))]


def _nyfiken_blocks(app_url: str) -> list[_Content]:
    return [_paragraph("Välj en introduktionskurs för att börja."), _paragraph(_link("Visa kurser", app_url))]


def _member_blocks(app_url: str) -> list[_Content]:
    return [_paragraph("Ditt medlemskap är aktivt."), _paragraph(_link("Öppna tjänsten", app_url))]


def _single_line(value: str | None) -> str:
    # Besides keeping greetings tidy, this prevents course titles from adding
    # CR/LF header lines to the subject. str() also removes a Markup subclass.
    return " ".join(str(value or "").split())


def _web_url(value: str, *, field: str) -> str:
    normalized = str(value or "").strip()
    parsed = urlsplit(normalized)
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.netloc
        or any(character in normalized for character in ("\r", "\n"))
    ):
        raise ValueError(f"Welcome email requires a valid {field}")
    return normalized


def render_welcome_email(
    *,
    variant: WelcomeVariant,
    recipient_name: str | None,
    course_titles: Sequence[str] = (),
    logo_url: str,
    app_url: str = "https://example.invalid",
    has_paid_membership: bool = False,
) -> RenderedEmail:
    """Render the complete approved welcome letter, without sending it."""
    if variant not in {"course", "nyfiken", "member"}:
        raise ValueError("Unknown welcome email variant")
    normalized_logo_url = _web_url(logo_url, field="logo URL")
    normalized_app_url = _web_url(app_url, field="app URL")
    name = _single_line(recipient_name)
    titles = tuple(
        dict.fromkeys(title for raw in course_titles if (title := _single_line(raw)))
    )
    greeting = f"Hej {name}!" if name else "Hej!"
    if variant == "course":
        heading = "💜 Varmt välkommen till din utbildning hos Aveli!"
        subject = (
            f"💜 Varmt välkommen till {', '.join(titles)} hos Aveli!"
            if titles
            else heading
        )
        if len(subject) > 120:
            subject = (
                "💜 Varmt välkommen till dina utbildningar hos Aveli!"
                if len(titles) > 1
                else heading
            )
        blocks = _course_blocks(
            normalized_app_url, titles, has_paid_membership=has_paid_membership
        )
    elif variant == "nyfiken":
        heading = subject = "🌸 Varmt välkommen till Aveli Nyfiken!"
        blocks = _nyfiken_blocks(normalized_app_url)
    else:
        heading = subject = "🌸 Varmt välkommen till Aveli!"
        blocks = _member_blocks(normalized_app_url)
    blocks.insert(0, _paragraph(greeting))
    text_body = "\n\n".join([heading, *(block.text for block in blocks)]) + "\n"
    rendered = render_branded_email(
        BrandedEmailContent(
            document_title=subject,
            subject=subject,
            logo_url=normalized_logo_url,
            logo_alt="Aveli",
            heading_html=escape(heading),
            paragraph_primary_html=Markup(""),
            paragraph_secondary_html=Markup(""),
            cta=cta_button(label_text="", url=""),
            fallback=fallback_link_block(intro_text="", intro_html="", url=""),
            footer=email_footer(note_text="", note_html="", signature_text=""),
            text=TextEmailContent(
                heading=heading,
                paragraph="",
                action_intro="",
                action_url="",
                footer_note="",
                signature="",
            ),
            card_body_html=Markup("\n").join(block.html for block in blocks),
            hide_footer=True,
        )
    )
    return RenderedEmail(
        subject=rendered.subject, text_body=text_body, html_body=rendered.html_body
    )


__all__ = ["WelcomeVariant", "render_welcome_email"]
