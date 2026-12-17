from __future__ import annotations

import asyncio
import logging
import math
import re
from collections.abc import Callable
from contextvars import copy_context
from dataclasses import dataclass
from datetime import datetime, timezone
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.utils import parsedate_to_datetime
from threading import Event
from typing import Any, Literal, Mapping
from urllib.parse import quote

import resend
import httpx
from anyio import CancelScope
from starlette.concurrency import run_in_threadpool

from ..config import settings
from . import dpp_email_delivery_policy, email_opt_out
from .email_footer import unsubscribe_headers, with_unsubscribe_footer
from .email_renderer import render_invitation_email
from .teacher_sender_catalog import TeacherSenderBlocked
from .teacher_sender_identity import TeacherMailSource, TeacherSenderResolver

logger = logging.getLogger(__name__)

EMAIL_TRANSPORT_UNAVAILABLE = "EMAIL_TRANSPORT_UNAVAILABLE"
EMAIL_DELIVERY_FAILED = "EMAIL_DELIVERY_FAILED"
EMAIL_RECIPIENT_OPTED_OUT = "EMAIL_RECIPIENT_OPTED_OUT"
_DEFAULT_FRONTEND_BASE_URL = "http://localhost:3000"
_INVITATION_LOGO_FALLBACK_URL = "https://example.invalid/assets/loggo_clean.png"


@dataclass(frozen=True)
class EmailDeliveryResult:
    mode: str
    provider_message_id: str | None = None


@dataclass(frozen=True)
class FrozenEmailOutcome:
    """Closed transport evidence; never a raw response, address or exception."""

    outcome: str
    provider_message_id: str | None = None
    http_status: int | None = None
    provider_code: str | None = None
    reason_code: str | None = None
    retry_after_seconds: int | None = None


_PROVIDER_CODES = frozenset(
    {
        "concurrent_idempotent_requests",
        "invalid_idempotent_request",
        "rate_limit_exceeded",
        "validation_error",
        "missing_required_field",
        "invalid_parameter",
        "invalid_api_key",
        "restricted_api_key",
        "daily_quota_exceeded",
        "monthly_quota_exceeded",
        "domain_not_verified",
        "invalid_from_address",
        "not_found",
        "method_not_allowed",
        "application_error",
        "internal_server_error",
    }
)
FROZEN_EMAIL_BUDGET_SECONDS = 30


def _frozen_email_budget_refusal(
    *, now: datetime, claim_until: datetime, retry_until: datetime,
) -> FrozenEmailOutcome | None:
    if (retry_until - now).total_seconds() <= FROZEN_EMAIL_BUDGET_SECONDS:
        return FrozenEmailOutcome("uncertain", reason_code="retry_deadline")
    if (claim_until - now).total_seconds() <= FROZEN_EMAIL_BUDGET_SECONDS:
        # The handoff is already committed. Cancel local I/O without calling
        # a short claim an exhausted retry window or undoing its attempt.
        return FrozenEmailOutcome("uncertain", reason_code="transport_cancelled")
    return None


def _retry_after_seconds(value: str | None, *, now: datetime) -> int | None:
    if not value:
        return None
    try:
        if value.strip().isdigit():
            seconds = int(value.strip())
        else:
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                return None
            seconds = max(0, math.ceil((when - now).total_seconds()))
        return min(seconds, 2147483647)
    except (ValueError, TypeError, OverflowError):
        return None


