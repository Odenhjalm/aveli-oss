from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import UUID


SUPPORTED_NOTIFICATION_CHANNELS = {"push", "in_app", "email"}
SUPPORTED_NOTIFICATION_TYPES: tuple[str, ...] = (
    "lesson_drip",
    "purchase",
    "message",
    "course_withdrawn",
    "classroom_teacher_intent",
    "live_lesson_email",
    "intro_offer_email",
    "teacher_offer_campaign",
    "credential_issued",
    "assessment_review",
    "assessment_teacher_notice",
    "profile_window_information",
    "intro_lesson_email",
    "intro_start_email",
    "welcome_email",
    "pro_decision",
)

PRO_DECISION_OUTCOMES: tuple[str, ...] = ("rejected", "suspended", "restored")

LIVE_LESSON_EMAIL_OCCASIONS: tuple[str, ...] = (
    "creation_day",
    "lesson_day",
    "at_creation",
)

INTRO_OFFER_EMAIL_OCCASIONS: tuple[str, ...] = (
    "window_opened",
    "two_days_left",
)

INTRO_LESSON_EMAIL_OCCASIONS: tuple[str, ...] = (
    "unlocked",
    "reminder",
    "catch_up",
)

INTRO_LESSON_EMAIL_GROUP_MAX_ITEMS = 20

INTRO_START_EMAIL_OCCASIONS: tuple[str, ...] = (
    "day_1",
    "day_4",
    "catch_up",
)

# The start letter's wording families, by the membership's source. The
# notification's `variant` is a measurement label only: the composition
# derives the variant again from the source at the send moment.
INTRO_START_EMAIL_VARIANTS: tuple[str, ...] = (
    "inbjuden",
    "medlem",
    "nyfiken",
)

INTRO_EMAIL_EXPERIMENT_ARMS: tuple[str, ...] = (
    "send",
    "control",
)

PREFERENCE_SURFACE_ROWS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("lesson_drip", ("lesson_drip",)),
    ("purchase", ("purchase",)),
    ("live_lesson_email", ("live_lesson_email",)),
    ("offers", ("intro_offer_email", "teacher_offer_campaign")),
)

_PREFERENCE_SURFACE_ROW_MEMBERS: dict[str, tuple[str, ...]] = {
    row_id: member_types for row_id, member_types in PREFERENCE_SURFACE_ROWS
}

# The real notification types the surface exposes, flat and in row order —
# derived from `PREFERENCE_SURFACE_ROWS` so the narrowing keeps living in
# exactly ONE place. Kept as an export (rather than replaced by the rows)
# because the three-layer guards and several tests read it: a type listed
# here must still have its place in `notification_preferences_type_check`
# and a stored answer that upserts, exactly as before rows existed.
PREFERENCE_SURFACE_TYPES: tuple[str, ...] = tuple(
    member_type
    for _row_id, member_types in PREFERENCE_SURFACE_ROWS
    for member_type in member_types
)


def preference_surface_row_members(row_id: str) -> tuple[str, ...]:
    """Member types for one surface row id — fails closed on an unknown id.

    Same form as `default_notification_channels`: a lookup that raises
    `ValueError` instead of guessing. Callers that accept BOTH row ids and
    real types (the preference write path) try this first and fall back to
    the type validators; the row id `offers` itself must never reach them.
    """
    try:
        return _PREFERENCE_SURFACE_ROW_MEMBERS[row_id]
    except KeyError as exc:
        raise ValueError(
            f"unsupported preference surface row: {row_id}"
        ) from exc


# The two occasions a `purchase` notification may name since receipts exist:
# the first payment of an order, and a renewal of a running subscription
# (`invoice.paid` with `billing_reason = subscription_cycle`). A row without
# the key is a first payment, as every row before the key existed.
PURCHASE_OCCASIONS: tuple[str, ...] = (
    "purchase",
    "renewal",
)

_CANONICAL_TYPE_ALIASES = {
    "stripe_course_purchase_fulfilled": "purchase",
    "stripe_membership_activated": "purchase",
}

