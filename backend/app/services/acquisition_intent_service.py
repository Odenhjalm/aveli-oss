from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from typing import Any, Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID, uuid4

from ..repositories import acquisition_intents as acquisition_intents_repo
from ..schemas.acquisition import AcquisitionIntentCreateRequest
from . import (
    discovery_projection_service,
    special_offer_closed_state,
    special_offer_share_link_service,
)


INTENT_TTL_DAYS = 30
_TOKEN_BYTES = 32
_CAMPAIGN_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_SAFE_PATH_MAX_LENGTH = 512


@dataclass(frozen=True)
class PreparedAcquisitionIntent:
    row: Mapping[str, Any]
    metadata: dict[str, str]
    bound_to_user: bool = False


class AcquisitionIntentError(Exception):
    def __init__(
        self,
        error_code: str,
        *,
        status_code: int = 400,
        message: str | None = None,
    ) -> None:
        super().__init__(error_code)
        self.error_code = error_code
        self.status_code = status_code
        # Supply a Swedish message for learner-facing errors.
        self.message = message


def _as_uuid_text(value: Any, *, field_name: str) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    if not normalized:
        return None
    try:
        return str(UUID(normalized))
    except ValueError as exc:
        raise AcquisitionIntentError(
            f"{field_name}_invalid",
            status_code=400,
        ) from exc


def _normalized_campaign_id(value: str | None) -> str | None:
    normalized = str(value or "").strip()
    if not normalized:
        return None
    if _CAMPAIGN_ID_RE.fullmatch(normalized) is None:
        raise AcquisitionIntentError("campaign_id_invalid", status_code=400)
    return normalized


def _safe_internal_path(value: str | None, *, fallback: str) -> str:
    raw = str(value or "").strip() or fallback
    if len(raw) > _SAFE_PATH_MAX_LENGTH:
        raise AcquisitionIntentError("destination_path_invalid", status_code=400)
    if any(ord(ch) < 32 for ch in raw) or "\\" in raw:
        raise AcquisitionIntentError("destination_path_invalid", status_code=400)
    parsed = urlsplit(raw)
    if parsed.scheme or parsed.netloc or not parsed.path.startswith("/"):
        raise AcquisitionIntentError("destination_path_invalid", status_code=400)
    if parsed.path.startswith("//"):
        raise AcquisitionIntentError("destination_path_invalid", status_code=400)
    return urlunsplit(("", "", parsed.path, parsed.query, ""))


def _without_public_attribution_query(
    value: str,
    *,
    strip_campaign_id: bool = False,
) -> str:
    parsed = urlsplit(value)
    forbidden = {"offer_link", "referrer_user_id"}
    if strip_campaign_id:
        forbidden.add("campaign_id")
    filtered_query = urlencode(
        [
            (key, query_value)
            for key, query_value in parse_qsl(parsed.query, keep_blank_values=True)
            if key not in forbidden
        ]
    )
    return urlunsplit(("", "", parsed.path, filtered_query, ""))


def _new_token() -> str:
    return token_urlsafe(_TOKEN_BYTES)


def _hash_token(token: str) -> str:
    normalized = str(token or "").strip()
    if not normalized:
        raise AcquisitionIntentError(
            "acquisition_intent_token_required", status_code=400
        )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _token_matches(row: Mapping[str, Any], token: str | None) -> bool:
    expected = str(row.get("anonymous_token_hash") or "").strip()
    if not expected:
        return False
    return (
        hashlib.sha256(str(token or "").strip().encode("utf-8")).hexdigest() == expected
    )


def _is_expired(row: Mapping[str, Any], *, now: datetime | None = None) -> bool:
    raw = row.get("expires_at")
    if not isinstance(raw, datetime):
        return True
    expires_at = raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    return expires_at <= (now or datetime.now(timezone.utc))


def _closed_offer_error(
    exc: discovery_projection_service.DiscoveryProjectionError,
) -> AcquisitionIntentError | None:
    """Return the closure code and message without creating a purchase intent."""
    if exc.error_code not in special_offer_closed_state.CLOSED_REASON_CODES:
        return None
    return AcquisitionIntentError(
        exc.error_code,
        status_code=409,
        message=special_offer_closed_state.CLOSED_MESSAGE_SV,
    )


