
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Final
from uuid import UUID

from psycopg.rows import dict_row

from .. import config


class DiplomaOwnerAuthorityError(RuntimeError):
    def __init__(self) -> None:
        self.reason = "access_denied"
        super().__init__(self.reason)


@dataclass(frozen=True, slots=True, kw_only=True)
class DiplomaOwnerBindingV1:
    subject_user_id: UUID
    binding_revision: int
    authority_act_id: str
    authority_act_sha256: str
    deployment_scope: str
    actor_key: str = "person:owner"


PRODUCTION_BINDING: Final[DiplomaOwnerBindingV1 | None] = None

# A local or test process may install its own synthetic act here, and it then stands in
# for the production act in that process. The source never sets it.
APPROVED_BINDING: Final[DiplomaOwnerBindingV1 | None] = None


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifiedDiplomaOwnerActor:
    actor_user_id: str
    binding_revision: int
    authority_act_id: str
    authority_act_sha256: str
    deployment_scope: str
    actor_key: str = "person:owner"


def _approved_binding() -> DiplomaOwnerBindingV1:
    binding = APPROVED_BINDING if APPROVED_BINDING is not None else PRODUCTION_BINDING
    if (
        type(binding) is not DiplomaOwnerBindingV1
        or type(binding.actor_key) is not str
        or binding.actor_key != "person:owner"
        or type(binding.subject_user_id) is not UUID
        or type(binding.binding_revision) is not int
        or binding.binding_revision <= 0
        or type(binding.authority_act_id) is not str
        or not binding.authority_act_id.strip()
        or type(binding.authority_act_sha256) is not str
        or re.fullmatch(r"[0-9a-f]{64}", binding.authority_act_sha256) is None
        or type(binding.deployment_scope) is not str
        or re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", binding.deployment_scope) is None
    ):
        raise DiplomaOwnerAuthorityError()

    scope = config._app_env_lower()
    if binding.deployment_scope != scope or (
        scope in {"local", "test"} and config._is_cloud_runtime()
    ):
        raise DiplomaOwnerAuthorityError()
    return binding


async def require_diploma_owner_actor(
    actor_user_id: str | UUID, *, conn: Any,
) -> VerifiedDiplomaOwnerActor:
    binding = _approved_binding()
    if type(actor_user_id) not in (str, UUID):
        raise DiplomaOwnerAuthorityError()
    try:
        actor = UUID(actor_user_id) if type(actor_user_id) is str else actor_user_id
    except ValueError:
        raise DiplomaOwnerAuthorityError() from None
    if actor != binding.subject_user_id or getattr(conn, "autocommit", None) is not False:
        raise DiplomaOwnerAuthorityError()

    async with conn.cursor(row_factory=dict_row) as cur:
        # The effective SQL function reserves ASMT, CRED and notification in
        # their established order, before any subject or domain lock.
        await cur.execute("select app.assessment_lock_protocol()")
        await cur.execute(
            """select user_id, role::text as role, deletion_state::text as deletion_state
                 from app.auth_subjects where user_id=%s::uuid for share""",
            (str(actor),),
        )
        subject = await cur.fetchone()
    if (
        subject is None
        or str(subject["user_id"]) != str(actor)
        or subject["role"] != "admin"
        or subject["deletion_state"] != "active"
    ):
        raise DiplomaOwnerAuthorityError()
    return VerifiedDiplomaOwnerActor(
        actor_user_id=str(actor),
        binding_revision=binding.binding_revision,
        authority_act_id=binding.authority_act_id,
        authority_act_sha256=binding.authority_act_sha256,
        deployment_scope=binding.deployment_scope,
    )
