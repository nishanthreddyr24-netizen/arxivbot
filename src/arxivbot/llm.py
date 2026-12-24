"""A thin, provider-agnostic call into a language model.

Two backends cover nearly everything anyone would want to point this at:

``gemini``
    Google's Generative Language API. The default, because its free tier is
    the only one whose context window comfortably fits a whole paper.

everything else
    Any OpenAI-compatible ``/chat/completions`` endpoint. xAI, OpenAI, Groq,
    OpenRouter and Ollama are named in :data:`PRESETS`; anything else works
    through ``ARXIVBOT_BASE_URL``. One adapter, most of the ecosystem.

This replaces an earlier plan to depend on ``litellm``. Two well-documented
HTTP APIs are about a hundred lines against ``httpx``, which is already a
dependency, and keeping the install to two packages matters more for a tool
people are meant to clone and run than covering the long tail of providers.

Every response is cached on disk by content hash. Free tiers are rate limited
and extraction is re-run constantly during development; without this the daily
quota disappears in an afternoon.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import random
import re
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import httpx

# _load_dotenv lives in fetch because cache_dir needs it too, and fetch
# cannot import this module back.
from arxivbot.ingest.fetch import _load_dotenv, cache_dir

GEMINI_ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)
GEMINI_STREAM = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}"
    ":streamGenerateContent?alt=sse"
)

log = logging.getLogger(__name__)

# Chosen by measurement: fast enough to iterate on (~30s per call against
# a paper section) and reliably available, where the larger flash models
# were returning 503 under load.
DEFAULT_MODEL = "gemini-flash-lite-latest"

@dataclass(frozen=True, slots=True)
class Preset:
    """Where a named provider lives and which environment variable holds its key."""

    base_url: str
    env: str
    model: str
    strict_schema: bool = False
    """Whether it accepts `response_format: json_schema`. The rest get JSON
    mode, with the schema written into the prompt."""


# Everything here speaks the same chat-completions protocol. `openai` with
# ARXIVBOT_BASE_URL still reaches anything not listed - vLLM, Together, a
# proxy - so this is a convenience and not a limit.
PRESETS: dict[str, Preset] = {
    "xai": Preset("https://api.x.ai/v1", "XAI_API_KEY", "grok-4.6", True),
    "openai": Preset("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-4.1-mini", True),
    "groq": Preset("https://api.groq.com/openai/v1", "GROQ_API_KEY", "llama-3.3-70b-versatile"),
    "openrouter": Preset(
        "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "google/gemini-2.5-flash"
    ),
    "ollama": Preset("http://localhost:11434/v1", "OLLAMA_API_KEY", "qwen2.5-coder"),
}
_GEMINI_KEYS = ("GEMINI_API_KEY", "GOOGLE_API_KEY")


# Keys the Gemini schema dialect rejects. JSON Schema produced by pydantic
# carries plenty that it will not accept.
_SCHEMA_ALLOWED = {
    "type",
    "format",
    "description",
    "enum",
    "items",
    "properties",
    "required",
    "nullable",
}


NO_KEY = (
    "no API key found. Set GEMINI_API_KEY in your environment or a .env file "
    "(get a free one at https://aistudio.google.com/apikey), or one of "
    + ", ".join(p.env for n, p in PRESETS.items() if n != "ollama")
)


class LLMError(RuntimeError):
    """A model call failed in a way retrying will not fix."""


class CacheMiss(LLMError):
    """Asked for something not in the cache while forbidden to go and get it.

    Distinct from a provider failure: nothing went wrong, the answer simply
    was not already paid for. A read-only deployment turns every uncached
    request into one of these instead of spending someone else's quota.
    """


class QuotaSpent(LLMError):
    """The provider will not answer for minutes or hours, however often asked.

    Separate from an ordinary rate limit because the right response is the
    opposite: stop at once and say when to come back. Retrying made someone
    watch a progress screen for two minutes to be told "HTTP 429", and
    carrying on stored a paper with half its values missing.
    """


@dataclass(slots=True)
class LLMConfig:
    """Which model to call and how."""

    provider: str = "gemini"
    model: str = DEFAULT_MODEL
    api_key: str = ""
    base_url: str | None = None
    temperature: float = 0.0
    max_output_tokens: int = 16384
    max_retries: int = 4
    timeout: float = 90.0
    """A call normally answers in a few seconds. At five minutes, one request
    the provider had dropped held the whole paper up; retrying is quicker."""

    use_cache: bool = True
    cache_only: bool = False
    """Serve from the cache or raise. Never call the provider."""


    @classmethod
    def from_env(cls, **overrides: Any) -> LLMConfig:
        """Build a config from environment variables.

        ``ARXIVBOT_PROVIDER`` names a provider outright. Left unset, the first
        provider whose key is present is used, Gemini first because its free
        tier is the only one that fits a whole paper. ``ARXIVBOT_MODEL`` and
        ``ARXIVBOT_BASE_URL`` override the provider's defaults.
        """
        _load_dotenv()

        def key_for(name: str) -> str:
            names = _GEMINI_KEYS if name == "gemini" else (
                PRESETS[name].env if name in PRESETS else "OPENAI_API_KEY",
            )
            return next((v for n in names if (v := os.environ.get(n))), "")

        provider = overrides.pop("provider", None) or os.environ.get("ARXIVBOT_PROVIDER")
        if not provider:
            provider = next(
                (p for p in ("gemini", *PRESETS) if key_for(p)), "gemini"
            )
        provider = provider.lower()
        preset = PRESETS.get(provider)
        key = key_for(provider)
        if provider == "ollama":
            key = key or "local"  # it checks nothing, but an empty key reads as unset
        config = cls(
            provider=provider,
            model=os.environ.get("ARXIVBOT_MODEL")
            or (preset.model if preset else DEFAULT_MODEL),
            api_key=key,
            base_url=os.environ.get("ARXIVBOT_BASE_URL")
            or (preset.base_url if preset else None),
        )
        if provider == "ollama":
            config.timeout = 900.0  # a laptop is slow, and is not dropping requests
        for name, value in overrides.items():
            setattr(config, name, value)
        return config

    @property
    def identity(self) -> str:
        """How this model is recorded in a spec's provenance."""
        return f"{self.provider}/{self.model}"


