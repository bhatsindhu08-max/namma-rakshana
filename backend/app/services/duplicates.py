"""Explainable geographic and time-window duplicate candidate checks."""

import math
import os
import sqlite3
from datetime import datetime, timedelta, timezone

from app.db.database import get_connection


def _distance_meters(
    latitude_a: float,
    longitude_a: float,
    latitude_b: float,
    longitude_b: float,
) -> float:
    """Calculate great-circle distance using the Haversine formula."""
    earth_radius_meters = 6_371_000
    lat_a, lat_b = math.radians(latitude_a), math.radians(latitude_b)
    delta_lat = math.radians(latitude_b - latitude_a)
    delta_lon = math.radians(longitude_b - longitude_a)
    haversine = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat_a) * math.cos(lat_b) * math.sin(delta_lon / 2) ** 2
    )
    return 2 * earth_radius_meters * math.asin(math.sqrt(min(1.0, haversine)))


def find_duplicate_candidates(
    category: str,
    latitude: float | None,
    longitude: float | None,
    created_at: str | None = None,
    connection: sqlite3.Connection | None = None,
) -> list[str]:
    """Return IDs matching category, configured time window, and distance."""
    if latitude is None or longitude is None:
        return []

    distance_limit = float(os.getenv("DUPLICATE_DISTANCE_METERS", "500"))
    window_minutes = float(os.getenv("DUPLICATE_WINDOW_MINUTES", "30"))
    report_time = datetime.fromisoformat(created_at) if created_at else datetime.now(timezone.utc)
    cutoff = report_time - timedelta(minutes=window_minutes)
    candidates: list[str] = []

    query = """
        SELECT id, category, latitude, longitude, created_at
        FROM incidents
        WHERE category = ? AND latitude IS NOT NULL AND longitude IS NOT NULL
    """
    if connection is None:
        with get_connection() as owned_connection:
            rows = owned_connection.execute(
                query,
                (category,),
            ).fetchall()
    else:
        rows = connection.execute(
            query,
            (category,),
        ).fetchall()

    for row in rows:
        existing_time = datetime.fromisoformat(row["created_at"])
        if existing_time.tzinfo is None:
            existing_time = existing_time.replace(tzinfo=timezone.utc)
        if existing_time < cutoff or existing_time > report_time:
            continue
        distance = _distance_meters(
            latitude,
            longitude,
            row["latitude"],
            row["longitude"],
        )
        if distance <= distance_limit:
            candidates.append(row["id"])

    return candidates
