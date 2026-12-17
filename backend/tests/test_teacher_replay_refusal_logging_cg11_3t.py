
from __future__ import annotations

import logging

import pytest

from app.services import gathering_replay_publication_service as publication_service
from app.services import teacher_replay_publication_service as surface

pytestmark = pytest.mark.anyio("asyncio")


class _IdentityRead:
    """The identity row only; every value is a fixture token, not a real id."""

    async def load_gathering_id_for_replay(self, **kwargs):
        return {"gathering_id": "gathering-fixture"}


async def test_a_refused_decision_logs_its_reason_code(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def refuse(**kwargs):
        raise publication_service.ReplayPublicationRejectedError(
            "replay_publication_not_hidden"
        )

    monkeypatch.setattr(publication_service, "publish_replay", refuse)
    caplog.set_level(logging.INFO, logger=surface.logger.name)

    with pytest.raises(surface.TeacherReplayDecisionRefusedError) as refused:
        await surface._decide(
            decision="publish",
            replay_id="replay-fixture",
            origin_classroom_id="classroom-fixture",
            teacher_subject_id="teacher-fixture",
            read=_IdentityRead(),
            repository=None,
            conn=None,
        )

    # The refusal itself is unchanged: the authority's code is carried.
    assert refused.value.reason_code == "replay_publication_not_hidden"

    records = [
        record
        for record in caplog.records
        if record.getMessage() == "teacher_replay_decision_refused"
    ]
    assert len(records) == 1
    payload = records[0].teacher_replay_publication
    assert payload["reason_code"] == "replay_publication_not_hidden"
    assert payload["decision"] == "publish"
    assert payload["replay_id"] == "replay-fixture"
    assert payload["gathering_id"] == "gathering-fixture"
    assert payload["origin_classroom_id"] == "classroom-fixture"


async def test_an_accepted_decision_logs_nothing(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:

    async def accept(**kwargs):
        return None

    async def read_surface(**kwargs):
        return None

    monkeypatch.setattr(publication_service, "publish_replay", accept)
    monkeypatch.setattr(surface, "_read_surface", read_surface)
    caplog.set_level(logging.INFO, logger=surface.logger.name)

    await surface._decide(
        decision="publish",
        replay_id="replay-fixture",
        origin_classroom_id="classroom-fixture",
        teacher_subject_id="teacher-fixture",
        read=_IdentityRead(),
        repository=None,
        conn=None,
    )

    assert not [
        record
        for record in caplog.records
        if record.getMessage() == "teacher_replay_decision_refused"
    ]
