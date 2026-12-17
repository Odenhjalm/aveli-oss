import hashlib
import json
from uuid import uuid4
from psycopg.types.json import Jsonb
from app.repositories import diploma_requirements as repo


async def ensure_synthetic_requirements(conn, graph):
    family, teacher = graph["family"], graph["teacher"]
    existing = await repo.one(
        conn,
        "select h.version_id,v.policy_ref from app.dpp_family_requirement_heads h "
        "join app.dpp_requirement_versions v on v.id=h.version_id where h.family_id=%s",
        (family,),
    )
    if existing:
        assert existing["policy_ref"] == "synthetic:policy"
        return str(existing["version_id"])
    policy = "synthetic:m01-asmt:" + family
    template, draft, version = uuid4(), uuid4(), uuid4()
    definition = {
        "schema": "C3_FAMILY_REFLECTION_DEFINITION_V1",
        "family_id": family,
        "label": "Synthetic template",
        "fields": [],
    }
    digest = hashlib.sha256(
        json.dumps(definition, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    async with conn.transaction():
        await repo.execute(
            conn,
            "insert into app.dpp_data_policies(policy_ref,category,authority_ref,authority_sha256,approved_at,actor_subject_id) values(%s,'A12','synthetic:test',%s,clock_timestamp(),%s)",
            (policy, "c" * 64, teacher),
        )
        await repo.execute(
            conn,
            """insert into app.dpp_reflection_templates(id,family_id,definition_ref,definition_sha256,definition_json,policy_ref,label,authority_ref)
            values(%s,%s,%s,%s,%s,%s,'Synthetic template','synthetic:test')""",
            (
                template,
                family,
                "synthetic:" + str(template),
                digest,
                Jsonb(definition),
                policy,
            ),
        )
        await repo.execute(
            conn,
            """insert into app.dpp_requirement_drafts(id,family_id,revision,policy_kind,required_duration_minutes,method_text,reflection_template_id,authored_by_subject_id)
            values(%s,%s,1,'three_diploma_peers_or_one_teacher',30,'Synthetic method',%s,%s)""",
            (draft, family, template, teacher),
        )
        await repo.execute(
            conn,
            """insert into app.dpp_requirement_versions(id,family_id,version,draft_id,policy_kind,policy_ref,required_duration_minutes,method_text,reflection_template_id,published_by_subject_id)
            values(%s,%s,1,%s,'three_diploma_peers_or_one_teacher','synthetic:policy',30,'Synthetic method',%s,%s)""",
            (version, family, draft, template, teacher),
        )
        await repo.execute(
            conn,
            "insert into app.dpp_family_requirement_heads(family_id,version_id) values(%s,%s)",
            (family, version),
        )
    return str(version)