async def send_frozen_notification_email(
    *,
    envelope: Mapping[str, Any],
    idempotency_key: str,
    claim_until: datetime,
    retry_until: datetime,
    purpose: Literal[
        "dpp", "company_session_document", "company_session_performer_notice",
    ] = "dpp",
) -> FrozenEmailOutcome:
    """One direct request, no SDK/thread retry, and a total cancellable deadline.

    The caller committed the handoff and released its database connection.
    Settings supply only the secret: all provider payload values are frozen.
    Explicit company-document and performer-notice purposes remain available
    during the DPP opening pause.
    """
    if purpose not in {"dpp", "company_session_document", "company_session_performer_notice"}:
        raise ValueError("email_purpose_invalid")
    if purpose == "dpp" and dpp_email_delivery_policy.delivery_paused():
        raise EmailDeliveryPaused()
    if not settings.resend_api_key:
        raise EmailTransportUnavailableError()
    now = datetime.now(timezone.utc)
    refusal = _frozen_email_budget_refusal(
        now=now, claim_until=claim_until, retry_until=retry_until,
    )
    if refusal is not None:
        return refusal
    try:
        async with asyncio.timeout(FROZEN_EMAIL_BUDGET_SECONDS):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(20.0, connect=5.0),
                follow_redirects=False,
                transport=httpx.AsyncHTTPTransport(retries=0),
            ) as client:
                before_io = datetime.now(timezone.utc)
                refusal = _frozen_email_budget_refusal(
                    now=before_io, claim_until=claim_until, retry_until=retry_until,
                )
                if refusal is not None:
                    return refusal
                response = await client.post(
                    "https://api.resend.com/emails",
                    json=dict(envelope),
                    headers={
                        "Authorization": f"Bearer {settings.resend_api_key}",
                        "Idempotency-Key": idempotency_key,
                    },
                )
    except (TimeoutError, httpx.TimeoutException):
        return FrozenEmailOutcome("uncertain", reason_code="transport_timeout")
    except httpx.RequestError:
        return FrozenEmailOutcome("uncertain", reason_code="transport_network_error")
    status = response.status_code
    if not 100 <= status <= 599:
        return FrozenEmailOutcome("uncertain", reason_code="transport_network_error")
    try:
        body = response.json()
    except ValueError:
        body = None
    body = body if isinstance(body, dict) else {}
    if 200 <= status < 300:
        message_id = body.get("id")
        if (
            isinstance(message_id, str)
            and message_id.strip()
            and len(message_id) <= 256
            and "\r" not in message_id
            and "\n" not in message_id
        ):
            return FrozenEmailOutcome(
                "accepted", message_id, status, reason_code="provider_accepted"
            )
        return FrozenEmailOutcome(
            "uncertain", http_status=status, reason_code="response_missing_id"
        )
    code = body.get("name")
    retryable = (
        status == 429
        or status >= 500
        or (status == 409 and code == "concurrent_idempotent_requests")
    )
    if not isinstance(code, str) or code not in _PROVIDER_CODES:
        code = "other_retryable_error" if retryable else "other_permanent_rejection"
    if not 400 <= status <= 599:
        return FrozenEmailOutcome(
            "uncertain", http_status=status, reason_code="transport_network_error"
        )
    return FrozenEmailOutcome(
        # A server error does not prove that the provider rejected the email.
        # Keep its evidence and retry rules, but never claim definite failure
        # after exhausting five uncertain handoffs.
        "uncertain" if status >= 500 else "rejected",
        http_status=status,
        provider_code=code,
        reason_code="provider_retryable" if retryable else "provider_rejected",
        retry_after_seconds=_retry_after_seconds(
            response.headers.get("Retry-After"), now=datetime.now(timezone.utc)
        ),
    )


class EmailServiceError(RuntimeError):
    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


class EmailDeliveryPaused(EmailServiceError):

    def __init__(self) -> None:
        super().__init__(dpp_email_delivery_policy.PAUSED_REASON)


class EmailTransportUnavailableError(EmailServiceError):
    def __init__(self) -> None:
        super().__init__(
            EMAIL_TRANSPORT_UNAVAILABLE,
            "Email transport is unavailable",
        )


class EmailDeliveryError(EmailServiceError):
    def __init__(self) -> None:
        super().__init__(
            EMAIL_DELIVERY_FAILED,
            "Failed to send email",
        )


class EmailRecipientOptedOut(EmailServiceError):
    def __init__(self) -> None:
        super().__init__(EMAIL_RECIPIENT_OPTED_OUT)


async def _unsubscribe_status(
    recipient: str, *, check_opt_out: bool, conn: Any | None,
) -> tuple[str, bool]:
    url = email_opt_out.unsubscribe_url(recipient)
    suppressed = check_opt_out and await email_opt_out.is_suppressed(recipient, conn=conn)
    return url, suppressed


def _render_resend_content(
    text_body: str | None,
    html_body: str | None,
    headers: Mapping[str, str] | None,
    url: str,
) -> dict[str, Any]:
    text, html = with_unsubscribe_footer(text_body or "", html_body, url)
    content: dict[str, Any] = {"html": html}
    if text_body is not None:
        content["text"] = text
    outgoing_headers = unsubscribe_headers(headers, url)
    if outgoing_headers:
        content["headers"] = outgoing_headers
    return content


