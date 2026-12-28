"""Bot de X: credenciales cifradas, cola de tuits y publicación con OAuth 1.0a.

La cola se puede llenar sin credenciales; solo se publica cuando están las
cuatro. La firma HMAC-SHA1 se escribe a mano para no añadir dependencias y se
prueba contra el ejemplo documentado por X/Twitter.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import random
import secrets
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import httpx

from . import models, storage, xcard

_LOGGER = logging.getLogger(__name__)

TWEET_URL = "https://api.x.com/2/tweets"
URL_LENGTH = 23
MAX_TWEET_LENGTH = 280
MAX_ATTEMPTS = 3
_CREDENTIAL_FIELDS = (
    "api_key",
    "api_secret",
    "access_token",
    "access_secret",
)
_TWIKIT_MIN_GAP_S = 2.0
_TWIKIT_MAX_GAP_S = 6.0


@dataclass(frozen=True)
class XConfig:
    """Credenciales descifradas y límite diario del bot."""

    api_key: str | None
    api_secret: str | None
    access_token: str | None
    access_secret: str | None
    daily_limit: int
    updated_at: datetime


def get_config(conn: sqlite3.Connection) -> XConfig | None:
    """Configuración guardada, con las credenciales ya descifradas."""
    row = conn.execute(
        "SELECT api_key, api_secret, access_token, access_secret, "
        "daily_limit, updated_at FROM x_config WHERE id = 1"
    ).fetchone()
    if row is None:
        return None
    box = storage.secret_box(conn)
    values: dict[str, str | None] = {}
    for field in _CREDENTIAL_FIELDS:
        encrypted = row[field]
        values[field] = (
            box.decrypt(encrypted, "1") if encrypted else None
        )
    return XConfig(
        **values,
        daily_limit=row["daily_limit"],
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def save_config(
    conn: sqlite3.Connection,
    *,
    api_key: str | None,
    api_secret: str | None,
    access_token: str | None,
    access_secret: str | None,
    daily_limit: int,
    now: datetime,
) -> None:
    """Guarda (o sustituye) las credenciales y el límite diario."""
    box = storage.secret_box(conn)
    encrypted = {
        field: box.encrypt(value, "1") if value else None
        for field, value in (
            ("api_key", api_key),
            ("api_secret", api_secret),
            ("access_token", access_token),
            ("access_secret", access_secret),
        )
    }
    with conn:
        conn.execute(
            """
            INSERT INTO x_config
              (id, api_key, api_secret, access_token, access_secret,
               daily_limit, updated_at)
            VALUES (1, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              api_key = excluded.api_key,
              api_secret = excluded.api_secret,
              access_token = excluded.access_token,
              access_secret = excluded.access_secret,
              daily_limit = excluded.daily_limit,
              updated_at = excluded.updated_at
            """,
            (
                encrypted["api_key"],
                encrypted["api_secret"],
                encrypted["access_token"],
                encrypted["access_secret"],
                daily_limit,
                _iso(now),
            ),
        )


def delete_config(conn: sqlite3.Connection) -> None:
    """Borra las credenciales: el bot queda desactivado."""
    with conn:
        conn.execute("DELETE FROM x_config WHERE id = 1")


def twikit_ready(
    username: str | None,
    password: str | None,
    cookies_path: Path | None = None,
) -> bool:
    """Hay cookies de X o usuario y contraseña para publicar con twikit.

    X retiró el login por HTTP: el camino normal es el fichero de cookies que
    exporta el navegador. El usuario y la contraseña quedan como respaldo para
    cuando twikit vuelva a soportar el flujo de login.
    """
    if cookies_path is not None and cookies_path.is_file():
        return True
    return bool(username and password)


async def _twikit_login(
    client,
    *,
    username: str,
    email: str | None,
    password: str,
    totp_secret: str | None,
    cookies_path: Path,
) -> None:
    """Reutiliza las cookies guardadas o inicia sesión y las guarda."""
    if cookies_path.is_file():
        client.load_cookies(str(cookies_path))
        return
    await client.login(
        auth_info_1=username,
        auth_info_2=email,
        password=password,
        totp_secret=totp_secret,
    )
    cookies_path.parent.mkdir(parents=True, exist_ok=True)
    client.save_cookies(str(cookies_path))
    try:
        cookies_path.chmod(0o600)
    except OSError:
        _LOGGER.warning("No se pudieron proteger las cookies de X")


def _twikit_client(proxy: str | None):
    """Cliente de twikit; el proxy es el SOCKS configurado."""
    from twikit import Client

    return Client("es-ES", proxy=proxy or None)


def _is_rate_limit(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    return "ratelimit" in name or "toomany" in name or "429" in str(exc)


def post_due_twikit(
    conn: sqlite3.Connection,
    now: datetime,
    *,
    username: str,
    password: str,
    email: str | None = None,
    totp_secret: str | None = None,
    proxy: str | None = None,
    cookies_path: Path,
    daily_limit: int,
    client_factory=None,
    sleep=None,
) -> int:
    """Publica la cola con twikit, con su propio bucle de asyncio."""
    return asyncio.run(
        _post_due_twikit(
            conn,
            now,
            username=username,
            password=password,
            email=email,
            totp_secret=totp_secret,
            proxy=proxy,
            cookies_path=cookies_path,
            daily_limit=daily_limit,
            client_factory=client_factory or _twikit_client,
            sleep=sleep or asyncio.sleep,
        )
    )


async def _post_due_twikit(
    conn: sqlite3.Connection,
    now: datetime,
    *,
    username: str,
    password: str,
    email: str | None,
    totp_secret: str | None,
    proxy: str | None,
    cookies_path: Path,
    daily_limit: int,
    client_factory,
    sleep,
) -> int:
    remaining = daily_limit - sent_today(conn, now)
    if remaining <= 0:
        return 0
    rows = conn.execute(
        """
        SELECT id, text, url, attempts, image FROM x_queue
        WHERE status = 'pending'
        ORDER BY created_at ASC, id ASC
        LIMIT ?
        """,
        (remaining,),
    ).fetchall()
    if not rows:
        return 0

    client = client_factory(proxy)
    await _twikit_login(
        client,
        username=username,
        email=email,
        password=password,
        totp_secret=totp_secret,
        cookies_path=cookies_path,
    )

    sent = 0
    for index, row in enumerate(rows):
        text = f"{row['text']} {row['url']}" if row["url"] else row["text"]
        last_attempt = row["attempts"] + 1 >= MAX_ATTEMPTS
        try:
            media = {}
            if row["image"] is not None and last_attempt:
                _LOGGER.warning(
                    "La imagen del tuit %s falló antes; se publica sin ella",
                    row["id"],
                )
            elif row["image"] is not None:
                media_id = await client.upload_media(
                    row["image"], media_type="image/png"
                )
                media = {"media_ids": [media_id]}
            tweet = await client.create_tweet(text=text, **media)
        except Exception as exc:
            _retry(conn, row, f"{type(exc).__name__}: {exc}"[:500])
            if _is_rate_limit(exc):
                break
            continue
        _finish(
            conn,
            row["id"],
            status="sent",
            sent_at=_iso(now),
            tweet_id=str(getattr(tweet, "id", "") or ""),
            error=None,
        )
        sent += 1
        if index + 1 < len(rows):
            await sleep(random.uniform(_TWIKIT_MIN_GAP_S, _TWIKIT_MAX_GAP_S))
    return sent


def is_active(config: XConfig | None) -> bool:
    """El bot publica solo si están las cuatro credenciales."""
    return config is not None and all(
        getattr(config, field) for field in _CREDENTIAL_FIELDS
    )


def hints(config: XConfig | None) -> dict[str, str | None]:
    """Últimos cuatro caracteres de cada credencial guardada."""
    return {
        field: (
            getattr(config, field)[-4:]
            if config is not None and getattr(config, field)
            else None
        )
        for field in _CREDENTIAL_FIELDS
    }


def enqueue(
    conn: sqlite3.Connection,
    text: str,
    url: str | None,
    origin: str,
    now: datetime,
    image: bytes | None = None,
) -> int:
    """Añade un tuit pendiente; la puerta para cualquier función futura."""
    length = len(text) + (1 + URL_LENGTH if url else 0)
    if length > MAX_TWEET_LENGTH:
        raise ValueError(
            f"El tuit no cabe: {length} caracteres contando la URL como "
            f"{URL_LENGTH} (máximo {MAX_TWEET_LENGTH})"
        )
    with conn:
        cursor = conn.execute(
            """
            INSERT INTO x_queue
              (text, url, origin, created_at, status, image)
            VALUES (?, ?, ?, ?, 'pending', ?)
            """,
            (text, url, origin, _iso(now), image),
        )
    return cursor.lastrowid


def fit_text(text: str) -> str:
    """Recorta un texto al hueco que deja la URL en un tuit."""
    limit = MAX_TWEET_LENGTH - 1 - URL_LENGTH
    cleaned = " ".join(str(text).split())
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:.")
    return f"{cut}…"


def report_link(public_url: str, path: str) -> str:
    return f"{public_url.rstrip('/')}/#/{path.lstrip('/')}"


def story_link(public_url: str, story_id: int) -> str:
    """Enlace público de la ficha de una historia."""
    return f"{public_url.rstrip('/')}/historia/{story_id}"


def enqueue_daily_report(
    conn: sqlite3.Connection,
    digest,
    public_url: str,
    now: datetime,
    fonts_dir: Path | None = None,
) -> int | None:
    """Encola el resumen del día como tuit, con enlace al informe."""
    bullets = [
        line[2:].strip()
        for line in str(digest.text or "").splitlines()
        if line.startswith("- ") and len(line) > 2
    ]
    if not bullets:
        return None
    link = report_link(public_url, "resumen")
    if fonts_dir is not None:
        try:
            image = xcard.daily_card(bullets, digest.day, fonts_dir)
        except Exception:
            _LOGGER.exception(
                "No se pudo dibujar la imagen del resumen diario; "
                "se encola el tuit sin ella"
            )
        else:
            short_date = xcard.long_date(digest.day).rsplit(" de ", 1)[0]
            return enqueue(
                conn,
                fit_text(f"Resumen del {short_date}"),
                link,
                "informe diario",
                now,
                image=image,
            )
    extra = len(bullets) - 1
    text = f"Resumen del día: {bullets[0]}"
    if extra > 0:
        text += f" (+{extra} noticias)"
    return enqueue(
        conn,
        fit_text(text),
        link,
        "informe diario",
        now,
    )


def enqueue_weekly_report(
    conn: sqlite3.Connection,
    items: Sequence[Mapping],
    public_url: str,
    now: datetime,
) -> int | None:
    """Encola el resumen semanal como tuit, con enlace al informe."""
    if not items:
        return None
    first = items[0]
    title = str(first.get("title") or "").strip()
    if not title:
        return None
    sources = int(first.get("n_sources") or 0)
    text = f"Resumen semanal: {title}"
    if sources > 1:
        text += f" ({sources} medios)"
    extra = len(items) - 1
    if extra > 0:
        text += f" y {extra} noticias más"
    return enqueue(
        conn,
        fit_text(text),
        report_link(public_url, "resumen/semana"),
        "informe semanal",
        now,
    )


def queue(conn: sqlite3.Connection, limit: int = 50) -> list[dict]:
    """Últimos tuits de la cola, del más reciente al más antiguo."""
    rows = conn.execute(
        """
        SELECT id, text, url, origin, created_at, status, attempts,
               sent_at, error, tweet_id
        FROM x_queue
        ORDER BY created_at DESC, id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def discard(conn: sqlite3.Connection, item_id: int) -> dict:
    """Descarta un tuit pendiente; 404 si no existe y 409 si ya no lo está."""
    row = conn.execute(
        "SELECT status FROM x_queue WHERE id = ?", (item_id,)
    ).fetchone()
    if row is None:
        raise KeyError(f"Tuit {item_id} no existe")
    if row["status"] != "pending":
        raise ValueError("El tuit ya no está pendiente")
    with conn:
        conn.execute(
            "UPDATE x_queue SET status = 'discarded', image = NULL "
            "WHERE id = ?",
            (item_id,),
        )
    row = conn.execute(
        "SELECT id, text, url, origin, created_at, status, attempts, "
        "sent_at, error, tweet_id FROM x_queue WHERE id = ?",
        (item_id,),
    ).fetchone()
    return dict(row)


def sent_today(conn: sqlite3.Connection, now: datetime) -> int:
    """Tuits enviados en el día local de Madrid."""
    start, end = _day_bounds(now)
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM x_queue "
        "WHERE status = 'sent' AND sent_at >= ? AND sent_at < ?",
        (_iso(start), _iso(end)),
    ).fetchone()
    return row["n"]


