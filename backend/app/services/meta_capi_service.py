
from __future__ import annotations

import hashlib
import ipaddress
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Mapping

import httpx
from fastapi import Request

from ..config import settings
from ..repositories import auth_subjects as auth_subjects_repo
from ..repositories import marketing_consent as marketing_consent_repo
from ..repositories import orders as orders_repo

logger = logging.getLogger(__name__)

METADATA_KEY = "meta_capi"
EVENT_PURCHASE = "Purchase"
EVENT_COMPLETE_REGISTRATION = "CompleteRegistration"
ACTION_SOURCE_WEBSITE = "website"

ALLOWED_USER_DATA_KEYS = frozenset(
    {"client_ip_address", "client_user_agent", "fbp", "fbc", "em", "external_id"}
)
IDENTITY_USER_DATA_KEYS = frozenset({"em", "external_id"})
# A code constant, not a setting: the banner text that names the hashed e-mail
# and account id is v4, and a deployment must not be able to lower it.
# `META_CAPI_MIN_CONSENT_VERSION` stays separate (v3 consents keep the four
# base keys until they answer v4).
MIN_CONSENT_VERSION_FOR_IDENTITY = 4
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

# Meta accepts website events up to seven days after `event_time`.
MAX_EVENT_AGE_SECONDS = 7 * 24 * 3600
MAX_SEND_ATTEMPTS = 8
GRAPH_HOST = "https://graph.facebook.com"

# Hash-routed frontend paths the events are attributed to. Never a query.
SOURCE_PATH_PURCHASE = "#/checkout/return"
SOURCE_PATH_REGISTRATION = "#/signup"

STATUS_PENDING = "pending"
STATUS_SENDING = "sending"
STATUS_SENT = "sent"
STATUS_FAILED = "failed"
STATUS_EXPIRED = "expired"
STATUS_GIVEN_UP = "given_up"
STATUS_REVOKED = "revoked"

# Statuses that may still turn into a send. Everything else is terminal and
# already minimised.
RETRYABLE_STATUSES = (STATUS_PENDING, STATUS_FAILED, STATUS_SENDING)
# A claim older than this is a dead sender, not a send in flight.
STALE_CLAIM_SECONDS = 10 * 60

# Meta's cookies have four parts, optionally followed by a builder appendix:
# fb.<subdomain index>.<ms timestamp>.<payload>[.<appendix>]. Preserve the
# actual cookie, including that appendix; it is not part of the click id.
# facebook/capi-param-builder client_js/shared/model/{cookies,constants}.js
# defines six legacy tokens and an eight-character base64url appendix.
_COOKIE_APPENDIX = r"(?:AQ|Ag|Aw|BA|BQ|Bg|[0-9A-Za-z_-]{8})"
_FBP_RE = re.compile(
    rf"^fb\.[0-9]\.[0-9]{{9,16}}\.[0-9A-Za-z_-]{{1,64}}(?:\.{_COOKIE_APPENDIX})?$"
)
_FBC_RE = re.compile(
    rf"^fb\.[0-9]\.[0-9]{{9,16}}\.[0-9A-Za-z_-]{{1,512}}(?:\.{_COOKIE_APPENDIX})?$"
)
_EVENT_ID_RE = re.compile(r"^[0-9A-Za-z_-]{8,64}$")
_MAX_USER_AGENT = 512

_transport_override: httpx.AsyncBaseTransport | None = None


class MetaCapiError(RuntimeError):
    pass


@dataclass(frozen=True)
class ConversionSignal:
    fbp: str
    fbc: str | None
    client_ip: str | None
    client_user_agent: str | None
    consent_version: int
    captured_at: datetime


@dataclass(frozen=True)
class HashedIdentity:
    """The account's hashed match keys. Never carries a raw value."""

    em: str | None
    external_id: str | None


