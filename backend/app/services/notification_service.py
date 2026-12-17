from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping, Sequence
from urllib.parse import quote

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..config import settings
from ..db import pool
from .notification_contracts import (
    EMAIL_CONSENT_OWNER_TYPES,
    PREFERENCE_SURFACE_ROWS,
    SUPPORTED_NOTIFICATION_CHANNELS,
    SUPPORTED_NOTIFICATION_TYPES,
    NotificationContractPayload,
    canonical_notification_type,
    default_notification_channels,
    email_consent_boundary_letter_types,
    email_consent_letter_types,
    email_consent_owner_type,
    preference_surface_row_members,
    validate_notification_payload,
)


DEFAULT_NOTIFICATION_CHANNELS: tuple[str, ...] = ("in_app",)

_LETTER_FLAG_SETTINGS: dict[str, str] = {
    "intro_lesson_email": "intro_lesson_email_worker_enabled",
    "intro_start_email": "intro_start_email_worker_enabled",
}


def _letter_switched_on(letter_type: str) -> bool:
    flag = _LETTER_FLAG_SETTINGS.get(letter_type)
    if flag is None:
        return True
    return bool(getattr(settings, flag, False))


@dataclass(frozen=True)
class NotificationCreateResult:
    notification: dict[str, Any]
    created: bool
    delivery_count: int


@dataclass(frozen=True)
class DeviceRegistrationResult:
    device: dict[str, Any]


@dataclass(frozen=True)
class NotificationPreferenceResult:
    preference: dict[str, Any]


@dataclass(frozen=True)
class NotificationHeaderReadModel:
    show_notifications_bar: bool
    notifications: list[dict[str, Any]]


