
from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping
from urllib.parse import quote

from ..config import settings
from . import dpp_email_delivery_policy, email_service, swedish_time
from .email_renderer import render_credential_issued_email
from .text_catalog_service import (
    TextCatalogError, credential_email_render_revision, resolve_credential_email_text,
)

CREDENTIAL_EMAIL_NOTIFICATION_TYPE = "credential_issued"

_DEFAULT_FRONTEND_BASE_URL = "http://localhost:3000"


class CredentialEmailCompositionRefused(ValueError):
    """Closed source refusal; no addresses or arbitrary exception text escape."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def build_profile_url() -> str:
    """`{base}/#/profile` — the hash-routed own profile (`route_paths.dart` `profile`)."""
    base = (settings.frontend_base_url or _DEFAULT_FRONTEND_BASE_URL).rstrip("/")
    return f"{base}/#/profile"


def build_verification_url(credential_number: str) -> str:
    base = (settings.frontend_base_url or _DEFAULT_FRONTEND_BASE_URL).rstrip("/")
    return f"{base}/#/diplom/{quote(credential_number, safe='')}"


def _badges_available() -> bool:
    # badge_projection imports format_issue_date from this module.
    from . import badge_projection_service
    return bool(badge_projection_service.SURFACE_LIT)


def format_issue_date(issued_at: datetime) -> str:
    """``20 september 2026`` — the Swedish date with its year, as the letter states it."""
    local = swedish_time.to_swedish(issued_at)
    return f"{swedish_time.format_swedish_date(issued_at)} {local.year}"


async def _load_credential_row(cur: Any, credential_id: str) -> dict[str, Any] | None:
    await cur.execute(
        """
        select c.id::text as credential_id,
               c.user_id::text as user_id,
               c.title,
               c.examiner_signature_name,
               c.credential_number,
               c.issued_at,
               c.status::text as status,
               v.version as assessment_version,
               c.family_name_at_issuance as family_name,
               u.email as holder_email,
               coalesce(to_jsonb(a) ->> 'deletion_state', 'active') as holder_state
          from app.credentials as c
          join app.assessment_versions as v on v.id = c.assessment_version_id
          join app.auth_subjects as a on a.user_id = c.user_id
          join auth.users as u on u.id = c.user_id
         where c.id = %s::uuid
         limit 1
        """,
        (credential_id,),
    )
    row = await cur.fetchone()
    return dict(row) if row else None


def compose_texts(row: Mapping[str, Any], *, badges_available: bool | None = None) -> dict[str, str]:
    """Resolve the explicit variant from actual badge action availability."""
    if not str(row.get("family_name") or "").strip():
        raise CredentialEmailCompositionRefused("delivery_blocked")
    available = _badges_available() if badges_available is None else badges_available
    message_args = {
        "titel": str(row.get("title") or ""),
        "familj": str(row.get("family_name") or ""),
        "nummer": str(row.get("credential_number") or ""),
        "datum": format_issue_date(row["issued_at"]),
        "version": str(int(row.get("assessment_version") or 0) or ""),
        "namn": str(row.get("examiner_signature_name") or ""),
    }
    ids = {
        "subject": "subject",
        "body": "body_with_badges" if available else "body_before_badges",
        "cta_label": "cta_profile" if available else "cta_verify",
    }
    return {
        name: resolve_credential_email_text(text_id=f"credential_email.{text_id}", message_args=message_args)
        for name, text_id in ids.items()
    }


async def compose_notification_email(cur: Any, delivery: Mapping[str, Any]) -> dict[str, Any]:
    """Compose locally after the caller has reserved source locks, without I/O.

    Protocol1 calls this only for its first handoff. Later handoffs use the
    persisted envelope and render revision verbatim.
    """
    if delivery.get("notification_type") != CREDENTIAL_EMAIL_NOTIFICATION_TYPE:
        raise CredentialEmailCompositionRefused("permission_revoked")
    payload = delivery.get("payload_json")
    payload = payload if isinstance(payload, Mapping) else {}
    credential_id = str(payload.get("credential_id") or "").strip()
    user_id = str(delivery.get("user_id") or "").strip()
    if not credential_id or not user_id:
        raise CredentialEmailCompositionRefused("permission_revoked")
    row = await _load_credential_row(cur, credential_id)
    if row is None or str(row["user_id"]) != user_id:
        raise CredentialEmailCompositionRefused("permission_revoked")
    if str(row["status"]) != "active":
        raise CredentialEmailCompositionRefused("credential_revoked")
    if str(row["holder_state"]) != "active":
        raise CredentialEmailCompositionRefused("account_inactive")
    holder_email = str(row.get("holder_email") or "").strip()
    if not holder_email:
        raise CredentialEmailCompositionRefused("address_missing")
    available = _badges_available()
    try:
        texts = compose_texts(row, badges_available=available)
        rendered = render_credential_issued_email(
            subject=texts["subject"], body=texts["body"], cta_label=texts["cta_label"],
            action_url=build_profile_url() if available else build_verification_url(str(row["credential_number"])),
            logo_url=email_service.resolve_email_logo_url(),
        )
        revision = credential_email_render_revision(badges_available=available)
    except (TextCatalogError, ValueError, KeyError, TypeError) as exc:
        raise CredentialEmailCompositionRefused("delivery_blocked") from exc
    return {
        "to": [holder_email], "subject": rendered.subject,
        "text": rendered.text_body, "html": rendered.html_body,
        "render_revision": revision,
    }


async def deliver_email_for_notification(
    cur: Any, delivery: Mapping[str, Any], *, now: datetime | None = None,
) -> tuple[str, str | None]:
    """Passive transport compatibility; active protocol1 uses its own adapter."""
    del now
    if dpp_email_delivery_policy.delivery_paused(CREDENTIAL_EMAIL_NOTIFICATION_TYPE):
        return "deferred", dpp_email_delivery_policy.PAUSED_REASON
    try:
        composed = await compose_notification_email(cur, delivery)
    except CredentialEmailCompositionRefused as exc:
        if exc.reason == "delivery_blocked":
            return "deferred", exc.reason
        # Preserve the existing failed terminal status through the dispatcher,
        # but distinguish a refusal before I/O from a charged send attempt.
        return "composition_refused", exc.reason
    try:
        await email_service.send_email(
            to_email=composed["to"][0], subject=composed["subject"],
            purpose="credential_issued",
            text_body=composed["text"], html_body=composed["html"], required=True,
        )
    except email_service.EmailDeliveryPaused as exc:
        return "deferred", exc.code
    except email_service.EmailServiceError as exc:
        return "failed", exc.code
    return "sent", None


__all__ = [
    "CREDENTIAL_EMAIL_NOTIFICATION_TYPE", "CredentialEmailCompositionRefused",
    "build_profile_url", "build_verification_url", "compose_texts",
    "compose_notification_email", "deliver_email_for_notification", "format_issue_date",
]
