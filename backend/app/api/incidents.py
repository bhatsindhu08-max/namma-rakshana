"""Incident API endpoints."""

import os
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, File, Form, Header, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, PlainTextResponse, Response
from starlette.datastructures import FormData

from app.models.incident import IncidentCreate, IncidentStatusUpdate, NotificationStatusUpdate
from app.services.incidents import (
    IdempotencyConflict,
    create_incident_with_status,
    get_incident,
    list_incidents,
    update_incident_status,
)
from app.services.analysis import LocalVisionUnavailable, analyze_image_locally

router = APIRouter(prefix="/incidents", tags=["incidents"])
notifications_router = APIRouter(prefix="/notifications", tags=["browser notifications"])
webhook_router = APIRouter(prefix="/webhooks", tags=["provider callbacks"])
media_router = APIRouter(prefix="/media", tags=["call media"])


PHOTO_DIR = Path(
    os.getenv(
        "INCIDENT_PHOTO_DIR",
        str(Path(__file__).resolve().parents[2] / "storage" / "incident_photos"),
    )
).expanduser()
MAX_PHOTO_BYTES = 8 * 1024 * 1024
PHOTO_SIGNATURES = {
    "image/jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
    "image/png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/webp": lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
}


def _create_report(report: IncidentCreate, background_tasks: BackgroundTasks, idempotency_key: str | None) -> dict:
    try:
        incident, created = create_incident_with_status(report, idempotency_key)
        if created:
            from app.services.browser_notifications import create_browser_notification, prepare_browser_notification

            notification = create_browser_notification(incident)
            background_tasks.add_task(prepare_browser_notification, notification["id"])
        if created and os.getenv("AUTO_TEST_CALLS_ENABLED", "false").lower() == "true":
            from app.services.calls import run_automatic_call

            background_tasks.add_task(run_automatic_call, incident)
        return incident
    except IdempotencyConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


async def _read_photo(photo: UploadFile) -> tuple[bytes, str]:
    media_type = (photo.content_type or "").lower()
    signature = PHOTO_SIGNATURES.get(media_type)
    if signature is None:
        raise HTTPException(status_code=415, detail="Photo must be JPEG, PNG, or WebP")
    content = await photo.read(MAX_PHOTO_BYTES + 1)
    if len(content) > MAX_PHOTO_BYTES:
        raise HTTPException(status_code=413, detail="Photo must be 8 MB or smaller")
    if not content or not signature(content):
        raise HTTPException(status_code=415, detail="The uploaded file is not a valid supported image")
    return content, media_type


@router.post("", status_code=status.HTTP_201_CREATED)
def submit_incident(
    report: IncidentCreate,
    background_tasks: BackgroundTasks,
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
    ),
) -> dict:
    """Validate and store a new incident report."""
    return _create_report(report, background_tasks, idempotency_key)