def post_due(
    conn: sqlite3.Connection, client: httpx.Client, now: datetime
) -> int:
    """Publica las pendientes más antiguas hasta el límite diario."""
    config = get_config(conn)
    if not is_active(config):
        return 0
    remaining = config.daily_limit - sent_today(conn, now)
    if remaining <= 0:
        return 0

    rows = conn.execute(
        """
        SELECT id, text, url, attempts FROM x_queue
        WHERE status = 'pending'
        ORDER BY created_at ASC, id ASC
        LIMIT ?
        """,
        (remaining,),
    ).fetchall()

    sent = 0
    for row in rows:
        _publish(conn, client, config, row, now)
        if _status(conn, row["id"]) == "sent":
            sent += 1
    return sent


def create_client(timeout_s: float = 20.0) -> httpx.Client:
    """Cliente HTTP para las llamadas fijas a la API de X."""
    return httpx.Client(timeout=timeout_s)


def oauth_signature(
    method: str,
    url: str,
    params: Mapping[str, str] | Iterable[tuple[str, str]],
    consumer_secret: str,
    token_secret: str,
) -> str:
    """Firma OAuth 1.0a HMAC-SHA1 de una petición."""
    pairs = params.items() if isinstance(params, Mapping) else params
    encoded = sorted((_pct(key), _pct(value)) for key, value in pairs)
    normalized = "&".join(f"{key}={value}" for key, value in encoded)
    base = f"{method.upper()}&{_pct(url)}&{_pct(normalized)}"
    key = f"{_pct(consumer_secret)}&{_pct(token_secret)}"
    digest = hmac.new(
        key.encode("utf-8"), base.encode("utf-8"), hashlib.sha1
    ).digest()
    return base64.b64encode(digest).decode("ascii")


