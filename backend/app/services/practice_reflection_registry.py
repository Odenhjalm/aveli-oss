"""Explicit, source-bound importer and safe projection of adopted reflection templates.

No HTTP writer and no read-time import. Deployment preparation calls the importer
with already approved data-policy references in its own transaction.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from psycopg.types.json import Jsonb

from ..repositories import diploma_requirements as repo
from . import text_catalog_service

SOURCES = (
    (
        "examples/reflections/individual.json",
        "6ea783ebdde04c4e25d9cae8e751b9e36fd2fdbda23a6084366d56eecc1c1a51",
        "DPP-C3-PRACTICE-SESSION-v1",
    ),
    (
        "examples/reflections/guided.json",
        "4fc07637e6a68343654e24f750ddcbd7f2ee1547968feea4056731fd1dfb22a9",
        "DPP-C3-HEALING-INTUITION-FORMS-v1",
    ),
    (
        "examples/reflections/guided_access.json",
        "38ff3e9be9727a0f39b0a2bebe8c0f574961fb3d9337c20b85cfde6426a6db38",
        "DPP-C3-HEALING-INTUITION-ACCESS-v1",
    ),
)
CURRENT_HI_REFS = frozenset(
    {
        "c3-reflection:00000000-0000-4000-8000-000000000201:sha256:0859808be27d5fb497e505f3d8f8d08b4c5dca359a405345b52a6ea00627905d",
        "c3-reflection:00000000-0000-4000-8000-000000000202:sha256:789e80a01e62f94e1d9e9058225004e57abe683357e4c402dcdc986533aeac27",
    }
)
HI_FAMILIES = frozenset(ref.split(":")[1] for ref in CURRENT_HI_REFS)


class DefinitionIntegrityError(RuntimeError):
    pass


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def canonical_hash(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def load_adopted_definitions(repo_root: Path | None = None) -> list[dict]:
    root = repo_root or Path(__file__).resolve().parents[3]
    result = []
    # Verify the complete package before any SQL is attempted. A valid definition
    # hash alone cannot authenticate substituted source or presentation bytes.
    for relative, file_hash, authority in SOURCES:
        raw = (root / relative).read_bytes()
        if hashlib.sha256(raw).hexdigest() != file_hash:
            raise DefinitionIntegrityError("adopted source file hash mismatch")
        package = json.loads(raw)
        bundle = package.get("text_bundle")
        if bundle and canonical_hash(bundle["texts"]) != bundle["hash"]:
            raise DefinitionIntegrityError("adopted presentation hash mismatch")
        for entry in package["families"]:
            definition = entry.get("definition")
            if definition is None:
                continue
            family_id = definition["family_id"]
            digest = canonical_hash(definition)
            ref = f"c3-reflection:{family_id}:sha256:{digest}"
            if digest != entry["definition_sha256"] or ref != entry["template_ref"]:
                raise DefinitionIntegrityError("adopted definition identity mismatch")
            binding = definition.get("presentation_binding")
            if binding and (
                not bundle
                or any(
                    binding[k] != bundle[k]
                    for k in ("bundle_id", "locale", "version", "hash")
                )
            ):
                raise DefinitionIntegrityError(
                    "definition presentation binding mismatch"
                )
            result.append(
                {
                    "family_id": family_id,
                    "definition_ref": ref,
                    "definition_sha256": digest,
                    "definition_json": definition,
                    "label": definition["label"],
                    "authority_ref": authority,
                }
            )
    return result


async def register_adopted_definitions(
    conn: Any, *, policy_refs: Mapping[str, str], repo_root: Path | None = None,
    definition_refs: set[str] | None = None,
) -> list[dict]:
    definitions = load_adopted_definitions(repo_root)
    if definition_refs is not None:
        known = {item["definition_ref"] for item in definitions}
        if not definition_refs or not definition_refs <= known:
            raise DefinitionIntegrityError("exact adopted definition selection is required")
        definitions = [item for item in definitions if item["definition_ref"] in definition_refs]
    for item in definitions:
        policy = policy_refs.get(item["definition_ref"])
        if not policy or not await repo.one(
            conn,
            "select policy_ref from app.dpp_data_policies where policy_ref=%s",
            (policy,),
        ):
            raise DefinitionIntegrityError(
                "approved data policy is required for every exact definition"
            )
        if (
            item["definition_ref"] in CURRENT_HI_REFS
            and policy != "DPP-A12-RETENTION-2026-10-29-v1"
        ):
            raise DefinitionIntegrityError("Healing/Intuition access policy mismatch")
        item["policy_ref"] = policy
    # Only a deliberately requested import creates rows. It never publishes family
    # requirements or rebases old pins and does not invent missing family forms.
    imported = []
    for item in definitions:
        await repo.execute(
            conn,
            """insert into app.dpp_reflection_templates
            (family_id,definition_ref,definition_sha256,definition_json,policy_ref,label,authority_ref)
            values (%s,%s,%s,%s,%s,%s,%s) on conflict(definition_ref) do nothing""",
            (
                item["family_id"],
                item["definition_ref"],
                item["definition_sha256"],
                Jsonb(item["definition_json"]),
                item["policy_ref"],
                item["label"],
                item["authority_ref"],
            ),
        )
        existing = await repo.template(
            conn, family_id=item["family_id"], ref=item["definition_ref"]
        )
        if existing is None or any(
            existing[key] != item[key]
            for key in (
                "definition_ref",
                "definition_sha256",
                "definition_json",
                "policy_ref",
                "label",
                "authority_ref",
            )
        ):
            raise DefinitionIntegrityError(
                "registered immutable definition differs from adopted source"
            )
        imported.append(existing)
    return imported


def selectable(row: dict) -> bool:
    return (
        str(row["family_id"]) not in HI_FAMILIES
        or row["definition_ref"] in CURRENT_HI_REFS
    )


def project_template(row: dict, *, allowed_field_ids: set[str] | None = None) -> dict:
    definition = row["definition_json"]
    if canonical_hash(definition) != row["definition_sha256"]:
        raise DefinitionIntegrityError("registered definition is corrupt")
    restricted = False

    def fields(source: list[dict], *, v2: bool) -> list[dict]:
        nonlocal restricted
        projected = []
        for field in source:
            if (
                field.get("policy") == "P10A_REQUIRED"
                or field.get("access") not in {"editable", "read_only"}
                or (
                    allowed_field_ids is not None
                    and field["field_id"] not in allowed_field_ids
                )
            ):
                restricted = True
                continue
            keys = (
                ("field_id", "source_heading", "label", "access", "help", "required")
                if v2
                else ("field_id", "source_heading", "label", "access")
            )
            projected.append({key: field[key] for key in keys})
        return projected

    payload = {"template_ref": row["definition_ref"], "label": row["label"]}
    if definition.get("schema") == "C3_FAMILY_REFLECTION_DEFINITION_V2":
        variants = []
        for variant in definition["variants"]:
            prior = restricted
            restricted = False
            visible = fields(variant["fields"], v2=True)
            variant_restricted = restricted
            restricted = prior or variant_restricted
            if visible:
                projected = {
                    "variant_id": variant["variant_id"],
                    "label": variant["label"],
                    "fields_restricted": variant_restricted,
                    "fields": visible,
                }
                if variant_restricted:
                    projected["restricted_presentation"] = restricted_text()
                variants.append(projected)
        binding = definition["presentation_binding"]
        payload.update(
            schema=definition["schema"],
            presentation_binding={
                key: binding[key] for key in ("bundle_id", "locale", "version", "hash")
            },
            variants=variants,
        )
    else:
        payload["fields"] = fields(definition["fields"], v2=False)
    payload["fields_restricted"] = restricted
    if restricted:
        payload["restricted_presentation"] = restricted_text()
    return payload


def restricted_text() -> dict:
    texts = text_catalog_service.get_bundle("practice.material.v1", "sv-SE")["texts"]
    return {"body": texts["practice.reflection.fields_restricted"]}
