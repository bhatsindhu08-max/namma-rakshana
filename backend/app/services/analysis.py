"""Image analysis helpers for local vision inference and explicit mock mode."""

import base64
import os
from typing import Any

import httpx


VISION_MODEL = os.getenv("LOCAL_VISION_MODEL", "qwen3-vl:2b-instruct")
OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")


class LocalVisionUnavailable(Exception):
    """Raised when the local vision server or model is unavailable."""

def analyze_image(_image_bytes: bytes) -> dict[str, Any]:
    """Return an explicit placeholder; this does not inspect the image."""
    return {
        "mode": "mock",
        "category": "uncertain",
        "summary": "Mock mode is active; no image analysis was performed.",
        "confidence": None,
        "needs_human_review": True,
        "limitations": [
            "No vision provider is configured.",
            "The image has not been assessed.",
        ],
    }


async def analyze_image_locally(image_bytes: bytes) -> dict[str, str]:
    """Describe an image using Ollama on this computer; never calls a cloud API."""
    encoded_image = base64.b64encode(image_bytes).decode("ascii")
    request_body = {
        "model": VISION_MODEL,
        "messages": [
            {
                "role": "user",
                "content": (
                    "Describe only what is directly visible in this image in one concise sentence. "
                    "Do not identify people, diagnose injuries, infer causes, or decide emergency severity. "
                    "If details are unclear, say so. This is only a draft observation for a human to review."
                ),
                "images": [encoded_image],
            }
        ],
        "stream": False,
        "think": False,
        "keep_alive": "5m",
        "options": {"num_ctx": 2048, "num_predict": 120, "temperature": 0.2},
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=2.0)) as client:
            response = await client.post(f"{OLLAMA_URL}/api/chat", json=request_body)
    except httpx.ConnectError as error:
        raise LocalVisionUnavailable(
            "Ollama is not running. Install and open Ollama, then install the local vision model."
        ) from error
    except httpx.TimeoutException as error:
        raise LocalVisionUnavailable(
            "Local image analysis took too long. Try a smaller image or wait for the model to finish loading."
        ) from error
    except httpx.RequestError as error:
        raise LocalVisionUnavailable("Could not reach the local Ollama vision server.") from error

    if response.status_code == 404:
        raise LocalVisionUnavailable(
            f"The local model is missing. In Terminal, run: ollama pull {VISION_MODEL}"
        )
    if response.status_code >= 400:
        raise LocalVisionUnavailable(f"The local vision model returned HTTP {response.status_code}.")

    try:
        result = response.json()
        summary = result.get("message", {}).get("content", "").strip()
    except (ValueError, AttributeError, TypeError) as error:
        raise LocalVisionUnavailable("The local model returned an unreadable response.") from error
    if not summary:
        raise LocalVisionUnavailable("The local vision model did not return a summary.")
    return {"summary": summary[:1000], "model": VISION_MODEL, "provider": "local"}
