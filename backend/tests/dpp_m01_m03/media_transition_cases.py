"""Synchronous PostgreSQL regression cases for the narrow slot190 correction."""

from uuid import uuid4

SIGNATURE = "app.canonical_worker_transition_media_asset(uuid,app.media_state,text,text,text,timestamptz,text,timestamptz)"


def run(conn, connect=None):
    results = []

    def case(name, fn):
        try:
            with conn.transaction(force_rollback=True):
                fn()
            results.append({"id": "media_transition." + name, "status": "PASS"})
        except Exception as exc:
            results.append(
                {
                    "id": "media_transition." + name,
                    "status": "FAIL",
                    "detail": type(exc).__name__,
                    "sqlstate": getattr(exc, "sqlstate", None),
                }
            )

    def create(media_type="document", purpose="practice_material"):
        owner, asset = uuid4(), uuid4()
        conn.execute(
            "insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,'teacher','completed')",
            (owner, str(owner) + "@example.test"),
        )
        lesson = course = exercise = None
        if purpose == "lesson_exercise_media":
            family, course, lesson, exercise = uuid4(), uuid4(), uuid4(), uuid4()
            conn.execute(
                "insert into app.course_families(id,name,teacher_id) values(%s,'Synthetic Media Family',%s)",
                (family, owner),
            )
            conn.execute(
                "insert into app.courses(id,teacher_id,title,slug,course_group_id,group_position) values(%s,%s,'Synthetic Media Course',%s,%s,0)",
                (course, owner, str(course), family),
            )
            conn.execute(
                "insert into app.lessons(id,course_id,lesson_title,position) values(%s,%s,'Synthetic Media Lesson',1)",
                (lesson, course),
            )
            conn.execute(
                "insert into app.lesson_exercises(id,lesson_id,exercise_title,position) values(%s,%s,'Synthetic Media Exercise',1)",
                (exercise, lesson),
            )
            conn.execute(
                "insert into app.lesson_exercise_drip_offsets(exercise_id,unlock_offset_days) values(%s,0)",
                (exercise,),
            )
        conn.execute(
            """insert into app.media_assets(id,media_type,purpose,original_object_path,ingest_format,state,owner_user_id,lesson_id,course_id,exercise_id)
                        values(%s,%s::app.media_type,%s::app.media_purpose,%s,'pdf','pending_upload',%s,%s,%s,%s)""",
            (
                asset,
                media_type,
                purpose,
                f"media/{asset}/source",
                owner,
                lesson,
                course,
                exercise,
            ),
        )
        return asset

    def transition(asset, target, fmt=None, path=None):
        row = conn.execute(
            """select state::text,playback_format,playback_object_path,purpose::text
            from app.canonical_worker_transition_media_asset(%s,%s::app.media_state,%s,%s)""",
            (asset, target, path, fmt),
        ).fetchone()
        return row

    def ready(media_type, purpose, fmt):
        asset = create(media_type, purpose)
        assert transition(asset, "uploaded")[0] == "uploaded"
        assert transition(asset, "processing")[0] == "processing"
        path = (
            f"media/{asset}/playback/hls/index.m3u8"
            if fmt == "hls"
            else f"media/{asset}/playback/source.{fmt}"
        )
        assert transition(asset, "ready", fmt, path) == ("ready", fmt, path, purpose)

    case(
        "practice_document_pdf_ready",
        lambda: ready("document", "practice_material", "pdf"),
    )
    for purpose in ("lesson_media", "lesson_exercise_media", "teacher_identity_media"):
        for media_type, fmt in (
            ("document", "pdf"),
            ("image", "png"),
            ("video", "hls"),
            ("audio", "mp3"),
        ):
            case(
                "preserves_" + purpose + "_" + media_type,
                lambda purpose=purpose, media_type=media_type, fmt=fmt: ready(
                    media_type, purpose, fmt
                ),
            )
    case(
        "preserves_teacher_presence_image",
        lambda: ready("image", "teacher_presence_asset", "jpg"),
    )

    def refused(media_type, purpose, fmt, processing=True):
        asset = create(media_type, purpose)
        if processing:
            transition(asset, "uploaded")
            transition(asset, "processing")
        before = conn.execute(
            "select state::text,playback_format,playback_object_path from app.media_assets where id=%s",
            (asset,),
        ).fetchone()
        try:
            with conn.transaction():
                transition(asset, "ready", fmt, f"media/{asset}/playback/source.{fmt}")
        except Exception as exc:
            assert getattr(exc, "sqlstate", None) in {"P0001", "23514"}
        else:
            raise AssertionError("Unsupported ready transition accepted")
        assert (
            conn.execute(
                "select state::text,playback_format,playback_object_path from app.media_assets where id=%s",
                (asset,),
            ).fetchone()
            == before
        )

    case(
        "practice_wrong_document_format_refused",
        lambda: refused("document", "practice_material", "jpg"),
    )
    case(
        "practice_image_not_added", lambda: refused("image", "practice_material", "png")
    )
    case(
        "practice_video_not_added", lambda: refused("video", "practice_material", "hls")
    )
    case(
        "pending_cannot_skip_worker_processing",
        lambda: refused("document", "practice_material", "pdf", False),
    )
    case(
        "credential_document_not_added",
        lambda: refused("document", "credential_document", "pdf"),
    )

    for role in ("anon", "authenticated"):

        def denied(role=role):
            assert (
                conn.execute(
                    "select has_function_privilege(%s,%s,'EXECUTE')", (role, SIGNATURE)
                ).fetchone()[0]
                is False
            )
            try:
                with conn.transaction():
                    # Fixed compile-time role allowlist; no untrusted identifier.
                    conn.execute("set local role " + role)
                    transition(uuid4(), "ready", "pdf", "synthetic.pdf")
            except Exception as exc:
                assert getattr(exc, "sqlstate", None) == "42501"
            else:
                raise AssertionError("Client executed canonical worker")

        case(role + "_worker_execute_denied", denied)
    return results
