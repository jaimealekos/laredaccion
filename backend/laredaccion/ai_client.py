"""Cliente único de IA: enruta chat y embeddings al proveedor vigente.

La configuración efectiva (proveedor, modelo, presupuesto y claves) vive en
`AIConfigStore`; la API lo actualiza al guardar y cada llamada usa lo que haya
en ese momento, sin reiniciar.
"""

import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np

from . import storage, userdata
from .ai_providers import (
    AIError,
    EMBED_MODELS,
    PROVIDER_LABELS,
    embed_chunk,
    make_chat_adapter,
    normalize_rows,
)
from .config import AISettings
from .models import UsageRecord

_EMBED_CHUNK = 64


@dataclass(frozen=True)
class EffectiveAIConfig:
    """Proveedores, modelos y claves que se están usando ahora."""

    chat_provider: str
    chat_model: str
    embed_provider: str
    monthly_budget_usd: float | None
    keys: dict[str, str]


class AIConfigStore:
    """Configuración de IA de la base con las claves del entorno por debajo."""

    def __init__(
        self,
        db_path: Path,
        settings: AISettings,
        env_keys: Mapping[str, str],
    ) -> None:
        self._db_path = Path(db_path)
        self._settings = settings
        self._env_keys = dict(env_keys)
        self._lock = threading.Lock()
        self._effective: EffectiveAIConfig | None = None
        self._key_error: str | None = None

    @property
    def key_error(self) -> str | None:
        """Motivo por el que no se pudieron leer las claves guardadas."""
        return self._key_error

    def month_spent(self, now: datetime) -> float:
        """Gasto del mes en curso (hora de Madrid) de todos los proveedores."""
        conn = storage.connect(self._db_path)
        try:
            return userdata.ai_usage_month_spent_total(conn, now)
        finally:
            conn.close()

    def effective(self) -> EffectiveAIConfig:
        """Configuración vigente; la primera lectura va a la base."""
        with self._lock:
            if self._effective is None:
                self._effective = self._load()
            return self._effective

    def refresh(self) -> EffectiveAIConfig:
        """Relee la base (tras guardar desde la web)."""
        with self._lock:
            self._effective = self._load()
            return self._effective

    def key_info(self, provider: str) -> tuple[str | None, str | None]:
        """Origen (`web`/`env`) y clave efectiva de un proveedor."""
        with self._lock:
            if self._effective is None:
                self._effective = self._load()
            key = self._effective.keys.get(provider)
        if key is None:
            return None, None
        return ("web" if self._web_has(provider) else "env"), key

    def _web_has(self, provider: str) -> bool:
        conn = storage.connect(self._db_path)
        try:
            return storage.get_ai_key(conn, provider) is not None
        except storage.SecretBoxError:
            return False
        finally:
            conn.close()

    def _load(self) -> EffectiveAIConfig:
        conn = storage.connect(self._db_path)
        try:
            row = storage.get_ai_config(conn)
            try:
                web_keys = storage.get_ai_keys(conn)
            except storage.SecretBoxError as exc:
                # Clave de secretos equivocada: la IA queda sin clave web, pero
                # la aplicación sigue en pie y el motivo se muestra en `problem`.
                self._key_error = str(exc)
                web_keys = {}
            else:
                self._key_error = None
        finally:
            conn.close()

        if row is None:
            chat_provider = self._settings.default_chat_provider
            chat_model = self._settings.default_chat_model
            embed_provider = self._settings.default_embed_provider
            budget = None
        else:
            chat_provider = row.chat_provider
            chat_model = row.chat_model
            embed_provider = row.embed_provider
            budget = row.monthly_budget_usd

        keys = dict(self._env_keys)
        keys.update(web_keys)
        return EffectiveAIConfig(
            chat_provider=chat_provider,
            chat_model=chat_model,
            embed_provider=embed_provider,
            monthly_budget_usd=budget,
            keys=keys,
        )


