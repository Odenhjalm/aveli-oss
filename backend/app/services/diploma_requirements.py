"""C2 requirement authoring, exact pins and learner projections (DPP-M01)."""

from __future__ import annotations

from typing import Any

from ..repositories import diploma_requirements as repo
from ..schemas.diploma_requirements import DraftPut, Publish
from . import courses_service, practice_policy, text_catalog_service as catalog
from .practice_reflection_registry import selectable

LEARNER = "assessment.learner.v1"
STUDIO = "assessment.studio.v1"
KINDS = ["subtests", "final_exam", "practice"]


def text(key: str, *, studio: bool = False, **args: Any) -> str:
    text_id = (
        key
        if key.startswith("assessment.")
        else f"assessment.{'studio' if studio else 'learner'}.requirements.{key}"
    )
    return str(
        catalog.get_bundle(STUDIO if studio else LEARNER, "sv-SE")["texts"][text_id]
    ).format(**args)


class DiplomaRequirementsError(RuntimeError):
    def __init__(
        self,
        code: str,
        status_code: int = 409,
        *,
        studio: bool = False,
        recovery_family_id: str | None = None,
        recovery_attempt_id: str | None = None,
        prepass: bool = False,
    ):
        self.code, self.status_code, self.studio = code, status_code, studio
        self.recovery_family_id, self.recovery_attempt_id = (
            recovery_family_id,
            recovery_attempt_id,
        )
        self.prepass = prepass
        super().__init__(code)

    def detail(self) -> dict:
        if (
            self.code == "qualification_evidence_unavailable"
            and self.recovery_family_id
            and self.recovery_attempt_id
        ):
            return {
                "read_state": "recovery",
                "code": self.code,
                "recovery": {
                    "state": "required",
                    "recovery_ref": None,
                    "presentation": {
                        "body": text("assessment.learner.diploma.recovery.required")
                    },
                    "action": {
                        "kind": "request_recovery",
                        "target": {
                            "course_family_id": self.recovery_family_id,
                            "attempt_id": self.recovery_attempt_id,
                        },
                        "presentation": {
                            "label": text("assessment.learner.diploma.recovery.request")
                        },
                    },
                },
            }
        keys = {
            "course_family_not_found": "family_not_found"
            if self.studio
            else "assessment.learner.refused.assessment_not_found",
            "assessment_access_denied": "assessment.learner.refused.access_denied",
            "requirements_version_mismatch": "version_mismatch",
            "requirement_type_unsupported": "unsupported",
            "requirements_draft_changed": "changed",
            "requirements_invalid": "invalid",
            "requirements_qualification_policy_invalid": "qualification_policy_invalid",
            "requirements_qualification_policy_update_required": "qualification_policy_update_required",
            "requirements_not_published": "unpublished",
            "restart_context_changed": "restart_changed",
            "restart_target_required": "restart_required",
            "qualification_round_transition_pending": "transition_pending",
            "qualification_evidence_unavailable": "assessment.learner.diploma.recovery.required",
            "command_conflict": "changed" if self.studio else "version_mismatch",
            "no_draft": "state.none",
            "gate_closed": "assessment.learner.refused.gate_closed",
        }
        return {
            "code": self.code,
            "facts": {},
            "message": text(keys[self.code], studio=self.studio),
        }


async def require_family_owner(conn: Any, family_id: str, actor_id: str) -> dict:
    family = await repo.family(conn, family_id)
    if family is None or str(family["teacher_id"]) != actor_id:
        raise DiplomaRequirementsError("course_family_not_found", 404, studio=True)
    await repo.lock(conn, [actor_id], [family_id])
    family = await repo.family(conn, family_id)
    active = await repo.one(
        conn, "select app.dpp_subject_active(%s) as active", (actor_id,)
    )
    if not family or str(family["teacher_id"]) != actor_id or not active["active"]:
        raise DiplomaRequirementsError("course_family_not_found", 404, studio=True)
    return family


async def require_family_access(conn: Any, subject_id: str, family_id: str) -> None:
    if await repo.family(conn, family_id) is None:
        raise DiplomaRequirementsError("course_family_not_found", 404)
    await repo.lock(conn, [subject_id], [family_id])
    active = await repo.one(
        conn, "select app.dpp_subject_active(%s) as active", (subject_id,)
    )
    if not active["active"]:
        raise DiplomaRequirementsError("assessment_access_denied", 403)
    courses = await repo.many(
        conn, "select id from app.courses where course_group_id=%s", (family_id,)
    )
    for course in courses:
        access = await courses_service.read_canonical_course_access(
            subject_id, str(course["id"]), conn=conn
        )
        if access.get("can_access"):
            return
    raise DiplomaRequirementsError("assessment_access_denied", 403)


def ensure_supported(version: dict, *, studio: bool = False) -> None:
    if list(version["requirement_kinds"]) != KINDS or version["policy_kind"] not in practice_policy.KINDS:
        raise DiplomaRequirementsError("requirement_type_unsupported", studio=studio)


def qualification_policy(version: dict) -> dict:
    ensure_supported(version)
    if version["policy_kind"] == "legacy_unique_recipients":
        return {
            "kind": "legacy_recipient_count_v1",
            "minimum_unique_recipients": version["minimum_unique_recipients"],
        }
    if version["policy_kind"] == practice_policy.TEACHER_SET:
        return {
            "kind": "teacher_set_recipient_count_v1",
            "required_recipient_count": version["minimum_unique_recipients"],
        }
    return {
        "kind": "qualified_recipients_or_teacher_v1",
        "peer_approvals_required": 3,
        "teacher_approvals_required": 1,
    }


def practice_progress(version: dict, counts: dict[str, int]) -> dict:
    policy = qualification_policy(version)
    if policy["kind"] == "legacy_recipient_count_v1":
        required = policy["minimum_unique_recipients"]
        return {
            "qualification_policy_kind": policy["kind"],
            "counted_recipient_count": counts["legacy"],
            "required_count": required,
            "fulfilled": counts["legacy"] >= required,
        }
    if policy["kind"] == "teacher_set_recipient_count_v1":
        return {
            "qualification_policy_kind": policy["kind"],
            "approved_recipient_count": counts["qualified_recipients"],
            "required_count": policy["required_recipient_count"],
            "teacher_approved": bool(counts["teacher_approved"] or counts["family_teacher"]),
            "fulfilled": practice_policy.fulfilled(version, counts),
        }
    return {
        "qualification_policy_kind": policy["kind"],
        "diploma_peers": {
            "qualified_count": counts["diploma_peers"],
            "required_count": 3,
        },
        "teacher": {"qualified_count": counts["teacher"], "required_count": 1},
        "fulfilled": counts["diploma_peers"] >= 3 or counts["teacher"] >= 1,
    }


