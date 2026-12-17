from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath
from uuid import uuid4

ALLOWED_UPLOAD_PATH_PREFIXES = (
    "media/source/",
    "media/derived/",
    "courses/",
    "lessons/",
    "home-player/",
)
CANONICAL_MEDIA_ASSET_SOURCE_FAMILY = "media/{media_asset_id}/source"
CANONICAL_MEDIA_ASSET_HLS_PLAYLIST = (
    "media/{media_asset_id}/playback/hls/index.m3u8"
)
CANONICAL_MEDIA_ASSET_HLS_SEGMENT_PREFIX = (
    "media/{media_asset_id}/playback/hls/"
)
CANONICAL_MEDIA_ASSET_HLS_SEGMENT_PATTERN = "segment_*.ts"
PROTECTED_STORAGE_OBJECT_NAMES = frozenset(
    {
        "logga.png",
        "logga_small.png",
        "aveli_square_transparent_2048.png",
    }
)
PROTECTED_STORAGE_PATH_PREFIXES = ("home-player/",)
LOCAL_STORAGE_NAMESPACE_ENV = "AVELI_LOCAL_STORAGE_WRITE_NAMESPACE"
LOCAL_STORAGE_DEVELOPER_ID_ENV = "AVELI_LOCAL_STORAGE_DEVELOPER_ID"
LOCAL_STORAGE_DEFAULT_RUNTIME_ID = "local-runtime"
LOCAL_STORAGE_ALLOWED_NAMESPACE_ROOTS = ("dev/", "local-shadow/")
_SAFE_NAMESPACE_COMPONENT_RE = re.compile(r"[^a-z0-9._-]+")


def normalize_media_filename(
    filename: str,
    *,
    fallback: str | None = "media",
) -> str | None:
    candidate = str(filename or "").strip().replace("\\", "/")
    safe_name = PurePosixPath(candidate).name.strip()
    if safe_name:
        return safe_name
    return fallback


def media_filename_suffix(filename: str) -> str:
    normalized = normalize_media_filename(filename, fallback=None) or ""
    return Path(normalized).suffix.lower()


def normalize_object_path(path: str) -> str:
    normalized = str(path or "").strip().replace("\\", "/").lstrip("/")
    if not normalized:
        raise ValueError("storage_path cannot be empty")
    return normalized


def _safe_namespace_component(value: str, *, fallback: str) -> str:
    normalized = str(value or "").strip().lower()
    normalized = _SAFE_NAMESPACE_COMPONENT_RE.sub("-", normalized)
    normalized = normalized.strip(".-_")
    return normalized or fallback


def local_storage_namespace_enabled(env: dict[str, str] | None = None) -> bool:
    source = env if env is not None else os.environ
    app_env = str(source.get("APP_ENV") or "").strip().lower()
    mcp_mode = str(source.get("MCP_MODE") or "").strip().lower()
    return app_env == "local" and mcp_mode == "local"


def local_storage_write_namespace(env: dict[str, str] | None = None) -> str:
    source = env if env is not None else os.environ
    explicit = str(source.get(LOCAL_STORAGE_NAMESPACE_ENV) or "").strip().strip("/")
    if explicit:
        parts = [
            _safe_namespace_component(part, fallback="")
            for part in explicit.replace("\\", "/").split("/")
        ]
        normalized = "/".join(part for part in parts if part)
        if normalized:
            if not normalized.startswith(LOCAL_STORAGE_ALLOWED_NAMESPACE_ROOTS):
                raise ValueError(
                    "local storage namespace must start with dev/ or local-shadow/"
                )
            return normalized

    developer_id = _safe_namespace_component(
        str(
            source.get(LOCAL_STORAGE_DEVELOPER_ID_ENV)
            or source.get("USER")
            or source.get("USERNAME")
            or ""
        ),
        fallback="unknown-developer",
    )
    return f"dev/{developer_id}/{LOCAL_STORAGE_DEFAULT_RUNTIME_ID}"


def local_storage_write_prefix(env: dict[str, str] | None = None) -> str:
    return f"{local_storage_write_namespace(env)}/"


def is_local_storage_write_path(
    path: str,
    env: dict[str, str] | None = None,
) -> bool:
    try:
        normalized = normalize_object_path(path)
    except ValueError:
        return False
    if not local_storage_namespace_enabled(env):
        return False
    prefix = local_storage_write_prefix(env)
    return normalized == prefix.rstrip("/") or normalized.startswith(prefix)


def strip_local_storage_write_namespace(
    path: str,
    env: dict[str, str] | None = None,
) -> str:
    normalized = normalize_object_path(path)
    if not local_storage_namespace_enabled(env):
        return normalized
    prefix = local_storage_write_prefix(env)
    if normalized.startswith(prefix):
        return normalized[len(prefix) :]
    return normalized


