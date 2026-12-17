from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
import re
from typing import Any
from uuid import UUID

from jose import JWTError

from .. import metrics
from ..auth import _decode_access_token, is_token_expired
from ..config import settings
from ..repositories import account_deletion as account_deletion_repo
from ..repositories.auth_subjects import get_auth_subject
from ..utils import membership_status as membership_status_utils
from . import media_cleanup, subscription_service, supabase_auth, text_catalog_service
from .membership_access import membership_tier_from_row

_EXECUTION_DISABLED_BLOCKER = "account_deletion_executor_disabled"
_SELF_SERVICE_EXECUTION_DISABLED_BLOCKER = (
    "account_deletion_self_service_executor_disabled"
)
_SELF_SERVICE_PILOT_ALLOWLIST_EMPTY_BLOCKER = (
    "account_deletion_self_service_pilot_allowlist_empty"
)
_SELF_SERVICE_PILOT_ALLOWLIST_INVALID_BLOCKER = (
    "account_deletion_self_service_pilot_allowlist_invalid"
)
_SELF_SERVICE_PILOT_SUBJECT_NOT_ALLOWLISTED_BLOCKER = (
    "account_deletion_self_service_pilot_subject_not_allowlisted"
)
_SELF_SERVICE_PILOT_ALLOWLIST_SURFACE = "account_deletion_self_service_pilot_allowlist"
_PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_REQUIRED = (
    "premium_access_relinquish_acknowledgement_required"
)
_PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_SCOPE = (
    "purchase_backed_memberships",
    "grants",
    "coupon_memberships",
    "gifted_or_manual_premium_access",
)
_DEFAULT_ANONYMIZED_DISPLAY_NAME = "Borttaget konto"
_COPY_PAST_DUE_MEMBERSHIP_NOTICE = (
    "Det finns en tidigare obetald debitering kopplad till medlemskapet. "
    "Kontot kan fortfarande raderas."
)
_COPY_FREE_MEMBERSHIP_NOTICE = (
    "Ditt kostnadsfria medlemskap blockerar inte raderingen. "
    "Medlemskapshistoriken sparas."
)
_COPY_RELINQUISH_TEMPORARY_BLOCKER = (
    "Medlemskapet är avslutat men åtkomsten gäller fortfarande. "
    "Du kan avstå resterande åtkomst nu."
)
_COPY_ARCHIVAL_NOTICE = (
    "Kvitton och betalningshistorik sparas enligt lag och blockerar inte raderingen."
)
_COPY_READY_NOTICE = (
    "Kontot kan raderas. Profilen anonymiseras och inloggningar avslutas."
)
_COPY_QUEUED_NOTICE = "Raderingen körs och bekräftas av systemet innan du loggas ut."
_COPY_STRIPE_RENEWAL_STOPS_NOTICE = (
    "Din prenumeration avslutas hos betalleverantören som en del av raderingen. "
    "Du debiteras inte igen, redan betald tid återbetalas inte och åtkomsten "
    "upphör direkt när kontot raderas."
)
_COPY_GRANTED_MEMBERSHIP_RETIRES_BY_SOURCE = {
    "invitation": "Ditt medlemskap via inbjudan avslutas direkt när kontot raderas.",
    "coupon": "Ditt medlemskap via kupong avslutas direkt när kontot raderas.",
    "referral": "Ditt medlemskap via värvning avslutas direkt när kontot raderas.",
    "teacher_manual_grant": (
        "Medlemskapet som läraren beviljat avslutas direkt när kontot raderas."
    ),
}
_COPY_GRANTED_MEMBERSHIP_RETIRES_NOTICE = (
    "Ditt medlemskap avslutas direkt när kontot raderas."
)
_COPY_EXTERNAL_PROVIDER_BLOCKER = (
    "Din prenumeration hanteras av App Store eller Google Play. Avsluta den "
    "där först, sedan kan kontot raderas här."
)
_COPY_BILLING_RECOVERY_BLOCKER = (
    "Vi kan inte koppla medlemskapet till en betalning på egen hand. Kontakta "
    "support så löser vi det innan kontot raderas."
)
_COPY_ERASURE_NOTICE = (
    "Det här tas bort: profil, profilbild, e-postadress, notisinställningar, "
    "enheter, inloggningar och marknadsföringssamtycken. Inloggningen stängs "
    "och verifieras innan raderingen räknas som klar."
)
_COPY_BOOKKEEPING_ARCHIVE_NOTICE = (
    "Det här sparas i bokföringsarkivet enligt bokföringslagen: order, "
    "betalningar, fakturaunderlag och betalningslogg. De kopplas till ett "
    "anonymt konto-id, inte till ditt namn eller din e-postadress."
)
_COPY_STRIPE_CANCELLATION_FAILED = (
    "Prenumerationen kunde inte avslutas hos betalleverantören, så kontot är "
    "oförändrat. Försök igen om en stund eller avsluta prenumerationen under "
    "Medlemskap först."
)
_COPY_MEMBERSHIP_CLOSURE_UNRESOLVED = (
    "Medlemskapet ändrades medan raderingen förbereddes, så kontot är "
    "oförändrat. Ladda om sidan och försök igen."
)
MEMBERSHIP_CLOSURE_NONE = "none"
MEMBERSHIP_CLOSURE_RELINQUISH_CANCELED = "relinquish_canceled_access"
MEMBERSHIP_CLOSURE_RETIRE_GRANTED = "retire_granted_membership"
MEMBERSHIP_CLOSURE_STOP_STRIPE_RENEWAL = "stop_stripe_renewal_then_retire"
MEMBERSHIP_CLOSURE_EXTERNAL_PROVIDER = "external_provider_cancellation_required"
MEMBERSHIP_CLOSURE_RECOVERY = "billing_recovery_required"
_ACKNOWLEDGED_CLOSURE_MODES = frozenset(
    {
        MEMBERSHIP_CLOSURE_RELINQUISH_CANCELED,
        MEMBERSHIP_CLOSURE_RETIRE_GRANTED,
        MEMBERSHIP_CLOSURE_STOP_STRIPE_RENEWAL,
    }
)
# Retain accounting records under the tombstoned user ID after self-service deletion.
BOOKKEEPING_ARCHIVE_SURFACES: tuple[tuple[str, str], ...] = (
    ("app.orders", "köpunderlag: vad som beställdes, när och till vilket pris"),
    ("app.payments", "betalningsbevis och avstämning mot betalleverantören"),
    ("app.billing_logs", "betalningslogg: debitering, uppsägning och indragning, även raderingens egen indragning"),
    ("app.stripe_customers", "koppling till betalleverantörens kundobjekt för avstämning och kreditering"),
    ("app.memberships", "medlemskapets historik: vad som var betalt och när åtkomsten upphörde"),
    ("app.education_package_order_terms", "utbildningspaketets frysta ordervillkor"),
    ("app.education_membership_credits", "utbildningspaketets betalda krediter"),
    ("app.education_membership_paid_periods", "utbildningspaketets betalda perioder"),
    ("app.membership_billing_registry", "faktureringsrelationens register mot betalleverantören"),
    ("app.education_membership_billing_operations", "faktureringsoperationer för utbildningspaketet"),
    ("app.external_purchase_attributions", "externa köpattributioner"),
    ("app.external_purchase_reports", "externa köprapporter"),
    ("app.enrollment_repair_identities", "reparationsidentiteter för kursplatser"),
)
_BILLING_CLASSIFICATION_NONE = "none"
_BILLING_CLASSIFICATION_RETAINED_EVIDENCE_ONLY = "retained_evidence_only"
_BILLING_CLASSIFICATION_EXPIRED = "expired_no_billing_risk"
_BILLING_CLASSIFICATION_CANCELED = "stripe_canceled_no_future_billing_risk"
_BILLING_CLASSIFICATION_ACTIVE = "stripe_active_requires_resolution"
_BILLING_CLASSIFICATION_TRIALING = "stripe_trialing_requires_resolution"
_BILLING_CLASSIFICATION_PAST_DUE = "stripe_past_due_or_unpaid_retention_notice"
_BILLING_CLASSIFICATION_STALE_MAPPING = "stale_provider_mapping_recovery_required"
_BILLING_CLASSIFICATION_STOREKIT = "storekit_guidance_required"
_BILLING_CLASSIFICATION_EXTERNAL_ACTIVE = "external_provider_active_requires_resolution"
_BILLING_RESOLUTION_NON_BLOCKING_STATUSES = frozenset(
    {
        "not_required",
        "future_billing_blocked",
        "retained_evidence_confirmed",
    }
)
_BILLING_RESOLUTION_STALE_PENDING_STATUSES = frozenset(
    {"resolution_required", "resolution_pending"}
)
_BILLING_RESOLUTION_HARD_STATUSES = frozenset(
    {
        "storekit_guidance_required",
        "failed_retryable",
        "recovery_required",
        "blocked_terminal",
    }
)
_BILLING_RESOLUTION_KNOWN_STATUSES = (
    _BILLING_RESOLUTION_NON_BLOCKING_STATUSES
    | _BILLING_RESOLUTION_STALE_PENDING_STATUSES
    | _BILLING_RESOLUTION_HARD_STATUSES
)
_STRIPE_BILLING_EXECUTION_DISABLED_BLOCKER = (
    "account_deletion_billing_execution_disabled"
)
_STRIPE_FUTURE_BILLING_STATUSES = frozenset({"active", "trialing"})
_STRIPE_BLOCKED_STATUSES = frozenset({"canceled", "incomplete_expired"})


class AccountDeletionExecutionDisabled(RuntimeError):
    code = _EXECUTION_DISABLED_BLOCKER

    def __init__(self, code: str = _EXECUTION_DISABLED_BLOCKER) -> None:
        super().__init__(code)
        self.code = code