async def send_email(
    to_email: str,
    subject: str,
    text_body: str | None = None,
    html_body: str | None = None,
    *,
    required: bool = False,
    idempotency_key: str | None = None,
    headers: Mapping[str, str] | None = None,
    purpose: Literal[
        "ordinary", "account_security", "credential_issued",
        "assessment_review", "assessment_teacher_notice",
    ] = "ordinary",
    conn: Any | None = None,
) -> EmailDeliveryResult:
    if dpp_email_delivery_policy.delivery_paused(purpose):
        raise EmailDeliveryPaused()
    recipient = to_email.strip()
    if text_body is None and html_body is None:
        logger.error("Email delivery failed due to missing body")
        raise EmailDeliveryError()

    if not settings.resend_api_key or not settings.email_from:
        if required:
            logger.error("Email transport unavailable provider=resend")
            raise EmailTransportUnavailableError()
        logger.info("Optional email delivery skipped provider=log_only")
        return EmailDeliveryResult(mode="log_only")

    try:
        url, suppressed = await _unsubscribe_status(
            recipient, check_opt_out=purpose not in {"account_security", "credential_issued"},
            conn=conn,
        )
    except Exception:
        # A storage or signer error may contain the private destination.
        url = None
    if url is None:
        raise EmailTransportUnavailableError()

    if suppressed:
        raise EmailRecipientOptedOut()

    payload: resend.Emails.SendParams = {
        "from": settings.email_from,
        "to": [recipient],
        "subject": subject,
        **_render_resend_content(text_body, html_body, headers, url),
    }

    try:
        response = await run_in_threadpool(
            _send_resend_message,
            payload,
            idempotency_key,
        )
    except Exception:
        # An SDK exception can include the complete request in its traceback.
        response = None
    if response is None:
        logger.error("Email delivery failed provider=resend")
        raise EmailDeliveryError()

    logger.info("Email sent provider=resend")
    provider_message_id = str(response.get("id") or "").strip()
    return EmailDeliveryResult(
        mode="sent",
        provider_message_id=provider_message_id or None,
    )


def _safe_header_text(value: object) -> bool:
    return isinstance(value, str) and value.isprintable()


@dataclass(slots=True)
class _TeacherHandoff:
    outcome: Literal["not_submitted", "uncertain", "accepted"] = "not_submitted"
    provider_message_id: str | None = None
    cancelled: bool = False


class TeacherEmailHandoffCancelled(asyncio.CancelledError):
    """Cancellation with settled evidence for the owning delivery journal."""

    def __init__(self, handoff: _TeacherHandoff) -> None:
        super().__init__(handoff.outcome)
        self.outcome = handoff.outcome
        self.provider_message_id = handoff.provider_message_id


async def _send_under_teacher_fence(
    payload: resend.Emails.SendParams, idempotency_key: str | None,
    ensure_current: Callable[[], None], handoff: _TeacherHandoff,
) -> None:
    # The synchronous SDK can keep running after its awaiting task is cancelled.
    # Shield the underlying worker and drain it before the resolver releases its fence.
    cancelled = Event()
    task = asyncio.current_task()

    def send_if_admitted() -> None:
        if cancelled.is_set() or (task is not None and task.cancelling()):
            return
        ensure_current()
        if cancelled.is_set() or (task is not None and task.cancelling()):
            return
        handoff.outcome = "uncertain"
        try:
            response = _send_resend_message(payload, idempotency_key)
            message_id = response.get("id")
        except Exception:
            # Even an SDK exception with a familiar class does not prove rejection.
            # Discard SDK request/response data before returning to the async caller.
            return
        if type(message_id) is str and re.fullmatch(r"[a-zA-Z0-9_-]{1,256}", message_id):
            handoff.provider_message_id = message_id
            handoff.outcome = "accepted"

    worker = asyncio.get_running_loop().run_in_executor(None, copy_context().run, send_if_admitted)
    try:
        await asyncio.shield(worker)
    except asyncio.CancelledError:
        handoff.cancelled = True
        cancelled.set()
        with CancelScope(shield=True):
            while not worker.done():
                try:
                    await asyncio.shield(worker)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            if not worker.cancelled():
                worker.exception()  # Observe its outcome without logging provider data.
        raise


