"""Aplicación FastAPI que expone `docs/API.md` y sirve el frontend.

Una conexión SQLite por petición; las rutas son sincrónicas y delegan en los
módulos de datos. Los errores se devuelven siempre como `{"error": ...}`.
"""

import json
import logging
import re
import threading
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

import httpx
import soupsieve
from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import (
    account,
    accounts,
    discovery,
    mailer,
    models,
    monitor,
    netguard,
    opinion,
    proxy,
    public_api,
    ranker,
    ranking,
    serialize,
    storage,
    userdata,
    views,
    weekly,
    xbot,
)
from .ai_client import AIClient, AIConfigStore, AIError
from .ai_providers import (
    EMBED_MODELS,
    EMBED_PROVIDERS,
    PROVIDERS,
    PROVIDER_LABELS,
    list_models,
)
from .config import (
    Config,
    ConfigError,
    Settings,
    _SOURCE_ID_RE,
    apply_overrides,
    override_role,
    range_limits,
    settings_to_dict,
)
from .pipeline import CycleReport
from .readcache import ReadCache

_LOGGER = logging.getLogger(__name__)

_BUILTIN_VIEWS: tuple[tuple[str, str, str], ...] = (
    ("general", "Portada", "Todas las portadas, sin filtro personal"),
    ("deportes", "Deportes", "La actualidad deportiva"),
    ("para-mi", "Para mí", "Lo que más te interesa según tu lectura"),
)
_BUILTIN_KEYS = {key for key, _, _ in _BUILTIN_VIEWS}


class _RevalidatedStaticFiles(StaticFiles):
    """Ficheros de la web que el navegador revalida siempre (ETag).

    Sin esta cabecera el navegador reutiliza módulos JS viejos tras un despliegue.
    """

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response
_MAX_EVENTS = 500
# Historias por página que pide el frontend; se usa para precalentar la caché.
_FEED_LIMIT = 40
# Plazo para que el hilo de precalentado termine al cerrar la aplicación.
_PREHEAT_JOIN_TIMEOUT_S = 5.0
_MAX_VIEWS_PER_USER = 20
_MAX_VIEW_NAME = 80
_MAX_VIEW_DESCRIPTION = 500
_VIEW_SINCE_DAYS = 2
_ACCOUNT_CACHE_S = 60
_IP_WINDOW = timedelta(minutes=15)
_IP_MAX_FAILURES = 20
# Mantiene los fallos de un login el tiempo suficiente para alcanzar el tramo
# de 20 (los tramos anteriores obligan a esperar unos 2,5 h en total).
_LOGIN_RETENTION = timedelta(hours=24)
_LOGIN_FAILURES_MAX_KEYS = 10000
_LOGIN_BLOCKS = (
    (20, timedelta(hours=1), "1 hora"),
    (10, timedelta(minutes=15), "15 minutos"),
    (5, timedelta(minutes=1), "1 minuto"),
)
_SESSION_MAX_AGE = accounts.SESSION_DAYS * 24 * 60 * 60
# Cuenta de Google (Gmail o Google Workspace con dominio propio): cualquier dominio.
_MAIL_ADDRESS_RE = accounts.MAIL_ADDRESS_RE
_APP_PASSWORD_RE = re.compile(r"[a-z]{16}")

_SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' https: data:; "
        "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'; object-src 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class PipelineLike(Protocol):
    """Lo que la API necesita del ciclo de fondo."""

    def settings(self) -> Settings: ...

    def trigger(self) -> None: ...

    @property
    def last_report(self) -> CycleReport | None: ...


class BadRequest(Exception):
    """Petición inválida que la API debe devolver como 400."""


class _SourcePatch(BaseModel):
    enabled: bool | None = None
    cadence_min: int | None = None
    name: str | None = None
    category: str | None = None
    proxy_mode: str | None = None
    ideology: str | None = None


class _SourceCreate(BaseModel):
    id: str
    name: str
    category: str
    home_url: str
    rss_urls: list[str] = []
    wp_json_urls: list[str] = []
    scrape_home: bool = False
    selector: str | None = None
    proxy_mode: str = "auto"


class _ProxyUpdate(BaseModel):
    url: str
    username: str | None = None
    password: str | None = None
    enabled: bool = False


class _ProxyTest(BaseModel):
    url: str | None = None


class _DiscoverRequest(BaseModel):
    url: str


class _ViewCreate(BaseModel):
    name: str
    description: str = ""


class _LoginRequest(BaseModel):
    login: str
    password: str


class _PasswordChange(BaseModel):
    current: str
    new: str


class _InviteCheck(BaseModel):
    token: str


class _InviteAccept(BaseModel):
    token: str
    password: str


class _UserCreate(BaseModel):
    username: str
    email: str


class _MailUpdate(BaseModel):
    address: str
    app_password: str = ""


class _ApiRequest(BaseModel):
    name: str
    email: str
    purpose: str


class _XUpdate(BaseModel):
    api_key: str | None = None
    api_secret: str | None = None
    access_token: str | None = None
    access_secret: str | None = None
    daily_limit: int | None = None


class _AIKeyUpdate(BaseModel):
    api_key: str


class _AIConfigUpdate(BaseModel):
    chat_provider: str
    chat_model: str
    embed_provider: str
    monthly_budget_usd: float | None = None


class _ExcludedSources(BaseModel):
    excluded: list[str]
    order: dict[str, list[str]] | None = None


# Solo se guardan en la caché las páginas que pide el frontend (tamaño 40 y
# las primeras páginas): así un visitante no puede llenarla con
# combinaciones raras de limit/offset y echar la portada precalentada.
_PUBLIC_PAGE = 40
_PUBLIC_MAX_PAGES = 10


def _cacheable_page(limit: int, offset: int) -> bool:
    return (
        limit == _PUBLIC_PAGE
        and offset % limit == 0
        and offset < limit * _PUBLIC_MAX_PAGES
    )


def _json_bytes(payload) -> bytes:
    """Serializa igual que la respuesta JSON que servía FastAPI."""
    return json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")


def _json_response(payload) -> Response:
    return Response(content=_json_bytes(payload), media_type="application/json")


def _preheat_store(cache, key, scope, snapshot, build) -> None:
    """Calcula y guarda una entrada; un fallo solo se registra."""
    try:
        value = build()
    except Exception:
        _LOGGER.exception(
            "No se pudo precalentar la caché de lectura: %r", key
        )
        return
    cache.put(key, _json_bytes(value), scope=scope, snapshot=snapshot)


def _preheat_scope(
    cache,
    snapshot,
    conn,
    now,
    scope,
    user,
    settings,
    views,
    build_stories,
    build_opinion,
) -> None:
    """Precalcula las páginas de un ámbito (anónimo o una cuenta)."""
    for view in views:
        _preheat_store(
            cache,
            ("stories", view, _FEED_LIMIT, 0),
            scope,
            snapshot,
            lambda view=view: build_stories(
                conn, user, settings, view, _FEED_LIMIT, 0, now
            ),
        )
    _preheat_store(
        cache,
        ("opinion", _FEED_LIMIT),
        scope,
        snapshot,
        lambda: build_opinion(conn, user, settings, _FEED_LIMIT, now),
    )


@asynccontextmanager
async def _lifespan(app):
    """Lanza el precalentado al arrancar y cierra la caché al parar."""
    for callback in app.state.startup_callbacks:
        callback()
    try:
        yield
    finally:
        for callback in app.state.shutdown_callbacks:
            callback()


