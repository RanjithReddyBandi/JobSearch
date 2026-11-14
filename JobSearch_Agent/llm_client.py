"""Environment-backed Groq and Gemini chat completion helpers."""

import logging
import os
from typing import Any

import requests

log = logging.getLogger(__name__)
_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off", ""}
GROQ_MAX_COMPLETION_TOKENS = 800


class LLMRateLimitError(RuntimeError):
    """Raised when an LLM provider rejects a request due to rate limiting."""


def _read_bool(name: str, default: bool = False) -> bool:
    """Read the boolean environment variable named by ``name``.

    ``default`` is returned only when the variable is unset.
    """
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ValueError(f"{name} must be a boolean value")


def _required_env(name: str) -> str:
    """Return the non-empty value of the environment variable named by ``name``."""
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set")
    return value


def _groq_model() -> str:
    """Select and return the Groq model configured through environment variables."""
    openai_selected = _read_bool("GROQ_OPENAI_MODEL")
    qwen_setting = os.getenv("GROQ_QWEN_MODEL_NAME", "false").strip()
    qwen_selected = (
        qwen_setting.lower() in _TRUE_VALUES
        if qwen_setting.lower() in _TRUE_VALUES | _FALSE_VALUES
        else False
    )
    if openai_selected == qwen_selected:
        raise ValueError(
            "Select exactly one Groq model with GROQ_OPENAI_MODEL=true or "
            "GROQ_QWEN_MODEL_NAME=true"
        )

    if openai_selected:
        model = os.getenv("GROQ_OPENAI_MODEL_NAME", "").strip()
    else:
        model = os.getenv("GROQ_QWEN_MODEL", "").strip()
    if not model:
        model = os.getenv("LLM_MODEL", "").strip()
    if not model and qwen_selected:
        model = "qwen/qwen3-32b"
    if not model:
        selected = "GROQ_OPENAI_MODEL_NAME" if openai_selected else "GROQ_QWEN_MODEL"
        raise RuntimeError(f"Set {selected} to the selected Groq model ID")
    return model


def selected_provider() -> tuple[str, str]:
    """Return the configured provider name and model ID; takes no parameters."""
    groq_selected = _read_bool("GROQ_BOOLEAN")
    gemini_selected = _read_bool("GEMINI_BOOLEAN")
    if groq_selected and gemini_selected:
        raise ValueError("Enable only one LLM provider at a time")
    if groq_selected:
        return "groq", _groq_model()
    if gemini_selected:
        model = os.getenv("GEMINI_MODEL_NAME", "").strip() or "gemini-2.5-flash"
        return "gemini", model
    return "none", ""


def _post_json(url: str, *, headers: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
    """POST ``payload`` to ``url`` with ``headers`` and return the JSON object."""
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=60)
        response.raise_for_status()
        result = response.json()
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status == 429:
            raise LLMRateLimitError("LLM request failed (HTTP 429)") from exc
        detail = f" (HTTP {status})" if status is not None else ""
        raise RuntimeError(f"LLM request failed{detail}") from exc
    except ValueError as exc:
        raise RuntimeError("LLM returned an invalid JSON response") from exc
    if not isinstance(result, dict):
        raise RuntimeError("LLM returned an unexpected response shape")
    return result


def generate_text(prompt: str, *, system_prompt: str, temperature: float = 0.0) -> str:
    """Generate text from ``prompt`` using the enabled provider.

    ``system_prompt`` sets the provider's system instruction, and ``temperature``
    controls generation randomness.
    """
    provider, model = selected_provider()
    if provider == "none":
        raise RuntimeError("No LLM provider is enabled")

    if provider == "groq":
        api_key = _required_env("GROQ_API_KEY")
        base_url = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
        result = _post_json(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            payload={
                "model": model,
                "temperature": temperature,
                "max_completion_tokens": GROQ_MAX_COMPLETION_TOKENS,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
            },
        )
        try:
            content = result["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("Groq returned an unexpected completion response") from exc
    else:
        api_key = _required_env("GEMINI_API_KEY")
        result = _post_json(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": api_key},
            payload={
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"},
            },
        )
        try:
            content = result["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("Gemini returned an unexpected completion response") from exc

    if not isinstance(content, str) or not content.strip():
        raise RuntimeError(f"{provider} returned an empty completion")
    log.info("Generated completion with provider=%s model=%s", provider, model)
    return content.strip()