# ---------------------------------------------------------------- schema ----


def _inline_refs(schema: dict, defs: dict | None = None) -> dict:
    """Resolve ``$ref``/``$defs`` into a self-contained schema.

    Pydantic emits references for nested models; Gemini wants them inlined.
    """
    defs = defs if defs is not None else schema.get("$defs", {})

    def walk(node: Any, depth: int = 0) -> Any:
        if depth > 12 or not isinstance(node, dict):
            return [walk(n, depth + 1) for n in node] if isinstance(node, list) else node
        if ref := node.get("$ref"):
            target = defs.get(ref.rsplit("/", 1)[-1], {})
            merged = walk(copy.deepcopy(target), depth + 1)
            extra = {k: v for k, v in node.items() if k != "$ref"}
            return {**merged, **extra} if extra else merged
        # anyOf is how pydantic spells `X | None`; take the non-null branch.
        if options := node.get("anyOf"):
            concrete = [o for o in options if o.get("type") != "null"]
            chosen = walk(concrete[0], depth + 1) if concrete else {"type": "string"}
            if len(concrete) < len(options):
                chosen = {**chosen, "nullable": True}
            rest = {k: v for k, v in node.items() if k not in ("anyOf", "$ref")}
            return {**chosen, **{k: v for k, v in rest.items() if k in _SCHEMA_ALLOWED}}
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key not in _SCHEMA_ALLOWED:
                continue
            if key == "properties" and isinstance(value, dict):
                # The keys here are field names, not schema keywords, so the
                # allowlist must not be applied to them - only to their values.
                out[key] = {name: walk(sub, depth + 1) for name, sub in value.items()}
            else:
                out[key] = walk(value, depth + 1)
        return out

    return walk({k: v for k, v in schema.items() if k != "$defs"})