class AccountDeletionExecutionBlocked(RuntimeError):
    def __init__(self, code: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.details = dict(details or {})


class AccountDeletionExecutionVerificationFailed(AccountDeletionExecutionBlocked):
    pass


class AccountDeletionReplayAuthenticationFailed(RuntimeError):
    code = "unauthenticated"


class AccountDeletionLifecycleNotFound(AccountDeletionExecutionBlocked):
    pass


def _metric_inc(metric: Any, *label_values: str) -> None:
    try:
        if label_values:
            metric.labels(*label_values).inc()
        else:
            metric.inc()
    except Exception:
        return


def _metric_add(metric: Any, amount: object, *label_values: str) -> None:
    try:
        count = int(amount or 0)
    except (TypeError, ValueError):
        return
    if count <= 0:
        return
    try:
        if label_values:
            metric.labels(*label_values).inc(count)
        else:
            metric.inc(count)
    except Exception:
        return


def _metric_set(metric: Any, value: object, *label_values: str) -> None:
    try:
        count = int(value or 0)
    except (TypeError, ValueError):
        return
    try:
        if label_values:
            metric.labels(*label_values).set(count)
        else:
            metric.set(count)
    except Exception:
        return


def _record_provider_verification_result(result: str) -> None:
    _metric_inc(metrics.account_deletion_provider_verification_total, result)


def _normalized_self_service_pilot_allowlist() -> tuple[set[str], str | None]:
    raw = str(
        getattr(
            settings,
            "account_deletion_self_service_pilot_subject_allowlist",
            "",
        )
        or ""
    )
    tokens = [token.strip() for token in re.split(r"[\s,;]+", raw) if token.strip()]
    if not tokens:
        return set(), _SELF_SERVICE_PILOT_ALLOWLIST_EMPTY_BLOCKER

    normalized: set[str] = set()
    invalid_count = 0
    for token in tokens:
        if token in {"*", "all", "ALL"}:
            invalid_count += 1
            continue
        try:
            normalized.add(str(UUID(token)))
        except (TypeError, ValueError):
            invalid_count += 1

    if invalid_count:
        return set(), _SELF_SERVICE_PILOT_ALLOWLIST_INVALID_BLOCKER
    if not normalized:
        return set(), _SELF_SERVICE_PILOT_ALLOWLIST_EMPTY_BLOCKER
    return normalized, None


def _self_service_pilot_allowlist_blocker(user_id: str | UUID) -> str | None:
    if not settings.account_deletion_self_service_internal_only:
        if not settings.account_deletion_self_service_execute_enabled:
            return "account_deletion_public_release_disabled"
        if (
            os.environ.get("APP_ENV", "").strip().lower() not in {"prod", "production", "live"}
            or settings.account_deletion_production_authority != "ratified"
        ):
            return "account_deletion_production_authority_required"
        return None
    allowlisted_subjects, allowlist_error = _normalized_self_service_pilot_allowlist()
    if allowlist_error:
        return allowlist_error
    try:
        normalized_user_id = str(UUID(str(user_id)))
    except (TypeError, ValueError):
        return _SELF_SERVICE_PILOT_SUBJECT_NOT_ALLOWLISTED_BLOCKER
    if normalized_user_id not in allowlisted_subjects:
        return _SELF_SERVICE_PILOT_SUBJECT_NOT_ALLOWLISTED_BLOCKER
    return None


def _self_service_execution_blockers(user_id: str | UUID) -> list[str]:
    if not settings.account_deletion_self_service_executor_enabled:
        return [_SELF_SERVICE_EXECUTION_DISABLED_BLOCKER]
    pilot_blocker = _self_service_pilot_allowlist_blocker(user_id)
    if pilot_blocker:
        return [pilot_blocker]
    return []


def _pilot_allowlist_blocker_details(code: str) -> dict[str, Any]:
    return {
        "blockers": [
            {
                "code": code,
                "surface": _SELF_SERVICE_PILOT_ALLOWLIST_SURFACE,
                "severity": "blocking",
                "row_count": None,
                "authority": "account_deletion_deactivation_contract",
                "resolution": "explicit_internal_pilot_allowlist_required",
            }
        ],
        "stop_conditions": [code],
    }


def _record_notification_suppression_metrics(
    notification_suppression: Mapping[str, Any] | None,
) -> None:
    suppression = dict(notification_suppression or {})
    _metric_add(
        metrics.account_deletion_notification_suppressed_total,
        suppression.get("suppressed_notification_deliveries"),
        "notification_deliveries",
    )
    _metric_add(
        metrics.account_deletion_notification_suppressed_total,
        suppression.get("suppressed_push_device_deliveries"),
        "push_device_deliveries",
    )


def _record_runtime_leftover_metrics(evidence: Mapping[str, Any] | None) -> None:
    snapshot = dict(evidence or {})
    for key in (
        "active_refresh_tokens",
        "active_user_devices",
        "pending_notification_deliveries",
        "pending_push_device_deliveries",
    ):
        _metric_set(
            metrics.account_deletion_runtime_leftover_count, snapshot.get(key), key
        )


def _record_verification_failures(
    failures: list[str] | tuple[str, ...],
    evidence: Mapping[str, Any] | None = None,
) -> None:
    for reason in failures or ["unknown"]:
        _metric_inc(metrics.account_deletion_verification_failure_total, str(reason))
    if evidence is not None:
        _record_runtime_leftover_metrics(evidence)


def _normalize_email(value: object) -> str | None:
    normalized = str(value or "").strip().lower()
    return normalized or None


def _dependency_unknown(dependency: dict[str, Any]) -> bool:
    return dependency.get("row_count") is None


def _dependency_count(dependencies: list[dict[str, Any]], surface: str) -> int:
    for dependency in dependencies:
        if dependency.get("surface") == surface:
            value = dependency.get("row_count")
            return int(value or 0)
    return 0


def _json_safe(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def compute_account_deletion_dry_run_digest(dry_run: dict[str, Any]) -> str:
    digest_payload = {
        key: value
        for key, value in dry_run.items()
        if key not in {"actor_user_id", "dry_run_digest", "dry_run_generated_at"}
    }
    serialized = json.dumps(
        _json_safe(digest_payload),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _keyed_account_deletion_hash(value: str, *, purpose: str) -> str:
    return hmac.new(
        settings.jwt_secret.encode("utf-8"),
        f"{purpose}:{value}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _hash_stripe_billing_execution_lease_token(lease_token: str) -> str:
    normalized = str(lease_token or "").strip()
    if not normalized:
        raise ValueError("invalid_account_deletion_billing_lease_token")
    return _keyed_account_deletion_hash(
        normalized,
        purpose="account_deletion_stripe_billing_execution_lease",
    )


def _coerce_bool(value: Any) -> bool:
    return bool(value)


def _coerce_int(value: Any) -> int:
    return int(value or 0)


def _coerce_provider_ref(*values: Any) -> str | None:
    for value in values:
        normalized = str(value or "").strip()
        if normalized:
            return normalized
    return None


def _coerce_mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _lower_provider_status(value: Any) -> str:
    return str(value or "").strip().lower()


def _append_only_evidence(dependencies: list[dict[str, Any]]) -> dict[str, Any]:
    auth_subject_events = _dependency_count(dependencies, "app.auth_events.subject")
    auth_actor_events = _dependency_count(dependencies, "app.auth_events.actor")
    media_pipeline_events = _dependency_count(dependencies, "app.media_pipeline_events")
    return {
        "app_auth_events_subject_count": auth_subject_events,
        "app_auth_events_actor_count": auth_actor_events,
        "app_media_pipeline_events_count": media_pipeline_events,
        "auth_events_preserved_by_tombstone_model": True,
        "media_pipeline_events_append_only_preserved": True,
    }


def _stop_conditions(
    *,
    target: dict[str, Any],
    dependencies: list[dict[str, Any]],
    storage_catalog_available: bool,
    soft_references: list[dict[str, Any]],
) -> list[str]:
    stop_conditions: list[str] = []

    auth_user_exists = bool(target.get("auth_user_exists"))
    auth_subject_exists = bool(target.get("auth_subject_exists"))
    if not auth_user_exists and not auth_subject_exists:
        stop_conditions.append("target_identity_not_found")

    auth_email = _normalize_email(target.get("auth_email"))
    subject_email = _normalize_email(target.get("subject_email"))
    if auth_email and subject_email and auth_email != subject_email:
        stop_conditions.append("auth_user_and_auth_subject_email_mismatch")

    subject_deletion_state = str(
        target.get("subject_deletion_state") or "active"
    ).strip()
    if subject_deletion_state and subject_deletion_state != "active":
        stop_conditions.append("subject_already_in_deletion_lifecycle")

    profile_deletion_state = str(
        target.get("profile_deletion_state") or "active"
    ).strip()
    if profile_deletion_state and profile_deletion_state != "active":
        stop_conditions.append("profile_already_in_deletion_lifecycle")

    if not storage_catalog_available:
        stop_conditions.append("storage_catalog_unavailable")

    for dependency in dependencies:
        surface = str(dependency.get("surface") or "unknown")
        if _dependency_unknown(dependency):
            stop_conditions.append(f"dependency_inspection_unknown:{surface}")
            continue
        if dependency.get("blocking"):
            stop_conditions.append(f"dependency_requires_governed_handling:{surface}")

    for reference in soft_references:
        row_count = reference.get("row_count")
        relation = str(reference.get("relation_name") or "unknown")
        reference_name = str(reference.get("reference_name") or "unknown")
        if row_count is None:
            stop_conditions.append(
                f"soft_reference_inspection_unknown:{relation}.{reference_name}"
            )
        elif int(row_count) > 0:
            stop_conditions.append(
                f"soft_reference_requires_retention_decision:{relation}.{reference_name}"
            )

    return sorted(dict.fromkeys(stop_conditions))


async def build_account_deletion_dry_run(
    *,
    user_id: str | UUID,
    actor_user_id: str | UUID,
) -> dict[str, Any]:
    target = await account_deletion_repo.read_target_identity(user_id)
    dependencies = await account_deletion_repo.inspect_dependency_graph(user_id)
    media = await account_deletion_repo.inspect_media_asset_storage_references(user_id)
    foreign_keys = await account_deletion_repo.summarize_foreign_key_evidence()
    soft_references = await account_deletion_repo.summarize_soft_reference_evidence(
        user_id
    )
    billing_projection = await build_account_deletion_billing_projection(
        user_id=user_id
    )

    storage_catalog_available = bool(media.get("storage_catalog_available"))
    stop_conditions = _stop_conditions(
        target=target,
        dependencies=dependencies,
        storage_catalog_available=storage_catalog_available,
        soft_references=soft_references,
    )
    identity_found = bool(target.get("auth_user_exists")) or bool(
        target.get("auth_subject_exists")
    )
    safe_to_open_deletion_request = identity_found and not any(
        condition
        for condition in stop_conditions
        if condition
        in {
            "target_identity_not_found",
            "auth_user_and_auth_subject_email_mismatch",
            "subject_already_in_deletion_lifecycle",
            "profile_already_in_deletion_lifecycle",
            "storage_catalog_unavailable",
        }
        or condition.startswith("dependency_inspection_unknown:")
        or condition.startswith("soft_reference_inspection_unknown:")
    )
    execution_enabled = bool(settings.account_deletion_executor_enabled)
    execution_blockers = [] if execution_enabled else [_EXECUTION_DISABLED_BLOCKER]
    safe_to_execute_deletion = (
        execution_enabled
        and bool(target.get("auth_subject_exists"))
        and safe_to_open_deletion_request
        and not stop_conditions
    )

    result = {
        "target": target,
        "dependencies": dependencies,
        "media_assets": media.get("media_assets", []),
        "storage_references": media.get("storage_references", []),
        "storage_catalog_available": storage_catalog_available,
        "foreign_keys": foreign_keys,
        "soft_references": soft_references,
        "append_only_evidence": _append_only_evidence(dependencies),
        "billing_projection": billing_projection,
        "readiness": {
            "safe_to_open_deletion_request": safe_to_open_deletion_request,
            "safe_to_execute_deletion": safe_to_execute_deletion,
            "execution_enabled": execution_enabled,
            "execution_blockers": execution_blockers,
            "stop_conditions": stop_conditions,
        },
        "mutation_policy": {
            "mutation_mode": "dry_run_only",
            "mutations_performed": [],
            "deletes_performed": False,
            "anonymization_performed": False,
            "token_revocation_performed": False,
            "storage_removal_performed": False,
        },
        "actor_user_id": str(actor_user_id),
    }
    result["dry_run_generated_at"] = datetime.now(timezone.utc)
    result["dry_run_digest"] = compute_account_deletion_dry_run_digest(result)
    return result


def derive_account_deletion_stripe_provider_idempotency_key(
    *,
    request_id: str | UUID,
    billing_resolution_id: str | UUID,
    provider_subscription_id: str,
) -> dict[str, str]:
    normalized_request_id = str(request_id or "").strip()
    normalized_resolution_id = str(billing_resolution_id or "").strip()
    normalized_subscription_id = str(provider_subscription_id or "").strip()
    if not (
        normalized_request_id
        and normalized_resolution_id
        and normalized_subscription_id
    ):
        raise ValueError("invalid_account_deletion_stripe_idempotency_scope")
    provider_idempotency_key = ":".join(
        (
            "account_deletion",
            "stripe_billing",
            "v1",
            normalized_request_id,
            normalized_resolution_id,
            normalized_subscription_id,
        )
    )
    return {
        "provider_idempotency_key": provider_idempotency_key,
        "provider_idempotency_key_hash": _keyed_account_deletion_hash(
            provider_idempotency_key,
            purpose="account_deletion_stripe_provider_idempotency",
        ),
    }


def raise_if_stripe_billing_execution_disabled() -> None:
    if not settings.account_deletion_billing_execution_enabled:
        raise AccountDeletionExecutionDisabled(
            _STRIPE_BILLING_EXECUTION_DISABLED_BLOCKER
        )
    if settings.account_deletion_billing_execution_dry_run_only:
        raise AccountDeletionExecutionDisabled(
            "account_deletion_billing_execution_dry_run_only"
        )


def _canonical_projection_provider(inputs: Mapping[str, Any]) -> str | None:
    provider = (
        str(
            inputs.get("billing_resolution_provider")
            or inputs.get("membership_provider")
            or ""
        )
        .strip()
        .lower()
    )
    if provider in {"stripe", "apple_iap", "google_play_billing"}:
        return provider
    if provider in {"storekit", "ios", "apple"}:
        return "apple_iap"
    if provider in {"google", "google_play", "android"}:
        return "google_play_billing"
    provider_subscription_id = _coerce_provider_ref(
        inputs.get("billing_resolution_provider_subscription_id"),
        inputs.get("membership_provider_subscription_id"),
        inputs.get("latest_order_stripe_subscription_id"),
    )
    if provider_subscription_id and provider_subscription_id.startswith("sub_"):
        return "stripe"
    return None


def _canonical_membership_projection_provider(inputs: Mapping[str, Any]) -> str | None:
    provider = str(inputs.get("membership_provider") or "").strip().lower()
    if provider in {"stripe", "apple_iap", "google_play_billing"}:
        return provider
    if provider in {"storekit", "ios", "apple"}:
        return "apple_iap"
    if provider in {"google", "google_play", "android"}:
        return "google_play_billing"
    provider_subscription_id = _coerce_provider_ref(
        inputs.get("membership_provider_subscription_id"),
        inputs.get("latest_order_stripe_subscription_id"),
    )
    if provider_subscription_id and provider_subscription_id.startswith("sub_"):
        return "stripe"
    return None


def _billing_projection_payload(
    *,
    classification: str,
    inputs: dict[str, Any],
    provider: str | None = None,
    requires_billing_resolution: bool = False,
    future_billing_risk: bool = False,
    retained_billing_evidence_present: bool = False,
    recovery_required: bool = False,
    blocked_terminal: bool = False,
    failed_retryable: bool = False,
    storekit_guidance_required: bool = False,
    prefer_membership_provider_refs: bool = False,
) -> dict[str, Any]:
    provider = provider or _canonical_projection_provider(inputs)
    if prefer_membership_provider_refs:
        provider_subscription_id = _coerce_provider_ref(
            inputs.get("membership_provider_subscription_id"),
            inputs.get("latest_order_stripe_subscription_id"),
            inputs.get("billing_resolution_provider_subscription_id"),
        )
        provider_customer_id = _coerce_provider_ref(
            inputs.get("membership_provider_customer_id"),
            inputs.get("latest_order_stripe_customer_id"),
            inputs.get("stripe_customer_id"),
            inputs.get("billing_resolution_provider_customer_id"),
        )
    else:
        provider_subscription_id = _coerce_provider_ref(
            inputs.get("billing_resolution_provider_subscription_id"),
            inputs.get("membership_provider_subscription_id"),
            inputs.get("latest_order_stripe_subscription_id"),
        )
        provider_customer_id = _coerce_provider_ref(
            inputs.get("billing_resolution_provider_customer_id"),
            inputs.get("membership_provider_customer_id"),
            inputs.get("latest_order_stripe_customer_id"),
            inputs.get("stripe_customer_id"),
        )
    return {
        "classification": classification,
        "provider": provider,
        "requires_billing_resolution": requires_billing_resolution,
        "future_billing_risk": future_billing_risk,
        "retained_billing_evidence_present": retained_billing_evidence_present,
        "recovery_required": recovery_required,
        "blocked_terminal": blocked_terminal,
        "failed_retryable": failed_retryable,
        "storekit_guidance_required": storekit_guidance_required,
        "provider_subscription_id": provider_subscription_id,
        "provider_customer_id": provider_customer_id,
        "membership_status": inputs.get("membership_status"),
        "membership_source": inputs.get("membership_source"),
        "membership_expires_at": inputs.get("membership_expires_at"),
        "membership_canceled_at": inputs.get("membership_canceled_at"),
        "membership_ended_at": inputs.get("membership_ended_at"),
        "billing_resolution_status": inputs.get("billing_resolution_status"),
        "billing_resolution_id": inputs.get("billing_resolution_id"),
        "order_count": _coerce_int(inputs.get("order_count")),
        "payment_count": _coerce_int(inputs.get("payment_count")),
        "billing_log_count": _coerce_int(inputs.get("billing_log_count")),
        "archival_unblock_allowed": not requires_billing_resolution,
        "provider_mutation_planned": False,
        "dry_run_only": True,
    }


def _billing_projection_from_resolution(
    inputs: dict[str, Any],
) -> dict[str, Any] | None:
    status = str(inputs.get("billing_resolution_status") or "").strip()
    if not status:
        return None
    provider = _canonical_projection_provider(inputs)
    retained_evidence = (
        _coerce_bool(inputs.get("retained_billing_evidence_confirmed"))
        or _coerce_int(inputs.get("order_count")) > 0
        or _coerce_int(inputs.get("payment_count")) > 0
    )

    if status == "storekit_guidance_required":
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_STOREKIT,
            inputs=inputs,
            provider=provider,
            requires_billing_resolution=True,
            retained_billing_evidence_present=retained_evidence,
            storekit_guidance_required=True,
        )
    if status == "failed_retryable":
        return _billing_projection_payload(
            classification="billing_resolution_failed_retryable",
            inputs=inputs,
            provider=provider,
            requires_billing_resolution=True,
            retained_billing_evidence_present=retained_evidence,
            failed_retryable=True,
        )
    if status == "recovery_required":
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_STALE_MAPPING,
            inputs=inputs,
            provider=provider,
            requires_billing_resolution=True,
            retained_billing_evidence_present=retained_evidence,
            recovery_required=True,
        )
    if status == "blocked_terminal":
        return _billing_projection_payload(
            classification="billing_resolution_blocked_terminal",
            inputs=inputs,
            provider=provider,
            requires_billing_resolution=True,
            retained_billing_evidence_present=retained_evidence,
            blocked_terminal=True,
        )
    if status in _BILLING_RESOLUTION_STALE_PENDING_STATUSES:
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_ACTIVE
            if provider in {None, "stripe"}
            else _BILLING_CLASSIFICATION_EXTERNAL_ACTIVE,
            inputs=inputs,
            provider=provider,
            requires_billing_resolution=True,
            future_billing_risk=True,
            retained_billing_evidence_present=retained_evidence,
        )
    if status in _BILLING_RESOLUTION_NON_BLOCKING_STATUSES:
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_RETAINED_EVIDENCE_ONLY
            if retained_evidence
            else _BILLING_CLASSIFICATION_NONE,
            inputs=inputs,
            provider=provider,
            retained_billing_evidence_present=retained_evidence,
        )
    return None


