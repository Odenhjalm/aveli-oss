from __future__ import annotations

import base64
import hashlib
import json
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse

from ..services.nyfiken_unsubscribe_service import NyfikenUnsubscribeService

router = APIRouter(prefix="/communication", tags=["communication preferences"])
_SERVICE = NyfikenUnsubscribeService()
logger = logging.getLogger(__name__)
_INVALID = "Länken kunde inte användas. Öppna avregistreringslänken i mejlet igen."
_UNAVAILABLE = "Avregistreringen kunde inte sparas just nu. Försök igen."
_SUCCESS = "Du är avregistrerad från mejl om Aveli Nyfiken. Du kan fortsätta använda Aveli."
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
_SCRIPT = """
const form = document.getElementById('unsubscribe');
const button = document.getElementById('confirm');
const result = document.getElementById('result');
const token = location.hash.slice(1);
history.replaceState(null, '', location.pathname);
if (!/^[A-Za-z0-9_-]{43}$/.test(token)) {
  button.disabled = true;
  result.textContent = 'Öppna avregistreringslänken i mejlet för att fortsätta.';
}
form.addEventListener('submit', async (event) => {
  event.preventDefault();
  button.disabled = true;
  result.textContent = 'Sparar din avregistrering…';
  try {
    const response = await fetch('/communication/nyfiken-unsubscribe', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      credentials: 'omit',
      body: JSON.stringify({token})
    });
    const payload = await response.json();
    result.textContent = payload.message;
    if (!response.ok) button.disabled = false;
  } catch (_) {
    result.textContent = 'Avregistreringen kunde inte sparas just nu. Försök igen.';
    button.disabled = false;
  }
});
"""
_STYLE = """
body{font-family:system-ui,sans-serif;margin:0;background:#faf8f6;color:#27232c}
main{max-width:34rem;margin:10vh auto;padding:1.5rem}
h1{font-size:2rem;line-height:1.2}p{line-height:1.6}
button{font:inherit;padding:.85rem 1.3rem;background:#503966;color:white;border:0;
border-radius:.7rem;cursor:pointer;min-height:48px}
button:focus-visible{outline:3px solid #976db5;outline-offset:3px}
button:disabled{opacity:.65;cursor:default}
"""


def get_unsubscribe_service() -> NyfikenUnsubscribeService:
    return _SERVICE


def _content_hash(content: str) -> str:
    return base64.b64encode(hashlib.sha256(content.encode("utf-8")).digest()).decode("ascii")


@router.get("/nyfiken-unsubscribe", response_class=HTMLResponse)
async def unsubscribe_page() -> HTMLResponse:
    headers = {
        **_HEADERS,
        "Content-Security-Policy": (
            "default-src 'none'; connect-src 'self'; form-action 'none'; "
            "frame-ancestors 'none'; base-uri 'none'; "
            f"script-src 'sha256-{_content_hash(_SCRIPT)}'; "
            f"style-src 'sha256-{_content_hash(_STYLE)}'"
        ),
    }
    return HTMLResponse(
        '<!doctype html><html lang="sv"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Avregistrering – Aveli</title>'
        f"<style>{_STYLE}</style></head><body><main>"
        "<h1>Avregistrera mejl om Aveli Nyfiken</h1>"
        "<p>Bekräfta att du vill sluta få de här mejlen.</p>"
        '<form id="unsubscribe"><button id="confirm" type="submit">'
        "Avregistrera</button></form>"
        '<p id="result" role="status" aria-live="polite"></p>'
        "<noscript>Aktivera JavaScript för att bekräfta din avregistrering.</noscript>"
        f"</main><script>{_SCRIPT}</script></body></html>",
        headers=headers,
    )


@router.post("/nyfiken-unsubscribe")
async def unsubscribe(
    request: Request,
    service: NyfikenUnsubscribeService = Depends(get_unsubscribe_service),
) -> JSONResponse:
    # Validation errors are constructed here so framework error payloads cannot
    # echo the bearer credential or an unsolicited address back to the client.
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 2048:
            return JSONResponse({"message": _INVALID}, status_code=400, headers=_HEADERS)
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeError):
        return JSONResponse({"message": _INVALID}, status_code=400, headers=_HEADERS)
    if (
        not isinstance(payload, dict)
        or set(payload) != {"token"}
        or not isinstance(payload["token"], str)
    ):
        return JSONResponse({"message": _INVALID}, status_code=400, headers=_HEADERS)
    try:
        accepted = await service.opt_out(payload["token"])
    except Exception:
        logger.error("nyfiken_unsubscribe_persistence_unavailable")
        return JSONResponse({"message": _UNAVAILABLE}, status_code=503, headers=_HEADERS)
    return JSONResponse(
        {"message": _SUCCESS if accepted else _INVALID},
        status_code=200 if accepted else 400,
        headers=_HEADERS,
    )
