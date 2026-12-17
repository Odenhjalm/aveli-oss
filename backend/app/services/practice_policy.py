
from __future__ import annotations

from typing import Any, Iterable, Mapping

LEGACY = "legacy_unique_recipients"
PEERS_OR_TEACHER = "three_diploma_peers_or_one_teacher"
TEACHER_SET = "teacher_set_recipients"
KINDS = frozenset({LEGACY, PEERS_OR_TEACHER, TEACHER_SET})
QUALIFIED_BRANCHES = ("diploma_peers", "teacher")
TEACHER_SET_MIN, TEACHER_SET_MAX, TEACHER_SET_DEFAULT = 1, 10, 3

API_KIND = {
    LEGACY: "legacy_recipient_count_v1",
    PEERS_OR_TEACHER: "qualified_recipients_or_teacher_v1",
    TEACHER_SET: "teacher_set_recipient_count_v1",
}


def uses_qualified_branches(policy_kind: str) -> bool:
    """Whether a response must rest on a diploma or teacher qualification to count."""
    return policy_kind in (PEERS_OR_TEACHER, TEACHER_SET)


def summarize(
    rows: Iterable[Mapping[str, Any]],
    *,
    family_teacher_id: Any = None,
    approved: bool = False,
) -> dict:
    """Counts over live or frozen evidence rows (``branch``, ``recipient_subject_id``)."""
    by_branch: dict[str, set[str]] = {
        "legacy": set(),
        "diploma_peers": set(),
        "teacher": set(),
    }
    for row in rows:
        by_branch.setdefault(str(row["branch"]), set()).add(
            str(row["recipient_subject_id"])
        )
    qualified = by_branch["diploma_peers"] | by_branch["teacher"]
    teacher = str(family_teacher_id) if family_teacher_id is not None else None
    return {
        "legacy": len(by_branch["legacy"]),
        "diploma_peers": len(by_branch["diploma_peers"]),
        "teacher": len(by_branch["teacher"]),
        "qualified_recipients": len(qualified),
        "family_teacher": 1
        if teacher is not None and teacher in by_branch["teacher"]
        else 0,
        "teacher_approved": 1 if approved else 0,
    }


def fulfilled(version: Mapping[str, Any], counts: Mapping[str, int]) -> bool:
    kind = str(version["policy_kind"])
    if kind == LEGACY:
        minimum = int(version["minimum_unique_recipients"] or 0)
        return minimum > 0 and counts["legacy"] >= minimum
    if kind == PEERS_OR_TEACHER:
        return counts["diploma_peers"] >= 3 or counts["teacher"] >= 1
    if kind == TEACHER_SET:
        minimum = int(version["minimum_unique_recipients"] or 0)
        return minimum > 0 and (
            counts["qualified_recipients"] >= minimum
            or counts["family_teacher"] >= 1
            or (counts["teacher_approved"] >= 1 and counts["qualified_recipients"] >= 1)
        )
    return False


def frozen_branches(version: Mapping[str, Any], counts: Mapping[str, int]) -> list[str]:
    """The branches whose evidence an issuance freezes (A06/E05); empty when not fulfilled."""
    kind = str(version["policy_kind"])
    if not fulfilled(version, counts):
        return []
    if kind == LEGACY:
        return ["legacy"]
    if kind == PEERS_OR_TEACHER:
        return [
            b
            for b, due in (
                ("diploma_peers", counts["diploma_peers"] >= 3),
                ("teacher", counts["teacher"] >= 1),
            )
            if due
        ]
    return [b for b in QUALIFIED_BRANCHES if counts[b] >= 1]
