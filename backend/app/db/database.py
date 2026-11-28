"""SQLite connection and incident-table setup."""

import sqlite3
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

DATABASE_PATH = Path(
    os.getenv(
        "DATABASE_PATH",
        str(Path(__file__).resolve().parents[2] / "data" / "incidents.db"),
    )
).expanduser()


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Open a database connection and return rows by column name."""
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    database_existed = DATABASE_PATH.exists()
    connection = sqlite3.connect(DATABASE_PATH, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA foreign_keys = ON")
    if not database_existed:
        DATABASE_PATH.chmod(0o600)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    """Create the incidents table and migrate nullable GPS coordinates."""
    with get_connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS incidents (
                id TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                ai_summary TEXT NOT NULL,
                confidence REAL,
                needs_human_review INTEGER NOT NULL,
                latitude REAL,
                longitude REAL,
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

        columns = {
            row["name"]: row
            for row in connection.execute("PRAGMA table_info(incidents)")
        }
        if columns["latitude"]["notnull"] or columns["longitude"]["notnull"]:
            _migrate_nullable_coordinates(connection)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS idempotency_requests (
                key_hash TEXT PRIMARY KEY,
                request_hash TEXT NOT NULL,
                incident_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (incident_id) REFERENCES incidents(id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS incident_communications (
                incident_id TEXT PRIMARY KEY,
                translation_status TEXT NOT NULL DEFAULT 'not_started',
                translation_error TEXT,
                kannada_script TEXT,
                tts_status TEXT NOT NULL DEFAULT 'not_started',
                tts_error TEXT,
                audio_filename TEXT,
                tts_mode TEXT,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (incident_id) REFERENCES incidents(id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS call_attempts (
                id TEXT PRIMARY KEY,
                incident_id TEXT NOT NULL,
                attempt_number INTEGER NOT NULL,
                provider_call_sid TEXT UNIQUE,
                call_status TEXT NOT NULL,
                provider_error_code TEXT,
                recipient_hash TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (incident_id, attempt_number),
                FOREIGN KEY (incident_id) REFERENCES incidents(id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS browser_notifications (
                id TEXT PRIMARY KEY,
                incident_id TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL,
                message_text TEXT,
                spoken_text TEXT,
                message_provider TEXT,
                tts_mode TEXT,
                audio_filename TEXT,
                error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                answered_at TEXT,
                ended_at TEXT,
                FOREIGN KEY (incident_id) REFERENCES incidents(id)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_browser_notifications_status_created "
            "ON browser_notifications(status, created_at DESC)"
        )
        browser_notification_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(browser_notifications)")
        }
        if "spoken_text" not in browser_notification_columns:
            connection.execute("ALTER TABLE browser_notifications ADD COLUMN spoken_text TEXT")


def _migrate_nullable_coordinates(connection: sqlite3.Connection) -> None:
    """Rebuild an older incidents table without NOT NULL coordinate rules."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute("DROP TABLE IF EXISTS incidents_gps_migration")
        connection.execute(
            """
            CREATE TABLE incidents_gps_migration (
                id TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                ai_summary TEXT NOT NULL,
                confidence REAL,
                needs_human_review INTEGER NOT NULL,
                latitude REAL,
                longitude REAL,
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
            INSERT INTO incidents_gps_migration (
                id, category, ai_summary, confidence, needs_human_review,
                latitude, longitude, address, witness_answers, image_reference,
                status, duplicate_review, call_status, created_at
            )
            SELECT
                id, category, ai_summary, confidence, needs_human_review,
                latitude, longitude, address, witness_answers, image_reference,
                status, duplicate_review, call_status, created_at
            FROM incidents
            """
        )
        connection.execute("DROP TABLE incidents")
        connection.execute(
            "ALTER TABLE incidents_gps_migration RENAME TO incidents"
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
