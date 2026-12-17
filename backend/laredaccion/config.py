"""Carga de la configuración del proyecto desde YAML y entorno.

Lee `config/sources.yaml` y `config/settings.yaml`, valida los valores y aplica
los ajustes que el administrador cambia desde la web.
"""

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import Any, TypeVar, cast

import yaml

from laredaccion.models import CATEGORIES, SourceDef

from .mailer import SmtpSettings

_DEFAULT_PORT = 8098
_DEFAULT_PUBLIC_URL = "http://localhost:8098"
# Iguales a los valores por defecto de netguard.py para la red saliente.
_DEFAULT_FETCH_MAX_BYTES = 5 * 1024 * 1024
_DEFAULT_FETCH_TIMEOUT_S = 30.0
_PROVIDER_ENV_VARS: dict[str, str] = {
    "opencode_go": "LAREDACCION_AI_KEY",
    "anthropic": "LAREDACCION_ANTHROPIC_KEY",
    "deepseek": "LAREDACCION_DEEPSEEK_KEY",
    "openrouter": "LAREDACCION_OPENROUTER_KEY",
}
_DEFAULT_SMTP_PORT = 587
_SOURCE_ID_RE = re.compile(r"[a-z0-9_]+")
_RANGE_LIMITS: dict[str, tuple[int, int]] = {
    "cadence_min": (5, 1440),
    "retention_days": (1, 365),
    "digest_hour": (0, 23),
    "feed_window_hours": (1, 168),
    "opinion_window_hours": (1, 168),
    "opinion_per_source_max": (1, 20),
    "author_fetch_max": (0, 1000),
    "generic_image_min_articles": (0, 1000),
    "snapshot_grace_min": (1, 1440),
    "snapshot_limit": (1, 200),
    "read_cache_ttl_s": (1, 86400),
    "read_cache_max_mb": (1, 4096),
    "headline_min_sources": (1, 100),
    "headline_min_interval_min": (0, 1440),
    "headline_max_per_cycle": (1, 1000),
    "headline_batch_size": (1, 100),
    "headline_max_words": (1, 100),
    "public_api_rate_per_hour": (1, 100000),
    "weekly_digest_weekday": (0, 6),
    "weekly_digest_hour": (0, 23),
    "weekly_digest_size": (1, 100),
    "x_daily_limit": (0, 1000),
}
_OVERRIDE_KEYS = (
    "cadence_min",
    "profile_text",
    "weights",
    "retention_days",
    "digest_hour",
    "feed_window_hours",
    "opinion_window_hours",
    "opinion_per_source_max",
    "author_fetch_max",
    "generic_image_min_articles",
    "alerts_email",
    "headline_min_sources",
    "headline_min_interval_min",
    "headline_regen_growth",
    "headline_max_per_cycle",
    "headline_batch_size",
    "headline_max_words",
    "public_api_rate_per_hour",
    "x_post_digest",
    "x_post_weekly",
)
USER_OVERRIDE_KEYS = ("profile_text", "weights")
# Claves de `user_settings` que no son ajustes y por eso no se aplican aquí.
_USER_DATA_KEYS = ("excluded_sources", "source_order")
ADMIN_OVERRIDE_KEYS = (
    "cadence_min",
    "feed_window_hours",
    "opinion_window_hours",
    "opinion_per_source_max",
    "retention_days",
    "digest_hour",
    "author_fetch_max",
    "generic_image_min_articles",
    "alerts_email",
    "headline_min_sources",
    "headline_min_interval_min",
    "headline_regen_growth",
    "headline_max_per_cycle",
    "headline_batch_size",
    "headline_max_words",
    "public_api_rate_per_hour",
    "x_post_digest",
    "x_post_weekly",
)
_T = TypeVar("_T")


class ConfigError(Exception):
    """Error de configuración explicable al usuario."""


def _default_half_lives() -> dict[str, float]:
    return {
        "ultima_hora": 6,
        "noticia": 18,
        "analisis": 48,
        "opinion": 48,
        "entrevista": 48,
        "servicio": 24,
        "deportes": 18,
        "otros": 24,
    }