def build_account_deletion_stripe_billing_execution_dry_run_plan(
    *,
    billing_projection: dict[str, Any],
    request_id: str | UUID | None = None,
    billing_resolution_id: str | UUID | None = None,
    provider_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    projection = _coerce_mapping(billing_projection)
    snapshot = _coerce_mapping(provider_snapshot)
    provider_subscription_id = _coerce_provider_ref(
        snapshot.get("id"),
        snapshot.get("subscription_id"),
        projection.get("provider_subscription_id"),
    )
    classification = str(projection.get("classification") or "").strip()
    provider_status = _lower_provider_status(snapshot.get("status"))
    cancel_at_period_end = _coerce_bool(snapshot.get("cancel_at_period_end"))
    multiple_live_subscriptions = _coerce_bool(
        snapshot.get("multiple_live_subscriptions")
        or projection.get("multiple_live_subscriptions")
    )
    requires_resolution = _coerce_bool(projection.get("requires_billing_resolution"))
    action_scope = {
        "request_id": str(request_id) if request_id is not None else None,
        "billing_resolution_id": str(billing_resolution_id)
        if billing_resolution_id is not None
        else projection.get("billing_resolution_id"),
        "provider": projection.get("provider") or "stripe",
        "provider_subscription_id": provider_subscription_id,
    }

    idempotency: dict[str, str] | None = None
    if request_id and billing_resolution_id and provider_subscription_id:
        idempotency = derive_account_deletion_stripe_provider_idempotency_key(
            request_id=request_id,
            billing_resolution_id=billing_resolution_id,
            provider_subscription_id=provider_subscription_id,
        )

    base = {
        "provider": "stripe",
        "phase": "4b1_dry_run",
        "classification": classification,
        "provider_status": provider_status or None,
        "provider_subscription_id": provider_subscription_id,
        "requires_future_billing_prevention": False,
        "would_mutate_provider": False,
        "planned_provider_action": "none",
        "refund_planned": False,
        "recovery_required": False,
        "blocked_terminal": False,
        "mutations_performed": [],
        "action_scope": action_scope,
        "provider_idempotency_key_hash": (
            idempotency["provider_idempotency_key_hash"] if idempotency else None
        ),
    }

    if multiple_live_subscriptions:
        return {
            **base,
            "planning_status": "recovery_required",
            "recovery_reason": "multiple_live_stripe_subscriptions",
            "recovery_required": True,
        }
    if requires_resolution and not provider_subscription_id:
        return {
            **base,
            "planning_status": "recovery_required",
            "recovery_reason": "missing_stripe_subscription_mapping",
            "recovery_required": True,
        }
    if provider_status in _STRIPE_BLOCKED_STATUSES or cancel_at_period_end:
        return {
            **base,
            "planning_status": "no_mutation_required",
            "verification_classification": "future_billing_already_blocked",
        }
    if classification in {
        _BILLING_CLASSIFICATION_CANCELED,
        _BILLING_CLASSIFICATION_EXPIRED,
        _BILLING_CLASSIFICATION_NONE,
        _BILLING_CLASSIFICATION_PAST_DUE,
        _BILLING_CLASSIFICATION_RETAINED_EVIDENCE_ONLY,
    }:
        return {
            **base,
            "planning_status": "no_mutation_required",
            "verification_classification": "no_future_billing_risk",
        }
    if classification == _BILLING_CLASSIFICATION_STALE_MAPPING:
        return {
            **base,
            "planning_status": "recovery_required",
            "recovery_reason": "stale_stripe_mapping",
            "recovery_required": True,
        }
    if (
        classification
        in {
            _BILLING_CLASSIFICATION_ACTIVE,
            _BILLING_CLASSIFICATION_TRIALING,
        }
        or provider_status in _STRIPE_FUTURE_BILLING_STATUSES
    ):
        return {
            **base,
            "planning_status": "would_prevent_future_billing",
            "requires_future_billing_prevention": True,
            "would_mutate_provider": True,
            "planned_provider_action": "would_cancel_subscription",
        }
    return {
        **base,
        "planning_status": "recovery_required",
        "recovery_reason": "unclassified_stripe_billing_state",
        "recovery_required": True,
    }


def build_account_deletion_stripe_billing_worker_dry_run_plan(
    billing_resolution: dict[str, Any],
) -> dict[str, Any]:
    row = _coerce_mapping(billing_resolution)
    provider_subscription_id = _coerce_provider_ref(row.get("provider_subscription_id"))
    projection = {
        "classification": _BILLING_CLASSIFICATION_ACTIVE,
        "provider": row.get("provider") or "stripe",
        "requires_billing_resolution": True,
        "provider_subscription_id": provider_subscription_id,
        "provider_customer_id": row.get("provider_customer_id"),
        "billing_resolution_id": row.get("id"),
    }
    if str(row.get("resolution_status") or "") in {
        "future_billing_blocked",
        "retained_evidence_confirmed",
        "not_required",
    }:
        projection["classification"] = _BILLING_CLASSIFICATION_RETAINED_EVIDENCE_ONLY
        projection["requires_billing_resolution"] = False
    return build_account_deletion_stripe_billing_execution_dry_run_plan(
        billing_projection=projection,
        request_id=row.get("request_id"),
        billing_resolution_id=row.get("id"),
        provider_snapshot=_coerce_mapping(row.get("provider_verification_snapshot")),
    )


def classify_account_deletion_stripe_webhook_reconciliation(
    *,
    event_type: str,
    payload: dict[str, Any],
    billing_resolution: dict[str, Any] | None,
) -> dict[str, Any]:
    row = _coerce_mapping(billing_resolution)
    body = _coerce_mapping(payload)
    observed_subscription_id = _coerce_provider_ref(
        body.get("id")
        if str(event_type).startswith("customer.subscription.")
        else None,
        body.get("subscription"),
    )
    observed_customer_id = _coerce_provider_ref(body.get("customer"))
    expected_subscription_id = _coerce_provider_ref(row.get("provider_subscription_id"))
    expected_customer_id = _coerce_provider_ref(row.get("provider_customer_id"))
    status = _lower_provider_status(body.get("status"))
    cancel_at_period_end = _coerce_bool(body.get("cancel_at_period_end"))
    resolution_status = str(row.get("resolution_status") or "").strip()

    base = {
        "provider": "stripe",
        "event_type": str(event_type or ""),
        "matched": False,
        "classification": "no_matching_resolution",
        "provider_subscription_id": observed_subscription_id,
        "provider_customer_id": observed_customer_id,
        "prepared_update": {},
        "mutations_performed": [],
    }
    if not row:
        return base
    if (
        expected_subscription_id
        and observed_subscription_id != expected_subscription_id
    ):
        return {
            **base,
            "classification": "conflict",
            "conflict_reason": "subscription_mismatch",
        }
    if (
        expected_customer_id
        and observed_customer_id
        and observed_customer_id != expected_customer_id
    ):
        return {
            **base,
            "classification": "conflict",
            "conflict_reason": "customer_mismatch",
        }

    prepared_update = {
        "billing_resolution_id": row.get("id"),
        "provider_subscription_id": expected_subscription_id
        or observed_subscription_id,
        "provider_customer_id": expected_customer_id or observed_customer_id,
        "provider_verification_snapshot": {
            "event_type": str(event_type or ""),
            "status": status or None,
            "cancel_at_period_end": cancel_at_period_end,
        },
    }
    if resolution_status in {
        "future_billing_blocked",
        "retained_evidence_confirmed",
        "not_required",
    }:
        classification = "duplicate_or_completed"
    elif str(event_type) == "customer.subscription.deleted" or status == "canceled":
        classification = "future_billing_blocked_evidence"
        prepared_update["resolution_status"] = "future_billing_blocked"
    elif str(event_type) == "customer.subscription.updated" and cancel_at_period_end:
        classification = "future_billing_prevention_evidence"
        prepared_update["resolution_status"] = "future_billing_blocked"
    elif str(event_type).startswith("invoice.payment_"):
        classification = "webhook_lag_or_billing_evidence"
    else:
        classification = "webhook_lag"
    return {
        **base,
        "matched": True,
        "classification": classification,
        "prepared_update": prepared_update,
    }


async def build_account_deletion_billing_projection(
    *,
    user_id: str | UUID,
    now: datetime | None = None,
) -> dict[str, Any]:
    inputs = await account_deletion_repo.read_billing_projection_inputs(user_id)
    if not inputs.get("billing_projection_available", True):
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_STALE_MAPPING,
            inputs=inputs,
            requires_billing_resolution=True,
            recovery_required=True,
        )

    retained_evidence = (
        _coerce_int(inputs.get("order_count")) > 0
        or _coerce_int(inputs.get("payment_count")) > 0
        or _coerce_int(inputs.get("billing_log_count")) > 0
    )
    membership_status = str(inputs.get("membership_status") or "").strip().lower()
    membership_source = str(inputs.get("membership_source") or "").strip().lower()
    has_membership = bool(inputs.get("membership_id"))
    provider = _canonical_projection_provider(inputs)
    membership_provider = _canonical_membership_projection_provider(inputs)
    billing_resolution_status = str(
        inputs.get("billing_resolution_status") or ""
    ).strip()
    provider_subscription_id = _coerce_provider_ref(
        inputs.get("membership_provider_subscription_id"),
        inputs.get("latest_order_stripe_subscription_id"),
    )
    provider_customer_id = _coerce_provider_ref(
        inputs.get("membership_provider_customer_id"),
        inputs.get("latest_order_stripe_customer_id"),
        inputs.get("stripe_customer_id"),
    )
    has_provider_subscription = bool(provider_subscription_id)
    has_provider_mapping = bool(
        provider_subscription_id or provider_customer_id or provider
    )

    # The credit is paid access, not evidence of a renewable subscription.
    # Unknown provider work must be resolved before identity anonymization.
    if inputs.get('education_pending_order') or inputs.get('education_billing_pending'):
        return _billing_projection_payload(classification=_BILLING_CLASSIFICATION_STALE_MAPPING,
            inputs=inputs,requires_billing_resolution=True,future_billing_risk=True,
            retained_billing_evidence_present=True,recovery_required=True)
    if inputs.get('education_credit_recorded'):
        relation_state=inputs.get('education_relation_state')
        if relation_state:
            bound=dict(inputs)
            bound['membership_provider_subscription_id']=inputs.get('education_relation_subscription_id')
            bound['membership_provider_customer_id']=inputs.get('education_relation_customer_id')
            uncertain=relation_state in ('pending','unknown','manual_review')
            canceled=inputs.get('education_relation_canceled') is True and not uncertain
            return _billing_projection_payload(classification=_BILLING_CLASSIFICATION_STALE_MAPPING if uncertain else
                _BILLING_CLASSIFICATION_CANCELED if canceled else _BILLING_CLASSIFICATION_ACTIVE,
                inputs=bound,provider=inputs.get('education_relation_provider'),requires_billing_resolution=not canceled,
                future_billing_risk=not canceled,retained_billing_evidence_present=True,recovery_required=uncertain,
                prefer_membership_provider_refs=True)
        if inputs.get('education_subscription_unresolved'):
            return _billing_projection_payload(classification=_BILLING_CLASSIFICATION_STALE_MAPPING,inputs=inputs,
                requires_billing_resolution=True,future_billing_risk=True,retained_billing_evidence_present=True,recovery_required=True)
        # An old provider reference is acceptable only after a terminal registry
        # observation. The repository supplies no open relation in this case.
        projection=_billing_projection_payload(classification=_BILLING_CLASSIFICATION_RETAINED_EVIDENCE_ONLY,
            inputs=inputs,retained_billing_evidence_present=True)
        projection['education_one_time_access']=True
        return projection

    membership_is_active = membership_status_utils.is_membership_row_active(
        {
            "status": membership_status,
            "expires_at": inputs.get("membership_expires_at"),
        },
        now=now,
    )
    if membership_status in {"past_due", "unpaid"}:
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_PAST_DUE,
            inputs=inputs,
            provider=provider,
            retained_billing_evidence_present=(
                retained_evidence or has_provider_mapping or has_membership
            ),
        )

    if membership_status == "canceled":
        if not membership_is_active:
            return _billing_projection_payload(
                classification=_BILLING_CLASSIFICATION_EXPIRED,
                inputs=inputs,
                provider=provider,
                retained_billing_evidence_present=retained_evidence,
            )
        if billing_resolution_status in _BILLING_RESOLUTION_HARD_STATUSES:
            from_resolution = _billing_projection_from_resolution(inputs)
            if from_resolution is not None:
                return from_resolution
        if (
            billing_resolution_status
            and billing_resolution_status not in _BILLING_RESOLUTION_KNOWN_STATUSES
        ):
            return _billing_projection_payload(
                classification=_BILLING_CLASSIFICATION_STALE_MAPPING,
                inputs=inputs,
                provider=membership_provider or provider,
                requires_billing_resolution=True,
                retained_billing_evidence_present=retained_evidence,
                recovery_required=True,
            )
        effective_membership_provider = membership_provider or provider
        if effective_membership_provider not in {None, "stripe"}:
            return _billing_projection_payload(
                classification=_BILLING_CLASSIFICATION_EXTERNAL_ACTIVE,
                inputs=inputs,
                provider=effective_membership_provider,
                requires_billing_resolution=True,
                future_billing_risk=True,
                retained_billing_evidence_present=retained_evidence,
                storekit_guidance_required=effective_membership_provider
                in {"apple_iap", "google_play_billing"},
            )
        if membership_source == "purchase" and (
            membership_provider != "stripe" or not has_provider_subscription
        ):
            return _billing_projection_payload(
                classification=_BILLING_CLASSIFICATION_STALE_MAPPING,
                inputs=inputs,
                provider=membership_provider or provider,
                requires_billing_resolution=True,
                retained_billing_evidence_present=retained_evidence,
                recovery_required=True,
            )
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_CANCELED,
            inputs=inputs,
            provider=membership_provider or provider or "stripe",
            retained_billing_evidence_present=(
                retained_evidence or has_provider_mapping
            ),
            prefer_membership_provider_refs=True,
        )

    from_resolution = _billing_projection_from_resolution(inputs)
    if from_resolution is not None:
        return from_resolution

    if not has_membership:
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_RETAINED_EVIDENCE_ONLY
            if retained_evidence
            else _BILLING_CLASSIFICATION_NONE,
            inputs=inputs,
            provider=provider,
            retained_billing_evidence_present=retained_evidence,
        )

    if not membership_is_active:
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_EXPIRED,
            inputs=inputs,
            provider=provider,
            retained_billing_evidence_present=retained_evidence,
        )

    if membership_source != "purchase" and not has_provider_mapping:
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_RETAINED_EVIDENCE_ONLY
            if retained_evidence
            else _BILLING_CLASSIFICATION_NONE,
            inputs=inputs,
            provider=provider,
            retained_billing_evidence_present=retained_evidence,
        )

    if (
        membership_source == "purchase"
        and not has_provider_subscription
        and not provider
    ):
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_STALE_MAPPING,
            inputs=inputs,
            provider=provider,
            requires_billing_resolution=True,
            retained_billing_evidence_present=retained_evidence,
            recovery_required=True,
        )

    if provider in {"apple_iap", "google_play_billing"}:
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_EXTERNAL_ACTIVE,
            inputs=inputs,
            provider=provider,
            requires_billing_resolution=True,
            future_billing_risk=True,
            retained_billing_evidence_present=retained_evidence,
            storekit_guidance_required=True,
        )

    if _coerce_bool(inputs.get("has_trial_evidence")):
        return _billing_projection_payload(
            classification=_BILLING_CLASSIFICATION_TRIALING,
            inputs=inputs,
            provider=provider,
            requires_billing_resolution=True,
            future_billing_risk=True,
            retained_billing_evidence_present=retained_evidence,
        )

    return _billing_projection_payload(
        classification=_BILLING_CLASSIFICATION_ACTIVE,
        inputs=inputs,
        provider=provider or "stripe",
        requires_billing_resolution=True,
        future_billing_risk=True,
        retained_billing_evidence_present=retained_evidence,
    )


