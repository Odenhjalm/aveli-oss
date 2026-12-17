"""Reviewed public lesson copy, separate from protected learning content."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping, NamedTuple
from uuid import UUID


CATALOG_PATH = (
    Path(__file__).resolve().parents[1]
    / "content"
    / "lesson_preview_descriptions.json"
)
CATALOG_VERSION = "lesson_preview_descriptions_v1"
MAX_DESCRIPTION_LENGTH = 2400
logger = logging.getLogger(__name__)


class LessonPreviewSource(NamedTuple):
    lesson_title: str
    source_hash: str


def _read_source(entry: Mapping[str, Any], index: int) -> LessonPreviewSource:
    title, fingerprint = entry["lesson_title"], entry["source_hash"]
    if (
        not isinstance(title, str) or not title.strip()
        or not isinstance(fingerprint, str) or re.fullmatch(r"[0-9a-f]{32}", fingerprint) is None
    ):
        raise ValueError(f"Invalid lesson preview source at index {index}")
    return LessonPreviewSource(title, fingerprint)


@dataclass(frozen=True)
class LessonPreviewDescription:
    source: LessonPreviewSource
    description: str
    previous_source: LessonPreviewSource | None = None


@lru_cache(maxsize=1)
def _load_catalog() -> Mapping[str, LessonPreviewDescription]:
    try:
        raw = CATALOG_PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        logger.warning("Reviewed lesson preview catalog is not installed")
        return MappingProxyType({})
    try:
        payload = json.loads(raw)
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Reviewed lesson preview catalog is not valid JSON") from exc
    if (
        not isinstance(payload, dict)
        or set(payload) != {"schema_version", "entries"}
        or payload["schema_version"] != CATALOG_VERSION
        or not isinstance(payload["entries"], list)
    ):
        raise ValueError("Reviewed lesson preview catalog has an invalid structure")

    catalog: dict[str, LessonPreviewDescription] = {}
    for index, entry in enumerate(payload["entries"]):
        if not isinstance(entry, dict) or set(entry) - {"previous_source"} != {
            "lesson_id", "lesson_title", "source_hash", "description"
        }:
            raise ValueError(f"Invalid lesson preview entry at index {index}")
        try:
            lesson_id = str(UUID(entry["lesson_id"]))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError(f"Invalid lesson preview identity at index {index}") from exc
        previous = None
        if "previous_source" in entry:
            prior = entry["previous_source"]
            if not isinstance(prior, dict) or set(prior) != {"lesson_title", "source_hash"}:
                raise ValueError(f"Invalid previous lesson source at index {index}")
            previous = _read_source(prior, index)
        description = entry["description"]
        if (
            lesson_id in catalog
            or not isinstance(description, str)
            or not (
                description.startswith("I den här lektionen ")
                or description == "Video lektion"
            )
            or len(description) > MAX_DESCRIPTION_LENGTH
        ):
            raise ValueError(f"Invalid lesson preview fields at index {index}")
        catalog[lesson_id] = LessonPreviewDescription(
            source=_read_source(entry, index),
            description=description.strip(),
            previous_source=previous,
        )
    return MappingProxyType(catalog)


def learner_lesson_title(lesson_id: Any, source_title: str) -> str:
    """Use a reviewed spelling only while that lesson still has the source title."""
    if lesson_id and source_title:
        entry = _load_catalog().get(str(lesson_id))
        if entry and entry.previous_source and entry.previous_source.lesson_title == source_title:
            return entry.source.lesson_title
    return source_title


def reviewed_lesson_preview(
    *,
    visibility: str,
    lesson_id: Any,
    lesson_title: Any,
    source_hash: Any,
) -> str | None:
    if visibility not in {"public_named", "member_named"}:
        return None
    if not lesson_id or not isinstance(lesson_title, str) or not source_hash:
        return None
    entry = _load_catalog().get(str(lesson_id))
    if entry and (lesson_title, source_hash) in (entry.source, entry.previous_source):
        return entry.description
    return None
