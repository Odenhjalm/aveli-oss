from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Final, Mapping, Sequence

from .diploma_practice_text_catalog import TEXTS as _DPP_TEXTS, FIXED_BUNDLES as _DPP_FIXED_BUNDLES
from . import pro_text_catalog as _PRO
from . import connect_text_catalog as _CONNECT

CATALOG_VERSION: Final[str] = "catalog_v1"
LIVE_BACKGROUND_BUNDLE_ID: Final[str] = "media_system.live_background.v1"
LIVE_BACKGROUND_TEXTS: Final[dict[str, str]] = {
    "media_system.live_background.title": "Bakgrundsbilder",
    "media_system.live_background.action.none": "Ingen effekt",
    "media_system.live_background.action.camera": "Kamera",
    "media_system.live_background.action.blur": "Bakgrundsoskärpa",
    "media_system.live_background.action.image": "Bakgrundsbild",
    "media_system.live_background.action.retry": "Försök igen",
    "media_system.live_background.action.refresh_library": "Uppdatera bakgrundsbilder",
    "media_system.live_background.tooltip.none": "Visa kameran utan effekt",
    "media_system.live_background.tooltip.blur": "Gör bakgrunden oskarp",
    "media_system.live_background.tooltip.image": "Visa vald bild som bakgrund",
    "media_system.live_background.helper.none": "Utan effekter",
    "media_system.live_background.helper.image": "Bild bakom dig",
    "media_system.live_background.status.none": "Ingen bakgrundseffekt är aktiv.",
    "media_system.live_background.status.library_loading": "Hämtar bakgrundsbilder…",
    "media_system.live_background.status.image_loading": "Laddar bakgrundsbild…",
    "media_system.live_background.status.processor_loading": "Förbereder bakgrundseffekt…",
    "media_system.live_background.status.prepared": (
        "Bakgrundseffekten är vald. Slå på kameran för att använda den."
    ),
    "media_system.live_background.status.active": "Bakgrundseffekten är aktiv.",
    "media_system.live_background.status.blur_active": "Bakgrundsoskärpa är aktiv.",
    "media_system.live_background.status.image_active": "Bakgrundsbilden är aktiv.",
    "media_system.live_background.status.failed": "Bakgrundseffekten kunde inte starta. Försök igen.",
    "media_system.live_background.status.camera_fallback": "Kameran fortsätter utan bakgrundseffekt.",
    "media_system.live_background.status.camera_off": "Kameran är avstängd.",
    "media_system.live_background.status.unsupported": "Bakgrundseffekter är inte tillgängliga här.",
    "media_system.live_background.status.blur_unavailable": "Bakgrundsoskärpa är inte tillgänglig här.",
    "media_system.live_background.status.image_unavailable": "Bakgrundsbild är inte tillgänglig här.",
    "media_system.live_background.status.library_failed": "Bakgrundsbilderna kunde inte hämtas. Försök igen.",
    "media_system.live_background.status.surface_failed": (
        "Kontrollerna för bakgrundseffekter kunde inte hämtas. Försök igen."
    ),
    "media_system.live_background.status.preparing": "Förbereder bakgrund…",
    "media_system.live_background.status.ready": "Bakgrunden är förberedd.",
    "media_system.live_background.status.preparation_failed": (
        "Bakgrunden kunde inte förberedas. Du kan försöka aktivera den igen."
    ),
    "media_system.live_background.status.reload_required": (
        "Bakgrundseffekten kunde inte laddas. Ladda om sidan när lektionen är avslutad och försök igen."
    ),
    "media_system.live_background.state.active": "Aktiv",
    "media_system.live_background.state.selected": "Vald",
    "media_system.live_background.state.inactive": "Inte aktiv",
    "media_system.live_background.state.busy": "Ändras",
    "media_system.live_background.state.changing": "Ändrar…",
    "media_system.live_background.state.unavailable": "Inte tillgänglig här",
}
LIVE_BACKGROUND_PREFLIGHT_BUNDLE_ID: Final[str] = "media_system.live_background.preflight.v1"
LIVE_BACKGROUND_FALLBACK_WARNING_BUNDLE_ID: Final[str] = (
    "media_system.live_background.fallback_warning.v1"
)
LIVE_BACKGROUND_FALLBACK_WARNING_TEXTS: Final[dict[str, str]] = {
    "media_system.live_background.fallback_warning.raw_camera_room_visible": (
        "Bakgrundseffekten fungerar inte. Kameran fortsätter utan effekt. "
        "Ditt rum kan nu synas för deltagarna."
    ),
}
LIVE_BACKGROUND_PREFLIGHT_TEXTS: Final[dict[str, str]] = {
    "media_system.live_background.preflight.version.title": "Appversion",
    "media_system.live_background.preflight.version.checking": "Kontrollerar appversion…",
    "media_system.live_background.preflight.version.current": "Appversionen är aktuell.",
    "media_system.live_background.preflight.version.available": "Det finns en ny appversion.",
    "media_system.live_background.preflight.version.unknown": (
        "Appversionen kunde inte kontrolleras. Du kan fortsätta med kamera och mikrofon."
    ),
    "media_system.live_background.preflight.version.defer_live": (
        "Uppdatera sidan när lektionen är avslutad."
    ),
    "media_system.live_background.preflight.version.defer_unsaved": (
        "Spara eller avbryt dina ändringar innan du uppdaterar sidan."
    ),
    "media_system.live_background.preflight.version.defer_busy": (
        "Vänta tills den pågående åtgärden är klar innan du uppdaterar sidan."
    ),
    "media_system.live_background.preflight.version.updating": "Uppdaterar sidan…",
    "media_system.live_background.preflight.version.reload_failed": (
        "Sidan kunde inte uppdateras. Försök igen när det är säkert att lämna sidan."
    ),
    "media_system.live_background.preflight.action.check_version": "Kontrollera igen",
    "media_system.live_background.preflight.action.update_app": "Uppdatera sidan",
    "media_system.live_background.preflight.action.retry_surface": "Försök igen",
    "media_system.live_background.preflight.observation.camera_off": (
        "Slå på kameran för att kontrollera bakgrundseffekten."
    ),
    "media_system.live_background.preflight.observation.none": "Ingen bakgrundseffekt är vald.",
    "media_system.live_background.preflight.observation.checking": "Kontrollerar bakgrundseffekten…",
    "media_system.live_background.preflight.observation.observed": (
        "Bakgrundseffekten bearbetar kamerabilden."
    ),
    "media_system.live_background.preflight.observation.stale": (
        "Bakgrundseffekten behöver kontrolleras igen."
    ),
    "media_system.live_background.preflight.observation.failed": (
        "Bakgrundseffekten kunde inte kontrolleras. Du kan fortsätta utan effekt och försöka igen."
    ),
    "media_system.live_background.preflight.observation.stalled": (
        "Bakgrundseffekten har slutat bearbeta kamerabilden. Du kan fortsätta utan effekt och försöka igen."
    ),
}
COURSE_CTA_BUNDLE_ID: Final[str] = "course_cta.v1"
COURSE_LESSON_CHROME_BUNDLE_ID: Final[str] = "course_lesson.chrome.v1"
LIVE_LESSON_CLOSURE_WINDOW_BUNDLE_ID: Final[str] = "live_lesson_closure.window.v1"
LIVE_LESSON_LEARNER_END_STATE_BUNDLE_ID: Final[str] = (
    "live_lesson_closure.learner_end_state.v1"
)
LIVE_LESSON_ADMISSION_WAITING_BUNDLE_ID: Final[str] = (
    "live_lesson_admission.learner_waiting_state.v1"
)
LIVE_LESSON_ADMISSION_PRELIVE_BUNDLE_ID: Final[str] = (
    "live_lesson_admission.learner_prelive_window.v1"
)
CLASSROOM_GATHERING_COUNTDOWN_BUNDLE_ID: Final[str] = (
    "classroom_gathering_countdown.v1"
)
PROFILE_NOTIFICATION_PREFERENCES_BUNDLE_ID: Final[str] = (
    "profile_notification_preferences.v1"
)
# Include the diploma and supporting assessment credentials.
CREDENTIAL_BUNDLE_ID: Final[str] = "credential.v1"
CREDENTIAL_CONSENT_TEXT_VERSION: Final[int] = 1
# The public verification page (`assessment_credential_surface_contract.md` §6.4):
# what the diploma is, never who the account is (CRED01 Law 8).
CREDENTIAL_VERIFY_BUNDLE_ID: Final[str] = "credential.verify.v1"
# The profile window (`assessment_credential_surface_contract.md` §6.5, PPW01):
# the labels, the self hint and the information notice (Information Duty).
PROFILE_WINDOW_BUNDLE_ID: Final[str] = "profile_window.v1"
# The learner's assessment surface (`assessment_credential_surface_contract.md`
# §6.1, plus the three strings ACA01 §4.2 added): the sub-test rows, the intro,
# the question chrome, the results, the diploma gate and its checklist, the
# refusals. Values in braces are composed by the backend from its own data.
ASSESSMENT_LEARNER_BUNDLE_ID: Final[str] = "assessment.learner.v1"
# The teacher's studio (`assessment_credential_surface_contract.md` §6.7, plus the
# three strings ACA01 §4.2 added) and the operator's approval (§6.8).
ASSESSMENT_STUDIO_BUNDLE_ID: Final[str] = "assessment.studio.v1"
ASSESSMENT_OPERATOR_BUNDLE_ID: Final[str] = "assessment.operator.v1"
CREDENTIAL_CONDUCT_BUNDLE_ID: Final[str] = "credential.conduct.v1"
CREDENTIAL_CONDUCT_TEXT_VERSION: Final[int] = 1
DEFAULT_LOCALE: Final[str] = "sv-SE"
LESSON_RELEASE_DRIP_LOCKED_TEXT_ID: Final[str] = (
    "course_lesson.lesson_release.drip_locked"
)


class TextCatalogError(RuntimeError):
    pass


def onboarding_recovery_texts() -> dict[str, str]:
    """ONB-RECOVERY: delivered with entry state, before the notice request.

    Operational error/help copy under system_text_authority_contract; does not
    change the retained profile-information text or its receipt identity.
    """
    return {
        "version": "onboarding.recovery.v1",
        "notice_loading": "Vi hämtar informationen om din profil. Du kan fylla i dina uppgifter under tiden.",
        "notice_failed": (
            "Informationen om din profil kunde inte hämtas. Dina uppgifter finns kvar här. "
            "Försök igen för att kunna fortsätta."
        ),
        "retry": "Försök igen",
        "save_failed": (
            "Vi kunde inte bekräfta att profilen sparades. Dina uppgifter finns kvar här. "
            "Kontrollera uppkopplingen och försök igen."
        ),
        "session_expired": "Din inloggning behöver förnyas. Logga in igen för att fortsätta.",
        "membership_failed": "Vi kunde inte bekräfta ditt val. Kontrollera uppkopplingen och försök igen.",
    }


_STUDIO_LIVING_COURSE_TEXTS: Final[dict[str, str]] = {
    "studio_editor.living_course.lesson_created_with_schedule": (
        "Lektion skapad. Deltagarna får åtkomst enligt kursens schema."
    ),
    "studio_editor.living_course.first_remaining_lesson": (
        "Första kvarvarande lektionen låses upp dag {dag}."
    ),
}


def studio_living_course_presentation(*, first_unlock_offset_days: int | None = None) -> dict[str, str]:
    prefix = "studio_editor.living_course."
    result = {}
    for field in ("lesson_created_with_schedule", "first_remaining_lesson"):
        template = _STUDIO_LIVING_COURSE_TEXTS.get(prefix + field)
        if not isinstance(template, str) or not template.strip():
            raise TextCatalogError(f"Missing living course text: {field}")
        if field == "first_remaining_lesson":
            if first_unlock_offset_days is None:
                continue
            if type(first_unlock_offset_days) is not int or first_unlock_offset_days <= 0:
                raise TextCatalogError("Invalid first remaining lesson offset")
            result[field] = template.format(dag=first_unlock_offset_days)
        else:
            result[field] = template
    return result


_COURSE_CTA_TEXT_IDS: Final[tuple[str, ...]] = (
    "course.cta.continue",
    "course.cta.enroll",
    "course.cta.buy",
    "course.cta.unavailable",
    "course.cta.ended",
    "lesson.cta.continue",
    "lesson.cta.start",
    "lesson.cta.buy",
    "lesson.cta.unavailable",
)

_COURSE_LESSON_CHROME_TEXT_IDS: Final[tuple[str, ...]] = (
    "course_lesson.course.title_fallback",
    "course_lesson.course.drip_release_notice",
    "course_lesson.lesson.title_fallback",
    "course_lesson.lesson.content_missing",
    "course_lesson.assessment.load_failed",
    "course_lesson.assessment.retry",
    "course_lesson.lesson.previous",
    "course_lesson.lesson.next",
    "course_lesson.lesson.paper_scale.label",
    "course_lesson.lesson.paper_scale.decrease",
    "course_lesson.lesson.paper_scale.increase",
    "course_lesson.lesson.paper_scale.percent_25",
    "course_lesson.lesson.paper_scale.percent_50",
    "course_lesson.lesson.paper_scale.percent_75",
    "course_lesson.lesson.paper_scale.percent_100",
    "course_lesson.lesson.paper_scale.percent_125",
    "course_lesson.lesson.paper_scale.percent_150",
    "course_lesson.lesson.paper_scale.percent_175",
    "course_lesson.lesson.paper_scale.percent_200",
    "learner_course_family_progression.cta.open_intro_selection",
)

_LIVE_LESSON_CLOSURE_WINDOW_TEXT_IDS: Final[tuple[str, ...]] = (
    "live_lesson_closure.window.title",
    "live_lesson_closure.window.intro",
    "live_lesson_closure.window.empty",
    "live_lesson_closure.window.not_promotable",
    "live_lesson_closure.window.save",
    "live_lesson_closure.window.dismiss",
    "live_lesson_closure.window.removed_title",
    "live_lesson_closure.window.removed_body",
    "live_lesson_closure.window.expired_body",
    "live_lesson_closure.window.saved_none",
    "live_lesson_closure.window.saved_one",
    "live_lesson_closure.window.saved_many",
    "live_lesson_closure.window.failed",
)

_LIVE_LESSON_LEARNER_END_STATE_TEXT_IDS: Final[tuple[str, ...]] = (
    "live_lesson_closure.learner_end_state.eyebrow",
    "live_lesson_closure.learner_end_state.title",
    "live_lesson_closure.learner_end_state.body",
)

_LIVE_LESSON_ADMISSION_WAITING_TEXT_IDS: Final[tuple[str, ...]] = (
    "live_lesson_admission.learner_waiting_state.eyebrow",
    "live_lesson_admission.learner_waiting_state.title",
    "live_lesson_admission.learner_waiting_state.body",
)

_LIVE_LESSON_ADMISSION_PRELIVE_TEXT_IDS: Final[tuple[str, ...]] = (
    "live_lesson_admission.learner_prelive_window.eyebrow",
    "live_lesson_admission.learner_prelive_window.title",
    "live_lesson_admission.learner_prelive_window.body",
)

_CLASSROOM_GATHERING_COUNTDOWN_TEXT_IDS: Final[tuple[str, ...]] = (
    "classroom_gathering_countdown.label",
    "classroom_gathering_countdown.due",
)

_PROFILE_NOTIFICATION_PREFERENCES_TEXT_IDS: Final[tuple[str, ...]] = (
    "profile_notification_preferences.title",
    "profile_notification_preferences.channel.in_app",
    "profile_notification_preferences.channel.push",
    "profile_notification_preferences.channel.email",
    "profile_notification_preferences.type.lesson_drip",
    "profile_notification_preferences.type.purchase",
    "profile_notification_preferences.type.live_lesson_email",
    "profile_notification_preferences.type.offers",
    "profile_notification_preferences.update_failed",
    "profile_notification_preferences.always_sent",
)

ASSESSMENT_STUDIO_TEXT_IDS: Final[tuple[str, ...]] = (
    "assessment.studio.section.title",
    "assessment.studio.workspace.title",
    "assessment.studio.workspace.family",
    "assessment.studio.workspace.credentials",
    "assessment.studio.workspace.empty",
    "assessment.studio.workspace.quiz_missing",
    "assessment.studio.workspace.final_missing",
    "assessment.studio.workspace.quiz",
    "assessment.studio.workspace.final",
    "assessment.studio.workspace.draft",
    "assessment.studio.workspace.published",
    "assessment.studio.workspace.retired",
    "assessment.studio.workspace.sources",
    "assessment.studio.workspace.step",
    "assessment.studio.bank.status",
    "assessment.studio.generate.cta",
    "assessment.studio.generate.no_text",
    "assessment.studio.review.header",
    "assessment.studio.review.approve",
    "assessment.studio.review.edit",
    "assessment.studio.review.regenerate",
    "assessment.studio.review.reject",
    "assessment.studio.review.source",
    "assessment.studio.checklist.one_answer",
    "assessment.studio.checklist.follows_text",
    "assessment.studio.checklist.no_trick",
    "assessment.studio.checklist.balanced",
    "assessment.studio.publish.title",
    "assessment.studio.publish.body",
    "assessment.studio.publish.cta",
    "assessment.studio.publish.refused.bank_too_small",
    "assessment.studio.publish.refused.unapproved",
    "assessment.studio.publish.refused.no_source",
    "assessment.studio.publish.refused.boolean_in_diploma",
    "assessment.studio.publish.refused.empty_lesson",
    "assessment.studio.publish.refused.operator_approval",
    "assessment.studio.publish.refused.qa_confirmation",
    "assessment.studio.publish.refused.draw_out_of_law",
    "assessment.studio.publish.refused.aveli_part_missing",
    "assessment.studio.version.retired_by_lesson",
    "assessment.studio.signature.title",
    "assessment.studio.signature.label",
    "assessment.studio.signature.save",
    "assessment.studio.title.title",
    "assessment.studio.title.prefix",
    "assessment.studio.title.body",
    "assessment.studio.title.submit",
    "assessment.studio.title.pending",
    "assessment.studio.title.approved",
    "assessment.studio.qa.checkbox",
    "assessment.studio.results.subtests",
    "assessment.studio.results.credentials",
    "assessment.studio.results.holders",
    "assessment.studio.placement.title",
    "assessment.studio.placement.lesson.label",
    "assessment.studio.placement.lesson.option",
    "assessment.studio.placement.lesson.empty",
    "assessment.studio.placement.scope.lesson",
    "assessment.studio.placement.scope.course",
    "assessment.studio.placement.scope.family",
    "assessment.studio.placement.title.label",
    "assessment.studio.placement.draw.label",
    "assessment.studio.placement.draw.value",
    "assessment.studio.placement.create",
    "assessment.studio.placement.save",
    "assessment.studio.placement.saved",
    "assessment.studio.placement.row",
    "assessment.studio.question.add",
    "assessment.studio.question.edit.title",
    "assessment.studio.question.prompt.label",
    "assessment.studio.question.boolean.help",
    "assessment.studio.question.single.help",
    "assessment.studio.question.multi.help",
    "assessment.studio.checklist.answer_key",
    "assessment.studio.question.invalid_key",
    "assessment.studio.question.invalid_options",
    "assessment.studio.question.invalid_source",
    "assessment.studio.question.missing_explanation",
    "assessment.studio.question.missing_prompt",
    "assessment.studio.question.kind.label",
    "assessment.studio.question.kind.single",
    "assessment.studio.question.kind.multi",
    "assessment.studio.question.kind.boolean",
    "assessment.studio.question.option.label",
    "assessment.studio.question.correct.label",
    "assessment.studio.question.correct.option",
    "assessment.studio.question.explanation.label",
    "assessment.studio.question.source.lesson.label",
    "assessment.studio.question.source.block.label",
    "assessment.studio.question.source.block.legacy_label",
    "assessment.studio.question.source.block.help",
    "assessment.studio.question.source.block.empty",
    "assessment.studio.question.source.block.option.paragraph",
    "assessment.studio.question.source.block.option.heading",
    "assessment.studio.question.source.block.option.bullet_list",
    "assessment.studio.question.source.block.option.ordered_list",
    "assessment.studio.question.source.block.option.media",
    "assessment.studio.question.source.block.option.image",
    "assessment.studio.question.source.block.option.audio",
    "assessment.studio.question.source.block.option.video",
    "assessment.studio.question.source.block.option.document",
    "assessment.studio.question.source.block.option.cta",
    "assessment.studio.question.save",
    "assessment.studio.question.cancel",
    "assessment.studio.question.saved",
    "assessment.studio.question.save_retry",
    "assessment.studio.question.save_check_failed",
    "assessment.studio.question.draft_changed",
    "assessment.studio.question.creation_conflict",
    "assessment.studio.question.save_unavailable",
    "assessment.studio.title.label",
    "assessment.studio.title.preview",
    "assessment.studio.title.saved",
    "assessment.studio.definition.required",
    "assessment.studio.publish.body.subtest",
    "assessment.studio.publish.body.diploma",
    "assessment.studio.publish.refused.no_draft",
    "assessment.studio.publish.refused.empty_lesson_set",
    "assessment.studio.publish.refused.title_not_approved",
    "assessment.studio.publish.refused.signature_missing",
    "assessment.studio.publish.refused.definition_missing",
    "assessment.studio.publish.refused.assessment_not_bound",
    "assessment.studio.publish.refused.conduct_unavailable",
    "assessment.studio.publish.refused.examiner_missing",
    "assessment.studio.generate.running",
    "assessment.studio.generate.completed",
    "assessment.studio.generate.failed",
    "assessment.studio.generate.unavailable",
    "assessment.studio.loading",
    "assessment.studio.load_failed",
    "assessment.studio.save_failed",
    "assessment.studio.retry",
    "assessment.studio.refresh",
    "assessment.studio.diploma.home_hint",
    "assessment.studio.step.create_and_generate",
    "assessment.studio.step.create_confirm",
    "assessment.studio.step.create_confirm.no_diploma",
    "assessment.studio.step.diploma_first",
    "assessment.studio.step.diploma_share",
    "assessment.studio.diploma.create_confirm",
    "assessment.studio.diploma.ineligible",
    "assessment.studio.placement.refused.course_not_diploma_step",
    "assessment.studio.placement.delete",
    "assessment.studio.placement.delete_confirm",
    "assessment.studio.placement.deleted",
    "assessment.studio.placement.refused.assessment_published",
    "assessment.studio.placement.refused.assessment_has_attempts",
    "assessment.studio.placement.refused.placement_invalid",
    "assessment.studio.placement.refused.draw_locked.published",
    "assessment.studio.placement.refused.draw_locked.operator_approved",
    "assessment.studio.generate.completed_none",
    "assessment.studio.generate.aborted",
    "assessment.studio.generate.skipped",
    "assessment.studio.generate.progress",
    "assessment.studio.generate.refused.family_assessment_missing",
    "assessment.studio.generate.refused.nothing_to_fill",
    "assessment.studio.generate.refused.no_draft",
    "assessment.studio.generate.refused.no_source_text",
    "assessment.studio.generate.refused.generation_in_progress",
    "assessment.studio.publish.refused.subtest_missing",
    "assessment.studio.publish.refused.family_share_incomplete",
    "assessment.studio.publish.refused.family_share_invalid_source",
    "assessment.studio.version.new",
    "assessment.studio.version.new_confirm",
    "assessment.studio.version.created",
    "assessment.studio.version.refused.no_published_version",
    "assessment.studio.version.refused.draft_exists",
    "assessment.studio.version.operator_approved",
    "assessment.studio.version.operator_approval_lost.questions_changed",
    "assessment.studio.version.operator_approval_lost.lessons_changed",
    "assessment.studio.version.operator_approval_lost.settings_changed",
    "assessment.studio.review.reject_confirm",
    "assessment.studio.review.approved",
    "assessment.studio.signature.refused.signature_locked",
)

