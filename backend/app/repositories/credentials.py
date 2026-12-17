
from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg import Error as PsycopgError
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row

from ..db import pool


async def bind_attempt_conduct(*, credential_id: str, attempt_id: str, conn: Any) -> dict[str, Any]:
    """Bind this issuance to its own acceptance using the SQL guard's digest."""
    async with conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("show TimeZone")
            timezone = (await cur.fetchone())["TimeZone"]
            await cur.execute("select set_config('TimeZone','UTC',true)")
            await cur.execute("""
                insert into app.credential_conduct_acceptance_bindings
                    (credential_id,attempt_id,evidence_sha256)
                select c.id,a.attempt_id,app.assessment_jsonb_sha256(jsonb_build_object(
                    'credential_id',c.id,'attempt_id',a.attempt_id,'accepted_at',a.accepted_at,
                    'text_version',a.text_version,'bundle_hash',a.bundle_hash))
                  from app.credentials c join app.assessment_conduct_acceptances a
                    on a.attempt_id=c.assessment_attempt_id
                 where c.id=%s::uuid and a.attempt_id=%s::uuid
                returning *
            """, (credential_id, attempt_id))
            row = await cur.fetchone()
            if row is None:
                raise RuntimeError("credential conduct acceptance missing")
            await cur.execute("select set_config('TimeZone',%s,true)", (timezone,))
            return dict(row)


class CredentialAlreadyActiveError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("an active credential already exists for the holder and family")


class CredentialAttemptAlreadyUsedError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("this attempt already issued a credential")


class CredentialNotFoundError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("credential does not exist")


class CredentialSubjectInactiveError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("access_denied")


class DefinitionApprovalRefusedError(RuntimeError):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class SignatureLockedError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("signature_locked")


class DefinitionAuthorityError(RuntimeError):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


_DEFINITION_COLUMNS = """
    course_family_id,
    title,
    title_status,
    title_approved_by,
    title_approved_at,
    examiner_user_id,
    examiner_signature_name,
    family_assessment_id,
    quality_assurance_confirmed_by,
    quality_assurance_confirmed_at,
    active,
    created_at,
    updated_at
"""

_CREDENTIAL_COLUMNS = """
    id,
    user_id,
    course_family_id,
    title,
    examiner_signature_name,
    assessment_attempt_id,
    assessment_version_id,
    conduct_accepted_at,
    enrollment_source_provenance,
    credential_number,
    issued_at,
    issued_by_authority,
    status,
    revoked_at,
    revocation_reason,
    revocation_actor
"""


def _constraint_name(exc: PsycopgError) -> str | None:
    diag = getattr(exc, "diag", None)
    return getattr(diag, "constraint_name", None)


async def _run(conn: Any | None, execute):
    if conn is not None:
        return await execute(conn)
    async with pool.connection() as active_conn:  # type: ignore
        result = await execute(active_conn)
        await active_conn.commit()
        return result


