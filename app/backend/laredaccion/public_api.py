"""Solicitudes, claves y datos de la API pública y del RSS.

Las claves se guardan solo como hash SHA-256; la clave en claro se devuelve una
única vez al aprobar la solicitud. Los datos públicos salen de los grupos
(historias con dos o más medios distintos), nunca de las cuentas.
"""

import hashlib
import re
import sqlite3
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape

from . import models, storage
from .config import Settings

# Solicitudes nuevas que admite una misma IP en una hora.
REQUEST_RATE_LIMIT_PER_HOUR = 3
RATE_WINDOW = timedelta(hours=1)
STATUSES: tuple[str, ...] = ("pending", "approved", "rejected", "revoked")


@dataclass(frozen=True)
class Client:
    """Solicitud o cliente con acceso a la API pública, sin su hash."""

    id: int
    name: str
    email: str
    purpose: str
    status: str
    key_hint: str | None
    created_at: datetime
    decided_at: datetime | None
    last_used_at: datetime | None
    requests: int


def create_request(
    conn: sqlite3.Connection,
    name: str,
    email: str,
    purpose: str,
    now: datetime,
) -> Client:
    """Guarda una solicitud pendiente y la devuelve."""
    with conn:
        cursor = conn.execute(
            """
            INSERT INTO api_clients
              (name, email, purpose, status, created_at)
            VALUES (?, ?, ?, 'pending', ?)
            """,
            (name, email, purpose, _iso(now)),
        )
    return get_client(conn, cursor.lastrowid)


def get_client(conn: sqlite3.Connection, client_id: int) -> Client:
    """Cliente por id; lanza `KeyError` si no existe."""
    row = conn.execute(
        "SELECT * FROM api_clients WHERE id = ?", (client_id,)
    ).fetchone()
    if row is None:
        raise KeyError(f"Solicitud {client_id} no existe")
    return _client(row)


def pending_count(conn: sqlite3.Connection) -> int:
    """Solicitudes de acceso pendientes en este momento."""
    row = conn.execute(
        "SELECT COUNT(*) AS total FROM api_clients WHERE status = 'pending'"
    ).fetchone()
    return int(row["total"]) if row is not None else 0


def list_clients(conn: sqlite3.Connection) -> list[Client]:
    """Todas las solicitudes, con las pendientes primero."""
    rows = conn.execute(
        """
        SELECT * FROM api_clients
        ORDER BY (status = 'pending') DESC, created_at DESC, id DESC
        """
    ).fetchall()
    return [_client(row) for row in rows]


def approve(
    conn: sqlite3.Connection, client_id: int, now: datetime
) -> str:
    """Aprueba una solicitud pendiente y devuelve la clave en claro, una vez."""
    row = conn.execute(
        "SELECT status FROM api_clients WHERE id = ?", (client_id,)
    ).fetchone()
    if row is None:
        raise KeyError(f"Solicitud {client_id} no existe")
    if row["status"] != "pending":
        raise ValueError("La solicitud ya no está pendiente")

    key = secrets.token_urlsafe(32)
    with conn:
        cursor = conn.execute(
            """
            UPDATE api_clients
            SET status = 'approved', key_hash = ?, key_hint = ?, decided_at = ?
            WHERE id = ? AND status = 'pending'
            """,
            (_hash_key(key), key[-4:], _iso(now), client_id),
        )
    if cursor.rowcount == 0:
        # Otra aprobación simultánea llegó antes: esta clave no se guardó.
        raise ValueError("La solicitud ya no está pendiente")
    return key


def reject(conn: sqlite3.Connection, client_id: int, now: datetime) -> None:
    """Rechaza una solicitud pendiente."""
    _decide(conn, client_id, from_status="pending", to_status="rejected", now=now)


def revoke(conn: sqlite3.Connection, client_id: int, now: datetime) -> None:
    """Revoca un acceso aprobado."""
    _decide(conn, client_id, from_status="approved", to_status="revoked", now=now)