def _default_deepseek_peak() -> dict:
    return {
        "factor": 2,
        "weekdays": [0, 1, 2, 3, 4],
        "hours_utc": [[1, 4], [6, 10]],
    }


@dataclass(frozen=True)
class AISettings:
    """Parámetros del motor de IA interno."""

    default_chat_provider: str = "opencode_go"
    default_chat_model: str = "deepseek-v4.1-flash"
    default_embed_provider: str = "opencode_go"
    embed_dims: int = 1024
    batch_size: int = 40
    max_attempts: int = 3
    timeout_s: float = 120.0
    retries: int = 3
    user_agent: str = "laredaccion/0.1"
    # La tabla de precios vive solo en config/settings.yaml; sin ella queda vacía.
    prices: dict[str, dict[str, dict[str, float]]] = field(default_factory=dict)
    deepseek_peak: dict = field(default_factory=_default_deepseek_peak)


@dataclass(frozen=True)
class ClusterParams:
    """Umbrales y ventana del agrupador de historias."""

    same_threshold: float = 0.85
    doubt_threshold: float = 0.55
    window_hours: int = 48
    merge_threshold: float = 0.66


@dataclass(frozen=True)
class RedaccionParams:
    """Ajustes de la redacción propia para historias de portada."""

    activada: bool = True
    portada_top: int = 40
    max_fuentes: int = 5
    min_fuentes: int = 1
    max_chars_fuente: int = 8000
    max_chars_total: int = 30000
    max_por_ciclo: int = 3
    min_intervalo_min: int = 60
    regen_crecimiento: float = 0.3
    max_tokens: int = 4000
    verificar: bool = False


@dataclass(frozen=True)
class InterestParams:
    """Parámetros del cálculo del perfil de interés."""

    window_days: int = 60
    half_life_days: float = 14.0
    prior: float = 3.0
    text_weight: float = 3.0
    cos_center: float = 0.30
    cos_scale: float = 0.30
    vector_share: float = 0.5


@dataclass(frozen=True)
class ViewParams:
    """Umbrales y lote del emparejamiento con vistas."""

    candidate_threshold: float = 0.45
    accept_threshold: float = 0.82
    batch_size: int = 30


@dataclass(frozen=True)
class RankWeights:
    """Pesos de las tres componentes de la nota del feed."""

    interest: float = 0.5
    editorial: float = 0.3
    freshness: float = 0.2


@dataclass(frozen=True)
class FetchSettings:
    """Límites de las descargas de contenido de terceros."""

    # Tope de cuerpo por respuesta (5 MiB por defecto).
    max_bytes: int = _DEFAULT_FETCH_MAX_BYTES
    # Plazo total de una petición, redirecciones incluidas (30 s por defecto).
    total_timeout_s: float = _DEFAULT_FETCH_TIMEOUT_S


@dataclass(frozen=True)
class ProxySettings:
    """Ajustes del proxy de descarga."""

    stick_after: int = 2
    stick_hours: float = 6.0
    timeout_s: float = 25.0


@dataclass(frozen=True)
class MonitorSettings:
    """Umbrales de las luces del monitor de estado."""

    stale_factor: float = 3
    fail_streak_error: int = 3
    success_warn_pct: float = 90
    low_items_ratio: float = 0.5
    cycle_stale_min: float = 5
    pending_ai_warn: int = 200
    budget_warn_pct: float = 75
    budget_error_pct: float = 90
    cycles_keep_days: int = 30
    alert_cooldown_hours: float = 6.0


