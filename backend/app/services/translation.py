"""Kannada call-script preparation and configurable translation adapter."""

import asyncio
import html
import json
import os
import re
from typing import Any

import httpx

from app.services.google_auth import GoogleCredentialsUnavailable, get_google_access_token
from app.services.bhashini import BhashiniError, translate_english_to_kannada

GOOGLE_TRANSLATE_URL = "https://translation.googleapis.com/language/translate/v2"
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class TranslationError(RuntimeError):
    """A provider translation failed or could not be safely validated."""


def _safe_witness_text(witness_answers: dict[str, Any]) -> str:
    if not witness_answers:
        return "No witness responses were provided."
    serialized = json.dumps(witness_answers, ensure_ascii=False, separators=(",", ":"))
    serialized = _CONTROL_CHARS.sub(" ", serialized)
    return serialized[:800]


def _build_script_with_markers(incident: dict[str, Any]) -> tuple[str, dict[str, str]]:
    protected: dict[str, str] = {}

    def protect(value: Any) -> str:
        marker = f"NRKFACT{len(protected):03d}END"
        protected[marker] = str(value)
        return marker

    report_id = protect(incident["id"])
    category = protect(incident["category"])
    reported_at = incident.get("created_at")
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo

        timestamp = datetime.fromisoformat(str(reported_at).replace("Z", "+00:00"))
        local_time = timestamp.astimezone(ZoneInfo(os.getenv("INCIDENT_TIMEZONE", "Asia/Kolkata")))
        reported_time = protect(local_time.strftime("%A, %d %B %Y at %I:%M %p %Z"))
    except (TypeError, ValueError, OSError, KeyError):
        reported_time = protect(str(reported_at or "time unavailable"))
    latitude = incident.get("latitude")
    longitude = incident.get("longitude")
    address = incident.get("address")
    if address:
        location = f"{protect(address)}"
    elif latitude is not None and longitude is not None:
        location = (
            "The address could not be resolved. Coordinates: "
            f"{protect(latitude)}, {protect(longitude)}."
        )
    else:
        location = "The location could not be resolved; GPS coordinates are unavailable."

    summary = _CONTROL_CHARS.sub(" ", str(incident.get("ai_summary", "")))[:1000]
    witnesses = _safe_witness_text(incident.get("witness_answers") or {})
    script = (
        f"Automated demo safety report. Report ID: {report_id}. Incident type: {category}. "
        f"Reported on: {reported_time}. Location: {location} "
        f"AI-generated visual summary, not yet verified by a person: {summary}. "
        "This is a prototype notification to a consenting demo contact. "
        "It does not contact or dispatch official emergency services."
    )
    return script, protected


def _validate_and_restore_markers(
    translated: str,
    protected: dict[str, str],
) -> str:
    for marker in protected:
        if translated.count(marker) != 1:
            raise TranslationError("Translation changed a protected incident fact")
    for marker, value in protected.items():
        translated = translated.replace(marker, value)
    return translated


async def _google_translate(text: str, timeout_seconds: float = 12.0) -> str:
    api_key = os.getenv("GOOGLE_TRANSLATE_API_KEY", "").strip()
    headers = {"Content-Type": "application/json"}
    params = {"format": "text"}
    if api_key:
        params["key"] = api_key
    else:
        try:
            headers["Authorization"] = f"Bearer {get_google_access_token()}"
        except GoogleCredentialsUnavailable as error:
            raise TranslationError("Google translation credentials are unavailable") from error

    payload = {"q": text, "source": "en", "target": "kn"}
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.post(
                    GOOGLE_TRANSLATE_URL,
                    params=params,
                    headers=headers,
                    json=payload,
                )
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == 0:
                    await asyncio.sleep(0.2)
                    continue
            response.raise_for_status()
            data = response.json()
            translations = data.get("data", {}).get("translations", [])
            if len(translations) != 1 or not translations[0].get("translatedText"):
                raise TranslationError("Translation provider returned no translated text")
            return html.unescape(translations[0]["translatedText"])
        except TranslationError:
            raise
        except (httpx.HTTPError, ValueError, KeyError) as error:
            last_error = error
            if attempt == 0 and (
                not isinstance(error, httpx.HTTPStatusError)
                or error.response.status_code >= 500
            ):
                await asyncio.sleep(0.2)
                continue
            break
    raise TranslationError("Kannada translation provider request failed") from last_error


async def translate_incident(incident: dict[str, Any]) -> dict[str, Any]:
    """Return original fields and a validated Kannada script or explicit mock."""
    original = {
        key: incident.get(key)
        for key in (
            "id", "category", "ai_summary", "confidence", "needs_human_review",
            "latitude", "longitude", "address", "witness_answers",
        )
    }
    mode = os.getenv("TRANSLATION_MODE", "mock").strip().lower()
    if mode == "mock":
        return {
            "mode": "mock",
            "status": "mock_untranslated",
            "report_id": incident["id"],
            "original": original,
            "kannada_call_script": None,
            "limitations": ["Mock mode does not produce Kannada text."],
        }
    script, protected = _build_script_with_markers(incident)
    if mode == "google":
        translated = await _google_translate(script)
    elif mode == "bhashini":
        try:
            translated = await translate_english_to_kannada(script)
        except BhashiniError as error:
            if os.getenv("BHASHINI_FALLBACK_TO_GOOGLE", "false").strip().lower() != "true":
                raise TranslationError("Bhashini Kannada translation failed") from error
            translated = await _google_translate(script)
            mode = "google_fallback"
    else:
        raise TranslationError("TRANSLATION_MODE must be mock, bhashini, or google")
    restored = _validate_and_restore_markers(translated, protected)
    return {
        "mode": mode,
        "status": "translated",
        "report_id": incident["id"],
        "original": original,
        "kannada_call_script": restored,
        "limitations": [
            "Machine translation may be inaccurate; verify the script before use.",
            "Reported observations may be uncertain and are not a diagnosis.",
        ],
    }