def _required_text(value: str, field_name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{field_name} is required")
    return normalized


def _normalize_type(type: str) -> str:
    normalized_type = canonical_notification_type(_required_text(type, "type"))
    if normalized_type not in SUPPORTED_NOTIFICATION_TYPES:
        raise ValueError(f"unsupported notification type: {normalized_type}")
    return normalized_type


def _normalize_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise ValueError("payload must be a mapping")
    return dict(payload)


def _optional_payload_text(payload: Mapping[str, Any], field_name: str) -> str | None:
    value = payload.get(field_name)
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _route_path(*parts: str) -> str:
    encoded_parts = [
        quote(str(part).strip(), safe="")
        for part in parts
        if str(part).strip()
    ]
    return "/" + "/".join(encoded_parts) if encoded_parts else "/"


def _notification_header_item(row: Mapping[str, Any]) -> dict[str, Any]:
    notification_type = _normalize_type(str(row.get("type") or ""))
    raw_payload = row.get("payload")
    if raw_payload is None:
        raw_payload = row.get("payload_json")
    payload = _normalize_payload(raw_payload if isinstance(raw_payload, Mapping) else {})
    notification_id = _required_text(str(row.get("id") or ""), "id")

    if notification_type == "lesson_drip":
        lesson_id = _optional_payload_text(payload, "lesson_id")
        return {
            "id": notification_id,
            "title": "Ny lektion är upplåst",
            "subtitle": _optional_payload_text(payload, "title"),
            "cta_label": "Öppna lektionen" if lesson_id else None,
            "cta_url": _route_path("lesson", lesson_id) if lesson_id else None,
        }

    if notification_type == "purchase":
        if _optional_payload_text(payload, "occasion") == "renewal":
            return {
                "id": notification_id,
                "title": "Betalningen är mottagen",
                "subtitle": "Ditt medlemskap fortsätter.",
                "cta_label": "Visa kurser",
                "cta_url": "/courses",
            }
        return {
            "id": notification_id,
            "title": "Köpet är klart",
            "subtitle": "Din åtkomst är aktiverad.",
            "cta_label": "Visa kurser",
            "cta_url": "/courses",
        }

    if notification_type == "message":
        return {
            "id": notification_id,
            "title": "Nytt meddelande",
            "subtitle": _optional_payload_text(payload, "message_preview"),
            "cta_label": "Öppna meddelanden",
            "cta_url": "/messages",
        }

    if notification_type == "course_withdrawn":
        return {
            "id": notification_id,
            "title": "Kursen har dragits tillbaka",
            "subtitle": _optional_payload_text(payload, "course_title"),
            "cta_label": "Visa kurser",
            "cta_url": "/courses",
        }

    if notification_type == "classroom_teacher_intent":
        route_path = _optional_payload_text(payload, "route_path")
        classroom_id = _optional_payload_text(payload, "classroom_id")
        if not route_path and classroom_id:
            route_path = _route_path("classrooms", classroom_id)
        return {
            "id": notification_id,
            "title": _optional_payload_text(payload, "title")
            or "Nytt i klassrummet",
            "subtitle": _optional_payload_text(payload, "body"),
            "cta_label": "Öppna klassrummet" if route_path else None,
            "cta_url": route_path,
        }

    if notification_type == "pro_decision":
        notice = pro_decision_notice(row)
        return {
            "id": notification_id,
            "title": notice["title"],
            "subtitle": notice["body"],
            "cta_label": None,
            "cta_url": None,
        }

    raise ValueError(f"unsupported notification type: {notification_type}")


def pro_decision_notice(row: Mapping[str, Any]) -> dict[str, Any]:
    from .text_catalog_service import pro_text

    raw_payload = row.get("payload")
    if raw_payload is None:
        raw_payload = row.get("payload_json")
    payload = _normalize_payload(raw_payload if isinstance(raw_payload, Mapping) else {})
    outcome = _required_text(str(payload.get("outcome") or ""), "outcome")
    if outcome == "rejected":
        body = pro_text("pro.notice.rejection." + _required_text(str(payload.get("reason_code") or ""), "reason_code"))
    elif outcome == "suspended":
        body = " ".join((
            pro_text("pro.notice.suspension." + _required_text(str(payload.get("reason_code") or ""), "reason_code")),
            pro_text("pro.notice.suspension_contact"),
        ))
    elif outcome == "restored":
        body = pro_text("pro.decision_notice.body.restored")
    else:
        raise ValueError("unsupported pro decision outcome")
    return {
        "id": _required_text(str(row.get("id") or ""), "id"),
        "title": pro_text("pro.decision_notice.title." + outcome),
        "body": body,
        "read_label": pro_text("pro.decision_notice.read"),
    }


async def list_unread_pro_decisions(*, user_id: str, conn: Any | None = None) -> list[dict[str, Any]]:
    normalized_user_id = _required_text(user_id, "user_id")

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select n.id::text as id, n.payload_json as payload
                  from app.notifications n
                 where n.user_id = %s::uuid and n.type = 'pro_decision' and n.read_at is null
                   and exists (select 1 from app.notification_deliveries d
                                where d.notification_id = n.id and d.channel = 'in_app')
                 order by n.created_at, n.id
                 limit 20
                """,
                (normalized_user_id,),
            )
            return [pro_decision_notice(row) for row in await cur.fetchall()]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


def _notification_header_read_model(
    rows: Sequence[Mapping[str, Any]],
) -> NotificationHeaderReadModel:
    notifications = [
        _notification_header_item(row) for row in rows
        if row.get("type") != "profile_window_information"
    ]
    return NotificationHeaderReadModel(
        show_notifications_bar=bool(notifications),
        notifications=notifications,
    )


async def _hydrate_purchase_payload_from_order(
    active_conn: Any,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    if all(
        payload.get(field) is not None
        for field in ("product_id", "amount", "currency")
    ):
        return dict(payload)

    order_id = _required_text(str(payload.get("order_id") or ""), "order_id")
    async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            select course_id::text as course_id,
                   bundle_id::text as bundle_id,
                   order_type,
                   amount_cents,
                   currency
              from app.orders
             where id = %s::uuid
             limit 1
            """,
            (order_id,),
        )
        row = await cur.fetchone()

    if row is None:
        raise ValueError("purchase notification order_id does not resolve")

    order_type = str(row.get("order_type") or "").strip()
    product_id = (
        payload.get("product_id")
        or row.get("course_id")
        or row.get("bundle_id")
    )
    if not product_id and order_type == "subscription":
        product_id = "membership"
    if not product_id:
        product_id = order_type
    hydrated = dict(payload)
    hydrated["product_id"] = product_id
    hydrated["amount"] = (
        payload.get("amount")
        if payload.get("amount") is not None
        else row.get("amount_cents")
    )
    hydrated["currency"] = (
        payload.get("currency")
        if payload.get("currency") is not None
        else row.get("currency")
    )
    return hydrated