@dataclass(frozen=True)
class Settings:
    """Ajustes generales editables desde la web."""

    cadence_min: int = 30
    profile_text: str = ""
    weights: RankWeights = RankWeights()
    retention_days: int = 30
    digest_hour: int = 7
    # Publicar en X el informe diario y el semanal al generarse.
    x_post_digest: bool = False
    x_post_weekly: bool = False
    feed_window_hours: int = 36
    opinion_window_hours: int = 48
    opinion_per_source_max: int = 3
    author_fetch_max: int = 150
    generic_image_min_articles: int = 3
    alerts_email: bool = True
    min_title_len: int = 25
    snapshot_hours: tuple[int, ...] = (2, 8, 14, 20)
    snapshot_grace_min: int = 90
    snapshot_limit: int = 60
    read_cache_ttl_s: int = 600
    read_cache_max_mb: int = 64
    # Titulares generados por IA: medios mínimos, intervalo entre pasadas,
    # crecimiento que fuerza regenerar, tope por ciclo, lote y palabras máximas.
    headline_min_sources: int = 1
    headline_min_interval_min: int = 60
    headline_regen_growth: float = 0.3
    headline_max_per_cycle: int = 40
    headline_batch_size: int = 10
    headline_max_words: int = 18
    # Peticiones por hora que se admiten de cada clave de la API pública.
    public_api_rate_per_hour: int = 600
    # Resumen semanal: día de la semana (0 = lunes, 6 = domingo), hora local de
    # Madrid en que se genera y grupos como máximo.
    weekly_digest_weekday: int = 6
    weekly_digest_hour: int = 9
    weekly_digest_size: int = 10
    # Tuits como máximo al día del bot de X.
    x_daily_limit: int = 10
    half_lives_h: dict[str, float] = field(default_factory=_default_half_lives)
    cluster: ClusterParams = ClusterParams()
    interest: InterestParams = InterestParams()
    redaccion: RedaccionParams = RedaccionParams()
    views: ViewParams = ViewParams()
    fetch: FetchSettings = FetchSettings()
    proxy: ProxySettings = ProxySettings()
    monitor: MonitorSettings = MonitorSettings()


@dataclass(frozen=True)
class Config:
    """Configuración completa ya validada."""

    sources: tuple[SourceDef, ...]
    settings: Settings
    ai: AISettings
    data_dir: Path
    frontend_dir: Path | None
    ai_disabled: bool
    port: int
    provider_env_keys: dict[str, str] = field(default_factory=dict)
    public_url: str = _DEFAULT_PUBLIC_URL
    admin_username: str | None = None
    admin_email: str | None = None
    smtp: SmtpSettings | None = None
    # LAREDACCION_COLLECTION_DISABLED=1: no arranca la recogida (copia beta que solo lee).
    collection_disabled: bool = False
    # Publicación en X: "api" (OAuth 1.0a) o "twikit" (API interna por el túnel).
    x_mode: str = "api"
    x_username: str | None = None
    x_email: str | None = None
    x_password: str | None = None
    x_totp_secret: str | None = None
    x_proxy: str = ""


