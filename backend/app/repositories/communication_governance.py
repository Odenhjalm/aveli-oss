from __future__ import annotations

from pathlib import Path
from typing import Any

from ..services.notification_contracts import (
    SUPPORTED_NOTIFICATION_CHANNELS,
    SUPPORTED_NOTIFICATION_TYPES,
    default_notification_channels,
)


CATALOG_VERSION = "cp2.communication_governance.v1"
_AUTHORITY = "backend_communication_governance_authority"
_NEVER_OWNS_COMMUNICATION_TRUTH = (
    "communication_intent",
    "communication_campaign",
    "recipient_resolution",
    "channel_routing",
    "delivery",
    "delivery_evidence",
    "communication_history",
    "recovery",
    "provider_transport",
    "frontend_state",
)
_NEVER_OWNS_DELIVERY = (
    "communication_intent",
    "recipient_resolution",
    "channel_routing",
    "delivery",
    "delivery_evidence",
    "provider_transport",
    "frontend_state",
)
_TEMPLATE_ROOT = Path(__file__).resolve().parents[1] / "email_templates"


def _record(
    id: str,
    label: str,
    *,
    purpose: str,
    authority_owner: str = _AUTHORITY,
    lifecycle: str = "active",
    consumes: tuple[str, ...] = (),
    never_owns: tuple[str, ...] = _NEVER_OWNS_COMMUNICATION_TRUTH,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "id": id,
        "label": label,
        "authority_owner": authority_owner,
        "lifecycle": lifecycle,
        "purpose": purpose,
        "consumes": consumes,
        "never_owns": never_owns,
        **extra,
    }


def _communication_categories() -> tuple[dict[str, Any], ...]:
    legacy_notification_categories = tuple(
        _record(
            f"legacy_notification.{notification_type}",
            notification_type,
            purpose=(
                "Legacy notification type classified as communication "
                "governance substrate until CP.13 source integration."
            ),
            consumes=("notification_contracts",),
        )
        for notification_type in SUPPORTED_NOTIFICATION_TYPES
    )
    product_categories = (
        _record(
            "teacher_message",
            "Teacher message",
            purpose="Teacher-originated communication category.",
        ),
        _record(
            "system_event",
            "System event",
            purpose="Aveli-originated platform event communication category.",
        ),
        _record(
            "learning_access",
            "Learning access",
            purpose="Learning access, drip, material, and exercise communication category.",
        ),
        _record(
            "commerce_event",
            "Commerce event",
            purpose="Checkout, purchase, and marketplace communication category.",
        ),
        _record(
            "membership_event",
            "Membership event",
            purpose="Membership activation, renewal, expiry, and recovery category.",
        ),
        _record(
            "gathering_event",
            "Gathering event",
            purpose="Live Gathering and Replay communication category.",
        ),
        _record(
            "access_grant",
            "Access grant",
            purpose="Invitation, Direct Access, and referral communication category.",
        ),
    )
    return legacy_notification_categories + product_categories


def _communication_priorities() -> tuple[dict[str, Any], ...]:
    return (
        _record(
            "urgent",
            "Urgent",
            purpose="Requires the strongest allowed reach policy for timely awareness.",
        ),
        _record(
            "high",
            "High",
            purpose="Important communication that should use durable and attention channels when policy allows.",
        ),
        _record(
            "normal",
            "Normal",
            purpose="Default communication importance.",
        ),
        _record(
            "low",
            "Low",
            purpose="Non-urgent communication that should prefer durable or surface availability.",
        ),
    )


def _policy_families() -> tuple[dict[str, Any], ...]:
    return (
        _record(
            "durable_availability",
            "Durable availability",
            purpose="Reach is satisfied by durable availability in an appropriate surface or channel.",
            never_owns=_NEVER_OWNS_DELIVERY,
            required_reach_state="delivered",
            allowed_recovery_policy="durable_surface_recovery_allowed",
        ),
        _record(
            "channel_delivery",
            "Channel delivery",
            purpose="Reach is satisfied by accepted channel delivery evidence.",
            never_owns=_NEVER_OWNS_DELIVERY,
            required_reach_state="delivered",
            allowed_recovery_policy="retry_or_fallback_allowed",
        ),
        _record(
            "seen_required",
            "Seen required",
            purpose="Reach requires seen evidence from a surface or channel that can supply it.",
            never_owns=_NEVER_OWNS_DELIVERY,
            required_reach_state="seen",
            allowed_recovery_policy="escalation_allowed",
        ),
        _record(
            "acknowledgement_required",
            "Acknowledgement required",
            purpose="Reach requires explicit recipient acknowledgement.",
            never_owns=_NEVER_OWNS_DELIVERY,
            required_reach_state="acknowledged",
            allowed_recovery_policy="human_or_escalated_recovery_allowed",
        ),
        _record(
            "completion_required",
            "Completion required",
            purpose="Reach requires completion of a product action when the Intent has one.",
            never_owns=_NEVER_OWNS_DELIVERY,
            required_reach_state="completed",
            allowed_recovery_policy="product_action_recovery_allowed",
        ),
    )