ASSESSMENT_OPERATOR_TEXT_IDS: Final[tuple[str, ...]] = (
    "assessment.operator.approve.title",
    "assessment.operator.approve.body",
    "assessment.operator.approve.cta",
    "assessment.operator.page.title",
    "assessment.operator.list.title",
    "assessment.operator.list.empty",
    "assessment.operator.list.family.label",
    "assessment.operator.list.teacher.label",
    "assessment.operator.list.version.label",
    "assessment.operator.list.status.label",
    "assessment.operator.list.row",
    "assessment.operator.list.open",
    "assessment.operator.version.draft",
    "assessment.operator.version.approved",
    "assessment.operator.version.published",
    "assessment.operator.version.retired",
    "assessment.operator.review.title",
    "assessment.operator.review.teacher",
    "assessment.operator.review.signature",
    "assessment.operator.review.bank",
    "assessment.operator.review.minimum",
    "assessment.operator.review.questions",
    "assessment.operator.review.explanation",
    "assessment.operator.review.source",
    "assessment.operator.review.qa_confirmed",
    "assessment.operator.review.qa_missing",
    "assessment.operator.approve.done",
    "assessment.operator.title.heading",
    "assessment.operator.title.proposed",
    "assessment.operator.title.missing",
    "assessment.operator.title.body",
    "assessment.operator.title.approve",
    "assessment.operator.title.approved",
    "assessment.operator.refused.title_changed",
    "assessment.operator.refused.review_changed",
    "assessment.operator.refused.second_reading_missing",
    "assessment.operator.refused.assessment_not_found",
    "assessment.operator.refused.version_not_found",
    "assessment.operator.refused.definition_missing",
    "assessment.operator.refused.not_a_diploma_test",
    "assessment.operator.refused.access_denied",
    "assessment.operator.refused.version_retired",
    "assessment.operator.refused.version_published",
    "assessment.operator.bank.title",
    "assessment.operator.bank.body",
    "assessment.operator.bank.status",
    "assessment.operator.bank.empty",
    "assessment.operator.bank.add",
    "assessment.operator.bank.question.label",
    "assessment.operator.bank.single.help",
    "assessment.operator.bank.multi.help",
    "assessment.operator.bank.invalid_key",
    "assessment.operator.bank.invalid_options",
    "assessment.operator.bank.kind.label",
    "assessment.operator.bank.kind.single",
    "assessment.operator.bank.kind.multi",
    "assessment.operator.bank.option.label",
    "assessment.operator.bank.correct.label",
    "assessment.operator.bank.correct.option",
    "assessment.operator.bank.explanation.label",
    "assessment.operator.bank.save",
    "assessment.operator.bank.saved",
    "assessment.operator.bank.publish.title",
    "assessment.operator.bank.publish.body",
    "assessment.operator.bank.publish.cta",
    "assessment.operator.bank.published",
    "assessment.operator.bank.refused.empty",
    "assessment.operator.bank.refused.invalid_question",
    "assessment.operator.loading",
    "assessment.operator.load_failed",
    "assessment.operator.command_failed",
    "assessment.operator.retry",
    "assessment.operator.refresh",
    "assessment.operator.back",
    "assessment.operator.cancel",
)

ASSESSMENT_LEARNER_TEXT_IDS: Final[tuple[str, ...]] = (
    "assessment.learner.attempt.open.title",
    "assessment.learner.attempt.identity",
    "assessment.learner.attempt.resume.body",
    "assessment.learner.attempt.resume",
    "assessment.learner.attempt.open",
    "assessment.learner.attempt.unsaved_answers",
    "assessment.learner.attempt.leave",
    "assessment.learner.attempt.leave_hint",
    "assessment.learner.attempt.leave_confirm.title",
    "assessment.learner.attempt.leave_confirm.body",
    "assessment.learner.attempt.leave_confirm.stay",
    "assessment.learner.attempt.cancel",
    "assessment.learner.attempt.cancel.title",
    "assessment.learner.attempt.cancel.body",
    "assessment.learner.attempt.cancel.confirm",
    "assessment.learner.attempt.cancel.keep",
    "assessment.learner.attempt.cancelling",
    "assessment.learner.attempt.cancel_failed",
    "assessment.learner.attempt.aborted.title",
    "assessment.learner.attempt.aborted.body",
    "assessment.learner.attempt.next_start",
    "assessment.learner.attempt.closed_legacy.title",
    "assessment.learner.attempt.closed_legacy.body",
    "assessment.learner.attempt.legacy.retained",
    "assessment.learner.attempt.legacy.no_open",
    "assessment.learner.attempt.closed_retired.title",
    "assessment.learner.attempt.closed_retired.body",
    "assessment.learner.attempt.next.available",
    "assessment.learner.attempt.next.unavailable",
    "assessment.learner.attempt.next.blocked",
    "assessment.learner.attempt.next.start",
    "assessment.learner.refused.attempt_closed",
    "assessment.learner.refused.command_conflict",
    "assessment.learner.refused.client_refresh_required",
    "assessment.learner.subtest.row.title",
    "assessment.learner.subtest.row.locked",
    "assessment.learner.subtest.row.ready",
    "assessment.learner.subtest.row.passed",
    "assessment.learner.subtest.row.retired",
    "assessment.learner.subtest.intro.title",
    "assessment.learner.subtest.intro.body",
    "assessment.learner.subtest.intro.cta",
    "assessment.learner.question.boolean.true",
    "assessment.learner.question.boolean.false",
    "assessment.learner.question.single.help",
    "assessment.learner.question.multi.help",
    "assessment.learner.question.progress",
    "assessment.learner.question.next",
    "assessment.learner.subtest.result.passed.title",
    "assessment.learner.subtest.result.passed.body",
    "assessment.learner.subtest.result.failed.title",
    "assessment.learner.subtest.result.failed.body",
    "assessment.learner.subtest.result.wrong_item",
    "assessment.learner.subtest.result.wrong_item_without_source",
    "assessment.learner.subtest.result.retry",
    "assessment.learner.result.back",
    "assessment.learner.gate.row.title",
    "assessment.learner.gate.row.locked",
    "assessment.learner.gate.row.ready",
    "assessment.learner.gate.row.passed",
    "assessment.learner.gate.row.credential",
    "assessment.learner.gate.row.credential_revoked",
    "assessment.learner.gate.saknas.lessons_and_subtests",
    "assessment.learner.gate.saknas.lessons",
    "assessment.learner.gate.saknas.subtests",
    "assessment.learner.gate.checklist.title",
    "assessment.learner.gate.checklist.course_done",
    "assessment.learner.gate.item.not_completed",
    "assessment.learner.gate.item.locked",
    "assessment.learner.gate.item.cannot_complete",
    "assessment.learner.gate.item.must_republish",
    "assessment.learner.gate.item.open",
    "assessment.learner.gate.item.do",
    "assessment.learner.gate.checklist.cta",
    "assessment.learner.diploma.intro.title",
    "assessment.learner.diploma.intro.body",
    "assessment.learner.diploma.intro.examiner",
    "assessment.learner.diploma.conduct.title",
    "assessment.learner.diploma.conduct.accept",
    "assessment.learner.diploma.intro.cta",
    "assessment.learner.diploma.result.failed.title",
    "assessment.learner.diploma.result.failed.body",
    "assessment.learner.diploma.result.failed.requirement",
    "assessment.learner.diploma.cooldown",
    "assessment.learner.refused.gate_closed",
    "assessment.learner.refused.cooldown_active",
    "assessment.learner.refused.conduct_not_accepted",
    "assessment.learner.refused.version_retired",
    "assessment.learner.gate.row.title_pending",
    "assessment.learner.loading",
    "assessment.learner.load_failed",
    "assessment.learner.starting",
    "assessment.learner.start_failed",
    "assessment.learner.submitting",
    "assessment.learner.submit_failed",
    "assessment.learner.result.loading",
    "assessment.learner.result.load_failed",
    "assessment.learner.retry",
    "assessment.learner.refresh",
    "assessment.learner.result.reload",
    "assessment.learner.submit",
    "assessment.learner.refused.assessment_not_found",
    "assessment.learner.refused.access_denied",
    "assessment.learner.refused.assessment_retired",
    "assessment.learner.refused.surface_not_lit",
    "assessment.learner.refused.already_submitted",
    "assessment.learner.refused.attempt_not_submitted",
    "assessment.learner.refused.answers_invalid",
    "assessment.learner.refused.assessment_integrity_invalid",
    "assessment.learner.refused.conduct_text_version_unknown",
    "assessment.learner.administration.title",
    "assessment.learner.administration.body",
    "assessment.learner.administration.definition_missing",
    "assessment.learner.administration.title_not_approved",
    "assessment.learner.administration.signature_missing",
    "assessment.learner.administration.quality_assurance_missing",
    "assessment.learner.administration.assessment_not_bound",
    "assessment.learner.administration.version_not_approved",
    "assessment.learner.administration.version_retired",
    "assessment.learner.administration.definition_inactive",
    "assessment.learner.administration.conduct_unavailable",
    "assessment.learner.administration.aveli_part_missing",
    "assessment.learner.administration.bank_too_small",
    "assessment.learner.administration.changed_on_submit",
    "assessment.learner.subtest.row.title.course",
    "assessment.learner.subtest.row.locked.course",
    "assessment.learner.subtest.intro.title.course",
    "assessment.learner.subtest.purpose",
    "assessment.learner.gate.pointer.row",
    "assessment.learner.gate.pointer.step_end",
    "assessment.learner.gate.pointer.last_step_end",
)

CREDENTIAL_CONDUCT_TEXT_IDS: Final[tuple[str, ...]] = (
    "credential.conduct.title",
    "credential.conduct.body",
)

PROFILE_WINDOW_TEXT_IDS: Final[tuple[str, ...]] = (
    "profile_window.loading",
    "profile_window.load_failed",
    "profile_window.retry",
    "profile_window.badges.title",
    "profile_window.teacher.title",
    "profile_window.close",
    "profile_window.self_hint",
    "profile_window.notice.title",
    "profile_window.notice.body",
    "profile_window.notice.active.title",
    "profile_window.notice.active.body",
    "profile_window.notice.profile",
    "profile_window.notice.email.subject",
    "profile_window.notice.email.greeting",
    "profile_window.notice.email.signature",
    "profile_window.unavailable",
)

CREDENTIAL_VERIFY_TEXT_IDS: Final[tuple[str, ...]] = (
    "credential.verify.title",
    "credential.verify.valid",
    "credential.verify.revoked",
    "credential.verify.not_found",
    "credential.verify.family",
    "credential.verify.issued",
    "credential.verify.holder",
    "credential.verify.status_valid",
    "credential.verify.loading",
    "credential.verify.load_failed",
    "credential.verify.retry",
    "credential.verify.unavailable",
)

CREDENTIAL_TEXT_IDS: Final[tuple[str, ...]] = (
    "credential.issued.title",
    "credential.issued.number",
    "credential.issued.issued_by",
    "credential.issued.examiner",
    "credential.issued.profile_hint",
    "credential.issued.cta",
    "credential.badges.section.title",
    "credential.badges.course_badge",
    "credential.badges.diploma_badge",
    "credential.badges.optin.title",
    "credential.badges.optin.body",
    "credential.badges.optin.accept",
    "credential.badges.optin.decline",
    "credential.badges.toggle",
    "credential.badges.loading",
    "credential.badges.load_failed",
    "credential.badges.retry",
    "credential.badges.visibility.save_failed",
    "credential.badges.visibility.refresh",
    "credential.badges.visibility.consent_changed",
    "credential.issued.profile_pending",
    "credential.issued.back",
    "credential.revoked.title",
    "credential.revoked.body",
    "credential.revoked.record",
)

