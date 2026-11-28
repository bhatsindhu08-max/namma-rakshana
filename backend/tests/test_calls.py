"""Safety tests for guarded outbound calls and media URLs."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from app.db import database
from app.models.incident import IncidentCreate
from app.services.calls import (
    create_call_attempt,
    signed_media_url,
    update_attempt,
    update_from_twilio_callback,
    verify_media_signature,
)
from app.services.incidents import create_incident


class CallSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_path = database.DATABASE_PATH
        database.DATABASE_PATH = Path(self.temp_dir.name) / "calls.db"
        database.initialize_database()
        self.incident = create_incident(
            IncidentCreate(
                category="fire_smoke",
                ai_summary="A test report.",
                latitude=None,
                longitude=None,
            )
        )

    async def asyncTearDown(self):
        database.DATABASE_PATH = self.original_path
        self.temp_dir.cleanup()

    def test_attempt_unknown_cannot_be_repeated(self):
        with patch.dict(os.environ, {"TWILIO_AUTH_TOKEN": "synthetic-test-secret"}):
            first = create_call_attempt(self.incident["id"], "+15555550123")
            self.assertIsNotNone(first)
            self.assertIsNone(create_call_attempt(self.incident["id"], "+15555550123"))
            update_attempt(first["id"], "unknown")
            self.assertIsNone(create_call_attempt(self.incident["id"], "+15555550123"))

    def test_retry_allowed_only_after_failed_attempt(self):
        with patch.dict(os.environ, {"TWILIO_AUTH_TOKEN": "synthetic-test-secret"}):
            first = create_call_attempt(self.incident["id"], "+15555550123")
            update_attempt(first["id"], "failed")
            second = create_call_attempt(self.incident["id"], "+15555550123")
        self.assertEqual(second["attempt_number"], 2)

    def test_callback_maps_provider_progress_without_acknowledgement(self):
        with patch.dict(os.environ, {"TWILIO_AUTH_TOKEN": "synthetic-test-secret"}):
            attempt = create_call_attempt(self.incident["id"], "+15555550123")
        self.assertTrue(
            update_from_twilio_callback(
                attempt["id"],
                {
                    "CallStatus": ["in-progress"],
                    "CallSid": ["CA" + "a" * 32],
                },
            )
        )
        from app.services.incidents import get_incident

        updated = get_incident(self.incident["id"])
        self.assertEqual(updated["call_status"], "answered")
        self.assertNotIn("human_acknowledged", updated)

    async def test_uncertain_provider_failure_is_not_retried(self):
        from app.services.calls import start_twilio_call

        env = {
            "TWILIO_ACCOUNT_SID": "AC" + "a" * 32,
            "TWILIO_AUTH_TOKEN": "synthetic-test-secret",
            "TWILIO_FROM_NUMBER": "+15555550124",
            "PUBLIC_BASE_URL": "https://demo.example.test",
        }
        with patch.dict(os.environ, env), patch.object(
            httpx.AsyncClient,
            "post",
            new=AsyncMock(side_effect=httpx.TimeoutException("synthetic timeout")),
        ) as post:
            result = await start_twilio_call(
                self.incident["id"],
                "+15555550123",
                "https://demo.example.test/api/v1/media/" + "a" * 32 + ".mp3?x=y",
            )
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(post.await_count, 1)
        self.assertIsNone(create_call_attempt(self.incident["id"], "+15555550123"))

    def test_terminal_callback_state_does_not_regress(self):
        with patch.dict(os.environ, {"TWILIO_AUTH_TOKEN": "synthetic-test-secret"}):
            attempt = create_call_attempt(self.incident["id"], "+15555550123")
        update_attempt(attempt["id"], "completed")
        update_attempt(attempt["id"], "ringing")
        from app.services.incidents import get_incident

        self.assertEqual(get_incident(self.incident["id"])["call_status"], "completed")

    def test_twilio_signature_validation_uses_synthetic_signature(self):
        from twilio.request_validator import RequestValidator
        from starlette.datastructures import FormData
        from app.services.calls import validate_twilio_callback

        token = "synthetic-test-secret"
        url = "https://demo.example.test/api/v1/webhooks/twilio/status?attempt_id=abc"
        form = FormData([("CallStatus", "ringing"), ("CallSid", "CA" + "a" * 32)])
        signature = RequestValidator(token).compute_signature(url, form)
        with patch.dict(os.environ, {"TWILIO_AUTH_TOKEN": token}):
            self.assertTrue(validate_twilio_callback(url, signature, form))
            self.assertFalse(validate_twilio_callback(url, "invalid", form))

    def test_signed_media_url_is_short_lived_and_integrity_checked(self):
        filename = "a" * 32 + ".mp3"
        env = {
            "PUBLIC_BASE_URL": "https://demo.example.test",
            "MEDIA_SIGNING_SECRET": "m" * 40,
        }
        with patch.dict(os.environ, env):
            url = signed_media_url(filename)
            from urllib.parse import parse_qs, urlparse

            query = parse_qs(urlparse(url).query)
            expires = int(query["expires"][0])
            signature = query["signature"][0]
            self.assertTrue(verify_media_signature(filename, expires, signature))
            self.assertFalse(verify_media_signature(filename, expires, "0" * 64))
            self.assertFalse(verify_media_signature("../secret.mp3", expires, signature))

    async def test_auto_workflow_stays_off_by_default(self):
        from app.services.calls import run_automatic_call

        with patch.dict(
            os.environ,
            {"CALLS_ENABLED": "false", "AUTO_TEST_CALLS_ENABLED": "true", "CALL_MODE": "twilio"},
        ), patch(
            "app.services.communication_workflow.prepare_kannada_audio",
            new=AsyncMock(),
        ) as prepare:
            result = await run_automatic_call(self.incident)
        self.assertEqual(result["status"], "not_started")
        prepare.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
