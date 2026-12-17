#!/usr/bin/env python3
"""Read-only verifier for the Phase 1 local Aveli authority substrate."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[2]

DEFAULT_BACKEND_LOCAL = ROOT / "env/local/backend.env.example"
DEFAULT_FLUTTER_IOS = ROOT / "env/local/flutter.ios.env.example"
DEFAULT_FLUTTER_WEB = ROOT / "env/local/flutter.web.env.example"
DEFAULT_BACKEND_TEST = ROOT / "env/test/backend.pytest.env.example"

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
LOCAL_API_SUFFIX = ".aveli.local"
SUPABASE_DB_HOST_MARKERS = (
    ".supabase.co",
    ".supabase.com",
    ".pooler.supabase.com",
    "supabase",
)
REMOTE_DB_OVERRIDE_KEYS = {
    "ALLOW_HOSTED_BASELINE_REPLAY",
    "AVELI_ALLOW_REMOTE_DB",
}
PRODUCTION_DB_KEYS = {
    "MCP_PRODUCTION_DATABASE_URL",
    "MCP_PRODUCTION_SUPABASE_DB_URL",
}
FRONTEND_FORBIDDEN_KEYS = {
    "SUPABASE_SECRET_API_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_DB_URL",
    "DATABASE_URL",
    "DATABASE_HOST",
    "DATABASE_PORT",
    "DATABASE_NAME",
    "DATABASE_USER",
    "DATABASE_PASSWORD",
    "SUPABASE_DB_PASSWORD",
    "SUPABASE_PAT",
    "SUPABASE_ACCESS_TOKEN",
    "SUPABASE_JWT_SECRET",
    "SUPABASE_JWT_SECRET_LEGACY",
    "JWT_SECRET",
    "AUTH_ACCESS_TOKEN_SECRET",
    "MEDIA_SIGNING_SECRET",
    "STRIPE_SECRET_KEY",
    "STRIPE_WEBHOOK_SECRET",
    "STRIPE_BILLING_WEBHOOK_SECRET",
    "STRIPE_TEST_SECRET_KEY",
    "STRIPE_TEST_WEBHOOK_SECRET",
    "STRIPE_TEST_WEBHOOK_BILLING_SECRET",
}
FRONTEND_FORBIDDEN_KEY_FRAGMENTS = (
    "SERVICE_ROLE",
    "SECRET",
    "PASSWORD",
    "ACCESS_TOKEN",
    "DB_URL",
    "DATABASE_URL",
)
API_URL_KEYS = {
    "API_BASE_URL",
    "QA_API_BASE_URL",
    "QA_BASE_URL",
    "NEXT_PUBLIC_API_BASE_URL",
    "AVELI_BETA_API_BASE_URL",
    "BETA_API_BASE_URL",
    "AVELI_READ_ONLY_API_BASE_URL",
}
DB_URL_KEYS = {
    "DATABASE_URL",
    "SUPABASE_DB_URL",
    "MCP_PRODUCTION_DATABASE_URL",
    "MCP_PRODUCTION_SUPABASE_DB_URL",
}
CANONICAL_OPENAI_API_KEY = "OPENAI_API_KEY"
DEPRECATED_OPENAI_API_KEY_ALIASES = {"openai_api_key"}


@dataclass(frozen=True)
class EnvFile:
    path: Path
    kind: str


@dataclass(frozen=True)
class Finding:
    path: Path
    key: str
    message: str


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def is_truthy(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def is_loopback_host(host: str) -> bool:
    return host.strip().lower() in LOOPBACK_HOSTS


def is_local_api_url(value: str) -> bool:
    parsed = urlparse(value)
    host = (parsed.hostname or "").strip().lower()
    if parsed.scheme not in {"http", "https"} or not host:
        return False
    return is_loopback_host(host) or host.endswith(LOCAL_API_SUFFIX)


def is_remote_supabase_db_url(value: str) -> bool:
    parsed = urlparse(value)
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    return any(marker in host for marker in SUPABASE_DB_HOST_MARKERS)


def db_name_from_url(value: str) -> str:
    parsed = urlparse(value)
    return (parsed.path or "").lstrip("/").split("/", 1)[0]


def add(failures: list[Finding], env_file: EnvFile, key: str, message: str) -> None:
    failures.append(Finding(path=env_file.path, key=key, message=message))


def verify_env_file(env_file: EnvFile, values: dict[str, str]) -> list[Finding]:
    failures: list[Finding] = []

    for key, value in values.items():
        if key in PRODUCTION_DB_KEYS:
            add(failures, env_file, key, "production DB authority is forbidden in local/test env files")

        if key in REMOTE_DB_OVERRIDE_KEYS and is_truthy(value):
            add(failures, env_file, key, "remote DB override is forbidden in local/test env files")

        if key.startswith("STRIPE_LIVE_"):
            add(failures, env_file, key, "Stripe live key variables are forbidden in local/test env files")

        if value.startswith("sk_live_"):
            add(failures, env_file, key, "Stripe live secret keys are forbidden")

        if value.startswith("pk_live_"):
            add(failures, env_file, key, "Stripe live publishable keys are forbidden")

        if key in DB_URL_KEYS and value:
            parsed = urlparse(value)
            host = (parsed.hostname or "").strip().lower()
            if is_remote_supabase_db_url(value):
                add(failures, env_file, key, "Supabase hosted/pooler DB URL is forbidden")
            if key == "DATABASE_URL" and not is_loopback_host(host):
                add(failures, env_file, key, "backend/test DATABASE_URL must use loopback")

        if key == "DATABASE_HOST" and value and not is_loopback_host(value):
            add(failures, env_file, key, "DATABASE_HOST must be loopback for Phase 1 local authority")

        if key in API_URL_KEYS and value and not is_local_api_url(value):
            add(failures, env_file, key, "local API URL must be loopback or *.aveli.local")

        if key in DEPRECATED_OPENAI_API_KEY_ALIASES and value:
            add(
                failures,
                env_file,
                key,
                f"OpenAI API key authority must use {CANONICAL_OPENAI_API_KEY}",
            )

    if env_file.kind == "frontend":
        for key in values:
            if key in FRONTEND_FORBIDDEN_KEYS:
                add(failures, env_file, key, "frontend env must not contain backend-only or secret keys")
                continue
            if any(fragment in key for fragment in FRONTEND_FORBIDDEN_KEY_FRAGMENTS):
                if key not in {"SUPABASE_URL", "SUPABASE_PUBLISHABLE_API_KEY"}:
                    add(failures, env_file, key, "frontend env key name is privileged/secret-shaped")

    if env_file.kind in {"backend", "test"}:
        provider = values.get("SPECIAL_OFFER_KEY_ART_PROVIDER", "").strip().lower()
        if provider == "openai" and not values.get(
            CANONICAL_OPENAI_API_KEY, ""
        ).strip():
            add(
                failures,
                env_file,
                CANONICAL_OPENAI_API_KEY,
                "SPECIAL_OFFER_KEY_ART_PROVIDER=openai requires OPENAI_API_KEY",
            )

    return failures


def default_env_files() -> tuple[EnvFile, ...]:
    return (
        EnvFile(DEFAULT_BACKEND_LOCAL, "backend"),
        EnvFile(DEFAULT_FLUTTER_IOS, "frontend"),
        EnvFile(DEFAULT_FLUTTER_WEB, "frontend"),
        EnvFile(DEFAULT_BACKEND_TEST, "test"),
    )


def parse_env_arg(raw: str) -> EnvFile:
    if ":" in raw:
        kind, path = raw.split(":", 1)
    else:
        kind, path = "backend", raw
    kind = kind.strip().lower()
    if kind not in {"backend", "frontend", "test"}:
        raise argparse.ArgumentTypeError(
            f"invalid env kind {kind!r}; expected backend, frontend, or test"
        )
    return EnvFile((ROOT / path).resolve() if not Path(path).is_absolute() else Path(path), kind)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify local/test Aveli env files are local-authority safe.",
    )
    parser.add_argument(
        "env_files",
        nargs="*",
        type=parse_env_arg,
        help="Optional env files as kind:path. Kinds: backend, frontend, test.",
    )
    args = parser.parse_args(argv)

    env_files = tuple(args.env_files) if args.env_files else default_env_files()
    failures: list[Finding] = []
    parsed_files: list[tuple[EnvFile, dict[str, str]]] = []

    for env_file in env_files:
        if not env_file.path.is_file():
            add(failures, env_file, "(file)", "env file is missing")
            continue
        values = parse_env_file(env_file.path)
        parsed_files.append((env_file, values))
        failures.extend(verify_env_file(env_file, values))

    runtime_db_names = {
        db_name_from_url(values["DATABASE_URL"])
        for env_file, values in parsed_files
        if env_file.kind == "backend" and values.get("DATABASE_URL")
    }
    test_db_names = {
        db_name_from_url(values["DATABASE_URL"])
        for env_file, values in parsed_files
        if env_file.kind == "test" and values.get("DATABASE_URL")
    }
    overlap = sorted(name for name in runtime_db_names & test_db_names if name)
    if overlap:
        for env_file, values in parsed_files:
            if env_file.kind == "test" and db_name_from_url(values.get("DATABASE_URL", "")) in overlap:
                add(
                    failures,
                    env_file,
                    "DATABASE_URL",
                    "test DB name must differ from runtime DB name",
                )

    if failures:
        print("FAIL: local authority verification failed")
        for failure in failures:
            rel = failure.path.relative_to(ROOT) if failure.path.is_relative_to(ROOT) else failure.path
            print(f"- {rel}: {failure.key}: {failure.message}")
        return 1

    print("PASS: local authority verification passed")
    for env_file, _ in parsed_files:
        rel = env_file.path.relative_to(ROOT) if env_file.path.is_relative_to(ROOT) else env_file.path
        print(f"- checked {env_file.kind}: {rel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
