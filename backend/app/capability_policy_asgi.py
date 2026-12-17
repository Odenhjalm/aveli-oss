from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
import hashlib
from typing import Any
from urllib.parse import unquote

from .capability_policy import (
    APPROVED_CAPABILITY_POLICY_RUNTIME_POSTURES,
    DENY,
    PASS_THROUGH_NO_DECISION,
    CapabilityPolicyEvaluationInput,
    CapabilityPolicyRecordView,
    evaluate_capability_policy,
)
from .capability_route_registry import (
    CAPABILITY_ROUTE_REGISTRY,
    REGISTRY_VERSION,
    WEBSOCKET_ROUTE_METHOD,
    CapabilityRouteClassification,
    lookup_capability_route_classification,
    lookup_static_mount_surface_classification,
)


Scope = Mapping[str, Any]
Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
AsgiApp = Callable[[Scope, Receive, Send], Awaitable[None]]
ObservabilitySink = Callable[[dict[str, Any]], None]

DENIAL_RESPONSE_BODY = b'{"detail":"forbidden"}'
DENIAL_RESPONSE_STATUS = 403
DENIAL_WEBSOCKET_CLOSE_CODE = 1008
SCOPE_TYPE_HTTP = "http"
SCOPE_TYPE_WEBSOCKET = "websocket"
# The only scope types the capability policy evaluates. Every other scope type
# (lifespan and anything else) is passed through untouched, exactly as before.
EVALUATED_SCOPE_TYPES = frozenset({SCOPE_TYPE_HTTP, SCOPE_TYPE_WEBSOCKET})
CAPABILITY_POLICY_MOUNT_MODE_OFF = "off"
CAPABILITY_POLICY_MOUNT_MODE_SHADOW = "shadow"
CAPABILITY_POLICY_MOUNT_MODE_ENFORCE = "enforce"
CAPABILITY_POLICY_DEFAULT_MOUNT_MODE = CAPABILITY_POLICY_MOUNT_MODE_OFF
CAPABILITY_POLICY_ENABLED_MOUNT_MODES = frozenset(
    {
        CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    }
)
CAPABILITY_POLICY_MOUNT_MODES = frozenset(
    {
        CAPABILITY_POLICY_MOUNT_MODE_OFF,
        *CAPABILITY_POLICY_ENABLED_MOUNT_MODES,
    }
)
CAPABILITY_POLICY_TELEMETRY_MODE_OFF = "off"
CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC = "safe_sync"
CAPABILITY_POLICY_DEFAULT_TELEMETRY_MODE = CAPABILITY_POLICY_TELEMETRY_MODE_OFF
CAPABILITY_POLICY_TELEMETRY_MODES = frozenset(
    {
        CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
        CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC,
    }
)
CAPABILITY_POLICY_ADAPTER_VERSION = "capability_policy_asgi.v1"
CAPABILITY_POLICY_METADATA_TOKEN_FORBIDDEN_FRAGMENTS = (
    "user",
    "user_id",
    "db",
    "database",
    "database_id",
    "entitlement",
    "beta",
    "auth",
    "truth",
    "provider",
    "secret",
    "token",
    "cookie",
    "header",
    "email",
    "payload",
    "jws",
    "receipt",
    "checkout",
    "authorization",
    "bearer",
    "http:",
    "https:",
)
CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT = "shadow_no_mount"
CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT = "shadow_pre_mount"
CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED = "shadow_mounted"
CAPABILITY_POLICY_NO_MOUNT_REASON_MODE_OFF = "mode_off"
CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED = "readiness_blocked"
CAPABILITY_POLICY_NO_MOUNT_REASON_SELF_CHECK_EXCEPTION = "self_check_exception"
CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED = (
    "adapter_construction_failed"
)
CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE = "not_applicable"
CAPABILITY_POLICY_NO_MOUNT_REASONS = frozenset(
    {
        CAPABILITY_POLICY_NO_MOUNT_REASON_MODE_OFF,
        CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED,
        CAPABILITY_POLICY_NO_MOUNT_REASON_SELF_CHECK_EXCEPTION,
        CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,
        CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
    }
)
CAPABILITY_POLICY_STARTUP_POSTURE_FALLBACK = "untrusted"
CAPABILITY_POLICY_STARTUP_BLOCKER_REDACTED = "unsafe_blocker_redacted"
CAPABILITY_POLICY_STARTUP_BLOCKER_CODES = frozenset(
    {
        "route_order_snapshot_unavailable",
        "route_order_snapshot_mismatch",
        "static_surface_record_missing",
        "static_surface_middleware_ready",
        "not_middleware_ready_record_consumable",
        CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED,
        CAPABILITY_POLICY_NO_MOUNT_REASON_SELF_CHECK_EXCEPTION,
        CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,
        CAPABILITY_POLICY_STARTUP_BLOCKER_REDACTED,
    }
)
CAPABILITY_POLICY_SHADOW_OBSERVED_REASON_CODE = (
    "capability_policy_shadow_observed_no_runtime_effect"
)
CAPABILITY_POLICY_SHADOW_CANDIDATE_REASON_CODE = (
    "capability_policy_shadow_candidate_would_deny_no_runtime_effect"
)
CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER = (
    "ReadinessMiddleware",
    "LoggedCORSMiddleware",
    "RequestContextMiddleware",
    "CapabilityPolicyAsgiAdapter",
)
HLS_SEGMENT_ROUTE_TEMPLATE = (
    "/api/media/hls/{media_asset_id}/segment/{token}/{segment_name}"
)
INVITATION_ENTRY_ROUTE_TEMPLATE = "/invitations/{token}/entry"
INVITATION_ENTRY_ADJACENT_REDACTED_PATH = "/invitations/{token}/entry/..."
INVITE_TOKEN_ROUTE_TEMPLATE = "/invite/{token}"
INVITE_TOKEN_ADJACENT_REDACTED_PATH = "/invite/{token}/..."
SENSITIVE_PATH_TEMPLATE_MARKERS = ("{token}", "{case_ref}", "{report_ref}", "{revision_ref}", "{quality_ref}")
FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS = (
    ("POST", "/auth/invitations/{invitation_id}/accept"),
    ("POST", "/api/acquisition-intents/{acquisition_intent_id}/bind"),
    ("GET", "/credentials/verify/{credential_number}"),
    ("GET", "/community/profiles/{user_id}/window"),
    ("GET", "/invitations/{token}/entry"),
    ("POST", "/admin/users/{user_id}/grant-teacher-role"),
    ("POST", "/admin/users/{user_id}/revoke-teacher-role"),
    ("POST", "/admin/ops/e2e-trace-operators/{authority_id}/revoke"),
    ("POST", "/admin/ops/local-sandbox/e2e-traces/{trace_id}/cleanup"),
    ("POST", "/admin/ops/local-sandbox/e2e-traces/{trace_id}/verify-cleanup"),
    ("GET", "/admin/ops/e2e-traces/{trace_id}"),
    ("POST", "/admin/ops/e2e-traces/{trace_id}/cleanup"),
    ("POST", "/admin/ops/e2e-traces/{trace_id}/verify-cleanup"),
    ("POST", "/operator/commerce/family-offers/bindings/{binding_id}/rollout"),
    ("GET", "/operator/invitations/{invitation_id}/deliverability/evidence"),
    ("GET", "/operator/invitations/{invitation_id}/deliverability/audit-log"),
    ("GET", "/operator/users/{user_id}/invitation-memberships/{membership_id}/retirement/evidence"),
    ("GET", "/operator/users/{user_id}/invitation-memberships/{membership_id}/retirement/audit-log"),
    ("GET", "/operator/account-deletion/requests/{request_id}/lifecycle"),
    ("GET", "/operator/users/{user_id}/deletion/lifecycle"),
    ("POST", "/operator/account-deletion/requests/{request_id}/retry-provider-auth-disable"),
    ("POST", "/operator/account-deletion/requests/{request_id}/retry-verification"),
    ("POST", "/operator/account-deletion/requests/{request_id}/mark-recovered"),
    ("POST", "/operator/users/{user_id}/deletion/dry-run"),
    ("POST", "/operator/users/{user_id}/deletion/execute"),
    ("POST", "/operator/assessments/{assessment_id}/versions/{version}/approve"),
    ("GET", "/operator/assessments/{assessment_id}/versions/{version}"),
    ("POST", "/operator/course-families/{family_id}/credential-definition/approve-title"),
    ("POST", "/operator/assessments/{assessment_id}/review-submissions/{submission_id}/return"),
    ("GET", "/special-offers/orders/{order_id}/result"),
    ("POST", "/special-offers/orders/{order_id}/recheck"),
    ("POST", "/api/teachers/special-offers/{special_offer_id}/package-description/generate"),
    ("PUT", "/api/teachers/special-offers/{special_offer_id}/package-description"),
    ("POST", "/api/special-offers/{special_offer_id}/checkout-session"),
    ("POST", "/api/special-offers/{special_offer_id}/acquisition-checkout-session"),
    ("POST", "/api/teachers/special-offers/{special_offer_id}/share-link"),
    ("PATCH", "/api/teachers/special-offers/{special_offer_id}/execution"),
    ("POST", "/api/teachers/special-offers/{special_offer_id}/archive"),
    ("POST", "/api/teachers/special-offers/{special_offer_id}/activate"),
    ("POST", "/api/teachers/special-offers/{special_offer_id}/prepare"),
    ("POST", "/api/teachers/special-offers/{special_offer_id}/execution/generate"),
    ("POST", "/api/teachers/special-offers/{special_offer_id}/execution/regenerate"),
    ("POST", "/api/teachers/special-offers/{special_offer_id}/key-art/generate"),
    ("POST", "/api/teachers/special-offers/{special_offer_id}/key-art/upload"),
    ("GET", "/api/teachers/special-offers/{special_offer_id}/key-art/status"),
    ("POST", "/api/teachers/special-offers/{special_offer_id}/video/upload-url"),
    ("GET", "/api/teachers/special-offers/{special_offer_id}/video/status"),
    ("DELETE", "/api/teachers/special-offers/{special_offer_id}/video"),
    ("GET", "/api/teachers/special-offers/{special_offer_id}/execution"),
    ("POST", "/api/teachers/special-offers/{special_offer_id}/campaigns"),
    ("GET", "/api/teachers/offer-campaigns/{campaign_id}/occurrences"),
    ("PUT", "/api/teachers/offer-campaigns/{campaign_id}/occurrences"),
    ("GET", "/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters"),
    ("GET", "/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters/{occurrence_id}"),
    ("PATCH", "/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters/{occurrence_id}"),
    ("POST", "/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters/promote"),
    ("POST", "/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters/generate"),
    ("GET", "/api/teachers/offer-campaigns/{campaign_id}/occurrence-letter-generations/{generation_id}"),
    ("POST", "/api/teachers/offer-campaigns/{campaign_id}/occurrence-letters/{occurrence_id}/test-send"),
    ("PATCH", "/api/teachers/offer-campaigns/{campaign_id}"),
    ("POST", "/api/teachers/offer-campaigns/{campaign_id}/test-send"),
    ("POST", "/api/teachers/offer-campaigns/{campaign_id}/discard"),
    ("POST", "/api/teachers/offer-campaigns/{campaign_id}/cancel"),
    ("POST", "/api/teachers/offer-campaigns/{campaign_id}/audience"),
    ("POST", "/api/teachers/offer-campaigns/{campaign_id}/send"),
    ("GET", "/api/social-previews/offers/{special_offer_id}"),
    ("GET", "/api/special-offers/{special_offer_id}/package-preview"),
    ("GET", "/api/special-offers/{special_offer_id}/package-view"),
    ("PATCH", "/api/teacher-identities/me/blocks/{block_id}"),
    ("DELETE", "/api/teacher-identities/me/blocks/{block_id}"),
    ("GET", "/api/teacher-identities/{teacher_id}"),
    ("GET", "/classrooms/{classroom_id}/entry-view"),
    ("GET", "/classrooms/{classroom_id}/access"),
    ("GET", "/classrooms/{classroom_id}/teacher-board"),
    ("GET", "/classrooms/{classroom_id}/next-gathering"),
    ("GET", "/classrooms/{classroom_id}/live-state"),
    ("POST", "/classrooms/{classroom_id}/live/token"),
    ("POST", "/classrooms/{classroom_id}/live/socket-ticket"),
    ("POST", "/classrooms/{classroom_id}/live/join-funnel"),
    ("GET", "/classrooms/{classroom_id}/course-material"),
    ("GET", "/classrooms/{classroom_id}/course-material/{material_id}/download"),
    ("GET", "/classrooms/{classroom_id}/replay"),
    ("GET", "/classrooms/{classroom_id}/replay/{replay_id}/media"),
    ("GET", "/classrooms/{classroom_id}/conversation"),
    ("POST", "/classrooms/{classroom_id}/conversation/messages"),
    ("POST", "/classrooms/{classroom_id}/conversation/read-state"),
    ("POST", "/classrooms/{classroom_id}/conversation/messages/{message_id}/delete"),
    ("GET", "/studio/classrooms/{classroom_id}/video-effects/owner-trial"),
    ("POST", "/studio/classrooms/{classroom_id}/sessions"),
    ("GET", "/studio/classrooms/{classroom_id}/gathering-audience-options"),
    ("POST", "/studio/classrooms/{classroom_id}/gathering-audience-preview"),
    ("POST", "/studio/classrooms/{classroom_id}/gatherings"),
    ("PATCH", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}"),
    ("POST", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/cancel"),
    ("POST", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/live/prepare"),
    ("POST", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/live/start"),
    ("POST", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/live/end"),
    ("POST", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/live/abort"),
    ("GET", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/recording"),
    ("POST", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/recording/start"),
    ("POST", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/recording/stop"),
    ("POST", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/recording/retry"),
    ("POST", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/recording/withdraw"),
    ("POST", "/studio/classrooms/{classroom_id}/teacher-board"),
    ("POST", "/studio/classrooms/{classroom_id}/teacher-board/remove"),
    ("POST", "/studio/classrooms/{classroom_id}/course-material"),
    ("GET", "/studio/classrooms/{classroom_id}/course-material"),
    ("POST", "/studio/classrooms/{classroom_id}/course-material/upload-url"),
    ("PATCH", "/studio/classrooms/{classroom_id}/course-material/{material_id}"),
    ("POST", "/studio/classrooms/{classroom_id}/course-material/{material_id}/hide"),
    ("POST", "/studio/classrooms/{classroom_id}/course-material/{material_id}/archive"),
    ("GET", "/studio/classrooms/{classroom_id}/gatherings/{gathering_id}/replay-preparation"),
    ("GET", "/studio/classrooms/{classroom_id}/replays"),
    ("POST", "/studio/classrooms/{classroom_id}/replays"),
    ("POST", "/studio/classrooms/{classroom_id}/replays/{replay_id}/hide"),
    ("POST", "/studio/classrooms/{classroom_id}/replays/{replay_id}/archive"),
    ("POST", "/studio/classrooms/{classroom_id}/replays/{replay_id}/publish"),
    ("POST", "/studio/classrooms/{classroom_id}/replays/{replay_id}/remove"),
    ("GET", "/studio/classrooms/{classroom_id}/notifications"),
    ("POST", "/studio/classrooms/{classroom_id}/notifications"),
    ("POST", "/studio/classrooms/{classroom_id}/notifications/{intent_id}/cancel"),
    ("GET", "/studio/classrooms/{classroom_id}/conversation"),
    ("POST", "/studio/classrooms/{classroom_id}/conversation/messages"),
    ("POST", "/studio/classrooms/{classroom_id}/conversation/messages/{message_id}/hide"),
    ("POST", "/studio/classrooms/{classroom_id}/conversation/messages/{message_id}/restore"),
    ("POST", "/studio/classrooms/{classroom_id}/conversation/messages/{message_id}/redact"),
    ("POST", "/studio/classrooms/{classroom_id}/conversation/messages/{message_id}/pin"),
    ("POST", "/studio/classrooms/{classroom_id}/conversation/messages/{message_id}/unpin"),
    ("POST", "/studio/classrooms/sessions/{session_id}/start"),
    ("POST", "/studio/classrooms/sessions/{session_id}/end"),
    ("POST", "/studio/classrooms/sessions/{session_id}/cancel"),
    ("GET", "/studio/gatherings/{gathering_id}"),
    ("PATCH", "/studio/gatherings/{gathering_id}"),
    ("POST", "/studio/gatherings/{gathering_id}/cancel"),
    ("POST", "/studio/gatherings/{gathering_id}/audience-resolution"),
    ("GET", "/studio/gatherings/{gathering_id}/audience-resolution"),
    ("GET", "/studio/gatherings/{gathering_id}/eligible-classrooms"),
    ("POST", "/studio/gatherings/{gathering_id}/conversation/messages/{message_id}/hide"),
    ("POST", "/studio/gatherings/{gathering_id}/conversation/messages/{message_id}/restore"),
    ("POST", "/studio/gatherings/{gathering_id}/conversation/messages/{message_id}/redact"),
    ("POST", "/studio/gatherings/{gathering_id}/conversation/messages/{message_id}/delete"),
    ("GET", "/studio/gatherings/{gathering_id}/closure-window"),
    ("POST", "/studio/gatherings/{gathering_id}/closure-window/open"),
    ("POST", "/studio/gatherings/{gathering_id}/closure-window/save"),
    ("GET", "/courses/{slug}/pricing"),
    ("GET", "/courses/lessons/{lesson_id}"),
    ("POST", "/courses/lessons/{lesson_id}/complete"),
    ("GET", "/courses/{course_id}/enrollment"),
    ("GET", "/courses/{course_id}/access"),
    ("POST", "/courses/{course_id}/enroll"),
    ("GET", "/courses/by-slug/{slug}"),
    ("GET", "/courses/{course_id_or_slug}/entry-view"),
    ("GET", "/courses/{course_id}/public"),
    ("GET", "/courses/{course_id}"),
    ("GET", "/studio/course-families/{family_id}/diploma-requirements"),
    ("PUT", "/studio/course-families/{family_id}/diploma-requirements/draft"),
    ("POST", "/studio/course-families/{family_id}/diploma-requirements/publish"),
    ("GET", "/course-families/{family_id}/diploma-requirements"),
    ("GET", "/course-families/{family_id}/qualification-rounds/{round_ref}/requirements"),
    ("GET", "/course-families/{family_id}/diploma-restart-context"),
    ("GET", "/studio/course-families/{family_id}/practice-materials"),
    ("POST", "/studio/course-families/{family_id}/practice-materials/pdf-uploads"),
    ("PUT", "/studio/course-families/{family_id}/practice-materials/pdf-uploads/{media_asset_id}/bytes"),
    ("POST", "/studio/course-families/{family_id}/practice-materials/pdf-uploads/{media_asset_id}/complete"),
    ("GET", "/studio/course-families/{family_id}/practice-materials/pdf-uploads/{media_asset_id}"),
    ("POST", "/studio/course-families/{family_id}/practice-materials/pdf-revisions"),
    ("GET", "/studio/course-families/{family_id}/practice-materials/{material_ref}"),
    ("GET", "/studio/course-families/{family_id}/practice-materials/{material_ref}/content"),
    ("GET", "/course-families/{family_id}/qualification-rounds/{round_ref}/practice-materials/{material_ref}"),
    ("GET", "/course-families/{family_id}/qualification-rounds/{round_ref}/practice-materials/{material_ref}/content"),
    ("GET", "/course-families/{family_id}/diploma-requirements/practice-materials/{material_ref}"),
    ("GET", "/course-families/{family_id}/diploma-requirements/practice-materials/{material_ref}/content"),
    ("GET", "/practice/families/{family_id}/rounds/{round_ref}"),
    ("GET", "/practice/families/{family_id}/rounds/{round_ref}/links/current"),
    ("POST", "/practice/families/{family_id}/rounds/{round_ref}/links"),
    ("POST", "/practice/links/{link_ref}/revoke"),
    ("GET", "/practice/invitations/{token}"),
    ("GET", "/practice/families/{family_id}/rounds/{round_ref}/slots"),
    ("POST", "/practice/families/{family_id}/rounds/{round_ref}/slots"),
    ("POST", "/practice/slots/{slot_ref}/withdraw"),
    ("POST", "/practice/invitations/{token}/bookings"),
    ("GET", "/practice/bookings/{booking_ref}"),
    ("POST", "/practice/bookings/{booking_ref}/cancel"),
    ("GET", "/practice/commands/{command_id}"),
    ("GET", "/practice/bookings/{booking_ref}/response"),
    ("POST", "/practice/bookings/{booking_ref}/responses"),
    ("POST", "/practice/responses/{response_ref}/corrections"),
    ("GET", "/practice/response-receipts/{receipt_ref}"),
    ("GET", "/practice/bookings/{booking_ref}/reflection"),
    ("POST", "/practice/bookings/{booking_ref}/reflection/versions"),
    ("GET", "/studio/course-families/{family_id}/practice"),
    ("POST", "/studio/course-families/{family_id}/practice/rounds/{round_ref}/approval"),
    ("GET", "/studio/course-families/{family_id}/practice/bookings/{booking_ref}/reflection"),
    ("GET", "/practice/report-access/cases/{case_ref}/reports/{report_ref}/revisions/{revision_ref}"),
    ("GET", "/operator/practice/quality/{quality_ref}"),
    ("POST", "/pro/applications/{application_ref}/submissions"),
    ("GET", "/pro/commands/{command_id}"),
    ("GET", "/operator/pro/applications/{application_ref}"),
    ("POST", "/operator/pro/applications/{application_ref}/decisions"),
    ("GET", "/operator/pro/accounts/{subject_ref}"),
    ("POST", "/operator/pro/accounts/{subject_ref}/suspensions"),
    ("POST", "/operator/pro/accounts/{subject_ref}/reinstatement-decisions"),
    ("GET", "/operator/pro/commands/{command_id}"),
    ("GET", "/connect-account/commands/{command_id}"),
    ("GET", "/operator/connect-accounts/commands/{command_id}"),
    ("POST", "/operator/connect-accounts/{subject_ref}/creation-resumptions"),
    ("GET", "/operator/connect-accounts/{subject_ref}"),
    ("POST", "/operator/connect-accounts/{subject_ref}/reviews"),
    ("POST", "/operator/connect-accounts/{subject_ref}/closure-decisions"),
    ("POST", "/teacher-sessions/slots/{slot_id}/withdrawals"),
    ("POST", "/teacher-sessions/slots/{slot_id}/reservations"),
    ("POST", "/teacher-sessions/reservations/{reservation_id}/releases"),
    ("POST", "/teacher-sessions/reservations/{reservation_id}/checkouts"),
    ("GET", "/courses/{course_id}/assessments"),
    ("GET", "/course-families/{family_id}/diploma-gate"),
    ("GET", "/course-families/{family_id}/diploma-attempt-state"),
    ("GET", "/assessments/{assessment_id}/context"),
    ("POST", "/assessments/{assessment_id}/attempts"),
    ("POST", "/assessments/attempts/{attempt_id}/submit"),
    ("POST", "/assessments/attempts/{attempt_id}/cancel"),
    ("GET", "/assessments/attempts/{attempt_id}"),
    ("GET", "/assessments/attempts/{attempt_id}/qualification-recovery"),
    ("POST", "/assessments/attempts/{attempt_id}/qualification-recovery"),
    ("GET", "/api/courses/{slug}/pricing"),
    ("POST", "/api/teacher-presence/assets/{presence_asset_id}/select"),
    ("DELETE", "/api/teacher-presence/assets/{presence_asset_id}"),
    ("GET", "/api/teacher-presence/assets/public/{teacher_id}"),
    ("GET", "/api/teacher-presence/assets/{presence_asset_id}/render"),
    ("GET", "/api/gift-cards/orders/{order_id}"),
    ("DELETE", "/notifications/devices/{device_id}"),
    ("PATCH", "/notifications/preferences/{notification_type}"),
    ("PATCH", "/notifications/{notification_id}/read"),
    ("GET", "/flow/{flow_id}/explain"),
    ("GET", "/flow/{flow_id}/report"),
    ("GET", "/flow/{flow_id}/apple-jws-trust"),
    ("GET", "/flow/{flow_id}/preflight"),
    ("POST", "/flow/{flow_id}/preflight-simulate"),
    ("GET", "/admin/observatory/{flow_id}"),
    ("GET", "/api/course-bundles/{bundle_id}"),
    ("PATCH", "/api/teachers/course-bundles/{bundle_id}"),
    ("POST", "/api/teachers/course-bundles/{bundle_id}/courses"),
    ("POST", "/api/course-bundles/{bundle_id}/checkout-session"),
    ("GET", "/studio/lessons/{lesson_id}/media"),
    ("PATCH", "/studio/profile/media/{item_id}"),
    ("DELETE", "/studio/profile/media/{item_id}"),
    ("PATCH", "/studio/home-player/uploads/{upload_id}"),
    ("DELETE", "/studio/home-player/uploads/{upload_id}"),
    ("PATCH", "/studio/home-player/course-links/{link_id}"),
    ("DELETE", "/studio/home-player/course-links/{link_id}"),
    ("GET", "/studio/seminars/{seminar_id}"),
    ("POST", "/studio/seminars/{seminar_id}/attendees"),
    ("DELETE", "/studio/seminars/{seminar_id}/attendees/{user_id}"),
    ("PATCH", "/studio/seminars/{seminar_id}"),
    ("POST", "/studio/seminars/{seminar_id}/publish"),
    ("POST", "/studio/seminars/{seminar_id}/cancel"),
    ("POST", "/studio/seminars/{seminar_id}/sessions/start"),
    ("POST", "/studio/seminars/{seminar_id}/sessions/{session_id}/end"),
    ("POST", "/studio/seminars/{seminar_id}/recordings/reserve"),
    ("GET", "/studio/media/{media_id}"),
    ("GET", "/studio/course-families/{family_id}/diploma-overview"),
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
    ("GET", "/studio/course-families/{family_id}/credential-results"),
    ("POST", "/studio/courses/{course_id}/assessment-step"),
    ("DELETE", "/studio/assessments/{assessment_id}"),
    ("POST", "/studio/assessments/{assessment_id}/versions"),
    ("GET", "/studio/courses/{course_id}"),
    ("GET", "/studio/courses/{course_id}/public"),
    ("POST", "/studio/courses/{course_id}/public"),
    ("POST", "/studio/courses/{course_id}/publish"),
    ("POST", "/studio/courses/{course_id}/set-draft"),
    ("GET", "/studio/courses/{course_id}/publish-status"),
    ("PATCH", "/studio/course-families/{course_family_id}"),
    ("DELETE", "/studio/course-families/{course_family_id}"),
    ("PATCH", "/studio/courses/{course_id}"),
    ("PUT", "/studio/courses/{course_id}/drip-authoring"),
    ("POST", "/studio/courses/{course_id}/reorder"),
    ("DELETE", "/studio/courses/{course_id}"),
    ("GET", "/studio/courses/{course_id}/lessons"),
    ("POST", "/studio/courses/{course_id}/lessons"),
    ("PATCH", "/studio/courses/{course_id}/lessons/reorder"),
    ("PATCH", "/studio/lessons/{lesson_id}/structure"),
    ("GET", "/studio/lessons/{lesson_id}/content"),
    ("PATCH", "/studio/lessons/{lesson_id}/content"),
    ("GET", "/studio/lessons/{lesson_id}/exercises"),
    ("POST", "/studio/lessons/{lesson_id}/exercises"),
    ("PATCH", "/studio/exercises/{exercise_id}/structure"),
    ("PATCH", "/studio/exercises/{exercise_id}/timing"),
    ("PATCH", "/studio/lessons/{lesson_id}/exercises/reorder"),
    ("DELETE", "/studio/exercises/{exercise_id}"),
    ("POST", "/studio/exercises/{exercise_id}/correction-remove"),
    ("POST", "/studio/exercises/{exercise_id}/retire"),
    ("GET", "/studio/exercises/{exercise_id}/content"),
    ("PATCH", "/studio/exercises/{exercise_id}/content"),
    ("POST", "/studio/lessons/{lesson_id}/correction-remove"),
    ("POST", "/studio/lessons/{lesson_id}/retire"),
    ("DELETE", "/studio/lessons/{lesson_id}"),
    ("GET", "/teacher/operations/learners/{learner_id}/courses/{course_id}"),
    ("POST", "/api/lessons/{lesson_id}/media-assets/upload-url"),
    ("POST", "/api/exercises/{exercise_id}/media-assets/upload-url"),
    ("POST", "/api/courses/{course_id}/cover-media-assets/upload-url"),
    ("POST", "/api/media-assets/{media_asset_id}/upload-session"),
    ("PUT", "/api/media-assets/{media_asset_id}/upload-sessions/{upload_session_id}/chunks/{chunk_index}"),
    ("GET", "/api/media-assets/{media_asset_id}/upload-sessions/{upload_session_id}/status"),
    ("POST", "/api/media-assets/{media_asset_id}/upload-sessions/{upload_session_id}/finalize"),
    ("PUT", "/api/media-assets/{media_asset_id}/upload-bytes"),
    ("POST", "/api/media-assets/{media_asset_id}/upload-completion"),
    ("GET", "/api/media-assets/{media_asset_id}/status"),
    ("POST", "/api/media-assets/{media_asset_id}/retry-processing"),
    ("GET", "/api/media-assets/{media_asset_id}/pipeline-status"),
    ("POST", "/api/lessons/{lesson_id}/media-placements"),
    ("GET", "/api/lessons/{lesson_id}/media-placements"),
    ("GET", "/api/media-placements/{lesson_media_id}"),
    ("PATCH", "/api/media-placements/{lesson_media_id}"),
    ("PATCH", "/api/lessons/{lesson_id}/media-placements/reorder"),
    ("DELETE", "/api/media-placements/{lesson_media_id}"),
    ("DELETE", "/api/media-placements/{lesson_media_id}/delete-all"),
    ("POST", "/api/exercises/{exercise_id}/media-placements"),
    ("GET", "/api/exercises/{exercise_id}/media-placements"),
    ("GET", "/api/exercise-media-placements/{exercise_media_id}"),
    ("PATCH", "/api/exercises/{exercise_id}/media-placements/reorder"),
    ("DELETE", "/api/exercise-media-placements/{exercise_media_id}"),
    ("GET", "/api/lesson-media/{lesson_id}"),
    ("GET", "/api/lesson-media/{lesson_id}/{lesson_media_id}/preview"),
    ("GET", "/api/media/hls/{media_asset_id}/playlist"),
    ("GET", "/api/media/hls/{media_asset_id}/segment/{token}/{segment_name}"),
)


def capability_policy_route_order_snapshot_hash(
    route_keys: tuple[tuple[str, str], ...],
) -> str:
    payload = "\n".join(f"{method} {template}" for method, template in route_keys)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH = capability_policy_route_order_snapshot_hash(
    FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS
)
_DYNAMIC_ROUTE_ORDER = {
    route_key: index
    for index, route_key in enumerate(FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS)
}


class _MutableAsgiHeaders(list[tuple[bytes, bytes]]):
    def __eq__(self, other: object) -> bool:
        if isinstance(other, tuple):
            return tuple(self) == other
        return super().__eq__(other)


@dataclass(frozen=True, slots=True)
class CapabilityPolicyMountPlan:
    mount_mode: str
    runtime_posture: str
    telemetry_mode: str
    should_mount_adapter: bool
    may_deny: bool
    requires_boot_self_check: bool
    required_middleware_order: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CapabilityPolicyMountReadiness:
    plan: CapabilityPolicyMountPlan
    self_check_blockers: tuple[str, ...]
    adapter_should_mount: bool
    startup_should_block: bool
    operational_metadata: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class CapabilityPolicyStartupMetadata:
    requested_mode: str
    effective_mode: str
    adapter_should_mount: bool
    adapter_mounted: bool
    no_mount_reason: str
    blockers: tuple[str, ...]
    adapter_version: str
    registry_version: str
    route_order_snapshot_hash: str
    runtime_posture: str
    telemetry_mode: str
    may_deny: bool
    non_authoritative: bool
    no_runtime_effect: bool

    def __post_init__(self) -> None:
        requested_mode = (
            self.requested_mode
            if self.requested_mode
            in {CAPABILITY_POLICY_MOUNT_MODE_OFF, CAPABILITY_POLICY_MOUNT_MODE_SHADOW}
            else CAPABILITY_POLICY_MOUNT_MODE_OFF
        )
        raw_effective_mode = (
            self.effective_mode
            if self.effective_mode
            in {
                CAPABILITY_POLICY_MOUNT_MODE_OFF,
                CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
                CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT,
                CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT,
                CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
            }
            else None
        )
        if requested_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF:
            effective_mode = CAPABILITY_POLICY_MOUNT_MODE_OFF
        elif raw_effective_mode == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED:
            effective_mode = CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED
        elif raw_effective_mode == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT:
            effective_mode = CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
        elif raw_effective_mode == CAPABILITY_POLICY_MOUNT_MODE_SHADOW:
            effective_mode = CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
        else:
            effective_mode = CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
        safe_blockers = _safe_capability_policy_startup_blockers(self.blockers)
        if requested_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF:
            safe_blockers = ()
        if safe_blockers and effective_mode in {
            CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
            CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT,
            CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
        }:
            effective_mode = CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
        adapter_should_mount = (
            bool(self.adapter_should_mount)
            and effective_mode
            in {
                CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
                CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT,
                CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
            }
            and not safe_blockers
        )
        if not adapter_should_mount and effective_mode in {
            CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
            CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT,
            CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
        }:
            effective_mode = CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
        adapter_mounted = (
            bool(self.adapter_mounted)
            and adapter_should_mount
            and effective_mode == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED
        )
        if (
            effective_mode == CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED
            and not adapter_mounted
        ):
            effective_mode = (
                CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
                if adapter_should_mount
                else CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT
            )
        no_mount_reason = (
            self.no_mount_reason
            if self.no_mount_reason in CAPABILITY_POLICY_NO_MOUNT_REASONS
            else CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED
        )
        if requested_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF:
            no_mount_reason = CAPABILITY_POLICY_NO_MOUNT_REASON_MODE_OFF
        elif adapter_should_mount:
            no_mount_reason = CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE
        elif no_mount_reason == CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE:
            no_mount_reason = CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED
        object.__setattr__(self, "requested_mode", requested_mode)
        object.__setattr__(self, "effective_mode", effective_mode)
        object.__setattr__(self, "adapter_should_mount", adapter_should_mount)
        object.__setattr__(self, "adapter_mounted", adapter_mounted)
        object.__setattr__(self, "no_mount_reason", no_mount_reason)
        object.__setattr__(
            self,
            "blockers",
            safe_blockers,
        )
        object.__setattr__(
            self,
            "runtime_posture",
            _safe_capability_policy_startup_posture(self.runtime_posture),
        )
        object.__setattr__(
            self,
            "telemetry_mode",
            (
                self.telemetry_mode
                if requested_mode != CAPABILITY_POLICY_MOUNT_MODE_OFF
                and self.telemetry_mode in CAPABILITY_POLICY_TELEMETRY_MODES
                else CAPABILITY_POLICY_TELEMETRY_MODE_OFF
            ),
        )
        object.__setattr__(
            self,
            "adapter_version",
            _safe_capability_policy_metadata_token(
                self.adapter_version,
                fallback=CAPABILITY_POLICY_ADAPTER_VERSION,
            ),
        )
        object.__setattr__(
            self,
            "registry_version",
            _safe_capability_policy_metadata_token(
                self.registry_version,
                fallback=REGISTRY_VERSION,
            ),
        )
        object.__setattr__(
            self,
            "route_order_snapshot_hash",
            _safe_capability_policy_route_order_hash(self.route_order_snapshot_hash),
        )
        object.__setattr__(self, "may_deny", False)
        object.__setattr__(self, "non_authoritative", True)
        object.__setattr__(self, "no_runtime_effect", True)

    def as_safe_dict(self) -> dict[str, Any]:
        return {
            "requested_mode": self.requested_mode,
            "effective_mode": self.effective_mode,
            "adapter_should_mount": self.adapter_should_mount,
            "adapter_mounted": self.adapter_mounted,
            "no_mount_reason": self.no_mount_reason,
            "blockers": self.blockers,
            "adapter_version": self.adapter_version,
            "registry_version": self.registry_version,
            "route_order_snapshot_hash": self.route_order_snapshot_hash,
            "runtime_posture": self.runtime_posture,
            "telemetry_mode": self.telemetry_mode,
            "may_deny": self.may_deny,
            "non_authoritative": self.non_authoritative,
            "no_runtime_effect": self.no_runtime_effect,
        }


def _safe_capability_policy_startup_posture(runtime_posture: Any) -> str:
    normalized = str(runtime_posture or "").strip()
    if normalized in APPROVED_CAPABILITY_POLICY_RUNTIME_POSTURES:
        return normalized
    return CAPABILITY_POLICY_STARTUP_POSTURE_FALLBACK


def _safe_capability_policy_startup_blockers(
    blockers: tuple[str, ...] | Any,
) -> tuple[str, ...]:
    safe_blockers: list[str] = []
    unsafe_seen = False
    for blocker in tuple(blockers or ()):
        normalized = str(blocker or "").strip()
        if normalized in CAPABILITY_POLICY_STARTUP_BLOCKER_CODES:
            if normalized not in safe_blockers:
                safe_blockers.append(normalized)
        else:
            unsafe_seen = True
    if unsafe_seen and CAPABILITY_POLICY_STARTUP_BLOCKER_REDACTED not in safe_blockers:
        safe_blockers.append(CAPABILITY_POLICY_STARTUP_BLOCKER_REDACTED)
    return tuple(safe_blockers)


def _safe_capability_policy_metadata_token(value: Any, *, fallback: str) -> str:
    normalized = str(value or "").strip()
    if not normalized or len(normalized) > 96:
        return fallback
    if normalized != normalized.lower() or not normalized.isascii():
        return fallback
    if not all(
        character in "abcdefghijklmnopqrstuvwxyz0123456789._-"
        for character in normalized
    ):
        return fallback
    if any(
        fragment in normalized
        for fragment in CAPABILITY_POLICY_METADATA_TOKEN_FORBIDDEN_FRAGMENTS
    ):
        return fallback
    return normalized


def _safe_capability_policy_route_order_hash(value: Any) -> str:
    normalized = str(value or "").strip()
    if normalized != normalized.lower():
        return FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH
    if len(normalized) == 64 and all(
        character in "0123456789abcdef" for character in normalized
    ):
        return normalized
    return FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH


class CapabilityPolicyAsgiAdapter:
    def __init__(
        self,
        app: AsgiApp,
        *,
        runtime_posture: str,
        observability_sink: ObservabilitySink | None = None,
        registry_version: str = REGISTRY_VERSION,
        mount_mode: str = CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        telemetry_mode: str | None = None,
        self_check_blockers: tuple[str, ...] = (),
        adapter_mounted: bool = True,
    ) -> None:
        normalized_mount_mode = validate_capability_policy_mount_mode(mount_mode)
        if normalized_mount_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF:
            raise ValueError("off mode means no capability policy adapter mount")
        validate_capability_policy_runtime_posture(runtime_posture)
        normalized_telemetry_mode = validate_capability_policy_telemetry_mode(
            telemetry_mode
            if telemetry_mode is not None
            else (
                CAPABILITY_POLICY_TELEMETRY_MODE_SAFE_SYNC
                if observability_sink is not None
                else CAPABILITY_POLICY_TELEMETRY_MODE_OFF
            )
        )
        self.app = app
        self.runtime_posture = runtime_posture
        self.observability_sink = observability_sink
        self.registry_version = registry_version
        self.mount_mode = normalized_mount_mode
        self.telemetry_mode = normalized_telemetry_mode
        self.self_check_blockers = tuple(self_check_blockers)
        self.adapter_mounted = bool(adapter_mounted)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope_type = _scope_text(scope, "type")
        if scope_type not in EVALUATED_SCOPE_TYPES:
            await self.app(scope, receive, send)
            return

        method = _capability_policy_method_for_scope(scope, scope_type)
        path_observed = _path_only(_scope_text(scope, "path"))
        route_template, record = match_capability_policy_record(method, path_observed)
        safe_path_observed = _observability_path_for(route_template, path_observed)
        record_view = (
            capability_policy_record_view_from_registry_record(record)
            if record is not None
            else None
        )
        evaluation_input = CapabilityPolicyEvaluationInput(
            method=method,
            path_observed=safe_path_observed,
            route_template=route_template,
            record_view=record_view,
            runtime_posture=self.runtime_posture,
            registry_version=self.registry_version,
            request_id=_request_id_from_scope(scope),
        )
        result = evaluate_capability_policy(evaluation_input)
        observability_event = _observability_event_for_mount_mode(
            self.mount_mode,
            result.observability_event,
            telemetry_mode=self.telemetry_mode,
            self_check_blockers=self.self_check_blockers,
            adapter_mounted=self.adapter_mounted,
        )
        _emit_observability(self.observability_sink, observability_event)

        if (
            self.mount_mode == CAPABILITY_POLICY_MOUNT_MODE_ENFORCE
            and result.decision == DENY
        ):
            await _send_denial_for_scope_type(scope_type, send)
            return

        await self.app(scope, receive, send)


def validate_capability_policy_mount_mode(mount_mode: str) -> str:
    normalized = str(mount_mode or "").strip().lower()
    if normalized not in CAPABILITY_POLICY_MOUNT_MODES:
        expected = ", ".join(sorted(CAPABILITY_POLICY_MOUNT_MODES))
        raise ValueError(f"capability policy mount mode must be one of: {expected}")
    return normalized


def validate_capability_policy_runtime_posture(runtime_posture: str) -> str:
    normalized = str(runtime_posture or "").strip()
    if normalized not in APPROVED_CAPABILITY_POLICY_RUNTIME_POSTURES:
        expected = ", ".join(sorted(APPROVED_CAPABILITY_POLICY_RUNTIME_POSTURES))
        raise ValueError(
            f"capability policy runtime posture must be one of: {expected}"
        )
    return normalized


def validate_capability_policy_telemetry_mode(telemetry_mode: str) -> str:
    normalized = str(telemetry_mode or "").strip().lower()
    if normalized not in CAPABILITY_POLICY_TELEMETRY_MODES:
        expected = ", ".join(sorted(CAPABILITY_POLICY_TELEMETRY_MODES))
        raise ValueError(f"capability policy telemetry mode must be one of: {expected}")
    return normalized


def build_capability_policy_mount_plan(
    *,
    mount_mode: str = CAPABILITY_POLICY_DEFAULT_MOUNT_MODE,
    runtime_posture: str = "canonical_production_web",
    telemetry_mode: str = CAPABILITY_POLICY_DEFAULT_TELEMETRY_MODE,
    production_enforce_ratified: bool = False,
) -> CapabilityPolicyMountPlan:
    normalized_mount_mode = validate_capability_policy_mount_mode(mount_mode)
    normalized_telemetry_mode = validate_capability_policy_telemetry_mode(
        telemetry_mode
    )
    if normalized_mount_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF:
        return CapabilityPolicyMountPlan(
            mount_mode=normalized_mount_mode,
            runtime_posture=str(runtime_posture or "").strip(),
            telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
            should_mount_adapter=False,
            may_deny=False,
            requires_boot_self_check=False,
            required_middleware_order=(),
        )

    normalized_posture = validate_capability_policy_runtime_posture(runtime_posture)
    if (
        normalized_mount_mode == CAPABILITY_POLICY_MOUNT_MODE_ENFORCE
        and not production_enforce_ratified
    ):
        raise ValueError("capability policy enforce mode is not ratified")

    return CapabilityPolicyMountPlan(
        mount_mode=normalized_mount_mode,
        runtime_posture=normalized_posture,
        telemetry_mode=normalized_telemetry_mode,
        should_mount_adapter=True,
        may_deny=normalized_mount_mode == CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        requires_boot_self_check=True,
        required_middleware_order=CAPABILITY_POLICY_INTENDED_MIDDLEWARE_ORDER,
    )


def run_capability_policy_adapter_boot_self_check(
    *,
    mount_mode: str = CAPABILITY_POLICY_DEFAULT_MOUNT_MODE,
    runtime_posture: str = "canonical_production_web",
    mounted_dynamic_route_keys: tuple[tuple[str, str], ...] | None = None,
) -> tuple[str, ...]:
    normalized_mount_mode = validate_capability_policy_mount_mode(mount_mode)
    if normalized_mount_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF:
        return ()

    validate_capability_policy_runtime_posture(runtime_posture)
    blockers: list[str] = []
    if mounted_dynamic_route_keys is None:
        blockers.append("route_order_snapshot_unavailable")
    elif tuple(mounted_dynamic_route_keys) != FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS:
        blockers.append("route_order_snapshot_mismatch")

    static_record = lookup_static_mount_surface_classification(
        "GET",
        "/assets/{path:path}",
    )
    if static_record is None:
        blockers.append("static_surface_record_missing")
    elif static_record.middleware_consumption_status != "not_middleware_ready":
        blockers.append("static_surface_middleware_ready")

    for record in CAPABILITY_ROUTE_REGISTRY.values():
        if (
            record.middleware_consumption_status == "not_middleware_ready"
            and record.enforcement_scope != "classification_only"
        ):
            blockers.append("not_middleware_ready_record_consumable")
            break

    return tuple(blockers)


def evaluate_capability_policy_mount_readiness(
    *,
    mount_mode: str = CAPABILITY_POLICY_DEFAULT_MOUNT_MODE,
    runtime_posture: str = "canonical_production_web",
    telemetry_mode: str = CAPABILITY_POLICY_DEFAULT_TELEMETRY_MODE,
    mounted_dynamic_route_keys: tuple[tuple[str, str], ...] | None = None,
    production_enforce_ratified: bool = False,
) -> CapabilityPolicyMountReadiness:
    plan = build_capability_policy_mount_plan(
        mount_mode=mount_mode,
        runtime_posture=runtime_posture,
        telemetry_mode=telemetry_mode,
        production_enforce_ratified=production_enforce_ratified,
    )
    blockers = run_capability_policy_adapter_boot_self_check(
        mount_mode=plan.mount_mode,
        runtime_posture=plan.runtime_posture,
        mounted_dynamic_route_keys=mounted_dynamic_route_keys,
    )
    adapter_should_mount = plan.should_mount_adapter and not blockers
    startup_should_block = plan.may_deny and bool(blockers)
    metadata = capability_policy_mount_operational_metadata(
        plan,
        self_check_blockers=blockers,
        adapter_should_mount=adapter_should_mount,
    )
    return CapabilityPolicyMountReadiness(
        plan=plan,
        self_check_blockers=blockers,
        adapter_should_mount=adapter_should_mount,
        startup_should_block=startup_should_block,
        operational_metadata=metadata,
    )


def capability_policy_mount_operational_metadata(
    plan: CapabilityPolicyMountPlan,
    *,
    self_check_blockers: tuple[str, ...] = (),
    adapter_should_mount: bool | None = None,
) -> Mapping[str, Any]:
    should_mount = (
        plan.should_mount_adapter and not self_check_blockers
        if adapter_should_mount is None
        else adapter_should_mount
    )
    return {
        "mode": plan.mount_mode,
        "posture": plan.runtime_posture,
        "telemetry_mode": plan.telemetry_mode,
        "adapter_version": CAPABILITY_POLICY_ADAPTER_VERSION,
        "registry_version": REGISTRY_VERSION,
        "route_order_snapshot_hash": FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
        "self_check_blockers": self_check_blockers,
        "adapter_should_mount": should_mount,
        "may_deny": plan.may_deny,
    }


def build_capability_policy_startup_metadata(
    *,
    requested_mode: str = CAPABILITY_POLICY_DEFAULT_MOUNT_MODE,
    runtime_posture: str = "canonical_production_web",
    telemetry_mode: str = CAPABILITY_POLICY_DEFAULT_TELEMETRY_MODE,
    adapter_should_mount: bool = False,
    adapter_mounted: bool = False,
    blockers: tuple[str, ...] = (),
    no_mount_reason: str | None = None,
    registry_version: str = REGISTRY_VERSION,
    route_order_snapshot_hash: str = FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH,
) -> CapabilityPolicyStartupMetadata:
    normalized_mode = validate_capability_policy_mount_mode(requested_mode)
    if normalized_mode == CAPABILITY_POLICY_MOUNT_MODE_ENFORCE:
        raise ValueError("capability policy enforce startup metadata is not ratified")

    blocker_tuple = _safe_capability_policy_startup_blockers(blockers)
    if normalized_mode == CAPABILITY_POLICY_MOUNT_MODE_OFF:
        return CapabilityPolicyStartupMetadata(
            requested_mode=CAPABILITY_POLICY_MOUNT_MODE_OFF,
            effective_mode=CAPABILITY_POLICY_MOUNT_MODE_OFF,
            adapter_should_mount=False,
            adapter_mounted=False,
            no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_MODE_OFF,
            blockers=(),
            adapter_version=CAPABILITY_POLICY_ADAPTER_VERSION,
            registry_version=registry_version,
            route_order_snapshot_hash=route_order_snapshot_hash,
            runtime_posture=_safe_capability_policy_startup_posture(runtime_posture),
            telemetry_mode=CAPABILITY_POLICY_TELEMETRY_MODE_OFF,
            may_deny=False,
            non_authoritative=True,
            no_runtime_effect=True,
        )

    normalized_posture = _safe_capability_policy_startup_posture(runtime_posture)
    normalized_telemetry_mode = validate_capability_policy_telemetry_mode(
        telemetry_mode
    )
    should_mount = bool(adapter_should_mount) and not blocker_tuple
    mounted = bool(adapter_mounted) and should_mount
    if should_mount:
        selected_no_mount_reason = (
            no_mount_reason or CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE
        )
        if selected_no_mount_reason != CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE:
            raise ValueError("mounted-capable startup metadata has no no-mount reason")
        effective_mode = (
            CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED
            if mounted
            else CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT
        )
    else:
        selected_no_mount_reason = (
            no_mount_reason or CAPABILITY_POLICY_NO_MOUNT_REASON_READINESS_BLOCKED
        )
        if selected_no_mount_reason not in CAPABILITY_POLICY_NO_MOUNT_REASONS:
            raise ValueError("unknown capability policy no-mount reason")
        if selected_no_mount_reason == CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE:
            raise ValueError("not_applicable cannot describe a no-mount state")
        effective_mode = CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_NO_MOUNT

    return CapabilityPolicyStartupMetadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        effective_mode=effective_mode,
        adapter_should_mount=should_mount,
        adapter_mounted=mounted,
        no_mount_reason=selected_no_mount_reason,
        blockers=blocker_tuple,
        adapter_version=CAPABILITY_POLICY_ADAPTER_VERSION,
        registry_version=registry_version,
        route_order_snapshot_hash=route_order_snapshot_hash,
        runtime_posture=normalized_posture,
        telemetry_mode=normalized_telemetry_mode,
        may_deny=False,
        non_authoritative=True,
        no_runtime_effect=True,
    )


def capability_policy_startup_metadata_from_mount_readiness(
    readiness: CapabilityPolicyMountReadiness,
    *,
    adapter_mounted: bool = False,
    no_mount_reason: str | None = None,
) -> CapabilityPolicyStartupMetadata:
    if not isinstance(readiness, CapabilityPolicyMountReadiness):
        raise TypeError("capability policy startup metadata requires mount readiness")
    return build_capability_policy_startup_metadata(
        requested_mode=readiness.plan.mount_mode,
        runtime_posture=readiness.plan.runtime_posture,
        telemetry_mode=readiness.plan.telemetry_mode,
        adapter_should_mount=readiness.adapter_should_mount,
        adapter_mounted=adapter_mounted,
        blockers=readiness.self_check_blockers,
        no_mount_reason=no_mount_reason,
    )


def capability_policy_startup_metadata_mark_mounted(
    source: CapabilityPolicyStartupMetadata | CapabilityPolicyMountReadiness,
) -> CapabilityPolicyStartupMetadata:
    if isinstance(source, CapabilityPolicyMountReadiness):
        metadata = capability_policy_startup_metadata_from_mount_readiness(
            source,
            adapter_mounted=False,
        )
    elif isinstance(source, CapabilityPolicyStartupMetadata):
        metadata = source
    else:
        raise TypeError(
            "capability policy mounted metadata requires startup metadata or readiness"
        )

    if (
        metadata.requested_mode != CAPABILITY_POLICY_MOUNT_MODE_SHADOW
        or metadata.effective_mode
        not in {
            CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_PRE_MOUNT,
            CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
        }
        or not metadata.adapter_should_mount
        or metadata.blockers
    ):
        return build_capability_policy_startup_metadata(
            requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
            runtime_posture=metadata.runtime_posture,
            telemetry_mode=metadata.telemetry_mode,
            adapter_should_mount=False,
            adapter_mounted=False,
            blockers=(CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,),
            no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_ADAPTER_CONSTRUCTION_FAILED,
            registry_version=metadata.registry_version,
            route_order_snapshot_hash=metadata.route_order_snapshot_hash,
        )

    return CapabilityPolicyStartupMetadata(
        requested_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        effective_mode=CAPABILITY_POLICY_EFFECTIVE_MODE_SHADOW_MOUNTED,
        adapter_should_mount=True,
        adapter_mounted=True,
        no_mount_reason=CAPABILITY_POLICY_NO_MOUNT_REASON_NOT_APPLICABLE,
        blockers=(),
        adapter_version=metadata.adapter_version,
        registry_version=metadata.registry_version,
        route_order_snapshot_hash=metadata.route_order_snapshot_hash,
        runtime_posture=metadata.runtime_posture,
        telemetry_mode=metadata.telemetry_mode,
        may_deny=False,
        non_authoritative=True,
        no_runtime_effect=True,
    )


def capability_policy_adapter_kwargs_from_mount_readiness(
    readiness: CapabilityPolicyMountReadiness,
    *,
    observability_sink: ObservabilitySink | None = None,
    registry_version: str = REGISTRY_VERSION,
) -> Mapping[str, Any]:
    if not isinstance(readiness, CapabilityPolicyMountReadiness):
        raise TypeError("capability policy adapter kwargs require mount readiness")
    plan = readiness.plan
    if not plan.should_mount_adapter:
        raise ValueError("off mode has no capability policy adapter mount")
    if readiness.self_check_blockers or not readiness.adapter_should_mount:
        raise ValueError("capability policy readiness does not permit adapter mount")
    return {
        "runtime_posture": plan.runtime_posture,
        "observability_sink": (
            observability_sink
            if plan.telemetry_mode != CAPABILITY_POLICY_TELEMETRY_MODE_OFF
            else None
        ),
        "registry_version": registry_version,
        "mount_mode": plan.mount_mode,
        "telemetry_mode": plan.telemetry_mode,
        "self_check_blockers": readiness.self_check_blockers,
        "adapter_mounted": readiness.adapter_should_mount,
    }


def match_capability_policy_record(
    method: str,
    path_observed: str,
) -> tuple[str | None, CapabilityRouteClassification | None]:
    normalized_method = method.strip().upper()
    normalized_path = _path_only(path_observed)
    record = _lookup_registry_record(normalized_method, normalized_path)
    if record is not None:
        return record.route_template, record

    if normalized_method in {"GET", "HEAD"} and _is_static_asset_path(normalized_path):
        static_record = lookup_static_mount_surface_classification(
            "GET",
            "/assets/{path:path}",
        )
        if static_record is not None:
            return static_record.route_template, static_record

    return None, None


def _lookup_registry_record(
    method: str,
    path_observed: str,
) -> CapabilityRouteClassification | None:
    record = lookup_capability_route_classification(method, path_observed)
    if record is not None:
        return record

    path_parts = _split_path(path_observed)
    for template, candidate in _dynamic_registry_candidates(method):
        if _template_matches_path(template, path_parts):
            return candidate
    return None


def _dynamic_registry_candidates(
    method: str,
) -> tuple[tuple[str, CapabilityRouteClassification], ...]:
    candidates = tuple(
        (template, record)
        for (record_method, template), record in CAPABILITY_ROUTE_REGISTRY.items()
        if record_method == method and "{" in template and "}" in template
    )
    return tuple(
        sorted(
            candidates,
            key=lambda item: _dynamic_route_order_key(method, item[0]),
        )
    )


def _dynamic_route_order_key(method: str, template: str) -> int:
    return _DYNAMIC_ROUTE_ORDER.get(
        (method, template),
        len(FASTAPI_ROUTE_ORDERED_DYNAMIC_ROUTE_KEYS),
    )


def _template_matches_path(
    template: str,
    path_parts: tuple[str, ...],
) -> bool:
    template_parts = _split_path(template)
    if len(template_parts) != len(path_parts):
        return False
    for template_part, path_part in zip(template_parts, path_parts):
        if _is_template_part(template_part):
            if path_part == "":
                return False
            continue
        if template_part != path_part:
            return False
    return True


def _is_template_part(part: str) -> bool:
    return part.startswith("{") and part.endswith("}") and len(part) > 2


def _split_path(path: str) -> tuple[str, ...]:
    if path == "/":
        return ()
    if path.startswith("/"):
        return tuple(path.split("/")[1:])
    return tuple(path.split("/"))


def _path_only(path_observed: str) -> str:
    path = (path_observed.strip() or "/").split("?", 1)[0] or "/"
    return path


def _observability_path_for(route_template: str | None, path_observed: str) -> str:
    if route_template and any(
        marker in route_template for marker in SENSITIVE_PATH_TEMPLATE_MARKERS
    ):
        return route_template
    sensitive_family_path = _sensitive_unmatched_path_observation(path_observed)
    if sensitive_family_path is not None:
        return sensitive_family_path
    return path_observed


def _sensitive_unmatched_path_observation(path_observed: str) -> str | None:
    # Staff target references and query fragments never become telemetry, even
    # on adjacent, malformed or otherwise unmatched request paths.
    path = _path_only(path_observed)
    if path.startswith("/practice/report-access/"):
        return "/practice/report-access/[REDACTED]"
    # The observed target can come from an encoded path or proxy query string.
    # Normalize only for redaction; route resolution keeps the original input.
    quality_path = _path_only(unquote(unquote(path)))
    if quality_path == "/operator/practice/quality":
        return "/operator/practice/quality"
    if quality_path.startswith("/operator/practice/quality/"):
        return "/operator/practice/quality/[REDACTED]"
    hls_path = _hls_segment_observation_path(path_observed)
    if hls_path is not None:
        return hls_path
    return _invitation_token_observation_path(path_observed)


def _hls_segment_observation_path(path_observed: str) -> str | None:
    parts = _split_path(path_observed)
    if (
        len(parts) >= 7
        and parts[:3] == ("api", "media", "hls")
        and parts[4] == "segment"
    ):
        return HLS_SEGMENT_ROUTE_TEMPLATE
    return None


def _invitation_token_observation_path(path_observed: str) -> str | None:
    parts = _split_path(path_observed)
    if len(parts) >= 3 and parts[0] == "practice" and parts[1] in {"invitations", "invite"}:
        base = "/practice/" + parts[1] + "/{token}"
        if len(parts) == 3:
            return base
        if len(parts) == 4 and parts[1] == "invitations" and parts[3] == "bookings":
            return base + "/bookings"
        return base + "/[REDACTED]"
    if len(parts) >= 3 and parts[0] == "invitations" and parts[2] == "entry":
        if len(parts) == 3:
            return INVITATION_ENTRY_ROUTE_TEMPLATE
        return INVITATION_ENTRY_ADJACENT_REDACTED_PATH
    if len(parts) >= 2 and parts[0] == "invite":
        if len(parts) == 2:
            return INVITE_TOKEN_ROUTE_TEMPLATE
        return INVITE_TOKEN_ADJACENT_REDACTED_PATH
    return None


def capability_policy_record_view_from_registry_record(
    record: CapabilityRouteClassification,
) -> CapabilityPolicyRecordView:
    return CapabilityPolicyRecordView(
        route_group=record.route_group,
        contract_owner=record.contract_owner,
        capabilities=record.capabilities,
        risk_categories=record.risk_categories,
        middleware_consumption_status=record.middleware_consumption_status,
        enforcement_scope=record.enforcement_scope,
        pre_body_hard_deny=record.pre_body_hard_deny,
        deny_categories=record.deny_categories,
        runtime_posture_decisions=record.runtime_posture_decisions,
    )


def _is_static_asset_path(path_observed: str) -> bool:
    return path_observed == "/assets" or path_observed.startswith("/assets/")


def _scope_text(scope: Scope, key: str) -> str:
    value = scope.get(key)
    return value if isinstance(value, str) else ""


def _capability_policy_method_for_scope(scope: Scope, scope_type: str) -> str:
    # A websocket scope carries no method. It is keyed by the registry-owned
    # websocket method token so the handshake resolves through the same record
    # lookup and the same evaluator as every HTTP request.
    if scope_type == SCOPE_TYPE_WEBSOCKET:
        return WEBSOCKET_ROUTE_METHOD
    return _scope_text(scope, "method").upper()


def _request_id_from_scope(scope: Scope) -> str | None:
    headers = scope.get("headers")
    if not isinstance(headers, (list, tuple)):
        return None
    for name, value in headers:
        if not isinstance(name, bytes) or name.lower() != b"x-request-id":
            continue
        if not isinstance(value, bytes):
            return None
        return value.decode("latin-1", errors="replace")
    return None


def _observability_event_for_mount_mode(
    mount_mode: str,
    event: dict[str, Any],
    *,
    telemetry_mode: str = CAPABILITY_POLICY_DEFAULT_TELEMETRY_MODE,
    self_check_blockers: tuple[str, ...] = (),
    adapter_mounted: bool = True,
) -> dict[str, Any]:
    if mount_mode != CAPABILITY_POLICY_MOUNT_MODE_SHADOW:
        return event

    shadow_event = dict(event)
    has_candidate_deny = shadow_event.get("decision") == DENY
    candidate_deny_category = (
        shadow_event.get("deny_category") if has_candidate_deny else None
    )
    candidate_reason_code = (
        shadow_event.get("reason_code") if has_candidate_deny else None
    )
    candidate_safe_response_category = (
        shadow_event.get("safe_response_category") if has_candidate_deny else None
    )

    shadow_event["decision"] = PASS_THROUGH_NO_DECISION
    shadow_event["deny_category"] = None
    shadow_event["reason_code"] = (
        CAPABILITY_POLICY_SHADOW_CANDIDATE_REASON_CODE
        if has_candidate_deny
        else CAPABILITY_POLICY_SHADOW_OBSERVED_REASON_CODE
    )
    shadow_event["safe_response_category"] = "pass_through_no_response"
    shadow_event["pre_body_denied"] = False
    shadow_event["policy_mode"] = CAPABILITY_POLICY_MOUNT_MODE_SHADOW
    shadow_event["non_authoritative"] = True
    shadow_event["shadow_only"] = True
    shadow_event["no_runtime_effect"] = True
    shadow_event["would_deny_not_enforced"] = has_candidate_deny
    shadow_event["runtime_decision"] = PASS_THROUGH_NO_DECISION
    shadow_event["adapter_version"] = CAPABILITY_POLICY_ADAPTER_VERSION
    shadow_event["route_order_snapshot_hash"] = FASTAPI_ROUTE_ORDER_SNAPSHOT_HASH
    shadow_event["telemetry_mode"] = telemetry_mode
    shadow_event["may_deny"] = False
    shadow_event["self_check_blockers"] = tuple(self_check_blockers)
    shadow_event["adapter_mounted"] = adapter_mounted
    if has_candidate_deny:
        shadow_event["candidate_deny_category"] = candidate_deny_category
        shadow_event["candidate_reason_code"] = candidate_reason_code
        shadow_event["candidate_safe_response_category"] = (
            candidate_safe_response_category
        )
    else:
        shadow_event.pop("candidate_deny_category", None)
        shadow_event.pop("candidate_reason_code", None)
        shadow_event.pop("candidate_safe_response_category", None)
    return shadow_event


def _emit_observability(
    observability_sink: ObservabilitySink | None,
    event: dict[str, Any],
) -> None:
    if observability_sink is None:
        return
    try:
        observability_sink(event)
    except Exception:
        return


async def _send_denial_for_scope_type(scope_type: str, send: Send) -> None:
    if scope_type == SCOPE_TYPE_WEBSOCKET:
        await _send_websocket_denial_close(send)
        return
    await _send_denial_response(send)


async def _send_websocket_denial_close(send: Send) -> None:
    # Sent before the handshake is ever accepted, so the connection is refused
    # outright and no socket is established.
    await send(
        {
            "type": "websocket.close",
            "code": DENIAL_WEBSOCKET_CLOSE_CODE,
        }
    )


async def _send_denial_response(send: Send) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": DENIAL_RESPONSE_STATUS,
            "headers": _MutableAsgiHeaders([(b"content-type", b"application/json")]),
        }
    )
    await send(
        {
            "type": "http.response.body",
            "body": DENIAL_RESPONSE_BODY,
        }
    )