async def _validated_contract_payload(
    active_conn: Any,
    notification_type: str,
    payload: Mapping[str, Any],
) -> NotificationContractPayload:
    try:
        return validate_notification_payload(notification_type, payload)
    except ValueError as exc:
        missing_canonical_purchase_fields = any(
            payload.get(field) is None
            for field in ("product_id", "amount", "currency")
        )
        if not missing_canonical_purchase_fields:
            raise
        raw_type = notification_type.strip()
        if raw_type not in {
            "purchase",
            "stripe_course_purchase_fulfilled",
            "stripe_membership_activated",
        }:
            raise
        if payload.get("order_id") is None:
            raise exc
        hydrated_payload = await _hydrate_purchase_payload_from_order(
            active_conn,
            payload,
        )
        return validate_notification_payload(notification_type, hydrated_payload)


def _preference_payload(
    notification_type: str,
    push_enabled: bool,
    in_app_enabled: bool,
    email_enabled: bool = True,
) -> dict[str, Any]:
    normalized_push_enabled, normalized_in_app_enabled = _normalize_preference_flags(
        notification_type,
        push_enabled=push_enabled,
        in_app_enabled=in_app_enabled,
    )
    return {
        "type": notification_type,
        "push_enabled": normalized_push_enabled,
        "in_app_enabled": normalized_in_app_enabled,
        "email_enabled": bool(email_enabled),
        # The channels this type actually delivers on, straight from the
        # channel policy. The surface renders a toggle per entry here and
        # enumerates no policy of its own — a switch for a channel the type
        # never uses would look like control without being it.
        "channels": list(default_notification_channels(notification_type)),
    }


def _normalize_preference_flags(
    notification_type: str,
    *,
    push_enabled: bool,
    in_app_enabled: bool,
) -> tuple[bool, bool]:
    if notification_type == "course_withdrawn":
        return False, bool(in_app_enabled)
    if notification_type == "teacher_offer_campaign":
        return False, False
    return bool(push_enabled), bool(in_app_enabled)


def _default_preference_payload(notification_type: str) -> dict[str, Any]:
    channels = set(default_notification_channels(notification_type))
    return _preference_payload(
        notification_type,
        push_enabled="push" in channels,
        in_app_enabled="in_app" in channels,
        email_enabled=email_channel_consented(None),
    )


def email_channel_consented(preference: Mapping[str, Any] | None) -> bool:
    if preference is None:
        return True
    email_enabled = preference.get("email_enabled")
    if email_enabled is None:
        return True
    return bool(email_enabled)


EMAIL_CONSENT_OWNER_ROW_REFUSAL = "learner has opted out of intro course email"
EMAIL_CONSENT_EARLIER_NO_REFUSAL = (
    "learner said no to email from Aveli before these letters existed"
)
EMAIL_CONSENT_EARLIER_OFF_REFUSAL = (
    "learner switched off intro lesson notifications before these letters existed"
)

_LETTERS_BEGAN_SQL = """
select min(n.created_at) as letters_began_at
  from app.notifications as n
 where n.type = any(%s::text[])
"""


async def read_preference_rows(cur: Any, *, user_id: str) -> list[dict[str, Any]]:
    await cur.execute(
        """
        select type, push_enabled, in_app_enabled, email_enabled, updated_at
          from app.notification_preferences
         where user_id = %s::uuid
        """,
        (user_id,),
    )
    return [dict(row) for row in await cur.fetchall()]


async def email_letters_began_at(
    cur: Any,
    *,
    owner_type: str,
) -> datetime | None:
    """When the first BOUNDARY letter whose answer lives on `owner_type`'s row
    was created (`EMAIL_CONSENT_BOUNDARY_LETTER_TYPES`), or None while none
    has been. A letter that borrows the row later never moves this moment.
    `cur` is a `dict_row` cursor."""
    letter_types = email_consent_boundary_letter_types(owner_type)
    if not letter_types:
        return None
    await cur.execute(_LETTERS_BEGAN_SQL, (list(letter_types),))
    row = await cur.fetchone()
    return row["letters_began_at"] if row else None


def email_consent_refusal(
    rows: Sequence[Mapping[str, Any]],
    *,
    owner_type: str,
    letters_began_at: datetime | None,
) -> str | None:
    owner = next(
        (row for row in rows if str(row.get("type") or "") == owner_type),
        None,
    )

    def _before_letters(row: Mapping[str, Any]) -> bool:
        answered_at = row.get("updated_at")
        return (
            letters_began_at is None
            or answered_at is None
            or answered_at < letters_began_at
        )

    if owner is not None and not email_channel_consented(owner):
        return EMAIL_CONSENT_OWNER_ROW_REFUSAL
    if owner is not None and not _before_letters(owner):
        return None
    if any(
        row.get("email_enabled") is False and _before_letters(row) for row in rows
    ):
        return EMAIL_CONSENT_EARLIER_NO_REFUSAL
    if (
        owner is not None
        and owner.get("in_app_enabled") is False
        and owner.get("push_enabled") is False
        and _before_letters(owner)
    ):
        return EMAIL_CONSENT_EARLIER_OFF_REFUSAL
    return None