async def resolve_round(
    conn: Any,
    *,
    subject_id: str,
    family_id: str,
    round_ref: str | None = None,
    requirements_version_ref: str | None = None,
    result_read: bool = False,
) -> dict:
    """Exact same-transaction read shared with C3. No new pin or current fallback."""
    if await repo.family(conn, family_id) is None:
        raise DiplomaRequirementsError("course_family_not_found", 404)
    if result_read:
        await repo.lock_result_sources(conn, subject_id, family_id)
    else:
        await repo.lock(conn, [subject_id], [family_id])
    active = await repo.one(
        conn, "select app.dpp_subject_active(%s) as active", (subject_id,)
    )
    if not active["active"]:
        raise DiplomaRequirementsError("assessment_access_denied", 403)
    round_row = (
        await repo.owned_round(conn, subject_id, family_id, round_ref)
        if round_ref
        else await repo.current_round(conn, subject_id, family_id)
    )
    if round_row is None:
        raise DiplomaRequirementsError("course_family_not_found", 404)
    if requirements_version_ref is not None:
        known_version = (
            await repo.one(
                conn,
                "select id from app.dpp_requirement_versions where family_id=%s and id=%s",
                (family_id, repo.uuid_ref(requirements_version_ref)),
            )
            if repo.uuid_ref(requirements_version_ref)
            else None
        )
        if known_version is None:
            raise DiplomaRequirementsError("course_family_not_found", 404)
    chain = await repo.round_chain(conn, str(round_row["id"]))
    pin, version, binding = chain["pin"], chain["version"], chain["pass_binding"]
    if pin is None:
        passed = await repo.many(
            conn,
            """select a.id from app.assessment_attempts a
            join app.assessment_versions v on v.id=a.version_id join app.assessments test on test.id=v.assessment_id
            where a.user_id=%s and a.passed and test.course_family_id=%s and test.scope::text='family'""",
            (subject_id, family_id),
        )
        own_pass = None
        for attempt in passed:
            bound = await repo.round_for_attempt(
                conn,
                subject_id=subject_id,
                family_id=family_id,
                attempt_id=str(attempt["id"]),
            )
            if bound and bound["id"] == round_row["id"]:
                own_pass = attempt
                break
        if own_pass is None:
            raise DiplomaRequirementsError("course_family_not_found", 404, prepass=True)
        raise DiplomaRequirementsError(
            "qualification_evidence_unavailable",
            recovery_family_id=family_id,
            recovery_attempt_id=str(own_pass["id"]),
        )
    if not pin or not version or not binding or not chain["admission"]:
        raise DiplomaRequirementsError(
            "qualification_evidence_unavailable",
            recovery_family_id=family_id,
            recovery_attempt_id=str(
                pin["passed_attempt_id"] if pin else round_row["first_attempt_id"]
            ),
        )
    if any(
        str(pin[key]) != expected
        for key, expected in (
            ("subject_id", subject_id),
            ("family_id", family_id),
            ("round_id", str(round_row["id"])),
        )
    ) or str(binding["attempt_id"]) != str(pin["passed_attempt_id"]):
        raise DiplomaRequirementsError(
            "qualification_evidence_unavailable",
            recovery_family_id=family_id,
            recovery_attempt_id=str(round_row["first_attempt_id"]),
        )
    try:
        ensure_supported(version)
    except DiplomaRequirementsError as exc:
        raise DiplomaRequirementsError(
            "qualification_evidence_unavailable",
            recovery_family_id=family_id,
            recovery_attempt_id=str(pin["passed_attempt_id"]),
        ) from exc
    if requirements_version_ref is not None and requirements_version_ref != str(
        version["id"]
    ):
        raise DiplomaRequirementsError("requirements_version_mismatch")
    counter = repo.practice_facts if version["policy_kind"] == practice_policy.TEACHER_SET else repo.qualification_counts
    counts = await counter(
        conn,
        round_id=str(round_row["id"]),
        pin_id=str(pin["id"]),
        credential_id=str(chain["credential"]["id"]) if chain["credential"] else None,
    )
    active = await repo.one(
        conn,
        "select * from app.credentials where user_id=%s and course_family_id=%s and status::text='active' order by issued_at desc,id limit 1",
        (subject_id, family_id),
    )
    return {
        "round": round_row,
        **chain,
        "active_family_credential": active,
        "practice_progress": practice_progress(version, counts),
    }


async def material_reference_catalog(conn: Any, family_id: str) -> dict:
    pdfs = await repo.many(
        conn,
        "select media_asset_id,label from app.dpp_material_registrations where family_id=%s order by registered_at,media_asset_id",
        (family_id,),
    )
    templates = await repo.many(
        conn,
        "select * from app.dpp_reflection_templates where family_id=%s order by registered_at,id",
        (family_id,),
    )
    return {
        "pdf_template_options": [
            {"ref": str(row["media_asset_id"]), "presentation": {"label": row["label"]}}
            for row in pdfs
        ],
        "reflection_template_options": [
            {"ref": row["definition_ref"], "presentation": {"label": row["label"]}}
            for row in templates
            if selectable(row)
        ],
        "registration_actions": [
            {
                "kind": "register_pdf_template",
                "target": {"course_family_id": family_id},
                "presentation": {
                    "label": str(
                        catalog.get_bundle("practice.material.v1", "sv-SE")["texts"][
                            "practice.material.register.action"
                        ]
                    )
                },
            }
        ],
    }


async def references(conn: Any, row: dict, *, draft: bool = False) -> dict:
    pdfs = await repo.materials(conn, row, is_draft=draft)
    template = await repo.template(
        conn,
        family_id=str(row["family_id"]),
        template_id=str(row["reflection_template_id"]),
    )
    if template is None:
        raise DiplomaRequirementsError("qualification_evidence_unavailable")
    return {
        "pdf_templates": [
            {"ref": str(p["media_asset_id"]), "presentation": {"label": p["label"]}}
            for p in pdfs
        ],
        "reflection_template": {
            "ref": template["definition_ref"],
            "presentation": {"label": template["label"]},
        },
    }


