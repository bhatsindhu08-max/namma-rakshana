"""Guarded outbound call adapters for Twilio and Exotel."""

import hashlib
import hmac
import json
import os
import re
import uuid
from datetime import datetime, timezone
from xml.etree import ElementTree
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException
from starlette.datastructures import FormData

from app.db.database import get_connection
from app.services.routing import get_demo_contact

_CALL_SID_PATTERN = re.compile(r"^CA[0-9a-fA-F]{32}$")
_ACCOUNT_SID_PATTERN = re.compile(r"^AC[0-9a-fA-F]{32}$")
_E164_PATTERN = re.compile(r"^\+[1-9][0-9]{7,14}$")
_ALLOWED_CALL_STATUSES = {
    "not_started", "queued", "initiated", "ringing", "answered",
    "completed", "failed", "unknown",
}


def _enabled() -> bool:
    return os.getenv("CALLS_ENABLED", "false").strip().lower() == "true"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _recipient_hash(phone_number: str) -> str:
    secret = os.getenv("EXOTEL_API_TOKEN", "") if _call_mode() == "exotel" else os.getenv("TWILIO_AUTH_TOKEN", "")
    return hmac.new(secret.encode(), phone_number.encode(), hashlib.sha256).hexdigest()


def _call_mode() -> str:
    return os.getenv("CALL_MODE", "mock").strip().lower()


def create_call_attempt(incident_id: str, recipient: str) -> dict | None:
    """Atomically create an attempt; prevent retries while one is unresolved."""
    attempt_id = str(uuid.uuid4())
    now = _now()
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        previous = connection.execute(
            "SELECT * FROM call_attempts WHERE incident_id = ? ORDER BY attempt_number DESC LIMIT 1",
            (incident_id,),
        ).fetchone()
        if previous and previous["call_status"] != "failed":
            return None
        number = (previous["attempt_number"] + 1) if previous else 1
        connection.execute(
            "INSERT INTO call_attempts (id, incident_id, attempt_number, call_status, recipient_hash, created_at, updated_at) VALUES (?, ?, ?, 'initiated', ?, ?, ?)",
            (attempt_id, incident_id, number, _recipient_hash(recipient), now, now),
        )
        connection.execute(
            "UPDATE incidents SET call_status = 'initiated' WHERE id = ?",
            (incident_id,),
        )
    return {"id": attempt_id, "attempt_number": number}


def update_attempt(attempt_id: str, call_status: str, *, call_sid: str | None = None, error_code: str | None = None) -> bool:
    if call_status not in _ALLOWED_CALL_STATUSES:
        raise ValueError("Unsupported call status")
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT incident_id, call_status FROM call_attempts WHERE id = ?", (attempt_id,)).fetchone()
        if not row:
            return False
        # Terminal outcomes cannot be regressed by delayed callback deliveries.
        if row["call_status"] in {"completed", "failed"}:
            return True
        connection.execute(
            "UPDATE call_attempts SET call_status = ?, provider_call_sid = COALESCE(?, provider_call_sid), provider_error_code = ?, updated_at = ? WHERE id = ?",
            (call_status, call_sid, error_code, _now(), attempt_id),
        )
        connection.execute("UPDATE incidents SET call_status = ? WHERE id = ?", (call_status, row["incident_id"]))
    return True


def _public_base_url() -> str:
    base_url = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if not base_url.startswith("https://"):
        raise RuntimeError("PUBLIC_BASE_URL must be an HTTPS URL")
    return base_url


