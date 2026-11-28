"""Secure Kannada TTS adapter with a clearly labeled silent local mock."""

import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from app.services.google_auth import GoogleCredentialsUnavailable, get_google_access_token
from app.services.bhashini import BhashiniError, text_to_kannada_audio

TTS_URL = "https://texttospeech.googleapis.com/v1/text:synthesize"
AUDIO_DIRECTORY = Path(__file__).resolve().parents[2] / "generated_audio"


class TTSError(RuntimeError):
    """A TTS provider failed or returned unusable audio."""


def _prepare_audio_directory() -> None:
    AUDIO_DIRECTORY.mkdir(parents=True, exist_ok=True, mode=0o700)


def _remove_expired_audio(retention_hours: int = 24) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=retention_hours)
    for path in AUDIO_DIRECTORY.glob("*"):
        if not path.is_file() or path.suffix not in {".wav", ".mp3"}:
            continue
        try:
            modified = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
            if modified < cutoff:
                path.unlink(missing_ok=True)
        except OSError:
            continue


def _write_private_audio(filename: str, data: bytes) -> Path:
    _prepare_audio_directory()
    destination = AUDIO_DIRECTORY / filename
    if destination.parent.resolve() != AUDIO_DIRECTORY.resolve():
        raise TTSError("Unsafe audio output path")
    try:
        descriptor = os.open(
            destination,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
        with os.fdopen(descriptor, "wb") as audio_file:
            audio_file.write(data)
    except OSError as error:
        raise TTSError("Could not securely store generated audio") from error
    return destination


def _create_silent_mock_wav(filename: str) -> Path:
    _prepare_audio_directory()
    destination = AUDIO_DIRECTORY / filename
    if destination.parent.resolve() != AUDIO_DIRECTORY.resolve():
        raise TTSError("Unsafe audio output path")
    try:
        with wave.open(str(destination), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\x00\x00" * 8000)
        destination.chmod(0o600)
    except OSError as error:
        raise TTSError("Could not securely store mock audio") from error
    return destination


async def _google_synthesize(text: str, timeout_seconds: float = 15.0) -> bytes:
    voice_name = os.getenv("TTS_VOICE", "kn-IN-Standard-B").strip()
    if not voice_name.startswith("kn-IN-"):
        raise TTSError("Configured TTS voice must be Kannada (kn-IN)")
    try:
        token = get_google_access_token()
    except GoogleCredentialsUnavailable as error:
        raise TTSError("Google TTS credentials are unavailable") from error

    payload = {
        "input": {"text": text},
        "voice": {"languageCode": "kn-IN", "name": voice_name},
        "audioConfig": {"audioEncoding": "MP3"},
    }
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.post(
                    TTS_URL,
                    headers={"Authorization": f"Bearer {token}"},
                    json=payload,
                )
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == 0:
                    await asyncio.sleep(0.2)
                    continue
            response.raise_for_status()
            audio_content = response.json().get("audioContent")
            if not isinstance(audio_content, str) or not audio_content:
                raise TTSError("TTS provider returned no audio")
            decoded = base64.b64decode(audio_content, validate=True)
            if not decoded:
                raise TTSError("TTS provider returned empty audio")
            return decoded
        except TTSError:
            raise
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as error:
            last_error = error
            if attempt == 0 and (
                not isinstance(error, httpx.HTTPStatusError)
                or error.response.status_code >= 500
            ):
                await asyncio.sleep(0.2)
                continue
            break
    raise TTSError("Kannada TTS provider request failed") from last_error


async def generate_kannada_audio(
    text: str,
    incident_id: str,
) -> dict[str, Any]:
    """Generate actual provider audio or an explicitly silent mock WAV."""
    if not text.strip():
        raise TTSError("Cannot synthesize an empty script")
    mode = os.getenv("TTS_MODE", "mock").strip().lower()
    _remove_expired_audio()
    filename_id = uuid.uuid4().hex
    if mode == "mock":
        filename = f"mock-{filename_id}.wav"
        path = _create_silent_mock_wav(filename)
        return {
            "mode": "mock",
            "status": "mock_audio",
            "incident_id": incident_id,
            "audio_filename": filename,
            "media_type": "audio/wav",
            "contains_speech": False,
            "path": str(path),
            "limitations": ["This file is silent mock audio; it contains no Kannada speech."],
        }
    if mode == "google":
        audio_bytes = await _google_synthesize(text)
        extension, media_type = ".mp3", "audio/mpeg"
    elif mode == "bhashini":
        try:
            audio_bytes = await text_to_kannada_audio(text)
        except BhashiniError as error:
            if os.getenv("BHASHINI_FALLBACK_TO_GOOGLE", "false").strip().lower() != "true":
                raise TTSError("Bhashini Kannada speech generation failed") from error
            audio_bytes = await _google_synthesize(text)
            mode = "google_fallback"
            extension, media_type = ".mp3", "audio/mpeg"
        if mode == "google_fallback":
            pass
        elif audio_bytes.startswith(b"RIFF") and audio_bytes[8:12] == b"WAVE":
            extension, media_type = ".wav", "audio/wav"
        elif audio_bytes.startswith(b"ID3") or (len(audio_bytes) > 1 and audio_bytes[0] == 0xFF and audio_bytes[1] & 0xE0 == 0xE0):
            extension, media_type = ".mp3", "audio/mpeg"
        else:
            raise TTSError("Bhashini returned an unsupported audio format")
    else:
        raise TTSError("TTS_MODE must be mock, bhashini, or google")

    filename = f"{filename_id}{extension}"
    path = _write_private_audio(filename, audio_bytes)
    return {
        "mode": mode,
        "status": "generated",
        "incident_id": incident_id,
        "audio_filename": filename,
        "media_type": media_type,
        "contains_speech": True,
        "path": str(path),
        "limitations": ["Synthetic speech can mispronounce Kannada names or locations."],
    }


def _generate_macos_english_wav(text: str, incident_id: str) -> dict[str, Any]:
    """Create spoken English audio locally with macOS speech; no cloud TTS needed."""
    if sys.platform != "darwin" or not shutil.which("say") or not shutil.which("afconvert"):
        raise TTSError("Local macOS speech tools are unavailable")
    if not text.strip():
        raise TTSError("Cannot synthesize an empty script")

    _prepare_audio_directory()
    _remove_expired_audio()
    filename = f"local-{uuid.uuid4().hex}.wav"
    try:
        with tempfile.TemporaryDirectory(prefix=".speech-", dir=AUDIO_DIRECTORY) as working_dir:
            aiff_path = str(Path(working_dir) / "message.aiff")
            wav_path = str(Path(working_dir) / "message.wav")
            subprocess.run(
                ["say", "-o", aiff_path, text],
                check=True,
                capture_output=True,
                timeout=45,
            )
            subprocess.run(
                ["afconvert", "-f", "WAVE", "-d", "LEI16@22050", aiff_path, wav_path],
                check=True,
                capture_output=True,
                timeout=20,
            )
            audio_bytes = Path(wav_path).read_bytes()
        if not audio_bytes.startswith(b"RIFF") or audio_bytes[8:12] != b"WAVE":
            raise TTSError("macOS speech returned an invalid WAV file")
        path = _write_private_audio(filename, audio_bytes)
    except (OSError, subprocess.SubprocessError) as error:
        raise TTSError("Could not generate local English speech") from error

    return {
        "mode": "local_macos_say",
        "status": "generated",
        "incident_id": incident_id,
        "audio_filename": filename,
        "media_type": "audio/wav",
        "contains_speech": True,
        "path": str(path),
        "limitations": ["English speech is synthesized locally with the Mac's built-in voice."],
    }


async def generate_local_english_audio(text: str, incident_id: str) -> dict[str, Any]:
    """Generate a playable English WAV locally, or raise when the host cannot."""
    return await asyncio.to_thread(_generate_macos_english_wav, text, incident_id)