def create_app(
    config: Config,
    db_path: Path,
    pipeline: PipelineLike,
    ai: AIClient | None,
    http: httpx.Client | None = None,
    ai_store: AIConfigStore | None = None,
    discover_http: netguard.SafeClient | None = None,
    read_cache: ReadCache | None = None,
    proxy_transport: httpx.BaseTransport | None = None,
) -> FastAPI:
    """Construye la aplicación con una conexión SQLite por petición."""
    cache = read_cache or ReadCache(
        max_bytes=config.settings.read_cache_max_mb * 1024 * 1024
    )
    app = FastAPI(
        title="La Redacción",
        version="1",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=_lifespan,
    )
    app.state.startup_callbacks = []
    app.state.shutdown_callbacks = []
    started_at = _now()
    ai_config_store = ai_store or AIConfigStore(
        db_path, config.ai, config.provider_env_keys
    )
    account_cache: dict[str, tuple[datetime, models.ProviderMeters]] = {}
    login_failures: dict[str, list[datetime]] = {}
    ip_failures: dict[str, list[datetime]] = {}
    api_request_ips: dict[str, list[datetime]] = {}
    api_client_hits: dict[int, list[datetime]] = {}

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        problem = _csrf_problem(request)
        response = problem if problem is not None else await call_next(request)
        if _is_public_path(request.url.path):
            response.headers["Cache-Control"] = "no-store"
        for name, value in _SECURITY_HEADERS.items():
            if name not in response.headers:
                response.headers[name] = value
        if _is_https(request):
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        return response

    def connection() -> Iterator:
        conn = storage.connect(db_path)
        try:
            yield conn
        finally:
            conn.close()

    def current_user(request: Request, conn=Depends(connection)):
        token = request.cookies.get(accounts.SESSION_COOKIE)
        if not token:
            return None
        return accounts.resolve_session(conn, token, _now())

    def require_user(user=Depends(current_user)):
        if user is None:
            raise HTTPException(
                status_code=401,
                detail="Tienes que entrar con tu cuenta",
            )
        return user

    def require_admin(user=Depends(require_user)):
        if not user.is_admin:
            raise HTTPException(
                status_code=403,
                detail="Solo el administrador puede hacer esto",
            )
        return user

    def effective_settings(conn, user) -> Settings:
        overrides = (
            userdata.get_user_overrides(conn, user.id) if user else {}
        )
        return apply_overrides(pipeline.settings(), overrides)

    def cached_generic_images(settings: Settings) -> set[str]:
        def compute() -> set[str]:
            conn = storage.connect(db_path)
            try:
                return serialize.generic_images(conn, settings)
            finally:
                conn.close()

        return cache.get_or_create(
            ("generic_images",),
            float(settings.read_cache_ttl_s),
            compute,
        )

    def _user_for_scope(conn, scope):
        if scope is None:
            return None
        return accounts.get_account(conn, scope, _now())

    def _stories_payload(
        conn, user, settings: Settings, view: str, limit: int, offset: int,
        now: datetime,
    ) -> dict:
        generic = cached_generic_images(settings)
        ranked = ranker.build_feed(
            conn,
            settings,
            view,
            now,
            limit,
            offset,
            user.id if user is not None else None,
            excluded=_excluded_ids(conn, user),
            source_orders=_source_orders(conn, user),
        )
        titles = storage.title_versions(
            conn,
            [
                article.id
                for item in ranked
                for article in item.bundle.articles
            ],
        )
        ideologies = _source_ideologies(conn)
        redactions = storage.story_redactions(
            conn, [item.bundle.id for item in ranked]
        )
        return {
            "items": [
                serialize.story(
                    item, generic, settings, titles, ideologies, redactions
                )
                for item in ranked
            ],
            "view": _view_for_key(conn, view, user),
        }

    def _opinion_payload(
        conn, user, settings: Settings, limit: int, now: datetime
    ) -> dict:
        names = {
            source.id: source.name
            for source in storage.list_sources(conn, include_removed=True)
        }
        ideologies = _source_ideologies(conn)
        generic = cached_generic_images(settings)
        items = opinion.build_opinion(
            conn, settings, now, limit, _excluded_ids(conn, user)
        )
        titles = storage.title_versions(
            conn, [item.article.id for item in items]
        )
        return {
            "items": [
                {
                    **serialize.article(
                        item.article,
                        names.get(item.article.source_id),
                        item.position,
                        generic,
                        versions=titles.get(item.article.id),
                        ideology=ideologies.get(item.article.source_id),
                    ),
                    "score": item.score,
                }
                for item in items
            ]
        }

    def _compute_stories(
        scope, view: str, limit: int, offset: int
    ) -> bytes:
        conn = storage.connect(db_path)
        try:
            user = _user_for_scope(conn, scope)
            settings = effective_settings(conn, user)
            payload = _stories_payload(
                conn, user, settings, view, limit, offset, _now()
            )
            return _json_bytes(payload)
        finally:
            conn.close()

    def _compute_opinion(scope, limit: int) -> bytes:
        conn = storage.connect(db_path)
        try:
            user = _user_for_scope(conn, scope)
            settings = pipeline.settings()
            payload = _opinion_payload(
                conn, user, settings, limit, _now()
            )
            return _json_bytes(payload)
        finally:
            conn.close()

    def ensure_provider(provider: str) -> str:
        if provider not in PROVIDERS:
            raise HTTPException(
                status_code=404,
                detail=f"Proveedor de IA desconocido: {provider}",
            )
        return provider

    def provider_client():
        client = http
        close = client is None
        if client is None:
            client = httpx.Client()
        return client, close

    def discovery_client() -> tuple[netguard.SafeClient, bool]:
        """Cliente protegido para leer direcciones que vienen del administrador."""
        if discover_http is not None:
            return discover_http, False
        fetch = config.settings.fetch
        client = netguard.create_client(
            max_bytes=fetch.max_bytes,
            total_timeout_s=fetch.total_timeout_s,
        )
        return client, True

    def proxy_config(conn):
        """Proxy guardado, o None; un secreto ilegible se propaga con su motivo."""
        return proxy.get_config(conn)

    def proxy_client(config_now):
        if config_now is None:
            return None
        settings = pipeline.settings()
        return proxy.build_client(
            config_now,
            settings.proxy,
            config.settings.fetch.max_bytes,
            proxy_transport,
        )

    def proxy_payload(conn, now: datetime) -> dict:
        secret_error = None
        stored = None
        try:
            saved = proxy_config(conn)
        except storage.SecretBoxError as exc:
            # La contraseña no se puede descifrar, pero el proxy existe: se
            # devuelve lo guardado (sin la contraseña) y el motivo del fallo.
            saved = None
            secret_error = str(exc)
            stored = conn.execute(
                "SELECT url, username, password, enabled "
                "FROM proxy_config WHERE id = 1"
            ).fetchone()
        health = proxy.health(conn, now)
        password = saved.password if saved is not None else None
        if saved is not None:
            url, username = saved.url, saved.username
            enabled = saved.enabled
            has_password = bool(password)
            hint = password[-2:] if password else None
        elif stored is not None:
            url, username = stored["url"], stored["username"]
            enabled = bool(stored["enabled"])
            has_password = bool(stored["password"])
            hint = None
        else:
            url = username = hint = None
            enabled = has_password = False
        payload = {
            "url": url,
            "username": username,
            "has_password": has_password,
            "password_hint": hint,
            "enabled": enabled,
            "health": {
                "last_ok_at": _iso(health.last_ok_at),
                "last_error_at": _iso(health.last_error_at),
                "last_error": health.last_error,
                "last_latency_ms": health.last_latency_ms,
                "uses_24h": health.uses_24h,
            },
        }
        if secret_error is not None:
            payload["error"] = secret_error
        return payload

    def provider_models(provider: str, api_key: str) -> list:
        client, close = provider_client()
        try:
            return list_models(
                provider,
                api_key,
                client,
                config.ai.prices,
                user_agent=config.ai.user_agent,
            )
        finally:
            if close:
                client.close()

    def provider_payload(provider: str) -> dict:
        source, key = ai_config_store.key_info(provider)
        return {
            "id": provider,
            "label": PROVIDER_LABELS[provider],
            "chat": True,
            "embeddings": provider in EMBED_PROVIDERS,
            "key": {
                "configured": key is not None,
                "source": source,
                "hint": key[-4:] if key and len(key) > 8 else None,
            },
        }

    def ai_config_payload() -> dict:
        config_now = ai_config_store.effective()
        ready = ai is not None and ai.ready
        problem = ai.problem if ai is not None else None
        return {
            "chat": {
                "provider": config_now.chat_provider,
                "model": config_now.chat_model,
            },
            "embed": {
                "provider": config_now.embed_provider,
                "model": EMBED_MODELS[config_now.embed_provider],
            },
            "monthly_budget_usd": config_now.monthly_budget_usd,
            "ready": ready,
            "problem": problem,
            "disabled": config.ai_disabled,
            "providers": [
                provider_payload(provider) for provider in PROVIDERS
            ],
        }

    def meters_payload(
        provider: str, conn, now: datetime, *, show_budget: bool
    ) -> models.ProviderMeters:
        _, key = ai_config_store.key_info(provider)
        budget = ai_config_store.effective().monthly_budget_usd
        spent = userdata.ai_usage_month_spent(conn, provider, now)
        total = userdata.ai_usage_month_spent_total(conn, now)
        if key is None:
            return models.ProviderMeters(
                provider=provider,
                label=PROVIDER_LABELS[provider],
                checked_at=now,
                windows=(),
                figures=(),
                error=f"Falta la clave de {PROVIDER_LABELS[provider]}",
            )
        client, close = provider_client()
        try:
            return account.fetch_meters(
                provider,
                key,
                client,
                now,
                spent,
                budget,
                month_total_usd=total,
                show_budget=show_budget,
                user_agent=config.ai.user_agent,
            )
        finally:
            if close:
                client.close()

    def _purge_failures() -> None:
        """Quita registros viejos para que claves inventadas no crezcan sin fin."""
        now = _now()
        for failures, window in (
            (login_failures, _LOGIN_RETENTION),
            (ip_failures, _IP_WINDOW),
        ):
            for name, moments in list(failures.items()):
                if not moments or now - moments[-1] >= window:
                    del failures[name]
            _trim_failures(failures, _LOGIN_FAILURES_MAX_KEYS)

    def _recent(
        moments: list[datetime], now: datetime, window: timedelta
    ) -> list[datetime]:
        recent = [moment for moment in moments if now - moment < window]
        return recent

    def session_login_check(login: str, address: str, now: datetime) -> None:
        _purge_failures()
        key = login.strip().casefold()
        recent_login = _recent(
            login_failures.get(key, []), now, _LOGIN_RETENTION
        )
        if recent_login:
            login_failures[key] = recent_login
        else:
            login_failures.pop(key, None)
        for threshold, duration, label in _LOGIN_BLOCKS:
            if len(recent_login) >= threshold:
                if now < recent_login[-1] + duration:
                    raise HTTPException(
                        status_code=429,
                        detail=f"Demasiados intentos; espera {label}",
                    )
                break

        recent_ip = _recent(ip_failures.get(address, []), now, _IP_WINDOW)
        if recent_ip:
            ip_failures[address] = recent_ip
        else:
            ip_failures.pop(address, None)
        if len(recent_ip) >= _IP_MAX_FAILURES:
            raise HTTPException(
                status_code=429,
                detail="Demasiados intentos; espera 15 minutos",
            )

    def _check_api_request_ip(request: Request) -> None:
        """Tres solicitudes nuevas por IP y hora."""
        address = request.client.host if request.client else ""
        now = _now()
        _forget_stale(api_request_ips, now)
        recent = [
            moment
            for moment in api_request_ips.get(address, [])
            if now - moment < public_api.RATE_WINDOW
        ]
        limit = public_api.REQUEST_RATE_LIMIT_PER_HOUR
        if len(recent) >= limit:
            api_request_ips[address] = recent
            raise HTTPException(
                status_code=429,
                detail=f"Has pasado el límite de {limit} solicitudes por hora",
            )
        recent.append(now)
        api_request_ips[address] = recent

    def _authenticate_api_key(request: Request, conn, key: str | None = None):
        """Cliente aprobado a partir de la cabecera o del parámetro `key`."""
        supplied = key or request.headers.get("X-API-Key")
        if not supplied:
            raise HTTPException(
                status_code=401, detail="Falta la clave de la API"
            )
        client = public_api.authenticate(conn, supplied, _now())
        if client is None:
            raise HTTPException(
                status_code=401, detail="La clave de la API no es válida"
            )
        return client

    def _forget_stale(hits: dict, now: datetime) -> None:
        """Olvida las entradas sin uso en la última hora: el diccionario no crece sin fin."""
        for key in [
            key
            for key, moments in hits.items()
            if not moments or now - moments[-1] >= public_api.RATE_WINDOW
        ]:
            del hits[key]

    def _check_api_client_rate(client) -> None:
        """Límite por clave y hora, configurable desde Administración."""
        now = _now()
        _forget_stale(api_client_hits, now)
        settings = pipeline.settings()
        limit = settings.public_api_rate_per_hour
        recent = [
            moment
            for moment in api_client_hits.get(client.id, [])
            if now - moment < public_api.RATE_WINDOW
        ]
        if len(recent) >= limit:
            api_client_hits[client.id] = recent
            raise HTTPException(
                status_code=429,
                detail=f"Has pasado el límite de {limit} peticiones por hora",
            )
        recent.append(now)
        api_client_hits[client.id] = recent

    def _notify_api_request(conn, client) -> None:
        """Avisa a los administradores; un fallo de correo no tumba la solicitud."""
        recipients = [
            account.email
            for account in accounts.list_accounts(conn, _now())
            if account.is_admin and account.email
        ]
        smtp, _ = mailer.effective_smtp(conn, config.smtp)
        if smtp is None:
            return
        reason = mailer.send_alert(
            smtp,
            recipients,
            "Nueva solicitud de acceso a la API",
            "Han pedido acceso a la API pública de La Redacción.\n\n"
            f"Nombre: {client.name}\n"
            f"Correo: {client.email}\n"
            f"Para qué: {client.purpose}\n",
        )
        if reason is not None:
            _LOGGER.warning(
                "No se pudo avisar de la solicitud de API %s: %s",
                client.id,
                reason,
            )

    def _send_api_key(conn, client, key: str) -> bool:
        """Manda la clave al solicitante; devuelve si salió el correo."""
        smtp, _ = mailer.effective_smtp(conn, config.smtp)
        if smtp is None:
            return False
        reason = mailer.send_alert(
            smtp,
            [client.email],
            "Tu clave de acceso a la API de La Redacción",
            "Tu solicitud de acceso a la API pública de La Redacción ha sido "
            "aprobada.\n\n"
            f"Clave: {key}\n\n"
            "Mándala en la cabecera X-API-Key o como parámetro ?key=.\n"
            "Guárdala: no se puede volver a consultar.\n",
        )
        if reason is not None:
            _LOGGER.warning(
                "No se pudo enviar la clave de la API %s: %s",
                client.id,
                reason,
            )
            return False
        return True

    def _start_session(
        conn, request: Request, response: Response, user_id: int
    ) -> None:
        token = accounts.create_session(conn, user_id, _now())
        response.set_cookie(
            accounts.SESSION_COOKIE,
            token,
            max_age=_SESSION_MAX_AGE,
            httponly=True,
            samesite="lax",
            path="/",
            secure=(
                _is_https(request)
                or config.public_url.startswith("https://")
            ),
        )

    @app.exception_handler(RequestValidationError)
    def _validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=400, content={"error": _validation_message(exc)}
        )

    @app.exception_handler(ranker.UnknownView)
    def _unknown_view(
        request: Request, exc: ranker.UnknownView
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"error": _text(exc)})

    @app.exception_handler(KeyError)
    def _not_found(request: Request, exc: KeyError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"error": _text(exc)})

    @app.exception_handler(BadRequest)
    @app.exception_handler(ConfigError)
    def _bad_request(
        request: Request, exc: Exception
    ) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error": _text(exc)})

    @app.exception_handler(StarletteHTTPException)
    def _http_error(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code, content={"error": str(exc.detail)}
        )

    @app.exception_handler(Exception)
    def _internal_error(request: Request, exc: Exception) -> JSONResponse:
        _LOGGER.exception(
            "Error no controlado en %s %s", request.method, request.url.path
        )
        return JSONResponse(
            status_code=500, content={"error": "Error interno del servidor"}
        )

    @app.exception_handler(AIError)
    def _ai_unavailable(request: Request, exc: AIError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"error": _text(exc)})

    @app.get("/api/v1/session")
    def session(user=Depends(current_user)) -> dict:
        report = pipeline.last_report
        return {
            "user": _user(user),
            "ai_enabled": ai is not None and ai.ready,
            "last_update": (
                _iso(report.finished) if report is not None else None
            ),
        }

    @app.post("/api/v1/auth/invite/check")
    def invite_info(
        body: _InviteCheck, conn=Depends(connection)
    ) -> dict:
        user = accounts.invite_user(conn, body.token, _now())
        if user is None:
            raise KeyError("La invitación no existe o ha caducado")
        return {"username": user.username, "email": user.email}

    @app.post("/api/v1/auth/invite")
    def accept_invite(
        body: _InviteAccept,
        request: Request,
        response: Response,
        conn=Depends(connection),
    ) -> dict:
        try:
            user = accounts.use_invite(
                conn, body.token, body.password, _now()
            )
        except KeyError:
            raise KeyError(
                "La invitación no existe o ha caducado"
            ) from None
        except ValueError as exc:
            raise BadRequest(str(exc)) from None
        _start_session(conn, request, response, user.id)
        return {"user": _user(user)}

    @app.post("/api/v1/auth/login")
    def login(
        body: _LoginRequest,
        request: Request,
        response: Response,
        conn=Depends(connection),
    ) -> dict:
        now = _now()
        address = request.client.host if request.client else ""
        session_login_check(body.login, address, now)
        user = accounts.authenticate(conn, body.login, body.password)
        key = body.login.strip().casefold()
        if user is None:
            _remember_failure(
                login_failures, key, now, _LOGIN_FAILURES_MAX_KEYS
            )
            _remember_failure(
                ip_failures, address, now, _LOGIN_FAILURES_MAX_KEYS
            )
            raise HTTPException(
                status_code=401,
                detail="Usuario o contraseña incorrectos",
            )
        login_failures.pop(key, None)
        _start_session(conn, request, response, user.id)
        return {"user": _user(user)}

    @app.post("/api/v1/auth/logout", status_code=204)
    def logout(request: Request, conn=Depends(connection)) -> Response:
        token = request.cookies.get(accounts.SESSION_COOKIE)
        if token:
            accounts.delete_session(conn, token)
        response = Response(status_code=204)
        response.delete_cookie(accounts.SESSION_COOKIE, path="/")
        return response

    @app.post("/api/v1/auth/password", status_code=204)
    def change_password(
        body: _PasswordChange,
        request: Request,
        user=Depends(require_user),
        conn=Depends(connection),
    ) -> Response:
        stored = accounts.password_hash(conn, user.id)
        if not accounts.verify_password(body.current, stored):
            raise BadRequest("La contraseña actual no es correcta")
        if len(body.new) < accounts.MIN_PASSWORD_LENGTH:
            raise BadRequest(
                "La contraseña nueva necesita al menos 10 caracteres"
            )
        accounts.set_password(conn, user.id, body.new)
        accounts.close_other_sessions(
            conn, user.id, request.cookies.get(accounts.SESSION_COOKIE)
        )
        return Response(status_code=204)

    @app.get("/api/v1/views")
    def list_views(
        user=Depends(current_user), conn=Depends(connection)
    ) -> dict:
        return {"items": _all_views(conn, user)}

    @app.get("/api/v1/stories")
    def list_stories(
        view: str,
        limit: int = Query(40, ge=1, le=100),
        offset: int = Query(0, ge=0),
        user=Depends(current_user),
        conn=Depends(connection),
    ) -> Response:
        if _needs_session(view) and user is None:
            raise HTTPException(
                status_code=401,
                detail="Tienes que entrar con tu cuenta",
            )
        settings = effective_settings(conn, user)
        scope = user.id if user is not None else None
        if _cacheable_page(limit, offset):
            body = cache.get_or_create(
                ("stories", view, limit, offset),
                float(settings.read_cache_ttl_s),
                lambda: _compute_stories(scope, view, limit, offset),
                scope=scope,
            )
            return Response(content=body, media_type="application/json")
        return _json_response(
            _stories_payload(
                conn, user, settings, view, limit, offset, _now()
            )
        )

    @app.get("/api/v1/stories/{story_id}")
    def story_detail(
        story_id: int,
        user=Depends(current_user),
        conn=Depends(connection),
    ) -> dict:
        settings = effective_settings(conn, user)
        ranked = ranker.story_view(
            conn,
            settings,
            story_id,
            _now(),
            user.id if user is not None else None,
            _source_orders(conn, user),
        )
        bundle = ranked.bundle
        titles = storage.title_versions(
            conn, [article.id for article in bundle.articles]
        )
        ideologies = _source_ideologies(conn)
        payload = serialize.story(
            ranked,
            cached_generic_images(settings),
            settings,
            titles,
            ideologies,
            storage.story_redactions(conn, [ranked.bundle.id]),
        )
        category = "deportes" if ranker._is_sports(bundle) else "general"
        payload["coverage"] = serialize.coverage(
            bundle,
            storage.list_sources(conn, include_removed=True),
            category,
        )
        return payload

    @app.get("/api/v1/opinion")
    def list_opinion(
        limit: int = Query(40, ge=1, le=100),
        user=Depends(current_user),
        conn=Depends(connection),
    ) -> Response:
        settings = pipeline.settings()
        scope = user.id if user is not None else None
        if limit == _PUBLIC_PAGE:
            body = cache.get_or_create(
                ("opinion", limit),
                float(settings.read_cache_ttl_s),
                lambda: _compute_opinion(scope, limit),
                scope=scope,
            )
            return Response(content=body, media_type="application/json")
        return _json_response(
            _opinion_payload(conn, user, settings, limit, _now())
        )

    @app.get("/api/v1/search")
    def search(
        q: str = "",
        limit: int = Query(50, ge=1, le=200),
        user=Depends(current_user),
        conn=Depends(connection),
    ) -> dict:
        excluded = _excluded_ids(conn, user)
        articles = [
            article
            for article in storage.search(conn, q, limit)
            if article.source_id not in excluded
        ]
        names = {source.id: source.name
            for source in storage.list_sources(conn, include_removed=True)}
        ideologies = _source_ideologies(conn)
        generic = cached_generic_images(pipeline.settings())
        titles = storage.title_versions(
            conn, [article.id for article in articles]
        )
        return {
            "items": [
                serialize.article(
                    article,
                    names.get(article.source_id),
                    None,
                    generic,
                    versions=titles.get(article.id),
                    source_first_seen=article.first_seen,
                    ideology=ideologies.get(article.source_id),
                )
                for article in articles
            ]
        }

    @app.get("/api/v1/digest/latest")
    def digest_latest(conn=Depends(connection)) -> dict:
        latest = userdata.latest_digest(conn)
        if latest is None:
            raise KeyError("Todavía no hay resumen")
        return _digest(latest)

    @app.get("/api/v1/digests")
    def digest_days(conn=Depends(connection)) -> dict:
        return {
            "items": [
                {"day": item.day.isoformat(), "created_at": _iso(item.created_at)}
                for item in userdata.list_digest_days(conn)
            ]
        }

    @app.get("/api/v1/digests/{day}")
    def digest_day(day: str, conn=Depends(connection)) -> dict:
        parsed = _parse_day(day)
        item = userdata.digest_for_day(conn, parsed)
        if item is None:
            raise KeyError(f"No hay resumen del día {day}")
        return _digest(item)

    @app.get("/api/v1/archive")
    def archive(conn=Depends(connection)) -> dict:
        return {
            "items": [
                {
                    "id": snapshot_id,
                    "slot": _iso(slot),
                    "taken_at": _iso(taken_at),
                }
                for snapshot_id, slot, taken_at in storage.list_snapshots(conn)
            ]
        }

    @app.get("/api/v1/archive/{snapshot_id}")
    def archive_snapshot(snapshot_id: int, conn=Depends(connection)) -> dict:
        slot, taken_at, items = storage.get_snapshot(conn, snapshot_id)
        return {
            "id": snapshot_id,
            "slot": _iso(slot),
            "taken_at": _iso(taken_at),
            "items": items,
        }

    @app.get("/api/v1/ranking")
    def media_ranking(
        period: str = "week",
        offset: int = 0,
    ) -> Response:
        if period not in ("week", "month"):
            raise BadRequest("period debe ser week o month")
        if not 0 <= offset <= 12:
            raise BadRequest("offset debe estar entre 0 y 12")
        settings = pipeline.settings()
        span = ranking.period_range(period, offset, _now())

        def compute() -> bytes:
            conn = storage.connect(db_path)
            try:
                items = ranking.media_ranking(
                    conn, span.start, span.end
                )
            finally:
                conn.close()
            ordered = sorted(
                items,
                key=lambda item: (
                    -item.published,
                    models.sort_key(item.source_name),
                    item.source_id,
                ),
            )
            return _json_bytes(
                {
                    "period": period,
                    "start": span.start_date.isoformat(),
                    "end": span.end_date.isoformat(),
                    "label": span.label,
                    "cadence_min": settings.cadence_min,
                    "items": [
                        {
                            "source_id": item.source_id,
                            "source_name": item.source_name,
                            "ideology": item.ideology,
                            "published": item.published,
                            "title_changes": item.title_changes,
                        }
                        for item in ordered
                    ],
                }
            )

        body = cache.get_or_create(
            ("ranking", period, offset, span.start_date.isoformat()),
            float(settings.read_cache_ttl_s),
            compute,
        )
        return Response(content=body, media_type="application/json")

    def weekly_days_payload() -> bytes:
        conn = storage.connect(db_path)
        try:
            items = storage.weekly_days(conn)
        finally:
            conn.close()
        return _json_bytes(
            {
                "items": [
                    {
                        "day": item["day"].isoformat(),
                        "created_at": _iso(item["created_at"]),
                    }
                    for item in items
                ]
            }
        )

    def weekly_payload(day) -> bytes:
        conn = storage.connect(db_path)
        try:
            if day is None:
                item = storage.latest_weekly_digest(conn)
            else:
                item = storage.weekly_digest_for_day(conn, day)
        finally:
            conn.close()
        if item is None:
            raise KeyError("Todavía no hay resumen semanal")
        return _json_bytes(
            {
                "day": item["day"].isoformat(),
                "created_at": _iso(item["created_at"]),
                "items": item["items"],
            }
        )

    @app.get("/api/v1/weekly")
    def weekly_list() -> Response:
        settings = pipeline.settings()
        body = cache.get_or_create(
            ("weekly", "list"),
            float(settings.read_cache_ttl_s),
            weekly_days_payload,
        )
        return Response(content=body, media_type="application/json")

    @app.get("/api/v1/weekly/latest")
    def weekly_latest() -> Response:
        settings = pipeline.settings()
        body = cache.get_or_create(
            ("weekly", "latest"),
            float(settings.read_cache_ttl_s),
            lambda: weekly_payload(None),
        )
        return Response(content=body, media_type="application/json")

    @app.get("/api/v1/weekly/{day}")
    def weekly_day(day: str) -> Response:
        parsed = _parse_day(day)
        settings = pipeline.settings()
        body = cache.get_or_create(
            ("weekly", parsed.isoformat()),
            float(settings.read_cache_ttl_s),
            lambda: weekly_payload(parsed),
        )
        return Response(content=body, media_type="application/json")

    @app.post("/api/v1/api-requests", status_code=201)
    def request_api_access(
        body: _ApiRequest,
        request: Request,
        conn=Depends(connection),
    ) -> Response:
        name = body.name.strip()
        purpose = body.purpose.strip()
        if not 2 <= len(name) <= 80:
            raise BadRequest("El nombre debe tener entre 2 y 80 caracteres")
        try:
            email = accounts.validate_email(body.email.strip())
        except ValueError as exc:
            raise BadRequest(str(exc)) from None
        if not 10 <= len(purpose) <= 1000:
            raise BadRequest(
                "El propósito debe tener entre 10 y 1000 caracteres"
            )
        _check_api_request_ip(request)
        client = public_api.create_request(
            conn, name, email, purpose, _now()
        )
        _notify_api_request(conn, client)
        return Response(
            content=_json_bytes({"status": "pending"}),
            status_code=201,
            media_type="application/json",
        )

    @app.get("/api/public/v1/stories")
    def public_stories(
        request: Request,
        from_: str | None = Query(None, alias="from"),
        to: str | None = None,
        q: str = "",
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        key: str | None = None,
        conn=Depends(connection),
    ) -> Response:
        client = _authenticate_api_key(request, conn, key)
        _check_api_client_rate(client)
        today = _now().astimezone(models.TZ).date()
        day_from = _parse_day(from_) if from_ else today - timedelta(days=1)
        day_to = _parse_day(to) if to else today
        if day_from > day_to:
            raise BadRequest("from no puede ser posterior a to")
        if (day_to - day_from).days + 1 > 31:
            raise BadRequest("El rango no puede pasar de 31 días")
        items = public_api.public_stories(
            conn,
            pipeline.settings(),
            day_from,
            day_to,
            q,
            limit,
            offset,
        )
        root = config.public_url.rstrip("/")
        for item in items:
            item["url"] = root + item["url"]
        return Response(
            content=_json_bytes({"items": items}),
            media_type="application/json",
        )

    @app.get("/api/public/v1/rss")
    def public_rss(
        request: Request,
        key: str | None = None,
        q: str = "",
        conn=Depends(connection),
    ) -> Response:
        client = _authenticate_api_key(request, conn, key)
        _check_api_client_rate(client)
        today = _now().astimezone(models.TZ).date()
        items = public_api.public_stories(
            conn,
            pipeline.settings(),
            date(1970, 1, 1),
            today,
            q,
            50,
            0,
        )
        return Response(
            content=public_api.rss(items, config.public_url),
            media_type="application/rss+xml; charset=utf-8",
        )

    @app.get("/api/v1/interest")
    def interest(
        user=Depends(require_user), conn=Depends(connection)
    ) -> dict:
        profile = userdata.load_profile(conn, user.id)
        if profile is None:
            return {"weights": [], "updated_at": None}
        entries = sorted(
            profile.weights.items(), key=lambda item: abs(item[1]), reverse=True
        )
        return {
            "weights": [
                {"key": key, "label": _weight_label(key), "value": value}
                for key, value in entries[:30]
            ],
            "updated_at": _iso(profile.updated_at),
        }

    @app.get("/api/v1/ai/usage")
    def ai_usage(
        user=Depends(require_admin), conn=Depends(connection)
    ) -> dict:
        return _usage(userdata.ai_usage_report(conn, _now()))

    @app.get("/api/v1/ai/config")
    def ai_config(user=Depends(require_admin)) -> dict:
        return ai_config_payload()

    @app.put("/api/v1/ai/keys/{provider}")
    def save_ai_key(
        provider: str,
        body: _AIKeyUpdate,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        ensure_provider(provider)
        api_key = body.api_key.strip()
        if not api_key:
            raise BadRequest("Pega la clave")
        try:
            provider_models(provider, api_key)
        except AIError as exc:
            raise BadRequest(str(exc)) from None
        storage.save_ai_key(conn, provider, api_key, _now())
        ai_config_store.refresh()
        account_cache.clear()
        return provider_payload(provider)

    @app.delete("/api/v1/ai/keys/{provider}", status_code=204)
    def delete_ai_key(
        provider: str,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> Response:
        ensure_provider(provider)
        if not storage.delete_ai_key(conn, provider):
            raise HTTPException(
                status_code=404,
                detail=f"No hay una clave guardada de "
                f"{PROVIDER_LABELS[provider]}",
            )
        ai_config_store.refresh()
        account_cache.clear()
        return Response(status_code=204)

    @app.get("/api/v1/ai/providers/{provider}/models")
    def ai_models(
        provider: str, user=Depends(require_admin)
    ) -> dict:
        ensure_provider(provider)
        _, api_key = ai_config_store.key_info(provider)
        if api_key is None:
            raise BadRequest(
                f"Falta la clave de {PROVIDER_LABELS[provider]}"
            )
        try:
            models_list = provider_models(provider, api_key)
        except AIError as exc:
            raise BadRequest(str(exc)) from None
        return {
            "items": [
                {
                    "id": item.id,
                    "name": item.name,
                    "input_usd_m": item.input_usd_m,
                    "output_usd_m": item.output_usd_m,
                    "context": item.context,
                }
                for item in models_list
            ]
        }

    @app.put("/api/v1/ai/config")
    def save_ai_config(
        body: _AIConfigUpdate,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        if body.chat_provider not in PROVIDERS:
            raise BadRequest(
                f"Proveedor de chat desconocido: {body.chat_provider}"
            )
        if body.embed_provider not in EMBED_PROVIDERS:
            raise BadRequest(
                f"Proveedor de embeddings no válido: {body.embed_provider}"
            )
        for provider in (body.chat_provider, body.embed_provider):
            _, api_key = ai_config_store.key_info(provider)
            if api_key is None:
                raise BadRequest(
                    f"Falta la clave de {PROVIDER_LABELS[provider]}"
                )
        _, chat_key = ai_config_store.key_info(body.chat_provider)
        try:
            available = provider_models(body.chat_provider, chat_key or "")
        except AIError as exc:
            raise BadRequest(str(exc)) from None
        if body.chat_model not in {item.id for item in available}:
            raise BadRequest(
                f"El modelo {body.chat_model} no está en la lista de "
                f"{PROVIDER_LABELS[body.chat_provider]}"
            )
        if (
            body.monthly_budget_usd is not None
            and body.monthly_budget_usd <= 0
        ):
            raise BadRequest(
                "El presupuesto mensual debe ser mayor que 0 o null"
            )
        storage.save_ai_config(
            conn,
            body.chat_provider,
            body.chat_model,
            body.embed_provider,
            body.monthly_budget_usd,
            _now(),
        )
        ai_config_store.refresh()
        account_cache.clear()
        return ai_config_payload()

    @app.get("/api/v1/ai/account")
    def ai_account(
        user=Depends(require_admin), conn=Depends(connection)
    ) -> dict:
        now = _now()
        config_now = ai_config_store.effective()
        providers = [config_now.chat_provider]
        if config_now.embed_provider != config_now.chat_provider:
            providers.append(config_now.embed_provider)
        items = []
        for provider in providers:
            cached = account_cache.get(provider)
            if (
                cached is not None
                and (now - cached[0]).total_seconds() < _ACCOUNT_CACHE_S
            ):
                items.append(_meters(cached[1]))
                continue
            meters = meters_payload(
                provider,
                conn,
                now,
                show_budget=provider == config_now.chat_provider,
            )
            account_cache[provider] = (now, meters)
            items.append(_meters(meters))
        return {"providers": items}

    @app.get("/api/v1/status")
    def status(
        user=Depends(require_admin), conn=Depends(connection)
    ) -> dict:
        summary = userdata.ai_usage_summary(conn, _now())
        return {
            "last_cycle": _last_cycle(pipeline.last_report),
            "sources": [
                {
                    "id": item.source_id,
                    "name": item.name,
                    "enabled": item.enabled,
                    "last_attempt": _iso(item.last_attempt),
                    "last_ok": _iso(item.last_ok),
                    "last_error": item.last_error,
                    "last_items": item.last_items,
                }
                for item in storage.source_status(conn)
            ],
            "pending_ai": storage.pending_count(conn),
            "ai_enabled": ai is not None and ai.ready,
            "ai_usage": {
                "today": summary.today,
                "month": summary.month,
                "calls_today": summary.calls_today,
            },
        }

    @app.get("/api/v1/monitor")
    def monitor_report(
        user=Depends(require_admin), conn=Depends(connection)
    ) -> dict:
        settings = pipeline.settings()
        config_now = ai_config_store.effective()
        last = pipeline.last_report
        return monitor.report(
            conn,
            now=_now(),
            settings=settings.monitor,
            cadence_min=settings.cadence_min,
            collection_enabled=not config.collection_disabled,
            ai_ready=ai is not None and ai.ready,
            ai_problem=(
                ai.problem if ai is not None else "La IA está desactivada"
            ),
            ai_provider=PROVIDER_LABELS[config_now.chat_provider],
            ai_model=config_now.chat_model,
            budget_usd=config_now.monthly_budget_usd,
            max_tag_attempts=config.ai.max_attempts,
            cache_stats=cache.stats(),
            last_cycle_at=(last.finished if last is not None else None),
            last_cycle_duration_s=(
                (last.finished - last.started).total_seconds()
                if last is not None
                else None
            ),
            last_cycle_errors=(last.errors if last is not None else ()),
            started_at=started_at,
        )

    async def _raw_body(request: Request) -> bytes:
        return await request.body()

    @app.post("/api/v1/events")
    def add_events(
        raw: bytes = Depends(_raw_body),
        user=Depends(require_user),
        conn=Depends(connection),
    ) -> dict:
        events = _parse_events(raw)
        return {"accepted": userdata.add_events(conn, user.id, events)}

    @app.get("/api/v1/sources/{source_id}/front")
    def source_front(
        source_id: str,
        at: str | None = None,
        conn=Depends(connection),
    ) -> dict:
        moment = _parse_at(at)
        fetched_at, items = storage.source_front(conn, source_id, moment)
        source = next(
            item
            for item in storage.list_sources(conn, include_removed=True)
            if item.id == source_id
        )
        generic = cached_generic_images(pipeline.settings())
        titles = storage.title_versions(
            conn, [article.id for article, _, _ in items]
        )
        return {
            "source": {
                "id": source.id,
                "name": source.name,
                "category": source.category,
                "home_url": source.home_url,
                "ideology": source.ideology,
                "ideology_label": models.IDEOLOGIES.get(
                    source.ideology, models.UNASSIGNED_IDEOLOGY_LABEL
                )
                if source.ideology
                else models.UNASSIGNED_IDEOLOGY_LABEL,
            },
            "fetched_at": _iso(fetched_at),
            "items": [
                {
                    **serialize.article(
                        article,
                        source.name,
                        position,
                        generic,
                        versions=titles.get(article.id),
                        source_first_seen=article.first_seen,
                        ideology=source.ideology,
                    ),
                    "heading_level": heading_level,
                }
                for article, position, heading_level in items
            ],
        }

    @app.post("/api/v1/sources/discover")
    def discover_source(
        body: _DiscoverRequest,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        existing = {
            source.id
            for source in storage.list_sources(conn, include_removed=True)
        }
        client, close = discovery_client()
        needs_proxy = False
        try:
            try:
                result = discovery.discover(client, body.url, existing)
            except discovery.DiscoveryError as exc:
                if not exc.retryable:
                    raise BadRequest(str(exc)) from None
                try:
                    saved = proxy_config(conn)
                except storage.SecretBoxError as exc:
                    raise BadRequest(
                        f"No se pudo leer la contraseña del proxy: {exc}"
                    ) from None
                proxied = (
                    proxy_client(saved)
                    if saved is not None and saved.enabled
                    else None
                )
                if proxied is None:
                    raise BadRequest(str(exc)) from None
                try:
                    result = discovery.discover(
                        proxied, body.url, existing
                    )
                except discovery.DiscoveryError:
                    raise BadRequest(str(exc)) from None
                finally:
                    proxied.close()
                needs_proxy = True
        finally:
            if close:
                client.close()
        return {**_discovery(result), "needs_proxy": needs_proxy}

    @app.get("/api/v1/sources")
    def list_sources(
        user=Depends(current_user), conn=Depends(connection)
    ) -> dict:
        sources = storage.list_sources(conn)
        is_admin = user is not None and user.is_admin
        if not is_admin:
            sources = [source for source in sources if source.enabled]
        excluded = _excluded_ids(conn, user)
        states = proxy.all_source_states(conn) if is_admin else {}
        items = []
        for source in sources:
            state = states.get(source.id)
            item = _source(
                source,
                admin=is_admin,
                proxy_until=state.proxy_until if state is not None else None,
            )
            if user is not None:
                item["in_feed"] = source.id not in excluded
            items.append(item)
        return {"items": items}

    @app.get("/api/v1/me/sources")
    def get_my_sources(
        user=Depends(require_user), conn=Depends(connection)
    ) -> dict:
        excluded = userdata.get_user_overrides(conn, user.id).get(
            "excluded_sources", []
        )
        return {
            "excluded": _sorted_excluded(conn, excluded),
            "order": {
                category: list(source_ids)
                for category, source_ids in _source_orders(
                    conn, user
                ).items()
            },
        }

    @app.put("/api/v1/me/sources")
    def put_my_sources(
        body: _ExcludedSources,
        user=Depends(require_user),
        conn=Depends(connection),
    ) -> dict:
        excluded = set(body.excluded)
        sources = storage.list_sources(conn)
        categories = {source.id: source.category for source in sources}
        unknown = excluded - set(categories)
        if unknown:
            raise BadRequest(f"La fuente '{sorted(unknown)[0]}' no existe")
        # También el administrador: excluir todas las activas deja la portada vacía.
        visible = {source.id for source in sources if source.enabled}
        if excluded and visible <= excluded:
            raise BadRequest("Deja al menos un periódico")
        overrides = userdata.get_user_overrides(conn, user.id)
        orders = _normalize_source_orders(
            overrides.get("source_order", []), categories, frozenset()
        )
        if body.order is not None:
            known_categories = set(categories.values())
            for category, source_ids in body.order.items():
                if category not in known_categories:
                    raise BadRequest(
                        f"La categoría '{category}' no existe"
                    )
                for source_id in source_ids:
                    if source_id not in categories:
                        raise BadRequest(
                            f"La fuente '{source_id}' no existe"
                        )
                    if categories[source_id] != category:
                        raise BadRequest(
                            f"La fuente '{source_id}' no es de la "
                            f"categoría '{category}'"
                        )
                orders[category] = list(source_ids)
        order = {
            category: _clean_category_order(
                orders.get(category, []),
                category,
                categories,
                excluded,
            )
            for category in _order_categories(categories)
        }
        ordered = _sorted_excluded(conn, excluded)
        userdata.set_user_overrides(
            conn, user.id,
            {"excluded_sources": ordered, "source_order": order},
        )
        cache.invalidate_scope(user.id)
        return {"excluded": ordered, "order": order}

    @app.post("/api/v1/sources", status_code=201)
    def create_source(
        body: _SourceCreate,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        if not _SOURCE_ID_RE.fullmatch(body.id):
            raise BadRequest(
                "El id solo admite minúsculas, números y guiones bajos"
            )
        name = body.name.strip()
        if not name:
            raise BadRequest("La fuente necesita un nombre")
        if body.category not in models.CATEGORIES:
            raise BadRequest("La categoría debe ser general o deportes")
        if not _is_http_url(body.home_url):
            raise BadRequest("La portada debe empezar por http:// o https://")
        rss_urls = tuple(url.strip() for url in body.rss_urls if url.strip())
        if not all(_is_http_url(url) for url in rss_urls):
            raise BadRequest("Cada RSS debe empezar por http:// o https://")
        wp_json_urls = tuple(
            url.strip() for url in body.wp_json_urls if url.strip()
        )
        if not all(_is_http_url(url) for url in wp_json_urls):
            raise BadRequest(
                "Cada feed JSON debe empezar por http:// o https://"
            )
        if not rss_urls and not wp_json_urls and not body.scrape_home:
            raise BadRequest(
                "Añade al menos un RSS, un feed JSON o marca que se lea la portada"
            )
        if body.proxy_mode not in proxy.PROXY_MODES:
            raise BadRequest(
                "El modo de proxy debe ser direct, auto o always"
            )

        selector = (body.selector or "").strip() or None
        if selector is not None:
            try:
                soupsieve.compile(selector)
            except soupsieve.SelectorSyntaxError:
                raise BadRequest("El selector de la portada no es válido") from None
        source = models.SourceDef(
            id=body.id,
            name=name,
            category=body.category,
            home_url=body.home_url.strip(),
            rss_urls=rss_urls,
            scrape_home=body.scrape_home,
            selector=selector,
            wp_json_urls=wp_json_urls,
        )
        try:
            created = storage.add_source(conn, source)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=_text(exc)) from None
        if body.proxy_mode != "auto":
            created = storage.update_source(
                conn, created.id, None, None, proxy_mode=body.proxy_mode
            )
        cache.invalidate_all()
        return _source(created)

    @app.delete("/api/v1/sources/{source_id}", status_code=204)
    def delete_source(
        source_id: str,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> Response:
        storage.remove_source(conn, source_id)
        cache.invalidate_all()
        return Response(status_code=204)

    @app.patch("/api/v1/sources/{source_id}")
    def patch_source(
        source_id: str,
        body: _SourcePatch,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        given = body.model_fields_set
        enabled = body.enabled if "enabled" in given else None
        cadence = None
        if "cadence_min" in given:
            raw = body.cadence_min
            if raw is not None and raw != 0 and not 5 <= raw <= 1440:
                raise BadRequest(
                    "cadence_min debe estar entre 5 y 1440, "
                    "o ser null para usar la cadencia global"
                )
            cadence = 0 if raw in (None, 0) else raw
        name = None
        if "name" in given:
            name = (body.name or "").strip()
            if not name:
                raise BadRequest("El nombre no puede estar vacío")
        category = None
        if "category" in given:
            if body.category not in models.CATEGORIES:
                raise BadRequest("La categoría debe ser general o deportes")
            category = body.category
        proxy_mode = None
        if "proxy_mode" in given:
            if body.proxy_mode not in proxy.PROXY_MODES:
                raise BadRequest(
                    "El modo de proxy debe ser direct, auto o always"
                )
            proxy_mode = body.proxy_mode
        ideology = None
        ideology_given = "ideology" in given
        if ideology_given:
            ideology = body.ideology
            if ideology is not None and ideology not in models.IDEOLOGIES:
                raise BadRequest(
                    "La línea ideológica debe ser una de: "
                    + ", ".join(models.IDEOLOGIES)
                )
        extras = {"ideology": ideology} if ideology_given else {}
        updated = storage.update_source(
            conn,
            source_id,
            enabled,
            cadence,
            name=name,
            category=category,
            proxy_mode=proxy_mode,
            **extras,
        )
        cache.invalidate_all()
        return _source(updated)

    @app.get("/api/v1/settings")
    def get_settings(
        user=Depends(require_user), conn=Depends(connection)
    ) -> dict:
        return settings_to_dict(effective_settings(conn, user))

    @app.patch("/api/v1/settings")
    def patch_settings(
        payload: dict = Body(...),
        user=Depends(require_user),
        conn=Depends(connection),
    ) -> dict:
        roles = {override_role(key) for key in payload}
        if "admin" in roles and not user.is_admin:
            raise HTTPException(
                status_code=403,
                detail="Solo el administrador puede hacer esto",
            )
        # Validar antes de guardar: un valor inválido no deja nada a medias.
        apply_overrides(pipeline.settings(), payload)
        admin_part = {
            key: value
            for key, value in payload.items()
            if override_role(key) == "admin"
        }
        user_part = {
            key: value
            for key, value in payload.items()
            if override_role(key) == "user"
        }
        if admin_part:
            userdata.set_overrides(conn, admin_part)
        if user_part:
            userdata.set_user_overrides(conn, user.id, user_part)
        # Invalidar solo después de guardar todo: si no, la petición siguiente
        # podría recalcular con los ajustes viejos.
        if admin_part:
            cache.invalidate_all()
        elif user_part:
            cache.invalidate_scope(user.id)
        return settings_to_dict(effective_settings(conn, user))

    @app.post("/api/v1/views", status_code=201)
    def create_view(
        body: _ViewCreate,
        user=Depends(require_user),
        conn=Depends(connection),
    ) -> dict:
        name = body.name.strip()
        description = body.description.strip()
        if not name:
            raise BadRequest("La vista necesita un nombre")
        if len(name) > _MAX_VIEW_NAME:
            raise BadRequest(
                f"El nombre de la vista no puede pasar de {_MAX_VIEW_NAME} caracteres"
            )
        if len(description) > _MAX_VIEW_DESCRIPTION:
            raise BadRequest(
                "La descripción de la vista no puede pasar de "
                f"{_MAX_VIEW_DESCRIPTION} caracteres"
            )
        existing_views = userdata.list_views(conn, user.id)
        if len(existing_views) >= _MAX_VIEWS_PER_USER:
            raise BadRequest(
                f"Como máximo {_MAX_VIEWS_PER_USER} vistas por cuenta"
            )
        repeated = any(
            view.name.casefold() == name.casefold()
            for view in existing_views
        )
        if repeated:
            raise BadRequest(f"Ya existe una vista llamada '{name}'")
        if ai is None or not ai.ready:
            raise AIError(
                "La IA está desactivada: no se pueden crear vistas"
            )
        settings = effective_settings(conn, user)
        since = _now() - timedelta(days=_VIEW_SINCE_DAYS)
        view = views.create_view(
            conn, ai, user.id, name, description, settings.views, since
        )
        cache.invalidate_scope(user.id)
        return _custom_view(view)

    @app.delete("/api/v1/views/{key}", status_code=204)
    def delete_view(
        key: str,
        user=Depends(require_user),
        conn=Depends(connection),
    ) -> Response:
        if key in _BUILTIN_KEYS:
            raise BadRequest("No se puede borrar una vista fija")
        if not (key.startswith("v") and key[1:].isdecimal()):
            raise KeyError(f"Vista '{key}' no existe")
        userdata.delete_view(conn, int(key[1:]), user.id)
        cache.invalidate_scope(user.id)
        return Response(status_code=204)

    @app.post("/api/v1/cycle")
    def run_cycle(user=Depends(require_admin)) -> dict:
        pipeline.trigger()
        return {"ok": True}

    @app.get("/api/v1/users")
    def list_accounts(user=Depends(require_admin), conn=Depends(connection)) -> dict:
        return {
            "items": [
                _account(item) for item in accounts.list_accounts(conn, _now())
            ]
        }

    @app.get("/api/v1/api-clients")
    def list_api_clients(
        user=Depends(require_admin), conn=Depends(connection)
    ) -> dict:
        return {"items": [_api_client(item) for item in public_api.list_clients(conn)]}

    @app.post("/api/v1/api-clients/{client_id}/approve")
    def approve_api_client(
        client_id: int,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        try:
            key = public_api.approve(conn, client_id, _now())
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        client = public_api.get_client(conn, client_id)
        emailed = _send_api_key(conn, client, key)
        cache.invalidate_all()
        return {"key": key, "emailed": emailed}

    @app.post("/api/v1/api-clients/{client_id}/reject")
    def reject_api_client(
        client_id: int,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        try:
            public_api.reject(conn, client_id, _now())
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        cache.invalidate_all()
        return _api_client(public_api.get_client(conn, client_id))

    @app.post("/api/v1/api-clients/{client_id}/revoke")
    def revoke_api_client(
        client_id: int,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        try:
            public_api.revoke(conn, client_id, _now())
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        cache.invalidate_all()
        return _api_client(public_api.get_client(conn, client_id))

    def x_payload(conn) -> dict:
        settings = pipeline.settings()
        try:
            config_now = xbot.get_config(conn)
        except storage.SecretBoxError as exc:
            raise BadRequest(
                f"No se pudieron leer las credenciales de X: {exc}"
            ) from None
        limit = (
            config_now.daily_limit
            if config_now is not None
            else settings.x_daily_limit
        )
        if config.x_mode == "twikit":
            ready = xbot.twikit_ready(
                config.x_username,
                config.x_password,
                config.data_dir / "x_cookies.json",
            )
            username = config.x_username or ""
            return {
                "mode": "twikit",
                "active": ready,
                "has_credentials": ready,
                "hints": {
                    "username": username[-4:] if username else None
                },
                "daily_limit": limit,
                "sent_today": xbot.sent_today(conn, _now()),
                "reports": {
                    "daily": settings.x_post_digest,
                    "weekly": settings.x_post_weekly,
                },
                "queue": xbot.queue(conn, 50),
            }
        active = xbot.is_active(config_now)
        return {
            "mode": "api",
            "active": active,
            "has_credentials": active,
            "hints": xbot.hints(config_now),
            "daily_limit": limit,
            "sent_today": xbot.sent_today(conn, _now()),
            "reports": {
                "daily": settings.x_post_digest,
                "weekly": settings.x_post_weekly,
            },
            "queue": xbot.queue(conn, 50),
        }

    @app.get("/api/v1/x")
    def get_x(
        user=Depends(require_admin), conn=Depends(connection)
    ) -> dict:
        return x_payload(conn)

    @app.put("/api/v1/x")
    def put_x(
        body: _XUpdate,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        try:
            saved = xbot.get_config(conn)
        except storage.SecretBoxError as exc:
            raise BadRequest(
                f"No se pudieron leer las credenciales de X: {exc}"
            ) from None
        given = body.model_fields_set
        values = {
            field: getattr(saved, field) if saved is not None else None
            for field in (
                "api_key",
                "api_secret",
                "access_token",
                "access_secret",
            )
        }
        for field in values:
            if field in given:
                value = (getattr(body, field) or "").strip()
                if value:
                    values[field] = value

        if "daily_limit" in given and body.daily_limit is not None:
            daily_limit = body.daily_limit
            low, high = range_limits("x_daily_limit")
            if not low <= daily_limit <= high:
                raise BadRequest(
                    f"El límite diario debe estar entre {low} y {high}"
                )
        elif saved is not None:
            daily_limit = saved.daily_limit
        else:
            daily_limit = pipeline.settings().x_daily_limit

        xbot.save_config(
            conn,
            **values,
            daily_limit=daily_limit,
            now=_now(),
        )
        cache.invalidate_all()
        return x_payload(conn)

    @app.delete("/api/v1/x", status_code=204)
    def delete_x(
        user=Depends(require_admin), conn=Depends(connection)
    ) -> Response:
        xbot.delete_config(conn)
        cache.invalidate_all()
        return Response(status_code=204)

    @app.delete("/api/v1/x/queue/{item_id}", status_code=204)
    def discard_x_item(
        item_id: int,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> Response:
        try:
            xbot.discard(conn, item_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        cache.invalidate_all()
        return Response(status_code=204)

    @app.post("/api/v1/users", status_code=201)
    def create_account(
        body: _UserCreate,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        try:
            created = accounts.create_user(
                conn, body.username, body.email, now=_now()
            )
        except ValueError as exc:
            raise BadRequest(str(exc)) from None
        return _invite_account(conn, config, created.id)

    @app.post("/api/v1/users/{user_id}/invite")
    def invite_account(
        user_id: int,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        account_row = accounts.get_account(conn, user_id, _now())
        if account_row is None:
            raise KeyError(f"Usuario {user_id} no existe")
        result = _invite_account(conn, config, user_id)
        result.pop("user")
        return result

    @app.get("/api/v1/mail")
    def get_mail(
        user=Depends(require_admin), conn=Depends(connection)
    ) -> dict:
        return _mail_status(conn, config)

    @app.put("/api/v1/mail")
    def put_mail(
        body: _MailUpdate,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        address = body.address.strip().lower()
        if not _MAIL_ADDRESS_RE.fullmatch(address):
            raise BadRequest("Escribe un correo válido, p. ej. avisos@tudominio.es")

        app_password = body.app_password.replace(" ", "").strip()
        try:
            saved = mailer.mail_config(conn)
        except storage.SecretBoxError:
            saved = None
        if not app_password:
            if saved is not None and saved.address == address:
                app_password = saved.app_password
            else:
                raise BadRequest(
                    "La clave de aplicación de Gmail tiene 16 letras"
                )
        elif not _APP_PASSWORD_RE.fullmatch(app_password):
            raise BadRequest(
                "La clave de aplicación de Gmail tiene 16 letras"
            )

        mailer.save_mail_config(conn, address, app_password, _now())
        return _mail_status(conn, config)

    @app.delete("/api/v1/mail", status_code=204)
    def delete_mail(
        user=Depends(require_admin), conn=Depends(connection)
    ) -> Response:
        mailer.delete_mail_config(conn)
        return Response(status_code=204)

    @app.post("/api/v1/mail/test")
    def test_mail(
        user=Depends(require_admin), conn=Depends(connection)
    ) -> dict:
        smtp, _ = mailer.effective_smtp(conn, config.smtp)
        reason = mailer.send_test(smtp, user.email)
        return {
            "sent": reason is None,
            "error": reason,
            "to": user.email,
        }

    @app.get("/api/v1/proxy")
    def get_proxy(
        user=Depends(require_admin), conn=Depends(connection)
    ) -> dict:
        return proxy_payload(conn, _now())

    @app.put("/api/v1/proxy")
    def put_proxy(
        body: _ProxyUpdate,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        try:
            url = proxy.validate_url(body.url)
        except proxy.ProxyConfigError as exc:
            raise BadRequest(str(exc)) from None

        given = body.model_fields_set
        if "password" in given:
            password = body.password or None
        else:
            try:
                saved = proxy.get_config(conn)
            except storage.SecretBoxError as exc:
                raise BadRequest(
                    "No se pudo conservar la contraseña del proxy: "
                    f"{exc}"
                ) from None
            password = saved.password if saved is not None else None

        username = (body.username or "").strip() or None
        proxy.save_config(
            conn,
            url=url,
            username=username,
            password=password,
            enabled=body.enabled,
            now=_now(),
        )
        cache.invalidate_all()
        return proxy_payload(conn, _now())

    @app.delete("/api/v1/proxy", status_code=204)
    def delete_proxy(
        user=Depends(require_admin), conn=Depends(connection)
    ) -> Response:
        proxy.delete_config(conn)
        cache.invalidate_all()
        return Response(status_code=204)

    @app.post("/api/v1/proxy/test")
    def test_proxy(
        body: _ProxyTest,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> dict:
        try:
            saved = proxy_config(conn)
        except storage.SecretBoxError as exc:
            return {
                "ok": False,
                "status": None,
                "latency_ms": None,
                "error": str(exc),
            }
        if saved is None:
            return {
                "ok": False,
                "status": None,
                "latency_ms": None,
                "error": proxy.NO_PROXY_ERROR,
            }
        target = (body.url or "").strip()
        if not target:
            sources = [
                source
                for source in storage.list_sources(conn)
                if source.enabled
            ]
            if not sources:
                return {
                    "ok": False,
                    "status": None,
                    "latency_ms": None,
                    "error": "No hay ningún medio activo para probar",
                }
            target = sources[0].home_url
        settings = pipeline.settings()
        return proxy.test_proxy(
            conn,
            saved,
            target,
            settings.proxy,
            config.settings.fetch.max_bytes,
            _now(),
            proxy_transport,
        )

    def preheat() -> None:
        """Calcula por adelantado las páginas cubiertas de cada ámbito."""
        conn = storage.connect(db_path)
        try:
            now = _now()
            settings = pipeline.settings()
            snapshot = cache.snapshot()
            users = _users_with_session(conn, now)
            with ranker.feed_memo():
                _preheat_scope(
                    cache,
                    snapshot,
                    conn,
                    now,
                    None,
                    None,
                    settings,
                    ("general", "deportes"),
                    _stories_payload,
                    _opinion_payload,
                )
                for user in users:
                    effective = effective_settings(conn, user)
                    views = ["general", "deportes", "para-mi"]
                    views += [
                        f"v{view.id}"
                        for view in userdata.list_views(conn, user.id)
                    ]
                    _preheat_scope(
                        cache,
                        snapshot,
                        conn,
                        now,
                        user.id,
                        user,
                        effective,
                        views,
                        _stories_payload,
                        _opinion_payload,
                    )
        finally:
            conn.close()

    def _users_with_session(conn, now):
        return [
            user
            for user in (
                accounts.get_account(conn, user_id, now)
                for user_id in storage.active_session_user_ids(conn, now)
            )
            if user is not None
        ]

    set_preheat = getattr(pipeline, "set_preheat", None)
    if set_preheat is not None:
        set_preheat(preheat)

    preheat_thread: threading.Thread | None = None

    def startup_preheat() -> None:
        nonlocal preheat_thread
        mark = getattr(pipeline, "mark_preheat", None)
        if mark is not None:
            mark()

        def run() -> None:
            try:
                preheat()
            except Exception:
                _LOGGER.exception("No se pudo precalentar al arrancar")

        preheat_thread = threading.Thread(
            target=run, name="readcache-preheat", daemon=True
        )
        preheat_thread.start()

    def join_startup_preheat() -> None:
        thread = preheat_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(_PREHEAT_JOIN_TIMEOUT_S)

    app.state.startup_callbacks.append(startup_preheat)
    app.state.shutdown_callbacks.append(join_startup_preheat)
    app.state.shutdown_callbacks.append(cache.close)

    if config.frontend_dir is not None:
        app.mount(
            "/",
            _RevalidatedStaticFiles(directory=str(config.frontend_dir), html=True),
            name="frontend",
        )

    return app


def _csrf_problem(request: Request) -> JSONResponse | None:
    """Rechaza escrituras de otro origen o con un cuerpo que no sea JSON."""
    if request.method in _SAFE_METHODS or not request.url.path.startswith("/api/"):
        return None

    origin = request.headers.get("origin")
    if origin is not None:
        parsed = urlsplit(origin)
        actual = request.headers.get("host", "")
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or parsed.netloc.lower() != actual.lower()
        ):
            return JSONResponse(
                status_code=403, content={"error": "Origen no permitido"}
            )

    length = request.headers.get("content-length")
    has_body = (
        (length is not None and length != "0")
        or request.headers.get("transfer-encoding") is not None
    )
    if has_body:
        content_type = (
            request.headers.get("content-type", "")
            .split(";", 1)[0]
            .strip()
            .lower()
        )
        if content_type != "application/json":
            return JSONResponse(
                status_code=415,
                content={"error": "El cuerpo debe ser application/json"},
            )
    return None


def _is_public_path(path: str) -> bool:
    return path.startswith("/api/public/") or path == "/api/v1/api-requests"


def _is_https(request: Request) -> bool:
    """Indica si la petición llegó por HTTPS (respetando el proxy de uvicorn)."""
    return request.url.scheme == "https"


def _remember_failure(
    failures: dict[str, list[datetime]],
    key: str,
    moment: datetime,
    limit: int,
) -> None:
    """Anota un fallo y descarta las entradas más antiguas si pasa del tope."""
    failures.setdefault(key, []).append(moment)
    _trim_failures(failures, limit)


def _trim_failures(
    failures: dict[str, list[datetime]], limit: int
) -> None:
    """Deja como mucho `limit` claves, quitando primero las más antiguas."""
    excess = len(failures) - limit
    if excess <= 0:
        return
    oldest = sorted(
        failures,
        key=lambda name: (
            failures[name][-1]
            if failures[name]
            else datetime.min.replace(tzinfo=timezone.utc)
        ),
    )
    for name in oldest[:excess]:
        del failures[name]


def _all_views(conn, user) -> list[dict]:
    builtins = [
        {"key": key, "name": name, "description": description, "builtin": True}
        for key, name, description in _BUILTIN_VIEWS
        if user is not None or key != "para-mi"
    ]
    if user is None:
        return builtins
    return builtins + [
        _custom_view(view) for view in userdata.list_views(conn, user.id)
    ]


def _needs_session(view_key: str) -> bool:
    return view_key == "para-mi" or (
        view_key.startswith("v")
        and view_key[1:].isascii()
        and view_key[1:].isdecimal()
    )


def _custom_view(view: models.View) -> dict:
    return {
        "key": f"v{view.id}",
        "name": view.name,
        "description": view.description,
        "builtin": False,
    }


def _view_for_key(conn, key: str, user) -> dict:
    for view in _all_views(conn, user):
        if view["key"] == key:
            return view
    raise ranker.UnknownView(
        f"Vista '{key}' no existe; usa general, deportes, para-mi o v<id>"
    )


def _user(user) -> dict | None:
    if user is None:
        return None
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "is_admin": user.is_admin,
    }


def _account(item: accounts.Account) -> dict:
    return {
        **_user(item),
        "created_at": _iso(item.created_at),
        "active": item.active,
        "invite_expires": _iso(item.invite_expires),
    }


def _api_client(item: public_api.Client) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "email": item.email,
        "purpose": item.purpose,
        "status": item.status,
        "key_hint": item.key_hint,
        "created_at": _iso(item.created_at),
        "decided_at": _iso(item.decided_at),
        "last_used_at": _iso(item.last_used_at),
        "requests": item.requests,
    }


def _invite_account(conn, config: Config, user_id: int) -> dict:
    token = accounts.create_invite(conn, user_id, _now())
    account_row = accounts.get_account(conn, user_id, _now())
    link = mailer.invite_link(config.public_url, token)
    smtp, _ = mailer.effective_smtp(conn, config.smtp)
    reason = mailer.send_invitation(
        smtp, account_row.email, account_row.username, link
    )
    return {
        "user": _account(account_row),
        "invite_url": link,
        "email_sent": reason is None,
        "email_error": reason,
    }


def _mail_status(conn, config: Config) -> dict:
    try:
        saved = mailer.mail_config(conn)
    except storage.SecretBoxError as exc:
        return {
            "address": None,
            "configured": False,
            "source": None,
            "updated_at": None,
            "error": str(exc),
        }
    if saved is not None:
        return {
            "address": saved.address,
            "configured": True,
            "source": "web",
            "updated_at": saved.updated_at,
        }
    env_smtp = config.smtp
    if env_smtp is not None and env_smtp.host:
        return {
            "address": env_smtp.sender or env_smtp.user or env_smtp.host,
            "configured": True,
            "source": "entorno",
            "updated_at": None,
        }
    return {
        "address": None,
        "configured": False,
        "source": None,
        "updated_at": None,
    }


def _parse_day(value: str) -> date:
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise BadRequest(f"'{value}' no es una fecha YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise BadRequest(f"'{value}' no es una fecha YYYY-MM-DD") from None


def _excluded_ids(conn, user) -> frozenset[str]:
    """Medios que la cuenta ha apagado; vacío sin sesión."""
    if user is None:
        return frozenset()
    return frozenset(
        userdata.get_user_overrides(conn, user.id).get("excluded_sources", [])
    )


def _source_orders(conn, user) -> dict[str, tuple[str, ...]]:
    """Orden de los medios de la cuenta por categoría; vacío sin sesión.

    Devuelve una clave por cada categoría con alguna fuente no quitada, con
    `general` primero. Cada lista quita los ids que ya no son fuentes de esa
    categoría, los excluidos y los repetidos. El valor guardado antiguo (una
    lista) se reparte por la categoría de cada fuente.
    """
    if user is None:
        return {}
    overrides = userdata.get_user_overrides(conn, user.id)
    categories = {
        source.id: source.category for source in storage.list_sources(conn)
    }
    orders = _normalize_source_orders(
        overrides.get("source_order", []),
        categories,
        frozenset(overrides.get("excluded_sources", [])),
    )
    return {
        category: tuple(source_ids)
        for category, source_ids in orders.items()
    }


def _normalize_source_orders(raw, categories, excluded) -> dict[str, list[str]]:
    """Reparte un orden guardado (lista antigua u objeto) por categoría.

    La lista antigua conserva el orden relativo de cada categoría y descarta
    las fuentes que ya no existen. El resultado trae una clave por cada
    categoría con fuentes no quitadas, ya filtrada contra `excluded`.
    """
    if isinstance(raw, list):
        stored: dict[str, list[str]] = {}
        for source_id in raw:
            category = categories.get(source_id)
            if category is not None:
                stored.setdefault(category, []).append(source_id)
    elif isinstance(raw, dict):
        stored = {
            category: list(source_ids)
            for category, source_ids in raw.items()
            if isinstance(source_ids, list)
        }
    else:
        stored = {}
    return {
        category: _clean_category_order(
            stored.get(category, []), category, categories, excluded
        )
        for category in _order_categories(categories)
    }


def _order_categories(categories) -> list[str]:
    """Categorías con fuentes, con `general` primero y el resto alfabético."""
    return sorted(
        set(categories.values()), key=lambda category: (
            category != "general", category
        )
    )


def _clean_category_order(
    source_ids, category, categories, excluded
) -> list[str]:
    """Ids de un orden sin repetidos, desconocidos, excluidos ni ajenos.

    De cada id repetido queda su primera aparición.
    """
    seen: set[str] = set()
    cleaned = []
    for source_id in source_ids:
        if (
            source_id in seen
            or categories.get(source_id) != category
            or source_id in excluded
        ):
            continue
        seen.add(source_id)
        cleaned.append(source_id)
    return cleaned


def _source_ideologies(conn) -> dict[str, str | None]:
    """Línea ideológica de todas las fuentes, quitadas incluidas."""
    return {
        source.id: source.ideology
        for source in storage.list_sources(conn, include_removed=True)
    }


def _sorted_excluded(conn, source_ids) -> list[str]:
    """Ids sin repetir y en el mismo orden alfabético que la columna."""
    names = {
        source.id: source.name
        for source in storage.list_sources(conn, include_removed=True)
    }
    return sorted(
        set(source_ids),
        key=lambda source_id: (
            models.sort_key(names.get(source_id, source_id)),
            source_id,
        ),
    )


def _source(
    source: models.SourceRow,
    *,
    admin: bool = True,
    proxy_until: datetime | None = None,
) -> dict:
    item = {
        "id": source.id,
        "name": source.name,
        "category": source.category,
        "home_url": source.home_url,
        "rss_urls": list(source.rss_urls),
        "wp_json_urls": list(source.wp_json_urls),
        "scrape_home": source.scrape_home,
        "origin": source.origin,
        "enabled": source.enabled,
        "cadence_min": source.cadence_min,
        "ideology": source.ideology,
        "ideology_label": models.IDEOLOGIES.get(
            source.ideology, models.UNASSIGNED_IDEOLOGY_LABEL
        )
        if source.ideology
        else models.UNASSIGNED_IDEOLOGY_LABEL,
    }
    if admin:
        item["proxy_mode"] = source.proxy_mode
        item["proxy_until"] = _iso(proxy_until)
    return item


def _discovery(item: models.Discovery) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "home_url": item.home_url,
        "rss_urls": list(item.rss_urls),
        "scrape_home": item.scrape_home,
        "selector": item.selector,
        "home_items": item.home_items,
        "rss_items": item.rss_items,
        "sample": list(item.sample),
        "notes": list(item.notes),
    }


def _is_http_url(value: str) -> bool:
    parsed = urlsplit(value.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _usage(report: models.UsageReport) -> dict:
    return {
        "generated_at": _iso(report.generated_at),
        "week": [_usage_bucket(bucket) for bucket in report.week],
        "month": [_usage_bucket(bucket) for bucket in report.month],
        "year": [_usage_bucket(bucket) for bucket in report.year],
        "by_kind_today": [
            _usage_bucket(bucket) for bucket in report.by_kind_today
        ],
        "by_kind": [_usage_bucket(bucket) for bucket in report.by_kind],
        "by_model": [_usage_bucket(bucket) for bucket in report.by_model],
        "by_provider": [
            _usage_bucket(bucket) for bucket in report.by_provider
        ],
        "month_kinds_by_day": [
            {
                "day": day.day,
                "by_kind": {
                    kind: _usage_kind(bucket)
                    for kind, bucket in day.by_kind.items()
                },
            }
            for day in report.month_kinds_by_day
        ],
        "projection": {
            "month": report.projection.month,
            "spent_usd": report.projection.spent_usd,
            "since": _iso(report.projection.since),
            "elapsed_days": report.projection.elapsed_days,
            "remaining_days": report.projection.remaining_days,
            "remaining_usd": report.projection.remaining_usd,
            "projected_total_usd": report.projection.projected_total_usd,
        },
    }


def _usage_bucket(bucket: models.UsageBucket) -> dict:
    return {
        "key": bucket.key,
        "usd": bucket.usd,
        "calls": bucket.calls,
        "prompt_tokens": bucket.prompt_tokens,
        "completion_tokens": bucket.completion_tokens,
    }


def _usage_kind(bucket: models.UsageBucket) -> dict:
    return {
        "calls": bucket.calls,
        "prompt_tokens": bucket.prompt_tokens,
        "completion_tokens": bucket.completion_tokens,
        "usd": bucket.usd,
    }


def _meters(meters: models.ProviderMeters) -> dict:
    return {
        "provider": meters.provider,
        "label": meters.label,
        "checked_at": _iso(meters.checked_at),
        "windows": [
            {
                "key": window.key,
                "label": window.label,
                "status": window.status,
                "percent": window.percent,
                "resets_at": window.resets_at,
            }
            for window in meters.windows
        ],
        "figures": [
            {"label": figure.label, "value": figure.value}
            for figure in meters.figures
        ],
        "error": meters.error,
    }


def _digest(item: models.Digest) -> dict:
    return {
        "day": item.day.isoformat(),
        "text": item.text,
        "created_at": _iso(item.created_at),
        "detail": item.detail,
    }


def _last_cycle(report: CycleReport | None) -> dict | None:
    if report is None:
        return None
    return {
        "started": _iso(report.started),
        "finished": _iso(report.finished),
        "fetched": list(report.fetched),
        "failed": list(report.failed),
        "new_articles": report.new_articles,
        "errors": list(report.errors),
    }


def _weight_label(key: str) -> str:
    prefix, _, value = key.partition(":")
    labels = {
        "topic": models.TOPIC_LABELS,
        "kind": models.KIND_LABELS,
        "scope": models.SCOPE_LABELS,
    }
    return labels.get(prefix, {}).get(value, value)


def _parse_at(value: str | None) -> datetime | None:
    """Convierte el parámetro `at`; exige una fecha ISO 8601 con zona."""
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise BadRequest(
            "at no es una fecha ISO 8601 válida"
        ) from None
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise BadRequest("at debe incluir zona horaria")
    return moment


def _parse_events(raw: bytes) -> list[models.NewEvent]:
    try:
        payload = json.loads(raw)
    except ValueError:
        raise BadRequest("El cuerpo no es JSON válido") from None
    if not isinstance(payload, dict):
        raise BadRequest("El cuerpo debe ser un objeto JSON")
    items = payload.get("events")
    if not isinstance(items, list):
        raise BadRequest("El cuerpo debe traer 'events' como lista")
    if len(items) > _MAX_EVENTS:
        raise BadRequest(
            f"Como máximo {_MAX_EVENTS} eventos por petición"
        )

    events: list[models.NewEvent] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise BadRequest(f"Evento {index}: debe ser un objeto JSON")
        try:
            article_id = item["article_id"]
            event_type = item["type"]
            ms = item["ms"]
            ts = item["ts"]
        except KeyError as exc:
            raise BadRequest(
                f"Evento {index}: falta el campo {exc.args[0]}"
            ) from None
        if isinstance(article_id, bool) or not isinstance(article_id, int):
            raise BadRequest(f"Evento {index}: article_id debe ser un entero")
        if not isinstance(event_type, str):
            raise BadRequest(f"Evento {index}: type debe ser texto")
        if isinstance(ms, bool) or not isinstance(ms, int):
            raise BadRequest(f"Evento {index}: ms debe ser un entero")
        if not isinstance(ts, str):
            raise BadRequest(f"Evento {index}: ts debe ser texto ISO 8601")
        try:
            moment = datetime.fromisoformat(ts)
        except ValueError:
            raise BadRequest(
                f"Evento {index}: ts no es una fecha ISO 8601 válida"
            ) from None
        events.append(
            models.NewEvent(
                article_id=article_id,
                type=event_type,
                ms=ms,
                ts=moment,
            )
        )
    return events


def _validation_message(exc: RequestValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "Petición inválida"
    location = ".".join(str(part) for part in errors[0].get("loc", ()) if part != "body")
    if location:
        return f"Petición inválida: {location} no es válido"
    return "Petición inválida: el cuerpo no es válido"


def _text(exc: Exception) -> str:
    if exc.args and isinstance(exc.args[0], str):
        return exc.args[0]
    return str(exc)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)