async def get_definition(
    *, course_family_id: str, conn: Any | None = None, for_update: bool = False
) -> dict[str, Any] | None:
    query = f"""
        select
            {_DEFINITION_COLUMNS}
        from app.credential_definitions
        where course_family_id = %s::uuid
        limit 1
    """
    if for_update:
        if conn is None:
            raise ValueError("a definition lock requires the caller's transaction")
        query += " for update"

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_family_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def get_active_credential(
    *, user_id: str, course_family_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    query = f"""
        select
            {_CREDENTIAL_COLUMNS}
        from app.credentials
        where user_id = %s::uuid
          and course_family_id = %s::uuid
          and status = 'active'::app.credential_status
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, course_family_id))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def family_has_credentials(*, course_family_id: str, conn: Any | None = None) -> bool:
    """Whether the family has ever issued a credential; from then on the examiner's signature
    name is locked (ACS01 §2 as amended by ACA02 §5.8, CRED01 Law 6)."""
    query = "select 1 from app.credentials where course_family_id = %s::uuid limit 1"

    async def _execute(active_conn: Any) -> bool:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_family_id,))
            return await cur.fetchone() is not None

    return await _run(conn, _execute)


async def get_credential_by_attempt(
    *, attempt_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    """The immutable issuance for exactly this attempt, including later revocation."""
    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"select {_CREDENTIAL_COLUMNS} from app.credentials "
                "where assessment_attempt_id = %s::uuid limit 1",
                (attempt_id,),
            )
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def next_credential_number(*, conn: Any, issued_at: datetime | None = None) -> str:
    """Sequence number with this issuance's UTC year (CRED01 Law 5, §7).

    The service supplies one DB-clock instant to this function and the insert.
    Direct callers also use the clock at allocation, never transaction start.
    """
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            "select nextval('app.credential_number_seq'), "
            "extract(year from coalesce(%s::timestamptz,clock_timestamp()) at time zone 'UTC')::integer",
            (issued_at,),
        )
        row = await cur.fetchone()
    return f"AV-{int(row[1]):04d}-{int(row[0]):06d}"


async def insert_credential(
    *,
    user_id: str,
    course_family_id: str,
    title: str,
    examiner_signature_name: str,
    assessment_attempt_id: str,
    assessment_version_id: str,
    conduct_accepted_at: Any,
    enrollment_source_provenance: str,
    credential_number: str,
    conn: Any,
    issued_at: datetime | None = None,
) -> dict[str, Any]:
    """The credential row; the caller writes the ``issued`` event in the same transaction."""
    query = f"""
        insert into app.credentials (
            user_id, course_family_id, title, examiner_signature_name,
            assessment_attempt_id, assessment_version_id, conduct_accepted_at,
            enrollment_source_provenance, credential_number, issued_at
        )
        values (
            %s::uuid, %s::uuid, %s, %s,
            %s::uuid, %s::uuid, %s::timestamptz,
            %s, %s, coalesce(%s::timestamptz,clock_timestamp())
        )
        returning
            {_CREDENTIAL_COLUMNS}
    """
    try:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    user_id,
                    course_family_id,
                    title,
                    examiner_signature_name,
                    assessment_attempt_id,
                    assessment_version_id,
                    conduct_accepted_at,
                    enrollment_source_provenance,
                    credential_number,
                    issued_at,
                ),
            )
            row = await cur.fetchone()
    except PsycopgError as exc:
        constraint_name = _constraint_name(exc) or ""
        if constraint_name == "credentials_one_active_per_family_idx":
            raise CredentialAlreadyActiveError() from exc
        if constraint_name == "credentials_attempt_key":
            raise CredentialAttemptAlreadyUsedError() from exc
        raise
    if row is None:
        raise RuntimeError("credential insert did not return a row")
    return dict(row)


async def insert_event(
    *,
    credential_id: str,
    event: str,
    actor: str | None = None,
    reason: str | None = None,
    conn: Any,
    created_at: datetime | None = None,
) -> dict[str, Any]:
    query = """
        insert into app.credential_events (credential_id, event, actor, reason, created_at)
        values (%s::uuid, %s::app.credential_event_kind, %s::uuid, %s, coalesce(%s::timestamptz,now()))
        returning id, credential_id, event, actor, reason, created_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (credential_id, event, actor, reason, created_at))
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("credential event insert did not return a row")
    return dict(row)


