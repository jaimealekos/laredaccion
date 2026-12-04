"""Proveedores de IA: modelos, chat, embeddings y cálculo de coste.

Cada proveedor tiene su URL y sus cabeceras; aquí se concentra todo lo que
depende de ellos para que `ai_client` solo enrute según la configuración
vigente. Las llamadas no se hacen aquí salvo dentro de los adaptadores, que
reciben el cliente HTTP para poder probarse sin red.
"""

import json
import logging
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
import numpy as np

from .config import AISettings
from .models import sort_key

_LOGGER = logging.getLogger(__name__)

PROVIDERS: tuple[str, ...] = (
    "opencode_go",
    "anthropic",
    "deepseek",
    "openrouter",
)
PROVIDER_LABELS: dict[str, str] = {
    "opencode_go": "OpenCode Go",
    "anthropic": "Anthropic",
    "deepseek": "DeepSeek",
    "openrouter": "OpenRouter",
}
EMBED_PROVIDERS: tuple[str, ...] = ("opencode_go", "openrouter")
EMBED_MODELS: dict[str, str] = {
    "opencode_go": "qwen3-embedding-8b",
    "openrouter": "qwen/qwen3-embedding-8b",
}

CHAT_URLS: dict[str, str] = {
    "opencode_go": "https://opencode.ai/zen/go/v1/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/messages",
    "deepseek": "https://api.deepseek.com/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
}
EMBED_URLS: dict[str, str] = {
    "opencode_go": "https://opencode.ai/inference/go/openai/v1/embeddings",
    "openrouter": "https://openrouter.ai/api/v1/embeddings",
}
MODELS_URLS: dict[str, str] = {
    "opencode_go": "https://opencode.ai/zen/go/v1/models",
    "anthropic": "https://api.anthropic.com/v1/models?limit=100",
    "deepseek": "https://api.deepseek.com/models",
    "openrouter": "https://openrouter.ai/api/v1/models",
}
USAGE_URLS: dict[str, str] = {
    "opencode_go": "https://opencode.ai/zen/go/v1/usage",
}
KEY_URLS: dict[str, str] = {"openrouter": "https://openrouter.ai/api/v1/key"}
CREDITS_URLS: dict[str, str] = {
    "openrouter": "https://openrouter.ai/api/v1/credits"
}
BALANCE_URLS: dict[str, str] = {
    "deepseek": "https://api.deepseek.com/user/balance"
}
ANTHROPIC_VERSION = "2023-06-01"
_ANTHROPIC_JSON_HINT = (
    "\n\nResponde solo con un objeto JSON válido, sin texto antes ni después."
)
_MODEL_CACHE_S = 600
_MODEL_CACHE: dict[tuple[str, str], tuple[float, tuple["ModelInfo", ...]]] = {}
_EFFORT_MODELS: dict[tuple[str, str], set[str]] = {}
_PRICED_WARNED: set[tuple[str, str]] = set()


class AIError(Exception):
    """Error explicable al usuario al hablar con un proveedor de IA."""


class _ContentRetry(Exception):
    """Respuesta HTTP 200 que debe reintentarse por su contenido."""


@dataclass(frozen=True)
class ModelInfo:
    """Modelo que ofrece un proveedor, con su precio si se conoce."""

    id: str
    name: str
    input_usd_m: float | None
    output_usd_m: float | None
    context: int | None


@dataclass(frozen=True)
class UsageCost:
    """Tokens consumidos y coste en USD de una llamada."""

    prompt_tokens: int
    completion_tokens: int
    usd: float
    request_id: str | None = None


@dataclass(frozen=True)
class EmbedChunk:
    """Vectores de un trozo y el consumo que declaró el proveedor."""

    vectors: list[list[float]]
    usage: UsageCost
    request_id: str


