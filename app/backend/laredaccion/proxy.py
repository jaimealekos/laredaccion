"""Proxy de descarga configurable y enrutado de las descargas de cada medio.

Guarda la configuración del proxy (contraseña cifrada), su salud y la memoria
del modo automático. El enrutado de cada URL lo aplica `fetcher` con un
`ProxyPlan`; aquí viven las reglas y el acceso a la base.
"""

import logging
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import netguard, storage
from .config import ProxySettings

_LOGGER = logging.getLogger(__name__)

# Estados HTTP que cuentan como bloqueo o red caída para el modo automático.
BLOCKING_STATUS = frozenset({401, 403, 407, 429, 451, 503})
PROXY_MODES = ("direct", "auto", "always")
PROXY_REQUIRED_ERROR = (
    'El medio está en "siempre por proxy" y no hay proxy configurado'
)
NO_PROXY_ERROR = "No hay proxy configurado"
PROXY_NO_RESPONSE = "El proxy no responde"
PROXY_AUTH_ERROR = "Usuario o contraseña del proxy incorrectos (407)"
PROXY_REJECTS = "El proxy rechaza ese destino"
# Fallos que no son de bloqueo ni de red: no justifican usar el proxy.
_NON_NETWORK_PREFIXES = (
    "la respuesta pasa de",
    "la cadena pasa de",
    "codificación de contenido",
    "respuesta comprimida no válida",
    "InvalidURL",
)


class ProxyConfigError(StarletteHTTPException):
    """Dirección de proxy inválida, con un mensaje para el administrador."""

    def __init__(self, message: str) -> None:
        super().__init__(status_code=400, detail=message)

    def __str__(self) -> str:
        return str(self.detail)


@dataclass(frozen=True)
class ProxyConfig:
    """Proxy guardado por el administrador."""

    url: str
    username: str | None
    password: str | None
    enabled: bool


@dataclass(frozen=True)
class ProxyHealth:
    """Salud del proxy y descargas por proxy en las últimas 24 h."""

    last_ok_at: datetime | None
    last_error_at: datetime | None
    last_error: str | None
    last_latency_ms: int | None
    uses_24h: int


@dataclass(frozen=True)
class SourceProxyState:
    """Memoria del modo automático de un medio."""

    source_id: str
    direct_fail_streak: int
    proxy_until: datetime | None


@dataclass(frozen=True)
class ProxyPlan:
    """Cómo descargar las URLs de un medio en este intento."""

    mode: str
    proxy_client: object | None = None
    stick: bool = False


def get_config(conn: sqlite3.Connection) -> ProxyConfig | None:
    """Proxy guardado, con la contraseña ya descifrada."""
    row = conn.execute(
        "SELECT url, username, password, enabled FROM proxy_config WHERE id = 1"
    ).fetchone()
    if row is None:
        return None
    password = None
    if row["password"]:
        password = storage.secret_box(conn).decrypt(row["password"], "1")
    return ProxyConfig(
        url=row["url"],
        username=row["username"],
        password=password,
        enabled=bool(row["enabled"]),
    )


def _check_credentials_scheme(
    url: str, username: str | None, password: str | None
) -> None:
    """Exige https:// si el proxy lleva usuario o contraseña."""
    has_credentials = bool((username or "").strip() or password)
    if has_credentials and urlsplit(url).scheme.lower() == "http":
        raise ProxyConfigError(
            "Un proxy http:// no puede llevar usuario ni contraseña; "
            "usa https:// para no enviar las credenciales en claro"
        )


def save_config(
    conn: sqlite3.Connection,
    *,
    url: str,
    username: str | None,
    password: str | None,
    enabled: bool,
    now: datetime,
) -> None:
    """Guarda (o sustituye) el proxy. `password=None` lo deja sin contraseña."""
    _check_credentials_scheme(url, username, password)
    encrypted = (
        None
        if password in (None, "")
        else storage.secret_box(conn).encrypt(password, "1")
    )
    with conn:
        conn.execute(
            """
            INSERT INTO proxy_config
              (id, url, username, password, enabled, updated_at)
            VALUES (1, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              url = excluded.url,
              username = excluded.username,
              password = excluded.password,
              enabled = excluded.enabled,
              updated_at = excluded.updated_at
            """,
            (url, username, encrypted, 1 if enabled else 0, _iso(now)),
        )


def delete_config(conn: sqlite3.Connection) -> None:
    """Borra el proxy y su salud guardada."""
    with conn:
        conn.execute("DELETE FROM proxy_config WHERE id = 1")
        conn.execute("DELETE FROM proxy_health WHERE id = 1")