def normalized_email_sha256(email: Any) -> str | None:
    if not isinstance(email, str):
        return None
    normalized = email.strip().lower()
    if not normalized or "@" not in normalized:
        return None
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def external_id_sha256(user_id: Any) -> str | None:
    try:
        canonical = str(uuid.UUID(str(user_id).strip()))
    except (ValueError, TypeError, AttributeError):
        return None
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def hashed_identity(
    *, consent_version: int, email: Any, user_id: Any
) -> HashedIdentity | None:
    """The hashed account keys an event may carry, or None.

    None below MIN_CONSENT_VERSION_FOR_IDENTITY: an older consent never named
    the e-mail or the account id, whatever the caller has in hand."""
    if (
        isinstance(consent_version, bool)
        or not isinstance(consent_version, int)
        or consent_version < MIN_CONSENT_VERSION_FOR_IDENTITY
    ):
        return None
    em = normalized_email_sha256(email)
    external_id = external_id_sha256(user_id)
    if em is None and external_id is None:
        return None
    return HashedIdentity(em=em, external_id=external_id)


def enabled() -> bool:
    return bool(
        (settings.meta_capi_access_token or "").strip()
        and (settings.meta_pixel_id or "").strip()
    )


# What the account's consent ledger says right now (`ledger_state`).
LEDGER_OPEN = "open"
LEDGER_DECLINED = "declined"
LEDGER_UNREADABLE = "unreadable"


async def ledger_state(user_id: Any) -> str:
    subject = str(user_id or "").strip()
    if not subject:
        return LEDGER_OPEN
    try:
        decision = await marketing_consent_repo.latest_decision(user_id=subject)
    except Exception as exc:  # noqa: BLE001 - fail closed, never raise into a checkout
        logger.warning(
            "meta_capi_consent_ledger_read_failed error_type=%s",
            type(exc).__name__,
            extra={"_aveli_safe_fields_only": True},
        )
        return LEDGER_UNREADABLE
    if (
        isinstance(decision, Mapping)
        and decision.get("choice") == marketing_consent_repo.CHOICE_DECLINED
    ):
        return LEDGER_DECLINED
    return LEDGER_OPEN


def set_transport_for_tests(transport: httpx.AsyncBaseTransport | None) -> None:
    global _transport_override
    _transport_override = transport


# --------------------------------------------------------------------------
# Signal capture (checkout creation / registration request)
# --------------------------------------------------------------------------


def _valid_ip(value: Any) -> str | None:
    """A literal IPv4/IPv6 address or nothing — never a proxy's free text."""
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if candidate.startswith("[") and "]" in candidate:  # [v6]:port
        candidate = candidate[1 : candidate.index("]")]
    elif candidate.count(":") == 1:  # v4:port
        candidate = candidate.split(":")[0]
    try:
        parsed = ipaddress.ip_address(candidate)
    except ValueError:
        return None
    return str(parsed)


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = _valid_ip(forwarded.split(",")[0])
        if first is not None:
            return first
    if request.client and request.client.host:
        return _valid_ip(request.client.host)
    return None


def _clean_cookie(value: Any, pattern: re.Pattern[str]) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate or not pattern.fullmatch(candidate):
        return None
    return candidate


