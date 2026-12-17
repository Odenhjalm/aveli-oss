import json
import os
import re
from pathlib import Path
from typing import Annotated, Any, Protocol, cast
from urllib.parse import quote, urlparse

from decimal import Decimal

from pydantic import (
    AliasChoices,
    AnyUrl,
    AwareDatetime,
    Field,
    TypeAdapter,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from .capability_policy import APPROVED_CAPABILITY_POLICY_RUNTIME_POSTURES


_PRODUCTION_ENVS = {"prod", "production", "live"}
_LOCAL_DB_HOSTS = {"localhost", "127.0.0.1", "::1", "db", "host.docker.internal"}
_ALLOWED_MCP_MODES = {"local", "production"}
_CAPABILITY_POLICY_MOUNT_MODES = {"off", "shadow", "enforce"}
_CAPABILITY_POLICY_RUNTIME_POSTURES = APPROVED_CAPABILITY_POLICY_RUNTIME_POSTURES
_CAPABILITY_POLICY_TELEMETRY_MODES = {"off", "safe_sync"}
_RECORDING_SOURCE_STORAGE_BACKENDS = {"local", "s3"}
_INTRO_COMPLETION_SPECIAL_OFFER_GENERATION_MODES = {
    "disabled",
    "dry_run",
    "milestone_write",
    "write",
}
_INTRO_TRANSITION_MILESTONE_GENERATION_MODES = {
    "disabled",
    "dry_run",
    "write",
}
_INTRO_ENROLLMENT_LESSON_BASIS_CAPTURE_MODES = {
    "disabled",
    "dry_run",
    "write",
}
_HOME_CONSTELLATION_SPECIAL_OFFER_EVENTS_MODES = {
    "disabled",
    "shadow",
    "emit_disabled",
    "emit_action",
}
_CLOUD_RUNTIME_ENV_KEYS = ("FLY_APP_NAME", "K_SERVICE", "AWS_EXECUTION_ENV", "DYNO")
_BACKEND_DIR = Path(__file__).resolve().parents[1]
_SETTINGS_ENV_FILES = (str(_BACKEND_DIR / ".env.local"),)
SETTINGS_ENV_FILE_PROFILE_KEY = "AVELI_SETTINGS_ENV_FILE_PROFILE"
SETTINGS_ENV_FILE_PROFILE_LOCAL = "backend-local"
BACKEND_TEST_PROCESS_ENV_KEY = "AVELI_BACKEND_TEST_PROCESS"
ASSESSMENT_QUESTION_GENERATION_RATIFIED_MODEL = "gpt-6-astra"
_ANY_URL_ADAPTER = TypeAdapter(AnyUrl)
_DEFAULT_CORS_ALLOW_ORIGINS = ("http://localhost:3000",)
_DEFAULT_CORS_ALLOW_ORIGIN_REGEX = r"^https?://(?:localhost|127\.0\.0\.1)(?::[0-9]+)?$"
_OPEN_CORS_ORIGIN_REGEXES = frozenset({"*", ".*", "^.*$", ".+", "^.+$"})
CANONICAL_OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
DEPRECATED_OPENAI_API_KEY_ENV_ALIASES = ("openai_api_key",)
SPECIAL_OFFER_PACKAGE_DESCRIPTION_PROVIDER_VALUES = {"fake", "openai"}
TEACHER_OFFER_CAMPAIGN_GENERATION_PROVIDER_VALUES = {"fake", "openai"}
DEFAULT_SUPABASE_PROJECT_URL = "https://project.example.invalid"
DEFAULT_SUPABASE_JWT_ISSUER = f"{DEFAULT_SUPABASE_PROJECT_URL}/auth/v1"
DEFAULT_SUPABASE_JWKS_URL = f"{DEFAULT_SUPABASE_JWT_ISSUER}/.well-known/jwks.json"


def _truthy_env(key: str) -> bool:
    return (os.environ.get(key) or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "y",
        "on",
    }


def backend_test_process_active() -> bool:
    return _truthy_env(BACKEND_TEST_PROCESS_ENV_KEY)


def _settings_env_files_for_profile() -> tuple[str, ...] | None:
    profile = (os.environ.get(SETTINGS_ENV_FILE_PROFILE_KEY) or "").strip().lower()
    if profile == SETTINGS_ENV_FILE_PROFILE_LOCAL:
        return _SETTINGS_ENV_FILES
    return None


def _read_env_file_value(path: str | Path, key: str) -> str | None:
    env_path = Path(path)
    if not env_path.is_file():
        return None
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        parsed_key, value = line.split("=", 1)
        parsed_key = parsed_key.strip()
        if parsed_key == key:
            return value.strip().strip('"').strip("'")
    return None


def _configured_env_key_present(key: str) -> bool:
    value = os.environ.get(key)
    if value is not None and str(value).strip():
        return True
    env_files = _settings_env_files_for_profile()
    if env_files is None:
        return False
    return any(
        bool(str(_read_env_file_value(env_file, key) or "").strip())
        for env_file in env_files
    )


def _app_env_lower() -> str:
    raw = (
        os.environ.get("APP_ENV")
        or os.environ.get("ENVIRONMENT")
        or os.environ.get("ENV")
        or ""
    )
    return raw.strip().lower()


def _explicit_local_runtime() -> bool:
    mcp_mode = (os.environ.get("MCP_MODE") or "").strip().lower()
    return _app_env_lower() == "local" and mcp_mode == "local"


def _is_cloud_runtime() -> bool:
    if any(os.environ.get(key) for key in _CLOUD_RUNTIME_ENV_KEYS):
        return True
    if _explicit_local_runtime():
        return False
    return _app_env_lower() in _PRODUCTION_ENVS


def _db_target(db_url: str) -> str:
    parsed = urlparse(db_url)
    host = parsed.hostname or "unknown"
    port = f":{parsed.port}" if parsed.port else ""
    dbname = (parsed.path or "").lstrip("/") or "postgres"
    return f"{host}{port}/{dbname}"


def _looks_like_supabase_host(hostname: str) -> bool:
    host = hostname.strip().lower()
    if not host:
        return False
    if host.endswith(".supabase.co") or host.endswith(".supabase.com"):
        return True
    return "supabase" in host


def _is_supabase_transaction_pooler(db_url: str) -> bool:
    parsed = urlparse(db_url)
    hostname = (parsed.hostname or "").strip().lower()
    try:
        port = parsed.port
    except ValueError:
        return False
    return "pooler.supabase.com" in hostname and port == 6543


def _normalize_cors_origin(value: str | None) -> str | None:
    if not value:
        return None
    raw = value.strip().strip('"').strip("'")
    if not raw:
        return None
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower().strip()
    if scheme not in {"http", "https"}:
        return None
    hostname = (parsed.hostname or "").strip()
    if not hostname:
        return None
    port = parsed.port
    if port and not (
        (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    ):
        return f"{scheme}://{hostname}:{port}"
    return f"{scheme}://{hostname}"


def _normalize_http_base_url(value: Any, *, field_name: str) -> str | None:
    if value is None:
        return None
    raw = str(value).strip().strip('"').strip("'").rstrip("/")
    if not raw:
        return None
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower().strip()
    if scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"{field_name} must be an http(s) URL")
    try:
        parsed.port
    except ValueError as exc:
        raise ValueError(f"{field_name} must be an http(s) URL") from exc
    return raw


def _parse_cors_origins(value: Any) -> Any:
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        if raw.startswith("["):
            try:
                value = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    "ALLOWED_ORIGINS JSON must be a list of strings"
                ) from exc
        else:
            value = raw.split(",")

    if isinstance(value, (list, tuple, set)):
        origins: list[str] = []
        seen: set[str] = set()
        for origin in value:
            if not isinstance(origin, str):
                raise ValueError("ALLOWED_ORIGINS entries must be strings")
            raw_origin = origin.strip()
            if not raw_origin:
                continue
            if "*" in raw_origin:
                raise ValueError(
                    "Wildcard CORS origins are not allowed. "
                    "Use ALLOWED_ORIGIN_REGEX for localhost port matching."
                )
            normalized = _normalize_cors_origin(raw_origin)
            if not normalized:
                raise ValueError(f"Invalid CORS origin: {origin!r}")
            key = normalized.lower()
            if key in seen:
                continue
            seen.add(key)
            origins.append(normalized)
        return origins
    return value