async def _owner_row_email_state(
    active_conn: Any,
    *,
    user_id: str,
    owner_type: str,
) -> tuple[str | None, datetime | None]:
    async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        letters_began_at = await email_letters_began_at(cur, owner_type=owner_type)
        rows = await read_preference_rows(cur, user_id=user_id)
    return (
        email_consent_refusal(
            rows, owner_type=owner_type, letters_began_at=letters_began_at
        ),
        letters_began_at,
    )


async def _with_owner_row_email(
    active_conn: Any,
    *,
    user_id: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    owner_type = str(payload["type"])
    letter_types = email_consent_letter_types(owner_type)
    if not letter_types:
        return dict(payload)
    refusal, _letters_began_at = await _owner_row_email_state(
        active_conn, user_id=user_id, owner_type=owner_type
    )
    result = dict(payload)
    result["email_enabled"] = refusal is None
    letter_switched_on = any(
        _letter_switched_on(letter_type) for letter_type in letter_types
    )
    if letter_switched_on and "email" not in result["channels"]:
        result["channels"] = [*result["channels"], "email"]
    return result


async def _store_earlier_email_refusals(active_conn: Any, *, user_id: str) -> None:
    for owner_type in sorted(set(EMAIL_CONSENT_OWNER_TYPES.values())):
        refusal, letters_began_at = await _owner_row_email_state(
            active_conn, user_id=user_id, owner_type=owner_type
        )
        if letters_began_at is None or refusal in (
            None,
            EMAIL_CONSENT_OWNER_ROW_REFUSAL,
        ):
            continue
        defaults = _default_preference_payload(owner_type)
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.notification_preferences (
                    user_id,
                    type,
                    push_enabled,
                    in_app_enabled,
                    email_enabled
                )
                values (%s::uuid, %s, %s, %s, false)
                on conflict (user_id, type) do update
                  set email_enabled = false,
                      updated_at = clock_timestamp()
                """,
                (
                    user_id,
                    owner_type,
                    defaults["push_enabled"],
                    defaults["in_app_enabled"],
                ),
            )


def _preference_row_member_types(type: str) -> tuple[str, tuple[str, ...]]:
    requested = _required_text(type, "type")
    try:
        return requested, preference_surface_row_members(requested)
    except ValueError:
        normalized_type = _normalize_type(requested)
        return normalized_type, (normalized_type,)


def _surface_row_payload(
    row_id: str,
    member_payloads: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    if len(member_payloads) == 1:
        payload = dict(member_payloads[0])
        payload["type"] = row_id
        return payload

    member_channels = [set(payload["channels"]) for payload in member_payloads]
    union_channels = set().union(*member_channels)
    merged: dict[str, Any] = {"type": row_id}
    for channel in ("push", "in_app", "email"):
        flag = f"{channel}_enabled"
        merged[flag] = any(
            bool(payload[flag])
            for payload, channels in zip(member_payloads, member_channels)
            if channel in channels
        )
    merged["channels"] = [
        channel
        for channel in ("in_app", "push", "email")
        if channel in union_channels
    ]
    return merged


def _channels_from_preference(
    notification_type: str,
    preference: Mapping[str, Any],
) -> tuple[str, ...]:
    if notification_type == "course_withdrawn":
        return ("in_app",) if bool(preference.get("in_app_enabled")) else ()

    channels: list[str] = []
    if bool(preference.get("in_app_enabled")):
        channels.append("in_app")
    if bool(preference.get("push_enabled")):
        channels.append("push")
    if "email" in default_notification_channels(
        notification_type
    ) and email_channel_consented(preference):
        channels.append("email")
    return tuple(channels)


async def _get_preference_row(
    active_conn: Any,
    *,
    user_id: str,
    notification_type: str,
) -> dict[str, Any] | None:
    async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            select user_id::text as user_id,
                   type,
                   push_enabled,
                   in_app_enabled,
                   email_enabled,
                   created_at,
                   updated_at
              from app.notification_preferences
             where user_id = %s::uuid
               and type = %s
             limit 1
            """,
            (user_id, notification_type),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def resolve_notification_channels(
    type: str,
    user_id: str,
    *,
    conn: Any | None = None,
) -> tuple[str, ...]:
    normalized_user_id = _required_text(user_id, "user_id")
    normalized_type = _normalize_type(type)

    if normalized_type in {"credential_issued", "assessment_review", "assessment_teacher_notice"}:
        return ("email",)

    if normalized_type == "profile_window_information":
        # No marketing preference lookup and no generic in_app success.
        return ()

    if normalized_type == "pro_decision":
        return ("in_app",)

    async def _execute(active_conn: Any) -> tuple[str, ...]:
        owner_type = email_consent_owner_type(normalized_type)
        if owner_type != normalized_type:
            refusal, _letters_began_at = await _owner_row_email_state(
                active_conn,
                user_id=normalized_user_id,
                owner_type=owner_type,
            )
            return ("email",) if refusal is None else ()
        row = await _get_preference_row(
            active_conn,
            user_id=normalized_user_id,
            notification_type=normalized_type,
        )
        if row is None:
            channels = default_notification_channels(normalized_type)
            if "email" in channels and not email_channel_consented(None):
                channels = tuple(
                    channel for channel in channels if channel != "email"
                )
            return channels
        return _channels_from_preference(normalized_type, row)

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def _lock_credential_notification_source(
    conn: Any, *, user_id: str, credential_id: str,
) -> bool:
    """Reserve the source before delivery; return the transport activation state."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("select app.assessment_lock_protocol()")
        await cur.execute(
            "select deletion_state::text as state from app.auth_subjects "
            "where user_id=%s::uuid for share", (user_id,),
        )
        subject = await cur.fetchone()
        if subject is None or subject["state"] != "active":
            raise ValueError("credential_notification_account_inactive")
        await cur.execute(
            "select user_id::text as user_id,status::text as status "
            "from app.credentials where id=%s::uuid for share", (credential_id,),
        )
        credential = await cur.fetchone()
        if credential is None or credential["user_id"] != user_id or credential["status"] != "active":
            raise ValueError("credential_notification_binding_invalid")
        await cur.execute(
            "select enabled from app.notification_email_protocol_control "
            "where protocol_name='diploma_review_email_v1'",
        )
        control = await cur.fetchone()
        if control is None:
            raise RuntimeError("notification_email_control_missing")
        return bool(control["enabled"])


async def create_notification(
    user_id: str,
    type: str,
    payload: Mapping[str, Any],
    dedup_key: str,
    *,
    channels: Sequence[str] | None = None,
    conn: Any | None = None,
) -> NotificationCreateResult:
    normalized_user_id = _required_text(user_id, "user_id")
    normalized_type = _required_text(type, "type")
    if normalized_type == "profile_window_information":
        raise ValueError("profile_window_information requires its dedicated evidence owner")
    normalized_dedup_key = _required_text(dedup_key, "dedup_key")
    raw_payload = _normalize_payload(payload)
    # Channel selection is now backend policy. The parameter remains only so
    # existing call sites keep their compatibility while policy remains central.
    del channels

    async def _execute(active_conn: Any) -> NotificationCreateResult:
        contract_payload = await _validated_contract_payload(
            active_conn,
            normalized_type,
            raw_payload,
        )
        scoped = contract_payload.type in {"credential_issued", "assessment_review", "assessment_teacher_notice"}
        protocol_enabled = False
        if contract_payload.type == "credential_issued":
            protocol_enabled = await _lock_credential_notification_source(
                active_conn, user_id=normalized_user_id,
                credential_id=str(contract_payload.payload["credential_id"]),
            )
        if contract_payload.type == "assessment_review":
            # The review command owns early protocol/recipient/domain reservation.
            # Revalidate immutable event membership without acquiring late locks.
            async with active_conn.cursor(row_factory=dict_row) as review_cur:
                data = contract_payload.payload
                await review_cur.execute(
                    """select 1 from app.assessment_review_events e
                    where e.id=%s::uuid and e.submission_id=%s::uuid and e.event_type=%s""",
                    (data["review_event_id"], data["submission_id"], data["event_type"]),
                )
                if (
                    await review_cur.fetchone() is None
                    or data["recipients"].get(normalized_user_id) != data["recipient_roles"]
                ):
                    raise ValueError("review_notification_binding_invalid")
                await review_cur.execute(
                    (
                        'select enabled from app.notification_email_protocol_control where '
                        "protocol_name='diploma_review_email_v1'"
                    )
                )
                protocol_enabled = bool((await review_cur.fetchone())["enabled"])
        normalized_channels = await resolve_notification_channels(
            contract_payload.type,
            normalized_user_id,
            conn=active_conn,
        )
        email_allowed = "email" in normalized_channels
        if protocol_enabled and not email_allowed:
            # The durable intention still has its required channel. Its explicit
            # suppression records why no handoff is authorized.
            normalized_channels = (*normalized_channels, "email")
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.notifications (
                    user_id,
                    type,
                    payload_json,
                    dedup_key
                )
                values (
                    %s::uuid,
                    %s,
                    %s,
                    %s
                )
                on conflict (dedup_key) do nothing
                returning id::text as id,
                          user_id::text as user_id,
                          type,
                          payload_json,
                          dedup_key,
                          read_at,
                          created_at
                """,
                (
                    normalized_user_id,
                    contract_payload.type,
                    Jsonb(contract_payload.payload),
                    normalized_dedup_key,
                ),
            )
            row = await cur.fetchone()
            created = row is not None

            if row is None:
                await cur.execute(
                    """
                    select id::text as id,
                           user_id::text as user_id,
                           type,
                           payload_json,
                           dedup_key,
                           read_at,
                           created_at
                      from app.notifications
                     where dedup_key = %s
                     limit 1
                    """,
                    (normalized_dedup_key,),
                )
                row = await cur.fetchone()
                if row is None:
                    raise RuntimeError("notification dedup lookup returned no row")
                if scoped:
                    if (str(row["user_id"]) != normalized_user_id
                            or row["type"] != contract_payload.type
                            or row["payload_json"] != contract_payload.payload):
                        raise ValueError("credential_notification_dedup_identity_mismatch")
                    await cur.execute(
                        "select channel,status,email_protocol_version from app.notification_deliveries "
                        "where notification_id=%s::uuid", (row["id"],),
                    )
                    existing_deliveries = {item["channel"]: item for item in await cur.fetchall()}
                    if any(channel not in existing_deliveries for channel in normalized_channels):
                        raise ValueError("credential_notification_dedup_channel_missing")
                    existing_email = existing_deliveries.get("email")
                    if (protocol_enabled and existing_email is not None
                            and existing_email["status"] == "pending"
                            and existing_email["email_protocol_version"] != 1):
                        raise ValueError("credential_notification_dedup_protocol_missing")
                return NotificationCreateResult(
                    notification=dict(row),
                    created=False,
                    delivery_count=0,
                )

            await cur.execute(
                """
                insert into app.notification_deliveries (
                    notification_id,
                    channel
                )
                select %s::uuid,
                       channel
                  from unnest(%s::text[]) as configured(channel)
                on conflict (notification_id, channel) do nothing
                returning id,channel
                """,
                (row["id"], list(normalized_channels)),
            )
            delivery_rows = await cur.fetchall()
            if protocol_enabled:
                for delivery in delivery_rows:
                    if delivery["channel"] == "email":
                        await cur.execute("select app.notification_email_adopt(%s::uuid)", (delivery["id"],))
                        if not email_allowed:
                            await cur.execute(
                                "select app.notification_email_suppress(%s::uuid,'consent_denied')",
                                (delivery["id"],),
                            )
            return NotificationCreateResult(
                notification=dict(row),
                created=created,
                delivery_count=len(delivery_rows),
            )

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def register_device(
    *,
    user_id: str,
    push_token: str,
    platform: str,
    conn: Any | None = None,
) -> DeviceRegistrationResult:
    normalized_user_id = _required_text(user_id, "user_id")
    normalized_push_token = _required_text(push_token, "push_token")
    normalized_platform = _required_text(platform, "platform")

    async def _execute(active_conn: Any) -> DeviceRegistrationResult:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.user_devices (
                    user_id,
                    push_token,
                    platform,
                    active
                )
                values (
                    %s::uuid,
                    %s,
                    %s,
                    true
                )
                on conflict (push_token) do update
                  set user_id = excluded.user_id,
                      platform = excluded.platform,
                      active = true
                returning id::text as id,
                          user_id::text as user_id,
                          push_token,
                          platform,
                          active,
                          created_at
                """,
                (normalized_user_id, normalized_push_token, normalized_platform),
            )
            row = await cur.fetchone()
            if row is None:
                raise RuntimeError("device registration returned no row")
            return DeviceRegistrationResult(device=dict(row))

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def deactivate_device(
    *,
    user_id: str,
    device_id: str,
    conn: Any | None = None,
) -> bool:
    normalized_user_id = _required_text(user_id, "user_id")
    normalized_device_id = _required_text(device_id, "device_id")

    async def _execute(active_conn: Any) -> bool:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                update app.user_devices
                   set active = false
                 where id = %s::uuid
                   and user_id = %s::uuid
                   and active = true
                """,
                (normalized_device_id, normalized_user_id),
            )
            return cur.rowcount > 0

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        deactivated = await _execute(active_conn)
        await active_conn.commit()
        return deactivated