def gemini_schema(model: type) -> dict:
    """A pydantic model's schema, in the dialect Gemini accepts."""
    return _inline_refs(model.model_json_schema())


# ------------------------------------------------------------- transport ----


def _cache_key(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32] + ".json"


def _cached(key: str) -> str | None:
    from arxivbot.storage import LLM, store

    raw = store().get_text(LLM, key)
    if raw is None:
        return None
    try:
        return json.loads(raw)["text"]
    except (ValueError, KeyError):
        return None


def _remember(key: str, identity: str, text: str) -> None:
    from arxivbot.storage import LLM, store

    store().put_text(LLM, key, json.dumps({"model": identity, "text": text}))


def _retryable(status: int) -> bool:
    return status == 429 or status >= 500


def _explain(status: int, body: str) -> str:
    """A provider's refusal, in a sentence someone can act on.

    The raw body is a page of JSON. What the reader needs is which of the
    four ordinary things went wrong, because each has a different fix.
    """
    try:
        data = json.loads(body)
        data = data[0] if isinstance(data, list) and data else data
        error = data.get("error", data) if isinstance(data, dict) else {}
        said = error.get("message", "") if isinstance(error, dict) else str(error)
    except (ValueError, AttributeError):
        said = body
    said = " ".join(str(said).split())[:220]
    lead = {
        401: "the provider rejected the API key",
        402: "the provider account has no credit",
        403: "the provider refused this key",
        404: "the provider does not know this model",
        413: "the request was too large for this model",
        429: "the provider's rate limit or daily quota is used up",
    }.get(status) or (
        "the provider is overloaded" if status >= 500 else f"the provider answered {status}"
    )
    return f"{lead} (HTTP {status}): {said}" if said else f"{lead} (HTTP {status})"


