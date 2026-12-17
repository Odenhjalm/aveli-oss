from __future__ import annotations

try:  # pragma: no cover - optional dependency for metrics
    from prometheus_client import Counter, Gauge
except ImportError:  # pragma: no cover - fallback when prometheus_client missing
    class _NoopMetric:
        def __init__(self, *args, **kwargs):
            pass

        def inc(self, *args, **kwargs):
            return self

        def dec(self, *args, **kwargs):
            return self

        def set(self, *args, **kwargs):
            return self

        def labels(self, *args, **kwargs):
            return self

    def Counter(*args, **kwargs):  # type: ignore
        return _NoopMetric()

    def Gauge(*args, **kwargs):  # type: ignore
        return _NoopMetric()

livekit_webhook_processed_total = Counter(
    "livekit_webhook_processed_total",
    "Number of LiveKit webhook jobs processed successfully.",
)
livekit_webhook_failed_total = Counter(
    "livekit_webhook_failed_total",
    "Number of LiveKit webhook jobs that ultimately failed.",
)
livekit_webhook_retries_total = Counter(
    "livekit_webhook_retries_total",
    "Number of retries scheduled for LiveKit webhook jobs.",
)
livekit_webhook_pending_jobs = Gauge(
    "livekit_webhook_pending_jobs",
    "Count of LiveKit webhook jobs pending or in-flight.",
)
livekit_webhook_queue_size = Gauge(
    "livekit_webhook_queue_size",
    "Current in-memory queue size for LiveKit webhook worker.",
)

account_deletion_preflight_total = Counter(
    "account_deletion_preflight_total",
    "Self-service account deletion preflights by result.",
    ["result"],
)
account_deletion_execute_total = Counter(
    "account_deletion_execute_total",
    "Self-service account deletion execute attempts by result.",
    ["result"],
)
account_deletion_replay_total = Counter(
    "account_deletion_replay_total",
    "Self-service account deletion replay responses by lifecycle status.",
    ["status"],
)
account_deletion_recovery_action_total = Counter(
    "account_deletion_recovery_action_total",
    "Operator account deletion recovery actions by action and result.",
    ["action", "result"],
)
account_deletion_provider_verification_total = Counter(
    "account_deletion_provider_verification_total",
    "Account deletion provider-auth verification outcomes.",
    ["result"],
)
account_deletion_verification_failure_total = Counter(
    "account_deletion_verification_failure_total",
    "Account deletion post-execution verification failures by reason.",
    ["reason"],
)
account_deletion_notification_suppressed_total = Counter(
    "account_deletion_notification_suppressed_total",
    "Account deletion notification and push delivery suppression counts.",
    ["kind"],
)
account_deletion_runtime_leftover_count = Gauge(
    "account_deletion_runtime_leftover_count",
    "Account deletion runtime leftovers observed during verification.",
    ["kind"],
)
account_deletion_stuck_executions = Gauge(
    "account_deletion_stuck_executions",
    "Account deletion requests stuck in executing state.",
)

lesson_access_authority_comparison_total = Counter(
    "lesson_access_authority_comparison_total",
    "Lesson access authority comparison outcomes by surface and boolean result.",
    ["surface", "result", "ordinal_result", "identity_result"],
)
lesson_access_authority_comparison_error_total = Counter(
    "lesson_access_authority_comparison_error_total",
    "Lesson access authority comparison errors by surface and reason.",
    ["surface", "reason"],
)

learner_course_family_progression_evaluation_total = Counter(
    "learner_course_family_progression_evaluation_total",
    "Learner course-family progression evaluations by outcome and reason code.",
    ["outcome", "reason_code"],
)