def load_config(config_dir: Path, env: Mapping[str, str]) -> Config:
    """Carga y valida fuentes, ajustes, IA y variables de entorno.

    Si `config/settings.yaml` no existe se usan los valores por defecto de
    `Settings` y `AISettings`.
    """
    config_dir = Path(config_dir)
    sources = _load_sources(config_dir / "sources.yaml")
    settings_data, ai_data = _load_yaml_settings(config_dir / "settings.yaml")
    settings = _build_settings(settings_data)
    ai = _build_ai(ai_data)

    ai_disabled = env.get("LAREDACCION_AI_DISABLED") == "1"
    provider_env_keys = {
        provider: env[variable]
        for provider, variable in _PROVIDER_ENV_VARS.items()
        if env.get(variable)
    }

    data_dir = Path(env.get("LAREDACCION_DATA_DIR", "data"))
    frontend_env = env.get("LAREDACCION_FRONTEND_DIR")
    frontend_candidate = (
        Path(frontend_env) if frontend_env else config_dir.parent / "frontend"
    )
    frontend_dir = frontend_candidate if frontend_candidate.is_dir() else None
    port = _parse_port(env.get("LAREDACCION_PORT", str(_DEFAULT_PORT)))
    public_url = env.get("LAREDACCION_PUBLIC_URL") or _DEFAULT_PUBLIC_URL
    admin_username = env.get("LAREDACCION_ADMIN_USERNAME") or None
    admin_email = env.get("LAREDACCION_ADMIN_EMAIL") or None
    smtp = _build_smtp(env)
    collection_disabled = env.get("LAREDACCION_COLLECTION_DISABLED") == "1"
    x_mode = (env.get("LAREDACCION_X_MODE") or "api").strip().lower()
    if x_mode not in ("api", "twikit"):
        raise ConfigError(
            "LAREDACCION_X_MODE tiene que ser 'api' o 'twikit'"
        )

    return Config(
        sources=sources,
        settings=settings,
        ai=ai,
        data_dir=data_dir,
        frontend_dir=frontend_dir,
        ai_disabled=ai_disabled,
        port=port,
        provider_env_keys=provider_env_keys,
        public_url=public_url,
        admin_username=admin_username,
        collection_disabled=collection_disabled,
        admin_email=admin_email,
        smtp=smtp,
        x_mode=x_mode,
        x_username=env.get("LAREDACCION_X_USERNAME") or None,
        x_email=env.get("LAREDACCION_X_EMAIL") or None,
        x_password=env.get("LAREDACCION_X_PASSWORD") or None,
        x_totp_secret=env.get("LAREDACCION_X_TOTP_SECRET") or None,
        x_proxy=env.get("LAREDACCION_X_PROXY") or "",
    )


def _build_smtp(env: Mapping[str, str]) -> SmtpSettings | None:
    """Configuración SMTP opcional; sin host, el correo queda desactivado."""
    host = env.get("LAREDACCION_SMTP_HOST")
    if not host:
        return None
    # Compose pasa las variables sin valor como cadena vacía: valen como ausentes.
    raw_port = env.get("LAREDACCION_SMTP_PORT") or str(_DEFAULT_SMTP_PORT)
    try:
        port = int(raw_port)
    except (TypeError, ValueError):
        raise ConfigError(
            f"LAREDACCION_SMTP_PORT={raw_port!r} no es un número"
        ) from None
    tls = (env.get("LAREDACCION_SMTP_TLS") or "starttls").lower()
    if tls not in ("starttls", "ssl", "none"):
        raise ConfigError(
            "LAREDACCION_SMTP_TLS debe ser starttls, ssl o none"
        )
    user = env.get("LAREDACCION_SMTP_USER") or None
    sender = env.get("LAREDACCION_SMTP_FROM") or user or host
    return SmtpSettings(
        host=host,
        port=port,
        user=user,
        password=env.get("LAREDACCION_SMTP_PASSWORD") or None,
        sender=sender,
        tls=tls,
    )


def range_limits(key: str) -> tuple[int, int]:
    """Mínimo y máximo admitidos para un ajuste entero con rango."""
    return _RANGE_LIMITS[key]


def override_role(key: str) -> str:
    """Indica si una clave de ajustes es «user» o «admin»."""
    if key in USER_OVERRIDE_KEYS:
        return "user"
    if key in ADMIN_OVERRIDE_KEYS:
        return "admin"
    raise ConfigError(f"Ajuste desconocido: {key}")


def apply_overrides(settings: Settings, overrides: dict) -> Settings:
    """Devuelve una copia de `settings` con los ajustes indicados aplicados."""
    for key in overrides:
        if key in _USER_DATA_KEYS:
            continue
        if key not in _OVERRIDE_KEYS:
            raise ConfigError(f"Ajuste desconocido: {key}")

    changes: dict[str, Any] = {}
    for key in _OVERRIDE_KEYS:
        if key in overrides and key != "weights":
            changes[key] = overrides[key]
    if "weights" in overrides:
        changes["weights"] = _merge_weights(settings.weights, overrides["weights"])

    updated = replace(settings, **changes)
    _validate_settings(updated)
    return updated