def localize_new_upload_object_path(
    path: str,
    env: dict[str, str] | None = None,
) -> str:
    normalized = normalize_object_path(path)
    if not local_storage_namespace_enabled(env):
        return normalized
    if is_local_storage_write_path(normalized, env):
        return normalized
    return f"{local_storage_write_prefix(env)}{normalized}"


def require_local_storage_write_path(
    path: str,
    *,
    operation: str = "write",
    env: dict[str, str] | None = None,
) -> str:
    normalized = normalize_object_path(path)
    if not local_storage_namespace_enabled(env):
        return normalized
    if not is_local_storage_write_path(normalized, env):
        raise ValueError(
            "local runtime storage "
            f"{operation} must target {local_storage_write_prefix(env)}"
        )
    return normalized


def build_media_asset_source_object_path(media_asset_id: str) -> str:
    normalized_media_asset_id = str(media_asset_id or "").strip()
    if not normalized_media_asset_id:
        raise ValueError("media_asset_id cannot be empty")
    return (Path("media") / normalized_media_asset_id / "source").as_posix()


def build_media_asset_playback_object_path(media_asset_id: str, *, ext: str) -> str:
    normalized_media_asset_id = str(media_asset_id or "").strip()
    normalized_ext = str(ext or "").strip().lstrip(".")
    if not normalized_media_asset_id:
        raise ValueError("media_asset_id cannot be empty")
    if not normalized_ext:
        raise ValueError("playback extension cannot be empty")
    return (
        Path("media") / normalized_media_asset_id / f"playback.{normalized_ext}"
    ).as_posix()


def build_media_asset_hls_playlist_object_path(media_asset_id: str) -> str:
    normalized_media_asset_id = str(media_asset_id or "").strip()
    if not normalized_media_asset_id:
        raise ValueError("media_asset_id cannot be empty")
    return (
        Path("media")
        / normalized_media_asset_id
        / "playback"
        / "hls"
        / "index.m3u8"
    ).as_posix()


def build_media_asset_hls_segment_prefix(media_asset_id: str) -> str:
    normalized_media_asset_id = str(media_asset_id or "").strip()
    if not normalized_media_asset_id:
        raise ValueError("media_asset_id cannot be empty")
    return (
        (Path("media") / normalized_media_asset_id / "playback" / "hls").as_posix()
        + "/"
    )


def build_media_asset_hls_segment_object_path(
    media_asset_id: str,
    segment_filename: str,
) -> str:
    normalized_media_asset_id = str(media_asset_id or "").strip()
    safe_segment_filename = normalize_media_filename(segment_filename, fallback=None)
    if not normalized_media_asset_id:
        raise ValueError("media_asset_id cannot be empty")
    if safe_segment_filename != str(segment_filename or "").strip().replace("\\", "/"):
        raise ValueError("HLS segment must be a direct filename")
    if not _is_hls_segment_filename(safe_segment_filename):
        raise ValueError("HLS segment filename must match segment_*.ts")
    return (
        Path("media")
        / normalized_media_asset_id
        / "playback"
        / "hls"
        / safe_segment_filename
    ).as_posix()


def _is_hls_segment_filename(filename: str | None) -> bool:
    candidate = str(filename or "").strip()
    return (
        candidate.startswith("segment_")
        and candidate.endswith(".ts")
        and len(candidate) > len("segment_.ts")
        and "/" not in candidate
        and "\\" not in candidate
    )


def is_canonical_media_asset_hls_playlist_for_id(
    path: str | None,
    media_asset_id: str | None,
) -> bool:
    normalized_media_asset_id = str(media_asset_id or "").strip()
    if not normalized_media_asset_id:
        return False
    try:
        return strip_local_storage_write_namespace(
            str(path or "")
        ) == build_media_asset_hls_playlist_object_path(normalized_media_asset_id)
    except ValueError:
        return False


def is_canonical_media_asset_hls_segment_for_id(
    path: str | None,
    media_asset_id: str | None,
) -> bool:
    normalized_media_asset_id = str(media_asset_id or "").strip()
    if not normalized_media_asset_id:
        return False
    try:
        normalized = strip_local_storage_write_namespace(str(path or ""))
    except ValueError:
        return False
    parts = PurePosixPath(normalized).parts
    return (
        len(parts) == 5
        and parts[0] == "media"
        and parts[1] == normalized_media_asset_id
        and parts[2] == "playback"
        and parts[3] == "hls"
        and _is_hls_segment_filename(parts[4])
    )