_TEXTS_BY_BUNDLE: Final[dict[str, dict[str, str]]] = {
    LIVE_BACKGROUND_BUNDLE_ID: LIVE_BACKGROUND_TEXTS,
    LIVE_BACKGROUND_PREFLIGHT_BUNDLE_ID: LIVE_BACKGROUND_PREFLIGHT_TEXTS,
    LIVE_BACKGROUND_FALLBACK_WARNING_BUNDLE_ID: LIVE_BACKGROUND_FALLBACK_WARNING_TEXTS,
    CREDENTIAL_CONDUCT_BUNDLE_ID: {
        "credential.conduct.title": "Vad du får och inte får säga och göra som diplomerad",
        "credential.conduct.body": (
            "Som diplomerad hos Aveli lovar du aldrig ett resultat. Du utfäster inte att en "
            "session, en behandling eller en kurs botar, lindrar eller ger ett visst utfall "
            "(marknadsföringslagen 10 §, Avelis regler för marknadsföring §5).\n\n"
            "Du utför inget som är förbehållet legitimerad hälso- och sjukvårdspersonal. Du "
            "undersöker, behandlar eller ger råd aldrig i stället för vård "
            "(patientsäkerhetslagen 5 kap. 1 §).\n\n"
            "Ditt diplom är utfärdat av Aveli, med datum och provversion. Så visas det alltid, "
            "och aldrig som en yrkestitel eller en skyddad titel.\n\n"
            "Du svarar själv för hur du använder det du lärt dig i din egen verksamhet."
        ),
    },
    PROFILE_WINDOW_BUNDLE_ID: {
        "profile_window.loading": "Hämtar profilen…",
        "profile_window.load_failed": "Profilen kunde inte hämtas just nu. Försök igen.",
        "profile_window.retry": "Försök igen",
        "profile_window.badges.title": "Märken",
        "profile_window.teacher.title": "Lärare på Aveli",
        "profile_window.close": "Stäng",
        "profile_window.self_hint": "Så här ser andra dig.",
        "profile_window.notice.title": "Din profil blir synlig för andra",
        "profile_window.notice.body": (
            (
                'Vi inför profilfönster i Aveli. När funktionen öppnas kan andra inloggade i Aveli se ditt namn, din '
                'bild och din presentation när de trycker på din bild. Dina märken visas bara om du själv väljer det.'
            )
        ),
        "profile_window.notice.active.title": "Så visas din profil för andra",
        "profile_window.notice.active.body": (
            'Andra inloggade i Aveli kan se ditt namn, din bild och din presentation när de trycker på din bild. Dina '
            'märken visas bara om du själv väljer det.'
        ),
        "profile_window.notice.profile": "Visa min profil",
        "profile_window.notice.email.subject": "Din profil blir synlig för andra i Aveli",
        "profile_window.notice.email.greeting": "Hej!",
        "profile_window.notice.email.signature": "Hälsningar, Aveli",
        "profile_window.unavailable": "Profilen är inte tillgänglig.",
    },
    ASSESSMENT_STUDIO_BUNDLE_ID: {
        "assessment.studio.section.title": "Delprov och slutprov",
        "assessment.studio.workspace.title": "Diplomering",
        "assessment.studio.workspace.family": "Slutprov och diplom",
        "assessment.studio.workspace.credentials": "Praktikkrav, diplomtitel och underskrift",
        "assessment.studio.workspace.empty": "Utbildningen har inga publicerade kurssteg.",
        "assessment.studio.workspace.quiz_missing": "Delprov saknas",
        "assessment.studio.workspace.final_missing": "Slutprov saknas",
        "assessment.studio.workspace.quiz": "Delprov",
        "assessment.studio.workspace.final": "Slutprov",
        "assessment.studio.workspace.draft": "Utkast v{version}",
        "assessment.studio.workspace.published": "Publicerad v{version}",
        "assessment.studio.workspace.retired": "Pensionerat",
        "assessment.studio.workspace.sources": "Frågor med källhänvisning att rätta: {antal}",
        "assessment.studio.workspace.step": "Steg {steg} · {kurs}",
        "assessment.studio.bank.status": "Frågor i banken: {n} · Publicerade prov: {publicerade} av {antal}",
        "assessment.studio.generate.cta": "Skapa frågeförslag från kursmaterialet",
        "assessment.studio.generate.no_text": "Lektioner utan frågeunderlag: {n}. Frågorna till dem skriver du själv.",
        "assessment.studio.review.header": "Frågeförslag · {n} st · väntar på din granskning",
        "assessment.studio.review.approve": "Godkänn",
        "assessment.studio.review.edit": "Ändra",
        "assessment.studio.review.regenerate": "Generera om",
        "assessment.studio.review.reject": "Stryk",
        "assessment.studio.review.source": "Källa: {lektion}, {block}",
        "assessment.studio.checklist.one_answer": "Bara ett svar är rätt",
        "assessment.studio.checklist.follows_text": "Svaret följer av lektionens text",
        "assessment.studio.checklist.no_trick": "Ingen kuggfråga",
        "assessment.studio.checklist.balanced": "Alternativen är lika långa och lika rimliga",
        "assessment.studio.publish.title": "Publicera version {n}",
        "assessment.studio.publish.body": (
            '{delprov} delprov ({per} frågor var, {bank} i '
            'banken) och slutprovet ({antal} frågor, {bank2} i banken). '
            'Den här versionen ändras inte efter publicering; ändringar blir version {nästa}.'
        ),
        "assessment.studio.publish.cta": "Publicera",
        "assessment.studio.publish.refused.bank_too_small": (
            'Banken är för liten: minst {krav} frågor krävs för {urval} serverade.'
        ),
        "assessment.studio.publish.refused.unapproved": "Frågor som saknar ditt godkännande: {n}.",
        "assessment.studio.publish.refused.no_source": "Frågor som saknar källhänvisning: {n}.",
        "assessment.studio.publish.refused.boolean_in_diploma": "Sant/falskt-frågor kan inte serveras i slutprovet.",
        "assessment.studio.publish.refused.empty_lesson": (
            'Lektionen {lektion} saknar innehåll. Ge den innehåll eller ta bort den från kursen.'
        ),
        "assessment.studio.publish.refused.operator_approval": "Slutprovet väntar på Avelis godkännande.",
        "assessment.studio.publish.refused.qa_confirmation": (
            'Bekräfta att kursen innehåller kvalitetsförsäkran innan slutprovet publiceras.'
        ),
        "assessment.studio.publish.refused.draw_out_of_law": (
            'Urvalet följer inte regeln: ett delprov serverar 5 frågor, slutprovet 20–25.'
        ),
        "assessment.studio.publish.refused.aveli_part_missing": (
            'Slutprovet kan inte publiceras förrän Avelis kvalitetsförsäkransdel är publicerad.'
        ),
        "assessment.studio.version.retired_by_lesson": (
            'Lektionen {lektion} är borttagen. Version {n} är stängd; publicera en ny version för att öppna provet '
            'igen.'
        ),
        "assessment.studio.signature.title": "Examinatorns signatur",
        "assessment.studio.signature.label": "Examinatorn hämtas från ditt lärarkonto när du sparar.",
        "assessment.studio.signature.save": "Spara",
        "assessment.studio.title.title": "Diplomets titel",
        "assessment.studio.title.prefix": "Diplomerad",
        "assessment.studio.title.body": (
            'Titeln är ett löfte utåt. Den godkänns av Aveli innan slutprovet kan publiceras.'
        ),
        "assessment.studio.title.submit": "Skicka för godkännande",
        "assessment.studio.title.pending": "Väntar på godkännande",
        "assessment.studio.title.approved": "Godkänd",
        "assessment.studio.qa.checkbox": (
            'Kursen innehåller kvalitetsförsäkran: vad den diplomerade får och inte får säga och göra'
        ),
        "assessment.studio.results.subtests": "Godkända delprov",
        "assessment.studio.results.credentials": "Utfärdade diplom",
        "assessment.studio.results.holders": "Diplomerade elever",
        "assessment.studio.placement.title": "Placera provet",
        "assessment.studio.placement.lesson.label": "Efter lektion",
        "assessment.studio.placement.lesson.option": "Lektion {n}: {lektion}",
        "assessment.studio.placement.lesson.empty": "Det finns ingen lektion att placera ett nytt delprov efter.",
        "assessment.studio.placement.scope.lesson": "Delprov efter lektion",
        "assessment.studio.placement.scope.course": "Delprov efter kursen",
        "assessment.studio.placement.scope.family": "Slutprov efter utbildningen",
        "assessment.studio.placement.title.label": "Provets namn",
        "assessment.studio.placement.draw.label": "Antal frågor i provet",
        "assessment.studio.placement.draw.value": "{antal} frågor",
        "assessment.studio.placement.create": "Skapa provplacering",
        "assessment.studio.placement.save": "Spara provplacering",
        "assessment.studio.placement.saved": "Provplaceringen är sparad.",
        "assessment.studio.placement.row": "{titel} · efter lektion {lektion}",
        "assessment.studio.question.add": "Lägg till fråga",
        "assessment.studio.question.edit.title": "Ändra fråga",
        "assessment.studio.question.prompt.label": "Fråga",
        "assessment.studio.question.boolean.help": (
            'Sant/falskt har två alternativ och ett rätt svar. Frågetypen får bara användas i delprov.'
        ),
        "assessment.studio.question.single.help": "Ange minst fyra alternativ och markera ett rätt svar.",
        "assessment.studio.question.multi.help": "Ange minst fyra alternativ och markera alla rätta svar.",
        "assessment.studio.checklist.answer_key": "Facit stämmer med frågan och frågetypen",
        "assessment.studio.question.invalid_key": "Facit saknas eller stämmer inte med frågetypen och alternativen.",
        "assessment.studio.question.invalid_options": "Svarsalternativen följer inte reglerna för frågetypen.",
        "assessment.studio.question.invalid_source": "Välj en källlektion och ett avsnitt som frågans svar bygger på.",
        "assessment.studio.question.missing_explanation": (
            'Skriv en förklaring som hjälper eleven att förstå vad som behöver läsas om.'
        ),
        "assessment.studio.question.missing_prompt": "Skriv en fråga.",
        "assessment.studio.question.kind.label": "Frågetyp",
        "assessment.studio.question.kind.single": "Ett rätt svar",
        "assessment.studio.question.kind.multi": "Flera rätta svar",
        "assessment.studio.question.kind.boolean": "Sant eller falskt",
        "assessment.studio.question.option.label": "Svarsalternativ",
        "assessment.studio.question.correct.label": "Rätt svar",
        "assessment.studio.question.correct.option": "Markera som rätt svar",
        "assessment.studio.question.explanation.label": "Förklaring",
        "assessment.studio.question.source.lesson.label": "Källlektion",
        "assessment.studio.question.source.block.label": "Avsnitt i lektionen",
        "assessment.studio.question.source.block.legacy_label": "Källblock",
        "assessment.studio.question.source.block.help": "Välj avsnittet som frågans svar bygger på.",
        "assessment.studio.question.source.block.empty": "Lektionen saknar avsnitt att välja. Välj en annan lektion.",
        "assessment.studio.question.source.block.option.paragraph": "Textavsnitt {n}",
        "assessment.studio.question.source.block.option.heading": "Rubrik · avsnitt {n}",
        "assessment.studio.question.source.block.option.bullet_list": "Punktlista · avsnitt {n}",
        "assessment.studio.question.source.block.option.ordered_list": "Numrerad lista · avsnitt {n}",
        "assessment.studio.question.source.block.option.media": "Media · avsnitt {n}",
        "assessment.studio.question.source.block.option.image": "Bild · avsnitt {n}",
        "assessment.studio.question.source.block.option.audio": "Ljud · avsnitt {n}",
        "assessment.studio.question.source.block.option.video": "Video · avsnitt {n}",
        "assessment.studio.question.source.block.option.document": "Dokument · avsnitt {n}",
        "assessment.studio.question.source.block.option.cta": "Länk · avsnitt {n}",
        "assessment.studio.question.save": "Spara frågan",
        "assessment.studio.question.cancel": "Avbryt",
        "assessment.studio.question.saved": "Frågan är sparad.",
        "assessment.studio.question.save_retry": (
            "Frågan kunde inte sparas. Din text finns kvar. Försök spara igen."
        ),
        "assessment.studio.question.save_check_failed": (
            "Vi kunde inte kontrollera om frågan sparades. Din text finns kvar. Försök spara igen."
        ),
        "assessment.studio.question.draft_changed": (
            "Utkastet har ändrats och frågan kan inte sparas här. Din text finns kvar så att du kan kopiera den."
        ),
        "assessment.studio.question.creation_conflict": (
            "Frågan har redan sparats med ett annat innehåll. Din text finns kvar. Försök spara igen."
        ),
        "assessment.studio.question.save_unavailable": (
            "Frågan kunde inte sparas just nu. Din text finns kvar. Försök spara igen."
        ),
        "assessment.studio.title.label": "Föreslagen diplomtitel",
        "assessment.studio.title.preview": "Diplomerad {titel}",
        "assessment.studio.title.saved": "Titelförslaget är sparat och väntar på Avelis godkännande.",
        "assessment.studio.definition.required": "Fyll i diplomtiteln och examinatorns namn.",
        "assessment.studio.publish.body.subtest": (
            'Delprovet innehåller {antal} frågor per försök. Frågor i banken: {bank}. Den här versionen ändras inte '
            'efter publicering; ändringar blir version {nästa}.'
        ),
        "assessment.studio.publish.body.diploma": (
            'Slutprovet innehåller {antal} frågor per försök, inklusive Avelis kvalitetsförsäkran. Frågor i lärarens '
            'bank: {bank}. Den här versionen ändras inte efter publicering; ändringar blir version {nästa}.'
        ),
        "assessment.studio.publish.refused.no_draft": "Det finns inget utkast att publicera.",
        "assessment.studio.publish.refused.empty_lesson_set": "Provet saknar lektioner att bygga på.",
        "assessment.studio.publish.refused.title_not_approved": "Diplomtiteln väntar på Avelis godkännande.",
        "assessment.studio.publish.refused.signature_missing": "Spara examinatorns namn innan slutprovet publiceras.",
        "assessment.studio.publish.refused.definition_missing": (
            'Spara diplomets titel, examinatorns namn och kvalitetsförsäkran innan publicering.'
        ),
        "assessment.studio.publish.refused.assessment_not_bound": (
            'Koppla slutprovet till diplomets uppgifter innan publicering.'
        ),
        "assessment.studio.publish.refused.conduct_unavailable": (
            'Avelis regelverkstext behöver vara klar innan slutprovet publiceras.'
        ),
        "assessment.studio.publish.refused.examiner_missing": (
            'Utbildningen behöver en examinator innan slutprovet publiceras.'
        ),
        "assessment.studio.generate.running": "Frågeförslagen skapas.",
        # Count the unapproved drafts remaining in this run.
        "assessment.studio.generate.completed": "{n} nya frågeförslag från {kurs} väntar på din granskning.",
        "assessment.studio.generate.failed": "Frågeförslagen kunde inte skapas. Försök igen.",
        "assessment.studio.generate.unavailable": "Det går inte att skapa frågeförslag just nu. Försök igen senare.",
        "assessment.studio.loading": "Hämtar prov och frågebanker…",
        "assessment.studio.load_failed": "Prov och frågebanker kunde inte hämtas. Försök igen.",
        "assessment.studio.save_failed": (
            'Ändringen kunde inte bekräftas. Hämta det senaste läget innan du försöker igen.'
        ),
        "assessment.studio.retry": "Försök igen",
        "assessment.studio.refresh": "Hämta senaste läget",
        "assessment.studio.diploma.home_hint": (
            'Slutprovet, signaturen och titeln finns under Slutprov och diplom.'
        ),
        "assessment.studio.step.create_and_generate": "Skapa delprov och frågeförslag",
        "assessment.studio.step.create_confirm": (
            'Delprovet läggs efter kursen: 5 frågor per försök ur '
            'en bank på minst 25. Placeringen går inte att flytta. '
            'Frågeförslag skapas för delprovet och fyller stegets underskott i slutprovet: {saknas} frågor.'
        ),
        "assessment.studio.step.create_confirm.no_diploma": (
            'Delprovet läggs efter kursen: 5 frågor per försök ur '
            'en bank på minst 25. Placeringen går inte att flytta. '
            'Frågeförslag skapas för delprovet.'
        ),
        "assessment.studio.step.diploma_first": (
            'Börja med att välja antal frågor och skapa utbildningens slutprov som utkast här nedanför. '
            'Sedan kan du skapa delprovet och frågeförslag för det här kurssteget. Inget prov publiceras.'
        ),
        "assessment.studio.step.diploma_share": (
            'Stegets andel av slutprovet: {godkanda} av minst '
            '{kvot} frågor godkända · {befintliga} frågor i banken · '
            '{saknas} frågor saknas.'
        ),
        "assessment.studio.diploma.create_confirm": (
            'Slutprovet skapas för hela utbildningen: {antal} frågor per försök ur en bank på minst {bank}. Antalet '
            'låses när Aveli har godkänt versionen.'
        ),
        "assessment.studio.diploma.ineligible": (
            'Utbildningen behöver minst två publika premiumkurser för att få ett slutprov.'
        ),
        "assessment.studio.placement.refused.course_not_diploma_step": (
            'Delprov kan bara skapas i en publik premiumkurs.'
        ),
        "assessment.studio.placement.delete": "Ta bort",
        "assessment.studio.placement.delete_confirm": (
            'Provet och dess {n} frågeförslag tas bort. Det går inte att ångra.'
        ),
        "assessment.studio.placement.deleted": "Provet är borttaget.",
        "assessment.studio.placement.refused.assessment_published": (
            'Ett prov med en publicerad version kan inte tas bort.'
        ),
        "assessment.studio.placement.refused.assessment_has_attempts": "Provet har försök och kan inte tas bort.",
        "assessment.studio.placement.refused.placement_invalid": "Lektionen hör inte till kursen.",
        "assessment.studio.placement.refused.draw_locked.published": (
            'Antalet frågor kan inte ändras efter att provet har publicerats.'
        ),
        "assessment.studio.placement.refused.draw_locked.operator_approved": (
            'Antalet frågor är låst sedan Aveli godkände versionen.'
        ),
        "assessment.studio.generate.completed_none": "Inga frågeförslag skapades.",
        "assessment.studio.generate.aborted": (
            'Genereringen avbröts efter {n} förslag från {kurs}. De väntar på din granskning. Tryck igen för att fylla '
            'resten.'
        ),
        "assessment.studio.generate.skipped": (
            'Lektioner som inte gav några förslag: {n}. Frågorna till dem skriver du själv.'
        ),
        "assessment.studio.generate.progress": "Lektioner klara: {klara} av {alla} · Förslag hittills: {n}",
        "assessment.studio.generate.refused.family_assessment_missing": (
            'Skapa slutprovet under Slutprov och diplom först.'
        ),
        "assessment.studio.generate.refused.no_draft": (
            'Skapa ett provutkast först. Om provet redan är publicerat behöver du skapa en ny version.'
        ),
        "assessment.studio.generate.refused.no_source_text": (
            'Kurssteget saknar tillräcklig lektionstext för frågeförslag. Lägg till text i lektionerna '
            'eller skriv frågorna själv i provutkastet.'
        ),
        "assessment.studio.generate.refused.nothing_to_fill": (
            'Frågebankerna uppfyller sina minimiantal. Det finns inget att fylla på. Generera om en fråga om du vill '
            'ersätta den.'
        ),
        "assessment.studio.generate.refused.generation_in_progress": (
            'En generering pågår redan i {kurs}. Vänta tills den är klar.'
        ),
        "assessment.studio.publish.refused.subtest_missing": (
            'Slutprovet kan inte publiceras förrän varje steg har ett publicerat delprov. Steg utan: {kurser}.'
        ),
        "assessment.studio.publish.refused.family_share_incomplete": (
            'Steg {steg}: {godkanda} av minst {krav} godkända frågor täcks. Lägg till och godkänn egna frågor '
            'eller generera fler från steget.'
        ),
        "assessment.studio.publish.refused.family_share_invalid_source": (
            'Fråga {position} saknar en giltig källlektion i den här versionens utbildning. Välj en källa i rätt steg '
            'eller stryk frågan.'
        ),
        "assessment.studio.version.new": "Skapa ny version",
        "assessment.studio.version.new_confirm": (
            'Den publicerade banken kopieras till version {n}. Du godkänner frågorna på nytt. Aveli godkänner '
            'slutprovets version innan den publiceras.'
        ),
        "assessment.studio.version.created": "Version {n} är skapad som utkast.",
        "assessment.studio.version.refused.no_published_version": "Det finns ingen publicerad version att utgå från.",
        "assessment.studio.version.refused.draft_exists": (
            'Det finns redan ett utkast. Publicera eller ta bort det innan en ny version skapas.'
        ),
        "assessment.studio.version.operator_approved": "Godkänt av Aveli",
        "assessment.studio.version.operator_approval_lost.questions_changed": (
            'Avelis godkännande gäller inte längre, eftersom frågorna ändrades.'
        ),
        "assessment.studio.version.operator_approval_lost.lessons_changed": (
            'Avelis godkännande gäller inte längre, eftersom lektionerna i utbildningen ändrades.'
        ),
        "assessment.studio.version.operator_approval_lost.settings_changed": (
            'Avelis godkännande gäller inte längre, eftersom provets inställningar ändrades.'
        ),
        "assessment.studio.review.reject_confirm": "Frågan stryks ur banken. Det går inte att ångra.",
        "assessment.studio.review.approved": "Godkänd",
        "assessment.studio.signature.refused.signature_locked": (
            'Signaturen kan inte ändras efter att ett diplom har utfärdats.'
        ),
    },
    ASSESSMENT_OPERATOR_BUNDLE_ID: {
        "assessment.operator.approve.title": "Godkänn slutprovets version {n}",
        "assessment.operator.approve.body": "Läs minst en femtedel av frågorna innan du godkänner.",
        "assessment.operator.approve.cta": "Godkänn versionen",
        "assessment.operator.page.title": "Slutprov och kvalitetsförsäkran",
        "assessment.operator.list.title": "Slutprov att granska",
        "assessment.operator.list.empty": "Det finns inga slutprov att granska just nu.",
        "assessment.operator.list.family.label": "Utbildning",
        "assessment.operator.list.teacher.label": "Lärare",
        "assessment.operator.list.version.label": "Provversion",
        "assessment.operator.list.status.label": "Status",
        "assessment.operator.list.row": "{familj} · version {version}",
        "assessment.operator.list.open": "Granska slutprovet",
        "assessment.operator.version.draft": "Utkast",
        "assessment.operator.version.approved": "Godkänd av Aveli",
        "assessment.operator.version.published": "Publicerad",
        "assessment.operator.version.retired": "Stängd version",
        "assessment.operator.review.title": "Granska {familj} · version {version}",
        "assessment.operator.review.teacher": "Lärare: {namn}",
        "assessment.operator.review.signature": "Examinatorns signatur: {namn}",
        "assessment.operator.review.bank": "Frågor i lärarens bank: {bank} · Frågor per slutprov: {urval}",
        "assessment.operator.review.minimum": "Läs minst {antal} av {total} frågor före godkännandet.",
        "assessment.operator.review.questions": "Frågor och källunderlag",
        "assessment.operator.review.explanation": "Förklaring",
        "assessment.operator.review.source": "Källa: {lektion}, {block}",
        "assessment.operator.review.qa_confirmed": (
            'Läraren har bekräftat att utbildningen innehåller kvalitetsförsäkran.'
        ),
        "assessment.operator.review.qa_missing": "Lärarens bekräftelse av kvalitetsförsäkran saknas.",
        "assessment.operator.approve.done": "Version {n} är godkänd av Aveli.",
        "assessment.operator.title.heading": "Godkänn diplomtiteln",
        "assessment.operator.title.proposed": "Föreslagen titel: Diplomerad {titel}",
        "assessment.operator.title.missing": "Läraren har inte lämnat något titelförslag.",
        "assessment.operator.title.body": (
            'Godkänn den föreslagna titeln. Om förslaget ändras behöver titeln godkännas igen.'
        ),
        "assessment.operator.title.approve": "Godkänn titeln",
        "assessment.operator.title.approved": "Titeln är godkänd av Aveli.",
        "assessment.operator.refused.title_changed": (
            'Titelförslaget har ändrats. Läs det nya förslaget innan du godkänner.'
        ),
        "assessment.operator.refused.review_changed": (
            'Granskningsunderlaget har ändrats. Hämta den aktuella versionen och granska den innan du godkänner.'
        ),
        "assessment.operator.refused.second_reading_missing": (
            'Granska minst en femtedel av frågorna och bekräfta granskningen innan du godkänner versionen.'
        ),
        "assessment.operator.refused.assessment_not_found": "Provet kunde inte hittas.",
        "assessment.operator.refused.version_not_found": "Provversionen kunde inte hittas.",
        "assessment.operator.refused.definition_missing": (
            'Diplomets uppgifter saknas. Läraren behöver spara dem innan titeln kan godkännas.'
        ),
        "assessment.operator.refused.not_a_diploma_test": "Den här granskningen gäller bara slutprov.",
        "assessment.operator.refused.access_denied": "Du har inte behörighet att granska eller godkänna slutprov.",
        "assessment.operator.refused.version_retired": "Den här versionen är stängd och kan inte godkännas.",
        "assessment.operator.refused.version_published": "Den här versionen är redan publicerad och kan inte ändras.",
        "assessment.operator.bank.title": "Avelis kvalitetsförsäkransfrågor",
        "assessment.operator.bank.body": "Frågorna skrivs och granskas av Aveli. De ingår i slutproven.",
        "assessment.operator.bank.status": "Utkastversion {version} · Frågor: {antal}",
        "assessment.operator.bank.empty": "Utkastet innehåller inga frågor.",
        "assessment.operator.bank.add": "Lägg till fråga",
        "assessment.operator.bank.question.label": "Fråga",
        "assessment.operator.bank.single.help": "Ange minst fyra alternativ och markera ett rätt svar.",
        "assessment.operator.bank.multi.help": "Ange minst fyra alternativ och markera alla rätta svar.",
        "assessment.operator.bank.invalid_key": "Facit saknas eller stämmer inte med frågetypen och alternativen.",
        "assessment.operator.bank.invalid_options": "Svarsalternativen följer inte reglerna för frågetypen.",
        "assessment.operator.bank.kind.label": "Frågetyp",
        "assessment.operator.bank.kind.single": "Ett rätt svar",
        "assessment.operator.bank.kind.multi": "Flera rätta svar",
        "assessment.operator.bank.option.label": "Svarsalternativ",
        "assessment.operator.bank.correct.label": "Rätt svar",
        "assessment.operator.bank.correct.option": "Markera som rätt svar",
        "assessment.operator.bank.explanation.label": "Förklaring",
        "assessment.operator.bank.save": "Spara frågorna",
        "assessment.operator.bank.saved": "Frågorna är sparade i utkastet.",
        "assessment.operator.bank.publish.title": "Publicera Avelis bank, version {version}",
        "assessment.operator.bank.publish.body": (
            'Frågor i den här versionen: {antal}. Den publicerade versionen ändras inte; ändringar görs i ett nytt '
            'utkast.'
        ),
        "assessment.operator.bank.publish.cta": "Publicera Avelis bank",
        "assessment.operator.bank.published": "Avelis bank, version {version}, är publicerad.",
        "assessment.operator.bank.refused.empty": "Lägg till frågor innan du publicerar Avelis bank.",
        "assessment.operator.bank.refused.invalid_question": (
            'Frågan kunde inte sparas. Kontrollera frågetext, svarsalternativ och rätt svar.'
        ),
        "assessment.operator.loading": "Hämtar granskningsunderlaget…",
        "assessment.operator.load_failed": "Granskningsunderlaget kunde inte hämtas. Försök igen.",
        "assessment.operator.command_failed": (
            'Ändringen kunde inte bekräftas. Hämta det senaste läget innan du försöker igen.'
        ),
        "assessment.operator.retry": "Försök igen",
        "assessment.operator.refresh": "Hämta senaste läget",
        "assessment.operator.back": "Tillbaka till slutproven",
        "assessment.operator.cancel": "Avbryt",
    },
    ASSESSMENT_LEARNER_BUNDLE_ID: {
        "assessment.learner.attempt.open.title": "Du har ett pågående slutprovsförsök",
        "assessment.learner.attempt.identity": "Provversion {version} · startat {tidpunkt}",
        "assessment.learner.attempt.resume.body": "Fortsätt samma försök med samma frågor i samma ordning.",
        "assessment.learner.attempt.resume": "Fortsätt försöket",
        "assessment.learner.attempt.open": "Visa försöket",
        "assessment.learner.attempt.unsaved_answers": (
            'Svar som inte har lämnats in sparas inte mellan besök. När du öppnar provet igen får du samma frågor och '
            'svarar på dem på nytt.'
        ),
        "assessment.learner.attempt.leave": "Lämna provvyn",
        "assessment.learner.attempt.leave_hint": (
            'Försöket är kvar tills du lämnar in, väljer att avbryta eller provversionen stängs. Svar som inte har '
            'lämnats in sparas inte när du lämnar vyn.'
        ),
        "assessment.learner.attempt.leave_confirm.title": "Lämna provvyn?",
        "assessment.learner.attempt.leave_confirm.body": (
            'Svar som inte har lämnats in sparas inte när du lämnar vyn. Att lämna vyn avbryter inte försöket.'
        ),
        "assessment.learner.attempt.leave_confirm.stay": "Stanna kvar",
        "assessment.learner.attempt.cancel": "Avbryt försöket",
        "assessment.learner.attempt.cancel.title": "Avbryta slutprovsförsöket?",
        "assessment.learner.attempt.cancel.body": (
            'Försöket avslutas utan rättning. Du behöver sedan vänta {karens_timmar} timmar innan du kan starta ett '
            'nytt slutprovsförsök i utbildningen. Vill du bara göra paus kan du lämna provvyn och fortsätta senare.'
        ),
        "assessment.learner.attempt.cancel.confirm": "Ja, avbryt försöket",
        "assessment.learner.attempt.cancel.keep": "Fortsätt med försöket",
        "assessment.learner.attempt.cancelling": "Avbryter försöket…",
        "assessment.learner.attempt.cancel_failed": (
            'Det gick inte att bekräfta om försöket avbröts. Hämta det senaste läget innan du fortsätter.'
        ),
        "assessment.learner.attempt.aborted.title": "Försöket är avbrutet",
        "assessment.learner.attempt.aborted.body": "Du avbröt försöket {tidpunkt}. Det har inte rättats.",
        "assessment.learner.attempt.next_start": (
            'Du kan tidigast starta ett nytt slutprovsförsök {tidpunkt}. Då behöver de vanliga startvillkoren också vara '
            'uppfyllda.'
        ),
        "assessment.learner.attempt.closed_legacy.title": "Ett tidigare försök har avslutats",
        "assessment.learner.attempt.closed_legacy.body": (
            'Det här försöket avslutades när Aveli gick över till ett pågående slutprovsförsök per person och utbildning. '
            'Det fick inget resultat och gav ingen ny väntetid.'
        ),
        "assessment.learner.attempt.legacy.retained": (
            'Försöket som behölls är på provversion {version} och startades {tidpunkt}.'
        ),
        "assessment.learner.attempt.legacy.no_open": "Du har inget pågående slutprovsförsök kvar i utbildningen.",
        "assessment.learner.attempt.closed_retired.title": "Provversionen är stängd",
        "assessment.learner.attempt.closed_retired.body": (
            'Provversion {version} har stängts och ditt pågående '
            'försök har avslutats utan rättning. Avslutet ger ingen '
            'ny väntetid.'
        ),
        "assessment.learner.attempt.next.available": "En ny provversion är tillgänglig. Du kan starta ett nytt försök.",
        "assessment.learner.attempt.next.unavailable": "Det finns ännu ingen tillgänglig provversion att starta.",
        "assessment.learner.attempt.next.blocked": (
            'Innan du kan starta ett nytt försök behöver du uppfylla de aktuella startvillkoren.'
        ),
        "assessment.learner.attempt.next.start": "Starta ett nytt försök",
        "assessment.learner.refused.attempt_closed": (
            'Försöket är avslutat och kan inte fortsättas eller lämnas in. Hämta det senaste läget.'
        ),
        "assessment.learner.refused.command_conflict": (
            'Den här begäran stämmer inte med det registrerade försöket. Hämta det senaste läget.'
        ),
        "assessment.learner.refused.client_refresh_required": (
            'Provflödet har uppdaterats. Ladda om sidan innan du fortsätter.'
        ),
        "assessment.learner.subtest.row.title": "Delprov {n} · efter lektion {lektion} · {antal} frågor",
        "assessment.learner.subtest.row.locked": "Låst · markera lektion {lektion} som klar först",
        "assessment.learner.subtest.row.ready": "Redo",
        "assessment.learner.subtest.row.passed": "Klart · {rätt} av {antal} rätt · {datum}",
        "assessment.learner.subtest.row.retired": "Stängt · läraren publicerar en ny version",
        "assessment.learner.subtest.intro.title": "Delprov {n} av {total}",
        "assessment.learner.subtest.intro.body": (
            '{antal} frågor. Alla rätt krävs. Du kan göra om delprovet så många gånger du vill, och du får ett nytt '
            'urval frågor varje gång.'
        ),
        "assessment.learner.subtest.intro.cta": "Starta delprovet",
        "assessment.learner.question.boolean.true": "Sant",
        "assessment.learner.question.boolean.false": "Falskt",
        "assessment.learner.question.single.help": "Välj ett alternativ.",
        "assessment.learner.question.multi.help": "Markera alla alternativ som stämmer.",
        "assessment.learner.question.progress": "Fråga {n} av {total}",
        "assessment.learner.question.next": "Nästa",
        "assessment.learner.subtest.result.passed.title": "{rätt} av {antal} rätt.",
        "assessment.learner.subtest.result.passed.body": "Delprovet är klart.",
        "assessment.learner.subtest.result.failed.title": "{rätt} av {antal} rätt.",
        "assessment.learner.subtest.result.failed.body": "Alla rätt krävs. Det här behöver du läsa om:",
        "assessment.learner.subtest.result.wrong_item": "Fråga {n} · {lektion} · block {block}",
        "assessment.learner.subtest.result.wrong_item_without_source": "Fråga {n}",
        "assessment.learner.subtest.result.retry": "Gör om delprovet",
        "assessment.learner.result.back": "Tillbaka till kursen",
        "assessment.learner.gate.row.title": "Slutprov",
        "assessment.learner.gate.row.locked": "Låst · {saknas}",
        "assessment.learner.gate.row.ready": "Redo · {antal} frågor · alla rätt krävs",
        "assessment.learner.gate.row.passed": "Klart · diplom utfärdat {datum}",
        "assessment.learner.gate.row.credential": (
            'Diplomerad {titel}. Diplom utfärdat av Aveli {datum}, provversion {version}. Diplomnummer {nummer}.'
        ),
        "assessment.learner.gate.row.credential_revoked": (
            'Diplomet är återkallat. Ditt tidigare provresultat finns kvar.'
        ),
        "assessment.learner.gate.saknas.lessons_and_subtests": "Lektioner kvar: {lektioner} · Delprov kvar: {delprov}",
        "assessment.learner.gate.saknas.lessons": "Lektioner kvar: {lektioner}",
        "assessment.learner.gate.saknas.subtests": "Delprov kvar: {delprov}",
        "assessment.learner.gate.checklist.title": "Innan slutprovet",
        "assessment.learner.gate.checklist.course_done": "alla lektioner och delprov klara",
        "assessment.learner.gate.item.not_completed": "Inte klar",
        "assessment.learner.gate.item.locked": "Låst",
        "assessment.learner.gate.item.cannot_complete": "Lektionsinnehåll saknas. Kontakta läraren.",
        "assessment.learner.gate.item.must_republish": "Be läraren publicera om provet.",
        "assessment.learner.gate.item.open": "Öppna",
        "assessment.learner.gate.item.do": "Gör",
        "assessment.learner.gate.checklist.cta": "Fortsätt där du var",
        "assessment.learner.diploma.intro.title": "Slutprov",
        # Keep the assessment and diploma checks consistent.
        "assessment.learner.diploma.intro.body": (
            '{lararens} frågor från hela utbildningen och {aveli} '
            'frågor från Aveli om vad du får och inte får säga och '
            'göra som diplomerad. Alla rätt krävs. Varje nytt försök får ett nytt urval frågor. Du kan ha ett pågående '
            'slutprovsförsök i utbildningen åt gången och fortsätta det senare med samma frågor. Efter ett underkänt '
            'försök eller om du själv avbryter behöver du vänta {karens_timmar} timmar innan du kan starta ett nytt.'
        ),
        "assessment.learner.diploma.intro.examiner": "Examinator: {namn}",
        "assessment.learner.diploma.conduct.title": "Innan du börjar",
        "assessment.learner.diploma.conduct.accept": "Jag har läst och godkänner",
        "assessment.learner.diploma.intro.cta": "Starta slutprovet",
        "assessment.learner.diploma.result.failed.title": "{procent} % rätt.",
        "assessment.learner.diploma.result.failed.body": "Alla rätt krävs. Du kan göra om provet {tidpunkt}.",
        "assessment.learner.diploma.result.failed.requirement": "Alla rätt krävs.",
        "assessment.learner.diploma.cooldown": "Nästa försök: {tidpunkt}",
        "assessment.learner.refused.gate_closed": "Slutprovet är inte öppet än. Se vad som saknas.",
        "assessment.learner.refused.cooldown_active": (
            'Du behöver vänta till {tidpunkt} innan du kan starta ett nytt slutprovsförsök.'
        ),
        "assessment.learner.refused.conduct_not_accepted": "Läs och godkänn reglerna innan du börjar.",
        "assessment.learner.refused.version_retired": (
            'Den här versionen av provet är stängd. Läraren publicerar en ny version.'
        ),
        "assessment.learner.gate.row.title_pending": "Slutprov",
        "assessment.learner.loading": "Hämtar provet…",
        "assessment.learner.load_failed": "Provet kunde inte hämtas. Försök igen.",
        "assessment.learner.starting": "Startar provet…",
        "assessment.learner.start_failed": (
            'Det gick inte att bekräfta att provet startade. Hämta det senaste läget innan du försöker igen.'
        ),
        "assessment.learner.submitting": "Lämnar in dina svar…",
        "assessment.learner.submit_failed": (
            'Det gick inte att bekräfta inlämningen. Dina svar '
            'finns kvar här. Hämta resultatet innan du försöker lämna '
            'in igen.'
        ),
        "assessment.learner.result.loading": "Hämtar resultatet…",
        "assessment.learner.result.load_failed": "Resultatet kunde inte hämtas. Försök igen.",
        "assessment.learner.retry": "Försök igen",
        "assessment.learner.refresh": "Hämta senaste läget",
        "assessment.learner.result.reload": "Hämta resultatet",
        "assessment.learner.submit": "Lämna in svaren",
        "assessment.learner.refused.assessment_not_found": "Provet kunde inte hittas.",
        "assessment.learner.refused.access_denied": "Du har inte tillgång till det här provet.",
        "assessment.learner.refused.assessment_retired": (
            'Det här provet är stängt. Gå tillbaka till kursen för att se aktuella prov.'
        ),
        "assessment.learner.refused.surface_not_lit": "Proven är inte tillgängliga ännu.",
        "assessment.learner.refused.already_submitted": "Försöket är redan inlämnat. Hämta resultatet.",
        "assessment.learner.refused.attempt_not_submitted": "Försöket är inte inlämnat ännu.",
        "assessment.learner.refused.assessment_integrity_invalid": (
            "Provet kan inte användas just nu eftersom provunderlaget behöver kontrolleras. "
            "Dina tidigare resultat finns kvar."
        ),
        "assessment.learner.refused.answers_invalid": (
            'Svaren kunde inte tas emot. Kontrollera att varje fråga har ett svar och försök igen.'
        ),
        "assessment.learner.refused.conduct_text_version_unknown": (
            'Reglerna har uppdaterats. Läs och godkänn den aktuella texten innan du börjar.'
        ),
        "assessment.learner.administration.title": "Slutprovet är inte redo ännu",
        "assessment.learner.administration.body": (
            'Läraren eller Aveli behöver slutföra förberedelserna innan du kan börja. Dina avklarade lektioner och '
            'delprov finns kvar.'
        ),
        "assessment.learner.administration.definition_missing": "Diplomets uppgifter är inte färdiga.",
        "assessment.learner.administration.title_not_approved": "Diplomtiteln väntar på Avelis godkännande.",
        "assessment.learner.administration.signature_missing": "Examinatorns signatur saknas.",
        "assessment.learner.administration.quality_assurance_missing": (
            'Lärarens bekräftelse av kvalitetsförsäkran saknas.'
        ),
        "assessment.learner.administration.assessment_not_bound": "Slutprovet är ännu inte kopplat till diplomet.",
        "assessment.learner.administration.version_not_approved": (
            'Provversionen är ännu inte publicerad och godkänd för diplomering.'
        ),
        "assessment.learner.administration.version_retired": (
            'Provversionen är stängd. En ny version behöver publiceras.'
        ),
        "assessment.learner.administration.definition_inactive": "Diplomet är inte klart för utfärdande.",
        "assessment.learner.administration.conduct_unavailable": "Regelverkstexten är inte klar för godkännande.",
        "assessment.learner.administration.aveli_part_missing": (
            'Avelis kvalitetsförsäkransfrågor är ännu inte publicerade.'
        ),
        "assessment.learner.administration.bank_too_small": "Frågebanken behöver kompletteras innan provet kan starta.",
        "assessment.learner.administration.changed_on_submit": (
            'Förutsättningarna för slutprovet har ändrats. Inlämningen kunde inte slutföras. Hämta det senaste läget.'
        ),
        "assessment.learner.subtest.row.title.course": "Delprov för steg {steg} · {antal} frågor",
        "assessment.learner.subtest.row.locked.course": "Låst · lektioner kvar i steget: {kvar}",
        "assessment.learner.subtest.intro.title.course": "Delprov för steg {steg}",
        "assessment.learner.subtest.purpose": (
            'Delprovet visar att du har tagit till dig steget. Aktiva publicerade delprov ska vara godkända före '
            'slutprovet.'
        ),
        "assessment.learner.gate.pointer.row": "Slutprov efter steg {sista} · Delprov kvar i det här steget: {kvar}",
        "assessment.learner.gate.pointer.step_end": "Gör delprovet för steg {steg}",
        "assessment.learner.gate.pointer.last_step_end": "Nu väntar slutprovet",
    },
    CREDENTIAL_VERIFY_BUNDLE_ID: {
        "credential.verify.title": "Kontrollera diplom",
        "credential.verify.valid": "Diplom utfärdat av Aveli",
        "credential.verify.revoked": "Diplomet är återkallat",
        "credential.verify.not_found": "Inget diplom med det numret",
        "credential.verify.family": "Utbildning: {familj}",
        "credential.verify.issued": "Utfärdat av Aveli den {datum}, provversion {version}",
        "credential.verify.holder": "Innehavare: {namn}",
        "credential.verify.status_valid": "Gäller",
        "credential.verify.loading": "Kontrollerar diplomnumret…",
        "credential.verify.load_failed": "Diplomnumret kunde inte kontrolleras just nu. Försök igen.",
        "credential.verify.retry": "Försök igen",
        "credential.verify.unavailable": "Diplomkontrollen är inte tillgänglig ännu.",
    },
    CREDENTIAL_BUNDLE_ID: {
        "credential.issued.title": "Du är nu Diplomerad {titel}.",
        "credential.issued.number": "Diplomnummer {nummer}",
        "credential.issued.issued_by": "Utfärdat av Aveli den {datum}, provversion {version}",
        "credential.issued.examiner": "Examinator: {namn}",
        "credential.issued.profile_hint": "Märket kan visas på din profil om du vill.",
        "credential.issued.cta": "Se din profil",
        "credential.badges.section.title": "Märken",
        "credential.badges.course_badge": "{kurs} · {datum}",
        "credential.badges.diploma_badge": (
            'Diplomerad {titel}. Diplom utfärdat av Aveli {datum}, provversion {version}. Diplomnummer {nummer}.'
        ),
        "credential.badges.optin.title": "Vill du visa dina märken på din profil?",
        "credential.badges.optin.body": (
            "Om du väljer ja ser alla inloggade i Aveli dina märken: titel, utbildning "
            "och datum. Den som kontrollerar ditt diplomnummer ser då också ditt namn. "
            "Du kan ändra dig när du vill under Märken i din profil."
        ),
        "credential.badges.optin.accept": "Ja, visa",
        "credential.badges.optin.decline": "Inte nu",
        "credential.badges.toggle": "Visa mina märken för andra",
        "credential.badges.loading": "Hämtar dina märken…",
        "credential.badges.load_failed": "Dina märken och ditt visningsval kunde inte hämtas. Försök igen.",
        "credential.badges.retry": "Försök igen",
        "credential.badges.visibility.save_failed": (
            'Det gick inte att bekräfta ditt visningsval. Hämta det senaste läget innan du försöker igen.'
        ),
        "credential.badges.visibility.refresh": "Hämta senaste läget",
        "credential.badges.visibility.consent_changed": (
            'Informationen om visningsvalet har uppdaterats. Hämta det senaste läget och läs texten innan du väljer.'
        ),
        "credential.issued.profile_pending": (
            'Du kan välja att visa diplommärket när märken blir tillgängliga i din profil.'
        ),
        "credential.issued.back": "Tillbaka till kursen",
        "credential.revoked.title": "Diplomet är återkallat",
        "credential.revoked.body": "Det här diplomet gäller inte längre. Det tidigare provresultatet finns kvar.",
        "credential.revoked.record": (
            'Diplomerad {titel}. Diplom utfärdat av Aveli {datum}, provversion {version}. Diplomnummer {nummer}.'
        ),
    },
    PROFILE_NOTIFICATION_PREFERENCES_BUNDLE_ID: {
        "profile_notification_preferences.title": "Notiser",
        "profile_notification_preferences.channel.in_app": "I appen",
        "profile_notification_preferences.channel.push": "Push",
        "profile_notification_preferences.channel.email": "E-post",
        "profile_notification_preferences.type.lesson_drip": "Introkurser",
        "profile_notification_preferences.type.purchase": "Kvittens",
        "profile_notification_preferences.type.live_lesson_email": ("Påminnelser om livelektioner"),
        "profile_notification_preferences.type.offers": "Erbjudanden",
        "profile_notification_preferences.update_failed": ("Ändringen kunde inte sparas. Försök igen om en stund."),
        "profile_notification_preferences.always_sent": (
            "Du får fortfarande mejl för att bekräfta din e-postadress eller "
            "återställa ditt lösenord. Du får också ditt diplombrev. Besked om "
            "profilens synlighet kan du välja bort med knappen längst ner i ett mejl."
        ),
    },
    LIVE_LESSON_ADMISSION_WAITING_BUNDLE_ID: {
        "live_lesson_admission.learner_waiting_state.eyebrow": "Live",
        "live_lesson_admission.learner_waiting_state.title": ("Lektionen har börjat"),
        "live_lesson_admission.learner_waiting_state.body": (
            "Du tas in i klassrummet när det är klart. " "Du behöver inte göra något."
        ),
    },
    LIVE_LESSON_ADMISSION_PRELIVE_BUNDLE_ID: {
        "live_lesson_admission.learner_prelive_window.eyebrow": ("Väntrum"),
        # Use the past tense for the recorded event.
        "live_lesson_admission.learner_prelive_window.title": ("Lektionen har inte börjat än"),
        "live_lesson_admission.learner_prelive_window.body": (
            "Du tas in i klassrummet när det är dags. " "Du behöver inte göra något – stanna kvar här."
        ),
    },
    CLASSROOM_GATHERING_COUNTDOWN_BUNDLE_ID: {
        "classroom_gathering_countdown.label": "Börjar om",
        "classroom_gathering_countdown.due": ("Samlingen kan börja när som helst."),
    },
    LIVE_LESSON_LEARNER_END_STATE_BUNDLE_ID: {
        "live_lesson_closure.learner_end_state.eyebrow": "Färdig",
        "live_lesson_closure.learner_end_state.title": "Lektionen är slut",
        "live_lesson_closure.learner_end_state.body": (
            "Samtalet hörde till lektionen och tas bort snart. Klassrummets "
            "samtal och kursmaterial finns kvar. Du behöver inte göra något."
        ),
    },
    LIVE_LESSON_CLOSURE_WINDOW_BUNDLE_ID: {
        "live_lesson_closure.window.title": "Spara det som betydde något",
        "live_lesson_closure.window.intro": (
            "Lektionen är slut. Samtalet hörde till lektionen och sparas "
            "inte — om en timme är det borta. Det du väljer ut läggs som "
            "fästa inlägg i klassrummets samtal och finns kvar där."
        ),
        "live_lesson_closure.window.empty": ("Ingen skrev något i samtalet under den här lektionen."),
        "live_lesson_closure.window.not_promotable": ("Kontot är borttaget – går inte att spara"),
        "live_lesson_closure.window.save": "Spara valda",
        "live_lesson_closure.window.dismiss": "Stäng",
        "live_lesson_closure.window.removed_title": "Samtalet är borta",
        "live_lesson_closure.window.removed_body": (
            "Samtalet från den här lektionen är borttaget. Det finns inget " "kvar att spara."
        ),
        "live_lesson_closure.window.expired_body": (
            "Samtalet hann tas bort medan du valde, så inget kunde sparas. " "Det är inget du gjorde fel."
        ),
        "live_lesson_closure.window.saved_none": ("Inget sparades. Samtalet från lektionen är borta."),
        "live_lesson_closure.window.saved_one": (
            "Ett inlägg är sparat som fäst inlägg i klassrummets samtal. " "Resten av samtalet är borta."
        ),
        "live_lesson_closure.window.saved_many": (
            "Inläggen är sparade som fästa inlägg i klassrummets samtal. " "Resten av samtalet är borta."
        ),
        "live_lesson_closure.window.failed": ("Samtalet kunde inte hämtas just nu."),
    },
    COURSE_CTA_BUNDLE_ID: {
        "course.cta.continue": "Fortsätt",
        "course.cta.enroll": "Börja kursen",
        "course.cta.buy": "Köp kursen",
        "course.cta.unavailable": "Inte tillgänglig",
        "course.cta.ended": "Välj en till introduktionskurs",
        "lesson.cta.continue": "Fortsätt",
        "lesson.cta.start": "Börja kursen",
        "lesson.cta.buy": "Köp kursen",
        "lesson.cta.unavailable": "Inte tillgänglig",
    },
    COURSE_LESSON_CHROME_BUNDLE_ID: {
        "course_lesson.course.title_fallback": "Kurs",
        "course_lesson.course.drip_release_notice": "Kursen släpps stegvis",
        "course_lesson.lesson.title_fallback": "Lektion",
        "course_lesson.lesson.content_missing": "Lektionsinnehållet saknas.",
        "course_lesson.assessment.load_failed": "Det gick inte att hämta provet. Försök igen.",
        "course_lesson.assessment.retry": "Försök igen",
        "course_lesson.lesson.previous": "Föregående",
        "course_lesson.lesson.next": "Nästa",
        "course_lesson.lesson.paper_scale.label": "Textstorlek",
        "course_lesson.lesson.paper_scale.decrease": "Minska textstorlek",
        "course_lesson.lesson.paper_scale.increase": "Öka textstorlek",
        "course_lesson.lesson.paper_scale.percent_25": "25 %",
        "course_lesson.lesson.paper_scale.percent_50": "50 %",
        "course_lesson.lesson.paper_scale.percent_75": "75 %",
        "course_lesson.lesson.paper_scale.percent_100": "100 %",
        "course_lesson.lesson.paper_scale.percent_125": "125 %",
        "course_lesson.lesson.paper_scale.percent_150": "150 %",
        "course_lesson.lesson.paper_scale.percent_175": "175 %",
        "course_lesson.lesson.paper_scale.percent_200": "200 %",
        "learner_course_family_progression.cta.open_intro_selection": ("Nu kan du välja nästa introduktionskurs"),
    },
}


