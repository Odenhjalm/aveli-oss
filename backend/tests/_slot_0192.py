"""Slot 0192 (special_offer_video): substrate cases for the owned slot proof.

Synchronous cases for the slot 0192 replay runner. Run these on a
freshly replayed disposable database at 192 with a plain psycopg connection.
Every fixture row is written inside a rolled-back transaction; the schema
measurement before and after must be identical.
"""

from uuid import uuid4

import psycopg

NEW_RELATIONS = (
    "special_offer_videos",
    "special_offer_video_moderation_events",
    "special_offer_video_binding_events",
    "special_offer_video_current_binding",
)
NEW_FUNCTIONS = (
    "app.canonical_retire_special_offer_video_media_asset(uuid,text)",
    "app.enforce_special_offer_video_contract()",
    "app.reject_special_offer_video_moderation_event_mutation()",
    "app.enforce_special_offer_video_binding_event_contract()",
)
WORKER = "app.canonical_worker_transition_media_asset(uuid,app.media_state,text,text,text,timestamptz,text,timestamptz)"
CLIENT_ROLES = ("anon", "authenticated", "PUBLIC", "")


def _check(records, name, fn):
    try:
        fn()
        records.append({"id": "slot192." + name, "status": "PASS"})
    except Exception as exc:  # noqa: BLE001 - the record carries the failure class
        records.append({"id": "slot192." + name, "status": "FAIL", "detail": f"{type(exc).__name__}: {str(exc)[:400]}"})


def _raises(conn, statement, params, error, fragment):
    try:
        with conn.transaction():
            conn.execute(statement, params)
    except error as exc:
        assert fragment in str(exc), str(exc)
        return
    raise AssertionError("accepted: " + statement[:80])


def _fixture(conn):
    teacher, other = uuid4(), uuid4()
    for subject in (teacher, other):
        conn.execute("insert into app.auth_subjects(user_id, role) values (%s, 'teacher')", (subject,))
    offers = [
        conn.execute(
            "insert into app.special_offers(teacher_id, price_amount_cents, state_hash) values (%s, 49900, repeat('0', 64)) returning id",
            (owner,),
        ).fetchone()[0]
        for owner in (teacher, teacher, other)
    ]
    return {"teacher": teacher, "other": other, "offer": offers[0], "offer2": offers[1], "foreign_offer": offers[2]}


def _media(conn, owner, purpose="special_offer_video", media_type="video"):
    media_id = uuid4()
    conn.execute(
        "insert into app.media_assets(id, media_type, purpose, original_object_path, ingest_format, owner_user_id) "
        "values (%s, %s::app.media_type, %s::app.media_purpose, %s, 'mp4', %s)",
        (media_id, media_type, purpose, f"media/source/{media_id}/film.mp4", owner),
    )
    return media_id


def _video(conn, d, offer=None, media_id=None):
    media_id = media_id or _media(conn, d["teacher"])
    video_id = conn.execute(
        "insert into app.special_offer_videos(special_offer_id, media_asset_id, uploaded_by_subject_id, original_filename, size_bytes) "
        "values (%s, %s, %s, 'film.mp4', 1048576) returning id",
        (offer or d["offer"], media_id, d["teacher"]),
    ).fetchone()[0]
    return video_id, media_id


def _hls(media_id):
    return f"media/{media_id}/playback/hls/index.m3u8"


def _processing(conn, media_id):
    for state in ("uploaded", "processing"):
        conn.execute(f"select app.canonical_worker_transition_media_asset(%s, '{state}'::app.media_state)", (media_id,))


def _ready(conn, media_id, fmt="hls", path=None):
    _processing(conn, media_id)
    return conn.execute(
        "select (app.canonical_worker_transition_media_asset(%s, 'ready'::app.media_state, %s, %s)).state::text",
        (media_id, path or _hls(media_id), fmt),
    ).fetchone()[0]


def _moderate(conn, video_id, status):
    conn.execute(
        "insert into app.special_offer_video_moderation_events(video_id, moderation_status, moderation_provider, sampled_frame_count) "
        "values (%s, %s, 'fake', 8)",
        (video_id, status),
    )