def _normalize_optional_reason(value: str | None) -> str:
    normalized = str(value or "").strip()
    return normalized or "operator_account_deletion_execution"


def _raise_if_execution_disabled() -> None:
    if not settings.account_deletion_executor_enabled:
        raise AccountDeletionExecutionDisabled(_EXECUTION_DISABLED_BLOCKER)


def _provider_auth_authority_available() -> bool:
    return bool(settings.supabase_url and settings.supabase_service_role_key)


def _storage_pairs_from_references(
    storage_references: list[dict[str, Any]],
) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for reference in storage_references:
        if reference.get("exists") is False:
            continue
        bucket = str(reference.get("bucket") or "").strip()
        storage_path = str(reference.get("storage_path") or "").strip().lstrip("/")
        if bucket and storage_path:
            pairs.append((bucket, storage_path))
    return pairs


def _cleanup_metadata(
    cleanup: Mapping[str, Any] | None,
    *,
    dry_run_digest: str,
    phase: str,
) -> dict[str, Any]:
    report = dict(cleanup or {})
    return {
        "dry_run_digest": dry_run_digest,
        "phase": phase,
        "status": str(report.get("status") or "not_requested"),
        "requested_asset_count": int(report.get("requested_asset_count") or 0),
        "eligible_asset_count": int(report.get("eligible_asset_count") or 0),
        "deleted_asset_count": int(report.get("deleted_asset_count") or 0),
        "blocked_asset_count": int(report.get("blocked_asset_count") or 0),
        "skipped_retained_asset_count": int(
            report.get("skipped_retained_asset_count") or 0
        ),
        "deleted_object_count": int(report.get("deleted_object_count") or 0),
        "remaining_object_count": int(report.get("remaining_object_count") or 0),
        "failed_object_count": int(report.get("failed_object_count") or 0),
        "storage_removal_performed": bool(report.get("storage_removal_performed")),
        "blocked_assets": list(report.get("blocked_assets") or []),
        "skipped_assets": list(report.get("skipped_assets") or []),
        "spool_cleanup_failures": list(report.get("spool_cleanup_failures") or []),
        "storage_cleanup": dict(report.get("storage_cleanup") or {}),
    }


def _cleanup_failed(cleanup: Mapping[str, Any] | None) -> bool:
    report = dict(cleanup or {})
    return (
        str(report.get("status") or "") != "completed"
        or int(report.get("blocked_asset_count") or 0) != 0
        or int(report.get("remaining_object_count") or 0) != 0
        or int(report.get("failed_object_count") or 0) != 0
    )


async def _execute_personal_profile_media_cleanup_or_fail(
    *,
    request_id: str,
    subject_user_id: str | UUID,
    actor_user_id: str | UUID | None,
    media_asset_ids: Iterable[str],
    ownership_proofs: Mapping[str, Iterable[str]] | None = None,
    dry_run_digest: str,
) -> dict[str, Any]:
    requested_ids = sorted(
        {
            str(media_asset_id or "").strip()
            for media_asset_id in media_asset_ids
            if str(media_asset_id or "").strip()
        }
    )
    if not requested_ids:
        return {
            "status": "completed",
            "requested_asset_count": 0,
            "eligible_asset_count": 0,
            "deleted_asset_count": 0,
            "blocked_asset_count": 0,
            "skipped_retained_asset_count": 0,
            "deleted_object_count": 0,
            "remaining_object_count": 0,
            "failed_object_count": 0,
            "storage_removal_performed": False,
            "blocked_assets": [],
            "skipped_assets": [],
            "spool_cleanup_failures": [],
            "storage_cleanup": {"deleted": [], "remaining": []},
        }

    await account_deletion_repo.append_account_deletion_event(
        request_id=request_id,
        subject_user_id=subject_user_id,
        actor_user_id=actor_user_id,
        event_type="media_lifecycle_cleanup_requested",
        event_metadata={
            "dry_run_digest": dry_run_digest,
            "phase": "requested",
            "media_asset_count": len(requested_ids),
            "storage_removal_performed": False,
        },
    )
    try:
        cleanup = await media_cleanup.cleanup_account_deletion_personal_profile_media(
            subject_user_id=str(subject_user_id),
            media_asset_ids=requested_ids,
            ownership_proofs=dict(ownership_proofs or {}),
        )
    except Exception as exc:
        cleanup = {
            "status": "failed",
            "requested_asset_count": len(requested_ids),
            "eligible_asset_count": 0,
            "deleted_asset_count": 0,
            "blocked_asset_count": len(requested_ids),
            "skipped_retained_asset_count": 0,
            "deleted_object_count": 0,
            "remaining_object_count": 0,
            "failed_object_count": len(requested_ids),
            "storage_removal_performed": False,
            "blocked_assets": [
                {
                    "media_asset_id_hash": hashlib.sha256(
                        media_asset_id.encode("utf-8")
                    ).hexdigest(),
                    "reason": f"cleanup_exception:{type(exc).__name__}",
                }
                for media_asset_id in requested_ids
            ],
            "skipped_assets": [],
            "spool_cleanup_failures": [],
            "storage_cleanup": {"deleted": [], "remaining": []},
        }
    if _cleanup_failed(cleanup):
        metadata = _cleanup_metadata(
            cleanup,
            dry_run_digest=dry_run_digest,
            phase="failed",
        )
        metadata["reason"] = "personal_media_cleanup_failed"
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=subject_user_id,
            actor_user_id=actor_user_id,
            event_type="execution_failed",
            event_metadata=metadata,
        )
        await account_deletion_repo.synchronize_account_deletion_request_status(
            request_id=request_id,
            subject_user_id=subject_user_id,
            actor_user_id=actor_user_id,
            request_status="failed",
            reason="personal_media_cleanup_failed",
        )
        raise AccountDeletionExecutionVerificationFailed(
            "personal_media_cleanup_failed",
            details={"personal_media_cleanup": cleanup},
        )

    await account_deletion_repo.append_account_deletion_event(
        request_id=request_id,
        subject_user_id=subject_user_id,
        actor_user_id=actor_user_id,
        event_type="media_lifecycle_cleanup_requested",
        event_metadata=_cleanup_metadata(
            cleanup,
            dry_run_digest=dry_run_digest,
            phase="completed",
        ),
    )
    return cleanup


def _execution_stop_conditions(dry_run: dict[str, Any]) -> list[str]:
    readiness = dict(dry_run.get("readiness") or {})
    stop_conditions = [
        str(condition)
        for condition in readiness.get("stop_conditions", [])
        if str(condition or "").strip()
    ]
    if not readiness.get("safe_to_open_deletion_request"):
        stop_conditions.append("dry_run_not_safe_to_open_deletion_request")
    return sorted(dict.fromkeys(stop_conditions))


def _blocker_authority(surface: str) -> str:
    if surface in account_deletion_repo.EDUCATION_RETENTION_SURFACES:
        return 'education_package_implementation_contract'
    if surface in account_deletion_repo.DIPLOMA_RETENTION_SURFACES or surface == "app.assessment_review_heads":
        return "dipl_completion_implementation_authority_contract"
    if surface.startswith(
        ("app.memberships", "app.orders", "app.payments", "app.stripe")
    ):
        return "commerce_membership_contract"
    if surface.startswith(
        (
            "app.media",
            "app.profile_media",
            "storage.objects",
            "app.home_player",
            "app.special_offer_composite",
        )
    ):
        return "media_unified_authority_contract"
    if surface.startswith(("app.course", "app.lesson")):
        return "course_access_contract"
    if surface.startswith("app.classroom"):
        return "live_classroom_authority_contract"
    if surface.startswith(
        ("app.notifications", "app.notification", "app.user_devices")
    ):
        return "account_deletion_deactivation_contract"
    if surface.startswith(("app.referral", "app.invitations")):
        return "referral_membership_grant_contract"
    if surface.startswith("app.credential"):
        return "credential_authority_contract"
    if surface.startswith("app.assessment"):
        return "assessment_authority_contract"
    return "account_deletion_deactivation_contract"


def _blocker_resolution(surface: str) -> str:
    if surface.startswith(
        ("app.memberships", "app.orders", "app.payments", "app.stripe")
    ):
        return "operator_or_future_canonical_commerce_resolution_required"
    if surface.startswith(("app.courses", "app.course_", "app.classrooms")):
        return "operator_or_future_ownership_transfer_or_archive_required"
    if surface.startswith(("app.media", "app.profile_media", "storage.objects")):
        return "future_media_lifecycle_resolution_required"
    return "operator_or_future_canonical_resolution_required"


_LEGAL_RETENTION_SURFACES = frozenset(
    {
        *account_deletion_repo.DIPLOMA_RETENTION_SURFACES,
        "app.assessment_review_heads",
        "app.auth_events.subject",
        "app.auth_events.actor",
        "app.media_pipeline_events",
        "app.course_enrollments",
        "app.lesson_completions",
        "app.orders",
        "app.payments",
        "app.billing_logs.user_id",
        "app.billing_logs.related_order_id",
        "app.stripe_customers",
        "app.invitations.redeemed_by",
        "app.notifications",
        "app.notification_deliveries",
        "app.special_offer_lifecycle_events.actor_subject_id",
        "app.special_offer_key_art_moderation_events.actor_subject_id",
        "app.special_offer_key_art_binding_events.actor_subject_id",
        "app.classrooms.created_by_subject_id",
        "app.classroom_participants.subject_id",
        "app.classroom_participants.created_by_subject_id",
        "app.classroom_participants.updated_by_subject_id",
        "app.classroom_session_events.actor_subject_id",
        "app.referral_codes.redeemed_by_user_id",
        "app.e2e_trace_operator_authorities.granted_by_user_id",
        "app.assessment_attempts",
        "app.credentials",
        "app.credential_events",
        "app.credential_visibility_consents",
        "app.credential_definitions.examiner_user_id",
    }
)
_BILLING_RETENTION_SURFACES = frozenset(
    {
        "app.orders",
        "app.payments",
        "app.billing_logs.user_id",
        "app.billing_logs.related_order_id",
        "app.stripe_customers",
    }
) | account_deletion_repo.EDUCATION_RETENTION_SURFACES
_LEGAL_RETENTION_SURFACES = _LEGAL_RETENTION_SURFACES | account_deletion_repo.EDUCATION_RETENTION_SURFACES
_EXECUTION_CONTINUATION_SURFACES = frozenset(
    {
        "app.refresh_tokens",
        "app.refresh_tokens.active",
        "app.profile_media_placements",
        "app.notifications",
        "app.notification_deliveries",
        "app.notification_deliveries.pending",
        "app.notification_push_device_deliveries",
        "app.notification_push_device_deliveries.pending",
        "app.notification_preferences",
        "app.user_devices",
        "app.user_devices.active",
        "app.credential_visibility",
        "app.living_course_prospective_access",
    }
)
_TEMPORARY_LIFECYCLE_STOP_CONDITIONS = frozenset(
    {
        "subject_already_in_deletion_lifecycle",
        "profile_already_in_deletion_lifecycle",
    }
)
_GRANTED_MEMBERSHIP_SOURCES = account_deletion_repo.GRANTED_MEMBERSHIP_SOURCES
_HARD_BILLING_CLASSIFICATIONS = frozenset(
    {
        _BILLING_CLASSIFICATION_ACTIVE,
        _BILLING_CLASSIFICATION_TRIALING,
        _BILLING_CLASSIFICATION_STALE_MAPPING,
        _BILLING_CLASSIFICATION_STOREKIT,
        _BILLING_CLASSIFICATION_EXTERNAL_ACTIVE,
        "billing_resolution_failed_retryable",
        "billing_resolution_blocked_terminal",
    }
)


def _self_service_item(
    *,
    code: str,
    surface: str,
    severity: str,
    row_count: int | None = None,
    authority: str | None = None,
    resolution: str | None = None,
    message: str,
    action: str | None = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "surface": surface,
        "severity": severity,
        "row_count": row_count if row_count is None else int(row_count),
        "authority": authority or _blocker_authority(surface),
        "resolution": resolution or _blocker_resolution(surface),
        "message": message,
        "action": action,
    }


def _practice_booking_blocker(row_count=None):
    return _self_service_item(
        code="practice_booking_not_finished",
        surface=account_deletion_repo.PRACTICE_LIVE_BOOKING_SURFACE,
        severity="blocking", row_count=row_count,
        authority="practice_session_authority_contract",
        resolution="cancel_before_start_or_wait_until_scheduled_end",
        message=text_catalog_service.practice_text("practice.account.deletion_blocked"),
        action="cancel_practice_booking_or_wait",
    )


async def _execute_app_mutations_with_practice_guard(**kwargs):
    try:
        return await account_deletion_repo.execute_account_deletion_app_mutations(**kwargs)
    except account_deletion_repo.PracticeBookingNotFinished:
        raise AccountDeletionExecutionBlocked(
            "practice_booking_not_finished",
            details={"blockers": [_practice_booking_blocker()]},
        ) from None
    except account_deletion_repo.MembershipClosureUnresolved as exc:
        # Nothing was committed: the executor raised before any write, so the
        # user keeps an unchanged account and a Swedish explanation.
        raise AccountDeletionExecutionBlocked(
            "membership_closure_unresolved",
            details={"reason": exc.code, "message": _COPY_MEMBERSHIP_CLOSURE_UNRESOLVED},
        ) from None