def oauth_header(
    config: XConfig,
    method: str,
    url: str,
    nonce: str,
    timestamp: int,
) -> str:
    """Cabecera `Authorization: OAuth ...` para una petición JSON."""
    params = {
        "oauth_consumer_key": config.api_key or "",
        "oauth_nonce": nonce,
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(timestamp),
        "oauth_token": config.access_token or "",
        "oauth_version": "1.0",
    }
    params["oauth_signature"] = oauth_signature(
        method, url, params, config.api_secret or "", config.access_secret or ""
    )
    fields = ", ".join(
        f'{_pct(key)}="{_pct(value)}"' for key, value in params.items()
    )
    return f"OAuth {fields}"


def _publish(
    conn: sqlite3.Connection,
    client: httpx.Client,
    config: XConfig,
    row: sqlite3.Row,
    now: datetime,
) -> None:
    text = f"{row['text']} {row['url']}" if row["url"] else row["text"]
    headers = {
        "Authorization": oauth_header(
            config,
            "POST",
            TWEET_URL,
            secrets.token_hex(16),
            int(now.timestamp()),
        ),
        "Content-Type": "application/json",
    }
    body = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
    try:
        response = client.post(TWEET_URL, content=body, headers=headers)
    except httpx.HTTPError as exc:
        _retry(conn, row, str(exc))
        return

    status = response.status_code
    if status == 201:
        # Ya está publicado: un cuerpo raro no puede dejarlo pendiente, o se
        # publicaría dos veces en el ciclo siguiente.
        _finish(
            conn,
            row["id"],
            status="sent",
            sent_at=_iso(now),
            tweet_id=_tweet_id(response),
            error=None,
        )
        return
    if status == 429 or status >= 500:
        _retry(conn, row, f"HTTP {status}")
        return
    # Cualquier otro 4xx (o una respuesta inesperada) no se reintenta.
    _finish(
        conn,
        row["id"],
        status="failed",
        error=_error_text(response),
    )


