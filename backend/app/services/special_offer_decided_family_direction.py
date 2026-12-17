
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

DECIDED_FAMILY_DIRECTION_VERSION = "special_offer_decided_family_direction_v1"
PLATFORM_OFFER_CLASS = "intro_transition"


@dataclass(frozen=True, slots=True)
class DecidedArtDirection:
    brief: str
    emotional_tone: str
    learning_outcome: str
    transformation_promise: str
    visual_motifs: tuple[str, ...]
    symbolic_archetypes: tuple[str, ...]
    atmosphere: str
    excluded_motifs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DecidedFamilyDirection:
    course_group_id: str
    family_name: str
    decided_by: str
    decided_at: str
    description_direction_sv: str
    art_direction: DecidedArtDirection

    def payload(self) -> dict[str, Any]:
        """The canonical, hashable form carried by both input payloads."""
        art = self.art_direction
        return {
            "version": DECIDED_FAMILY_DIRECTION_VERSION,
            "course_group_id": self.course_group_id,
            "family_name": self.family_name,
            "decided_by": self.decided_by,
            "decided_at": self.decided_at,
            "description_direction_sv": self.description_direction_sv,
            "art_direction": {
                "brief": art.brief,
                "emotional_tone": art.emotional_tone,
                "learning_outcome": art.learning_outcome,
                "transformation_promise": art.transformation_promise,
                "visual_motifs": list(art.visual_motifs),
                "symbolic_archetypes": list(art.symbolic_archetypes),
                "atmosphere": art.atmosphere,
                "excluded_motifs": list(art.excluded_motifs),
            },
        }


_DEMO = DecidedFamilyDirection(
    course_group_id="00000000-0000-4000-8000-000000000301",
    family_name="Example: field observation",
    decided_by="person:owner",
    decided_at="2025-01-01",
    description_direction_sv="Öva på att dokumentera observationer under en promenad.",
    art_direction=DecidedArtDirection(
        brief="Field notes in an open notebook.",
        emotional_tone="Reflective",
        learning_outcome="Keep a short observation journal",
        transformation_promise="Learn to notice details",
        visual_motifs=("notebook", "pencil", "leaves"),
        symbolic_archetypes=("observer",),
        atmosphere="morning light",
        excluded_motifs=("logos", "text"),
    ),
)
DECIDED_INTRO_TRANSITION_FAMILY_DIRECTIONS: Mapping[str, DecidedFamilyDirection] = {
    _DEMO.course_group_id: _DEMO,
}


def resolve_decided_family_direction(
    *,
    offer_class: Any,
    course_group_ids: Iterable[Any],
) -> DecidedFamilyDirection | None:
    """The direction for this offer, or None.

    None for anything that is not the platform's own offer, for a package
    that spans more than one family or none, and for a family without a
    decided direction. Never a fallback, never a guess.
    """
    if str(offer_class or "").strip().lower() != PLATFORM_OFFER_CLASS:
        return None
    families = {
        str(value).strip().lower()
        for value in course_group_ids
        if str(value or "").strip()
    }
    if len(families) != 1:
        return None
    return DECIDED_INTRO_TRANSITION_FAMILY_DIRECTIONS.get(next(iter(families)))


__all__ = [
    "DECIDED_FAMILY_DIRECTION_VERSION",
    "DECIDED_INTRO_TRANSITION_FAMILY_DIRECTIONS",
    "DecidedArtDirection",
    "DecidedFamilyDirection",
    "PLATFORM_OFFER_CLASS",
    "resolve_decided_family_direction",
]
