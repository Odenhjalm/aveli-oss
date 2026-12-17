"""Pure DCSA01/DCTA01 presentation: authorized facts in, finished catalog text out.

No repositories, settings, environment, database or authorization lookup lives here.
The calling authority supplies the facts and chooses the permitted presentation.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from string import Formatter
from types import MappingProxyType
from typing import Any, Final, Mapping

from . import swedish_time, text_catalog_service as catalog

TextCatalogError = catalog.TextCatalogError
TextFacts = Mapping[str, str | int]
TextField = tuple[str, TextFacts]

CLIENT_TEMPLATE_TEXT_IDS: Final[frozenset[str]] = frozenset(
    {"assessment.learner.question.progress"}
)

PUBLIC_PRESENTATION_TEXT_IDS: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType({
    catalog.ASSESSMENT_STUDIO_BUNDLE_ID: (
        "assessment.studio.loading",
        "assessment.studio.load_failed",
        "assessment.studio.save_failed",
        "assessment.studio.retry",
        "assessment.studio.refresh",
    ),
    catalog.ASSESSMENT_OPERATOR_BUNDLE_ID: (
        "assessment.operator.loading",
        "assessment.operator.load_failed",
        "assessment.operator.command_failed",
        "assessment.operator.retry",
        "assessment.operator.refresh",
    ),
    catalog.ASSESSMENT_LEARNER_BUNDLE_ID: (
        "assessment.learner.loading",
        "assessment.learner.load_failed",
        "assessment.learner.start_failed",
        "assessment.learner.result.loading",
        "assessment.learner.result.load_failed",
        "assessment.learner.retry",
        "assessment.learner.refresh",
        "assessment.learner.refused.surface_not_lit",
        "assessment.learner.attempt.cancel_failed",
    ),
    catalog.CREDENTIAL_VERIFY_BUNDLE_ID: (
        "credential.verify.loading",
        "credential.verify.load_failed",
        "credential.verify.retry",
        "credential.verify.unavailable",
    ),
    catalog.PROFILE_WINDOW_BUNDLE_ID: (
        "profile_window.loading",
        "profile_window.load_failed",
        "profile_window.retry",
        "profile_window.close",
        "profile_window.unavailable",
    ),
    catalog.CREDENTIAL_BUNDLE_ID: (
        "credential.badges.loading",
        "credential.badges.load_failed",
        "credential.badges.retry",
        "credential.badges.visibility.save_failed",
        "credential.badges.visibility.refresh",
    ),
})

_BUNDLE_BY_TEXT_ID: Final[dict[str, str]] = {
    text_id: bundle_id
    for bundle_id, ids in (
        (catalog.ASSESSMENT_LEARNER_BUNDLE_ID, catalog.ASSESSMENT_LEARNER_TEXT_IDS),
        (catalog.ASSESSMENT_STUDIO_BUNDLE_ID, catalog.ASSESSMENT_STUDIO_TEXT_IDS),
        (catalog.ASSESSMENT_OPERATOR_BUNDLE_ID, catalog.ASSESSMENT_OPERATOR_TEXT_IDS),
        (catalog.CREDENTIAL_BUNDLE_ID, catalog.CREDENTIAL_TEXT_IDS),
        (catalog.CREDENTIAL_VERIFY_BUNDLE_ID, catalog.CREDENTIAL_VERIFY_TEXT_IDS),
        (catalog.PROFILE_WINDOW_BUNDLE_ID, catalog.PROFILE_WINDOW_TEXT_IDS),
    )
    for text_id in ids
}

_PRESENTATION_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "title", "status", "intro_title", "intro_body", "examiner", "cooldown",
        "body", "label", "number", "issued_by", "profile_hint", "family", "issued", "record",
        "holder", "bank_status", "draw", "publish_title", "publish_body",
        "review_header", "source", "no_text", "teacher", "signature", "bank", "confirm_body", "withdraw_body",
        "review_minimum", "approve_title", "proposed_title",
        # ACA02 §5.2 / DCTA02 §2: the Studio window's family facts as finished sentences.
        "home_hint", "diploma_first", "ineligible", "create_confirm", "share",
        # ACA02 §5.3–§5.4 / DCTA02 §2 (Law 19b): the run's progress and skipped lessons, the
        # reused answer, and the generate button's call and its block.
        "progress", "skipped", "reused", "cta", "blocked",
        # ACA02 §5.2 / DCTA02 §2 (DCSA01 §3.2 as amended): the operator approval's state on
        # the diploma draft, standing or lost with its reason.
        "operator_approval",
        # ACA02 §5.1 / DCTA02 §3: the course sub-test's purpose before its intro body, the
        # pointer row in a step that is not last, and the step-end button's label.
        "purpose", "row", "step_end",
        "identity", "unsaved_answers", "leave_hint", "retained", "next",
        "cancel_body",
        "help",
        "checklist", "rephrase_rejected", "duplicate_subtest", "comparison_changed",
    }
)


def render_text(text_id: str, *, facts: TextFacts | None = None) -> str:
    """Fill exactly the named template arguments; never stringify arbitrary facts."""
    if not isinstance(text_id, str) or text_id not in _BUNDLE_BY_TEXT_ID:
        raise TextCatalogError("Unknown assessment presentation text id")
    bundle = catalog.get_bundle(_BUNDLE_BY_TEXT_ID[text_id], catalog.DEFAULT_LOCALE)
    texts = bundle.get("texts")
    template = texts.get(text_id) if isinstance(texts, Mapping) else None
    if not isinstance(template, str) or not template.strip():
        raise TextCatalogError(f"Missing assessment presentation text: {text_id}")
    supplied = {} if facts is None else facts
    if not isinstance(supplied, Mapping):
        raise TextCatalogError(f"Invalid presentation arguments: {text_id}")
    try:
        parts = tuple(Formatter().parse(template))
    except ValueError as exc:
        raise TextCatalogError(f"Invalid catalog template: {text_id}") from exc
    required = set()
    for _literal, key, format_spec, conversion in parts:
        if key is None:
            continue
        if not key.isidentifier() or format_spec or conversion:
            raise TextCatalogError(f"Invalid catalog interpolation key: {text_id}")
        required.add(key)
    if set(supplied) != required:
        raise TextCatalogError(f"Missing or unexpected presentation arguments: {text_id}")
    values: dict[str, str] = {}
    for key, value in supplied.items():
        if type(value) is int:
            values[key] = str(value)
        elif isinstance(value, str) and value.strip():
            values[key] = value
        else:
            raise TextCatalogError(f"Empty or invalid presentation argument: {text_id}:{key}")
    result = template.format_map(values)
    if not result.strip():
        raise TextCatalogError(f"Empty completed presentation text: {text_id}")
    return result


def compose_presentation(fields: Mapping[str, TextField]) -> dict[str, str]:
    """DCTA01 section 7 named fields; omit absent optional lines before calling."""
    if not isinstance(fields, Mapping) or not fields:
        raise TextCatalogError("Presentation requires named fields")
    result = {}
    for name, field in fields.items():
        if name not in _PRESENTATION_FIELDS or not isinstance(field, tuple) or len(field) != 2:
            raise TextCatalogError("Unknown or invalid presentation field")
        text_id, facts = field
        result[name] = render_text(text_id, facts=facts)
    return result


def compose_refusal(
    code: str,
    *,
    text_id: str,
    facts: Mapping[str, Any] | None = None,
    message_args: TextFacts | None = None,
) -> dict[str, Any]:
    """Keep machine facts separate; only explicit message_args enter the text."""
    if not isinstance(code, str) or not code.strip():
        raise TextCatalogError("Refusal requires a machine code")
    if facts is not None and not isinstance(facts, Mapping):
        raise TextCatalogError("Refusal requires typed facts")
    return {
        "code": code,
        "facts": dict(facts) if facts is not None else {},
        "message": render_text(text_id, facts=message_args),
    }


def _instant(value: datetime | str) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError as exc:
            raise TextCatalogError("Invalid presentation instant") from exc
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise TextCatalogError("Presentation instant must carry a timezone")
    return value


def format_date(instant: datetime | str) -> str:
    """DCTA01's Swedish calendar date, independent of server/browser local zone."""
    value = _instant(instant)
    local = swedish_time.to_swedish(value)
    return f"{swedish_time.format_swedish_date(value)} {local.year}"


