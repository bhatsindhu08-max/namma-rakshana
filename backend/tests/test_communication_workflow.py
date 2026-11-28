"""Tests that localization/audio failures are recorded without losing reports."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.db import database
from app.models.incident import IncidentCreate
from app.services.incidents import create_incident, get_incident
from app.services.communication_workflow import (
    prepare_kannada_audio,
)
from app.services.speech import TTSError
from app.services.translation import TranslationError


class CommunicationWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_path = database.DATABASE_PATH
        database.DATABASE_PATH = Path(self.temp_dir.name) / "workflow.db"
        database.initialize_database()
        self.report = create_incident(
            IncidentCreate(
                category="uncertain",
                ai_summary="Report for a workflow failure test.",
                latitude=None,
                longitude=None,
            )
        )

    async def asyncTearDown(self):
        database.DATABASE_PATH = self.original_path
        self.temp_dir.cleanup()

    async def test_translation_failure_is_recorded_and_incident_remains(self):
        with patch(
            "app.services.communication_workflow.translate_incident",
            new=AsyncMock(side_effect=TranslationError("provider failed")),
        ):
            state = await prepare_kannada_audio(self.report["id"])

        self.assertEqual(state["translation_status"], "failed")
        self.assertEqual(state["tts_status"], "not_started")
        self.assertIsNotNone(get_incident(self.report["id"]))

    async def test_tts_failure_is_recorded_after_successful_translation(self):
        translated = {
            "status": "translated",
            "kannada_call_script": "ಕನ್ನಡ ಪರೀಕ್ಷಾ ಸಂದೇಶ",
        }
        with (
            patch(
                "app.services.communication_workflow.translate_incident",
                new=AsyncMock(return_value=translated),
            ),
            patch(
                "app.services.communication_workflow.generate_kannada_audio",
                new=AsyncMock(side_effect=TTSError("provider failed")),
            ),
        ):
            state = await prepare_kannada_audio(self.report["id"])

        self.assertEqual(state["translation_status"], "translated")
        self.assertEqual(state["tts_status"], "failed")
        self.assertIn("Kannada audio generation failed", state["tts_error"])
        self.assertEqual(state["kannada_script"], translated["kannada_call_script"])
        self.assertIsNotNone(get_incident(self.report["id"]))

    async def test_mock_translation_stops_before_tts(self):
        with patch(
            "app.services.communication_workflow.translate_incident",
            new=AsyncMock(
                return_value={"status": "mock_untranslated", "mode": "mock"}
            ),
        ), patch(
            "app.services.communication_workflow.generate_kannada_audio",
            new=AsyncMock(),
        ) as generate_audio:
            state = await prepare_kannada_audio(self.report["id"])

        self.assertEqual(state["translation_status"], "mock_untranslated")
        self.assertEqual(state["tts_status"], "not_started")
        generate_audio.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