async def get_credential(
    *, credential_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    query = f"""
        select
            {_CREDENTIAL_COLUMNS}
        from app.credentials
        where id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (credential_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def list_user_credentials(
    *, user_id: str, conn: Any | None = None, active_subject_only: bool = False
) -> list[dict[str, Any]]:
    active_filter = """and exists (
        select 1 from app.auth_subjects subject
         where subject.user_id=app.credentials.user_id and subject.deletion_state='active'
    )""" if active_subject_only else ""
    query = f"""
        select
            {_CREDENTIAL_COLUMNS}
        from app.credentials
        where user_id = %s::uuid
        {active_filter}
        order by issued_at desc, id desc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


async def list_events(
    *, credential_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    query = """
        select id, credential_id, event, actor, reason, created_at
          from app.credential_events
         where credential_id = %s::uuid
         order by created_at asc, id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (credential_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


async def get_verification_facts(
    *, credential_number: str, conn: Any | None = None
) -> dict[str, Any] | None:
    """What verification may say, plus the two facts that decide whether the name may be said.

    ``holder_display_name`` is the profile's name; ``holder_shows_badges`` the current
    visibility flag (absent row = hidden); ``holder_subject_active`` false when the
    subject is tombstoned or anonymized. The service composes the public answer and never
    lets the last two leave the backend (CRED01 Law 8, Law 13).
    """
    query = """
        select c.credential_number,
               c.title,
               c.course_family_id,
               c.family_name_at_issuance as course_family_name,
               c.issued_at,
               c.status::text as status,
               c.revoked_at,
               v.version as assessment_version,
               p.display_name as holder_display_name,
               coalesce(cv.show_badges, false) as holder_shows_badges,
               (coalesce(to_jsonb(a) ->> 'deletion_state', 'active') = 'active'
                and (to_jsonb(a) ->> 'tombstoned_at') is null) as holder_subject_active
          from app.credentials as c
          join app.assessment_versions as v on v.id = c.assessment_version_id
          join app.auth_subjects as a on a.user_id = c.user_id
          left join app.profiles as p on p.user_id = c.user_id
          left join app.credential_visibility as cv on cv.user_id = c.user_id
         where c.credential_number = %s
         limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (credential_number,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def revoke_credential(
    *, credential_id: str, actor: str, reason: str, conn: Any
) -> dict[str, Any]:
    """active → revoked with its three fields; the caller writes the ``revoked`` event too."""
    from . import notification_email_dispatches

    await notification_email_dispatches.lock_protocol(conn=conn)
    # Read the immutable holder identity before taking source locks. The
    # credential UPDATE below serializes with the dispatcher's credential SHARE.
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("select user_id from app.credentials where id=%s::uuid", (credential_id,))
        identity = await cur.fetchone()
        if identity is None:
            raise CredentialNotFoundError()
        await cur.execute(
            "select user_id from app.auth_subjects where user_id=%s for share",
            (identity["user_id"],),
        )
        await cur.fetchone()
    query = f"""
        update app.credentials
           set status = 'revoked'::app.credential_status,
               revoked_at = clock_timestamp(),
               revocation_reason = %s,
               revocation_actor = %s::uuid
         where id = %s::uuid
           and status = 'active'::app.credential_status
        returning
            {_CREDENTIAL_COLUMNS}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (reason, actor, credential_id))
        row = await cur.fetchone()
    if row is None:
        raise CredentialNotFoundError()
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select d.id::text as id
              from app.notification_deliveries d
              join app.notifications n on n.id=d.notification_id
             where n.type='credential_issued'
               and n.user_id=%s
               and n.payload_json->>'credential_id'=%s
               and d.email_protocol_version=1
               and d.status='pending'
             order by d.id
            """,
            (identity["user_id"], str(credential_id)),
        )
        pending = await cur.fetchall()
    for delivery in pending:
        await notification_email_dispatches.suppress(
            conn=conn, delivery_id=delivery["id"], reason_code="credential_revoked",
        )
    return dict(row)


# ------------------------------------------------------------- visibility


async def get_visibility(
    *, user_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    """The current flag row, or None when no choice was ever recorded (hidden, CRED01 Law 9)."""
    query = """
        select user_id, show_badges, updated_at
          from app.credential_visibility
         where user_id = %s::uuid
         limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)


async def list_visibility_consents(
    *, user_id: str, conn: Any | None = None
) -> list[dict[str, Any]]:
    query = """
        select id, user_id, decision::text as decision, consent_text_version, decided_at, created_at
          from app.credential_visibility_consents
         where user_id = %s::uuid
         order by decided_at asc, id asc
    """

    async def _execute(active_conn: Any) -> list[dict[str, Any]]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    return await _run(conn, _execute)


async def record_visibility_decision(
    *, user_id: str, decision: str, consent_text_version: int, conn: Any | None = None
) -> dict[str, Any]:
    """One append-only consent row, then the current flag, in one transaction (CRED01 Law 9).

    The database refuses ``show_badges = true`` unless the latest consent says ``shown``,
    so the order here is the only order that works.
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        async with active_conn.transaction():  # type: ignore[attr-defined]
            async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                # Authentication may precede a concurrent account closure.
                # Reserve the canonical subject before consent/flag writes and
                # retain this lock until the caller's transaction commits.
                await cur.execute("select app.assessment_lock_protocol()")
                await cur.execute(
                    "select deletion_state::text as state from app.auth_subjects "
                    "where user_id=%s::uuid for share", (user_id,),
                )
                subject = await cur.fetchone()
                if subject is None or subject["state"] != "active":
                    raise CredentialSubjectInactiveError()
                await cur.execute(
                    """
                    insert into app.credential_visibility_consents (user_id, decision, consent_text_version)
                    values (%s::uuid, %s::app.credential_visibility_decision, %s)
                    returning id, user_id, decision::text as decision, consent_text_version, decided_at, created_at
                    """,
                    (user_id, decision, consent_text_version),
                )
                consent = await cur.fetchone()
                await cur.execute(
                    """
                    insert into app.credential_visibility (user_id, show_badges, updated_at)
                    values (%s::uuid, %s, now())
                    on conflict (user_id) do update
                        set show_badges = excluded.show_badges,
                            updated_at = now()
                    returning user_id, show_badges, updated_at
                    """,
                    (user_id, decision == "shown"),
                )
                flag = await cur.fetchone()
        if consent is None or flag is None:
            raise RuntimeError("visibility decision did not return its rows")
        return {**dict(consent), "show_badges": bool(flag["show_badges"])}

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore
        return await _execute(active_conn)


# ------------------------------------------------------------ definitions


async def lock_definition_scope(
    *, course_family_id: str, subject_ids: list[str], conn: Any,
) -> dict[str, Any] | None:
    """Reserve definition actors and owners before locking the definition.

    The same family mutex precedes issuance, so the signature check remains
    true through commit. SHARE keeps actor authority and family ownership
    stable while the caller checks them; no subject lock is acquired later.
    """
    from . import assessments
    from . import assessment_reviews

    await assessment_reviews.reserve_source_change(family_ids=[course_family_id], subject_ids=subject_ids, conn=conn)

    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("select app.assessment_lock_protocol()")
        if subject_ids:
            await cur.execute(
                "select user_id from app.auth_subjects "
                "where user_id=any(%s::uuid[]) order by user_id for share",
                (sorted(set(subject_ids)),),
            )
            await cur.fetchall()
        await cur.execute(
            "select id,name,teacher_id from app.course_families "
            "where id=%s::uuid for share", (course_family_id,),
        )
        family = await cur.fetchone()
        await cur.execute("select set_config('app.assessment_protocol','1',true)")
    if family is None:
        return None
    await assessments.lock_assessment_family(course_family_id=course_family_id, conn=conn)
    assessment = await assessments.get_family_assessment(course_family_id=course_family_id, conn=conn)
    if assessment is not None:
        await assessments.lock_assessment_candidate(assessment_id=str(assessment["id"]), conn=conn)
    return dict(family)


async def upsert_definition(
    *,
    course_family_id: str,
    title: str,
    examiner_user_id: str,
    examiner_signature_name: str,
    quality_assurance_confirmed: bool,
    confirmed_by: str,
    family_assessment_id: str | None,
    conn: Any | None = None,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    query = (
        f"""
        insert into app.credential_definitions (
            course_family_id, title, examiner_user_id, examiner_signature_name,
            family_assessment_id, quality_assurance_confirmed_by, quality_assurance_confirmed_at
        )
        values (
            %s::uuid, %s, %s::uuid, %s,
            %s::uuid,
            case when %s then %s::uuid else null end,
            case when %s then now() else null end
        )
        on conflict (course_family_id) do update
           set title_status = case
                   when app.credential_definitions.title = excluded.title
                   then app.credential_definitions.title_status
                   else 'proposed'::app.credential_title_status end,
               title_approved_by = case
                   when app.credential_definitions.title = excluded.title
                   then app.credential_definitions.title_approved_by else null end,
               title_approved_at = case
                   when app.credential_definitions.title = excluded.title
                   then app.credential_definitions.title_approved_at else null end,
               title = excluded.title,
               examiner_user_id = excluded.examiner_user_id,
               examiner_signature_name = excluded.examiner_signature_name,
"""
        "               family_assessment_id = coalesce(excluded.family_assessment_id, "
        "app.credential_definitions.family_assessment_id),\n"
        f"""               quality_assurance_confirmed_by = excluded.quality_assurance_confirmed_by,
               quality_assurance_confirmed_at = excluded.quality_assurance_confirmed_at,
               active = false,
               updated_at = now()
        returning
            {_DEFINITION_COLUMNS}
    """
    )

    async def _execute(active_conn: Any) -> dict[str, Any]:
        family = await lock_definition_scope(
            course_family_id=course_family_id,
            subject_ids=[examiner_user_id, confirmed_by, *([actor_user_id] if actor_user_id else [])],
            conn=active_conn,
        )
        if actor_user_id is not None:
            if family is None:
                raise DefinitionAuthorityError("family_not_found")
            async with active_conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    "select role::text as role,deletion_state::text as deletion_state "
                    "from app.auth_subjects where user_id=%s::uuid", (actor_user_id,),
                )
                actor = await cur.fetchone()
            if (actor is None or actor["role"] != "teacher" or actor["deletion_state"] != "active"
                    or str(family["teacher_id"]) != actor_user_id):
                raise DefinitionAuthorityError("not_family_owner")
        existing = await get_definition(course_family_id=course_family_id, conn=active_conn, for_update=True)
        async with active_conn.cursor() as cur:
            await cur.execute(
                (
                    'select 1 from app.assessment_review_heads h join app.assessment_versions v on '
                    'v.id=h.assessment_version_id\n'
                    '                join app.assessments a on a.id=v.assessment_id where a.course_family_id=%s::uuid '
                    "and h.state in ('requested','approved')"
                ),
                (course_family_id,),
            )
            if await cur.fetchone():
                from . import assessments
                raise assessments.AssessmentPublicationRefusedError(["review_locked"])
        if (existing is not None and existing["examiner_signature_name"] != examiner_signature_name
                and await family_has_credentials(course_family_id=course_family_id, conn=active_conn)):
            raise SignatureLockedError()
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    course_family_id,
                    title,
                    examiner_user_id,
                    examiner_signature_name,
                    family_assessment_id,
                    quality_assurance_confirmed,
                    confirmed_by,
                    quality_assurance_confirmed,
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise RuntimeError("credential definition upsert did not return a row")
        recomputed = await recompute_definition_readiness(
            course_family_id=course_family_id, conn=active_conn
        )
        return recomputed if recomputed is not None else dict(row)

    async def _transaction(active_conn: Any) -> dict[str, Any]:
        # Always use a savepoint inside a supplied transaction. A caller may
        # catch a refusal without retaining any part of a definition mutation.
        if conn is not None and active_conn.info.transaction_status == TransactionStatus.IDLE:
            await active_conn.execute("select 1")
        try:
            async with active_conn.transaction():
                return await _execute(active_conn)
        except PsycopgError as exc:
            if getattr(exc.diag, "message_primary", None) == "assessment_review_locked":
                from . import assessments
                raise assessments.AssessmentPublicationRefusedError(["review_locked"]) from exc
            raise

    return await _run(conn, _transaction)


async def bind_definition_assessment(
    *, course_family_id: str, family_assessment_id: str, conn: Any
) -> dict[str, Any] | None:
    """Binds a created diploma test to the family's existing, still unbound definition in the
    caller's transaction (ACA02 §5.6); the database checks that the test is the family's own."""
    if conn is None:
        raise ValueError("binding a definition requires the caller's transaction")
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """update app.credential_definitions
                  set family_assessment_id = %s::uuid, updated_at = now()
                where course_family_id = %s::uuid
                  and family_assessment_id is null""",
            (family_assessment_id, course_family_id),
        )
        bound = cur.rowcount == 1
    if not bound:
        return None
    return await recompute_definition_readiness(course_family_id=course_family_id, conn=conn)


async def unbind_definition_assessment(*, family_assessment_id: str, conn: Any) -> dict[str, Any] | None:
    """Unbinds the family's definition from a diploma test about to be deleted, in the same
    transaction (ASMT01 Law 15 as amended by ACA02 §4.6); ``active`` falls with the binding."""
    if conn is None:
        raise ValueError("unbinding a definition requires the caller's transaction")
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """update app.credential_definitions
                  set family_assessment_id = null, active = false, updated_at = now()
                where family_assessment_id = %s::uuid
            returning course_family_id""",
            (family_assessment_id,),
        )
        row = await cur.fetchone()
    if row is None:
        return None
    return await recompute_definition_readiness(course_family_id=str(row["course_family_id"]), conn=conn)


async def approve_definition_title(
    *, course_family_id: str, expected_title: str,
    expected_definition_updated_at: datetime, operator_user_id: str, conn: Any,
) -> dict[str, Any]:
    """DCSA01: approve exactly the locked proposal, with no replacement wording.

    A replay using the returned already-approved revision is read-only. A stale
    pre-approval revision must reload, just like an intervening teacher edit.
    """
    if conn is None:
        raise ValueError("title approval requires the caller's transaction")
    if (not isinstance(expected_definition_updated_at, datetime)
            or expected_definition_updated_at.tzinfo is None
            or expected_definition_updated_at.utcoffset() is None):
        raise ValueError("title revision must be an aware timestamp")
    definition = await get_definition(course_family_id=course_family_id, conn=conn, for_update=True)
    if definition is None:
        raise DefinitionApprovalRefusedError("definition_missing")
    if (definition["title"] != expected_title
            or definition["updated_at"] != expected_definition_updated_at):
        raise DefinitionApprovalRefusedError("title_changed")
    if (str(definition["title_status"]) == "approved"
            and definition.get("title_approved_by") is not None
            and definition.get("title_approved_at") is not None):
        return definition
    async with conn.cursor() as cur:
        await cur.execute(
            """update app.credential_definitions
                  set title_status = 'approved'::app.credential_title_status,
                      title_approved_by = %s::uuid, title_approved_at = clock_timestamp(),
                      updated_at = clock_timestamp()
                where course_family_id = %s::uuid""",
            (operator_user_id, course_family_id),
        )
    result = await recompute_definition_readiness(course_family_id=course_family_id, conn=conn)
    if result is None:
        raise RuntimeError("locked credential definition disappeared")
    return result


async def recompute_definition_readiness(
    *, course_family_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    query = f"""
        update app.credential_definitions d
           set active = (
                   d.title_status = 'approved'::app.credential_title_status
                   and d.title_approved_by is not null
                   and d.title_approved_at is not null
                   and d.examiner_user_id is not null
                   and btrim(d.examiner_signature_name) <> ''
                   and d.quality_assurance_confirmed_at is not null
                   and d.quality_assurance_confirmed_by is not null
                   and d.family_assessment_id is not null
                   and exists (
                       select 1 from app.assessment_versions v
                        where v.assessment_id = d.family_assessment_id
                          and v.operator_approved_at is not null
                          and v.operator_approved_by is not null
                          and v.question_bank_hash is not null
                          and cardinality(v.lesson_ids) > 0
                          and v.published_at is not null
                          and not exists (
                              select 1 from app.assessment_version_retirements r
                               where r.version_id = v.id
                          )
                   )
               ),
               updated_at = now()
         where d.course_family_id = %s::uuid
        returning
            {_DEFINITION_COLUMNS}
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_family_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    return await _run(conn, _execute)