_REFORMULATION_SURFACE_TEXTS = {
    "assessment.studio.checklist.diploma_rephrased": (
        'Slutprovsfrågan är tydligt omformulerad jämfört med delprovens frågor. Samma kunskap får prövas.'
    ),
    "assessment.studio.checklist.diploma_without_subtests": (
        'Det finns inga delprovsfrågor att jämföra med. Granska att slutprovsfrågan bygger på kursinnehållet.'
    ),
    "assessment.studio.question.duplicate_subtest": (
        'Slutprovsfrågan har samma formulering som en delprovsfråga. Skriv om frågan och granska den igen.'
    ),
    "assessment.studio.review_request.duplicate_subtest": (
        'Slutprovet innehåller frågor med samma formulering som delprovsfrågor. Öppna frågebanken och granska de '
        'markerade frågorna.'
    ),
    "assessment.studio.review_request.comparison_changed": (
        'Delprovsunderlaget har ändrats. Hämta det senaste läget och granska slutprovsfrågorna igen.'
    ),
    "assessment.operator.checklist.diploma_rephrased": (
        'De granskade slutprovsfrågorna är tydligt omformulerade jämfört med delprovens frågor. Samma kunskap får prövas.'
    ),
    "assessment.operator.review_request.comparison_changed": (
        'Delprovsunderlaget har ändrats. Läraren behöver granska slutprovsfrågorna och skicka in versionen igen.'
    ),
    "assessment.studio.generate.rephrase_rejected": (
        '{antal} frågeförslag kunde inte användas eftersom de hade samma formulering som delprovsfrågor. Kvarvarande '
        'behov visas i frågebanken.'
    ),
}
for _key, _value in _REFORMULATION_SURFACE_TEXTS.items():
    _bundle = ASSESSMENT_STUDIO_BUNDLE_ID if _key.startswith("assessment.studio.") else ASSESSMENT_OPERATOR_BUNDLE_ID
    _TEXTS_BY_BUNDLE[_bundle][_key] = _value
