"""Talks to the chat model, which Ollama runs on this computer."""

import json

import httpx

from ..config import settings


class LLMError(RuntimeError):
    """The chat model could not reply. The message tells the user what to do."""


# The model fills in this form instead of writing freely. Copying the evidence first makes it
# look at the files before it decides, and "found" is a clear yes or no for the program.
FORM = {
    "type": "object",
    "properties": {
        "evidence": {"type": "array", "items": {"type": "string"}},
        "found": {"type": "boolean"},
        "answer": {"type": "string"},
    },
    "required": ["evidence", "found", "answer"],
}


def generate(instructions: str, prompt: str) -> dict:
    request = {
        "model": settings.LLM_MODEL,
        "system": instructions,
        "prompt": prompt,
        "stream": False,
        "format": FORM,
        "options": {"temperature": 0, "seed": 1, "num_ctx": 4096, "num_predict": 700},
    }
    try:
        for _ in range(2):  # Ollama sometimes stops halfway, and a second try then works
            reply = httpx.post(f"{settings.OLLAMA_URL}/api/generate", json=request, timeout=180)
            if reply.status_code < 500:
                break
        reply.raise_for_status()
    except httpx.TimeoutException as error:
        raise LLMError("The chat model is taking too long. Try again in a minute.") from error
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 404:
            raise LLMError(f"Download the chat model first: ollama pull {settings.LLM_MODEL}") from error
        raise LLMError("The chat model stopped halfway. Please ask again.") from error
    except httpx.HTTPError as error:
        raise LLMError("The chat model is not running. Open Ollama, then try again.") from error
    try:
        return json.loads(reply.json()["response"])
    except json.JSONDecodeError:  # cut off before the form was complete
        return {"evidence": [], "found": False, "answer": ""}