async def practice_definition(conn: Any, row: dict) -> dict:
    refs = await references(conn, row)
    policy = qualification_policy(row)
    body = (
        text(
            "material_body",
            krav=policy["minimum_unique_recipients"],
            minuter=row["required_duration_minutes"],
        )
        if policy["kind"] == "legacy_recipient_count_v1"
        else text(
            "material_body_teacher_set",
            krav=policy["required_recipient_count"],
            minuter=row["required_duration_minutes"],
        )
        if policy["kind"] == "teacher_set_recipient_count_v1"
        else text("material_body_qualified", minuter=row["required_duration_minutes"])
    )
    return {
        "qualification_policy": policy,
        "required_duration_minutes": row["required_duration_minutes"],
        "material": {
            "content_ref": str(row["id"]),
            "method_text": row["method_text"],
            "pdf_template_refs": [p["ref"] for p in refs["pdf_templates"]],
            "reflection_template_ref": refs["reflection_template"]["ref"],
            "reference_presentation": refs,
            "presentation": {"title": text("material_title"), "body": body},
        },
    }


async def studio_version(conn: Any, row: dict, *, draft: bool) -> dict:
    ensure_supported(row, studio=True)
    refs = await references(conn, row, draft=draft)
    policy = qualification_policy(row)
    policy_text = (
        text(
            "qualification_policy_legacy",
            studio=True,
            krav=policy["minimum_unique_recipients"],
        )
        if policy["kind"] == "legacy_recipient_count_v1"
        else text(
            "qualification_policy_teacher_set",
            studio=True,
            krav=policy["required_recipient_count"],
        )
        if policy["kind"] == "teacher_set_recipient_count_v1"
        else text("qualification_policy_qualified", studio=True)
    )
    requirements = [
        {
            "requirement_type": kind,
            "presentation": {"title": text(f"row.{kind}", studio=True)},
        }
        for kind in KINDS
    ]
    requirements[2].update(
        qualification_policy=policy,
        required_duration_minutes=row["required_duration_minutes"],
        method_text=row["method_text"],
        pdf_template_refs=[p["ref"] for p in refs["pdf_templates"]],
        reflection_template_ref=refs["reflection_template"]["ref"],
    )
    requirements[2]["presentation"]["qualification_policy_body"] = policy_text
    return {
        **(
            {"revision": str(row["id"])}
            if draft
            else {
                "requirements_version_ref": str(row["id"]),
                "practice_content_ref": str(row["id"]),
            }
        ),
        "requirements": requirements,
        "reference_presentation": refs,
    }


async def studio_read(conn: Any, *, family_id: str, actor_id: str) -> dict:
    await require_family_owner(conn, family_id, actor_id)
    draft, published = (
        await repo.draft(conn, family_id),
        await repo.published(conn, family_id),
    )
    if draft and published and draft["id"] == published["draft_id"]:
        draft = None
    actions = [
        {
            "kind": "save_requirements_draft",
            "target": {"course_family_id": family_id},
            "presentation": {"label": text("save", studio=True)},
        }
    ]
    if draft:
        actions.append(
            {
                "kind": "publish_requirements",
                "target": {
                    "course_family_id": family_id,
                    "expected_draft_revision": str(draft["id"]),
                },
                "presentation": {"label": text("publish", studio=True)},
            }
        )
    return {
        "course_family_id": family_id,
        "draft": await studio_version(conn, draft, draft=True) if draft else None,
        "published": await studio_version(conn, published, draft=False)
        if published
        else None,
        "actions": actions,
        "material_reference_catalog": await material_reference_catalog(conn, family_id),
        "status_presentation": {
            "body": text(
                "state.draft_unpublished"
                if draft
                else "state.published"
                if published
                else "state.none",
                studio=True,
            )
        },
        "field_presentation": {
            key: {"label": text(value, studio=True)}
            for key, value in {
                "qualification_policy": "qualification_policy",
                "required_recipient_count": "recipient_count",
                "required_duration_minutes": "duration",
                "method_text": "method",
                "pdf_template_refs": "pdf_templates",
                "reflection_template_ref": "reflection_template",
            }.items()
        },
        "presentation": {
            "title": text("title", studio=True),
            "body": text("body", studio=True),
        },
    }


async def _draft_payload(conn: Any, row: dict) -> dict:
    refs = await references(conn, row, draft=True)
    policy = qualification_policy(row)
    if policy["kind"] == "qualified_recipients_or_teacher_v1":
        policy = {"kind": policy["kind"]}
    previous = await repo.one(
        conn,
        "select id from app.dpp_requirement_drafts where family_id=%s and revision=%s",
        (row["family_id"], row["revision"] - 1),
    )
    if previous and await repo.one(
        conn,
        "select id from app.dpp_requirement_versions where draft_id=%s and published_at<=%s",
        (previous["id"], row["saved_at"]),
    ):
        previous = None
    return {
        "expected_draft_revision": str(previous["id"]) if previous else None,
        "requirements": [
            {"requirement_type": "subtests"},
            {"requirement_type": "final_exam"},
            {
                "requirement_type": "practice",
                "qualification_policy": policy,
                "required_duration_minutes": row["required_duration_minutes"],
                "method_text": row["method_text"],
                "pdf_template_refs": [p["ref"] for p in refs["pdf_templates"]],
                "reflection_template_ref": refs["reflection_template"]["ref"],
            },
        ],
    }