async def _assert_public_offer_available(offer_id: str) -> None:
    try:
        await discovery_projection_service.read_special_offer_package_view(offer_id)
    except discovery_projection_service.DiscoveryProjectionError as exc:
        closed = _closed_offer_error(exc)
        if closed is not None:
            raise closed from exc
        raise AcquisitionIntentError(
            "offer_not_public",
            status_code=exc.status_code,
        ) from exc


async def _share_link_error(
    exc: special_offer_share_link_service.SpecialOfferShareLinkError,
) -> AcquisitionIntentError:
    if exc.special_offer_id is not None:
        try:
            linked_offer_id = str(UUID(exc.special_offer_id))
        except ValueError:
            linked_offer_id = None
        if linked_offer_id is not None:
            try:
                await discovery_projection_service.read_special_offer_package_view(
                    linked_offer_id
                )
            except discovery_projection_service.DiscoveryProjectionError as offer_exc:
                closed = _closed_offer_error(offer_exc)
                if closed is not None:
                    return closed
    return AcquisitionIntentError(
        exc.error_code,
        status_code=exc.status_code,
        message=exc.message,
    )


def _metadata_from_row(row: Mapping[str, Any]) -> dict[str, str]:
    metadata = {"acquisition_intent_id": str(row["id"])}
    for source_key, metadata_key in (
        ("offer_id", "offer_id"),
        ("campaign_id", "campaign_id"),
        ("package_id", "package_id"),
        ("referrer_user_id", "referrer_user_id"),
        ("originating_path", "originating_path"),
        ("destination_path", "destination_path"),
    ):
        value = row.get(source_key)
        if value is not None and str(value).strip():
            metadata[metadata_key] = str(value)
    return metadata


async def create_intent(
    payload: AcquisitionIntentCreateRequest,
    *,
    current_user: Mapping[str, Any] | None = None,
) -> tuple[Mapping[str, Any], str]:
    offer_id = _as_uuid_text(payload.offer_id, field_name="offer_id")
    package_id = _as_uuid_text(payload.package_id, field_name="package_id")
    raw_offer_link_token = str(payload.offer_link_token or "").strip() or None
    special_offer_scoped = (
        offer_id is not None
        or package_id is not None
        or raw_offer_link_token is not None
    )
    if payload.referrer_user_id is not None:
        raise AcquisitionIntentError("referrer_user_id_not_allowed", status_code=400)
    referrer_user_id: str | None = None
    if special_offer_scoped and str(payload.campaign_id or "").strip():
        raise AcquisitionIntentError("campaign_id_not_allowed", status_code=400)
    campaign_id = (
        None
        if special_offer_scoped
        else _normalized_campaign_id(payload.campaign_id)
    )
    if raw_offer_link_token is not None:
        try:
            resolved_share_link = (
                await special_offer_share_link_service.resolve_share_link_token(
                    raw_offer_link_token
                )
            )
        except special_offer_share_link_service.SpecialOfferShareLinkError as exc:
            raise await _share_link_error(exc) from exc
        resolved_offer_id = _as_uuid_text(
            resolved_share_link.special_offer_id,
            field_name="offer_id",
        )
        if offer_id is not None and offer_id != resolved_offer_id:
            raise AcquisitionIntentError("offer_link_offer_mismatch", status_code=403)
        if package_id is not None and str(package_id) != str(resolved_offer_id):
            raise AcquisitionIntentError("offer_link_offer_mismatch", status_code=403)
        offer_id = resolved_offer_id
        package_id = resolved_offer_id
        campaign_id = _normalized_campaign_id(resolved_share_link.campaign_id)
        referrer_user_id = _as_uuid_text(
            resolved_share_link.referrer_user_id,
            field_name="referrer_user_id",
        )
    if offer_id is not None:
        await _assert_public_offer_available(offer_id)
    if offer_id is not None and package_id is None:
        package_id = offer_id
    if offer_id is not None and package_id != offer_id:
        raise AcquisitionIntentError("package_id_unsupported", status_code=400)

    default_destination = f"/offers/{offer_id}" if offer_id else "/journey"
    destination_path = _safe_internal_path(
        payload.destination_path,
        fallback=default_destination,
    )
    originating_path = _safe_internal_path(
        payload.originating_path,
        fallback=destination_path,
    )
    destination_path = _without_public_attribution_query(
        destination_path,
        strip_campaign_id=special_offer_scoped,
    )
    originating_path = _without_public_attribution_query(
        originating_path,
        strip_campaign_id=special_offer_scoped,
    )
    if offer_id is not None and not destination_path.startswith(f"/offers/{offer_id}"):
        raise AcquisitionIntentError("destination_path_invalid", status_code=400)

    token = _new_token()
    user_id = str(current_user["id"]) if current_user else None
    status = "bound_to_user" if user_id is not None else "created"
    expires_at = datetime.now(timezone.utc) + timedelta(days=INTENT_TTL_DAYS)
    row = await acquisition_intents_repo.create_intent(
        intent_id=str(uuid4()),
        offer_id=offer_id,
        campaign_id=campaign_id,
        package_id=package_id,
        referrer_user_id=referrer_user_id,
        anonymous_token_hash=_hash_token(token),
        user_id=user_id,
        originating_path=originating_path,
        destination_path=destination_path,
        status=status,
        expires_at=expires_at,
    )
    return row, token


