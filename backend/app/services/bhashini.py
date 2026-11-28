"""Small Bhashini ULCA translation/TTS client using credentials from env."""

import base64
import os
from typing import Any

import httpx

CONFIG_URL = "https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline"


class BhashiniError(RuntimeError):
    """Bhashini credentials, pipeline configuration, or inference failed."""


def _credentials() -> tuple[str, str, str]:
    user_id = os.getenv("BHASHINI_USER_ID", "").strip()
    api_key = os.getenv("BHASHINI_ULCA_API_KEY", "").strip()
    pipeline_id = os.getenv("BHASHINI_PIPELINE_ID", "").strip()
    if not user_id or not api_key or not pipeline_id:
        raise BhashiniError("Bhashini credentials or pipeline ID are not configured")
    return user_id, api_key, pipeline_id


async def _config(task_type: str, language: dict[str, str]) -> tuple[dict[str, Any], dict[str, str]]:
    user_id, api_key, pipeline_id = _credentials()
    body = {
        "pipelineTasks": [{"taskType": task_type, "config": {"language": language}}],
        "pipelineRequestConfig": {"pipelineId": pipeline_id},
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                CONFIG_URL,
                headers={"userID": user_id, "ulcaApiKey": api_key},
                json=body,
            )
        response.raise_for_status()
        data = response.json()
        endpoint = data["pipelineInferenceAPIEndPoint"]
        url = endpoint["callbackUrl"]
        auth = endpoint["inferenceApiKey"]
        if not isinstance(url, str) or not url.startswith("https://"):
            raise BhashiniError("Bhashini returned an invalid inference endpoint")
        if not isinstance(auth, dict) or not auth.get("name") or not auth.get("value"):
            raise BhashiniError("Bhashini returned no inference authorization")
        task_configs = next(
            item["config"] for item in data["pipelineResponseConfig"]
            if item.get("taskType") == task_type
        )
        if not isinstance(task_configs, list):
            raise BhashiniError("Bhashini returned no task configuration")
        for item in task_configs:
            configured_language = item.get("language", {})
            if all(configured_language.get(key) == value for key, value in language.items()):
                service_id = item.get("serviceId")
                if service_id:
                    return {"serviceId": service_id, **language}, {
                        "url": url,
                        "header_name": str(auth["name"]),
                        "header_value": str(auth["value"]),
                    }
        raise BhashiniError(f"No Bhashini {task_type} service matches the requested language")
    except BhashiniError:
        raise
    except (httpx.HTTPError, ValueError, KeyError, TypeError, StopIteration) as error:
        raise BhashiniError("Bhashini pipeline configuration request failed") from error


async def translate_english_to_kannada(text: str) -> str:
    language = {"sourceLanguage": "en", "targetLanguage": "kn"}
    config, endpoint = await _config("translation", language)
    payload = {
        "pipelineTasks": [{"taskType": "translation", "config": config}],
        "inputData": {"input": [{"source": text}]},
    }
    return await _infer_text(payload, endpoint)


async def _infer_text(payload: dict[str, Any], endpoint: dict[str, str]) -> str:
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                endpoint["url"],
                headers={endpoint["header_name"]: endpoint["header_value"]},
                json=payload,
            )
        response.raise_for_status()
        data = response.json()
        output = data["pipelineResponse"][0]["output"][0]
        translated = output.get("target") or output.get("source")
        if not isinstance(translated, str) or not translated.strip():
            raise BhashiniError("Bhashini returned no translated text")
        return translated
    except BhashiniError:
        raise
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as error:
        raise BhashiniError("Bhashini translation request failed") from error


async def text_to_kannada_audio(text: str) -> bytes:
    language = {"sourceLanguage": "kn"}
    config, endpoint = await _config("tts", language)
    config.update({"gender": os.getenv("BHASHINI_TTS_GENDER", "female"), "samplingRate": 8000})
    payload = {
        "pipelineTasks": [{"taskType": "tts", "config": config}],
        "inputData": {"input": [{"source": text}]},
    }
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            response = await client.post(
                endpoint["url"],
                headers={endpoint["header_name"]: endpoint["header_value"]},
                json=payload,
            )
        response.raise_for_status()
        data = response.json()
        audio_item = data["pipelineResponse"][0]["audio"][0]
        encoded = audio_item.get("audioContent")
        if not isinstance(encoded, str) or not encoded:
            raise BhashiniError("Bhashini returned no speech audio")
        audio = base64.b64decode(encoded, validate=True)
        if not audio:
            raise BhashiniError("Bhashini returned empty speech audio")
        return audio
    except BhashiniError:
        raise
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as error:
        raise BhashiniError("Bhashini text-to-speech request failed") from error
