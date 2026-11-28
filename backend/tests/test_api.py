"""HTTP-level contract tests for incident endpoints and local CORS."""

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.db import database


class IncidentApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        database.DATABASE_PATH = Path(cls.temp_dir.name) / "api_test.db"
        from app.main import _development_origins, app

        cls.client = TestClient(app)
        cls.development_origins = staticmethod(_development_origins)
        database.initialize_database()

    @classmethod
    def tearDownClass(cls):
        cls.temp_dir.cleanup()

    def setUp(self):
        with database.get_connection() as connection:
            connection.execute("DELETE FROM call_attempts")
            connection.execute("DELETE FROM incident_communications")
            connection.execute("DELETE FROM idempotency_requests")
            connection.execute("DELETE FROM incidents")

    def valid_payload(self):
        return {
            "category": "uncertain",
            "ai_summary": "A possible hazard was reported; evidence is unclear.",
            "confidence": None,
            "needs_human_review": True,
            "latitude": None,
            "longitude": None,
            "address": None,
            "witness_answers": {},
            "image_reference": None,
        }

    def test_post_list_detail_and_status_response_shapes(self):
        created_response = self.client.post(
            "/api/v1/incidents", json=self.valid_payload()
        )
        self.assertEqual(created_response.status_code, 201)
        created = created_response.json()
        self.assertEqual(
            set(created),
            {
                "id", "category", "ai_summary", "confidence",
                "needs_human_review", "latitude", "longitude", "address",
                "witness_answers", "image_reference", "status",
                "duplicate_review", "call_status", "created_at",
            },
        )
        self.assertIsNone(created["latitude"])
        self.assertIsNone(created["longitude"])
        self.assertEqual(
            set(created["duplicate_review"]), {"is_candidate", "candidate_ids"}
        )

        incident_id = created["id"]
        listed = self.client.get("/api/v1/incidents")
        detail = self.client.get(f"/api/v1/incidents/{incident_id}")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(listed.json()[0], created)
        self.assertEqual(detail.json(), created)

        updated = self.client.patch(
            f"/api/v1/incidents/{incident_id}/status",
            json={"status": "reviewing"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["status"], "reviewing")

        call_status = self.client.get(
            f"/api/v1/incidents/{incident_id}/call-status"
        )
        self.assertEqual(call_status.status_code, 200)
        self.assertEqual(
            call_status.json(),
            {
                "incident_id": incident_id,
                "call_status": "not_started",
                "human_acknowledged": False,
            },
        )

    def test_partial_coordinates_return_422(self):
        payload = self.valid_payload()
        payload["latitude"] = 12.9716

        response = self.client.post("/api/v1/incidents", json=payload)

        self.assertEqual(response.status_code, 422)

    def test_post_retries_with_same_idempotency_key_do_not_duplicate(self):
        headers = {"Idempotency-Key": "retry-test-key"}
        first = self.client.post(
            "/api/v1/incidents", json=self.valid_payload(), headers=headers
        )
        retry = self.client.post(
            "/api/v1/incidents", json=self.valid_payload(), headers=headers
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(retry.status_code, 201)
        self.assertEqual(first.json()["id"], retry.json()["id"])
        self.assertEqual(len(self.client.get("/api/v1/incidents").json()), 1)

    def test_reusing_idempotency_key_with_different_body_returns_409(self):
        headers = {"Idempotency-Key": "conflict-test-key"}
        self.client.post("/api/v1/incidents", json=self.valid_payload(), headers=headers)
        different_payload = self.valid_payload()
        different_payload["ai_summary"] = "Different report body."

        response = self.client.post(
            "/api/v1/incidents", json=different_payload, headers=headers
        )

        self.assertEqual(response.status_code, 409)

    def test_idempotency_key_is_hashed_in_database(self):
        key = "do-not-store-this-key"
        self.client.post(
            "/api/v1/incidents",
            json=self.valid_payload(),
            headers={"Idempotency-Key": key},
        )

        with database.get_connection() as connection:
            stored = connection.execute(
                "SELECT key_hash FROM idempotency_requests"
            ).fetchone()["key_hash"]

        self.assertNotEqual(stored, key)
        self.assertEqual(len(stored), 64)

    def test_out_of_range_coordinate_returns_422(self):
        payload = self.valid_payload()
        payload["latitude"] = 91
        payload["longitude"] = 77.5946

        response = self.client.post("/api/v1/incidents", json=payload)

        self.assertEqual(response.status_code, 422)

    def test_unknown_incident_returns_404(self):
        response = self.client.get("/api/v1/incidents/missing-id")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Incident not found"})

    def test_development_cors_allows_configured_frontend(self):
        response = self.client.options(
            "/api/v1/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )

        self.assertEqual(
            response.headers.get("access-control-allow-origin"),
            "http://localhost:5173",
        )

    def test_cors_rejects_wildcard_and_nonlocal_origins(self):
        import os
        from unittest.mock import patch

        for unsafe_origins in (
            "*",
            "https://example.com",
            "http://localhost:5173,https://example.com",
        ):
            with self.subTest(origins=unsafe_origins):
                with patch.dict(os.environ, {"CORS_ORIGINS": unsafe_origins}):
                    with self.assertRaises(ValueError):
                        self.development_origins()

    def test_oversized_request_body_returns_413(self):
        response = self.client.post(
            "/api/v1/incidents",
            content=b"x" * (1024 * 1024 + 1),
            headers={"Content-Type": "application/json"},
        )

        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json(), {"detail": "Request body too large"})

    def test_operator_preparation_is_authenticated_and_never_places_a_call(self):
        import os
        from unittest.mock import patch

        incident = self.client.post(
            "/api/v1/incidents", json=self.valid_payload()
        ).json()
        path = f"/api/v1/incidents/{incident['id']}/call-preparation"
        with patch.dict(os.environ, {"OPERATOR_API_TOKEN": "synthetic-operator-token"}):
            unauthorized = self.client.post(path)
            prepared = self.client.post(
                path,
                headers={"Authorization": "Bearer synthetic-operator-token"},
            )

        self.assertEqual(unauthorized.status_code, 403)
        self.assertEqual(prepared.status_code, 200)
        self.assertEqual(prepared.json()["translation_status"], "mock_untranslated")
        self.assertEqual(prepared.json()["tts_status"], "not_started")


if __name__ == "__main__":
    unittest.main()