async def bind_intent_to_user(
    *,
    intent_id: str,
    intent_token: str | None,
    user: Mapping[str, Any],
) -> Mapping[str, Any]:
    row = await acquisition_intents_repo.get_intent(intent_id)
    if row is None:
        raise AcquisitionIntentError("acquisition_intent_not_found", status_code=404)
    if _is_expired(row):
        await acquisition_intents_repo.mark_expired(intent_id)
        raise AcquisitionIntentError("acquisition_intent_expired", status_code=409)

    user_id = str(user["id"])
    existing_user_id = str(row.get("user_id") or "").strip()
    if existing_user_id and existing_user_id != user_id:
        raise AcquisitionIntentError(
            "acquisition_intent_user_mismatch", status_code=403
        )
    if not existing_user_id and not _token_matches(row, intent_token):
        raise AcquisitionIntentError(
            "acquisition_intent_token_mismatch", status_code=403
        )

    updated = await acquisition_intents_repo.bind_intent_to_user(
        intent_id=intent_id,
        user_id=user_id,
    )
    if updated is None:
        raise AcquisitionIntentError("acquisition_intent_not_bindable", status_code=409)
    return updated


async def prepare_membership_checkout(
    *,
    user: Mapping[str, Any],
    intent_id: str | None,
    intent_token: str | None,
) -> PreparedAcquisitionIntent | None:
    normalized_intent_id = _as_uuid_text(
        intent_id,
        field_name="acquisition_intent_id",
    )
    if normalized_intent_id is None:
        return None
    row = await bind_intent_to_user(
        intent_id=normalized_intent_id,
        intent_token=intent_token,
        user=user,
    )
    return PreparedAcquisitionIntent(row=row, metadata=_metadata_from_row(row))