def authenticate(
    conn: sqlite3.Connection, key: str, now: datetime
) -> Client | None:
    """Cliente aprobado con esa clave; anota el uso si la clave vale."""
    if not key:
        return None
    row = conn.execute(
        "SELECT * FROM api_clients WHERE key_hash = ? AND status = 'approved'",
        (_hash_key(key),),
    ).fetchone()
    if row is None:
        return None
    with conn:
        conn.execute(
            """
            UPDATE api_clients
            SET last_used_at = ?, requests = requests + 1
            WHERE id = ?
            """,
            (_iso(now), row["id"]),
        )
    row = conn.execute(
        "SELECT * FROM api_clients WHERE id = ?", (row["id"],)
    ).fetchone()
    return _client(row)


def public_stories(
    conn: sqlite3.Connection,
    settings: Settings,
    day_from: date,
    day_to: date,
    q: str | None,
    limit: int,
    offset: int,
) -> list[dict]:
    """Grupos publicados entre dos días de Madrid, en el formato público.

    `settings` queda en la firma del contrato para futuros ajustes de la API.
    El `url` que sale aquí es relativo; la API le pone delante su dirección
    pública.
    """
    del settings
    start = _day_start(day_from)
    end = _day_start(day_to + timedelta(days=1))
    conditions = [
        "s.first_seen >= ?",
        "s.first_seen < ?",
        """
        (SELECT COUNT(DISTINCT a.source_id) FROM articles a
         WHERE a.story_id = s.id AND NOT (
           COALESCE(a.kind, '') = 'opinion'
           OR a.url LIKE '%/opinion/%'
           OR lower(COALESCE(a.section, '')) LIKE 'opini%'
         )) >= 2
        """,
        """
        EXISTS (
          SELECT 1 FROM articles a
          WHERE a.story_id = s.id AND NOT (
            COALESCE(a.kind, '') = 'opinion'
            OR a.url LIKE '%/opinion/%'
            OR lower(COALESCE(a.section, '')) LIKE 'opini%'
          )
        )
        """,
    ]
    params: list[object] = [_iso(start), _iso(end)]

    terms = [term for term in (q or "").split() if term]
    if terms:
        title_like = " AND ".join(
            "s.gen_title LIKE ? ESCAPE '\\'" for _ in terms
        )
        red_like = " AND ".join(
            "r.headline LIKE ? ESCAPE '\\'" for _ in terms
        )
        conditions.append(
            f"""
            ((s.gen_title IS NOT NULL AND {title_like})
             OR (r.headline IS NOT NULL AND {red_like})
             OR EXISTS (
              SELECT 1 FROM articles a
              JOIN articles_fts ON articles_fts.rowid = a.id
              WHERE a.story_id = s.id AND articles_fts MATCH ?
            ))
            """
        )
        params.extend(f"%{_escape_like(term)}%" for term in terms)
        params.extend(f"%{_escape_like(term)}%" for term in terms)
        params.append(_fts_title_query(terms))

    items: list[dict] = []
    fetch_offset = offset
    while len(items) < limit:
        rows = conn.execute(
            f"""
            SELECT s.id, s.title, s.gen_title, s.first_seen, s.updated_at,
                   r.headline AS red_headline, r.standfirst AS red_standfirst
            FROM stories s
            LEFT JOIN story_redactions r
              ON r.story_id = s.id AND r.state = 'lista'
            WHERE {' AND '.join(conditions)}
            ORDER BY s.first_seen DESC, s.id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, limit, fetch_offset),
        ).fetchall()
        if not rows:
            break
        fetch_offset += len(rows)

        articles = _articles_by_story(conn, [row["id"] for row in rows])
        for row in rows:
            story_articles = [
                article
                for article in articles.get(row["id"], [])
                if not models.is_lottery_result_title(article["title"])
                and not models.is_front_page_summary_title(article["title"])
            ]
            if len({article["source_id"] for article in story_articles}) < 2:
                continue
            items.append(
                {
                    "id": row["id"],
                    "title": row["red_headline"] or row["gen_title"] or row["title"],
                    "generated": bool(row["red_headline"] or row["gen_title"]),
                    "summary": row["red_standfirst"],
                    "first_seen": row["first_seen"],
                    "updated_at": row["updated_at"],
                    "n_sources": len(
                        {article["source_id"] for article in story_articles}
                    ),
                    "url": f"/#/historia/{row['id']}",
                    "articles": story_articles,
                }
            )
            if len(items) >= limit:
                break
        if len(rows) < limit:
            break
    return items


def rss(items: Sequence[dict], public_url: str) -> str:
    """Documento RSS 2.0 con las historias dadas."""
    root = public_url.rstrip("/")
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0">',
        "<channel>",
        "<title>La Redacción</title>",
        f"<link>{escape(root)}</link>",
        "<description>Lo más contado por los medios, agrupado por historias.</description>",
        "<language>es</language>",
    ]
    for item in items:
        link = root + item["url"]
        links = "<br>".join(
            f'<a href="{escape(article["url"], _ATTR_ENTITIES)}">'
            f'{escape(article["source_name"])}: {escape(article["title"])}</a>'
            for article in item["articles"]
        )
        summary = item.get("summary")
        description = f"{escape(summary)}<br>{links}" if summary else links
        parts.extend(
            [
                "<item>",
                f"<title>{escape(item['title'])}</title>",
                f"<link>{escape(link)}</link>",
                f'<guid isPermaLink="false">laredaccion-story-{item["id"]}</guid>',
                f"<pubDate>{_pub_date(item['first_seen'])}</pubDate>",
                f"<description>{escape(description)}</description>",
                "</item>",
            ]
        )
    parts.extend(["</channel>", "</rss>"])
    # Caracteres de control que XML 1.0 no admite: invalidarían el documento.
    return _XML_INVALID.sub("", "".join(parts))


_ATTR_ENTITIES = {'"': "&quot;"}
_XML_INVALID = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _escape_like(term: str) -> str:
    """Escapa los comodines de LIKE para que `q` busque el texto literal."""
    return (
        term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )


def _decide(
    conn: sqlite3.Connection,
    client_id: int,
    *,
    from_status: str,
    to_status: str,
    now: datetime,
) -> None:
    row = conn.execute(
        "SELECT status FROM api_clients WHERE id = ?", (client_id,)
    ).fetchone()
    if row is None:
        raise KeyError(f"Solicitud {client_id} no existe")
    if row["status"] != from_status:
        raise ValueError("La solicitud no está en el estado necesario")
    with conn:
        conn.execute(
            "UPDATE api_clients SET status = ?, decided_at = ? WHERE id = ?",
            (to_status, _iso(now), client_id),
        )


def _articles_by_story(
    conn: sqlite3.Connection, story_ids: Sequence[int]
) -> dict[int, list[dict]]:
    """Artículos de las historias pedidas, en bloque y ordenados por hora."""
    result: dict[int, list[dict]] = {story_id: [] for story_id in story_ids}
    for chunk in storage._chunks(story_ids):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT a.story_id, a.source_id, s.name AS source_name,
                   a.title, a.url, a.first_seen
            FROM articles a
            JOIN sources s ON s.id = a.source_id
            WHERE a.story_id IN ({placeholders})
              AND NOT (
                COALESCE(a.kind, '') = 'opinion'
                OR a.url LIKE '%/opinion/%'
                OR lower(COALESCE(a.section, '')) LIKE 'opini%'
              )
            ORDER BY a.story_id, a.first_seen, a.id
            """,
            tuple(chunk),
        ).fetchall()
        for row in rows:
            result[row["story_id"]].append(
                {
                    "source_id": row["source_id"],
                    "source_name": row["source_name"],
                    "title": row["title"],
                    "url": row["url"],
                    "first_seen": row["first_seen"],
                }
            )
    return result


def _client(row: sqlite3.Row) -> Client:
    return Client(
        id=row["id"],
        name=row["name"],
        email=row["email"],
        purpose=row["purpose"],
        status=row["status"],
        key_hint=row["key_hint"],
        created_at=datetime.fromisoformat(row["created_at"]),
        decided_at=_parse_dt(row["decided_at"]),
        last_used_at=_parse_dt(row["last_used_at"]),
        requests=row["requests"],
    )


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _fts_title_query(terms: Sequence[str]) -> str:
    """Consulta FTS que exige los términos en el titular, no en el resumen."""
    return " ".join(
        'title:"' + term.replace('"', '""') + '"' for term in terms
    )


def _day_start(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=models.TZ).astimezone(
        timezone.utc
    )


def _pub_date(value: str) -> str:
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None or moment.utcoffset() is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return format_datetime(moment.astimezone(timezone.utc), usegmt=True)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None
