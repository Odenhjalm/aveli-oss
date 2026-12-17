
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import json
from typing import Any, Mapping
from uuid import UUID

from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row

from ..assessment_sources import canonical_source_lesson_id
from ..repositories.notification_email_dispatches import CREDENTIAL_EMAIL_MISSING_SOURCE_SQL
from . import credential_conduct_service
from .assessment_question_validation import (
    AssessmentQuestionValidationError,
    validate_question,
)


FORMAT = "dipl-completion-inventory-v1"
SCHEMAS = ("app", "auth")
SCOPED_NOTIFICATION_TYPES = frozenset({"credential_issued", "assessment_review"})
_CONTROLS = {
    "assessment": "app.assessment_attempt_protocol_control",
    "course_achievement": "app.course_achievement_protocol_control",
    "notification": "app.notification_email_protocol_control",
}
_CLASSIFICATION_TABLES = frozenset({
    *_CONTROLS.values(), "app.assessments", "app.assessment_versions",
    "app.assessment_questions", "app.assessment_answer_keys",
    "app.assessment_version_retirements", "app.assessment_attempts",
    "app.assessment_conduct_acceptances", "app.aveli_conduct_questions",
    "app.aveli_conduct_answer_keys", "app.aveli_conduct_bank_versions",
    "app.notifications", "app.notification_deliveries",
    "app.notification_email_dispatch_events",
})


class CompletionInventoryRefused(RuntimeError):
    """A closed reason; never a raw database value or provider response."""


def _canonical(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat() if value.tzinfo else value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"bytea_hex": bytes(value).hex()}
    if value is None or type(value) in (bool, int, float, str):
        return value
    raise CompletionInventoryRefused("unsupported_snapshot_value")


def _digest(value: Any) -> str:
    encoded = json.dumps(_canonical(value), ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


async def _rows(conn: Any, query: Any, params: tuple = ()) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, params)
        return [dict(row) for row in await cur.fetchall()]


async def _snapshot(conn: Any) -> tuple[dict, dict, dict]:
    """Cover all app/auth tables and sequences, including other business facts.

    Tables are hashed as multisets, independent of physical row order. A
    partitioned root includes its children once. Sequence consumption remains
    visible even if its allocating transaction was rolled back.
    """
    objects = await _rows(conn, """select n.nspname as schema_name,c.relname as object_name,c.relkind
        from pg_catalog.pg_class c join pg_catalog.pg_namespace n on n.oid=c.relnamespace
        where n.nspname=any(%s) and c.relkind in ('r','p','S') and not c.relispartition
        order by n.nspname,c.relname""", (list(SCHEMAS),))
    relations, sequences, retained = {}, {}, {}
    for obj in objects:
        name = f"{obj['schema_name']}.{obj['object_name']}"
        identifier = sql.Identifier(obj["schema_name"], obj["object_name"])
        if obj["relkind"] == "S":
            state = (await _rows(conn, sql.SQL("select last_value,is_called from {}").format(identifier)))[0]
            sequences[name] = {**state, "sha256": _digest(state)}
            continue
        hashes = []
        rows = [] if name in _CLASSIFICATION_TABLES else None
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(sql.SQL("select * from {}").format(identifier))
            columns = [{"name": column.name, "type_oid": column.type_code} for column in cur.description]
            while batch := await cur.fetchmany(1000):
                for row in batch:
                    hashes.append(_digest(row))
                    if rows is not None:
                        rows.append(dict(row))
        # Type OIDs are local identities for user-defined types. Column names
        # are sufficient here: schema/DDL identity belongs to the release seal.
        columns = [column["name"] for column in columns]
        relations[name] = {"count": len(hashes), "sha256": _digest({
            "columns": columns, "rows": sorted(hashes),
        })}
        if rows is not None:
            retained[name] = rows
    if not _CLASSIFICATION_TABLES.issubset(relations):
        raise CompletionInventoryRefused("inventory_schema_incomplete")
    return relations, sequences, retained


def _conduct_inventory(data: Mapping[str, list[dict]]) -> dict:
    families = {str(row["id"]) for row in data["app.assessments"] if row["scope"] == "family"}
    versions = {str(row["id"]) for row in data["app.assessment_versions"]
                if str(row["assessment_id"]) in families}
    acceptances = {str(row["attempt_id"]): row for row in data["app.assessment_conduct_acceptances"]}
    expected, verified, unknown = [], [], []
    for attempt in sorted(data["app.assessment_attempts"], key=lambda row: str(row["id"])):
        if str(attempt["version_id"]) not in versions:
            continue
        attempt_id = str(attempt["id"])
        unsubmitted = attempt["submitted_at"] is None
        if unsubmitted:
            # Deliberately includes registered and administratively closed rows.
            expected.append(attempt_id)
        acceptance = acceptances.get(attempt_id)
        reason = None
        if acceptance is None:
            reason = "historical_acceptance_missing"
        elif not credential_conduct_service.acceptance_is_verified(acceptance):
            reason = "historical_revision_unverified"
        elif (acceptance["accepted_at"] != attempt["conduct_accepted_at"]
              or attempt["conduct_accepted_at"] is None):
            reason = "historical_acceptance_time_mismatch"
        elif acceptance["evidence_kind"] not in {"direct", "historical_verified"}:
            reason = "historical_evidence_kind_invalid"
        elif acceptance["evidence_kind"] == "historical_verified" and not (
            isinstance(acceptance.get("source_ref"), str) and acceptance["source_ref"].strip()
        ):
            reason = "historical_source_missing"
        if reason:
            unknown.append({"attempt_id": attempt_id, "reason": reason, "unsubmitted": unsubmitted})
        else:
            verified.append(attempt_id)
    return {"expected_attempt_ids": expected, "conduct_verified": verified, "conduct_unknown": unknown}