ASSESSMENT_STUDIO_TEXT_IDS += tuple(k for k in _REFORMULATION_SURFACE_TEXTS if k.startswith("assessment.studio."))
ASSESSMENT_OPERATOR_TEXT_IDS += tuple(k for k in _REFORMULATION_SURFACE_TEXTS if k.startswith("assessment.operator."))

_REVIEW_SURFACE_TEXTS = {
    "assessment.studio.publish.refused.question_invalid": (
        "Minst en provfråga behöver rättas. Kontrollera frågans svarsalternativ, facit, förklaring och källhänvisning."
    ),
    "assessment.studio.review_request.blocked.question_source": (
        "En eller flera källhänvisningar behöver rättas. Öppna frågan och välj den del av kurslektionen som den bygger på."
    ),
    "assessment.studio.review_request.step_quota": "Steg {steg}: {godkanda} av {krav} godkända frågor täcks.",
    "assessment.studio.review_request.step_shortfalls": (
        "{steg} Lägg till och godkänn egna frågor eller generera fler från dessa kurssteg."
    ),
    "assessment.studio.review_request.bank_size": (
        "Frågebanken innehåller {antal} av minst {krav} lärarfrågor. Lägg till de frågor som saknas."
    ),
    "assessment.studio.review_request.blocked.bank_too_small": "Lägg till fler lärarfrågor i provets frågebank.",
    "assessment.studio.review_request.blocked.unapproved": "Granska och godkänn de återstående frågorna i banken.",
    "assessment.studio.review_request.blocked.family_share_incomplete": (
        "Det behövs fler godkända slutprovsfrågor. Lägg till och godkänn egna frågor eller generera fler från kurssteg som behöver frågor."
    ),
    "assessment.studio.review_request.blocked.family_share_invalid_source": (
        "Minst en fråga saknar koppling till ett kurssteg. Välj en källlektion som ingår i utbildningen."
    ),
    "assessment.studio.review_request.blocked.empty_lesson": (
        "Minst en lektion saknar innehåll. Fyll i lektionen eller ta bort den från kursen."
    ),
    "assessment.studio.review_request.blocked.title_blank": "Fyll i diplomtiteln och spara den.",
    "assessment.studio.review_request.blocked.version_frozen": "Den här versionen är stängd för redigering. Öppna ett nytt utkast.",
    "assessment.studio.review_request.send": "Skicka till granskning",
    "assessment.studio.review_request.confirm.title": "Skicka provversionen till granskning?",
    "assessment.studio.review_request.confirm.body": "Version {version} skickas till Owner för granskning "
    "och låses för redigering. Du kan ta tillbaka den "
    "före publicering. Då behöver versionen granskas och "
    "godkännas på nytt.",
    "assessment.studio.review_request.confirm.send": "Ja, skicka till granskning",
    "assessment.studio.review_request.confirm.keep": "Fortsätt redigera",
    "assessment.studio.review_request.requested": "Version {version} väntar på granskning. Banken är låst "
    "för redigering.",
    "assessment.studio.review_request.approved": "Version {version} är godkänd av Aveli. Du kan publicera "
    "när övriga villkor är uppfyllda.",
    "assessment.studio.review_request.withdraw": "Ta tillbaka för redigering",
    "assessment.studio.review_request.withdraw.title": "Ta tillbaka provversionen?",
    "assessment.studio.review_request.withdraw.body": "Version {version} öppnas för redigering. Tidigare "
    "godkännande av versionen upphör att gälla. Skicka "
    "in versionen igen när den är klar.",
    "assessment.studio.review_request.withdraw.confirm": "Ja, ta tillbaka",
    "assessment.studio.review_request.withdraw.keep": "Behåll för granskning",
    "assessment.studio.review_request.withdrawn": "Version {version} är tillbaka för redigering.",
    "assessment.studio.review_request.returned": "Version {version} behöver ändras innan den kan " "godkännas.",
    "assessment.studio.review_request.reason": "Granskarens kommentar",
    "assessment.studio.review_request.invalidated": "Underlaget för version {version} har ändrats. "
    "Versionen behöver granskas på nytt.",
    "assessment.studio.review_request.locked": "Versionen är låst för granskning. Ta tillbaka den innan du "
    "ändrar banken.",
    "assessment.operator.review_request.requested": "Version {version} har skickats in för granskning.",
    "assessment.operator.review_request.return": "Lämna tillbaka med kommentar",
    "assessment.operator.review_request.reason": "Vad behöver läraren ändra?",
    "assessment.operator.review_request.return.confirm": "Lämna tillbaka versionen",
    "assessment.operator.review_request.withdrawn": "Läraren har tagit tillbaka versionen. Den kan inte "
    "godkännas från den här granskningen.",
    "assessment.operator.review_request.missing": "Versionen behöver skickas in av läraren innan den kan " "godkännas.",
    "assessment.operator.review_request.changed": "Granskningsunderlaget har ändrats. Hämta det senaste " "läget.",
    "assessment.operator.review_notice.requested": "Version {version} av slutprovet i {familj} väntar på "
    "din granskning.",
    "assessment.studio.review_notice.returned": "Version {version} av slutprovet i {familj} har lämnats "
    "tillbaka. Läs granskarens kommentar och skicka in "
    "versionen igen när den är klar.",
    "assessment.operator.review_notice.withdrawn": "Läraren har tagit tillbaka version {version} i "
    "{familj}. Den insända revisionen kan inte längre "
    "godkännas.",
    "assessment.operator.review_notice.invalidated": "Underlaget för version {version} i {familj} har "
    "ändrats. En ny insändning behövs före godkännande.",
    "assessment.operator.review_notice.open": "Öppna granskningen",
    "assessment.studio.review_notice.approved": "Version {version} av slutprovet i {familj} är godkänd "
    "av Aveli. Du publicerar själv när alla "
    "publiceringsvillkor är uppfyllda.",
    "assessment.studio.review_notice.invalidated": "Underlaget för version {version} i {familj} har "
    "ändrats. Versionen behöver skickas till granskning "
    "igen.",
    "assessment.studio.review_notice.open": "Öppna provversionen",
}
for _key, _value in _REVIEW_SURFACE_TEXTS.items():
    _bundle = ASSESSMENT_OPERATOR_BUNDLE_ID if _key.startswith("assessment.operator.") else ASSESSMENT_STUDIO_BUNDLE_ID
    _TEXTS_BY_BUNDLE[_bundle][_key] = _value
ASSESSMENT_STUDIO_TEXT_IDS += tuple(k for k in _REVIEW_SURFACE_TEXTS if k.startswith("assessment.studio."))
ASSESSMENT_OPERATOR_TEXT_IDS += tuple(k for k in _REVIEW_SURFACE_TEXTS if k.startswith("assessment.operator."))

# DPP-M01/M03: adopted C1/C2/C3 additions, private by default.
for _dpp_bundle, _dpp_texts in _DPP_TEXTS.items():
    _TEXTS_BY_BUNDLE.setdefault(_dpp_bundle, {}).update(_dpp_texts)
ASSESSMENT_LEARNER_TEXT_IDS += tuple(k for k in _DPP_TEXTS[ASSESSMENT_LEARNER_BUNDLE_ID] if k not in ASSESSMENT_LEARNER_TEXT_IDS)
ASSESSMENT_STUDIO_TEXT_IDS += tuple(k for k in _DPP_TEXTS[ASSESSMENT_STUDIO_BUNDLE_ID] if k not in ASSESSMENT_STUDIO_TEXT_IDS)

_REQUIRED_TEXT_IDS_BY_BUNDLE: Final[dict[str, tuple[str, ...]]] = {
    LIVE_BACKGROUND_BUNDLE_ID: tuple(LIVE_BACKGROUND_TEXTS),
    LIVE_BACKGROUND_PREFLIGHT_BUNDLE_ID: tuple(LIVE_BACKGROUND_PREFLIGHT_TEXTS),
    LIVE_BACKGROUND_FALLBACK_WARNING_BUNDLE_ID: tuple(LIVE_BACKGROUND_FALLBACK_WARNING_TEXTS),
    CREDENTIAL_BUNDLE_ID: CREDENTIAL_TEXT_IDS,
    CREDENTIAL_VERIFY_BUNDLE_ID: CREDENTIAL_VERIFY_TEXT_IDS,
    PROFILE_WINDOW_BUNDLE_ID: PROFILE_WINDOW_TEXT_IDS,
    CREDENTIAL_CONDUCT_BUNDLE_ID: CREDENTIAL_CONDUCT_TEXT_IDS,
    ASSESSMENT_LEARNER_BUNDLE_ID: ASSESSMENT_LEARNER_TEXT_IDS,
    ASSESSMENT_STUDIO_BUNDLE_ID: ASSESSMENT_STUDIO_TEXT_IDS,
    ASSESSMENT_OPERATOR_BUNDLE_ID: ASSESSMENT_OPERATOR_TEXT_IDS,
    COURSE_CTA_BUNDLE_ID: _COURSE_CTA_TEXT_IDS,
    COURSE_LESSON_CHROME_BUNDLE_ID: _COURSE_LESSON_CHROME_TEXT_IDS,
    LIVE_LESSON_CLOSURE_WINDOW_BUNDLE_ID: _LIVE_LESSON_CLOSURE_WINDOW_TEXT_IDS,
    LIVE_LESSON_LEARNER_END_STATE_BUNDLE_ID: _LIVE_LESSON_LEARNER_END_STATE_TEXT_IDS,
    LIVE_LESSON_ADMISSION_WAITING_BUNDLE_ID: _LIVE_LESSON_ADMISSION_WAITING_TEXT_IDS,
    LIVE_LESSON_ADMISSION_PRELIVE_BUNDLE_ID: _LIVE_LESSON_ADMISSION_PRELIVE_TEXT_IDS,
    CLASSROOM_GATHERING_COUNTDOWN_BUNDLE_ID: _CLASSROOM_GATHERING_COUNTDOWN_TEXT_IDS,
    PROFILE_NOTIFICATION_PREFERENCES_BUNDLE_ID: (
        _PROFILE_NOTIFICATION_PREFERENCES_TEXT_IDS
    ),
}

for _dpp_bundle, _dpp_texts in _DPP_TEXTS.items():
    _REQUIRED_TEXT_IDS_BY_BUNDLE[_dpp_bundle] = tuple(_TEXTS_BY_BUNDLE[_dpp_bundle])

for _pro_bundle, _pro_texts in _PRO.TEXTS.items():
    _TEXTS_BY_BUNDLE.setdefault(_pro_bundle, {}).update(_pro_texts)
    _REQUIRED_TEXT_IDS_BY_BUNDLE[_pro_bundle] = tuple(
        k for k in _pro_texts if k not in _PRO.P10A_PENDING
    )

for _connect_bundle, _connect_texts in _CONNECT.TEXTS.items():
    _TEXTS_BY_BUNDLE.setdefault(_connect_bundle, {}).update(_connect_texts)
    _REQUIRED_TEXT_IDS_BY_BUNDLE[_connect_bundle] = tuple(
        k for k in _connect_texts if k not in _CONNECT.P10A_PENDING
    )

_COURSE_CTA_TEXT_ID_BY_TYPE: Final[dict[str, str]] = {
    "continue": "course.cta.continue",
    "enroll": "course.cta.enroll",
    "buy": "course.cta.buy",
    "blocked": "course.cta.unavailable",
    "unavailable": "course.cta.unavailable",
    "ended": "course.cta.ended",
}

_LESSON_CTA_TEXT_ID_BY_TYPE: Final[dict[str, str]] = {
    "continue": "lesson.cta.continue",
    "enroll": "lesson.cta.start",
    "buy": "lesson.cta.buy",
    "blocked": "lesson.cta.unavailable",
    "unavailable": "lesson.cta.unavailable",
}

_SWEDISH_MONTHS: Final[tuple[str, ...]] = (
    "januari",
    "februari",
    "mars",
    "april",
    "maj",
    "juni",
    "juli",
    "augusti",
    "september",
    "oktober",
    "november",
    "december",
)

PROFILE_WINDOW_NOTICE_PRESENTATIONS: Final[dict[str, dict[str, Any]]] = {
    "profile-window-v1-pre_activation-20260923": {
        "notice_version": 1,
        "variant": "pre_activation",
        "title_id": "profile_window.notice.title",
        "body_id": "profile_window.notice.body",
        "title": "Din profil blir synlig för andra",
        "body": "Vi inför profilfönster i Aveli. När funktionen "
        "öppnas kan andra inloggade i Aveli se ditt "
        "namn, din bild och din presentation när de "
        "trycker på din bild. Dina märken visas bara om "
        "du själv väljer det.",
        "text_hash": "sha256:703c321dad02f82948c7def7c7fe8d05c060da0fd77b880c4d3e78a7c9fb3ccf",
        "subject": "Din profil blir synlig för andra i Aveli",
        "greeting": "Hej!",
        "signature": "Hälsningar, Aveli",
    },
    "profile-window-v1-active-20260923": {
        "notice_version": 1,
        "variant": "active",
        "title_id": "profile_window.notice.active.title",
        "body_id": "profile_window.notice.active.body",
        "title": "Så visas din profil för andra",
        "body": "Andra inloggade i Aveli kan se ditt namn, din bild och "
        "din presentation när de trycker på din bild. Dina "
        "märken visas bara om du själv väljer det.",
        "text_hash": "sha256:709da20701f1ca25b980a16b68ef5cfc138f08c88b27df9733dc58c7b0d8f3f7",
        "subject": "Så visas din profil för andra",
        "greeting": "Hej!",
        "signature": "Hälsningar, Aveli",
    },
}

_PARAMETERIZED_TEXTS_BY_ID: Final[dict[str, dict[str, object]]] = {
    LESSON_RELEASE_DRIP_LOCKED_TEXT_ID: {
        "template": "Den här lektionen öppnas den {display_unlock_at}.",
        "interpolation_keys": ("display_unlock_at",),
    }
}

_COURSE_END_TEXTS_BY_ID: Final[dict[str, dict[str, object]]] = {
    "course.end.opened.heading": {
        "template": "Du har gjort klart {course_title}.",
        "interpolation_keys": ("course_title",),
    },
    "course.end.opened.body": {
        "template": "{lesson_count} lektioner, hela vägen.",
        "interpolation_keys": ("lesson_count",),
    },
    "course.end.opened.body_single_lesson": {
        "template": "En lektion, hela vägen.",
        "interpolation_keys": (),
    },
    "course.end.timeout.heading": {
        "template": "{course_title} är avslutad.",
        "interpolation_keys": ("course_title",),
    },
    "course.end.timeout.body": {
        "template": "Lektionerna finns kvar och du kan öppna dem när du vill.",
        "interpolation_keys": (),
    },
}

# Capitalize Swedish count words at the start of a sentence.
_SWEDISH_COUNT_WORDS: Final[dict[int, str]] = {
    2: "Två",
    3: "Tre",
    4: "Fyra",
    5: "Fem",
    6: "Sex",
    7: "Sju",
    8: "Åtta",
    9: "Nio",
    10: "Tio",
    11: "Elva",
    12: "Tolv",
}


def swedish_count_word_capitalized(count: int) -> str:
    return _SWEDISH_COUNT_WORDS.get(count, str(count))