async def _stop_stripe_renewal_for_deletion(user_id: str) -> str:
    try:
        outcome = await subscription_service.cancel_subscription_intent({"id": user_id})
    except subscription_service.SubscriptionError as exc:
        raise AccountDeletionExecutionBlocked(
            "stripe_subscription_cancellation_failed",
            details={
                "message": _COPY_STRIPE_CANCELLATION_FAILED,
                "provider_detail": str(getattr(exc, "detail", "") or ""),
            },
        ) from exc
    subscription_id = _coerce_provider_ref(outcome.get("subscription_id"))
    if not bool(outcome.get("cancel_at_period_end")) or subscription_id is None:
        raise AccountDeletionExecutionBlocked(
            "stripe_subscription_cancellation_unconfirmed",
            details={"message": _COPY_STRIPE_CANCELLATION_FAILED},
        )
    return subscription_id


def _dependency_blocker_code(surface: str) -> str:
    normalized = surface.replace(".", "_").replace("-", "_")
    return f"dependency_requires_governed_handling:{normalized}"


def _stop_condition_blocker_code(condition: str) -> str:
    normalized = condition.replace(".", "_").replace(":", "_")
    return f"stop_condition:{normalized}"


def _projection_membership_status(projection: Mapping[str, Any]) -> str:
    return str(projection.get("membership_status") or "").strip().lower()


def _projection_membership_is_active(projection: Mapping[str, Any]) -> bool:
    status = _projection_membership_status(projection)
    if not status:
        return False
    return membership_status_utils.is_membership_row_active(
        {
            "status": status,
            "expires_at": projection.get("membership_expires_at"),
        }
    )


def _membership_closure_plan(billing_projection: Mapping[str, Any]) -> dict[str, Any]:
    projection = dict(billing_projection or {})
    status = _projection_membership_status(projection)
    active = _projection_membership_is_active(projection)
    source = str(projection.get("membership_source") or "").strip().lower()
    provider = str(projection.get("provider") or "").strip().lower() or None
    subscription_id = _coerce_provider_ref(projection.get("provider_subscription_id"))
    classification = str(projection.get("classification") or "").strip()
    requires_resolution = bool(projection.get("requires_billing_resolution"))
    education_one_time = projection.get("education_one_time_access") is True
    free = membership_tier_from_row(
        {
            "status": projection.get("membership_status"),
            "source": projection.get("membership_source"),
            "expires_at": projection.get("membership_expires_at"),
        }
    ) == "free"
    plan = {
        "mode": MEMBERSHIP_CLOSURE_NONE,
        "source": source or None,
        "provider": provider,
        "provider_subscription_id": subscription_id,
        "classification": classification or None,
    }
    if (
        (status == "canceled" or education_one_time)
        and active
        and not requires_resolution
        and (classification == _BILLING_CLASSIFICATION_CANCELED or education_one_time)
    ):
        plan["mode"] = MEMBERSHIP_CLOSURE_RELINQUISH_CANCELED
        return plan
    if status != "active" or not active or free:
        return plan
    if (
        classification
        in {
            _BILLING_CLASSIFICATION_STALE_MAPPING,
            "billing_resolution_failed_retryable",
            "billing_resolution_blocked_terminal",
        }
        or bool(projection.get("recovery_required"))
        or bool(projection.get("blocked_terminal"))
        or bool(projection.get("failed_retryable"))
    ):
        plan["mode"] = MEMBERSHIP_CLOSURE_RECOVERY
        return plan
    if (
        provider in {"apple_iap", "google_play_billing"}
        or classification
        in {_BILLING_CLASSIFICATION_STOREKIT, _BILLING_CLASSIFICATION_EXTERNAL_ACTIVE}
        or bool(projection.get("storekit_guidance_required"))
    ):
        plan["mode"] = MEMBERSHIP_CLOSURE_EXTERNAL_PROVIDER
        return plan
    if source in _GRANTED_MEMBERSHIP_SOURCES:
        # A customer mapping from an earlier purchase does not make the grant
        # renewable; only a subscription reference does, and that is support's.
        plan["mode"] = (
            MEMBERSHIP_CLOSURE_RETIRE_GRANTED
            if subscription_id is None
            else MEMBERSHIP_CLOSURE_RECOVERY
        )
        return plan
    if (
        source == "purchase"
        and provider in {None, "stripe"}
        and subscription_id is not None
        and classification
        in {_BILLING_CLASSIFICATION_ACTIVE, _BILLING_CLASSIFICATION_TRIALING}
    ):
        plan["mode"] = MEMBERSHIP_CLOSURE_STOP_STRIPE_RENEWAL
        return plan
    plan["mode"] = MEMBERSHIP_CLOSURE_RECOVERY
    return plan


def _archival_notice_for_surface(surface: str, row_count: Any) -> dict[str, Any] | None:
    if surface not in _LEGAL_RETENTION_SURFACES:
        return None
    message = (
        _COPY_ARCHIVAL_NOTICE
        if surface in _BILLING_RETENTION_SURFACES
        else "Historik och granskningsloggar sparas enligt lag och blockerar inte raderingen."
    )
    return _self_service_item(
        code=f"legal_retention_notice:{surface.replace('.', '_')}",
        surface=surface,
        severity="notice",
        row_count=row_count if row_count is None else int(row_count),
        authority=_blocker_authority(surface),
        resolution="retained_as_legal_or_audit_evidence",
        message=message,
    )


def _self_service_taxonomy_from_dry_run(dry_run: dict[str, Any]) -> dict[str, Any]:
    hard_blockers: list[dict[str, Any]] = []
    temporary_blockers: list[dict[str, Any]] = []
    archival_notices: list[dict[str, Any]] = []
    informational_notices: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def add(collection: list[dict[str, Any]], item: dict[str, Any]) -> None:
        key = (str(item.get("severity") or ""), str(item.get("code") or ""))
        if key in seen:
            return
        seen.add(key)
        collection.append(item)

    billing_projection = dict(dry_run.get("billing_projection") or {})
    membership_status = _projection_membership_status(billing_projection)
    membership_active = _projection_membership_is_active(billing_projection)
    membership_free = membership_tier_from_row(
        {
            "status": billing_projection.get("membership_status"),
            "source": billing_projection.get("membership_source"),
            "expires_at": billing_projection.get("membership_expires_at"),
        }
    ) == "free"
    billing_classification = str(billing_projection.get("classification") or "").strip()
    requires_billing_resolution = bool(
        billing_projection.get("requires_billing_resolution")
    )
    retained_billing_evidence = bool(
        billing_projection.get("retained_billing_evidence_present")
    ) or any(
        int(billing_projection.get(key) or 0) > 0
        for key in ("order_count", "payment_count", "billing_log_count")
    )
    closure = _membership_closure_plan(billing_projection)
    closure_mode = str(closure["mode"])
    requires_relinquish = closure_mode in _ACKNOWLEDGED_CLOSURE_MODES

    if membership_status in {"past_due", "unpaid"}:
        add(
            archival_notices,
            _self_service_item(
                code="membership_past_due_billing_retention_notice",
                surface="app.memberships",
                severity="notice",
                row_count=1,
                authority="commerce_membership_contract",
                resolution="retained_billing_evidence_does_not_block_account_deletion",
                message=_COPY_PAST_DUE_MEMBERSHIP_NOTICE,
            ),
        )
    elif closure_mode == MEMBERSHIP_CLOSURE_STOP_STRIPE_RENEWAL:
        add(
            temporary_blockers,
            _self_service_item(
                code=_PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_REQUIRED,
                surface="app.memberships",
                severity="action_required",
                row_count=1,
                authority="commerce_membership_contract",
                resolution="stop_stripe_renewal_and_acknowledge_immediate_access_relinquish",
                message=_COPY_STRIPE_RENEWAL_STOPS_NOTICE,
                action="acknowledge_premium_access_relinquish",
            ),
        )
    elif closure_mode == MEMBERSHIP_CLOSURE_RETIRE_GRANTED:
        add(
            temporary_blockers,
            _self_service_item(
                code=_PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_REQUIRED,
                surface="app.memberships",
                severity="action_required",
                row_count=1,
                authority="commerce_membership_contract",
                resolution="retire_granted_membership_and_acknowledge_immediate_access_relinquish",
                message=_COPY_GRANTED_MEMBERSHIP_RETIRES_BY_SOURCE.get(
                    str(closure.get("source") or ""),
                    _COPY_GRANTED_MEMBERSHIP_RETIRES_NOTICE,
                ),
                action="acknowledge_premium_access_relinquish",
            ),
        )
    elif closure_mode == MEMBERSHIP_CLOSURE_RELINQUISH_CANCELED:
        add(
            temporary_blockers,
            _self_service_item(
                code=_PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_REQUIRED,
                surface="app.memberships",
                severity="action_required",
                row_count=1,
                authority="commerce_membership_contract",
                resolution="acknowledge_immediate_premium_access_relinquish",
                message=_COPY_RELINQUISH_TEMPORARY_BLOCKER,
                action="acknowledge_premium_access_relinquish",
            ),
        )
    elif closure_mode == MEMBERSHIP_CLOSURE_EXTERNAL_PROVIDER:
        add(
            hard_blockers,
            _self_service_item(
                code=f"billing_resolution_required:{billing_classification or _BILLING_CLASSIFICATION_EXTERNAL_ACTIVE}",
                surface="app.memberships",
                severity="blocking",
                row_count=1,
                authority="commerce_membership_contract",
                resolution="cancel_subscription_with_store_provider_before_account_deletion",
                message=_COPY_EXTERNAL_PROVIDER_BLOCKER,
                action="cancel_subscription_with_store_provider",
            ),
        )
    elif (
        closure_mode == MEMBERSHIP_CLOSURE_RECOVERY
        or billing_classification in _HARD_BILLING_CLASSIFICATIONS
        or requires_billing_resolution
    ):
        add(
            hard_blockers,
            _self_service_item(
                code=f"billing_resolution_required:{billing_classification or 'unknown'}",
                surface="app.memberships",
                severity="blocking",
                row_count=1 if membership_status else None,
                authority="commerce_membership_contract",
                resolution="resolve_billing_or_provider_state_before_account_deletion",
                message=_COPY_BILLING_RECOVERY_BLOCKER,
                action="resolve_membership_or_billing_state",
            ),
        )

    if membership_free:
        add(
            archival_notices,
            _self_service_item(
                code="free_membership_retention_notice",
                surface="app.memberships",
                severity="notice",
                row_count=1,
                authority="commerce_membership_contract",
                resolution="retained_membership_does_not_block_account_deletion",
                message=_COPY_FREE_MEMBERSHIP_NOTICE,
            ),
        )

    # The membership row with its provider references is archive material in
    # itself, so the archive notice follows a paid relation as well as rows.
    paid_relation_present = bool(
        billing_projection.get("provider_subscription_id")
        or billing_projection.get("provider_customer_id")
    )
    if retained_billing_evidence or paid_relation_present:
        add(
            archival_notices,
            _self_service_item(
                code="billing_history_retained_legal_notice",
                surface="commerce_retention",
                severity="notice",
                row_count=None,
                authority="commerce_membership_contract",
                resolution="retained_as_legal_accounting_evidence",
                message=_COPY_ARCHIVAL_NOTICE,
            ),
        )
        add(
            archival_notices,
            _self_service_item(
                code="bookkeeping_archive_retention_notice",
                surface="commerce_retention",
                severity="notice",
                row_count=None,
                authority="commerce_membership_contract",
                resolution="retained_in_bookkeeping_archive_keyed_to_tombstone_id",
                message=_COPY_BOOKKEEPING_ARCHIVE_NOTICE,
            ),
        )

    if membership_status in {"expired", "inactive"} or (
        membership_status == "canceled" and not membership_active
    ):
        add(
            informational_notices,
            _self_service_item(
                code="historical_premium_access_existed",
                surface="app.memberships",
                severity="info",
                row_count=1,
                authority="commerce_membership_contract",
                resolution="historical_membership_does_not_block_deletion",
                message="Tidigare premiumåtkomst finns i historiken men blockerar inte raderingen.",
            ),
        )

    for dependency in dry_run.get("dependencies") or []:
        surface = str(dependency.get("surface") or "unknown")
        row_count = dependency.get("row_count")
        if row_count is not None and int(row_count) > 0:
            archival_notice = _archival_notice_for_surface(surface, row_count)
            if archival_notice is not None:
                add(archival_notices, archival_notice)
        if surface in _EXECUTION_CONTINUATION_SURFACES and not dependency.get(
            "blocking"
        ):
            continue
        if surface == account_deletion_repo.PRACTICE_LIVE_BOOKING_SURFACE and dependency.get("blocking"):
            add(hard_blockers, _practice_booking_blocker(row_count))
            continue
        if surface == "app.memberships":
            if requires_relinquish:
                continue
            if dependency.get("blocking") and not any(
                item.get("surface") == "app.memberships" for item in hard_blockers
            ):
                add(
                    hard_blockers,
                    _self_service_item(
                        code=_dependency_blocker_code(surface),
                        surface=surface,
                        severity="blocking",
                        row_count=row_count if row_count is None else int(row_count),
                        authority="commerce_membership_contract",
                        resolution="resolve_membership_state_before_account_deletion",
                        message="Medlemskapet behöver lösas innan kontot kan raderas.",
                        action="resolve_membership_or_billing_state",
                    ),
                )
            continue
        if _dependency_unknown(dependency):
            add(
                hard_blockers,
                _self_service_item(
                    code=f"dependency_inspection_unknown:{surface}",
                    surface=surface,
                    severity="blocking",
                    row_count=None,
                    message="Kontot har ett beroende som måste kontrolleras innan radering.",
                    action="support_required",
                ),
            )
            continue
        if not dependency.get("blocking"):
            continue
        add(
            hard_blockers,
            _self_service_item(
                code=_dependency_blocker_code(surface),
                surface=surface,
                severity="blocking",
                row_count=row_count if row_count is None else int(row_count),
                message=(
                    "Kontot äger innehåll som behöver flyttas eller arkiveras först."
                    if any(
                        token in surface
                        for token in (
                            "courses",
                            "course_",
                            "classrooms.owner",
                            "teacher",
                            "media_assets",
                            "home_player",
                            "special_offers.teacher",
                        )
                    )
                    else "Kontot har ett beroende som måste lösas innan radering."
                ),
                action="support_required",
            ),
        )

    readiness = dict(dry_run.get("readiness") or {})
    dependency_surfaces = {
        str(dependency.get("surface") or "unknown")
        for dependency in dry_run.get("dependencies") or []
        if dependency.get("blocking")
    }
    for condition in readiness.get("stop_conditions") or []:
        condition_text = str(condition or "").strip()
        if not condition_text:
            continue
        if condition_text in _TEMPORARY_LIFECYCLE_STOP_CONDITIONS:
            add(
                temporary_blockers,
                _self_service_item(
                    code=_stop_condition_blocker_code(condition_text),
                    surface="account_deletion_lifecycle",
                    severity="action_required",
                    row_count=None,
                    authority="account_deletion_deactivation_contract",
                    resolution="wait_for_current_deletion_lifecycle_state",
                    message=_COPY_QUEUED_NOTICE,
                    action="wait_for_deletion_lifecycle",
                ),
            )
            continue
        if condition_text.startswith("dependency_requires_governed_handling:"):
            surface = condition_text.split(":", 1)[1]
            if surface in dependency_surfaces:
                continue
            if surface in _LEGAL_RETENTION_SURFACES:
                continue
        surface = (
            condition_text.split(":", 1)[1] if ":" in condition_text else "account"
        )
        add(
            hard_blockers,
            _self_service_item(
                code=_stop_condition_blocker_code(condition_text),
                surface=surface,
                severity="blocking",
                row_count=None,
                message=(
                    "Kontoidentiteten behöver kontrolleras innan radering."
                    if "auth_user_and_auth_subject_email_mismatch" in condition_text
                    else "Kontot har ett beroende som måste kontrolleras innan radering."
                ),
                action="support_required",
            ),
        )

    non_executable_temporary = [
        item
        for item in temporary_blockers
        if item.get("code") != _PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_REQUIRED
    ]
    can_execute_from_taxonomy = not hard_blockers and not non_executable_temporary
    if can_execute_from_taxonomy:
        add(
            informational_notices,
            _self_service_item(
                code="personal_data_erasure_notice",
                surface="account",
                severity="info",
                row_count=None,
                authority="account_deletion_deactivation_contract",
                resolution="erased_or_anonymized_by_the_deletion_executor",
                message=_COPY_ERASURE_NOTICE,
            ),
        )
        add(
            informational_notices,
            _self_service_item(
                code="account_deletion_ready",
                surface="account",
                severity="info",
                row_count=None,
                authority="account_deletion_deactivation_contract",
                resolution="backend_executor_can_run_after_required_confirmations",
                message=_COPY_READY_NOTICE,
            ),
        )

    return {
        "hard_blockers": hard_blockers,
        "temporary_blockers": temporary_blockers,
        "archival_notices": archival_notices,
        "informational_notices": informational_notices,
        "requires_premium_access_relinquish_acknowledgement": requires_relinquish,
        "membership_closure_mode": closure_mode,
        "can_execute_from_taxonomy": can_execute_from_taxonomy,
    }


