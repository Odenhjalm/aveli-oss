from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, NoReturn
from uuid import UUID

from . import family_offer_display_resolution

from ..repositories import intro_completion_special_offer_eligibilities as repo
from . import special_offer_checkout_service

logger = logging.getLogger(__name__)

SOURCE_AUTHORITY = "intro_transition_milestone"
ELIGIBILITY_SOURCE_AUTHORITY = "intro_transition_milestone"

ERROR_SOURCE_AUTHORITY_REQUIRED = "intro_completion_source_authority_required"
ERROR_SOURCE_AUTHORITY_INVALID = "intro_completion_source_authority_invalid"
ERROR_ELIGIBILITY_ID_REQUIRED = "intro_completion_eligibility_id_required"
ERROR_ELIGIBILITY_ID_INVALID = "intro_completion_eligibility_id_invalid"
ERROR_AUTHORITY_SPECIAL_OFFER_ID_REQUIRED = (
    "intro_completion_authority_special_offer_id_required"
)
ERROR_AUTHORITY_SPECIAL_OFFER_ID_INVALID = (
    "intro_completion_authority_special_offer_id_invalid"
)
ERROR_COURSE_GROUP_ID_REQUIRED = "intro_completion_course_group_id_required"
ERROR_COURSE_GROUP_ID_INVALID = "intro_completion_course_group_id_invalid"
ERROR_PREMIUM_OFFER_FAMILY_BINDING_ID_REQUIRED = (
    "intro_completion_premium_offer_family_binding_id_required"
)
ERROR_PREMIUM_OFFER_FAMILY_BINDING_ID_INVALID = (
    "intro_completion_premium_offer_family_binding_id_invalid"
)
ERROR_ELIGIBILITY_NOT_FOUND = "intro_completion_eligibility_not_found"
ERROR_ELIGIBILITY_USER_MISMATCH = "intro_completion_eligibility_user_mismatch"
ERROR_ELIGIBILITY_SOURCE_AUTHORITY_MISMATCH = (
    "intro_completion_eligibility_source_authority_mismatch"
)
ERROR_ELIGIBILITY_COURSE_GROUP_MISMATCH = (
    "intro_completion_eligibility_course_group_mismatch"
)
ERROR_ELIGIBILITY_PREMIUM_OFFER_FAMILY_BINDING_MISMATCH = (
    "intro_completion_eligibility_premium_offer_family_binding_mismatch"
)
ERROR_ELIGIBILITY_NOT_ACTIVE = "intro_completion_eligibility_not_active"
ERROR_ELIGIBILITY_EXPIRED = "intro_completion_eligibility_expired"
ERROR_ELIGIBILITY_CONSUMED = "intro_completion_eligibility_consumed"
ERROR_ELIGIBILITY_BLOCKED = "intro_completion_eligibility_blocked"
ERROR_ELIGIBILITY_REVOKED = "intro_completion_eligibility_revoked"
ERROR_ELIGIBILITY_OFFER_MISMATCH = "intro_completion_eligibility_offer_mismatch"
ERROR_ELIGIBILITY_PACKAGE_MISMATCH = "intro_completion_eligibility_package_mismatch"
ERROR_ELIGIBILITY_CONFIG_MISMATCH = "intro_completion_eligibility_config_mismatch"
ERROR_ELIGIBILITY_CONFIG_UNAVAILABLE = (
    "intro_completion_eligibility_config_unavailable"
)
ERROR_ELIGIBILITY_FAMILY_COURSE_OWNED = (
    "intro_completion_eligibility_family_course_owned"
)

_SETTLEMENT_REQUIRED_KEYS = (
    "source_authority",
    "eligibility_id",
    "eligibility_state",
    "eligibility_started_at",
    "eligibility_ends_at",
    "eligibility_validation_timestamp",
    "eligibility_user_id",
    "eligibility_special_offer_id",
    "offer_config_id",
)