def resolve_course_end_text(
    *,
    text_id: str,
    message_args: Mapping[str, str],
) -> str:
    """Resolve one course-end block text from declared values.

    Fail-closed per `system_text_authority_contract.md` §1: an unknown id or a
    missing/blank interpolation value raises rather than rendering a hole.
    """
    try:
        entry = _COURSE_END_TEXTS_BY_ID[text_id]
    except KeyError as exc:
        raise TextCatalogError(f"Unknown course end text id: {text_id}") from exc

    required_keys = entry["interpolation_keys"]
    if not isinstance(required_keys, tuple):
        raise TextCatalogError(f"Invalid interpolation keys for text id: {text_id}")
    template = entry["template"]
    if not isinstance(template, str) or not template:
        raise TextCatalogError(f"Missing template for text id: {text_id}")

    values: dict[str, str] = {}
    for key in required_keys:
        value = message_args.get(key)
        normalized = str(value).strip() if value is not None else ""
        if not normalized:
            raise TextCatalogError(f"Missing interpolation value: {text_id}:{key}")
        values[key] = normalized

    return template.format(**values)



LIVE_LESSON_EMAIL_TEXT_IDS: Final[tuple[str, ...]] = (
    "live_lesson_email.heading",
    "live_lesson_email.paragraph_secondary",
    "live_lesson_email.cta_label",
    "live_lesson_email.invitation.cta_label",
    "live_lesson_email.invitation.footer_note",
    "live_lesson_email.footer_note",
    "live_lesson_email.footer_signature",
    "live_lesson_email.creation_day.subject",
    "live_lesson_email.creation_day.paragraph_primary",
    "live_lesson_email.lesson_day.subject",
    "live_lesson_email.lesson_day.paragraph_primary",
)

_LIVE_LESSON_EMAIL_TEXTS_BY_ID: Final[dict[str, dict[str, object]]] = {
    "live_lesson_email.heading": {
        "template": "Hej {namn}",
        "interpolation_keys": ("namn",),
    },
    "live_lesson_email.paragraph_secondary": {
        "template": (
            "Förbered dig innan med ett glas vatten, papper och penna. "
            "Sätt dig gärna på en lugn plats."
        ),
        "interpolation_keys": (),
    },
    "live_lesson_email.invitation.cta_label": {
        "template": "Öppna livelektionen",
        "interpolation_keys": (),
    },
    "live_lesson_email.invitation.footer_note": {
        "template": "Du får den här inbjudan för att {lärare} har bjudit in alla med ett konto på Aveli. Du kan stänga av lektionsmejl i din profil.",
        "interpolation_keys": ("lärare",),
    },
    "live_lesson_email.cta_label": {
        "template": "Gå till klassrummet",
        "interpolation_keys": (),
    },
    "live_lesson_email.footer_note": {
        "template": (
            "Du får det här mejlet för att du är anmäld till {kursfamilj}. "
            "Du kan stänga av påminnelser i din profil."
        ),
        "interpolation_keys": ("kursfamilj",),
    },
    "live_lesson_email.footer_signature": {
        "template": "Vi ses på lektionen\n{lärare}",
        "interpolation_keys": ("lärare",),
    },
    # The later-day wording family. The dash is an en dash, as decided.
    "live_lesson_email.creation_day.subject": {
        "template": "{titel} – livelektion {veckodag} {datum} med {lärare}",
        "interpolation_keys": ("titel", "veckodag", "datum", "lärare"),
    },
    "live_lesson_email.creation_day.paragraph_primary": {
        "template": (
            "{Veckodag} {datum} kommer {lärare} ha en live lektion i "
            "{kursfamilj} och du är välkommen, live lektionen startar {tid}."
        ),
        "interpolation_keys": ("Veckodag", "datum", "lärare", "kursfamilj", "tid"),
    },
    "live_lesson_email.lesson_day.subject": {
        "template": "Idag: {titel} med {lärare} kl. {tid}",
        "interpolation_keys": ("titel", "lärare", "tid"),
    },
    "live_lesson_email.lesson_day.paragraph_primary": {
        "template": (
            "Idag kommer {lärare} ha en live lektion i {kursfamilj} och du "
            "är välkommen, live lektionen startar {tid}."
        ),
        "interpolation_keys": ("lärare", "kursfamilj", "tid"),
    },
}

_LIVE_LESSON_EMAIL_HEADING_TEXT_ID: Final[str] = "live_lesson_email.heading"
_LIVE_LESSON_EMAIL_NAMELESS_HEADING: Final[str] = "Hej"

INTRO_OFFER_EMAIL_TEXT_IDS: Final[tuple[str, ...]] = (
    "intro_offer_email.heading",
    "intro_offer_email.paragraph_secondary",
    "intro_offer_email.cta_label",
    "intro_offer_email.price_line",
    "intro_offer_email.footer_note",
    "intro_offer_email.footer_signature",
    "intro_offer_email.window_opened.subject",
    "intro_offer_email.window_opened.paragraph_primary",
    "intro_offer_email.two_days_left.subject",
    "intro_offer_email.two_days_left.paragraph_primary",
)

_INTRO_OFFER_EMAIL_TEXTS_BY_ID: Final[dict[str, dict[str, object]]] = {
    "intro_offer_email.heading": {
        "template": "Hej {namn}",
        "interpolation_keys": ("namn",),
    },
    "intro_offer_email.paragraph_secondary": {
        "template": (
            "Du öppnar erbjudandet via länken nedan — det finns också på "
            "din startsida i appen."
        ),
        "interpolation_keys": (),
    },
    "intro_offer_email.cta_label": {
        "template": "Visa erbjudandet",
        "interpolation_keys": (),
    },
    "intro_offer_email.price_line": {
        "template": "Pris: {pris}",
        "interpolation_keys": ("pris",),
    },
    "intro_offer_email.footer_note": {
        "template": (
            "Du får det här mejlet för att ett erbjudande är öppet för dig "
            "i {kursfamilj}. Du kan stänga av erbjudanden i din profil."
        ),
        "interpolation_keys": ("kursfamilj",),
    },
    "intro_offer_email.footer_signature": {
        "template": "Vänliga hälsningar\nAveli",
        "interpolation_keys": (),
    },
    "intro_offer_email.window_opened.subject": {
        "template": "Ett erbjudande är öppet för dig i {kursfamilj}",
        "interpolation_keys": ("kursfamilj",),
    },
    "intro_offer_email.window_opened.paragraph_primary": {
        "template": (
            "Ett erbjudande har öppnats för dig i {kursfamilj}. "
            "Det gäller i sju dagar, till den {slutdatum}."
        ),
        "interpolation_keys": ("kursfamilj", "slutdatum"),
    },
    "intro_offer_email.two_days_left.subject": {
        "template": "Snart stänger ditt erbjudande i {kursfamilj}",
        "interpolation_keys": ("kursfamilj",),
    },
    "intro_offer_email.two_days_left.paragraph_primary": {
        "template": (
            "Ditt erbjudande i {kursfamilj} gäller till den {slutdatum}. "
            "Sedan stängs det."
        ),
        "interpolation_keys": ("kursfamilj", "slutdatum"),
    },
}

_INTRO_OFFER_EMAIL_HEADING_TEXT_ID: Final[str] = "intro_offer_email.heading"


INTRO_EMAIL_TEXT_IDS: Final[tuple[str, ...]] = (
    "intro_email.heading",
    "intro_email.footer_signature",
    "intro_email.unsubscribe_link_label",
)

EMAIL_UNSUBSCRIBE_TEXT_IDS: Final[tuple[str, ...]] = (
    "email_unsubscribe.address.page_title",
    "email_unsubscribe.address.confirm",
    "email_unsubscribe.address.cta",
    "email_unsubscribe.address.success",
    "email_unsubscribe.page_title",
    "email_unsubscribe.confirm",
    "email_unsubscribe.cta",
    "email_unsubscribe.success",
    "email_unsubscribe.invalid",
    "email_unsubscribe.unavailable",
)

INTRO_LESSON_EMAIL_TEXT_IDS: Final[tuple[str, ...]] = (
    "intro_lesson_email.unlocked.subject",
    "intro_lesson_email.unlocked_final.subject",
    "intro_lesson_email.reminder.subject",
    "intro_lesson_email.catch_up.subject",
    "intro_lesson_email.unlocked.paragraph_primary",
    "intro_lesson_email.unlocked_final.paragraph_primary",
    "intro_lesson_email.waiting.paragraph_primary",
    "intro_lesson_email.reminder.paragraph_primary",
    "intro_lesson_email.catch_up.paragraph_primary",
    "intro_lesson_email.unlocked.paragraph_secondary",
    "intro_lesson_email.reminder.paragraph_secondary",
    "intro_lesson_email.catch_up.paragraph_secondary",
    "intro_lesson_email.cta_label",
    "intro_lesson_email.footer_note",
    "intro_lesson_email.group.unlocked.subject",
    "intro_lesson_email.group.reminder.subject",
    "intro_lesson_email.group.continue.subject",
    "intro_lesson_email.group.title",
    "intro_lesson_email.group.unlocked.paragraph_primary",
    "intro_lesson_email.group.reminder.paragraph_primary",
    "intro_lesson_email.group.continue.paragraph_primary",
    "intro_lesson_email.group.unlocked.paragraph_secondary",
    "intro_lesson_email.group.reminder.paragraph_secondary",
    "intro_lesson_email.group.continue.paragraph_secondary",
    "intro_lesson_email.group.course_line",
    "intro_lesson_email.group.more_courses.one",
    "intro_lesson_email.group.more_courses.many",
)

INTRO_START_EMAIL_TEXT_IDS: Final[tuple[str, ...]] = (
    "intro_start_email.course_card",
    "intro_start_email.course_card_teacher_only",
    "intro_start_email.cta_label",
    "intro_start_email.more_courses.two",
    "intro_start_email.more_courses.one",
    "intro_start_email.more_courses.none",
    "intro_start_email.footer_note",
    "intro_start_email.day_1.nyfiken.subject",
    "intro_start_email.day_1.nyfiken.paragraph_primary",
    "intro_start_email.day_1.medlem.subject",
    "intro_start_email.day_1.medlem.paragraph_primary",
    "intro_start_email.day_1.inbjuden.subject",
    "intro_start_email.day_1.inbjuden.paragraph_primary",
    "intro_start_email.day_1.inbjuden_utan_inbjudare.paragraph_primary",
    "intro_start_email.catch_up.nyfiken.subject",
    "intro_start_email.catch_up.nyfiken.paragraph_primary",
    "intro_start_email.catch_up.medlem.subject",
    "intro_start_email.catch_up.medlem.paragraph_primary",
    "intro_start_email.catch_up.inbjuden.subject",
    "intro_start_email.catch_up.inbjuden.paragraph_primary",
    "intro_start_email.catch_up.inbjuden_utan_inbjudare.paragraph_primary",
    "intro_start_email.day_4.subject",
    "intro_start_email.day_4.paragraph_primary",
)

_INTRO_EMAIL_TEXTS_BY_ID: Final[dict[str, dict[str, object]]] = {
    "intro_email.heading": {
        "template": "Hej {namn}",
        "interpolation_keys": ("namn",),
    },
    "intro_email.footer_signature": {
        "template": "Vänliga hälsningar\nRobin och Alex Ownerhjälm",
        "interpolation_keys": (),
    },
    "intro_email.unsubscribe_link_label": {
        "template": "Avsluta mejlen om introkurser",
        "interpolation_keys": (),
    },
    "email_unsubscribe.address.page_title": {
        "template": "Avregistrera mig från framtida mejl",
        "interpolation_keys": (),
    },
    "email_unsubscribe.address.confirm": {
        "template": (
            "Vill du avsluta framtida utskick från Aveli till den här adressen? "
            "Du får fortfarande diplombrev och mejl för att bekräfta din "
            "e-postadress eller återställa ditt lösenord."
        ),
        "interpolation_keys": (),
    },
    "email_unsubscribe.address.cta": {
        "template": "Avregistrera mig från framtida mejl",
        "interpolation_keys": (),
    },
    "email_unsubscribe.address.success": {
        "template": "Din e-postadress är nu avregistrerad från utskicken.",
        "interpolation_keys": (),
    },
    "email_unsubscribe.page_title": {
        "template": "Avsluta den här typen av mejl",
        "interpolation_keys": (),
    },
    "email_unsubscribe.confirm": {
        "template": (
            "Vill du sluta få den här typen av mejl från Aveli? Övriga "
            "mejl och dina inställningar för notiser i appen påverkas inte."
        ),
        "interpolation_keys": (),
    },
    "email_unsubscribe.cta": {
        "template": "Avsluta mejlen",
        "interpolation_keys": (),
    },
    "email_unsubscribe.success": {
        "template": (
            "Klart. Du har avslutat den här typen av mejl. Vill du ha dem "
            "igen kan du slå på dem i din profil under Notiser."
        ),
        "interpolation_keys": (),
    },
    "email_unsubscribe.invalid": {
        "template": (
            "Länken kunde inte användas. Du kan stänga av mejl i din profil "
            "under Notiser."
        ),
        "interpolation_keys": (),
    },
    "email_unsubscribe.unavailable": {
        "template": "Det gick inte att spara just nu. Försök igen om en stund.",
        "interpolation_keys": (),
    },
    "intro_lesson_email.unlocked.subject": {
        "template": "{kurs} – nästa lektion är öppen",
        "interpolation_keys": ("kurs",),
    },
    "intro_lesson_email.unlocked_final.subject": {
        "template": "{kurs} – sista lektionen är öppen",
        "interpolation_keys": ("kurs",),
    },
    "intro_lesson_email.reminder.subject": {
        "template": "{kurs} – din lektion väntar på dig",
        "interpolation_keys": ("kurs",),
    },
    "intro_lesson_email.catch_up.subject": {
        "template": "Fortsätt med {kurs}",
        "interpolation_keys": ("kurs",),
    },
    "intro_lesson_email.unlocked.paragraph_primary": {
        "template": "Nu är nästa lektion med {lärare} öppen för dig.",
        "interpolation_keys": ("lärare",),
    },
    "intro_lesson_email.unlocked_final.paragraph_primary": {
        "template": "Nu är den sista lektionen med {lärare} öppen för dig.",
        "interpolation_keys": ("lärare",),
    },
    # The data supplies the capitalized count word for the opening sentence.
    "intro_lesson_email.waiting.paragraph_primary": {
        "template": (
            "{Antal} lektioner med {lärare} väntar på dig. Du fortsätter med "
            "den som står på tur."
        ),
        "interpolation_keys": ("Antal", "lärare"),
    },
    "intro_lesson_email.reminder.paragraph_primary": {
        "template": (
            "Nästa lektion med {lärare} har varit öppen i några dagar och "
            "väntar på dig."
        ),
        "interpolation_keys": ("lärare",),
    },
    "intro_lesson_email.unlocked.paragraph_secondary": {
        "template": "Lektionen finns i appen, och du tar den när det passar dig.",
        "interpolation_keys": (),
    },
    "intro_lesson_email.reminder.paragraph_secondary": {
        "template": "Lektionen finns kvar i appen när det passar dig.",
        "interpolation_keys": (),
    },
    "intro_lesson_email.catch_up.paragraph_primary": {
        "template": "Du kan fortsätta din introkurs med {lärare}. En lektion väntar på dig.",
        "interpolation_keys": ("lärare",),
    },
    "intro_lesson_email.catch_up.paragraph_secondary": {
        "template": "Knappen tar dig till lektionen. Fortsätt när det passar dig.",
        "interpolation_keys": (),
    },
    "intro_lesson_email.cta_label": {
        "template": "Öppna lektionen",
        "interpolation_keys": (),
    },
    "intro_lesson_email.footer_note": {
        "template": (
            "Du får det här mejlet för att du har börjat en introkurs i Aveli. "
            "Du kan stänga av mejl om introkurser med länken nedan eller i din "
            "profil under Notiser."
        ),
        "interpolation_keys": (),
    },
    # Keep the heading, action label and footer consistent in grouped messages.
    "intro_lesson_email.group.unlocked.subject": {
        "template": "Nya lektioner är öppna i dina introkurser",
        "interpolation_keys": (),
    },
    "intro_lesson_email.group.reminder.subject": {
        "template": "Dina lektioner väntar på dig",
        "interpolation_keys": (),
    },
    "intro_lesson_email.group.title": {
        "template": "Dina introkurser",
        "interpolation_keys": (),
    },
    "intro_lesson_email.group.unlocked.paragraph_primary": {
        "template": "Nu är nästa lektion öppen i {antal} av dina introkurser.",
        "interpolation_keys": ("antal",),
    },
    "intro_lesson_email.group.reminder.paragraph_primary": {
        "template": (
            "Nästa lektion i {antal} av dina introkurser har varit öppen i några "
            "dagar och väntar på dig."
        ),
        "interpolation_keys": ("antal",),
    },
    "intro_lesson_email.group.unlocked.paragraph_secondary": {
        "template": "Lektionerna finns i appen, och du tar dem när det passar dig.",
        "interpolation_keys": (),
    },
    "intro_lesson_email.group.reminder.paragraph_secondary": {
        "template": "Lektionerna finns kvar i appen när det passar dig.",
        "interpolation_keys": (),
    },
    "intro_lesson_email.group.continue.subject": {
        "template": "Fortsätt med dina introkurser",
        "interpolation_keys": (),
    },
    "intro_lesson_email.group.continue.paragraph_primary": {
        "template": (
            "Du kan fortsätta {antal} av dina introkurser. En lektion väntar på "
            "dig i var och en."
        ),
        "interpolation_keys": ("antal",),
    },
    "intro_lesson_email.group.continue.paragraph_secondary": {
        "template": "Länkarna tar dig till lektionerna. Fortsätt när det passar dig.",
        "interpolation_keys": (),
    },
    "intro_lesson_email.group.course_line": {
        "template": "”{kurs}” med {lärare}: {lektion}",
        "interpolation_keys": ("kurs", "lärare", "lektion"),
    },
    "intro_lesson_email.group.more_courses.one": {
        "template": (
            "En lektion väntar också i en kurs till. Du hittar alla dina kurser "
            "under Mina kurser på din startsida."
        ),
        "interpolation_keys": (),
    },
    "intro_lesson_email.group.more_courses.many": {
        "template": (
            "Lektioner väntar också i {fler} kurser till. Du hittar alla dina "
            "kurser under Mina kurser på din startsida."
        ),
        "interpolation_keys": ("fler",),
    },
    # Use the number of active lessons for the course introduction.
    "intro_start_email.course_card": {
        "template": "Med {lärare} · {antal} lektioner",
        "interpolation_keys": ("lärare", "antal"),
    },
    "intro_start_email.course_card_teacher_only": {
        "template": "Med {lärare}",
        "interpolation_keys": ("lärare",),
    },
    "intro_start_email.cta_label": {
        "template": "Öppna kursen",
        "interpolation_keys": (),
    },
    "intro_start_email.more_courses.two": {
        "template": (
            "Du har också ”{kurs2}” och ”{kurs3}”. Du hittar alla dina kurser "
            "under Mina kurser på din startsida."
        ),
        "interpolation_keys": ("kurs2", "kurs3"),
    },
    "intro_start_email.more_courses.one": {
        "template": (
            "Du har också ”{kurs2}”. Du hittar alla dina kurser under Mina "
            "kurser på din startsida."
        ),
        "interpolation_keys": ("kurs2",),
    },
    "intro_start_email.more_courses.none": {
        "template": "Du hittar kursen under Mina kurser på din startsida.",
        "interpolation_keys": (),
    },
    "intro_start_email.footer_note": {
        "template": (
            "Du får det här mejlet för att du har introkurser i ditt konto i "
            "Aveli. Du kan stänga av mejl om introkurser med länken nedan eller "
            "i din profil under Notiser."
        ),
        "interpolation_keys": (),
    },
    "intro_start_email.day_1.nyfiken.subject": {
        "template": "Välkommen till Aveli – din första lektion är öppen",
        "interpolation_keys": (),
    },
    "intro_start_email.day_1.nyfiken.paragraph_primary": {
        "template": (
            "Välkommen till Aveli. Som Nyfiken har du introkurser från våra "
            "lärare i ditt konto. Du kan börja med ”{kurs}”, där första "
            "lektionen redan är öppen. De följande lektionerna öppnas en i taget."
        ),
        "interpolation_keys": ("kurs",),
    },
    "intro_start_email.day_1.medlem.subject": {
        "template": "Välkommen som medlem i Aveli",
        "interpolation_keys": (),
    },
    "intro_start_email.day_1.medlem.paragraph_primary": {
        "template": (
            "Välkommen som medlem i Aveli. Det här ingår i ditt medlemskap: "
            "obegränsat med live-lektioner, exklusivt extramaterial, repriser "
            "och deltagande i gruppchatten. I ditt konto finns också "
            "introkurser från våra lärare. Du kan börja med ”{kurs}”, där "
            "första lektionen redan är öppen. De följande lektionerna öppnas "
            "en i taget."
        ),
        "interpolation_keys": ("kurs",),
    },
    "intro_start_email.day_1.inbjuden.subject": {
        "template": "Din introkurs i Aveli är öppen",
        "interpolation_keys": (),
    },
    "intro_start_email.day_1.inbjuden.paragraph_primary": {
        "template": (
            "Välkommen till Aveli. Du kom hit genom en inbjudan från "
            "{inbjudare}, och i ditt konto finns introkursen ”{kurs}”. Den "
            "ingår i ditt medlemskap. Första lektionen är öppen, och de "
            "följande öppnas en i taget."
        ),
        "interpolation_keys": ("inbjudare", "kurs"),
    },
    "intro_start_email.day_1.inbjuden_utan_inbjudare.paragraph_primary": {
        "template": (
            "Välkommen till Aveli. I ditt konto finns introkursen ”{kurs}”, och "
            "den ingår i ditt medlemskap. Första lektionen är öppen, och de "
            "följande öppnas en i taget."
        ),
        "interpolation_keys": ("kurs",),
    },
    "intro_start_email.catch_up.nyfiken.subject": {
        "template": "Dina introkurser i Aveli väntar på dig",
        "interpolation_keys": (),
    },
    "intro_start_email.catch_up.nyfiken.paragraph_primary": {
        "template": (
            "Som Nyfiken har du introkurser från våra lärare i ditt konto. Du "
            "kan börja med ”{kurs}” när det passar dig. Första lektionen är "
            "öppen, och de följande öppnas en i taget."
        ),
        "interpolation_keys": ("kurs",),
    },
    "intro_start_email.catch_up.medlem.subject": {
        "template": "Det här ingår i ditt medlemskap i Aveli",
        "interpolation_keys": (),
    },
    "intro_start_email.catch_up.medlem.paragraph_primary": {
        "template": (
            "Vi vill påminna om vad som ingår i ditt medlemskap: obegränsat med "
            "live-lektioner, exklusivt extramaterial, repriser och deltagande i "
            "gruppchatten. I ditt konto finns också introkurser från våra "
            "lärare. Du kan börja med ”{kurs}” när det passar dig. Första "
            "lektionen är öppen."
        ),
        "interpolation_keys": ("kurs",),
    },
    "intro_start_email.catch_up.inbjuden.subject": {
        "template": "Din introkurs i Aveli väntar på dig",
        "interpolation_keys": (),
    },
    "intro_start_email.catch_up.inbjuden.paragraph_primary": {
        "template": (
            "Du kom till Aveli genom en inbjudan från {inbjudare}, och i ditt "
            "konto finns introkursen ”{kurs}”. Den ingår i ditt medlemskap, och "
            "du kan börja när det passar dig. Första lektionen är öppen, och de "
            "följande öppnas en i taget."
        ),
        "interpolation_keys": ("inbjudare", "kurs"),
    },
    "intro_start_email.catch_up.inbjuden_utan_inbjudare.paragraph_primary": {
        "template": (
            "I ditt konto i Aveli finns introkursen ”{kurs}”. Den ingår i ditt "
            "medlemskap, och du kan börja när det passar dig. Första lektionen "
            "är öppen, och de följande öppnas en i taget."
        ),
        "interpolation_keys": ("kurs",),
    },
    "intro_start_email.day_4.subject": {
        "template": "Har du hunnit titta på din introkurs?",
        "interpolation_keys": (),
    },
    "intro_start_email.day_4.paragraph_primary": {
        "template": (
            "”{kurs}” finns i ditt konto i Aveli, och första lektionen är "
            "öppen. Du kan titta när det passar dig."
        ),
        "interpolation_keys": ("kurs",),
    },
}

