"""Pure source identity parsing shared by assessment allocation and presentation."""

from collections.abc import Mapping
from typing import Any
from uuid import UUID


def canonical_source_lesson_id(source: Any) -> str | None:
    """Resolve a source identity without altering provenance or casting untrusted SQL."""
    value = source.get("lesson_id") if isinstance(source, Mapping) else None
    try:
        return str(UUID(value)) if isinstance(value, str) else None
    except ValueError:
        return None