_RETRY_IN = re.compile(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"')
_PATIENCE = 120
"""The longest wait, in seconds, still worth sitting through."""


def _asked_to_wait(response: httpx.Response | None) -> float | None:
    """Seconds the provider said to hold off, if it said."""
    if response is None:
        return None
    said = response.headers.get("retry-after", "")
    if not said and (match := _RETRY_IN.search(response.text)):
        said = match.group(1)
    try:
        return float(said)
    except ValueError:
        return None


def _check_quota(response: httpx.Response) -> None:
    """Raise if this refusal is one that waiting a moment will not fix."""
    if response.status_code != 429:
        return
    seconds = _asked_to_wait(response)
    # A daily limit sometimes comes with a retry delay of a few seconds, which
    # is not true: the per-day marker outranks it.
    daily = "PerDay" in response.text or "per day" in response.text.lower()
    if not daily and (seconds is None or seconds <= _PATIENCE):
        return
    if seconds is None or seconds <= _PATIENCE:
        when = "It resets once a day."
    elif seconds < 5400:
        when = f"It resets in about {round(seconds / 60)} minutes."
    else:
        when = f"It resets in about {seconds / 3600:.1f} hours."
    raise QuotaSpent(
        f"The model provider's allowance for this key is used up. {when} "
        "What was already read is kept, so trying again later carries on from here."
    )


def _wait(response: httpx.Response | None, attempt: int) -> float:
    """How long to hold off. The provider's own figure beats a guess."""
    seconds = _asked_to_wait(response)
    if seconds is not None:
        return min(seconds + random.random(), 60)
    # Jittered: a synchronised retry storm makes a rate limit worse.
    return min(2**attempt + random.random(), 30)


def _request(url: str, payload: dict, headers: dict, config: LLMConfig) -> dict:
    """POST with backoff on rate limits and server errors."""
    last = ""
    for attempt in range(config.max_retries):
        response = None
        try:
            # A dropped request looks the same as a slow one. The first try is
            # cut short, since a second usually answers in seconds.
            patience = config.timeout / 3 if attempt == 0 else config.timeout
            response = httpx.post(url, json=payload, headers=headers, timeout=patience)
        except httpx.HTTPError as exc:
            last = f"could not reach the provider: {exc}"
        else:
            if response.status_code == 200:
                return response.json()
            _check_quota(response)
            last = _explain(response.status_code, response.text)
            if not _retryable(response.status_code):
                raise LLMError(last)
        if attempt < config.max_retries - 1:
            time.sleep(_wait(response, attempt))
    raise LLMError(f"giving up after {config.max_retries} attempts - {last}")


def _call_gemini(prompt: str, system: str | None, schema: dict | None, config: LLMConfig) -> str:
    generation: dict[str, Any] = {
        "temperature": config.temperature,
        "maxOutputTokens": config.max_output_tokens,
    }
    if schema:
        generation["responseMimeType"] = "application/json"
        generation["responseSchema"] = schema

    payload: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": generation,
    }
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}

    data = _request(
        GEMINI_ENDPOINT.format(model=config.model),
        payload,
        {"x-goog-api-key": config.api_key, "Content-Type": "application/json"},
        config,
    )

    candidates = data.get("candidates") or []
    if not candidates:
        blocked = data.get("promptFeedback", {}).get("blockReason")
        raise LLMError(f"no candidates returned{f' ({blocked})' if blocked else ''}")

    parts = candidates[0].get("content", {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts)
    if not text:
        reason = candidates[0].get("finishReason", "unknown")
        raise LLMError(f"empty response (finishReason={reason})")
    return text


def _speaks_openai(provider: str) -> bool:
    return provider in PRESETS or provider == "openai-compatible"


def _openai_payload(
    prompt: str, system: str | None, schema: dict | None, config: LLMConfig
) -> dict[str, Any]:
    preset = PRESETS.get(config.provider)
    strict = bool(schema and preset and preset.strict_schema)
    if schema and not strict:
        # JSON mode promises JSON, not this JSON. Without the schema in front
        # of it the model invents its own field names and every reply fails
        # validation, so where it cannot be enforced it is at least stated.
        system = (
            f"{system or ''}\n\nReply with one JSON object matching this JSON "
            f"Schema, and nothing else:\n{json.dumps(schema)}"
        ).strip()

    messages = [{"role": "system", "content": system}] if system else []
    messages.append({"role": "user", "content": prompt})
    payload: dict[str, Any] = {
        "model": config.model,
        "messages": messages,
        "temperature": config.temperature,
        "max_tokens": config.max_output_tokens,
    }
    if strict:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "reply", "schema": schema, "strict": False},
        }
    elif schema:
        payload["response_format"] = {"type": "json_object"}
    return payload


def _openai_url(config: LLMConfig) -> str:
    base = config.base_url or PRESETS["openai"].base_url
    return f"{base.rstrip('/')}/chat/completions"


def _openai_headers(config: LLMConfig) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {config.api_key}",
        "Content-Type": "application/json",
    }


def _call_openai(prompt: str, system: str | None, schema: dict | None, config: LLMConfig) -> str:
    data = _request(
        _openai_url(config),
        _openai_payload(prompt, system, schema, config),
        _openai_headers(config),
        config,
    )
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"unexpected response shape: {str(data)[:200]}") from exc
    if not text:
        raise LLMError("the model returned an empty reply")
    return text


def complete(
    prompt: str,
    *,
    system: str | None = None,
    schema: dict | None = None,
    config: LLMConfig | None = None,
) -> str:
    """Call the model and return its raw text.

    With ``schema``, the model is constrained to emit JSON matching it.
    Identical calls are served from disk rather than repeated.
    """
    config = config or LLMConfig.from_env()
    if not config.api_key and not config.cache_only:
        raise LLMError(NO_KEY)

    fingerprint = json.dumps(
        {
            "provider": config.provider,
            "model": config.model,
            "prompt": prompt,
            "system": system,
            "schema": schema,
            "temperature": config.temperature,
        },
        sort_keys=True,
    )
    key = _cache_key(fingerprint)
    if config.use_cache and (hit := _cached(key)) is not None:
        return hit

    if config.cache_only:
        raise CacheMiss(
            "this deployment answers only from its cache, and this request "
            "is not in it"
        )

    if config.provider == "gemini":
        text = _call_gemini(prompt, system, schema, config)
    elif _speaks_openai(config.provider):
        text = _call_openai(prompt, system, schema, config)
    else:
        raise LLMError(
            f"unknown provider {config.provider!r}; expected gemini, "
            f"{', '.join(PRESETS)}"
        )

    if config.use_cache:
        _remember(key, config.identity, text)
    return text