def _self_service_blockers_from_dry_run(
    dry_run: dict[str, Any],
) -> list[dict[str, Any]]:
    return list(_self_service_taxonomy_from_dry_run(dry_run)["hard_blockers"])


async def build_self_service_deletion_preflight(
    current_user: dict[str, Any],
) -> dict[str, Any]:
    user_id = str(current_user["id"])
    dry_run = await build_account_deletion_dry_run(
        user_id=user_id,
        actor_user_id=user_id,
    )
    taxonomy = _self_service_taxonomy_from_dry_run(dry_run)
    hard_blockers = list(taxonomy["hard_blockers"])
    temporary_blockers = list(taxonomy["temporary_blockers"])
    archival_notices = list(taxonomy["archival_notices"])
    informational_notices = list(taxonomy["informational_notices"])
    execution_enabled = bool(settings.account_deletion_self_service_executor_enabled)
    execution_blockers = _self_service_execution_blockers(user_id)
    can_execute = bool(taxonomy["can_execute_from_taxonomy"]) and not execution_blockers
    status = "eligible" if taxonomy["can_execute_from_taxonomy"] else "blocked"
    _metric_inc(metrics.account_deletion_preflight_total, status)
    return {
        "status": status,
        "can_execute": can_execute,
        "request_id": None,
        "preflight_digest": dry_run["dry_run_digest"],
        "generated_at": dry_run["dry_run_generated_at"],
        "subject_state": str(
            (dry_run.get("target") or {}).get("subject_deletion_state") or "active"
        ),
        "blockers": hard_blockers,
        "hard_blockers": hard_blockers,
        "temporary_blockers": temporary_blockers,
        "archival_notices": archival_notices,
        "informational_notices": informational_notices,
        "requires_premium_access_relinquish_acknowledgement": bool(
            taxonomy["requires_premium_access_relinquish_acknowledgement"]
        ),
        "dependency_summary": list(dry_run.get("dependencies") or []),
        "stop_conditions": list(
            (dry_run.get("readiness") or {}).get("stop_conditions") or []
        ),
        "execution_enabled": execution_enabled,
        "execution_blockers": execution_blockers,
        "requires_reauthentication": not settings.account_deletion_self_service_internal_only,
    }


async def resolve_self_service_deletion_actor_for_replay(token: str) -> dict[str, Any]:
    try:
        payload, source = _decode_access_token(token)
        if is_token_expired(payload):
            raise AccountDeletionReplayAuthenticationFailed()
        token_type = payload.get("token_type", "access")
        user_id: str | None = payload.get("sub")
        if user_id is None:
            raise AccountDeletionReplayAuthenticationFailed()
        if source == "local" and token_type != "access":
            raise AccountDeletionReplayAuthenticationFailed()
    except JWTError as exc:
        raise AccountDeletionReplayAuthenticationFailed() from exc

    auth_subject = await get_auth_subject(user_id)
    if auth_subject is None:
        raise AccountDeletionReplayAuthenticationFailed()
    return {
        "id": str(user_id),
        "email": auth_subject.get("email") or payload.get("email"),
        "onboarding_state": auth_subject.get("onboarding_state"),
        "role": auth_subject.get("role"),
        "deletion_state": str(auth_subject.get("deletion_state") or "active"),
    }


def _event_types(events: list[dict[str, Any]]) -> list[str]:
    return [str(event.get("event_type") or "") for event in events]