def _normalize_db_component(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _format_db_host(host: str) -> str:
    if ":" in host and not host.startswith("["):
        return f"[{host}]"
    return host


def _build_database_url(
    *,
    host: str,
    port: int,
    name: str,
    user: str,
    password: str,
) -> str:
    return (
        f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}"
        f"@{_format_db_host(host)}:{port}/{quote(name, safe='')}"
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=None,
        env_ignore_empty=True,
        extra="ignore",
        populate_by_name=True,
        hide_input_in_errors=True,
    )

    company_session_tax_classes: dict[str, dict[str, str]] = Field(default_factory=dict, validation_alias="COMPANY_SESSION_TAX_CLASSES")
    company_session_admin_enabled: bool = Field(default=False, validation_alias="COMPANY_SESSION_ADMIN_ENABLED")
    company_session_calendar_enabled: bool = Field(default=False, validation_alias="COMPANY_SESSION_CALENDAR_ENABLED")
    company_session_checkout_enabled: bool = Field(default=False, validation_alias="COMPANY_SESSION_CHECKOUT_ENABLED")

    company_session_sms_enabled: bool = Field(default=False, validation_alias="COMPANY_SESSION_SMS_ENABLED")
    booking_sms_gateway_token: str | None = Field(default=None, repr=False, validation_alias="BOOKING_SMS_GATEWAY_TOKEN")

    gift_card_sales_enabled: bool = Field(default=False, validation_alias="GIFT_CARD_SALES_ENABLED")
    gift_card_encryption_key: str | None = Field(default=None, repr=False, validation_alias="GIFT_CARD_ENCRYPTION_KEY")

    ku90_reporter_reads_enabled: bool = False
    ku90_reporter_key_file: Path | None = None

    supabase_url: AnyUrl | None = None
    supabase_anon_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "SUPABASE_ANON_KEY",
            "SUPABASE_PUBLISHABLE_API_KEY",
            "SUPABASE_PUBLIC_API_KEY",
        ),
    )
    supabase_service_role_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "SUPABASE_SERVICE_ROLE_KEY",
            "SUPABASE_SECRET_API_KEY",
        ),
    )
    supabase_jwks_url: AnyUrl | None = Field(
        default=None, validation_alias=AliasChoices("SUPABASE_JWKS_URL")
    )
    supabase_jwt_issuer: str | None = Field(
        default=None, validation_alias=AliasChoices("SUPABASE_JWT_ISSUER")
    )
    supabase_jwt_secret: str | None = Field(
        default=None, validation_alias=AliasChoices("SUPABASE_JWT_SECRET")
    )
    supabase_jwt_secret_legacy: str | None = Field(
        default=None, validation_alias=AliasChoices("SUPABASE_JWT_SECRET_LEGACY")
    )
    supabase_db_url: AnyUrl | None = None
    database_url: AnyUrl | None = None
    redis_url: AnyUrl | None = Field(
        default=None, validation_alias=AliasChoices("REDIS_URL")
    )
    database_host: str | None = Field(default=None, validation_alias="DATABASE_HOST")
    database_port: int | None = Field(default=None, validation_alias="DATABASE_PORT")
    database_name: str | None = Field(default=None, validation_alias="DATABASE_NAME")
    database_user: str | None = Field(default=None, validation_alias="DATABASE_USER")
    database_password: str | None = Field(
        default=None, validation_alias="DATABASE_PASSWORD"
    )
    mcp_mode: str = Field(default="local", validation_alias="MCP_MODE")
    mcp_production_database_url: AnyUrl | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "MCP_PRODUCTION_DATABASE_URL",
            "MCP_PRODUCTION_SUPABASE_DB_URL",
        ),
    )
    jwt_secret: str = Field(default="", repr=False, validate_default=True)
    jwt_algorithm: str = "HS256"
    jwt_expires_minutes: int = 15
    jwt_refresh_expires_minutes: int = 60 * 24
    media_root: str = "media"
    meta_capi_access_token: str | None = Field(
        default=None, validation_alias="META_CAPI_ACCESS_TOKEN"
    )
    meta_pixel_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "META_PIXEL_ID",
            "META_CAPI_DATASET_ID",
            "FLUTTER_META_PIXEL_ID",
        ),
    )
    meta_capi_test_event_code: str | None = Field(
        default=None, validation_alias="META_CAPI_TEST_EVENT_CODE"
    )
    meta_capi_graph_version: str = Field(
        default="v26.0", validation_alias="META_CAPI_GRAPH_VERSION"
    )
    meta_capi_timeout_seconds: float = Field(
        default=4.0, validation_alias="META_CAPI_TIMEOUT_SECONDS"
    )
    meta_capi_worker_interval_seconds: int = Field(
        default=60, validation_alias="META_CAPI_WORKER_INTERVAL_SECONDS"
    )
    meta_capi_min_consent_version: int = Field(
        default=2, validation_alias="META_CAPI_MIN_CONSENT_VERSION"
    )
    frontend_base_url: str | None = "http://localhost:3000"
    public_backend_base_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PUBLIC_BACKEND_BASE_URL", "BACKEND_BASE_URL"),
    )
    netlify_auth_token: str | None = Field(
        default=None, validation_alias="NETLIFY_AUTH_TOKEN"
    )
    netlify_site_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("NETLIFY_SITE_ID", "SITE_ID"),
    )
    netlify_api_base_url: str = Field(
        default="https://api.netlify.com/api/v1",
        validation_alias="NETLIFY_API_BASE_URL",
    )
    stripe_checkout_base: str | None = None
    stripe_checkout_ui_mode: str | None = "custom"
    checkout_success_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "CHECKOUT_SUCCESS_URL",
            "STRIPE_CHECKOUT_SUCCESS_URL",
            "STRIPE_RETURN_URL",
        ),
    )
    checkout_cancel_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "CHECKOUT_CANCEL_URL", "STRIPE_CHECKOUT_CANCEL_URL"
        ),
    )
    special_offer_checkout_enabled: bool = Field(
        default=False,
        validation_alias="SPECIAL_OFFER_CHECKOUT_ENABLED",
    )
    intro_completion_special_offer_generation_mode: str = Field(
        default="disabled",
        validation_alias="INTRO_COMPLETION_SPECIAL_OFFER_GENERATION_MODE",
    )
    intro_completion_special_offer_offer_config_id: str | None = Field(
        default=None,
        validation_alias="INTRO_COMPLETION_SPECIAL_OFFER_CONFIG_ID",
    )
    intro_completion_special_offer_special_offer_id: str | None = Field(
        default=None,
        validation_alias="INTRO_COMPLETION_SPECIAL_OFFER_ID",
    )
    intro_completion_special_offer_package_id: str | None = Field(
        default=None,
        validation_alias="INTRO_COMPLETION_SPECIAL_OFFER_PACKAGE_ID",
    )
    intro_completion_special_offer_campaign_id: str | None = Field(
        default=None,
        validation_alias="INTRO_COMPLETION_SPECIAL_OFFER_CAMPAIGN_ID",
    )
    intro_transition_milestone_generation_mode: str = Field(
        default="disabled",
        validation_alias="INTRO_TRANSITION_MILESTONE_GENERATION_MODE",
    )
    intro_enrollment_lesson_basis_capture_mode: str = Field(
        default="disabled",
        validation_alias="INTRO_ENROLLMENT_LESSON_BASIS_CAPTURE_MODE",
    )
    home_constellation_special_offer_events_mode: str = Field(
        default="disabled",
        validation_alias="HOME_CONSTELLATION_SPECIAL_OFFER_EVENTS_MODE",
    )
    stripe_secret_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "STRIPE_SECRET_KEY",
            "STRIPE_TEST_SECRET_KEY",
            "STRIPE_LIVE_SECRET_KEY",
        ),
    )
    stripe_test_secret_key: str | None = Field(
        default=None, validation_alias="STRIPE_TEST_SECRET_KEY"
    )
    stripe_live_secret_key: str | None = Field(
        default=None, validation_alias="STRIPE_LIVE_SECRET_KEY"
    )
    stripe_webhook_secret: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "STRIPE_WEBHOOK_SECRET",
            "STRIPE_TEST_WEBHOOK_SECRET",
            "STRIPE_LIVE_WEBHOOK_SECRET",
        ),
    )
    stripe_billing_webhook_secret: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "STRIPE_BILLING_WEBHOOK_SECRET",
            "STRIPE_BILLING_WEBHOOK_SECTRET",
            "STRIPE_TEST_WEBHOOK_BILLING_SECRET",
            "STRIPE_LIVE_BILLING_WEBHOOK_SECRET",
        ),
    )
    stripe_price_monthly: str | None = Field(
        default=None,
        validation_alias=AliasChoices("STRIPE_PRICE_MONTHLY", "AVELI_PRICE_MONTHLY"),
    )
    stripe_price_yearly: str | None = Field(
        default=None,
        validation_alias=AliasChoices("STRIPE_PRICE_YEARLY", "AVELI_PRICE_YEARLY"),
    )
    stripe_membership_product_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "STRIPE_MEMBERSHIP_PRODUCT_ID",
            "AVELI_MEMBERSHIP_PRODUCT_ID",
        ),
    )
    stripe_test_publishable_key: str | None = Field(
        default=None, validation_alias="STRIPE_TEST_PUBLISHABLE_KEY"
    )
    stripe_test_webhook_secret: str | None = Field(
        default=None, validation_alias="STRIPE_TEST_WEBHOOK_SECRET"
    )
    stripe_test_webhook_billing_secret: str | None = Field(
        default=None, validation_alias="STRIPE_TEST_WEBHOOK_BILLING_SECRET"
    )
    stripe_test_membership_product_id: str | None = Field(
        default=None, validation_alias="STRIPE_TEST_MEMBERSHIP_PRODUCT_ID"
    )
    stripe_test_membership_price_monthly: str | None = Field(
        default=None, validation_alias="STRIPE_TEST_MEMBERSHIP_PRICE_MONTHLY"
    )
    stripe_test_membership_price_id_yearly: str | None = Field(
        default=None, validation_alias="STRIPE_TEST_MEMBERSHIP_PRICE_ID_YEARLY"
    )
    stripe_accounts_webhook_secret: str | None = Field(
        default=None, validation_alias="STRIPE_ACCOUNTS_WEBHOOK_SECRET"
    )
    stripe_test_accounts_webhook_secret: str | None = Field(
        default=None, validation_alias="STRIPE_TEST_ACCOUNTS_WEBHOOK_SECRET"
    )
    apple_iap_enabled: bool = Field(
        default=False,
        validation_alias="APPLE_IAP_ENABLED",
    )
    apple_iap_bundle_id: str | None = Field(
        default=None,
        validation_alias="APPLE_IAP_BUNDLE_ID",
    )
    apple_iap_shared_secret: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "APPLE_IAP_SHARED_SECRET",
            "APP_STORE_SHARED_SECRET",
        ),
    )
    apple_iap_environment: str | None = Field(
        default=None,
        validation_alias="APPLE_IAP_ENVIRONMENT",
    )
    apple_jws_verification_enabled: bool = Field(
        default=False,
        validation_alias="APPLE_JWS_VERIFICATION_ENABLED",
    )
    apple_iap_membership_jws_verification_enabled: bool = Field(
        default=False,
        validation_alias="APPLE_IAP_MEMBERSHIP_JWS_VERIFICATION_ENABLED",
    )
    apple_iap_membership_receipt_fallback_enabled: bool = Field(
        default=False,
        validation_alias="APPLE_IAP_MEMBERSHIP_RECEIPT_FALLBACK_ENABLED",
    )
    apple_jws_root_certificates_pem: str | None = Field(
        default=None,
        validation_alias="APPLE_JWS_ROOT_CERTIFICATES_PEM",
    )
    apple_xcode_storekit_testing_trust_enabled: bool = Field(
        default=False,
        validation_alias="APPLE_XCODE_STOREKIT_TESTING_TRUST_ENABLED",
    )
    apple_xcode_storekit_testing_root_certificates_pem: str | None = Field(
        default=None,
        validation_alias="APPLE_XCODE_STOREKIT_TESTING_ROOT_CERTIFICATES_PEM",
    )
    apple_app_store_notifications_enabled: bool = Field(
        default=False,
        validation_alias="APPLE_APP_STORE_NOTIFICATIONS_ENABLED",
    )
    apple_app_store_notification_settlement_enabled: bool = Field(
        default=False,
        validation_alias="APPLE_APP_STORE_NOTIFICATION_SETTLEMENT_ENABLED",
    )
    apple_app_store_server_api_enabled: bool = Field(
        default=False,
        validation_alias="APPLE_APP_STORE_SERVER_API_ENABLED",
    )
    apple_app_store_server_issuer_id: str | None = Field(
        default=None,
        validation_alias="APPLE_APP_STORE_SERVER_ISSUER_ID",
    )
    apple_app_store_server_key_id: str | None = Field(
        default=None,
        validation_alias="APPLE_APP_STORE_SERVER_KEY_ID",
    )
    apple_app_store_server_private_key_pem: str | None = Field(
        default=None,
        validation_alias="APPLE_APP_STORE_SERVER_PRIVATE_KEY_PEM",
    )
    apple_app_store_server_environment: str | None = Field(
        default=None,
        validation_alias="APPLE_APP_STORE_SERVER_ENVIRONMENT",
    )
    apple_iap_membership_monthly_amount_cents: int | None = Field(
        default=None,
        validation_alias="APPLE_IAP_MEMBERSHIP_MONTHLY_AMOUNT_CENTS",
    )
    apple_iap_membership_annual_amount_cents: int | None = Field(
        default=None,
        validation_alias="APPLE_IAP_MEMBERSHIP_ANNUAL_AMOUNT_CENTS",
    )
    apple_iap_membership_currency: str = Field(
        default="sek",
        validation_alias="APPLE_IAP_MEMBERSHIP_CURRENCY",
    )
    google_play_billing_enabled: bool = Field(
        default=False,
        validation_alias="GOOGLE_PLAY_BILLING_ENABLED",
    )
    livekit_api_key: str | None = None
    livekit_api_secret: str | None = None
    automatic_mask_owner_trial_enabled: bool = False
    automatic_mask_owner_trial_subject_id: str = ""
    automatic_mask_owner_trial_version: str = ""
    # Require explicit media routing to prevent accidental uploads to an unintended destination.
    livekit_ws_url: str | None = None
    livekit_api_url: str | None = None
    livekit_webhook_secret: str | None = None
    cors_allow_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: list(_DEFAULT_CORS_ALLOW_ORIGINS),
        validation_alias=AliasChoices("ALLOWED_ORIGINS", "CORS_ALLOW_ORIGINS"),
    )
    cors_allow_origin_regex: str | None = Field(
        default=_DEFAULT_CORS_ALLOW_ORIGIN_REGEX,
        validation_alias=AliasChoices(
            "ALLOWED_ORIGIN_REGEX", "CORS_ALLOW_ORIGIN_REGEX"
        ),
    )
    lesson_media_max_bytes: int = 2 * 1024 * 1024 * 1024
    special_offer_video_max_bytes: int = 1024 * 1024 * 1024
    special_offer_video_max_duration_seconds: int = 600
    media_upload_max_image_bytes: int = 25 * 1024 * 1024
    media_upload_max_audio_bytes: int = 5 * 1024 * 1024 * 1024
    media_upload_max_video_bytes: int = 5 * 1024 * 1024 * 1024
    media_playback_url_ttl_seconds: int = 3600
    media_signing_secret: str | None = None
    media_signing_ttl_seconds: int = 600
    media_public_cache_seconds: int = 3600
    media_source_bucket: str = "course-media"
    media_profile_bucket: str = "profile-media"
    media_public_bucket: str = "public-media"
    home_player_direct_storage_uploads_enabled: bool = Field(
        default=False,
        validation_alias="HOME_PLAYER_DIRECT_STORAGE_UPLOADS_ENABLED",
    )
    home_player_direct_storage_uploads_subject_allowlist: str = Field(
        default="",
        validation_alias="HOME_PLAYER_DIRECT_STORAGE_UPLOADS_SUBJECT_ALLOWLIST",
    )
    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    special_offer_key_art_provider: str = Field(
        default="fake",
        validation_alias="SPECIAL_OFFER_KEY_ART_PROVIDER",
    )
    special_offer_key_art_openai_model: str = Field(
        default="gpt-image-2.5-sunburst",
        validation_alias=AliasChoices(
            "SPECIAL_OFFER_KEY_ART_OPENAI_MODEL",
            "OPENAI_IMAGE_MODEL",
        ),
    )
    special_offer_key_art_openai_size: str = Field(
        default="1536x1024",
        validation_alias="SPECIAL_OFFER_KEY_ART_OPENAI_SIZE",
    )
    special_offer_key_art_openai_quality: str = Field(
        default="high",
        validation_alias="SPECIAL_OFFER_KEY_ART_OPENAI_QUALITY",
    )
    special_offer_key_art_openai_timeout_seconds: float = Field(
        default=120.0,
        validation_alias="SPECIAL_OFFER_KEY_ART_OPENAI_TIMEOUT_SECONDS",
    )
    special_offer_package_description_provider: str = Field(
        default="fake",
        validation_alias="SPECIAL_OFFER_PACKAGE_DESCRIPTION_PROVIDER",
    )
    special_offer_package_description_openai_model: str = Field(
        default="gpt-6-astra",
        validation_alias="SPECIAL_OFFER_PACKAGE_DESCRIPTION_OPENAI_MODEL",
    )
    special_offer_package_description_openai_timeout_seconds: float = Field(
        default=60.0,
        validation_alias="SPECIAL_OFFER_PACKAGE_DESCRIPTION_OPENAI_TIMEOUT_SECONDS",
    )
    assessment_question_generation_provider: str = Field(
        default="fake",
        validation_alias="ASSESSMENT_QUESTION_GENERATION_PROVIDER",
    )
    assessment_question_generation_openai_model: str = Field(
        default="gpt-6-astra",
        validation_alias="ASSESSMENT_QUESTION_GENERATION_OPENAI_MODEL",
    )
    assessment_question_generation_openai_timeout_seconds: float = Field(
        default=90.0,
        validation_alias="ASSESSMENT_QUESTION_GENERATION_OPENAI_TIMEOUT_SECONDS",
    )
    teacher_offer_campaign_generation_provider: str = Field(
        default="fake",
        validation_alias="TEACHER_OFFER_CAMPAIGN_GENERATION_PROVIDER",
    )
    teacher_offer_campaign_generation_openai_model: str = Field(
        default="gpt-6-astra",
        validation_alias="TEACHER_OFFER_CAMPAIGN_GENERATION_OPENAI_MODEL",
    )
    teacher_offer_campaign_generation_openai_timeout_seconds: float = Field(
        default=60.0,
        ge=1.0,
        le=300.0,
        validation_alias="TEACHER_OFFER_CAMPAIGN_GENERATION_OPENAI_TIMEOUT_SECONDS",
    )
    teacher_offer_campaign_generation_openai_max_output_tokens: int = Field(
        default=4000,
        ge=512,
        le=16000,
        validation_alias="TEACHER_OFFER_CAMPAIGN_GENERATION_OPENAI_MAX_OUTPUT_TOKENS",
    )
    teacher_offer_campaign_generation_worker_interval_seconds: float = Field(
        default=2.0,
        ge=0.25,
        le=300.0,
        validation_alias="TEACHER_OFFER_CAMPAIGN_GENERATION_WORKER_INTERVAL_SECONDS",
    )
    teacher_offer_campaign_recurrence_worker_interval_seconds: float = Field(
        default=30.0,
        ge=1.0,
        le=300.0,
        validation_alias="TEACHER_OFFER_CAMPAIGN_RECURRENCE_WORKER_INTERVAL_SECONDS",
    )
    teacher_offer_campaign_recurrence_worker_batch_size: int = Field(
        default=10,
        ge=1,
        le=100,
        validation_alias="TEACHER_OFFER_CAMPAIGN_RECURRENCE_WORKER_BATCH_SIZE",
    )
    media_transcode_enabled: bool = True
    media_transcode_poll_interval_seconds: int = 10
    media_transcode_batch_size: int = 3
    media_transcode_stale_lock_seconds: int = 1800
    media_transcode_max_attempts: int = 5
    media_transcode_max_retry_seconds: int = 300
    database_pool_max_size: int = Field(
        default=15,
        ge=1,
        le=50,
        validation_alias="DATABASE_POOL_MAX_SIZE",
    )
    course_drip_worker_interval_seconds: int = 60 * 60
    provider_evidence_interpreter_worker_enabled: bool = Field(
        default=False,
        validation_alias="RUN_PROVIDER_EVIDENCE_INTERPRETER_WORKER",
    )
    provider_evidence_interpreter_interval_seconds: int = Field(
        default=10,
        validation_alias="PROVIDER_EVIDENCE_INTERPRETER_INTERVAL_SECONDS",
    )
    provider_evidence_interpreter_batch_size: int = Field(
        default=25,
        validation_alias="PROVIDER_EVIDENCE_INTERPRETER_BATCH_SIZE",
    )
    provider_room_reconciliation_worker_enabled: bool = Field(
        default=False,
        validation_alias="RUN_PROVIDER_ROOM_RECONCILIATION_WORKER",
    )
    provider_room_reconciliation_interval_seconds: float = Field(
        default=30.0,
        gt=0,
        le=24 * 60 * 60,
        validation_alias="PROVIDER_ROOM_RECONCILIATION_INTERVAL_SECONDS",
    )
    provider_room_reconciliation_batch_size: int = Field(
        default=25,
        ge=1,
        le=100,
        validation_alias="PROVIDER_ROOM_RECONCILIATION_BATCH_SIZE",
    )
    provider_room_reconciliation_max_attempts: int = Field(
        default=5,
        ge=1,
        le=25,
        validation_alias="PROVIDER_ROOM_RECONCILIATION_MAX_ATTEMPTS",
    )
    provider_room_reconciliation_retry_base_seconds: int = Field(
        default=30,
        gt=0,
        le=60 * 60,
        validation_alias="PROVIDER_ROOM_RECONCILIATION_RETRY_BASE_SECONDS",
    )
    provider_room_reconciliation_retry_max_seconds: int = Field(
        default=15 * 60,
        gt=0,
        le=24 * 60 * 60,
        validation_alias="PROVIDER_ROOM_RECONCILIATION_RETRY_MAX_SECONDS",
    )
    provider_room_reconciliation_shutdown_grace_seconds: float = Field(
        default=30.0,
        gt=0,
        le=5 * 60,
        validation_alias="PROVIDER_ROOM_RECONCILIATION_SHUTDOWN_GRACE_SECONDS",
    )
    recording_production_rollout_approved: bool = Field(
        default=False,
        validation_alias="RECORDING_PRODUCTION_ROLLOUT_APPROVED",
    )
    recording_provider_runtime_enabled: bool = Field(
        default=False,
        validation_alias="RUN_RECORDING_PROVIDER_RUNTIME",
    )
    recording_provider_worker_interval_seconds: int = Field(
        default=5,
        validation_alias="RECORDING_PROVIDER_WORKER_INTERVAL_SECONDS",
    )
    recording_provider_worker_batch_size: int = Field(
        default=10,
        validation_alias="RECORDING_PROVIDER_WORKER_BATCH_SIZE",
    )
    live_lesson_closure_sweep_enabled: bool = Field(
        default=True,
        validation_alias="RUN_LIVE_LESSON_CLOSURE_SWEEP",
    )
    live_lesson_closure_sweep_interval_seconds: int = Field(
        default=60,
        validation_alias="LIVE_LESSON_CLOSURE_SWEEP_INTERVAL_SECONDS",
    )
    live_lesson_closure_sweep_batch_size: int = Field(
        default=25,
        validation_alias="LIVE_LESSON_CLOSURE_SWEEP_BATCH_SIZE",
    )
    classroom_overtime_closure_worker_enabled: bool = Field(
        default=True,
        validation_alias="RUN_CLASSROOM_OVERTIME_CLOSURE_WORKER",
    )
    classroom_overtime_closure_worker_interval_seconds: int = Field(
        default=300,
        validation_alias="CLASSROOM_OVERTIME_CLOSURE_WORKER_INTERVAL_SECONDS",
    )
    classroom_overtime_closure_batch_size: int = Field(
        default=25,
        validation_alias="CLASSROOM_OVERTIME_CLOSURE_BATCH_SIZE",
    )
    classroom_overtime_closure_grace_minutes: int = Field(
        default=60,
        validation_alias="CLASSROOM_OVERTIME_CLOSURE_GRACE_MINUTES",
    )
    classroom_overtime_closure_absolute_cap_hours: int = Field(
        default=6,
        validation_alias="CLASSROOM_OVERTIME_CLOSURE_ABSOLUTE_CAP_HOURS",
    )
    recording_artifact_worker_enabled: bool = Field(
        default=False,
        validation_alias="RUN_RECORDING_ARTIFACT_RUNTIME",
    )
    recording_artifact_worker_interval_seconds: int = Field(
        default=5,
        validation_alias="RECORDING_ARTIFACT_WORKER_INTERVAL_SECONDS",
    )
    recording_artifact_worker_batch_size: int = Field(
        default=5,
        validation_alias="RECORDING_ARTIFACT_WORKER_BATCH_SIZE",
    )
    # Holds the decode limit below, plus the download and the checksums around it.
    recording_artifact_stale_lock_seconds: int = Field(
        default=2700,
        validation_alias="RECORDING_ARTIFACT_STALE_LOCK_SECONDS",
    )
    recording_artifact_handoff_max_attempts: int = Field(
        default=5,
        validation_alias="RECORDING_ARTIFACT_HANDOFF_MAX_ATTEMPTS",
    )
    recording_artifact_validation_max_attempts: int = Field(
        default=3,
        validation_alias="RECORDING_ARTIFACT_VALIDATION_MAX_ATTEMPTS",
    )
    recording_artifact_validation_retry_seconds: int = Field(
        default=30,
        validation_alias="RECORDING_ARTIFACT_VALIDATION_RETRY_SECONDS",
    )
    # The wait after a first try that failed transiently.  After a second it is six
    # times as long, at most an hour.  The setting above governs a handoff, and
    # work taken back from a worker that vanished.
    recording_artifact_transient_retry_seconds: int = Field(
        default=600,
        validation_alias="RECORDING_ARTIFACT_TRANSIENT_RETRY_SECONDS",
    )
    # One full decode of the original.  It holds a two-hour recording at fifteen
    # seconds per recorded minute.
    recording_artifact_validation_timeout_seconds: int = Field(
        default=1800,
        validation_alias="RECORDING_ARTIFACT_VALIDATION_TIMEOUT_SECONDS",
    )
    recording_artifact_source_root: str = Field(
        default="",
        validation_alias="RECORDING_ARTIFACT_SOURCE_ROOT",
    )
    recording_artifact_ffmpeg_binary: str = Field(
        default="ffmpeg",
        validation_alias="RECORDING_ARTIFACT_FFMPEG_BINARY",
    )
    recording_artifact_ffprobe_binary: str = Field(
        default="ffprobe",
        validation_alias="RECORDING_ARTIFACT_FFPROBE_BINARY",
    )
    recording_artifact_expected_tool_version: str = Field(
        default="",
        validation_alias="RECORDING_ARTIFACT_EXPECTED_TOOL_VERSION",
    )
    recording_artifact_expected_tool_configuration_sha256: str = Field(
        default="",
        validation_alias=(
            "RECORDING_ARTIFACT_EXPECTED_TOOL_CONFIGURATION_SHA256"
        ),
    )
    recording_media_worker_enabled: bool = Field(
        default=False,
        validation_alias="RUN_RECORDING_MEDIA_RUNTIME",
    )
    recording_media_worker_interval_seconds: int = Field(
        default=5,
        validation_alias="RECORDING_MEDIA_WORKER_INTERVAL_SECONDS",
    )
    recording_media_worker_batch_size: int = Field(
        default=2,
        validation_alias="RECORDING_MEDIA_WORKER_BATCH_SIZE",
    )
    # Must outlast the processing limit below, or a lesson that is still being
    # processed is taken for abandoned.
    recording_media_stale_lock_seconds: int = Field(
        default=4200,
        validation_alias="RECORDING_MEDIA_STALE_LOCK_SECONDS",
    )
    # Every processing attempt one lesson can ever have.  The number is fixed
    # when the lesson is taken in and cannot be raised afterwards, so it is
    # higher than the three the worker uses by itself.  The rest are a person's.
    recording_media_max_attempts: int = Field(
        default=5,
        validation_alias="RECORDING_MEDIA_MAX_ATTEMPTS",
    )
    recording_media_retry_seconds: int = Field(
        default=30,
        validation_alias="RECORDING_MEDIA_RETRY_SECONDS",
    )
    recording_media_transient_retry_seconds: int = Field(
        default=600,
        validation_alias="RECORDING_MEDIA_TRANSIENT_RETRY_SECONDS",
    )
    recording_media_processing_timeout_seconds: int = Field(
        default=3600,
        validation_alias="RECORDING_MEDIA_PROCESSING_TIMEOUT_SECONDS",
    )
    recording_media_source_root: str = Field(
        default="",
        validation_alias="RECORDING_MEDIA_SOURCE_ROOT",
    )
    recording_media_work_root: str = Field(
        default="",
        validation_alias="RECORDING_MEDIA_WORK_ROOT",
    )
    recording_media_storage_root: str = Field(
        default="",
        validation_alias="RECORDING_MEDIA_STORAGE_ROOT",
    )
    # Layer 2's own bucket.  Endpoint, region and credentials are shared with
    # Layer 1 (`RECORDING_SOURCE_S3_*`, already rolled out); only the container
    # differs, because the two layers have different owners, different
    # lifetimes, and — decisively — different writers: the provider's egress
    # writes Layer 1, Aveli writes Layer 2.  Governed output does not share a
    # container with material a third party can put objects into.
    recording_media_s3_bucket: str = Field(
        default="",
        validation_alias="RECORDING_MEDIA_S3_BUCKET",
    )
    recording_media_ffmpeg_binary: str = Field(
        default="ffmpeg",
        validation_alias="RECORDING_MEDIA_FFMPEG_BINARY",
    )
    recording_media_ffprobe_binary: str = Field(
        default="ffprobe",
        validation_alias="RECORDING_MEDIA_FFPROBE_BINARY",
    )
    recording_media_expected_tool_version: str = Field(
        default="",
        validation_alias="RECORDING_MEDIA_EXPECTED_TOOL_VERSION",
    )
    recording_media_expected_tool_configuration_sha256: str = Field(
        default="",
        validation_alias="RECORDING_MEDIA_EXPECTED_TOOL_CONFIGURATION_SHA256",
    )
    recording_media_hls_segment_seconds: int = Field(
        default=6,
        validation_alias="RECORDING_MEDIA_HLS_SEGMENT_SECONDS",
    )
    # Shared Recording *source* storage selection (Layer 1).  One set of
    # values is read by the provider egress request, by the Artifact worker,
    # and by the Media source resolver, so the object a recording is written
    # to is by construction the object every later authority resolves.  The
    # default preserves the pre-existing local-filesystem path exactly.
    recording_source_storage_backend: str = Field(
        default="local",
        validation_alias="RECORDING_SOURCE_STORAGE_BACKEND",
    )
    recording_source_s3_endpoint_url: str = Field(
        default="",
        validation_alias="RECORDING_SOURCE_S3_ENDPOINT_URL",
    )
    recording_source_s3_region: str = Field(
        default="",
        validation_alias="RECORDING_SOURCE_S3_REGION",
    )
    recording_source_s3_bucket: str = Field(
        default="",
        validation_alias="RECORDING_SOURCE_S3_BUCKET",
    )
    recording_source_s3_access_key_id: str = Field(
        default="",
        validation_alias="RECORDING_SOURCE_S3_ACCESS_KEY_ID",
    )
    recording_source_s3_secret_access_key: str = Field(
        default="",
        validation_alias="RECORDING_SOURCE_S3_SECRET_ACCESS_KEY",
    )
    ad_creative_s3_endpoint_url: str = Field(
        default="",
        validation_alias="AD_CREATIVE_S3_ENDPOINT_URL",
    )
    ad_creative_s3_region: str = Field(
        default="",
        validation_alias="AD_CREATIVE_S3_REGION",
    )
    ad_creative_s3_bucket: str = Field(
        default="",
        validation_alias="AD_CREATIVE_S3_BUCKET",
    )
    ad_creative_s3_access_key_id: str = Field(
        default="",
        validation_alias="AD_CREATIVE_S3_ACCESS_KEY_ID",
    )
    ad_creative_s3_secret_access_key: str = Field(
        default="",
        validation_alias="AD_CREATIVE_S3_SECRET_ACCESS_KEY",
    )
    safe_removal_worker_interval_seconds: int = 60 * 60
    sentry_dsn: str | None = Field(
        default=None, validation_alias=AliasChoices("SENTRY_DSN", "BACKEND_SENTRY_DSN")
    )
    sentry_traces_sample_rate: float = Field(
        default=0.0,
        validation_alias=AliasChoices(
            "SENTRY_TRACES_SAMPLE_RATE",
            "BACKEND_SENTRY_TRACES_SAMPLE_RATE",
        ),
    )
    resend_api_key: str | None = Field(default=None, validation_alias="RESEND_API_KEY")
    email_from: str | None = Field(default=None, validation_alias="EMAIL_FROM")
    receipt_seller_legal_name: str | None = Field(
        default=None, validation_alias="RECEIPT_SELLER_LEGAL_NAME",
    )
    receipt_seller_org_number: str | None = Field(
        default=None, validation_alias="RECEIPT_SELLER_ORG_NUMBER",
    )
    receipt_seller_vat_number: str | None = Field(
        default=None, validation_alias="RECEIPT_SELLER_VAT_NUMBER",
    )
    # Optional postal address, lines separated by " | ".
    receipt_seller_address: str | None = Field(
        default=None, validation_alias="RECEIPT_SELLER_ADDRESS",
    )
    receipt_vat_rate_percent: Decimal | None = Field(
        default=None, validation_alias="RECEIPT_VAT_RATE_PERCENT",
    )
    # The one-time welcome catch-up owns tonight's one-letter limit. Events
    # are still queued durably; only delivery waits until the configured time.
    welcome_email_automation_starts_at: AwareDatetime | None = Field(
        default=None,
        validation_alias="WELCOME_EMAIL_AUTOMATION_STARTS_AT",
    )
    membership_payment_failed_email_enabled: bool = Field(
        default=False,
        validation_alias="MEMBERSHIP_PAYMENT_FAILED_EMAIL_ENABLED",
    )
    stripe_customer_portal_login_url: str | None = Field(
        default=None,
        validation_alias="STRIPE_CUSTOMER_PORTAL_LOGIN_URL",
    )
    membership_expiry_warning_interval_seconds: int = 60 * 60 * 24
    notification_dispatcher_interval_seconds: int = 30
    live_lesson_email_worker_enabled: bool = Field(
        default=False,
        validation_alias="RUN_LIVE_LESSON_EMAIL_WORKER",
    )
    live_lesson_email_worker_interval_seconds: int = Field(
        default=60,
        validation_alias="LIVE_LESSON_EMAIL_WORKER_INTERVAL_SECONDS",
    )
    live_lesson_email_worker_batch_size: int = Field(
        default=50,
        validation_alias="LIVE_LESSON_EMAIL_WORKER_BATCH_SIZE",
    )
    intro_offer_email_worker_enabled: bool = Field(
        default=False,
        validation_alias="RUN_INTRO_OFFER_EMAIL_WORKER",
    )
    intro_offer_email_worker_interval_seconds: int = Field(
        default=300,
        validation_alias="INTRO_OFFER_EMAIL_WORKER_INTERVAL_SECONDS",
    )
    intro_offer_email_worker_batch_size: int = Field(
        default=50,
        validation_alias="INTRO_OFFER_EMAIL_WORKER_BATCH_SIZE",
    )
    course_achievement_worker_enabled: bool = Field(default=False, validation_alias="RUN_COURSE_ACHIEVEMENT_WORKER")
    education_package_web_sales_enabled: bool = Field(default=False, validation_alias="EDUCATION_PACKAGE_WEB_SALES_ENABLED")
    education_package_membership_required: bool = Field(default=False, validation_alias="EDUCATION_PACKAGE_MEMBERSHIP_REQUIRED")
    education_membership_billing_worker_enabled: bool = Field(default=False, validation_alias="RUN_EDUCATION_MEMBERSHIP_BILLING_WORKER")
    course_achievement_worker_interval_seconds: int = Field(
        default=30, ge=1, validation_alias="COURSE_ACHIEVEMENT_WORKER_INTERVAL_SECONDS"
    )
    course_achievement_worker_batch_size: int = Field(
        default=10, ge=1, le=100, validation_alias="COURSE_ACHIEVEMENT_WORKER_BATCH_SIZE"
    )
    course_achievement_worker_page_size: int = Field(
        default=50, ge=1, le=100, validation_alias="COURSE_ACHIEVEMENT_WORKER_PAGE_SIZE"
    )
    course_achievement_worker_lease_seconds: int = Field(
        default=120, ge=10, le=3600, validation_alias="COURSE_ACHIEVEMENT_WORKER_LEASE_SECONDS"
    )
    dpp_email_delivery_paused: bool = Field(
        default=True,
        validation_alias="DPP_EMAIL_DELIVERY_PAUSED",
    )
    # C6 listing restore admission is supplied independently of the restored
    # database. A new restore/opening attempt requires a new external UUID and
    # the exact current private checkpoint digest; neither value opens a flag.
    seller_listing_restore_checkpoint_sha256: str | None = Field(
        default=None,
        validation_alias="SELLER_LISTING_RESTORE_CHECKPOINT_SHA256",
        pattern=r"^[0-9a-f]{64}$",
    )
    seller_listing_restore_attempt_id: str | None = Field(
        default=None,
        validation_alias="SELLER_LISTING_RESTORE_ATTEMPT_ID",
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    )
    credential_email_worker_enabled: bool = Field(
        default=False,
        validation_alias="RUN_CREDENTIAL_EMAIL_WORKER",
    )
    credential_email_worker_interval_seconds: int = Field(
        default=300,
        validation_alias="CREDENTIAL_EMAIL_WORKER_INTERVAL_SECONDS",
    )
    credential_email_worker_batch_size: int = Field(
        default=50,
        validation_alias="CREDENTIAL_EMAIL_WORKER_BATCH_SIZE",
    )
    intro_lesson_email_worker_enabled: bool = Field(
        default=False,
        validation_alias="RUN_INTRO_LESSON_EMAIL_WORKER",
    )
    intro_lesson_email_catch_up_enabled: bool = Field(
        default=False,
        validation_alias="RUN_INTRO_LESSON_EMAIL_CATCH_UP",
    )
    intro_lesson_email_catch_up_batch_size: int = Field(
        default=5,
        ge=1,
        le=5,
        validation_alias="INTRO_LESSON_EMAIL_CATCH_UP_BATCH_SIZE",
    )
    intro_lesson_email_worker_interval_seconds: int = Field(
        default=300,
        validation_alias="INTRO_LESSON_EMAIL_WORKER_INTERVAL_SECONDS",
    )
    intro_lesson_email_worker_batch_size: int = Field(
        default=50,
        validation_alias="INTRO_LESSON_EMAIL_WORKER_BATCH_SIZE",
    )
    intro_lesson_email_control_percent: int = Field(
        default=0,
        ge=0,
        le=50,
        validation_alias="INTRO_LESSON_EMAIL_CONTROL_PERCENT",
    )
    intro_start_email_worker_enabled: bool = Field(
        default=False,
        validation_alias="RUN_INTRO_START_EMAIL_WORKER",
    )
    intro_start_email_not_before: AwareDatetime | None = Field(
        default=None,
        validation_alias="INTRO_START_EMAIL_NOT_BEFORE",
    )
    intro_start_email_catch_up_enabled: bool = Field(
        default=False,
        validation_alias="RUN_INTRO_START_EMAIL_CATCH_UP",
    )
    intro_start_email_worker_interval_seconds: int = Field(
        default=300,
        validation_alias="INTRO_START_EMAIL_WORKER_INTERVAL_SECONDS",
    )
    intro_start_email_worker_batch_size: int = Field(
        default=50,
        validation_alias="INTRO_START_EMAIL_WORKER_BATCH_SIZE",
    )
    intro_start_email_catch_up_batch_size: int = Field(
        default=5,
        validation_alias="INTRO_START_EMAIL_CATCH_UP_BATCH_SIZE",
    )
    # Default 0 for the same reason as intro_lesson_email_control_percent.
    intro_start_email_control_percent: int = Field(
        default=0,
        ge=0,
        le=50,
        validation_alias="INTRO_START_EMAIL_CONTROL_PERCENT",
    )
    special_offer_package_description_repair_worker_enabled: bool = Field(
        default=False,
        validation_alias="RUN_SPECIAL_OFFER_PACKAGE_DESCRIPTION_REPAIR_WORKER",
    )
    special_offer_package_description_repair_worker_interval_seconds: int = Field(
        default=300,
        validation_alias="SPECIAL_OFFER_PACKAGE_DESCRIPTION_REPAIR_WORKER_INTERVAL_SECONDS",
    )
    special_offer_package_description_repair_worker_batch_size: int = Field(
        default=10,
        validation_alias="SPECIAL_OFFER_PACKAGE_DESCRIPTION_REPAIR_WORKER_BATCH_SIZE",
    )
    teacher_offer_campaign_expiry_worker_enabled: bool = Field(
        default=False,
        validation_alias="RUN_TEACHER_OFFER_CAMPAIGN_EXPIRY_WORKER",
    )
    teacher_offer_campaign_expiry_worker_interval_seconds: int = Field(
        default=300,
        validation_alias="TEACHER_OFFER_CAMPAIGN_EXPIRY_WORKER_INTERVAL_SECONDS",
    )
    teacher_offer_campaign_expiry_worker_batch_size: int = Field(
        default=50,
        validation_alias="TEACHER_OFFER_CAMPAIGN_EXPIRY_WORKER_BATCH_SIZE",
    )
    gathering_replay_creation_trigger_enabled: bool = Field(
        default=False,
        validation_alias="RUN_GATHERING_REPLAY_CREATION_TRIGGER",
    )
    gathering_replay_creation_trigger_interval_seconds: int = Field(
        default=60,
        validation_alias="GATHERING_REPLAY_CREATION_TRIGGER_INTERVAL_SECONDS",
    )
    gathering_replay_creation_trigger_batch_size: int = Field(
        default=25,
        validation_alias="GATHERING_REPLAY_CREATION_TRIGGER_BATCH_SIZE",
    )
    gathering_replay_auto_publication_enabled: bool = Field(
        default=True,
        validation_alias="RUN_GATHERING_REPLAY_AUTO_PUBLICATION",
    )
    minimum_auto_publish_seconds: int = Field(
        default=600,
        gt=0,
        validation_alias="MINIMUM_AUTO_PUBLISH_SECONDS",
    )
    replay_media_reconciliation_sweep_enabled: bool = Field(
        default=False,
        validation_alias="RUN_REPLAY_MEDIA_RECONCILIATION_SWEEP",
    )
    # CG.11.3-T's teacher Replay publication surface. DEFAULTS OFF: the first
    # writable, human-reachable surface in the CG.11 aggregate must be
    # switchable off without a deployment. §4.7 requires the gate to be real —
    # every public entry point of
    # `teacher_replay_publication_service` consults it — because a flag nobody
    # reads is the pattern that phase exists not to repeat.
    teacher_replay_publication_surface_enabled: bool = Field(
        default=False,
        validation_alias="RUN_TEACHER_REPLAY_PUBLICATION_SURFACE",
    )
    firebase_project_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("FIREBASE_PROJECT_ID", "FCM_PROJECT_ID"),
    )
    firebase_service_account_json: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "FIREBASE_SERVICE_ACCOUNT_JSON",
            "FCM_SERVICE_ACCOUNT_JSON",
        ),
    )
    firebase_service_account_file: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "FIREBASE_SERVICE_ACCOUNT_FILE",
            "GOOGLE_APPLICATION_CREDENTIALS",
        ),
    )
    fcm_api_base_url: str = Field(
        default="https://fcm.googleapis.com",
        validation_alias="FCM_API_BASE_URL",
    )
    fcm_oauth_token_url: str = Field(
        default="https://oauth2.googleapis.com/token",
        validation_alias="FCM_OAUTH_TOKEN_URL",
    )
    fcm_request_timeout_seconds: float = Field(
        default=10.0,
        validation_alias="FCM_REQUEST_TIMEOUT_SECONDS",
    )
    # Required for deterministic Windows local runtime verification without replay:
    # start workers in read-only standby mode so backend health surfaces stay verifiable.
    runtime_verify_no_write: bool = Field(
        default=False,
        validation_alias="AVELI_RUNTIME_VERIFY_NO_WRITE",
    )
    capability_policy_mount_mode: str = Field(
        default="off",
        validation_alias="CAPABILITY_POLICY_MOUNT_MODE",
    )
    capability_policy_runtime_posture: str = Field(
        default="canonical_production_web",
        validation_alias="CAPABILITY_POLICY_RUNTIME_POSTURE",
    )
    aveli_release_posture: str = Field(
        default="",
        validation_alias="AVELI_RELEASE_POSTURE",
    )
    aveli_runtime_label: str = Field(
        default="",
        validation_alias="AVELI_RUNTIME_LABEL",
    )
    capability_policy_telemetry_mode: str = Field(
        default="off",
        validation_alias="CAPABILITY_POLICY_TELEMETRY_MODE",
    )
    account_deletion_executor_enabled: bool = Field(
        default=False,
        validation_alias="ACCOUNT_DELETION_EXECUTOR_ENABLED",
    )
    account_deletion_production_authority: str = Field(
        default="",
        validation_alias="ACCOUNT_DELETION_PRODUCTION_AUTHORITY",
    )
    account_deletion_self_service_executor_enabled: bool = Field(
        default=False,
        validation_alias="ACCOUNT_DELETION_SELF_SERVICE_EXECUTOR_ENABLED",
    )
    account_deletion_self_service_pilot_subject_allowlist: str = Field(
        default="",
        validation_alias="ACCOUNT_DELETION_SELF_SERVICE_PILOT_SUBJECT_ALLOWLIST",
    )
    account_deletion_self_service_execute_enabled: bool = Field(
        default=False,
        validation_alias="ACCOUNT_DELETION_SELF_SERVICE_EXECUTE_ENABLED",
    )
    account_deletion_self_service_internal_only: bool = Field(
        default=True,
        validation_alias="ACCOUNT_DELETION_SELF_SERVICE_INTERNAL_ONLY",
    )
    account_deletion_self_service_internal_cohort: str | None = Field(
        default=None,
        validation_alias="ACCOUNT_DELETION_SELF_SERVICE_INTERNAL_COHORT",
    )
    account_deletion_billing_execution_enabled: bool = Field(
        default=False,
        validation_alias="ACCOUNT_DELETION_BILLING_EXECUTION_ENABLED",
    )
    account_deletion_billing_execution_internal_only: bool = Field(
        default=True,
        validation_alias="ACCOUNT_DELETION_BILLING_EXECUTION_INTERNAL_ONLY",
    )
    account_deletion_billing_execution_dry_run_only: bool = Field(
        default=True,
        validation_alias="ACCOUNT_DELETION_BILLING_EXECUTION_DRY_RUN_ONLY",
    )
    enable_test_session_headers: bool = False
    home_entry_view_observability_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "AVELI_HOME_ENTRY_VIEW_OBSERVABILITY_ENABLED",
            "HOME_ENTRY_VIEW_OBSERVABILITY_ENABLED",
        ),
    )
    logs_mcp_enabled: bool = Field(default_factory=lambda: not _is_cloud_runtime())
    media_control_plane_mcp_enabled: bool = Field(
        default_factory=lambda: not _is_cloud_runtime()
    )
    verification_mcp_enabled: bool = Field(
        default_factory=lambda: not _is_cloud_runtime()
    )
    domain_observability_mcp_enabled: bool = Field(
        default_factory=lambda: not _is_cloud_runtime()
    )
    supabase_observability_mcp_enabled: bool = Field(
        default_factory=lambda: not _is_cloud_runtime()
    )
    stripe_observability_mcp_enabled: bool = Field(
        default_factory=lambda: not _is_cloud_runtime()
    )
    netlify_observability_mcp_enabled: bool = Field(
        default_factory=lambda: not _is_cloud_runtime()
    )
    dev_operator_observability_mcp_enabled: bool = Field(
        default_factory=lambda: not _is_cloud_runtime()
    )

    @field_validator("jwt_secret")
    @classmethod
    def _validate_jwt_secret(cls, value: str) -> str:
        normalized = value.strip().casefold()
        if not normalized or normalized == 'change-me':
            raise ValueError(
                'Set JWT_SECRET explicitly. Empty values and known placeholders are forbidden.'
            )
        return value

    @field_validator("mcp_mode", mode="before")
    @classmethod
    def _normalize_mcp_mode(cls, value: Any) -> str:
        normalized = str(value or "local").strip().lower()
        if normalized not in _ALLOWED_MCP_MODES:
            expected = ", ".join(sorted(_ALLOWED_MCP_MODES))
            raise ValueError(f"MCP_MODE must be one of: {expected}")
        return normalized

    @field_validator("capability_policy_mount_mode", mode="before")
    @classmethod
    def _normalize_capability_policy_mount_mode(cls, value: Any) -> str:
        normalized = str(value or "off").strip().lower()
        if normalized not in _CAPABILITY_POLICY_MOUNT_MODES:
            expected = ", ".join(sorted(_CAPABILITY_POLICY_MOUNT_MODES))
            raise ValueError(f"CAPABILITY_POLICY_MOUNT_MODE must be one of: {expected}")
        return normalized

    @field_validator("capability_policy_runtime_posture", mode="before")
    @classmethod
    def _normalize_capability_policy_runtime_posture(cls, value: Any) -> str:
        normalized = str(value or "canonical_production_web").strip()
        if normalized not in _CAPABILITY_POLICY_RUNTIME_POSTURES:
            expected = ", ".join(sorted(_CAPABILITY_POLICY_RUNTIME_POSTURES))
            raise ValueError(
                f"CAPABILITY_POLICY_RUNTIME_POSTURE must be one of: {expected}"
            )
        return normalized

    @field_validator("aveli_release_posture", "aveli_runtime_label", mode="before")
    @classmethod
    def _normalize_aveli_runtime_label(cls, value: Any) -> str:
        return str(value or "").strip().lower()

    @field_validator("capability_policy_telemetry_mode", mode="before")
    @classmethod
    def _normalize_capability_policy_telemetry_mode(cls, value: Any) -> str:
        normalized = str(value or "off").strip().lower()
        if normalized not in _CAPABILITY_POLICY_TELEMETRY_MODES:
            expected = ", ".join(sorted(_CAPABILITY_POLICY_TELEMETRY_MODES))
            raise ValueError(
                f"CAPABILITY_POLICY_TELEMETRY_MODE must be one of: {expected}"
            )
        return normalized

    @field_validator(
        "intro_completion_special_offer_generation_mode",
        mode="before",
    )
    @classmethod
    def _normalize_intro_completion_special_offer_generation_mode(
        cls,
        value: Any,
    ) -> str:
        normalized = str(value or "disabled").strip().lower()
        if normalized not in _INTRO_COMPLETION_SPECIAL_OFFER_GENERATION_MODES:
            expected = ", ".join(
                sorted(_INTRO_COMPLETION_SPECIAL_OFFER_GENERATION_MODES)
            )
            raise ValueError(
                "INTRO_COMPLETION_SPECIAL_OFFER_GENERATION_MODE must be one of: "
                f"{expected}"
            )
        return normalized

    @field_validator(
        "intro_transition_milestone_generation_mode",
        mode="before",
    )
    @classmethod
    def _normalize_intro_transition_milestone_generation_mode(
        cls,
        value: Any,
    ) -> str:
        normalized = str(value or "disabled").strip().lower()
        if normalized not in _INTRO_TRANSITION_MILESTONE_GENERATION_MODES:
            expected = ", ".join(sorted(_INTRO_TRANSITION_MILESTONE_GENERATION_MODES))
            raise ValueError(
                "INTRO_TRANSITION_MILESTONE_GENERATION_MODE must be one of: "
                f"{expected}"
            )
        return normalized

    @field_validator(
        "intro_enrollment_lesson_basis_capture_mode",
        mode="before",
    )
    @classmethod
    def _normalize_intro_enrollment_lesson_basis_capture_mode(
        cls,
        value: Any,
    ) -> str:
        normalized = str(value or "disabled").strip().lower()
        if normalized not in _INTRO_ENROLLMENT_LESSON_BASIS_CAPTURE_MODES:
            expected = ", ".join(sorted(_INTRO_ENROLLMENT_LESSON_BASIS_CAPTURE_MODES))
            raise ValueError(
                "INTRO_ENROLLMENT_LESSON_BASIS_CAPTURE_MODE must be one of: "
                f"{expected}"
            )
        return normalized

    @field_validator(
        "home_constellation_special_offer_events_mode",
        mode="before",
    )
    @classmethod
    def _normalize_home_constellation_special_offer_events_mode(
        cls,
        value: Any,
    ) -> str:
        normalized = str(value or "disabled").strip().lower()
        if normalized not in _HOME_CONSTELLATION_SPECIAL_OFFER_EVENTS_MODES:
            expected = ", ".join(sorted(_HOME_CONSTELLATION_SPECIAL_OFFER_EVENTS_MODES))
            raise ValueError(
                "HOME_CONSTELLATION_SPECIAL_OFFER_EVENTS_MODE must be one of: "
                f"{expected}"
            )
        return normalized

    @field_validator(
        "intro_completion_special_offer_offer_config_id",
        "intro_completion_special_offer_campaign_id",
        mode="before",
    )
    @classmethod
    def _normalize_intro_completion_special_offer_config_text(
        cls,
        value: Any,
    ) -> str | None:
        if value is None:
            return None
        normalized = str(value).strip()
        if not normalized:
            return None
        return normalized

    @field_validator("special_offer_package_description_provider", mode="before")
    @classmethod
    def _normalize_special_offer_package_description_provider(cls, value: Any) -> str:
        normalized = str(value or "fake").strip().lower()
        if normalized not in SPECIAL_OFFER_PACKAGE_DESCRIPTION_PROVIDER_VALUES:
            expected = ", ".join(
                sorted(SPECIAL_OFFER_PACKAGE_DESCRIPTION_PROVIDER_VALUES)
            )
            raise ValueError(
                "SPECIAL_OFFER_PACKAGE_DESCRIPTION_PROVIDER must be one of: "
                f"{expected}"
            )
        return normalized

    @field_validator("teacher_offer_campaign_generation_provider", mode="before")
    @classmethod
    def _normalize_teacher_offer_campaign_generation_provider(
        cls, value: Any
    ) -> str:
        normalized = str(value or "fake").strip().lower()
        if normalized not in TEACHER_OFFER_CAMPAIGN_GENERATION_PROVIDER_VALUES:
            expected = ", ".join(
                sorted(TEACHER_OFFER_CAMPAIGN_GENERATION_PROVIDER_VALUES)
            )
            raise ValueError(
                "TEACHER_OFFER_CAMPAIGN_GENERATION_PROVIDER must be one of: "
                f"{expected}"
            )
        return normalized

    @property
    def mcp_production_mode(self) -> bool:
        return self.mcp_mode == "production"

    @property
    def cloud_runtime(self) -> bool:
        return _is_cloud_runtime()

    @property
    def mcp_workers_enabled(self) -> bool:
        return not self.mcp_production_mode

    @property
    def free_learner_app_entry_access_enabled(self) -> bool:
        return self.aveli_release_posture == "free_learner"

    @property
    def supabase_jwt_secrets(self) -> tuple[str, ...]:
        secrets: list[str] = []
        seen: set[str] = set()
        for value in (self.supabase_jwt_secret, self.supabase_jwt_secret_legacy):
            normalized = _normalize_db_component(value)
            if normalized is None or normalized in seen:
                continue
            seen.add(normalized)
            secrets.append(normalized)
        return tuple(secrets)

    @property
    def mcp_environment(self) -> dict[str, Any]:
        return {
            "mcp_mode": self.mcp_mode,
            "production_data": self.mcp_production_mode,
            "access_mode": "read_only",
        }

    @model_validator(mode="after")
    def _enforce_assessment_generation_model_register(self):
        configured = str(self.assessment_question_generation_openai_model or "").strip()
        if configured != ASSESSMENT_QUESTION_GENERATION_RATIFIED_MODEL:
            raise ValueError(
                "ASSESSMENT_QUESTION_GENERATION_OPENAI_MODEL differs from the generation "
                f"model register row 6 ({ASSESSMENT_QUESTION_GENERATION_RATIFIED_MODEL}); "
                "a change is an amendment to the register, never a setting"
            )
        return self

    @model_validator(mode="after")
    def _enforce_openai_env_authority(self):
        # Windows keeps the process environment case-insensitively, so a
        # lowercase alias of the canonical name is not a separate variable
        # there: `os.environ.get("openai_api_key")` returns OPENAI_API_KEY's
        # own value. Such an alias cannot be set distinctly on that platform
        # and is not a misconfiguration; env files stay case-sensitive.
        deprecated_aliases = [
            key
            for key in DEPRECATED_OPENAI_API_KEY_ENV_ALIASES
            if not (os.name == "nt" and key.upper() == CANONICAL_OPENAI_API_KEY_ENV)
            and _configured_env_key_present(key)
        ]
        if deprecated_aliases:
            aliases = ", ".join(deprecated_aliases)
            raise ValueError(
                f"{aliases} is not a valid OpenAI env authority; use "
                f"{CANONICAL_OPENAI_API_KEY_ENV}"
            )

        required_by: list[str] = []
        key_art_provider = (
            str(self.special_offer_key_art_provider or "").strip().lower()
        )
        if key_art_provider == "openai":
            required_by.append("SPECIAL_OFFER_KEY_ART_PROVIDER=openai")
        package_description_provider = (
            str(self.special_offer_package_description_provider or "").strip().lower()
        )
        if package_description_provider == "openai":
            required_by.append("SPECIAL_OFFER_PACKAGE_DESCRIPTION_PROVIDER=openai")
        campaign_generation_provider = str(
            self.teacher_offer_campaign_generation_provider or ""
        ).strip().lower()
        if campaign_generation_provider == "openai":
            required_by.append("TEACHER_OFFER_CAMPAIGN_GENERATION_PROVIDER=openai")
        assessment_generation_provider = str(
            self.assessment_question_generation_provider or ""
        ).strip().lower()
        if assessment_generation_provider == "openai":
            required_by.append("ASSESSMENT_QUESTION_GENERATION_PROVIDER=openai")

        if not required_by:
            return self

        if not _configured_env_key_present(CANONICAL_OPENAI_API_KEY_ENV):
            raise ValueError(
                f"{', '.join(required_by)} requires {CANONICAL_OPENAI_API_KEY_ENV}"
            )

        if not str(self.openai_api_key or "").strip():
            raise ValueError(
                f"{', '.join(required_by)} requires {CANONICAL_OPENAI_API_KEY_ENV}"
            )

        return self

    @model_validator(mode="after")
    def _validate_xcode_storekit_testing_trust(self):
        if not self.apple_xcode_storekit_testing_trust_enabled:
            return self

        app_env = _app_env_lower()
        if app_env in _PRODUCTION_ENVS:
            raise ValueError(
                "APPLE_XCODE_STOREKIT_TESTING_TRUST_ENABLED cannot be enabled "
                "in production runtime"
            )

        if not str(
            self.apple_xcode_storekit_testing_root_certificates_pem or ""
        ).strip():
            raise ValueError(
                "APPLE_XCODE_STOREKIT_TESTING_TRUST_ENABLED requires "
                "APPLE_XCODE_STOREKIT_TESTING_ROOT_CERTIFICATES_PEM"
            )

        return self

    @property
    def recording_source_storage_backend_normalized(self) -> str:
        return (self.recording_source_storage_backend or "").strip().lower()

    @property
    def recording_source_uses_object_storage(self) -> bool:
        return self.recording_source_storage_backend_normalized == "s3"

    def _missing_recording_source_s3_settings(self) -> list[str]:
        required = {
            "RECORDING_SOURCE_S3_ENDPOINT_URL": self.recording_source_s3_endpoint_url,
            "RECORDING_SOURCE_S3_REGION": self.recording_source_s3_region,
            "RECORDING_SOURCE_S3_BUCKET": self.recording_source_s3_bucket,
            "RECORDING_SOURCE_S3_ACCESS_KEY_ID": (
                self.recording_source_s3_access_key_id
            ),
            "RECORDING_SOURCE_S3_SECRET_ACCESS_KEY": (
                self.recording_source_s3_secret_access_key
            ),
        }
        return [name for name, value in required.items() if not value.strip()]

    @model_validator(mode="after")
    def _validate_recording_source_storage_backend(self):
        # The selector is validated unconditionally: an unrecognised value is a
        # misconfiguration whether or not a Recording runtime flag is on.  The
        # default ("local") always passes, so no existing environment changes.
        backend = self.recording_source_storage_backend_normalized
        if backend not in _RECORDING_SOURCE_STORAGE_BACKENDS:
            raise ValueError(
                "RECORDING_SOURCE_STORAGE_BACKEND must be one of "
                + ", ".join(sorted(_RECORDING_SOURCE_STORAGE_BACKENDS))
            )
        if not self.recording_source_uses_object_storage:
            return self
        # The bucket is written into `storage_namespace`, which the descriptor
        # substrate constrains to a non-empty, non-URL value.
        bucket = self.recording_source_s3_bucket.strip()
        if bucket and (
            bucket.lower().startswith(("http://", "https://")) or "/" in bucket
        ):
            raise ValueError(
                "RECORDING_SOURCE_S3_BUCKET must be a bare bucket name, not a URL"
            )
        endpoint = self.recording_source_s3_endpoint_url.strip()
        if endpoint and not endpoint.lower().startswith(("http://", "https://")):
            raise ValueError(
                "RECORDING_SOURCE_S3_ENDPOINT_URL must be an absolute http(s) URL"
            )
        return self

    def _missing_ad_creative_s3_settings(self) -> list[str]:
        required = {
            "AD_CREATIVE_S3_ENDPOINT_URL": self.ad_creative_s3_endpoint_url,
            "AD_CREATIVE_S3_REGION": self.ad_creative_s3_region,
            "AD_CREATIVE_S3_BUCKET": self.ad_creative_s3_bucket,
            "AD_CREATIVE_S3_ACCESS_KEY_ID": self.ad_creative_s3_access_key_id,
            "AD_CREATIVE_S3_SECRET_ACCESS_KEY": (
                self.ad_creative_s3_secret_access_key
            ),
        }
        return [name for name, value in required.items() if not value.strip()]

    @property
    def ad_creative_object_storage_configured(self) -> bool:
        # All five or none.  A caller that finds this False must stop rather
        # than reach for a partial configuration — a half-set bucket is the
        # shape that writes an ad video somewhere nobody looks for it again.
        return not self._missing_ad_creative_s3_settings()

    @model_validator(mode="after")
    def _validate_ad_creative_s3_settings(self):
        # Shape is validated whenever a value is present, so a typo is caught
        # at boot rather than at the first upload.  Absence stays legal: no
        # environment is required to carry ad-creative storage yet.
        bucket = self.ad_creative_s3_bucket.strip()
        if bucket and (
            bucket.lower().startswith(("http://", "https://")) or "/" in bucket
        ):
            raise ValueError(
                "AD_CREATIVE_S3_BUCKET must be a bare bucket name, not a URL"
            )
        endpoint = self.ad_creative_s3_endpoint_url.strip()
        if endpoint and not endpoint.lower().startswith(("http://", "https://")):
            raise ValueError(
                "AD_CREATIVE_S3_ENDPOINT_URL must be an absolute http(s) URL"
            )
        missing = self._missing_ad_creative_s3_settings()
        if missing and len(missing) != 5:
            raise ValueError(
                "Ad-creative object storage is partially configured; set all of "
                + ", ".join(sorted(missing))
                + " or none of them"
            )
        return self

    @model_validator(mode="after")
    def _enforce_recording_provider_rollout_boundary(self):
        if not self.recording_provider_runtime_enabled:
            return self
        if (
            _app_env_lower() in _PRODUCTION_ENVS
            or _is_cloud_runtime()
            or self.mcp_production_mode
        ) and not self.recording_production_rollout_approved:
            raise ValueError(
                "RUN_RECORDING_PROVIDER_RUNTIME is not authorized in production, "
                "cloud, or MCP production mode without "
                "RECORDING_PRODUCTION_ROLLOUT_APPROVED"
            )
        if self.recording_source_uses_object_storage:
            # The provider runtime is what asks egress to upload; without these
            # the request would name no destination at all.
            missing = self._missing_recording_source_s3_settings()
            if missing:
                raise ValueError(
                    "RUN_RECORDING_PROVIDER_RUNTIME with "
                    "RECORDING_SOURCE_STORAGE_BACKEND=s3 requires "
                    + ", ".join(missing)
                )
        return self

    @model_validator(mode="after")
    def _enforce_provider_room_reconciliation_worker_boundary(self):
        if (
            self.provider_room_reconciliation_retry_base_seconds
            > self.provider_room_reconciliation_retry_max_seconds
        ):
            raise ValueError(
                "PROVIDER_ROOM_RECONCILIATION_RETRY_BASE_SECONDS must not exceed "
                "PROVIDER_ROOM_RECONCILIATION_RETRY_MAX_SECONDS"
            )
        if not self.provider_room_reconciliation_worker_enabled:
            return self
        if (
            _app_env_lower() in _PRODUCTION_ENVS
            or _is_cloud_runtime()
            or self.mcp_production_mode
        ):
            raise ValueError(
                "RUN_PROVIDER_ROOM_RECONCILIATION_WORKER is not authorized in "
                "production, cloud, or MCP production mode"
            )
        return self

    @model_validator(mode="after")
    def _enforce_recording_artifact_rollout_boundary(self):
        if not self.recording_artifact_worker_enabled:
            return self
        if (
            _app_env_lower() in _PRODUCTION_ENVS
            or _is_cloud_runtime()
            or self.mcp_production_mode
        ) and not self.recording_production_rollout_approved:
            raise ValueError(
                "RUN_RECORDING_ARTIFACT_RUNTIME is not authorized in production, "
                "cloud, or MCP production mode without "
                "RECORDING_PRODUCTION_ROLLOUT_APPROVED"
            )
        if not self.recording_artifact_expected_tool_version.strip():
            raise ValueError(
                "RUN_RECORDING_ARTIFACT_RUNTIME requires "
                "RECORDING_ARTIFACT_EXPECTED_TOOL_VERSION"
            )
        configuration_hash = (
            self.recording_artifact_expected_tool_configuration_sha256
            .strip()
            .lower()
        )
        if len(configuration_hash) != 64 or any(
            character not in "0123456789abcdef"
            for character in configuration_hash
        ):
            raise ValueError(
                "RUN_RECORDING_ARTIFACT_RUNTIME requires a valid "
                "RECORDING_ARTIFACT_EXPECTED_TOOL_CONFIGURATION_SHA256"
            )
        if not self.recording_artifact_ffmpeg_binary.strip() or not (
            self.recording_artifact_ffprobe_binary.strip()
        ):
            raise ValueError(
                "RUN_RECORDING_ARTIFACT_RUNTIME requires pinned ffmpeg and "
                "ffprobe binaries"
            )
        if self.recording_source_uses_object_storage:
            missing_s3 = self._missing_recording_source_s3_settings()
            if missing_s3:
                raise ValueError(
                    "RUN_RECORDING_ARTIFACT_RUNTIME with "
                    "RECORDING_SOURCE_STORAGE_BACKEND=s3 requires "
                    + ", ".join(missing_s3)
                )
        elif not self.recording_artifact_source_root.strip():
            raise ValueError(
                "RUN_RECORDING_ARTIFACT_RUNTIME requires "
                "RECORDING_ARTIFACT_SOURCE_ROOT"
            )
        if min(
            self.recording_artifact_worker_interval_seconds,
            self.recording_artifact_worker_batch_size,
            self.recording_artifact_handoff_max_attempts,
            self.recording_artifact_validation_max_attempts,
            self.recording_artifact_validation_retry_seconds,
            self.recording_artifact_transient_retry_seconds,
            self.recording_artifact_validation_timeout_seconds,
        ) < 1:
            raise ValueError(
                "RUN_RECORDING_ARTIFACT_RUNTIME requires positive worker, "
                "retry, and validation limits"
            )
        if self.recording_artifact_stale_lock_seconds <= (
            self.recording_artifact_validation_timeout_seconds
        ):
            raise ValueError(
                "RECORDING_ARTIFACT_STALE_LOCK_SECONDS must exceed "
                "RECORDING_ARTIFACT_VALIDATION_TIMEOUT_SECONDS"
            )
        return self

    @model_validator(mode="after")
    def _enforce_recording_media_rollout_boundary(self):
        if not self.recording_media_worker_enabled:
            return self
        if (
            _app_env_lower() in _PRODUCTION_ENVS
            or _is_cloud_runtime()
            or self.mcp_production_mode
        ) and not self.recording_production_rollout_approved:
            raise ValueError(
                "RUN_RECORDING_MEDIA_RUNTIME is not authorized in production, "
                "cloud, or MCP production mode without "
                "RECORDING_PRODUCTION_ROLLOUT_APPROVED"
            )
        # Layer 2 lives in object storage, so it no longer needs a local storage
        # root.  The work root stays required: ffmpeg writes there, and no
        # object store can host a transcode workspace.
        #
        # Layer 2's BUCKET is deliberately NOT required here.  This validator
        # runs in every process, so a requirement placed in it stops the web
        # process too — and the web process never touches Layer 2.  Lighting
        # RUN_RECORDING_MEDIA_RUNTIME before the bucket exists must fail the
        # media worker, not the whole application.  That refusal lives where
        # the worker builds its client: `RecordingSourceS3Settings.__post_init__`
        # raises `artifact_source_object_storage_not_configured` on any blank
        # field, reached from `_media_object_storage_settings()`.
        required_roots = {
            "RECORDING_MEDIA_SOURCE_ROOT": self.recording_media_source_root,
            "RECORDING_MEDIA_WORK_ROOT": self.recording_media_work_root,
        }
        if self.recording_source_uses_object_storage:
            # Layer 1 moves to object storage too, so its local source root
            # stops being meaningful.
            required_roots.pop("RECORDING_MEDIA_SOURCE_ROOT", None)
            missing_s3 = self._missing_recording_source_s3_settings()
            if missing_s3:
                raise ValueError(
                    "RUN_RECORDING_MEDIA_RUNTIME with "
                    "RECORDING_SOURCE_STORAGE_BACKEND=s3 requires "
                    + ", ".join(missing_s3)
                )
        missing_roots = [
            name for name, value in required_roots.items() if not value.strip()
        ]
        if missing_roots:
            raise ValueError(
                "RUN_RECORDING_MEDIA_RUNTIME requires " + ", ".join(missing_roots)
            )
        if not self.recording_media_expected_tool_version.strip():
            raise ValueError(
                "RUN_RECORDING_MEDIA_RUNTIME requires "
                "RECORDING_MEDIA_EXPECTED_TOOL_VERSION"
            )
        configuration_hash = (
            self.recording_media_expected_tool_configuration_sha256.strip().lower()
        )
        if len(configuration_hash) != 64 or any(
            character not in "0123456789abcdef"
            for character in configuration_hash
        ):
            raise ValueError(
                "RUN_RECORDING_MEDIA_RUNTIME requires a valid "
                "RECORDING_MEDIA_EXPECTED_TOOL_CONFIGURATION_SHA256"
            )
        if not self.recording_media_ffmpeg_binary.strip() or not (
            self.recording_media_ffprobe_binary.strip()
        ):
            raise ValueError(
                "RUN_RECORDING_MEDIA_RUNTIME requires pinned ffmpeg and "
                "ffprobe binaries"
            )
        if min(
            self.recording_media_worker_interval_seconds,
            self.recording_media_worker_batch_size,
            self.recording_media_max_attempts,
            self.recording_media_retry_seconds,
            self.recording_media_transient_retry_seconds,
            self.recording_media_processing_timeout_seconds,
            self.recording_media_hls_segment_seconds,
        ) < 1:
            raise ValueError(
                "RUN_RECORDING_MEDIA_RUNTIME requires positive worker, retry, "
                "processing, and HLS limits"
            )
        if self.recording_media_stale_lock_seconds <= (
            self.recording_media_processing_timeout_seconds
        ):
            raise ValueError(
                "RECORDING_MEDIA_STALE_LOCK_SECONDS must exceed "
                "RECORDING_MEDIA_PROCESSING_TIMEOUT_SECONDS"
            )
        return self

    @model_validator(mode="after")
    def _populate_database_url(self):
        is_cloud_runtime = _is_cloud_runtime()

        if is_cloud_runtime:
            if self.database_url is None:
                raise ValueError("Cloud runtime requires DATABASE_URL")
        elif self.mcp_production_mode:
            if self.mcp_production_database_url is None:
                raise ValueError(
                    "MCP_MODE=production requires "
                    "MCP_PRODUCTION_DATABASE_URL or MCP_PRODUCTION_SUPABASE_DB_URL"
                )
            self.database_url = self.mcp_production_database_url
        else:
            explicit_database_url = _normalize_db_component(
                os.environ.get("DATABASE_URL")
            )
            if explicit_database_url:
                explicit_host = (
                    (urlparse(explicit_database_url).hostname or "").strip().lower()
                )
                if explicit_host not in _LOCAL_DB_HOSTS:
                    target = _db_target(explicit_database_url)
                    raise ValueError(
                        "Refusing to start local runtime with non-local database target "
                        f"(target={target}). Point DATABASE_URL to the local "
                        "Postgres clone or use MCP_MODE=production with an explicit "
                        "production database URL."
                    )
                self.database_url = _ANY_URL_ADAPTER.validate_python(
                    explicit_database_url
                )
            else:
                db_fields: dict[str, str | int | None] = {
                    "DATABASE_HOST": _normalize_db_component(self.database_host),
                    "DATABASE_PORT": self.database_port,
                    "DATABASE_NAME": _normalize_db_component(self.database_name),
                    "DATABASE_USER": _normalize_db_component(self.database_user),
                    "DATABASE_PASSWORD": _normalize_db_component(
                        self.database_password
                    ),
                }
                missing = [
                    key for key, value in db_fields.items() if value in (None, "")
                ]
                if missing:
                    raise ValueError(
                        "Local database configuration requires explicit "
                        + ", ".join(missing)
                    )
                derived_url = _build_database_url(
                    host=str(db_fields["DATABASE_HOST"]),
                    port=int(str(db_fields["DATABASE_PORT"])),
                    name=str(db_fields["DATABASE_NAME"]),
                    user=str(db_fields["DATABASE_USER"]),
                    password=str(db_fields["DATABASE_PASSWORD"]),
                )
                self.database_url = _ANY_URL_ADAPTER.validate_python(derived_url)

        db_url = self.database_url.unicode_string()
        parsed = urlparse(db_url)
        hostname = (parsed.hostname or "").strip().lower()

        if is_cloud_runtime and self.enable_test_session_headers:
            raise ValueError(
                "Refusing to start cloud runtime with test session headers enabled"
            )

        if is_cloud_runtime and hostname in _LOCAL_DB_HOSTS:
            target = _db_target(db_url)
            raise ValueError(
                "Refusing to start cloud runtime with local database target "
                f"(target={target}). Set DATABASE_URL to the production database."
            )

        if _is_supabase_transaction_pooler(db_url):
            target = _db_target(db_url)
            raise ValueError(
                "Refusing to start with Supabase transaction pooler target "
                f"(target={target}). Aveli requires session-compatible database "
                "semantics; use the Supabase session pooler on port 5432 or direct DB."
            )

        if (
            hostname
            and hostname not in _LOCAL_DB_HOSTS
            and _looks_like_supabase_host(hostname)
        ):
            allow_remote = (
                _truthy_env("AVELI_ALLOW_REMOTE_DB")
                or self.mcp_production_mode
                or is_cloud_runtime
            )
            app_env = _app_env_lower()
            is_prod_env = app_env in _PRODUCTION_ENVS
            if not allow_remote and not (is_prod_env and _is_cloud_runtime()):
                target = _db_target(db_url)
                raise ValueError(
                    "Refusing to start with remote Supabase database outside of production runtime "
                    f"(APP_ENV={app_env or 'unset'}, target={target}). "
                    "Point DATABASE_HOST/DATABASE_PORT/DATABASE_NAME/DATABASE_USER/"
                    "DATABASE_PASSWORD to your local Postgres clone, or set "
                    "AVELI_ALLOW_REMOTE_DB=1 to override."
                )

        return self

    @model_validator(mode="after")
    def _include_frontend_cors_origin(self):
        frontend_origin = _normalize_cors_origin(self.frontend_base_url)
        if not frontend_origin:
            return self

        if frontend_origin in self.cors_allow_origins:
            return self

        pattern = self.cors_allow_origin_regex
        if pattern and re.fullmatch(pattern, frontend_origin):
            return self

        self.cors_allow_origins = [*self.cors_allow_origins, frontend_origin]
        return self

    @field_validator("cors_allow_origins", mode="before")
    @classmethod
    def _split_origins(cls, value):
        return _parse_cors_origins(value)

    @field_validator("cors_allow_origin_regex", mode="before")
    @classmethod
    def _normalize_origin_regex(cls, value: Any) -> str | None:
        if value is None:
            return None
        raw = str(value).strip().strip('"').strip("'")
        if not raw:
            return None
        if raw in _OPEN_CORS_ORIGIN_REGEXES:
            raise ValueError("Open CORS origin regex is not allowed")
        return raw

    @field_validator("public_backend_base_url", mode="before")
    @classmethod
    def _normalize_public_backend_base_url(cls, value: Any) -> str | None:
        return _normalize_http_base_url(value, field_name="PUBLIC_BACKEND_BASE_URL")


class _SettingsEnvironmentFactory(Protocol):
    def __call__(self, *, _env_file: tuple[str, ...] | None) -> Settings: ...


# BaseSettings owns this constructor argument. The dataclass signature lists only model fields.
settings = cast(_SettingsEnvironmentFactory, Settings)(
    _env_file=_settings_env_files_for_profile()
)
