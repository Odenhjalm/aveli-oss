
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services import email_governance as governance
from app.services import text_catalog_service
from app.services.notification_contracts import (
    EMAIL_CONSENT_BOUNDARY_LETTER_TYPES,
    EMAIL_CONSENT_OWNER_TYPES,
    PREFERENCE_SURFACE_ROWS,
    SUPPORTED_NOTIFICATION_TYPES,
    default_notification_channels,
)

APP_DIR = Path(__file__).resolve().parents[1] / "app"
TRANSPORT_CALL = re.compile(
    r"\b(?:email_service\.)?(send_email|send_invitation_email|send_frozen_notification_email)\("
)


def _module_name(path: Path) -> str:
    relative = path.relative_to(APP_DIR.parent).with_suffix("")
    return ".".join(relative.parts)


def _transport_callers() -> set[str]:
    callers: set[str] = set()
    for path in sorted(APP_DIR.rglob("*.py")):
        if path.name == "email_service.py":
            continue
        source = path.read_text(encoding="utf-8")
        for line in source.splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or stripped.startswith(("from ", "import ")):
                continue
            if TRANSPORT_CALL.search(line):
                callers.add(_module_name(path))
                break
    return callers


# --- notification types -------------------------------------------------------


def test_every_supported_type_has_exactly_one_governance() -> None:
    table = governance.email_governance_table()
    assert set(table) == set(SUPPORTED_NOTIFICATION_TYPES)
    for notification_type, entry in table.items():
        has_email = "email" in default_notification_channels(notification_type)
        if not has_email:
            assert entry.kind == governance.NO_EMAIL_CHANNEL, notification_type
            continue
        assert entry.row_id is not None or entry.is_exempt, (
            f"{notification_type} sends e-mail without a row or an explicit exemption"
        )


@pytest.mark.parametrize("notification_type", SUPPORTED_NOTIFICATION_TYPES)
def test_an_email_type_is_row_governed_or_explicitly_exempt(notification_type: str) -> None:
    # The whole point: a type that sends e-mail must either be reachable from
    # a row under Notiser or be named, with its reason, in the register.
    entry = governance.governance_for_notification_type(notification_type)
    if "email" not in default_notification_channels(notification_type):
        assert entry.kind == governance.NO_EMAIL_CHANNEL
        return
    row_ids = {row_id for row_id, _ in PREFERENCE_SURFACE_ROWS}
    if entry.row_id is not None:
        assert entry.row_id in row_ids
        assert notification_type not in governance.EMAIL_CONSENT_EXEMPT_NOTIFICATION_TYPES
    else:
        assert entry.kind in {
            governance.EXEMPT_SECURITY,
            governance.EXEMPT_OWNER_DECISION,
            governance.EXEMPT_CONTRACT_PENDING,
        }
        assert entry.reason.strip()


def test_the_exempt_register_names_only_email_types_without_a_row() -> None:
    row_types = {t for _, members in PREFERENCE_SURFACE_ROWS for t in members}
    for notification_type, entry in governance.EMAIL_CONSENT_EXEMPT_NOTIFICATION_TYPES.items():
        assert notification_type in SUPPORTED_NOTIFICATION_TYPES
        assert "email" in default_notification_channels(notification_type)
        assert notification_type not in row_types
        assert notification_type not in EMAIL_CONSENT_OWNER_TYPES
        assert entry.is_exempt


def test_the_mapping_of_2026_11_03() -> None:
    table = {t: g.kind for t, g in governance.email_governance_table().items()}
    assert table == {
        "lesson_drip": governance.NO_EMAIL_CHANNEL,
        "purchase": "row:purchase",
        "message": governance.NO_EMAIL_CHANNEL,
        "course_withdrawn": governance.NO_EMAIL_CHANNEL,
        "classroom_teacher_intent": governance.NO_EMAIL_CHANNEL,
        "live_lesson_email": "row:live_lesson_email",
        "intro_offer_email": "row:offers",
        "teacher_offer_campaign": "row:offers",
        "credential_issued": governance.EXEMPT_OWNER_DECISION,
        "assessment_review": governance.EXEMPT_CONTRACT_PENDING,
        "assessment_teacher_notice": governance.EXEMPT_CONTRACT_PENDING,
        "profile_window_information": governance.EXEMPT_CONTRACT_PENDING,
        "intro_lesson_email": "row:lesson_drip",
        "intro_start_email": "row:lesson_drip",
        "welcome_email": "row:lesson_drip",
        "pro_decision": governance.NO_EMAIL_CHANNEL,
    }