async def save_draft(
    conn: Any, *, family_id: str, actor_id: str, payload: DraftPut
) -> tuple[dict, int]:
    await require_family_owner(conn, family_id, actor_id)
    await repo.lock(conn, [actor_id], [family_id])
    command = await repo.command(conn, actor_id, str(payload.command_id))
    body = payload.model_dump(mode="json", exclude={"command_id"})
    if command:
        if (
            command["domain"] != "requirements"
            or command["operation"] != "save"
            or str(command["family_id"]) != family_id
        ):
            raise DiplomaRequirementsError("command_conflict", studio=True)
        row = await repo.one(
            conn,
            "select * from app.dpp_requirement_drafts where id=%s",
            (command["result_ref"],),
        )
        if not row or await _draft_payload(conn, row) != body:
            raise DiplomaRequirementsError("command_conflict", studio=True)
        return await _command_projection(
            conn, family_id, actor_id, payload.command_id, "save", row, None, True
        ), 200
    current = await repo.draft(conn, family_id)
    current_publication = await repo.published(conn, family_id)
    displayed_draft = (
        current
        if current
        and (
            not current_publication or current_publication["draft_id"] != current["id"]
        )
        else None
    )
    if payload.expected_draft_revision != (
        str(displayed_draft["id"]) if displayed_draft else None
    ):
        raise DiplomaRequirementsError("requirements_draft_changed", studio=True)
    practice = payload.requirements[2]
    teacher_set = practice.qualification_policy.kind == "teacher_set_recipient_count_v1"
    if not teacher_set and practice.qualification_policy.kind != "qualified_recipients_or_teacher_v1":
        raise DiplomaRequirementsError(
            "requirements_qualification_policy_invalid", studio=True
        )
    template = await repo.template(
        conn, family_id=family_id, ref=practice.reflection_template_ref
    )
    if not template or not selectable(template):
        raise DiplomaRequirementsError("requirements_invalid", 422, studio=True)
    for ref in practice.pdf_template_refs:
        if repo.uuid_ref(ref) is None or not await repo.one(
            conn,
            "select media_asset_id from app.dpp_material_registrations where family_id=%s and media_asset_id=%s",
            (family_id, ref),
        ):
            raise DiplomaRequirementsError("requirements_invalid", 422, studio=True)
    row = await repo.one(
        conn,
        """insert into app.dpp_requirement_drafts
        (family_id,revision,policy_kind,minimum_unique_recipients,required_duration_minutes,method_text,reflection_template_id,authored_by_subject_id)
        values(%s,%s,%s,%s,%s,%s,%s,%s) returning *""",
        (
            family_id,
            current["revision"] + 1 if current else 1,
            practice_policy.TEACHER_SET if teacher_set else practice_policy.PEERS_OR_TEACHER,
            practice.qualification_policy.required_recipient_count if teacher_set else None,
            practice.required_duration_minutes,
            practice.method_text,
            template["id"],
            actor_id,
        ),
    )
    for index, ref in enumerate(practice.pdf_template_refs):
        await repo.execute(
            conn,
            "insert into app.dpp_draft_materials(draft_id,family_id,media_asset_id,position) values(%s,%s,%s,%s)",
            (row["id"], family_id, ref, index),
        )
    await repo.record_command(
        conn,
        actor_id=actor_id,
        command_id=str(payload.command_id),
        domain="requirements",
        operation="save",
        family_id=family_id,
        revision_ref=str(row["id"]),
        outcome="saved",
        result_ref=str(row["id"]),
    )
    return await _command_projection(
        conn, family_id, actor_id, payload.command_id, "save", row, None, False
    ), 200


async def publish(
    conn: Any, *, family_id: str, actor_id: str, payload: Publish
) -> tuple[dict, int]:
    await require_family_owner(conn, family_id, actor_id)
    await repo.lock(conn, [actor_id], [family_id])
    command = await repo.command(conn, actor_id, str(payload.command_id))
    if command:
        if (
            command["domain"] != "requirements"
            or command["operation"] != "publish"
            or str(command["family_id"]) != family_id
            or str(command["bound_revision_ref"]) != payload.expected_draft_revision
        ):
            raise DiplomaRequirementsError("command_conflict", studio=True)
        row = await repo.one(
            conn,
            "select * from app.dpp_requirement_versions where id=%s",
            (command["result_ref"],),
        )
        draft = await repo.one(
            conn,
            "select * from app.dpp_requirement_drafts where id=%s",
            (row["draft_id"],),
        )
        return await _command_projection(
            conn, family_id, actor_id, payload.command_id, "publish", draft, row, True
        ), 200
    draft, prior = (
        await repo.draft(conn, family_id),
        await repo.published(conn, family_id),
    )
    if not draft or (prior and prior["draft_id"] == draft["id"]):
        raise DiplomaRequirementsError("no_draft", studio=True)
    if str(draft["id"]) != payload.expected_draft_revision:
        raise DiplomaRequirementsError("requirements_draft_changed", studio=True)
    ensure_supported(draft, studio=True)
    if not practice_policy.uses_qualified_branches(draft["policy_kind"]):
        raise DiplomaRequirementsError(
            "requirements_qualification_policy_update_required", studio=True
        )
    version = await repo.one(
        conn,
        """insert into app.dpp_requirement_versions
        (family_id,version,draft_id,policy_kind,minimum_unique_recipients,required_duration_minutes,method_text,reflection_template_id,policy_ref,published_by_subject_id)
        values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning *""",
        (
            family_id,
            prior["version"] + 1 if prior else 1,
            draft["id"],
            draft["policy_kind"],
            draft["minimum_unique_recipients"],
            draft["required_duration_minutes"],
            draft["method_text"],
            draft["reflection_template_id"],
            "DPP-PRACTICE-TEACHER-THRESHOLD-AMENDMENT-v1"
            if draft["policy_kind"] == practice_policy.TEACHER_SET
            else "DPP-PRACTICE-QUALIFICATION-AMENDMENT-v1",
            actor_id,
        ),
    )
    await repo.execute(
        conn,
        """insert into app.dpp_requirement_materials(version_id,family_id,media_asset_id,position)
        select %s,family_id,media_asset_id,position from app.dpp_draft_materials where draft_id=%s""",
        (version["id"], draft["id"]),
    )
    await repo.execute(
        conn,
        """insert into app.dpp_family_requirement_heads(family_id,version_id) values(%s,%s)
        on conflict(family_id) do update set version_id=excluded.version_id,changed_at=clock_timestamp()""",
        (family_id, version["id"]),
    )
    await repo.record_command(
        conn,
        actor_id=actor_id,
        command_id=str(payload.command_id),
        domain="requirements",
        operation="publish",
        family_id=family_id,
        revision_ref=str(draft["id"]),
        outcome="published",
        result_ref=str(version["id"]),
    )
    return await _command_projection(
        conn, family_id, actor_id, payload.command_id, "publish", draft, version, False
    ), 201


async def _command_projection(
    conn, family_id, actor_id, command_id, action, draft, version, replayed
):
    result = await studio_read(conn, family_id=family_id, actor_id=actor_id)
    result["command"] = {
        "id": str(command_id),
        "action": action,
        "resolution": "saved" if action == "save" else "published",
        "replayed": replayed,
        "original_http_status": 200 if action == "save" else 201,
        "draft_revision": str(draft["id"]),
        "requirements_version_ref": str(version["id"]) if version else None,
    }
    result["presentation"]["status"] = text(
        "saved" if action == "save" else "published", studio=True
    )
    return result