async def send_teacher_email(
    *,
    source: TeacherMailSource,
    resolver: TeacherSenderResolver,
    to_email: str,
    subject: str,
    text_body: str | None,
    html_body: str | None = None,
    idempotency_key: str | None = None,
    headers: Mapping[str, str] | None = None,
    conn: Any | None = None,
) -> EmailDeliveryResult:
    """Internal, mandatory ordinary mail; the resolver owns the final sender fields."""
    if type(resolver) is not TeacherSenderResolver or type(source) is not TeacherMailSource:
        raise TeacherSenderBlocked("teacher_authority_unavailable")
    if dpp_email_delivery_policy.delivery_paused("ordinary"):
        raise EmailDeliveryPaused()
    if not settings.resend_api_key:
        raise EmailTransportUnavailableError()
    if text_body is None and html_body is None:
        raise EmailDeliveryError()
    if not _safe_header_text(to_email) or not _safe_header_text(subject):
        raise TeacherSenderBlocked("teacher_email_fields_invalid")
    if idempotency_key is not None and not _safe_header_text(idempotency_key):
        raise TeacherSenderBlocked("teacher_email_fields_invalid")
    recipient = to_email.strip()
    try:
        address = Address(addr_spec=recipient)
    except (ValueError, HeaderParseError):
        address = None
    if address is None or not address.username or not address.domain or address.addr_spec != recipient:
        raise TeacherSenderBlocked("teacher_email_fields_invalid")
    if headers is not None and not isinstance(headers, Mapping):
        raise TeacherSenderBlocked("teacher_email_headers_invalid")
    for name, value in (headers or {}).items():
        if (
            not isinstance(name, str)
            or name.lower() not in {"list-unsubscribe", "list-unsubscribe-post"}
            or not _safe_header_text(value)
        ):
            raise TeacherSenderBlocked("teacher_email_headers_invalid")

    handoff = _TeacherHandoff()
    try:
        try:
            url, suppressed = await _unsubscribe_status(recipient, check_opt_out=True, conn=conn)
        except Exception:
            url = None
        if url is None:
            raise EmailTransportUnavailableError()
        if suppressed:
            raise EmailRecipientOptedOut()

        # The footer owns these headers. Even admissible incoming values are regenerated.
        content = _render_resend_content(text_body, html_body, None, url)
        async with resolver.handoff(source, recipient=recipient) as sender:
            payload: resend.Emails.SendParams = {
                "from": sender.from_header,
                "reply_to": sender.reply_to,
                "to": [recipient],
                "subject": subject,
                **content,
            }
            await _send_under_teacher_fence(payload, idempotency_key, sender.ensure_current, handoff)
    except asyncio.CancelledError:
        handoff.cancelled = True
    except TeacherSenderBlocked as blocked:
        if not handoff.cancelled and handoff.outcome != "accepted" and (
            blocked.reason != "teacher_handoff_uncertain" or handoff.outcome != "not_submitted"
        ):
            raise
        logger.warning("Teacher email authority release requires reconciliation")
    except EmailServiceError:
        raise
    except Exception:
        # Local preparation and worker-start errors may contain private values.
        # Only the SDK entry boundary can change the closed submission evidence.
        logger.warning("Teacher email preparation or transport failed")

    if handoff.cancelled:
        raise TeacherEmailHandoffCancelled(handoff)
    if handoff.outcome == "accepted":
        return EmailDeliveryResult(mode="sent", provider_message_id=handoff.provider_message_id)
    if handoff.outcome == "not_submitted":
        raise EmailTransportUnavailableError()
    logger.warning("Teacher email handoff outcome requires reconciliation")
    raise TeacherSenderBlocked("teacher_handoff_uncertain")


async def send_invitation_email(
    *,
    to_email: str,
    token: str,
    required: bool,
) -> EmailDeliveryResult:
    normalized_token = str(token or "").strip()
    if not normalized_token:
        raise EmailDeliveryError()
    invitation_url = build_invitation_url(normalized_token)
    rendered_email = render_invitation_email(
        invitation_url=invitation_url,
        logo_url=resolve_email_logo_url(),
    )
    return await send_email(
        to_email=to_email,
        subject=rendered_email.subject,
        text_body=rendered_email.text_body,
        html_body=rendered_email.html_body,
        required=required,
    )


def build_invitation_url(token: str) -> str:
    base = (settings.frontend_base_url or _DEFAULT_FRONTEND_BASE_URL).rstrip("/")
    encoded_token = quote(token.strip(), safe="")
    return f"{base}/invite/{encoded_token}"


def resolve_email_logo_url() -> str:
    configured_url = str(getattr(settings, "brand_logo_url", "") or "").strip()
    if configured_url:
        return configured_url
    try:
        from .app_render_inputs_service import build_app_render_inputs_payload

        payload = build_app_render_inputs_payload()
        resolved_url = payload.get("brand", {}).get("logo", {}).get("resolved_url", "")
        normalized_url = str(resolved_url or "").strip()
        if normalized_url:
            return normalized_url
    except Exception:
        logger.debug("Invitation email logo resolved from fallback")
    return _INVITATION_LOGO_FALLBACK_URL


def _invitation_logo_url() -> str:
    return resolve_email_logo_url()


def _send_resend_message(
    payload: resend.Emails.SendParams,
    idempotency_key: str | None = None,
) -> dict[str, object]:
    resend.api_key = settings.resend_api_key
    options: resend.Emails.SendOptions | None = (
        {"idempotency_key": idempotency_key} if idempotency_key is not None else None
    )
    return dict(resend.Emails.send(payload, options=options))


__all__ = [
    "EMAIL_DELIVERY_FAILED",
    "EMAIL_TRANSPORT_UNAVAILABLE",
    "EmailDeliveryError",
    "EmailDeliveryResult",
    "EmailServiceError",
    "EmailTransportUnavailableError",
    "build_invitation_url",
    "resolve_email_logo_url",
    "send_email",
    "send_invitation_email",
]
