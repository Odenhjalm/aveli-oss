"""DPC01 identity retention: POST refers to the exact presentation GET delivered."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from app.services import profile_notice_presentation_service as service
from app.services import text_catalog_service as catalog


class NoticePresentationTests(unittest.TestCase):
    def test_old_presentation_resolves_after_posture_changes(self):
        before = service.read_payload(active=False)
        after = service.read_payload(active=True)
        self.assertNotEqual(before["notice_text_version"], after["notice_text_version"])
        self.assertEqual(before["notice_version"], after["notice_version"])
        submitted = service.resolve(before["notice_text_version"])
        self.assertEqual(submitted["title"], before["title"])
        self.assertEqual(submitted["body"], before["body"])
        self.assertEqual(submitted["variant"], "pre_activation")

    def test_later_catalog_edit_cannot_change_a_retained_identity(self):
        before = service.current(active=False)
        texts = catalog._TEXTS_BY_BUNDLE[catalog.PROFILE_WINDOW_BUNDLE_ID]
        with patch.dict(texts, {"profile_window.notice.body": "Later wording"}):
            self.assertEqual(service.resolve(before["notice_text_version"]), before)

    def test_mutating_retained_words_fails_instead_of_rehashing(self):
        version = service.CURRENT_TEXT_VERSIONS[False]
        broken = deepcopy(catalog.PROFILE_WINDOW_NOTICE_PRESENTATIONS[version])
        broken["body"] += " changed"
        with patch.dict(catalog.PROFILE_WINDOW_NOTICE_PRESENTATIONS, {version: broken}):
            with self.assertRaises(catalog.TextCatalogError):
                service.resolve(version)

    def test_both_catalog_variants_and_email_have_the_ratified_words(self):
        texts = catalog.get_bundle(
            catalog.PROFILE_WINDOW_BUNDLE_ID, catalog.DEFAULT_LOCALE
        )["texts"]
        for active in (False, True):
            record = service.current(active=active)
            self.assertEqual(record["title"], texts[record["title_id"]])
            self.assertEqual(record["body"], texts[record["body_id"]])
            letter = service.email_texts(record["notice_text_version"])
            self.assertEqual(
                letter["text_body"].split("\n\n"),
                [record["greeting"], record["body"], record["signature"]],
            )
            self.assertEqual(letter["subject"], record["subject"])
            self.assertEqual(
                len(service.read_payload(active=active)["text_bundles"][0]["texts"]), 2
            )

    def test_unknown_is_not_information_and_obsolete_revision_retains_its_version(self):
        self.assertIsNone(service.resolve("unknown"))
        self.assertIsNone(service.resolve(None))
        historical = dict(service.current(active=False), notice_version=0)
        historical.pop("notice_text_version")
        with patch.dict(
            catalog.PROFILE_WINDOW_NOTICE_PRESENTATIONS, {"retained-v0": historical}
        ):
            self.assertEqual(service.resolve("retained-v0")["notice_version"], 0)


if __name__ == "__main__":
    unittest.main()