# LaTeX and JSON disagree about the backslash, and JSON wins silently.
#
# A model answering with "$\beta_t$" inside a JSON string has written an
# escape, not a letter: the parser reads \b and hands back a backspace
# character followed by "eta_t". The same goes for \f (\frac), \t (\theta,
# \tilde) and \r. Nothing raises - the reply is valid JSON - so the ruined
# text goes straight into the spec. Every equation in the diffusion paper was
# corrupt this way, and so were the quotes, which then could not be located
# in the source and were reported as claims the paper never supported.
#
# Backspace and form feed never belong in a sentence from a paper, so they
# are always this bug. Tab and carriage return can be real whitespace - two
# tabs between columns look exactly like a damaged \tau - so those are only
# repaired when what follows spells out a LaTeX command that actually starts
# with that letter. Guessing from "a letter follows" would corrupt tabular
# text to fix typeset text, which is a trade in the wrong direction.
_ALWAYS_LATEX = {"\x08": "b", "\x0c": "f"}
_AMBIGUOUS_LATEX = {
    "\t": ("t", (
        "heta", "ilde", "imes", "ext", "extbf", "extit", "extrm", "au", "op",
        "o", "frac", "riangle", "imes", "anh", "race", "ag",
    )),
    "\r": ("r", (
        "ho", "ight", "ightarrow", "angle", "m", "ef", "eal", "brace", "brack",
    )),
}


def repair_latex_escapes(value: str) -> str:
    """Put back the backslash that JSON ate. See the note above."""
    out: list[str] = []
    for index, char in enumerate(value):
        if char in _ALWAYS_LATEX:
            out.append("\\" + _ALWAYS_LATEX[char])
            continue
        if char in _AMBIGUOUS_LATEX:
            letter, commands = _AMBIGUOUS_LATEX[char]
            rest = value[index + 1 :]
            if any(rest.startswith(word) for word in commands):
                out.append("\\" + letter)
                continue
        out.append(char)
    return "".join(out)


