"""Gemini transport, quota handling and raw response telemetry."""

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from io import BytesIO
from threading import Event
from time import perf_counter

import httpx2
from google import genai
from google.genai import errors, types

from config import AnalysisOptions, INLINE_LIMIT, Settings
from image_service import Media
from rate_limiter import Cancelled, LIMITER, LocalLimit


class AnalysisError(Exception):
    def __init__(self, message: str, kind: str = "request"):
        super().__init__(message)
        self.kind = kind


@dataclass
class RequestLog:
    stage: str
    requested_model: str
    serving_model: str | None
    timestamp: str
    seconds: float
    input_tokens: int | None = None
    output_tokens: int | None = None
    thinking_tokens: int | None = None
    total_tokens: int | None = None
    estimated_input_tokens: int = 0
    retry: int = 0
    raw_json: str | None = None
    error: str | None = None
    reference_ids: list[str] = field(default_factory=list)


def new_client(settings: Settings, endpoint: str | None = None, *, timeout: int = 90_000):
    if endpoint:
        fields = endpoint.split("/")
        return genai.Client(
            enterprise=True, project=fields[1], location=fields[3],
            http_options=types.HttpOptions(api_version="v1", timeout=timeout,
                                           retry_options=types.HttpRetryOptions(attempts=1)),
        )
    if not settings.api_key or settings.api_key == "your_api_key_here":
        raise AnalysisError("Set GEMINI_API_KEY in backend/.env or the server environment.", "auth")
    return genai.Client(
        api_key=settings.api_key, enterprise=False,
        http_options=types.HttpOptions(
            api_version="v1", timeout=timeout, retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )


def generation_models(settings: Settings) -> frozenset[str]:
    """List Gemini generation IDs visible to this account without generating content."""
    try:
        with new_client(settings, timeout=10_000) as client:
            return frozenset(
                model.name.rsplit("/", 1)[-1] for model in client.models.list()
                if model.name and model.name.rsplit("/", 1)[-1].startswith("gemini-")
                and "generateContent" in (model.supported_actions or ())
            )
    except errors.APIError as exc:
        failure, _ = api_failure(exc, "model listing")
        raise failure from None
    except (httpx2.TransportError, TimeoutError):
        raise AnalysisError("Could not contact Gemini to check model access.", "transient") from None


def retry_after(response) -> float | None:
    raw = response.headers.get("Retry-After") if response is not None else None
    if not raw:
        return None
    try:
        return max(0, float(raw))
    except ValueError:
        try:
            return max(0, (parsedate_to_datetime(raw) - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return None


def quota_details(exc: errors.APIError) -> tuple[bool, float | None]:
    payload = getattr(exc, "details", None) or {}
    error = payload.get("error", payload) if isinstance(payload, dict) else {}
    details = error.get("details", []) if isinstance(error, dict) else []
    message = str(exc.message or "").lower()
    daily = any(term in message for term in (
        "perday", "per_day", "per day", "daily", "limit: 0", "limit is 0",
    ))
    delay = retry_after(getattr(exc, "response", None))
    for item in details:
        if not isinstance(item, dict):
            continue
        for violation in item.get("violations", ()):
            if not isinstance(violation, dict):
                continue
            identifier = str(violation.get("quotaId", "")).lower()
            if "perday" in identifier or str(violation.get("quotaValue", "")) == "0":
                daily = True
        parsed = re.fullmatch(r"(\d+(?:\.\d+)?)s", str(item.get("retryDelay", "")))
        if delay is None and parsed:
            delay = float(parsed.group(1))
    return daily, delay


def api_failure(exc: errors.APIError, model: str) -> tuple[AnalysisError, bool]:
    message = str(exc.message or "").lower()
    if exc.code in {401, 403} or "api key" in message:
        return AnalysisError("Gemini rejected the API key or model permissions.", "auth"), False
    if exc.code == 429:
        daily, delay = quota_details(exc)
        can_retry = not daily and delay is not None
        return AnalysisError(
            f"Gemini quota was exceeded for {model}. Select another model or wait for quota to reset.",
            "quota",
        ), can_retry
    if exc.code == 404 or (exc.code == 400 and "model" in message):
        return AnalysisError(
            f"Gemini could not use {model} with these inputs or settings. Check model access and try another selection.",
            "model",
        ), False
    if exc.code >= 500:
        return AnalysisError("Gemini is temporarily unavailable. Try this image again.", "transient"), True
    return AnalysisError("Gemini rejected this image or request settings. Review the input and try again."), False


def estimated_tokens(prompt: str, media: list[Media], resolution: str, schema: dict) -> int:
    # Conservative local estimate for pacing. Actual prompt usage replaces it when reported.
    per_image = {"low": 280, "medium": 560, "high": 1120, "default": 1120}[resolution]
    image_tokens = len(media) * per_image
    return max(1, (len(prompt) + len(str(schema))) // 4 + image_tokens)


def make_parts(client, media: list[Media], use_files: bool, stop: Event, uploaded: list[str]):
    contents = []
    for item in media:
        if stop.is_set():
            raise Cancelled("Cancelled before the next image transfer.")
        contents.append(f"Next image source {item.source_id}. Parent {item.image_id}. {item.label}.")
        if use_files:
            with BytesIO(item.data) as data:
                remote = client.files.upload(
                    file=data, config=types.UploadFileConfig(
                        mime_type="image/jpeg", display_name=item.source_id,
                    ),
                )
            if remote.name:
                uploaded.append(remote.name)
            if not remote.uri:
                raise AnalysisError("Gemini did not return a usable file reference.")
            contents.append(types.Part.from_uri(file_uri=remote.uri, mime_type="image/jpeg"))
        else:
            contents.append(types.Part.from_bytes(data=item.data, mime_type="image/jpeg"))
    return contents


def generate(
    client, prompt: str, media: list[Media], schema: dict, stage: str,
    options: AnalysisOptions, settings: Settings, stop: Event, logs: list[RequestLog],
    *, system_instruction: str | None = None, deadline: float | None = None,
) -> RequestLog:
    text_size = prompt + (system_instruction or "")
    estimate = estimated_tokens(text_size, media, options.media, schema)
    resolution = None if options.media == "default" else f"MEDIA_RESOLUTION_{options.media.upper()}"
    thinking = options.thinking_parameter
    requested_model = options.tuned_endpoint or options.model
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        thinking_config=types.ThinkingConfig(thinking_level=thinking.upper()) if thinking else None,
        media_resolution=resolution,
        response_mime_type="application/json",
        response_json_schema=schema,
    )
    def remaining():
        if deadline is None:
            return None
        seconds = deadline - perf_counter()
        if seconds <= 0:
            raise AnalysisError("The interactive Gemini request timed out. Try again shortly.", "timeout")
        return seconds

    uploaded = []
    try:
        use_files = len(text_size.encode()) + sum(4 * math.ceil(len(item.data) / 3) for item in media) > INLINE_LIMIT
        if use_files and options.tuned_endpoint:
            raise AnalysisError("This Cloud endpoint request exceeds the inline limit. Reduce the image group, crops, or analysis edge.")
        contents = [prompt, *make_parts(client, media, use_files, stop, uploaded)]
        for attempt in range(settings.retries + 1):
            try:
                available = remaining()
                reservation = LIMITER.acquire(requested_model, estimate, settings.limits(options.model), stop,
                                              max_wait=min(2.0, available) if available is not None else None)
                available = remaining()
                if available is not None:
                    config.http_options = types.HttpOptions(timeout=max(1, int(available * 1000)),
                                                           retry_options=types.HttpRetryOptions(attempts=1))
            except LocalLimit as exc:
                raise AnalysisError(str(exc), exc.kind) from None
            started_at = datetime.now(timezone.utc).isoformat()
            start = perf_counter()
            try:
                response = client.models.generate_content(model=requested_model, contents=contents, config=config)
            except (errors.APIError, httpx2.RequestError) as exc:
                if isinstance(exc, errors.APIError):
                    failure, eligible = api_failure(exc, requested_model)
                    delay = quota_details(exc)[1] if exc.code == 429 else retry_after(getattr(exc, "response", None))
                else:
                    failure = AnalysisError("Could not reach Gemini. Check your connection.", "transient")
                    eligible, delay = True, None
                logs.append(RequestLog(
                    stage, requested_model, None, started_at, perf_counter() - start,
                    estimated_input_tokens=estimate, retry=attempt, error=str(failure),
                ))
                if not eligible or attempt == settings.retries or (delay is not None and delay > 60):
                    raise failure from None
                if deadline is not None and max(min(2 ** attempt, 20), delay or 0) >= deadline - perf_counter():
                    raise failure from None
                if stop.wait(max(min(2 ** attempt, 20), delay or 0)):
                    raise Cancelled("Cancelled while waiting to retry.")
                continue

            usage = response.usage_metadata
            log = RequestLog(
                stage, requested_model, response.model_version, started_at, perf_counter() - start,
                usage.prompt_token_count if usage else None,
                usage.candidates_token_count if usage else None,
                usage.thoughts_token_count if usage else None,
                usage.total_token_count if usage else None,
                estimate, attempt, response.text,
            )
            logs.append(log)
            LIMITER.reconcile(reservation, log.input_tokens)
            if not log.raw_json or not log.raw_json.strip():
                log.error = "Gemini returned no structured analysis."
                raise AnalysisError(log.error, "empty")
            return log
    except errors.APIError as exc:
        failure, _ = api_failure(exc, requested_model)
        raise failure from None
    except httpx2.RequestError:
        raise AnalysisError("Gemini file transfer failed. Check your connection.", "transient") from None
    finally:
        for name in uploaded:
            try:
                client.files.delete(name=name)
            except (errors.APIError, httpx2.RequestError):
                pass  # Uploaded Gemini Files expire server-side.
    raise RuntimeError("Unexpected retry loop termination.")