_INTRO_EMAIL_HEADING_TEXT_ID: Final[str] = "intro_email.heading"


TEACHER_OFFER_CAMPAIGN_EMAIL_TEXT_IDS: Final[tuple[str, ...]] = (
    "teacher_offer_campaign_email.recipient_greeting",
    "teacher_offer_campaign_email.footer_note",
    "teacher_offer_campaign_email.footer_signature",
)

_TEACHER_OFFER_CAMPAIGN_EMAIL_TEXTS_BY_ID: Final[dict[str, dict[str, object]]] = {
    "teacher_offer_campaign_email.recipient_greeting": {
        "template": "Hej {namn}",
        "interpolation_keys": ("namn",),
    },
    "teacher_offer_campaign_email.footer_note": {
        "template": (
            "Du får det här mejlet för att {lärare} har ett erbjudande till "
            "dig på Aveli. Du kan stänga av erbjudanden i din profil."
        ),
        "interpolation_keys": ("lärare",),
    },
    "teacher_offer_campaign_email.footer_signature": {
        "template": "Vänliga hälsningar\nAveli",
        "interpolation_keys": (),
    },
}


def resolve_teacher_offer_campaign_email_text(
    *,
    text_id: str,
    message_args: Mapping[str, str],
) -> str:
    try:
        entry = _TEACHER_OFFER_CAMPAIGN_EMAIL_TEXTS_BY_ID[text_id]
    except KeyError as exc:
        raise TextCatalogError(
            f"Unknown teacher offer campaign email text id: {text_id}"
        ) from exc

    required_keys = entry["interpolation_keys"]
    if not isinstance(required_keys, tuple):
        raise TextCatalogError(f"Invalid interpolation keys for text id: {text_id}")
    template = entry["template"]
    if not isinstance(template, str) or not template:
        raise TextCatalogError(f"Missing template for text id: {text_id}")

    values: dict[str, str] = {}
    for key in required_keys:
        value = message_args.get(key)
        normalized = str(value).strip() if value is not None else ""
        if not normalized:
            if (
                text_id == "teacher_offer_campaign_email.recipient_greeting"
                and key == "namn"
            ):
                return "Hej"
            raise TextCatalogError(f"Missing interpolation value: {text_id}:{key}")
        values[key] = normalized

    return template.format(**values)


MEMBERSHIP_PAYMENT_FAILED_EMAIL_TEXT_IDS: Final[tuple[str, ...]] = (
    "membership_payment_failed_email.subject",
    "membership_payment_failed_email.heading",
    "membership_payment_failed_email.paragraph_primary",
    "membership_payment_failed_email.paragraph_secondary",
    "membership_payment_failed_email.cta_label",
    "membership_payment_failed_email.portal_line",
    "membership_payment_failed_email.portal_link_label",
    "membership_payment_failed_email.support_line",
    "membership_payment_failed_email.footer_signature",
)

_MEMBERSHIP_PAYMENT_FAILED_EMAIL_HEADING_TEXT_ID: Final[str] = (
    "membership_payment_failed_email.heading"
)

_MEMBERSHIP_PAYMENT_FAILED_EMAIL_TEXTS_BY_ID: Final[dict[str, dict[str, object]]] = {
    "membership_payment_failed_email.subject": {
        "template": "Betalningen för ditt medlemskap gick inte igenom",
        "interpolation_keys": (),
    },
    "membership_payment_failed_email.heading": {
        "template": "Hej {namn}",
        "interpolation_keys": ("namn",),
    },
    "membership_payment_failed_email.paragraph_primary": {
        "template": (
            "Vi kunde inte dra betalningen på {belopp} för ditt medlemskap. "
            "Du har kvar din tillgång till Aveli fram till den {datum}."
        ),
        "interpolation_keys": ("belopp", "datum"),
    },
    "membership_payment_failed_email.paragraph_secondary": {
        "template": (
            "Betala fakturan med knappen nedan, så fortsätter medlemskapet som "
            "vanligt. På fakturasidan kan du också välja ett annat kort."
        ),
        "interpolation_keys": (),
    },
    "membership_payment_failed_email.cta_label": {
        "template": "Betala fakturan",
        "interpolation_keys": (),
    },
    "membership_payment_failed_email.portal_line": {
        "template": (
            "Vill du byta kort för kommande betalningar gör du det i "
            "kundportalen:"
        ),
        "interpolation_keys": (),
    },
    "membership_payment_failed_email.portal_link_label": {
        "template": "Logga in i kundportalen",
        "interpolation_keys": (),
    },
    "membership_payment_failed_email.support_line": {
        "template": "Har du frågor? Skriv till support@example.invalid.",
        "interpolation_keys": (),
    },
    "membership_payment_failed_email.footer_signature": {
        # Reuse the introductory email signature.
        "template": "Vänliga hälsningar\nRobin och Alex Ownerhjälm",
        "interpolation_keys": (),
    },
}


def resolve_membership_payment_failed_email_text(
    *,
    text_id: str,
    message_args: Mapping[str, str],
) -> str:
    """Resolve one registered field of the payment-failed letter (J6).

    Fail-closed like the other letters: an unknown id or a missing value
    raises `TextCatalogError`. The single exception is the heading without a
    display name, which is just `Hej`.
    """
    return _resolve_registered_template(
        _MEMBERSHIP_PAYMENT_FAILED_EMAIL_TEXTS_BY_ID,
        text_id=text_id,
        message_args=message_args,
        label="membership payment failed email",
        nameless_heading_text_id=_MEMBERSHIP_PAYMENT_FAILED_EMAIL_HEADING_TEXT_ID,
    )


INTRO_SELECTION_LOCK_TEXT_IDS: Final[tuple[str, ...]] = (
    "course.cta.blocked.active_intro_dated",
    "course.cta.blocked.active_intro_undated",
)

_INTRO_SELECTION_LOCK_TEXTS_BY_ID: Final[dict[str, dict[str, object]]] = {
    "course.cta.blocked.active_intro_dated": {
        "template": (
            "Du går redan {kurs}. Du kan välja en ny introduktionskurs när du "
            "har gått klart den, senast den {datum}."
        ),
        "interpolation_keys": ("kurs", "datum"),
    },
    "course.cta.blocked.active_intro_undated": {
        "template": (
            "Du går redan {kurs}. Du kan välja en ny introduktionskurs när du "
            "har gått klart den."
        ),
        "interpolation_keys": ("kurs",),
    },
}


def resolve_intro_selection_lock_text(
    *,
    text_id: str,
    message_args: Mapping[str, str],
) -> str:
    """Resolve the reason under a blocked intro course's button (J8)."""
    return _resolve_registered_template(
        _INTRO_SELECTION_LOCK_TEXTS_BY_ID,
        text_id=text_id,
        message_args=message_args,
        label="intro selection lock",
    )


_BUNDLE_CHECKOUT_TEXTS_BY_ID: Final[dict[str, dict[str, object]]] = {
    "commerce.bundle.checkout.already_owned": {
        "template": "Du har redan tillgång till kurserna i det här paketet. Du hittar dem under Mina kurser.",
        "interpolation_keys": (),
    },
    "commerce.bundle.checkout.access_review": {
        "template": "Din kursåtkomst behöver kontrolleras innan du kan köpa paketet. Inget nytt köp har startats. Kontakta support så hjälper vi dig.",
        "interpolation_keys": (),
    },
    "commerce.bundle.checkout.purchase_review": {
        "template": "Ditt tidigare paketköp behöver kontrolleras. Inget nytt köp har startats. Kontakta support så hjälper vi dig.",
        "interpolation_keys": (),
    },
    "commerce.bundle.checkout.delivery_pending": {
        "template": "Betalningen för ditt tidigare paketköp är registrerad, men kursåtkomsten är inte färdig. Betala inte igen. Kontakta support om kurserna inte visas under Mina kurser inom en stund.",
        "interpolation_keys": (),
    },
    "commerce.bundle.checkout.previous_version": {
        "template": "Du har köpt en tidigare version av {paket}. Paketets innehåll har ändrats. Inget nytt köp har startats. Kontakta support så hjälper vi dig.",
        "interpolation_keys": ("paket",),
    },
    "commerce.bundle.checkout.payment_processing": {
        "template": "Betalningen för ditt tidigare köp av det här paketet behandlas fortfarande. Du behöver inte betala igen. Syns kurserna inte under Mina kurser inom en stund, kontakta support.",
        "interpolation_keys": (),
    },
}

# Logical provenance required by the backend text catalog contract; bundle
# titles remain DB content and enter only as a declared interpolation value.
for _text_id, _entry in _BUNDLE_CHECKOUT_TEXTS_BY_ID.items():
    _entry.update(
        text_id=_text_id,
        domain="commerce",
        authority_class="backend_error_text",
        canonical_owner="backend_text_catalog",
        source_contract="contracts/backend_text_catalog_contract.md",
        surface_ids=("TXT-SURF-121",),
        language="sv-SE",
        value_status="contract_defined",
        forbidden_render_fields=("order_id", "bundle_id", "stripe_checkout_id", "error_code"),
        delivery_surface="POST /api/course-bundles/{bundle_id}/checkout-session",
        render_surface="checkout error message",
    )


def resolve_bundle_checkout_text(*, text_id: str, message_args: Mapping[str, str]) -> str:
    return _resolve_registered_template(
        _BUNDLE_CHECKOUT_TEXTS_BY_ID, text_id=text_id,
        message_args=message_args, label="bundle checkout",
    )


def _resolve_registered_template(
    registry: Mapping[str, Mapping[str, object]],
    *,
    text_id: str,
    message_args: Mapping[str, str],
    label: str,
    nameless_heading_text_id: str | None = None,
) -> str:
    try:
        entry = registry[text_id]
    except KeyError as exc:
        raise TextCatalogError(f"Unknown {label} text id: {text_id}") from exc

    required_keys = entry["interpolation_keys"]
    if not isinstance(required_keys, tuple):
        raise TextCatalogError(f"Invalid interpolation keys for text id: {text_id}")
    template = entry["template"]
    if not isinstance(template, str) or not template:
        raise TextCatalogError(f"Missing template for text id: {text_id}")

    values: dict[str, str] = {}
    for key in required_keys:
        value = message_args.get(key)
        normalized = str(value).strip() if value is not None else ""
        if not normalized:
            if text_id == nameless_heading_text_id and key == "namn":
                return "Hej"
            raise TextCatalogError(f"Missing interpolation value: {text_id}:{key}")
        values[key] = normalized

    return template.format(**values)


def get_bundle(bundle_id: str, locale: str) -> dict[str, object]:
    if locale != DEFAULT_LOCALE:
        raise TextCatalogError(f"Unsupported text catalog locale: {locale}")

    if bundle_id in _DPP_FIXED_BUNDLES:
        import copy
        return copy.deepcopy(_DPP_FIXED_BUNDLES[bundle_id])

    try:
        source_texts = _TEXTS_BY_BUNDLE[bundle_id]
        required_text_ids = _REQUIRED_TEXT_IDS_BY_BUNDLE[bundle_id]
    except KeyError as exc:
        raise TextCatalogError(f"Unknown text catalog bundle: {bundle_id}") from exc

    texts: dict[str, str] = {}
    for text_id in required_text_ids:
        value = source_texts.get(text_id)
        if not value:
            raise TextCatalogError(f"Missing text catalog value: {bundle_id}:{text_id}")
        texts[text_id] = value

    bundle: dict[str, object] = {
        "bundle_id": bundle_id,
        "locale": locale,
        "version": ("2026-10-30.dpp-m01-m03" if bundle_id in _DPP_TEXTS
                    else _PRO.BUNDLE_VERSION if bundle_id in _PRO.TEXTS
                    else _CONNECT.BUNDLE_VERSION if bundle_id in _CONNECT.TEXTS else CATALOG_VERSION),
        "texts": texts,
    }
    bundle["hash"] = _stable_hash(bundle)
    return bundle


def attach_text_bundles(
    response: Any,
    required_bundle_ids: list[str],
    locale: str,
) -> dict[str, Any]:
    payload = _response_payload(response)
    if "text_bundle" in payload:
        raise TextCatalogError("Singular text_bundle is not a valid response field")

    bundles = _required_bundles(required_bundle_ids, locale)
    payload["text_bundles"] = bundles
    _validate_cta_text_bundle_contract(payload, bundles)
    return payload


def get_parameterized_text_entry(text_id: str) -> Mapping[str, object]:
    try:
        return _PARAMETERIZED_TEXTS_BY_ID[text_id]
    except KeyError as exc:
        raise TextCatalogError(f"Unknown parameterized text id: {text_id}") from exc


def lesson_release_message_args(*, display_unlock_at: datetime) -> dict[str, datetime]:
    if not isinstance(display_unlock_at, datetime):
        raise TextCatalogError("Lesson release display_unlock_at is missing")
    return {"display_unlock_at": display_unlock_at}


def resolve_lesson_release_message(
    *,
    text_id: str,
    message_args: Mapping[str, Any],
) -> str:
    entry = get_parameterized_text_entry(text_id)
    required_keys = entry.get("interpolation_keys")
    if not isinstance(required_keys, tuple):
        raise TextCatalogError(f"Invalid interpolation keys for text id: {text_id}")
    for key in required_keys:
        if key not in message_args:
            raise TextCatalogError(f"Missing interpolation value: {text_id}:{key}")

    template = entry.get("template")
    if not isinstance(template, str) or not template:
        raise TextCatalogError(f"Missing template for text id: {text_id}")

    display_unlock_at = message_args.get("display_unlock_at")
    if not isinstance(display_unlock_at, datetime):
        raise TextCatalogError(
            f"Invalid interpolation value: {text_id}:display_unlock_at"
        )
    return template.format(
        display_unlock_at=_format_swedish_display_unlock_at(display_unlock_at)
    )


def resolve_live_lesson_email_text(
    *,
    text_id: str,
    message_args: Mapping[str, str],
) -> str:
    """Resolve one registered live-lesson email field from declared values.

    Fail-closed per `system_text_authority_contract.md` §1: a missing or blank
    interpolation value raises rather than rendering a hole — with one decided
    exception. The heading's `{namn}` may be absent (no display name on the
    profile), and the decided wording for that case is just `Hej`: no
    placeholder, no invented address.
    """
    try:
        entry = _LIVE_LESSON_EMAIL_TEXTS_BY_ID[text_id]
    except KeyError as exc:
        raise TextCatalogError(
            f"Unknown live lesson email text id: {text_id}"
        ) from exc

    required_keys = entry["interpolation_keys"]
    if not isinstance(required_keys, tuple):
        raise TextCatalogError(f"Invalid interpolation keys for text id: {text_id}")
    template = entry["template"]
    if not isinstance(template, str) or not template:
        raise TextCatalogError(f"Missing template for text id: {text_id}")

    values: dict[str, str] = {}
    for key in required_keys:
        value = message_args.get(key)
        normalized = str(value).strip() if value is not None else ""
        if not normalized:
            if text_id == _LIVE_LESSON_EMAIL_HEADING_TEXT_ID and key == "namn":
                return _LIVE_LESSON_EMAIL_NAMELESS_HEADING
            raise TextCatalogError(f"Missing interpolation value: {text_id}:{key}")
        values[key] = normalized

    return template.format(**values)


CREDENTIAL_EMAIL_TEXT_IDS: Final[tuple[str, ...]] = (
    "credential_email.subject",
    "credential_email.body",
    "credential_email.cta_label",
    "credential_email.body_before_badges",
    "credential_email.body_with_badges",
    "credential_email.cta_verify",
    "credential_email.cta_profile",
)

_CREDENTIAL_EMAIL_TEXTS_BY_ID: Final[dict[str, dict[str, object]]] = {
    "credential_email.subject": {
        "template": "Ditt diplom från Aveli",
        "interpolation_keys": (),
    },
    "credential_email.body": {
        "template": (
            "Hej!\n\n"
            "Du har klarat slutprovet i {familj} med alla rätt och uppfyllt utbildningens krav.\n\n"
            "    Diplomerad {titel}\n"
            "    Diplomnummer {nummer}\n"
            "    Utfärdat av Aveli den {datum}, provversion {version}\n"
            "    Examinator: {namn}\n\n"
            "Märket kan visas på din profil i Aveli om du vill.\n\n"
            "Hälsningar,\nAveli"
        ),
        "interpolation_keys": ("familj", "titel", "nummer", "datum", "version", "namn"),
    },
    "credential_email.cta_label": {
        "template": "Se din profil",
        "interpolation_keys": (),
    },
}

# Adopted surface_text_portable_v2 §7. The old body/CTA IDs above are retained
# for catalog compatibility only; new composition selects exactly one variant.
_CREDENTIAL_EMAIL_FACTS = (
    "Hej!\n\n"
    "Du har klarat slutprovet i {familj} med alla rätt och uppfyllt utbildningens krav.\n\n"
    "Diplomerad {titel}\n"
    "Diplomnummer {nummer}\n"
    "Utfärdat av Aveli den {datum}, provversion {version}\n"
    "Examinator: {namn}\n\n"
)
for _variant, _sentence in {
    "before_badges": (
        'Du kan kontrollera diplomet med diplomnumret. Du kan välja att visa diplommärket när märken blir tillgängliga '
        'i din profil.'
    ),
    "with_badges": (
        'Du kan välja att visa diplommärket under Märken i din '
        'profil. Ditt val styr också om ditt namn visas när någon '
        'kontrollerar diplomnumret.'
    ),
}.items():
    _CREDENTIAL_EMAIL_TEXTS_BY_ID[f"credential_email.body_{_variant}"] = {
        "template": _CREDENTIAL_EMAIL_FACTS + _sentence + "\n\nHälsningar,\nAveli",
        "interpolation_keys": ("familj", "titel", "nummer", "datum", "version", "namn"),
    }