async def mark_notification_read(
    *,
    user_id: str,
    notification_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    normalized_user_id = _required_text(user_id, "user_id")
    normalized_notification_id = _required_text(notification_id, "notification_id")

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                update app.notifications
                   set read_at = coalesce(read_at, clock_timestamp())
                 where id = %s::uuid
                   and user_id = %s::uuid
                returning id::text as id,
                          user_id::text as user_id,
                          type,
                          payload_json as payload,
                          read_at,
                          (read_at is not null) as is_read,
                          created_at
                """,
                (normalized_notification_id, normalized_user_id),
            )
            row = await cur.fetchone()
        return dict(row) if row else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result


async def mark_notification_read_for_header(
    *,
    user_id: str,
    notification_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    row = await mark_notification_read(
        user_id=user_id,
        notification_id=notification_id,
        conn=conn,
    )
    if row is None:
        return None
    return _notification_header_item(row)


async def list_notifications_for_user(
    *,
    user_id: str,
    limit: int = 50,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    normalized_user_id = _required_text(user_id, "user_id")
    normalized_limit = max(1, min(100, int(limit)))

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select id::text as id,
                       user_id::text as user_id,
                       type,
                       payload_json as payload,
                       read_at,
                       (read_at is not null) as is_read,
                       created_at
                  from app.notifications
                 where user_id = %s::uuid
                   and type <> 'profile_window_information'
                   and exists (
                       select 1
                         from app.notification_deliveries as d
                        where d.notification_id = app.notifications.id
                          and d.channel = 'in_app'
                   )
                 order by created_at desc, id desc
                 limit %s
                """,
                (normalized_user_id, normalized_limit),
            )
            return [dict(row) for row in await cur.fetchall()]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def list_notification_header_read_model(
    *,
    user_id: str,
    limit: int = 50,
    conn: Any | None = None,
) -> NotificationHeaderReadModel:
    rows = await list_notifications_for_user(
        user_id=user_id,
        limit=limit,
        conn=conn,
    )
    return _notification_header_read_model(rows)