def health(conn: sqlite3.Connection, now: datetime) -> ProxyHealth:
    """Salud guardada y número de descargas reales por proxy en 24 h."""
    row = conn.execute(
        """
        SELECT last_ok_at, last_error_at, last_error, last_latency_ms
        FROM proxy_health WHERE id = 1
        """
    ).fetchone()
    since = _iso(now - timedelta(hours=24))
    uses = conn.execute(
        "SELECT COUNT(*) AS n FROM fetches WHERE via_proxy = 1 AND ts >= ?",
        (since,),
    ).fetchone()["n"]
    if row is None:
        return ProxyHealth(None, None, None, None, uses)
    return ProxyHealth(
        last_ok_at=_parse_dt(row["last_ok_at"]),
        last_error_at=_parse_dt(row["last_error_at"]),
        last_error=row["last_error"],
        last_latency_ms=row["last_latency_ms"],
        uses_24h=uses,
    )


def record_health(
    conn: sqlite3.Connection,
    *,
    ok: bool,
    now: datetime,
    latency_ms: int | None = None,
    error: str | None = None,
) -> None:
    """Anota el resultado de un uso real o de una prueba del proxy."""
    with conn:
        conn.execute(
            """
            INSERT INTO proxy_health
              (id, last_ok_at, last_error_at, last_error, last_latency_ms)
            VALUES (1, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              last_ok_at = COALESCE(excluded.last_ok_at, proxy_health.last_ok_at),
              last_error_at = COALESCE(
                excluded.last_error_at, proxy_health.last_error_at
              ),
              last_error = COALESCE(excluded.last_error, proxy_health.last_error),
              last_latency_ms = COALESCE(
                excluded.last_latency_ms, proxy_health.last_latency_ms
              )
            """,
            (
                _iso(now) if ok else None,
                None if ok else _iso(now),
                None if ok else error,
                latency_ms,
            ),
        )


def source_state(
    conn: sqlite3.Connection, source_id: str
) -> SourceProxyState:
    """Memoria del modo automático de un medio."""
    row = conn.execute(
        "SELECT direct_fail_streak, proxy_until FROM source_proxy_state "
        "WHERE source_id = ?",
        (source_id,),
    ).fetchone()
    if row is None:
        return SourceProxyState(source_id, 0, None)
    return SourceProxyState(
        source_id,
        row["direct_fail_streak"],
        _parse_dt(row["proxy_until"]),
    )


def all_source_states(
    conn: sqlite3.Connection,
) -> dict[str, SourceProxyState]:
    """Memoria del modo automático de todos los medios que la tengan."""
    rows = conn.execute(
        "SELECT source_id, direct_fail_streak, proxy_until "
        "FROM source_proxy_state"
    ).fetchall()
    return {
        row["source_id"]: SourceProxyState(
            row["source_id"],
            row["direct_fail_streak"],
            _parse_dt(row["proxy_until"]),
        )
        for row in rows
    }


def plan_for(
    mode: str,
    state: SourceProxyState,
    now: datetime,
    proxy_client: object | None,
) -> ProxyPlan:
    """Enrutado del medio: directo, siempre por proxy o automático."""
    if mode == "always":
        return ProxyPlan("always", proxy_client, False)
    if mode == "direct":
        return ProxyPlan("direct", None, False)
    stick = bool(
        proxy_client is not None
        and state.proxy_until is not None
        and state.proxy_until > now
    )
    return ProxyPlan("auto", proxy_client, stick)


def register_direct_failure(
    conn: sqlite3.Connection,
    source_id: str,
    settings: ProxySettings,
    now: datetime,
) -> SourceProxyState:
    """Suma un fallo directo de bloqueo y fija la ventana por proxy si toca."""
    state = source_state(conn, source_id)
    streak = state.direct_fail_streak + 1
    until = None
    if streak >= settings.stick_after:
        until = now + timedelta(hours=settings.stick_hours)
    _save_source_state(conn, source_id, streak, until)
    return SourceProxyState(source_id, streak, until)


def reset_direct_failures(
    conn: sqlite3.Connection, source_id: str
) -> SourceProxyState:
    """Pone a cero la racha y quita la ventana por proxy."""
    stale = source_state(conn, source_id)
    if stale.direct_fail_streak or stale.proxy_until is not None:
        _save_source_state(conn, source_id, 0, None)
    return SourceProxyState(source_id, 0, None)


