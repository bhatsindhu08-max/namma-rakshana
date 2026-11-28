"""Persist translation/TTS preparation state without changing incident records."""

from datetime import datetime, timezone

from app.db.database import get_connection
from app.services.incidents import get_incident
from app.services.speech import TTSError, generate_kannada_audio
from app.services.translation import TranslationError, translate_incident


def _save_workflow(
    incident_id: str,
    *,
    translation_status: str,
    translation_error: str | None = None,
    kannada_script: str | None = None,
    tts_status: str = "not_started",
    tts_error: str | None = None,
    audio_filename: str | None = None,
    tts_mode: str | None = None,
) -> None:
    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO incident_communications (
                incident_id, translation_status, translation_error,
                kannada_script, tts_status, tts_error, audio_filename,
                tts_mode, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(incident_id) DO UPDATE SET
                translation_status = excluded.translation_status,
                translation_error = excluded.translation_error,
                kannada_script = excluded.kannada_script,
                tts_status = excluded.tts_status,
                tts_error = excluded.tts_error,
                audio_filename = excluded.audio_filename,
                tts_mode = excluded.tts_mode,
                updated_at = excluded.updated_at
            """,
            (
                incident_id,
                translation_status,
                translation_error,
                kannada_script,
                tts_status,
                tts_error,
                audio_filename,
                tts_mode,
                datetime.now(timezone.utc).isoformat(),
            ),
        )


async def prepare_kannada_audio(incident_id: str) -> dict | None:
    """Translate and synthesize from the stored incident; keep failures recorded."""
    incident = get_incident(incident_id)
    if incident is None:
        return None

    try:
        translation = await translate_incident(incident)
    except TranslationError:
        _save_workflow(
            incident_id,
            translation_status="failed",
            translation_error="Kannada translation failed; incident remains stored.",
            tts_status="not_started",
        )
        return get_communication_status(incident_id)

    if translation["status"] != "translated":
        _save_workflow(
            incident_id,
            translation_status=translation["status"],
            translation_error=None,
            tts_status="not_started",
        )
        return get_communication_status(incident_id)

    script = translation["kannada_call_script"]
    try:
        audio = await generate_kannada_audio(script, incident_id)
    except TTSError:
        _save_workflow(
            incident_id,
            translation_status="translated",
            kannada_script=script,
            tts_status="failed",
            tts_error="Kannada audio generation failed; incident remains stored.",
        )
        return get_communication_status(incident_id)

    _save_workflow(
        incident_id,
        translation_status="translated",
        kannada_script=script,
        tts_status=audio["status"],
        audio_filename=audio["audio_filename"],
        tts_mode=audio["mode"],
    )
    return get_communication_status(incident_id)


def get_communication_status(incident_id: str) -> dict | None:
    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM incident_communications WHERE incident_id = ?",
            (incident_id,),
        ).fetchone()
    return dict(row) if row else None
