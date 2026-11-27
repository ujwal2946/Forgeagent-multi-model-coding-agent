from __future__ import annotations

import logging
import time
from typing import Any, Callable

import requests

from config import OLLAMA_BASE_URL, OLLAMA_MODEL


logger = logging.getLogger(__name__)

DEFAULT_SYSTEM_PROMPT = (
    "You are a coding assistant. "
    "Return correct, concise and executable code."
)

RETRYABLE_STATUS_CODES = {
    429,
    500,
    502,
    503,
    504,
}

# Maximum HTTP requests for one generate_response call.
# Includes transport retries and truncation recovery.
MAX_REQUEST_ATTEMPTS = 3

CONNECT_TIMEOUT_SECONDS = 10
REQUEST_TIMEOUT_SECONDS = 600

DEFAULT_OUTPUT_TOKENS = 4096
FAST_OUTPUT_TOKENS = 2048

DEFAULT_CONTEXT_SIZE = 8192

MAX_OUTPUT_TOKENS = 8192
MAX_CONTEXT_SIZE = 16384


class OllamaResponseError(RuntimeError):
    """The server returned an unusable response."""


class OllamaTruncatedResponseError(OllamaResponseError):
    """Generation stopped before a complete response was available."""

    def __init__(
        self,
        message: str,
        raw_response: str | None = None,
    ) -> None:
        super().__init__(message)
        self.raw_response = raw_response


def _base_url() -> str:
    return OLLAMA_BASE_URL.rstrip("/")


def _canonical_model_name(model_id: str) -> str:
    normalized = model_id.strip()

    if ":" not in normalized.rsplit("/", 1)[-1]:
        return f"{normalized}:latest"

    return normalized


def _positive_integer(
    value: int | None,
    default: int,
    name: str,
) -> int:
    if value is None:
        return default

    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value <= 0
    ):
        raise ValueError(
            f"{name} must be a positive integer."
        )

    return value


def list_installed_models() -> list[str]:
    url = f"{_base_url()}/api/tags"

    try:
        response = requests.get(
            url,
            timeout=(
                CONNECT_TIMEOUT_SECONDS,
                15,
            ),
        )
        response.raise_for_status()

    except requests.Timeout as error:
        raise RuntimeError(
            "Ollama did not respond to the model-list request."
        ) from error

    except requests.ConnectionError as error:
        raise RuntimeError(
            "Cannot connect to Ollama. "
            "Ensure Ollama is running."
        ) from error

    except requests.RequestException as error:
        raise RuntimeError(
            f"Could not read installed Ollama models: {error}"
        ) from error

    try:
        data = response.json()
    except ValueError as error:
        raise OllamaResponseError(
            "Ollama returned invalid JSON for the model list."
        ) from error

    if not isinstance(data, dict):
        raise OllamaResponseError(
            "Ollama returned an invalid model-list response."
        )

    raw_models = data.get("models", [])

    if not isinstance(raw_models, list):
        raise OllamaResponseError(
            "Ollama model-list response contains an invalid models field."
        )

    installed: list[str] = []

    for raw_model in raw_models:
        if not isinstance(raw_model, dict):
            continue

        model_name = (
            raw_model.get("name")
            or raw_model.get("model")
        )

        if (
            isinstance(model_name, str)
            and model_name.strip()
            and model_name not in installed
        ):
            installed.append(model_name)

    return installed


def is_model_installed(
    model_id: str,
    installed_models: list[str] | None = None,
) -> bool:
    available = (
        installed_models
        if installed_models is not None
        else list_installed_models()
    )

    normalized = _canonical_model_name(model_id)

    return normalized in {
        _canonical_model_name(name)
        for name in available
    }


def validate_installed_models(
    model_ids: list[str] | tuple[str, ...],
) -> list[str]:
    installed = list_installed_models()

    missing = [
        model_id
        for model_id in model_ids
        if not is_model_installed(
            model_id,
            installed,
        )
    ]

    if missing:
        raise ValueError(
            "The following Ollama models are not installed: "
            + ", ".join(missing)
        )

    return installed


def _error_detail(
    response: requests.Response,
) -> str:
    try:
        body = response.json()

        if isinstance(body, dict):
            error = body.get("error")

            if error:
                return str(error)[:1000]

    except ValueError:
        pass

    return (
        response.text.strip()[:1000]
        or response.reason
        or "No error details provided."
    )