def validate_url(value: str) -> str:
    """Valida y normaliza la dirección del proxy; lanza `ProxyConfigError`."""
    url = (value or "").strip()
    if not url:
        raise ProxyConfigError(
            "Escribe la dirección del proxy, p. ej. https://proxy.example:8080"
        )
    try:
        parsed = urlsplit(url)
    except ValueError:
        raise ProxyConfigError("La dirección del proxy no es válida") from None
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ProxyConfigError(
            "La dirección del proxy debe empezar por http:// o https://"
        )
    if parsed.username is not None or parsed.password is not None:
        if scheme == "http":
            raise ProxyConfigError(
                "Un proxy http:// no puede llevar usuario ni contraseña; "
                "usa https:// para no enviar las credenciales en claro"
            )
        raise ProxyConfigError(
            "La dirección del proxy no puede llevar usuario ni contraseña"
        )
    if not parsed.hostname:
        raise ProxyConfigError("La dirección del proxy necesita un host")
    try:
        port = parsed.port
    except ValueError:
        raise ProxyConfigError("El puerto del proxy no es válido") from None
    if port is None:
        raise ProxyConfigError(
            "La dirección del proxy necesita un puerto, p. ej. :8080"
        )
    if port < 1:
        raise ProxyConfigError("El puerto del proxy no es válido")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ProxyConfigError(
            "La dirección del proxy solo lleva esquema, host y puerto"
        )
    return f"{scheme}://{parsed.hostname}:{port}"


def is_proxy_failure(reason: str | None) -> bool:
    """¿El fallo es del proxy y no una respuesta del destino?

    Un `HTTP 403` (o cualquier otro código) lo devuelve el medio: el proxy ha
    transportado la petición y ha traído la respuesta. Solo cuentan los fallos
    de transporte, autenticación o resolución.
    """
    if not reason:
        return False
    return not reason.startswith("HTTP ")


def is_blocking_or_network(reason: str | None) -> bool:
    """¿El motivo del fallo directo justifica reintentar por el proxy?"""
    if not reason:
        return False
    if reason.startswith(netguard.BLOCKED_PREFIX):
        return False
    if reason.startswith(_NON_NETWORK_PREFIXES):
        return False
    if reason.startswith("HTTP "):
        try:
            return int(reason[5:].strip()) in BLOCKING_STATUS
        except ValueError:
            return False
    # Excepciones de conexión, TLS, tiempo agotado o lectura.
    return True


def build_client(
    config: ProxyConfig,
    proxy_settings: ProxySettings,
    max_bytes: int,
    transport: httpx.BaseTransport | None = None,
) -> netguard.SafeClient:
    """Cliente protegido que sale por el proxy indicado."""
    auth = None
    if config.username:
        auth = (config.username, config.password or "")
    if (config.username or config.password) and (
        urlsplit(config.url).scheme.lower() == "http"
    ):
        _LOGGER.warning(
            "El proxy %s usa http:// con usuario o contraseña: las "
            "credenciales viajan sin cifrar; cambia la dirección a https://",
            config.url,
        )
    return netguard.create_client(
        max_bytes=max_bytes,
        total_timeout_s=proxy_settings.timeout_s,
        proxy=config.url,
        proxy_auth=auth,
        transport=transport,
    )


def test_proxy(
    conn: sqlite3.Connection,
    config: ProxyConfig,
    target: str,
    proxy_settings: ProxySettings,
    max_bytes: int,
    now: datetime,
    transport: httpx.BaseTransport | None = None,
) -> dict:
    """Descarga `target` por el proxy, anota la salud y devuelve el resultado."""
    client = build_client(config, proxy_settings, max_bytes, transport)
    started = time.monotonic()
    try:
        response = client.get(target, follow_redirects=True)
    except (httpx.HTTPError, netguard.FetchError) as exc:
        latency = _elapsed_ms(started)
        message = (
            str(exc)
            if isinstance(exc, netguard.FetchError)
            else PROXY_NO_RESPONSE
        )
        record_health(
            conn, ok=False, now=now, latency_ms=latency, error=message
        )
        return {
            "ok": False,
            "status": None,
            "latency_ms": latency,
            "error": message,
        }
    finally:
        client.close()

    latency = _elapsed_ms(started)
    status = response.status_code
    if status == 407:
        error = PROXY_AUTH_ERROR
        ok = False
    elif status in (403, 451):
        error = PROXY_REJECTS
        ok = False
    elif status >= 400:
        error = f"HTTP {status}"
        ok = False
    else:
        error = None
        ok = True

    record_health(
        conn, ok=ok, now=now, latency_ms=latency, error=error
    )
    return {
        "ok": ok,
        "status": status,
        "latency_ms": latency,
        "error": error,
    }


def _save_source_state(
    conn: sqlite3.Connection,
    source_id: str,
    streak: int,
    proxy_until: datetime | None,
) -> None:
    with conn:
        conn.execute(
            """
            INSERT INTO source_proxy_state
              (source_id, direct_fail_streak, proxy_until)
            VALUES (?, ?, ?)
            ON CONFLICT(source_id) DO UPDATE SET
              direct_fail_streak = excluded.direct_fail_streak,
              proxy_until = excluded.proxy_until
            """,
            (source_id, streak, _iso(proxy_until) if proxy_until else None),
        )


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.monotonic() - started) * 1000))


def _iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Fecha sin zona horaria: usa UTC")
    return value.astimezone(timezone.utc).isoformat()


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None