def settings_to_dict(settings: Settings) -> dict:
    """Serializa a JSON los ajustes que la web puede cambiar."""
    return {
        "cadence_min": settings.cadence_min,
        "profile_text": settings.profile_text,
        "weights": asdict(settings.weights),
        "retention_days": settings.retention_days,
        "digest_hour": settings.digest_hour,
        "feed_window_hours": settings.feed_window_hours,
        "opinion_window_hours": settings.opinion_window_hours,
        "opinion_per_source_max": settings.opinion_per_source_max,
        "author_fetch_max": settings.author_fetch_max,
        "generic_image_min_articles": settings.generic_image_min_articles,
        "alerts_email": settings.alerts_email,
        "x_post_digest": settings.x_post_digest,
        "x_post_weekly": settings.x_post_weekly,
        "headline_min_sources": settings.headline_min_sources,
        "headline_min_interval_min": settings.headline_min_interval_min,
        "headline_regen_growth": settings.headline_regen_growth,
        "headline_max_per_cycle": settings.headline_max_per_cycle,
        "headline_batch_size": settings.headline_batch_size,
        "headline_max_words": settings.headline_max_words,
        "public_api_rate_per_hour": settings.public_api_rate_per_hour,
    }


def _read_yaml(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML no válido en {path}: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: la raíz debe ser un mapa YAML")
    return data


def _load_sources(path: Path) -> tuple[SourceDef, ...]:
    if not path.is_file():
        raise ConfigError(f"Falta config/sources.yaml en {path}")
    data = _read_yaml(path)
    entries = data.get("sources")
    if not isinstance(entries, list):
        raise ConfigError(f"{path}: falta la lista 'sources'")

    sources: list[SourceDef] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, Mapping):
            raise ConfigError(f"Fuente {index}: falta 'id'")
        for required in ("id", "name", "category", "home_url"):
            if required not in entry or entry[required] is None:
                raise ConfigError(f"Fuente {index}: falta '{required}'")

        source_id = str(entry["id"])
        if source_id in seen:
            raise ConfigError(f"Id de fuente repetido: {source_id}")
        seen.add(source_id)
        if not _SOURCE_ID_RE.fullmatch(source_id):
            raise ConfigError(f"Id de fuente no válido: {source_id}")

        category = entry["category"]
        if category not in CATEGORIES:
            raise ConfigError(
                f"Fuente '{source_id}': category '{category}' no válida; "
                "usa general o deportes"
            )

        rss_urls = tuple(entry.get("rss_urls") or ())
        wp_json_urls = tuple(entry.get("wp_json_urls") or ())
        scrape_home = bool(entry.get("scrape_home", False))
        if not rss_urls and not wp_json_urls and not scrape_home:
            raise ConfigError(
                f"Fuente '{source_id}' sin vía de lectura: "
                "añade rss_urls, wp_json_urls o scrape_home: true"
            )

        sources.append(
            SourceDef(
                id=source_id,
                name=str(entry["name"]),
                category=category,
                home_url=str(entry["home_url"]),
                rss_urls=rss_urls,
                scrape_home=scrape_home,
                selector=entry.get("selector"),
                wp_json_urls=wp_json_urls,
            )
        )
    return tuple(sources)


def _load_yaml_settings(path: Path) -> tuple[dict, dict]:
    if not path.is_file():
        return {}, {}
    data = _read_yaml(path)
    return data.get("settings") or {}, data.get("ai") or {}