def _items(
    *, subtests: bool, final_exam: bool, progress: dict | None = None
) -> list[dict]:
    result = []
    for kind, fulfilled in zip(
        KINDS, (subtests, final_exam, bool(progress and progress["fulfilled"]))
    ):
        body = text("fulfilled" if fulfilled else "remaining")
        if kind == "practice" and not final_exam:
            body = text("practice_locked")
        elif kind == "practice" and progress and not fulfilled:
            if progress["qualification_policy_kind"] == "legacy_recipient_count_v1":
                body = text(
                    "practice_progress",
                    antal=progress["counted_recipient_count"],
                    krav=progress["required_count"],
                )
            elif progress["qualification_policy_kind"] == "teacher_set_recipient_count_v1":
                body = text(
                    "practice_progress_teacher_set",
                    antal=progress["approved_recipient_count"],
                    krav=progress["required_count"],
                )
            else:
                body = text(
                    "practice_progress_qualified",
                    antal_diplomerade=progress["diploma_peers"]["qualified_count"],
                    antal_larare=progress["teacher"]["qualified_count"],
                )
        result.append(
            {
                "requirement_type": kind,
                "fulfilled": fulfilled,
                "presentation": {"title": text(kind), "body": body},
            }
        )
    return result


def credential_projection(credential: dict | None) -> dict | None:
    if credential is None:
        return None
    # Only the credential's approved product fields; never return provenance/user ids.
    from .credential_service import credential_summary

    return credential_summary(credential)


async def legacy_credential(
    conn: Any,
    *,
    subject_id: str,
    family_id: str,
    attempt_id: str | None = None,
    credential_id: str | None = None,
) -> dict | None:
    """Positive CRED evidence plus a retained pre-C2 boundary, never absence alone.

    Explicit ASMT legacy registration or issuance before the family's first
    immutable C2 publication is required. Losing a new round/pin cannot turn a
    current credential into legacy merely because a join is now empty.
    """
    from . import credential_conduct_service

    candidate = await repo.one(
        conn,
        """select c.* from app.credentials c
        where c.user_id=%s and c.course_family_id=%s
          and (%s::uuid is null or c.assessment_attempt_id=%s::uuid)
          and (%s::uuid is null or c.id=%s::uuid)
        order by c.issued_at desc,c.id desc limit 1""",
        (subject_id, family_id, attempt_id, attempt_id, credential_id, credential_id),
    )
    if candidate is None:
        return None
    aid = str(candidate["assessment_attempt_id"])
    evidence = await repo.one(
        conn,
        """select a.user_id,a.version_id,a.passed,a.submitted_at,a.conduct_accepted_at,
        test.course_family_id,test.scope::text as scope,v.published_at,v.operator_approved_at,
        s.registration_kind,s.is_open,conduct.attempt_id as conduct_id,
        exists(select 1 from app.credential_events event where event.credential_id=c.id and event.event::text='issued' and event.created_at=c.issued_at) as issued_event,
        binding.evidence_sha256=app.assessment_jsonb_sha256(jsonb_build_object(
          'credential_id',c.id,'attempt_id',conduct.attempt_id,
          'accepted_at',replace((conduct.accepted_at at time zone 'UTC')::text,' ','T')||'+00:00',
          'text_version',conduct.text_version,'bundle_hash',conduct.bundle_hash)) as conduct_bound,
        (select min(published_at) from app.dpp_requirement_versions where family_id=c.course_family_id) as first_c2_publication,
        exists(select 1 from app.dpp_issuance_bindings i where i.credential_id=c.id) as dpp_issued
        from app.credentials c join app.assessment_attempts a on a.id=c.assessment_attempt_id
        join app.assessment_versions v on v.id=a.version_id join app.assessments test on test.id=v.assessment_id
        left join app.assessment_diploma_attempt_states s on s.attempt_id=a.id
        left join app.assessment_conduct_acceptances conduct on conduct.attempt_id=a.id
        left join app.credential_conduct_acceptance_bindings binding on binding.credential_id=c.id and binding.attempt_id=a.id
        where c.id=%s""",
        (candidate["id"],),
    )
    acceptance = await repo.one(
        conn,
        "select * from app.assessment_conduct_acceptances where attempt_id=%s",
        (aid,),
    )
    boundary = evidence and (
        evidence["registration_kind"] == "legacy"
        or (
            evidence["first_c2_publication"] is not None
            and candidate["issued_at"] < evidence["first_c2_publication"]
        )
    )
    valid = bool(
        evidence
        and boundary
        and not evidence["dpp_issued"]
        and evidence["issued_event"]
        and evidence["conduct_bound"]
        and evidence["passed"]
        and evidence["submitted_at"] is not None
        and evidence["is_open"] is False
        and str(evidence["user_id"]) == subject_id
        and str(evidence["course_family_id"]) == family_id
        and evidence["scope"] == "family"
        and evidence["published_at"]
        and evidence["operator_approved_at"]
        and evidence["version_id"] == candidate["assessment_version_id"]
        and evidence["conduct_accepted_at"] == candidate["conduct_accepted_at"]
        and credential_conduct_service.acceptance_is_verified(acceptance)
        and acceptance["accepted_at"] == candidate["conduct_accepted_at"]
    )
    if valid:
        valid = (
            await repo.round_for_attempt(
                conn, subject_id=subject_id, family_id=family_id, attempt_id=aid
            )
            is None
        )
    if not valid:
        raise DiplomaRequirementsError(
            "qualification_evidence_unavailable",
            recovery_family_id=family_id,
            recovery_attempt_id=aid,
        )
    credential_projection(
        candidate
    )  # CRED owns the original snapshot's public invariants.
    return candidate