async def list_notification_preferences(
    *,
    user_id: str,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    normalized_user_id = _required_text(user_id, "user_id")

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        preferences: list[dict[str, Any]] = []
        for row_id, member_types in PREFERENCE_SURFACE_ROWS:
            member_payloads: list[dict[str, Any]] = []
            for notification_type in member_types:
                row = await _get_preference_row(
                    active_conn,
                    user_id=normalized_user_id,
                    notification_type=notification_type,
                )
                if row is None:
                    member_payloads.append(
                        _default_preference_payload(notification_type)
                    )
                else:
                    member_payloads.append(
                        _preference_payload(
                            notification_type,
                            push_enabled=bool(row["push_enabled"]),
                            in_app_enabled=bool(row["in_app_enabled"]),
                            email_enabled=email_channel_consented(row),
                        )
                    )
            member_payloads = [
                await _with_owner_row_email(
                    active_conn, user_id=normalized_user_id, payload=payload
                )
                for payload in member_payloads
            ]
            preferences.append(_surface_row_payload(row_id, member_payloads))
        return preferences

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def set_notification_preference(
    *,
    user_id: str,
    type: str,
    push_enabled: bool | None = None,
    in_app_enabled: bool | None = None,
    email_enabled: bool | None = None,
    conn: Any | None = None,
) -> NotificationPreferenceResult:
    normalized_user_id = _required_text(user_id, "user_id")
    row_id, member_types = _preference_row_member_types(type)
    if "credential_issued" in member_types:
        raise ValueError("Diplombrevet har ingen avstängningsbar notispreferens")
    if any(t in {"assessment_review", "assessment_teacher_notice"} for t in member_types):
        raise ValueError("assessment notices have no notification preference")
    if "profile_window_information" in member_types:
        raise ValueError("profile information has no notification preference")
    for member_type in member_types:
        # A row for a lent letter (intro, welcome) would never be read, and
        # its type is not in `notification_preferences_type_check`: refuse
        # here, so the PATCH route answers 422 instead of a constraint
        # violation.
        owner_type = email_consent_owner_type(member_type)
        if owner_type != member_type:
            raise ValueError(
                f"{member_type} har ingen egen preferensrad; "
                f"svaret ligger på {owner_type}"
            )

    async def _upsert_member(
        active_conn: Any,
        notification_type: str,
    ) -> dict[str, Any]:
        defaults = _default_preference_payload(notification_type)
        if push_enabled is not None or in_app_enabled is not None:
            provided_push, provided_in_app = _normalize_preference_flags(
                notification_type,
                push_enabled=(
                    defaults["push_enabled"] if push_enabled is None else push_enabled
                ),
                in_app_enabled=(
                    defaults["in_app_enabled"]
                    if in_app_enabled is None
                    else in_app_enabled
                ),
            )
            normalized_push_enabled = None if push_enabled is None else provided_push
            normalized_in_app_enabled = (
                None if in_app_enabled is None else provided_in_app
            )
        else:
            normalized_push_enabled = None
            normalized_in_app_enabled = None
        normalized_email_enabled = (
            None if email_enabled is None else bool(email_enabled)
        )

        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.notification_preferences (
                    user_id,
                    type,
                    push_enabled,
                    in_app_enabled,
                    email_enabled
                )
                values (
                    %(user_id)s::uuid,
                    %(type)s,
                    coalesce(%(push)s, %(push_default)s),
                    coalesce(%(in_app)s, %(in_app_default)s),
                    coalesce(%(email)s, %(email_default)s)
                )
                on conflict (user_id, type) do update
                  set push_enabled = coalesce(
                          %(push)s, app.notification_preferences.push_enabled
                      ),
                      in_app_enabled = coalesce(
                          %(in_app)s, app.notification_preferences.in_app_enabled
                      ),
                      email_enabled = coalesce(
                          %(email)s, app.notification_preferences.email_enabled
                      ),
                      updated_at = clock_timestamp()
                returning user_id::text as user_id,
                          type,
                          push_enabled,
                          in_app_enabled,
                          email_enabled,
                          created_at,
                          updated_at
                """,
                {
                    "user_id": normalized_user_id,
                    "type": notification_type,
                    "push": normalized_push_enabled,
                    "push_default": defaults["push_enabled"],
                    "in_app": normalized_in_app_enabled,
                    "in_app_default": defaults["in_app_enabled"],
                    "email": normalized_email_enabled,
                    "email_default": defaults["email_enabled"],
                },
            )
            row = await cur.fetchone()
        if row is None:
            raise RuntimeError("notification preference upsert returned no row")
        return _preference_payload(
            str(row["type"]),
            push_enabled=bool(row["push_enabled"]),
            in_app_enabled=bool(row["in_app_enabled"]),
            email_enabled=email_channel_consented(row),
        )

    async def _execute(active_conn: Any) -> NotificationPreferenceResult:
        # Her earlier no to the intro letters is stored before any of her
        # rows is written, in the same transaction (see the helper).
        await _store_earlier_email_refusals(active_conn, user_id=normalized_user_id)
        member_payloads = [
            await _upsert_member(active_conn, notification_type)
            for notification_type in member_types
        ]
        member_payloads = [
            await _with_owner_row_email(
                active_conn, user_id=normalized_user_id, payload=payload
            )
            for payload in member_payloads
        ]
        return NotificationPreferenceResult(
            preference=_surface_row_payload(row_id, member_payloads)
        )

    if conn is not None:
        return await _execute(conn)

    # One pooled connection, one commit AFTER every member is written: an
    # exception on any member means the commit below never runs and the pool
    # rolls the connection back — either both member rows land, or neither.
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        result = await _execute(active_conn)
        await active_conn.commit()
        return result

__all__ = [
    "DEFAULT_NOTIFICATION_CHANNELS",
    "DeviceRegistrationResult",
    "NotificationCreateResult",
    "NotificationHeaderReadModel",
    "NotificationPreferenceResult",
    "SUPPORTED_NOTIFICATION_CHANNELS",
    "create_notification",
    "deactivate_device",
    "list_notification_header_read_model",
    "list_notifications_for_user",
    "list_notification_preferences",
    "mark_notification_read",
    "mark_notification_read_for_header",
    "register_device",
    "resolve_notification_channels",
    "set_notification_preference",
]
