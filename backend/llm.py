"""Free-tier LLM adapter (Groq or Gemini).

The LLM is used ONLY to turn free text into structured facts. Every memory
decision is still made by the rules in engine.py.

Configure in .env:
    LLM_PROVIDER=groq | gemini | none
    LLM_API_KEY=...
    LLM_MODEL=...        (copy the exact model ID from your provider console)
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
PROVIDERS = ("groq", "gemini", "none")


class LLMError(RuntimeError):
    """The provider answered, but not in a usable way."""


class LLMUnavailable(LLMError):
    """Not configured, unreachable, or rate-limited."""


def _is_placeholder(v: str) -> bool:
    v = v.strip().lower()
    return v.startswith("paste") or v in ("your-key", "your-api-key", "xxx", "changeme")


# ---------- pure request/response helpers (unit-tested) ----------

def groq_body(model: str, system: str, user: str,
              reasoning_effort: str | None = None) -> dict:
    body = {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
    }
    if reasoning_effort:   # reasoning models (e.g. gpt-oss): "low" saves tokens
        body["reasoning_effort"] = reasoning_effort
    return body


def parse_groq(payload: dict) -> str:
    return payload["choices"][0]["message"]["content"]


def gemini_body(system: str, user: str) -> dict:
    return {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
    }


def parse_gemini(payload: dict) -> str:
    parts = payload["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts)


_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def parse_json_text(text: str) -> dict:
    """Parse model output as a JSON object. Raises ValueError if it isn't one."""
    data = json.loads(_FENCE.sub("", text or ""))
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


# ---------- client ----------

class LLMClient:
    def __init__(self, provider: str | None = "none", api_key: str | None = None,
                 model: str | None = None, timeout: float = 20.0,
                 min_interval: float = 2.0, reasoning_effort: str | None = None,
                 max_retry_wait: float = 30.0):
        provider = (provider or "none").strip().lower()
        if provider not in PROVIDERS:
            raise ValueError(f"LLM_PROVIDER must be one of {PROVIDERS}, got {provider!r}")
        self.provider = provider
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip()
        self.timeout = timeout
        self.min_interval = min_interval   # pacing to stay under free-tier RPM
        self.reasoning_effort = (reasoning_effort or "").strip().lower() or None
        self.max_retry_wait = max_retry_wait
        self._lock = threading.Lock()
        self._last_call = 0.0

    @property
    def enabled(self) -> bool:
        return (self.provider != "none" and bool(self.api_key) and bool(self.model)
                and not _is_placeholder(self.api_key) and not _is_placeholder(self.model))

    def describe(self) -> str:
        if self.provider == "none":
            return "off (structured input only)"
        if not self.api_key or not self.model:
            return f"{self.provider}: missing LLM_API_KEY or LLM_MODEL in .env"
        if _is_placeholder(self.api_key) or _is_placeholder(self.model):
            return f"{self.provider}: LLM_API_KEY or LLM_MODEL in .env is still a placeholder"
        return f"{self.provider}/{self.model}"

    def _pace(self) -> None:
        with self._lock:
            wait = self.min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()

    def _post(self, system: str, user: str):
        import httpx  # imported here so the rest of the app works without it

        self._pace()
        try:
            if self.provider == "groq":
                return httpx.post(GROQ_URL, json=groq_body(self.model, system, user,
                                                           self.reasoning_effort),
                                  headers={"Authorization": f"Bearer {self.api_key}"},
                                  timeout=self.timeout)
            return httpx.post(GEMINI_URL.format(model=self.model),
                              json=gemini_body(system, user),
                              headers={"x-goog-api-key": self.api_key},
                              timeout=self.timeout)
        except httpx.HTTPError as e:
            raise LLMUnavailable(f"Could not reach {self.provider} ({e.__class__.__name__}).")

    def complete_json(self, system: str, user: str) -> dict:
        """Send one prompt; return the parsed JSON object.

        Raises LLMUnavailable (config/network/429), LLMError (bad response
        shape) or ValueError (reply was not a JSON object).
        """
        if not self.enabled:
            raise LLMUnavailable(f"LLM is {self.describe()}. Send structured facts instead.")

        r = self._post(system, user)
        if r.status_code == 429:
            # Free-tier limit: wait as instructed (if short) and retry once.
            wait = _retry_after(r, default=10.0)
            if wait <= self.max_retry_wait:
                time.sleep(wait)
                r = self._post(system, user)

        if r.status_code == 429:
            raise LLMUnavailable("Free-tier rate limit reached (HTTP 429). Wait a minute "
                                 "or use structured input.")
        if r.status_code in (401, 403):
            raise LLMUnavailable(f"{self.provider} rejected the API key (HTTP {r.status_code}). "
                                 "Check LLM_API_KEY in .env.")
        if r.status_code == 404:
            raise LLMUnavailable(f"{self.provider} says model '{self.model}' was not found "
                                 "(HTTP 404). Check LLM_MODEL in .env.")
        if r.status_code >= 400:
            raise LLMUnavailable(f"{self.provider} returned HTTP {r.status_code}: "
                                 f"{r.text[:200]}")
        try:
            payload = r.json()
            text = parse_groq(payload) if self.provider == "groq" else parse_gemini(payload)
        except (KeyError, IndexError, TypeError, ValueError):
            raise LLMError(f"Unexpected response format from {self.provider}.")
        return parse_json_text(text)


def _retry_after(r, default: float) -> float:
    try:
        return max(0.0, float(r.headers.get("retry-after", default)))
    except (TypeError, ValueError):
        return default


def from_env() -> LLMClient:
    return LLMClient(
        provider=os.getenv("LLM_PROVIDER", "none"),
        api_key=os.getenv("LLM_API_KEY"),
        model=os.getenv("LLM_MODEL"),
        timeout=float(os.getenv("LLM_TIMEOUT", "20")),
        min_interval=float(os.getenv("LLM_MIN_INTERVAL", "2")),
        reasoning_effort=os.getenv("LLM_REASONING_EFFORT"),
    )
