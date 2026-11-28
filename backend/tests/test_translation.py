"""Tests for Kannada translation preparation and protected facts."""

import os
import unittest
from unittest.mock import AsyncMock, patch

from app.services.translation import TranslationError, translate_incident


def sample_incident():
    return {
        "id": "sample-report-id",
        "category": "uncertain",
        "ai_summary": "Smoke-like haze is visible; the cause is unclear.",
        "confidence": 0.35,
        "needs_human_review": True,
        "latitude": 12.9716,
        "longitude": 77.5946,
        "address": None,
        "witness_answers": {"saw_fire": "not sure"},
    }


class TranslationTests(unittest.IsolatedAsyncioTestCase):
    async def test_mock_mode_does_not_claim_to_translate(self):
        with patch.dict(os.environ, {"TRANSLATION_MODE": "mock"}):
            result = await translate_incident(sample_incident())

        self.assertEqual(result["mode"], "mock")
        self.assertEqual(result["status"], "mock_untranslated")
        self.assertIsNone(result["kannada_call_script"])
        self.assertEqual(result["original"]["id"], "sample-report-id")

    async def test_provider_failure_is_reported_without_fabricated_translation(self):
        with (
            patch.dict(os.environ, {"TRANSLATION_MODE": "google"}),
            patch(
                "app.services.translation._google_translate",
                new=AsyncMock(side_effect=TranslationError("provider unavailable")),
            ),
        ):
            with self.assertRaises(TranslationError):
                await translate_incident(sample_incident())

    async def test_translated_result_preserves_id_category_and_coordinates(self):
        translated_with_markers = (
            "ಕನ್ನಡ ವರದಿ NRKFACT000END NRKFACT001END "
            "NRKFACT002END NRKFACT003END"
        )
        with (
            patch.dict(os.environ, {"TRANSLATION_MODE": "google"}),
            patch(
                "app.services.translation._google_translate",
                new=AsyncMock(return_value=translated_with_markers),
            ),
        ):
            result = await translate_incident(sample_incident())

        self.assertIn("sample-report-id", result["kannada_call_script"])
        self.assertIn("uncertain", result["kannada_call_script"])
        self.assertIn("12.9716", result["kannada_call_script"])
        self.assertIn("77.5946", result["kannada_call_script"])
        self.assertEqual(result["original"]["category"], "uncertain")

    async def test_missing_protected_fact_fails_validation(self):
        with (
            patch.dict(os.environ, {"TRANSLATION_MODE": "google"}),
            patch(
                "app.services.translation._google_translate",
                new=AsyncMock(return_value="ಕನ್ನಡ ವರದಿ"),
            ),
        ):
            with self.assertRaises(TranslationError):
                await translate_incident(sample_incident())


if __name__ == "__main__":
    unittest.main()
