import os
import re
from pathlib import Path


PRODUCTION_ENV_VALUES = {"prod", "production", "live"}
CLOUD_RUNTIME_ENV_KEYS = ("FLY_APP_NAME", "K_SERVICE", "AWS_EXECUTION_ENV", "DYNO")
ROOT_DIR = Path(__file__).resolve().parents[2]
LOCAL_BACKEND_ENV_FILE = ROOT_DIR / "backend" / ".env.local"
ENV_SOURCE_AUTHORITY_KEY = "AVELI_ENV_SOURCE_AUTHORITY"
PROCESS_ENV_SOURCE_AUTHORITY = "process"


def parse_env_file(path: Path) -> dict:
    env = {}
    if not path.exists():
        return env

    text = path.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
    if "\r" in text or "\x00" in text:
        raise ValueError("Invalid environment file characters")
    for line in text.split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError("Expected an environment assignment")

        key, value = line.split("=", 1)
        key = key.strip()
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", key):
            raise ValueError("Invalid environment variable name")
        value = value.strip().strip('"').strip("'")
        env[key] = value

    return env


def cloud_runtime_active() -> bool:
    app_env = str(os.getenv("APP_ENV") or "").strip().lower()
    mcp_mode = str(os.getenv("MCP_MODE") or "").strip().lower()
    if app_env == "local" and mcp_mode == "local":
        return False
    return app_env in PRODUCTION_ENV_VALUES or any(os.getenv(key) for key in CLOUD_RUNTIME_ENV_KEYS)


def load_env():
    if os.getenv("AVELI_ENV_LOADED") == "1":
        return

    process_owned = (
        str(os.getenv(ENV_SOURCE_AUTHORITY_KEY) or "").strip().lower()
        == PROCESS_ENV_SOURCE_AUTHORITY
    )

    if cloud_runtime_active() or process_owned:
        env_source = "process environment"
    else:
        if not LOCAL_BACKEND_ENV_FILE.is_file():
            raise RuntimeError(
                f"Local backend environment is missing at {LOCAL_BACKEND_ENV_FILE}"
            )
        env_vars = parse_env_file(LOCAL_BACKEND_ENV_FILE)
        env_source = str(LOCAL_BACKEND_ENV_FILE)

        # Load into process env ONLY if not already set.
        for key, value in env_vars.items():
            if key not in os.environ:
                os.environ[key] = value

    if cloud_runtime_active():
        if not os.getenv("APP_ENV"):
            raise RuntimeError("APP_ENV is missing in runtime environment")
        if not os.getenv("DATABASE_URL"):
            raise RuntimeError("DATABASE_URL is missing in runtime environment")
    else:
        required = {
            "APP_ENV": "local",
        }
        if not process_owned:
            required["MCP_MODE"] = "local"

        for key, expected in required.items():
            actual = os.getenv(key)
            if actual is None:
                raise RuntimeError(f"{key} is missing in environment")
            if actual.lower() != expected:
                raise RuntimeError(f"{key} must be '{expected}', got '{actual}'")

        if os.getenv("DATABASE_URL") is None:
            raise RuntimeError("DATABASE_URL is missing in environment")

    print(f"[AVELI ENV] Loaded from: {env_source}")
    print(f"[AVELI ENV] APP_ENV={os.getenv('APP_ENV')}")
    print(f"[AVELI ENV] MCP_MODE={os.getenv('MCP_MODE')}")

    os.environ["AVELI_ENV_LOADED"] = "1"
