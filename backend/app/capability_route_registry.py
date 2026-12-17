from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Iterable, Mapping


RouteKey = tuple[str, str]

REGISTRY_VERSION = "phase3-capability-route-registry-candidate"
OBSERVABILITY_EVENT = "capability_policy_decision"
NO_REDUCTION = "no_reduction"

MUTATION_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Registry-owned method token for WebSocket surfaces. A WebSocket route has no
# HTTP method; the registry keys it by this token so a socket surface is carried
# in the same record form (capability, risk category, auth boundary, enforcement
# scope) and resolved through the same lookup as every HTTP route. The token is
# owned here so the registry, the classification invariant, and the runtime
# adapter all key WebSocket surfaces identically.
WEBSOCKET_ROUTE_METHOD = "WEBSOCKET"

EXPLICITLY_EXCLUDED_ROUTE_TEMPLATES: Mapping[str, str] = MappingProxyType({})

APPROVED_CAPABILITIES = frozenset(
    {
        "practice_member_read",
        "practice_recipient_read",
        "practice_recipient_write",
        "practice_reflection_read",
        "practice_reflection_write",
        "practice_teacher_read",
        "practice_quality_read",
        "practice_report_staff_read",

        "practice_provider_write",
        "practice_booking_write",
        "public_static_asset_delivery",
        "public_discovery_read",
        "public_metrics_read",
        "render_inputs_read",
        "auth_profile_read",
        "auth_session_create",
        "auth_session_refresh",
        "auth_password_recovery",
        "auth_email_verification",
        "auth_invitation_activation",
        "invitation_entitlement_redemption",
        "onboarding_projection_read",
        "onboarding_diagnostics_ingest",
        "profile_or_onboarding_write",
        "app_entry_read",
        "entry_state_projection",
        "protected_course_read",
        "intro_course_selection_read",
        "home_entry_projection_read",
        "home_gathering_projection_read",
        "celestial_gathering_timeline_read",
        "home_audio_runtime_read",
        "course_enrollment_mutation",
        "lesson_completion_mutation",
        "assessment_attempt_mutation",
        "studio_content_write",
        "operator_write",
        "commerce_purchase_initiation",
        "commerce_checkout_recovery",
        "commerce_billing_lifecycle",
        "commerce_provider_cancel_guidance",
        "commerce_fail_closed_checkout",
        "commerce_webhook_settlement",
        "app_store_server_notification_intake",
        "acquisition_intent_mutation",
        "acquisition_continuation_resolution",
        "marketing_conversion_signal",
        "marketing_consent_ledger",
        "marketing_attribution",
        "native_payment_prepare",
        "native_payment_verify",
        "native_payment_provider_gated",
        "teacher_studio_read",
        "teacher_studio_mutation",
        "teacher_content_read",
        "teacher_content_authoring",
        "teacher_media_read",
        "teacher_media_diagnostics_ingest",
        "teacher_media_authoring",
        "teacher_course_bundle_read",
        "teacher_course_bundle_mutation",
        "teacher_creator_marketplace_mutation",
        "teacher_invitation_mutation",
        "teacher_direct_access_grant_mutation",
        "teacher_referral_mutation",
        "referral_membership_redemption",
        "media_upload_init",
        "media_upload_bytes",
        "media_upload_completion",
        "media_upload_status_read",
        "media_delivery_signed",
        "app_entry_protected_byte_delivery",
        "classroom_read_projection",
        "learner_classroom_gathering_projection_read",
        "shared_gathering_broadcast_projection_read",
        "gathering_recording_lineage_projection_read",
        "gathering_recording_lifecycle_intent",
        "teacher_gathering_identity_read",
        "teacher_gathering_identity_mutation",
        "teacher_gathering_audience_options_read",
        "teacher_audience_resolution_read",
        "teacher_audience_resolution_mutation",
        "teacher_eligible_classroom_projection_read",
        "classroom_conversation_mutation",
        # The application-owned conversation socket's connection lifecycle: it
        # establishes, holds and terminates a socket and delivers nothing over
        # it. Delivery, write-intake and reconnect catch-up are separate acts
        # and will carry their own capabilities when they are built.
        "classroom_live_conversation_socket_connection",
        "gathering_conversation_moderation",
        "classroom_teacher_mutation",
        "teacher_classroom_gathering_mutation",
        "teacher_classroom_live_lifecycle_mutation",
        "teacher_classroom_recording_control_mutation",
        "teacher_classroom_notification_intent_mutation",
        "classroom_provider_token_issuance",
        "classroom_live_join_funnel_ingest",
        "classroom_provider_webhook_ingestion",
        "classroom_contract_drift_surface",
        "admin_read",
        "admin_mutation",
        "operator_authority_mutation",
        "synthetic_operator_identity_mutation",
        "operator_observability",
        "invitation_deliverability_read",
        "invitation_membership_retirement_read",
        "account_deletion_preflight",
        "account_deletion_lifecycle_read",
        "account_deletion_dry_run",
        "account_deletion_recovery_mutation",
        "account_deletion_execute",
        "account_deletion_operator_execute",
        "marketplace_purchase_initiation",
        "special_offer_image_generation",
        "special_offer_provider_prepare",
        "notification_read",
        "notification_mutation",
        "notification_device_mutation",
        "notification_preference_mutation",
        "outbound_member_messaging",
        "disabled_surface",
        "legacy_fail_closed",
    }
)

APPROVED_RISK_CATEGORIES = frozenset(
    {
        "public_static_asset_delivery",
        "public_read",
        "public_metrics_exposure",
        "auth_read_filtered",
        "auth_session_or_email",
        "app_entry_read",
        "entry_state_projection",
        "render_input_projection",
        "protected_content_read",
        "intro_course_selection",
        "home_runtime_projection",
        "home_gathering_projection_runtime",
        "celestial_gathering_timeline_runtime",
        "course_enrollment_mutation",
        "assessment_attempt_mutation",
        "studio_content_write",
        "operator_write",
        "write_capable",
        "acquisition_intent",
        "profile_or_onboarding_write",
        "purchase_or_billing",
        "billing_lifecycle",
        "fail_closed_commerce",
        "native_payment",
        "provider_disabled_or_config_gated",
        "native_payment_verification_or_settlement_fail_closed",
        "webhook_or_system",
        "upload_or_media_mutation",
        "upload_or_media_read",
        "media_delivery",
        "privileged_teacher",
        "privileged_admin",
        "operator_authority_mutation",
        "synthetic_identity_mutation",
        "membership_authority_mutation",
        "live_lifecycle_mutation",
        "live_recording_mutation",
        "operator_or_mcp_observability",
        "client_reported_observability_ingest",
        "destructive_account_lifecycle",
        "account_deletion_dry_run",
        "account_deletion_recovery",
        "account_deletion_executor_status_evidence",
        "executor_disabled_or_pilot_gated",
        "classroom_runtime",
        # A held bidirectional connection: it occupies a serving-process
        # connection slot for the lifetime of one live lesson (CPWM v3's `KWS`
        # class). Named as its own risk because that is what a socket surface
        # actually carries, and because it is not a read, a write, or media.
        "persistent_connection_runtime",
        "gathering_runtime",
        "audience_resolution_runtime",
        "eligible_classroom_projection_runtime",
        "shared_gathering_broadcast_runtime",
        "recording_lineage_runtime",
        "recording_artifact_runtime",
        "contract_drift_provisional_runtime",
        "marketplace_or_creator_commerce",
        "special_offer_provider_prepare",
        "ai_image_moderation_or_safety",
        "notification_device_or_delivery",
        "notification_delivery",
        "notification_contract_gap",
        "moderation_or_attendance",
        "payout_or_connect",
        "institutional_management",
        "referral_membership_redemption",
        "invitation_entitlement_redemption",
        "invitation_or_referral_mutation",
        "outbound_member_messaging",
        "marketing_measurement_signal",
        "disabled_or_legacy_fail_closed",
        "unknown",
    }
)

APPROVED_DENY_CATEGORIES = frozenset(
    {
        "deny_unknown_route",
        "deny_unknown_context",
        "deny_untrusted_segment",
        "deny_beta_write",
        "deny_beta_purchase",
        "deny_beta_native_payment",
        "deny_beta_privileged",
        "deny_beta_upload",
        "deny_beta_webhook",
        "deny_beta_destructive_account_lifecycle",
        "deny_beta_teacher_tools",
        "deny_beta_admin_tools",
        "deny_beta_classroom_mutation",
        # The live-classroom redesign is behind the beta cohort as a whole, not
        # because a surface mutates. A socket that carries no write is denied
        # to the external beta segment on that ground, and says so rather than
        # borrowing a mutation category it does not earn.
        "deny_beta_live_classroom_redesign",
        "deny_beta_marketplace_creator",
        "deny_beta_moderation",
        "deny_beta_payout_connect",
        "deny_disabled_surface",
        "deny_legacy_surface",
        "deny_fail_closed_commerce",
    }
)

APPROVED_AUTH_BOUNDARIES = frozenset(
    {
        "public",
        "optional_identity",
        "current_user",
        "app_entry",
        "teacher_entry",
        "admin_entry",
        "admin_ops",
        "local_sandbox_acceptance",
        "webhook_signature",
        "signed_token",
        "local_operator_observability",
    }
)

APPROVED_RECORD_SEMANTICS = frozenset(
    {
        "ratified_live_route",
        "fail_closed_route",
        "disabled_surface",
        "legacy_surface",
        "quarantined_legacy_surface",
        "contract_drift_surface",
        "contract_gap_surface",
        "static_mounted_surface",
        "observability_only_surface",
    }
)

APPROVED_AUTHORITY_COMPONENT_KINDS = frozenset(
    {
        "no_authority_dependency",
        "auth_gate",
        "signature_gate",
        "signed_token_gate",
        "local_operator_gate",
        "config_gate",
        "config_status_evidence",
        "provider_evidence",
        "contract_gap_marker",
        "contract_drift_marker",
        "observability_marker",
        "static_mount_surface",
    }
)

APPROVED_AUTHORITY_ENFORCEMENT = frozenset(
    {
        "pre_handler_dependency",
        "inside_handler_or_service",
        "reported_status_only",
        "not_authority",
    }
)

APPROVED_AUTHORITY_EFFECTS = frozenset(
    {
        "route_authority_gate",
        "optional_identity_filter",
        "status_or_evidence_only",
        "non_authoritative_marker",
        "no_route_authority_dependency",
    }
)

APPROVED_MIDDLEWARE_CONSUMPTION_STATUSES = frozenset(
    {
        "future_deny_only_candidate",
        "not_middleware_ready",
    }
)

APPROVED_ENFORCEMENT_SCOPES = frozenset(
    {
        "future_pre_body_deny_only",
        "classification_only",
    }
)

OBSERVABILITY_SCHEMA_FIELDS = frozenset(
    {
        "request_id",
        "method",
        "route_template",
        "path_observed",
        "route_group",
        "contract_owner",
        "capabilities",
        "risk_categories",
        "runtime_segment",
        "runtime_posture",
        "decision",
        "deny_category",
        "reason_code",
        "safe_response_category",
        "auth_boundary",
        "subject_present",
        "subject_role",
        "build_channel_observed",
        "platform_observed",
        "app_version_observed",
        "build_number_observed",
        "pre_body_denied",
        "registry_version",
    }
)

NON_MIDDLEWARE_READY_RECORD_SEMANTICS = frozenset(
    {
        "fail_closed_route",
        "disabled_surface",
        "legacy_surface",
        "contract_drift_surface",
        "contract_gap_surface",
        "static_mounted_surface",
        "observability_only_surface",
    }
)

MIDDLEWARE_BLOCKERS_BY_RECORD_SEMANTIC: Mapping[str, tuple[str, ...]] = (
    MappingProxyType(
        {
            "fail_closed_route": ("fail_closed_or_not_implemented",),
            "disabled_surface": ("disabled_surface_not_active_capability",),
            "legacy_surface": ("legacy_surface_not_active_capability",),
            "contract_drift_surface": ("contract_drift_not_ratified_authority",),
            "contract_gap_surface": ("contract_gap_unresolved",),
            "static_mounted_surface": (
                "static_mount_not_apiroute",
                "static_head_range_metadata_requires_explicit_middleware_design",
            ),
            "observability_only_surface": ("observability_non_authoritative",),
        }
    )
)

STATIC_ASSET_METHOD_SEMANTICS = (
    "GET_classified_static_delivery",
    "HEAD_served_by_StaticFiles_for_GET_not_separate_APIRoute",
    "Range_and_static_metadata_served_by_StaticFiles_not_request_body_policy",
)

FORBIDDEN_OBSERVABILITY_FIELDS = frozenset(
    {
        "authorization",
        "cookie",
        "access_token",
        "refresh_token",
        "provider_receipt",
        "provider_payload",
        "checkout_secret",
        "signed_media_url",
        "hls_token",
        "lesson_body",
        "account_deletion_digest",
        "personally_identifying_provider_evidence",
    }
)

FORBIDDEN_AUTHORITY_FIELD_NAMES = frozenset(
    {
        "allow_roles",
        "allowed_roles",
        "entitlement_grants",
        "membership_grants",
        "payment_grants",
        "course_entitlement_grants",
        "frontend_authority",
        "provider_authority",
        "checkout_success_authority",
        "storekit_authority",
        "reviewer_mode_authority",
    }
)

PUBLIC_READ_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", NO_REDUCTION),
    ("untrusted", "deny_untrusted_segment"),
)
AUTH_READ_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", NO_REDUCTION),
    ("untrusted", "deny_untrusted_segment"),
)
# Baseline auth/session/email flows are classified separately from generic
# writes so beta posture does not imply login/register/refresh denial.
AUTH_BASELINE_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", NO_REDUCTION),
    ("untrusted", "deny_untrusted_segment"),
)
WRITE_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_write"),
    ("untrusted", "deny_untrusted_segment"),
)
PURCHASE_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_purchase"),
    ("untrusted", "deny_untrusted_segment"),
)
NATIVE_PAYMENT_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_native_payment"),
    ("untrusted", "deny_untrusted_segment"),
)
WEBHOOK_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_webhook"),
    ("untrusted", "deny_untrusted_segment"),
)
UPLOAD_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_upload"),
    ("untrusted", "deny_untrusted_segment"),
)
TEACHER_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_teacher_tools"),
    ("untrusted", "deny_untrusted_segment"),
)
ADMIN_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_admin_tools"),
    ("untrusted", "deny_untrusted_segment"),
)
STAFF_REPORT_READ_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_admin_tools"),
    ("untrusted", "deny_untrusted_segment"),
)
MCP_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_privileged"),
    ("untrusted", "deny_untrusted_segment"),
)
ACCOUNT_DELETION_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_destructive_account_lifecycle"),
    ("untrusted", "deny_untrusted_segment"),
)
CLASSROOM_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_classroom_mutation"),
    ("untrusted", "deny_untrusted_segment"),
)
LIVE_CLASSROOM_REDESIGN_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_live_classroom_redesign"),
    ("untrusted", "deny_untrusted_segment"),
)
MARKETPLACE_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_marketplace_creator"),
    ("untrusted", "deny_untrusted_segment"),
)
MODERATION_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_moderation"),
    ("untrusted", "deny_untrusted_segment"),
)
DISABLED_SURFACE_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_disabled_surface"),
    ("untrusted", "deny_untrusted_segment"),
)
PAYOUT_CONNECT_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_beta_payout_connect"),
    ("untrusted", "deny_untrusted_segment"),
)
LEGACY_SURFACE_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_legacy_surface"),
    ("untrusted", "deny_untrusted_segment"),
)
QUARANTINED_LEGACY_SURFACE_POSTURE = (
    ("canonical_production_web", "deny_legacy_surface"),
    ("ios_external_beta_readonly", "deny_legacy_surface"),
    ("untrusted", "deny_legacy_surface"),
)
FAIL_CLOSED_COMMERCE_POSTURE = (
    ("canonical_production_web", NO_REDUCTION),
    ("ios_external_beta_readonly", "deny_fail_closed_commerce"),
    ("untrusted", "deny_untrusted_segment"),
)


@dataclass(frozen=True)
class AuthorityMetadata:
    kind: str
    name: str
    enforcement: str
    authority_effect: str

    def as_safe_dict(self) -> dict[str, str]:
        return {
            "kind": self.kind,
            "name": self.name,
            "enforcement": self.enforcement,
            "authority_effect": self.authority_effect,
        }


@dataclass(frozen=True)
class CapabilityRouteClassification:
    method: str
    route_template: str
    route_group: str
    contract_owner: str
    capabilities: tuple[str, ...]
    risk_categories: tuple[str, ...]
    deny_categories: tuple[str, ...]
    auth_boundary: str
    authority_dependency: str
    authority_metadata: tuple[AuthorityMetadata, ...]
    record_semantic: str
    middleware_consumption_status: str
    enforcement_scope: str
    enforcement_blockers: tuple[str, ...]
    static_surface_method_semantics: tuple[str, ...]
    pre_body_hard_deny: bool
    response_filter_required: bool
    runtime_posture_decisions: tuple[tuple[str, str], ...]
    observability_event: str = OBSERVABILITY_EVENT
    classification_status: str = "classified"
    pending_reason: str | None = None

    @property
    def route_key(self) -> RouteKey:
        return (self.method, self.route_template)

    def as_safe_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "route_template": self.route_template,
            "route_group": self.route_group,
            "contract_owner": self.contract_owner,
            "capabilities": self.capabilities,
            "risk_categories": self.risk_categories,
            "deny_categories": self.deny_categories,
            "auth_boundary": self.auth_boundary,
            "authority_dependency": self.authority_dependency,
            "authority_metadata": tuple(
                component.as_safe_dict() for component in self.authority_metadata
            ),
            "record_semantic": self.record_semantic,
            "middleware_consumption_status": self.middleware_consumption_status,
            "enforcement_scope": self.enforcement_scope,
            "enforcement_blockers": self.enforcement_blockers,
            "static_surface_method_semantics": self.static_surface_method_semantics,
            "pre_body_hard_deny": self.pre_body_hard_deny,
            "response_filter_required": self.response_filter_required,
            "runtime_posture_decisions": self.runtime_posture_decisions,
            "observability_event": self.observability_event,
            "classification_status": self.classification_status,
            "pending_reason": self.pending_reason,
        }


def _authority_component(
    kind: str,
    name: str,
    enforcement: str,
    authority_effect: str,
) -> AuthorityMetadata:
    if kind not in APPROVED_AUTHORITY_COMPONENT_KINDS:
        raise ValueError(f"Unknown authority component kind: {kind}")
    if enforcement not in APPROVED_AUTHORITY_ENFORCEMENT:
        raise ValueError(f"Unknown authority enforcement: {enforcement}")
    if authority_effect not in APPROVED_AUTHORITY_EFFECTS:
        raise ValueError(f"Unknown authority effect: {authority_effect}")
    return AuthorityMetadata(
        kind=kind,
        name=name,
        enforcement=enforcement,
        authority_effect=authority_effect,
    )