def _tweet_id(response: httpx.Response) -> str:
    """Identificador del tuit publicado, o cadena vacía si no viene."""
    try:
        data = response.json()
    except ValueError:
        _LOGGER.warning("X publicó el tuit pero su respuesta no es JSON")
        return ""
    inner = data.get("data") if isinstance(data, dict) else None
    if not isinstance(inner, dict):
        return ""
    return str(inner.get("id") or "")


def _retry(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    error: str,
) -> None:
    attempts = row["attempts"] + 1
    status = "failed" if attempts >= MAX_ATTEMPTS else "pending"
    _finish(
        conn,
        row["id"],
        status=status,
        attempts=attempts,
        error=error,
    )


def _finish(
    conn: sqlite3.Connection,
    item_id: int,
    *,
    status: str,
    attempts: int | None = None,
    sent_at: str | None = None,
    error: str | None = None,
    tweet_id: str | None = None,
) -> None:
    assignments = ["status = ?", "error = ?"]
    params: list[object] = [status, error]
    if attempts is not None:
        assignments.append("attempts = ?")
        params.append(attempts)
    if sent_at is not None:
        assignments.append("sent_at = ?")
        params.append(sent_at)
    if tweet_id is not None:
        assignments.append("tweet_id = ?")
        params.append(tweet_id)
    if status in ("sent", "failed", "discarded"):
        assignments.append("image = NULL")
    params.append(item_id)
    with conn:
        conn.execute(
            f"UPDATE x_queue SET {', '.join(assignments)} WHERE id = ?",
            params,
        )


def _status(conn: sqlite3.Connection, item_id: int) -> str:
    return conn.execute(
        "SELECT status FROM x_queue WHERE id = ?", (item_id,)
    ).fetchone()["status"]


def _error_text(response: httpx.Response) -> str:
    body = (response.text or "").strip()
    if body:
        return f"HTTP {response.status_code}: {body[:500]}"
    return f"HTTP {response.status_code}"


def _pct(value: str) -> str:
    """Codificación percentual RFC 3986 de OAuth."""
    return quote(str(value), safe="")


def _day_bounds(now: datetime) -> tuple[datetime, datetime]:
    local = now.astimezone(models.TZ)
    start = datetime.combine(local.date(), time.min, tzinfo=models.TZ)
    return start, start + timedelta(days=1)


def _iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Fecha sin zona horaria: usa UTC")
    return value.astimezone(timezone.utc).isoformat()