def _failure_reasons(events: list[dict[str, Any]]) -> list[str]:
    reasons: list[str] = []
    for event in events:
        event_type = str(event.get("event_type") or "")
        if event_type not in {
            "execution_failed",
            "post_execution_verification_failed",
            "provider_auth_verification_failed",
        }:
            continue
        metadata = event.get("event_metadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        raw_failures = metadata.get("failures")
        if isinstance(raw_failures, list):
            reasons.extend(str(item) for item in raw_failures if str(item).strip())
        reason = str(metadata.get("reason") or event_type).strip()
        if reason:
            reasons.append(reason)
    return sorted(set(reasons))


def _event_timestamp(
    events: list[dict[str, Any]],
    event_types: set[str] | None = None,
) -> Any | None:
    for event in events:
        if (
            event_types is not None
            and str(event.get("event_type") or "") not in event_types
        ):
            continue
        created_at = event.get("created_at")
        if created_at is not None:
            return created_at
    return None


def _projection_status(
    *,
    subject_state: str,
    request_status: str | None,
    events: list[dict[str, Any]],
    active_refresh_tokens: int | None,
    active_user_devices: int | None,
    pending_notification_deliveries: int | None,
    pending_push_device_deliveries: int | None,
) -> tuple[str, str | None]:
    event_types = set(_event_types(events))
    if request_status is None:
        if subject_state == "active":
            return "not_requested", None
        return "recovery_required", "failed"

    has_failure = bool(
        event_types
        & {
            "execution_failed",
            "post_execution_verification_failed",
            "provider_auth_verification_failed",
        }
    )
    provider_proven = bool(
        event_types
        & {
            "provider_auth_verified",
            "provider_auth_missing_tolerated",
        }
    )
    no_runtime_continuation = all(
        int(value or 0) == 0
        for value in (
            active_refresh_tokens,
            active_user_devices,
            pending_notification_deliveries,
            pending_push_device_deliveries,
        )
    )
    completed = (
        (
            "execution_completed" in event_types
            or "operator_recovery_completed" in event_types
        )
        and "verification_completed" in event_types
        and provider_proven
        and subject_state in {"tombstoned", "anonymized"}
        and no_runtime_continuation
    )
    if completed:
        return "completed", "completed"
    if has_failure:
        return "recovery_required", "failed"
    if request_status == "blocked" or "execution_blocked" in event_types:
        return "blocked", "blocked"
    if "execution_started" in event_types or request_status == "executing":
        return "executing", "executing"
    return "recovery_required", "failed"


async def build_account_deletion_lifecycle_projection(
    *,
    user_id: str | UUID | None = None,
    request_id: str | UUID | None = None,
) -> dict[str, Any]:
    snapshot = await account_deletion_repo.fetch_account_deletion_lifecycle_snapshot(
        user_id=user_id,
        request_id=request_id,
    )
    if snapshot is None:
        raise AccountDeletionLifecycleNotFound("account_deletion_lifecycle_not_found")

    events = list(snapshot.get("events") or [])
    event_types = _event_types(events)
    subject_state = str(snapshot.get("subject_state") or "active")
    request_status = (
        str(snapshot.get("request_status")) if snapshot.get("request_status") else None
    )
    status, expected_request_status = _projection_status(
        subject_state=subject_state,
        request_status=request_status,
        events=events,
        active_refresh_tokens=snapshot.get("active_refresh_tokens"),
        active_user_devices=snapshot.get("active_user_devices"),
        pending_notification_deliveries=snapshot.get("pending_notification_deliveries"),
        pending_push_device_deliveries=snapshot.get("pending_push_device_deliveries"),
    )
    request_status_drift = bool(
        expected_request_status
        and request_status
        and request_status != expected_request_status
    )
    return {
        "request_id": snapshot.get("request_id"),
        "subject_user_id": snapshot.get("subject_user_id") or user_id,
        "requested_by_user_id": snapshot.get("requested_by_user_id"),
        "requested_at": snapshot.get("requested_at"),
        "first_event_at": _event_timestamp(events),
        "last_event_at": _event_timestamp(list(reversed(events))),
        "completed_at": _event_timestamp(
            events,
            {"execution_completed", "operator_recovery_completed"},
        ),
        "stopped_at": _event_timestamp(
            events,
            {
                "execution_failed",
                "post_execution_verification_failed",
                "provider_auth_verification_failed",
            },
        ),
        "status": status,
        "request_status": request_status,
        "request_status_drift": request_status_drift,
        "subject_state": subject_state,
        "event_count": int(snapshot.get("event_count") or 0),
        "lifecycle_events": event_types,
        "failure_reasons": _failure_reasons(events),
        "active_refresh_tokens": int(snapshot.get("active_refresh_tokens") or 0),
        "active_user_devices": int(snapshot.get("active_user_devices") or 0),
        "pending_notification_deliveries": int(
            snapshot.get("pending_notification_deliveries") or 0
        ),
        "pending_push_device_deliveries": int(
            snapshot.get("pending_push_device_deliveries") or 0
        ),
        "provider_auth_disabled": "provider_auth_disabled" in event_types,
        "provider_auth_verified": (
            "provider_auth_verified" in event_types
            or "provider_auth_missing_tolerated" in event_types
        ),
        "verification_completed": "verification_completed" in event_types,
        "execution_completed": "execution_completed" in event_types,
        "operator_recovery_completed": "operator_recovery_completed" in event_types,
        "clear_auth": True,
        "route": "landing",
    }


def _projection_verification(projection: dict[str, Any]) -> dict[str, Any]:
    verified = projection.get("status") == "completed"
    failures = list(projection.get("failure_reasons") or [])
    if not verified and not failures:
        failures = [str(projection.get("status") or "not_completed")]
    return {
        "subject_tombstoned": projection.get("subject_state")
        in {"tombstoned", "anonymized"},
        "profile_anonymized": "profile_anonymized"
        in set(projection.get("lifecycle_events") or []),
        "active_refresh_tokens": projection.get("active_refresh_tokens"),
        "active_user_devices": projection.get("active_user_devices"),
        "pending_notification_deliveries": projection.get(
            "pending_notification_deliveries"
        ),
        "pending_push_device_deliveries": projection.get(
            "pending_push_device_deliveries"
        ),
        "profile_media_placements": None,
        "media_assets_preserved": True,
        "storage_references_preserved": True,
        "auth_events_preserved": True,
        "media_pipeline_events_preserved": True,
        "provider_auth_disabled": projection.get("provider_auth_disabled"),
        "provider_auth_verified": projection.get("provider_auth_verified"),
        "verified": verified,
        "failures": failures,
    }


def _self_service_replay_response(
    *,
    projection: dict[str, Any],
    preflight_digest: str,
) -> dict[str, Any]:
    status = str(projection["status"])
    response_status = (
        "completed"
        if status == "completed"
        else "executing"
        if status == "executing"
        else "blocked"
        if status == "blocked"
        else "recovery_required"
    )
    return {
        "status": response_status,
        "request_id": projection.get("request_id"),
        "target_user_id": projection["subject_user_id"],
        "preflight_digest": preflight_digest,
        "clear_auth": True,
        "route": "landing",
        "replay": True,
        "lifecycle_status": status,
        "request_status": projection.get("request_status"),
        "request_status_drift": bool(projection.get("request_status_drift")),
        "subject_state": projection.get("subject_state"),
        "failure_reasons": list(projection.get("failure_reasons") or []),
        "lifecycle_events": list(projection.get("lifecycle_events") or []),
        "mutations_performed": [],
        "deletes_performed": False,
        "storage_removal_performed": False,
        "media_lifecycle_cleanup_requested": False,
        "provider_auth_action": "already_projected",
        "verification": _projection_verification(projection),
    }


def _raise_if_self_service_execution_disabled() -> None:
    if not settings.account_deletion_self_service_executor_enabled:
        raise AccountDeletionExecutionDisabled(_SELF_SERVICE_EXECUTION_DISABLED_BLOCKER)


def _raise_if_self_service_execution_not_authorized(user_id: str | UUID) -> None:
    _raise_if_self_service_execution_disabled()
    pilot_blocker = _self_service_pilot_allowlist_blocker(user_id)
    if pilot_blocker:
        raise AccountDeletionExecutionBlocked(
            pilot_blocker,
            details=_pilot_allowlist_blocker_details(pilot_blocker),
        )


def _premium_access_relinquish_acknowledgement_details() -> dict[str, Any]:
    return {
        "acknowledgement_required": True,
        "acknowledgement_scope": list(_PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_SCOPE),
    }


def _raise_if_premium_access_relinquish_not_acknowledged(
    acknowledged: bool,
) -> None:
    if acknowledged is True:
        return
    raise AccountDeletionExecutionBlocked(
        _PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_REQUIRED,
        details=_premium_access_relinquish_acknowledgement_details(),
    )


async def execute_or_replay_self_service_deletion_saga(
    current_user: dict[str, Any],
    *,
    preflight_digest: str,
    premium_access_relinquish_acknowledged: bool,
    password: str | None = None,
) -> dict[str, Any]:
    user_id = str(current_user["id"])

    submitted_digest = str(preflight_digest or "").strip().lower()
    if len(submitted_digest) != 64:
        _metric_inc(metrics.account_deletion_execute_total, "digest_invalid")
        raise AccountDeletionExecutionBlocked("preflight_digest_invalid")

    projection = await build_account_deletion_lifecycle_projection(user_id=user_id)
    existing_request_id = projection.get("request_id")
    if existing_request_id is not None and projection.get("status") != "not_requested":
        _metric_inc(
            metrics.account_deletion_replay_total,
            str(projection.get("status") or "unknown"),
        )
        return _self_service_replay_response(
            projection=projection,
            preflight_digest=submitted_digest,
        )

    if str(current_user.get("deletion_state") or "active") != "active":
        _metric_inc(
            metrics.account_deletion_replay_total,
            str(projection.get("status") or "non_active_without_request"),
        )
        return _self_service_replay_response(
            projection=projection,
            preflight_digest=submitted_digest,
        )

    try:
        _raise_if_self_service_execution_not_authorized(user_id)
        result = await execute_self_service_deletion_saga(
            current_user,
            preflight_digest=submitted_digest,
            premium_access_relinquish_acknowledged=(
                premium_access_relinquish_acknowledged
            ),
            **({"password": password} if password is not None else {}),
        )
    except AccountDeletionExecutionVerificationFailed:
        _metric_inc(metrics.account_deletion_execute_total, "verification_failed")
        raise
    except AccountDeletionExecutionBlocked:
        _metric_inc(metrics.account_deletion_execute_total, "blocked")
        raise
    _metric_inc(metrics.account_deletion_execute_total, "completed")
    return result


async def execute_self_service_deletion_saga(
    current_user: dict[str, Any],
    *,
    preflight_digest: str,
    premium_access_relinquish_acknowledged: bool,
    password: str | None = None,
) -> dict[str, Any]:
    user_id = str(current_user["id"])
    _raise_if_self_service_execution_not_authorized(user_id)

    submitted_digest = str(preflight_digest or "").strip().lower()
    if len(submitted_digest) != 64:
        raise AccountDeletionExecutionBlocked("preflight_digest_invalid")

    dry_run = await build_account_deletion_dry_run(
        user_id=user_id,
        actor_user_id=user_id,
    )
    expected_digest = str(dry_run.get("dry_run_digest") or "")
    if not hmac.compare_digest(submitted_digest, expected_digest):
        raise AccountDeletionExecutionBlocked(
            "preflight_digest_mismatch",
            details={"expected_digest": expected_digest},
        )

    target = dict(dry_run.get("target") or {})
    taxonomy = _self_service_taxonomy_from_dry_run(dry_run)
    blockers = list(taxonomy["hard_blockers"])
    non_executable_temporary = [
        item
        for item in taxonomy["temporary_blockers"]
        if item.get("code") != _PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_REQUIRED
    ]
    if blockers or non_executable_temporary:
        raise AccountDeletionExecutionBlocked(
            "self_service_deletion_blocked",
            details={
                "blockers": blockers,
                "temporary_blockers": non_executable_temporary,
                "stop_conditions": list(
                    (dry_run.get("readiness") or {}).get("stop_conditions") or []
                ),
            },
        )
    requires_premium_relinquish = bool(
        taxonomy["requires_premium_access_relinquish_acknowledgement"]
    )
    if requires_premium_relinquish:
        _raise_if_premium_access_relinquish_not_acknowledged(
            premium_access_relinquish_acknowledged
        )
    if not target.get("auth_subject_exists"):
        raise AccountDeletionExecutionBlocked("auth_subject_required_for_tombstone")
    if not target.get("auth_user_exists"):
        raise AccountDeletionExecutionBlocked(
            "provider_auth_missing_not_supported_for_self_service"
        )
    if not _provider_auth_authority_available():
        raise AccountDeletionExecutionBlocked("provider_auth_authority_unavailable")

    if not settings.account_deletion_self_service_internal_only:
        if not password or not target.get("auth_email"):
            raise AccountDeletionExecutionBlocked("account_deletion_reauthentication_required")
        try:
            identity_matches = await supabase_auth.verify_password_for_account_deletion(
                user_id, target["auth_email"], password
            )
        except supabase_auth.SupabaseAuthInvalidCredentialsError as exc:
            raise AccountDeletionExecutionBlocked("account_deletion_reauthentication_failed") from exc
        except supabase_auth.SupabaseAuthError as exc:
            raise AccountDeletionExecutionBlocked("account_deletion_reauthentication_unavailable") from exc
        if not identity_matches:
            raise AccountDeletionExecutionBlocked("account_deletion_reauthentication_failed")

    membership_closure_mode = str(taxonomy.get("membership_closure_mode") or MEMBERSHIP_CLOSURE_NONE)
    stripe_future_billing_blocked_subscription_id: str | None = None
    if membership_closure_mode == MEMBERSHIP_CLOSURE_STOP_STRIPE_RENEWAL:
        stripe_future_billing_blocked_subscription_id = (
            await _stop_stripe_renewal_for_deletion(user_id)
        )

    mutation_result = (
        await _execute_app_mutations_with_practice_guard(
            user_id=user_id,
            actor_user_id=user_id,
            request_reason="self_service_account_deletion_execution",
            dry_run_digest=expected_digest,
            target_snapshot=target,
            anonymized_display_name=_DEFAULT_ANONYMIZED_DISPLAY_NAME,
            premium_access_relinquish_acknowledged=(
                requires_premium_relinquish and premium_access_relinquish_acknowledged
            ),
            membership_closure_mode=membership_closure_mode,
            stripe_future_billing_blocked_subscription_id=(
                stripe_future_billing_blocked_subscription_id
            ),
        )
    )

    request_id = str(mutation_result["request_id"])
    lifecycle_events = list(mutation_result.get("lifecycle_events") or [])
    _record_notification_suppression_metrics(
        mutation_result.get("notification_suppression")
    )
    provider_auth_action = "disabled"
    provider_auth_disabled: bool | None = None
    provider_auth_verified: bool | None = None

    try:
        await supabase_auth.disable_user(
            user_id,
            reason="account_deletion_tombstone",
            app_metadata={
                "disabled_by": "aveli_self_service_account_deletion",
                "disable_reason": "account_deletion_tombstone",
            },
        )
        provider_auth_disabled = True
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=user_id,
            actor_user_id=user_id,
            event_type="provider_auth_disabled",
            event_metadata={"dry_run_digest": expected_digest},
        )
        lifecycle_events.append("provider_auth_disabled")
        provider_verification = (
            await supabase_auth.verify_user_disabled_for_account_deletion(user_id)
        )
        provider_auth_verified = bool(provider_verification.get("verified"))
        if not provider_auth_verified:
            _record_provider_verification_result("verification_failed")
            await account_deletion_repo.append_account_deletion_event(
                request_id=request_id,
                subject_user_id=user_id,
                actor_user_id=user_id,
                event_type="provider_auth_verification_failed",
                event_metadata={
                    "reason": "provider_auth_verification_failed",
                    "dry_run_digest": expected_digest,
                    "banned_until": provider_verification.get("banned_until"),
                },
            )
            await account_deletion_repo.synchronize_account_deletion_request_status(
                request_id=request_id,
                subject_user_id=user_id,
                actor_user_id=user_id,
                request_status="failed",
                reason="provider_auth_verification_failed",
            )
            raise AccountDeletionExecutionVerificationFailed(
                "provider_auth_verification_failed"
            )
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=user_id,
            actor_user_id=user_id,
            event_type="provider_auth_verified",
            event_metadata={
                "dry_run_digest": expected_digest,
                "banned_until": provider_verification.get("banned_until"),
            },
        )
        lifecycle_events.append("provider_auth_verified")
        _record_provider_verification_result("verified")
    except supabase_auth.SupabaseAuthError as exc:
        _record_provider_verification_result("disable_failed")
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=user_id,
            actor_user_id=user_id,
            event_type="execution_failed",
            event_metadata={
                "reason": "provider_auth_disable_failed",
                "dry_run_digest": expected_digest,
                "provider_error": type(exc).__name__,
            },
        )
        await account_deletion_repo.synchronize_account_deletion_request_status(
            request_id=request_id,
            subject_user_id=user_id,
            actor_user_id=user_id,
            request_status="failed",
            reason="provider_auth_disable_failed",
        )
        raise AccountDeletionExecutionVerificationFailed(
            "provider_auth_disable_failed"
        ) from exc

    personal_media_asset_ids = [
        str(media_asset_id)
        for media_asset_id in mutation_result.get("target_media_asset_ids", [])
        if str(media_asset_id or "").strip()
    ]
    personal_media_cleanup = await _execute_personal_profile_media_cleanup_or_fail(
        request_id=request_id,
        subject_user_id=user_id,
        actor_user_id=user_id,
        media_asset_ids=personal_media_asset_ids,
        ownership_proofs=mutation_result.get("target_media_asset_proofs", {}),
        dry_run_digest=expected_digest,
    )
    if personal_media_asset_ids:
        lifecycle_events.extend(
            [
                "media_lifecycle_cleanup_requested",
                "media_lifecycle_cleanup_requested",
            ]
        )

    verification = await account_deletion_repo.verify_account_deletion_execution(
        user_id=user_id,
        target_media_asset_ids=mutation_result.get("target_media_asset_ids", []),
        expected_media_asset_count=0,
        expected_diploma_retention_counts=dict(mutation_result.get("diploma_retention_counts_before") or {}),
        expected_course_achievement_closure=mutation_result.get("course_achievement_closure_required"),
        expected_auth_events_subject_count=int(
            mutation_result.get("auth_events_subject_count_before") or 0
        ),
        expected_auth_events_actor_count=int(
            mutation_result.get("auth_events_actor_count_before") or 0
        ),
        expected_media_pipeline_event_count=int(
            mutation_result.get("media_pipeline_event_count_before") or 0
        ),
        expected_commerce_retention_counts=dict(
            mutation_result.get("commerce_retention_counts_before") or {}
        ),
        expected_premium_relinquished_membership_count=len(
            list(mutation_result.get("premium_access_relinquished_memberships") or [])
        ),
        expected_membership_access_closed_count=len(
            list(mutation_result.get("membership_access_closed_memberships") or [])
        ),
        expected_profile_exists=bool(target.get("profile_exists")),
        storage_reference_pairs=[],
        provider_auth_disabled=provider_auth_disabled,
        provider_auth_verified=provider_auth_verified,
        expected_subject_email_cleared=True,
    )
    if not verification.get("verified"):
        _record_verification_failures(
            list(verification.get("failures") or []),
            verification,
        )
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=user_id,
            actor_user_id=user_id,
            event_type="post_execution_verification_failed",
            event_metadata={
                "dry_run_digest": expected_digest,
                "failures": list(verification.get("failures") or []),
            },
        )
        await account_deletion_repo.synchronize_account_deletion_request_status(
            request_id=request_id,
            subject_user_id=user_id,
            actor_user_id=user_id,
            request_status="failed",
            reason="post_execution_verification_failed",
        )
        raise AccountDeletionExecutionVerificationFailed(
            "post_execution_verification_failed",
            details={"verification": verification},
        )

    await account_deletion_repo.append_account_deletion_event(
        request_id=request_id,
        subject_user_id=user_id,
        actor_user_id=user_id,
        event_type="verification_completed",
        event_metadata={"dry_run_digest": expected_digest, "verified": True},
    )
    lifecycle_events.append("verification_completed")
    await account_deletion_repo.append_account_deletion_event(
        request_id=request_id,
        subject_user_id=user_id,
        actor_user_id=user_id,
        event_type="execution_completed",
        event_metadata={"dry_run_digest": expected_digest},
    )
    lifecycle_events.append("execution_completed")
    await account_deletion_repo.synchronize_account_deletion_request_status(
        request_id=request_id,
        subject_user_id=user_id,
        actor_user_id=user_id,
        request_status="completed",
        reason="self_service_execution_completed",
    )
    lifecycle_events.append("request_status_synchronized")

    mutations_performed = list(mutation_result.get("mutations_performed") or [])
    mutations_performed.append("provider_auth_disabled")
    if personal_media_asset_ids:
        mutations_performed.append("personal_profile_media_cleanup")

    return {
        "status": "completed",
        "request_id": request_id,
        "target_user_id": user_id,
        "preflight_digest": expected_digest,
        "clear_auth": True,
        "route": "landing",
        "replay": False,
        "lifecycle_status": "completed",
        "request_status": "completed",
        "request_status_drift": False,
        "subject_state": "tombstoned",
        "failure_reasons": [],
        "lifecycle_events": lifecycle_events,
        "mutations_performed": mutations_performed,
        "deletes_performed": bool(mutation_result.get("deletes_performed")),
        "storage_removal_performed": bool(
            personal_media_cleanup.get("storage_removal_performed")
        ),
        "media_lifecycle_cleanup_requested": bool(personal_media_asset_ids),
        "personal_media_cleanup": personal_media_cleanup,
        "provider_auth_action": provider_auth_action,
        "verification": verification,
    }


async def _request_or_raise(request_id: str | UUID) -> dict[str, Any]:
    request = await account_deletion_repo.fetch_account_deletion_request(request_id)
    if request is None:
        raise AccountDeletionLifecycleNotFound("account_deletion_request_not_found")
    return request


