"""Exercise recording states on the actual column layout without requiring every state to arise in a live workflow."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path
import sys
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

from app.services import recording_lifecycle_invariant as invariant
from tests import test_recording_media_transient_retry_db as media_step


template_database = media_step.template_database
database = media_step.database

OPERATOR_CHECK = (
    Path(__file__).resolve().parents[2]
    / "ops"
    / "check_recording_lifecycle_invariant.py"
)
TABLES = {
    "recording": "gathering_recordings",
    "attempt": "gathering_recording_attempts",
    "evidence": "recording_provider_evidence_queue",
    "output": "recording_provider_output_evidence",
    "handoff": "gathering_recording_artifact_handoffs",
    "artifact": "gathering_recording_artifacts",
    "work": "gathering_recording_artifact_work_obligations",
    "request": "gathering_recording_artifact_media_promotion_requests",
    "intake": "gathering_recording_media_intakes",
    "media": "media_assets",
    "source": "gathering_recording_media_source_registrations",
    "processing": "gathering_recording_media_processing_attempts",
    "final_check": "gathering_recording_media_postprocessing_obligations",
    "replay": "gathering_replays",
}
HOUR, DAY = timedelta(hours=1), timedelta(days=1)


class Lesson:
    """Rows for one recording, with only what the query can see."""

    def __init__(self, state: str = "completed", *, ago: timedelta = HOUR) -> None:
        self.ids = {name: str(uuid4()) for name in TABLES}
        self.moved = datetime.now(UTC) - ago
        self.reports: list[str] = []
        self.rows: list[tuple[str, dict]] = []
        self._add("recording", lifecycle_state=state, created_at=self.moved)
        if state == "completed":
            self.recording(active_at=self.moved, completed_at=self.moved)

    def _add(self, name: str, **columns) -> Lesson:
        columns.setdefault("id", self.ids[name])
        columns.setdefault("updated_at", self.moved)
        self.rows.append((name, columns))
        return self

    def recording(self, **columns) -> Lesson:
        self.rows[0][1].update(columns)
        return self

    def ran(self) -> Lesson:
        return self.recording(active_at=self.moved)

    def accepted_by_the_provider(self) -> Lesson:
        self.recording(current_attempt_id=self.ids["attempt"])
        return self._add(
            "attempt",
            recording_id=self.ids["recording"],
            provider_egress_reference=self._egress(),
        )

    def _egress(self) -> str:
        return f"EG_{self.ids['attempt']}"

    def told(
        self,
        status: str,
        outcome: str,
        queue: str,
        size: int = 0,
        *,
        before_the_answer: bool = False,
    ) -> Lesson:
        evidence = str(uuid4())
        self.reports.append(f"{status} {evidence}")
        # In the order they came, as far as the query can tell.
        came_at = self.moved + timedelta(seconds=len(self.reports))
        self._add(
            "evidence",
            id=evidence,
            recording_id=None if before_the_answer else self.ids["recording"],
            attempt_id=None if before_the_answer else self.ids["attempt"],
            provider_egress_reference=self._egress(),
            normalized_status=status,
            terminal_outcome_class=outcome,
            queue_status=queue,
            created_at=came_at,
        )
        self.rows.append(("output", {"evidence_id": evidence, "size_hint_bytes": size}))
        return self

    def handoff(self, state: str, due: timedelta | None = None) -> Lesson:
        return self._task("handoff", "delivery_state", state, due)

    def artifact(self, state: str) -> Lesson:
        return self._add(
            "artifact", recording_id=self.ids["recording"], lifecycle_state=state
        )

    def work(self, kind: str, state: str, due: timedelta | None = None) -> Lesson:
        return self._task("work", "obligation_state", state, due, work_kind=kind)

    def request(self, state: str) -> Lesson:
        self.artifact("promotion_ready")
        return self._task("request", "request_state", state, None)

    def intake(self, result: str, *, claimed: bool = False) -> Lesson:
        return self._task(
            "intake",
            "intake_result",
            result,
            None,
            artifact_id=self.ids["artifact"],
            media_asset_id=self.ids["media"] if result == "accepted" else None,
            claim_token=str(uuid4()) if claimed else None,
        )

    def media(self, state: str, seconds: int = 3600) -> Lesson:
        self.request("receiver_accepted").intake("accepted")
        self._add("media", state=state)
        return self._add(
            "source",
            media_asset_id=self.ids["media"],
            accepted_source_duration_ms=seconds * 1000,
        )

    def processing(self, state: str, due: timedelta | None = None) -> Lesson:
        return self._task(
            "processing",
            "attempt_state",
            state,
            due,
            recording_id=None,
            media_asset_id=self.ids["media"],
        )

    def final_check(self, state: str, due: timedelta | None = None) -> Lesson:
        return self._task(
            "final_check",
            "work_state",
            state,
            due,
            recording_id=None,
            media_asset_id=self.ids["media"],
        )

    def replay(self, state: str, *, was_published: bool = False) -> Lesson:
        return self._add(
            "replay",
            recording_id=self.ids["recording"],
            entity_state=state,
            published_at=self.moved if was_published else None,
        )

    def _task(self, name, column, state, due, **columns) -> Lesson:
        columns.setdefault("recording_id", self.ids["recording"])
        if due is not None:
            columns["next_attempt_at"] = datetime.now(UTC) + due
        columns[column] = state
        if columns["recording_id"] is None:
            del columns["recording_id"]
        return self._add(name, **columns)

    def insert(self, conn) -> None:
        for name, columns in self.rows:
            if name == "output":
                columns.setdefault("id", str(uuid4()))
            known = {
                row["column_name"]
                for row in conn.execute(
                    "select column_name from information_schema.columns"
                    " where table_schema='app' and table_name=%s",
                    (TABLES[name],),
                )
            }
            unknown = set(columns) - known - {"updated_at"}
            assert not unknown, (name, unknown)
            kept = {key: value for key, value in columns.items() if key in known}
            conn.execute(
                sql.SQL("insert into app.{} ({}) values ({})").format(
                    sql.Identifier(TABLES[name]),
                    sql.SQL(",").join(map(sql.Identifier, kept)),
                    sql.SQL(",").join(sql.Placeholder() * len(kept)),
                ),
                list(kept.values()),
            )


LONG_AGO = 7 * HOUR
ENDED = ("egress_complete", "success")

# What each lesson is, and what the check must say: the step it is at, how it
# stands, whether a worker is at it, and which row a restart needs.  The rows are
# built when the file is read and met minutes later, so no time here is close.
CASES: dict[str, tuple[Lesson, tuple | None]] = {
    # -- before there is a finished recording
    "live right now": (
        Lesson("active").ran(),
        ("recording", "in_progress", False, None),
    ),
    "live for as long as a lesson may be": (
        Lesson("active", ago=11 * HOUR).ran(),
        ("recording", "in_progress", False, None),
    ),
    "live for longer than that": (
        Lesson("active", ago=13 * HOUR).ran(),
        ("recording", "overdue", False, None),
    ),
    "stopped, and the provider never said how it ended": (
        Lesson("stop_requested", ago=LONG_AGO).ran(),
        ("recording", "overdue", False, None),
    ),
    "taken by the provider, which then said nothing at all": (
        Lesson("stop_requested", ago=LONG_AGO).accepted_by_the_provider(),
        ("recording", "overdue", False, None),
    ),
    "never started, and the provider said so": (
        Lesson("stop_requested", ago=LONG_AGO)
        .accepted_by_the_provider()
        .told("egress_failed", "failure", "succeeded"),
        None,
    ),
    "withdrawn before it was sent": (Lesson("stop_requested", ago=LONG_AGO), None),
    "asked for and never answered": (Lesson("start_requested", ago=LONG_AGO), None),
    "unclear, and never started": (Lesson("reconciliation_required"), None),
    "unclear, and the provider delivered a file": (
        Lesson("reconciliation_required")
        .accepted_by_the_provider()
        .told(*ENDED, "dead_lettered"),
        ("recording", "stopped", False, [0]),
    ),
    "unclear after it ran, with two reports to judge": (
        Lesson("reconciliation_required")
        .ran()
        .told("egress_starting", "nonterminal", "succeeded")
        .told("egress_active", "nonterminal", "dead_lettered")
        .told(*ENDED, "reconciliation_required"),
        ("recording", "stopped", False, [1, 2]),
    ),
    "unclear, with a report that overtook the answer to the start call": (
        Lesson("reconciliation_required")
        .accepted_by_the_provider()
        .told("egress_active", "nonterminal", "dead_lettered", before_the_answer=True)
        .told(*ENDED, "dead_lettered"),
        ("recording", "stopped", False, [0, 1]),
    ),
    "failed while it ran": (
        Lesson("failed").ran().told("egress_failed", "failure", "succeeded"),
        ("recording", "rejected", False, None),
    ),
    "failed before it ran": (
        Lesson("failed")
        .accepted_by_the_provider()
        .told("egress_failed", "failure", "succeeded"),
        None,
    ),
    "failed, with a file": (
        Lesson("failed").ran().told("egress_limit_reached", "failure", "succeeded", 9),
        ("recording", "rejected", False, None),
    ),
    "cancelled": (Lesson("cancelled"), None),
    # -- handed over
    "waiting to be handed over": (
        Lesson().handoff("pending"),
        ("handoff", "in_progress", True, "handoff"),
    ),
    "being handed over": (
        Lesson().handoff("processing"),
        ("handoff", "in_progress", True, "handoff"),
    ),
    "to be handed over again later": (
        Lesson().handoff("retry_wait", HOUR),
        ("handoff", "in_progress", False, "handoff"),
    ),
    "a handover that gave up": (
        Lesson().handoff("reconciliation_required"),
        ("handoff", "stopped", False, "handoff"),
    ),
    "a handover that was refused": (
        Lesson().handoff("receiver_rejected"),
        ("handoff", "rejected", False, "handoff"),
    ),
    # -- the original
    "being verified": (
        Lesson().artifact("validation_pending").work("source_validation", "claimed"),
        ("original", "in_progress", True, "artifact"),
    ),
    "to be verified again later": (
        Lesson()
        .artifact("validation_pending")
        .work("source_validation", "retry_wait", HOUR),
        ("original", "in_progress", False, "artifact"),
    ),
    "due for hours while storage is silent": (
        Lesson(ago=LONG_AGO)
        .artifact("validation_pending")
        .work("source_validation", "retry_wait", -HOUR),
        ("original", "overdue", True, "artifact"),
    ),
    "an original that gave up": (
        Lesson(ago=LONG_AGO)
        .artifact("reconciliation_required")
        .work("source_validation", "reconciliation_required"),
        ("original", "stopped", False, "artifact"),
    ),
    **{
        f"an original with the verdict {state}": (
            Lesson().artifact(state).work("retention_policy", "claimed"),
            ("original", "rejected", False, "artifact"),
        )
        for state in (
            "validation_rejected",
            "review_rejected",
            "moderation_rejected",
            "retained_only",
        )
    },
    "deleted, with its file being removed": (
        Lesson().artifact("deleted").work("source_cleanup", "claimed"),
        None,
    ),
    # -- taken in
    "waiting to be taken in": (
        Lesson().request("pending"),
        ("intake", "in_progress", True, None),
    ),
    "being taken in": (
        Lesson().request("receiver_accepted").intake("pending", claimed=True),
        ("intake", "in_progress", True, "intake"),
    ),
    "an intake that gave up": (
        Lesson().request("reconciliation_required").intake("reconciliation_required"),
        ("intake", "stopped", False, "intake"),
    ),
    "an intake that was refused": (
        Lesson().request("receiver_rejected").intake("rejected"),
        ("intake", "rejected", False, "intake"),
    ),
    # -- processed
    "being processed": (
        Lesson().media("processing").processing("claimed"),
        ("processing", "in_progress", True, "media"),
    ),
    "to be processed again later": (
        Lesson().media("ingesting").processing("pending", HOUR),
        ("processing", "in_progress", False, "media"),
    ),
    "processing that failed": (
        Lesson().media("failed").processing("failed"),
        ("processing", "stopped", False, "media"),
    ),
    "processing that nobody can account for": (
        Lesson().media("reconciliation_required").processing("reconciliation_required"),
        ("processing", "stopped", False, "media"),
    ),
    "in its final check": (
        Lesson().media("validating").processing("succeeded").final_check("claimed"),
        ("final_check", "in_progress", True, "media"),
    ),
    "a video that was deleted": (Lesson().media("deleted"), None),
    # -- published
    "ready a moment ago": (
        Lesson().media("ready"),
        ("replay", "in_progress", False, "media"),
    ),
    "ready, and nobody made the replay": (
        Lesson(ago=LONG_AGO).media("ready"),
        ("replay", "overdue", False, "media"),
    ),
    "a replay about to be published": (
        Lesson().media("ready").replay("hidden"),
        ("publication", "in_progress", False, "replay"),
    ),
    "a replay nobody published": (
        Lesson(ago=LONG_AGO).media("ready").replay("hidden"),
        ("publication", "overdue", False, "replay"),
    ),
    "a short one, which is the teacher's to publish": (
        Lesson(ago=LONG_AGO).media("ready", seconds=599).replay("hidden"),
        None,
    ),
    "hidden by the teacher": (
        Lesson(ago=LONG_AGO).media("ready").replay("hidden", was_published=True),
        None,
    ),
    "published": (
        Lesson(ago=LONG_AGO).media("ready").replay("published", was_published=True),
        None,
    ),
    **{
        f"a replay that is {state}": (
            Lesson(ago=LONG_AGO).media("ready").replay(state, was_published=True),
            None,
        )
        for state in ("archived", "removed", "deleted")
    },
    "a published replay that was withdrawn as unclear": (
        Lesson().media("ready").replay("reconciliation_required", was_published=True),
        ("publication", "stopped", False, "replay"),
    ),
}


@pytest.fixture
def rows(database):
    """The real columns of every table the query reads, and nothing else of them."""

    with psycopg.connect(database, autocommit=True, row_factory=dict_row) as conn:
        conn.execute("alter schema app rename to original")
        conn.execute("create schema app")
        for table in TABLES.values():
            conn.execute(
                sql.SQL(
                    "create table app.{0} as table original.{0} with no data"
                ).format(sql.Identifier(table))
            )
        yield conn


def _ask(conn, **asked) -> dict[str, dict]:
    found = conn.execute(invariant.LESSONS_SQL, invariant.parameters(**asked))
    return {row["recording_id"]: row for row in found}


def test_every_state_is_seen_for_what_it_is(rows):
    for lesson, _ in CASES.values():
        lesson.insert(rows)
    seen = _ask(rows)
    said, expected = {}, {}
    for name, (lesson, wanted) in CASES.items():
        row = seen.pop(lesson.ids["recording"], None)
        said[name] = row and (
            row["stage"],
            row["standing"],
            row["working"],
            row["subject_id"],
        )
        if wanted is not None:
            *shown, subject = wanted
            if isinstance(subject, list):
                subject = ", ".join(lesson.reports[n] for n in subject)
            elif subject is not None:
                subject = lesson.ids[subject]
            wanted = (*shown, subject)
        expected[name] = wanted
    assert said == expected
    assert seen == {}


def test_a_replay_waits_for_the_teacher_where_nothing_publishes_by_itself(rows):
    lesson = Lesson(ago=LONG_AGO).media("ready").replay("hidden")
    lesson.insert(rows)
    assert _ask(rows, publishes_by_itself=False) == {}
    assert _ask(rows, minimum_seconds=3601) == {}
    assert len(_ask(rows, minimum_seconds=3600)) == 1


def test_a_finished_recording_that_nobody_knows_is_counted(rows):
    """The answer to its start call was lost, so no lesson is known to own it."""

    ids = {}
    for status, queue in (
        ("egress_active", "dead_lettered"),
        ("egress_complete", "retry_wait"),
        ("egress_complete", "dead_lettered"),
    ):
        (row,) = rows.execute(
            "insert into app.recording_provider_evidence_queue"
            " (id, normalized_status, terminal_outcome_class, queue_status, created_at)"
            " values (gen_random_uuid(), %s, 'indeterminate', %s,"
            " now() - interval '3 hours') returning id::text",
            (status, queue),
        )
        ids[status, queue] = row["id"]
    (found,) = rows.execute(invariant.LESSONS_SQL, invariant.parameters())
    assert found == {
        "recording_id": None,
        "stage": "recording",
        "standing": "rejected",
        "working": False,
        "hours": 3,
        "subject_id": f"egress_complete {ids['egress_complete', 'dead_lettered']}",
    }
    report = invariant.build_report([found])
    assert (report["ok"], report["rejected"]) == (True, 1)


def test_an_old_lesson_is_shown_but_raises_no_alarm(rows):
    """Somebody restarted one from two months ago, and one was left as it was."""

    restarted = Lesson(ago=60 * DAY).media("processing")
    restarted.moved = datetime.now(UTC)
    restarted.processing("claimed").insert(rows)
    Lesson(ago=31 * DAY).media("reconciliation_required").insert(rows)
    seen = _ask(rows)
    assert (
        seen[restarted.ids["recording"]]["standing"],
        seen[restarted.ids["recording"]]["working"],
    ) == ("in_progress", True)
    report = invariant.build_report(list(seen.values()))
    assert (report["ok"], report["older"], report["working"]) == (True, 1, 1)

    Lesson(ago=29 * DAY).media("reconciliation_required").insert(rows)
    report = invariant.build_report(list(_ask(rows).values()))
    assert (report["ok"], report["stopped"], report["older"]) == (False, 1, 1)
    assert report["oldest_hours"] == 29 * 24


def _row(recording_id: str, standing: str, hours: int, **more) -> dict:
    row = {"stage": "original", "working": False, "subject_id": f"of {recording_id}"}
    return {
        **row,
        "recording_id": recording_id,
        "standing": standing,
        "hours": hours,
    } | more


def test_the_alarm_carries_numbers_and_steps_only():
    lesson = "22222222-2222-4222-8222-222222222222"
    found = [
        _row(lesson, "stopped", 9),
        _row("b", "overdue", 7, working=True),
        _row("c", "in_progress", 1, stage="replay"),
        _row("d", "rejected", 2),
        _row("e", "stopped", 24 * 31),
    ]
    report = invariant.build_report(found)
    fields = invariant.log_fields(report)
    assert report["ok"] is False
    assert fields == {
        "recording_lifecycle_stopped": 1,
        "recording_lifecycle_overdue": 1,
        "recording_lifecycle_older": 1,
        "recording_lifecycle_rejected": 1,
        "recording_lifecycle_in_progress": 1,
        "recording_lifecycle_working": 1,
        "recording_lifecycle_stages": {"original:overdue": 1, "original:stopped": 1},
        "recording_lifecycle_oldest_hours": 9,
        "recording_lifecycle_md5": fields["recording_lifecycle_md5"],
    }
    assert lesson not in repr(fields)
    # What nobody can restart, and what is still moving, wakes nobody.
    assert invariant.build_report(found[2:])["ok"] is True
    assert invariant.build_report([])["ok"] is True


async def _check(*arguments: str) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(OPERATOR_CHECK),
        *arguments,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env={"PATH": os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1"},
    )
    output, _ = await asyncio.wait_for(process.communicate(), timeout=60)
    return process.returncode, output.decode()


@pytest.mark.anyio("asyncio")
async def test_the_operator_script_says_the_same_and_where_it_asked(rows, database):
    name = psycopg.conninfo.conninfo_to_dict(database)["dbname"]
    code, text = await _check("--dsn", database)
    assert (code, f"database: {name}" in text) == (0, True)

    waiting = Lesson().artifact("validation_pending")
    waiting.work("source_validation", "retry_wait", HOUR).insert(rows)
    code, text = await _check("--dsn", database, "--fore-release")
    assert (code, "no work will be interrupted" in text) == (0, True)

    # A stopped lesson does not hold up a release, and one that is worked on does,
    # although nothing is wrong with it.
    stopped = Lesson().artifact("reconciliation_required")
    stopped.insert(rows)
    code, text = await _check("--dsn", database, "--fore-release")
    assert (code, "no work will be interrupted" in text) == (0, True)
    busy = Lesson().media("processing").processing("claimed")
    busy.insert(rows)
    code, text = await _check("--dsn", database, "--fore-release")
    assert (code, "wait for lesson processing to finish" in text) == (1, True)

    code, text = await _check("--dsn", database)
    assert code == 1
    assert "stopped: 1\n" in text and "processing or queued: 1\n" in text
    assert "original:stopped 1" in text
    for lesson in (waiting, busy, stopped):
        assert lesson.ids["recording"] not in text
    rows.execute(
        "insert into app.recording_provider_evidence_queue"
        " (id, normalized_status, queue_status, created_at) values"
        " (gen_random_uuid(), 'egress_complete', 'dead_lettered', now())"
    )
    code, text = await _check("--dsn", database, "--ids")
    assert stopped.ids["recording"] in text and stopped.ids["artifact"] in text
    assert "unknown recording  recording  cannot restart  0 h  egress" in text

    # The printed query is whole: it runs as it stands and finds the same lessons.
    _, query = await _check("--sql")
    assert {row["recording_id"] for row in rows.execute(query)} == {
        None,
        *(lesson.ids["recording"] for lesson in (waiting, busy, stopped)),
    }


@pytest.mark.anyio("asyncio")
async def test_a_database_that_cannot_be_read_is_no_clean_bill():
    code, text = await _check("--dsn", "host=127.0.0.1 port=1 dbname=none")
    assert (code, "could not read the database" in text) == (2, True)
