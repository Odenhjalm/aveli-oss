"""Pure ASMT question/key validation, shared by every assessment boundary.

Validation never repairs input. A bank may be an incomplete draft, but each
persisted question/key pair must be valid. Database source identity, locking and
publication readiness are checked by the owning repository transaction.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


class AssessmentQuestionValidationError(ValueError):
    """Closed field/reason identifiers; never include keys or caller values."""

    def __init__(self, field: str, reason: str) -> None:
        self.field = field
        self.reason = reason
        super().__init__(f"{field}:{reason}")


def _fail(field: str, reason: str) -> None:
    raise AssessmentQuestionValidationError(field, reason)


def _indices(value: object, *, field: str, size: int, single: bool, allow_empty: bool) -> None:
    if not isinstance(value, list):
        _fail(field, "not_list")
    if not value and not allow_empty:
        _fail(field, "empty")
    if any(type(index) is not int for index in value):
        _fail(field, "index_type")
    if any(index < 0 or index >= size for index in value):
        _fail(field, "index_range")
    if len(value) != len(set(value)):
        _fail(field, "duplicate_index")
    if single and len(value) > 1:
        _fail(field, "single_cardinality")


def validate_question(
    *, scope: str, bank_authority: str, question: Mapping[str, Any], correct: object,
    require_source: bool = False,
) -> None:
    if not isinstance(scope, str) or scope not in {"lesson", "course", "family"}:
        _fail("scope", "unsupported")
    if not isinstance(bank_authority, str) or bank_authority not in {"teacher", "aveli"}:
        _fail("bank_authority", "unsupported")
    if bank_authority == "aveli" and scope != "family":
        _fail("scope", "aveli_requires_family")
    if not isinstance(question, Mapping):
        _fail("question", "not_object")
    kind = question.get("kind")
    if not isinstance(kind, str) or kind not in {"single", "multi", "boolean"}:
        _fail("kind", "unsupported")
    if kind == "boolean" and (scope == "family" or bank_authority == "aveli"):
        _fail("kind", "boolean_requires_subtest")
    prompt = question.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        _fail("prompt", "empty_or_not_string")
    options = question.get("options")
    if not isinstance(options, list):
        _fail("options", "not_list")
    if kind == "boolean":
        if len(options) != 2 or any(type(option) is not bool for option in options):
            _fail("options", "boolean_pair")
        if options[0] is options[1]:
            _fail("options", "boolean_pair")
    elif len(options) < 4 or any(not isinstance(option, str) or not option.strip() for option in options):
        _fail("options", "string_options")
    _indices(correct, field="correct", size=len(options), single=kind != "multi", allow_empty=False)
    explanation = question.get("explanation")
    if not isinstance(explanation, str):
        _fail("explanation", "not_string")
    if bank_authority == "teacher":
        if scope != "family" and not explanation.strip():
            _fail("explanation", "empty_guidance")
        source = question.get("source_block_ref")
        if not isinstance(source, Mapping):
            _fail("source_block_ref", "not_object")
        # Only the explicit empty object means an independent teacher question.
        # AI callers require a real source even though their bank authority is
        # also teacher; supplied partial references must never become optional.
        if not source and not require_source:
            return
        if not isinstance(source.get("lesson_id"), str) or not source["lesson_id"].strip():
            _fail("source_block_ref", "lesson_missing")
        if not any(key in source for key in ("block", "block_index", "block_id")):
            _fail("source_block_ref", "block_missing")
        indices = [source[key] for key in ("block", "block_index") if key in source]
        if any(type(index) is not int or index < 0 for index in indices):
            _fail("source_block_ref", "index_type_or_range")
        if len(set(indices)) > 1:
            _fail("source_block_ref", "conflicting_indices")
        if "block_id" in source and (not isinstance(source["block_id"], str) or not source["block_id"].strip()):
            _fail("source_block_ref", "invalid_block_id")


def validate_bank(
    *, scope: str, bank_authority: str,
    questions: Sequence[Mapping[str, Any]], answer_keys: Mapping[str, object],
) -> None:
    if not isinstance(questions, (list, tuple)) or not isinstance(answer_keys, Mapping):
        _fail("bank", "invalid_shape")
    ids: list[str] = []
    for question in questions:
        if not isinstance(question, Mapping) or not question.get("id"):
            _fail("bank", "question_identity_missing")
        question_id = str(question["id"])
        if question_id in ids:
            _fail("bank", "duplicate_question")
        ids.append(question_id)
        if question_id not in answer_keys:
            _fail("correct", "row_missing")
        validate_question(scope=scope, bank_authority=bank_authority,
                          question=question, correct=answer_keys[question_id])
    if set(answer_keys) != set(ids):
        _fail("correct", "unbound_row")


def validate_answer_selection(*, question: Mapping[str, Any], selection: object) -> None:
    """An empty selection is an ordinary unanswered question, never a key."""
    _indices(selection, field="selection", size=len(question["options"]),
             single=question["kind"] in {"single", "boolean"}, allow_empty=True)