def _operator_recovery_failures(projection: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    if projection.get("subject_state") not in {"tombstoned", "anonymized"}:
        failures.append("subject_tombstone_not_proven")
    if int(projection.get("active_refresh_tokens") or 0) != 0:
        failures.append("active_refresh_tokens_remain")
    if int(projection.get("active_user_devices") or 0) != 0:
        failures.append("active_user_devices_remain")
    if int(projection.get("pending_notification_deliveries") or 0) != 0:
        failures.append("pending_notification_deliveries_remain")
    if int(projection.get("pending_push_device_deliveries") or 0) != 0:
        failures.append("pending_push_device_deliveries_remain")
    if not bool(projection.get("provider_auth_verified")):
        failures.append("provider_auth_verification_not_proven")
    return failures


async def retry_provider_auth_disable(
    *,
    request_id: str | UUID,
    actor_user_id: str | UUID,
) -> dict[str, Any]:
    request = await _request_or_raise(request_id)
    subject_user_id = str(request["subject_user_id"])
    await account_deletion_repo.append_account_deletion_event(
        request_id=request_id,
        subject_user_id=subject_user_id,
        actor_user_id=actor_user_id,
        event_type="operator_recovery_started",
        event_metadata={"action": "retry_provider_auth_disable"},
    )
    try:
        await supabase_auth.disable_user(
            subject_user_id,
            reason="account_deletion_tombstone",
            app_metadata={
                "disabled_by": "aveli_self_service_account_deletion",
                "disable_reason": "account_deletion_tombstone",
            },
        )
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=subject_user_id,
            actor_user_id=actor_user_id,
            event_type="provider_auth_disabled",
            event_metadata={"recovery_action": "retry_provider_auth_disable"},
        )
        verification = await supabase_auth.verify_user_disabled_for_account_deletion(
            subject_user_id
        )
        if not bool(verification.get("verified")):
            _record_provider_verification_result("verification_failed")
            await account_deletion_repo.append_account_deletion_event(
                request_id=request_id,
                subject_user_id=subject_user_id,
                actor_user_id=actor_user_id,
                event_type="provider_auth_verification_failed",
                event_metadata={
                    "reason": "provider_auth_verification_failed",
                    "recovery_action": "retry_provider_auth_disable",
                    "banned_until": verification.get("banned_until"),
                },
            )
            await account_deletion_repo.synchronize_account_deletion_request_status(
                request_id=request_id,
                subject_user_id=subject_user_id,
                actor_user_id=actor_user_id,
                request_status="failed",
                reason="provider_auth_verification_failed",
            )
            _metric_inc(
                metrics.account_deletion_recovery_action_total,
                "retry_provider_auth_disable",
                "failed",
            )
            raise AccountDeletionExecutionVerificationFailed(
                "provider_auth_verification_failed"
            )
        _record_provider_verification_result("verified")
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=subject_user_id,
            actor_user_id=actor_user_id,
            event_type="provider_auth_verified",
            event_metadata={
                "recovery_action": "retry_provider_auth_disable",
                "banned_until": verification.get("banned_until"),
            },
        )
    except supabase_auth.SupabaseAuthError as exc:
        _record_provider_verification_result("disable_failed")
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=subject_user_id,
            actor_user_id=actor_user_id,
            event_type="provider_auth_verification_failed",
            event_metadata={
                "reason": "provider_auth_disable_failed",
                "recovery_action": "retry_provider_auth_disable",
                "provider_error": type(exc).__name__,
            },
        )
        await account_deletion_repo.synchronize_account_deletion_request_status(
            request_id=request_id,
            subject_user_id=subject_user_id,
            actor_user_id=actor_user_id,
            request_status="failed",
            reason="provider_auth_disable_failed",
        )
        _metric_inc(
            metrics.account_deletion_recovery_action_total,
            "retry_provider_auth_disable",
            "failed",
        )
        raise AccountDeletionExecutionVerificationFailed(
            "provider_auth_disable_failed"
        ) from exc

    _metric_inc(
        metrics.account_deletion_recovery_action_total,
        "retry_provider_auth_disable",
        "completed",
    )
    return await build_account_deletion_lifecycle_projection(request_id=request_id)


async def retry_account_deletion_verification(
    *,
    request_id: str | UUID,
    actor_user_id: str | UUID,
) -> dict[str, Any]:
    request = await _request_or_raise(request_id)
    subject_user_id = str(request["subject_user_id"])
    await account_deletion_repo.append_account_deletion_event(
        request_id=request_id,
        subject_user_id=subject_user_id,
        actor_user_id=actor_user_id,
        event_type="operator_recovery_started",
        event_metadata={"action": "retry_verification"},
    )
    projection = await build_account_deletion_lifecycle_projection(
        request_id=request_id
    )
    failures = _operator_recovery_failures(projection)
    diploma_verification = await account_deletion_repo.verify_account_deletion_diploma_recovery(request_id=request_id)
    failures.extend(diploma_verification["failures"])
    if failures:
        _record_verification_failures(failures, projection)
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=subject_user_id,
            actor_user_id=actor_user_id,
            event_type="post_execution_verification_failed",
            event_metadata={
                "reason": "operator_retry_verification_failed",
                "failures": failures,
                "diploma_verification": diploma_verification,
            },
        )
        await account_deletion_repo.synchronize_account_deletion_request_status(
            request_id=request_id,
            subject_user_id=subject_user_id,
            actor_user_id=actor_user_id,
            request_status="failed",
            reason="operator_retry_verification_failed",
        )
        _metric_inc(
            metrics.account_deletion_recovery_action_total,
            "retry_verification",
            "failed",
        )
        raise AccountDeletionExecutionVerificationFailed(
            "operator_retry_verification_failed",
            details={"failures": failures, "diploma_verification": diploma_verification},
        )

    lifecycle_events = set(projection.get("lifecycle_events") or [])
    if "verification_completed" not in lifecycle_events:
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=subject_user_id,
            actor_user_id=actor_user_id,
            event_type="verification_completed",
            event_metadata={"recovery_action": "retry_verification", "verified": True},
        )
    if "execution_completed" not in lifecycle_events:
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=subject_user_id,
            actor_user_id=actor_user_id,
            event_type="execution_completed",
            event_metadata={"recovery_action": "retry_verification"},
        )
    await account_deletion_repo.append_account_deletion_event(
        request_id=request_id,
        subject_user_id=subject_user_id,
        actor_user_id=actor_user_id,
        event_type="operator_recovery_completed",
        event_metadata={"action": "retry_verification"},
    )
    await account_deletion_repo.synchronize_account_deletion_request_status(
        request_id=request_id,
        subject_user_id=subject_user_id,
        actor_user_id=actor_user_id,
        request_status="completed",
        reason="operator_retry_verification_completed",
    )
    _metric_inc(
        metrics.account_deletion_recovery_action_total,
        "retry_verification",
        "completed",
    )
    return await build_account_deletion_lifecycle_projection(request_id=request_id)


async def mark_account_deletion_operator_recovered(
    *,
    request_id: str | UUID,
    actor_user_id: str | UUID,
    recovery_note: str | None = None,
) -> dict[str, Any]:
    request = await _request_or_raise(request_id)
    subject_user_id = str(request["subject_user_id"])
    await account_deletion_repo.append_account_deletion_event(
        request_id=request_id,
        subject_user_id=subject_user_id,
        actor_user_id=actor_user_id,
        event_type="operator_recovery_started",
        event_metadata={"action": "mark_recovered"},
    )
    projection = await build_account_deletion_lifecycle_projection(
        request_id=request_id
    )
    failures = _operator_recovery_failures(projection)
    diploma_verification = await account_deletion_repo.verify_account_deletion_diploma_recovery(request_id=request_id)
    failures.extend(diploma_verification["failures"])
    if failures:
        _record_verification_failures(failures, projection)
        _metric_inc(
            metrics.account_deletion_recovery_action_total,
            "mark_recovered",
            "failed",
        )
        raise AccountDeletionExecutionVerificationFailed(
            "operator_recovery_not_proven",
            details={"failures": failures, "diploma_verification": diploma_verification},
        )
    await account_deletion_repo.append_account_deletion_event(
        request_id=request_id,
        subject_user_id=subject_user_id,
        actor_user_id=actor_user_id,
        event_type="operator_recovery_completed",
        event_metadata={
            "action": "mark_recovered",
            "recovery_note": recovery_note,
        },
    )
    await account_deletion_repo.synchronize_account_deletion_request_status(
        request_id=request_id,
        subject_user_id=subject_user_id,
        actor_user_id=actor_user_id,
        request_status="completed",
        reason="operator_mark_recovered",
    )
    _metric_inc(
        metrics.account_deletion_recovery_action_total,
        "mark_recovered",
        "completed",
    )
    return await build_account_deletion_lifecycle_projection(request_id=request_id)


async def list_stuck_account_deletion_requests(
    *,
    min_age_seconds: int = 900,
    limit: int = 50,
) -> dict[str, Any]:
    rows = await account_deletion_repo.list_stuck_account_deletion_requests(
        min_age_seconds=min_age_seconds,
        limit=limit,
    )
    try:
        metrics.account_deletion_stuck_executions.set(len(rows))
    except Exception:
        pass
    return {"requests": rows}


async def execute_account_deletion(
    *,
    user_id: str | UUID,
    actor_user_id: str | UUID,
    dry_run_digest: str,
    request_reason: str | None = None,
    provider_auth_missing_confirmed: bool = False,
) -> dict[str, Any]:
    _raise_if_execution_disabled()

    normalized_user_id = str(user_id)
    normalized_actor_id = str(actor_user_id)
    if normalized_user_id == normalized_actor_id:
        raise AccountDeletionExecutionBlocked(
            "account_deletion_self_deletion_forbidden"
        )

    submitted_digest = str(dry_run_digest or "").strip().lower()
    if len(submitted_digest) != 64:
        raise AccountDeletionExecutionBlocked("dry_run_digest_invalid")

    dry_run = await build_account_deletion_dry_run(
        user_id=user_id,
        actor_user_id=actor_user_id,
    )
    expected_digest = str(dry_run.get("dry_run_digest") or "")
    if not hmac.compare_digest(submitted_digest, expected_digest):
        raise AccountDeletionExecutionBlocked(
            "dry_run_digest_mismatch",
            details={"expected_digest": expected_digest},
        )

    target = dict(dry_run.get("target") or {})
    if not target.get("auth_subject_exists"):
        raise AccountDeletionExecutionBlocked("auth_subject_required_for_tombstone")

    stop_conditions = _execution_stop_conditions(dry_run)
    if stop_conditions:
        raise AccountDeletionExecutionBlocked(
            "dry_run_stop_conditions_present",
            details={"stop_conditions": stop_conditions},
        )

    auth_user_exists = bool(target.get("auth_user_exists"))
    if auth_user_exists and not _provider_auth_authority_available():
        raise AccountDeletionExecutionBlocked("provider_auth_authority_unavailable")
    if not auth_user_exists and not provider_auth_missing_confirmed:
        raise AccountDeletionExecutionBlocked("provider_auth_missing_not_confirmed")

    reason = _normalize_optional_reason(request_reason)
    mutation_result = (
        await _execute_app_mutations_with_practice_guard(
            user_id=user_id,
            actor_user_id=actor_user_id,
            request_reason=reason,
            dry_run_digest=expected_digest,
            target_snapshot=target,
            anonymized_display_name=_DEFAULT_ANONYMIZED_DISPLAY_NAME,
        )
    )

    request_id = str(mutation_result["request_id"])
    lifecycle_events = list(mutation_result.get("lifecycle_events") or [])
    _record_notification_suppression_metrics(
        mutation_result.get("notification_suppression")
    )
    provider_auth_action = "missing_auth_user_tolerated"
    provider_auth_disabled: bool | None = None

    try:
        if auth_user_exists:
            await supabase_auth.disable_user(
                normalized_user_id,
                reason="account_deletion_tombstone",
                app_metadata={
                    "disabled_by": "aveli_account_deletion_executor",
                    "disable_reason": "account_deletion_tombstone",
                },
            )
            provider_auth_action = "disabled"
            provider_auth_disabled = True
            await account_deletion_repo.append_account_deletion_event(
                request_id=request_id,
                subject_user_id=user_id,
                actor_user_id=actor_user_id,
                event_type="provider_auth_disabled",
                event_metadata={"dry_run_digest": expected_digest},
            )
            lifecycle_events.append("provider_auth_disabled")
        else:
            await account_deletion_repo.append_account_deletion_event(
                request_id=request_id,
                subject_user_id=user_id,
                actor_user_id=actor_user_id,
                event_type="provider_auth_missing_tolerated",
                event_metadata={"dry_run_digest": expected_digest},
            )
            lifecycle_events.append("provider_auth_missing_tolerated")
    except supabase_auth.SupabaseAuthError as exc:
        _record_provider_verification_result("disable_failed")
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=user_id,
            actor_user_id=actor_user_id,
            event_type="execution_failed",
            event_metadata={
                "reason": "provider_auth_disable_failed",
                "dry_run_digest": expected_digest,
                "provider_error": type(exc).__name__,
            },
        )
        raise AccountDeletionExecutionVerificationFailed(
            "provider_auth_disable_failed"
        ) from exc

    personal_media_asset_ids = [
        str(media_asset_id)
        for media_asset_id in mutation_result.get("target_media_asset_ids", [])
        if str(media_asset_id or "").strip()
    ]
    personal_media_cleanup = await _execute_personal_profile_media_cleanup_or_fail(
        request_id=request_id,
        subject_user_id=user_id,
        actor_user_id=actor_user_id,
        media_asset_ids=personal_media_asset_ids,
        ownership_proofs=mutation_result.get("target_media_asset_proofs", {}),
        dry_run_digest=expected_digest,
    )
    if personal_media_asset_ids:
        lifecycle_events.extend(
            [
                "media_lifecycle_cleanup_requested",
                "media_lifecycle_cleanup_requested",
            ]
        )

    verification = await account_deletion_repo.verify_account_deletion_execution(
        user_id=user_id,
        target_media_asset_ids=mutation_result.get("target_media_asset_ids", []),
        expected_media_asset_count=0,
        expected_diploma_retention_counts=dict(mutation_result.get("diploma_retention_counts_before") or {}),
        expected_course_achievement_closure=mutation_result.get("course_achievement_closure_required"),
        expected_auth_events_subject_count=int(
            mutation_result.get("auth_events_subject_count_before") or 0
        ),
        expected_auth_events_actor_count=int(
            mutation_result.get("auth_events_actor_count_before") or 0
        ),
        expected_media_pipeline_event_count=int(
            mutation_result.get("media_pipeline_event_count_before") or 0
        ),
        expected_profile_exists=bool(target.get("profile_exists")),
        expected_membership_access_closed_count=len(
            list(mutation_result.get("membership_access_closed_memberships") or [])
        ),
        storage_reference_pairs=[],
        provider_auth_disabled=provider_auth_disabled,
    )

    if not verification.get("verified"):
        _record_verification_failures(
            list(verification.get("failures") or []),
            verification,
        )
        await account_deletion_repo.append_account_deletion_event(
            request_id=request_id,
            subject_user_id=user_id,
            actor_user_id=actor_user_id,
            event_type="post_execution_verification_failed",
            event_metadata={
                "dry_run_digest": expected_digest,
                "failures": list(verification.get("failures") or []),
            },
        )
        raise AccountDeletionExecutionVerificationFailed(
            "post_execution_verification_failed",
            details={"verification": verification},
        )

    await account_deletion_repo.append_account_deletion_event(
        request_id=request_id,
        subject_user_id=user_id,
        actor_user_id=actor_user_id,
        event_type="verification_completed",
        event_metadata={"dry_run_digest": expected_digest, "verified": True},
    )
    lifecycle_events.append("verification_completed")
    await account_deletion_repo.append_account_deletion_event(
        request_id=request_id,
        subject_user_id=user_id,
        actor_user_id=actor_user_id,
        event_type="execution_completed",
        event_metadata={"dry_run_digest": expected_digest},
    )
    lifecycle_events.append("execution_completed")

    mutations_performed = list(mutation_result.get("mutations_performed") or [])
    if provider_auth_action == "disabled":
        mutations_performed.append("provider_auth_disabled")
    if personal_media_asset_ids:
        mutations_performed.append("personal_profile_media_cleanup")

    return {
        "request_id": request_id,
        "target_user_id": normalized_user_id,
        "dry_run_digest": expected_digest,
        "execution_enabled": True,
        "lifecycle_events": lifecycle_events,
        "mutations_performed": mutations_performed,
        "deletes_performed": bool(mutation_result.get("deletes_performed")),
        "storage_removal_performed": bool(
            personal_media_cleanup.get("storage_removal_performed")
        ),
        "media_lifecycle_cleanup_requested": bool(personal_media_asset_ids),
        "personal_media_cleanup": personal_media_cleanup,
        "provider_auth_action": provider_auth_action,
        "verification": verification,
    }