def _channel_policies() -> tuple[dict[str, Any], ...]:
    return (
        _record(
            "attention_channel_policy",
            "Attention channel policy",
            purpose="Defines channels that may request recipient attention without owning communication truth.",
            consumes=("communication_channel_authority",),
        ),
        _record(
            "durable_external_policy",
            "Durable external policy",
            purpose="Defines external durable channels without owning transport providers.",
            consumes=("communication_channel_authority",),
        ),
        _record(
            "product_surface_policy",
            "Product surface policy",
            purpose="Defines Aveli product surfaces that may present communication.",
            consumes=("communication_channel_authority",),
        ),
        _record(
            "legacy_notification_policy",
            "Legacy notification policy",
            purpose="Classifies existing notification channel defaults as governance substrate.",
            consumes=("notification_contracts",),
        ),
    )


def _channels() -> tuple[dict[str, Any], ...]:
    legacy_channels = tuple(
        _record(
            channel,
            channel.replace("_", " ").title(),
            purpose="Existing notification channel classified as communication channel governance.",
            consumes=("notification_contracts",),
            channel_kind=(
                "attention" if channel == "push"
                else "external_durable" if channel == "email"
                else "product_surface"
            ),
            capability=f"communication_channel.{channel}",
            provider_authority=False,
        )
        for channel in sorted(SUPPORTED_NOTIFICATION_CHANNELS)
    )
    surface_channels = (
        _record(
            "home",
            "Home",
            purpose="Product surface channel for learner guidance and orientation.",
            channel_kind="product_surface",
            capability="communication_channel.home",
            provider_authority=False,
        ),
        _record(
            "celestial_timeline",
            "Celestial Timeline",
            purpose="Product surface channel for meaningful event visibility.",
            channel_kind="product_surface",
            capability="communication_channel.celestial_timeline",
            provider_authority=False,
        ),
        _record(
            "teacher_classroom",
            "Teacher Classroom",
            purpose="Product surface channel for teacher classroom context.",
            channel_kind="product_surface",
            capability="communication_channel.teacher_classroom",
            provider_authority=False,
        ),
        _record(
            "learner_classroom",
            "Learner Classroom",
            purpose="Product surface channel for learner classroom context.",
            channel_kind="product_surface",
            capability="communication_channel.learner_classroom",
            provider_authority=False,
        ),
    )
    return legacy_channels + surface_channels


def _template_families() -> tuple[dict[str, Any], ...]:
    return (
        _record(
            "canonical_email",
            "Canonical email",
            purpose="Presentation family for canonical branded email layouts.",
            consumes=("email_renderer", "email_templates"),
            never_owns=(
                "communication_intent",
                "recipient_resolution",
                "channel_routing",
                "delivery",
                "delivery_evidence",
                "provider_transport",
            ),
            presentation_scope=("email",),
            template_files=(
                str(_TEMPLATE_ROOT / "canonical_email.html"),
                str(_TEMPLATE_ROOT / "canonical_email.txt"),
            ),
            rendering_authority=False,
            communication_meaning_authority=False,
        ),
        _record(
            "notification_header",
            "Notification header",
            purpose="Presentation family for existing in-app notification header rows.",
            consumes=("legacy_notification_read_model",),
            presentation_scope=("in_app",),
            template_files=(),
            rendering_authority=False,
            communication_meaning_authority=False,
        ),
        _record(
            "surface_summary",
            "Surface summary",
            purpose="Presentation family for future Home, Timeline, and Classroom summaries.",
            presentation_scope=("home", "celestial_timeline", "teacher_classroom", "learner_classroom"),
            template_files=(),
            rendering_authority=False,
            communication_meaning_authority=False,
        ),
    )


def _localization_categories() -> tuple[dict[str, Any], ...]:
    return (
        _record(
            "locale_binding",
            "Locale binding",
            purpose="Binds presentation variants to locale without changing communication meaning.",
        ),
        _record(
            "fallback_language",
            "Fallback language",
            purpose="Defines fallback presentation behavior when a locale variant is unavailable.",
        ),
        _record(
            "localized_template_variant",
            "Localized template variant",
            purpose="Classifies localized template variants as presentation only.",
            consumes=("communication_template_authority",),
        ),
    )


def _preference_categories() -> tuple[dict[str, Any], ...]:
    return (
        _record(
            "channel_opt_in",
            "Channel opt-in",
            purpose="Recipient permits a channel where policy allows preferences.",
        ),
        _record(
            "channel_opt_out",
            "Channel opt-out",
            purpose="Recipient declines a channel where policy allows preferences.",
        ),
        _record(
            "frequency_preference",
            "Frequency preference",
            purpose="Future preference category for communication frequency.",
        ),
        _record(
            "quiet_hour_preference",
            "Quiet hour preference",
            purpose="Future preference category for recipient quiet hours.",
        ),
    )


