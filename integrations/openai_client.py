"""
integrations/openai_client.py

Centralized OpenAI integration layer for the Personal Music Intelligence
System (PMIS).

All PMIS modules that need to talk to OpenAI (metadata enrichment, query
parsing, embeddings) should go through this module rather than
instantiating the OpenAI SDK client directly. This guarantees a single,
consistently configured client, consistent timeout/retry behavior, and a
single place where OpenAI-specific exception handling lives.

This module owns ONLY the OpenAI integration mechanics. It does not know
about SQLite, ChromaDB, YouTube, playlists, tracks, or any PMIS domain
concepts. It does not decide what a "mood" is, what a "structured track
schema" looks like, or how a natural-language query should be interpreted;
those decisions belong to `pipeline/enricher.py` and
`intelligence/query_parser.py` respectively.
"""

from __future__ import annotations

import json
import os
from typing import Any, Final

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    OpenAI,
    OpenAIError,
    RateLimitError,
)

import config
from logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Client singleton
# ---------------------------------------------------------------------------
# The client is created lazily, on first use, so that importing this module
# never makes a network request and never fails just because a credential
# happens to be unset (consistent with how config.py exposes credentials).
# This also keeps the module safe to import repeatedly across Streamlit
# reruns without re-instantiating the client every time.

_client: OpenAI | None = None
_groq_client: OpenAI | None = None
_groq_disabled: bool = False


def get_groq_client() -> OpenAI | None:
    """Return the shared, lazily-initialized Groq client if GROQ_API_KEY is configured."""
    global _groq_client

    if _groq_client is not None:
        return _groq_client

    api_key = config.get_groq_api_key()
    if not api_key:
        return None

    try:
        _groq_client = OpenAI(
            api_key=api_key,
            base_url=config.GROQ_BASE_URL,
            timeout=2.5,
            max_retries=1,
        )
        logger.info("Groq client initialized (base_url=%s, model=%s).", config.GROQ_BASE_URL, config.GROQ_MODEL)
        return _groq_client
    except Exception as error:
        logger.warning("Failed to initialize Groq client: %s", error)
        return None


def get_openai_client() -> OpenAI:
    """Return the shared, lazily-initialized OpenAI client."""
    global _client

    if _client is not None:
        return _client

    api_key = config.get_openai_api_key()

    _client = OpenAI(
        api_key=api_key,
        timeout=float(config.INGESTION_REQUEST_TIMEOUT_SECONDS),
        max_retries=config.INGESTION_RETRY_COUNT,
    )

    logger.info(
        "OpenAI client initialized (timeout=%ss, max_retries=%d).",
        config.INGESTION_REQUEST_TIMEOUT_SECONDS,
        config.INGESTION_RETRY_COUNT,
    )

    return _client


# ---------------------------------------------------------------------------
# Model accessors
# ---------------------------------------------------------------------------


def get_metadata_enrichment_model() -> str:
    """Return the configured model used for LLM-based track metadata enrichment."""
    return config.OPENAI_METADATA_ENRICHMENT_MODEL


def get_query_parsing_model() -> str:
    """Return the configured model used for natural-language query parsing."""
    return config.OPENAI_QUERY_PARSING_MODEL


def get_embedding_model() -> str:
    """Return the configured model used for vector embedding generation."""
    return config.OPENAI_EMBEDDING_MODEL


# ---------------------------------------------------------------------------
# Shared error handling
# ---------------------------------------------------------------------------

_TRANSIENT_ERROR_TYPES: Final[tuple[type[OpenAIError], ...]] = (
    APIConnectionError,
    APITimeoutError,
    RateLimitError,
)