def _record_semantic_for(
    *,
    capabilities: tuple[str, ...],
    risk_categories: tuple[str, ...],
) -> str:
    if "disabled_surface" in capabilities:
        return "disabled_surface"
    if "legacy_fail_closed" in capabilities:
        return "legacy_surface"
    if "classroom_contract_drift_surface" in capabilities:
        return "contract_drift_surface"
    if "notification_contract_gap" in risk_categories:
        return "contract_gap_surface"
    if (
        "fail_closed_commerce" in risk_categories
        or "native_payment_verification_or_settlement_fail_closed" in risk_categories
    ):
        return "fail_closed_route"
    if set(capabilities) <= {"operator_observability", "public_metrics_read"}:
        return "observability_only_surface"
    return "ratified_live_route"


def _middleware_semantics_for(
    record_semantic: str,
) -> tuple[str, str, tuple[str, ...]]:
    if record_semantic not in APPROVED_RECORD_SEMANTICS:
        raise ValueError(f"Unknown record semantic: {record_semantic}")
    if record_semantic in NON_MIDDLEWARE_READY_RECORD_SEMANTICS:
        return (
            "not_middleware_ready",
            "classification_only",
            MIDDLEWARE_BLOCKERS_BY_RECORD_SEMANTIC[record_semantic],
        )
    return ("future_deny_only_candidate", "future_pre_body_deny_only", ())


def _base_authority_metadata(
    auth_boundary: str,
    authority_dependency: str,
) -> list[AuthorityMetadata]:
    if auth_boundary == "public":
        return [
            _authority_component(
                "no_authority_dependency",
                "public_route",
                "not_authority",
                "no_route_authority_dependency",
            )
        ]
    if auth_boundary == "optional_identity":
        return [
            _authority_component(
                "auth_gate",
                "optional_identity",
                "pre_handler_dependency",
                "optional_identity_filter",
            )
        ]
    if auth_boundary in {"current_user", "app_entry", "teacher_entry", "admin_entry"}:
        return [
            _authority_component(
                "auth_gate",
                auth_boundary,
                "pre_handler_dependency",
                "route_authority_gate",
            )
        ]
    if auth_boundary == "admin_ops":
        return [
            _authority_component(
                "auth_gate",
                "admin_ops_or_scoped_trace_operator",
                "pre_handler_dependency",
                "route_authority_gate",
            )
        ]
    if auth_boundary == "local_sandbox_acceptance":
        return [
            _authority_component(
                "auth_gate",
                "acceptance_identity_resolution_policy",
                "inside_handler_or_service",
                "route_authority_gate",
            )
        ]
    if auth_boundary == "webhook_signature":
        return [
            _authority_component(
                "signature_gate",
                "webhook_signature",
                "inside_handler_or_service",
                "route_authority_gate",
            )
        ]
    if auth_boundary == "signed_token":
        return [
            _authority_component(
                "signed_token_gate",
                "signed_token",
                "inside_handler_or_service",
                "route_authority_gate",
            )
        ]
    if auth_boundary == "local_operator_observability":
        return [
            _authority_component(
                "local_operator_gate",
                "local_client_origin_gate",
                "inside_handler_or_service",
                "route_authority_gate",
            )
        ]
    raise ValueError(f"Unknown auth boundary: {auth_boundary} ({authority_dependency})")


def _authority_metadata_for(
    *,
    auth_boundary: str,
    authority_dependency: str,
    capabilities: tuple[str, ...],
    risk_categories: tuple[str, ...],
    record_semantic: str,
) -> tuple[AuthorityMetadata, ...]:
    components = _base_authority_metadata(auth_boundary, authority_dependency)

    if "local_client_origin_gate" in authority_dependency:
        components.append(
            _authority_component(
                "config_gate",
                "mcp_feature_flag",
                "inside_handler_or_service",
                "route_authority_gate",
            )
        )
    if "ACCOUNT_DELETION_SELF_SERVICE_EXECUTOR_ENABLED" in authority_dependency:
        components.append(
            _authority_component(
                "config_gate",
                "ACCOUNT_DELETION_SELF_SERVICE_EXECUTOR_ENABLED",
                "inside_handler_or_service",
                "route_authority_gate",
            )
        )
    if "+ACCOUNT_DELETION_EXECUTOR_ENABLED" in authority_dependency or (
        authority_dependency.startswith("ACCOUNT_DELETION_EXECUTOR_ENABLED+")
    ):
        components.append(
            _authority_component(
                "config_gate",
                "ACCOUNT_DELETION_EXECUTOR_ENABLED",
                "inside_handler_or_service",
                "route_authority_gate",
            )
        )
    if "pilot_allowlist_gate" in authority_dependency:
        components.append(
            _authority_component(
                "config_gate",
                "account_deletion_self_service_pilot_allowlist",
                "inside_handler_or_service",
                "route_authority_gate",
            )
        )
    if "account_deletion_executor_status_evidence" in risk_categories:
        components.append(
            _authority_component(
                "config_status_evidence",
                "account_deletion_executor_status",
                "reported_status_only",
                "status_or_evidence_only",
            )
        )
    if "APPLE_IAP_ENABLED" in authority_dependency:
        components.append(
            _authority_component(
                "config_gate",
                "APPLE_IAP_ENABLED",
                "inside_handler_or_service",
                "route_authority_gate",
            )
        )
    if "GOOGLE_PLAY_BILLING_ENABLED" in authority_dependency:
        components.append(
            _authority_component(
                "config_gate",
                "GOOGLE_PLAY_BILLING_ENABLED",
                "inside_handler_or_service",
                "route_authority_gate",
            )
        )
    if "provider_mapping_required" in authority_dependency:
        components.append(
            _authority_component(
                "provider_evidence",
                "provider_mapping_required",
                "not_authority",
                "status_or_evidence_only",
            )
        )
    if "verification_or_settlement_not_implemented_fail_closed" in authority_dependency:
        components.append(
            _authority_component(
                "provider_evidence",
                "verification_or_settlement_not_implemented_fail_closed",
                "not_authority",
                "non_authoritative_marker",
            )
        )
    if "notification_device_contract_gap" in authority_dependency:
        components.append(
            _authority_component(
                "contract_gap_marker",
                "notification_device_contract_gap",
                "not_authority",
                "non_authoritative_marker",
            )
        )
    if "live_classroom_contract_runtime_drift" in authority_dependency:
        components.append(
            _authority_component(
                "contract_drift_marker",
                "live_classroom_contract_runtime_drift",
                "not_authority",
                "non_authoritative_marker",
            )
        )
    if (
        "operator_observability" in capabilities
        or record_semantic == "observability_only_surface"
    ):
        components.append(
            _authority_component(
                "observability_marker",
                "observability_metadata_only",
                "not_authority",
                "non_authoritative_marker",
            )
        )
    if record_semantic == "static_mounted_surface":
        components.append(
            _authority_component(
                "static_mount_surface",
                "StaticFiles",
                "not_authority",
                "non_authoritative_marker",
            )
        )

    return tuple(components)


def capability_route_key(method: str, route_template: str) -> RouteKey:
    return (method.strip().upper(), route_template.strip())


def capability_websocket_route_key(route_template: str) -> RouteKey:
    return capability_route_key(WEBSOCKET_ROUTE_METHOD, route_template)


def is_websocket_route_key(route_key: RouteKey) -> bool:
    method, _route_template = route_key
    return method.strip().upper() == WEBSOCKET_ROUTE_METHOD


def lookup_capability_route_classification(
    method: str,
    route_template: str,
) -> CapabilityRouteClassification | None:
    return CAPABILITY_ROUTE_REGISTRY.get(capability_route_key(method, route_template))


def lookup_websocket_capability_route_classification(
    route_template: str,
) -> CapabilityRouteClassification | None:
    return lookup_capability_route_classification(
        WEBSOCKET_ROUTE_METHOD,
        route_template,
    )


def iter_capability_route_classifications() -> (
    tuple[CapabilityRouteClassification, ...]
):
    return tuple(CAPABILITY_ROUTE_REGISTRY.values())


def iter_websocket_capability_route_classifications() -> (
    tuple[CapabilityRouteClassification, ...]
):
    # Empty until a WebSocket surface is built and classifies its own route.
    return tuple(
        record
        for record in CAPABILITY_ROUTE_REGISTRY.values()
        if is_websocket_route_key(record.route_key)
    )


def compare_route_inventory(
    route_keys: Iterable[RouteKey],
) -> dict[str, tuple[RouteKey, ...]]:
    mounted = {capability_route_key(method, path) for method, path in route_keys}
    registered = set(CAPABILITY_ROUTE_REGISTRY)
    return {
        "missing": tuple(sorted(mounted - registered)),
        "extra": tuple(sorted(registered - mounted)),
        "pending": tuple(
            sorted(
                key
                for key in mounted & registered
                if CAPABILITY_ROUTE_REGISTRY[key].classification_status
                == "blocked_pending_review"
            )
        ),
    }


def mutation_route_keys(route_keys: Iterable[RouteKey]) -> tuple[RouteKey, ...]:
    return tuple(
        sorted(
            capability_route_key(method, path)
            for method, path in route_keys
            if method.strip().upper() in MUTATION_METHODS
        )
    )


def _deny_categories(
    runtime_posture_decisions: tuple[tuple[str, str], ...],
) -> tuple[str, ...]:
    denials = {
        decision
        for _posture, decision in runtime_posture_decisions
        if decision.startswith("deny_")
    }
    return tuple(sorted(denials))


def _record(
    method: str,
    route_template: str,
    *,
    route_group: str,
    contract_owner: str,
    capabilities: tuple[str, ...],
    risk_categories: tuple[str, ...],
    auth_boundary: str,
    authority_dependency: str,
    runtime_posture_decisions: tuple[tuple[str, str], ...],
    pre_body_hard_deny: bool = True,
    response_filter_required: bool = False,
    record_semantic: str | None = None,
    authority_metadata: tuple[AuthorityMetadata, ...] | None = None,
    middleware_consumption_status: str | None = None,
    enforcement_scope: str | None = None,
    enforcement_blockers: tuple[str, ...] | None = None,
    static_surface_method_semantics: tuple[str, ...] = (),
    classification_status: str = "classified",
    pending_reason: str | None = None,
) -> CapabilityRouteClassification:
    resolved_record_semantic = record_semantic or _record_semantic_for(
        capabilities=capabilities,
        risk_categories=risk_categories,
    )
    (
        default_middleware_status,
        default_enforcement_scope,
        default_enforcement_blockers,
    ) = _middleware_semantics_for(resolved_record_semantic)
    resolved_middleware_status = (
        middleware_consumption_status or default_middleware_status
    )
    resolved_enforcement_scope = enforcement_scope or default_enforcement_scope
    resolved_enforcement_blockers = (
        enforcement_blockers
        if enforcement_blockers is not None
        else default_enforcement_blockers
    )
    resolved_authority_metadata = authority_metadata or _authority_metadata_for(
        auth_boundary=auth_boundary,
        authority_dependency=authority_dependency,
        capabilities=capabilities,
        risk_categories=risk_categories,
        record_semantic=resolved_record_semantic,
    )
    if resolved_middleware_status not in APPROVED_MIDDLEWARE_CONSUMPTION_STATUSES:
        raise ValueError(
            f"Unknown middleware consumption status: {resolved_middleware_status}"
        )
    if resolved_enforcement_scope not in APPROVED_ENFORCEMENT_SCOPES:
        raise ValueError(f"Unknown enforcement scope: {resolved_enforcement_scope}")
    return CapabilityRouteClassification(
        method=method.strip().upper(),
        route_template=route_template.strip(),
        route_group=route_group,
        contract_owner=contract_owner,
        capabilities=capabilities,
        risk_categories=risk_categories,
        deny_categories=_deny_categories(runtime_posture_decisions),
        auth_boundary=auth_boundary,
        authority_dependency=authority_dependency,
        authority_metadata=resolved_authority_metadata,
        record_semantic=resolved_record_semantic,
        middleware_consumption_status=resolved_middleware_status,
        enforcement_scope=resolved_enforcement_scope,
        enforcement_blockers=resolved_enforcement_blockers,
        static_surface_method_semantics=static_surface_method_semantics,
        pre_body_hard_deny=pre_body_hard_deny,
        response_filter_required=response_filter_required,
        runtime_posture_decisions=runtime_posture_decisions,
        classification_status=classification_status,
        pending_reason=pending_reason,
    )


def _records(
    route_keys: Iterable[RouteKey],
    *,
    route_group: str,
    contract_owner: str,
    capabilities: tuple[str, ...],
    risk_categories: tuple[str, ...],
    auth_boundary: str,
    authority_dependency: str,
    runtime_posture_decisions: tuple[tuple[str, str], ...],
    pre_body_hard_deny: bool = True,
    response_filter_required: bool = False,
    record_semantic: str | None = None,
) -> tuple[CapabilityRouteClassification, ...]:
    return tuple(
        _record(
            method,
            path,
            route_group=route_group,
            contract_owner=contract_owner,
            capabilities=capabilities,
            risk_categories=risk_categories,
            auth_boundary=auth_boundary,
            authority_dependency=authority_dependency,
            runtime_posture_decisions=runtime_posture_decisions,
            pre_body_hard_deny=pre_body_hard_deny,
            response_filter_required=response_filter_required,
            record_semantic=record_semantic,
        )
        for method, path in route_keys
    )


STATIC_MOUNT_SURFACE_REGISTRY: Mapping[RouteKey, CapabilityRouteClassification] = (
    MappingProxyType(
        {
            capability_route_key("GET", "/assets/{path:path}"): _record(
                "GET",
                "/assets/{path:path}",
                route_group="public_static_asset_delivery",
                contract_owner="contracts/README.md",
                capabilities=("public_static_asset_delivery",),
                risk_categories=(
                    "public_static_asset_delivery",
                    "public_read",
                    "upload_or_media_read",
                ),
                auth_boundary="public",
                authority_dependency=(
                    "StaticFiles(directory=ASSETS_ROOT)+runtime_UPLOADS_ROOT_present"
                ),
                runtime_posture_decisions=PUBLIC_READ_POSTURE,
                record_semantic="static_mounted_surface",
                static_surface_method_semantics=STATIC_ASSET_METHOD_SEMANTICS,
                pre_body_hard_deny=False,
                response_filter_required=True,
            )
        }
    )
)


def lookup_static_mount_surface_classification(
    method: str,
    route_template: str,
) -> CapabilityRouteClassification | None:
    return STATIC_MOUNT_SURFACE_REGISTRY.get(
        capability_route_key(method, route_template)
    )


def iter_static_mount_surface_classifications() -> (
    tuple[CapabilityRouteClassification, ...]
):
    return tuple(STATIC_MOUNT_SURFACE_REGISTRY.values())


