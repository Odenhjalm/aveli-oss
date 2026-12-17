from __future__ import annotations

import inspect

from app.repositories import classrooms as classrooms_repo


def test_classroom_repository_exposes_read_methods_only() -> None:
    assert hasattr(classrooms_repo, "get_classroom_by_id")
    assert hasattr(classrooms_repo, "get_current_classroom_by_course_group_id")
    assert hasattr(classrooms_repo, "get_current_teacher_board")
    assert hasattr(classrooms_repo, "get_next_gathering_schedule")
    assert hasattr(classrooms_repo, "get_participant_by_classroom_subject")
    assert hasattr(classrooms_repo, "list_session_evidence_for_schedule")
    assert hasattr(classrooms_repo, "list_schedules_for_classroom")
    assert hasattr(classrooms_repo, "list_sessions_for_classroom")

    source = "\n".join(
        [
            inspect.getsource(classrooms_repo.get_classroom_by_id),
            inspect.getsource(classrooms_repo.get_current_classroom_by_course_group_id),
            inspect.getsource(classrooms_repo.get_current_teacher_board),
            inspect.getsource(classrooms_repo.get_next_gathering_schedule),
            inspect.getsource(classrooms_repo.get_participant_by_classroom_subject),
            inspect.getsource(classrooms_repo.list_session_evidence_for_schedule),
            inspect.getsource(classrooms_repo.list_schedules_for_classroom),
            inspect.getsource(classrooms_repo.list_sessions_for_classroom),
        ]
    ).lower()
    for forbidden in (
        "insert into",
        " update ",
        " delete ",
        "for update",
        "app.livekit",
        "app.sessions",
        "app.seminars",
        "provider_room",
        "livekit",
        "token",
    ):
        assert forbidden not in source


def test_classroom_repository_write_methods_do_not_use_forbidden_domains() -> None:
    source = "\n".join(
        [
            inspect.getsource(classrooms_repo.create_classroom),
            inspect.getsource(classrooms_repo.create_active_teacher_participant),
            inspect.getsource(classrooms_repo.create_schedule),
            inspect.getsource(classrooms_repo.create_session),
            inspect.getsource(classrooms_repo.append_session_lifecycle_event),
            inspect.getsource(classrooms_repo.append_teacher_board_version),
            inspect.getsource(classrooms_repo.append_teacher_board_removal_version),
        ]
    ).lower()

    for forbidden in (
        "app.livekit",
        "app.sessions",
        "app.seminars",
        "provider_room",
        "livekit",
        "token",
        "chat",
        "presence",
        "attendance",
        "recording",
        "media",
        "notification",
        "completion",
        "drip",
    ):
        assert forbidden not in source


def test_teacher_participant_seed_is_insert_only_and_idempotent() -> None:
    source = inspect.getsource(
        classrooms_repo.create_active_teacher_participant
    ).lower()

    assert "insert into app.classroom_participants" in source
    assert "participant_role" in source
    assert "'teacher'" in source
    assert "participant_status" in source
    assert "'active'" in source
    assert "on conflict (classroom_id, subject_id) do nothing" in source
    assert "do update" not in source
    assert "update app.classroom_participants" not in source
    assert "delete from app.classroom_participants" not in source


def test_classroom_repository_queries_have_deterministic_ordering() -> None:
    schedules_source = inspect.getsource(
        classrooms_repo.list_schedules_for_classroom
    ).lower()
    sessions_source = inspect.getsource(
        classrooms_repo.list_sessions_for_classroom
    ).lower()
    teacher_board_source = inspect.getsource(
        classrooms_repo.get_current_teacher_board
    ).lower()
    next_gathering_source = inspect.getsource(
        classrooms_repo.get_next_gathering_schedule
    ).lower()
    session_evidence_source = inspect.getsource(
        classrooms_repo.list_session_evidence_for_schedule
    ).lower()

    assert "order by" in schedules_source
    assert "scheduled_start_at asc" in schedules_source
    assert "scheduled_end_at asc" in schedules_source
    assert "id asc" in schedules_source

    assert "order by" in sessions_source
    assert "scheduled_start_at asc" in sessions_source
    assert "scheduled_end_at asc" in sessions_source
    assert "session_event_sequence desc" in sessions_source
    assert "event_sequence desc" in sessions_source

    assert "order by" in teacher_board_source
    assert "board.board_version desc" in teacher_board_source
    assert "board.published_at desc" in teacher_board_source
    assert "board.id desc" in teacher_board_source

    assert "order by" in next_gathering_source
    assert "cs.scheduled_start_at asc" in next_gathering_source
    assert "cs.scheduled_end_at asc" in next_gathering_source
    assert "cs.id asc" in next_gathering_source

    assert "order by" in session_evidence_source
    assert "session_row.created_at asc" in session_evidence_source
    assert "session_row.id asc" in session_evidence_source


def test_next_gathering_identity_query_does_not_join_sessions() -> None:
    source = inspect.getsource(classrooms_repo.get_next_gathering_schedule).lower()

    assert "app.classroom_schedules" in source
    assert "app.classroom_sessions" not in source
    assert "session_row" not in source


def test_home_classroom_candidates_accept_intro_without_participant_join() -> None:
    source = inspect.getsource(
        classrooms_repo.list_home_classroom_candidate_rows
    ).lower()

    for enrollment_source in (
        "'purchase'::app.course_enrollment_source",
        "'intro'::app.course_enrollment_source",
        "'invitation'::app.course_enrollment_source",
        "'teacher_manual_grant'::app.course_enrollment_source",
    ):
        assert enrollment_source in source

    assert "app.classroom_participants" not in source
    assert "insert into app.classroom_participants" not in source
