"""Tests that older SQLite incident databases migrate without data loss."""

import stat
import tempfile
import unittest
from pathlib import Path

from app.db import database


class NullableCoordinateMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_path = database.DATABASE_PATH
        database.DATABASE_PATH = Path(self.temp_dir.name) / "legacy.db"
        with database.get_connection() as connection:
            connection.execute(
                """
                CREATE TABLE incidents (
                    id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    ai_summary TEXT NOT NULL,
                    confidence REAL,
                    needs_human_review INTEGER NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    address TEXT,
                    witness_answers TEXT NOT NULL,
                    image_reference TEXT,
                    status TEXT NOT NULL,
                    duplicate_review TEXT NOT NULL,
                    call_status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT INTO incidents VALUES (
                    'legacy-id', 'uncertain', 'Existing report', 0.5, 1,
                    12.9, 77.5, NULL, '{}', NULL, 'new',
                    '{"is_candidate": false, "candidate_ids": []}',
                    'not_started', '2026-10-30T00:00:00+00:00'
                )
                """
            )

    def tearDown(self):
        database.DATABASE_PATH = self.original_path
        self.temp_dir.cleanup()

    def test_migration_preserves_rows_and_allows_null_coordinates(self):
        database.initialize_database()

        self.assertEqual(stat.S_IMODE(database.DATABASE_PATH.stat().st_mode), 0o600)

        with database.get_connection() as connection:
            row = connection.execute(
                "SELECT id, latitude, longitude FROM incidents WHERE id = ?",
                ("legacy-id",),
            ).fetchone()
            connection.execute(
                """
                INSERT INTO incidents (
                    id, category, ai_summary, confidence,
                    needs_human_review, latitude, longitude, address,
                    witness_answers, image_reference, status, duplicate_review,
                    call_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "no-gps-id", "uncertain", "No GPS report", None, 1,
                    None, None, None, "{}", None, "new",
                    '{"is_candidate": false, "candidate_ids": []}',
                    "not_started", "2026-10-30T00:01:00+00:00",
                ),
            )
            no_gps_row = connection.execute(
                "SELECT latitude, longitude FROM incidents WHERE id = ?",
                ("no-gps-id",),
            ).fetchone()

        self.assertEqual(row["id"], "legacy-id")
        self.assertEqual(row["latitude"], 12.9)
        self.assertEqual(row["longitude"], 77.5)
        self.assertIsNone(no_gps_row["latitude"])
        self.assertIsNone(no_gps_row["longitude"])


if __name__ == "__main__":
    unittest.main()