_DEFAULT_CHANNEL_POLICY: dict[str, tuple[str, ...]] = {
    "lesson_drip": ("in_app", "push"),
    "purchase": ("in_app", "push", "email"),
    "message": ("in_app",),
    "course_withdrawn": ("in_app",),
    "classroom_teacher_intent": ("in_app", "push"),
    "live_lesson_email": ("email",),
    # Email-only for the same reason: the offer itself already has an in-app
    # surface (the Home globe); these letters point at it.
    "intro_offer_email": ("email",),
    "teacher_offer_campaign": ("email",),
    "credential_issued": ("email",),
    "assessment_review": ("email",),
    "assessment_teacher_notice": ("email",),
    # DPC01: owned by the dedicated notice ledger, never generic preferences.
    "profile_window_information": ("email",),
    "intro_lesson_email": ("email",),
    "intro_start_email": ("email",),
    "welcome_email": ("email",),
    "pro_decision": ("in_app",),
}

EMAIL_CONSENT_OWNER_TYPES: dict[str, str] = {
    "intro_lesson_email": "lesson_drip",
    "intro_start_email": "lesson_drip",
    "welcome_email": "lesson_drip",
}

EMAIL_CONSENT_BOUNDARY_LETTER_TYPES: tuple[str, ...] = (
    "intro_lesson_email",
    "intro_start_email",
)


def email_consent_owner_type(notification_type: str) -> str:
    return EMAIL_CONSENT_OWNER_TYPES.get(notification_type, notification_type)


def email_consent_letter_types(owner_type: str) -> tuple[str, ...]:
    """The letters whose e-mail answer lives on `owner_type`'s row, sorted;
    empty for a type that owns no letter's answer."""
    return tuple(
        sorted(
            letter_type
            for letter_type, owner in EMAIL_CONSENT_OWNER_TYPES.items()
            if owner == owner_type
        )
    )


def email_consent_boundary_letter_types(owner_type: str) -> tuple[str, ...]:
    """The letters of `owner_type`'s row whose first notification defines
    when its E-post answer began to count (`EMAIL_CONSENT_BOUNDARY_LETTER_TYPES`);
    empty for a row without such letters."""
    return tuple(
        letter_type
        for letter_type in email_consent_letter_types(owner_type)
        if letter_type in EMAIL_CONSENT_BOUNDARY_LETTER_TYPES
    )


@dataclass(frozen=True)
class NotificationContractPayload:
    type: str
    payload: dict[str, Any]


def _required_text(value: Any, field_name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{field_name} is required")
    return normalized


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _required_uuid_text(value: Any, field_name: str) -> str:
    normalized = _required_text(value, field_name)
    try:
        return str(UUID(normalized))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a UUID") from exc


def _intro_lesson_email_group(value: Any, *, own: tuple[str, str]) -> list[dict[str, str]]:
    """A grouped letter's courses: 2 to `INTRO_LESSON_EMAIL_GROUP_MAX_ITEMS`
    distinct enrollments, each with its event lesson, the row's own first."""
    if not isinstance(value, (list, tuple)):
        raise ValueError("group must be a list")
    if not 2 <= len(value) <= INTRO_LESSON_EMAIL_GROUP_MAX_ITEMS:
        raise ValueError(
            f"group must list 2 to {INTRO_LESSON_EMAIL_GROUP_MAX_ITEMS} courses"
        )
    items: list[dict[str, str]] = []
    for entry in value:
        if not isinstance(entry, Mapping):
            raise ValueError("group entries must be objects")
        items.append(
            {
                "enrollment_id": _required_uuid_text(
                    entry.get("enrollment_id"),
                    "group.enrollment_id",
                ),
                "lesson_id": _required_uuid_text(
                    entry.get("lesson_id"),
                    "group.lesson_id",
                ),
            }
        )
    if len({item["enrollment_id"] for item in items}) != len(items):
        raise ValueError("group must not list an enrollment twice")
    if (items[0]["enrollment_id"], items[0]["lesson_id"]) != own:
        raise ValueError("group must begin with the row's own course")
    return items


def _required_datetime_text(value: Any, field_name: str) -> str:
    if isinstance(value, datetime):
        parsed = value
    else:
        normalized = _required_text(value, field_name)
        if normalized.upper().endswith("Z"):
            normalized = f"{normalized[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise ValueError(f"{field_name} must be an ISO 8601 datetime") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field_name} must include timezone")
    return parsed.isoformat()