def list_models(
    provider: str,
    api_key: str,
    client: httpx.Client,
    prices: Mapping | None = None,
    *,
    user_agent: str | None = None,
) -> list[ModelInfo]:
    """Lista en vivo los modelos del proveedor, filtrados y ordenados."""
    _check_provider(provider)
    cache_key = (provider, api_key)
    cached = _MODEL_CACHE.get(cache_key)
    now = time.monotonic()
    if cached is not None and now - cached[0] < _MODEL_CACHE_S:
        return list(cached[1])

    response = _get(
        provider,
        MODELS_URLS[provider],
        api_key,
        client,
        user_agent,
    )
    payload = _json_object(provider, response, "la lista de modelos")
    items = _parse_models(provider, payload, prices if prices is not None else {})
    items.sort(key=lambda item: sort_key(item.name))
    _MODEL_CACHE[cache_key] = (now, tuple(items))
    if provider == "anthropic":
        _EFFORT_MODELS[cache_key] = _effort_ids(payload)
    return list(items)


def clear_model_cache() -> None:
    """Olvida las listas cacheadas (solo para pruebas)."""
    _MODEL_CACHE.clear()
    _EFFORT_MODELS.clear()


def make_chat_adapter(
    provider: str,
    model: str,
    api_key: str,
    settings: AISettings,
    client: httpx.Client,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    session: str | None = None,
    anthropic_client: object | None = None,
) -> "ChatAdapter":
    """Crea el adaptador de chat del proveedor indicado."""
    _check_provider(provider)
    if provider == "anthropic":
        return AnthropicChat(
            model,
            api_key,
            settings,
            client,
            sleep=sleep,
            clock=clock,
            sdk=anthropic_client,
        )
    return OpenAICompatibleChat(
        provider,
        model,
        api_key,
        settings,
        client,
        sleep=sleep,
        clock=clock,
        session=session,
    )


class ChatAdapter:
    """Interfaz común de los adaptadores de chat."""

    def chat(
        self, system: str, user: str, max_tokens: int
    ) -> tuple[dict, UsageCost]:
        raise NotImplementedError


class OpenAICompatibleChat(ChatAdapter):
    """Chat de OpenCode Go, DeepSeek y OpenRouter (API compatible)."""

    def __init__(
        self,
        provider: str,
        model: str,
        api_key: str,
        settings: AISettings,
        client: httpx.Client,
        *,
        sleep: Callable[[float], None],
        clock: Callable[[], datetime],
        session: str | None,
    ) -> None:
        self._provider = provider
        self._model = model
        self._api_key = api_key
        self._settings = settings
        self._client = client
        self._sleep = sleep
        self._clock = clock
        self._session = session or str(uuid.uuid4())

    def chat(
        self, system: str, user: str, max_tokens: int
    ) -> tuple[dict, UsageCost]:
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": max_tokens,
        }
        if self._provider in ("opencode_go", "deepseek"):
            body["thinking"] = {"type": "disabled"}
        elif self._provider == "openrouter":
            body["reasoning"] = {"enabled": False}

        headers = self._headers()
        retries = self._settings.retries
        last_error = "sin intentos"
        for attempt in range(1, retries + 1):
            try:
                response = self._client.post(
                    CHAT_URLS[self._provider], json=body, headers=headers
                )
            except httpx.TransportError as exc:
                last_error = redact_key(
                    f"{type(exc).__name__}: {exc}", self._api_key
                )
                self._sleep_before_retry(attempt, retries)
                continue

            status = response.status_code
            if status in (401, 403):
                raise AIError(
                    f"{PROVIDER_LABELS[self._provider]} rechazó la clave "
                    f"(HTTP {status})"
                )
            if 400 <= status < 500 and status != 429:
                raise AIError(
                    redact_key(
                        f"{PROVIDER_LABELS[self._provider]} respondió "
                        f"{status}: {response.text[:200]}",
                        self._api_key,
                    )
                )
            if status != 200:
                last_error = f"HTTP {status}"
                self._sleep_before_retry(attempt, retries)
                continue

            try:
                data = response.json()
            except ValueError:
                last_error = "la respuesta no es JSON"
                self._sleep_before_retry(attempt, retries)
                continue
            if not isinstance(data, dict):
                last_error = "la respuesta no es un objeto JSON"
                self._sleep_before_retry(attempt, retries)
                continue

            usage = _openai_cost(
                self._provider,
                self._model,
                data.get("usage") or {},
                self._settings,
                self._clock(),
            )
            usage = UsageCost(
                usage.prompt_tokens,
                usage.completion_tokens,
                usage.usd,
                str(data.get("id") or "") or None,
            )
            try:
                return _parse_openai_chat(data), usage
            except _ContentRetry as exc:
                last_error = str(exc)
                self._sleep_before_retry(attempt, retries)

        raise AIError(
            redact_key(
                f"{PROVIDER_LABELS[self._provider]} no respondió tras "
                f"{retries} intentos: {last_error}",
                self._api_key,
            )
        )

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "User-Agent": self._settings.user_agent,
        }
        if self._provider == "opencode_go":
            headers["x-opencode-session"] = self._session
        return headers

    def _sleep_before_retry(self, attempt: int, retries: int) -> None:
        if attempt < retries:
            self._sleep(2**attempt)