def test_welcome_letter_borrows_the_intro_row_without_moving_the_boundary() -> None:
    assert EMAIL_CONSENT_OWNER_TYPES["welcome_email"] == "lesson_drip"
    assert "welcome_email" not in EMAIL_CONSENT_BOUNDARY_LETTER_TYPES
    assert EMAIL_CONSENT_BOUNDARY_LETTER_TYPES == ("intro_lesson_email", "intro_start_email")


# --- the surface ---------------------------------------------------------------


def test_profil_has_no_new_rows_only_email_on_kvittens() -> None:
    assert PREFERENCE_SURFACE_ROWS == (
        ("lesson_drip", ("lesson_drip",)),
        ("purchase", ("purchase",)),
        ("live_lesson_email", ("live_lesson_email",)),
        ("offers", ("intro_offer_email", "teacher_offer_campaign")),
    )
    assert default_notification_channels("purchase") == ("in_app", "push", "email")
    assert default_notification_channels("lesson_drip") == ("in_app", "push")
    assert default_notification_channels("live_lesson_email") == ("email",)
    assert default_notification_channels("intro_offer_email") == ("email",)
    assert default_notification_channels("teacher_offer_campaign") == ("email",)
    labels = {
        text_id
        for text_id in text_catalog_service._PROFILE_NOTIFICATION_PREFERENCES_TEXT_IDS
        if text_id.startswith("profile_notification_preferences.type.")
    }
    assert labels == {
        "profile_notification_preferences.type.lesson_drip",
        "profile_notification_preferences.type.purchase",
        "profile_notification_preferences.type.live_lesson_email",
        "profile_notification_preferences.type.offers",
    }


def test_profil_states_honestly_which_letters_are_always_sent() -> None:
    bundle = text_catalog_service.get_bundle(
        text_catalog_service.PROFILE_NOTIFICATION_PREFERENCES_BUNDLE_ID,
        text_catalog_service.DEFAULT_LOCALE,
    )
    line = bundle["texts"]["profile_notification_preferences.always_sent"]
    assert "lösenord" in line and "e-postadress" in line
    # While the diploma letter and the profile notice are exempt, the line
    # says so; if the register changes the sentence changes in the same act.
    exempt = set(governance.EMAIL_CONSENT_EXEMPT_NOTIFICATION_TYPES)
    assert ("diplom" in line) == ("credential_issued" in exempt)
    assert ("profilens synlighet" in line) == ("profile_window_information" in exempt)


# --- direct senders ------------------------------------------------------------


def test_every_transport_caller_is_registered_and_every_entry_exists() -> None:
    callers = _transport_callers()
    registered = set(governance.DIRECT_EMAIL_SENDERS)
    missing = callers - registered
    assert not missing, f"transport callers without governance: {sorted(missing)}"
    stale = registered - callers
    assert not stale, f"registered modules that no longer call the transport: {sorted(stale)}"


def test_security_exemptions_are_exactly_the_account_letters() -> None:
    security = {
        module for module, g in governance.DIRECT_EMAIL_SENDERS.items()
        if g.kind == governance.EXEMPT_SECURITY
    }
    assert security == {"app.services.email_verification"}


def test_direct_senders_name_a_row_an_exemption_or_the_frozen_protocol() -> None:
    row_ids = {row_id for row_id, _ in PREFERENCE_SURFACE_ROWS}
    for module, entry in governance.DIRECT_EMAIL_SENDERS.items():
        assert entry.reason.strip(), module
        if entry.row_id is not None:
            assert entry.row_id in row_ids, module
        else:
            assert entry.kind in {
                governance.EXEMPT_SECURITY,
                governance.EXEMPT_OWNER_DECISION,
                governance.EXEMPT_CONTRACT_PENDING,
                governance.EXEMPT_ACTIVATION_PENDING,
                governance.SELF_REQUESTED,
            }, module