def _required_amount(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field_name} is required")
    try:
        amount = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be an integer") from exc
    if amount < 0:
        raise ValueError(f"{field_name} must be non-negative")
    return amount


def canonical_notification_type(notification_type: str) -> str:
    normalized_type = _required_text(notification_type, "type")
    return _CANONICAL_TYPE_ALIASES.get(normalized_type, normalized_type)


def validate_notification_payload(
    notification_type: str,
    payload: Mapping[str, Any],
) -> NotificationContractPayload:
    if not isinstance(payload, Mapping):
        raise ValueError("payload must be a mapping")

    canonical_type = canonical_notification_type(notification_type)
    if canonical_type == "profile_window_information":
        raise ValueError("profile_window_information requires its dedicated evidence owner")
    if canonical_type == "welcome_email":
        variant = _required_text(payload.get("variant"), "variant")
        if variant not in {"course", "nyfiken", "member"}:
            raise ValueError("unsupported welcome email variant")
        welcome_payload: dict[str, Any] = {"variant": variant}
        if variant == "course" or (
            variant == "member" and "order_id" in payload
        ):
            welcome_payload["order_id"] = _required_uuid_text(
                payload.get("order_id"), "order_id"
            )
        if variant == "course":
            course_ids = payload.get("course_ids")
            if not isinstance(course_ids, (list, tuple)) or not course_ids:
                raise ValueError("welcome email requires purchased course_ids")
            welcome_payload["course_ids"] = list(dict.fromkeys(
                _required_uuid_text(value, "course_ids") for value in course_ids
            ))
        if variant == "nyfiken" and "activated_at" in payload:
            activated_at = datetime.fromisoformat(
                _required_datetime_text(payload["activated_at"], "activated_at")
            )
            welcome_payload["activated_at"] = activated_at.astimezone(timezone.utc).isoformat()
        return NotificationContractPayload(type=canonical_type, payload=welcome_payload)
    if canonical_type == "lesson_drip":
        canonical_payload: dict[str, Any] = {
            "lesson_id": _required_text(payload.get("lesson_id"), "lesson_id"),
            "course_id": _required_text(payload.get("course_id"), "course_id"),
        }
        title = _optional_text(payload.get("title"))
        if title is not None:
            canonical_payload["title"] = title
        return NotificationContractPayload(
            type=canonical_type,
            payload=canonical_payload,
        )

    if canonical_type == "purchase":
        purchase_payload: dict[str, Any] = {
            "product_id": _required_text(payload.get("product_id"), "product_id"),
            "amount": _required_amount(payload.get("amount"), "amount"),
            "currency": _required_text(payload.get("currency"), "currency").lower(),
        }
        for key in ("order_id", "payment_id"):
            if payload.get(key) is not None:
                purchase_payload[key] = _required_uuid_text(payload.get(key), key)
        occasion = payload.get("occasion")
        if occasion is not None:
            occasion = _required_text(occasion, "occasion")
            if occasion not in PURCHASE_OCCASIONS:
                raise ValueError(
                    "occasion must be one of " + ", ".join(PURCHASE_OCCASIONS)
                )
            purchase_payload["occasion"] = occasion
        return NotificationContractPayload(
            type=canonical_type,
            payload=purchase_payload,
        )

    if canonical_type == "message":
        return NotificationContractPayload(
            type=canonical_type,
            payload={
                "thread_id": _required_text(payload.get("thread_id"), "thread_id"),
                "message_preview": _required_text(
                    payload.get("message_preview"),
                    "message_preview",
                ),
            },
        )

    if canonical_type == "pro_decision":
        outcome = _required_text(payload.get("outcome"), "outcome")
        if outcome not in PRO_DECISION_OUTCOMES:
            raise ValueError("outcome must be one of " + ", ".join(PRO_DECISION_OUTCOMES))
        decision_payload: dict[str, Any] = {
            "decision_id": _required_uuid_text(payload.get("decision_id"), "decision_id"),
            "outcome": outcome,
        }
        if outcome != "restored":
            decision_payload["reason_code"] = _required_text(payload.get("reason_code"), "reason_code")
        return NotificationContractPayload(type=canonical_type, payload=decision_payload)

    if canonical_type == "course_withdrawn":
        return NotificationContractPayload(
            type=canonical_type,
            payload={
                "course_id": _required_uuid_text(
                    payload.get("course_id"),
                    "course_id",
                ),
                "course_title": _required_text(
                    payload.get("course_title"),
                    "course_title",
                ),
                "withdrawn_at": _required_datetime_text(
                    payload.get("withdrawn_at"),
                    "withdrawn_at",
                ),
                "operation_id": _required_text(
                    payload.get("operation_id"),
                    "operation_id",
                ),
            },
        )

    if canonical_type == "classroom_teacher_intent":
        route_path = _required_text(payload.get("route_path"), "route_path")
        if not route_path.startswith("/classrooms/"):
            raise ValueError("route_path must be a Classroom backend route")
        lowered_route = route_path.lower()
        if lowered_route.startswith(("http://", "https://")) or any(
            fragment in lowered_route
            for fragment in ("provider", "storage", "livekit", "token", "device")
        ):
            raise ValueError("route_path must not expose delivery internals")
        body = _optional_text(payload.get("body"))
        canonical_payload = {
            "classroom_id": _required_uuid_text(
                payload.get("classroom_id"),
                "classroom_id",
            ),
            "intent_id": _required_uuid_text(
                payload.get("intent_id"),
                "intent_id",
            ),
            "intent_type": _required_text(
                payload.get("intent_type"),
                "intent_type",
            ),
            "title": _required_text(payload.get("title"), "title"),
            "route_path": route_path,
        }
        if body is not None:
            canonical_payload["body"] = body
        return NotificationContractPayload(
            type=canonical_type,
            payload=canonical_payload,
        )

    if canonical_type == "live_lesson_email":
        occasion = _required_text(payload.get("occasion"), "occasion")
        if occasion not in LIVE_LESSON_EMAIL_OCCASIONS:
            raise ValueError(
                "occasion must be one of "
                + ", ".join(LIVE_LESSON_EMAIL_OCCASIONS)
            )
        return NotificationContractPayload(
            type=canonical_type,
            payload={
                "gathering_id": _required_uuid_text(
                    payload.get("gathering_id"),
                    "gathering_id",
                ),
                "occasion": occasion,
            },
        )

    if canonical_type == "intro_offer_email":
        # Identity only, never composed text: which offer the letter carries is
        # resolved at the send moment through the shared display rule
        # (`family_offer_display_resolution`), so queueing a finished email —
        # or even a baked offer id — here would be the pre-composition the
        # takeover model forbids.
        occasion = _required_text(payload.get("occasion"), "occasion")
        if occasion not in INTRO_OFFER_EMAIL_OCCASIONS:
            raise ValueError(
                "occasion must be one of "
                + ", ".join(INTRO_OFFER_EMAIL_OCCASIONS)
            )
        return NotificationContractPayload(
            type=canonical_type,
            payload={
                "eligibility_id": _required_uuid_text(
                    payload.get("eligibility_id"),
                    "eligibility_id",
                ),
                "occasion": occasion,
            },
        )

    if canonical_type == "teacher_offer_campaign":
        # Identity only, never composed text — the same boundary the two
        # other email types hold. The letter's blocks live on the campaign
        # row and are read at the send moment, so a teacher who edits her
        # wording after the queue is built sends the edited wording, and a
        # campaign whose offer was archived in between sends nothing at all.
        canonical_payload = {
            "campaign_id": _required_uuid_text(
                payload.get("campaign_id"),
                "campaign_id",
            ),
        }
        occurrence_id = payload.get("occurrence_id")
        if occurrence_id is not None:
            canonical_payload["occurrence_id"] = _required_uuid_text(
                occurrence_id,
                "occurrence_id",
            )
        return NotificationContractPayload(
            type=canonical_type,
            payload=canonical_payload,
        )

    if canonical_type == "assessment_review":
        expected = {
            "review_event_id",
            "submission_id",
            "assessment_id",
            "family_id",
            "course_id",
            "version",
            "event_type",
            "family_name",
            "occurred_at",
            "reviewer_binding",
            "recipients",
            "recipient_roles",
        }
        if set(payload) != expected:
            raise ValueError("review notification payload fields")
        result = {
            key: _required_uuid_text(payload[key], key)
            for key in ("review_event_id", "submission_id", "assessment_id", "family_id", "course_id")
        }
        event = _required_text(payload["event_type"], "event_type")
        if event not in ("requested", "withdrawn", "approved", "returned", "invalidated"):
            raise ValueError("review notification event")
        roles = payload["recipient_roles"]
        if (
            not isinstance(roles, list)
            or not roles
            or len(set(roles)) != len(roles)
            or any(x not in ("operator", "teacher") for x in roles)
        ):
            raise ValueError("review notification roles")
        recipients = payload["recipients"]
        if not isinstance(recipients, dict) or not recipients or len(recipients) > 2:
            raise ValueError("review notification recipients")
        for subject, recipient_roles in recipients.items():
            _required_uuid_text(subject, "recipient")
            if (
                not isinstance(recipient_roles, list)
                or not recipient_roles
                or any(x not in ("operator", "teacher") for x in recipient_roles)
            ):
                raise ValueError("review notification recipient roles")
        binding = payload["reviewer_binding"]
        binding_keys = {
            "subject_user_id",
            "binding_revision",
            "authority_act_id",
            "authority_act_sha256",
            "deployment_scope",
            "actor_key",
        }
        if not isinstance(binding, dict) or set(binding) != binding_keys or binding["actor_key"] != "person:owner":
            raise ValueError("review notification binding")
        _required_uuid_text(binding["subject_user_id"], "reviewer")
        if type(payload["version"]) is not int or payload["version"] < 1:
            raise ValueError("review notification version")
        result.update(
            event_type=event,
            version=payload["version"],
            family_name=_required_text(payload["family_name"], "family_name"),
            occurred_at=_required_datetime_text(payload["occurred_at"], "occurred_at"),
            reviewer_binding=dict(binding),
            recipients=dict(recipients),
            recipient_roles=list(roles),
        )
        return NotificationContractPayload(type=canonical_type, payload=result)

    if canonical_type == "assessment_teacher_notice":
        expected = {
            "notice_type",
            "course_id",
            "lesson_id",
            "teacher_id",
            "family_id",
            "course_title",
            "lesson_title",
            "version_id",
            "version",
        }
        if set(payload) != expected or payload["notice_type"] not in ("empty_lesson", "version_retired"):
            raise ValueError("teacher notice payload")
        result = {
            key: _required_uuid_text(payload[key], key)
            for key in ("course_id", "lesson_id", "teacher_id", "family_id", "version_id")
        }
        if type(payload["version"]) is not int or payload["version"] < 1:
            raise ValueError("teacher notice version")
        result.update(notice_type=payload["notice_type"], version=payload["version"],
                      course_title=_required_text(payload["course_title"], "course_title"),
                      lesson_title=_required_text(payload["lesson_title"], "lesson_title"))
        return NotificationContractPayload(type=canonical_type, payload=result)

    if canonical_type == "credential_issued":
        return NotificationContractPayload(
            type=canonical_type,
            payload={
                "credential_id": _required_uuid_text(
                    payload.get("credential_id"),
                    "credential_id",
                ),
            },
        )

    if canonical_type == "intro_lesson_email":
        # Identity and measurement label only, never composed text: the target
        # lesson, the wording and every guard are read at the send moment.
        # `lesson_id` is the EVENT lesson (the unlock the letter is about),
        # not necessarily the lesson the letter links to.
        occasion = _required_text(payload.get("occasion"), "occasion")
        if occasion not in INTRO_LESSON_EMAIL_OCCASIONS:
            raise ValueError(
                "occasion must be one of "
                + ", ".join(INTRO_LESSON_EMAIL_OCCASIONS)
            )
        arm = _required_text(payload.get("arm"), "arm")
        if arm not in INTRO_EMAIL_EXPERIMENT_ARMS:
            raise ValueError(
                "arm must be one of " + ", ".join(INTRO_EMAIL_EXPERIMENT_ARMS)
            )
        lesson_payload: dict[str, Any] = {
            "enrollment_id": _required_uuid_text(
                payload.get("enrollment_id"),
                "enrollment_id",
            ),
            "lesson_id": _required_uuid_text(
                payload.get("lesson_id"),
                "lesson_id",
            ),
            "occasion": occasion,
            "arm": arm,
        }
        group = payload.get("group")
        grouped_into = payload.get("grouped_into")
        if group is not None and grouped_into is not None:
            raise ValueError("group and grouped_into cannot both be set")
        if occasion == "catch_up" and (group is not None or grouped_into is not None):
            raise ValueError("a catch_up letter is never grouped")
        if group is not None:
            lesson_payload["group"] = _intro_lesson_email_group(
                group,
                own=(lesson_payload["enrollment_id"], lesson_payload["lesson_id"]),
            )
        if grouped_into is not None:
            lesson_payload["grouped_into"] = _required_uuid_text(
                grouped_into,
                "grouped_into",
            )
        return NotificationContractPayload(
            type=canonical_type,
            payload=lesson_payload,
        )

    if canonical_type == "intro_start_email":
        # Measurement label only, never composed text: the letter's account is
        # the notification's own `user_id`, and the courses, the wording and
        # every guard are read at the send moment. `variant` records which
        # wording family the source pointed to when the letter was scheduled.
        occasion = _required_text(payload.get("occasion"), "occasion")
        if occasion not in INTRO_START_EMAIL_OCCASIONS:
            raise ValueError(
                "occasion must be one of " + ", ".join(INTRO_START_EMAIL_OCCASIONS)
            )
        variant = _required_text(payload.get("variant"), "variant")
        if variant not in INTRO_START_EMAIL_VARIANTS:
            raise ValueError(
                "variant must be one of " + ", ".join(INTRO_START_EMAIL_VARIANTS)
            )
        arm = _required_text(payload.get("arm"), "arm")
        if arm not in INTRO_EMAIL_EXPERIMENT_ARMS:
            raise ValueError(
                "arm must be one of " + ", ".join(INTRO_EMAIL_EXPERIMENT_ARMS)
            )
        return NotificationContractPayload(
            type=canonical_type,
            payload={"occasion": occasion, "variant": variant, "arm": arm},
        )

    raise ValueError(f"unsupported notification type: {canonical_type}")


