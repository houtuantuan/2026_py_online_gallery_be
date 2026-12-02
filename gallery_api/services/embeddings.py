import json
import ssl
from http.client import HTTPException, HTTPSConnection
from math import isfinite
from time import sleep

import certifi

MODEL = "gemini-embedding-2"


class GeminiRateLimit(RuntimeError):
    def __init__(self, retry_after: float | None, *, daily: bool = False):
        reason = "daily quota exceeded" if daily else "quota exceeded"
        super().__init__(f"Gemini returned HTTP 429 ({reason}).")
        self.retry_after = retry_after


def rate_limit_error(response) -> GeminiRateLimit:
    try:
        details = json.load(response).get("error", {}).get("details", [])
        quotas = [
            violation.get("quotaId", "")
            for detail in details
            for violation in detail.get("violations", [])
        ]
        if any("PerDay" in quota for quota in quotas):
            return GeminiRateLimit(None, daily=True)
        if not quotas or any("PerMinute" not in quota for quota in quotas):
            return GeminiRateLimit(None)
        for detail in details:
            delay = detail.get("retryDelay", "")
            if delay.endswith("s"):
                seconds = float(delay[:-1])
                if 0 <= seconds <= 65:
                    return GeminiRateLimit(seconds + 1)
    except (AttributeError, TypeError, ValueError):
        pass
    return GeminiRateLimit(None)


def request_embeddings(method: str, payload: dict, api_key: str, *, timeout: float = 15) -> dict:
    connection = HTTPSConnection(
        "generativelanguage.googleapis.com",
        timeout=timeout,
        context=ssl.create_default_context(cafile=certifi.where()),
    )
    try:
        connection.request(
            "POST",
            f"/v1beta/models/{MODEL}:{method}",
            body=json.dumps(payload),
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        )
        with connection.getresponse() as response:
            if response.status == 429:
                raise rate_limit_error(response)
            if response.status != 200:
                raise RuntimeError(f"Gemini returned HTTP {response.status}.")
            try:
                data = json.load(response)
            except (KeyError, TypeError, ValueError):
                raise RuntimeError("Gemini did not return a usable embedding.") from None
    except (OSError, HTTPException):
        raise RuntimeError("Could not connect to Gemini.") from None
    finally:
        connection.close()
    if not isinstance(data, dict):
        raise RuntimeError("Gemini did not return a usable embedding.")
    return data


def vector_values(embedding: dict) -> list[float]:
    values = embedding.get("values") if isinstance(embedding, dict) else None
    if not isinstance(values, list) or not values or any(
        not isinstance(value, (float, int)) or not isfinite(value) for value in values
    ):
        raise RuntimeError("Gemini did not return a usable embedding.")
    return values



def embed_text(text: str, api_key: str, *, timeout: float = 15) -> list[float]:
    data = request_embeddings(
        "embedContent", {"content": {"parts": [{"text": text}]}}, api_key, timeout=timeout
    )
    return vector_values(data.get("embedding"))


def embed_texts(texts: list[str], api_key: str) -> list[list[float]]:
    requests = [
        {"model": f"models/{MODEL}", "content": {"parts": [{"text": text}]}}
        for text in texts
    ]
    for attempt in range(3):
        try:
            data = request_embeddings("batchEmbedContents", {"requests": requests}, api_key)
            break
        except GeminiRateLimit as error:
            if error.retry_after is None or attempt == 2:
                raise
            print(f"Waiting {error.retry_after:.0f}s for Gemini's minute quota.", flush=True)
            sleep(error.retry_after)
    embeddings = data.get("embeddings")
    if not isinstance(embeddings, list) or len(embeddings) != len(texts):
        raise RuntimeError("Gemini returned an unexpected number of embeddings.")
    return [vector_values(embedding) for embedding in embeddings]