@router.post("/with-photo", status_code=status.HTTP_201_CREATED)
async def submit_incident_with_photo(
    background_tasks: BackgroundTasks,
    report_json: str = Form(..., description="JSON incident fields, including GPS coordinates"),
    photo: UploadFile = File(..., description="JPEG, PNG, or WebP photo; maximum 8 MB"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", min_length=1, max_length=128),
) -> dict:
    """Store a citizen report and its photo on this backend."""
    try:
        report_data = json.loads(report_json)
        report = IncidentCreate.model_validate(report_data)
    except (json.JSONDecodeError, TypeError, ValueError) as error:
        raise HTTPException(status_code=422, detail="report_json must contain valid incident JSON") from error

    content, media_type = await _read_photo(photo)
    photo_hash = hashlib.sha256(content).hexdigest()
    extension = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[media_type]
    photo_name = f"{photo_hash}{extension}"
    report.image_reference = f"sha256:{photo_hash}{extension}"

    PHOTO_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    PHOTO_DIR.chmod(0o700)
    photo_path = PHOTO_DIR / photo_name
    if not photo_path.exists():
        temporary_path = PHOTO_DIR / f".{uuid4().hex}.tmp"
        temporary_path.write_bytes(content)
        temporary_path.chmod(0o600)
        temporary_path.replace(photo_path)
    await photo.close()
    return _create_report(report, background_tasks, idempotency_key)


@router.post("/analyze-photo")
async def analyze_incident_photo(
    photo: UploadFile = File(..., description="JPEG, PNG, or WebP photo; maximum 8 MB"),
) -> dict[str, str]:
    """Analyze a photo with the local Ollama model; the image stays on this computer."""
    content, _media_type = await _read_photo(photo)
    await photo.close()
    try:
        return await analyze_image_locally(content)
    except LocalVisionUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.get("/{incident_id}/photo")
def get_incident_photo(incident_id: str) -> FileResponse:
    """Return a stored photo when its incident ID is known."""
    incident = get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    reference = incident.get("image_reference") or ""
    match = re.fullmatch(r"sha256:([0-9a-f]{64})\.(jpg|png|webp)", reference)
    if not match:
        raise HTTPException(status_code=404, detail="No photo is attached to this incident")
    photo_path = (PHOTO_DIR / f"{match.group(1)}.{match.group(2)}").resolve()
    if photo_path.parent != PHOTO_DIR.resolve() or not photo_path.is_file():
        raise HTTPException(status_code=404, detail="Photo file not found")
    media_type = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[match.group(2)]
    return FileResponse(photo_path, media_type=media_type, headers={"Cache-Control": "no-store"})


@router.post("/{incident_id}/test-call", status_code=202)
async def start_test_call(
    incident_id: str,
    authorization: str | None = Header(default=None),
) -> dict:
    """Manually request an explicitly enabled call to the configured test contact."""
    from app.services.calls import manually_start_test_call

    token = authorization.removeprefix("Bearer ") if authorization else None
    return await manually_start_test_call(incident_id, token)


@router.post("/{incident_id}/call-preparation")
async def prepare_test_call_content(
    incident_id: str,
    authorization: str | None = Header(default=None),
) -> dict:
    """Prepare Kannada speech for protected operator review; this never calls."""
    from app.services.calls import prepare_test_call

    token = authorization.removeprefix("Bearer ") if authorization else None
    return await prepare_test_call(incident_id, token)


@router.get("")
def get_incidents() -> list[dict]:
    """List reports, newest first."""
    return list_incidents()


@router.get("/public")
def get_public_incidents() -> list[dict]:
    """List community-safe report summaries without precise coordinates or photo references."""
    public_fields = (
        "id",
        "category",
        "ai_summary",
        "address",
        "needs_human_review",
        "status",
        "created_at",
    )
    return [
        {field: incident.get(field) for field in public_fields}
        for incident in list_incidents()
    ]


@router.get("/{incident_id}")
def get_incident_by_id(incident_id: str) -> dict:
    """Get one report."""
    incident = get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident


@router.patch("/{incident_id}/status")
def patch_incident_status(
    incident_id: str,
    update: IncidentStatusUpdate,
) -> dict:
    """Update a report's status."""
    incident = update_incident_status(incident_id, update.status)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident


@router.get("/{incident_id}/call-status")
def get_incident_call_status(incident_id: str) -> dict:
    """Read the current call state without implying human acknowledgement."""
    incident = get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    from app.services.browser_notifications import get_status_for_incident

    browser_status = get_status_for_incident(incident_id)
    return {
        "incident_id": incident["id"],
        "call_status": incident["call_status"],
        "browser_call_status": browser_status or "not_started",
        "human_acknowledged": False,
    }


@notifications_router.get("/incoming")
def list_incoming_notifications() -> list[dict]:
    """List prepared browser calls that are ready or currently being answered."""
    from app.services.browser_notifications import list_incoming

    return list_incoming()



@notifications_router.get("/by-incident/{incident_id}")
def get_browser_notification_for_incident(incident_id: str) -> dict:
    """Get notification state for the citizen report receipt."""
    from app.services.browser_notifications import get_notification_for_incident

    notification = get_notification_for_incident(incident_id)
    if notification is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    return notification


@notifications_router.patch("/{notification_id}/status")
def patch_browser_notification_status(notification_id: str, update: NotificationStatusUpdate) -> dict:
    """Update browser-call state after the recipient answers or declines."""
    from app.services.browser_notifications import InvalidNotificationTransition, update_status

    try:
        notification = update_status(notification_id, update.status)
    except InvalidNotificationTransition as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if notification is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    return notification


@notifications_router.get("/{notification_id}/audio")
def get_browser_notification_audio(notification_id: str) -> FileResponse:
    """Serve locally synthesized English audio through the same-origin app proxy."""
    from app.db.database import get_connection
    from app.services.speech import AUDIO_DIRECTORY

    with get_connection() as connection:
        row = connection.execute(
            "SELECT audio_filename, tts_mode FROM browser_notifications WHERE id = ?",
            (notification_id,),
        ).fetchone()
    if not row or row["tts_mode"] != "local_macos_say" or not row["audio_filename"]:
        raise HTTPException(status_code=404, detail="Speech audio is not available")
    filename = row["audio_filename"]
    if not re.fullmatch(r"local-[a-f0-9]{32}\.wav", filename):
        raise HTTPException(status_code=404, detail="Speech audio is not available")
    audio_path = (AUDIO_DIRECTORY / filename).resolve()
    if audio_path.parent != AUDIO_DIRECTORY.resolve() or not audio_path.is_file():
        raise HTTPException(status_code=404, detail="Speech audio is not available")
    return FileResponse(
        audio_path,
        media_type="audio/wav",
        headers={"Cache-Control": "no-store", "Content-Disposition": "inline"},
    )


@notifications_router.get("/{notification_id}")
def get_browser_notification(notification_id: str) -> dict:
    """Get one minimal browser-call notification and its expiring audio URL."""
    from app.services.browser_notifications import get_notification

    notification = get_notification(notification_id)
    if notification is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    return notification


@webhook_router.post("/twilio/status")
async def twilio_status_callback(request: Request) -> dict:
    from app.services.calls import update_from_twilio_callback, validate_twilio_callback

    raw_body = await request.body()
    form = FormData(parse_qsl(raw_body.decode("utf-8"), keep_blank_values=True))
    signature = request.headers.get("X-Twilio-Signature", "")
    base = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    callback_url = f"{base}{request.url.path}"
    if request.url.query:
        callback_url += f"?{request.url.query}"
    if not validate_twilio_callback(callback_url, signature, form):
        raise HTTPException(status_code=403, detail="Invalid provider signature")
    attempt_id = (parse_qs(request.url.query).get("attempt_id") or [None])[0]
    if not attempt_id or not update_from_twilio_callback(attempt_id, form):
        raise HTTPException(status_code=404, detail="Call attempt not found")
    return {"status": "accepted"}


@webhook_router.post("/exotel/status")
async def exotel_status_callback(request: Request) -> dict:
    """Accept Exotel call-state callbacks authenticated with a private URL token."""
    from app.services.calls import update_from_exotel_callback, validate_exotel_webhook

    if not validate_exotel_webhook(request.query_params.get("secret")):
        raise HTTPException(status_code=403, detail="Invalid provider callback token")
    body = await request.body()
    content_type = request.headers.get("content-type", "").lower()
    if "application/json" in content_type:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise HTTPException(status_code=400, detail="Invalid callback JSON") from error
        form = {key: [str(value)] for key, value in payload.items()} if isinstance(payload, dict) else {}
    else:
        form = FormData(parse_qsl(body.decode("utf-8"), keep_blank_values=True))
    if not update_from_exotel_callback(form):
        raise HTTPException(status_code=404, detail="Call attempt not found")
    return {"status": "accepted"}


@webhook_router.api_route("/exotel/announcement", methods=["GET", "HEAD"])
def exotel_announcement(request: Request) -> PlainTextResponse:
    """Serve one factual report script for Exotel's trial text-to-speech voice."""
    from app.services.calls import (
        exotel_announcement_text,
        get_incident_for_exotel_call,
        validate_exotel_webhook,
    )

    if not validate_exotel_webhook(request.query_params.get("secret")):
        raise HTTPException(status_code=403, detail="Invalid provider callback token")
    call_sid = request.query_params.get("CallSid") or request.query_params.get("call_sid")
    if not call_sid:
        raise HTTPException(status_code=400, detail="CallSid is required")
    incident = get_incident_for_exotel_call(call_sid)
    if incident is None:
        raise HTTPException(status_code=404, detail="Call attempt not found")
    message = "" if request.method == "HEAD" else exotel_announcement_text(incident)
    return PlainTextResponse(
        message,
        headers={"Cache-Control": "no-store"},
    )


@media_router.get("/{filename}")
def get_signed_call_media(filename: str, expires: int, signature: str) -> Response:
    from app.services.calls import get_generated_media, verify_media_signature

    if not verify_media_signature(filename, expires, signature):
        raise HTTPException(status_code=403, detail="Invalid or expired media link")
    media = get_generated_media(filename)
    if media is None:
        raise HTTPException(status_code=404, detail="Audio not found")
    content, media_type = media
    return Response(content, media_type=media_type, headers={"Cache-Control": "no-store"})