_CREDENTIAL_EMAIL_TEXTS_BY_ID.update({
    "credential_email.cta_verify": {"template": "Kontrollera diplomet", "interpolation_keys": ()},
    "credential_email.cta_profile": {"template": "Se din profil", "interpolation_keys": ()},
})


def credential_email_render_revision(*, badges_available: bool) -> str:
    """Versioned renderer and exact selected catalog revision for a frozen letter."""
    import hashlib
    import json

    variant = "with_badges" if badges_available else "before_badges"
    cta = "profile" if badges_available else "verify"
    selected = {
        key: _CREDENTIAL_EMAIL_TEXTS_BY_ID[key]
        for key in (
            "credential_email.subject",
            f"credential_email.body_{variant}",
            f"credential_email.cta_{cta}",
        )
    }
    digest = hashlib.sha256(
        json.dumps(selected, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return f"credential.email.v1:renderer2:{variant}:{digest}"


def resolve_credential_email_text(
    *,
    text_id: str,
    message_args: Mapping[str, str],
) -> str:
    """Resolve one registered diploma-letter field. Fail-closed: every key is required."""
    try:
        entry = _CREDENTIAL_EMAIL_TEXTS_BY_ID[text_id]
    except KeyError as exc:
        raise TextCatalogError(f"Unknown credential email text id: {text_id}") from exc

    required_keys = entry["interpolation_keys"]
    if not isinstance(required_keys, tuple):
        raise TextCatalogError(f"Invalid interpolation keys for text id: {text_id}")
    template = entry["template"]
    if not isinstance(template, str) or not template:
        raise TextCatalogError(f"Missing template for text id: {text_id}")

    values: dict[str, str] = {}
    for key in required_keys:
        value = message_args.get(key)
        normalized = str(value).strip() if value is not None else ""
        if not normalized:
            raise TextCatalogError(f"Missing interpolation value: {text_id}:{key}")
        values[key] = normalized

    return template.format(**values)


def resolve_intro_offer_email_text(
    *,
    text_id: str,
    message_args: Mapping[str, str],
) -> str:
    """Resolve one registered intro-offer email field from declared values.

    Fail-closed like `resolve_live_lesson_email_text`, with the same single
    decided exception: the heading's `{namn}` may be absent (no display name
    on the profile), and the wording for that case is just `Hej`.
    """
    try:
        entry = _INTRO_OFFER_EMAIL_TEXTS_BY_ID[text_id]
    except KeyError as exc:
        raise TextCatalogError(
            f"Unknown intro offer email text id: {text_id}"
        ) from exc

    required_keys = entry["interpolation_keys"]
    if not isinstance(required_keys, tuple):
        raise TextCatalogError(f"Invalid interpolation keys for text id: {text_id}")
    template = entry["template"]
    if not isinstance(template, str) or not template:
        raise TextCatalogError(f"Missing template for text id: {text_id}")

    values: dict[str, str] = {}
    for key in required_keys:
        value = message_args.get(key)
        normalized = str(value).strip() if value is not None else ""
        if not normalized:
            if text_id == _INTRO_OFFER_EMAIL_HEADING_TEXT_ID and key == "namn":
                return _LIVE_LESSON_EMAIL_NAMELESS_HEADING
            raise TextCatalogError(f"Missing interpolation value: {text_id}:{key}")
        values[key] = normalized

    return template.format(**values)


def resolve_intro_email_text(
    *,
    text_id: str,
    message_args: Mapping[str, str],
) -> str:
    try:
        entry = _INTRO_EMAIL_TEXTS_BY_ID[text_id]
    except KeyError as exc:
        raise TextCatalogError(f"Unknown intro email text id: {text_id}") from exc

    required_keys = entry["interpolation_keys"]
    if not isinstance(required_keys, tuple):
        raise TextCatalogError(f"Invalid interpolation keys for text id: {text_id}")
    template = entry["template"]
    if not isinstance(template, str) or not template:
        raise TextCatalogError(f"Missing template for text id: {text_id}")

    values: dict[str, str] = {}
    for key in required_keys:
        value = message_args.get(key)
        normalized = str(value).strip() if value is not None else ""
        if not normalized:
            if text_id == _INTRO_EMAIL_HEADING_TEXT_ID and key == "namn":
                return _LIVE_LESSON_EMAIL_NAMELESS_HEADING
            raise TextCatalogError(f"Missing interpolation value: {text_id}:{key}")
        values[key] = normalized

    return template.format(**values)


def _response_payload(response: Any) -> dict[str, Any]:
    if hasattr(response, "model_dump"):
        return response.model_dump(mode="json")
    if isinstance(response, Mapping):
        return dict(response)
    raise TextCatalogError("Text bundle response cannot be serialized")


def _format_swedish_display_unlock_at(display_unlock_at: datetime) -> str:
    month_index = display_unlock_at.month - 1
    try:
        month = _SWEDISH_MONTHS[month_index]
    except IndexError as exc:
        raise TextCatalogError("Invalid display_unlock_at month") from exc
    hour = display_unlock_at.hour
    minute = display_unlock_at.minute
    return f"{display_unlock_at.day} {month} klockan {hour:02d}:{minute:02d}"


def _required_bundles(bundle_ids: list[str], locale: str) -> list[dict[str, object]]:
    seen: set[tuple[str, str]] = set()
    bundles: list[dict[str, object]] = []
    for bundle_id in bundle_ids:
        bundle = get_bundle(bundle_id, locale)
        key = _bundle_key(bundle)
        if key in seen:
            raise TextCatalogError(
                f"Duplicate text bundle requested: {bundle_id}:{locale}"
            )
        seen.add(key)
        bundles.append(bundle)
    return bundles


def _bundle_key(bundle: Mapping[str, object]) -> tuple[str, str]:
    bundle_id = bundle.get("bundle_id")
    locale = bundle.get("locale")
    if not isinstance(bundle_id, str) or not isinstance(locale, str):
        raise TextCatalogError("Text bundle identity is incomplete")
    return bundle_id, locale


def _validate_cta_text_bundle_contract(
    payload: dict[str, Any],
    bundles: Sequence[Mapping[str, object]],
) -> None:
    cta = payload.get("cta")
    if cta is None:
        return
    if not isinstance(cta, dict):
        raise TextCatalogError("CTA payload must be an object")

    cta.pop("label", None)
    text_id = cta.get("text_id")
    if text_id is None:
        text_id = _cta_text_id_for_payload(payload, cta)
        cta["text_id"] = text_id
    if not isinstance(text_id, str) or not text_id:
        raise TextCatalogError("CTA text_id is missing")

    if not _bundle_contains_text_id(bundles, text_id):
        raise TextCatalogError(f"CTA text_id has no text bundle value: {text_id}")

    secondary = cta.get("secondary")
    if secondary is not None:
        if not isinstance(secondary, dict):
            raise TextCatalogError("Secondary CTA payload must be an object")
        secondary.pop("label", None)
        secondary_text_id = secondary.get("text_id")
        if not isinstance(secondary_text_id, str) or not secondary_text_id:
            raise TextCatalogError("Secondary CTA text_id is missing")
        if not _bundle_contains_text_id(bundles, secondary_text_id):
            raise TextCatalogError(
                f"Secondary CTA text_id has no text bundle value: {secondary_text_id}"
            )


def _cta_text_id_for_payload(payload: Mapping[str, Any], cta: Mapping[str, Any]) -> str:
    cta_type = cta.get("type")
    if not isinstance(cta_type, str):
        raise TextCatalogError("CTA type is missing")

    if "course" in payload:
        text_ids = _COURSE_CTA_TEXT_ID_BY_TYPE
    elif "lesson" in payload:
        text_ids = _LESSON_CTA_TEXT_ID_BY_TYPE
    else:
        raise TextCatalogError("CTA surface is missing")

    try:
        return text_ids[cta_type]
    except KeyError as exc:
        raise TextCatalogError(f"Unknown CTA type: {cta_type}") from exc


def _bundle_contains_text_id(
    bundles: Sequence[Mapping[str, object]],
    text_id: str,
) -> bool:
    for bundle in bundles:
        texts = bundle.get("texts")
        if isinstance(texts, Mapping) and text_id in texts:
            return True
    return False


def _stable_hash(bundle: dict[str, object]) -> str:
    encoded = json.dumps(
        bundle,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


ASSESSMENT_NOTICE_TEXTS = {
    "assessment.teacher_notice.empty_lesson.subject": {
        "template": "En lektion i {kurs} saknar innehåll",
        "interpolation_keys": ("kurs",),
    },
    "assessment.teacher_notice.empty_lesson.body": {
        "template": "Hej!\n"
        "\n"
        "Lektionen ”{lektion}” i ”{kurs}” saknar "
        "innehåll och ingår i en publicerad "
        "provversions lektionsmängd. Lektionen "
        "visas som ett hinder inför provet för "
        "elever som saknar ett registrerat "
        "lektionsavslut.\n"
        "\n"
        "Öppna kursen i Studio och lägg till det "
        "innehåll som saknas. Om lektionen inte "
        "ska vara kvar kan du ta bort den. Då "
        "stängs publicerade provversioner som "
        "använder lektionen. Prov som ska finnas "
        "kvar behöver en ny version. Ett delprov "
        "direkt efter den borttagna lektionen "
        "upphör.\n"
        "\n"
        "Hälsningar,\n"
        "Aveli",
        "interpolation_keys": ("kurs", "lektion"),
    },
    "assessment.teacher_notice.version_retired.subject": {
        "template": "Version {n} av provet i {kurs} är " "stängd",
        "interpolation_keys": ("kurs", "n"),
    },
    "assessment.teacher_notice.version_retired.body": {
        "template": "Hej!\n"
        "\n"
        "Lektionen ”{lektion}” i ”{kurs}” har "
        "tagits bort. Därför har version {n} av "
        "provet stängts. Elever kan inte starta "
        "nya försök på den versionen.\n"
        "\n"
        "Om det gäller ett slutprov har även "
        "pågående försök på versionen avslutats "
        "utan rättning eller ny väntetid. Redan "
        "inlämnade provresultat och utfärdade "
        "diplom finns kvar.\n"
        "\n"
        "Öppna Studio. För prov som ska finnas "
        "kvar behöver du skapa en ny version, "
        "granska och godkänna varje fråga på "
        "nytt. En ny slutprovsversion behöver "
        "också godkännas av Aveli innan du "
        "publicerar den. Ett delprov direkt "
        "efter den borttagna lektionen upphör "
        "och ska inte publiceras igen.\n"
        "\n"
        "Hälsningar,\n"
        "Aveli",
        "interpolation_keys": ("kurs", "lektion", "n"),
    },
    "assessment.review_notice.requested.subject": {
        "template": "Slutprovet i {familj} har skickats till " "granskning",
        "interpolation_keys": ("familj",),
    },
    "assessment.review_notice.requested.body": {
        "template": "Hej Owner!\n"
        "\n"
        "Den {handelse_tid} skickade familjeläraren "
        "version {version} av slutprovet i "
        "”{familj}” till dig för granskning. Den "
        "inskickade revisionen låstes då för "
        "ändringar.\n"
        "\n"
        "Öppna granskningsärendet för att se det "
        "aktuella läget och underlaget:\n"
        "{url}\n"
        "\n"
        "Hälsningar,\n"
        "Aveli",
        "interpolation_keys": ("familj", "version", "handelse_tid", "url"),
    },
    "assessment.review_notice.withdrawn.subject": {
        "template": "Granskningsärendet för slutprovet i " "{familj} har tagits tillbaka",
        "interpolation_keys": ("familj",),
    },
    "assessment.review_notice.withdrawn.body": {
        "template": "Hej Owner!\n"
        "\n"
        "Den {handelse_tid} tog familjeläraren "
        "tillbaka den inskickade revisionen av version "
        "{version} av slutprovet i ”{familj}”. Den "
        "insändningen kan inte längre godkännas. "
        "Läraren behöver skicka in versionen igen "
        "efter sin redigering.\n"
        "\n"
        "Öppna granskningsärendet för att se det "
        "aktuella läget:\n"
        "{url}\n"
        "\n"
        "Hälsningar,\n"
        "Aveli",
        "interpolation_keys": ("familj", "version", "handelse_tid", "url"),
    },
    "assessment.review_notice.approved.subject": {
        "template": "Din inskickade slutprovsversion i {familj} har " "godkänts",
        "interpolation_keys": ("familj",),
    },
    "assessment.review_notice.approved.body": {
        "template": "Hej!\n"
        "\n"
        "Den {handelse_tid} godkände Owner den "
        "inskickade revisionen av version {version} av "
        "slutprovet i ”{familj}”.\n"
        "\n"
        "Du publicerar själv samma oförändrade revision "
        "när alla publiceringsvillkor är uppfyllda. "
        "Öppna provversionen i Studio för att "
        "kontrollera det aktuella läget:\n"
        "{url}\n"
        "\n"
        "Hälsningar,\n"
        "Aveli",
        "interpolation_keys": ("familj", "version", "handelse_tid", "url"),
    },
    "assessment.review_notice.returned.subject": {
        "template": "Din slutprovsversion i {familj} har lämnats " "tillbaka",
        "interpolation_keys": ("familj",),
    },
    "assessment.review_notice.returned.body": {
        "template": "Hej!\n"
        "\n"
        "Den {handelse_tid} lämnade Owner tillbaka den "
        "inskickade revisionen av version {version} av "
        "slutprovet i ”{familj}” med en kommentar.\n"
        "\n"
        "Läs kommentaren i Studio. Versionen behöver "
        "skickas in igen efter dina ändringar. Ett "
        "tidigare granskningsgodkännande för denna "
        "insändning gäller inte längre.\n"
        "\n"
        "Öppna provversionen för att se kommentaren och "
        "det aktuella läget:\n"
        "{url}\n"
        "\n"
        "Hälsningar,\n"
        "Aveli",
        "interpolation_keys": ("familj", "version", "handelse_tid", "url"),
    },
    "assessment.review_notice.invalidated.subject": {
        "template": "Granskningsunderlaget för slutprovet i " "{familj} har ändrats",
        "interpolation_keys": ("familj",),
    },
    "assessment.review_notice.invalidated.body": {
        "template": "Hej!\n"
        "\n"
        "Den {handelse_tid} registrerades en ändring "
        "i det underlag som den inskickade "
        "revisionen av version {version} av "
        "slutprovet i ”{familj}” bygger på.\n"
        "\n"
        "Den insändningen kan inte längre användas "
        "för godkännande eller publicering. Ett "
        "tidigare granskningsgodkännande för "
        "insändningen gäller inte längre. Läraren "
        "behöver kontrollera underlaget och skicka "
        "in versionen igen.\n"
        "\n"
        "Öppna ärendet för att se det aktuella "
        "läget:\n"
        "{url}\n"
        "\n"
        "Hälsningar,\n"
        "Aveli",
        "interpolation_keys": ("familj", "version", "handelse_tid", "url"),
    },
    "assessment.review_notice.requested.cta": {"template": "Öppna granskningsärendet", "interpolation_keys": ()},
    "assessment.review_notice.withdrawn.cta": {"template": "Öppna granskningsärendet", "interpolation_keys": ()},
    "assessment.review_notice.approved.cta": {"template": "Öppna provversionen i Studio", "interpolation_keys": ()},
    "assessment.review_notice.returned.cta": {"template": "Öppna provversionen i Studio", "interpolation_keys": ()},
    "assessment.review_notice.invalidated.cta": {"template": "Öppna ärendet", "interpolation_keys": ()},
}


def resolve_assessment_notice_text(*, text_id: str, message_args: Mapping[str, str]) -> str:
    try:
        entry = ASSESSMENT_NOTICE_TEXTS[text_id]
    except KeyError as exc:
        raise TextCatalogError(f"Unknown assessment notice text: {text_id}") from exc
    values = {}
    for key in entry["interpolation_keys"]:
        value = message_args.get(key)
        if value is None or not str(value).strip():
            raise TextCatalogError(f"Missing interpolation value: {text_id}:{key}")
        values[key] = str(value)
    return entry["template"].format(**values)


def assessment_notice_render_revision(*, event_type: str, review: bool) -> str:
    prefix = "assessment.review_notice" if review else "assessment.teacher_notice"
    selected = {k: v for k, v in ASSESSMENT_NOTICE_TEXTS.items() if k.startswith(f"{prefix}.{event_type}.")}
    if not selected:
        raise TextCatalogError("Unknown assessment notice event")
    digest = hashlib.sha256(json.dumps(selected, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return f"{prefix}.v1:renderer1:{event_type}:{digest}"


def practice_text(text_id: str, **params: str | int) -> str:
    from string import Formatter
    values = {v[text_id] for v in _DPP_TEXTS.values() if text_id in v}
    if len(values) != 1:
        raise TextCatalogError("Unknown or ambiguous practice text")
    value = values.pop()
    fields = {name for _, name, _, _ in Formatter().parse(value) if name is not None}
    if fields != set(params):
        raise TextCatalogError("Practice interpolation fields differ")
    if any(type(v) not in (str, int) for v in params.values()):
        raise TextCatalogError("Invalid practice interpolation")
    return value.format(**params)


def practice_text_bundles(*, recipient: bool = False) -> list[dict[str, object]]:
    return [get_bundle("practice.recipient.v1" if recipient else "practice.member.v1", DEFAULT_LOCALE)]


def practice_bootstrap_bundle() -> dict[str, object]:
    texts = {k: v for values in _DPP_TEXTS.values() for k, v in values.items() if k.startswith("practice.bootstrap.")}
    if len(texts) != 25:
        raise TextCatalogError("Practice public allowlist mismatch")
    bundle = {"bundle_id": "practice.presentation.v1", "locale": DEFAULT_LOCALE,
              "version": "2026-10-30.dpp-m01-m03", "texts": texts}
    bundle["hash"] = _stable_hash(bundle)
    return bundle


def pro_text(text_id: str) -> str:
    values = {v[text_id] for v in _PRO.TEXTS.values() if text_id in v}
    if len(values) != 1:
        raise TextCatalogError("Unknown or ambiguous pro text")
    return values.pop()


def pro_text_bundles(*, operator: bool = False) -> list[dict[str, object]]:
    return [get_bundle(_PRO.OPERATOR_BUNDLE_ID if operator else _PRO.MEMBER_BUNDLE_ID, DEFAULT_LOCALE)]


def pro_bootstrap_bundle() -> dict[str, object]:
    bundles = []
    for bundle_id, prefix in ((_PRO.MEMBER_BUNDLE_ID, "pro.bootstrap.member."),
                              (_PRO.OPERATOR_BUNDLE_ID, "pro.bootstrap.operator.")):
        texts = {prefix + k: _PRO.TEXTS[bundle_id][prefix + k] for k in _PRO.BOOTSTRAP_IDS}
        bundle = {"bundle_id": bundle_id, "locale": DEFAULT_LOCALE, "version": _PRO.BUNDLE_VERSION, "texts": texts}
        bundle["hash"] = _stable_hash(bundle)
        bundles.append(bundle)
    payload = {"catalog_id": "pro", "locale": DEFAULT_LOCALE, "version": _PRO.BUNDLE_VERSION, "text_bundles": bundles}
    payload["hash"] = _stable_hash(payload)
    return payload


def pro_lighting_blockers() -> tuple[str, ...]:
    return tuple(sorted(_PRO.P10A_PENDING))


def connect_text(text_id: str) -> str | None:
    values = {v[text_id] for v in _CONNECT.TEXTS.values() if text_id in v}
    if len(values) != 1:
        raise TextCatalogError("Unknown or ambiguous connect text")
    if text_id in _CONNECT.P10A_PENDING:
        return None
    return values.pop()


def connect_text_bundles(*, operator: bool = False) -> list[dict[str, object]]:
    return [get_bundle(_CONNECT.OPERATOR_BUNDLE_ID if operator else _CONNECT.MEMBER_BUNDLE_ID, DEFAULT_LOCALE)]


def connect_bootstrap_bundle() -> dict[str, object]:
    bundles = []
    for bundle_id, prefix in ((_CONNECT.MEMBER_BUNDLE_ID, "connect.bootstrap.member."),
                              (_CONNECT.OPERATOR_BUNDLE_ID, "connect.bootstrap.operator.")):
        texts = {prefix + k: _CONNECT.TEXTS[bundle_id][prefix + k] for k in _CONNECT.BOOTSTRAP_IDS}
        bundle = {"bundle_id": bundle_id, "locale": DEFAULT_LOCALE, "version": _CONNECT.BUNDLE_VERSION, "texts": texts}
        bundle["hash"] = _stable_hash(bundle)
        bundles.append(bundle)
    payload = {"catalog_id": "connect", "locale": DEFAULT_LOCALE, "version": _CONNECT.BUNDLE_VERSION, "text_bundles": bundles}
    payload["hash"] = _stable_hash(payload)
    return payload


def connect_lighting_blockers() -> tuple[str, ...]:
    return tuple(sorted(_CONNECT.P10A_PENDING))