def _bind(conn, offer, video_id, status="bound", reason=None, request_id=None):
    conn.execute(
        "insert into app.special_offer_video_binding_events(special_offer_id, video_id, binding_status, reason_code, request_id) "
        "values (%s, %s, %s, %s, %s)",
        (offer, video_id, status, reason, request_id),
    )


def _current_video(conn, d, offer, video_id=None, media_id=None):
    """A bound, approved, ready HLS video on ``offer``."""
    if video_id is None:
        video_id, media_id = _video(conn, d, offer=offer)
    _ready(conn, media_id)
    _moderate(conn, video_id, "approved")
    _bind(conn, offer, video_id)
    return video_id, media_id


def _current(conn, offer):
    return [row[0] for row in conn.execute(
        "select video_id from app.special_offer_video_current_binding where special_offer_id = %s", (offer,)
    )]


def _state(conn, media_id):
    return conn.execute("select state::text, playback_object_path from app.media_assets where id = %s", (media_id,)).fetchone()


def _acl_entries(acl):
    return [entry.split("=")[0] for entry in (acl or [])]


def run(conn):
    records = []

    def shape():
        labels = [r[0] for r in conn.execute("select unnest(enum_range(null::app.media_purpose))::text")]
        assert "special_offer_video" in labels
        for name in NEW_RELATIONS:
            assert conn.execute("select to_regclass(%s)", ("app." + name,)).fetchone()[0] is not None, name
        options = conn.execute(
            "select reloptions from pg_class where oid = 'app.special_offer_video_current_binding'::regclass"
        ).fetchone()[0]
        assert "security_barrier=true" in options and "security_invoker=true" in options, options
        for signature in NEW_FUNCTIONS:
            conn.execute("select %s::regprocedure", (signature,))
    _check(records, "shape_enum_relations_view_options_functions", shape)

    def matrix(media_type, purpose, fmt, path_kind, expect_ok):
        def check():
            with conn.transaction(force_rollback=True):
                d = _fixture(conn)
                media_id = uuid4()
                path = {"canonical": _hls(media_id), "wrong": f"media/{media_id}/playback/other.m3u8"}[path_kind]
                statement = (
                    "insert into app.media_assets(id, media_type, purpose, original_object_path, ingest_format, owner_user_id, "
                    "state, playback_object_path, playback_format) values (%s, %s::app.media_type, %s::app.media_purpose, "
                    "'media/source/x.mp4', 'mp4', %s, 'ready', %s, %s)"
                )
                params = (media_id, media_type, purpose, d["teacher"], path, fmt)
                if expect_ok:
                    conn.execute(statement, params)
                else:
                    _raises(conn, statement, params, psycopg.errors.CheckViolation, "media_assets_ready_canonical_format_matrix_check")
        return check
    _check(records, "matrix_accepts_video_special_offer_video_hls_on_canonical_path",
           matrix("video", "special_offer_video", "hls", "canonical", True))
    _check(records, "matrix_rejects_special_offer_video_mp4", matrix("video", "special_offer_video", "mp4", "canonical", False))
    _check(records, "matrix_rejects_special_offer_video_wrong_path", matrix("video", "special_offer_video", "hls", "wrong", False))
    _check(records, "matrix_rejects_image_special_offer_video", matrix("image", "special_offer_video", "jpg", "canonical", False))
    _check(records, "matrix_lesson_video_branch_unchanged", matrix("video", "lesson_media", "hls", "canonical", True))

    def worker_readies_offer_video():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            _, media_id = _video(conn, d)
            assert _ready(conn, media_id) == "ready"
            assert _state(conn, media_id) == ("ready", _hls(media_id))
    _check(records, "worker_transition_readies_special_offer_video_as_hls", worker_readies_offer_video)

    def worker_rejects_offer_video_mp4():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            _, media_id = _video(conn, d)
            _processing(conn, media_id)
            _raises(conn, "select app.canonical_worker_transition_media_asset(%s, 'ready'::app.media_state, %s, 'mp4')",
                    (media_id, f"media/{media_id}/playback/film.mp4"), psycopg.errors.RaiseException,
                    "ready media violates canonical playback format matrix")
    _check(records, "worker_transition_rejects_special_offer_video_without_hls", worker_rejects_offer_video_mp4)

    def worker_lesson_branches_unchanged():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            lesson = _media(conn, d["teacher"], purpose="lesson_media")
            assert _ready(conn, lesson) == "ready"
            lesson_mp4 = _media(conn, d["teacher"], purpose="lesson_media")
            assert _ready(conn, lesson_mp4, fmt="mp4", path=f"media/{lesson_mp4}/x.mp4") == "failed"
            assert conn.execute("select failure_reason from app.media_assets where id = %s", (lesson_mp4,)).fetchone()[0] == "unsupported_media_contract"
            cover = _media(conn, d["teacher"], purpose="course_cover")
            _processing(conn, cover)
            _raises(conn, "select app.canonical_worker_transition_media_asset(%s, 'ready'::app.media_state, %s, 'hls')",
                    (cover, _hls(cover)), psycopg.errors.RaiseException, "ready media violates canonical playback format matrix")
    _check(records, "worker_transition_lesson_branches_unchanged_other_purposes_rejected", worker_lesson_branches_unchanged)

    def retire_ready_to_deleted():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            video_id, media_id = _current_video(conn, d, d["offer"])
            _bind(conn, d["offer"], video_id, "unbound", "removed_by_teacher")
            conn.execute("select app.canonical_retire_special_offer_video_media_asset(%s, 'removed_by_teacher')", (media_id,))
            assert _state(conn, media_id) == ("deleted", _hls(media_id))
            setting = conn.execute("select current_setting('app.canonical_worker_function_context', true)").fetchone()[0]
            assert setting in (None, "", "off"), setting
            _raises(conn, "select app.canonical_retire_special_offer_video_media_asset(%s, 'removed_by_teacher')", (media_id,),
                    psycopg.errors.RaiseException, "must be ready before deleted")
    _check(records, "retire_moves_ready_to_deleted_keeps_tombstone_path_and_refuses_a_second_call", retire_ready_to_deleted)

    def retire_rejects_other_purpose():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            lesson = _media(conn, d["teacher"], purpose="lesson_media")
            _ready(conn, lesson)
            _raises(conn, "select app.canonical_retire_special_offer_video_media_asset(%s, 'removed_by_teacher')", (lesson,),
                    psycopg.errors.RaiseException, "only special_offer_video media may be retired")
            assert _state(conn, lesson)[0] == "ready"
    _check(records, "retire_rejects_other_purposes", retire_rejects_other_purpose)

    def retire_rejects_other_states():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            _, media_id = _video(conn, d)
            _processing(conn, media_id)
            _raises(conn, "select app.canonical_retire_special_offer_video_media_asset(%s, 'removed_by_teacher')", (media_id,),
                    psycopg.errors.RaiseException, "must be ready before deleted")
    _check(records, "retire_rejects_states_other_than_ready", retire_rejects_other_states)

    def retire_requires_unbind_with_same_reason():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            video_id, media_id = _current_video(conn, d, d["offer"])
            _raises(conn, "select app.canonical_retire_special_offer_video_media_asset(%s, 'removed_by_teacher')", (media_id,),
                    psycopg.errors.RaiseException, "must be unbound with the same reason")
            _bind(conn, d["offer"], video_id, "unbound", "superseded_by_new_upload")
            _raises(conn, "select app.canonical_retire_special_offer_video_media_asset(%s, 'removed_by_teacher')", (media_id,),
                    psycopg.errors.RaiseException, "must be unbound with the same reason")
            assert _state(conn, media_id)[0] == "ready"
    _check(records, "retire_requires_a_prior_unbind_with_the_same_reason", retire_requires_unbind_with_same_reason)

    def direct_update_rejected():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            _, media_id = _current_video(conn, d, d["offer"])
            _raises(conn, "update app.media_assets set state = 'deleted' where id = %s", (media_id,),
                    psycopg.errors.RaiseException, "canonical worker context")
    _check(records, "direct_update_outside_worker_context_is_rejected_by_lifecycle_contract", direct_update_rejected)

    def one_current_per_offer():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            first, _ = _current_video(conn, d, d["offer"])
            assert _current(conn, d["offer"]) == [first]
            second, second_media = _video(conn, d)
            _ready(conn, second_media)
            _moderate(conn, second, "approved")
            _bind(conn, d["offer"], first, "unbound", "superseded_by_new_upload")
            _bind(conn, d["offer"], second, "bound")
            assert _current(conn, d["offer"]) == [second]
            other, _ = _current_video(conn, d, d["offer2"])
            assert _current(conn, d["offer2"]) == [other] and _current(conn, d["offer"]) == [second]
    _check(records, "view_exactly_one_current_per_offer", one_current_per_offer)

    def none_after_unbound():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            video_id, _ = _current_video(conn, d, d["offer"])
            _bind(conn, d["offer"], video_id, "unbound", "removed_by_teacher")
            assert _current(conn, d["offer"]) == []
    _check(records, "view_none_after_unbound", none_after_unbound)

    def none_after_rejected():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            video_id, _ = _current_video(conn, d, d["offer"])
            _moderate(conn, video_id, "rejected")
            assert _current(conn, d["offer"]) == []
    _check(records, "view_none_after_rejected", none_after_rejected)

    def none_after_deleted():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            video_id, media_id = _current_video(conn, d, d["offer"])
            _bind(conn, d["offer"], video_id, "unbound", "removed_by_teacher")
            conn.execute("select app.canonical_retire_special_offer_video_media_asset(%s, 'removed_by_teacher')", (media_id,))
            assert _current(conn, d["offer"]) == []
            _raises(conn, "insert into app.special_offer_video_binding_events(special_offer_id, video_id, binding_status) values (%s, %s, 'bound')",
                    (d["offer"], video_id), psycopg.errors.RaiseException, "only ready HLS special offer video media may be bound")
    _check(records, "view_none_after_deleted_and_deleted_media_cannot_be_rebound", none_after_deleted)

    def none_when_not_ready():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            video_id, media_id = _video(conn, d)
            _processing(conn, media_id)
            _moderate(conn, video_id, "approved")
            _raises(conn, "insert into app.special_offer_video_binding_events(special_offer_id, video_id, binding_status) values (%s, %s, 'bound')",
                    (d["offer"], video_id), psycopg.errors.RaiseException, "only ready HLS special offer video media may be bound")
            assert _current(conn, d["offer"]) == []
    _check(records, "view_none_when_media_not_ready_and_binding_refused", none_when_not_ready)

    def binding_requires_approved():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            video_id, media_id = _video(conn, d)
            _ready(conn, media_id)
            statement = "insert into app.special_offer_video_binding_events(special_offer_id, video_id, binding_status) values (%s, %s, 'bound')"
            _raises(conn, statement, (d["offer"], video_id), psycopg.errors.RaiseException, "only approved special offer video may be bound")
            _moderate(conn, video_id, "error")
            _raises(conn, statement, (d["offer"], video_id), psycopg.errors.RaiseException, "only approved special offer video may be bound")
            _moderate(conn, video_id, "approved")
            _moderate(conn, video_id, "rejected")
            _raises(conn, statement, (d["offer"], video_id), psycopg.errors.RaiseException, "only approved special offer video may be bound")
    _check(records, "binding_requires_latest_moderation_approved", binding_requires_approved)

    def binding_same_offer():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            video_id, media_id = _video(conn, d)
            _ready(conn, media_id)
            _moderate(conn, video_id, "approved")
            _raises(conn, "insert into app.special_offer_video_binding_events(special_offer_id, video_id, binding_status) values (%s, %s, 'bound')",
                    (d["offer2"], video_id), psycopg.errors.RaiseException, "must belong to the same special offer")
    _check(records, "binding_must_belong_to_the_video_offer", binding_same_offer)

    def unbound_requires_reason():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            video_id, _ = _current_video(conn, d, d["offer"])
            _raises(conn, "insert into app.special_offer_video_binding_events(special_offer_id, video_id, binding_status) values (%s, %s, 'unbound')",
                    (d["offer"], video_id), psycopg.errors.CheckViolation, "special_offer_video_binding_events_reason_code_check")
    _check(records, "unbound_event_requires_a_reason", unbound_requires_reason)

    def append_only():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            video_id, _ = _current_video(conn, d, d["offer"])
            for statement, fragment in (
                ("update app.special_offer_video_moderation_events set reason_code = 'x' where video_id = %s", "append-only"),
                ("delete from app.special_offer_video_moderation_events where video_id = %s", "append-only"),
                ("update app.special_offer_video_binding_events set reason_code = 'x' where video_id = %s", "append-only"),
                ("delete from app.special_offer_video_binding_events where video_id = %s", "append-only"),
                ("update app.special_offer_videos set original_filename = 'x' where id = %s", "immutable"),
                ("delete from app.special_offer_videos where id = %s", "immutable"),
            ):
                _raises(conn, statement, (video_id,), psycopg.errors.RaiseException, fragment)
    _check(records, "events_append_only_and_video_records_immutable", append_only)

    def request_id_unique():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            video_id, _ = _current_video(conn, d, d["offer"])
            _bind(conn, d["offer"], video_id, "unbound", "removed_by_teacher", request_id="req-1")
            _raises(conn, "insert into app.special_offer_video_binding_events(special_offer_id, video_id, binding_status, reason_code, request_id) "
                    "values (%s, %s, 'unbound', 'removed_by_teacher', 'req-1')", (d["offer"], video_id),
                    psycopg.errors.UniqueViolation, "special_offer_video_binding_events_request_key")
            _bind(conn, d["offer"], video_id, "unbound", "removed_by_teacher")
            _bind(conn, d["offer"], video_id, "unbound", "removed_by_teacher")
    _check(records, "request_id_unique_per_offer_when_present", request_id_unique)

    def video_record_contract():
        with conn.transaction(force_rollback=True):
            d = _fixture(conn)
            statement = ("insert into app.special_offer_videos(special_offer_id, media_asset_id, uploaded_by_subject_id, original_filename, size_bytes) "
                         "values (%s, %s, %s, 'film.mp4', 10)")
            lesson = _media(conn, d["teacher"], purpose="lesson_media")
            _raises(conn, statement, (d["offer"], lesson, d["teacher"]), psycopg.errors.RaiseException, "purpose special_offer_video")
            foreign_media = _media(conn, d["other"])
            _raises(conn, statement, (d["offer"], foreign_media, d["other"]), psycopg.errors.RaiseException, "offer teacher")
            _raises(conn, statement, (d["foreign_offer"], _media(conn, d["teacher"]), d["teacher"]), psycopg.errors.RaiseException, "offer teacher")
            started = _media(conn, d["teacher"])
            conn.execute("select app.canonical_worker_transition_media_asset(%s, 'uploaded'::app.media_state)", (started,))
            _raises(conn, statement, (d["offer"], started, d["teacher"]), psycopg.errors.RaiseException, "pending_upload")
            ok = _media(conn, d["teacher"])
            conn.execute(statement, (d["offer"], ok, d["teacher"]))
            _raises(conn, statement, (d["offer"], ok, d["teacher"]), psycopg.errors.UniqueViolation, "special_offer_videos_media_asset_id_key")
    _check(records, "video_record_binds_own_pending_special_offer_video_media_once", video_record_contract)

    def no_client_grants():
        for name in NEW_RELATIONS:
            acl = conn.execute("select relacl::text[] from pg_class where oid = %s::regclass", ("app." + name,)).fetchone()[0]
            assert not set(_acl_entries(acl)) & set(CLIENT_ROLES), (name, acl)
        for signature in NEW_FUNCTIONS:
            acl = conn.execute("select proacl::text[] from pg_proc where oid = %s::regprocedure", (signature,)).fetchone()[0]
            assert not set(_acl_entries(acl)) & set(CLIENT_ROLES), (signature, acl)
        row = conn.execute("select proacl::text[], proowner::regrole::text, prosecdef from pg_proc where oid = %s::regprocedure", (WORKER,)).fetchone()
        assert row == (["postgres=X/postgres"], "postgres", True), row
        retire = conn.execute("select prosecdef from pg_proc where oid = %s::regprocedure", (NEW_FUNCTIONS[0],)).fetchone()[0]
        assert retire is True
    _check(records, "no_client_grants_and_worker_acl_owner_unchanged", no_client_grants)
    return records