def _signal_payload_rejection(raw: Any) -> str | None:
    """Fixed reason codes only; never return any supplied value."""
    if not isinstance(raw, Mapping):
        return "invalid_signal_object"
    fbp = _clean_cookie(raw.get("fbp"), _FBP_RE)
    if fbp is None:
        return "invalid_fbp"
    version = raw.get("consent_version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        return "invalid_consent_version"
    # A consent answered under an older banner does not cover the server
    # twin; the client bumps in lockstep (ConsentService.consentVersion).
    if version < int(settings.meta_capi_min_consent_version or 1):
        return "outdated_consent_version"
    return None


def parse_signal_payload(raw: Any) -> tuple[str, str | None, int] | None:
    """The client's `marketing_signal` object → (fbp, fbc, consent_version).

    Fail-closed: a missing or malformed `fbp` means no signal at all, and a
    consent version below 1 is not a recorded consent."""
    if _signal_payload_rejection(raw) is not None:
        return None
    return (
        raw["fbp"].strip(),
        _clean_cookie(raw.get("fbc"), _FBC_RE),
        raw["consent_version"],
    )


def _clean_user_agent(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate:
        return None
    return candidate[:_MAX_USER_AGENT]


def signal_rejection_reason(raw: Any, request: Request) -> str | None:
    """Explain a refused capture using the same validators as capture_signal."""
    reason = _signal_payload_rejection(raw)
    if reason is not None:
        return reason
    if _clean_user_agent(request.headers.get("user-agent")) is None:
        return "missing_user_agent"
    return None


def capture_signal(raw: Any, request: Request) -> ConversionSignal | None:
    parsed = parse_signal_payload(raw)
    if parsed is None:
        return None
    fbp, fbc, version = parsed
    # Meta requires client_user_agent on every website event; without it the
    # event would be rejected, so there is no signal to keep.
    user_agent = _clean_user_agent(request.headers.get("user-agent"))
    if user_agent is None:
        return None
    return ConversionSignal(
        fbp=fbp,
        fbc=fbc,
        client_ip=_client_ip(request),
        client_user_agent=user_agent,
        consent_version=version,
        captured_at=datetime.now(timezone.utc),
    )


def signal_to_metadata(signal: ConversionSignal) -> dict[str, Any]:
    return {
        "fbp": signal.fbp,
        "fbc": signal.fbc,
        "client_ip": signal.client_ip,
        "client_user_agent": signal.client_user_agent,
        "consent_version": signal.consent_version,
        "captured_at": signal.captured_at.isoformat(),
        "status": STATUS_PENDING,
        "attempts": 0,
    }


def signal_from_metadata(entry: Any) -> ConversionSignal | None:
    if not isinstance(entry, Mapping):
        return None
    fbp = _clean_cookie(entry.get("fbp"), _FBP_RE)
    if fbp is None:
        return None
    version = entry.get("consent_version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        return None
    if version < int(settings.meta_capi_min_consent_version or 1):
        return None
    captured = _parse_datetime(entry.get("captured_at")) or datetime.now(timezone.utc)
    # Stored values are re-validated: a record is only trusted for what it
    # provably is, not for where it came from.
    user_agent = _clean_user_agent(entry.get("client_user_agent"))
    if user_agent is None:
        return None
    return ConversionSignal(
        fbp=fbp,
        fbc=_clean_cookie(entry.get("fbc"), _FBC_RE),
        client_ip=_valid_ip(entry.get("client_ip")),
        client_user_agent=user_agent,
        consent_version=version,
        captured_at=captured,
    )


async def attach_signal_to_order(
    *,
    order_id: str,
    user_id: str,
    signal: ConversionSignal | None,
    conn: Any | None = None,
) -> bool:
    if signal is None or not order_id:
        return False
    if not enabled():
        return False
    if await ledger_state(user_id) != LEDGER_OPEN:
        await clear_signal_on_order(order_id, conn=conn)
        return False
    try:
        await orders_repo.merge_order_metadata(
            order_id,
            {METADATA_KEY: signal_to_metadata(signal)},
            conn=conn,
        )
    except Exception as exc:  # noqa: BLE001 - never let measurement break a checkout
        logger.warning(
            "meta_capi_signal_attach_failed order_id=%s error_type=%s",
            order_id,
            type(exc).__name__,
        )
        return False
    return True


# --------------------------------------------------------------------------
# Event construction
# --------------------------------------------------------------------------


def _event_source_url(path: str) -> str:
    base = (settings.frontend_base_url or "https://example.invalid").strip().rstrip("/")
    if "?" in path:
        raise MetaCapiError("event_source_url must not carry a query string")
    return f"{base}/{path.lstrip('/')}"


def _user_data(
    signal: ConversionSignal, identity: HashedIdentity | None = None
) -> dict[str, str]:
    if not signal.client_user_agent:
        raise MetaCapiError("client_user_agent is required for website events")
    data: dict[str, str] = {
        "fbp": signal.fbp,
        "client_user_agent": signal.client_user_agent,
    }
    if signal.fbc:
        data["fbc"] = signal.fbc
    if signal.client_ip:
        data["client_ip_address"] = signal.client_ip
    if identity is not None:
        # Second lock behind hashed_identity(): a caller that slips must not
        # widen what an older consent covers.
        if signal.consent_version < MIN_CONSENT_VERSION_FOR_IDENTITY:
            raise MetaCapiError("hashed identity requires consent version 4")
        # Only a finished digest passes; a raw value is dropped, never hashed
        # here a second time.
        if isinstance(identity.em, str) and _SHA256_HEX_RE.fullmatch(identity.em):
            data["em"] = identity.em
        if isinstance(identity.external_id, str) and _SHA256_HEX_RE.fullmatch(
            identity.external_id
        ):
            data["external_id"] = identity.external_id
    unexpected = set(data) - ALLOWED_USER_DATA_KEYS
    if unexpected:
        raise MetaCapiError(f"user_data carries keys outside DP-MPI-111: {sorted(unexpected)}")
    return data


def _clamped_event_time(event_time: datetime | None) -> int:
    now = datetime.now(timezone.utc)
    moment = event_time or now
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if moment > now:
        moment = now
    return int(moment.timestamp())


def event_is_too_old(event_time: datetime | None) -> bool:
    if event_time is None:
        return False
    moment = event_time if event_time.tzinfo else event_time.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - moment > timedelta(seconds=MAX_EVENT_AGE_SECONDS)


def build_event(
    *,
    event_name: str,
    event_id: str,
    signal: ConversionSignal,
    event_time: datetime | None,
    source_path: str,
    custom_data: Mapping[str, Any] | None = None,
    identity: HashedIdentity | None = None,
) -> dict[str, Any]:
    if not _EVENT_ID_RE.match(event_id):
        raise MetaCapiError("event_id is not a dedup-safe identifier")
    event: dict[str, Any] = {
        "event_name": event_name,
        "event_time": _clamped_event_time(event_time),
        "event_id": event_id,
        "action_source": ACTION_SOURCE_WEBSITE,
        "event_source_url": _event_source_url(source_path),
        "user_data": _user_data(signal, identity),
    }
    if custom_data:
        event["custom_data"] = dict(custom_data)
    return event


def purchase_custom_data(amount_cents: int | None, currency: str | None) -> dict[str, Any]:
    """Mirror of the pixel's Purchase params: value in major units and the
    lower-case ISO code, both only when the server actually knows them."""
    if (
        amount_cents is None
        or isinstance(amount_cents, bool)
        or not isinstance(amount_cents, int)
        or not isinstance(currency, str)
        or not currency.strip()
    ):
        return {}
    return {"value": amount_cents / 100, "currency": currency.strip().lower()}


# --------------------------------------------------------------------------
# Transport
# --------------------------------------------------------------------------


async def send_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    pixel_id = settings.meta_pixel_id
    if not enabled() or not pixel_id:
        raise MetaCapiError("Conversions API is not configured")
    body: dict[str, Any] = {
        "data": events,
        "access_token": settings.meta_capi_access_token,
    }
    test_code = (settings.meta_capi_test_event_code or "").strip()
    if test_code:
        body["test_event_code"] = test_code
    version = (settings.meta_capi_graph_version or "v26.0").strip()
    url = f"{GRAPH_HOST}/{version}/{pixel_id.strip()}/events"
    timeout = httpx.Timeout(settings.meta_capi_timeout_seconds)
    client_kwargs: dict[str, Any] = {"timeout": timeout}
    if _transport_override is not None:
        client_kwargs["transport"] = _transport_override
    try:
        async with httpx.AsyncClient(**client_kwargs) as client:
            response = await client.post(url, json=body)
    except httpx.HTTPError as exc:
        raise MetaCapiError(f"transport_error:{type(exc).__name__}") from exc
    try:
        parsed = response.json()
    except ValueError:
        parsed = {}
    if response.status_code >= 400 or not isinstance(parsed, Mapping):
        error = parsed.get("error") if isinstance(parsed, Mapping) else None
        code = error.get("code") if isinstance(error, Mapping) else None
        raise MetaCapiError(f"graph_error:status={response.status_code}:code={code}")
    return dict(parsed)


# --------------------------------------------------------------------------
# Purchase — from the order the webhook just settled
# --------------------------------------------------------------------------


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def _minimised(entry: Mapping[str, Any], **changes: Any) -> dict[str, Any]:
    """The stored record after the event is done with: outcome kept, keys gone."""
    kept = {
        "consent_version": entry.get("consent_version"),
        "captured_at": entry.get("captured_at"),
        "attempts": entry.get("attempts", 0),
        "paid_at": entry.get("paid_at"),
        "amount_cents": entry.get("amount_cents"),
        "currency": entry.get("currency"),
        "fbp": None,
        "fbc": None,
        "client_ip": None,
        "client_user_agent": None,
    }
    kept.update(changes)
    return kept


def _entry_of(order: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    if not order:
        return None
    metadata = order.get("metadata")
    if not isinstance(metadata, Mapping):
        return None
    entry = metadata.get(METADATA_KEY)
    return entry if isinstance(entry, Mapping) else None


async def _write_status(
    order_id: str,
    patch: Mapping[str, Any],
    *,
    conn: Any | None = None,
) -> None:
    try:
        await orders_repo.merge_order_metadata(order_id, {METADATA_KEY: dict(patch)}, conn=conn)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "meta_capi_status_write_failed order_id=%s error_type=%s",
            order_id,
            type(exc).__name__,
        )


async def record_paid_order(
    order: Mapping[str, Any],
    *,
    amount_cents: int | None,
    currency: str | None,
    paid_at: datetime | None,
    conn: Any | None = None,
) -> bool:
    order_id = str(order.get("id") or "")
    if not order_id or not enabled():
        return False
    try:
        if conn is not None:
            async with conn.transaction():
                return await _stamp_paid(order_id, amount_cents, currency, paid_at, conn)
        return await _stamp_paid(order_id, amount_cents, currency, paid_at, None)
    except Exception as exc:  # noqa: BLE001 - measurement must never break a settlement
        logger.warning(
            "meta_capi_paid_stamp_failed order_id=%s error_type=%s",
            order_id,
            type(exc).__name__,
        )
        return False


async def _stamp_paid(
    order_id: str,
    amount_cents: int | None,
    currency: str | None,
    paid_at: datetime | None,
    conn: Any | None,
) -> bool:
    fresh = await orders_repo.get_order(order_id, conn=conn)
    entry = _entry_of(fresh)
    if entry is None or signal_from_metadata(entry) is None:
        return False
    if str(entry.get("status") or STATUS_PENDING) not in RETRYABLE_STATUSES:
        return False
    stamped = dict(entry)
    stamped["status"] = STATUS_PENDING
    stamped["paid_at"] = (paid_at or datetime.now(timezone.utc)).isoformat()
    if isinstance(amount_cents, int) and not isinstance(amount_cents, bool):
        stamped["amount_cents"] = amount_cents
    if isinstance(currency, str) and currency.strip():
        stamped["currency"] = currency.strip().lower()
    updated = await orders_repo.merge_order_metadata_if_status(
        order_id,
        {METADATA_KEY: stamped},
        allowed_statuses=RETRYABLE_STATUSES,
        conn=conn,
    )
    return updated is not None


async def _identity_for_user(user_id: Any, consent_version: int) -> HashedIdentity | None:
    if consent_version < MIN_CONSENT_VERSION_FOR_IDENTITY or not user_id:
        return None
    try:
        subject = await auth_subjects_repo.get_auth_subject(str(user_id))
    except Exception as exc:  # noqa: BLE001 - measurement never blocks a send
        logger.warning(
            "meta_capi_identity_lookup_failed error_type=%s",
            type(exc).__name__,
            extra={"_aveli_safe_fields_only": True},
        )
        return None
    if not subject or str(subject.get("deletion_state") or "") != "active":
        return None
    return hashed_identity(
        consent_version=consent_version,
        email=subject.get("email"),
        user_id=user_id,
    )


async def report_purchase_for_order(
    order_id: str,
    *,
    amount_cents: int | None,
    currency: str | None,
    event_time: datetime | None,
    conn: Any | None = None,
) -> str:
    if not enabled():
        return "disabled"
    order = await orders_repo.get_order(order_id, conn=conn)
    if not order:
        return "no_order"
    entry = _entry_of(order)
    if entry is None:
        return "no_signal"
    status = str(entry.get("status") or STATUS_PENDING)
    if status == STATUS_SENT:
        return "already_sent"
    if status in {STATUS_EXPIRED, STATUS_GIVEN_UP, STATUS_REVOKED}:
        return status
    if status == STATUS_SENDING:
        claimed_at = _parse_datetime(entry.get("claimed_at"))
        if claimed_at and datetime.now(timezone.utc) - claimed_at < timedelta(seconds=STALE_CLAIM_SECONDS):
            return "in_flight"
    signal = signal_from_metadata(entry)
    if signal is None:
        await _write_status(
            order_id,
            _minimised(entry, status=STATUS_GIVEN_UP, last_error="no_usable_signal"),
            conn=conn,
        )
        return "no_signal"

    # The ledger outranks the device that captured the signal: a withdrawal
    # recorded elsewhere after checkout means no Purchase, and the keys go now.
    ledger = await ledger_state(order.get("user_id"))
    if ledger == LEDGER_DECLINED:
        await _write_status(
            order_id,
            _minimised(
                entry,
                status=STATUS_REVOKED,
                revoked_at=datetime.now(timezone.utc).isoformat(),
            ),
            conn=conn,
        )
        return STATUS_REVOKED
    if ledger != LEDGER_OPEN:
        return "ledger_unreadable"

    paid_at = _parse_datetime(entry.get("paid_at")) or event_time or _parse_datetime(order.get("updated_at"))
    stamped_amount = entry.get("amount_cents")
    if isinstance(stamped_amount, int) and not isinstance(stamped_amount, bool):
        amount_cents = stamped_amount
    stamped_currency = entry.get("currency")
    if isinstance(stamped_currency, str) and stamped_currency.strip():
        currency = stamped_currency
    if event_is_too_old(paid_at):
        await _write_status(order_id, _minimised(entry, status=STATUS_EXPIRED), conn=conn)
        return "expired"
    attempts = int(entry.get("attempts") or 0)
    if attempts >= MAX_SEND_ATTEMPTS:
        await _write_status(order_id, _minimised(entry, status=STATUS_GIVEN_UP), conn=conn)
        return "given_up"

    # Claim before send. Whoever loses this update does not send.
    claim = dict(entry)
    claim.update(
        status=STATUS_SENDING,
        attempts=attempts + 1,
        claimed_at=datetime.now(timezone.utc).isoformat(),
        paid_at=(paid_at.isoformat() if paid_at else None),
    )
    claimed = await orders_repo.merge_order_metadata_if_status(
        order_id, {METADATA_KEY: claim}, allowed_statuses=RETRYABLE_STATUSES, conn=conn
    )
    if claimed is None:
        return "in_flight"

    identity = None
    if signal.consent_version >= MIN_CONSENT_VERSION_FOR_IDENTITY:
        identity = await _identity_for_user(order.get("user_id"), signal.consent_version)

    try:
        event = build_event(
            event_name=EVENT_PURCHASE,
            event_id=order_id,
            signal=signal,
            event_time=paid_at,
            source_path=SOURCE_PATH_PURCHASE,
            custom_data=purchase_custom_data(amount_cents, currency),
            identity=identity,
        )
        result = await send_events([event])
    except MetaCapiError as exc:
        # The record is replaced wholesale (jsonb `||` is shallow): the retry
        # is written with every key it still needs.
        await _write_status(
            order_id,
            {**claim, "status": STATUS_FAILED, "last_error": str(exc)[:200]},
            conn=conn,
        )
        logger.warning(
            "meta_capi_purchase_failed order_id=%s attempt=%s error=%s",
            order_id,
            attempts + 1,
            str(exc)[:200],
        )
        return "failed"

    await _write_status(
        order_id,
        _minimised(
            claim,
            status=STATUS_SENT,
            sent_at=datetime.now(timezone.utc).isoformat(),
            events_received=result.get("events_received"),
            fbtrace_id=result.get("fbtrace_id"),
        ),
        conn=conn,
    )
    logger.info(
        "meta_capi_purchase_sent order_id=%s events_received=%s",
        order_id,
        result.get("events_received"),
    )
    return "sent"


# --------------------------------------------------------------------------
# Revocation — the learner turned marketing measurement off
# --------------------------------------------------------------------------


async def clear_signal_on_order(order_id: str, *, conn: Any | None = None) -> bool:
    if not order_id:
        return False
    try:
        fresh = await orders_repo.get_order(order_id, conn=conn)
        entry = _entry_of(fresh)
        if entry is None or str(entry.get("status") or "") not in RETRYABLE_STATUSES:
            return False
        updated = await orders_repo.merge_order_metadata_if_status(
            order_id,
            {METADATA_KEY: _minimised(entry, status=STATUS_REVOKED, revoked_at=datetime.now(timezone.utc).isoformat())},
            allowed_statuses=RETRYABLE_STATUSES,
            conn=conn,
        )
        return updated is not None
    except Exception as exc:  # noqa: BLE001
        logger.warning("meta_capi_signal_clear_failed order_id=%s error_type=%s", order_id, type(exc).__name__)
        return False


async def revoke_signals_for_user(user_id: str) -> int:
    """Honours a withdrawn consent for everything not yet sent: the stored
    keys on the learner's unsent orders are nulled and the records marked
    `revoked`, so the worker has nothing left to send. Called from the
    learner's own request; returns the number of records revoked."""
    if not user_id:
        return 0
    rows = await orders_repo.list_orders_with_unsent_meta_capi_for_user(user_id, limit=200)
    revoked = 0
    for row in rows:
        order_id = str(row.get("id") or "")
        entry = _entry_of(row)
        if not order_id or entry is None:
            continue
        updated = await orders_repo.merge_order_metadata_if_status(
            order_id,
            {METADATA_KEY: _minimised(entry, status=STATUS_REVOKED, revoked_at=datetime.now(timezone.utc).isoformat())},
            allowed_statuses=RETRYABLE_STATUSES,
        )
        if updated is not None:
            revoked += 1
    if revoked:
        logger.info("meta_capi_signals_revoked count=%s", revoked)
    return revoked


# --------------------------------------------------------------------------
# CompleteRegistration — from the learner's own request, right after signup
# --------------------------------------------------------------------------


async def report_complete_registration(
    *,
    event_id: str,
    signal: ConversionSignal,
    event_time: datetime | None = None,
    identity: HashedIdentity | None = None,
) -> str:
    """`identity` is worked out by the caller from the session (see
    `routes/marketing_signals.py`), never here and never from the payload;
    `_user_data` refuses it for a consent below v4."""
    if not enabled():
        return "disabled"
    # Correlate a browser event with its Graph receipt without logging the raw
    # caller-supplied identifier or the request's account/cookie context.
    event_id_sha256 = hashlib.sha256(event_id.encode("utf-8")).hexdigest()
    try:
        event = build_event(
            event_name=EVENT_COMPLETE_REGISTRATION,
            event_id=event_id,
            signal=signal,
            event_time=event_time,
            source_path=SOURCE_PATH_REGISTRATION,
            identity=identity,
        )
        result = await send_events([event])
    except MetaCapiError as exc:
        logger.warning(
            "meta_capi_registration_failed error=%s event_id_sha256=%s",
            str(exc)[:200],
            event_id_sha256,
            extra={"_aveli_safe_fields_only": True},
        )
        return "failed"
    received = result.get("events_received")
    if type(received) is int and received == 1:
        # First-party receipt only. Never adds campaign data to Meta.
        from ..repositories import marketing_attribution
        try:
            await marketing_attribution.record_receipt(event_id=event_id)
        except Exception:
            logger.warning("marketing_attribution_receipt_not_recorded", extra={"_aveli_safe_fields_only": True})
    # Tie the click actually present in the outgoing event to this registration.
    # The event-specific digest supports a local equality check without logging
    # the cookie, its timestamp, or a stable cross-registration click digest.
    # This remains pseudonymous log data; nothing is added to the Meta payload.
    fbc = _clean_cookie(event["user_data"].get("fbc"), _FBC_RE)
    click_digest = None
    if fbc is not None:
        click_id = fbc.split(".")[3]
        material = f"aveli:registration-click:v1\0{event['event_id']}\0{click_id}"
        click_digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    logger.info(
        "meta_capi_registration_sent events_received=%s event_id_sha256=%s "
        "fbc_click_event_sha256=%s",
        received if type(received) is int and received >= 0 else None,
        event_id_sha256,
        click_digest,
        extra={"_aveli_safe_fields_only": True},
    )
    return "sent"


async def report_complete_registration_safely(
    *,
    event_id: str,
    signal: ConversionSignal,
    event_time: datetime | None = None,
    identity: HashedIdentity | None = None,
) -> None:
    try:
        await report_complete_registration(
            event_id=event_id, signal=signal, event_time=event_time, identity=identity
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "meta_capi_registration_task_failed error_type=%s event_id_sha256=%s",
            type(exc).__name__,
            hashlib.sha256(event_id.encode("utf-8")).hexdigest(),
            extra={"_aveli_safe_fields_only": True},
        )


# --------------------------------------------------------------------------
# Sweeps (meta_capi_worker)
# --------------------------------------------------------------------------

ReportFn = Callable[..., Awaitable[str]]


async def retry_pending_purchases(*, limit: int = 50, report: ReportFn | None = None) -> dict[str, int]:
    """Second chance for Purchase events whose first send failed or never ran.

    Paid orders only; the order's own amount/currency are the truth here,
    exactly what the webhook would have sent."""
    outcomes: dict[str, int] = {}
    if not enabled():
        return outcomes
    rows = await orders_repo.list_paid_orders_with_pending_meta_capi(limit=limit)
    reporter = report or report_purchase_for_order
    for row in rows:
        order_id = str(row.get("id") or "")
        if not order_id:
            continue
        entry = _entry_of(row)
        paid_at = _parse_datetime(entry.get("paid_at")) if entry else None
        outcome = await reporter(
            order_id,
            amount_cents=row.get("amount_cents"),
            currency=row.get("currency"),
            event_time=paid_at or _parse_datetime(row.get("updated_at")),
        )
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    return outcomes


async def purge_stale_signals(*, limit: int = 200) -> int:
    """Data minimisation for signals that never became a sent event: a
    checkout abandoned, expired or refunded still holds the keys captured at
    creation. Anything older than Meta's own seven-day window can never be
    sent, so the keys are nulled and the record marked `expired`.

    Runs whether or not the Conversions API is configured: keys stored while
    it was on must not outlive the window just because it was turned off."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=MAX_EVENT_AGE_SECONDS)
    rows = await orders_repo.list_orders_with_stale_meta_capi(older_than=cutoff, limit=limit)
    purged = 0
    for row in rows:
        order_id = str(row.get("id") or "")
        entry = _entry_of(row)
        if not order_id or entry is None:
            continue
        updated = await orders_repo.merge_order_metadata_if_status(
            order_id,
            {METADATA_KEY: _minimised(entry, status=STATUS_EXPIRED)},
            allowed_statuses=RETRYABLE_STATUSES,
        )
        if updated is not None:
            purged += 1
    if purged:
        logger.info("meta_capi_stale_signals_purged count=%s", purged)
    return purged
