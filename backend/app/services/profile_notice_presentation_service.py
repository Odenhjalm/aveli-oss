"""DPC01 retained information text, independent of current catalog wording."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from . import text_catalog_service as catalog

NOTICE_VERSION = 1
CURRENT_TEXT_VERSIONS = {
    False: "profile-window-v1-pre_activation-20260923",
    True: "profile-window-v1-active-20260923",
}


def resolve(text_version: str | None) -> dict[str, Any] | None:
    """Resolve a retained identity; unknown/unsupported input is not evidence."""
    if not isinstance(text_version, str):
        return None
    record = catalog.PROFILE_WINDOW_NOTICE_PRESENTATIONS.get(text_version)
    if record is None:
        return None
    record = dict(record)
    pair = json.dumps([record["title"], record["body"]], ensure_ascii=False, separators=(",", ":"))
    digest = "sha256:" + hashlib.sha256(pair.encode("utf-8")).hexdigest()
    if digest != record["text_hash"]:
        raise catalog.TextCatalogError("Retained profile information revision changed")
    if record["variant"] not in {"pre_activation", "active"}:
        raise catalog.TextCatalogError("Invalid retained profile information variant")
    return {"notice_text_version": text_version, **record}


def current(*, active: bool) -> dict[str, Any]:
    if type(active) is not bool:
        raise ValueError("profile posture must be canonical boolean")
    record = resolve(CURRENT_TEXT_VERSIONS[active])
    if record is None or record["notice_version"] != NOTICE_VERSION:
        raise catalog.TextCatalogError("Current profile information revision missing")
    return record


def read_payload(*, active: bool) -> dict[str, Any]:
    record = current(active=active)
    bundle = {
        "bundle_id": catalog.PROFILE_WINDOW_BUNDLE_ID,
        "locale": catalog.DEFAULT_LOCALE,
        "version": record["notice_text_version"],
        "texts": {record["title_id"]: record["title"], record["body_id"]: record["body"]},
    }
    encoded = json.dumps(bundle, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    bundle["hash"] = "sha256:" + hashlib.sha256(encoded).hexdigest()
    return {
        "notice_text_version": record["notice_text_version"],
        "notice_version": record["notice_version"],
        "variant": record["variant"],
        "title": record["title"],
        "body": record["body"],
        "text_bundles": [bundle],
    }


def email_texts(text_version: str) -> dict[str, str]:
    record = resolve(text_version)
    if record is None:
        raise catalog.TextCatalogError("Unknown profile information revision")
    # No optional link: the same frozen words suffice for both delivery contexts.
    return {
        "subject": record["subject"],
        "text_body": "\n\n".join([record["greeting"], record["body"], record["signature"]]),
    }