class AnthropicChat(ChatAdapter):
    """Chat con el SDK oficial de Anthropic."""

    def __init__(
        self,
        model: str,
        api_key: str,
        settings: AISettings,
        client: httpx.Client,
        *,
        sleep: Callable[[float], None],
        clock: Callable[[], datetime],
        sdk: object | None = None,
    ) -> None:
        import anthropic

        self._anthropic = anthropic
        self._model = model
        self._api_key = api_key
        self._settings = settings
        self._client = client
        self._sleep = sleep
        self._clock = clock
        self._sdk = sdk or anthropic.Anthropic(
            api_key=api_key,
            max_retries=0,
            timeout=settings.timeout_s,
        )

    def chat(
        self, system: str, user: str, max_tokens: int
    ) -> tuple[dict, UsageCost]:
        kwargs: dict = {
            "model": self._model,
            "max_tokens": max_tokens,
            "system": system + _ANTHROPIC_JSON_HINT,
            "messages": [{"role": "user", "content": user}],
        }
        if self._effort_supported():
            kwargs["output_config"] = {"effort": "low"}

        retries = self._settings.retries
        last_error = "sin intentos"
        for attempt in range(1, retries + 1):
            try:
                response = self._sdk.messages.create(**kwargs)
            except (
                self._anthropic.AuthenticationError,
                self._anthropic.PermissionDeniedError,
            ):
                raise AIError(
                    "Anthropic rechazó la clave (HTTP 401/403)"
                ) from None
            except self._anthropic.BadRequestError as exc:
                raise AIError(
                    redact_key(
                        f"Anthropic respondió 400: {_error_text(exc)}",
                        self._api_key,
                    )
                ) from None
            except (
                self._anthropic.RateLimitError,
                self._anthropic.APIConnectionError,
                self._anthropic.InternalServerError,
            ) as exc:
                last_error = redact_key(
                    f"{type(exc).__name__}: {exc}", self._api_key
                )
                self._sleep_before_retry(attempt, retries)
                continue
            except self._anthropic.APIStatusError as exc:
                status = getattr(exc, "status_code", 502)
                last_error = f"HTTP {status}"
                self._sleep_before_retry(attempt, retries)
                continue

            usage = response.usage
            cost = _token_cost(
                "anthropic",
                self._model,
                int(getattr(usage, "input_tokens", 0) or 0),
                int(getattr(usage, "output_tokens", 0) or 0),
                0,
                self._settings,
                self._clock(),
            )
            try:
                return _parse_anthropic_chat(response), UsageCost(
                    prompt_tokens=int(
                        getattr(usage, "input_tokens", 0) or 0
                    ),
                    completion_tokens=int(
                        getattr(usage, "output_tokens", 0) or 0
                    ),
                    usd=cost,
                    request_id=(
                        str(getattr(response, "id", "") or "") or None
                    ),
                )
            except _ContentRetry as exc:
                last_error = str(exc)
                self._sleep_before_retry(attempt, retries)

        raise AIError(
            redact_key(
                f"Anthropic no respondió tras {retries} intentos: "
                f"{last_error}",
                self._api_key,
            )
        )

    def _effort_supported(self) -> bool:
        try:
            list_models(
                "anthropic",
                self._api_key,
                self._client,
                self._settings.prices,
                user_agent=self._settings.user_agent,
            )
        except AIError as exc:
            _LOGGER.warning(
                "No se pudo leer la lista de modelos de Anthropic para "
                "decidir effort: %s",
                redact_key(str(exc), self._api_key),
            )
            return False
        return self._model in _EFFORT_MODELS.get(
            ("anthropic", self._api_key), set()
        )

    def _sleep_before_retry(self, attempt: int, retries: int) -> None:
        if attempt < retries:
            self._sleep(2**attempt)


