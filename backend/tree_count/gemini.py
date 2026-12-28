import logging
from contextlib import nullcontext
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path
from time import perf_counter, sleep

import httpx2
from google import genai
from google.genai import errors, types
from pydantic import ValidationError

DEFAULT_MODEL = "gemini-3.5-flash-lite"
PROMPT_DIRECTORY = Path(__file__).resolve().parent / "prompts"
MAX_ATTEMPTS = 3
OVERLOAD_ATTEMPTS = 4
OVERLOAD_RETRY_SECONDS = 10
TRANSIENT_HTTP = {408, 502, 503, 504}
LOGGER = logging.getLogger(__name__)
STAGES = {
    "crown detection": "crown_detection",
    "species classification": "species_classification",
    "ambiguous species verification": "selective_verification",
}


@lru_cache(maxsize=None)
def read_prompt(filename):
    return (PROMPT_DIRECTORY / filename).read_text(encoding="utf-8").rstrip("\n")


class GeminiFailure(Exception):
    def __init__(self, message: str, stop_batch: bool = False, http_status: int | None = None):
        super().__init__(message)
        self.stop_batch = stop_batch
        self.http_status = http_status


def api_failure(error, attempts=MAX_ATTEMPTS):
    messages = {
        400: "Gemini rejected the request. Check the API key, model and input limits.",
        401: "Gemini rejected the API credentials.",
        403: "Gemini denied access. Check project permissions and model availability.",
        404: "Gemini model is unavailable for this API project. Select a different model.",
        429: "Gemini quota or rate limit reached. Check the project's quota before retrying.",
    }
    if error.code in TRANSIENT_HTTP:
        return GeminiFailure(
            f"Gemini is temporarily unavailable (HTTP {error.code}) after {attempts} attempts. Try again shortly.",
            stop_batch=True, http_status=error.code,
        )
    if error.code in messages:
        return GeminiFailure(messages[error.code], stop_batch=True, http_status=error.code)
    return GeminiFailure(f"Gemini returned HTTP {error.code}. Try again later.", stop_batch=True)