def _build_settings(data: Mapping[str, Any]) -> Settings:
    base = Settings()
    simple_keys = (
        "cadence_min",
        "profile_text",
        "retention_days",
        "digest_hour",
        "feed_window_hours",
        "opinion_window_hours",
        "opinion_per_source_max",
        "author_fetch_max",
        "generic_image_min_articles",
        "alerts_email",
        "min_title_len",
        "snapshot_grace_min",
        "snapshot_limit",
        "read_cache_ttl_s",
        "read_cache_max_mb",
        "headline_min_sources",
        "headline_min_interval_min",
        "headline_regen_growth",
        "headline_max_per_cycle",
        "headline_batch_size",
        "headline_max_words",
        "public_api_rate_per_hour",
        "weekly_digest_weekday",
        "weekly_digest_hour",
        "weekly_digest_size",
        "x_daily_limit",
    )
    changes: dict[str, Any] = {
        key: data[key] for key in simple_keys if key in data
    }
    if "snapshot_hours" in data:
        raw_hours = data["snapshot_hours"]
        if not isinstance(raw_hours, (list, tuple)):
            raise ConfigError("snapshot_hours debe ser una lista de horas")
        changes["snapshot_hours"] = tuple(raw_hours)
    if "weights" in data:
        changes["weights"] = _merge_weights(base.weights, data["weights"])
    if "half_lives_h" in data:
        changes["half_lives_h"] = dict(data["half_lives_h"])
    for key in (
        "cluster", "interest", "redaccion", "views", "fetch", "proxy",
        "monitor",
    ):
        if key in data:
            changes[key] = _merge_dataclass(getattr(base, key), data[key], key)

    settings = replace(base, **changes)
    _validate_settings(settings)
    return settings


def _build_ai(data: Mapping[str, Any]) -> AISettings:
    base = AISettings()
    values: dict[str, Any] = {
        item.name: getattr(base, item.name) for item in fields(base)
    }
    for key, value in data.items():
        if key not in values:
            raise ConfigError(f"Ajuste desconocido: ai.{key}")
        if key == "prices":
            values[key] = _merge_prices(base.prices, value)
        elif key == "deepseek_peak":
            values[key] = _merge_peak(base.deepseek_peak, value)
        else:
            values[key] = value
    ai = AISettings(**values)
    _validate_dataclass_types(ai, "ai")
    _validate_ai(ai)
    return ai


def _merge_prices(current: dict, partial: Any) -> dict:
    if not isinstance(partial, Mapping):
        raise ConfigError("ai.prices debe ser un mapa")
    merged = {provider: dict(models) for provider, models in current.items()}
    for provider, entries in partial.items():
        if not isinstance(entries, Mapping):
            raise ConfigError(f"ai.prices.{provider} debe ser un mapa")
        merged.setdefault(provider, {})
        for model, price in entries.items():
            if not isinstance(price, Mapping):
                raise ConfigError(
                    f"ai.prices.{provider}.{model} debe ser un mapa"
                )
            merged[provider][model] = dict(price)
    return merged


def _merge_peak(current: dict, partial: Any) -> dict:
    if not isinstance(partial, Mapping):
        raise ConfigError("ai.deepseek_peak debe ser un mapa")
    merged = dict(current)
    for key, value in partial.items():
        if key not in merged:
            raise ConfigError(f"Ajuste desconocido: ai.deepseek_peak.{key}")
        merged[key] = value
    return merged


def _validate_ai(ai: AISettings) -> None:
    if ai.default_chat_provider not in _PROVIDER_ENV_VARS:
        raise ConfigError(
            f"ai.default_chat_provider={ai.default_chat_provider!r} no es un proveedor conocido"
        )
    if ai.default_embed_provider not in ("opencode_go", "openrouter"):
        raise ConfigError(
            f"ai.default_embed_provider={ai.default_embed_provider!r} no es válido"
        )
    peak = ai.deepseek_peak
    factor = peak.get("factor")
    if isinstance(factor, bool) or not isinstance(factor, (int, float)):
        raise ConfigError("ai.deepseek_peak.factor debe ser un número")
    if not isinstance(peak.get("weekdays"), list):
        raise ConfigError("ai.deepseek_peak.weekdays debe ser una lista")
    if not isinstance(peak.get("hours_utc"), list):
        raise ConfigError("ai.deepseek_peak.hours_utc debe ser una lista")


def _merge_weights(weights: RankWeights, partial: Any) -> RankWeights:
    if not isinstance(partial, Mapping):
        raise ConfigError("weights debe ser un mapa")
    merged = asdict(weights)
    for key, value in partial.items():
        if key not in merged:
            raise ConfigError(f"Ajuste desconocido: weights.{key}")
        merged[key] = _as_number(value, f"weights.{key}")
    return RankWeights(**merged)


