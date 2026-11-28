"""Tests for secure TTS file generation and provider failures."""

import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from app.services.google_auth import GoogleCredentialsUnavailable
from app.services.speech import TTSError, generate_kannada_audio


class SpeechTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.audio_directory = Path(self.temp_dir.name) / "private-audio"
        self.directory_patch = patch(
            "app.services.speech.AUDIO_DIRECTORY", self.audio_directory
        )
        self.directory_patch.start()

    async def asyncTearDown(self):
        self.directory_patch.stop()
        self.temp_dir.cleanup()

    async def test_mock_creates_labeled_silent_wav_not_fake_speech(self):
        with patch.dict(os.environ, {"TTS_MODE": "mock"}):
            result = await generate_kannada_audio("A real incident script", "report-id")

        path = Path(result["path"])
        with wave.open(str(path), "rb") as audio:
            self.assertEqual(audio.getnchannels(), 1)
            self.assertEqual(audio.getframerate(), 8000)
            self.assertEqual(audio.getnframes(), 8000)
        self.assertEqual(result["mode"], "mock")
        self.assertFalse(result["contains_speech"])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    async def test_empty_script_is_rejected(self):
        with patch.dict(os.environ, {"TTS_MODE": "mock"}):
            with self.assertRaises(TTSError):
                await generate_kannada_audio("  ", "report-id")

    async def test_google_mode_rejects_non_kannada_voice(self):
        with (
            patch.dict(
                os.environ,
                {"TTS_MODE": "google", "TTS_VOICE": "en-US-Standard-A"},
            ),
            patch(
                "app.services.speech.get_google_access_token",
                side_effect=GoogleCredentialsUnavailable("missing"),
            ),
        ):
            with self.assertRaisesRegex(TTSError, "voice must be Kannada"):
                await generate_kannada_audio("ಕನ್ನಡ", "report-id")

    async def test_google_mode_reports_missing_credentials(self):
        with (
            patch.dict(
                os.environ,
                {"TTS_MODE": "google", "TTS_VOICE": "kn-IN-Standard-B"},
            ),
            patch(
                "app.services.speech.get_google_access_token",
                side_effect=GoogleCredentialsUnavailable("missing"),
            ),
        ):
            with self.assertRaisesRegex(TTSError, "credentials are unavailable"):
                await generate_kannada_audio("ಕನ್ನಡ", "report-id")


if __name__ == "__main__":
    unittest.main()
