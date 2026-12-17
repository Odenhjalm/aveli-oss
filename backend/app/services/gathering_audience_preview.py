
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .. import schemas
from ..repositories import audience_resolutions as audience_repo
from . import audience_resolution_service, gathering_audience_expansion


AUDIENCE_FINGERPRINT_VERSION = 1


class AudiencePreviewError(RuntimeError):
    pass


class AudiencePreviewSelectionError(AudiencePreviewError):
    """The selection cannot be expanded — same failure the save would hit."""


class AudiencePreviewUnresolvableError(AudiencePreviewError):
    """The definition resolves to no audience the resolver can produce."""


# Where the definition came from, so the teacher is told which of the three
# paths she is actually on. `current_classroom` is the silent default: she
# ticked nothing, and the backend falls back to this Classroom alone. She has to
# see that as an outcome, not as an empty field.
AUDIENCE_SOURCE_SELECTION = "teacher_selection"
AUDIENCE_SOURCE_EXPLICIT = "explicit_definition"
AUDIENCE_SOURCE_CURRENT_CLASSROOM = "current_classroom"


@dataclass(frozen=True)
class AudiencePreviewClassroom:
    classroom_id: str
    label: str
    learner_count: int
    purchase_sourced_learner_count: int


@dataclass(frozen=True)
class ResolvedAudience:
    audience_type: str
    criteria: Mapping[str, Any]
    audience_source: str
    classrooms: tuple[AudiencePreviewClassroom, ...]
    learner_subject_ids: tuple[str, ...]
    purchase_sourced_learner_ids: tuple[str, ...]
    audience_fingerprint: str

    @property
    def is_registered_invitation(self) -> bool:
        return (
            self.audience_type == "dynamic_audience"
            and self.criteria.get("dynamic_key") == "all_registered_accounts"
        )

    @property
    def learner_count(self) -> int:
        return len(self.learner_subject_ids)

    @property
    def purchase_sourced_learner_count(self) -> int:
        return len(self.purchase_sourced_learner_ids)