def embed_chunk(
    provider: str,
    chunk: list[str],
    api_key: str,
    settings: AISettings,
    client: httpx.Client,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> EmbedChunk:
    """Pide los embeddings de un trozo de textos."""
    if provider not in EMBED_PROVIDERS:
        raise AIError(
            f"{PROVIDER_LABELS.get(provider, provider)} no ofrece embeddings"
        )
    body = {
        "model": EMBED_MODELS[provider],
        "input": chunk,
        "dimensions": settings.embed_dims,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": settings.user_agent,
    }
    retries = settings.retries
    last_error = "sin intentos"
    for attempt in range(1, retries + 1):
        try:
            response = client.post(
                EMBED_URLS[provider], json=body, headers=headers
            )
        except httpx.TransportError as exc:
            last_error = redact_key(
                f"{type(exc).__name__}: {exc}", api_key
            )
            _sleep_before_retry(sleep, attempt, retries)
            continue

        status = response.status_code
        label = PROVIDER_LABELS[provider]
        if status in (401, 403):
            raise AIError(f"{label} rechazó la clave (HTTP {status})")
        if 400 <= status < 500 and status != 429:
            raise AIError(
                redact_key(
                    f"{label} respondió {status}: {response.text[:200]}",
                    api_key,
                )
            )
        if status != 200:
            last_error = f"HTTP {status}"
            _sleep_before_retry(sleep, attempt, retries)
            continue

        try:
            data = response.json()
        except ValueError:
            last_error = "la respuesta no es JSON"
            _sleep_before_retry(sleep, attempt, retries)
            continue
        if not isinstance(data, dict):
            last_error = "la respuesta no es un objeto JSON"
            _sleep_before_retry(sleep, attempt, retries)
            continue

        vectors = _parse_embeddings(data, len(chunk), settings.embed_dims)
        usage = data.get("usage") or {}
        if provider == "openrouter":
            usd = float(usage.get("cost") or 0.0)
        else:
            usd = float((usage.get("opencode") or {}).get("allowance") or 0.0)
        return EmbedChunk(
            vectors=vectors,
            usage=UsageCost(
                prompt_tokens=int(usage.get("prompt_tokens") or 0),
                completion_tokens=0,
                usd=usd,
            ),
            request_id=str(data.get("id") or uuid.uuid4()),
        )

    raise AIError(
        redact_key(
            f"{PROVIDER_LABELS[provider]} no respondió tras {retries} "
            f"intentos: {last_error}",
            api_key,
        )
    )


def normalize_rows(array: np.ndarray) -> np.ndarray:
    """Normaliza cada fila a norma 1; las filas nulas se quedan a cero."""
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    return np.divide(
        array, norms, out=np.zeros_like(array), where=norms > 0
    )


def redact_key(text: str, api_key: str | None) -> str:
    """Sustituye la clave por `***` antes de enseñar o registrar el error."""
    if not api_key:
        return text
    return text.replace(api_key, "***")


def _get(
    provider: str,
    url: str,
    api_key: str,
    client: httpx.Client,
    user_agent: str | None = None,
) -> httpx.Response:
    headers = _auth_headers(provider, api_key, user_agent)
    try:
        response = client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        raise AIError(
            redact_key(
                f"{PROVIDER_LABELS[provider]}: no se pudo consultar "
                f"({type(exc).__name__}: {exc})",
                api_key,
            )
        ) from None
    status = response.status_code
    if status in (401, 403):
        raise AIError(
            f"{PROVIDER_LABELS[provider]} rechazó la clave (HTTP {status})"
        )
    if status != 200:
        raise AIError(
            redact_key(
                f"{PROVIDER_LABELS[provider]} respondió {status} al "
                f"consultar ({response.text[:200]})",
                api_key,
            )
        )
    return response


def _auth_headers(
    provider: str, api_key: str, user_agent: str | None
) -> dict[str, str]:
    agent = user_agent or AISettings().user_agent
    if provider == "anthropic":
        return {
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "User-Agent": agent,
        }
    return {
        "Authorization": f"Bearer {api_key}",
        "User-Agent": agent,
    }


def _json_object(provider: str, response: httpx.Response, what: str) -> dict:
    try:
        data = response.json()
    except ValueError:
        raise AIError(
            f"{PROVIDER_LABELS[provider]}: {what} no es JSON válido"
        ) from None
    if not isinstance(data, dict):
        raise AIError(
            f"{PROVIDER_LABELS[provider]}: {what} no es un objeto JSON"
        )
    return data


def _parse_models(
    provider: str, payload: dict, prices: Mapping
) -> list[ModelInfo]:
    raw = payload.get("data")
    if raw is None:
        raw = payload.get("models")
    if not isinstance(raw, list):
        raise AIError(
            f"{PROVIDER_LABELS[provider]}: la lista de modelos no es una lista"
        )
    parsed: list[ModelInfo] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        model = _parse_model(provider, item, prices)
        if model is not None:
            parsed.append(model)
    return parsed


def _parse_model(
    provider: str, item: dict, prices: Mapping
) -> ModelInfo | None:
    model_id = item.get("id")
    if not isinstance(model_id, str) or not model_id:
        return None
    name = item.get("name") or item.get("display_name") or model_id
    if provider == "opencode_go":
        if item.get("type") != "chat":
            return None
        if "chat-completions" not in (item.get("api") or []):
            return None
        capabilities = item.get("capabilities") or {}
        if not capabilities.get("structured_output"):
            return None
        cost = (item.get("cost") or {}).get("text") or {}
        input_price = (cost.get("input") or {}).get("price")
        output_price = (cost.get("output") or {}).get("price")
        return ModelInfo(
            id=model_id,
            name=str(name),
            input_usd_m=_as_float(input_price),
            output_usd_m=_as_float(output_price),
            context=_as_int(
                item.get("context_length") or item.get("context")
            ),
        )
    if provider == "anthropic":
        model = ModelInfo(
            id=model_id,
            name=str(name),
            input_usd_m=None,
            output_usd_m=None,
            context=None,
        )
        prices_for = (prices.get("anthropic") or {}).get(model_id)
    elif provider == "deepseek":
        model = ModelInfo(
            id=model_id,
            name=str(name),
            input_usd_m=None,
            output_usd_m=None,
            context=_as_int(item.get("context_length")),
        )
        prices_for = (prices.get("deepseek") or {}).get(model_id)
    else:
        supported = item.get("supported_parameters") or []
        architecture = item.get("architecture") or {}
        modalities = architecture.get("output_modalities") or []
        if "response_format" not in supported or "text" not in modalities:
            return None
        pricing = item.get("pricing") or {}
        model = ModelInfo(
            id=model_id,
            name=str(name),
            input_usd_m=_times_million(pricing.get("prompt")),
            output_usd_m=_times_million(pricing.get("completion")),
            context=_as_int(item.get("context_length")),
        )
        prices_for = None

    if isinstance(prices_for, Mapping):
        model = ModelInfo(
            id=model.id,
            name=model.name,
            input_usd_m=_as_float(prices_for.get("input")),
            output_usd_m=_as_float(prices_for.get("output")),
            context=model.context,
        )
    return model


def _effort_ids(payload: dict) -> set[str]:
    ids: set[str] = set()
    raw = payload.get("data")
    if raw is None:
        raw = payload.get("models")
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        capabilities = item.get("capabilities") or {}
        effort = capabilities.get("effort") or {}
        if effort.get("supported") and isinstance(item.get("id"), str):
            ids.add(item["id"])
    return ids


def _parse_openai_chat(data: dict) -> dict:
    choices = data.get("choices") or []
    if not choices:
        raise _ContentRetry("la respuesta no trae choices")
    choice = choices[0]
    if choice.get("finish_reason") == "length":
        raise _ContentRetry("finish_reason=length")
    content = (choice.get("message") or {}).get("content")
    return _parse_json_content(content)


def _parse_anthropic_chat(response) -> dict:
    stop_reason = getattr(response, "stop_reason", None)
    if stop_reason in ("max_tokens", "refusal"):
        raise _ContentRetry(f"stop_reason={stop_reason}")
    parts: list[str] = []
    for block in getattr(response, "content", []) or []:
        if getattr(block, "type", None) == "text":
            parts.append(getattr(block, "text", ""))
    return _parse_json_content("".join(parts))


def _parse_json_content(content) -> dict:
    if not isinstance(content, str):
        raise _ContentRetry("el contenido no es texto")
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
    except ValueError:
        raise _ContentRetry("el contenido no es JSON") from None
    if not isinstance(parsed, dict):
        raise _ContentRetry("el contenido no es un objeto JSON")
    return parsed


def _parse_embeddings(
    data: dict, expected: int, dims: int
) -> list[list[float]]:
    items = data.get("data") or []
    if len(items) != expected:
        raise AIError(
            f"Embeddings: se esperaban {expected} vectores y llegaron "
            f"{len(items)}"
        )
    vectors: list[list[float]] = []
    for index, item in enumerate(items):
        vector = item.get("embedding") if isinstance(item, dict) else None
        if vector is None:
            raise AIError(f"Embeddings: el vector {index} no trae 'embedding'")
        if len(vector) != dims:
            raise AIError(
                f"Embeddings: el vector {index} tiene {len(vector)} "
                f"dimensiones y se esperaban {dims}"
            )
        vectors.append(vector)
    return vectors


def _openai_cost(
    provider: str, model: str, usage: dict, settings: AISettings, now: datetime
) -> UsageCost:
    prompt = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    if provider == "opencode_go":
        usd = float((usage.get("opencode") or {}).get("allowance") or 0.0)
    elif provider == "openrouter":
        usd = float(usage.get("cost") or 0.0)
    else:
        hit = usage.get("prompt_cache_hit_tokens")
        miss = usage.get("prompt_cache_miss_tokens")
        if hit is not None or miss is not None:
            cached_prompt = int(hit or 0)
            if miss is None:
                # Solo llegó el acierto: el fallo es el resto del prompt.
                fresh_prompt = max(0, prompt - cached_prompt)
            else:
                fresh_prompt = int(miss)
            prompt = cached_prompt + fresh_prompt
        else:
            cached_prompt = 0
            fresh_prompt = prompt
        usd = _token_cost(
            provider,
            model,
            fresh_prompt,
            completion,
            cached_prompt,
            settings,
            now,
        )
    return UsageCost(
        prompt_tokens=prompt, completion_tokens=completion, usd=usd
    )


def _token_cost(
    provider: str,
    model: str,
    fresh_prompt: int,
    completion: int,
    cached_prompt: int,
    settings: AISettings,
    now: datetime,
) -> float:
    table = settings.prices.get(provider) or {}
    price = table.get(model)
    if not isinstance(price, Mapping):
        _warn_missing_price(provider, model)
        return 0.0
    input_price = float(price.get("input") or 0.0)
    output_price = float(price.get("output") or 0.0)
    cache_price = float(price.get("cache_read") or input_price)
    usd = (
        fresh_prompt / 1_000_000 * input_price
        + cached_prompt / 1_000_000 * cache_price
        + completion / 1_000_000 * output_price
    )
    if provider == "deepseek" and _is_peak(now, settings.deepseek_peak):
        usd *= float(settings.deepseek_peak.get("factor") or 1)
    return usd


def _is_peak(now: datetime, peak: Mapping) -> bool:
    moment = now.astimezone(timezone.utc)
    weekdays = peak.get("weekdays") or []
    if moment.weekday() not in weekdays:
        return False
    for start, end in peak.get("hours_utc") or []:
        if int(start) <= moment.hour < int(end):
            return True
    return False


def _warn_missing_price(provider: str, model: str) -> None:
    key = (provider, model)
    if key in _PRICED_WARNED:
        return
    _PRICED_WARNED.add(key)
    _LOGGER.warning(
        "Sin precio para %s/%s: el coste se registra como 0",
        provider,
        model,
    )


def _sleep_before_retry(
    sleep: Callable[[float], None], attempt: int, retries: int
) -> None:
    if attempt < retries:
        sleep(2**attempt)


def _check_provider(provider: str) -> None:
    if provider not in PROVIDERS:
        raise AIError(f"Proveedor de IA desconocido: {provider}")


def _error_text(exc: Exception) -> str:
    text = str(exc)
    return text[:200] if text else type(exc).__name__


def _times_million(value) -> float | None:
    number = _as_float(value)
    return None if number is None else number * 1_000_000


def _as_float(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _as_int(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value
