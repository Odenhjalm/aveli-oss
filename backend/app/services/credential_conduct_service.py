
from __future__ import annotations

from typing import Final
import hashlib
import json

from . import text_catalog_service as catalog


APPROVED_REVISIONS: Final[dict[int, dict[str, str]]] = {
    1: {
        "hash": "sha256:94caa671f4448a7e2e33d64a2d97e679650f88a6b27fa48dcd693f17a8837888",
        "ratification": "DIPL-CREDENTIAL-CONDUCT-TEXT-V1-RATIFICATION-2026-09-25-v1",
    },
}


def current_approved_version() -> int | None:
    version = catalog.CREDENTIAL_CONDUCT_TEXT_VERSION
    approval = APPROVED_REVISIONS.get(version)
    if not approval or not approval.get("ratification"):
        return None
    bundle = catalog.get_bundle(catalog.CREDENTIAL_CONDUCT_BUNDLE_ID, catalog.DEFAULT_LOCALE)
    if approval.get("hash") != bundle["hash"]:
        return None
    return version


def approved_revision(text_version: int) -> dict[str, object] | None:
    if type(text_version) is not int or text_version <= 0:
        return None
    approval = APPROVED_REVISIONS.get(text_version)
    if not approval or not approval.get("ratification"):
        return None
    bundle_id = approval.get("bundle_id", f"credential.conduct.v{text_version}")
    locale = approval.get("locale", catalog.DEFAULT_LOCALE)
    try:
        bundle = catalog.get_bundle(bundle_id, locale)
    except catalog.TextCatalogError:
        return None
    bundle = {key: value for key, value in bundle.items() if key != "hash"}
    bundle["version"] = approval.get("catalog_version", "catalog_v1")
    encoded = json.dumps(bundle, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    if approval.get("hash") != "sha256:" + digest:
        return None
    return {"text_version": text_version, "bundle_id": bundle_id, "locale": locale,
            "bundle_hash": digest, "ratification_id": approval["ratification"]}


def acceptance_is_verified(acceptance: dict[str, object] | None) -> bool:
    if not acceptance:
        return False
    revision = approved_revision(acceptance.get("text_version"))
    return revision is not None and all(acceptance.get(key) == value for key, value in revision.items())