_PAYMENT_METADATA_KEYS = (
    "source_authority",
    "eligibility_id",
    "eligibility_state",
    "eligibility_action_status",
    "eligibility_started_at",
    "eligibility_ends_at",
    "eligibility_validation_timestamp",
    "eligibility_user_id",
    "eligibility_special_offer_id",
    "eligibility_source_authority",
    "course_group_id",
    "premium_offer_family_binding_id",
    "eligibility_package_id",
    "offer_config_id",
    "eligibility_offer_config_id",
    "eligibility_campaign_id",
    "campaign_id",
)


class IntroCompletionSpecialOfferSettlementError(RuntimeError):
    pass


@dataclass(frozen=True)
class ValidatedIntroCompletionCheckoutEligibility:
    eligibility_id: str
    user_id: str
    special_offer_id: str
    course_group_id: str
    premium_offer_family_binding_id: str
    eligibility_source_authority: str
    package_id: str | None
    offer_config_id: str
    campaign_id: str | None
    eligibility_started_at: datetime
    eligibility_ends_at: datetime
    validation_timestamp: datetime
    state: str
    action_status: str
    metadata: dict[str, str]


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _required_uuid_text(value: Any) -> str | None:
    raw = _optional_text(value)
    if raw is None:
        return None
    try:
        return str(UUID(raw))
    except ValueError:
        return None


def _coerce_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        aware = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return aware.astimezone(timezone.utc)
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    raw = _optional_text(value)
    if raw is None:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    aware = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return aware.astimezone(timezone.utc)


def _format_datetime(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _payload_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _basis_text(row: Mapping[str, Any], *path: str) -> str | None:
    current: Any = _payload_mapping(row.get("completion_basis"))
    for key in path:
        if not isinstance(current, Mapping):
            return None
        current = current.get(key)
    return _optional_text(current)


def _required_authority_uuid(
    *,
    value: Any,
    required_error: str,
    invalid_error: str,
) -> str:
    raw = _optional_text(value)
    if raw is None:
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            required_error,
            status_code=400,
        )
    normalized = _required_uuid_text(raw)
    if normalized is None:
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            invalid_error,
            status_code=400,
        )
    return normalized


def _checkout_request_is_intro_authority(
    *,
    source_authority: str | None,
    eligibility_id: str | None,
) -> bool:
    normalized_source = _optional_text(source_authority)
    normalized_eligibility_id = _optional_text(eligibility_id)
    if normalized_source is None:
        if normalized_eligibility_id is not None:
            logger.warning(
                "INTRO_COMPLETION_SPECIAL_OFFER_CHECKOUT_ELIGIBILITY_WITHOUT_AUTHORITY",
                extra={
                    "source_authority": None,
                    "eligibility_id_present": True,
                },
            )
            raise special_offer_checkout_service.SpecialOfferCheckoutError(
                ERROR_SOURCE_AUTHORITY_REQUIRED,
                status_code=400,
            )
        return False
    if normalized_source != SOURCE_AUTHORITY:
        logger.warning(
            "INTRO_COMPLETION_SPECIAL_OFFER_CHECKOUT_INVALID_SOURCE_AUTHORITY",
            extra={"source_authority": normalized_source},
        )
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            ERROR_SOURCE_AUTHORITY_INVALID,
            status_code=400,
        )
    if normalized_eligibility_id is None:
        logger.warning(
            "INTRO_COMPLETION_SPECIAL_OFFER_CHECKOUT_MISSING_ELIGIBILITY_ID",
            extra={"source_authority": SOURCE_AUTHORITY},
        )
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            ERROR_ELIGIBILITY_ID_REQUIRED,
            status_code=400,
        )
    if _required_uuid_text(normalized_eligibility_id) is None:
        logger.warning(
            "INTRO_COMPLETION_SPECIAL_OFFER_CHECKOUT_INVALID_ELIGIBILITY_ID",
            extra={"source_authority": SOURCE_AUTHORITY},
        )
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            ERROR_ELIGIBILITY_ID_INVALID,
            status_code=400,
        )
    return True


