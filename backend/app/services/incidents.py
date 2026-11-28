"""SQLite operations for incidents."""

import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

from app.db.database import get_connection
from app.models.incident import IncidentCreate
from app.services.duplicates import find_duplicate_candidates


class IdempotencyConflict(Exception):
    """An idempotency key was reused for a different request body."""


def create_incident(
    report: IncidentCreate,
    idempotency_key: str | None = None,
) -> dict:
    """Save an incident and return its stored representation."""
    incident, _ = create_incident_with_status(report, idempotency_key)
    return incident


def create_incident_with_status(
    report: IncidentCreate,
    idempotency_key: str | None = None,
) -> tuple[dict, bool]:
    """Save an incident and also report whether this request created it."""
    created_at = datetime.now(timezone.utc).isoformat()
    payload = report.model_dump(mode="json")
    request_hash = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    key_hash = (
        hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
        if idempotency_key
        else None
    )

    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if key_hash:
            existing_key = connection.execute(
                """
                SELECT request_hash, incident_id
                FROM idempotency_requests WHERE key_hash = ?
                """,
                (key_hash,),
            ).fetchone()
            if existing_key:
                if existing_key["request_hash"] != request_hash:
                    raise IdempotencyConflict(
                        "Idempotency-Key was already used with a different request"
                    )
                existing_incident = connection.execute(
                    "SELECT * FROM incidents WHERE id = ?",
                    (existing_key["incident_id"],),
                ).fetchone()
                if existing_incident:
                    return _row_to_incident(existing_incident), False

        incident_id = str(uuid4())
        candidate_ids = find_duplicate_candidates(
            report.category,
            report.latitude,
            report.longitude,
            created_at,
            connection=connection,
        )
        record = {
            "id": incident_id,
            **payload,
            "needs_human_review": report.needs_human_review or bool(candidate_ids),
            "status": "new",
            "duplicate_review": {
                "is_candidate": bool(candidate_ids),
                "candidate_ids": candidate_ids,
            },
            "call_status": "not_started",
            "created_at": created_at,
        }
        connection.execute(
            """
            INSERT INTO incidents (
                id, category, ai_summary, confidence, needs_human_review,
                latitude, longitude, address, witness_answers, image_reference,
                status, duplicate_review, call_status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record["id"],
                record["category"],
                record["ai_summary"],
                record["confidence"],
                int(record["needs_human_review"]),
                record["latitude"],
                record["longitude"],
                record["address"],
                json.dumps(record["witness_answers"]),
                record["image_reference"],
                record["status"],
                json.dumps(record["duplicate_review"]),
                record["call_status"],
                record["created_at"],
            ),
        )
        if key_hash:
            connection.execute(
                """
                INSERT INTO idempotency_requests
                    (key_hash, request_hash, incident_id, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (key_hash, request_hash, incident_id, created_at),
            )
        return record, True


def _row_to_incident(row) -> dict:
    """Convert a SQLite row into the public API representation."""
    incident = dict(row)
    incident["needs_human_review"] = bool(incident["needs_human_review"])
    incident["witness_answers"] = json.loads(incident["witness_answers"])
    incident["duplicate_review"] = json.loads(incident["duplicate_review"])
    return incident


def list_incidents() -> list[dict]:
    """Return incidents, newest first."""
    with get_connection() as connection:
        rows = connection.execute(
            "SELECT * FROM incidents ORDER BY created_at DESC"
        ).fetchall()
    return [_row_to_incident(row) for row in rows]


def get_incident(incident_id: str) -> dict | None:
    """Return one incident, or None if it does not exist."""
    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM incidents WHERE id = ?",
            (incident_id,),
        ).fetchone()
    return _row_to_incident(row) if row else None


def update_incident_status(incident_id: str, status: str) -> dict | None:
    """Update an incident's status and return it, or None if missing."""
    with get_connection() as connection:
        result = connection.execute(
            "UPDATE incidents SET status = ? WHERE id = ?",
            (status, incident_id),
        )
        if result.rowcount == 0:
            return None
        row = connection.execute(
            "SELECT * FROM incidents WHERE id = ?",
            (incident_id,),
        ).fetchone()
    return _row_to_incident(row)