def validate_media_asset_hls_segment_membership(
    *,
    media_asset_id: str,
    segment_path: str,
) -> str:
    normalized_media_asset_id = str(media_asset_id or "").strip()
    if not normalized_media_asset_id:
        raise ValueError("media_asset_id cannot be empty")
    normalized_segment_path = normalize_object_path(segment_path)
    logical_segment_path = strip_local_storage_write_namespace(normalized_segment_path)
    if not is_canonical_media_asset_hls_segment_for_id(
        logical_segment_path,
        normalized_media_asset_id,
    ):
        raise ValueError("HLS segment is not a canonical member for media_asset_id")
    return normalized_segment_path


def is_canonical_media_asset_source_object_path(path: str) -> bool:
    try:
        normalized = strip_local_storage_write_namespace(path)
    except ValueError:
        return False
    parts = PurePosixPath(normalized).parts
    return len(parts) == 3 and parts[0] == "media" and bool(parts[1].strip()) and parts[2] == "source"


def is_canonical_media_asset_source_for_id(
    path: str | None,
    media_asset_id: str | None,
) -> bool:
    normalized_media_asset_id = str(media_asset_id or "").strip()
    if not normalized_media_asset_id:
        return False
    try:
        return strip_local_storage_write_namespace(
            str(path or "")
        ) == build_media_asset_source_object_path(
            normalized_media_asset_id
        )
    except ValueError:
        return False


def is_allowed_upload_object_path(path: str) -> bool:
    try:
        normalized = strip_local_storage_write_namespace(path)
    except ValueError:
        return False
    if is_canonical_media_asset_source_object_path(normalized):
        return True
    return any(normalized.startswith(prefix) for prefix in ALLOWED_UPLOAD_PATH_PREFIXES)


def is_protected_storage_path(path: str) -> bool:
    try:
        normalized = normalize_object_path(path)
    except ValueError:
        return False
    lower_name = Path(normalized).name.lower()
    if lower_name in PROTECTED_STORAGE_OBJECT_NAMES:
        return True
    return any(
        normalized.startswith(prefix) for prefix in PROTECTED_STORAGE_PATH_PREFIXES
    )


def validate_new_upload_object_path(path: str) -> str:
    normalized = normalize_object_path(path)
    logical_path = strip_local_storage_write_namespace(normalized)
    if not is_allowed_upload_object_path(logical_path):
        raise ValueError(
            "storage_path must start with one of: "
            + ", ".join((CANONICAL_MEDIA_ASSET_SOURCE_FAMILY,) + ALLOWED_UPLOAD_PATH_PREFIXES)
        )
    return localize_new_upload_object_path(normalized)


def build_lesson_audio_source_object_path(
    course_id: str,
    lesson_id: str,
    filename: str,
) -> str:
    safe_name = normalize_media_filename(filename) or "media"
    path = (
        Path("media")
        / "source"
        / "audio"
        / "courses"
        / course_id
        / "lessons"
        / lesson_id
        / safe_name
    )
    return path.as_posix()


def build_home_player_audio_source_object_path(
    user_id: str,
    filename: str,
) -> str:
    safe_name = normalize_media_filename(filename) or "media"
    path = Path("media") / "source" / "audio" / "home-player" / user_id / safe_name
    return path.as_posix()


def build_profile_avatar_source_object_path(
    user_id: str,
    filename: str,
) -> str:
    safe_name = normalize_media_filename(filename) or "media"
    token = uuid4().hex
    path = (
        Path("media")
        / "source"
        / "profile-avatar"
        / str(user_id)
        / f"{token}_{safe_name}"
    )
    return path.as_posix()


def build_lesson_passthrough_object_path(
    *,
    course_id: str,
    lesson_id: str,
    media_kind: str,
    filename: str,
) -> str:
    safe_name = normalize_media_filename(filename) or "media"
    token = uuid4().hex
    normalized_kind = str(media_kind or "").strip().lower()
    if normalized_kind == "image":
        path = Path("lessons") / lesson_id / "images" / f"{token}_{safe_name}"
        return path.as_posix()

    folder = (
        "documents"
        if normalized_kind in {"document", "pdf"}
        else (normalized_kind or "media")
    )
    path = (
        Path("courses")
        / course_id
        / "lessons"
        / lesson_id
        / folder
        / f"{token}_{safe_name}"
    )
    return path.as_posix()


def normalize_storage_path(bucket: str, path: str) -> str:
    normalized_bucket = str(bucket or "").strip().strip("/")
    normalized_path = normalize_object_path(path)
    bucket_prefix = f"{normalized_bucket}/"
    if normalized_bucket and normalized_path.startswith(bucket_prefix):
        raise RuntimeError(
            f"Invalid storage_path contains bucket prefix: {normalized_path}"
        )
    return normalized_path


def storage_path_has_bucket_prefix(bucket: str | None, path: str | None) -> bool:
    normalized_bucket = str(bucket or "").strip().strip("/")
    normalized_path = str(path or "").strip().lstrip("/")
    if not normalized_bucket or not normalized_path:
        return False
    return normalized_path.startswith(f"{normalized_bucket}/")