async def validate_checkout_eligibility(
    *,
    source_authority: str | None,
    eligibility_id: str | None,
    course_group_id: str | None = None,
    premium_offer_family_binding_id: str | None = None,
    authority_special_offer_id: str | None = None,
    user_id: str,
    special_offer_id: str,
    package_id: str | None = None,
    validated_at: datetime | None = None,
    conn: Any | None = None,
) -> ValidatedIntroCompletionCheckoutEligibility | None:
    if not _checkout_request_is_intro_authority(
        source_authority=source_authority,
        eligibility_id=eligibility_id,
    ):
        return None

    normalized_eligibility_id = str(UUID(str(eligibility_id).strip()))
    normalized_user_id = str(UUID(str(user_id).strip()))
    normalized_special_offer_id = str(UUID(str(special_offer_id).strip()))
    normalized_authority_special_offer_id = _required_authority_uuid(
        value=authority_special_offer_id,
        required_error=ERROR_AUTHORITY_SPECIAL_OFFER_ID_REQUIRED,
        invalid_error=ERROR_AUTHORITY_SPECIAL_OFFER_ID_INVALID,
    )
    normalized_course_group_id = _required_authority_uuid(
        value=course_group_id,
        required_error=ERROR_COURSE_GROUP_ID_REQUIRED,
        invalid_error=ERROR_COURSE_GROUP_ID_INVALID,
    )
    normalized_premium_offer_family_binding_id = _required_authority_uuid(
        value=premium_offer_family_binding_id,
        required_error=ERROR_PREMIUM_OFFER_FAMILY_BINDING_ID_REQUIRED,
        invalid_error=ERROR_PREMIUM_OFFER_FAMILY_BINDING_ID_INVALID,
    )
    if normalized_authority_special_offer_id != normalized_special_offer_id:
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            ERROR_ELIGIBILITY_OFFER_MISMATCH,
            status_code=409,
        )
    normalized_package_id = _required_uuid_text(package_id)
    now = (validated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)

    row = await repo.get_eligibility_by_id(
        eligibility_id=normalized_eligibility_id,
        conn=conn,
    )
    if row is None:
        logger.warning(
            "INTRO_COMPLETION_SPECIAL_OFFER_CHECKOUT_ELIGIBILITY_NOT_FOUND",
            extra={
                "source_authority": SOURCE_AUTHORITY,
                "eligibility_id": normalized_eligibility_id,
                "user_id": normalized_user_id,
                "special_offer_id": normalized_special_offer_id,
            },
        )
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            ERROR_ELIGIBILITY_NOT_FOUND,
            status_code=404,
        )

    async def _fail(error_code: str, status_code: int, reason: str) -> NoReturn:
        await _record_checkout_revalidated(
            row,
            user_id=normalized_user_id,
            special_offer_id=normalized_special_offer_id,
            passed=False,
            reason=reason,
            validated_at=now,
            conn=conn,
        )
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            error_code,
            status_code=status_code,
        )

    row_user_id = str(row.get("user_id") or "").strip()
    if row_user_id != normalized_user_id:
        await _fail(ERROR_ELIGIBILITY_USER_MISMATCH, 403, "user_mismatch")

    state = str(row.get("state") or "").strip().lower()
    action_status = str(row.get("action_status") or "").strip().lower()
    if state != "active":
        status_code = 409
        error_code = ERROR_ELIGIBILITY_NOT_ACTIVE
        if state == "expired":
            error_code = ERROR_ELIGIBILITY_EXPIRED
        elif state == "consumed":
            error_code = ERROR_ELIGIBILITY_CONSUMED
        elif state == "blocked":
            error_code = ERROR_ELIGIBILITY_BLOCKED
        elif state == "revoked":
            error_code = ERROR_ELIGIBILITY_REVOKED
        await _fail(error_code, status_code, f"state_{state or 'missing'}")
    if action_status == "blocked":
        await _fail(ERROR_ELIGIBILITY_BLOCKED, 409, "action_blocked")
    if row.get("consumed_at") is not None or _optional_text(
        row.get("consumed_order_id")
    ) is not None:
        await _fail(ERROR_ELIGIBILITY_CONSUMED, 409, "consumed")

    ends_at = _coerce_datetime(row.get("eligibility_ends_at"))
    starts_at = _coerce_datetime(row.get("eligibility_started_at"))
    if starts_at is None or ends_at is None or now >= ends_at:
        await _fail(ERROR_ELIGIBILITY_EXPIRED, 409, "window_expired")

    eligibility_source_authority = _basis_text(row, "source_authority")
    if eligibility_source_authority != ELIGIBILITY_SOURCE_AUTHORITY:
        await _fail(
            ERROR_ELIGIBILITY_SOURCE_AUTHORITY_MISMATCH,
            409,
            "eligibility_source_authority_mismatch",
        )
    basis_course_group_id = _required_uuid_text(
        _basis_text(row, "premium_offer_family_binding", "course_group_id")
    )
    if basis_course_group_id != normalized_course_group_id:
        await _fail(
            ERROR_ELIGIBILITY_COURSE_GROUP_MISMATCH,
            409,
            "course_group_mismatch",
        )
    if await repo.read_intro_offer_ownership_suppression(
        user_id=normalized_user_id,
        course_group_id=normalized_course_group_id,
        conn=conn,
    ):
        await _fail(ERROR_ELIGIBILITY_FAMILY_COURSE_OWNED, 409, "ownership_suppressed")
    resolved_display = (
        await family_offer_display_resolution.resolve_displayed_family_offer(
            conn,
            course_group_id=normalized_course_group_id,
        )
    )
    if resolved_display is None:
        await _fail(
            ERROR_ELIGIBILITY_PREMIUM_OFFER_FAMILY_BINDING_MISMATCH,
            409,
            "premium_offer_family_binding_missing",
        )
    if (
        normalized_premium_offer_family_binding_id
        != str(resolved_display.get("binding_id") or "")
    ):
        await _fail(
            ERROR_ELIGIBILITY_PREMIUM_OFFER_FAMILY_BINDING_MISMATCH,
            409,
            "premium_offer_family_binding_mismatch",
        )
    if normalized_special_offer_id != str(
        resolved_display.get("special_offer_id") or ""
    ):
        await _fail(ERROR_ELIGIBILITY_OFFER_MISMATCH, 409, "offer_mismatch")
    row_package_id = str(resolved_display.get("package_id") or "")
    if (normalized_package_id or normalized_special_offer_id) != row_package_id:
        await _fail(ERROR_ELIGIBILITY_PACKAGE_MISMATCH, 409, "package_mismatch")

    basis_offer_config_id = _basis_text(row, "offer_binding", "offer_config_id")
    if basis_offer_config_id is not None and str(
        row.get("offer_config_id") or ""
    ).strip() != basis_offer_config_id:
        await _fail(ERROR_ELIGIBILITY_CONFIG_MISMATCH, 409, "config_mismatch")
    basis_offer_id = _required_uuid_text(
        _basis_text(row, "offer_binding", "special_offer_id")
    )
    if basis_offer_id is not None and basis_offer_id != normalized_special_offer_id:
        await _fail(ERROR_ELIGIBILITY_CONFIG_MISMATCH, 409, "config_offer_mismatch")
    basis_package_id = _required_uuid_text(
        _basis_text(row, "offer_binding", "package_id")
    )
    if basis_package_id is not None and row_package_id != basis_package_id:
        await _fail(ERROR_ELIGIBILITY_CONFIG_MISMATCH, 409, "config_package_mismatch")

    await _record_checkout_revalidated(
        row,
        user_id=normalized_user_id,
        special_offer_id=normalized_special_offer_id,
        passed=True,
        reason="valid",
        validated_at=now,
        conn=conn,
    )
    metadata = _checkout_metadata_from_row(
        row,
        starts_at=starts_at,
        ends_at=ends_at,
        validation_timestamp=now,
        eligibility_source_authority=eligibility_source_authority,
        course_group_id=normalized_course_group_id,
        premium_offer_family_binding_id=normalized_premium_offer_family_binding_id,
    )
    return ValidatedIntroCompletionCheckoutEligibility(
        eligibility_id=normalized_eligibility_id,
        user_id=normalized_user_id,
        special_offer_id=normalized_special_offer_id,
        course_group_id=normalized_course_group_id,
        premium_offer_family_binding_id=normalized_premium_offer_family_binding_id,
        eligibility_source_authority=eligibility_source_authority,
        package_id=row_package_id,
        offer_config_id=str(row.get("offer_config_id") or "").strip(),
        campaign_id=_optional_text(row.get("campaign_id")),
        eligibility_started_at=starts_at,
        eligibility_ends_at=ends_at,
        validation_timestamp=now,
        state=state,
        action_status=action_status,
        metadata=metadata,
    )


