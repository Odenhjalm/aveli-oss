
from __future__ import annotations

from typing import Any, Mapping, Sequence


POLICY_VERSION = "special_offer_course_order.v1"


def _text(value: Any) -> str:
    return str(value or "").strip()


def _int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def canonical_course_order(
    ordered_course_ids: Sequence[Any],
    course_rows: Sequence[Mapping[str, Any]],
) -> list[str]:
    """The canonical package order for `ordered_course_ids`.

    `course_rows` carries `id` (or `course_id`), `course_group_id` and
    `group_position` for the courses in the selection; a course missing from
    the rows keeps its place as a family of its own. The result holds exactly
    the ids given, once each, in canonical order.
    """
    facts: dict[str, tuple[str | None, int | None]] = {}
    for row in course_rows:
        course_id = _text(row.get("id") or row.get("course_id"))
        if not course_id:
            continue
        facts[course_id] = (
            _text(row.get("course_group_id")) or None,
            _int_or_none(row.get("group_position")),
        )

    family_keys: list[str] = []
    members: dict[str, list[tuple[int, str, int | None]]] = {}
    seen: set[str] = set()
    for index, raw_course_id in enumerate(ordered_course_ids):
        course_id = _text(raw_course_id)
        if not course_id or course_id in seen:
            continue
        seen.add(course_id)
        course_group_id, group_position = facts.get(course_id, (None, None))
        family_key = course_group_id or f"course:{course_id}"
        if family_key not in members:
            family_keys.append(family_key)
            members[family_key] = []
        members[family_key].append((index, course_id, group_position))

    ordered: list[str] = []
    for family_key in family_keys:
        ordered.extend(
            course_id
            for _, course_id, _ in sorted(
                members[family_key],
                key=lambda member: (
                    member[2] is None,
                    member[2] if member[2] is not None else 0,
                    member[0],
                ),
            )
        )
    return ordered


__all__ = ["POLICY_VERSION", "canonical_course_order"]