def default_notification_channels(notification_type: str) -> tuple[str, ...]:
    canonical_type = canonical_notification_type(notification_type)
    try:
        return _DEFAULT_CHANNEL_POLICY[canonical_type]
    except KeyError as exc:
        raise ValueError(f"unsupported notification type: {canonical_type}") from exc


__all__ = [
    "EMAIL_CONSENT_BOUNDARY_LETTER_TYPES",
    "EMAIL_CONSENT_OWNER_TYPES",
    "INTRO_EMAIL_EXPERIMENT_ARMS",
    "INTRO_LESSON_EMAIL_GROUP_MAX_ITEMS",
    "INTRO_LESSON_EMAIL_OCCASIONS",
    "INTRO_OFFER_EMAIL_OCCASIONS",
    "INTRO_START_EMAIL_OCCASIONS",
    "INTRO_START_EMAIL_VARIANTS",
    "LIVE_LESSON_EMAIL_OCCASIONS",
    "PREFERENCE_SURFACE_ROWS",
    "PREFERENCE_SURFACE_TYPES",
    "PURCHASE_OCCASIONS",
    "NotificationContractPayload",
    "SUPPORTED_NOTIFICATION_CHANNELS",
    "SUPPORTED_NOTIFICATION_TYPES",
    "canonical_notification_type",
    "default_notification_channels",
    "email_consent_boundary_letter_types",
    "email_consent_letter_types",
    "email_consent_owner_type",
    "preference_surface_row_members",
    "validate_notification_payload",
]