class AIClient:
    """Contacto con el proveedor vigente, con reintentos y consumo."""

    def __init__(
        self,
        settings: AISettings,
        store: AIConfigStore,
        usage_sink: Callable[[UsageRecord], None],
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        anthropic_transport: object | None = None,
    ) -> None:
        self._settings = settings
        self._store = store
        self._usage_sink = usage_sink
        self._sleep = sleep
        self._clock = clock
        self._client = httpx.Client(
            transport=transport,
            timeout=settings.timeout_s,
            headers={
                "Content-Type": "application/json",
                "User-Agent": settings.user_agent,
            },
        )
        self._session = str(uuid.uuid4())
        self._anthropic_http = None
        self._anthropic_clients: dict[str, object] = {}
        if anthropic_transport is not None:
            import httpx2

            self._anthropic_http = httpx2.Client(
                transport=anthropic_transport
            )

    @property
    def chat_model(self) -> str:
        """Modelo de chat vigente en la configuración del motor."""
        return self._store.effective().chat_model

    @property
    def ready(self) -> bool:
        """Si hay clave para el chat y para los embeddings elegidos."""
        return self.problem is None

    @property
    def problem(self) -> str | None:
        """Qué falta para poder usar la IA, o `None` si está lista."""
        return self._problem(self._store.effective())

    def _problem(self, config: EffectiveAIConfig) -> str | None:
        """Mismo problema para la configuración que se acaba de leer."""
        for provider in (config.chat_provider, config.embed_provider):
            if not config.keys.get(provider):
                key_error = getattr(self._store, "key_error", None)
                if key_error:
                    return key_error
                return f"Falta la clave de {_label(provider)}"
        if config.monthly_budget_usd is not None:
            month_spent = getattr(self._store, "month_spent", None)
            if month_spent is not None:
                spent = month_spent(self._clock())
                if spent >= config.monthly_budget_usd:
                    return (
                        "Presupuesto del mes agotado "
                        f"({_money(spent)} $ de {_money(config.monthly_budget_usd)} $)"
                    )
        return None

    def chat_json(
        self, kind: str, system: str, user: str, max_tokens: int = 8000
    ) -> dict:
        """Pide al chat una respuesta JSON y la devuelve ya decodificada."""
        config = self._require_ready()
        provider = config.chat_provider
        adapter = make_chat_adapter(
            provider,
            config.chat_model,
            config.keys[provider],
            self._settings,
            self._client,
            sleep=self._sleep,
            clock=self._clock,
            session=self._session,
            anthropic_client=(
                self._anthropic_sdk(config.keys[provider])
                if provider == "anthropic"
                else None
            ),
        )
        data, cost = adapter.chat(system, user, max_tokens)
        self._record(
            kind,
            config.chat_provider,
            config.chat_model,
            cost.prompt_tokens,
            cost.completion_tokens,
            cost.usd,
            cost.request_id or str(uuid.uuid4()),
        )
        return data

    def embed(self, kind: str, texts: Sequence[str]) -> np.ndarray:
        """Devuelve los embeddings normalizados, troceados de 64 en 64."""
        config = self._require_ready()
        if not texts:
            return np.zeros(
                (0, self._settings.embed_dims), dtype=np.float32
            )

        provider = config.embed_provider
        model = EMBED_MODELS[provider]
        rows: list[list[float]] = []
        for start in range(0, len(texts), _EMBED_CHUNK):
            chunk = [
                text if text else "."
                for text in texts[start : start + _EMBED_CHUNK]
            ]
            result = embed_chunk(
                provider,
                chunk,
                config.keys[provider],
                self._settings,
                self._client,
                sleep=self._sleep,
            )
            rows.extend(result.vectors)
            self._record(
                kind,
                provider,
                model,
                result.usage.prompt_tokens,
                result.usage.completion_tokens,
                result.usage.usd,
                result.request_id,
            )

        return normalize_rows(np.asarray(rows, dtype=np.float32))

    def close(self) -> None:
        """Cierra los clientes HTTP subyacentes."""
        self._client.close()
        for sdk in self._anthropic_clients.values():
            sdk.close()
        self._anthropic_clients.clear()
        if self._anthropic_http is not None:
            self._anthropic_http.close()

    def _anthropic_sdk(self, api_key: str) -> object:
        """Cliente del SDK de Anthropic reutilizado por clave."""
        sdk = self._anthropic_clients.get(api_key)
        if sdk is not None:
            return sdk
        import anthropic

        kwargs: dict = {
            "api_key": api_key,
            "max_retries": 0,
            "timeout": self._settings.timeout_s,
        }
        if self._anthropic_http is not None:
            kwargs["http_client"] = self._anthropic_http
        sdk = anthropic.Anthropic(**kwargs)
        self._anthropic_clients[api_key] = sdk
        return sdk

    def _require_ready(self) -> EffectiveAIConfig:
        config = self._store.effective()
        problem = self._problem(config)
        if problem is not None:
            raise AIError(problem)
        return config

    def _record(
        self,
        kind: str,
        provider: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        usd: float,
        request_id: str,
    ) -> None:
        self._usage_sink(
            UsageRecord(
                ts=self._clock(),
                kind=kind,
                model=model,
                prompt_tokens=int(prompt_tokens or 0),
                completion_tokens=int(completion_tokens or 0),
                allowance_usd=float(usd or 0.0),
                request_id=request_id,
                provider=provider,
            )
        )


def _label(provider: str) -> str:
    return PROVIDER_LABELS.get(provider, provider)


def _money(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")
