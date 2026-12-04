"""Aplicación FastAPI que expone `docs/API.md` y sirve el frontend.

Una conexión SQLite por petición; las rutas son sincrónicas y delegan en los
módulos de datos. Los errores se devuelven siempre como `{"error": ...}`.
"""

import json
import logging
import re
from collections.abc import Iterator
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
    netguard,
    opinion,
    ranker,
    serialize,
    storage,
    userdata,
    views,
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
    settings_to_dict,
)
from .pipeline import CycleReport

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


class _SourceCreate(BaseModel):
    id: str
    name: str
    category: str
    home_url: str
    rss_urls: list[str] = []
    scrape_home: bool = False
    selector: str | None = None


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


class _AIKeyUpdate(BaseModel):
    api_key: str


class _AIConfigUpdate(BaseModel):
    chat_provider: str
    chat_model: str
    embed_provider: str
    monthly_budget_usd: float | None = None


class _ExcludedSources(BaseModel):
    excluded: list[str]


def create_app(
    config: Config,
    db_path: Path,
    pipeline: PipelineLike,
    ai: AIClient | None,
    http: httpx.Client | None = None,
    ai_store: AIConfigStore | None = None,
    discover_http: netguard.SafeClient | None = None,
) -> FastAPI:
    """Construye la aplicación con una conexión SQLite por petición."""
    app = FastAPI(
        title="La Redacción",
        version="1",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    ai_config_store = ai_store or AIConfigStore(
        db_path, config.ai, config.provider_env_keys
    )
    account_cache: dict[str, tuple[datetime, models.ProviderMeters]] = {}
    login_failures: dict[str, list[datetime]] = {}
    ip_failures: dict[str, list[datetime]] = {}

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        problem = _csrf_problem(request)
        response = problem if problem is not None else await call_next(request)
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
    ) -> dict:
        if _needs_session(view) and user is None:
            raise HTTPException(
                status_code=401,
                detail="Tienes que entrar con tu cuenta",
            )
        settings = effective_settings(conn, user)
        now = _now()
        generic = serialize.generic_images(conn, settings)
        ranked = ranker.build_feed(
            conn,
            settings,
            view,
            now,
            limit,
            offset,
            user.id if user is not None else None,
            excluded=_excluded_ids(conn, user),
        )
        return {
            "items": [serialize.story(item, generic) for item in ranked],
            "view": _view_for_key(conn, view, user),
        }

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
        )
        return serialize.story(ranked, serialize.generic_images(conn, settings))

    @app.get("/api/v1/opinion")
    def list_opinion(
        limit: int = Query(40, ge=1, le=100),
        user=Depends(current_user),
        conn=Depends(connection),
    ) -> dict:
        settings = pipeline.settings()
        names = {
            source.id: source.name
            for source in storage.list_sources(conn, include_removed=True)
        }
        generic = serialize.generic_images(conn, settings)
        items = opinion.build_opinion(
            conn, settings, _now(), limit, _excluded_ids(conn, user)
        )
        return {
            "items": [
                {
                    **serialize.article(
                        item.article,
                        names.get(item.article.source_id),
                        item.position,
                        generic,
                    ),
                    "score": item.score,
                }
                for item in items
            ]
        }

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
        generic = serialize.generic_images(conn, pipeline.settings())
        return {
            "items": [
                serialize.article(
                    article,
                    names.get(article.source_id),
                    None,
                    generic,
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
        generic = serialize.generic_images(conn, pipeline.settings())
        return {
            "source": {
                "id": source.id,
                "name": source.name,
                "category": source.category,
                "home_url": source.home_url,
            },
            "fetched_at": _iso(fetched_at),
            "items": [
                {
                    **serialize.article(article, source.name, position, generic),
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
        try:
            result = discovery.discover(client, body.url, existing)
        except discovery.DiscoveryError as exc:
            raise BadRequest(str(exc)) from None
        finally:
            if close:
                client.close()
        return _discovery(result)

    @app.get("/api/v1/sources")
    def list_sources(
        user=Depends(current_user), conn=Depends(connection)
    ) -> dict:
        sources = storage.list_sources(conn)
        if user is None or not user.is_admin:
            sources = [source for source in sources if source.enabled]
        excluded = _excluded_ids(conn, user)
        items = []
        for source in sources:
            item = _source(source)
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
        return {"excluded": _sorted_excluded(conn, excluded)}

    @app.put("/api/v1/me/sources")
    def put_my_sources(
        body: _ExcludedSources,
        user=Depends(require_user),
        conn=Depends(connection),
    ) -> dict:
        excluded = set(body.excluded)
        sources = storage.list_sources(conn)
        known = {source.id for source in sources}
        unknown = excluded - known
        if unknown:
            raise BadRequest(f"La fuente '{sorted(unknown)[0]}' no existe")
        # También el administrador: excluir todas las activas deja la portada vacía.
        visible = {source.id for source in sources if source.enabled}
        if excluded and visible <= excluded:
            raise BadRequest("Deja al menos un periódico")
        ordered = _sorted_excluded(conn, excluded)
        userdata.set_user_overrides(
            conn, user.id, {"excluded_sources": ordered}
        )
        return {"excluded": ordered}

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
        if not rss_urls and not body.scrape_home:
            raise BadRequest(
                "Añade al menos un RSS o marca que se lea la portada"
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
        )
        try:
            created = storage.add_source(conn, source)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=_text(exc)) from None
        return _source(created)

    @app.delete("/api/v1/sources/{source_id}", status_code=204)
    def delete_source(
        source_id: str,
        user=Depends(require_admin),
        conn=Depends(connection),
    ) -> Response:
        storage.remove_source(conn, source_id)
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
        updated = storage.update_source(
            conn, source_id, enabled, cadence, name=name, category=category
        )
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


def _source(source: models.SourceRow) -> dict:
    return {
        "id": source.id,
        "name": source.name,
        "category": source.category,
        "home_url": source.home_url,
        "rss_urls": list(source.rss_urls),
        "scrape_home": source.scrape_home,
        "origin": source.origin,
        "enabled": source.enabled,
        "cadence_min": source.cadence_min,
    }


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
        "by_kind": [_usage_bucket(bucket) for bucket in report.by_kind],
        "by_model": [_usage_bucket(bucket) for bucket in report.by_model],
        "by_provider": [
            _usage_bucket(bucket) for bucket in report.by_provider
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