async def learner_read(
    conn: Any,
    *,
    subject_id: str,
    family_id: str,
    round_ref: str | None = None,
    requirements_version_ref: str | None = None,
) -> dict:
    if await repo.family(conn, family_id) is None:
        raise DiplomaRequirementsError("course_family_not_found", 404)
    await repo.lock(conn, [subject_id], [family_id])
    active = await repo.one(
        conn, "select app.dpp_subject_active(%s) as active", (subject_id,)
    )
    if not active["active"]:
        raise DiplomaRequirementsError("assessment_access_denied", 403)
    current = (
        await repo.owned_round(conn, subject_id, family_id, round_ref)
        if round_ref
        else await repo.current_round(conn, subject_id, family_id)
    )
    if round_ref and (not current or not requirements_version_ref):
        raise DiplomaRequirementsError("course_family_not_found", 404)
    chain = await repo.round_chain(conn, str(current["id"])) if current else None
    if current and chain and chain["pin"]:
        exact = await resolve_round(
            conn,
            subject_id=subject_id,
            family_id=family_id,
            round_ref=str(current["id"]),
            requirements_version_ref=requirements_version_ref,
        )
        version, credential = exact["version"], exact["credential"]
        return {
            "read_state": "pinned",
            "course_family_id": family_id,
            "qualification_round_ref": str(current["id"]),
            "requirements_version_ref": str(version["id"]),
            "items": _items(
                subtests=True, final_exam=True, progress=exact["practice_progress"]
            ),
            "practice_definition": await practice_definition(conn, version),
            "diploma_progress": {
                "state": "issued" if credential else "pending_practice",
                "qualification_round_ref": str(current["id"]),
                "requirements_version_ref": str(version["id"]),
            },
            "credential": credential_projection(credential),
            "actions": await diploma_actions(
                conn, subject_id=subject_id, family_id=family_id, credential=credential
            ),
            "optional_pro": None,
            "presentation": {"title": text("title"), "body": text("pinned")},
        }
    if round_ref:
        await resolve_round(
            conn,
            subject_id=subject_id,
            family_id=family_id,
            round_ref=round_ref,
            requirements_version_ref=requirements_version_ref,
        )
        raise DiplomaRequirementsError("course_family_not_found", 404)
    legacy = (
        await legacy_credential(conn, subject_id=subject_id, family_id=family_id)
        if not current
        else None
    )
    if legacy and not current:
        return {
            "read_state": "historical_legacy",
            "course_family_id": family_id,
            "qualification_round_ref": None,
            "requirements_version_ref": None,
            "diploma_progress": {
                "state": "issued",
                "qualification_round_ref": None,
                "requirements_version_ref": None,
            },
            "credential": credential_projection(legacy),
            "actions": await diploma_actions(
                conn, subject_id=subject_id, family_id=family_id, credential=legacy
            ),
            "optional_pro": None,
            "presentation": {"title": text("title"), "body": text("historical")},
        }
    committed_passes = await repo.many(
        conn,
        """select a.id from app.assessment_attempts a join app.assessment_versions v on v.id=a.version_id
        join app.assessments test on test.id=v.assessment_id where a.user_id=%s and a.passed and test.course_family_id=%s and test.scope::text='family'
        order by a.submitted_at desc""",
        (subject_id, family_id),
    )
    for committed_pass in committed_passes:
        bound = await repo.round_for_attempt(
            conn,
            subject_id=subject_id,
            family_id=family_id,
            attempt_id=str(committed_pass["id"]),
        )
        if current is not None and bound is None:
            old = await legacy_credential(
                conn,
                subject_id=subject_id,
                family_id=family_id,
                attempt_id=str(committed_pass["id"]),
            )
            if old is not None:
                continue
        if current is None or bound is None or bound["id"] == current["id"]:
            raise DiplomaRequirementsError(
                "qualification_evidence_unavailable",
                recovery_family_id=family_id,
                recovery_attempt_id=str(committed_pass["id"]),
            )
    await require_family_access(conn, subject_id, family_id)
    version = await repo.published(conn, family_id)
    if version:
        ensure_supported(version)
    tests = await repo.required_subtests(conn, subject_id, family_id) if version else []
    return {
        "read_state": "preview",
        "course_family_id": family_id,
        "qualification_round_ref": str(current["id"]) if current else None,
        "requirements_version_preview_ref": str(version["id"]) if version else None,
        "preview_items": _items(
            subtests=all(t["passed_attempt_id"] for t in tests), final_exam=False
        )
        if version
        else None,
        "practice_definition_preview": await practice_definition(conn, version)
        if version
        else None,
        "optional_pro": None,
        "presentation": {
            "title": text("title"),
            "body": text("preview" if version else "unpublished"),
        },
    }


async def diploma_actions(
    conn: Any, *, subject_id: str, family_id: str, credential: dict | None
) -> list[dict]:
    if not credential or str(credential["status"]) != "revoked":
        return []
    latest = await repo.one(
        conn,
        "select id,status from app.credentials where user_id=%s and course_family_id=%s order by issued_at desc,id desc limit 1",
        (subject_id, family_id),
    )
    active = await repo.one(
        conn,
        "select id from app.credentials where user_id=%s and course_family_id=%s and status::text='active'",
        (subject_id, family_id),
    )
    if active or not latest or latest["id"] != credential["id"]:
        return []
    child = await repo.one(
        conn,
        "select * from app.dpp_qualification_rounds where revoked_credential_id=%s and subject_id=%s and family_id=%s",
        (credential["id"], subject_id, family_id),
    )
    if child:
        chain = await repo.round_chain(conn, str(child["id"]))
        if chain["credential"]:
            return []
        if chain["pin"]:
            return [
                {
                    "kind": "view_requirements",
                    "target": {
                        "course_family_id": family_id,
                        "qualification_round_ref": str(child["id"]),
                        "requirements_version_ref": str(chain["pin"]["version_id"]),
                    },
                    "presentation": {
                        "label": text(
                            "assessment.learner.diploma.result.passed_pending.action"
                        )
                    },
                }
            ]
        return [
            {
                "kind": "continue_qualification_round",
                "target": {
                    "course_family_id": family_id,
                    "revoked_credential_id": str(credential["id"]),
                },
                "presentation": {"label": text("continue_round")},
            }
        ]
    return [
        {
            "kind": "open_restart",
            "target": {
                "course_family_id": family_id,
                "revoked_credential_id": str(credential["id"]),
            },
            "presentation": {
                "label": text("assessment.learner.diploma.restart.action"),
                "body": text("assessment.learner.diploma.restart.body"),
            },
        }
    ]


async def _require_restart_source(
    conn: Any, *, subject_id: str, family_id: str, credential: dict
) -> None:
    """A revoked row alone cannot authorize a new qualification chain."""
    issuance = await repo.one(
        conn,
        "select round_id from app.dpp_issuance_bindings where credential_id=%s",
        (credential["id"],),
    )
    if issuance:
        exact = await resolve_round(
            conn,
            subject_id=subject_id,
            family_id=family_id,
            round_ref=str(issuance["round_id"]),
        )
        if exact["credential"] and exact["credential"]["id"] == credential["id"]:
            return
    else:
        old = await legacy_credential(
            conn,
            subject_id=subject_id,
            family_id=family_id,
            attempt_id=str(credential["assessment_attempt_id"]),
            credential_id=str(credential["id"]),
        )
        if old is not None:
            return
    raise DiplomaRequirementsError(
        "qualification_evidence_unavailable",
        recovery_family_id=family_id,
        recovery_attempt_id=str(credential["assessment_attempt_id"]),
    )