def _scheduling_categories() -> tuple[dict[str, Any], ...]:
    return (
        _record(
            "immediate",
            "Immediate",
            purpose="Communication timing category for immediate eligibility.",
        ),
        _record(
            "scheduled",
            "Scheduled",
            purpose="Communication timing category for planned future eligibility.",
        ),
        _record(
            "durable_availability_window",
            "Durable availability window",
            purpose="Timing category for communication that remains available over time.",
        ),
        _record(
            "reminder_window",
            "Reminder window",
            purpose="Timing category for future reminder eligibility.",
        ),
        _record(
            "expiration_window",
            "Expiration window",
            purpose="Timing category for communication expiry semantics.",
        ),
    )


def _quiet_hour_policies() -> tuple[dict[str, Any], ...]:
    return (
        _record(
            "no_quiet_hours",
            "No quiet hours",
            purpose="Policy reference for communication not constrained by quiet hours.",
        ),
        _record(
            "respect_recipient_quiet_hours",
            "Respect recipient quiet hours",
            purpose="Policy reference for future recipient quiet-hour constraints.",
        ),
        _record(
            "policy_override_allowed",
            "Policy override allowed",
            purpose="Policy reference for urgent communication when future policy permits override.",
        ),
    )


def _delivery_policy_references() -> tuple[dict[str, Any], ...]:
    return tuple(
        _record(
            f"delivery_policy_ref.{policy['id']}",
            policy["label"],
            purpose="Stable reference to a Delivery Policy family for future Intent consumption.",
            consumes=("delivery_policy_authority",),
        )
        for policy in _policy_families()
    )


def _audit_categories() -> tuple[dict[str, Any], ...]:
    return tuple(
        _record(
            f"audit.{category}",
            category.replace("_", " ").title(),
            purpose="Communication authority audit category.",
            never_owns=("user_facing_history", "observability_metric", "provider_transport"),
        )
        for category in (
            "governance",
            "policy",
            "channel",
            "template",
            "localization",
            "preferences",
            "scheduling",
            "intent",
            "recipient_resolution",
            "routing",
            "delivery",
            "evidence",
            "history",
            "recovery",
            "failure",
            "retry",
            "observability",
        )
    )


def _observability_categories() -> tuple[dict[str, Any], ...]:
    return (
        _record(
            "observability.governance_health",
            "Governance health",
            purpose="Aggregate health for governance catalog and authority boundaries.",
            never_owns=("communication_intent", "delivery_evidence", "audit_event"),
        ),
        _record(
            "observability.channel_health",
            "Channel health",
            purpose="Aggregate channel availability and degradation health.",
            never_owns=("communication_channel", "provider_transport", "delivery_evidence"),
        ),
        _record(
            "observability.policy_effectiveness",
            "Policy effectiveness",
            purpose="Aggregate policy outcome health without owning policy truth.",
            never_owns=("delivery_policy", "communication_intent", "delivery_evidence"),
        ),
        _record(
            "observability.failure_recovery_health",
            "Failure and recovery health",
            purpose="Aggregate failure and recovery health without owning recovery truth.",
            never_owns=("delivery_failure", "delivery_recovery", "delivery_evidence"),
        ),
        _record(
            "observability.schedule_retry_health",
            "Schedule and retry health",
            purpose="Aggregate schedule and retry health without owning schedules or retries.",
            never_owns=("communication_schedule", "delivery_retry", "delivery"),
        ),
    )


def _capability_classifications() -> tuple[dict[str, Any], ...]:
    return (
        _record(
            "communication_governance.runtime",
            "Communication governance runtime",
            purpose="Backend runtime capability for reading governance catalog definitions.",
            capability_kind="runtime",
            route_authority=False,
            frontend_authority=False,
        ),
        _record(
            "communication_governance.policy",
            "Communication governance policy",
            purpose=(
                "Capability classification for policy, channel, template, localization, audit, and observability"
                " governance."
            ),
            capability_kind="governance",
            route_authority=False,
            frontend_authority=False,
        ),
        _record(
            "communication_governance.legacy_notification_substrate",
            "Legacy notification substrate",
            purpose="Capability classification for existing notification contracts reused as governance substrate.",
            consumes=("notification_contracts",),
            capability_kind="legacy_substrate",
            route_authority=False,
            frontend_authority=False,
        ),
    )


def read_governance_catalog() -> dict[str, Any]:
    return {
        "version": CATALOG_VERSION,
        "communication_categories": _communication_categories(),
        "communication_priorities": _communication_priorities(),
        "policy_families": _policy_families(),
        "channel_policies": _channel_policies(),
        "channels": _channels(),
        "template_families": _template_families(),
        "localization_categories": _localization_categories(),
        "preference_categories": _preference_categories(),
        "scheduling_categories": _scheduling_categories(),
        "quiet_hour_policies": _quiet_hour_policies(),
        "delivery_policy_references": _delivery_policy_references(),
        "audit_categories": _audit_categories(),
        "observability_categories": _observability_categories(),
        "capability_classifications": _capability_classifications(),
    }


def read_legacy_notification_channel_policies() -> dict[str, tuple[str, ...]]:
    return {
        notification_type: default_notification_channels(notification_type)
        for notification_type in SUPPORTED_NOTIFICATION_TYPES
    }


def read_canonical_template_files() -> tuple[Path, ...]:
    return (
        _TEMPLATE_ROOT / "canonical_email.html",
        _TEMPLATE_ROOT / "canonical_email.txt",
    )