def _repair(value):
    """`repair_latex_escapes` over every string in a parsed JSON tree."""
    if isinstance(value, str):
        return repair_latex_escapes(value)
    if isinstance(value, dict):
        return {k: _repair(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_repair(v) for v in value]
    return value


_BAD_ESCAPE = re.compile(r'\\\\|\\(?!["\\/bfnrtu])')


def parse_json(raw: str) -> Any:
    """Parse a model's JSON, forgiving the two ways LaTeX and habit break it.

    A markdown fence around the object, and a lone backslash before a letter
    JSON has no escape for: "$\\sigma$" written with one backslash is not
    valid JSON at all, and the whole reply was being thrown away for it.
    """
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except ValueError:
        fixed = _BAD_ESCAPE.sub(
            lambda m: m.group(0) if len(m.group(0)) == 2 else "\\\\", text
        )
        return json.loads(fixed)


def complete_json(
    prompt: str,
    model_type: type,
    *,
    system: str | None = None,
    config: LLMConfig | None = None,
):
    """Call the model and validate its reply against a pydantic model."""
    config = config or LLMConfig.from_env()
    schema = (
        gemini_schema(model_type)
        if config.provider == "gemini"
        else model_type.model_json_schema()
    )
    problem = ""
    # At temperature zero a model that has started repeating itself never
    # stops, and asking again word for word gets the same reply back, from the
    # cache or from the model. A little chance is what breaks the loop.
    for temperature in (config.temperature, max(config.temperature, 0.4)):
        raw = complete(
            prompt, system=system, schema=schema, config=replace(config, temperature=temperature)
        )
        try:
            return model_type.model_validate(_repair(_whole_or_torn(raw)))
        except ValueError as exc:
            problem = str(exc)[:400]
    log.warning("%s could not be read: %s", model_type.__name__, problem)
    raise LLMError("The model's reply could not be read, twice over. Try asking it another way.")


def _whole_or_torn(raw: str) -> Any:
    """The reply as JSON, less its last entry if it was cut off mid-way.

    A long list cut off at the output limit is a good list with a torn last
    entry. Losing forty values over the forty-first is the worse outcome.
    """
    try:
        return parse_json(raw)
    except ValueError:
        if (end := raw.rfind("},")) == -1:
            raise
        return parse_json(raw[: end + 1] + "]}")


def stream(
    prompt: str,
    *,
    system: str | None = None,
    config: LLMConfig | None = None,
):
    """Yield the response in pieces as the model produces it.

    Generation runs for tens of seconds, and a reader watching a blank panel
    assumes it has hung. Streaming is not decoration here - it is the
    difference between a tool that feels alive and one that feels broken.

    Cached responses are replayed in chunks so a repeat request behaves the
    same way as the first, only faster.
    """
    config = config or LLMConfig.from_env()
    if not config.api_key and not config.cache_only:
        raise LLMError(NO_KEY)

    fingerprint = json.dumps(
        {
            "provider": config.provider,
            "model": config.model,
            "prompt": prompt,
            "system": system,
            "stream": True,
            "temperature": config.temperature,
        },
        sort_keys=True,
    )
    key = _cache_key(fingerprint)
    if config.use_cache and (hit := _cached(key)) is not None:
        for index in range(0, len(hit), 96):
            yield hit[index : index + 96]
        return

    if config.cache_only:
        raise CacheMiss(
            "this deployment answers only from its cache, and this request "
            "is not in it"
        )

    if config.provider == "gemini":
        url = GEMINI_STREAM.format(model=config.model)
        headers = {"x-goog-api-key": config.api_key, "Content-Type": "application/json"}
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": config.temperature,
                "maxOutputTokens": config.max_output_tokens,
            },
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        pieces = _gemini_pieces
    elif _speaks_openai(config.provider):
        url = _openai_url(config)
        headers = _openai_headers(config)
        payload = {**_openai_payload(prompt, system, None, config), "stream": True}
        pieces = _openai_pieces
    else:
        raise LLMError(f"unknown provider {config.provider!r}")

    collected: list[str] = []
    for attempt in range(config.max_retries):
        refused: httpx.Response | None = None
        # As in `_request`: a first try that has gone quiet is dropped early.
        patience = config.timeout / 3 if attempt == 0 else config.timeout
        try:
            with httpx.stream(
                "POST", url, json=payload, headers=headers, timeout=patience
            ) as response:
                if response.status_code != 200:
                    response.read()
                    refused = response
                else:
                    for line in response.iter_lines():
                        if not line.startswith("data:"):
                            continue
                        blob = line[5:].strip()
                        if not blob or blob == "[DONE]":
                            continue
                        try:
                            event = json.loads(blob)
                        except ValueError:
                            continue
                        for piece in pieces(event):
                            collected.append(piece)
                            yield piece
        except httpx.HTTPError as exc:
            if collected or attempt == config.max_retries - 1:
                raise LLMError(f"the stream broke: {exc}") from exc
            continue  # nothing was sent yet, so starting over repeats nothing

        if refused is None:
            break
        # Nothing has been sent yet, so an overloaded provider can be retried
        # without the reader seeing a sentence twice.
        _check_quota(refused)
        why = _explain(refused.status_code, refused.text)
        if not _retryable(refused.status_code) or attempt == config.max_retries - 1:
            raise LLMError(why)
        time.sleep(_wait(refused, attempt))

    if config.use_cache and collected:
        _remember(key, config.identity, "".join(collected))


def _gemini_pieces(event: dict):
    for candidate in event.get("candidates") or []:
        for part in candidate.get("content", {}).get("parts") or []:
            if piece := part.get("text"):
                yield piece


def _openai_pieces(event: dict):
    for choice in event.get("choices") or []:
        if piece := (choice.get("delta") or {}).get("content"):
            yield piece