async def restart_context(
    conn: Any, *, subject_id: str, family_id: str, revoked_credential_id: str | None
) -> dict:
    from . import assessment_attempt_lifecycle_service as lifecycle
    from . import credential_conduct_service

    if (
        not repo.uuid_ref(revoked_credential_id)
        or await repo.family(conn, family_id) is None
    ):
        raise DiplomaRequirementsError("course_family_not_found", 404)
    target = await repo.one(
        conn,
        "select * from app.credentials where id=%s and user_id=%s and course_family_id=%s",
        (revoked_credential_id, subject_id, family_id),
    )
    if target is None:
        raise DiplomaRequirementsError("course_family_not_found", 404)
    await repo.lock(conn, [subject_id], [family_id])
    await _require_restart_source(
        conn, subject_id=subject_id, family_id=family_id, credential=target
    )
    allowed = await diploma_actions(
        conn, subject_id=subject_id, family_id=family_id, credential=target
    )
    if not allowed:
        raise DiplomaRequirementsError("restart_context_changed")
    test = await repo.one(
        conn,
        "select id from app.assessments where course_family_id=%s and scope::text='family'",
        (family_id,),
    )
    if not test:
        raise DiplomaRequirementsError("restart_context_changed")
    result = {
        "course_family_id": family_id,
        "assessment_id": str(test["id"]),
        "restart_target": {"revoked_credential_id": revoked_credential_id},
    }
    if allowed[0]["kind"] == "view_requirements":
        return {
            **result,
            "next_action": "view_requirements",
            "presentation": allowed[0]["presentation"],
            "action_target": allowed[0]["target"],
        }
    state = await lifecycle.read_family_state(
        user_id=subject_id, course_family_id=family_id, conn=conn
    )
    if state.get("open_attempt"):
        return {
            **result,
            "next_action": "resume",
            "presentation": {
                "label": text("assessment.learner.attempt.resume"),
                "body": text("assessment.learner.attempt.resume.body"),
            },
            "action_target": {"attempt_id": state["resume_attempt_id"]},
        }
    if state.get("next_action") == "wait":
        from .swedish_time import to_swedish

        deadline = state["next_attempt_at"]
        formatted = to_swedish(deadline).strftime("%Y-%m-%d %H:%M")
        return {
            **result,
            "next_action": "wait",
            "next_attempt_at": deadline,
            "presentation": {
                "status": text(
                    "assessment.learner.attempt.next_start", tidpunkt=formatted
                )
            },
            "action_target": None,
        }
    await require_family_access(conn, subject_id, family_id)
    await require_published_requirements(conn, family_id)
    revision = credential_conduct_service.current_approved_version()
    if revision is None:
        raise DiplomaRequirementsError("qualification_evidence_unavailable")
    conduct = catalog.get_bundle("credential.conduct.v1", "sv-SE")["texts"]
    new = allowed[0]["kind"] == "open_restart"
    return {
        **result,
        "next_action": "start",
        "opening": "new_round" if new else "existing_round",
        "conduct_text_version": revision,
        "conduct": {
            "title": conduct["credential.conduct.title"],
            "body": conduct["credential.conduct.body"],
            "accept_label": text("assessment.learner.diploma.conduct.accept"),
        },
        "presentation": {
            "label": text(
                "assessment.learner.diploma.restart.action"
                if new
                else "assessment.learner.attempt.next.start"
            ),
            **(
                {"body": text("assessment.learner.diploma.restart.body")} if new else {}
            ),
        },
        "action_target": {
            "assessment_id": str(test["id"]),
            "restart_target": {"revoked_credential_id": revoked_credential_id},
        },
    }


async def require_published_requirements(conn: Any, family_id: str) -> dict:
    version = await repo.published(conn, family_id)
    if version is None:
        raise DiplomaRequirementsError("requirements_not_published")
    ensure_supported(version)
    return version


async def preflight_round_target(
    conn: Any, subject_id: str, family_id: str, restart_target: dict | None = None
) -> dict:
    current = await repo.current_round(conn, subject_id, family_id)
    active = await repo.one(
        conn,
        "select id from app.credentials where user_id=%s and course_family_id=%s and status::text='active'",
        (subject_id, family_id),
    )
    if active:
        raise DiplomaRequirementsError("gate_closed")
    target_id = (restart_target or {}).get("revoked_credential_id")
    if target_id and not repo.uuid_ref(target_id):
        raise DiplomaRequirementsError("course_family_not_found", 404)
    target = (
        await repo.one(
            conn,
            "select * from app.credentials where id=%s and user_id=%s and course_family_id=%s",
            (target_id, subject_id, family_id),
        )
        if target_id
        else None
    )
    if target_id and target is None:
        raise DiplomaRequirementsError("course_family_not_found", 404)
    source = target
    if source is None and current and current.get("revoked_credential_id"):
        source = await repo.one(
            conn,
            "select * from app.credentials where id=%s and user_id=%s and course_family_id=%s",
            (current["revoked_credential_id"], subject_id, family_id),
        )
    if source is not None:
        await _require_restart_source(
            conn, subject_id=subject_id, family_id=family_id, credential=source
        )
    if current:
        chain = await repo.round_chain(conn, str(current["id"]))
        if chain["pin"]:
            credential = chain["credential"]
            if not credential or str(credential["status"]) != "revoked":
                raise DiplomaRequirementsError("gate_closed")
            if not target_id:
                raise DiplomaRequirementsError("restart_target_required")
            if str(credential["id"]) != str(target_id):
                raise DiplomaRequirementsError("restart_context_changed")
        elif target_id and str(current.get("revoked_credential_id")) != str(target_id):
            raise DiplomaRequirementsError("restart_context_changed")
        elif current.get("revoked_credential_id"):
            # Ordinary retry/resume of an already opened child needs no target.
            return {
                "round": current,
                "allow_prior_pass": True,
                "restart_target": restart_target,
            }
        else:
            return {
                "round": current,
                "allow_prior_pass": False,
                "restart_target": restart_target,
            }
    latest = await repo.one(
        conn,
        "select id,status from app.credentials where user_id=%s and course_family_id=%s order by issued_at desc,id desc limit 1",
        (subject_id, family_id),
    )
    if target:
        if (
            str(target["status"]) != "revoked"
            or not latest
            or latest["id"] != target["id"]
        ):
            raise DiplomaRequirementsError("restart_context_changed")
        return {
            "round": current,
            "allow_prior_pass": True,
            "restart_target": restart_target,
        }
    if latest and str(latest["status"]) == "revoked":
        raise DiplomaRequirementsError("restart_target_required")
    return {"round": current, "allow_prior_pass": False, "restart_target": None}


