
from copy import deepcopy

import pytest
from pydantic import ValidationError

from app import schemas
from app.services.assessment_question_validation import (
    AssessmentQuestionValidationError,
    validate_answer_selection,
    validate_bank,
    validate_question,
)


def question(kind="single"):
    return dict(
        id="q",
        kind=kind,
        prompt="Vilket?",
        options=["a", "b", "c", "d"],
        explanation="Läs källan igen.",
        source_block_ref={"lesson_id": "lesson", "block": 1},
    )


@pytest.mark.parametrize(
    "authority,scope,kind",
    [
        ("teacher", "lesson", "single"),
        ("teacher", "course", "multi"),
        ("teacher", "lesson", "boolean"),
        ("teacher", "family", "single"),
        ("teacher", "family", "multi"),
        ("aveli", "family", "single"),
        ("aveli", "family", "multi"),
    ],
)
@pytest.mark.parametrize(
    "key",
    [None, [], [True], [False], [0.0], ["0"], [-1], [99], [0, 0], "0", {}, [None]],
)
def test_all_authorities_refuse_invalid_keys(authority, scope, kind, key):
    row = question(kind)
    if kind == "boolean":
        row["options"] = [False, True]
    with pytest.raises(AssessmentQuestionValidationError):
        validate_question(
            scope=scope, bank_authority=authority, question=row, correct=key
        )


@pytest.mark.parametrize(
    "options", [["a", "b", "c"], ["a", "b", "c", 1], ["a", "b", "c", " "], None, "abcd"]
)
def test_mixed_or_incomplete_options_are_not_repaired(options):
    row = {**question(), "options": options}
    with pytest.raises(AssessmentQuestionValidationError):
        validate_question(
            scope="course", bank_authority="teacher", question=row, correct=[0]
        )


@pytest.mark.parametrize("kind", [[], {}, None, 1, True, "essay"])
def test_unknown_kind_is_a_validation_error(kind):
    with pytest.raises(AssessmentQuestionValidationError):
        validate_question(
            scope="family", bank_authority="aveli", question=question(kind), correct=[0]
        )


def test_boolean_order_multi_one_and_duplicate_string_options_are_legal():
    row = {**question("boolean"), "options": [False, True]}
    original = deepcopy(row)
    validate_question(
        scope="lesson", bank_authority="teacher", question=row, correct=[1]
    )
    assert row == original
    for authority in ("teacher", "aveli"):
        with pytest.raises(AssessmentQuestionValidationError):
            validate_question(
                scope="family", bank_authority=authority, question=row, correct=[1]
            )
    for key in ([0], [0, 1, 2, 3]):
        validate_question(
            scope="course",
            bank_authority="teacher",
            question={**question("multi"), "options": ["a"] * 4},
            correct=key,
        )


@pytest.mark.parametrize(
    "options", [[0, 1], ["false", "true"], [False, False], [True], [True, False, True]]
)
def test_boolean_requires_real_boolean_pair(options):
    with pytest.raises(AssessmentQuestionValidationError):
        validate_question(
            scope="lesson",
            bank_authority="teacher",
            question={**question("boolean"), "options": options},
            correct=[0],
        )


def test_incomplete_bank_allowed_but_missing_or_unbound_key_refused():
    validate_bank(
        scope="course", bank_authority="teacher", questions=[], answer_keys={}
    )
    for keys in ({}, {"q": [0], "extra": [0]}):
        with pytest.raises(AssessmentQuestionValidationError):
            validate_bank(
                scope="course",
                bank_authority="teacher",
                questions=[question()],
                answer_keys=keys,
            )
    with pytest.raises(AssessmentQuestionValidationError):
        validate_bank(
            scope="course",
            bank_authority="teacher",
            questions=[question(), question()],
            answer_keys={"q": [0]},
        )


@pytest.mark.parametrize(
    "dto",
    [
        schemas.StudioDraftQuestionItem,
        schemas.StudioQuestionEdit,
        schemas.OperatorAveliQuestionItem,
    ],
)
@pytest.mark.parametrize("key", [[True], [0.0], ["0"], [], [0, 0]])
def test_authoring_dto_never_coerces_invalid_key(dto, key):
    row = question()
    row.pop("id")
    row.update(position=1, correct=key)
    if dto is schemas.OperatorAveliQuestionItem:
        row.pop("source_block_ref")
    with pytest.raises(ValidationError):
        dto.model_validate(row)


@pytest.mark.parametrize(
    "selection", [True, [True], [0.0], ["0"], [0, 0], [0, 1], [-1], [4], None, {}, (0,)]
)
def test_learner_selection_refuses_instead_of_coercing(selection):
    raw = {"q": selection}
    assert schemas.AssessmentAttemptSubmitRequest(answers=raw).answers is raw
    with pytest.raises(AssessmentQuestionValidationError):
        validate_answer_selection(question=question(), selection=selection)


def test_empty_student_selection_is_valid_but_empty_key_is_not():
    validate_answer_selection(question=question(), selection=[])
    with pytest.raises(AssessmentQuestionValidationError):
        validate_question(
            scope="course", bank_authority="teacher", question=question(), correct=[]
        )


@pytest.mark.parametrize(
    "source",
    [
        {"block": True},
        {"block": -1},
        {"block": 0.0},
        {"block": "0"},
        {"block_id": None},
        {"block_id": " "},
        {"block": 0, "block_index": 1},
    ],
)
def test_frozen_source_alias_shape_is_checked_without_live_document(source):
    with pytest.raises(AssessmentQuestionValidationError):
        validate_question(
            scope="course",
            bank_authority="teacher",
            question={
                **question(),
                "source_block_ref": {"lesson_id": "lesson", **source},
            },
            correct=[0],
        )
