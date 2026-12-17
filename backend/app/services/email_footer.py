"""The address-wide unsubscribe button on outgoing email, including text-only letters."""

from __future__ import annotations

import re
from collections.abc import Mapping
from html import escape

from .intro_email_unsubscribe import list_unsubscribe_headers

BUTTON_LABEL = "Avregistrera mig från framtida mejl"
_BODY_END = re.compile(r"</body\s*>", re.IGNORECASE)
_HTML_END = re.compile(r"</html\s*>", re.IGNORECASE)
_PLAIN_URL = re.compile(r"https?://[^\s<>]+")


def _plain_text_html(text: str) -> str:
    # Keep links in plain-text invitations and profile notices clickable in HTML.
    parts = []
    start = 0
    for match in _PLAIN_URL.finditer(text):
        parts.append(escape(text[start:match.start()]))
        url = escape(match.group())
        parts.append(f'<a href="{url}">{url}</a>')
        start = match.end()
    parts.append(escape(text[start:]))
    return '<div style="font:16px/1.5 Arial,sans-serif">' + "".join(parts).replace("\n", "<br>") + "</div>"


def with_unsubscribe_footer(
    text_body: str, html_body: str | None, url: str,
) -> tuple[str, str]:
    footer = (
        '<table role="presentation" align="center" cellspacing="0" cellpadding="0" '
        'border="0" style="margin:0 auto;font-family:Arial,sans-serif"><tr>'
        '<td align="center" style="padding:16px 12px 24px">'
        f'<a href="{escape(url, quote=True)}" style="display:inline-block;'
        'padding:12px 18px;border:1px solid #594467;border-radius:8px;'
        'background-color:#ffffff;color:#493553;font-size:14px;line-height:20px;'
        f'font-weight:600;text-decoration:underline">{BUTTON_LABEL}</a></td></tr></table>'
    )
    html = html_body or _plain_text_html(text_body)
    end = _BODY_END.search(html) or _HTML_END.search(html)
    offset = end.start() if end else len(html)
    return f"{text_body.rstrip()}\n\n{BUTTON_LABEL}\n{url}", html[:offset] + footer + html[offset:]


def unsubscribe_headers(headers: Mapping[str, str] | None, url: str) -> dict[str, str]:
    outgoing = {
        key: value for key, value in (headers or {}).items()
        if key.lower() not in {"list-unsubscribe", "list-unsubscribe-post"}
    }
    return {**outgoing, **list_unsubscribe_headers(url)}