def _media_signature(filename: str, expires: int) -> str:
    secret = os.getenv("MEDIA_SIGNING_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError("MEDIA_SIGNING_SECRET must contain at least 32 characters")
    message = f"{filename}:{expires}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def signed_media_url(filename: str, *, lifetime_seconds: int = 300) -> str:
    if not 1 <= lifetime_seconds <= 600:
        raise ValueError("Media links may last from 1 to 600 seconds")
    if not re.fullmatch(r"[a-f0-9]{32}\.(?:mp3|wav)", filename):
        raise ValueError("Only generated MP3 or WAV files may be shared for calls")
    expires = int(datetime.now(timezone.utc).timestamp()) + lifetime_seconds
    signature = _media_signature(filename, expires)
    query = urlencode({"expires": expires, "signature": signature})
    return f"{_public_base_url()}/api/v1/media/{filename}?{query}"


def verify_media_signature(filename: str, expires: int, signature: str) -> bool:
    if not re.fullmatch(r"[a-f0-9]{32}\.(?:mp3|wav)", filename):
        return False
    now = int(datetime.now(timezone.utc).timestamp())
    if expires < now or expires > now + 600:
        return False
    try:
        expected = _media_signature(filename, expires)
    except RuntimeError:
        return False
    return hmac.compare_digest(expected, signature)


def get_generated_media(filename: str) -> tuple[bytes, str] | None:
    from app.services.speech import AUDIO_DIRECTORY

    if not re.fullmatch(r"[a-f0-9]{32}\.(?:mp3|wav)", filename):
        return None
    path = AUDIO_DIRECTORY / filename
    try:
        if path.parent.resolve() != AUDIO_DIRECTORY.resolve() or not path.is_file():
            return None
        return path.read_bytes(), "audio/wav" if path.suffix == ".wav" else "audio/mpeg"
    except OSError:
        return None


async def start_twilio_call(incident_id: str, recipient: str, media_url: str) -> dict:
    """Place one call. The create-call POST is never retried on uncertain errors."""
    account = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    sender = os.getenv("TWILIO_FROM_NUMBER", "").strip()
    if not account or not token or not sender:
        raise RuntimeError("Twilio account credentials and sender are not configured")
    if not _ACCOUNT_SID_PATTERN.fullmatch(account):
        raise RuntimeError("TWILIO_ACCOUNT_SID has an invalid format")
    if not _E164_PATTERN.fullmatch(sender):
        raise RuntimeError("TWILIO_FROM_NUMBER must be an E.164 number")
    base = _public_base_url()
    attempt = create_call_attempt(incident_id, recipient)
    if attempt is None:
        with get_connection() as connection:
            previous = connection.execute(
                "SELECT call_status FROM call_attempts WHERE incident_id = ? ORDER BY attempt_number DESC LIMIT 1",
                (incident_id,),
            ).fetchone()
        prior_status = previous["call_status"] if previous else "not_started"
        return {"status": prior_status, "reason": "No new call was placed; the prior attempt blocks another call."}
    callback = f"{base}/api/v1/webhooks/twilio/status?attempt_id={attempt['id']}"
    # TwiML XML attributes are escaped by the provider SDK. Use Twilio's helper
    # for safe XML generation; this URL is an HTTPS, expiring signed asset.
    from twilio.twiml.voice_response import VoiceResponse

    response_xml = str(VoiceResponse().play(media_url))
    form = {
        "To": recipient,
        "From": sender,
        "Twiml": response_xml,
        "StatusCallback": callback,
        "StatusCallbackEvent": ["initiated", "ringing", "answered", "completed"],
        "StatusCallbackMethod": "POST",
    }
    url = f"https://api.twilio.com/2010-04-01/Accounts/{account}/Calls.json"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            result = await client.post(url, auth=(account, token), data=form)
        result.raise_for_status()
        data = result.json()
        call_sid = data.get("sid")
        if not isinstance(call_sid, str) or not _CALL_SID_PATTERN.fullmatch(call_sid):
            raise RuntimeError("Twilio returned an invalid call identifier")
        status = _map_provider_status(data.get("status"))
        update_attempt(attempt["id"], status, call_sid=call_sid)
        return {"status": status}
    except httpx.HTTPStatusError as error:
        provider_status = error.response.status_code
        status = "failed" if 400 <= provider_status < 500 else "unknown"
        update_attempt(attempt["id"], status, error_code=str(provider_status))
        return {"status": status, "reason": "Twilio rejected or could not confirm the call."}
    except Exception as error:
        # A timeout can mean the provider created the call but the response was
        # lost. Mark unknown, require callback/operator review, never auto-repeat.
        update_attempt(attempt["id"], "unknown", error_code=type(error).__name__)
        return {"status": "unknown", "reason": "Call result is uncertain; automatic retry blocked."}


def _map_exotel_status(provider_status: str | None, event_type: str | None = None) -> str:
    if (event_type or "").strip().lower() == "answered":
        return "answered"
    return {
        "queued": "queued",
        "initiated": "initiated",
        "ringing": "ringing",
        "in-progress": "answered",
        "answered": "answered",
        "completed": "completed",
        "busy": "failed",
        "no-answer": "failed",
        "canceled": "failed",
        "failed": "failed",
    }.get((provider_status or "").strip().lower(), "unknown")


def _exotel_configuration() -> tuple[str, str, str, str, str, str]:
    account = os.getenv("EXOTEL_ACCOUNT_SID", "").strip()
    api_key = os.getenv("EXOTEL_API_KEY", "").strip()
    api_token = os.getenv("EXOTEL_API_TOKEN", "").strip()
    caller_id = os.getenv("EXOTEL_CALLER_ID", "").strip()
    flow_id = os.getenv("EXOTEL_FLOW_APP_ID", "").strip()
    region = os.getenv("EXOTEL_REGION", "in").strip().lower()
    webhook_secret = os.getenv("EXOTEL_WEBHOOK_SECRET", "").strip()
    if not all((account, api_key, api_token, caller_id, flow_id, webhook_secret)):
        raise RuntimeError("Exotel credentials, caller ID, flow ID, and webhook secret are required")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", account):
        raise RuntimeError("EXOTEL_ACCOUNT_SID has an invalid format")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", flow_id):
        raise RuntimeError("EXOTEL_FLOW_APP_ID has an invalid format")
    if region not in {"in", "sg"}:
        raise RuntimeError("EXOTEL_REGION must be in or sg")
    if len(webhook_secret) < 32:
        raise RuntimeError("EXOTEL_WEBHOOK_SECRET must contain at least 32 characters")
    host = "api.in.exotel.com" if region == "in" else "api.exotel.com"
    flow_url = f"http://my.exotel.com/{account}/exoml/start_voice/{flow_id}"
    return account, api_key, api_token, caller_id, flow_url, host


async def start_exotel_call(incident_id: str, recipient: str) -> dict:
    """Call one consenting test contact and enter its Exotel greeting flow."""
    account, api_key, api_token, caller_id, flow_url, host = _exotel_configuration()
    base = _public_base_url()
    webhook_secret = os.getenv("EXOTEL_WEBHOOK_SECRET", "").strip()
    attempt = create_call_attempt(incident_id, recipient)
    if attempt is None:
        with get_connection() as connection:
            previous = connection.execute(
                "SELECT call_status FROM call_attempts WHERE incident_id = ? ORDER BY attempt_number DESC LIMIT 1",
                (incident_id,),
            ).fetchone()
        prior_status = previous["call_status"] if previous else "not_started"
        return {"status": prior_status, "reason": "No new call was placed; the prior attempt blocks another call."}

    callback = f"{base}/api/v1/webhooks/exotel/status?secret={urlencode({'v': webhook_secret})[2:]}"
    form = {
        "From": recipient,
        "CallerId": caller_id,
        "Url": flow_url,
        "CallType": "trans",
        "TimeLimit": "90",
        "TimeOut": "30",
        "StatusCallback": callback,
        "StatusCallbackEvents": "terminal,answered",
    }
    endpoint = f"https://{host}/v1/Accounts/{account}/Calls/connect"
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            response = await client.post(endpoint, auth=(api_key, api_token), data=form)
        response.raise_for_status()
        try:
            payload = response.json()
            call_data = payload.get("Call", payload)
        except (ValueError, json.JSONDecodeError):
            root = ElementTree.fromstring(response.text)
            call_data = {child.tag: child.text for child in root.iter() if len(child) == 0}
        call_sid = call_data.get("Sid") or call_data.get("sid")
        if not isinstance(call_sid, str) or not call_sid or len(call_sid) > 128:
            raise RuntimeError("Exotel returned no usable call identifier")
        status = _map_exotel_status(call_data.get("Status") or call_data.get("status"))
        update_attempt(attempt["id"], status, call_sid=call_sid)
        return {"status": status}
    except httpx.HTTPStatusError as error:
        provider_status = error.response.status_code
        status = "failed" if 400 <= provider_status < 500 else "unknown"
        update_attempt(attempt["id"], status, error_code=str(provider_status))
        return {"status": status, "reason": "Exotel rejected or could not confirm the call."}
    except Exception as error:
        update_attempt(attempt["id"], "unknown", error_code=type(error).__name__)
        return {"status": "unknown", "reason": "Call result is uncertain; automatic retry blocked."}


def validate_exotel_webhook(provided_secret: str | None) -> bool:
    expected = os.getenv("EXOTEL_WEBHOOK_SECRET", "").strip()
    return bool(expected and provided_secret and hmac.compare_digest(expected, provided_secret))


def _form_value(form: FormData | dict[str, list[str]], name: str) -> str | None:
    if hasattr(form, "getlist"):
        values = form.getlist(name)
        return values[0] if values else None
    values = form.get(name) or [None]
    return values[0]


def update_from_exotel_callback(form: FormData | dict[str, list[str]]) -> bool:
    call_sid = _form_value(form, "CallSid")
    if not call_sid or len(call_sid) > 128:
        return False
    with get_connection() as connection:
        row = connection.execute(
            "SELECT id FROM call_attempts WHERE provider_call_sid = ?", (call_sid,)
        ).fetchone()
    if not row:
        return False
    status = _map_exotel_status(
        _form_value(form, "Status"), _form_value(form, "EventType")
    )
    return update_attempt(row["id"], status, call_sid=call_sid)


def get_incident_for_exotel_call(call_sid: str) -> dict | None:
    """Return only the incident content needed to speak one active call."""
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT i.* FROM call_attempts AS a
            JOIN incidents AS i ON i.id = a.incident_id
            WHERE a.provider_call_sid = ? AND a.call_status != 'failed'
            """,
            (call_sid,),
        ).fetchone()
    return dict(row) if row else None


def exotel_announcement_text(incident: dict) -> str:
    """Build a short factual English fallback for Exotel's trial TTS voice."""
    from datetime import timedelta

    created = str(incident.get("created_at") or "")
    try:
        moment = datetime.fromisoformat(created.replace("Z", "+00:00"))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        local_time = moment.astimezone(timezone(timedelta(hours=5, minutes=30)))
        reported_time = local_time.strftime("%d %B %Y at %I:%M %p")
    except (ValueError, OverflowError):
        reported_time = "time unavailable"
    address = incident.get("address")
    if address:
        location = str(address).strip()
    elif incident.get("latitude") is not None and incident.get("longitude") is not None:
        location = f"latitude {incident['latitude']}, longitude {incident['longitude']}"
    else:
        location = "location unavailable"
    category = str(incident.get("category") or "incident").replace("_", " ")
    summary = " ".join(str(incident.get("ai_summary") or "No visual summary available.").split())[:700]
    return (
        f"Namma Rakshane prototype alert. A {category} report was received on "
        f"{reported_time} near {location}. Unverified visual AI summary: {summary}. "
        "This is a prototype notification. No official emergency service has been contacted."
    )


def _map_provider_status(provider_status: str | None) -> str:
    return {
        "queued": "queued", "initiated": "initiated", "ringing": "ringing",
        "in-progress": "answered", "answered": "answered", "completed": "completed",
        "busy": "failed", "no-answer": "failed", "canceled": "failed",
        "failed": "failed",
    }.get(provider_status or "", "unknown")


def validate_twilio_callback(request_url: str, signature: str, form: FormData) -> bool:
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    if not token or not signature:
        return False
    from twilio.request_validator import RequestValidator

    return RequestValidator(token).validate(request_url, form, signature)


def update_from_twilio_callback(attempt_id: str, form: FormData | dict[str, list[str]]) -> bool:
    def value(name: str) -> str | None:
        if hasattr(form, "getlist"):
            return form.getlist(name)[0] if form.getlist(name) else None
        return (form.get(name) or [None])[0]

    status = _map_provider_status(value("CallStatus"))
    call_sid = value("CallSid")
    if call_sid and not _CALL_SID_PATTERN.fullmatch(call_sid):
        return False
    return update_attempt(attempt_id, status, call_sid=call_sid)


async def run_automatic_call(incident: dict) -> dict:
    """Prepare the message, then call only an opted-in test contact."""
    provider = _call_mode()
    if not _enabled() or provider not in {"twilio", "exotel"}:
        return {"status": "not_started"}
    if os.getenv("AUTO_TEST_CALLS_ENABLED", "false").strip().lower() != "true":
        return {"status": "not_started"}
    recipient = get_demo_contact(incident["category"])
    if not recipient:
        return {"status": "not_started"}
    from app.services.communication_workflow import prepare_kannada_audio

    communication = await prepare_kannada_audio(incident["id"])
    if not communication or communication["translation_status"] != "translated":
        return {"status": "not_started"}
    if provider == "twilio" and (
        communication["tts_status"] != "generated"
        or communication["tts_mode"] not in {"google", "bhashini", "google_fallback"}
    ):
        return {"status": "not_started"}
    if provider == "exotel":
        return await start_exotel_call(incident["id"], recipient)
    filename = communication.get("audio_filename")
    media_url = signed_media_url(filename or "")
    return await start_twilio_call(incident["id"], recipient, media_url)


def _require_operator_token(provided: str | None) -> None:
    configured = os.getenv("OPERATOR_API_TOKEN", "").strip()
    if not configured or not provided or not hmac.compare_digest(configured, provided):
        raise HTTPException(status_code=403, detail="Operator authorization required")


async def prepare_test_call(incident_id: str, token: str | None) -> dict:
    """Prepare protected Kannada text/audio for an operator to review first."""
    _require_operator_token(token)
    from app.services.communication_workflow import prepare_kannada_audio
    from app.services.incidents import get_incident

    incident = get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    communication = await prepare_kannada_audio(incident_id)
    if not communication:
        raise HTTPException(status_code=500, detail="Call preparation failed")
    if _call_mode() == "exotel":
        return {
            "incident_id": incident_id,
            "translation_status": (
                "translated" if communication["translation_status"] == "translated" else "fallback_english"
            ),
            "kannada_script": None,
            "message_text": exotel_announcement_text(incident),
            "tts_status": "provided_by_exotel_trial_voice",
            "tts_mode": "exotel",
        }
    return {
        "incident_id": incident_id,
        "translation_status": communication["translation_status"],
        "kannada_script": communication["kannada_script"],
        "tts_status": communication["tts_status"],
        "tts_mode": communication["tts_mode"],
    }


async def manually_start_test_call(incident_id: str, token: str | None) -> dict:
    _require_operator_token(token)
    provider = _call_mode()
    if not _enabled() or provider not in {"twilio", "exotel"}:
        raise HTTPException(status_code=409, detail="Test calls are disabled")
    from app.services.incidents import get_incident
    from app.services.communication_workflow import get_communication_status

    incident = get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    recipient = get_demo_contact(incident["category"])
    if not recipient:
        raise HTTPException(status_code=409, detail="No consenting demo contact configured")
    if provider == "exotel":
        return await start_exotel_call(incident_id, recipient)
    communication = get_communication_status(incident_id)
    if not communication or communication["translation_status"] != "translated" or communication["tts_status"] != "generated" or communication["tts_mode"] not in {"google", "bhashini", "google_fallback"}:
        raise HTTPException(status_code=409, detail="Verified Kannada audio is not ready")
    return await start_twilio_call(incident_id, recipient, signed_media_url(communication["audio_filename"]))

