
from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
import re

from fastapi.routing import APIRoute
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
STUDIO_REPOSITORY = (
    REPO_ROOT / "frontend/lib/features/studio/data/studio_repository.dart"
)
PREVIEW_PATH = "/api/teachers/special-offers/education-preview"


@pytest.fixture(autouse=True)
def _local_supabase_registration_stub() -> Iterable[None]:
    # Route inventory only; no auth provider flow is exercised.
    yield None


def _dart_preview_path() -> str:
    source = STUDIO_REPOSITORY.read_text(encoding="utf-8")
    method = source[source.index("previewEducationOffer(") :]
    match = re.search(r"\.post<Object\?>\(\s*'([^']+)'", method)
    assert match, "previewEducationOffer must post to a single-quoted literal path"
    return match.group(1)


def _mounted_post_paths() -> set[str]:
    from app.main import app

    return {
        route.path
        for route in app.routes
        if isinstance(route, APIRoute) and "POST" in (route.methods or set())
    }


def test_studio_preview_posts_to_the_canonical_api_path() -> None:
    assert _dart_preview_path() == PREVIEW_PATH


def test_backend_mounts_the_path_the_studio_calls() -> None:
    mounted = _mounted_post_paths()
    assert _dart_preview_path() in mounted
    # The pre-fix spelling must not quietly come back as a second alias.
    assert "/teachers/special-offers/education-preview" not in mounted