async def open_round_for_attempt(
    conn: Any,
    subject_id: str,
    family_id: str,
    attempt_id: str,
    command_id: str,
    restart_target: dict | None = None,
) -> dict:
    """Called after canonical start command + conduct acceptance in the same transaction."""
    await repo.lock(conn, [subject_id], [family_id])
    await require_published_requirements(conn, family_id)
    await preflight_round_target(conn, subject_id, family_id, restart_target)
    current = await repo.current_round(conn, subject_id, family_id)
    if current:
        chain = await repo.round_chain(conn, str(current["id"]))
        credential = chain["credential"]
        if not chain["pin"]:
            if restart_target and str(current.get("revoked_credential_id")) != str(
                restart_target.get("revoked_credential_id")
            ):
                raise DiplomaRequirementsError("restart_context_changed")
            return current
        if not credential or str(credential["status"]) != "revoked":
            raise DiplomaRequirementsError("gate_closed")
        if not restart_target:
            raise DiplomaRequirementsError("restart_target_required")
    target_id = (restart_target or {}).get("revoked_credential_id")
    if target_id:
        target = await repo.one(
            conn,
            "select * from app.credentials where id=%s and user_id=%s and course_family_id=%s",
            (target_id, subject_id, family_id),
        )
        if target is None:
            raise DiplomaRequirementsError("course_family_not_found", 404)
        if str(target["status"]) != "revoked" or (
            current and str(chain["credential"]["id"]) != str(target_id)
        ):
            raise DiplomaRequirementsError("restart_context_changed")
    elif not current and await repo.one(
        conn,
        "select id from app.credentials where user_id=%s and course_family_id=%s and status::text='revoked'",
        (subject_id, family_id),
    ):
        raise DiplomaRequirementsError("restart_target_required")
    tests = await repo.required_subtests(conn, subject_id, family_id)
    if any(not item["passed_attempt_id"] for item in tests):
        raise DiplomaRequirementsError("gate_closed")
    row = await repo.one(
        conn,
        """insert into app.dpp_qualification_rounds(subject_id,family_id,ordinal,opening_kind,first_attempt_id,previous_round_id,revoked_credential_id,asmt_start_command_id)
        values(%s,%s,%s,%s,%s,%s,%s,%s) returning *""",
        (
            subject_id,
            family_id,
            current["ordinal"] + 1 if current else 1,
            "restart" if target_id else "new_start",
            attempt_id,
            current["id"] if current else None,
            target_id,
            command_id,
        ),
    )
    await repo.execute(
        conn,
        """insert into app.dpp_subtest_admissions(round_id,admission_kind,attempt_id,conduct_attempt_id,accepted_start_at,registration_ref,source_start_command_id)
        select %s,'captured_start_set',id,id,started_at,%s,%s from app.assessment_attempts where id=%s""",
        (row["id"], "DPP-M01:canonical-start", command_id, attempt_id),
    )
    for item in tests:
        await repo.execute(
            conn,
            "insert into app.dpp_subtest_admission_sources(round_id,assessment_id,version_id,passed_attempt_id) values(%s,%s,%s,%s)",
            (
                row["id"],
                item["assessment_id"],
                item["passed_version_id"],
                item["passed_attempt_id"],
            ),
        )
    await repo.execute(
        conn,
        """insert into app.dpp_subject_round_heads(subject_id,family_id,round_id) values(%s,%s,%s)
        on conflict(subject_id,family_id) do update set round_id=excluded.round_id""",
        (subject_id, family_id, row["id"]),
    )
    return row


async def bind_pass(
    conn: Any, subject_id: str, family_id: str, attempt_id: str
) -> dict:
    """Pins the current publication at actual pass, with immutable original exam facts."""
    from . import credential_service

    await repo.lock(conn, [subject_id], [family_id])
    current = await repo.current_round(conn, subject_id, family_id)
    if current is None:
        raise DiplomaRequirementsError("qualification_round_transition_pending")
    own_round = await repo.round_for_attempt(
        conn, subject_id=subject_id, family_id=family_id, attempt_id=attempt_id
    )
    if own_round is None or own_round["id"] != current["id"]:
        raise DiplomaRequirementsError("qualification_round_transition_pending")
    prior = await repo.one(
        conn,
        "select * from app.dpp_requirement_pins where round_id=%s",
        (current["id"],),
    )
    if prior:
        if str(prior["passed_attempt_id"]) != attempt_id:
            raise DiplomaRequirementsError("gate_closed")
        return prior
    version = await require_published_requirements(conn, family_id)
    attempt = await repo.one(
        conn,
        "select * from app.assessment_attempts where id=%s and user_id=%s",
        (attempt_id, subject_id),
    )
    if not attempt or not attempt["passed"] or not attempt["submitted_at"]:
        raise DiplomaRequirementsError("qualification_evidence_unavailable")
    # Exact ASMT/CRED source owners remain authoritative; no invented examiner or provenance.
    definition = await repo.one(
        conn,
        "select * from app.credential_definitions where course_family_id=%s",
        (family_id,),
    )
    av = await repo.one(
        conn,
        "select * from app.assessment_versions where id=%s",
        (attempt["version_id"],),
    )
    if (
        not definition
        or not definition["active"]
        or str(definition["title_status"]) != "approved"
        or not av["operator_approved_at"]
    ):
        raise DiplomaRequirementsError("qualification_evidence_unavailable")
    provenance = await credential_service._enrollment_source_provenance(
        user_id=subject_id, course_family_id=family_id, conn=conn
    )
    pin = await repo.one(
        conn,
        """insert into app.dpp_requirement_pins(round_id,subject_id,family_id,version_id,passed_attempt_id)
        values(%s,%s,%s,%s,%s) returning *""",
        (current["id"], subject_id, family_id, version["id"], attempt_id),
    )
    await repo.execute(
        conn,
        """insert into app.dpp_pass_bindings(pin_id,attempt_id,conduct_attempt_id,assessment_version_id,passed_at,enrollment_source_provenance,definition_family_id,definition_active_at_pass,title,examiner_subject_id,examiner_signature_name,title_approved_by_subject_id,title_approved_at,qa_confirmed_by_subject_id,qa_confirmed_at,operator_approved_by_subject_id,operator_approved_at)
        values(%s,%s,%s,%s,%s,%s,%s,true,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            pin["id"],
            attempt_id,
            attempt_id,
            av["id"],
            attempt["submitted_at"],
            provenance,
            family_id,
            definition["title"],
            definition["examiner_user_id"],
            definition["examiner_signature_name"],
            definition["title_approved_by"],
            definition["title_approved_at"],
            definition["quality_assurance_confirmed_by"],
            definition["quality_assurance_confirmed_at"],
            av["operator_approved_by"],
            av["operator_approved_at"],
        ),
    )
    return pin