def format_datetime(instant: datetime | str) -> str:
    """DCTA01's explicit Swedish wall-clock rendering of an aware instant."""
    value = _instant(instant)
    local = swedish_time.to_swedish(value)
    return f"{format_date(value)} kl. {local.hour:02d}.{local.minute:02d} (svensk tid)"


def diploma_gate_title(
    *, title: str | None, title_approved: bool, second_reading_recorded: bool
) -> str:
    """An unapproved or unreviewed proposed title never becomes learner copy."""
    if type(title_approved) is not bool or type(second_reading_recorded) is not bool:
        raise TextCatalogError("Diploma title requires canonical approval facts")
    if not title_approved or not second_reading_recorded:
        return render_text("assessment.learner.gate.row.title_pending")
    if title is None:
        raise TextCatalogError("Approved diploma title is missing")
    return render_text("assessment.learner.gate.row.title")


def public_presentation_bundles() -> list[dict[str, object]]:
    """The exact fact-free bootstrap projection, hashed over only its own values."""
    result: list[dict[str, object]] = []
    for bundle_id, ids in PUBLIC_PRESENTATION_TEXT_IDS.items():
        texts = {text_id: render_text(text_id) for text_id in ids}
        if any("{" in value or "}" in value for value in texts.values()):
            raise TextCatalogError("Public presentation text must be static")
        bundle: dict[str, object] = {
            "bundle_id": bundle_id,
            "locale": catalog.DEFAULT_LOCALE,
            "version": catalog.CATALOG_VERSION,
            "texts": texts,
        }
        encoded = json.dumps(
            bundle, ensure_ascii=False, separators=(",", ":"), sort_keys=True
        ).encode("utf-8")
        bundle["hash"] = f"sha256:{hashlib.sha256(encoded).hexdigest()}"
        result.append(bundle)
    return result


def verification_not_found_bundle() -> dict[str, object]:
    """DCSA01 section 7: a single neutral word, never the whole verify bundle."""
    bundle: dict[str, object] = {
        "bundle_id": catalog.CREDENTIAL_VERIFY_BUNDLE_ID,
        "locale": catalog.DEFAULT_LOCALE,
        "version": catalog.CATALOG_VERSION,
        "texts": {"credential.verify.not_found": render_text("credential.verify.not_found")},
    }
    encoded = json.dumps(bundle, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    bundle["hash"] = f"sha256:{hashlib.sha256(encoded).hexdigest()}"
    return bundle
