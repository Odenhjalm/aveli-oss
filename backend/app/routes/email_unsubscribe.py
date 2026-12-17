
from __future__ import annotations

import base64
import hashlib
import logging

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from markupsafe import Markup, escape

from ..services import email_opt_out, intro_email_unsubscribe
from ..services.text_catalog_service import resolve_intro_email_text

router = APIRouter(prefix="/api/communication", tags=["communication preferences"])
logger = logging.getLogger(__name__)
_MAX_BODY_BYTES = 2048
_ADDRESS_SCOPE = "email_unsubscribe.address"
_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex",
}
_STYLE = """
body{font-family:system-ui,sans-serif;margin:0;background:#faf8f6;color:#27232c}
main{max-width:34rem;margin:10vh auto;padding:1.5rem}
h1{font-size:2rem;line-height:1.2}p{line-height:1.6}
button{font:inherit;padding:.85rem 1.3rem;background:#503966;color:white;border:0;
border-radius:.7rem;cursor:pointer;min-height:48px}
button:focus-visible{outline:3px solid #976db5;outline-offset:3px}
button:disabled{opacity:.65;cursor:default}
"""


def _content_hash(content: str) -> str:
    return base64.b64encode(hashlib.sha256(content.encode("utf-8")).digest()).decode("ascii")


_CONTENT_SECURITY_POLICY = (
    "default-src 'none'; form-action 'self'; frame-ancestors 'none'; "
    f"base-uri 'none'; style-src 'sha256-{_content_hash(_STYLE)}'"
)


def _text(text_id: str) -> str:
    return resolve_intro_email_text(text_id=text_id, message_args={})


def _token_from_query(request: Request) -> str | None:
    # Exactly one parameter, `t`, given once. Anything more is refused
    # rather than guessed at.
    items = request.query_params.multi_items()
    if len(items) != 1 or items[0][0] != "t":
        return None
    return items[0][1]


def _page(*, heading: str, body_html: Markup, status_code: int) -> HTMLResponse:
    return HTMLResponse(
        Markup(
            '<!doctype html><html lang="sv"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            "<title>{}</title><style>{}</style></head><body><main>"
            "<h1>{}</h1>{}</main></body></html>"
        ).format(heading, Markup(_STYLE), heading, body_html),
        status_code=status_code,
        headers={**_HEADERS, "Content-Security-Policy": _CONTENT_SECURITY_POLICY},
    )


def _message_page(
    text_id: str, *, status_code: int, scope: str = "email_unsubscribe"
) -> HTMLResponse:
    return _page(
        heading=_text(f"{scope}.page_title"),
        body_html=Markup("<p>{}</p>").format(_text(text_id)),
        status_code=status_code,
    )


def _confirm_page(token: str, scope: str = "email_unsubscribe") -> HTMLResponse:
    body_html = Markup(
        "<p>{}</p>"
        '<form method="post" action="?t={}">'
        '<input type="hidden" name="List-Unsubscribe" value="One-Click">'
        '<button type="submit">{}</button></form>'
    ).format(
        _text(f"{scope}.confirm"),
        escape(token),
        _text(f"{scope}.cta"),
    )
    return _page(
        heading=_text(f"{scope}.page_title"),
        body_html=body_html,
        status_code=200,
    )


def _resolve_target(token: str | None) -> tuple[str, str] | None:
    if token is None:
        return None
    if token.startswith("a1."):
        digest = email_opt_out.digest_from_token(token)
        return (_ADDRESS_SCOPE, digest) if digest else None
    notification_id = intro_email_unsubscribe.notification_id_from_token(token)
    return ("email_unsubscribe", notification_id) if notification_id else None


@router.get("/email-unsubscribe", response_class=HTMLResponse)
async def email_unsubscribe_page(request: Request) -> HTMLResponse:
    token = _token_from_query(request)
    target = _resolve_target(token)
    if target is None or token is None:
        return _message_page("email_unsubscribe.invalid", status_code=400)
    return _confirm_page(token, target[0])


@router.post("/email-unsubscribe", response_class=HTMLResponse)
async def email_unsubscribe(request: Request) -> HTMLResponse:
    body_size = 0
    async for chunk in request.stream():
        body_size += len(chunk)
        if body_size > _MAX_BODY_BYTES:
            return _message_page("email_unsubscribe.invalid", status_code=400)
    target = _resolve_target(_token_from_query(request))
    if target is None:
        return _message_page("email_unsubscribe.invalid", status_code=400)
    scope, identifier = target
    try:
        if scope == _ADDRESS_SCOPE:
            await email_opt_out.record_opt_out(identifier)
        elif not await intro_email_unsubscribe.apply_unsubscribe(identifier):
            return _message_page("email_unsubscribe.invalid", status_code=400)
    except Exception:
        logger.error("email_unsubscribe_persistence_unavailable")
        return _message_page("email_unsubscribe.unavailable", status_code=503, scope=scope)
    return _message_page(f"{scope}.success", status_code=200, scope=scope)
