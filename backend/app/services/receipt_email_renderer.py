
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from markupsafe import Markup, escape

from ..utils.money import format_amount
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
from .swedish_time import format_swedish_date_with_year, to_swedish

_THEME = CANONICAL_EMAIL_THEME

# Link to the notification preference that controls email delivery.
UNSUBSCRIBE_SENTENCE = (
    "Justera utskick under dina e-postinställningar."
)


def vat_breakdown(total_cents: int, rate_percent: Decimal) -> tuple[int, int]:
    """`(net_cents, vat_cents)` for a VAT-inclusive total at `rate_percent`.

    Half-up rounding of the VAT share, the net is the remainder, so the two
    always add up to the total the learner paid. Pure, so the preview script
    can use it without the application's settings.
    """
    total = int(total_cents)
    if total < 0:
        raise ValueError("total must be non-negative")
    rate = Decimal(rate_percent)
    if rate < 0:
        raise ValueError("vat rate must be non-negative")
    vat = int(
        (Decimal(total) * rate / (Decimal(100) + rate)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )
    return total - vat, vat


@dataclass(frozen=True)
class SellerIdentity:
    legal_name: str
    org_number: str
    vat_number: str
    address_lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReceiptFacts:
    receipt_number: str
    paid_at: datetime
    buyer_name: str | None
    buyer_email: str
    product_title: str
    product_lines: tuple[str, ...]
    occasion: str  # "purchase" | "renewal"
    period_start: datetime | None
    period_end: datetime | None
    payment_method: str
    payment_reference: str
    total_cents: int
    currency: str
    vat_rate_percent: Decimal
    vat_cents: int
    net_cents: int
    seller: SellerIdentity


def _single_line(value: str | None) -> str:
    return " ".join(str(value or "").split())


def _percent(rate: Decimal) -> str:
    normalized = rate.normalize()
    text = format(normalized, "f")
    return text.replace(".", ",")


def _datetime_line(instant: datetime) -> str:
    local = to_swedish(instant)
    return f"{format_swedish_date_with_year(instant)} kl. {local:%H.%M}"


def _period_line(facts: ReceiptFacts) -> str | None:
    if facts.period_start is None or facts.period_end is None:
        return None
    return (
        f"{format_swedish_date_with_year(facts.period_start)} – "
        f"{format_swedish_date_with_year(facts.period_end)}"
    )


def receipt_rows(facts: ReceiptFacts) -> list[tuple[str, str]]:
    """The fact table, label → value, in the order the letter shows it."""
    buyer = _single_line(facts.buyer_name)
    buyer_line = f"{buyer} ({facts.buyer_email})" if buyer else facts.buyer_email
    rows = [
        ("Kvittonummer", facts.receipt_number),
        ("Datum", _datetime_line(facts.paid_at)),
        ("Köpare", buyer_line),
        ("Avser", facts.product_title),
    ]
    lines = [_single_line(line) for line in facts.product_lines if _single_line(line)]
    if lines:
        rows.append(("Innehåll", ", ".join(lines)))
    period = _period_line(facts)
    if period is not None:
        rows.append(("Period", period))
    rows.append(("Betalsätt", facts.payment_method))
    rows.append(("Betalningsreferens", facts.payment_reference))
    return rows


def amount_rows(facts: ReceiptFacts) -> list[tuple[str, str]]:
    return [
        ("Pris exkl. moms", format_amount(facts.net_cents, facts.currency)),
        (
            f"Moms ({_percent(facts.vat_rate_percent)} %)",
            format_amount(facts.vat_cents, facts.currency),
        ),
        ("Totalt betalt", format_amount(facts.total_cents, facts.currency)),
    ]


def seller_lines(seller: SellerIdentity) -> list[str]:
    lines = [
        seller.legal_name,
        f"Org.nr {seller.org_number}",
        f"Momsreg.nr {seller.vat_number}",
    ]
    lines.extend(line for line in seller.address_lines if _single_line(line))
    return lines


def _heading(facts: ReceiptFacts) -> str:
    return (
        "Tack för din betalning" if facts.occasion == "renewal" else "Tack för ditt köp"
    )


def _intro(facts: ReceiptFacts) -> str:
    name = _single_line(facts.buyer_name)
    greeting = f"Hej {name}!" if name else "Hej!"
    what = (
        "Vi har registrerat din beställning."
        if facts.occasion == "renewal"
        else "Din betalning har registrerats."
    )
    return f"{greeting} {what} Spara det gärna."


def _table_html(rows: list[tuple[str, str]], *, emphasize_last: bool = False) -> Markup:
    cells = []
    for index, (label, value) in enumerate(rows):
        last = emphasize_last and index == len(rows) - 1
        weight = "700" if last else "400"
        color = _THEME.body_text if last else _THEME.body_text_muted
        border = (
            f"border-top:1px solid {_THEME.footer_border};" if last else ""
        )
        cells.append(
            Markup(
                '<tr><td style="padding:6px 12px 6px 0;font-size:15px;line-height:22px;'
                'color:{label_color};vertical-align:top;white-space:nowrap;{border}">{label}</td>'
                '<td style="padding:6px 0;font-size:15px;line-height:22px;color:{color};'
                'font-weight:{weight};vertical-align:top;word-break:break-word;{border}">{value}</td></tr>'
            ).format(
                label_color=_THEME.body_text_subtle,
                border=border,
                label=label,
                color=color,
                weight=weight,
                value=value,
            )
        )
    return Markup(
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" '
        'style="width:100%;margin:0 0 22px;border-collapse:collapse;">{}</table>'
    ).format(Markup("").join(cells))


def _section_title(text: str) -> Markup:
    return Markup(
        '<p style="margin:0 0 8px;font-size:13px;line-height:18px;letter-spacing:{};'
        'text-transform:uppercase;color:{};font-weight:700;">{}</p>'
    ).format(_THEME.eyebrow_letter_spacing, _THEME.eyebrow, text)


def _paragraph(text: str, *, color: str | None = None, size: int = 16) -> Markup:
    return Markup(
        '<p style="margin:0 0 18px;font-size:{}px;line-height:{}px;color:{};">{}</p>'
    ).format(size, size + 9, color or _THEME.body_text_muted, text)


def render_receipt_email(facts: ReceiptFacts, *, logo_url: str) -> RenderedEmail:
    """Render the receipt letter without sending it."""
    normalized_logo_url = str(logo_url or "").strip()
    if not normalized_logo_url:
        raise ValueError("Receipt email requires a logo URL")
    if facts.occasion not in {"purchase", "renewal"}:
        raise ValueError("Unknown receipt occasion")
    if facts.total_cents != facts.net_cents + facts.vat_cents:
        raise ValueError("Receipt amounts do not add up")

    heading = _heading(facts)
    subject = f"Kvitto från Aveli – {_single_line(facts.product_title)}"
    if len(subject) > 120:
        subject = "Ditt kvitto från Aveli"
    intro = _intro(facts)
    facts_rows = receipt_rows(facts)
    sums = amount_rows(facts)
    seller = seller_lines(facts.seller)
    closing = "Spara detta meddelande tillsammans med kvittot."

    card_body = Markup("").join(
        [
            _paragraph(escape(intro)),
            _section_title("Kvitto"),
            _table_html(facts_rows),
            _section_title("Belopp"),
            _table_html(sums, emphasize_last=True),
            _section_title("Säljare"),
            _paragraph(
                Markup("<br>").join(escape(line) for line in seller),
                size=14,
            ),
            _paragraph(escape(closing), size=14, color=_THEME.body_text_subtle),
            _paragraph(
                escape(UNSUBSCRIBE_SENTENCE), size=13, color=_THEME.footer_text,
            ),
        ]
    )

    text_lines = [heading, "", intro, "", "KVITTO"]
    text_lines.extend(f"{label}: {value}" for label, value in facts_rows)
    text_lines.extend(["", "BELOPP"])
    text_lines.extend(f"{label}: {value}" for label, value in sums)
    text_lines.extend(["", "SÄLJARE", *seller, "", closing, "", UNSUBSCRIBE_SENTENCE])
    text_body = "\n".join(text_lines) + "\n"

    rendered = render_branded_email(
        BrandedEmailContent(
            document_title=subject,
            subject=subject,
            logo_url=normalized_logo_url,
            logo_alt="Aveli",
            eyebrow_html=Markup("Kvitto"),
            heading_html=escape(heading),
            paragraph_primary_html=Markup(""),
            paragraph_secondary_html=Markup(""),
            cta=cta_button(label_text="", url=""),
            fallback=fallback_link_block(intro_text="", intro_html="", url=""),
            footer=email_footer(
                note_text=closing,
                note_html=str(escape(closing)),
                signature_text="Aveli",
            ),
            text=TextEmailContent(
                heading=heading,
                paragraph=intro,
                action_intro="",
                action_url="",
                footer_note=closing,
                signature="Aveli",
            ),
            card_body_html=card_body,
            hide_footer=True,
        )
    )
    return RenderedEmail(
        subject=rendered.subject, text_body=text_body, html_body=rendered.html_body
    )


__all__ = [
    "ReceiptFacts",
    "SellerIdentity",
    "UNSUBSCRIBE_SENTENCE",
    "amount_rows",
    "receipt_rows",
    "render_receipt_email",
    "seller_lines",
    "vat_breakdown",
]