def _question_issues(*, authority: str, scope: str, questions: list[dict], keys: dict,
                     lesson_ids: set[str] | None = None) -> tuple[set[str], list[str]]:
    reasons, invalid_ids = set(), []
    if not questions:
        reasons.add("empty_bank")
    for question in questions:
        question_id = str(question["id"])
        invalid = False
        if question.get("approved_at") is None:
            # Published teacher banks and Aveli seals require every question's
            # approval, including surplus rows (slot176 control/seal guards).
            reasons.add("approval:missing")
            invalid = True
        if question_id not in keys:
            reasons.add("correct:row_missing")
            invalid = True
        else:
            try:
                validate_question(scope=scope, bank_authority=authority,
                                  question=question, correct=keys[question_id])
            except AssessmentQuestionValidationError as exc:
                reasons.add(f"{exc.field}:{exc.reason}")
                invalid = True
        if authority == "teacher":
            source_id = canonical_source_lesson_id(question.get("source_block_ref"))
            if source_id is None or (lesson_ids is not None and source_id not in lesson_ids):
                reasons.add("source_reference:pinned_membership")
                invalid = True
        if invalid:
            invalid_ids.append(question_id)
    return reasons, sorted(invalid_ids)


async def _published_inventory(conn: Any, data: Mapping[str, list[dict]], *, enforced: bool) -> dict:
    from ..repositories.assessments import _question_bank_hash

    assessments = {str(row["id"]): row for row in data["app.assessments"]}
    retired = {str(row["version_id"]) for row in data["app.assessment_version_retirements"]}
    questions = defaultdict(list)
    for row in data["app.assessment_questions"]:
        questions[str(row["version_id"])].append(row)
    keys = {str(row["question_id"]): row["correct"] for row in data["app.assessment_answer_keys"]}
    invalid, incomplete = [], []
    checked_teacher, checked_aveli = 0, 0
    for version in sorted(data["app.assessment_versions"], key=lambda row: str(row["id"])):
        if version["published_at"] is None:
            continue
        checked_teacher += 1
        version_id = str(version["id"])
        bank = sorted(questions[version_id], key=lambda row: (row["position"], str(row["id"])))
        assessment = assessments[str(version["assessment_id"])]
        scope = assessment["scope"]
        reasons, ids = _question_issues(
            authority="teacher",
            scope=scope,
            questions=bank,
            keys=keys,
            lesson_ids={str(value) for value in version["lesson_ids"] or []},
        )
        minimum = 3 * assessment["served_question_count"] if scope == "family" else 25
        if len(bank) < minimum:
            reasons.add("bank:below_published_minimum")
        if version["question_bank_hash"] != _question_bank_hash(bank, keys):
            reasons.add("bank_hash:mismatch")
        identity = {"authority": "teacher", "version_id": version_id,
                    "assessment_id": str(version["assessment_id"]), "retired": version_id in retired}
        if reasons:
            invalid.append({**identity, "question_ids": ids, "reasons": sorted(reasons)})
        incomplete.append({**identity, "reasons": ["historical_source_content_not_reconstructed"]})

    aveli = defaultdict(list)
    for row in data["app.aveli_conduct_questions"]:
        aveli[row["version"]].append(row)
    aveli_keys = {str(row["question_id"]): row["correct"] for row in data["app.aveli_conduct_answer_keys"]}
    headers = {row["version"]: row for row in data["app.aveli_conduct_bank_versions"]}
    published = {version for version, rows in aveli.items() if any(row["status"] == "published" for row in rows)}
    published.update(version for version, header in headers.items() if header["status"] == "published")
    for version in sorted(published):
        checked_aveli += 1
        bank = sorted(aveli[version], key=lambda row: (row["position"], str(row["id"])))
        reasons, ids = _question_issues(authority="aveli", scope="family", questions=bank, keys=aveli_keys)
        header = headers.get(version)
        identity = {"authority": "aveli", "version": version}
        if header is None and not enforced:
            incomplete.append({**identity, "reasons": ["aveli_seal_not_yet_adopted"]})
        elif header is None or header["status"] != "published":
            reasons.add("seal:missing")
        else:
            actual = (await _rows(conn, "select app.aveli_bank_hash_v1(%s) as digest", (version,)))[0]["digest"]
            if (header["bank_hash"] != actual or [str(value) for value in header["question_ids"]] !=
                    [str(row["id"]) for row in bank] or any(row["status"] != "published" for row in bank)):
                reasons.add("seal:mismatch")
        if reasons:
            invalid.append({**identity, "question_ids": ids, "reasons": sorted(reasons)})
    return {"invalid": invalid, "incomplete": incomplete,
            "checked_teacher_versions": checked_teacher, "checked_aveli_versions": checked_aveli}