async def prepare_special_offer_acquisition_checkout(
    *,
    user: Mapping[str, Any],
    intent_id: str | None,
    intent_token: str | None,
    special_offer_id: str | UUID,
) -> PreparedAcquisitionIntent | None:
    normalized_intent_id = _as_uuid_text(
        intent_id,
        field_name="acquisition_intent_id",
    )
    if normalized_intent_id is None:
        return None

    normalized_offer_id = _as_uuid_text(
        str(special_offer_id),
        field_name="special_offer_id",
    )
    if normalized_offer_id is None:
        raise AcquisitionIntentError("special_offer_id_invalid", status_code=400)

    row = await acquisition_intents_repo.get_intent(normalized_intent_id)
    if row is None:
        raise AcquisitionIntentError("acquisition_intent_not_found", status_code=404)
    if _is_expired(row):
        await acquisition_intents_repo.mark_expired(normalized_intent_id)
        raise AcquisitionIntentError("acquisition_intent_expired", status_code=409)

    status = str(row.get("status") or "").strip().lower()
    if status not in {"created", "bound_to_user", "checkout_started"}:
        raise AcquisitionIntentError(
            "acquisition_intent_not_checkoutable",
            status_code=409,
        )

    offer_id = _as_uuid_text(row.get("offer_id"), field_name="offer_id")
    package_id = _as_uuid_text(row.get("package_id"), field_name="package_id")
    if offer_id != normalized_offer_id:
        raise AcquisitionIntentError(
            "acquisition_intent_offer_mismatch",
            status_code=403,
        )
    if package_id is not None and package_id != normalized_offer_id:
        raise AcquisitionIntentError(
            "acquisition_intent_offer_mismatch",
            status_code=403,
        )

    await _assert_public_offer_available(normalized_offer_id)
    destination_path = _safe_internal_path(
        str(row.get("destination_path") or ""),
        fallback=f"/offers/{normalized_offer_id}",
    )
    originating_path = _safe_internal_path(
        str(row.get("originating_path") or ""),
        fallback=destination_path,
    )
    if not destination_path.startswith(f"/offers/{normalized_offer_id}"):
        raise AcquisitionIntentError("destination_path_invalid", status_code=400)

    existing_user_id = str(row.get("user_id") or "").strip()
    bound_to_user = not existing_user_id
    updated = await bind_intent_to_user(
        intent_id=normalized_intent_id,
        intent_token=intent_token,
        user=user,
    )
    metadata = _metadata_from_row(
        dict(
            updated,
            offer_id=normalized_offer_id,
            package_id=package_id or normalized_offer_id,
            originating_path=originating_path,
            destination_path=destination_path,
        )
    )
    return PreparedAcquisitionIntent(
        row=updated,
        metadata=metadata,
        bound_to_user=bound_to_user,
    )


async def mark_checkout_started(
    *,
    prepared: PreparedAcquisitionIntent | None,
    user: Mapping[str, Any],
    checkout_attempt_id: str | UUID | None,
    order_id: str | UUID | None,
) -> None:
    if prepared is None:
        return
    updated = await acquisition_intents_repo.mark_checkout_started(
        intent_id=str(prepared.row["id"]),
        user_id=str(user["id"]),
        checkout_attempt_id=checkout_attempt_id,
        order_id=order_id,
    )
    if updated is None:
        raise AcquisitionIntentError(
            "acquisition_intent_checkout_attach_failed",
            status_code=409,
        )


async def mark_membership_active_by_order(
    *,
    order_id: str | UUID,
    user_id: str | UUID,
) -> None:
    await acquisition_intents_repo.mark_membership_active_by_order(
        order_id=order_id,
        user_id=user_id,
    )


async def resolve_next_destination(
    *,
    user: Mapping[str, Any],
    can_enter_app: bool,
) -> tuple[str | None, str, str | None]:
    if not can_enter_app:
        return None, "blocked", "entry_state_required"
    user_id = str(user["id"])
    row = await acquisition_intents_repo.get_latest_resolvable_for_user(user_id)
    if row is None:
        return None, "none", "no_acquisition_intent"
    if _is_expired(row):
        await acquisition_intents_repo.mark_expired(str(row["id"]))
        return None, "expired", "acquisition_intent_expired"

    destination_path = _safe_internal_path(
        str(row.get("destination_path") or ""),
        fallback="/home",
    )
    if row.get("offer_id") is not None:
        offer_id = str(row["offer_id"])
        if not destination_path.startswith(f"/offers/{offer_id}"):
            return None, "blocked", "destination_mismatch"

    resolved = await acquisition_intents_repo.mark_resolved(
        intent_id=str(row["id"]),
        user_id=user_id,
    )
    if resolved is None:
        return None, "blocked", "acquisition_intent_not_resolvable"
    return destination_path, "resolved", None


async def is_user_active_member(user_id: str) -> bool:
    from ..repositories import memberships as memberships_repo
    from ..utils import membership_status

    membership = await memberships_repo.get_membership(user_id)
    return membership_status.is_membership_row_active(membership)


__all__ = [
    "AcquisitionIntentError",
    "PreparedAcquisitionIntent",
    "bind_intent_to_user",
    "create_intent",
    "is_user_active_member",
    "mark_checkout_started",
    "mark_membership_active_by_order",
    "prepare_membership_checkout",
    "prepare_special_offer_acquisition_checkout",
    "resolve_next_destination",
]
