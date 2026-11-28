"""Tests for incident validation and SQLite storage."""

import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from app.db import database
from app.models.incident import IncidentCreate
from app.services import incidents


class IncidentServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        database.DATABASE_PATH = Path(cls.temp_dir.name) / "test_incidents.db"
        database.initialize_database()

    @classmethod
    def tearDownClass(cls):
        cls.temp_dir.cleanup()

    def setUp(self):
        with database.get_connection() as connection:
            connection.execute("DELETE FROM incidents")

    def make_report(self):
        return IncidentCreate(
            category="uncertain",
            ai_summary="Test report; evidence is unclear.",
            confidence=0.35,
            needs_human_review=True,
            latitude=12.9716,
            longitude=77.5946,
            address=None,
            witness_answers={},
            image_reference=None,
        )

    def test_create_and_fetch_incident(self):
        created = incidents.create_incident(self.make_report())

        self.assertTrue(created["id"])
        self.assertEqual(created["status"], "new")

        fetched = incidents.get_incident(created["id"])
        self.assertEqual(fetched["id"], created["id"])
        self.assertEqual(fetched["category"], "uncertain")

    def test_list_incidents(self):
        created = incidents.create_incident(self.make_report())

        results = incidents.list_incidents()

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], created["id"])

    def test_update_status(self):
        created = incidents.create_incident(self.make_report())

        updated = incidents.update_incident_status(created["id"], "reviewing")

        self.assertEqual(updated["status"], "reviewing")

    def test_invalid_longitude_is_rejected(self):
        with self.assertRaises(ValidationError):
            IncidentCreate(
                category="uncertain",
                ai_summary="Test report.",
                latitude=12.9716,
                longitude=200,
            )

    def test_one_missing_coordinate_is_rejected(self):
        with self.assertRaises(ValidationError):
            IncidentCreate(
                category="uncertain",
                ai_summary="Test report.",
                latitude=12.9716,
                longitude=None,
            )

    def test_null_coordinate_pair_is_saved_and_read_back(self):
        report = IncidentCreate(
            category="uncertain",
            ai_summary="Test report without GPS.",
            latitude=None,
            longitude=None,
        )

        created = incidents.create_incident(report)
        fetched = incidents.get_incident(created["id"])

        self.assertIsNone(fetched["latitude"])
        self.assertIsNone(fetched["longitude"])

    def test_nearby_same_category_is_flagged_for_human_review(self):
        first = incidents.create_incident(self.make_report())

        second = incidents.create_incident(self.make_report())

        self.assertTrue(second["duplicate_review"]["is_candidate"])
        self.assertEqual(second["duplicate_review"]["candidate_ids"], [first["id"]])
        self.assertTrue(second["needs_human_review"])

    def test_missing_coordinates_skip_duplicate_matching(self):
        no_gps = IncidentCreate(
            category="uncertain",
            ai_summary="No location provided.",
            latitude=None,
            longitude=None,
        )
        incidents.create_incident(no_gps)
        second = incidents.create_incident(no_gps)

        self.assertFalse(second["duplicate_review"]["is_candidate"])
        self.assertEqual(second["duplicate_review"]["candidate_ids"], [])

    def test_unknown_incident_returns_none(self):
        result = incidents.get_incident("missing-id")

        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
