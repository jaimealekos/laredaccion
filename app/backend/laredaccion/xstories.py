"""Tuit de cada noticia que entra en Portada: titular y enlace.

Sin IA y sin red. Cada historia se tuitea una sola vez, por sus artículos.
"""

import sqlite3
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from . import models, ranker, storage, xbot

_FIRST_HOUR = 8
# Tiempo desde que entró en Portada durante el que todavía se tuitea.
_ENTRY_WINDOW = timedelta(hours=1)
# Sin anotar entradas durante este tiempo (primer uso, ajuste apagado, parada),
# lo que haya en Portada no se toma por recién llegado.
_STALE_AFTER = timedelta(hours=6)
# Los ciclos pueden ir muy seguidos: sin esto saldrían tuits en ráfaga.
_MIN_GAP = timedelta(minutes=30)
_KEEP_DAYS = 30
_ORIGIN = "noticia"


def enqueue_next(
    conn: sqlite3.Connection, settings, public_url: str, now: datetime
) -> int | None:
    """Elige como mucho una noticia recién entrada, la encola y devuelve su id."""
    _cleanup(conn, now)
    ranked = ranker.build_feed(
        conn, settings, "general", now, ranker.FRONT_PAGE_SIZE, 0
    )
    # También de madrugada: a las 8 no debe parecer nueva la Portada entera.
    entered = _record_entries(conn, [item.bundle for item in ranked], now)
    if now.astimezone(models.TZ).hour < _FIRST_HOUR:
        return None
    if _has_pending(conn) or _too_soon(conn, now):
        return None
    redactions = storage.story_redactions(
        conn, [item.bundle.id for item in ranked]
    )
    posted = _posted_article_ids(conn)
    for item in ranked:
        bundle = item.bundle
        if now - entered[bundle.id] > _ENTRY_WINDOW:
            continue
        if len({article.source_id for article in bundle.articles}) < (
            settings.x_story_min_sources
        ):
            continue
        redaction = redactions.get(bundle.id)
        if (
            redaction is None
            or redaction.state != "lista"
            or not redaction.headline
        ):
            continue
        article_ids = _article_ids(bundle)
        if any(article_id in posted for article_id in article_ids):
            continue
        with conn:
            conn.executemany(
                "INSERT OR IGNORE INTO x_story_articles "
                "(article_id, posted_at) VALUES (?, ?)",
                [(article_id, _iso(now)) for article_id in article_ids],
            )
            return xbot.enqueue(
                conn,
                xbot.fit_text(str(redaction.headline)),
                xbot.story_link(public_url, bundle.id),
                _ORIGIN,
                now,
            )
    return None


def _article_ids(bundle: models.StoryBundle) -> list[int]:
    articles = (
        bundle.full_articles
        if bundle.full_articles is not None
        else bundle.articles
    )
    return [article.id for article in articles]


def _record_entries(
    conn: sqlite3.Connection,
    bundles: Sequence[models.StoryBundle],
    now: datetime,
) -> dict[int, datetime]:
    """Anota lo que hay en Portada y devuelve cuándo entró cada historia.

    Va por artículo porque las historias se fusionan y cambian de id: una
    historia entró cuando entró el primero de sus artículos.
    """
    known = {
        int(row["article_id"]): datetime.fromisoformat(row["entered_at"])
        for row in conn.execute(
            "SELECT article_id, entered_at FROM x_front_articles"
        )
    }
    last = conn.execute(
        "SELECT MAX(seen_at) AS last FROM x_front_articles"
    ).fetchone()["last"]
    stale = (
        last is None or now - datetime.fromisoformat(last) > _STALE_AFTER
    )
    entered: dict[int, datetime] = {}
    with conn:
        for bundle in bundles:
            article_ids = _article_ids(bundle)
            times = [known[item] for item in article_ids if item in known]
            first = bundle.first_seen if stale else now
            entered[bundle.id] = min(times) if times else first
            conn.executemany(
                "INSERT INTO x_front_articles (article_id, entered_at, seen_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(article_id) DO UPDATE SET seen_at = excluded.seen_at",
                [
                    (article_id, _iso(entered[bundle.id]), _iso(now))
                    for article_id in article_ids
                ],
            )
    return entered


def _has_pending(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM x_queue WHERE status = 'pending' AND origin = ? LIMIT 1",
        (_ORIGIN,),
    ).fetchone()
    return row is not None


def _too_soon(conn: sqlite3.Connection, now: datetime) -> bool:
    """¿Se encoló otra noticia hace menos de `_MIN_GAP`?"""
    last = conn.execute(
        "SELECT MAX(posted_at) AS last FROM x_story_articles"
    ).fetchone()["last"]
    return (
        last is not None and now - datetime.fromisoformat(last) < _MIN_GAP
    )


def _posted_article_ids(conn: sqlite3.Connection) -> set[int]:
    rows = conn.execute("SELECT article_id FROM x_story_articles").fetchall()
    return {int(row["article_id"]) for row in rows}


def _cleanup(conn: sqlite3.Connection, now: datetime) -> None:
    cutoff = _iso(now - timedelta(days=_KEEP_DAYS))
    with conn:
        conn.execute(
            "DELETE FROM x_story_articles WHERE posted_at < ?", (cutoff,)
        )
        conn.execute(
            "DELETE FROM x_front_articles WHERE seen_at < ?", (cutoff,)
        )


def _iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Fecha sin zona horaria: usa UTC")
    return value.astimezone(timezone.utc).isoformat()