def generate_response(
    prompt: str,
    model_id: str | None = None,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    response_format: str | dict[str, Any] | None = None,
    max_tokens: int | None = None,
    context_size: int | None = None,
    keep_alive: str = "10m",
    fast_mode: bool = False,
    max_request_attempts: int | None = None,
    allow_truncation_retry: bool = True,
    request_timeout_seconds: int | None = None,
    request_observer: Callable[[dict[str, object]], None] | None = None,
) -> str:
    """
    Generate one complete response.

    - Preserves the existing public function signature.
    - Never returns an explicitly truncated response.
    - Allows one larger regeneration after truncation.
    - Does not concatenate partial JSON or partial source files.
    - Retries transient HTTP failures within a bounded request budget.
    - Does not automatically retry read timeouts.

    ``max_request_attempts``, ``allow_truncation_retry``, and
    ``request_timeout_seconds`` let a caller impose a stricter budget for a
    stage that already owns its own retry policy. They default to the
    established client behavior.
    """
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Prompt cannot be empty.")

    selected_model = (
        model_id or OLLAMA_MODEL
    ).strip()

    if not selected_model:
        raise ValueError("A model ID is required.")

    effective_tokens = _positive_integer(
        max_tokens,
        FAST_OUTPUT_TOKENS if fast_mode else DEFAULT_OUTPUT_TOKENS,
        "max_tokens",
    )

    effective_context = _positive_integer(
        context_size,
        DEFAULT_CONTEXT_SIZE,
        "context_size",
    )

    if effective_tokens > MAX_OUTPUT_TOKENS:
        raise ValueError(
            f"max_tokens cannot exceed {MAX_OUTPUT_TOKENS} "
            "with this local configuration."
        )

    if effective_context > MAX_CONTEXT_SIZE:
        raise ValueError(
            f"context_size cannot exceed {MAX_CONTEXT_SIZE} "
            "with this local configuration."
        )

    if effective_tokens >= effective_context:
        raise ValueError(
            "context_size must be larger than max_tokens "
            "to leave room for the prompt."
        )

    effective_attempt_limit = _positive_integer(
        max_request_attempts,
        MAX_REQUEST_ATTEMPTS,
        "max_request_attempts",
    )

    if effective_attempt_limit > MAX_REQUEST_ATTEMPTS:
        raise ValueError(
            "max_request_attempts cannot exceed "
            f"{MAX_REQUEST_ATTEMPTS}."
        )

    effective_request_timeout = _positive_integer(
        request_timeout_seconds,
        REQUEST_TIMEOUT_SECONDS,
        "request_timeout_seconds",
    )

    if effective_request_timeout > REQUEST_TIMEOUT_SECONDS:
        raise ValueError(
            "request_timeout_seconds cannot exceed "
            f"{REQUEST_TIMEOUT_SECONDS}."
        )

    def report_request(
        request_attempt: int,
        started: float,
        completion_reason: str,
        output_tokens: int | None = None,
    ) -> None:
        """Record request metadata only; never include prompt content."""
        elapsed_seconds = round(time.perf_counter() - started, 2)
        event: dict[str, object] = {
            "model_id": selected_model,
            "request_attempt": request_attempt,
            "elapsed_seconds": elapsed_seconds,
            "completion_reason": completion_reason,
            "output_tokens": output_tokens,
        }
        logger.info(
            "Ollama request model=%s attempt=%s elapsed=%.2fs "
            "completion_reason=%s output_tokens=%s",
            selected_model,
            request_attempt,
            elapsed_seconds,
            completion_reason,
            output_tokens,
        )

        if request_observer is not None:
            try:
                request_observer(event)
            except Exception:
                # Observability must not change a generation result.
                logger.exception("Ollama request observer failed.")

    url = f"{_base_url()}/api/chat"

    payload: dict[str, Any] = {
        "model": selected_model,
        "messages": [
            {
                "role": "system",
                "content": system_prompt,
            },
            {
                "role": "user",
                "content": prompt,
            },
        ],
        "stream": False,
        "keep_alive": keep_alive,
        "options": {
            "temperature": 0,
            "num_predict": effective_tokens,
            "num_ctx": effective_context,
        },
    }

    if response_format is not None:
        payload["format"] = response_format

    truncation_retry_used = False

    for attempt in range(1, effective_attempt_limit + 1):
        started = time.perf_counter()

        try:
            response = requests.post(
                url,
                json=payload,
                timeout=(
                    CONNECT_TIMEOUT_SECONDS,
                    effective_request_timeout,
                ),
            )

        except requests.Timeout as error:
            report_request(attempt, started, "read_timeout")
            # A timeout does not prove the server stopped generating.
            # Avoid submitting another expensive request automatically.
            raise RuntimeError(
                f"Model {selected_model} timed out. "
                "The client will not automatically submit a duplicate "
                "generation request. Check the Ollama terminal."
            ) from error

        except requests.ConnectionError as error:
            report_request(attempt, started, "connection_error")
            raise RuntimeError(
                "Cannot connect to Ollama, or the connection was lost. "
                "Ensure Ollama is running and check its terminal."
            ) from error

        except requests.RequestException as error:
            report_request(attempt, started, "request_error")
            raise RuntimeError(
                f"Ollama request failed: {error}"
            ) from error

        if response.status_code in RETRYABLE_STATUS_CODES:
            detail = _error_detail(response)
            completion_reason = f"http_{response.status_code}"
            report_request(attempt, started, completion_reason)

            if attempt < effective_attempt_limit:
                logger.warning(
                    "Ollama HTTP %s for %s; retry %s/%s.",
                    response.status_code,
                    selected_model,
                    attempt,
                    effective_attempt_limit,
                )

                time.sleep(min(attempt * 2, 5))
                continue

            raise RuntimeError(
                f"Ollama HTTP {response.status_code} after "
                f"{attempt} requests: {detail}"
            )

        if not response.ok:
            report_request(
                attempt,
                started,
                f"http_{response.status_code}",
            )
            raise RuntimeError(
                f"Ollama HTTP {response.status_code}: "
                f"{_error_detail(response)}"
            )

        try:
            data = response.json()
        except ValueError as error:
            report_request(attempt, started, "invalid_http_json")
            raise OllamaResponseError(
                "Ollama returned an invalid HTTP JSON response."
            ) from error

        if not isinstance(data, dict):
            report_request(attempt, started, "invalid_response")
            raise OllamaResponseError(
                "Ollama returned an invalid response object."
            )

        if data.get("error"):
            report_request(attempt, started, "model_error")
            raise OllamaResponseError(
                f"Ollama error: {data['error']}"
            )

        message = data.get("message")

        if not isinstance(message, dict):
            report_request(attempt, started, "missing_message")
            raise OllamaResponseError(
                f"Model {selected_model} returned no message object."
            )

        content = message.get("content")

        if not isinstance(content, str):
            report_request(attempt, started, "non_text_content")
            raise OllamaResponseError(
                f"Model {selected_model} returned non-text content."
            )

        reason = str(
            data.get("done_reason") or ""
        ).strip().lower()

        generated_tokens = data.get("eval_count")
        prompt_tokens = data.get("prompt_eval_count")

        explicitly_truncated = reason in {
            "length",
            "max_tokens",
            "max_length",
        }

        # Conservative fallback for responses without a finish reason.
        likely_limit_reached = (
            not reason
            and isinstance(generated_tokens, int)
            and generated_tokens >= effective_tokens
        )

        truncated = (
            explicitly_truncated
            or likely_limit_reached
        )

        output_tokens = (
            generated_tokens
            if isinstance(generated_tokens, int)
            else None
        )
        report_request(
            attempt,
            started,
            "truncated" if truncated else (reason or "completed"),
            output_tokens,
        )

        if truncated:
            new_tokens = min(
                effective_tokens * 2,
                MAX_OUTPUT_TOKENS,
            )

            can_retry = (
                allow_truncation_retry
                and not truncation_retry_used
                and attempt < effective_attempt_limit
                and new_tokens > effective_tokens
            )

            if not can_retry:
                raise OllamaTruncatedResponseError(
                    f"Model {selected_model} reached its output limit "
                    f"({effective_tokens} tokens). Partial code was "
                    "rejected. Request a smaller implementation or "
                    "generate the project in separate stages.",
                    raw_response=content,
                )

            # Use observed prompt tokens when available.
            prompt_allowance = (
                prompt_tokens
                if isinstance(prompt_tokens, int)
                and prompt_tokens > 0
                else effective_context - effective_tokens
            )

            required_context = (
                prompt_allowance + new_tokens + 512
            )

            if required_context > MAX_CONTEXT_SIZE:
                raise OllamaTruncatedResponseError(
                    "The prompt and expanded output budget exceed "
                    "the configured context limit. Partial code was "
                    "rejected. Split generation into smaller stages."
                )

            new_context = max(
                effective_context,
                required_context,
            )

            logger.warning(
                "%s reached its output limit. Regenerating the "
                "complete response once with %s output tokens "
                "and context size %s.",
                selected_model,
                new_tokens,
                new_context,
            )

            effective_tokens = new_tokens
            effective_context = new_context

            payload["options"]["num_predict"] = effective_tokens
            payload["options"]["num_ctx"] = effective_context

            truncation_retry_used = True
            continue

        if data.get("done") is False:
            raise OllamaResponseError(
                "Ollama returned an unfinished non-streaming response. "
                "Partial output was rejected."
            )

        if not content.strip():
            raise OllamaResponseError(
                f"Model {selected_model} returned an empty response."
            )

        return content

    raise RuntimeError(
        f"Ollama model {selected_model} exhausted its request budget."
    )