def _notification_inventory(data: Mapping[str, list[dict]]) -> dict:
    notifications = {str(row["id"]): row for row in data["app.notifications"]
                     if row["type"] in SCOPED_NOTIFICATION_TYPES}
    deliveries = defaultdict(list)
    for row in data["app.notification_deliveries"]:
        if row["channel"] == "email" and str(row["notification_id"]) in notifications:
            deliveries[str(row["notification_id"])].append(row)
    events = defaultdict(list)
    for row in data["app.notification_email_dispatch_events"]:
        events[str(row["delivery_id"])].append(row)
    result = {key: [] for key in ("ready_adopt", "historical", "unknown", "no_delivery", "protocol_v1", "integrity")}
    for notification_id in sorted(notifications):
        if not deliveries[notification_id]:
            result["no_delivery"].append(notification_id)
        for delivery in sorted(deliveries[notification_id], key=lambda row: str(row["id"])):
            delivery_id = str(delivery["id"])
            status = delivery["status"]
            if delivery["email_protocol_version"] == 1:
                result["protocol_v1"].append(delivery_id)
                # The SQL assert below validates the full append-only receipt
                # relation. This branch never substitutes a new identity.
                continue
            terminal = status in {"sent", "suppressed", "failed"}
            if terminal:
                result["historical"].append(delivery_id)
            contradiction = bool(events[delivery_id]) or any(
                delivery.get(field) is not None for field in (
                    "sent_at", "email_provider_message_id", "email_claim_token",
                    "email_first_handoff_at", "email_idempotency_key",
                )
            )
            if (status == "pending" and delivery["attempts"] == 0
                    and delivery["last_attempt_at"] is None and not contradiction):
                result["ready_adopt"].append(delivery_id)
            elif status == "failed" or status == "pending" or not terminal:
                result["unknown"].append(
                    {
                        "delivery_id": delivery_id,
                        "notification_id": notification_id,
                        "status": status,
                        "reason": "legacy_handoff_contradiction" if contradiction else "legacy_handoff_unknown",
                    }
                )
    return result


async def collect_inventory(conn: Any) -> dict[str, Any]:
    if conn.info.transaction_status != TransactionStatus.INTRANS:
        raise CompletionInventoryRefused("caller_snapshot_transaction_required")
    relations, sequences, data = await _snapshot(conn)
    protocols = {}
    for key, name in _CONTROLS.items():
        if len(data[name]) != 1:
            raise CompletionInventoryRefused("protocol_singleton_missing")
        protocols[key] = _canonical(data[name][0])
    attempts = _conduct_inventory(data)
    published = await _published_inventory(conn, data, enforced=protocols["assessment"]["enforced_at"] is not None)
    notifications = _notification_inventory(data)
    notifications["issuance_name_missing"] = await _rows(
        conn, "select * from (" + CREDENTIAL_EMAIL_MISSING_SOURCE_SQL
        + ") missing_source order by credential_id nulls last,delivery_id nulls first",
    )
    for delivery_id in notifications["protocol_v1"]:
        # This existing function is a SELECT-only assertion. Isolate a refusal
        # in a savepoint so one damaged delivery does not abort the inventory.
        # The caller's transaction is neither committed nor rolled back.
        try:
            async with conn.transaction():
                await conn.execute("select app.notification_email_assert_delivery(%s::uuid)", (delivery_id,))
        except Exception as exc:
            if getattr(exc, "sqlstate", None) != "P0001":
                raise
            notifications["integrity"].append({"delivery_id": delivery_id, "reason": "protocol_receipt_integrity"})
    return {
        "format": FORMAT,
        "population_digest": _digest({"format": FORMAT, "relations": relations, "sequences": sequences}),
        "relations": relations,
        "sequences": sequences,
        "protocols": protocols,
        "attempts": attempts,
        "published_questions": published,
        "notifications": notifications,
        "counts": {
            "relations": len(relations),
            "sequences": len(sequences),
            "rows": sum(item["count"] for item in relations.values()),
            "unsubmitted_family_attempts": len(attempts["expected_attempt_ids"]),
            "unknown_conduct": len(attempts["conduct_unknown"]),
            "invalid_published_banks": len(published["invalid"]),
            **{f"notification_{key}": len(value) for key, value in notifications.items()},
        },
        "process_drainage_verified": False,
        "provider_lookup_performed": False,
    }