def retry_after_seconds(response):
    if response is None:
        return 0
    value = response.headers.get("Retry-After", "").strip()
    try:
        if value.isascii() and value.isdecimal():
            return float(int(value))
        retry_time = parsedate_to_datetime(value)
        if retry_time.tzinfo is None:
            retry_time = retry_time.replace(tzinfo=timezone.utc)
        return max(0, (retry_time - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, OverflowError):
        return 0


class GeminiAnalyzer:
    def __init__(self, model, api_key, *, on_retry=None, verification_model=None,
                 interactive=False, fallback_model=None):
        if not api_key:
            raise GeminiFailure("Gemini credentials are missing for tree counting.", stop_batch=True)
        self.model = model
        self.verification_model = verification_model
        self.on_retry = on_retry
        self.interactive = interactive
        self.fallback_model = fallback_model
        self.active_model = model
        self.serving_models = []
        self.requests = 0
        self.telemetry = None
        self._http_status = None
        self.client = genai.Client(
            api_key=api_key,
            enterprise=False,
            http_options=types.HttpOptions(
                api_version="v1beta",
                timeout=40_000 if interactive else 90_000,
                retry_options=types.HttpRetryOptions(attempts=1),
                client_args={"event_hooks": {"response": [self._record_status]}},
            ),
        )

    def close(self):
        self.client.close()

    def _record_status(self, response):
        self._http_status = response.status_code

    def _request(self, operation, model, call):
        primary_model = model
        primary_failure = None
        limit = MAX_ATTEMPTS if self.interactive else OVERLOAD_ATTEMPTS
        for attempt in range(1, limit + 1):
            if self.telemetry is not None:
                self.telemetry.check_cancelled()
            attempts = MAX_ATTEMPTS
            base_delay = 1
            self.requests += 1
            started = perf_counter()
            self._http_status = None
            entry = {"stage": STAGES.get(operation, "image_analysis"), "attempt": attempt, "model": model}
            switch_model = False
            fallback_unavailable = False
            try:
                response = call(model)
                usage = getattr(response, "usage_metadata", None)
                if usage is not None:
                    for field, value in (("input_tokens", usage.prompt_token_count),
                                         ("output_tokens", usage.candidates_token_count),
                                         ("thinking_tokens", usage.thoughts_token_count)):
                        if value is not None:
                            entry[field] = value
                return response, model
            except errors.APIError as error:
                self._http_status = error.code
                if error.code == 503 and not self.interactive:
                    attempts = OVERLOAD_ATTEMPTS
                    base_delay = OVERLOAD_RETRY_SECONDS
                fallback_unavailable = primary_failure is not None and model != primary_model and error.code in {400, 403, 404}
                if fallback_unavailable and attempt >= attempts:
                    raise primary_failure from None
                if (error.code not in TRANSIENT_HTTP and not fallback_unavailable) or attempt >= attempts:
                    LOGGER.warning("Gemini %s failed with HTTP %s on attempt %d/%d",
                                   operation, error.code, attempt, attempts)
                    raise api_failure(error, attempt) from None
                reason = f"returned HTTP {error.code}"
                retry_after = retry_after_seconds(error.response)
                switch_model = error.code in {503, 504}
                failure = api_failure(error, attempt)
            except (httpx2.TimeoutException, httpx2.ConnectError, TimeoutError):
                entry["transport_error"] = True
                failure = GeminiFailure(
                    f"Gemini request timed out or the network connection failed after {attempt} attempt(s).",
                    stop_batch=True, http_status=408,
                )
                if attempt >= (2 if self.interactive else MAX_ATTEMPTS):
                    raise failure from None
                reason = "timed out or could not connect"
                retry_after = 0
                switch_model = True
            except (httpx2.RequestError, OSError):
                entry["transport_error"] = True
                LOGGER.warning("Gemini %s failed with a network or transport error", operation)
                raise GeminiFailure("Gemini request timed out or the network failed. Try again shortly.",
                                    stop_batch=True) from None
            finally:
                if self.telemetry is not None:
                    entry["http_status"] = self._http_status
                    entry["seconds"] = round(perf_counter() - started, 6)
                    self.telemetry.requests.append(entry)
            delay = max(base_delay * 2 ** (attempt - 1), retry_after)
            if self.interactive:
                if fallback_unavailable:
                    model = primary_model
                    delay = 1
                elif switch_model and self.fallback_model and model != self.fallback_model and primary_failure is None:
                    primary_failure = failure
                    model = self.fallback_model
                    delay = 0
                elif delay > 5:
                    # Honor longer provider backoffs by ending this interactive run.
                    raise failure from None
            LOGGER.warning("Gemini %s %s; retrying in %g s (attempt %d/%d)",
                           operation, reason, delay, attempt + 1, attempts)
            if self.on_retry is not None:
                self.on_retry(f"Gemini {operation} {reason}. "
                              f"Retrying in {delay:.1f} s (attempt {attempt + 1} of {attempts}).")
            if self.telemetry is not None:
                self.telemetry.on_retry(delay, attempt + 1, attempts)
            waiting = perf_counter()
            sleep(delay)
            entry["retry_wait_seconds"] = round(perf_counter() - waiting, 6)

    def _generate(self, image_bytes, prompt, response_model, *, stage=None):
        operation = stage or "image analysis"
        phase = (self.telemetry.phase(STAGES.get(operation, "image_analysis"), operation)
                 if self.telemetry else nullcontext())
        with phase:
            return self._generate_response(image_bytes, prompt, response_model, operation)

    def _generate_response(self, image_bytes, prompt, response_model, operation):
        target = types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg")
        verification_model = self.verification_model if operation == "ambiguous species verification" else None
        response, served_by = self._request(
            operation,
            verification_model or self.active_model,
            lambda model: self.client.models.generate_content(
                model=model,
                contents=[target, prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_json_schema=response_model.model_json_schema(),
                    max_output_tokens=32768,
                ),
            ),
        )
        if not response.candidates or response.candidates[0].finish_reason != types.FinishReason.STOP:
            raise GeminiFailure("Gemini returned a blocked, incomplete, or empty response.")
        try:
            parsed = response_model.model_validate_json(response.text or "")
        except ValidationError:
            raise GeminiFailure("Gemini returned invalid JSON, labels, or coordinates.") from None
        if served_by not in self.serving_models:
            self.serving_models.append(served_by)
        if verification_model is None:
            self.active_model = served_by
        return parsed