def _log_and_reraise(operation: str, error: OpenAIError) -> None:
    """Log an OpenAI SDK failure with useful, non-sensitive context and re-raise it."""
    if isinstance(error, _TRANSIENT_ERROR_TYPES):
        logger.error(
            "%s failed due to a transient error (%s): %s",
            operation,
            type(error).__name__,
            error,
        )
    elif isinstance(error, AuthenticationError):
        logger.error(
            "%s failed due to an authentication error (%s).",
            operation,
            type(error).__name__,
        )
    elif isinstance(error, BadRequestError):
        logger.error(
            "%s failed due to an invalid request (%s): %s",
            operation,
            type(error).__name__,
            error,
        )
    elif isinstance(error, APIStatusError):
        logger.error(
            "%s failed with an API error (%s, status=%s): %s",
            operation,
            type(error).__name__,
            getattr(error, "status_code", "unknown"),
            error,
        )
    else:
        logger.error(
            "%s failed with an unexpected error (%s): %s",
            operation,
            type(error).__name__,
            error,
        )
    raise error


# ---------------------------------------------------------------------------
# In-Memory Caching to Minimize API Costs ($0.00 for repeat requests)
# ---------------------------------------------------------------------------
_EMBEDDING_CACHE: dict[str, list[float]] = {}
_STRUCTURED_RESPONSE_CACHE: dict[str, dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------


def create_embeddings(texts: list[str]) -> list[list[float]]:
    """Generate embedding vectors for a list of texts, in input order."""
    if not texts:
        return []

    results: list[list[float] | None] = [None] * len(texts)
    uncached_indices: list[int] = []
    uncached_texts: list[str] = []

    for index, text in enumerate(texts):
        if text is None or text.strip() == "":
            raise ValueError(f"texts[{index}] must not be empty or whitespace-only")

        cleaned = text.strip()
        if cleaned in _EMBEDDING_CACHE:
            results[index] = _EMBEDDING_CACHE[cleaned]
        else:
            uncached_indices.append(index)
            uncached_texts.append(cleaned)

    if uncached_texts:
        client = get_openai_client()
        model = get_embedding_model()

        logger.info("Embedding request started (count=%d uncached, model=%s).", len(uncached_texts), model)

        try:
            response = client.embeddings.create(model=model, input=uncached_texts, timeout=1.5)
        except OpenAIError as error:
            _log_and_reraise("Embedding request", error)
            raise

        ordered_embeddings = sorted(response.data, key=lambda item: item.index)
        for idx, item in zip(uncached_indices, ordered_embeddings):
            vec = item.embedding
            _EMBEDDING_CACHE[uncached_texts[uncached_indices.index(idx)]] = vec
            results[idx] = vec

    return [r for r in results if r is not None]


def create_embedding(text: str) -> list[float]:
    """Generate a single embedding vector for one text with caching."""
    if text is None or text.strip() == "":
        raise ValueError("text must not be empty or whitespace-only")

    return create_embeddings([text])[0]


# ---------------------------------------------------------------------------
# Generic structured-output requests (Primary: Groq API, Secondary: OpenAI)
# ---------------------------------------------------------------------------


def generate_structured_response(
    *,
    model: str,
    system_prompt: str,
    user_input: str,
    response_schema: dict[str, Any],
    schema_name: str = "structured_response",
) -> dict[str, Any]:
    """Request a structured JSON response (Primary: Groq API Llama 3, Secondary: OpenAI fallback)."""
    if not model or not model.strip():
        raise ValueError("model must not be empty")
    if not system_prompt or not system_prompt.strip():
        raise ValueError("system_prompt must not be empty")
    if not user_input or not user_input.strip():
        raise ValueError("user_input must not be empty")
    if not response_schema:
        raise ValueError("response_schema must not be empty")

    cache_key = f"{model}:{schema_name}:{user_input.strip()}"
    if cache_key in _STRUCTURED_RESPONSE_CACHE:
        logger.info("Returning cached structured LLM response (schema=%s, cost=$0.00).", schema_name)
        return _STRUCTURED_RESPONSE_CACHE[cache_key]

    active_provider = getattr(config, "PRIMARY_LLM_PROVIDER", "gemini").lower()

    # 1. Google Gemini (100% Free Tier via Google AI Studio)
    gemini_key = os.getenv("GEMINI_API_KEY")
    if active_provider == "gemini" and gemini_key:
        try:
            logger.info("Sending request to Google Gemini API (model=gemini-flash-latest, schema=%s)...", schema_name)
            import requests
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent?key={gemini_key.strip()}"
            prompt = f"{system_prompt}\n\nIMPORTANT: Respond strictly with valid JSON output conforming to fields.\n\nInput: {user_input}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"response_mime_type": "application/json"}
            }
            res = requests.post(url, json=payload, timeout=2.0)
            if res.ok:
                res_data = res.json()
                candidates = res_data.get("candidates", [])
                if candidates:
                    text_content = candidates[0]["content"]["parts"][0]["text"]
                    parsed = json.loads(text_content)
                    if isinstance(parsed, dict):
                        logger.info("Gemini API structured request successful (Cost: $0.00 Free Tier)!")
                        _STRUCTURED_RESPONSE_CACHE[cache_key] = parsed
                        return parsed
        except Exception as gemini_err:
            logger.warning("Gemini API request failed (%s). Falling back...", gemini_err)

    # 2. Groq API (Llama 3 / Mixtral)
    global _groq_disabled
    if active_provider == "groq" and not _groq_disabled:
        groq_client = get_groq_client()
        if groq_client is not None:
            try:
                logger.info("Sending request to Groq API (Primary provider, model=%s, schema=%s)...", config.GROQ_MODEL, schema_name)
                completion = groq_client.chat.completions.create(
                    model=config.GROQ_MODEL,
                    messages=[
                        {"role": "system", "content": f"{system_prompt}\nIMPORTANT: Respond strictly with valid JSON output conforming to requested fields."},
                        {"role": "user", "content": user_input},
                    ],
                    response_format={"type": "json_object"},
                    max_tokens=400,
                    timeout=2.0,
                )
                content = completion.choices[0].message.content
                if content and content.strip():
                    parsed = json.loads(content)
                    if isinstance(parsed, dict):
                        logger.info("Groq API structured request successful!")
                        _STRUCTURED_RESPONSE_CACHE[cache_key] = parsed
                        return parsed
            except Exception as groq_err:
                logger.warning("Groq API request failed (%s). Falling back...", groq_err)
                if "404" in str(groq_err) or "model_not_found" in str(groq_err):
                    logger.warning("Disabling Groq provider for current session due to 404 model error.")
                    _groq_disabled = True

    # 3. Secondary Provider: OpenAI API Fallback
    try:
        client = get_openai_client()
        logger.info("Structured OpenAI request started (Secondary fallback, model=%s, schema=%s).", model, schema_name)
        completion = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_input},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "schema": response_schema,
                    "strict": True,
                },
            },
            max_tokens=400,
            timeout=1.5,
        )
        choice = completion.choices[0]
        content = choice.message.content
        if content and content.strip():
            parsed = json.loads(content)
            if isinstance(parsed, dict):
                _STRUCTURED_RESPONSE_CACHE[cache_key] = parsed
                return parsed
    except Exception as openai_err:
        logger.warning("Structured OpenAI fallback request failed: %s", openai_err)
        raise

    if choice.finish_reason == "length":
        logger.error(
            "Structured OpenAI request (model=%s, schema=%s) was truncated "
            "before completion (finish_reason=length).",
            model,
            schema_name,
        )
        raise ValueError(
            "OpenAI response was truncated before completion; the response "
            "may not satisfy the requested schema."
        )

    content = choice.message.content
    if content is None or content.strip() == "":
        logger.error(
            "Structured OpenAI request (model=%s, schema=%s) returned empty content.",
            model,
            schema_name,
        )
        raise ValueError("OpenAI response contained no content.")

    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as error:
        logger.error(
            "Structured OpenAI request (model=%s, schema=%s) returned invalid JSON.",
            model,
            schema_name,
        )
        raise ValueError("OpenAI response was not valid JSON.") from error

    if not isinstance(parsed, dict):
        raise ValueError(
            f"Expected a JSON object from OpenAI structured response, got: {type(parsed).__name__}"
        )

    _STRUCTURED_RESPONSE_CACHE[cache_key] = parsed
    return parsed