def _merge_dataclass(
    current: _T, partial: Mapping[str, Any], label: str
) -> _T:
    if not isinstance(partial, Mapping):
        raise ConfigError(f"{label} debe ser un mapa")
    values = {item.name: getattr(current, item.name) for item in fields(current)}
    for key, value in partial.items():
        if key not in values:
            raise ConfigError(f"Ajuste desconocido: {label}.{key}")
        values[key] = value
    return cast(_T, type(current)(**values))


def _as_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{label} debe ser un número")
    return float(value)


def _check_type(value: Any, expected: Any, label: str) -> None:
    if isinstance(expected, str):
        expected = {"int": int, "float": float, "str": str, "dict": dict}.get(expected)
    if expected is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{label} debe ser un número")
    elif expected is int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{label} debe ser un entero")
    elif expected is str:
        if not isinstance(value, str):
            raise ConfigError(f"{label} debe ser texto")
    elif expected is dict:
        if not isinstance(value, dict):
            raise ConfigError(f"{label} debe ser un mapa")


def _validate_dataclass_types(instance: Any, label: str) -> None:
    for item in fields(instance):
        _check_type(getattr(instance, item.name), item.type, f"{label}.{item.name}")


def _validate_settings(settings: Settings) -> None:
    for key, (low, high) in _RANGE_LIMITS.items():
        value = getattr(settings, key)
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or not low <= value <= high
        ):
            raise ConfigError(f"{key}={value} fuera de rango {low}..{high}")

    for key in ("x_post_digest", "x_post_weekly"):
        if not isinstance(getattr(settings, key), bool):
            raise ConfigError(f"{key} debe ser verdadero o falso")
    if not isinstance(settings.profile_text, str):
        raise ConfigError("profile_text debe ser texto")
    if len(settings.profile_text) > 2000:
        raise ConfigError(
            "profile_text no puede pasar de 2000 caracteres"
        )

    growth = settings.headline_regen_growth
    if isinstance(growth, bool) or not isinstance(growth, (int, float)):
        raise ConfigError("headline_regen_growth debe ser un número")
    if growth < 0:
        raise ConfigError("headline_regen_growth no puede ser negativo")

    hours = settings.snapshot_hours
    if not isinstance(hours, tuple):
        raise ConfigError("snapshot_hours debe ser una lista de horas")
    for hour in hours:
        if isinstance(hour, bool) or not isinstance(hour, int) or not 0 <= hour <= 23:
            raise ConfigError(
                f"snapshot_hours={hour} fuera de rango 0..23"
            )
    if len(set(hours)) != len(hours):
        raise ConfigError("snapshot_hours no puede tener horas repetidas")

    weights = asdict(settings.weights)
    for key, value in weights.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"weights.{key} debe ser un número")
    if any(value < 0 for value in weights.values()):
        raise ConfigError("weights: los pesos deben ser >= 0")
    if sum(weights.values()) <= 0:
        raise ConfigError("weights: la suma de los pesos debe ser > 0")

    _validate_dataclass_types(settings.cluster, "cluster")
    _validate_dataclass_types(settings.interest, "interest")
    _validate_dataclass_types(settings.redaccion, "redaccion")
    redaccion = settings.redaccion
    if not isinstance(redaccion.activada, bool) or not isinstance(
        redaccion.verificar, bool
    ):
        raise ConfigError(
            "redaccion.activada y redaccion.verificar deben ser booleanos"
        )
    if not 1 <= redaccion.portada_top <= 100:
        raise ConfigError("redaccion.portada_top debe estar entre 1 y 100")
    if not 1 <= redaccion.max_fuentes <= 20:
        raise ConfigError("redaccion.max_fuentes debe estar entre 1 y 20")
    if not 1 <= redaccion.min_fuentes <= redaccion.max_fuentes:
        raise ConfigError("redaccion.min_fuentes debe estar entre 1 y max_fuentes")
    if redaccion.max_chars_fuente < 1000:
        raise ConfigError("redaccion.max_chars_fuente debe ser >= 1000")
    if redaccion.max_chars_total < redaccion.max_chars_fuente:
        raise ConfigError("redaccion.max_chars_total debe ser >= max_chars_fuente")
    if not 0 <= redaccion.max_por_ciclo <= 100:
        raise ConfigError("redaccion.max_por_ciclo debe estar entre 0 y 100")
    if redaccion.min_intervalo_min < 0:
        raise ConfigError("redaccion.min_intervalo_min no puede ser negativo")
    if redaccion.regen_crecimiento < 0:
        raise ConfigError("redaccion.regen_crecimiento no puede ser negativo")
    if redaccion.max_tokens < 256:
        raise ConfigError("redaccion.max_tokens debe ser >= 256")
    _validate_dataclass_types(settings.views, "views")
    _validate_dataclass_types(settings.fetch, "fetch")
    _validate_dataclass_types(settings.proxy, "proxy")
    _validate_dataclass_types(settings.monitor, "monitor")

    if not isinstance(settings.alerts_email, bool):
        raise ConfigError("alerts_email debe ser true o false")
    if settings.proxy.stick_after < 1:
        raise ConfigError("proxy.stick_after debe ser 1 o más")
    if settings.proxy.stick_hours <= 0:
        raise ConfigError("proxy.stick_hours debe ser mayor que 0")
    if settings.proxy.timeout_s <= 0:
        raise ConfigError("proxy.timeout_s debe ser mayor que 0")

    monitor = settings.monitor
    if monitor.stale_factor <= 0:
        raise ConfigError("monitor.stale_factor debe ser mayor que 0")
    if monitor.fail_streak_error < 1:
        raise ConfigError("monitor.fail_streak_error debe ser 1 o más")
    if not 0 <= monitor.success_warn_pct <= 100:
        raise ConfigError("monitor.success_warn_pct debe estar entre 0 y 100")
    if not 0 <= monitor.low_items_ratio <= 1:
        raise ConfigError("monitor.low_items_ratio debe estar entre 0 y 1")
    if monitor.cycle_stale_min <= 0:
        raise ConfigError("monitor.cycle_stale_min debe ser mayor que 0")
    if monitor.pending_ai_warn < 0:
        raise ConfigError("monitor.pending_ai_warn no puede ser negativo")
    if not 0 <= monitor.budget_warn_pct <= 100:
        raise ConfigError("monitor.budget_warn_pct debe estar entre 0 y 100")
    if not 0 <= monitor.budget_error_pct <= 100:
        raise ConfigError("monitor.budget_error_pct debe estar entre 0 y 100")
    if monitor.budget_warn_pct > monitor.budget_error_pct:
        raise ConfigError(
            "monitor.budget_warn_pct debe ser <= budget_error_pct"
        )
    if monitor.cycles_keep_days < 1:
        raise ConfigError("monitor.cycles_keep_days debe ser 1 o más")
    if monitor.alert_cooldown_hours < 0:
        raise ConfigError(
            "monitor.alert_cooldown_hours no puede ser negativo"
        )

    if settings.fetch.max_bytes <= 0:
        raise ConfigError("fetch.max_bytes debe ser mayor que 0")
    if settings.fetch.total_timeout_s <= 0:
        raise ConfigError("fetch.total_timeout_s debe ser mayor que 0")

    if settings.cluster.doubt_threshold > settings.cluster.same_threshold:
        raise ConfigError("cluster: doubt_threshold debe ser <= same_threshold")
    if settings.views.candidate_threshold > settings.views.accept_threshold:
        raise ConfigError("views: candidate_threshold debe ser <= accept_threshold")


def _parse_port(raw: str) -> int:
    try:
        return int(raw)
    except (TypeError, ValueError):
        raise ConfigError(f"LAREDACCION_PORT={raw!r} no es un número") from None
