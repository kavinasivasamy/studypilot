"""Google Gemini AI integration with strict grounding and prompt-injection isolation."""

import json
import re
from typing import Any, Dict, List

import httpx

from app.config import DEFAULT_GEMINI_MODEL, get_gemini_api_key, is_gemini_configured


class GeminiNotConfiguredError(RuntimeError):
    """Raised when GEMINI_API_KEY is missing or unset."""


class GeminiAPIError(RuntimeError):
    """Raised when Gemini API returns an error or invalid response."""


GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


async def call_gemini(
    system_instruction: str,
    user_prompt: str,
    model: str | None = None,
    json_mode: bool = False,
    temperature: float = 0.2,
) -> str:
    if not is_gemini_configured():
        raise GeminiNotConfiguredError(
            "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY in backend/.env to enable AI analysis, comparison, gap synthesis, and chat."
        )

    api_key = get_gemini_api_key()
    target_model = model or DEFAULT_GEMINI_MODEL
    url = GEMINI_ENDPOINT.format(model=target_model)

    generation_config: Dict[str, Any] = {
        "temperature": temperature,
    }
    if json_mode:
        generation_config["responseMimeType"] = "application/json"

    payload: Dict[str, Any] = {
        "systemInstruction": {
            "parts": [{"text": system_instruction}]
        },
        "contents": [
            {
                "role": "user",
                "parts": [{"text": user_prompt}],
            }
        ],
        "generationConfig": generation_config,
    }

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(
                url,
                params={"key": api_key},
                json=payload,
                headers={"Content-Type": "application/json"},
            )
            if resp.status_code >= 400:
                detail = resp.text[:400]
                raise GeminiAPIError(f"Gemini API error ({resp.status_code}): {detail}")
            data = resp.json()
    except httpx.TimeoutException as exc:
        raise GeminiAPIError(f"Gemini API request timed out: {exc}") from exc
    except httpx.HTTPError as exc:
        raise GeminiAPIError(f"Gemini API HTTP failure: {exc}") from exc

    candidates = data.get("candidates") or []
    if not candidates:
        raise GeminiAPIError("Gemini API returned no candidates.")
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        raise GeminiAPIError("Gemini API returned empty content.")
    return text


def parse_json_response(raw_text: str) -> Dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)