_ALL_RECORDS: tuple[CapabilityRouteClassification, ...] = (
    *_records(
        [
            ("GET", "/healthz"),
            ("GET", "/readyz"),
        ],
        route_group="diagnostic",
        contract_owner="contracts/README.md",
        capabilities=("operator_observability",),
        risk_categories=("public_read", "webhook_or_system"),
        auth_boundary="public",
        authority_dependency="none",
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
    ),
    *_records(
        [
            ("GET", "/metrics"),
        ],
        route_group="diagnostic_metrics",
        contract_owner="contracts/README.md",
        capabilities=("public_metrics_read", "operator_observability"),
        risk_categories=(
            "public_metrics_exposure",
            "operator_or_mcp_observability",
            "public_read",
        ),
        auth_boundary="public",
        authority_dependency="none",
        runtime_posture_decisions=MCP_POSTURE,
    ),
    *_records(
        [
            ("GET", "/flow/{flow_id}/apple-jws-trust"),
            ("GET", "/flow/{flow_id}/explain"),
            ("GET", "/flow/{flow_id}/preflight"),
            ("GET", "/flow/{flow_id}/report"),
            ("POST", "/flow/{flow_id}/preflight-simulate"),
        ],
        route_group="app_review_diagnostics",
        contract_owner="contracts/README.md",
        capabilities=("operator_observability",),
        risk_categories=("operator_or_mcp_observability", "public_read"),
        auth_boundary="public",
        authority_dependency="none",
        runtime_posture_decisions=MCP_POSTURE,
        pre_body_hard_deny=False,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/mcp/dev-operator"),
            ("POST", "/mcp/dev-operator"),
            ("GET", "/mcp/domain-observability"),
            ("POST", "/mcp/domain-observability"),
            ("GET", "/mcp/logs"),
            ("POST", "/mcp/logs"),
            ("GET", "/mcp/media-control-plane"),
            ("POST", "/mcp/media-control-plane"),
            ("GET", "/mcp/netlify-observability"),
            ("POST", "/mcp/netlify-observability"),
            ("GET", "/mcp/stripe-observability"),
            ("POST", "/mcp/stripe-observability"),
            ("GET", "/mcp/supabase-observability"),
            ("POST", "/mcp/supabase-observability"),
            ("GET", "/mcp/verification"),
            ("POST", "/mcp/verification"),
        ],
        route_group="mcp_observability",
        contract_owner="contracts/README.md",
        capabilities=("operator_observability",),
        risk_categories=("operator_or_mcp_observability",),
        auth_boundary="local_operator_observability",
        authority_dependency="feature_flag+local_client_origin_gate",
        runtime_posture_decisions=MCP_POSTURE,
    ),
    *_records(
        [
            ("POST", "/auth/register"),
            ("POST", "/auth/login"),
        ],
        route_group="auth_session_create",
        contract_owner="contracts/README.md",
        capabilities=("auth_session_create",),
        risk_categories=("auth_session_or_email",),
        auth_boundary="public",
        authority_dependency="auth_route_handler",
        runtime_posture_decisions=AUTH_BASELINE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/auth/refresh"),
        ],
        route_group="auth_session_refresh",
        contract_owner="contracts/README.md",
        capabilities=("auth_session_refresh",),
        risk_categories=("auth_session_or_email",),
        auth_boundary="public",
        authority_dependency="auth_route_handler",
        runtime_posture_decisions=AUTH_BASELINE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/auth/forgot-password"),
            ("POST", "/auth/reset-password"),
        ],
        route_group="auth_password_recovery",
        contract_owner="contracts/README.md",
        capabilities=("auth_password_recovery",),
        risk_categories=("auth_session_or_email",),
        auth_boundary="public",
        authority_dependency="auth_route_handler",
        runtime_posture_decisions=AUTH_BASELINE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/auth/send-verification"),
        ],
        route_group="auth_email_verification",
        contract_owner="contracts/README.md",
        capabilities=("auth_email_verification",),
        risk_categories=("auth_session_or_email",),
        auth_boundary="public",
        authority_dependency="auth_route_handler",
        runtime_posture_decisions=AUTH_BASELINE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/auth/invitations/activate"),
        ],
        route_group="invitation_activation",
        contract_owner="contracts/README.md",
        capabilities=(
            "auth_invitation_activation",
            "invitation_entitlement_redemption",
        ),
        risk_categories=(
            "auth_session_or_email",
            "invitation_entitlement_redemption",
            "invitation_or_referral_mutation",
        ),
        auth_boundary="optional_identity",
        authority_dependency="get_optional_invitation_user+invitation_service.redeem_invitation",
        runtime_posture_decisions=AUTH_BASELINE_POSTURE,
    ),
    *_records(
        [("GET", "/auth/invitations/pending")],
        route_group="invitation_discovery_pre_entry",
        contract_owner="contracts/README.md",
        capabilities=("onboarding_projection_read",),
        risk_categories=("auth_read_filtered",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser+invitation_activation_service.list_pending",
        runtime_posture_decisions=AUTH_READ_POSTURE,
    ),
    *_records(
        [("POST", "/auth/invitations/{invitation_id}/accept")],
        route_group="invitation_acceptance_pre_entry",
        contract_owner="contracts/README.md",
        capabilities=("auth_invitation_activation", "invitation_entitlement_redemption"),
        risk_categories=(
            "auth_session_or_email",
            "invitation_entitlement_redemption",
            "invitation_or_referral_mutation",
        ),
        auth_boundary="current_user",
        authority_dependency="CurrentUser+invitation_activation_service.accept_pending",
        runtime_posture_decisions=AUTH_BASELINE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/auth/onboarding/complete"),
            ("POST", "/auth/onboarding/create-profile"),
        ],
        route_group="onboarding_profile_completion",
        contract_owner="contracts/README.md",
        capabilities=("profile_or_onboarding_write",),
        risk_categories=("write_capable", "profile_or_onboarding_write"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/auth/onboarding/welcome-page"),
        ],
        route_group="onboarding_welcome_projection",
        contract_owner="contracts/README.md",
        capabilities=("onboarding_projection_read",),
        risk_categories=("auth_read_filtered",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("GET", "/auth/onboarding/profile-notice")],
        route_group="onboarding_profile_notice_read",
        contract_owner="contracts/README.md",
        capabilities=("onboarding_projection_read",),
        risk_categories=("auth_read_filtered",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("POST", "/auth/onboarding/diagnostics")],
        route_group="onboarding_diagnostics_ingest",
        contract_owner="contracts/README.md",
        capabilities=("onboarding_diagnostics_ingest",),
        risk_categories=("client_reported_observability_ingest",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser+ONB-RECOVERY-20261011",
        runtime_posture_decisions=AUTH_BASELINE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/auth/verify-email"),
        ],
        route_group="email_verification_pre_entry",
        contract_owner="contracts/README.md",
        capabilities=("auth_email_verification",),
        risk_categories=("auth_session_or_email",),
        auth_boundary="public",
        authority_dependency="email_verification_token",
        runtime_posture_decisions=AUTH_BASELINE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/profiles/me"),
        ],
        route_group="auth_profile_read",
        contract_owner="contracts/README.md",
        capabilities=("auth_profile_read",),
        risk_categories=("auth_read_filtered",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/entry-state"),
        ],
        route_group="entry_state_projection",
        contract_owner="contracts/README.md",
        capabilities=("entry_state_projection", "app_entry_read"),
        risk_categories=("entry_state_projection", "app_entry_read"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("PATCH", "/profiles/me"),
        ],
        route_group="profile_write",
        contract_owner="contracts/README.md",
        capabilities=("profile_or_onboarding_write",),
        risk_categories=("write_capable", "profile_or_onboarding_write"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [("POST", "/membership-tier-election")],
        route_group="membership_tier_election",
        contract_owner="contracts/README.md",
        capabilities=("profile_or_onboarding_write",),
        risk_categories=("write_capable", "profile_or_onboarding_write"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/landing/intro-courses"),
            ("GET", "/landing/popular-courses"),
            ("GET", "/landing/teachers"),
            ("GET", "/courses"),
            ("GET", "/courses/"),
            ("GET", "/courses/{course_id}/public"),
            ("GET", "/courses/{slug}/pricing"),
            ("GET", "/api/courses/{slug}/pricing"),
            ("GET", "/api/course-bundles/{bundle_id}"),
            ("GET", "/api/discovery/feed"),
            ("GET", "/api/discovery/course-catalog/featured-packages"),
            ("GET", "/api/special-offers/{special_offer_id}/package-preview"),
        ],
        route_group="public_discovery",
        contract_owner="contracts/README.md",
        capabilities=("public_discovery_read",),
        risk_categories=("public_read",),
        auth_boundary="public",
        authority_dependency="none",
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
    ),
    *_records(
        [
            ("GET", "/invitations/{token}/entry"),
        ],
        route_group="invitation_entry_projection",
        contract_owner="contracts/README.md",
        capabilities=("public_discovery_read",),
        risk_categories=("auth_read_filtered",),
        auth_boundary="optional_identity",
        authority_dependency="get_optional_invitation_user+invitation_activation_service.read_entry",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        pre_body_hard_deny=False,
    ),
    *_records(
        [
            ("GET", "/api/social-previews/offers/{special_offer_id}"),
        ],
        route_group="special_offer_social_preview",
        contract_owner="contracts/README.md",
        capabilities=("public_discovery_read",),
        risk_categories=("public_read",),
        auth_boundary="public",
        authority_dependency="special_offer_social_preview_service",
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/api/teacher-identities/{teacher_id}"),
        ],
        route_group="public_teacher_identity_read",
        contract_owner="contracts/README.md",
        capabilities=("public_discovery_read",),
        risk_categories=("public_read",),
        auth_boundary="public",
        authority_dependency="teacher_identity_service_public_projection",
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/api/acquisition-intents"),
        ],
        route_group="acquisition_intent",
        contract_owner="contracts/README.md",
        capabilities=("acquisition_intent_mutation",),
        risk_categories=("acquisition_intent", "write_capable"),
        auth_boundary="optional_identity",
        authority_dependency="OptionalCurrentUser+acquisition_intent_service",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/acquisition-intents/{acquisition_intent_id}/bind"),
            ("GET", "/api/acquisition-intents/next"),
        ],
        route_group="acquisition_continuation",
        contract_owner="contracts/README.md",
        capabilities=(
            "acquisition_intent_mutation",
            "acquisition_continuation_resolution",
        ),
        risk_categories=("acquisition_intent", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser+acquisition_intent_service",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/app/render-inputs"),
        ],
        route_group="app_render_inputs",
        contract_owner="contracts/README.md",
        capabilities=("render_inputs_read", "public_discovery_read"),
        risk_categories=("public_read", "render_input_projection"),
        auth_boundary="public",
        authority_dependency="none",
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
    ),
    *_records(
        [
            ("GET", "/courses/by-slug/{slug}"),
            ("GET", "/courses/{course_id_or_slug}/entry-view"),
            ("GET", "/courses/{course_id}"),
            ("GET", "/api/special-offers/{special_offer_id}/package-view"),
        ],
        route_group="public_course_optional_identity",
        contract_owner="contracts/README.md",
        capabilities=("public_discovery_read",),
        risk_categories=("public_read", "auth_read_filtered"),
        auth_boundary="optional_identity",
        authority_dependency="OptionalCurrentUser",
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/courses/lessons/{lesson_id}"),
            ("GET", "/courses/me"),
            ("GET", "/courses/{course_id}/access"),
            ("GET", "/courses/{course_id}/enrollment"),
        ],
        route_group="protected_course_read",
        contract_owner="contracts/README.md",
        capabilities=("app_entry_read", "protected_course_read"),
        risk_categories=("app_entry_read", "protected_content_read"),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/courses/intro-selection"),
        ],
        route_group="intro_course_selection_read",
        contract_owner="contracts/README.md",
        capabilities=("intro_course_selection_read", "app_entry_read"),
        risk_categories=("intro_course_selection", "app_entry_read"),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/home/audio"),
        ],
        route_group="home_audio_runtime",
        contract_owner="contracts/README.md",
        capabilities=(
            "home_audio_runtime_read",
            "app_entry_read",
            "protected_course_read",
        ),
        risk_categories=(
            "home_runtime_projection",
            "app_entry_read",
            "protected_content_read",
        ),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/home/entry-view"),
        ],
        route_group="home_entry_view",
        contract_owner="contracts/README.md",
        capabilities=(
            "home_entry_projection_read",
            "home_gathering_projection_read",
            "celestial_gathering_timeline_read",
            "app_entry_read",
        ),
        risk_categories=(
            "home_runtime_projection",
            "home_gathering_projection_runtime",
            "celestial_gathering_timeline_runtime",
            "app_entry_read",
            "protected_content_read",
        ),
        auth_boundary="app_entry",
        authority_dependency=(
            "AppEntryUser+backend_home_read_composition+"
            "backend_gathering_authority+backend_audience_resolution_authority+"
            "eligible_classroom_projection_read_composition+"
            "home_gathering_projection_read_composition+"
            "celestial_gathering_timeline_read_composition"
        ),
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/classrooms/{classroom_id}/entry-view"),
        ],
        route_group="classroom_contract_drift_entry_view",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_contract_drift_surface",
            "classroom_read_projection",
            "learner_classroom_gathering_projection_read",
            "shared_gathering_broadcast_projection_read",
            "gathering_recording_lineage_projection_read",
            "app_entry_read",
        ),
        risk_categories=(
            "contract_drift_provisional_runtime",
            "classroom_runtime",
            "shared_gathering_broadcast_runtime",
            "recording_lineage_runtime",
            "recording_artifact_runtime",
            "app_entry_read",
            "protected_content_read",
        ),
        auth_boundary="app_entry",
        authority_dependency=(
            "AppEntryUser+classroom_access_authority+"
            "backend_gathering_authority+backend_audience_resolution_authority+"
            "eligible_classroom_projection_read_composition+"
            "learner_classroom_gathering_projection_read_composition+"
            "shared_gathering_broadcast_read_composition+"
            "classroom_live_broadcast_authority+"
            "gathering_recording_lineage_read_composition+"
            "recording_artifact_read_composition+"
            "live_classroom_contract_runtime_drift"
        ),
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/classrooms/{classroom_id}/access"),
        ],
        route_group="classroom_access_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_read_projection",
            "app_entry_read",
        ),
        risk_categories=(
            "classroom_runtime",
            "app_entry_read",
            "protected_content_read",
        ),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser+classroom_access_authority",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/classrooms/{classroom_id}/teacher-board"),
        ],
        route_group="classroom_teacher_board_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_read_projection",
            "app_entry_read",
        ),
        risk_categories=(
            "classroom_runtime",
            "app_entry_read",
            "protected_content_read",
        ),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser+classroom_access_authority+classroom_teacher_board_authority",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/classrooms/{classroom_id}/next-gathering"),
        ],
        route_group="classroom_next_gathering_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_read_projection",
            "learner_classroom_gathering_projection_read",
            "app_entry_read",
        ),
        risk_categories=(
            "classroom_runtime",
            "app_entry_read",
            "protected_content_read",
        ),
        auth_boundary="app_entry",
        authority_dependency=(
            "AppEntryUser+classroom_access_authority+backend_gathering_authority+"
            "backend_audience_resolution_authority+"
            "eligible_classroom_projection_read_composition+"
            "learner_classroom_gathering_projection_read_composition"
        ),
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/classrooms/{classroom_id}/live-state"),
        ],
        route_group="classroom_live_projection_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_read_projection",
            "shared_gathering_broadcast_projection_read",
            "app_entry_read",
        ),
        risk_categories=(
            "classroom_runtime",
            "shared_gathering_broadcast_runtime",
            "app_entry_read",
            "protected_content_read",
        ),
        auth_boundary="app_entry",
        authority_dependency=(
            "AppEntryUser+classroom_access_authority+backend_gathering_authority+"
            "backend_audience_resolution_authority+"
            "eligible_classroom_projection_read_composition+"
            "shared_gathering_broadcast_read_composition+"
            "classroom_live_broadcast_authority"
        ),
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/classrooms/live-invitations/{gathering_id}/socket-ticket"),
            ("POST", "/classrooms/live-invitations/{gathering_id}/join-funnel"),
        ],
        route_group="registered_lesson_live_transport",
        contract_owner="backend/app/routes/classrooms.py",
        capabilities=("classroom_live_conversation_socket_connection",),
        risk_categories=("classroom_runtime", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser+resolved_lesson_invitation",
        runtime_posture_decisions=LIVE_CLASSROOM_REDESIGN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/classrooms/live-invitations/{gathering_id}/token"),
        ],
        route_group="registered_lesson_token_issuance",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_provider_token_issuance",
        ),
        risk_categories=(
            "classroom_runtime",
            "provider_disabled_or_config_gated",
            "protected_content_read",
            "write_capable",
        ),
        auth_boundary="current_user",
        authority_dependency=(
            "CurrentUser+resolved_lesson_invitation+"
            "classroom_live_broadcast_authority+provider_mapping_required+"
            "provider_token_authority+provider_configuration"
        ),
        runtime_posture_decisions=CLASSROOM_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/classrooms/live-invitations/mine"),
            ("GET", "/classrooms/live-invitations/{gathering_id}/entry-view"),
            ("GET", "/classrooms/live-invitations/{gathering_id}/live-state"),
        ],
        route_group="registered_lesson_invitations",
        contract_owner="backend/app/routes/classrooms.py",
        capabilities=("classroom_read_projection",),
        risk_categories=("protected_content_read",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser+resolved_lesson_invitation",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/classrooms/{classroom_id}/live/token"),
        ],
        route_group="classroom_provider_token_issuance",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_provider_token_issuance",
            "app_entry_read",
        ),
        risk_categories=(
            "classroom_runtime",
            "provider_disabled_or_config_gated",
            "protected_content_read",
            "write_capable",
        ),
        auth_boundary="app_entry",
        authority_dependency=(
            "AppEntryUser+classroom_access_authority+"
            "classroom_live_broadcast_authority+provider_mapping_required+"
            "provider_token_authority+provider_configuration"
        ),
        runtime_posture_decisions=CLASSROOM_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/classrooms/{classroom_id}/live/join-funnel"),
        ],
        route_group="classroom_live_join_funnel_ingest",
        contract_owner="contracts/README.md",
        capabilities=("classroom_live_join_funnel_ingest",),
        risk_categories=(
            "classroom_runtime",
            "client_reported_observability_ingest",
        ),
        auth_boundary="app_entry",
        authority_dependency=("AppEntryUser+join_funnel_observability_authority:" "D-JOIN-FUNNEL-SINK-2026-07-31-v1"),
        runtime_posture_decisions=CLASSROOM_POSTURE,
        response_filter_required=False,
    ),
    *_records(
        [
            ("POST", "/classrooms/provider/livekit/webhook"),
        ],
        route_group="classroom_provider_webhook_ingestion",
        contract_owner="contracts/README.md",
        capabilities=("classroom_provider_webhook_ingestion",),
        risk_categories=(
            "classroom_runtime",
            "provider_disabled_or_config_gated",
            "webhook_or_system",
        ),
        auth_boundary="webhook_signature",
        authority_dependency=(
            "livekit_authorization_signature+provider_webhook_authority+"
            "provider_evidence_substrate+provider_idempotency_authority"
        ),
        runtime_posture_decisions=WEBHOOK_POSTURE,
        response_filter_required=False,
    ),
    *_records(
        [
            ("GET", "/classrooms/{classroom_id}/course-material"),
        ],
        route_group="classroom_course_material_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_read_projection",
            "app_entry_read",
        ),
        risk_categories=(
            "classroom_runtime",
            "app_entry_read",
            "protected_content_read",
        ),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser+classroom_access_authority+classroom_course_material_authority",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            (
                "GET",
                "/classrooms/{classroom_id}/course-material/{material_id}/download",
            ),
        ],
        route_group="classroom_course_material_download",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_read_projection",
            "app_entry_read",
            "media_delivery_signed",
        ),
        risk_categories=(
            "classroom_runtime",
            "app_entry_read",
            "protected_content_read",
            "media_delivery",
        ),
        auth_boundary="app_entry",
        authority_dependency=(
            "AppEntryUser+classroom_access_authority+classroom_course_material_authority+backend_storage_signing"
        ),
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/classrooms/{classroom_id}/replay"),
        ],
        route_group="classroom_replay_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_read_projection",
            "app_entry_read",
        ),
        risk_categories=(
            "classroom_runtime",
            "app_entry_read",
            "protected_content_read",
        ),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser+classroom_access_authority+backend_gathering_replay_authority",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/classrooms/{classroom_id}/replay/{replay_id}/media"),
        ],
        route_group="classroom_replay_media_delivery",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_read_projection",
            "app_entry_read",
            "app_entry_protected_byte_delivery",
        ),
        risk_categories=(
            "classroom_runtime",
            "app_entry_read",
            "protected_content_read",
            "media_delivery",
        ),
        auth_boundary="app_entry",
        authority_dependency=(
            "AppEntryUser+classroom_access_authority" "+backend_gathering_replay_authority+canonical_media_authority"
        ),
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/classrooms/{classroom_id}/conversation"),
        ],
        route_group="classroom_conversation_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_read_projection",
            "app_entry_read",
        ),
        risk_categories=(
            "classroom_runtime",
            "app_entry_read",
            "protected_content_read",
        ),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser+classroom_access_authority+classroom_conversation_authority",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/classrooms/{classroom_id}/conversation/messages"),
            ("POST", "/classrooms/{classroom_id}/conversation/read-state"),
            (
                "POST",
                "/classrooms/{classroom_id}/conversation/messages/{message_id}/delete",
            ),
        ],
        route_group="classroom_conversation_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_conversation_mutation",
            "app_entry_read",
        ),
        risk_categories=(
            "classroom_runtime",
            "write_capable",
            "protected_content_read",
        ),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser+classroom_access_authority+classroom_conversation_authority",
        runtime_posture_decisions=CLASSROOM_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            (WEBSOCKET_ROUTE_METHOD, "/classrooms/{classroom_id}/live/conversation"),
        ],
        route_group="classroom_live_conversation_socket",
        contract_owner=("contracts/README.md"),
        capabilities=(
            "classroom_live_conversation_socket_connection",
            "app_entry_read",
        ),
        risk_categories=(
            "classroom_runtime",
            "persistent_connection_runtime",
            "write_capable",
            "app_entry_read",
        ),
        auth_boundary="current_user",
        authority_dependency=(
            "CurrentUser+(AppEntryUser+classroom_access_authority|resolved_lesson_invitation)+"
            "backend_audience_resolution_authority+"
            "shared_gathering_broadcast_read_composition+"
            "classroom_live_broadcast_authority+"
            "gathering_conversation_authority"
        ),
        # The live-classroom redesign is behind the beta cohort. The websocket
        # -aware ASGI layer refuses the handshake for the external beta segment
        # with a pre-accept `websocket.close`, which is what "off for users"
        # means for a socket — and refusing the handshake refuses the write with
        # it, because there is no socket left to write over.
        runtime_posture_decisions=LIVE_CLASSROOM_REDESIGN_POSTURE,
        # There is no response body to filter: an accepted message reaches this
        # socket through the fan-out's own frame, and intake answers nothing.
        response_filter_required=False,
    ),
    *_records(
        [
            ("POST", "/classrooms/{classroom_id}/live/socket-ticket"),
        ],
        route_group="classroom_live_conversation_socket_ticket",
        contract_owner=("contracts/README.md"),
        capabilities=(
            "classroom_live_conversation_socket_connection",
            "app_entry_read",
        ),
        risk_categories=(
            "classroom_runtime",
            "write_capable",
            "app_entry_read",
        ),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=LIVE_CLASSROOM_REDESIGN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/courses/lessons/{lesson_id}/complete"),
        ],
        route_group="lesson_completion",
        contract_owner="contracts/README.md",
        capabilities=("lesson_completion_mutation",),
        risk_categories=("write_capable", "protected_content_read"),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/courses/{course_id}/enroll"),
        ],
        route_group="course_enrollment",
        contract_owner="contracts/README.md",
        capabilities=("course_enrollment_mutation",),
        risk_categories=("write_capable", "course_enrollment_mutation"),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/referrals/redeem"),
        ],
        route_group="referral_redeem",
        contract_owner="contracts/README.md",
        capabilities=("referral_membership_redemption",),
        risk_categories=(
            "write_capable",
            "referral_membership_redemption",
            "invitation_or_referral_mutation",
        ),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/invitations/redeem"),
        ],
        route_group="legacy_invitation_redeem",
        contract_owner="contracts/README.md",
        capabilities=("legacy_fail_closed",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=LEGACY_SURFACE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/billing/create-subscription"),
            ("POST", "/api/billing/reactivate-membership"),
            ("POST", "/api/checkout/create"),
            ("POST", "/api/course-bundles/{bundle_id}/checkout-session"),
        ],
        route_group="commerce_purchase",
        contract_owner="contracts/README.md",
        capabilities=("commerce_purchase_initiation", "commerce_billing_lifecycle"),
        risk_categories=("purchase_or_billing", "billing_lifecycle", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=PURCHASE_POSTURE,
    ),
    *_records(
        [("GET", "/api/gift-cards/availability"), ("GET", "/api/gift-cards/campaign"), ("GET", "/api/gift-cards/packages")],
        route_group="gift_card_availability",
        contract_owner="contracts/README.md",
        capabilities=("public_discovery_read",),
        risk_categories=("public_read",),
        auth_boundary="public",
        authority_dependency="none",
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
    ),
    *_records(
        [("POST", "/api/gift-cards/checkout")],
        route_group="gift_card_purchase",
        contract_owner="contracts/README.md",
        capabilities=("commerce_purchase_initiation",),
        risk_categories=("purchase_or_billing", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=PURCHASE_POSTURE,
    ),
    *_records(
        [("GET", "/api/gift-cards/orders"), ("GET", "/api/gift-cards/orders/{order_id}")],
        route_group="gift_card_receipts",
        contract_owner="contracts/README.md",
        capabilities=("commerce_checkout_recovery",),
        risk_categories=("purchase_or_billing", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=PURCHASE_POSTURE,
    ),
    *_records(
        [("POST", "/api/gift-cards/orders/{order_id}/cards/{number}/email")],
        route_group="gift_card_delivery",
        contract_owner="contracts/README.md",
        capabilities=("commerce_checkout_recovery",), risk_categories=("purchase_or_billing", "write_capable"),
        auth_boundary="current_user", authority_dependency="CurrentUser+gift_card_mail.request_delivery",
        runtime_posture_decisions=PURCHASE_POSTURE,
    ),
    *_records(
        [("POST", "/api/gift-cards/redeem")],
        route_group="gift_card_redeem",
        contract_owner="contracts/README.md",
        capabilities=("course_enrollment_mutation",),
        risk_categories=("write_capable", "course_enrollment_mutation"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/api/checkout/result"),
            ("GET", "/api/billing/onboarding-checkout-state"),
            ("GET", "/api/billing/membership-offers"),
            ("POST", "/api/billing/resolve-checkout-session"),
        ],
        route_group="commerce_checkout_recovery",
        contract_owner="contracts/README.md",
        capabilities=("commerce_checkout_recovery", "commerce_billing_lifecycle"),
        risk_categories=("purchase_or_billing", "billing_lifecycle", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=PURCHASE_POSTURE,
    ),
    *_records(
        [("POST", "/api/marketing/attribution-visit")],
        route_group="marketing_attribution",
        contract_owner="contracts/README.md",
        capabilities=("marketing_attribution",),
        risk_categories=("marketing_measurement_signal", "write_capable"),
        auth_boundary="public",
        authority_dependency="none",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [("DELETE", "/api/marketing/attribution")],
        route_group="marketing_attribution",
        contract_owner="contracts/README.md",
        capabilities=("marketing_attribution",),
        risk_categories=("marketing_measurement_signal", "write_capable"),
        auth_boundary="optional_identity",
        authority_dependency="OptionalCurrentUser",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [("POST", "/api/marketing/attribution-registration")],
        route_group="marketing_attribution",
        contract_owner="contracts/README.md",
        capabilities=("marketing_attribution",),
        risk_categories=("marketing_measurement_signal", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [("GET", "/admin/marketing/attribution-summary")],
        route_group="marketing_attribution",
        contract_owner="contracts/README.md",
        capabilities=("marketing_attribution", "operator_observability"),
        risk_categories=("operator_or_mcp_observability", "privileged_admin"),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser",
        runtime_posture_decisions=ADMIN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/api/marketing/conversion-signal"),
            ("DELETE", "/api/marketing/conversion-signal"),
        ],
        route_group="marketing_conversion_signal",
        contract_owner=(
            "contracts/README.md"
            "MPIF_conversions_api_privacy_disclosure_ratification.md"
        ),
        capabilities=("marketing_conversion_signal",),
        risk_categories=("marketing_measurement_signal", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/marketing/consent-decision"),
        ],
        route_group="marketing_consent_ledger",
        contract_owner=(
            "contracts/README.md"
        ),
        capabilities=("marketing_consent_ledger",),
        risk_categories=("write_capable",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/admin/marketing/consent-ledger-summary"),
        ],
        route_group="marketing_consent_ledger",
        contract_owner=(
            "contracts/README.md"
        ),
        capabilities=("marketing_consent_ledger", "operator_observability"),
        # The read stays local and requires neither the marketing signal nor write access.
        risk_categories=("operator_or_mcp_observability", "privileged_admin"),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser",
        runtime_posture_decisions=ADMIN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/api/billing/cancel-subscription-intent"),
            ("POST", "/api/billing/portal-session"),
        ],
        route_group="commerce_billing_lifecycle",
        contract_owner="contracts/README.md",
        capabilities=("commerce_billing_lifecycle",),
        risk_categories=("purchase_or_billing", "billing_lifecycle", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=PURCHASE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/billing/apple/cancel-subscription-intent"),
            ("POST", "/api/billing/google/cancel-subscription-intent"),
        ],
        route_group="commerce_provider_cancel_guidance",
        contract_owner="contracts/README.md",
        capabilities=(
            "commerce_provider_cancel_guidance",
            "commerce_billing_lifecycle",
        ),
        risk_categories=("purchase_or_billing", "billing_lifecycle", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=PURCHASE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/special-offers/{special_offer_id}/checkout-session"),
        ],
        route_group="commerce_special_offer_direct_checkout_retired",
        contract_owner="contracts/README.md",
        capabilities=("commerce_fail_closed_checkout",),
        risk_categories=("fail_closed_commerce",),
        auth_boundary="public",
        authority_dependency="DIRECT_CHECKOUT_RETIRED",
        runtime_posture_decisions=FAIL_CLOSED_COMMERCE_POSTURE,
        pre_body_hard_deny=False,
    ),
    *_records(
        [
            (
                "POST",
                "/api/special-offers/{special_offer_id}/acquisition-checkout-session",
            ),
        ],
        route_group="commerce_special_offer_checkout_session",
        contract_owner="contracts/README.md",
        capabilities=("commerce_purchase_initiation",),
        risk_categories=("purchase_or_billing", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=PURCHASE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/special-offers/orders/{order_id}/result"),
        ],
        route_group="commerce_special_offer_result",
        contract_owner="contracts/README.md",
        capabilities=("commerce_checkout_recovery",),
        risk_categories=("purchase_or_billing",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=AUTH_BASELINE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/special-offers/orders/{order_id}/recheck"),
        ],
        route_group="commerce_special_offer_recheck",
        contract_owner="contracts/README.md",
        capabilities=("commerce_checkout_recovery",),
        risk_categories=("purchase_or_billing", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=PURCHASE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/native-payments/prepare"),
        ],
        route_group="native_payment_prepare",
        contract_owner="contracts/README.md",
        capabilities=("native_payment_prepare", "native_payment_provider_gated"),
        risk_categories=(
            "native_payment",
            "provider_disabled_or_config_gated",
            "purchase_or_billing",
            "write_capable",
        ),
        auth_boundary="current_user",
        authority_dependency="CurrentUser+APPLE_IAP_ENABLED/GOOGLE_PLAY_BILLING_ENABLED",
        runtime_posture_decisions=NATIVE_PAYMENT_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/native-payments/apple/verify"),
            ("POST", "/api/native-payments/google/verify"),
        ],
        route_group="native_payment_verify",
        contract_owner="contracts/README.md",
        capabilities=("native_payment_verify", "native_payment_provider_gated"),
        risk_categories=(
            "native_payment",
            "provider_disabled_or_config_gated",
            "native_payment_verification_or_settlement_fail_closed",
            "purchase_or_billing",
            "write_capable",
        ),
        auth_boundary="current_user",
        authority_dependency=(
            "CurrentUser+APPLE_IAP_ENABLED/GOOGLE_PLAY_BILLING_ENABLED+"
            "provider_mapping_required+"
            "verification_or_settlement_not_implemented_fail_closed"
        ),
        runtime_posture_decisions=NATIVE_PAYMENT_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/stripe/webhook"),
        ],
        route_group="commerce_webhook",
        contract_owner="contracts/README.md",
        capabilities=("commerce_webhook_settlement",),
        risk_categories=("webhook_or_system", "purchase_or_billing"),
        auth_boundary="webhook_signature",
        authority_dependency="stripe_signature",
        runtime_posture_decisions=WEBHOOK_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/app-store-server/notifications/v2"),
        ],
        route_group="app_store_server_notifications_v2",
        contract_owner="contracts/README.md",
        capabilities=("app_store_server_notification_intake",),
        risk_categories=(
            "webhook_or_system",
            "provider_disabled_or_config_gated",
            "purchase_or_billing",
        ),
        auth_boundary="webhook_signature",
        authority_dependency=(
            "APPLE_APP_STORE_NOTIFICATIONS_ENABLED+Apple App Store Server Notifications V2 signedPayload JWS"
        ),
        runtime_posture_decisions=WEBHOOK_POSTURE,
    ),
    *_records(
        [
            ("POST", "/account/deletion/preflight"),
        ],
        route_group="account_deletion_self_service",
        contract_owner="contracts/README.md",
        capabilities=("account_deletion_preflight",),
        risk_categories=(
            "destructive_account_lifecycle",
            "account_deletion_dry_run",
            "account_deletion_executor_status_evidence",
        ),
        auth_boundary="current_user",
        authority_dependency=(
            "CurrentUser+build_self_service_deletion_preflight_reports_self_service_executor_status_and_pilot_blockers"
        ),
        runtime_posture_decisions=ACCOUNT_DELETION_POSTURE,
    ),
    *_records(
        [
            ("POST", "/account/deletion/execute"),
        ],
        route_group="account_deletion_self_service",
        contract_owner="contracts/README.md",
        capabilities=("account_deletion_execute",),
        risk_categories=(
            "destructive_account_lifecycle",
            "executor_disabled_or_pilot_gated",
            "write_capable",
        ),
        auth_boundary="current_user",
        authority_dependency=(
            "oauth2_scheme+account_deletion_service."
            "resolve_self_service_deletion_actor_for_replay+"
            "ACCOUNT_DELETION_SELF_SERVICE_EXECUTOR_ENABLED+pilot_allowlist_gate"
        ),
        runtime_posture_decisions=ACCOUNT_DELETION_POSTURE,
    ),
    *_records(
        [
            ("GET", "/operator/storekit/apple-product-matrix"),
        ],
        route_group="storekit_product_matrix_operator_read",
        contract_owner="contracts/README.md",
        capabilities=("admin_read", "operator_observability"),
        risk_categories=(
            "privileged_admin",
            "operator_or_mcp_observability",
            "native_payment",
            "purchase_or_billing",
        ),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser+app.commerce_products+app.commerce_provider_product_mappings",
        runtime_posture_decisions=ADMIN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/operator/commerce/family-offers/inventory"),
            ("GET", "/operator/commerce/family-offers/ratification"),
            ("GET", "/operator/commerce/family-offers/preparation-plan"),
        ],
        route_group="canonical_family_offer_commerce_inventory_operator_read",
        contract_owner="contracts/README.md",
        capabilities=("admin_read", "operator_observability"),
        risk_categories=(
            "privileged_admin",
            "operator_or_mcp_observability",
            "purchase_or_billing",
        ),
        auth_boundary="admin_entry",
        authority_dependency=(
            "AdminEntryUser+app.course_families+app.courses+"
            "app.special_offers+app.special_offer_courses+"
            "app.premium_offer_family_bindings"
        ),
        runtime_posture_decisions=ADMIN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/operator/commerce/family-offers/preparation-plan/execute"),
        ],
        route_group="canonical_family_offer_preparation_plan_execute",
        contract_owner="contracts/README.md",
        capabilities=("admin_mutation", "operator_authority_mutation"),
        risk_categories=(
            "privileged_admin",
            "operator_authority_mutation",
            "purchase_or_billing",
            "write_capable",
        ),
        auth_boundary="admin_entry",
        authority_dependency=(
            "AdminEntryUser+digest_bound_preparation_plan+"
            "app.special_offers+app.special_offer_courses+app.billing_logs+"
            "app.premium_offer_family_bindings+"
            "app.premium_offer_family_binding_events+"
            "stripe.products+app.special_offers.stripe_product_id"
        ),
        runtime_posture_decisions=ADMIN_POSTURE,
    ),
    *_records(
        [
            (
                "POST",
                "/operator/commerce/family-offers/bindings/{binding_id}/rollout",
            ),
        ],
        route_group="premium_offer_family_binding_rollout",
        contract_owner="contracts/README.md",
        capabilities=("admin_mutation", "operator_authority_mutation"),
        risk_categories=(
            "privileged_admin",
            "operator_authority_mutation",
            "purchase_or_billing",
            "write_capable",
        ),
        auth_boundary="admin_entry",
        authority_dependency=(
            "AdminEntryUser+app.premium_offer_family_bindings+" "app.premium_offer_family_binding_events"
        ),
        runtime_posture_decisions=ADMIN_POSTURE,
    ),
    *_records(
        [
            (
                "GET",
                "/operator/users/{user_id}/invitation-memberships/{membership_id}/retirement/evidence",
            ),
            (
                "GET",
                "/operator/users/{user_id}/invitation-memberships/{membership_id}/retirement/audit-log",
            ),
        ],
        route_group="invitation_membership_retirement_operator_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "admin_read",
            "operator_observability",
            "invitation_membership_retirement_read",
        ),
        risk_categories=(
            "privileged_admin",
            "operator_or_mcp_observability",
            "purchase_or_billing",
        ),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser+app.memberships+app.billing_logs",
        runtime_posture_decisions=ADMIN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/operator/invitations/{invitation_id}/deliverability/evidence"),
            (
                "GET",
                "/operator/invitations/{invitation_id}/deliverability/audit-log",
            ),
        ],
        route_group="invitation_deliverability_operator_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "admin_read",
            "operator_observability",
            "invitation_deliverability_read",
        ),
        risk_categories=(
            "privileged_admin",
            "operator_or_mcp_observability",
            "invitation_or_referral_mutation",
        ),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser+app.invitations+app.invitation_lifecycle_events",
        runtime_posture_decisions=ADMIN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/operator/account-deletion/requests/stuck"),
            ("GET", "/operator/account-deletion/requests/{request_id}/lifecycle"),
            ("GET", "/operator/users/{user_id}/deletion/lifecycle"),
        ],
        route_group="account_deletion_operator_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "admin_read",
            "operator_observability",
            "account_deletion_lifecycle_read",
        ),
        risk_categories=(
            "privileged_admin",
            "operator_or_mcp_observability",
            "destructive_account_lifecycle",
        ),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser",
        runtime_posture_decisions=ADMIN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/operator/account-deletion/requests/{request_id}/mark-recovered"),
            (
                "POST",
                "/operator/account-deletion/requests/{request_id}/retry-provider-auth-disable",
            ),
            (
                "POST",
                "/operator/account-deletion/requests/{request_id}/retry-verification",
            ),
        ],
        route_group="account_deletion_operator_recovery",
        contract_owner="contracts/README.md",
        capabilities=("admin_mutation", "account_deletion_recovery_mutation"),
        risk_categories=(
            "privileged_admin",
            "destructive_account_lifecycle",
            "account_deletion_recovery",
            "write_capable",
        ),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser+operator_recovery_lifecycle_mutation",
        runtime_posture_decisions=ACCOUNT_DELETION_POSTURE,
    ),
    *_records(
        [
            ("POST", "/operator/users/{user_id}/deletion/dry-run"),
        ],
        route_group="account_deletion_operator_dry_run",
        contract_owner="contracts/README.md",
        capabilities=("account_deletion_dry_run",),
        risk_categories=(
            "privileged_admin",
            "destructive_account_lifecycle",
            "account_deletion_dry_run",
            "account_deletion_executor_status_evidence",
        ),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser+build_account_deletion_dry_run_reports_ACCOUNT_DELETION_EXECUTOR_ENABLED",
        runtime_posture_decisions=ACCOUNT_DELETION_POSTURE,
    ),
    *_records(
        [
            ("POST", "/operator/users/{user_id}/deletion/execute"),
        ],
        route_group="account_deletion_operator_execute",
        contract_owner="contracts/README.md",
        capabilities=("admin_mutation", "account_deletion_operator_execute"),
        risk_categories=(
            "privileged_admin",
            "destructive_account_lifecycle",
            "executor_disabled_or_pilot_gated",
            "write_capable",
        ),
        auth_boundary="admin_entry",
        authority_dependency="ACCOUNT_DELETION_EXECUTOR_ENABLED+oauth2_scheme+get_current_user+require_admin",
        runtime_posture_decisions=ACCOUNT_DELETION_POSTURE,
    ),
    *_records(
        [
            ("GET", "/admin/media/health"),
            ("GET", "/admin/observatory/operators"),
            ("GET", "/admin/observatory/{flow_id}"),
            ("GET", "/admin/settings"),
        ],
        route_group="admin_read",
        contract_owner="contracts/README.md",
        capabilities=("admin_read", "operator_observability"),
        risk_categories=("privileged_admin", "operator_or_mcp_observability"),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser",
        runtime_posture_decisions=ADMIN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/admin/users/{user_id}/grant-teacher-role"),
            ("POST", "/admin/users/{user_id}/revoke-teacher-role"),
        ],
        route_group="admin_user_role_mutation",
        contract_owner="contracts/README.md",
        capabilities=("admin_mutation",),
        risk_categories=("privileged_admin", "write_capable"),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser",
        runtime_posture_decisions=ADMIN_POSTURE,
    ),
    *_records(
        [
            ("POST", "/admin/ops/e2e-trace-operators"),
            ("POST", "/admin/ops/e2e-trace-operators/{authority_id}/revoke"),
        ],
        route_group="admin_operator_authority_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "admin_mutation",
            "operator_authority_mutation",
            "synthetic_operator_identity_mutation",
        ),
        risk_categories=(
            "privileged_admin",
            "operator_authority_mutation",
            "synthetic_identity_mutation",
            "membership_authority_mutation",
            "write_capable",
        ),
        auth_boundary="admin_entry",
        authority_dependency=(
            "AdminEntryUser+synthetic_trace_operator_identity+membership_grant_or_revoke+trace_authority"
        ),
        runtime_posture_decisions=ADMIN_POSTURE,
    ),
    *_records(
        [
            ("POST", "/admin/ops/local-sandbox/e2e-traces"),
            ("POST", "/admin/ops/local-sandbox/e2e-traces/{trace_id}/cleanup"),
            (
                "POST",
                "/admin/ops/local-sandbox/e2e-traces/{trace_id}/verify-cleanup",
            ),
        ],
        route_group="local_sandbox_acceptance_trace_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "operator_authority_mutation",
            "synthetic_operator_identity_mutation",
        ),
        risk_categories=(
            "operator_authority_mutation",
            "synthetic_identity_mutation",
            "membership_authority_mutation",
            "write_capable",
        ),
        auth_boundary="local_sandbox_acceptance",
        authority_dependency=(
            "AcceptanceIdentityResolutionPolicy+local_sandbox_runtime_guard+"
            "synthetic_trace_operator_identity+trace_cleanup_owner"
        ),
        runtime_posture_decisions=ADMIN_POSTURE,
    ),
    *_records(
        [
            ("GET", "/admin/ops/e2e-traces/{trace_id}"),
        ],
        route_group="admin_ops_read",
        contract_owner="contracts/README.md",
        capabilities=("operator_observability",),
        risk_categories=(
            "operator_or_mcp_observability",
            "privileged_admin",
            "operator_authority_mutation",
        ),
        auth_boundary="admin_ops",
        authority_dependency="AdminOpsEntryUser(admin_or_e2e_trace_operator)",
        runtime_posture_decisions=ADMIN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/admin/ops/e2e-traces"),
            ("POST", "/admin/ops/e2e-traces/{trace_id}/cleanup"),
            ("POST", "/admin/ops/e2e-traces/{trace_id}/verify-cleanup"),
        ],
        route_group="admin_ops_mutation",
        contract_owner="contracts/README.md",
        capabilities=("admin_mutation",),
        risk_categories=(
            "operator_or_mcp_observability",
            "privileged_admin",
            "operator_authority_mutation",
            "write_capable",
        ),
        auth_boundary="admin_ops",
        authority_dependency="AdminOpsEntryUser(admin_or_e2e_trace_operator)",
        runtime_posture_decisions=ADMIN_POSTURE,
    ),
    *_records(
        [
            ("GET", "/api/media/hls/{media_asset_id}/playlist"),
            ("GET", "/api/media/hls/{media_asset_id}/segment/{token}/{segment_name}"),
        ],
        route_group="signed_media_delivery",
        contract_owner="contracts/README.md",
        capabilities=("media_delivery_signed",),
        risk_categories=("media_delivery", "protected_content_read"),
        auth_boundary="signed_token",
        authority_dependency="hls_signed_token",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/api/media/profile-avatar/init"),
        ],
        route_group="profile_avatar_upload_init",
        contract_owner="contracts/README.md",
        capabilities=("media_upload_init", "profile_or_onboarding_write"),
        risk_categories=("upload_or_media_mutation", "profile_or_onboarding_write"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/profile/avatar/attach"),
        ],
        route_group="profile_avatar_attach",
        contract_owner="contracts/README.md",
        capabilities=("media_upload_completion", "profile_or_onboarding_write"),
        risk_categories=("upload_or_media_mutation", "profile_or_onboarding_write"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            ("GET", "/api/media-assets/{media_asset_id}/status"),
        ],
        route_group="media_upload_status",
        contract_owner="contracts/README.md",
        capabilities=("media_upload_status_read",),
        risk_categories=("upload_or_media_read", "auth_read_filtered"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("PUT", "/api/media-assets/{media_asset_id}/upload-bytes"),
        ],
        route_group="media_upload_bytes",
        contract_owner="contracts/README.md",
        capabilities=("media_upload_bytes",),
        risk_categories=("upload_or_media_mutation", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/media-assets/{media_asset_id}/upload-completion"),
        ],
        route_group="media_upload_completion",
        contract_owner="contracts/README.md",
        capabilities=("media_upload_completion",),
        risk_categories=("upload_or_media_mutation", "write_capable"),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            ("GET", "/api/media-assets/{media_asset_id}/pipeline-status"),
            (
                "GET",
                "/api/media-assets/{media_asset_id}/upload-sessions/{upload_session_id}/status",
            ),
        ],
        route_group="media_pipeline_read",
        contract_owner="contracts/README.md",
        capabilities=("media_upload_status_read",),
        risk_categories=("upload_or_media_read", "auth_read_filtered"),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/api/media-assets/{media_asset_id}/retry-processing"),
        ],
        route_group="media_pipeline_retry_processing",
        contract_owner="contracts/README.md",
        capabilities=("media_upload_completion",),
        risk_categories=("upload_or_media_mutation", "write_capable"),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/media-assets/{media_asset_id}/upload-session"),
        ],
        route_group="media_upload_session_init",
        contract_owner="contracts/README.md",
        capabilities=("media_upload_init",),
        risk_categories=("upload_or_media_mutation", "write_capable"),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            (
                "PUT",
                "/api/media-assets/{media_asset_id}/upload-sessions/{upload_session_id}/chunks/{chunk_index}",
            ),
        ],
        route_group="media_upload_session_bytes",
        contract_owner="contracts/README.md",
        capabilities=("media_upload_bytes",),
        risk_categories=("upload_or_media_mutation", "write_capable"),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            (
                "POST",
                "/api/media-assets/{media_asset_id}/upload-sessions/{upload_session_id}/finalize",
            ),
        ],
        route_group="media_upload_session_completion",
        contract_owner="contracts/README.md",
        capabilities=("media_upload_completion",),
        risk_categories=("upload_or_media_mutation", "write_capable"),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            ("GET", "/notifications"),
            ("GET", "/notifications/preferences"),
            ("GET", "/notifications/pro-decisions"),
        ],
        route_group="notifications_read",
        contract_owner="contracts/README.md",
        capabilities=("notification_read", "app_entry_read"),
        risk_categories=(
            "app_entry_read",
            "auth_read_filtered",
            "notification_device_or_delivery",
            "notification_contract_gap",
        ),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser+notification_device_contract_gap",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/notifications/devices"),
            ("DELETE", "/notifications/devices/{device_id}"),
        ],
        route_group="notifications_device_mutation",
        contract_owner="contracts/README.md",
        capabilities=("notification_device_mutation", "notification_mutation"),
        risk_categories=(
            "write_capable",
            "auth_read_filtered",
            "notification_device_or_delivery",
            "notification_contract_gap",
        ),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser+notification_device_contract_gap",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [("GET", "/communication/nyfiken-unsubscribe")],
        route_group="nyfiken_unsubscribe_form",
        contract_owner="contracts/README.md",
        capabilities=("notification_read",),
        risk_categories=("public_read",),
        auth_boundary="public",
        authority_dependency="NyfikenUnsubscribeService",
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
    ),
    *_records(
        [("POST", "/communication/nyfiken-unsubscribe")],
        route_group="nyfiken_unsubscribe_mutation",
        contract_owner="contracts/README.md",
        capabilities=("notification_preference_mutation",),
        risk_categories=("write_capable", "notification_device_or_delivery"),
        auth_boundary="public",
        authority_dependency="NyfikenUnsubscribeService+opaque_recipient_link",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [("GET", "/api/communication/email-unsubscribe")],
        route_group="intro_email_unsubscribe_form",
        contract_owner="contracts/README.md",
        capabilities=("notification_read",),
        risk_categories=("public_read",),
        auth_boundary="public",
        authority_dependency="IntroEmailUnsubscribe+signed_notification_link",
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
    ),
    *_records(
        [("POST", "/api/communication/email-unsubscribe")],
        route_group="intro_email_unsubscribe_mutation",
        contract_owner="contracts/README.md",
        capabilities=("notification_preference_mutation",),
        risk_categories=("write_capable", "notification_device_or_delivery"),
        auth_boundary="public",
        authority_dependency="IntroEmailUnsubscribe+signed_notification_link",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            ("PATCH", "/notifications/preferences/{notification_type}"),
            ("PATCH", "/notifications/{notification_id}/read"),
        ],
        route_group="notifications_state_mutation",
        contract_owner="contracts/README.md",
        capabilities=("notification_preference_mutation", "notification_mutation"),
        risk_categories=(
            "write_capable",
            "auth_read_filtered",
            "notification_device_or_delivery",
            "notification_contract_gap",
        ),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser+notification_device_contract_gap",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            # Existing read-only preview uses the same owned-course teacher boundary.
            ("POST", "/api/teachers/special-offers/education-preview"),
            ("GET", "/api/teachers/special-offers/active-links"),
            ("GET", "/api/teachers/special-offers/execution/current"),
            ("GET", "/api/teachers/special-offers/{special_offer_id}/execution"),
        ],
        route_group="teacher_marketplace_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_read",),
        risk_categories=("privileged_teacher", "marketplace_or_creator_commerce"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/api/teachers/offer-campaigns"),
        ],
        route_group="teacher_offer_campaign_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_read",),
        risk_categories=("privileged_teacher", "marketplace_or_creator_commerce"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            (
                "POST",
                "/api/teachers/special-offers/{special_offer_id}/campaigns",
            ),
            ("POST", "/api/teachers/offer-campaigns/{campaign_id}/audience"),
            ("POST", "/api/teachers/offer-campaigns/{campaign_id}/send"),
            ("PATCH", "/api/teachers/offer-campaigns/{campaign_id}"),
            ("POST", "/api/teachers/offer-campaigns/{campaign_id}/test-send"),
        ],
        route_group="teacher_offer_campaign_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_studio_mutation",
            "teacher_creator_marketplace_mutation",
            "outbound_member_messaging",
        ),
        risk_categories=(
            "privileged_teacher",
            "marketplace_or_creator_commerce",
            "write_capable",
            "outbound_member_messaging",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/teachers/offer-campaigns/{campaign_id}/discard"),
        ],
        route_group="teacher_offer_campaign_discard_mutation",
        contract_owner=("contracts/README.md" "teacher_offer_campaign_discard_preview_authority_contract.md"),
        capabilities=(
            "teacher_studio_mutation",
            "teacher_creator_marketplace_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "marketplace_or_creator_commerce",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/api/teachers/offer-campaigns/{campaign_id}/occurrences"),
        ],
        route_group="teacher_offer_campaign_occurrence_schedule_read",
        contract_owner=(
            "contracts/README.md"
            "teacher_offer_campaign_explicit_stockholm_occurrence_"
            "cancellation_authority_contract.md"
        ),
        capabilities=("teacher_studio_read",),
        risk_categories=("privileged_teacher", "marketplace_or_creator_commerce"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("PUT", "/api/teachers/offer-campaigns/{campaign_id}/occurrences"),
            ("POST", "/api/teachers/offer-campaigns/{campaign_id}/cancel"),
        ],
        route_group="teacher_offer_campaign_occurrence_lifecycle_mutation",
        contract_owner=(
            "contracts/README.md"
            "teacher_offer_campaign_explicit_stockholm_occurrence_"
            "cancellation_authority_contract.md"
        ),
        capabilities=(
            "teacher_studio_mutation",
            "teacher_creator_marketplace_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "marketplace_or_creator_commerce",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
    ),
    *_records(
        [
            (
                "GET",
                "/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters",
            ),
            (
                "GET",
                "/api/teachers/offer-campaigns/{campaign_id}/" "occurrence-letters/{occurrence_id}",
            ),
            (
                "GET",
                "/api/teachers/offer-campaigns/{campaign_id}/" "occurrence-letter-generations/{generation_id}",
            ),
        ],
        route_group="teacher_offer_campaign_occurrence_content_read",
        contract_owner=(
            "contracts/README.md" "teacher_offer_campaign_occurrence_content_generation_" "authority_contract.md"
        ),
        capabilities=("teacher_studio_read",),
        risk_categories=("privileged_teacher", "marketplace_or_creator_commerce"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            (
                "PATCH",
                "/api/teachers/offer-campaigns/{campaign_id}/" "occurrence-letters/{occurrence_id}",
            ),
            (
                "POST",
                "/api/teachers/offer-campaigns/{campaign_id}/" "occurrence-letters/promote",
            ),
            (
                "POST",
                "/api/teachers/offer-campaigns/{campaign_id}/" "occurrence-letters/generate",
            ),
        ],
        route_group="teacher_offer_campaign_occurrence_content_mutation",
        contract_owner=(
            "contracts/README.md" "teacher_offer_campaign_occurrence_content_generation_" "authority_contract.md"
        ),
        capabilities=(
            "teacher_studio_mutation",
            "teacher_creator_marketplace_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "marketplace_or_creator_commerce",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
    ),
    *_records(
        [
            (
                "POST",
                "/api/teachers/offer-campaigns/{campaign_id}/" "occurrence-letters/{occurrence_id}/test-send",
            ),
        ],
        route_group="teacher_offer_campaign_occurrence_preview_mutation",
        contract_owner=(
            "contracts/README.md" "teacher_offer_campaign_occurrence_content_generation_" "authority_contract.md"
        ),
        capabilities=(
            "teacher_studio_mutation",
            "teacher_creator_marketplace_mutation",
            "outbound_member_messaging",
        ),
        risk_categories=(
            "privileged_teacher",
            "marketplace_or_creator_commerce",
            "write_capable",
            "outbound_member_messaging",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/api/teachers/special-offers/{special_offer_id}/key-art/status"),
        ],
        route_group="teacher_special_offer_key_art_status",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_read", "special_offer_image_generation"),
        risk_categories=(
            "privileged_teacher",
            "marketplace_or_creator_commerce",
            "ai_image_moderation_or_safety",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+special_offer_image_generation_safety",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/api/teachers/special-offers/{special_offer_id}/video/upload-url"),
            ("GET", "/api/teachers/special-offers/{special_offer_id}/video/status"),
            ("DELETE", "/api/teachers/special-offers/{special_offer_id}/video"),
        ],
        route_group="teacher_special_offer_video",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_studio_mutation",
            "teacher_creator_marketplace_mutation",
            "special_offer_image_generation",
        ),
        risk_categories=(
            "privileged_teacher",
            "marketplace_or_creator_commerce",
            "upload_or_media_mutation",
            "ai_image_moderation_or_safety",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+special_offer_image_generation_safety",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/teachers/special-offers/execution"),
            ("POST", "/api/teachers/special-offers/{special_offer_id}/archive"),
            ("POST", "/api/teachers/special-offers/{special_offer_id}/activate"),
            ("POST", "/api/teachers/special-offers/{special_offer_id}/share-link"),
            ("PATCH", "/api/teachers/special-offers/{special_offer_id}/execution"),
        ],
        route_group="teacher_marketplace_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_studio_mutation",
            "teacher_creator_marketplace_mutation",
            "acquisition_intent_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "marketplace_or_creator_commerce",
            "write_capable",
            "acquisition_intent",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
    ),
    *_records(
        [
            (
                "POST",
                "/api/teachers/special-offers/{special_offer_id}/execution/generate",
            ),
            (
                "POST",
                "/api/teachers/special-offers/{special_offer_id}/execution/regenerate",
            ),
            (
                "POST",
                "/api/teachers/special-offers/{special_offer_id}/key-art/generate",
            ),
            (
                "POST",
                "/api/teachers/special-offers/{special_offer_id}/key-art/upload",
            ),
        ],
        route_group="teacher_special_offer_image_generation",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_studio_mutation",
            "teacher_creator_marketplace_mutation",
            "special_offer_image_generation",
        ),
        risk_categories=(
            "privileged_teacher",
            "marketplace_or_creator_commerce",
            "upload_or_media_mutation",
            "ai_image_moderation_or_safety",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+special_offer_image_generation_safety",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
    ),
    *_records(
        [
            (
                "POST",
                "/api/teachers/special-offers/{special_offer_id}/package-description/generate",
            ),
            (
                "PUT",
                "/api/teachers/special-offers/{special_offer_id}/package-description",
            ),
        ],
        route_group="teacher_special_offer_package_description_generation",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_studio_mutation",
            "teacher_creator_marketplace_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "marketplace_or_creator_commerce",
            "ai_image_moderation_or_safety",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+special_offer_package_description_moderation",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/teachers/special-offers/{special_offer_id}/prepare"),
        ],
        route_group="teacher_special_offer_provider_prepare",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_studio_mutation",
            "teacher_creator_marketplace_mutation",
            "special_offer_image_generation",
            "special_offer_provider_prepare",
        ),
        risk_categories=(
            "privileged_teacher",
            "marketplace_or_creator_commerce",
            "special_offer_provider_prepare",
            "upload_or_media_mutation",
            "ai_image_moderation_or_safety",
            "purchase_or_billing",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+special_offer_image_generation_safety+provider_prepare_mapping",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/api/teachers/course-bundles"),
        ],
        route_group="teacher_course_bundle_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_course_bundle_read", "teacher_studio_read"),
        risk_categories=("privileged_teacher", "marketplace_or_creator_commerce"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/api/teacher-identities/me"),
        ],
        route_group="teacher_identity_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_read",),
        risk_categories=("privileged_teacher",),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+teacher_identity_service",
        runtime_posture_decisions=TEACHER_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/api/teacher-identities/me/media-assets/upload-url"),
        ],
        route_group="teacher_identity_media_upload_init",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_mutation", "media_upload_init"),
        risk_categories=(
            "privileged_teacher",
            "upload_or_media_mutation",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+teacher_identity_media_upload_policy",
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            ("PATCH", "/api/teacher-identities/me"),
            ("POST", "/api/teacher-identities/me/blocks"),
            ("PATCH", "/api/teacher-identities/me/blocks/{block_id}"),
            ("DELETE", "/api/teacher-identities/me/blocks/{block_id}"),
            ("POST", "/api/teacher-identities/me/blocks/reorder"),
        ],
        route_group="teacher_identity_mutation",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_mutation",),
        risk_categories=("privileged_teacher", "write_capable"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+teacher_identity_service",
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("GET", "/api/teacher-presence/assets/library"),
            ("GET", "/api/teacher-presence/assets/projection"),
        ],
        route_group="teacher_presence_asset_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_read", "teacher_media_read"),
        risk_categories=("privileged_teacher", "upload_or_media_read"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+teacher_presence_assets_authority",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("GET", "/api/teacher-presence/assets/effects/surface")],
        route_group="live_background_surface_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_media_read",),
        risk_categories=("privileged_teacher", "auth_read_filtered"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+LBG-03",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("GET", "/api/teacher-presence/assets/effects/preflight/surface")],
        route_group="live_background_preflight_surface_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_media_read",),
        risk_categories=("privileged_teacher", "auth_read_filtered"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+LBG-CLOSE-02",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("GET", "/api/teacher-presence/assets/effects/fallback-warning/surface")],
        route_group="live_background_fallback_warning_surface_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_media_read",),
        risk_categories=("privileged_teacher", "auth_read_filtered"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+VAM-FALLBACK-WARNING-V2-2026-10-21",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("GET", "/studio/classrooms/{classroom_id}/video-effects/owner-trial")],
        route_group="automatic_mask_owner_trial_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_read", "teacher_media_read"),
        risk_categories=("privileged_teacher", "auth_read_filtered"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+classroom_access_authority+automatic_mask_owner_trial_service",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("POST", "/api/teacher-presence/assets/effects/diagnostics")],
        route_group="live_background_diagnostics_ingest",
        contract_owner="contracts/README.md",
        capabilities=("teacher_media_diagnostics_ingest",),
        risk_categories=("privileged_teacher", "client_reported_observability_ingest"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+LBG-03",
        runtime_posture_decisions=AUTH_BASELINE_POSTURE,
    ),
    *_records(
        [("POST", "/api/teacher-presence/assets/effects/diagnostics/v2")],
        route_group="live_background_diagnostics_v2_ingest",
        contract_owner="contracts/README.md",
        capabilities=("teacher_media_diagnostics_ingest",),
        risk_categories=("privileged_teacher", "client_reported_observability_ingest"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+LBG-CLOSE-03",
        runtime_posture_decisions=AUTH_BASELINE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/teacher-presence/assets/upload-intent"),
        ],
        route_group="teacher_presence_asset_upload_intent",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_mutation", "media_upload_init"),
        risk_categories=(
            "privileged_teacher",
            "upload_or_media_mutation",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            "TeacherEntryUser+teacher_presence_assets_authority+" "canonical_media_upload_delegation"
        ),
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            ("POST", "/api/teacher-presence/assets/{presence_asset_id}/select"),
            ("PATCH", "/api/teacher-presence/assets/order"),
            ("POST", "/api/teacher-presence/assets/activate"),
        ],
        route_group="teacher_presence_asset_mutation",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_mutation",),
        risk_categories=("privileged_teacher", "write_capable"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+teacher_presence_assets_authority",
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("DELETE", "/api/teacher-presence/assets/{presence_asset_id}"),
        ],
        route_group="teacher_presence_asset_library_removal",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_mutation",),
        risk_categories=(
            "privileged_teacher",
            "upload_or_media_mutation",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            "TeacherEntryUser+teacher_presence_assets_authority+" "canonical_media_deletion_safety_delegation"
        ),
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            ("GET", "/api/teacher-presence/assets/public/{teacher_id}"),
        ],
        route_group="public_teacher_presence_projection",
        contract_owner="contracts/README.md",
        capabilities=("public_discovery_read",),
        risk_categories=("public_read",),
        auth_boundary="public",
        authority_dependency="teacher_presence_assets_public_safe_projection",
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/api/teacher-presence/assets/{presence_asset_id}/render"),
        ],
        route_group="public_teacher_presence_asset_render",
        contract_owner="contracts/README.md",
        capabilities=("public_discovery_read",),
        risk_categories=("public_read", "media_delivery", "upload_or_media_read"),
        auth_boundary="public",
        authority_dependency=(
            "teacher_presence_assets_render_authorization+" "canonical_media_delivery+storage_lifecycle"
        ),
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/api/teachers/course-bundles"),
            ("PATCH", "/api/teachers/course-bundles/{bundle_id}"),
            ("POST", "/api/teachers/course-bundles/{bundle_id}/courses"),
        ],
        route_group="teacher_course_bundle_mutation",
        contract_owner="contracts/README.md",
        capabilities=("teacher_course_bundle_mutation", "teacher_studio_mutation"),
        risk_categories=(
            "privileged_teacher",
            "marketplace_or_creator_commerce",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=MARKETPLACE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/api/exercise-media-placements/{exercise_media_id}"),
            ("GET", "/api/exercises/{exercise_id}/media-placements"),
            ("GET", "/api/lesson-media/{lesson_id}"),
            ("GET", "/api/lesson-media/{lesson_id}/{lesson_media_id}/preview"),
            ("GET", "/api/lessons/{lesson_id}/media-placements"),
            ("GET", "/api/media-placements/{lesson_media_id}"),
            ("GET", "/studio/profile/media"),
        ],
        route_group="teacher_media_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_media_read", "teacher_studio_read"),
        risk_categories=("privileged_teacher", "upload_or_media_read"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=TEACHER_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/api/courses/{course_id}/cover-media-assets/upload-url"),
            ("POST", "/api/exercises/{exercise_id}/media-assets/upload-url"),
            ("POST", "/api/home-player/media-assets/upload-url"),
            ("POST", "/api/lessons/{lesson_id}/media-assets/upload-url"),
            ("POST", "/studio/home-player/uploads"),
            ("POST", "/studio/profile/media"),
        ],
        route_group="teacher_media_upload_init",
        contract_owner="contracts/README.md",
        capabilities=("teacher_media_authoring", "media_upload_init"),
        risk_categories=(
            "privileged_teacher",
            "upload_or_media_mutation",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            ("DELETE", "/api/exercise-media-placements/{exercise_media_id}"),
            ("POST", "/api/exercises/{exercise_id}/media-placements"),
            ("PATCH", "/api/exercises/{exercise_id}/media-placements/reorder"),
            ("POST", "/api/lesson-media/previews"),
            ("POST", "/api/lessons/{lesson_id}/media-placements"),
            ("PATCH", "/api/lessons/{lesson_id}/media-placements/reorder"),
            ("PATCH", "/api/media-placements/{lesson_media_id}"),
            ("DELETE", "/api/media-placements/{lesson_media_id}"),
            ("DELETE", "/api/media-placements/{lesson_media_id}/delete-all"),
            ("PATCH", "/studio/home-player/uploads/{upload_id}"),
            ("DELETE", "/studio/home-player/uploads/{upload_id}"),
            ("PATCH", "/studio/profile/media/{item_id}"),
            ("DELETE", "/studio/profile/media/{item_id}"),
        ],
        route_group="teacher_media_mutation",
        contract_owner="contracts/README.md",
        capabilities=("teacher_media_authoring",),
        risk_categories=(
            "privileged_teacher",
            "upload_or_media_mutation",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [
            ("GET", "/studio/course-family-operational-index"),
        ],
        route_group="teacher_course_family_operational_index_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_read", "classroom_read_projection"),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+teacher_course_family_operational_index_authority",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/studio/status"),
            ("GET", "/studio/course-families"),
            ("GET", "/studio/courses"),
            ("GET", "/studio/courses/{course_id}"),
            ("GET", "/studio/courses/{course_id}/lessons"),
            ("GET", "/studio/courses/{course_id}/public"),
            ("GET", "/studio/courses/{course_id}/publish-status"),
            ("GET", "/studio/exercises/{exercise_id}/content"),
            ("GET", "/studio/home-player/library"),
            ("GET", "/studio/lessons/{lesson_id}/content"),
            ("GET", "/studio/lessons/{lesson_id}/exercises"),
        ],
        route_group="teacher_content_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_read", "teacher_content_read"),
        risk_categories=("privileged_teacher", "protected_content_read"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=TEACHER_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/teacher/operations"),
            ("GET", "/teacher/operations/learners/{learner_id}/courses/{course_id}"),
        ],
        route_group="teacher_operations_projection_read",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_read", "teacher_content_read"),
        risk_categories=("privileged_teacher", "protected_content_read"),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+teacher_operations_projection",
        runtime_posture_decisions=TEACHER_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/studio/course-families"),
            ("PATCH", "/studio/course-families/{course_family_id}"),
            ("DELETE", "/studio/course-families/{course_family_id}"),
            ("POST", "/studio/courses"),
            ("PATCH", "/studio/courses/{course_id}"),
            ("DELETE", "/studio/courses/{course_id}"),
            ("PUT", "/studio/courses/{course_id}/drip-authoring"),
            ("POST", "/studio/courses/{course_id}/lessons"),
            ("PATCH", "/studio/courses/{course_id}/lessons/reorder"),
            ("POST", "/studio/courses/{course_id}/public"),
            ("POST", "/studio/courses/{course_id}/publish"),
            ("POST", "/studio/courses/{course_id}/reorder"),
            ("POST", "/studio/courses/{course_id}/set-draft"),
            ("DELETE", "/studio/exercises/{exercise_id}"),
            ("PATCH", "/studio/exercises/{exercise_id}/content"),
            ("POST", "/studio/exercises/{exercise_id}/correction-remove"),
            ("PATCH", "/studio/exercises/{exercise_id}/structure"),
            ("PATCH", "/studio/exercises/{exercise_id}/timing"),
            ("POST", "/studio/home-player/course-links"),
            ("PATCH", "/studio/home-player/course-links/{link_id}"),
            ("DELETE", "/studio/home-player/course-links/{link_id}"),
            ("DELETE", "/studio/lessons/{lesson_id}"),
            ("PATCH", "/studio/lessons/{lesson_id}/content"),
            ("POST", "/studio/lessons/{lesson_id}/correction-remove"),
            ("POST", "/studio/lessons/{lesson_id}/exercises"),
            ("PATCH", "/studio/lessons/{lesson_id}/exercises/reorder"),
            ("PATCH", "/studio/lessons/{lesson_id}/structure"),
        ],
        route_group="teacher_content_mutation",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_mutation", "teacher_content_authoring"),
        risk_categories=(
            "privileged_teacher",
            "write_capable",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("POST", "/studio/exercises/{exercise_id}/retire"),
            ("POST", "/studio/lessons/{lesson_id}/retire"),
        ],
        route_group="teacher_content_retirement",
        contract_owner="contracts/README.md",
        capabilities=("teacher_studio_mutation", "teacher_content_authoring"),
        risk_categories=(
            "privileged_teacher",
            "write_capable",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("POST", "/studio/invitations"),
        ],
        route_group="teacher_invitation_mutation",
        contract_owner="contracts/README.md",
        capabilities=("teacher_invitation_mutation", "teacher_studio_mutation"),
        risk_categories=(
            "privileged_teacher",
            "invitation_or_referral_mutation",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("POST", "/studio/direct-access-grants"),
        ],
        route_group="teacher_direct_access_grant_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_direct_access_grant_mutation",
            "teacher_studio_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "membership_authority_mutation",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("POST", "/studio/referrals/create"),
        ],
        route_group="teacher_referral_mutation",
        contract_owner="contracts/README.md",
        capabilities=("teacher_referral_mutation", "teacher_studio_mutation"),
        risk_categories=(
            "privileged_teacher",
            "invitation_or_referral_mutation",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("GET", "/studio/classrooms/booking-calendar"),
        ],
        route_group="teacher_classroom_booking_calendar_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_read_projection",
            "teacher_studio_read",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+booking_calendar_projection_authority+classroom_schedule_authority",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/studio/gatherings/{gathering_id}"),
        ],
        route_group="teacher_gathering_identity_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_gathering_identity_read",
            "teacher_studio_read",
        ),
        risk_categories=(
            "privileged_teacher",
            "gathering_runtime",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+backend_gathering_authority+backend_gathering_audience_authority",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/studio/gatherings"),
            ("PATCH", "/studio/gatherings/{gathering_id}"),
            ("POST", "/studio/gatherings/{gathering_id}/cancel"),
        ],
        route_group="teacher_gathering_identity_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_gathering_identity_mutation",
            "teacher_studio_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "gathering_runtime",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+backend_gathering_authority+backend_gathering_audience_authority",
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("GET", "/studio/gatherings/{gathering_id}/audience-resolution"),
        ],
        route_group="teacher_audience_resolution_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_audience_resolution_read",
            "teacher_gathering_identity_read",
            "teacher_studio_read",
        ),
        risk_categories=(
            "privileged_teacher",
            "audience_resolution_runtime",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            "TeacherEntryUser+backend_gathering_authority+"
            "backend_gathering_audience_authority+"
            "backend_audience_resolution_authority"
        ),
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/studio/gatherings/{gathering_id}/audience-resolution"),
        ],
        route_group="teacher_audience_resolution_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_audience_resolution_mutation",
            "teacher_gathering_identity_read",
            "teacher_studio_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "audience_resolution_runtime",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            "TeacherEntryUser+backend_gathering_authority+"
            "backend_gathering_audience_authority+"
            "backend_audience_resolution_authority"
        ),
        runtime_posture_decisions=TEACHER_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/studio/gatherings/{gathering_id}/closure-window"),
            ("POST", "/studio/gatherings/{gathering_id}/closure-window/open"),
            ("POST", "/studio/gatherings/{gathering_id}/closure-window/save"),
        ],
        route_group="live_lesson_closure_window",
        contract_owner=("contracts/README.md" "closure_promotion_surface_contract.md"),
        # Reuse the existing approved capabilities for saving and promotion.
        capabilities=(
            "classroom_conversation_mutation",
            "teacher_studio_mutation",
        ),
        # Likewise all from `APPROVED_RISK_CATEGORIES`.
        # `live_lifecycle_mutation` is carried because the save completes the
        # closure sequence and physically removes the Gathering Conversation's
        # contents -- the most consequential thing either route does.
        risk_categories=(
            "privileged_teacher",
            "gathering_runtime",
            "classroom_runtime",
            "write_capable",
            "protected_content_read",
            "live_lifecycle_mutation",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=("TeacherEntryUser+backend_gathering_authority+" "live_lesson_closure_authority"),
        runtime_posture_decisions=LIVE_CLASSROOM_REDESIGN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            (
                "POST",
                "/studio/gatherings/{gathering_id}" "/conversation/messages/{message_id}/hide",
            ),
            (
                "POST",
                "/studio/gatherings/{gathering_id}" "/conversation/messages/{message_id}/restore",
            ),
            (
                "POST",
                "/studio/gatherings/{gathering_id}" "/conversation/messages/{message_id}/redact",
            ),
            (
                "POST",
                "/studio/gatherings/{gathering_id}" "/conversation/messages/{message_id}/delete",
            ),
        ],
        route_group="gathering_conversation_moderation",
        contract_owner=("contracts/README.md" "gathering_conversation_authority_contract.md"),
        capabilities=(
            "gathering_conversation_moderation",
            "teacher_studio_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "gathering_runtime",
            "classroom_runtime",
            "write_capable",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=("TeacherEntryUser+backend_gathering_authority+" "gathering_conversation_authority"),
        runtime_posture_decisions=LIVE_CLASSROOM_REDESIGN_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/studio/gatherings/{gathering_id}/eligible-classrooms"),
        ],
        route_group="teacher_eligible_classroom_projection_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_eligible_classroom_projection_read",
            "teacher_studio_read",
        ),
        risk_categories=(
            "privileged_teacher",
            "eligible_classroom_projection_runtime",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            "TeacherEntryUser+backend_gathering_authority+"
            "backend_gathering_audience_authority+"
            "backend_audience_resolution_authority+"
            "classroom_identity_authority+"
            "eligible_classroom_projection_read_composition"
        ),
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            (
                "POST",
                "/studio/classrooms/{classroom_id}/gathering-audience-preview",
            ),
        ],
        route_group="teacher_gathering_audience_preview_read",
        contract_owner="contracts/README.md",
        # Unlike the options menu beside it, this route is *not* intent-only: it
        # runs the CG.3 resolver's own plan to answer with real learners, and is
        # classified as resolution runtime because that is what it does. It
        # persists nothing — the read is the whole route.
        capabilities=(
            "teacher_gathering_audience_options_read",
            "teacher_audience_resolution_read",
            "teacher_studio_read",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "audience_resolution_runtime",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            "TeacherEntryUser+backend_gathering_audience_authority+"
            "backend_audience_resolution_authority+"
            "classroom_identity_authority+teacher_rights_course_family_ownership+"
            "course_family_authority+course_progression_authority"
        ),
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/studio/classrooms/{classroom_id}/gathering-audience-options"),
        ],
        route_group="teacher_gathering_audience_options_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_gathering_audience_options_read",
            "teacher_studio_read",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            "TeacherEntryUser+backend_gathering_audience_authority+"
            "classroom_identity_authority+teacher_rights_course_family_ownership+"
            "course_family_authority+course_progression_authority"
        ),
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/studio/classrooms"),
            ("POST", "/studio/classrooms/{classroom_id}/sessions"),
            ("POST", "/studio/classrooms/sessions/{session_id}/start"),
            ("POST", "/studio/classrooms/sessions/{session_id}/end"),
            ("POST", "/studio/classrooms/sessions/{session_id}/cancel"),
        ],
        route_group="teacher_classroom_contract_drift_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_contract_drift_surface",
            "classroom_teacher_mutation",
            "teacher_studio_mutation",
        ),
        risk_categories=(
            "contract_drift_provisional_runtime",
            "privileged_teacher",
            "classroom_runtime",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+live_classroom_contract_runtime_drift",
        runtime_posture_decisions=CLASSROOM_POSTURE,
    ),
    *_records(
        [
            ("POST", "/studio/classrooms/{classroom_id}/gatherings"),
            ("PATCH", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}"),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/cancel",
            ),
        ],
        route_group="teacher_classroom_next_gathering_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_teacher_mutation",
            "teacher_classroom_gathering_mutation",
            "teacher_studio_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+classroom_next_gathering_authority",
        runtime_posture_decisions=CLASSROOM_POSTURE,
    ),
    *_records(
        [
            (
                "POST",
                "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/live/prepare",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/live/start",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/live/end",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/live/abort",
            ),
        ],
        route_group="teacher_classroom_live_lifecycle_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_teacher_mutation",
            "teacher_classroom_live_lifecycle_mutation",
            "teacher_studio_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "live_lifecycle_mutation",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            "TeacherEntryUser+backend_gathering_authority+"
            "shared_gathering_broadcast_authority+"
            "classroom_live_broadcast_authority+classroom_live_projection_authority+"
            "classroom_next_gathering_authority"
        ),
        runtime_posture_decisions=CLASSROOM_POSTURE,
    ),
    *_records(
        [
            (
                "GET",
                "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/recording",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/recording/start",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/recording/stop",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/recording/retry",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/recording/withdraw",
            ),
        ],
        route_group="gathering_recording_lifecycle_intent",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_teacher_mutation",
            "gathering_recording_lineage_projection_read",
            "gathering_recording_lifecycle_intent",
            "teacher_studio_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "recording_lineage_runtime",
            "live_recording_mutation",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            "TeacherEntryUser+backend_gathering_authority+"
            "backend_gathering_recording_authority+"
            "recording_lifecycle_surface_authority+"
            "classroom_live_broadcast_authority+"
            "recording_provider_runtime_activation_authority+"
            "provider_transport_evidence_boundary"
        ),
        runtime_posture_decisions=CLASSROOM_POSTURE,
    ),
    *_records(
        [
            ("POST", "/studio/classrooms/{classroom_id}/teacher-board"),
            ("POST", "/studio/classrooms/{classroom_id}/teacher-board/remove"),
        ],
        route_group="classroom_teacher_board_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_teacher_mutation",
            "teacher_studio_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+classroom_access_authority+classroom_teacher_board_authority",
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("GET", "/studio/classrooms/{classroom_id}/course-material"),
        ],
        route_group="classroom_course_material_teacher_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_studio_read",
            "teacher_content_read",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+classroom_access_authority+classroom_course_material_authority",
        runtime_posture_decisions=TEACHER_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/studio/classrooms/{classroom_id}/course-material/upload-url"),
        ],
        route_group="classroom_course_material_upload_init",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_teacher_mutation",
            "teacher_studio_mutation",
            "teacher_media_authoring",
            "media_upload_init",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "upload_or_media_mutation",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            "TeacherEntryUser+classroom_access_authority+classroom_course_material_authority+media_authority"
        ),
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("POST", "/studio/classrooms/{classroom_id}/course-material"),
            (
                "PATCH",
                "/studio/classrooms/{classroom_id}/course-material/{material_id}",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/course-material/{material_id}/hide",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/course-material/{material_id}/archive",
            ),
        ],
        route_group="classroom_course_material_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_teacher_mutation",
            "teacher_studio_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+classroom_access_authority+classroom_course_material_authority",
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            (
                "GET",
                "/studio/classrooms/{classroom_id}/gatherings/" "{gathering_id}/replay-preparation",
            ),
        ],
        route_group="classroom_replay_preparation_teacher_read",
        contract_owner=(
            'contracts/README.md'
            'tification.md'
        ),
        # CG.11.3-T-b: how far a finished recording has travelled toward being a
        # Replay. A read of Recording, Artifact and Media truth for the teacher,
        # under the phase's own authority — the charter's §4.1 (nine relations as
        # APPENDIX P279N grew it) and §4.2's word table. Answers from
        # `teacher_replay_preparation_service.read_preparation`. Fields derived
        # from `classroom_replay_teacher_read`, the nearest measured template;
        # it differs only in its authority dependency, because this phase reads
        # Artifact and Media state where that one may not.
        capabilities=(
            "teacher_studio_read",
            "teacher_content_read",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            'TeacherEntryUser+classroom_access_authority+backend_recording_artifact_authority+canonical_media_authority'
        ),
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("GET", "/studio/classrooms/{classroom_id}/replays"),
        ],
        route_group="classroom_replay_teacher_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_studio_read",
            "teacher_content_read",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+classroom_access_authority+backend_gathering_replay_authority",
        runtime_posture_decisions=TEACHER_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/studio/classrooms/{classroom_id}/replays"),
        ],
        route_group="classroom_replay_publication",
        contract_owner="contracts/README.md",
        capabilities=("legacy_fail_closed",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+classroom_access_authority+rp1_legacy_quarantine",
        runtime_posture_decisions=QUARANTINED_LEGACY_SURFACE_POSTURE,
        record_semantic="quarantined_legacy_surface",
    ),
    *_records(
        [
            (
                "POST",
                "/studio/classrooms/{classroom_id}/replays/{replay_id}/publish",
            ),
            # Moved here from `classroom_replay_publication` when §4.8's lift was
            # booked in the registry: both run through the same
            # `_studio_replay_decision` as `publish`, both mutate Replay state
            # through Replay Authority's own decisions, and both carry
            # `TeacherEntryUser` as their only dependency.
            (
                "POST",
                "/studio/classrooms/{classroom_id}/replays/{replay_id}/hide",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/replays/{replay_id}/archive",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/replays/{replay_id}/remove",
            ),
        ],
        route_group="classroom_replay_teacher_decision",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_teacher_mutation",
            "teacher_studio_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+classroom_access_authority+backend_gathering_replay_authority",
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("GET", "/studio/classrooms/{classroom_id}/conversation"),
        ],
        route_group="classroom_conversation_teacher_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_read_projection",
            "teacher_studio_read",
            "teacher_content_read",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "protected_content_read",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+classroom_access_authority+classroom_conversation_authority",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/studio/classrooms/{classroom_id}/conversation/messages"),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/conversation/messages/{message_id}/hide",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/conversation/messages/{message_id}/restore",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/conversation/messages/{message_id}/redact",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/conversation/messages/{message_id}/pin",
            ),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/conversation/messages/{message_id}/unpin",
            ),
        ],
        route_group="classroom_conversation_teacher_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_conversation_mutation",
            "classroom_teacher_mutation",
            "teacher_studio_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "moderation_or_attendance",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser+classroom_access_authority+classroom_conversation_authority",
        runtime_posture_decisions=MODERATION_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/studio/classrooms/{classroom_id}/notifications"),
        ],
        route_group="teacher_classroom_notification_intent_read",
        contract_owner="contracts/README.md",
        capabilities=(
            "teacher_studio_read",
            "teacher_content_read",
            "notification_read",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "protected_content_read",
            "notification_delivery",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            "TeacherEntryUser+classroom_access_authority+"
            "teacher_classroom_notification_intent_authority+notification_preference_authority"
        ),
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/studio/classrooms/{classroom_id}/notifications"),
            (
                "POST",
                "/studio/classrooms/{classroom_id}/notifications/{intent_id}/cancel",
            ),
        ],
        route_group="teacher_classroom_notification_intent_mutation",
        contract_owner="contracts/README.md",
        capabilities=(
            "classroom_teacher_mutation",
            "teacher_classroom_notification_intent_mutation",
            "teacher_studio_mutation",
            "notification_mutation",
        ),
        risk_categories=(
            "privileged_teacher",
            "classroom_runtime",
            "notification_delivery",
            "write_capable",
        ),
        auth_boundary="teacher_entry",
        authority_dependency=(
            "TeacherEntryUser+classroom_access_authority+"
            "teacher_classroom_notification_intent_authority+"
            "notification_preference_authority+notification_authority"
        ),
        runtime_posture_decisions=CLASSROOM_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/studio/seminars"),
            ("POST", "/studio/seminars"),
            ("GET", "/studio/seminars/{seminar_id}"),
            ("POST", "/studio/seminars/{seminar_id}/attendees"),
            ("DELETE", "/studio/seminars/{seminar_id}/attendees/{user_id}"),
            ("PATCH", "/studio/seminars/{seminar_id}"),
            ("POST", "/studio/seminars/{seminar_id}/cancel"),
            ("POST", "/studio/seminars/{seminar_id}/publish"),
            ("POST", "/studio/seminars/{seminar_id}/recordings/reserve"),
            ("POST", "/studio/seminars/{seminar_id}/sessions/start"),
            ("POST", "/studio/seminars/{seminar_id}/sessions/{session_id}/end"),
        ],
        route_group="disabled_studio_seminars",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
    ),
    *_records(
        [
            ("POST", "/credentials/visibility"),
        ],
        route_group="credential_visibility_write",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/credentials/verify/{credential_number}"),
        ],
        route_group="public_credential_verification",
        contract_owner="contracts/README.md",
        capabilities=("public_discovery_read",),
        risk_categories=("public_read",),
        auth_boundary="public",
        authority_dependency="none",
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
    ),
    *_records(
        [
            ("GET", "/community/profiles/{user_id}/window"),
        ],
        route_group="public_profile_window_read",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
    ),
    # DPP-M01/M03 adopted C2/C3 route identities; no M04+ endpoints.
    *_records(
        [('GET', '/studio/course-families/{family_id}/diploma-requirements'), ('PUT', '/studio/course-families/{family_id}/diploma-requirements/draft'), ('POST', '/studio/course-families/{family_id}/diploma-requirements/publish')],
        route_group='studio_assessment_authoring',
        contract_owner='contracts/README.md',
        capabilities=('studio_content_write',),
        risk_categories=('write_capable',),
        auth_boundary='teacher_entry',
        authority_dependency='TeacherEntryUser',
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [('GET', '/course-families/{family_id}/diploma-requirements'), ('GET', '/course-families/{family_id}/qualification-rounds/{round_ref}/requirements'), ('GET', '/course-families/{family_id}/diploma-restart-context')],
        route_group='learner_assessment_read',
        contract_owner='contracts/README.md',
        capabilities=('protected_course_read',),
        risk_categories=('protected_content_read',),
        auth_boundary='app_entry',
        authority_dependency='AppEntryUser',
        runtime_posture_decisions=AUTH_READ_POSTURE,
    ),
    *_records(
        [('GET', '/practice/families/{family_id}/rounds/{round_ref}'), ('GET', '/practice/profile/contact'), ('GET', '/practice/families/{family_id}/rounds/{round_ref}/links/current'), ('GET', '/practice/invitations/{token}'), ('GET', '/practice/families/{family_id}/rounds/{round_ref}/slots'), ('GET', '/practice/bookings/{booking_ref}'), ('GET', '/practice/bookings'), ('GET', '/practice/commands/{command_id}')],
        route_group='practice_member_read',
        contract_owner='contracts/README.md',
        capabilities=('practice_member_read',),
        risk_categories=('auth_read_filtered',),
        auth_boundary='app_entry',
        authority_dependency='AppEntryUser',
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [('PUT', '/practice/profile/contact'), ('POST', '/practice/families/{family_id}/rounds/{round_ref}/links'), ('POST', '/practice/links/{link_ref}/revoke'), ('POST', '/practice/families/{family_id}/rounds/{round_ref}/slots'), ('POST', '/practice/slots/{slot_ref}/withdraw')],
        route_group='practice_provider_write',
        contract_owner='contracts/README.md',
        capabilities=('practice_provider_write',),
        risk_categories=('write_capable',),
        auth_boundary='app_entry',
        authority_dependency='AppEntryUser',
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [('POST', '/practice/invitations/{token}/bookings'), ('POST', '/practice/bookings/{booking_ref}/cancel')],
        route_group='practice_booking_write',
        contract_owner='contracts/README.md',
        capabilities=('practice_booking_write',),
        risk_categories=('write_capable',),
        auth_boundary='app_entry',
        authority_dependency='AppEntryUser',
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [('GET', '/practice/bookings/{booking_ref}/response'), ('GET', '/practice/response-receipts/{receipt_ref}')],
        route_group='practice_recipient_read',
        contract_owner='contracts/README.md',
        capabilities=('practice_recipient_read',), risk_categories=('auth_read_filtered',),
        auth_boundary='app_entry', authority_dependency='AppEntryUser',
        runtime_posture_decisions=AUTH_READ_POSTURE, response_filter_required=True,
    ),
    *_records(
        [('POST', '/practice/bookings/{booking_ref}/responses'), ('POST', '/practice/responses/{response_ref}/corrections')],
        route_group='practice_recipient_write',
        contract_owner='contracts/README.md',
        capabilities=('practice_recipient_write',), risk_categories=('write_capable',),
        auth_boundary='app_entry', authority_dependency='AppEntryUser',
        runtime_posture_decisions=WRITE_POSTURE, response_filter_required=False,
    ),
    *_records(
        [('GET', '/practice/bookings/{booking_ref}/reflection')],
        route_group='practice_reflection_read',
        contract_owner='contracts/README.md',
        capabilities=('practice_reflection_read',), risk_categories=('auth_read_filtered',),
        auth_boundary='app_entry', authority_dependency='AppEntryUser',
        runtime_posture_decisions=AUTH_READ_POSTURE, response_filter_required=True,
    ),
    *_records(
        [('POST', '/practice/bookings/{booking_ref}/reflection/versions')],
        route_group='practice_reflection_write',
        contract_owner='contracts/README.md',
        capabilities=('practice_reflection_write',), risk_categories=('write_capable',),
        auth_boundary='app_entry', authority_dependency='AppEntryUser',
        runtime_posture_decisions=WRITE_POSTURE, response_filter_required=False,
    ),
    *_records(
        [('GET', '/studio/course-families/{family_id}/practice'), ('GET', '/studio/course-families/{family_id}/practice/bookings/{booking_ref}/reflection')],
        route_group='practice_teacher_read',
        contract_owner='contracts/README.md',
        capabilities=('practice_teacher_read',), risk_categories=('privileged_teacher', 'protected_content_read'),
        auth_boundary='teacher_entry', authority_dependency='TeacherEntryUser',
        runtime_posture_decisions=TEACHER_POSTURE, response_filter_required=True,
    ),
    _record(
        "GET", "/practice/report-access/cases/{case_ref}/reports/{report_ref}/revisions/{revision_ref}",
        route_group="practice_report_staff_read",
        contract_owner="contracts/README.md",
        capabilities=("practice_report_staff_read",),
        risk_categories=("auth_read_filtered", "protected_content_read"),
        auth_boundary="app_entry", authority_dependency="AppEntryUser",
        runtime_posture_decisions=STAFF_REPORT_READ_POSTURE,
        response_filter_required=True,
        authority_metadata=(
            AuthorityMetadata("auth_gate", "app_entry", "pre_handler_dependency", "route_authority_gate"),
            AuthorityMetadata("auth_gate", "practice_report_staff_reader", "inside_handler_or_service", "route_authority_gate"),
        ),
    ),
    # DPP-PRACTICE-TEACHER-THRESHOLD-AMENDMENT-v1: the family teacher's explicit approval of a
    # learner's practice, and Aveli's read of failed sessions across every family.
    *_records(
        [('POST', '/studio/course-families/{family_id}/practice/rounds/{round_ref}/approval')],
        route_group='practice_teacher_approval',
        contract_owner='contracts/README.md',
        capabilities=('studio_content_write',),
        risk_categories=('privileged_teacher', 'write_capable'),
        auth_boundary='teacher_entry',
        authority_dependency='TeacherEntryUser',
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    _record(
        "GET", "/operator/practice/failed-sessions",
        route_group="practice_failed_sessions_read",
        contract_owner="contracts/README.md",
        capabilities=("practice_quality_read",),
        risk_categories=("privileged_admin", "auth_read_filtered"),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser",
        runtime_posture_decisions=ADMIN_POSTURE,
        response_filter_required=True,
        authority_metadata=(
            AuthorityMetadata("auth_gate", "admin_entry", "pre_handler_dependency", "route_authority_gate"),
        ),
    ),
    *(
        _record(
            "GET", template,
            route_group="practice_quality_read",
            contract_owner="contracts/README.md",
            capabilities=("practice_quality_read",),
            risk_categories=("privileged_admin", "auth_read_filtered"),
            auth_boundary="admin_entry",
            authority_dependency="AdminEntryUser+practice_quality_reader_grant",
            runtime_posture_decisions=ADMIN_POSTURE,
            response_filter_required=True,
            authority_metadata=(
                AuthorityMetadata("auth_gate", "admin_entry", "pre_handler_dependency", "route_authority_gate"),
                AuthorityMetadata("auth_gate", "practice_quality_reader_grant", "inside_handler_or_service", "route_authority_gate"),
            ),
        )
        for template in ("/operator/practice/quality", "/operator/practice/quality/{quality_ref}")
    ),
    *_records(
        [('GET', '/practice/presentation-texts')],
        route_group='practice_presentation_text_read',
        contract_owner='contracts/README.md',
        capabilities=('public_discovery_read',),
        risk_categories=('public_read',),
        auth_boundary='public',
        authority_dependency='none',
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
    ),
    *_records(
        [('GET', '/studio/course-families/{family_id}/practice-materials'), ('GET', '/studio/course-families/{family_id}/practice-materials/{material_ref}'), ('GET', '/studio/course-families/{family_id}/practice-materials/{material_ref}/content')],
        route_group='practice_material_studio_read',
        contract_owner='contracts/README.md',
        capabilities=('teacher_media_authoring',),
        risk_categories=('privileged_teacher', 'protected_content_read'),
        auth_boundary='teacher_entry',
        authority_dependency='TeacherEntryUser',
        runtime_posture_decisions=TEACHER_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [('POST', '/studio/course-families/{family_id}/practice-materials/pdf-uploads')],
        route_group='practice_material_upload_init',
        contract_owner='contracts/README.md',
        capabilities=('teacher_media_authoring', 'media_upload_init'),
        risk_categories=('privileged_teacher', 'upload_or_media_mutation', 'write_capable'),
        auth_boundary='teacher_entry',
        authority_dependency='TeacherEntryUser',
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [('PUT', '/studio/course-families/{family_id}/practice-materials/pdf-uploads/{media_asset_id}/bytes')],
        route_group='practice_material_upload_bytes',
        contract_owner='contracts/README.md',
        capabilities=('teacher_media_authoring', 'media_upload_bytes'),
        risk_categories=('privileged_teacher', 'upload_or_media_mutation', 'write_capable'),
        auth_boundary='teacher_entry',
        authority_dependency='TeacherEntryUser',
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [('POST', '/studio/course-families/{family_id}/practice-materials/pdf-uploads/{media_asset_id}/complete')],
        route_group='practice_material_upload_complete',
        contract_owner='contracts/README.md',
        capabilities=('teacher_media_authoring', 'media_upload_completion'),
        risk_categories=('privileged_teacher', 'upload_or_media_mutation', 'write_capable'),
        auth_boundary='teacher_entry',
        authority_dependency='TeacherEntryUser',
        runtime_posture_decisions=UPLOAD_POSTURE,
    ),
    *_records(
        [('GET', '/studio/course-families/{family_id}/practice-materials/pdf-uploads/{media_asset_id}')],
        route_group='practice_material_upload_status',
        contract_owner='contracts/README.md',
        capabilities=('teacher_media_authoring', 'media_upload_status_read'),
        risk_categories=('privileged_teacher', 'upload_or_media_read', 'auth_read_filtered'),
        auth_boundary='teacher_entry',
        authority_dependency='TeacherEntryUser',
        runtime_posture_decisions=TEACHER_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [('POST', '/studio/course-families/{family_id}/practice-materials/pdf-revisions')],
        route_group='practice_material_register',
        contract_owner='contracts/README.md',
        capabilities=('teacher_media_authoring',),
        risk_categories=('privileged_teacher', 'upload_or_media_mutation', 'write_capable'),
        auth_boundary='teacher_entry',
        authority_dependency='TeacherEntryUser',
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [('GET', '/course-families/{family_id}/qualification-rounds/{round_ref}/practice-materials/{material_ref}'), ('GET', '/course-families/{family_id}/qualification-rounds/{round_ref}/practice-materials/{material_ref}/content'), ('GET', '/course-families/{family_id}/diploma-requirements/practice-materials/{material_ref}'), ('GET', '/course-families/{family_id}/diploma-requirements/practice-materials/{material_ref}/content')],
        route_group='practice_material_learner_read',
        contract_owner='contracts/README.md',
        capabilities=('protected_course_read',),
        risk_categories=('protected_content_read',),
        auth_boundary='app_entry',
        authority_dependency='AppEntryUser',
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    # T-G01 candidate: learner reads/writes (ACS01 §1/§7, ACA01 §4.4).
    # ACS01's protected-content read uses approved `protected_course_read`,
    # retaining its exact `protected_content_read` risk and AppEntryUser boundary.
    # Attempt writes keep their separately approved mutation capability.
    *_records(
        [
            ("GET", "/courses/{course_id}/assessments"),
            ("GET", "/course-families/{family_id}/diploma-gate"),
            ("GET", "/course-families/{family_id}/diploma-attempt-state"),
            ("GET", "/assessments/attempts/{attempt_id}"),
            ("GET", "/assessments/attempts/{attempt_id}/qualification-recovery"),
            ("GET", "/assessments/{assessment_id}/context"),
        ],
        route_group="learner_assessment_read",
        contract_owner="contracts/README.md",
        capabilities=("protected_course_read",),
        risk_categories=("protected_content_read",),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=AUTH_READ_POSTURE,
    ),
    *_records(
        [("GET", "/assessments/presentation-texts")],
        route_group="assessment_presentation_text_read",
        contract_owner="contracts/README.md",
        capabilities=("public_discovery_read",),
        risk_categories=("public_read",),
        auth_boundary="public",
        authority_dependency="none",
        runtime_posture_decisions=PUBLIC_READ_POSTURE,
        pre_body_hard_deny=False,
    ),
    *_records(
        [
            ("POST", "/assessments/{assessment_id}/attempts"),
            ("POST", "/assessments/attempts/{attempt_id}/submit"),
            ("POST", "/assessments/attempts/{attempt_id}/cancel"),
            ("POST", "/assessments/attempts/{attempt_id}/qualification-recovery"),
        ],
        route_group="learner_assessment_attempt",
        contract_owner="contracts/README.md",
        capabilities=("assessment_attempt_mutation",),
        risk_categories=("write_capable", "protected_content_read"),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [
            ("GET", "/studio/courses/{course_id}/assessments"),
            ("POST", "/studio/courses/{course_id}/assessment-generation-runs"),
            ("GET", "/studio/assessment-generation-runs/{run_id}"),
            ("PUT", "/studio/assessments/{assessment_id}"),
            ("GET", "/studio/assessments/{assessment_id}/draft/questions"),
            ("PUT", "/studio/assessments/{assessment_id}/draft/questions"),
            ("PUT", "/studio/assessments/{assessment_id}/draft/questions/{question_id}"),
            ("POST", "/studio/assessments/{assessment_id}/draft/questions/{question_id}/approve"),
            ("POST", "/studio/assessments/{assessment_id}/draft/questions/{question_id}/reject"),
            ("POST", "/studio/assessments/{assessment_id}/draft/questions/{question_id}/regenerate"),
            ("POST", "/studio/assessments/{assessment_id}/publish"),
            ("POST", "/studio/assessments/{assessment_id}/draft/review-submissions"),
            ("POST", "/studio/assessments/{assessment_id}/review-submissions/{submission_id}/withdraw"),
            ("PUT", "/studio/course-families/{family_id}/credential-definition"),
            ("GET", "/studio/course-families/{family_id}/diploma-overview"),
            ("GET", "/studio/course-families/{family_id}/credential-results"),
            ("POST", "/studio/courses/{course_id}/assessment-step"),
            ("DELETE", "/studio/assessments/{assessment_id}"),
            ("POST", "/studio/assessments/{assessment_id}/versions"),
        ],
        route_group="studio_assessment_authoring",
        contract_owner="contracts/README.md",
        capabilities=("studio_content_write",),
        risk_categories=("write_capable",),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=TEACHER_POSTURE,
    ),
    *_records(
        [
            ("POST", "/operator/assessments/{assessment_id}/versions/{version}/approve"),
            ("POST", "/operator/assessments/{assessment_id}/review-submissions/{submission_id}/return"),
            ("POST", "/operator/course-families/{family_id}/credential-definition/approve-title"),
            ("GET", "/operator/assessments/aveli-quality-assurance/draft/questions"),
            ("PUT", "/operator/assessments/aveli-quality-assurance/draft/questions"),
            ("POST", "/operator/assessments/aveli-quality-assurance/publish"),
        ],
        route_group="operator_assessment_approval",
        contract_owner="contracts/README.md",
        capabilities=("operator_write",),
        risk_categories=("write_capable",),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser",
        runtime_posture_decisions=ADMIN_POSTURE,
    ),
    *_records(
        [
            ("GET", "/operator/assessments"),
            ("GET", "/operator/assessments/{assessment_id}/versions/{version}"),
        ],
        route_group="operator_assessment_read",
        contract_owner="contracts/README.md",
        capabilities=("admin_read",),
        risk_categories=("privileged_admin", "protected_content_read"),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser",
        runtime_posture_decisions=AUTH_READ_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("GET", "/studio/lessons/{lesson_id}/media"),
            ("GET", "/studio/media/{media_id}"),
        ],
        route_group="legacy_studio_media",
        contract_owner="contracts/README.md",
        capabilities=("legacy_fail_closed",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="teacher_entry",
        authority_dependency="TeacherEntryUser",
        runtime_posture_decisions=LEGACY_SURFACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("GET", "/pro/me"), ("GET", "/pro/application-terms/current"), ("GET", "/pro/commands/{command_id}")],
        route_group="pro_member_read",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("POST", "/pro/presentations"), ("POST", "/pro/answers"), ("POST", "/pro/applications/{application_ref}/submissions")],
        route_group="pro_member_write",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
    ),
    *_records(
        [("GET", "/pro/presentation-texts")],
        route_group="pro_presentation_text_read",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="public",
        authority_dependency="none",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
        pre_body_hard_deny=False,
    ),
    *(
        _record(
            method, template,
            route_group="pro_review_read",
            contract_owner="contracts/README.md",
            capabilities=("disabled_surface",),
            risk_categories=("disabled_or_legacy_fail_closed",),
            auth_boundary="admin_entry",
            authority_dependency="AdminEntryUser",
            runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
            response_filter_required=True,
            authority_metadata=(
                AuthorityMetadata("auth_gate", "admin_entry", "pre_handler_dependency", "route_authority_gate"),
                AuthorityMetadata("auth_gate", "pro_reviewer_authority", "inside_handler_or_service", "route_authority_gate"),
            ),
        )
        for method, template in (
            ("GET", "/operator/pro/accounts"),
            ("GET", "/operator/pro/accounts/{subject_ref}"),
        )
    ),
    # DPP-C4-PRO-REVIEW-AUTHORITY-AMENDMENT-v1: application reads and decisions are open to a
    # signed-in member; the handler admits only the special grant, the applicant's course
    # teacher or a diploma holder in the applicant's family, on every request.
    *(
        _record(
            method, template,
            route_group=route_group,
            contract_owner="contracts/README.md",
            capabilities=("disabled_surface",),
            risk_categories=("disabled_or_legacy_fail_closed",),
            auth_boundary="app_entry",
            authority_dependency="AppEntryUser",
            runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
            response_filter_required=route_group == "pro_review_read",
            authority_metadata=(
                AuthorityMetadata("auth_gate", "app_entry", "pre_handler_dependency", "route_authority_gate"),
                AuthorityMetadata("auth_gate", "pro_reviewer_authority", "inside_handler_or_service", "route_authority_gate"),
            ),
        )
        for route_group, method, template in (
            ("pro_review_read", "GET", "/operator/pro/applications"),
            ("pro_review_read", "GET", "/operator/pro/applications/{application_ref}"),
            ("pro_review_read", "GET", "/operator/pro/commands/{command_id}"),
            ("pro_review_write", "POST", "/operator/pro/applications/{application_ref}/decisions"),
        )
    ),
    *(
        _record(
            method, template,
            route_group="pro_review_write",
            contract_owner="contracts/README.md",
            capabilities=("disabled_surface",),
            risk_categories=("disabled_or_legacy_fail_closed",),
            auth_boundary="admin_entry",
            authority_dependency="AdminEntryUser",
            runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
            authority_metadata=(
                AuthorityMetadata("auth_gate", "admin_entry", "pre_handler_dependency", "route_authority_gate"),
                AuthorityMetadata("auth_gate", "pro_reviewer_authority", "inside_handler_or_service", "route_authority_gate"),
            ),
        )
        for method, template in (
            ("POST", "/operator/pro/accounts/{subject_ref}/suspensions"),
            ("POST", "/operator/pro/accounts/{subject_ref}/reinstatement-decisions"),
        )
    ),
    *_records(
        [("GET", "/connect-account/me"), ("GET", "/connect-account/commands/{command_id}")],
        route_group="connect_member_read",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [
            ("POST", "/connect-account/teacher-requests"),
            ("POST", "/connect-account/onboarding-links"),
            ("POST", "/connect-account/status-refreshes"),
            ("POST", "/connect-account/closure-requests"),
            ("POST", "/connect-account/closure-request-withdrawals"),
        ],
        route_group="connect_member_write",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
    ),
    *_records(
        [("GET", "/api/company-sessions"), ("GET", "/api/company-sessions/orders/{order_id}/contact"),
         ("GET", "/api/company-sessions/orders/{order_id}/preparation"),
         ("GET", "/api/company-sessions/orders/{order_id}/performer-details")],
        route_group="company_session_calendar",
        contract_owner="contracts/README.md",
        capabilities=("commerce_checkout_recovery",), risk_categories=("purchase_or_billing",),
        auth_boundary="current_user", authority_dependency="CurrentUser",
        runtime_posture_decisions=AUTH_BASELINE_POSTURE, response_filter_required=True,
    ),
    *_records(
        [("POST", "/api/company-sessions/offers"), ("POST", "/api/company-sessions/offers/{revision_id}/publish"),
         ("POST", "/api/company-sessions/offers/{revision_id}/edit"), ("POST", "/api/company-sessions/offers/{revision_id}/remove"),
         ("POST", "/api/company-sessions/breaks"), ("POST", "/api/company-sessions/breaks/{break_id}/withdraw"),
         ("POST", "/api/company-sessions/breaks/{break_id}/edit"),
         ("POST", "/api/company-sessions/passes"), ("POST", "/api/company-sessions/passes/preview"),
         ("POST", "/api/company-sessions/passes/withdraw"),
         ("POST", "/api/company-sessions/offers/{revision_id}/availability"),
         ("POST", "/api/company-sessions/offers/{revision_id}/availability/preview"),
         ("POST", "/api/company-sessions/availability/{window_id}/withdraw"),
         ("POST", "/api/company-sessions/slots/{slot_id}/withdraw")],
        route_group="company_session_administration",
        contract_owner="contracts/README.md",
        capabilities=("commerce_billing_lifecycle",), risk_categories=("write_capable",),
        auth_boundary="current_user", authority_dependency="CurrentUser+company_session_performer_allowed",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    *_records(
        [("POST", "/api/company-sessions/checkout")],
        route_group="company_session_checkout",
        contract_owner="contracts/README.md",
        capabilities=("commerce_purchase_initiation",), risk_categories=("purchase_or_billing","write_capable"),
        auth_boundary="current_user", authority_dependency="CurrentUser+company_session_checkout",
        runtime_posture_decisions=PURCHASE_POSTURE,
    ),
    *_records(
        [("POST", "/api/company-sessions/orders/{order_id}/actions"), ("POST", "/api/company-sessions/orders/{order_id}/contact"), ("POST", "/api/company-sessions/orders/{order_id}/preparation")],
        route_group="company_session_contract_rights",
        contract_owner="contracts/README.md",
        capabilities=("commerce_billing_lifecycle",), risk_categories=("billing_lifecycle","write_capable"),
        auth_boundary="current_user", authority_dependency="CurrentUser+company_session_rights",
        runtime_posture_decisions=WRITE_POSTURE,
    ),
    # DPP-TS03: teacher-sold sessions (slot 0205), mounted dark like the Connect groups.
    *_records(
        [("GET", "/teacher-sessions/open"), ("GET", "/teacher-sessions/mine"),
         ("GET", "/teacher-bookings/mine"), ("GET", "/teacher-bookings/sold"),
         ("GET", "/teacher-sessions/seller-terms"), ("GET", "/teacher-sessions/buyer-terms"),
         ("GET", "/teacher-sessions/seller-families"),
         ("GET", "/teacher-sessions/scheduling"),
         ("GET", "/teacher-sessions/scheduling/open")],
        route_group="teacher_sessions_read",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("POST", "/teacher-sessions"), ("POST", "/teacher-sessions/slots/{slot_id}/withdrawals"),
         ("POST", "/teacher-sessions/slots/{slot_id}/reservations"),
         ("POST", "/teacher-sessions/reservations/{reservation_id}/releases"),
         ("POST", "/teacher-sessions/reservations/{reservation_id}/checkouts"),
         ("POST", "/teacher-sessions/seller-terms/acceptances"),
         ("POST", "/teacher-sessions/scheduling/offers"),
         ("POST", "/teacher-sessions/scheduling/offers/{offer_id}/edit"),
         ("POST", "/teacher-sessions/scheduling/offers/{offer_id}/remove"),
         ("POST", "/teacher-sessions/scheduling/offers/{offer_id}/availability/preview"),
         ("POST", "/teacher-sessions/scheduling/offers/{offer_id}/availability"),
         ("POST", "/teacher-sessions/scheduling/availability/{window_id}/withdraw"),
         ("POST", "/teacher-sessions/scheduling/breaks"),
         ("POST", "/teacher-sessions/scheduling/breaks/{break_id}/edit"),
         ("POST", "/teacher-sessions/scheduling/breaks/{break_id}/withdraw"),
         ("POST", "/teacher-sessions/scheduling/reservations"),
        ],
        route_group="teacher_sessions_write",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
    ),
    # DPP-SALJARLISTA: C6 reads/own choice/privacy remain independently dark.
    *_records(
        [("GET", "/marketplace/sellers"),
         ("GET", "/marketplace/sellers/{seller_ref}"),
         ("GET", "/marketplace/sellers/{seller_ref}/sessions/{session_ref}/options"),
         ("GET", "/marketplace/me/listing-choice")],
        route_group="marketplace_session_member_read",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser+active_marketplace_membership",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("PUT", "/marketplace/me/listing-choice")],
        route_group="marketplace_session_member_write",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser+active_marketplace_membership+own_listing_choice",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
    ),
    *_records(
        [("POST", "/marketplace/me/listing-choice/withdrawals")],
        route_group="marketplace_session_privacy_withdraw",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser+own_listing_choice",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
    ),
    *_records(
        [("GET", "/marketplace/me/listing-choice/export")],
        route_group="marketplace_session_privacy_withdraw",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser+active_own_listing_identity",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("GET", "/marketplace/texts")],
        route_group="marketplace_session_privacy_withdraw",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="current_user",
        authority_dependency="CurrentUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
        pre_body_hard_deny=False,
        response_filter_required=True,
    ),
    # DPP-TS04: a paid booking's money commands before transfer (slot 0207), mounted dark.
    *_records(
        [("GET", "/session-bookings/{booking_ref}"),
         ("GET", "/session-money/fee-invoices"),
         ("GET", "/session-money/fee-invoices/{invoice_id}"),
         ("GET", "/session-money/statements/{month}")],
        route_group="session_money_member_read",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("POST", "/session-bookings/{booking_ref}/confirmations"),
         ("POST", "/session-bookings/{booking_ref}/objections"),
         ("POST", "/session-bookings/{booking_ref}/objection-withdrawals"),
         ("POST", "/session-bookings/{booking_ref}/cancellations"),
         ("POST", "/session-bookings/{booking_ref}/not-held-reports"),
         ("POST", "/session-bookings/{booking_ref}/withdrawals"),
         ("POST", "/session-bookings/{booking_ref}/early-starts")],
        route_group="session_money_member_write",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
    ),
    *_records(
        [("GET", "/operator/session-money/cases"),
         ("POST", "/operator/session-money/cases/{case_ref}/decisions"),
         ("POST", "/operator/session-money/bookings/{booking_ref}/reruns"),
         ("POST", "/operator/session-money/bookings/{booking_ref}/debt-write-offs"),
         ("POST", "/operator/session-money/vat-basis"),
         ("GET", "/operator/session-money/ledger/{month}"),
         ("GET", "/operator/session-money/bookings/{booking_ref}"),
         ("POST", "/operator/session-money/bookings/{booking_ref}/error-recoveries")],
        route_group="session_money_operator",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="admin_entry",
        authority_dependency="AdminEntryUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("GET", "/marketplace-calendar")],
        route_group="marketplace_calendar_read",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="app_entry",
        authority_dependency="AppEntryUser",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
        response_filter_required=True,
    ),
    *_records(
        [("GET", "/connect-account/texts")],
        route_group="connect_text_bootstrap",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="public",
        authority_dependency="none",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
        pre_body_hard_deny=False,
    ),
    *(
        _record(
            method, template,
            route_group="connect_operator_read",
            contract_owner="contracts/README.md",
            capabilities=("disabled_surface",),
            risk_categories=("disabled_or_legacy_fail_closed",),
            auth_boundary="app_entry",
            authority_dependency="AppEntryUser",
            runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
            response_filter_required=True,
            authority_metadata=(
                AuthorityMetadata("auth_gate", "app_entry", "pre_handler_dependency", "route_authority_gate"),
                AuthorityMetadata("auth_gate", ("connect_account_decision_authority" if template.endswith("/commands/{command_id}")
                                               else "connect_account_read_authority"), "inside_handler_or_service", "route_authority_gate"),
            ),
        )
        for method, template in (
            ("GET", "/operator/connect-accounts"),
            ("GET", "/operator/connect-accounts/{subject_ref}"),
            ("GET", "/operator/connect-accounts/commands/{command_id}"),
        )
    ),
    *(
        _record(
            method, template,
            route_group="connect_operator_write",
            contract_owner="contracts/README.md",
            capabilities=("disabled_surface",),
            risk_categories=("disabled_or_legacy_fail_closed",),
            auth_boundary="app_entry",
            authority_dependency="AppEntryUser",
            runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
            authority_metadata=(
                AuthorityMetadata("auth_gate", "app_entry", "pre_handler_dependency", "route_authority_gate"),
                AuthorityMetadata("auth_gate", "connect_account_decision_authority", "inside_handler_or_service", "route_authority_gate"),
            ),
        )
        for method, template in (
            ("POST", "/operator/connect-accounts/{subject_ref}/creation-resumptions"),
            ("POST", "/operator/connect-accounts/{subject_ref}/reviews"),
            ("POST", "/operator/connect-accounts/{subject_ref}/closure-decisions"),
        )
    ),
    *_records(
        [("POST", "/api/stripe/sessions/webhook")],
        route_group="session_money_webhook",
        contract_owner="contracts/README.md",
        capabilities=("commerce_webhook_settlement",),
        risk_categories=("webhook_or_system", "marketplace_or_creator_commerce"),
        auth_boundary="webhook_signature",
        authority_dependency="stripe_session_money_signature",
        runtime_posture_decisions=WEBHOOK_POSTURE,
        response_filter_required=False,
    ),
    *_records(
        [("POST", "/api/stripe/accounts/webhook")],
        route_group="connect_account_webhook",
        contract_owner="contracts/README.md",
        capabilities=("disabled_surface",),
        risk_categories=("disabled_or_legacy_fail_closed",),
        auth_boundary="webhook_signature",
        authority_dependency="stripe_connect_account_signature+connect_account_event_journal",
        runtime_posture_decisions=DISABLED_SURFACE_POSTURE,
        response_filter_required=False,
    ),
)

_REGISTRY: dict[RouteKey, CapabilityRouteClassification] = {}
for _classification in _ALL_RECORDS:
    _key = _classification.route_key
    if _key in _REGISTRY:
        raise ValueError(f"Duplicate capability route classification for {_key!r}")
    _REGISTRY[_key] = _classification

CAPABILITY_ROUTE_REGISTRY: Mapping[RouteKey, CapabilityRouteClassification] = (
    MappingProxyType(_REGISTRY)
)
