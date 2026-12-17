"""Review blockers and their required facts, independent of text and persistence."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar


STATIC_REVIEW_CODES = frozenset({
    "version_frozen", "question_invalid", "diploma_duplicate_subtest", "bank_too_small",
    "unapproved", "family_not_diploma_eligible", "family_share_incomplete",
    "family_share_invalid_source", "empty_lesson_set", "empty_lesson", "signature_missing",
    "quality_assurance_missing", "assessment_not_bound", "examiner_missing",
    "definition_missing", "title_blank",
})


@dataclass(frozen=True, slots=True)
class StaticReviewBlocker:
    code: str

    def __post_init__(self) -> None:
        if self.code not in STATIC_REVIEW_CODES:
            raise ValueError("Unknown static review blocker")


@dataclass(frozen=True, slots=True)
class GenerationInProgress:
    """The course title observed when this generation blocker was established."""

    course_title: str
    code: ClassVar[str] = "generation_in_progress"

    def __post_init__(self) -> None:
        if not isinstance(self.course_title, str) or not self.course_title.strip():
            raise ValueError("Generation blocker requires a nonempty course title")


@dataclass(frozen=True, slots=True)
class ReviewBankSize:
    current: int
    required: int
    code: ClassVar[str] = "bank_too_small"


@dataclass(frozen=True, slots=True)
class ReviewUnapproved:
    count: int
    code: ClassVar[str] = "unapproved"


@dataclass(frozen=True, slots=True)
class ReviewQuestionProblem:
    field: str | None
    code: ClassVar[str] = "question_invalid"


@dataclass(frozen=True, slots=True)
class ReviewStepShortfalls:
    # Entries follow course order and describe (step index, approved questions, quota).
    steps: tuple[tuple[int, int, int], ...]
    code: ClassVar[str] = "family_share_incomplete"


ReviewBlocker = (
    StaticReviewBlocker | GenerationInProgress | ReviewBankSize | ReviewUnapproved
    | ReviewQuestionProblem | ReviewStepShortfalls
)


@dataclass(frozen=True, slots=True)
class ReviewReadiness:
    blockers: tuple[ReviewBlocker, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.blockers, tuple) or any(
            not isinstance(blocker, ReviewBlocker) for blocker in self.blockers
        ):
            raise ValueError("Review readiness requires immutable typed blockers")

    @property
    def codes(self) -> list[str]:
        """Preserve the commands' ordered, deduplicated machine-code transport."""
        return list(dict.fromkeys(blocker.code for blocker in self.blockers))