def fingerprint_for_learner_ids(learner_subject_ids: Sequence[str]) -> str:
    """Hash the deduplicated and sorted set of learner IDs.

    Classroom changes that leave the recipient set intact do not require
    the teacher to confirm the same audience again.
    """
    payload = {
        "version": AUDIENCE_FINGERPRINT_VERSION,
        "learner_subject_ids": sorted({str(item) for item in learner_subject_ids}),
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def classroom_default_criteria(classroom_id: str) -> dict[str, Any]:
    return {"classroom_ids": [str(classroom_id)]}


async def definition_for_request(
    *,
    classroom_id: str,
    selection: schemas.StudioGatheringAudienceSelectionRequest | None,
    audience: schemas.StudioGatheringAudienceDefinitionRequest | None,
    teacher_id: str,
    conn: Any,
) -> tuple[schemas.StudioGatheringAudienceDefinitionRequest, str]:
    """Select the audience definition using the same precedence as the save operation."""
    if selection is not None and selection.all_registered_accounts:
        return (
            schemas.StudioGatheringAudienceDefinitionRequest(
                audience_type="dynamic_audience",
                criteria={
                    "dynamic_key": "all_registered_accounts",
                    "classroom_ids": [classroom_id],
                },
            ),
            AUDIENCE_SOURCE_SELECTION,
        )
    if selection is not None and not selection.is_empty:
        try:
            classroom_ids = await gathering_audience_expansion.expand_selection(
                selection,
                teacher_id=teacher_id,
                conn=conn,
            )
        except gathering_audience_expansion.AudienceExpansionError as exc:
            raise AudiencePreviewSelectionError(str(exc)) from exc
        return (
            schemas.StudioGatheringAudienceDefinitionRequest(
                audience_type="specific_classrooms",
                criteria={"classroom_ids": classroom_ids},
            ),
            AUDIENCE_SOURCE_SELECTION,
        )
    if audience is not None:
        return audience, AUDIENCE_SOURCE_EXPLICIT
    return (
        schemas.StudioGatheringAudienceDefinitionRequest(
            audience_type="specific_classrooms",
            criteria=classroom_default_criteria(classroom_id),
        ),
        AUDIENCE_SOURCE_CURRENT_CLASSROOM,
    )


def _classrooms_from_provenance(
    rows: Sequence[Mapping[str, Any]],
    *,
    learner_subject_ids: set[str],
) -> tuple[AudiencePreviewClassroom, ...]:
    ordered: list[str] = []
    labels: dict[str, str] = {}
    learners: dict[str, set[str]] = {}
    purchases: dict[str, set[str]] = {}
    for row in rows:
        learner_subject_id = str(row["learner_subject_id"])
        if learner_subject_id not in learner_subject_ids:
            continue
        classroom_id = str(row["classroom_id"])
        if classroom_id not in labels:
            ordered.append(classroom_id)
            labels[classroom_id] = str(row["classroom_label"])
            learners[classroom_id] = set()
            purchases[classroom_id] = set()
        learners[classroom_id].add(learner_subject_id)
        if bool(row["purchase_sourced"]):
            purchases[classroom_id].add(learner_subject_id)
    return tuple(
        AudiencePreviewClassroom(
            classroom_id=classroom_id,
            label=labels[classroom_id],
            learner_count=len(learners[classroom_id]),
            purchase_sourced_learner_count=len(purchases[classroom_id]),
        )
        for classroom_id in ordered
    )


async def resolve_definition(
    *,
    definition: schemas.StudioGatheringAudienceDefinitionRequest,
    audience_source: str,
    teacher_id: str,
    conn: Any,
) -> ResolvedAudience:
    """Run the CG.3 resolver's own plan for this definition, and hash the result.

    The plan is the resolver's, not a copy of it: whatever the resolution would
    produce for this definition is what the teacher is shown.
    """
    plan = await audience_resolution_service.plan_for_definition(
        audience_type=definition.audience_type,
        criteria=definition.criteria,
        teacher_id=teacher_id,
        conn=conn,
    )
    if plan.status != "current":
        raise AudiencePreviewUnresolvableError(
            plan.failure_code or "audience_resolution_unavailable"
        )

    resolved_learner_ids = {str(row["learner_subject_id"]) for row in plan.learners}
    learner_subject_ids = sorted(resolved_learner_ids)
    classroom_ids = sorted({str(row["classroom_id"]) for row in plan.classrooms})
    registered = (
        definition.criteria.get("dynamic_key") == "all_registered_accounts"
        and definition.audience_type == "dynamic_audience"
    )
    provenance = [] if registered else await audience_repo.list_learner_provenance_for_classrooms(
        classroom_ids=classroom_ids,
        teacher_id=teacher_id,
        conn=conn,
    )
    # The resolver's learner set is the audience; provenance only explains it.
    # Anyone the provenance read reports who is not in the resolution is left
    # out rather than shown, so the two can never make the preview larger than
    # what the save will produce.
    classrooms = _classrooms_from_provenance(
        provenance,
        learner_subject_ids=resolved_learner_ids,
    )
    purchase_sourced = sorted(
        {
            str(row["learner_subject_id"])
            for row in provenance
            if bool(row["purchase_sourced"])
            and str(row["learner_subject_id"]) in resolved_learner_ids
        }
    )
    return ResolvedAudience(
        audience_type=definition.audience_type,
        criteria=dict(definition.criteria),
        audience_source=audience_source,
        classrooms=classrooms,
        learner_subject_ids=tuple(learner_subject_ids),
        purchase_sourced_learner_ids=tuple(purchase_sourced),
        audience_fingerprint=fingerprint_for_learner_ids(learner_subject_ids),
    )


async def preview(
    *,
    classroom_id: str,
    selection: schemas.StudioGatheringAudienceSelectionRequest | None,
    audience: schemas.StudioGatheringAudienceDefinitionRequest | None,
    teacher_id: str,
    conn: Any,
) -> ResolvedAudience:
    definition, audience_source = await definition_for_request(
        classroom_id=classroom_id,
        selection=selection,
        audience=audience,
        teacher_id=teacher_id,
        conn=conn,
    )
    return await resolve_definition(
        definition=definition,
        audience_source=audience_source,
        teacher_id=teacher_id,
        conn=conn,
    )


@dataclass(frozen=True)
class AudienceLearnerDifference:
    learner_subject_id: str
    classrooms: tuple[AudiencePreviewClassroom, ...]


@dataclass(frozen=True)
class AudienceDifference:
    added_learners: tuple[AudienceLearnerDifference, ...]
    removed_learners: tuple[AudienceLearnerDifference, ...]
    added_classrooms: tuple[AudiencePreviewClassroom, ...]
    removed_classrooms: tuple[AudiencePreviewClassroom, ...]


def _classroom_ref(
    *,
    classroom_id: str,
    label: str,
) -> AudiencePreviewClassroom:
    return AudiencePreviewClassroom(
        classroom_id=classroom_id,
        label=label,
        learner_count=0,
        purchase_sourced_learner_count=0,
    )


async def describe_difference(
    *,
    confirmed_learner_ids: Sequence[str],
    confirmed_classroom_ids: Sequence[str],
    resolved: ResolvedAudience,
    teacher_id: str,
    conn: Any,
) -> AudienceDifference:
    """Who arrived and who fell away between the preview and the save.

    Attributed across the union of the Classrooms she was shown and the ones
    that resolve now, so a learner who fell away is still named with the
    Classroom she saw them in rather than as a bare id. A learner who left
    because they were blocked has no Classroom left to name, and is returned
    with none rather than with a guess.
    """
    confirmed = {str(item) for item in confirmed_learner_ids}
    resolved_ids = set(resolved.learner_subject_ids)
    added_ids = sorted(resolved_ids - confirmed)
    removed_ids = sorted(confirmed - resolved_ids)

    resolved_classroom_ids = {item.classroom_id for item in resolved.classrooms}
    confirmed_classroom_ids_set = {str(item) for item in confirmed_classroom_ids}
    union = sorted(resolved_classroom_ids | confirmed_classroom_ids_set)

    provenance = await audience_repo.list_learner_provenance_for_classrooms(
        classroom_ids=union,
        teacher_id=teacher_id,
        conn=conn,
    )
    labels: dict[str, str] = {}
    by_learner: dict[str, list[str]] = {}
    for row in provenance:
        classroom_id = str(row["classroom_id"])
        labels.setdefault(classroom_id, str(row["classroom_label"]))
        by_learner.setdefault(str(row["learner_subject_id"]), []).append(classroom_id)

    def _difference(learner_subject_id: str) -> AudienceLearnerDifference:
        return AudienceLearnerDifference(
            learner_subject_id=learner_subject_id,
            classrooms=tuple(
                _classroom_ref(
                    classroom_id=classroom_id,
                    label=labels.get(classroom_id, ""),
                )
                for classroom_id in sorted(set(by_learner.get(learner_subject_id, [])))
            ),
        )

    return AudienceDifference(
        added_learners=tuple(_difference(item) for item in added_ids),
        removed_learners=tuple(_difference(item) for item in removed_ids),
        added_classrooms=tuple(
            _classroom_ref(classroom_id=item, label=labels.get(item, ""))
            for item in sorted(resolved_classroom_ids - confirmed_classroom_ids_set)
        ),
        removed_classrooms=tuple(
            _classroom_ref(classroom_id=item, label=labels.get(item, ""))
            for item in sorted(confirmed_classroom_ids_set - resolved_classroom_ids)
        ),
    )