async def resolve_own_open_window_authority(
    *,
    user_id: str,
    special_offer_id: str,
    now: datetime | None = None,
    apply_ownership_suppression: bool = True,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    normalized_user_id = str(UUID(str(user_id).strip()))
    normalized_special_offer_id = str(UUID(str(special_offer_id).strip()))
    rows = await repo.list_home_entry_active_milestone_family_special_offer_eligibilities(
        user_id=normalized_user_id,
        generated_at=now or datetime.now(timezone.utc),
        limit=1,
        displayed_special_offer_id=normalized_special_offer_id,
        apply_ownership_suppression=apply_ownership_suppression,
        conn=conn,
    )
    if not rows:
        return None
    row = rows[0]
    authority = {
        "source_authority": SOURCE_AUTHORITY,
        "eligibility_id": _optional_text(row.get("id")),
        "course_group_id": _optional_text(row.get("course_group_id")),
        # The repository has resolved the active binding.
        "premium_offer_family_binding_id": _optional_text(
            row.get("premium_offer_family_binding_id")
        ),
        "special_offer_id": _optional_text(row.get("special_offer_id")),
    }
    if (
        any(value is None for value in authority.values())
        or authority["special_offer_id"] != normalized_special_offer_id
    ):
        logger.warning(
            "INTRO_COMPLETION_SPECIAL_OFFER_OWN_WINDOW_INCOMPLETE",
            extra={
                "eligibility_id": authority["eligibility_id"],
                "user_id": normalized_user_id,
                "special_offer_id": normalized_special_offer_id,
            },
        )
        return None
    return {**authority, "eligibility_ends_at": row.get("eligibility_ends_at")}


async def _record_checkout_revalidated(
    row: Mapping[str, Any],
    *,
    user_id: str,
    special_offer_id: str,
    passed: bool,
    reason: str,
    validated_at: datetime,
    conn: Any | None,
) -> None:
    await repo.record_eligibility_event(
        eligibility_id=str(row["id"]),
        event_type="checkout_revalidated",
        previous_state=str(row.get("state") or "active"),
        next_state=str(row.get("state") or "active"),
        idempotency_key_hash=_optional_text(row.get("idempotency_key_hash")),
        event_metadata={
            "source_authority": SOURCE_AUTHORITY,
            "result": "passed" if passed else "failed",
            "reason": reason,
            "user_id": user_id,
            "special_offer_id": special_offer_id,
            "validated_at": _format_datetime(validated_at),
        },
        actor_subject_id=user_id,
        conn=conn,
    )


def _checkout_metadata_from_row(
    row: Mapping[str, Any],
    *,
    starts_at: datetime,
    ends_at: datetime,
    validation_timestamp: datetime,
    eligibility_source_authority: str,
    course_group_id: str,
    premium_offer_family_binding_id: str,
) -> dict[str, str]:
    package_id = _optional_text(row.get("package_id"))
    campaign_id = _optional_text(row.get("campaign_id"))
    offer_config_id = str(row.get("offer_config_id") or "").strip()
    special_offer_id = str(row.get("special_offer_id") or "").strip()
    user_id = str(row.get("user_id") or "").strip()
    metadata = {
        "source_authority": SOURCE_AUTHORITY,
        "eligibility_id": str(row["id"]),
        "eligibility_state": str(row.get("state") or "").strip(),
        "eligibility_action_status": str(row.get("action_status") or "").strip(),
        "eligibility_started_at": _format_datetime(starts_at),
        "eligibility_ends_at": _format_datetime(ends_at),
        "eligibility_validation_timestamp": _format_datetime(validation_timestamp),
        "eligibility_user_id": user_id,
        "eligibility_special_offer_id": special_offer_id,
        "eligibility_source_authority": eligibility_source_authority,
        "course_group_id": course_group_id,
        "premium_offer_family_binding_id": premium_offer_family_binding_id,
        "offer_config_id": offer_config_id,
        "eligibility_offer_config_id": offer_config_id,
    }
    if package_id is not None:
        metadata["package_id"] = package_id
        metadata["eligibility_package_id"] = package_id
    if campaign_id is not None:
        metadata["campaign_id"] = campaign_id
        metadata["eligibility_campaign_id"] = campaign_id
    return metadata


def is_intro_completion_metadata(metadata: Mapping[str, Any]) -> bool:
    return _optional_text(metadata.get("source_authority")) == SOURCE_AUTHORITY


def validate_settlement_metadata(
    *,
    order: Mapping[str, Any],
    session: Mapping[str, Any],
    order_metadata: Mapping[str, Any],
    session_metadata: Mapping[str, Any],
    order_id: str,
    user_id: str,
    special_offer_id: str,
) -> dict[str, str] | None:
    order_declared = is_intro_completion_metadata(order_metadata)
    session_declared = is_intro_completion_metadata(session_metadata)
    if not order_declared and not session_declared:
        return None
    if not order_declared or not session_declared:
        raise IntroCompletionSpecialOfferSettlementError(
            "Intro-erbjudandets betalning saknar behörighetsunderlag"
        )

    for key in _SETTLEMENT_REQUIRED_KEYS:
        order_value = _optional_text(order_metadata.get(key))
        session_value = _optional_text(session_metadata.get(key))
        if order_value is None or session_value is None or order_value != session_value:
            raise IntroCompletionSpecialOfferSettlementError(
                "Intro-erbjudandets betalningsunderlag matchar inte"
            )

    eligibility_id = _required_uuid_text(session_metadata.get("eligibility_id"))
    if eligibility_id is None:
        raise IntroCompletionSpecialOfferSettlementError(
            "Intro-erbjudandets behörighets-id är ogiltigt"
        )
    if _optional_text(session_metadata.get("eligibility_state")) != "active":
        raise IntroCompletionSpecialOfferSettlementError(
            "Intro-erbjudandets behörighet var inte aktiv vid checkout"
        )

    metadata_user_id = _required_uuid_text(session_metadata.get("eligibility_user_id"))
    metadata_offer_id = _required_uuid_text(
        session_metadata.get("eligibility_special_offer_id")
    )
    if metadata_user_id != user_id or metadata_offer_id != special_offer_id:
        raise IntroCompletionSpecialOfferSettlementError(
            "Intro-erbjudandets behörighet matchar inte ordern"
        )
    package_id = _required_uuid_text(session_metadata.get("eligibility_package_id"))
    if package_id is not None and package_id != special_offer_id:
        raise IntroCompletionSpecialOfferSettlementError(
            "Intro-erbjudandets paket matchar inte ordern"
        )

    ends_at = _coerce_datetime(session_metadata.get("eligibility_ends_at"))
    validation_at = _coerce_datetime(
        session_metadata.get("eligibility_validation_timestamp")
    )
    session_created_at = _coerce_datetime(session.get("created"))
    order_created_at = _coerce_datetime(order.get("created_at"))
    if (
        ends_at is None
        or validation_at is None
        or session_created_at is None
        or order_created_at is None
    ):
        raise IntroCompletionSpecialOfferSettlementError(
            "Intro-erbjudandets betalning saknar tidsunderlag"
        )
    if validation_at >= ends_at or session_created_at >= ends_at:
        raise IntroCompletionSpecialOfferSettlementError(
            "Intro-erbjudandets checkout skapades efter giltighetstiden"
        )
    if order_created_at >= ends_at:
        raise IntroCompletionSpecialOfferSettlementError(
            "Intro-erbjudandets order skapades efter giltighetstiden"
        )

    return {
        key: str(session_metadata[key])
        for key in _PAYMENT_METADATA_KEYS
        if _optional_text(session_metadata.get(key)) is not None
    } | {"order_id": order_id}


async def consume_for_settlement(
    *,
    validated: Mapping[str, str | int],
    session: Mapping[str, Any],
    conn: Any,
) -> bool:
    if _optional_text(validated.get("source_authority")) != SOURCE_AUTHORITY:
        return False

    consumed_at = _coerce_datetime(session.get("created")) or datetime.now(
        timezone.utc
    )
    metadata = {
        "source_authority": SOURCE_AUTHORITY,
        "eligibility_id": str(validated["eligibility_id"]),
        "order_id": str(validated["order_id"]),
        "checkout_id": str(validated["checkout_id"]),
        "special_offer_id": str(validated["special_offer_id"]),
        "user_id": str(validated["user_id"]),
        "validated_at": str(validated["eligibility_validation_timestamp"]),
        "eligibility_ends_at": str(validated["eligibility_ends_at"]),
    }
    row, created = await repo.consume_eligibility_for_order(
        eligibility_id=str(validated["eligibility_id"]),
        user_id=str(validated["user_id"]),
        special_offer_id=str(validated["special_offer_id"]),
        offer_config_id=str(validated["offer_config_id"]),
        package_id=_optional_text(validated.get("eligibility_package_id")),
        order_id=str(validated["order_id"]),
        consumed_at=consumed_at,
        event_metadata=metadata,
        conn=conn,
    )
    if row is None:
        raise IntroCompletionSpecialOfferSettlementError(
            "Intro-erbjudandets behörighet hittades inte vid settlement"
        )
    if created:
        return True
    if (
        str(row.get("state") or "").strip().lower() == "consumed"
        and str(row.get("consumed_order_id") or "").strip()
        == str(validated["order_id"])
    ):
        return False
    raise IntroCompletionSpecialOfferSettlementError(
        "Intro-erbjudandets behörighet kan inte konsumeras"
    )


def payment_metadata(validated: Mapping[str, str | int]) -> dict[str, str]:
    if _optional_text(validated.get("source_authority")) != SOURCE_AUTHORITY:
        return {}
    return {
        key: str(validated[key])
        for key in _PAYMENT_METADATA_KEYS
        if _optional_text(validated.get(key)) is not None
    }


__all__ = [
    "ELIGIBILITY_SOURCE_AUTHORITY",
    "ERROR_AUTHORITY_SPECIAL_OFFER_ID_INVALID",
    "ERROR_AUTHORITY_SPECIAL_OFFER_ID_REQUIRED",
    "ERROR_COURSE_GROUP_ID_INVALID",
    "ERROR_COURSE_GROUP_ID_REQUIRED",
    "ERROR_ELIGIBILITY_BLOCKED",
    "ERROR_ELIGIBILITY_CONFIG_MISMATCH",
    "ERROR_ELIGIBILITY_CONFIG_UNAVAILABLE",
    "ERROR_ELIGIBILITY_CONSUMED",
    "ERROR_ELIGIBILITY_COURSE_GROUP_MISMATCH",
    "ERROR_ELIGIBILITY_EXPIRED",
    "ERROR_ELIGIBILITY_FAMILY_COURSE_OWNED",
    "ERROR_ELIGIBILITY_ID_INVALID",
    "ERROR_ELIGIBILITY_ID_REQUIRED",
    "ERROR_ELIGIBILITY_NOT_ACTIVE",
    "ERROR_ELIGIBILITY_NOT_FOUND",
    "ERROR_ELIGIBILITY_OFFER_MISMATCH",
    "ERROR_ELIGIBILITY_PACKAGE_MISMATCH",
    "ERROR_ELIGIBILITY_PREMIUM_OFFER_FAMILY_BINDING_MISMATCH",
    "ERROR_ELIGIBILITY_REVOKED",
    "ERROR_ELIGIBILITY_SOURCE_AUTHORITY_MISMATCH",
    "ERROR_ELIGIBILITY_USER_MISMATCH",
    "ERROR_PREMIUM_OFFER_FAMILY_BINDING_ID_INVALID",
    "ERROR_PREMIUM_OFFER_FAMILY_BINDING_ID_REQUIRED",
    "ERROR_SOURCE_AUTHORITY_INVALID",
    "ERROR_SOURCE_AUTHORITY_REQUIRED",
    "IntroCompletionSpecialOfferSettlementError",
    "SOURCE_AUTHORITY",
    "ValidatedIntroCompletionCheckoutEligibility",
    "consume_for_settlement",
    "is_intro_completion_metadata",
    "payment_metadata",
    "resolve_own_open_window_authority",
    "validate_checkout_eligibility",
    "validate_settlement_metadata",
]
